"""Key frames of a local video with no slides, as the unit's slide pages.

The video is sampled every ``SAMPLE_SECONDS`` as small gray frames. ``choose_frames`` keeps one
frame of each picture that holds still (a slide, a written page or board), and fills a long
gap without one with its calmest picture. The chosen frames are saved full size to
``sources/keyframes/frame-NNN.jpg`` and become the pages of ``sources/slides/pages.json``,
each with its time, by which the note cites what they show. ``sheet-1.jpg`` and so on beside
them show the frames small, ``SHEET_FRAMES`` a sheet, for finding the ones to open; ``read_sheet``
puts up to four pages on one sheet, large enough to read.
"""

from __future__ import annotations

import math
import os
import shutil
from pathlib import Path

from .citations import format_seconds
from .cutout import page_with_picture, read_picture
from .ffmpeg import media_streams, sample_gray_frames, save_frame
from .slides import Page, write_pages
from .transcript import AcquireError
from .unit import UnitPaths

# At most this many key frames per video, held and filled ones together.
MAX_FRAMES = 120
# One sample every this many seconds, read at this many pixels a side.
SAMPLE_SECONDS = 2.0
_SAMPLE_SIZE = 128
# Samples are compared block by block, in blocks of 8x8 pixels: 256 of them.
_BLOCK = 8
_BLOCKS = (_SAMPLE_SIZE // _BLOCK) ** 2
# A block has changed when its pixels differ by this many of 255 levels or more on average.
CHANGED_LEVELS = 7
# A picture whose lightest and darkest pixel are less than this apart is blank (a black screen).
BLANK_CONTRAST = 40
# The shares below are in thousandths of the blocks, or of the pairs, so that whole numbers are
# compared. A picture holds still while at most 3 percent of the blocks change between samples.
HELD_SHARE = 30
# Two pictures that differ in at most 1.2 percent of the blocks are the same picture.
SAME_SHARE = 12
# A pair of neighbouring samples is calm when at most 25 percent of all the blocks change: the
# picture as a whole stayed, so what did change is something that moves in it.
CALM_SHARE = 250
# A block that changes in more than 30 percent of the calm pairs always moves (a small camera
# picture in a corner) and is left out of every comparison.
ALWAYS_SHARE = 300
# With fewer calm pairs than this, no block can be said to move always.
MIN_CALM_PAIRS = 10
# A gap between two held pictures gives one frame for each full stretch of this many seconds.
GAP_SECONDS = 180.0
# When more pictures are held than can be kept, each stretch of this many seconds keeps one first.
STRETCH_SECONDS = 60.0
# A frame that fills a gap is at least this many seconds from both ends of the gap.
EDGE_SECONDS = 30.0
# An overview sheet shows the frames in this many columns and at most this many rows.
_SHEET_COLUMNS, _SHEET_ROWS = 6, 4
SHEET_FRAMES = _SHEET_COLUMNS * _SHEET_ROWS
# A cell of a sheet: a white strip with the page number and the time, and the frame under it, fitted
# into this many pixels. All in pixels, the font size too.
_CELL_WIDTH, _CELL_FRAME_HEIGHT, _STRIP_HEIGHT = 400, 300, 30
_LABEL_SIZE, _LABEL_LEFT = 22, 8
# The sheet of ``slides sheet``, for reading a board: so many pages in a row, each this many pixels wide.
_READ_COLUMNS, _READ_WIDTH = 2, 960


def changed_blocks(a: bytes, b: bytes) -> bytes:
    """Which of the 256 blocks differ between two 128x128 gray pictures, row by row: 1 changed, 0 not."""
    from PIL import Image, ImageChops

    size = (_SAMPLE_SIZE, _SAMPLE_SIZE)
    with Image.frombytes("L", size, a) as first, Image.frombytes("L", size, b) as second:
        with ImageChops.difference(first, second) as difference, difference.reduce(_BLOCK) as means:
            return bytes(level >= CHANGED_LEVELS for level in means.tobytes())


def _is_blank(frame: bytes) -> bool:
    """Whether a 128x128 gray picture is nearly one level throughout."""
    from PIL import Image

    with Image.frombytes("L", (_SAMPLE_SIZE, _SAMPLE_SIZE), frame) as image:
        darkest, lightest = image.getextrema()
    return lightest - darkest < BLANK_CONTRAST


def _within(count: int, total: int, share: int) -> bool:
    """Whether ``count`` is at most ``share`` thousandths of ``total``."""
    return count * 1000 <= share * total


def _steady_blocks(steps: list[bytes]) -> bytes:
    """The blocks to compare, 1 for each, from the changed blocks of every pair of neighbours.

    Left out (0) are the blocks that always move. Some always remain: a calm pair changes at
    most 25 percent of the blocks, so not every block can change in more than 30 percent of them.
    """
    calm = [step for step in steps if _within(sum(step), _BLOCKS, CALM_SHARE)]
    if len(calm) < MIN_CALM_PAIRS:
        return bytes([1]) * _BLOCKS
    return bytes(_within(sum(block), len(calm), ALWAYS_SHARE) for block in zip(*calm))


def _count(changed: bytes, steady: bytes) -> int:
    """How many of the changed blocks are among those to compare."""
    both = int.from_bytes(changed, "big") & int.from_bytes(steady, "big")
    return bin(both).count("1")


def _held_frames(
    times: list[float], frames: list[bytes], blank: list[bool], moved: list[int], steady: bytes
) -> list[int]:
    """The frame of each held picture, ascending, at most ``MAX_FRAMES``.

    ``moved[i]`` is the number of steady blocks that change between samples i and i + 1.
    """
    total = sum(steady)
    kept: list[tuple[int, int]] = []  # (frame, samples in its stretch)
    start = 0
    for i in range(len(frames)):
        if i < len(moved) and not blank[i] and not blank[i + 1] and _within(moved[i], total, HELD_SHARE):
            continue  # sample i + 1 belongs to the same stretch
        length = i + 1 - start
        if length >= 2:
            # The last sample may already be fading into the next picture.
            frame = i - 1 if length >= 3 else i
            if not _is_repeat(frames, frame, [other for other, _ in kept], steady):
                kept.append((frame, length))
        start = i + 1
    longest = [frame for frame, _ in sorted(kept, key=lambda picture: (-picture[1], picture[0]))]
    return sorted(_every_stretch_first(longest, times)[:MAX_FRAMES])


def _every_stretch_first(longest: list[int], times: list[float]) -> list[int]:
    """``longest``, frames by how long their picture is held, with the first of each stretch moved to the front.

    A stretch is ``STRETCH_SECONDS`` of the recording, or more when that would cut it into more
    stretches than frames can be kept.
    """
    stretch = max(STRETCH_SECONDS, times[-1] / MAX_FRAMES)
    first: dict[int, int] = {}  # stretch: its longest-held picture
    for frame in longest:
        first.setdefault(int(times[frame] // stretch), frame)
    chosen = set(first.values())
    return [*first.values(), *(frame for frame in longest if frame not in chosen)]


def _is_repeat(frames: list[bytes], i: int, taken: list[int], steady: bytes) -> bool:
    """Whether sample ``i`` is the same picture as one of the samples in ``taken``."""
    total = sum(steady)
    return any(
        _within(_count(changed_blocks(frames[i], frames[other]), steady), total, SAME_SHARE) for other in taken
    )


def _filled_frames(
    times: list[float], frames: list[bytes], blank: list[bool], moved: list[int], steady: bytes, held: list[int]
) -> list[int]:
    """The calmest frame of each piece of the long gaps between the held frames, ascending.

    With no held frame and nothing from the gaps, the calmest picture of the whole video.
    """
    total = sum(steady)
    last = len(frames) - 1

    def unrest(i: int) -> int:
        """The steady blocks that change around sample i; a missing neighbour counts as all of them."""
        return (moved[i - 1] if i > 0 else total) + (moved[i] if i < last else total)

    filled: list[int] = []
    edges = [0, *held, last]
    for a, b in zip(edges, edges[1:]):
        pieces = int((times[b] - times[a]) // GAP_SECONDS)
        for p in range(pieces):
            piece = range(a + round((b - a) * p / pieces), a + round((b - a) * (p + 1) / pieces))
            candidates = [
                i for i in piece
                if not blank[i] and times[i] - times[a] >= EDGE_SECONDS and times[b] - times[i] >= EDGE_SECONDS
            ]
            if candidates:
                calmest = min(candidates, key=unrest)  # of equals, the earliest
                if not _is_repeat(frames, calmest, held + filled, steady):
                    filled.append(calmest)
    if not held and not filled:
        return sorted((i for i in range(len(frames)) if not blank[i]), key=unrest)[:1]
    return sorted(sorted(filled, key=unrest)[:MAX_FRAMES - len(held)])


def choose_frames(samples: list[tuple[float, bytes]]) -> tuple[list[int], list[int]]:
    """The indices of the held frames and of the filled ones, each ascending.

    ``samples`` are ``(seconds, frame)`` in time order, ``frame`` the bytes of a 128x128 gray
    picture. A held picture is a stretch of two or more samples in which almost nothing
    changes, with what always moves set aside; it gives one frame, near its end, and a picture
    that comes back gives none. Where three minutes or more pass without a new held picture,
    about every three minutes give their calmest frame. A blank picture is never chosen. At
    most ``MAX_FRAMES`` are chosen: the picture held longest of every minute (of a longer stretch in
    a recording of more than ``MAX_FRAMES`` minutes), then the pictures held longest, then the calmest others.
    """
    times = [seconds for seconds, _ in samples]
    frames = [frame for _, frame in samples]
    if not frames:
        return [], []
    # Pictures are made for one comparison at a time: only the raw bytes stay in memory.
    blank = [_is_blank(frame) for frame in frames]
    steps = [changed_blocks(a, b) for a, b in zip(frames, frames[1:])]
    steady = _steady_blocks(steps)
    moved = [_count(step, steady) for step in steps]
    held = _held_frames(times, frames, blank, moved, steady)
    return held, _filled_frames(times, frames, blank, moved, steady, held)


def sheet_paths(folder: Path, frames: int) -> list[Path]:
    """The overview sheets of ``frames`` key frames, in ``folder``: ``sheet-1.jpg`` and so on."""
    return [folder / f"sheet-{k}.jpg" for k in range(1, math.ceil(frames / SHEET_FRAMES) + 1)]


def _write_sheets(folder: Path, pages: list[Page]) -> None:
    """Save the overview sheets of ``pages``, whose frames are in ``folder``, beside the frames."""
    for k, path in enumerate(sheet_paths(folder, len(pages))):
        _write_sheet(path, pages[k * SHEET_FRAMES : (k + 1) * SHEET_FRAMES])


def _write_sheet(path: Path, pages: list[Page]) -> None:
    """Save one overview sheet: the frames of ``pages``, made small."""
    from PIL import Image

    small = []
    for page in pages:
        with Image.open(path.with_name(Path(page.image).name)) as frame:
            frame.thumbnail((_CELL_WIDTH, _CELL_FRAME_HEIGHT))  # never enlarges
            small.append(frame.convert("RGB"))
    _draw_sheet(path, pages, small, _SHEET_COLUMNS, _CELL_WIDTH)


def _draw_sheet(path: Path, pages: list[Page], pictures: list, columns: int, cell_width: int) -> None:
    """Save ``pictures`` row by row, ``columns`` in a row, each under the number and the time (if any) of its page."""
    from PIL import Image, ImageDraw, ImageFont

    row_height = _STRIP_HEIGHT + max(picture.height for picture in pictures)
    rows = math.ceil(len(pages) / columns)
    font = ImageFont.load_default(size=_LABEL_SIZE)
    with Image.new("RGB", (columns * cell_width, rows * row_height), "white") as sheet:
        draw = ImageDraw.Draw(sheet)
        for i, (page, picture) in enumerate(zip(pages, pictures)):
            x, y = i % columns * cell_width, i // columns * row_height
            label = str(page.n) if page.time is None else f"{page.n}    {format_seconds(page.time)}"
            draw.text((x + _LABEL_LEFT, y + _STRIP_HEIGHT // 2), label, fill="black", font=font, anchor="lm")
            sheet.paste(picture, (x, y + _STRIP_HEIGHT))
        sheet.save(path, "JPEG", quality=85)


def read_sheet(unit: Path, numbers: list[int]) -> Path:
    """Save the pictures of the pages ``numbers`` of pages.json, in that order, on one sheet and return its path.

    Every kind of page counts: key frames, photos, slides of a PDF. Each picture is ``_READ_WIDTH`` pixels wide,
    enlarged where it is smaller. An unknown page, or one without a picture that can be read, raises
    ``ValueError``; then nothing is written. A sheet of the same pages is replaced.
    """
    from PIL import Image

    pages = [page_with_picture(unit, n) for n in numbers]
    pictures = []
    for page in pages:
        picture, _ = read_picture(unit, page)
        height = max(1, round(picture.height * _READ_WIDTH / picture.width))
        pictures.append(picture.resize((_READ_WIDTH, height), Image.Resampling.LANCZOS))
    path = UnitPaths(unit).pages.parent / f"read-{'-'.join(f'{n:03d}' for n in numbers)}.jpg"
    _draw_sheet(path, pages, pictures, min(_READ_COLUMNS, len(pages)), _READ_WIDTH)
    return path


def _put_right(folder: Path, partial: Path, old: Path) -> None:
    """Undo what a killed run left: its old folder comes back, or goes; its partial folder goes.

    A leftover that cannot be removed raises ``AcquireError``: with it in the way the swap could
    not be made, or not be undone. The old frames come back first, whatever happens to the rest.
    """
    if old.exists():
        if folder.exists():
            _remove_leftover(old)
        else:
            old.rename(folder)
    if partial.exists():
        _remove_leftover(partial)


def _remove_leftover(folder: Path) -> None:
    try:
        shutil.rmtree(folder)
    except OSError as e:
        raise AcquireError(
            f"could not remove {folder}, left by an earlier run: {e}; "
            "close any program that uses it, or delete it by hand, then run the command again"
        ) from e


def extract_keyframes(video: Path, unit: Path, force: bool = False) -> tuple[list[Page], int, list[int]]:
    """Save the key frames of ``video`` into the unit and write them as its slide pages.

    Returns the pages, the number of candidate frames read, and the page numbers of the filled
    frames, ascending: those that did not hold still (see ``choose_frames``). Page n shows
    ``sources/keyframes/frame-<n:03d>.jpg`` (its ``image`` relative to ``sources/slides/``)
    and carries the second it was taken at; its text stays empty. The overview sheets
    (``sheet_paths``) lie beside the frames. An existing pages.json
    stops the run (``FileExistsError``) unless ``force``, before the video is read. A
    missing video, one with no video stream, or one with no frame to keep raises before
    the unit changes, and so does a folder left by a killed run that cannot be removed. The
    frames and sheets are saved to ``sources/keyframes.partial/`` and swapped in with pages.json at the
    end; any exception up to then, ``KeyboardInterrupt`` and ``SystemExit`` included, leaves
    the old key frames and pages.json as they were.
    source.json is neither read nor written.
    """
    video = Path(video)
    paths = UnitPaths(unit)
    if paths.pages.exists() and not force:
        raise FileExistsError(f"{paths.pages} already exists; rerun with --force to replace it")
    if not video.is_file():
        raise FileNotFoundError(f"{video} does not exist or is not a file")
    stream = next((s for s in media_streams(video) if s.kind == "video" and not s.attached_pic), None)
    if stream is None:
        raise AcquireError(f"{video.name} has no video stream to take key frames from")
    frames = sample_gray_frames(video, stream.index, SAMPLE_SECONDS, _SAMPLE_SIZE)
    if not frames:
        raise AcquireError(f"no frames could be read from {video.name}")
    samples = [(k * SAMPLE_SECONDS, frame) for k, frame in enumerate(frames)]
    held, filled = choose_frames(samples)
    chosen = sorted(held + filled)
    if not chosen:
        raise AcquireError(f"every frame of {video.name} is blank: no key frames to keep")

    folder = paths.keyframes
    partial = folder.with_name("keyframes.partial")
    old = folder.with_name("keyframes.old")
    _put_right(folder, partial, old)
    had_folder = folder.exists()
    temporary = paths.pages.with_name("pages.json.partial")
    pages: list[Page] = []
    try:
        partial.mkdir(parents=True)
        for n, i in enumerate(chosen, start=1):
            seconds, _ = samples[i]
            name = f"frame-{n:03d}.jpg"
            save_frame(video, stream.index, seconds, partial / name)
            pages.append(Page(n, None, "", f"../keyframes/{name}", time=seconds))
        _write_sheets(partial, pages)
        if had_folder:
            folder.rename(old)
        partial.rename(folder)
        write_pages(temporary, pages)
        os.replace(temporary, paths.pages)
    except BaseException:
        # An error, Ctrl+C or a stop signal: put the unit back as it was, then raise again.
        shutil.rmtree(partial, ignore_errors=True)
        if old.exists():  # the old frames were moved aside; whatever is in their place is new
            shutil.rmtree(folder, ignore_errors=True)
            old.rename(folder)
        elif not had_folder:
            shutil.rmtree(folder, ignore_errors=True)
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass
        raise
    shutil.rmtree(old, ignore_errors=True)  # a leftover is removed by the next run
    return pages, len(samples), [n for n, i in enumerate(chosen, start=1) if i in filled]
