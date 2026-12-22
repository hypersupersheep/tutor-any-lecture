"""Key frames of a local video with no slides, as the unit's slide pages.

The video is sampled every ``SAMPLE_SECONDS`` as small gray frames; each is hashed
(``frame_hash``), and ``select_frames`` keeps those that are neither blank nor
near-duplicates and are far enough apart. The kept frames are saved full size to
``sources/keyframes/frame-NNN.jpg`` and become the pages of ``sources/slides/pages.json``,
each with its time, so the note cites them as ``(slide N)``.
"""

from __future__ import annotations

import math
import os
import shutil
from pathlib import Path

from .ffmpeg import media_streams, sample_gray_frames, save_frame
from .slides import Page, write_pages
from .transcript import AcquireError
from .unit import UnitPaths

# A frame whose 32x32 gray pixels span less than this is blank (a black or white screen).
BLANK_RANGE = 16
# Two hashes this many bits apart or fewer show the same picture.
DUPLICATE_BITS = 6
# Kept frames are at least this many seconds apart.
MIN_GAP_SECONDS = 8.0
# At most this many key frames per video.
MAX_FRAMES = 120
# One candidate frame every this many seconds, read at this many pixels a side.
SAMPLE_SECONDS = 2.0
_SAMPLE_SIZE = 64

_PICTURE_SIDE = 128  # choose_frames reads pictures of 128x128 gray pixels
_BLOCK = 8  # and compares them block by block, in blocks of 8x8 pixels: 256 of them
_BLOCKS = (_PICTURE_SIDE // _BLOCK) ** 2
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
# A frame that fills a gap is at least this many seconds from both ends of the gap.
EDGE_SECONDS = 30.0

_SIDE = 32  # the hash reads the frame at 32x32 pixels
_LOW = 8  # and keeps the 8x8 lowest frequencies of its DCT
# _COS[u][x] = cos(pi * (2x + 1) * u / 64), shared by the rows and the columns.
_COS = [[math.cos(math.pi * (2 * x + 1) * u / (2 * _SIDE)) for x in range(_SIDE)] for u in range(_LOW)]


def frame_hash(image) -> int | None:
    """A 64-bit perceptual hash (pHash) of a Pillow image of any size and mode; None when it is blank.

    The image is read as 32x32 gray pixels. Its 8x8 lowest DCT-II coefficients (unnormalised,
    rows first, then columns), in row-major order, are compared with their median: bit 63 is
    the first coefficient, bit 0 the last, each 1 when the coefficient is above the median.
    Size, mild scaling and JPEG noise move few bits; a different picture moves many.
    """
    from PIL import Image

    with image.convert("L") as gray, gray.resize((_SIDE, _SIDE), Image.Resampling.LANCZOS) as small:
        data = small.tobytes()  # getdata() is deprecated; tobytes() is row-major, one byte a pixel
    if max(data) - min(data) < BLANK_RANGE:
        return None
    rows = [data[y * _SIDE:(y + 1) * _SIDE] for y in range(_SIDE)]
    # r[y][u]: the 8 coefficients of each row.
    r = [[sum(p * c for p, c in zip(row, _COS[u])) for u in range(_LOW)] for row in rows]
    values = [
        sum(r[y][u] * _COS[v][y] for y in range(_SIDE))
        for v in range(_LOW)
        for u in range(_LOW)
    ]
    ordered = sorted(values)
    median = (ordered[31] + ordered[32]) / 2
    result = 0
    for value in values:
        result = (result << 1) | (value > median)
    return result


def hamming(a: int, b: int) -> int:
    """The number of bits in which ``a`` and ``b`` differ."""
    return bin(a ^ b).count("1")


def select_frames(candidates) -> list[int]:
    """The indices of the candidates to keep, ascending, from ``(seconds, hash_or_None)`` in time order.

    A candidate is skipped when it is blank (no hash), when it comes less than
    ``MIN_GAP_SECONDS`` after the last kept one, or when it is a near-duplicate of any kept
    one. When more than ``MAX_FRAMES`` survive, ``MAX_FRAMES`` of them are taken evenly,
    the first and the last among them.
    """
    kept: list[int] = []
    hashes: list[int] = []
    last = None
    for i, (seconds, h) in enumerate(candidates):
        if h is None:
            continue
        if last is not None and seconds - last < MIN_GAP_SECONDS:
            continue
        if any(hamming(h, other) <= DUPLICATE_BITS for other in hashes):
            continue
        kept.append(i)
        hashes.append(h)
        last = seconds
    m = len(kept)
    if m > MAX_FRAMES:
        kept = [kept[round(i * (m - 1) / (MAX_FRAMES - 1))] for i in range(MAX_FRAMES)]
    return kept


def changed_blocks(a: bytes, b: bytes) -> bytes:
    """Which of the 256 blocks differ between two 128x128 gray pictures, row by row: 1 changed, 0 not."""
    from PIL import Image, ImageChops

    size = (_PICTURE_SIDE, _PICTURE_SIDE)
    with Image.frombytes("L", size, a) as first, Image.frombytes("L", size, b) as second:
        with ImageChops.difference(first, second) as difference, difference.reduce(_BLOCK) as means:
            return bytes(level >= CHANGED_LEVELS for level in means.tobytes())


def _is_blank(frame: bytes) -> bool:
    """Whether a 128x128 gray picture is nearly one level throughout."""
    from PIL import Image

    with Image.frombytes("L", (_PICTURE_SIDE, _PICTURE_SIDE), frame) as image:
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


def _held_frames(frames: list[bytes], blank: list[bool], moved: list[int], steady: bytes) -> list[int]:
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
    longest = sorted(kept, key=lambda picture: (-picture[1], picture[0]))[:MAX_FRAMES]
    return sorted(frame for frame, _ in longest)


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
    most ``MAX_FRAMES`` are chosen: the pictures held longest first, then the calmest others.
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
    held = _held_frames(frames, blank, moved, steady)
    return held, _filled_frames(times, frames, blank, moved, steady, held)


def _put_right(folder: Path, partial: Path, old: Path) -> None:
    """Undo what a killed run left: its partial folder goes; its old folder comes back, or goes."""
    shutil.rmtree(partial, ignore_errors=True)
    if old.exists():
        if folder.exists():
            shutil.rmtree(old, ignore_errors=True)
        else:
            old.rename(folder)


def extract_keyframes(video: Path, unit: Path, force: bool = False) -> tuple[list[Page], int]:
    """Save the key frames of ``video`` into the unit and write them as its slide pages.

    Returns the pages and the number of candidate frames read. Page n shows
    ``sources/keyframes/frame-<n:03d>.jpg`` (its ``image`` relative to ``sources/slides/``)
    and carries the second it was taken at; its text stays empty. An existing pages.json
    stops the run (``FileExistsError``) unless ``force``, before the video is read. A
    missing video, one with no video stream, or one with no frame to keep raises before
    the unit changes. The frames are saved to ``sources/keyframes.partial/`` and swapped in
    with pages.json at the end; any exception up to then, ``KeyboardInterrupt`` and
    ``SystemExit`` included, leaves the old key frames and pages.json as they were.
    source.json is neither read nor written.
    """
    from PIL import Image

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
    candidates = []
    for k, frame in enumerate(frames):
        with Image.frombytes("L", (_SAMPLE_SIZE, _SAMPLE_SIZE), frame) as image:
            candidates.append((k * SAMPLE_SECONDS, frame_hash(image)))
    kept = select_frames(candidates)
    if not kept:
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
        for n, i in enumerate(kept, start=1):
            seconds = candidates[i][0]
            name = f"frame-{n:03d}.jpg"
            save_frame(video, stream.index, seconds, partial / name)
            pages.append(Page(n, None, "", f"../keyframes/{name}", time=seconds))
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
    return pages, len(candidates)
