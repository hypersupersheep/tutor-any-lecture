"""slides figure: a picture cut out of a page of the unit into its figures/."""

import json

import pytest
from PIL import Image

from fixtures.make_pdf import make_pdf
from tutor_any_lecture import cli
from tutor_any_lecture.cli import main
from tutor_any_lecture.unit import UnitPaths

WHITE, DARK = (255, 255, 255), (30, 30, 60)
BOX_USAGE = "--box is LEFT,TOP,RIGHT,BOTTOM in percent of the picture, such as 10,20,90,80"
NAME_USAGE = "--name takes lower-case letters, digits and hyphens, such as demand-curve"


# ---- local helpers ----

def drawing(box=(400, 300, 1200, 900), size=(2000, 1500), mode="RGB", ground=WHITE, dark=DARK):
    """A picture of one colour with a dark box; ``box`` is left, top, right, bottom, the last two outside it."""
    image = Image.new(mode, size, ground)
    image.paste(dark, box)
    return image


def unit_with(tmp_path, *pages):
    """A unit whose pages.json holds ``pages``, each (label, image as pages.json names it, picture or bytes or None)."""
    unit = tmp_path / "课程 资料" / "第1周"
    slides = UnitPaths(unit).pages.parent
    slides.mkdir(parents=True)
    entries = []
    for n, (label, name, content) in enumerate(pages, start=1):
        entries.append({"n": n, "label": label, "text": "", "image": name})
        if content is not None:
            file = slides / name
            file.parent.mkdir(exist_ok=True)
            if isinstance(content, bytes):
                file.write_bytes(content)
            else:
                content.save(file)
    UnitPaths(unit).pages.write_text(json.dumps(entries) + "\n", encoding="utf-8", newline="\n")
    return unit


def cut(unit, capsys, *extra, page=1, name="chart"):
    """(exit code, stdout, stderr) of one ``slides figure``."""
    code = main(["slides", "figure", "--unit", str(unit), "--page", str(page), "--name", name, *extra])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def size_of(out):
    printed = json.loads(out)
    with Image.open(printed["path"]) as picture:
        assert picture.size == (printed["width"], printed["height"])
    return printed["width"], printed["height"]


# ---- C1. the command ----

def test_a_picture_is_cut_from_a_page(tmp_path, capsys):
    unit = unit_with(tmp_path, (None, "page-001.png", drawing()), ("1", "page-002.png", drawing((100, 100, 500, 300))))
    code, out, err = cut(unit, capsys, page=2, name="demand-curve")
    assert code == 0 and err == ""
    target = unit / "figures" / "demand-curve.png"
    assert json.loads(out) == {
        "status": "ok", "page": 2, "slide": 1, "path": str(target), "in_unit": "figures/demand-curve.png",
        "width": 432, "height": 232, "markdown": "![](figures/demand-curve.png)",
    }
    with Image.open(target) as picture:
        assert picture.format == "PNG" and picture.size == (432, 232)
    # Without a number on the slide its place in the file is cited.
    assert json.loads(cut(unit, capsys, page=1)[1])["slide"] == 1


def test_photos_and_key_frames_are_cut_too(tmp_path, capsys):
    unit = unit_with(tmp_path, (None, "photo-001.jpg", drawing()), (None, "../keyframes/frame-001.jpg", drawing()))
    for page, name in ((1, "photo"), (2, "frame")):
        code, out, err = cut(unit, capsys, page=page, name=name)
        printed = json.loads(out)
        assert code == 0 and err == "" and printed["slide"] == page
        assert printed["in_unit"] == f"figures/{name}.jpg" and printed["markdown"] == f"![](figures/{name}.jpg)"
        assert printed["path"] == str(unit / "figures" / f"{name}.jpg")
        with Image.open(printed["path"]) as picture:
            assert picture.format == "JPEG" and picture.size == (printed["width"], printed["height"])


def test_a_jpeg_with_two_images_gives_a_jpeg(tmp_path, capsys):
    unit = unit_with(tmp_path, (None, "photo-001.jpg", None))
    photo = UnitPaths(unit).pages.parent / "photo-001.jpg"
    drawing().save(photo, "MPO", save_all=True, append_images=[drawing()])
    with Image.open(photo) as check:
        assert check.format == "MPO"
    assert json.loads(cut(unit, capsys)[1])["in_unit"] == "figures/chart.jpg"


def test_slides_figure_after_a_deck_is_usage(tmp_path, capsys):
    unit = unit_with(tmp_path, (None, "page-001.png", drawing()))
    pdf = make_pdf(tmp_path / "deck", ["Compound interest\n1/1"])
    photos = [str(tmp_path / f"{k}.jpg") for k in range(3)]
    before = UnitPaths(unit).pages.read_bytes()
    figure = ["figure", "--unit", str(unit), "--page", "1", "--name", "chart"]
    for deck in (["--pdf", str(pdf)], ["--pptx", str(tmp_path / "deck.pptx")], ["--photos", *photos, "--force"]):
        assert main(["slides", *deck, *figure]) == 2
        captured = capsys.readouterr()
        assert captured.out == "" and captured.err == cli._SLIDES_USAGE + "\n"
    assert ("tutor-any-lecture slides figure --unit DIR --page N [--box LEFT,TOP,RIGHT,BOTTOM] --name NAME [--force]"
            in cli._SLIDES_USAGE)
    assert not (unit / "figures").exists() and UnitPaths(unit).pages.read_bytes() == before


# ---- C2. the cut ----

def test_edges_are_cut_and_width_is_limited(tmp_path, capsys):
    unit = unit_with(
        tmp_path, (None, "page-001.png", drawing()), (None, "page-002.png", drawing((100, 300, 1900, 900))))
    assert size_of(cut(unit, capsys)[1]) == (832, 632)
    assert size_of(cut(unit, capsys, "--box", "0,0,50,50", "--force")[1]) == (616, 466)
    assert size_of(cut(unit, capsys, page=2, name="wide")[1]) == (1600, 552)


def test_the_box_takes_decimals_and_keeps_what_it_holds(tmp_path, capsys):
    unit = unit_with(tmp_path, (None, "page-001.png", drawing()))
    # Inside the dark box and over its right edge: x 1100 to 1250, y 450 to 600.
    code, out, _ = cut(unit, capsys, "--box", "55,30,62.5,40")
    assert code == 0 and size_of(out) == (66, 150)  # the edge colour is the dark one: white and 16 pixels are left


def test_transparent_parts_are_white(tmp_path, capsys):
    clear = drawing((100, 100, 300, 200), (400, 300), "RGBA", (0, 0, 0, 0), (*DARK, 255))
    unit = unit_with(tmp_path, (None, "page-001.png", clear))
    code, out, _ = cut(unit, capsys)
    assert code == 0 and size_of(out) == (232, 132)
    with Image.open(json.loads(out)["path"]) as picture:
        assert picture.convert("RGBA").getpixel((0, 0)) == (255, 255, 255, 255)
        assert picture.convert("RGB").getpixel((116, 66)) == DARK


# ---- C3. what the command refuses ----

@pytest.mark.parametrize("flags, message", [
    *[([*box], BOX_USAGE) for box in (
        ("--box", "10,20,90"), ("--box", "a,b,c,d"), ("--box", "0,0,101,50"), ("--box=-5,0,50,50",),
        ("--box", "60,0,40,50"), ("--box", "0,50,50,50"), ("--box", "nan,0,50,50"))],
    *[([*name], NAME_USAGE) for name in (
        ("--name", "Demand"), ("--name", "a b"), ("--name", "../x"), ("--name", "x.png"), ("--name=-x",),
        ("--name", "con"))],
])
def test_a_bad_box_or_name_is_usage(tmp_path, capsys, flags, message):
    unit = unit_with(tmp_path, (None, "page-001.png", drawing()))
    with pytest.raises(SystemExit) as caught:
        main(["slides", "figure", "--unit", str(unit), "--page", "1", "--name", "chart", *flags])
    assert caught.value.code == 2
    assert capsys.readouterr().err.endswith(message + "\n")
    assert not (unit / "figures").exists()


def png_bytes(tmp_path, image):
    path = tmp_path / "source.png"
    image.save(path)
    return path.read_bytes()


NO_PICTURE = "page 1 has no picture: run slides --pdf F --unit DIR again, or ask for a PDF export of a .pptx deck"
UNREADABLE = "page 1: its picture page-001.png is missing or cannot be read; run the slides command that made it again"
NOTHING = "page 1: the cut shows nothing; choose another --box or --page"


@pytest.mark.parametrize("case, flags, message", [
    ("null", [], NO_PICTURE),
    ("missing", [], UNREADABLE),
    ("truncated", [], UNREADABLE),
    ("not a picture", [], UNREADABLE),
    ("white", [], NOTHING),
    ("faint", [], NOTHING),
    ("drawing", ["--box", "0,0,0.5,50"], NOTHING),  # 10 pixels wide
    ("drawing", ["--box", "0,0,50,1"], NOTHING),  # 15 pixels high
    ("drawing", ["--box", "59.75,30,60.25,40"], NOTHING),  # 10 pixels wide, over the edge of the dark box
    ("drawing", ["--box", "0,0,15,15"], NOTHING),
    ("drawing", ["--page", "7"], "pages.json has no page 7"),
])
def test_errors_say_what_to_do(tmp_path, capsys, case, flags, message):
    whole = png_bytes(tmp_path, drawing())
    unit = unit_with(tmp_path, (None, None if case == "null" else "page-001.png", {
        "null": None, "missing": None, "truncated": whole[:len(whole) // 2], "not a picture": b"no picture",
        "white": Image.new("RGB", (400, 300), WHITE),
        "faint": drawing((100, 100, 300, 200), (400, 300), dark=(245, 245, 245)), "drawing": whole,
    }[case]))
    code, out, err = cut(unit, capsys, *flags)
    assert code == 1 and err == ""
    assert json.loads(out) == {"status": "error", "message": message}
    assert not (unit / "figures").exists()


def test_no_pages_json_names_the_commands(tmp_path, capsys):
    unit = tmp_path / "课程 资料" / "第1周"
    code, out, err = cut(unit, capsys)
    printed = json.loads(out)
    assert code == 1 and err == "" and printed["status"] == "error"
    assert "run slides --photos or slides --pdf first" in printed["message"]
    assert not unit.exists()


def test_an_existing_picture_is_kept(tmp_path, capsys):
    unit = unit_with(tmp_path, (None, "page-001.png", drawing()), (None, None, None))
    assert cut(unit, capsys)[0] == 0
    target = unit / "figures" / "chart.png"
    before = target.read_bytes()
    code, out, err = cut(unit, capsys, "--box", "0,0,50,50")
    assert code == 3 and out == "" and len(err.splitlines()) == 1
    assert err.endswith("already exists; rerun with --force to replace it\n")
    assert target.read_bytes() == before
    assert cut(unit, capsys, page=2)[0] == 1  # the errors come first
    assert cut(unit, capsys, "--box", "0,0,50,50", "--force")[0] == 0
    assert target.read_bytes() != before
