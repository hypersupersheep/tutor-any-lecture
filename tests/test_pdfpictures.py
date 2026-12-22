"""Pages of a slide PDF that hold a picture, or whose words stand only in one: found, drawn, named and given text."""

import pdfplumber
import pytest

from fixtures.make_pdf import make_pdf_from_streams
from tutor_any_lecture.pdfpage import read_page
from tutor_any_lecture.pdfpictures import picture_pages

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


def test_a_page_without_area_holds_no_picture(tmp_path):
    assert found_in(make_pdf_from_streams(tmp_path, [scan(1)], size=(640, 0))) == ([], [])


def test_only_the_part_on_the_page_counts(tmp_path):
    streams = [page(image(x, 0, 640, 360, shade), words(T1)) for shade, x in enumerate((640 - 31, 640 - 33), start=1)]
    assert found_in(make_pdf_from_streams(tmp_path, streams)) == ([2], [])


def test_the_images_of_a_page_count_together(tmp_path):
    halves = page(image(400, 200, 80, 72, 1), image(400, 100, 80, 72, 2), words(T1))
    quarters = page(*(image(160 * k, 0, 160, 360, 3 + k) for k in range(4)))
    # Four quarters are a picture, but none alone is large enough to hold the words of the page.
    assert found_in(make_pdf_from_streams(tmp_path, [halves, quarters])) == ([1, 2], [])


def test_images_without_data_are_told_apart_by_their_names(tmp_path, monkeypatch):
    from pdfminer.pdftypes import PDFStream

    def damaged(self):
        raise ValueError("no data")

    monkeypatch.setattr(PDFStream, "get_rawdata", damaged)
    pages = [scan(shade) for shade in range(1, 5)]
    # pdfplumber names an inline image after its place in memory: every one has another name.
    assert found_in(make_pdf_from_streams(tmp_path, pages)) == ([1, 2, 3, 4], [1, 2, 3, 4])
