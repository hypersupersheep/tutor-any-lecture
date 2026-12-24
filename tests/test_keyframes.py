import itertools
import json
import os
import random
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from tutor_any_lecture import ffmpeg, keyframes
from tutor_any_lecture.cli import main
from tutor_any_lecture.ffmpeg import Stream, sample_gray_frames, save_frame
from tutor_any_lecture.keyframes import (
    MAX_FRAMES,
    SAMPLE_SECONDS,
    changed_blocks,
    choose_frames,
    extract_keyframes,
)
from tutor_any_lecture.slides import load_pages
from tutor_any_lecture.transcript import AcquireError
from tutor_any_lecture.unit import UnitPaths

# ---- F2 to F6: which samples become key frames --------------------------------------


def grid(values):
    # local helper: a 128x128 gray picture of 16x16 flat blocks, given their 256 levels row by row
    return b"".join(
        b"".join(bytes([level]) * 8 for level in values[row * 16:(row + 1) * 16]) * 8 for row in range(16)
    )


def pic(blocks, paper=240, ink=40):
    # local helper: a picture of paper with the blocks named in ``blocks`` (0 to 255) inked
    inked = set(blocks)
    return grid(bytes(ink if block in inked else paper for block in range(256)))


def slide(n):
    # local helper: the 40 inked blocks of slide n
    return sorted(random.Random(1000 + n).sample(range(256), 40))


def unused(n):
    # local helper: the blocks slide n leaves free, ascending
    return [block for block in range(256) if block not in slide(n)]


def moving(n, seed=7):
    # local helper: n pictures in which nearly every block changes from one to the next
    rng = random.Random(seed)
    return [grid(rng.randbytes(256)) for _ in range(n)]


def still(a, b):
    # local helper: three pictures that change too much to be held and far less than moving()
    return [pic(slide(3)), pic(slide(3) + free3[:a]), pic(slide(3) + free3[:b])]


def go(frames):
    # local helper: the choice for frames sampled every 2 s
    return choose_frames([(2.0 * k, frame) for k, frame in enumerate(frames)])


A, B, C = pic(slide(0)), pic(slide(1)), pic(slide(2))
K = bytes(16384)  # a black picture
free, free3 = unused(0), unused(3)


@pytest.fixture
def corner():
    # local fixture: a function that puts random blocks, new ones at each call, over the lower
    # right w x w blocks of a picture, as a small camera picture does
    rng = random.Random(11)

    def cover(frame, w):
        levels = bytearray(frame[row * 8 * 128 + column * 8] for row in range(16) for column in range(16))
        for row in range(16 - w, 16):
            for column in range(16 - w, 16):
                levels[row * 16 + column] = rng.randrange(256)
        return grid(levels)

    return cover


def test_changed_blocks_names_each_block():
    assert changed_blocks(A, A) == bytes(256)
    assert changed_blocks(A, pic(slide(0) + [free[5]])) == bytes(int(block == free[5]) for block in range(256))
    assert changed_blocks(pic([], 200), pic([], 194)) == bytes(256)
    assert changed_blocks(pic([], 200), pic([], 193)) == bytes([1]) * 256


def test_moving_pictures_between_slides_are_left_out():
    frames = [A] * 6 + moving(4, 1) + [B] * 6 + moving(4, 2) + [C] * 6
    assert go(frames) == ([4, 14, 24], [])


@pytest.mark.parametrize("other, held", [
    pytest.param(pic(slide(0), 240 - 6, 40 - 6), [6], id="6 levels"),
    pytest.param(pic(slide(0), 240 - 7, 40 - 7), [2, 6], id="7 levels"),
    pytest.param(pic(slide(0) + free[:7]), [6], id="7 blocks"),
    pytest.param(pic(slide(0) + free[:8]), [2, 6], id="8 blocks"),
])
def test_what_counts_as_a_change(other, held):
    assert go([A] * 4 + [other] * 4) == (held, [])


def test_a_black_start_is_never_kept():
    assert go([K] * 5 + [A] * 10) == ([13], [])
    assert go([K] * 5) == ([], [])


@pytest.mark.parametrize("paper, held", [(139, [13]), (140, [3, 13])])
def test_what_counts_as_blank(paper, held):
    assert go([pic(slide(0), paper, 100)] * 5 + [A] * 10) == (held, [])


def test_a_moving_corner_is_set_aside(corner):
    frames = [corner(frame, 4) for frame in [A] * 8 + [B] * 8 + [C] * 8]
    assert go(frames) == ([6, 14, 22], [])


def test_ten_calm_pairs_are_needed(corner):
    assert go([corner(A, 4) for _ in range(11)]) == ([9], [])
    assert go([corner(A, 4) for _ in range(10)])[0] == []


@pytest.mark.parametrize("n, held", [(64, [10]), (65, [])])
def test_what_counts_as_calm(n, held):
    assert go([A, pic(slide(0) + free[:n])] * 6)[0] == held


@pytest.mark.parametrize("changes, held", [((3, 6, 9), [1, 4]), ((2, 4, 6, 8), [9])])
def test_how_often_is_always(changes, held):
    two = [A, pic(slide(0) + free[:10])]
    frames = [two[sum(change <= k for change in changes) % 2] for k in range(11)]
    assert go(frames) == (held, [])


def test_a_slide_that_builds_up_is_taken_complete():
    assert go([pic(slide(0) + free[:3 * (k // 3)]) for k in range(21)]) == ([19], [])
    assert go([pic(slide(0) + free[:10 * (k // 3)]) for k in range(12)]) == ([1, 4, 7, 10], [])


@pytest.mark.parametrize("again, held", [
    pytest.param(A, [3, 8, 18], id="the same"),
    pytest.param(pic(slide(0) + free[:3]), [3, 8, 18], id="3 blocks"),
    pytest.param(pic(slide(0) + free[:4]), [3, 8, 13, 18], id="4 blocks"),
])
def test_a_slide_that_comes_back_is_kept_once(again, held):
    assert go([A] * 5 + [B] * 5 + [again] * 5 + [C] * 5) == (held, [])


def test_one_long_slide_gives_one_frame():
    assert go([A] * 300) == ([298], [])


def test_a_short_recording():
    assert go([A] * 2 + [B] * 3 + [C] * 4) == ([1, 3, 7], [])
    assert go([]) == ([], [])


def test_writing_on_a_tablet_is_one_picture():
    assert go([pic(slide(0)[:8] + free[:2 * k + 2]) for k in range(60)]) == ([58], [])


def test_the_same_picture_is_judged_without_the_corner(corner):
    frames = [corner(frame, 4) for frame in [A] * 8 + [B] * 8 + [A] * 8]
    assert go(frames) == ([6, 14], [])


@pytest.mark.parametrize("a, b", [(10, 20), (20, 30)])
def test_a_long_gap_gets_its_calmest_picture(a, b):
    frames = [A] * 3 + moving(60, 1) + still(a, b) + moving(60, 2) + [B] * 3
    assert go(frames) == ([1, 127], [64])


def test_a_gap_counts_from_180_seconds():
    assert go([A] * 3 + moving(86, 1) + [B] * 3) == ([1, 90], [])
    assert go([A] * 3 + moving(87, 1) + [B] * 3) == ([1, 91], [58])
    assert go(moving(400)) == ([], [70, 114, 219, 333])


def test_a_filled_frame_is_30_seconds_from_its_neighbours():
    def after(m):
        return go([A] * 3 + moving(m, 1) + still(10, 20) + moving(100, 2) + [B] * 3)[1]

    def before(m):
        return go([A] * 3 + moving(100, 1) + still(10, 20) + moving(m, 2) + [B] * 3)[1]

    assert after(10) == [39]
    assert after(11) == [16]
    assert before(10) == [58]
    assert before(11) == [103]


def test_a_gap_is_never_filled_with_a_blank_picture():
    frames = [A] * 3 + moving(50, 1) + [K] * 5 + moving(50, 2) + [B] * 3
    assert go(frames) == ([1, 109], [30])


def test_a_gap_frame_is_never_a_repeat():
    frames = [A] * 3 + moving(100, 1) + [A] * 100 + moving(20, 2) + [B] * 3
    assert go(frames) == ([1, 224], [])
    frames = moving(60, 1) + still(10, 20) + moving(60, 2) + still(10, 20) + moving(60, 3)
    assert go(frames) == ([], [61])


def test_a_video_without_a_held_picture_gives_one_frame():
    assert go(moving(34)) == ([], [16])
    assert go([K] * 3 + moving(34)) == ([], [19])
    assert go([A]) == ([], [0])


def test_the_longest_120_held_pictures_stay():
    frames, expected = [], []
    for n in range(130):
        if n % 13:
            expected.append(len(frames) + 2)
        frames += [pic(slide(n))] * (4 if n % 13 else 3)
    assert len(expected) == MAX_FRAMES == 120
    assert go(frames) == (expected, [])


def test_every_minute_keeps_its_longest_picture():
    frames = [frame for n in range(150) for frame in [pic(slide(n))] * (4 if n < 130 else 3)]
    held, filled = go(frames)
    assert len(held) == 120 and filled == []
    minutes = {int(2.0 * i // 60) for i in held}
    assert minutes == set(range(20))
    assert held[-3:] == [510, 542, 572]


def test_a_stretch_grows_with_a_long_recording():
    # 8000 s: a stretch is 8000 / 120 = 66.7 s. The pictures at 1136 s and 1160 s share one, 1133.3 to
    # 1200 s, though not one minute: only the longer-held of the two comes before the longest others.
    frames = [frame for n in range(130) for frame in [pic(slide(n))] * 4]
    frames += moving(47, 1) + [pic(slide(200))] * 2 + moving(10, 2) + [pic(slide(201))] * 3 + moving(1, 3)
    frames += [pic(slide(202))] * (4001 - len(frames))
    held, _ = go(frames)
    assert len(held) == 120
    assert held[-2:] == [580, 3999] and 568 not in held


def test_with_120_held_pictures_every_one_stays():
    frames = [frame for n in range(120) for frame in [pic(slide(n))] * (4 if n % 2 else 3)]
    lengths = [4 if n % 2 else 3 for n in range(120)]
    assert go(frames) == ([end - 2 for end in itertools.accumulate(lengths)], [])


def test_filled_frames_get_the_places_left():
    frames = [frame for n in range(118) for frame in [pic(slide(n))] * 3] + moving(400, 5)
    held, filled = go(frames)
    assert held == [3 * n + 1 for n in range(118)]
    assert filled == [488, 638]


# ---- K4 to K6: key frames become the unit's slide pages ---------------------------


def picture(background, boxes, seconds):
    # local helper: a lavfi source of filled boxes (x, y, w, h, colour) on a 320x240 background, 5 fps
    fills = "".join(f",drawbox=x={x}:y={y}:w={w}:h={h}:c={c}:t=fill" for x, y, w, h, c in boxes)
    return f"color=c={background}:s=320x240:r=5:d={seconds}{fills}"


# Slide-like pictures of flat boxes, any two of them different in far more blocks than the
# limits of the choice, whichever ffmpeg build encodes and reads them.
TITLE = (0, 0, 320, 50, "0x142878")
TEXT = ("white", [TITLE, (20, 80, 250, 20, "gray"), (30, 135, 200, 20, "gray"), (20, 170, 230, 20, "gray")])
FIGURE = ("white", [TITLE, (30, 90, 110, 90, "gray"), (170, 70, 130, 130, "0xC83C28")])
# The synthetic lecture, (seconds, kind, background, boxes) in order: the text slide; the same
# slide with a small box (a near-duplicate, held on as one picture with the first); a figure; a
# dark slide; a striped one. Every cut falls at an odd second, between two samples.
SCENES = [
    (13, "distinct", *TEXT),
    (14, "duplicate", TEXT[0], [*TEXT[1], (270, 210, 20, 10, "gray")]),
    (14, "distinct", *FIGURE),
    (14, "distinct", "0x1e1e1e", [(140, 120, 160, 110, "0xe6e6e6"), (10, 10, 100, 60, "0x808080")]),
    (13, "distinct", "0x606060", [(0, 0, 60, 240, "0xf0f0f0"), (200, 0, 40, 240, "black"),
                                  (100, 170, 220, 50, "0xb0b0b0")]),
]
STARTS = list(itertools.accumulate([0, *(seconds for seconds, *_ in SCENES)]))  # the last is the end, 68 s
SPANS = [(STARTS[i], STARTS[i + 1], kind) for i, (_, kind, *_) in enumerate(SCENES)]
GRAPH = "".join(f"{picture(background, boxes, seconds)}[s{i}];"
                for i, (seconds, _, background, boxes) in enumerate(SCENES))
GRAPH += "".join(f"[s{i}]" for i in range(len(SCENES))) + f"concat=n={len(SCENES)}:v=1:a=0[v]"
FRAMES = [f"frame-{n:03d}.jpg" for n in range(1, 5)]
FOLDER = [*FRAMES, "sheet-1.jpg"]  # what the folder of these four frames holds
EXPECTED = [(n, None, "", f"../keyframes/{name}") for n, name in enumerate(FRAMES, start=1)]
CANDIDATES = (34, 35)  # 68 s, one candidate every 2 s
LINK_MESSAGE = (
    "keyframes reads a video file on this computer, not a link: "
    "from a video site the tool takes captions or audio only"
)


def bundled_ffmpeg():
    # local helper: the binary bundled with imageio-ffmpeg, or None when it has none
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError, OSError):
        return None


@pytest.fixture(scope="module", params=["path", "bundled"])
def ffmpeg_build(request):
    # local fixture: each ffmpeg build on this machine in turn, as the binary the package uses
    on_path = shutil.which("ffmpeg")
    if request.param == "path":
        if on_path is None:
            pytest.skip("no ffmpeg on PATH")
        exe = on_path
    else:
        exe = bundled_ffmpeg()
        if exe is None:
            pytest.skip("imageio-ffmpeg has no ffmpeg binary here")
        if on_path is not None and os.path.samefile(on_path, exe):
            pytest.skip("the bundled ffmpeg is the one on PATH")
    patch = pytest.MonkeyPatch()
    patch.setattr(ffmpeg, "ffmpeg_exe", lambda: exe)
    yield exe
    patch.undo()


@pytest.fixture(scope="module")
def lecture_video(tmp_path_factory, ffmpeg_build):
    path = tmp_path_factory.mktemp("video") / "lecture.mkv"
    subprocess.run(
        [ffmpeg_build, "-hide_banner", "-nostdin", "-filter_complex", GRAPH, "-map", "[v]",
         "-c:v", "mpeg4", "-q:v", "2", str(path)],
        check=True, capture_output=True,
    )
    return path


@pytest.fixture
def lecture(tmp_path, ffmpeg_build, lecture_video):
    # local fixture: the encoded video copied beside a fresh unit, in a folder with a space and CJK
    folder = tmp_path / "课程 资料"
    folder.mkdir()
    video = folder / "第1周 lecture.mkv"
    shutil.copyfile(lecture_video, video)
    return video, folder / "第1周"


def make_tone(path):
    # local helper: 2 s of sine from ffmpeg lavfi
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([ffmpeg.ffmpeg_exe(), "-f", "lavfi", "-i", "sine=frequency=440:duration=2", str(path)],
                   check=True, capture_output=True)
    return path


def names(folder):
    # local helper: the file names in a folder, sorted
    return sorted(p.name for p in folder.iterdir())


def page_tuples(pages):
    return [(p.n, p.label, p.text, p.image, p.time) for p in pages]


def held_spans():
    # local helper: (start, end) of each picture that holds still: a distinct scene together with
    # the near-duplicate that follows it
    spans = []
    for start, end, kind in SPANS:
        if kind == "distinct":
            spans.append((start, end))
        else:
            spans[-1] = (spans[-1][0], end)
    return spans


def assert_one_page_per_scene(pages):
    # local helper: one page for each picture that holds still, in order, taken near its end;
    # which source frame an ffmpeg build puts at a 2 s sample does not matter
    assert [(p.n, p.label, p.text, p.image) for p in pages] == EXPECTED
    spans = held_spans()
    assert len(pages) == len(spans)
    for page, (_, end) in zip(pages, spans):
        assert end - 3 * SAMPLE_SECONDS <= page.time < end


def sampled_frames(video, index):
    # local helper: the 128x128 gray frames the package samples, in time order
    return sample_gray_frames(video, index, SAMPLE_SECONDS, 128)


def saved_frame(unit, page):
    # local helper: the saved JPEG of a page as a 128x128 gray frame
    with Image.open(unit / "sources" / "slides" / page.image) as saved, saved.convert("L") as gray:
        with gray.resize((128, 128), Image.Resampling.BOX) as small:
            return small.tobytes()


def distance(a, b):
    # local helper: the number of blocks in which two frames differ
    return sum(changed_blocks(a, b))


def scene_margins(video):
    # local helper: for the ffmpeg build in use, the most blocks changed between two samples of
    # one scene, the most between the first scene and its near-duplicate, and the fewest between
    # two distinct scenes
    by_scene = [[] for _ in SCENES]
    for k, frame in enumerate(sampled_frames(video, 0)):
        for i, (start, end, _) in enumerate(SPANS):
            if start <= k * SAMPLE_SECONDS < end:
                by_scene[i].append(frame)
    assert all(by_scene), "every scene has a sample"
    distinct = [i for i, (_, _, kind) in enumerate(SPANS) if kind == "distinct"]
    duplicates = [i for i, (_, _, kind) in enumerate(SPANS) if kind == "duplicate"]
    return {
        "same": max(distance(a, b) for frames in by_scene for a in frames for b in frames),
        "duplicate": max(distance(a, b) for i in duplicates for a in by_scene[0] for b in by_scene[i]),
        "distinct": min(distance(a, b) for i, j in itertools.combinations(distinct, 2)
                        for a in by_scene[i] for b in by_scene[j]),
    }


def assert_nothing_written(unit):
    sources = unit / "sources"
    assert not UnitPaths(unit).pages.exists()
    assert not (sources / "keyframes").exists()
    assert not (sources / "keyframes.partial").exists()


def failing_on_second_call(error):
    # local helper: the real save_frame, except that its second call raises ``error``
    real = keyframes.save_frame
    calls = []

    def save(*args, **kwargs):
        calls.append(args)
        if len(calls) == 2:
            raise error
        return real(*args, **kwargs)

    return save


# Gray videos whose level tells the time. moving: 5 pictures a second, 10 levels brighter every
# second. sparse: one picture every 7 s, as a screen recording that stores only changes, 21 levels
# brighter each. LEVEL gives the level on screen at 2 s sample k.
MOVING = "color=c=black:s=64x64:r=5:d=20,format=gray,geq=lum='40+10*T'"
SPARSE = "color=c=black:s=64x64:r=1:d=60,format=gray,geq=lum='40+3*T',select='not(mod(n,7))'"


@pytest.mark.parametrize("graph, count, level", [
    pytest.param(MOVING, 10, lambda k: 40 + 20 * k, id="moving"),
    pytest.param(SPARSE, 29, lambda k: 40 + 21 * (2 * k // 7), id="sparse"),
])
def test_a_saved_frame_is_the_sampled_picture(tmp_path, ffmpeg_build, graph, count, level):
    folder = tmp_path / "课程 资料"
    folder.mkdir()
    video = folder / "第1周 levels.mkv"
    subprocess.run(
        [ffmpeg_build, "-hide_banner", "-nostdin", "-f", "lavfi", "-i", graph,
         "-c:v", "mpeg4", "-q:v", "2", str(video)],
        check=True, capture_output=True,
    )
    samples = sample_gray_frames(video, 0, 2.0)
    assert len(samples) >= count  # the last picture is on screen for at least this many samples
    middle = 32 * 64 + 32
    for k, sample in enumerate(samples):
        assert abs(sample[middle] - level(k)) <= 3, f"sample {k}"
        saved = folder / f"saved-{k}.jpg"
        save_frame(video, 0, 2.0 * k, saved)
        with Image.open(saved) as image, image.convert("L") as gray:
            assert abs(gray.getpixel((32, 32)) - sample[middle]) <= 3, f"frame saved at {2 * k} s"


# Two pictures, dark on the left and from 28 s on dark at the top; one is stored every 7 s, the
# last at 56 s of 63.
TWO_PICTURES = (
    "color=c=black:s=64x64:r=1:d=63,format=gray,"
    "geq=lum='if(lt(if(lt(T,28),X,Y),32),40,220)',select='not(mod(n,7))'"
)


def test_the_end_of_a_sparse_avi_is_saved(tmp_path, ffmpeg_build, capsys):
    video = tmp_path / "sparse.avi"
    subprocess.run(
        [ffmpeg_build, "-hide_banner", "-nostdin", "-f", "lavfi", "-i", TWO_PICTURES,
         "-c:v", "mjpeg", "-q:v", "2", str(video)],
        check=True, capture_output=True,
    )
    samples = sample_gray_frames(video, 0, 2.0)
    # Two points that are dark and light in the second picture, light and dark in the first.
    levels = {(48, 16): 40, (16, 48): 220}
    for seconds in (60, 62):
        saved = tmp_path / f"saved-{seconds}.jpg"
        save_frame(video, 0, float(seconds), saved)
        with Image.open(saved) as image, image.convert("L") as gray:
            for (x, y), level in levels.items():
                sampled = samples[seconds // 2][y * 64 + x]
                assert abs(sampled - level) <= 3, f"sample at {seconds} s"
                assert abs(gray.getpixel((x, y)) - sampled) <= 3, f"frame saved at {seconds} s"

    assert main(["keyframes", "--video", str(video), "--unit", str(tmp_path / "unit")]) == 0
    out = json.loads(capsys.readouterr().out)
    assert (out["frames"], out["held"], out["filled"]) == (2, 2, [])


def test_synthetic_scenes_keep_their_margins(ffmpeg_build, lecture_video):
    margins = scene_margins(lecture_video)
    # A picture is held while at most 7 of the 256 blocks change.
    assert margins["same"] <= 1
    assert margins["duplicate"] <= 4
    assert margins["distinct"] >= 32


def test_keyframes_of_a_synthetic_lecture(ffmpeg_build, lecture):
    video, unit = lecture
    pages, candidates, filled = extract_keyframes(video, unit)
    assert_one_page_per_scene(pages)
    assert filled == []
    assert page_tuples(load_pages(unit)) == page_tuples(pages)
    raw = json.loads(UnitPaths(unit).pages.read_text(encoding="utf-8"))
    assert [set(entry) for entry in raw] == [{"n", "label", "text", "image", "time"}] * 4
    assert candidates in CANDIDATES
    folder = unit / "sources" / "keyframes"
    assert names(folder) == FOLDER
    for name in FRAMES:
        with Image.open(folder / name) as image:
            assert (image.format, image.size) == ("JPEG", (320, 240))
    assert not (unit / "sources" / "source.json").exists()


def coloured_run(monkeypatch, folder, count):
    # local helper: a run that keeps ``count`` frames, page n a flat colour at 130n s, 640x360 and
    # page 30 360x640; without ffmpeg, so what a test asserts is the sheets alone
    folder.mkdir()
    video = folder / "第1周 lecture.mkv"
    video.write_bytes(b"")

    def save(path, index, seconds, dst):
        n = round(seconds / 130)
        size = (360, 640) if n == 30 else (640, 360)
        Image.new("RGB", size, (8 * n, 100, 250 - 8 * n)).save(dst, quality=95)

    monkeypatch.setattr(keyframes, "media_streams", lambda path: [Stream(0, "video", "h264", None, False)])
    monkeypatch.setattr(keyframes, "sample_gray_frames", lambda *args: [b""] * (65 * count + 1))
    monkeypatch.setattr(keyframes, "choose_frames", lambda samples: ([65 * n for n in range(1, count + 1)], []))
    monkeypatch.setattr(keyframes, "save_frame", save)
    return video, folder / "第1周"


def test_overview_sheets_show_every_frame(tmp_path, monkeypatch):
    video, unit = coloured_run(monkeypatch, tmp_path / "课程 资料", 30)
    pages, _, _ = extract_keyframes(video, unit)
    assert [page.time for page in pages] == [130 * n for n in range(1, 31)]
    folder = unit / "sources" / "keyframes"
    assert [name for name in names(folder) if name.startswith("sheet")] == ["sheet-1.jpg", "sheet-2.jpg"]
    with Image.open(folder / "sheet-1.jpg") as first, Image.open(folder / "sheet-2.jpg") as second:
        assert (first.format, first.size) == ("JPEG", (2400, 1020))
        assert (second.format, second.size) == ("JPEG", (2400, 330))

        def near(sheet, at, n):
            return all(abs(a - b) <= 4 for a, b in zip(sheet.getpixel(at), (8 * n, 100, 250 - 8 * n)))

        for n in (1, 2, 3):
            assert near(first, (400 * (n - 1) + 200, 255 // 2), n), n
        left = 5 * 400  # page 30 is the sixth of its row
        assert near(second, (left + 84, 180), 30)
        assert second.getpixel((left + 300, 180)) == (255, 255, 255)
        for n in range(1, 31):
            sheet, k = (first, n - 1) if n <= 24 else (second, n - 25)
            x, y = 400 * (k % 6), 255 * (k // 6)
            with sheet.crop((x, y, x + 400, y + 30)) as strip, strip.convert("L") as gray:
                assert gray.getextrema()[0] < 60, n
            assert near(sheet, (x + 60, y + 34), n), f"the label covers page {n}"


def test_a_sheet_shows_a_small_frame_as_it_is(tmp_path, monkeypatch):
    video, unit = coloured_run(monkeypatch, tmp_path / "课程 资料", 1)
    monkeypatch.setattr(keyframes, "save_frame",
                        lambda path, index, seconds, dst: Image.new("RGB", (320, 240), "gray").save(dst))
    extract_keyframes(video, unit)
    with Image.open(unit / "sources" / "keyframes" / "sheet-1.jpg") as sheet:
        assert sheet.size == (2400, 270)
        assert sheet.getpixel((310, 150))[0] < 140 and sheet.getpixel((330, 150))[0] > 250


def test_24_frames_fill_one_sheet(tmp_path, monkeypatch):
    video, unit = coloured_run(monkeypatch, tmp_path / "课程 资料", 24)
    extract_keyframes(video, unit)
    folder = unit / "sources" / "keyframes"
    assert [name for name in names(folder) if name.startswith("sheet")] == ["sheet-1.jpg"]


def test_a_run_that_fails_at_a_sheet_changes_nothing(tmp_path, monkeypatch):
    video, unit = coloured_run(monkeypatch, tmp_path / "课程 资料", 30)
    extract_keyframes(video, unit)
    folder = unit / "sources" / "keyframes"
    before = {p.relative_to(unit): p.read_bytes() for p in unit.rglob("*") if p.is_file()}
    real = Image.Image.save

    def save(image, dst, *args, **kwargs):
        if Path(dst).name == "sheet-2.jpg":
            raise OSError("No space left on device")
        return real(image, dst, *args, **kwargs)

    monkeypatch.setattr(Image.Image, "save", save)
    with pytest.raises(OSError):
        extract_keyframes(video, unit, force=True)
    assert {p.relative_to(unit): p.read_bytes() for p in unit.rglob("*") if p.is_file()} == before
    assert leftovers(unit) == []

    # The next run, of fewer frames, replaces the frames and both sheets.
    monkeypatch.setattr(Image.Image, "save", real)
    monkeypatch.setattr(keyframes, "choose_frames", lambda samples: ([65], []))
    extract_keyframes(video, unit, force=True)
    assert names(folder) == ["frame-001.jpg", "sheet-1.jpg"]


def test_keyframe_times_follow_the_file_when_the_video_starts_late(tmp_path, ffmpeg_build):
    # 30 s of audio, and a video track that starts 6 s later: the text slide from 6 s on the
    # file's timeline, the figure from 15 s. Frame k must be the picture at k * 2 s of the file,
    # not of the video track, or the times (and the saved frames) would run 6 s early. The
    # samples before 6 s repeat the first picture, so on the sampled timeline the text slide
    # starts at 0 s; the figure's page must come from 15 s on, not from 9 s.
    folder = tmp_path / "课程 资料"
    folder.mkdir()
    video = folder / "第1周 lecture.mkv"
    subprocess.run(
        [ffmpeg_build, "-hide_banner", "-nostdin",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=30",
         "-itsoffset", "6", "-f", "lavfi",
         "-i", f"{picture(*TEXT, 9)}[a];{picture(*FIGURE, 9)}[b];[a][b]concat=n=2:v=1:a=0",
         "-map", "0:a", "-map", "1:v", "-c:a", "flac", "-c:v", "mpeg4", "-q:v", "2", str(video)],
        check=True, capture_output=True,
    )
    unit = folder / "第1周"
    pages, candidates, filled = extract_keyframes(video, unit)
    assert filled == []
    spans = ((9, 15), (18, 24))  # near the end of each picture
    assert len(pages) == len(spans)
    for page, (start, end) in zip(pages, spans):
        assert start <= page.time < end
    assert candidates in (12, 13)  # 0 s to the end of the video at 24 s, every 2 s

    # Each saved frame shows the picture sampled for its time, and not the other page's.
    sampled = sampled_frames(video, 1)
    for page, other in zip(pages, reversed(pages)):
        saved = saved_frame(unit, page)
        assert distance(saved, sampled[round(page.time / SAMPLE_SECONDS)]) <= 1
        assert distance(saved, sampled[round(other.time / SAMPLE_SECONDS)]) >= 32


def test_each_saved_frame_shows_its_scene(ffmpeg_build, lecture):
    video, unit = lecture
    pages, _, _ = extract_keyframes(video, unit)
    sampled = sampled_frames(video, 0)
    assert len(pages) == 4
    for page in pages:
        assert distance(saved_frame(unit, page), sampled[round(page.time / SAMPLE_SECONDS)]) <= 1


def test_keyframes_of_a_camera_recording(ffmpeg_build, lecture, monkeypatch, capsys):
    video, unit = lecture

    def run(frames, folder):
        monkeypatch.setattr(keyframes, "sample_gray_frames", lambda *args, **kwargs: frames)
        assert main(["keyframes", "--video", str(video), "--unit", str(folder)]) == 0
        out = json.loads(capsys.readouterr().out)
        assert list(out) == ["status", "frames", "candidates", "held", "filled", "sheets", "path"]
        return out, load_pages(folder)

    # Nothing holds still: the calmest picture of the whole video, saved from the video itself.
    out, pages = run(moving(34), unit)
    assert (out["frames"], out["candidates"], out["held"], out["filled"]) == (1, 34, 0, [1])
    assert [page.time for page in pages] == [32]
    assert names(unit / "sources" / "keyframes") == [*FRAMES[:1], "sheet-1.jpg"]

    # A long gap between two slides. The samples last longer than the video: nothing is read from it.
    monkeypatch.setattr(keyframes, "save_frame",
                        lambda path, index, seconds, dst: Image.new("RGB", (64, 48), "gray").save(dst))
    second = unit.parent / "第2周"
    out, pages = run([A] * 3 + moving(60, 1) + still(10, 20) + moving(60, 2) + [B] * 3, second)
    assert (out["frames"], out["candidates"], out["held"], out["filled"]) == (3, 129, 2, [2])
    assert [page.time for page in pages] == [2, 128, 254]
    assert names(second / "sources" / "keyframes") == [*FRAMES[:3], "sheet-1.jpg"]


def test_keyframes_errors_name_the_video(ffmpeg_build, lecture, monkeypatch):
    video, unit = lecture
    monkeypatch.setattr(keyframes, "media_streams", lambda path: [
        Stream(0, "video", "mjpeg", None, True), Stream(1, "audio", "aac", None, False),
    ])
    with pytest.raises(AcquireError) as e:
        extract_keyframes(video, unit)
    assert str(e.value) == "第1周 lecture.mkv has no video stream to take key frames from"
    assert_nothing_written(unit)

    monkeypatch.undo()
    monkeypatch.setattr(keyframes, "sample_gray_frames", lambda *args, **kwargs: [])
    with pytest.raises(AcquireError) as e:
        extract_keyframes(video, unit)
    assert str(e.value) == "no frames could be read from 第1周 lecture.mkv"
    assert_nothing_written(unit)

    monkeypatch.setattr(keyframes, "sample_gray_frames", lambda *args, **kwargs: [bytes(16384)] * 3)
    with pytest.raises(AcquireError) as e:
        extract_keyframes(video, unit)
    assert str(e.value) == "every frame of 第1周 lecture.mkv is blank: no key frames to keep"
    assert_nothing_written(unit)


def test_unit_paths_name_the_keyframes_folder(tmp_path):
    assert UnitPaths(tmp_path).keyframes == tmp_path / "sources" / "keyframes"


def test_keyframes_replace_only_with_force(ffmpeg_build, lecture):
    video, unit = lecture
    extract_keyframes(video, unit)
    pages_json = UnitPaths(unit).pages
    before = pages_json.read_bytes()
    with pytest.raises(FileExistsError):
        extract_keyframes(video, unit)
    assert pages_json.read_bytes() == before

    folder = unit / "sources" / "keyframes"
    (folder / "frame-099.jpg").write_bytes(b"stray")
    pages, _, _ = extract_keyframes(video, unit, force=True)
    assert_one_page_per_scene(pages)
    assert names(folder) == FOLDER

    partial = unit / "sources" / "keyframes.partial"
    partial.mkdir()
    (partial / "x.jpg").write_bytes(b"stray")
    extract_keyframes(video, unit, force=True)
    assert not partial.exists()
    assert names(folder) == FOLDER


def test_a_failed_run_changes_nothing(ffmpeg_build, lecture, monkeypatch):
    video, unit = lecture
    pages, _, _ = extract_keyframes(video, unit)
    assert_one_page_per_scene(pages)
    pages_json = UnitPaths(unit).pages
    folder = unit / "sources" / "keyframes"
    before = pages_json.read_bytes()
    for error in (AcquireError("boom"), KeyboardInterrupt()):
        monkeypatch.setattr(keyframes, "save_frame", failing_on_second_call(error))
        with pytest.raises(type(error)):
            extract_keyframes(video, unit, force=True)
        assert pages_json.read_bytes() == before
        assert names(folder) == FOLDER
        assert not (unit / "sources" / "keyframes.partial").exists()
        assert not (unit / "sources" / "keyframes.old").exists()
        monkeypatch.undo()

    # A fresh unit: the failure leaves no pages and no key frames.
    fresh = unit.parent / "第2周"
    monkeypatch.setattr(keyframes, "save_frame", failing_on_second_call(AcquireError("boom")))
    with pytest.raises(AcquireError):
        extract_keyframes(video, fresh)
    assert_nothing_written(fresh)
    assert not (fresh / "sources" / "keyframes.old").exists()


def break_the_swap(monkeypatch, step, error):
    # local helper: ``step`` of the swap raises ``error``; everything else works
    def fail(*args, **kwargs):
        raise error

    if step == "rename":
        real = Path.rename

        def rename(self, target):
            if self.name == "keyframes.partial":
                raise error
            return real(self, target)

        monkeypatch.setattr(Path, "rename", rename)
    elif step == "write_pages":
        monkeypatch.setattr(keyframes, "write_pages", fail)
    else:
        monkeypatch.setattr(keyframes.os, "replace", fail)


def leftovers(unit):
    # local helper: what a run may leave behind, anywhere in the unit
    return sorted(p.name for p in unit.rglob("*") if p.name.endswith(".partial") or p.name == "keyframes.old")


@pytest.mark.parametrize("error", [OSError("boom"), KeyboardInterrupt()], ids=["OSError", "KeyboardInterrupt"])
@pytest.mark.parametrize("step", ["rename", "write_pages", "replace"])
def test_a_failure_during_the_swap_changes_nothing(ffmpeg_build, lecture, monkeypatch, step, error):
    video, unit = lecture
    extract_keyframes(video, unit)
    folder, pages_json = UnitPaths(unit).keyframes, UnitPaths(unit).pages
    (folder / "frame-001.jpg").write_bytes(b"mine")
    frames = {p.name: p.read_bytes() for p in folder.iterdir()}
    before = pages_json.read_bytes()
    break_the_swap(monkeypatch, step, error)
    with pytest.raises(type(error)):
        extract_keyframes(video, unit, force=True)
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == frames
    assert frames["frame-001.jpg"] == b"mine"
    assert pages_json.read_bytes() == before
    assert leftovers(unit) == []

    fresh = unit.parent / "第2周"
    with pytest.raises(type(error)):
        extract_keyframes(video, fresh)
    assert_nothing_written(fresh)
    assert leftovers(fresh) == []


def test_frames_a_killed_run_moved_aside_come_back(ffmpeg_build, lecture, monkeypatch):
    video, unit = lecture
    extract_keyframes(video, unit)
    folder = UnitPaths(unit).keyframes
    (folder / "frame-001.jpg").write_bytes(b"mine")
    folder.rename(folder.with_name("keyframes.old"))
    folder.with_name("keyframes.partial").mkdir()
    before = UnitPaths(unit).pages.read_bytes()
    monkeypatch.setattr(keyframes, "save_frame", failing_on_second_call(AcquireError("boom")))
    with pytest.raises(AcquireError):
        extract_keyframes(video, unit, force=True)
    assert names(folder) == FOLDER and (folder / "frame-001.jpg").read_bytes() == b"mine"
    assert UnitPaths(unit).pages.read_bytes() == before
    assert leftovers(unit) == []


@pytest.mark.parametrize("leftover, moved_aside", [
    ("keyframes.partial", False), ("keyframes.partial", True), ("keyframes.old", False),
], ids=["partial", "partial-and-frames-moved-aside", "old"])
def test_a_leftover_that_cannot_be_removed_stops_the_run(
    ffmpeg_build, lecture, monkeypatch, capsys, leftover, moved_aside
):
    video, unit = lecture
    extract_keyframes(video, unit)
    folder = UnitPaths(unit).keyframes
    (folder / "frame-001.jpg").write_bytes(b"mine")
    frames = {p.name: p.read_bytes() for p in folder.iterdir()}
    before = UnitPaths(unit).pages.read_bytes()
    stuck = folder.with_name(leftover)
    stuck.mkdir()
    (stuck / "frame-001.jpg").write_bytes(b"held open")
    if moved_aside:
        folder.rename(folder.with_name("keyframes.old"))

    def rmtree(path, ignore_errors=False, **kwargs):
        # As on Windows, where another program holds a file of the folder open.
        if not ignore_errors:
            raise PermissionError(13, "Permission denied", "frame-001.jpg")

    saved = []
    monkeypatch.setattr(keyframes.shutil, "rmtree", rmtree)
    monkeypatch.setattr(keyframes, "save_frame", lambda *args: saved.append(args))
    assert main(["keyframes", "--video", str(video), "--unit", str(unit), "--force"]) == 1
    captured = capsys.readouterr()
    assert captured.err == "" and len(captured.out.splitlines()) == 1
    out = json.loads(captured.out)
    assert out["status"] == "error" and str(stuck) in out["message"]
    assert saved == []
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == frames
    assert UnitPaths(unit).pages.read_bytes() == before


def test_cli_keyframes_prints_the_pages_path(ffmpeg_build, lecture, capsys):
    video, unit = lecture
    argv = ["keyframes", "--video", str(video), "--unit", str(unit)]
    assert main(argv) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    out = json.loads(lines[0])
    path = unit / "sources" / "slides" / "pages.json"
    assert out["status"] == "ok" and out["frames"] == 4 and out["candidates"] in CANDIDATES
    assert out["held"] == 4 and out["filled"] == []
    assert out["path"] == str(path)
    assert out["sheets"] == [str(unit / "sources" / "keyframes" / "sheet-1.jpg")]
    assert Path(out["sheets"][0]).is_file()
    assert_one_page_per_scene(load_pages(unit))
    assert Path(out["path"]).is_absolute() and Path(out["path"]).is_file()

    assert main(argv) == 3
    captured = capsys.readouterr()
    assert captured.out == ""
    err = captured.err.splitlines()
    assert len(err) == 1 and err[0].endswith("rerun with --force to replace it")

    assert main([*argv, "--force"]) == 0
    assert json.loads(capsys.readouterr().out)["frames"] == 4


@pytest.mark.parametrize("link", ["https://www.youtube.com/watch?v=abc", "HTTP://video.example/lecture.mp4"])
def test_cli_keyframes_refuses_a_link(tmp_path, capsys, link):
    unit = tmp_path / "unit"
    assert main(["keyframes", "--video", link, "--unit", str(unit)]) == 1
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {"status": "error", "message": LINK_MESSAGE}
    assert len(captured.out.splitlines()) == 1
    assert captured.err == ""
    assert not unit.exists()


def test_cli_keyframes_input_errors_are_json_objects(tmp_path, capsys, ffmpeg_build):
    folder = tmp_path / "课程 资料"
    unit = folder / "第1周"
    missing = folder / "nope.mp4"
    tone = make_tone(folder / "tone.wav")

    def run(video):
        assert main(["keyframes", "--video", str(video), "--unit", str(unit)]) == 1
        captured = capsys.readouterr()
        assert captured.err == "" and len(captured.out.splitlines()) == 1
        out = json.loads(captured.out)
        assert out["status"] == "error"
        return out["message"]

    assert run(missing) == f"{missing.absolute()} does not exist or is not a file"
    assert run(tone) == "tone.wav has no video stream to take key frames from"
    assert run("C:\\x\\lecture.mp4").endswith("does not exist or is not a file")


# ---- K8: the documents ------------------------------------------------------------

ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = ROOT / "skills" / "tutor-any-lecture"


def read(path):
    return path.read_text(encoding="utf-8")


def test_documents_name_keyframes():
    local = read(SKILL_DIR / "references" / "adapters" / "local.md")
    assert "tutor-any-lecture keyframes --video F --unit DIR" in local
    assert "slides text" in local
    assert "keyframes --video F --unit DIR" in read(SKILL_DIR / "SKILL.md")
    assert "`keyframes`" in read(SKILL_DIR / "references" / "commands.md")
    assert "sources/keyframes/" in read(SKILL_DIR / "references" / "output-targets" / "markdown.md")
    stale = [p.relative_to(ROOT).as_posix() for p in sorted((ROOT / "skills").rglob("*.md"))
             if "keyframes-deferred" in read(p)]
    assert stale == []


def test_documents_say_what_keyframes_keeps():
    references = SKILL_DIR / "references"
    local = read(references / "adapters" / "local.md")
    for phrase in (
        "keeps the pictures that hold still",
        "it adds the calmest picture of about every three minutes",
        "At most 120 frames are kept, the held ones first, and of these the one held longest of every minute",
        "and overview sheets show 24 frames each, under their page number and time, as "
        "`sources/keyframes/sheet-1.jpg` and so on",
        '"held": H, "filled": […], "sheets": […], "path": …',
        "open the sheets first",
        "the last frames before it is wiped, pushed away or left",
        "A frame in `filled` may show only the lecturer",
        "Give the pages you use their text with `slides text`",
        "Cite a frame by its time, `(32:04)`, not as (slide N)",
        "The gate looks for quotations in the text of the frames around it",
        "Unused frames need no mention",
        "Without the vision check, leave the text empty",
    ):
        assert phrase in local, phrase
    for phrase in (
        "drops blank frames and near-duplicates",
        "at least 8 seconds apart",
        "Otherwise leave the text empty",
        "open every frame, one by one",
        "Cite frame N as (slide N)",
        "list the frames you do not use",
    ):
        assert phrase not in local, phrase
    commands = read(references / "commands.md")
    assert "`frames`, `candidates`, `held` and `filled`, and `sheets`, the paths of the overview sheets" in commands
    assert "runs where `slides` would: see [local](references/adapters/local.md), step 3" in read(
        SKILL_DIR / "SKILL.md"
    )

    gate = read(references / "gate.md")

    def line(start):
        (found,) = [line for line in gate.splitlines() if line.startswith(start)]
        return found

    assert "`slide 8 is a key frame: cite its time, 6:18, which the learner can open`" in line("| `citations` |")
    assert "a key frame is never asked for" in line("| `coverage` |")
    assert "the pages with a `time` that were in the picture" in line("**It is held against its own citation**")
    assert "photos without text, and the pages of a PDF in `words_in_picture`" in read(
        references / "adapters" / "photos.md")
    assert "key frames show the board and the screen: cite what stands there by its time" in read(references / "writing.md")
    assert "`frame-001.jpg` onward, and overview sheets, `sheet-1.jpg` onward" in read(
        references / "output-targets" / "markdown.md")
    documents = {path: read(path) for path in (ROOT / "skills").rglob("*.md")}
    assert [path.name for path, text in documents.items() if "photos and key frames" in text] == []
