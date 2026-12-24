"""slides sheet: one to four pages side by side, large enough to read a board from."""

import json
from pathlib import Path

import pytest
from PIL import Image

from fixtures.make_pdf import make_pdf
from tutor_any_lecture import cli
from tutor_any_lecture.cli import main
from tutor_any_lecture.unit import UnitPaths

SKILL = Path("skills/tutor-any-lecture")
RED, GREEN, BLUE, GRAY = (200, 30, 30), (30, 160, 60), (30, 60, 200), (120, 120, 120)
STRIP = 30


# ---- local helpers ----

def unit_with(tmp_path, *pages):
    """A unit whose pages are (image as pages.json names it or None, its size, its colour, its time or None)."""
    unit = tmp_path / "课程 资料" / "第1周"
    slides = UnitPaths(unit).pages.parent
    slides.mkdir(parents=True)
    entries = []
    for n, (name, size, colour, time) in enumerate(pages, start=1):
        entries.append({"n": n, "label": None, "text": "", "image": name, **({} if time is None else {"time": time})})
        if name is not None:
            (slides / name).parent.mkdir(exist_ok=True)
            Image.new("RGB", size, colour).save(slides / name)
    UnitPaths(unit).pages.write_text(json.dumps(entries) + "\n", encoding="utf-8", newline="\n")
    return unit


def sheet(unit, capsys, pages):
    """(exit code, stdout, stderr) of one ``slides sheet``."""
    try:
        code = main(["slides", "sheet", "--unit", str(unit), "--pages", pages])
    except SystemExit as e:
        code = e.code
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def is_near(colour, other):
    return all(abs(a - b) <= 8 for a, b in zip(colour, other))


def has_label(picture, x, y):
    """Whether something dark stands in the strip that begins at (x, y)."""
    return min(picture.crop((x, y, x + 400, y + STRIP)).convert("L").tobytes()) < 100


@pytest.fixture
def unit(tmp_path):
    """Two key frames, a photo and a slide page, of three sizes; the last page has no picture."""
    return unit_with(
        tmp_path, ("../keyframes/frame-001.jpg", (640, 360), RED, 130.0),
        ("../keyframes/frame-002.jpg", (1920, 1080), GREEN, 3725.0), ("photo-003.jpg", (3000, 4000), BLUE, None),
        ("page-004.png", (960, 720), GRAY, None), (None, None, None, None))


# ---- the sheet ----

def test_four_pages_stand_two_in_a_row(unit, capsys):
    before = UnitPaths(unit).pages.read_bytes()
    code, out, err = sheet(unit, capsys, "1,2,4,3")
    target = UnitPaths(unit).pages.parent / "read-001-002-004-003.jpg"
    assert (code, err) == (0, "") and json.loads(out) == {"path": str(target)}
    with Image.open(target) as picture:
        assert picture.format == "JPEG"
        row = STRIP + 1280  # the photo, 960 wide, is the tallest
        assert picture.size == (1920, 2 * row)
        for (x, y), colour, height in (((0, 0), RED, 540), ((960, 0), GREEN, 540), ((0, row), GRAY, 720),
                                       ((960, row), BLUE, 1280)):
            assert has_label(picture, x, y)
            assert is_near(picture.getpixel((x + 10, y + STRIP + 10)), colour)
            assert is_near(picture.getpixel((x + 950, y + STRIP + height - 10)), colour)  # enlarged or made smaller
    assert UnitPaths(unit).pages.read_bytes() == before


def test_one_page_fills_the_width_and_is_written_again(unit, capsys):
    for _ in range(2):
        code, out, _ = sheet(unit, capsys, "1")
        assert code == 0
        with Image.open(json.loads(out)["path"]) as picture:
            assert picture.size == (960, STRIP + 540)


def test_the_label_is_the_one_of_the_overview_sheets(unit, capsys, monkeypatch):
    from PIL import ImageDraw

    said = []
    draw = ImageDraw.ImageDraw.text
    monkeypatch.setattr(ImageDraw.ImageDraw, "text",
                        lambda self, at, text, *args, **more: (said.append(text), draw(self, at, text, *args, **more)))
    assert sheet(unit, capsys, "2,3")[0] == 0
    assert said == ["2    1:02:05", "3"]


# ---- what it refuses ----

@pytest.mark.parametrize("pages, message", [
    ("1,9", "pages.json has no page 9"),
    ("0", "pages.json has no page 0"),
    ("5,1", "page 5 has no picture: run slides --pdf F --unit DIR again, or ask for a PDF export of a .pptx deck"),
    ("4", "page 4: its picture page-004.png is missing or cannot be read; run the slides command that made it again"),
])
def test_a_page_that_cannot_be_shown(unit, capsys, pages, message):
    (UnitPaths(unit).pages.parent / "page-004.png").write_bytes(b"no picture")
    code, out, err = sheet(unit, capsys, pages)
    assert (code, err) == (1, "") and json.loads(out) == {"status": "error", "message": message}
    assert not list(UnitPaths(unit).pages.parent.glob("read-*"))


@pytest.mark.parametrize("pages", ["1,2,3,4,5", "1,1", "", "1,", "1-3", "one", "1.5", "9" * 5000])
def test_pages_that_are_no_list_of_one_to_four_are_usage(unit, capsys, pages):
    code, out, err = sheet(unit, capsys, pages)
    assert (code, out) == (2, "")
    assert "--pages takes one to four page numbers with commas between them, such as 30,34,38,42" in err


def test_without_pages_json(tmp_path, capsys):
    code, out, _ = sheet(tmp_path / "unit", capsys, "1")
    assert code == 1 and "pages.json not found; run slides --photos or slides --pdf first" in json.loads(out)["message"]


def test_a_sheet_after_a_deck_is_usage(unit, tmp_path, capsys):
    pdf = make_pdf(tmp_path / "deck", ["Compound interest\n1/1"])
    for deck in (["--pdf", str(pdf), str(pdf)], ["--pptx", str(tmp_path / "deck.pptx")], ["--photos", "a.jpg", "--force"]):
        assert main(["slides", *deck, "sheet", "--unit", str(unit), "--pages", "1"]) == 2
        captured = capsys.readouterr()
        assert (captured.out, captured.err) == ("", cli._SLIDES_USAGE + "\n")


def test_every_command_of_slides_is_known_to_the_files_flag():
    slides = cli.build_parser()._subparsers._group_actions[0].choices["slides"]
    assert set(slides._subparsers._group_actions[0].choices) == cli.SLIDES_COMMANDS


def test_the_documents_name_the_command():
    assert "tutor-any-lecture slides sheet --unit DIR --pages N[,N ...]" in cli._SLIDES_USAGE
    local = (SKILL / "references/adapters/local.md").read_text(encoding="utf-8")
    step = next(line for line in local.splitlines() if line.startswith("3. **Key frames.**"))
    assert "`tutor-any-lecture slides sheet --unit DIR --pages 30,34,38,42`" in step
    assert "`slides sheet`" in (SKILL / "references/commands.md").read_text(encoding="utf-8")
