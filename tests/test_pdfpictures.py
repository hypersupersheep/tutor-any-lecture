"""Pages of a slide PDF that hold a picture, or whose words stand only in one: found, drawn, named and given text."""

import io
import json
from pathlib import Path

import pdfplumber
import pypdfium2
import pytest
from PIL import Image

from fixtures.make_pdf import make_pdf_from_streams
from tutor_any_lecture.cli import main
from tutor_any_lecture.pdfpage import read_page
from tutor_any_lecture.pdfpictures import picture_pages
from tutor_any_lecture.slides import Page, extract_pdf, load_pages, remaining_pages
from tutor_any_lecture.unit import UnitPaths

T1 = "Compound interest grows on interest already paid"


# ---- local helpers ----

def words(*lines):
    return "\n".join(f"BT /F1 18 Tf 1 0 0 1 40 {320 - 28 * k} Tm ({line}) Tj ET" for k, line in enumerate(lines))


def turned(word):
    """``word`` turned by 90 degrees, as the name of a vertical axis is."""
    return f"BT /F1 18 Tf 0 1 -1 0 60 100 Tm ({word}) Tj ET"


def image(x, y, w, h, shade):
    """An inline image of one grey pixel; another shade is other data."""
    return f"q {w} 0 0 {h} {x} {y} cm\nBI /W 1 /H 1 /CS /G /BPC 8 /F /AHx ID {shade:02x}> EI\nQ"


def scan(shade):
    return image(0, 0, 640, 360, shade)


def lines(count):
    return "\n".join(f"100 {20 + 10 * k} m 300 {20 + 10 * k} l S" for k in range(count))


def rects(count):
    return "\n".join(f"{100 + 30 * k} 200 20 {30 + k} re f" for k in range(count))


def page(*streams):
    return "\n".join(streams)


def found_in(pdf):
    with pdfplumber.open(pdf) as doc:
        return picture_pages(doc.pages, [read_page(p).text for p in doc.pages])


# ---- P1. which pages hold a picture ----

def test_a_scan_at_one_place_is_no_background(tmp_path):
    scans = make_pdf_from_streams(tmp_path, [scan(shade) for shade in range(1, 7)])
    assert found_in(scans) == ([1, 2, 3, 4, 5, 6], [1, 2, 3, 4, 5, 6])
    background = make_pdf_from_streams(tmp_path, [page(scan(1), words(T1))] * 6, "background.pdf")
    assert found_in(background) == ([], [])


@pytest.mark.parametrize("n, k, expected", [
    (6, 3, [1, 2, 3]), (6, 4, []), (14, 4, [1, 2, 3, 4]), (14, 5, []),
])
def test_a_logo_does_not_count(tmp_path, n, k, expected):
    logo = page(image(500, 250, 120, 100, 9), words(T1))
    assert found_in(make_pdf_from_streams(tmp_path, [logo] * k + [words(T1)] * (n - k))) == (expected, [])


def test_small_images_do_not_count(tmp_path):
    streams = [page(image(400, 100, 160, 72, 1), words(T1)), page(image(400, 100, 156, 72, 2), words(T1)), words(T1)]
    assert found_in(make_pdf_from_streams(tmp_path, streams)) == ([1], [])


def test_drawings_and_turned_letters_count(tmp_path):
    drawn = make_pdf_from_streams(tmp_path, [lines(count) for count in (3, 3, 3, 14, 15)])
    assert found_in(drawn) == ([5], [])
    both_kinds = make_pdf_from_streams(tmp_path, [words(T1)] * 3 + [page(lines(6), rects(6), words(T1))], "kinds.pdf")
    assert found_in(both_kinds) == ([4], [])
    axes = [words(T1), words(T1), page(words(T1), turned("Rate")), page(words(T1), turned("Net"))]
    assert found_in(make_pdf_from_streams(tmp_path, axes, "axes.pdf")) == ([3], [])


def test_words_only_in_a_picture(tmp_path):
    streams = [
        page(image(0, 0, 320, 360, 1), words("a" * 39)),
        page(image(0, 0, 320, 360, 2), words("a" * 40)),
        page(image(0, 0, 316, 360, 3), words("abc")),
        words(T1),
    ]
    assert found_in(make_pdf_from_streams(tmp_path, streams)) == ([1, 2, 3], [1])


def test_a_page_need_not_start_at_0(tmp_path):
    scans = [image(400, 300, 640, 360, shade) for shade in (1, 2, 3)]
    pdf = make_pdf_from_streams(tmp_path, scans, origin=(400, 300))
    assert found_in(pdf) == ([1, 2, 3], [1, 2, 3])


def cropped(pdf, box, turn=0):
    """``pdf`` with the CropBox ``box`` (left, bottom, right, top) on every page, and every page turned."""
    doc = pypdfium2.PdfDocument(pdf)
    for p in doc:
        p.set_cropbox(*box)
        p.set_rotation(turn)
    out = pdf.with_name(f"cropped-{turn}.pdf")
    doc.save(out)
    doc.close()
    return out


def test_a_cropped_page_is_what_the_learner_sees(tmp_path):
    streams = [image(160, 90, 320, 180, shade) for shade in (1, 2, 3)] + [words(T1)]
    pdf = cropped(make_pdf_from_streams(tmp_path, streams), (160, 90, 480, 270))
    pages = extract_pdf(pdf, tmp_path / "unit")
    assert [p.n for p in pages if p.has_picture] == [1, 2, 3]
    assert [p.n for p in pages if p.words_in_picture] == [1, 2, 3]
    for p in pages:
        with Image.open(slides_dir(tmp_path / "unit") / p.image) as picture:
            assert picture.width == 2000


@pytest.mark.parametrize("turn", [0, 90, 180, 270])
def test_a_turned_page_is_cropped_where_the_learner_sees_it(tmp_path, turn):
    # The visible part is a corner, so a crop turned the wrong way would miss the picture.
    streams = [image(0, 0, 200, 100, shade) for shade in (1, 2, 3)]
    pdf = cropped(make_pdf_from_streams(tmp_path, streams), (0, 0, 200, 100), turn)
    assert found_in(pdf) == ([1, 2, 3], [1, 2, 3])


@pytest.mark.parametrize("box", [(-50, -50, 700, 400), (10, 10, 10, 10)], ids=["larger", "empty"])
def test_a_crop_box_that_cuts_nothing_changes_nothing(tmp_path, box):
    streams = [page(image(0, 0, w, 360, shade), words("abc")) for shade, w in enumerate((320, 316), start=1)]
    assert found_in(cropped(make_pdf_from_streams(tmp_path, streams), box)) == ([1, 2], [1])


@pytest.mark.parametrize("size", [(363, 272.25), (356, 178), (272.25, 363), (640, 360)])
def test_a_page_without_a_crop_box_is_drawn_as_pdfplumber_draws_it(tmp_path, size):
    # One last bit in the resolution makes the picture of the first three a pixel larger or smaller.
    pdf = make_pdf_from_streams(tmp_path, [words(T1)], size=size)
    [found] = extract_pdf(pdf, tmp_path / "unit")
    expected = io.BytesIO()
    with pdfplumber.open(pdf) as doc:
        side = "width" if size[0] >= size[1] else "height"
        doc.pages[0].to_image(**{side: 2000}, antialias=True).save(expected)
    assert (slides_dir(tmp_path / "unit") / found.image).read_bytes() == expected.getvalue()


def test_a_page_without_area_holds_no_picture(tmp_path):
    assert found_in(make_pdf_from_streams(tmp_path, [scan(1)], size=(640, 0))) == ([], [])
    axis = make_pdf_from_streams(tmp_path, [turned("Rate")], "axis.pdf", (640, 0))
    assert found_in(axis) == ([], [])


def test_only_the_part_on_the_page_counts(tmp_path):
    streams = [page(image(x, 0, 640, 360, shade), words(T1)) for shade, x in enumerate((640 - 31, 640 - 33), start=1)]
    assert found_in(make_pdf_from_streams(tmp_path, streams)) == ([2], [])


def test_one_image_at_other_places_is_no_logo(tmp_path):
    for step in ((10, 0), (0, 10)):
        streams = [page(image(100 + step[0] * k, 100 + step[1] * k, 160, 72, 1), words(T1)) for k in range(5)]
        assert found_in(make_pdf_from_streams(tmp_path, streams)) == ([1, 2, 3, 4, 5], [])


def test_fewer_lines_do_not_make_up_for_more_boxes(tmp_path):
    assert found_in(make_pdf_from_streams(tmp_path, [lines(5)] * 3 + [rects(12)])) == ([4], [])


def test_the_images_of_a_page_count_together(tmp_path):
    halves = page(image(400, 200, 80, 72, 1), image(400, 100, 80, 72, 2), words(T1))
    quarters = page(*(image(160 * k, 0, 160, 360, 3 + k) for k in range(4)))
    photographs = page(*(image(160 * k, 0, 160, 300, 7 + k) for k in range(4)), words("Four photographs"))
    # Four quarters are the page only when it has no word of its own beside them.
    assert found_in(make_pdf_from_streams(tmp_path, [halves, quarters, photographs])) == ([1, 2, 3], [2])


def test_a_scan_in_strips_is_a_scan(tmp_path):
    strips = [page(*(image(0, 45 * k, 640, 45, 1 + 8 * n + k) for k in range(8))) for n in range(6)]
    assert found_in(make_pdf_from_streams(tmp_path, strips)) == ([1, 2, 3, 4, 5, 6], [1, 2, 3, 4, 5, 6])


@pytest.mark.parametrize("strips, extra, listed", [
    (4, "", [1]), (3, "", []),  # half of the page
    (8, words("- ."), [1]), (8, words("- 7"), []),  # no letter and no digit
])
def test_the_bounds_of_a_scan_in_strips(tmp_path, strips, extra, listed):
    scanned = page(*(image(0, 45 * k, 640, 45, 1 + k) for k in range(strips)), extra)
    assert found_in(make_pdf_from_streams(tmp_path, [scanned])) == ([1], listed)


# ---- charts in a deck of charts ----

@pytest.mark.parametrize("boxes, expected", [
    ([0, 12, 12, 0, 12, 12, 12, 0], [2, 3, 5, 6, 7]),
    ([0, 12, 0, 0, 12, 0, 0, 0], [2, 5]),
    ([0, 10, 9, 0, 10, 10, 9, 0], [2, 5, 6]),
    ([12] * 10, []),
    ([0] * 3 + [12] * 7, [4, 5, 6, 7, 8, 9, 10]),
    # The price of the rule: where fewer than a quarter of the pages have no chart, a chart is the measure.
    ([0] * 2 + [12] * 8, []),
])
def test_charts_on_most_pages_count(tmp_path, boxes, expected):
    assert found_in(make_pdf_from_streams(tmp_path, [rects(count) for count in boxes])) == (expected, [])


def test_flat_rules_on_most_pages_are_no_charts(tmp_path):
    ruled = [lines(12) if n in (2, 3, 5, 6, 7) else "" for n in range(1, 9)]
    assert found_in(make_pdf_from_streams(tmp_path, ruled)) == ([], [])


@pytest.mark.parametrize("w, h, expected", [
    (200, 1.4, []), (200, 1.6, [2, 3, 5, 6, 7]),  # no higher than 1.5 points
    (1, 1.4, [2, 3, 5, 6, 7]),  # wider than it is high
])
def test_what_a_flat_rule_is(tmp_path, w, h, expected):
    marks = "\n".join(f"{100 + 5 * k} {20 + 10 * k} {w} {h} re f" for k in range(12))
    pages = [marks if n in (2, 3, 5, 6, 7) else "" for n in range(1, 9)]
    assert found_in(make_pdf_from_streams(tmp_path, pages)) == (expected, [])


def upright(x=100, y=60, length=200):
    return f"{x} {y} m {x} {y + length} l S"


def flat(x=100, y=60, length=300):
    return f"{x} {y} m {x + length} {y} l S"


@pytest.mark.parametrize("streams, expected", [
    ([page(upright(100 + 20 * k), flat(100 + 20 * k)) for k in range(4)], [1, 2, 3, 4]),
    ([page(upright(), flat())] * 4, []),
    ([page(upright(), flat())] * 3 + [""] * 3, [1, 2, 3]),
    ([page(upright(length=53), flat())] * 2, []),
    ([page(upright(length=55), flat())] * 2, [1, 2]),
    ([page(upright(), flat(length=79))] * 2, []),
    ([page(upright(), flat(length=81))] * 2, [1, 2]),
    ([upright()] * 2, []),
    ([page(upright(), flat(300, 300))] * 2, []),
    (["100 60 300 200 re S"] * 2, []),
    # A rule of the template, on every page, is no axis on the two pages where a flat line meets it.
    ([page(upright(), flat())] * 2 + [upright()] * 4, []),
], ids=["four-places", "template", "three-pages", "short", "just-high-enough", "narrow", "just-wide-enough",
        "no-flat-line", "apart", "a-box", "template-met-twice"])
def test_a_drawn_axis_is_a_chart(tmp_path, streams, expected):
    assert found_in(make_pdf_from_streams(tmp_path, streams)) == (expected, [])


@pytest.mark.parametrize("stream, counts", [
    # They may miss each other by 0.03 of the page's width, 19.2, and by 0.05 of its height, 18.
    (page(upright(), flat(119)), True), (page(upright(), flat(120)), False),
    (page(upright(439), flat(120)), True), (page(upright(440), flat(120)), False),
    (page(upright(), flat(y=43)), True), (page(upright(), flat(y=41)), False),
    (page(upright(), flat(y=277)), True), (page(upright(), flat(y=279)), False),
    # Thin is up to 0.005 of the page's longer side, 3.2.
    (page("100 60 3.1 200 re f", flat()), True), (page("100 60 3.3 200 re f", flat()), False),
    (page(upright(), "100 60 300 3.1 re f"), True), (page(upright(), "100 60 300 3.3 re f"), False),
])
def test_the_bounds_of_a_drawn_axis(tmp_path, stream, counts):
    assert found_in(make_pdf_from_streams(tmp_path, [stream])) == ([1] if counts else [], [])


def unknown(count, first=0o200):
    """``count`` signs, two of them never the same, that the usual font gives no letter."""
    return "".join(f"\\{first + k:03o}" for k in range(count))


def test_a_page_of_signs_without_letters_waits_for_its_text(tmp_path, capsys):
    unit = tmp_path / "unit"
    pdf = make_pdf_from_streams(tmp_path, [words(unknown(8))])
    with pdfplumber.open(pdf) as doc:
        assert doc.pages[0].extract_text().startswith("(cid:128)(cid:129)")
    code, out, err = run_pdf(pdf, unit, capsys)
    printed = json.loads(out)
    assert code == 0 and err == ""
    assert (printed["has_picture"], printed["words_in_picture"]) == ([], [1])
    assert "warning" in printed
    assert [(p.text, p.has_picture, p.words_in_picture) for p in load_pages(unit)] == [("", None, True)]
    assert run_text(unit, 1, "Discounting", capsys)[0] == 0
    assert [(p.text, p.words_in_picture) for p in load_pages(unit)] == [("Discounting", None)]


def test_a_few_unknown_signs_stay(tmp_path):
    pdf = make_pdf_from_streams(tmp_path, [words(f"{T1} {unknown(1)}")])
    [found] = extract_pdf(pdf, tmp_path / "unit")
    assert (found.text, found.has_picture, found.words_in_picture) == (f"{T1} (cid:128)", None, None)


@pytest.mark.parametrize("known, listed, text", [
    ("rate", [1], "rate"),
    ("rates", [], "rates (cid:128)(cid:129)(cid:130)(cid:131)"),
])
def test_half_of_the_signs_unknown_is_too_many(tmp_path, known, listed, text):
    pdf = make_pdf_from_streams(tmp_path, [words(f"{known} {unknown(4)}")])
    assert found_in(pdf) == ([], listed)
    [found] = extract_pdf(pdf, tmp_path / "unit")
    assert found.text == text


def test_only_the_signs_a_viewer_shows_are_counted(tmp_path):
    # Four letters on the left half of the page, twenty unknown signs on the right half.
    stream = "\n".join([words("rate"), "BT /F1 18 Tf 1 0 0 1 340 320 Tm (" + unknown(20) + ") Tj ET"])
    pdf = make_pdf_from_streams(tmp_path, [stream])
    for box, text, listed in (((0, 0, 320, 360), "rate", []), ((320, 0, 640, 360), "", [1])):
        half = cropped(pdf, box)
        assert found_in(half) == ([], listed)
        assert [found.text for found in extract_pdf(half, tmp_path / "unit", force=True)] == [text]


def test_images_without_data_are_told_apart_by_their_names(tmp_path, monkeypatch):
    from pdfminer.pdftypes import PDFStream

    def damaged(self):
        raise ValueError("no data")

    monkeypatch.setattr(PDFStream, "get_rawdata", damaged)
    pages = [scan(shade) for shade in range(1, 5)]
    # pdfplumber names an inline image after its place in memory: every one has another name.
    assert found_in(make_pdf_from_streams(tmp_path, pages)) == ([1, 2, 3, 4], [1, 2, 3, 4])


# ---- P2 to P5. slides --pdf: the keys, the pictures, the printed object ----

def deck_of(tmp_path):
    """``T1``, a scan with two letters, a scan, ``T1``."""
    return make_pdf_from_streams(tmp_path, [words(T1), page(scan(1), words("ii")), scan(2), words(T1)])


def run(argv, capsys):
    """(exit code, stdout, stderr) of one command."""
    code = main([str(a) for a in argv])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def run_pdf(pdf, unit, capsys, *extra):
    return run(["slides", "--pdf", pdf, "--unit", unit, *extra], capsys)


def stored_pages(unit):
    return json.loads(UnitPaths(unit).pages.read_text(encoding="utf-8"))


def slides_dir(unit):
    return UnitPaths(unit).pages.parent


def pictures_in(unit):
    return sorted(p.name for p in slides_dir(unit).glob("*.png"))


def test_pages_json_says_which_pages_are_pictures(tmp_path):
    unit = tmp_path / "unit"
    pages = extract_pdf(deck_of(tmp_path), unit)
    entries = stored_pages(unit)
    assert entries[0] == {"n": 1, "label": None, "text": T1, "image": "page-001.png"}
    assert entries[1] == {
        "n": 2, "label": None, "text": "ii", "image": "page-002.png", "has_picture": True, "words_in_picture": True}
    assert load_pages(unit) == pages

    def store(entry):
        UnitPaths(unit).pages.write_text(json.dumps([entry]) + "\n", encoding="utf-8", newline="\n")

    old = {"n": 1, "label": None, "text": "a", "image": None}
    for entry in (old, {**old, "has_picture": None, "words_in_picture": None},
                  {**old, "has_picture": False, "words_in_picture": False}):
        store(entry)
        assert load_pages(unit) == [Page(1, None, "a")]
    for key in ("has_picture", "words_in_picture"):
        for bad, shown in (("yes", "'yes'"), (1, "1"), (0, "0")):
            store({**old, key: bad})
            with pytest.raises(ValueError) as caught:
                load_pages(unit)
            assert str(caught.value) == f"pages.json: entry 0: {key} must be true, false or null, got {shown}"


def test_every_page_has_a_picture(tmp_path):
    for name, size, shorter in (("wide", (640, 360), 1125), ("high", (595, 842), 1413)):
        unit = tmp_path / name
        pdf = make_pdf_from_streams(tmp_path, [words(T1)], f"{name}.pdf", size)
        assert [p.image for p in extract_pdf(pdf, unit)] == ["page-001.png"]
        with Image.open(slides_dir(unit) / "page-001.png") as picture:
            assert picture.format == "PNG"
            assert max(picture.size) in (2000, 2001) and abs(min(picture.size) - shorter) <= 2
            assert (picture.width > picture.height) == (name == "wide")

    unit = tmp_path / "课程 资料" / "第1周"
    extract_pdf(make_pdf_from_streams(tmp_path, [words(T1), scan(1)], "two.pdf"), unit)
    mine = slides_dir(unit) / "mine.png"
    mine.write_bytes(b"mine")
    assert pictures_in(unit) == ["mine.png", "page-001.png", "page-002.png"]
    extract_pdf(make_pdf_from_streams(tmp_path, [words(T1)], "one.pdf"), unit)
    assert pictures_in(unit) == ["mine.png", "page-001.png"] and mine.read_bytes() == b"mine"


def test_drawn_lines_are_smooth(tmp_path):
    extract_pdf(make_pdf_from_streams(tmp_path, ["3 w 100 20 m 300 217 l S"]), tmp_path / "unit")
    with Image.open(slides_dir(tmp_path / "unit") / "page-001.png") as picture:
        assert len(picture.convert("L").getcolors()) > 2  # black, white and the greys between them


def test_the_images_flag_is_gone(tmp_path):
    unit = tmp_path / "unit"
    with pytest.raises(SystemExit) as caught:
        main(["slides", "--pdf", str(deck_of(tmp_path)), "--unit", str(unit), "--images"])
    assert caught.value.code == 2
    assert not unit.exists()


def break_drawing(monkeypatch, *numbers):
    """Make the pages ``numbers`` of any PDF fail when they are drawn."""
    draw = pdfplumber.page.Page.to_image

    def broken(self, *args, **kwargs):
        if self.page_number in numbers:
            raise RuntimeError("renderer crashed")
        return draw(self, *args, **kwargs)

    monkeypatch.setattr(pdfplumber.page.Page, "to_image", broken)


def test_a_page_that_cannot_be_drawn_keeps_its_text(tmp_path, monkeypatch, capsys):
    unit = tmp_path / "unit"
    three = make_pdf_from_streams(tmp_path, [words("one"), words("two"), words("three")])
    with monkeypatch.context() as patch:
        break_drawing(patch, 2)
        code, out, err = run_pdf(three, unit, capsys)
    assert code == 0 and json.loads(out)["status"] == "ok"
    assert err == "page 2 of slides.pdf could not be drawn: its text is kept, its picture is missing\n"
    assert [(e["text"], e["image"]) for e in stored_pages(unit)] == [
        ("one", "page-001.png"), ("two", None), ("three", "page-003.png")]
    assert pictures_in(unit) == ["page-001.png", "page-003.png"]

    four = make_pdf_from_streams(tmp_path, [words("one"), words("two"), words("three"), words("four")])
    with monkeypatch.context() as patch:
        break_drawing(patch, 1, 2, 4)
        code, out, err = run_pdf(four, tmp_path / "four", capsys)
    assert code == 0
    assert err == ("pages 1-2, 4 of slides.pdf could not be drawn: "
                   "their text is kept, their pictures are missing\n")

    blocked = tmp_path / "blocked"
    (slides_dir(blocked) / "page-001.png").mkdir(parents=True)
    code, out, err = run_pdf(three, blocked, capsys)
    assert code == 1 and err == "" and len(out.splitlines()) == 1
    assert json.loads(out)["status"] == "error"
    assert not UnitPaths(blocked).pages.exists()


GIVE_TEXT = (
    "look at page-NNN.png of each page in words_in_picture and give it the text you read with slides text, "
    "or, if you cannot view images, tell the learner which pages you could not read"
)


def test_the_object_says_which_pages_to_read(tmp_path, capsys):
    unit = tmp_path / "unit"
    code, out, err = run_pdf(deck_of(tmp_path), unit, capsys)
    assert code == 0 and err == "" and len(out.splitlines()) == 1
    assert json.loads(out) == {
        "status": "ok", "pages": 4, "labelled": 0, "has_picture": [2, 3], "words_in_picture": [2, 3],
        "pictures": str(slides_dir(unit)), "path": str(UnitPaths(unit).pages),
        "warning": (
            "2 of 4 pages have their words only inside a picture, or in a font that does not say which letters "
            "it prints, so their text is missing here: " + GIVE_TEXT),
    }
    one = make_pdf_from_streams(tmp_path, [words(T1), scan(1), words(T1)], "one.pdf")
    printed = json.loads(run_pdf(one, tmp_path / "one", capsys)[1])
    assert printed["warning"] == (
        "1 of 3 pages has its words only inside a picture, or in a font that does not say which letters "
        "it prints, so its text is missing here: " + GIVE_TEXT)


# ---- T1 to T3. slides text on such pages, one or a run ----

def picture_unit(tmp_path, capsys):
    """A unit made from ``deck_of``: pages 2 and 3 have their words only in a picture."""
    unit = tmp_path / "unit"
    assert run_pdf(deck_of(tmp_path), unit, capsys)[0] == 0
    return unit


def run_text(unit, page, text, capsys, *extra):
    """``slides text`` with ``text`` in a file."""
    file = unit.parent / "page.txt"
    file.write_text(text + "\n", encoding="utf-8", newline="\n")
    return run(["slides", "text", "--unit", unit, "--page", page, "--file", file, *extra], capsys)


def test_slides_text_reads_a_page_that_is_a_picture(tmp_path, capsys):
    unit = picture_unit(tmp_path, capsys)
    code, out, err = run_text(unit, 2, "Discounting", capsys)
    assert code == 0 and err == ""
    assert json.loads(out) == {"status": "ok", "page": 2, "remaining": [3], "path": str(UnitPaths(unit).pages)}
    assert stored_pages(unit)[1] == {
        "n": 2, "label": None, "text": "Discounting", "image": "page-002.png", "has_picture": True}
    before = UnitPaths(unit).pages.read_bytes()
    code, out, err = run_text(unit, 2, "Annuities", capsys)
    assert code == 3 and out == ""
    assert err == "page 2 already has text; rerun with --force to replace it\n"
    assert UnitPaths(unit).pages.read_bytes() == before


def test_one_text_for_a_run_of_pages(tmp_path, capsys):
    unit = picture_unit(tmp_path, capsys)
    pages_json = UnitPaths(unit).pages
    fresh = pages_json.read_bytes()

    code, out, err = run_text(unit, "1-4", "Discounting", capsys)
    assert code == 3 and out == ""
    assert err == "pages 1, 4 already have text; rerun with --force to replace it\n"
    for run_of_pages in ("3-5", "1-5"):
        code, out, err = run_text(unit, run_of_pages, "Discounting", capsys)
        assert code == 1 and err == ""
        assert json.loads(out) == {"status": "error", "message": "pages.json has no page 5"}
    code, out, err = run_text(unit, "2-3", "Discounting", capsys, "--time", "60")
    assert code == 2 and out == "" and err == "slides text --time takes one page, not a run of pages\n"
    assert pages_json.read_bytes() == fresh

    code, out, err = run_text(unit, "2-3", "Discounting", capsys)
    assert code == 0 and err == ""
    assert json.loads(out) == {"status": "ok", "pages": [2, 3], "remaining": [], "path": str(pages_json)}
    entries = stored_pages(unit)
    assert [e["text"] for e in entries] == [T1, "Discounting", "Discounting", T1]
    assert not any("words_in_picture" in e for e in entries)

    assert run_text(unit, "1-4", "Annuities", capsys, "--force")[0] == 0
    assert [e["text"] for e in stored_pages(unit)] == ["Annuities"] * 4
    assert run_text(unit, "1-4", "Annuities", capsys)[2] == (
        "pages 1-4 already have text; rerun with --force to replace it\n")
    # A run of one page is that page: its object, its line and its time.
    code, out, err = run_text(unit, "4-4", "Summary", capsys, "--time", "60", "--force")
    assert code == 0 and json.loads(out)["page"] == 4 and stored_pages(unit)[3]["time"] == 60.0


@pytest.mark.parametrize("value", ["3-2", "2-", "0", "x", "2-3-4", "0-2", "２", "1 - 2", "9" * 5000])
def test_a_run_of_pages_is_written_n_m(tmp_path, capsys, value):
    with pytest.raises(SystemExit) as caught:
        main(["slides", "text", "--unit", str(tmp_path), "--page", value, "--file", str(tmp_path / "page.txt")])
    assert caught.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.endswith(f"{value!r} is not a page N or a run of pages N-M\n")


def test_a_blank_page_does_not_wait_for_text(tmp_path):
    pages = extract_pdf(make_pdf_from_streams(tmp_path, [words(T1), "", scan(1)]), tmp_path / "unit")
    assert pages[1].text == "" and pages[1].image == "page-002.png"
    assert remaining_pages(pages) == [3]


# ---- P6. a rerun does not lose the text that was given ----

def test_a_rerun_keeps_the_text_that_was_given(tmp_path, capsys):
    pdf = make_pdf_from_streams(tmp_path, [words(T1), page(scan(1), words("ii")), ""])
    unit = tmp_path / "unit"
    pages_json = UnitPaths(unit).pages

    def rerun_is_stopped():
        for picture in slides_dir(unit).glob("*.png"):
            picture.write_bytes(b"as it was")
        before = pages_json.read_bytes()
        code, out, err = run_pdf(pdf, unit, capsys)
        assert code == 3 and out == ""
        assert err == f"{pages_json} already holds page text; rerun with --force to replace it\n"
        assert pages_json.read_bytes() == before
        assert pictures_in(unit) == ["page-001.png", "page-002.png", "page-003.png"]
        assert all(picture.read_bytes() == b"as it was" for picture in slides_dir(unit).glob("*.png"))

    assert run_pdf(pdf, unit, capsys)[0] == 0
    fresh = pages_json.read_bytes()
    assert run_pdf(pdf, unit, capsys)[0] == 0  # nobody has touched the text
    assert pages_json.read_bytes() == fresh

    assert run_text(unit, 2, "Discounting", capsys)[0] == 0
    rerun_is_stopped()
    code, out, err = run_pdf(pdf, unit, capsys, "--force")
    assert code == 0 and err == "" and json.loads(out)["words_in_picture"] == [2]
    assert pages_json.read_bytes() == fresh

    assert run_text(unit, 3, "Drawn by hand", capsys)[0] == 0
    rerun_is_stopped()
    assert run_pdf(pdf, unit, capsys, "--force")[0] == 0

    # The few letters of a page that nobody has read are not given text either: another deck may take their place.
    other = make_pdf_from_streams(tmp_path, [words(T1), page(scan(1), words("iv")), ""], "other.pdf")
    assert run_pdf(other, unit, capsys)[0] == 0 and run_pdf(pdf, unit, capsys)[0] == 0

    # A unit made before pages.json had the two keys: its few letters are the PDF's, not given by anyone.
    old = [{k: v for k, v in e.items() if k not in ("has_picture", "words_in_picture")} for e in stored_pages(unit)]
    pages_json.write_text(json.dumps(old) + "\n", encoding="utf-8", newline="\n")
    assert run_pdf(pdf, unit, capsys)[0] == 0
    assert pages_json.read_bytes() == fresh

    # Text in place of a page's own text comes from the PDF again.
    assert run_text(unit, 1, "Annuities", capsys, "--force")[0] == 0
    assert run_pdf(pdf, unit, capsys)[0] == 0
    assert pages_json.read_bytes() == fresh


def test_a_rerun_replaces_a_broken_pages_json(tmp_path, capsys):
    unit = picture_unit(tmp_path, capsys)
    pages_json = UnitPaths(unit).pages
    fresh = pages_json.read_bytes()
    pages_json.write_bytes(b"[{")
    assert run_pdf(tmp_path / "slides.pdf", unit, capsys)[0] == 0
    assert pages_json.read_bytes() == fresh


# ---- D1. the documents ----

SKILL_DIR = Path("skills/tutor-any-lecture")


def read(path):
    return Path(path).read_text(encoding="utf-8")


def test_no_document_names_the_images_flag():
    files = [*Path("skills").rglob("*.md"), Path("README.md"), Path("README.zh-CN.md"), Path("CHANGELOG.md"),
             *Path("src").rglob("*.py")]
    assert SKILL_DIR / "SKILL.md" in files and len(files) > 60
    assert [path.as_posix() for path in files if "--images" in read(path)] == []


def test_documents_say_how_picture_pages_are_read():
    references = SKILL_DIR / "references"
    skill = read(SKILL_DIR / "SKILL.md").splitlines()
    (step4,) = [line for line in skill if line.startswith("4. When there is a slide PDF")]
    for s in ("words_in_picture", "cannot view images", "references/adapters/photos.md"):
        assert s in step4, s
    step5 = skill[skill.index(step4) + 1]
    assert step5.startswith("5. ") and "A transcript object with `warning` " in step5
    local = read(references / "adapters" / "local.md")
    for s in ("has_picture", "words_in_picture", "before the transcription starts", "handwritten notes"):
        assert s in local, s
    bullets = {line.split("`")[1]: line for line in local.splitlines() if line.startswith("   - **`")}
    assert bullets["has_picture"].endswith(
        " In a deck where nearly every page is a chart the list can be empty: a page whose text is rows of bare "
        "numbers is a chart too, so look at its picture.")
    assert (
        "whose words stand only in a picture, or in a font that does not say which letters it prints"
        in bullets["words_in_picture"])
    (pictures,) = [line for line in local.splitlines() if line.startswith("   - **A picture of every page**")]
    assert pictures.endswith(
        " In the text of a PDF a raised digit is an ordinary one: 10^6 reads `106`, 2^10 reads `210`. Where a power, "
        "a unit or a formula matters, read it in the page's picture.")
    assert (
        "until `--force` when it would lose text given to a photo, to a key frame or to a page that is blank or a "
        "picture;") in local
    photos = read(references / "adapters" / "photos.md")
    for s in ("Look first at the last page of each build", "--page 12-17", "cannot view images"):
        assert s in photos, s
    gate = read(references / "gate.md")
    (coverage_row,) = [line for line in gate.splitlines() if line.startswith("| `coverage` |")]
    assert "words_in_picture" in coverage_row and "cannot view images" in gate
    (compared,) = [line for line in gate.splitlines() if line.startswith("- `… cited (0:42) is not in the transcript")]
    assert compared.endswith(
        " The text of a PDF page is read straight across: on a slide with two columns look at the page's picture, "
        "and quote from one line, or join the lines of one column with `…`.")
    assert "page-NNN.png" in read(references / "output-targets" / "markdown.md")
