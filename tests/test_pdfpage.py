"""How one page of a slide PDF is read: ordinary pages, second printings, turned text, handouts."""

import hashlib

import pdfplumber
import pytest

from fixtures.make_pdf import make_pdf, make_pdf_from_streams
from tutor_any_lecture import pdfpage
from tutor_any_lecture.pdfpage import read_page
from tutor_any_lecture.slides import extract_pdf

LETTER = (612, 792)


def put(x, y, text, size=10, turn=0):
    # local helper: ``text`` with its baseline at (x, y), y from the bottom; turn=90 reads upwards, -90 downwards
    matrix = {0: "1 0 0 1", 90: "0 1 -1 0", -90: "0 -1 1 0"}[turn]
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return f"BT /F1 {size} Tf {matrix} {x} {y} Tm ({escaped}) Tj ET"


def box(x, y, w, h):
    return f"{x} {y} {w} {h} re S"


def slide(x, y, name):
    return "\n".join([
        put(x, y, f"Title {name}", 14),
        put(x, y - 30, f"First line of {name}"),
        put(x, y - 46, f"Second line of {name}"),
    ])


def text(name):
    return f"Title {name}\nFirst line of {name}\nSecond line of {name}"


def today(pdf):
    # what pdfplumber gives for each page as a whole
    with pdfplumber.open(pdf) as doc:
        return [page.extract_text() for page in doc.pages]


def slides_of(pdf):
    with pdfplumber.open(pdf) as doc:
        return [read_page(page).slides for page in doc.pages]


def texts_of(pages):
    return [page.text for page in pages]


def labels_of(pages):
    return [page.label for page in pages]


def test_make_pdf_writes_the_same_bytes(tmp_path):
    pdf = make_pdf(tmp_path, ["a (1)", "b\n2/2"])
    assert hashlib.sha256(pdf.read_bytes()).hexdigest() == (
        "afef77364c392814e5d7fd3963e1226859eed91cf6e89fef37df5a0ce4ce6f91"
    )


# ---- one slide on a page ---------------------------------------------------------


def test_ordinary_pages_take_the_call_of_today(tmp_path, monkeypatch):
    pdf = make_pdf_from_streams(tmp_path, [
        slide(50, 700, "one"),
        "\n".join([slide(50, 700, "one"), slide(336, 700, "two")]),
        "\n".join([box(36, 46, 540, 700), slide(50, 700, "one")]),
        "",
    ], size=LETTER)
    expected = today(pdf)

    def no_filter(self, test_function):
        raise AssertionError("an ordinary page is read as a whole")

    monkeypatch.setattr(pdfplumber.page.Page, "filter", no_filter)
    texts = texts_of(extract_pdf(pdf, tmp_path / "unit"))
    assert texts == expected
    assert texts[-1] == ""
    with pdfplumber.open(pdf) as doc:
        assert [tuple(read_page(page)) for page in doc.pages] == [(t, t, 1) for t in expected]


def test_a_line_printed_twice_is_read_once(tmp_path):
    formula = "A = P(1 + r) and P = A / (1 + r)"
    first = "\n".join([put(100, 300, "Compound interest", 20), put(80, 260, formula, 20)])
    second = "\n".join([put(97, 301, "Compound interest", 21), put(75, 259, formula, 21)])
    pdf = make_pdf_from_streams(tmp_path, [
        "\n".join([first, put(80, 200, "A tree", 20), second]),
        "\n".join([first, first, second]),
    ])
    assert today(pdf)[0].startswith("CCoo")
    assert texts_of(extract_pdf(pdf, tmp_path / "unit")) == [
        f"Compound interest\n{formula}\nA tree",
        f"Compound interest\n{formula}",
    ]


def test_only_a_real_stretch_counts(tmp_path):
    stream = [put(80, 300, "tall llama", 20), put(83, 299, "tall llama", 20)]
    for y, line in ((260, "abc"), (220, "1100"), (180, "abcd")):
        stream += [put(80, y, line, 20), put(80.5, y, line, 20)]
    [page] = extract_pdf(make_pdf_from_streams(tmp_path, ["\n".join(stream)]), tmp_path / "unit")
    assert page.text.split("\n") == ["tall llama", "aabbcc", "11110000", "abcd"]


@pytest.mark.parametrize("line", [
    "all bills full", "1000000 of 1000000", "one ........ two", "lilililili ,.,.,.,.",
])
def test_letters_side_by_side_stay(tmp_path, line):
    stream = [put(40, 340 - 12 * k, line, size) for k, size in enumerate((3, 4, 5, 8))]
    stream += [put(300, 200, "first", 7), put(300, 198, "first", 10)]
    pdf = make_pdf_from_streams(tmp_path, ["\n".join(stream)])
    assert texts_of(extract_pdf(pdf, tmp_path / "unit")) == today(pdf)


def test_turned_text_is_read_in_its_own_direction(tmp_path):
    pdf = make_pdf_from_streams(tmp_path, [
        "\n".join([
            put(100, 330, "Growth", 18),
            put(100, 120, "Savings of a year", 12, turn=90),
            put(116, 120, "per person", 12, turn=90),
            put(500, 300, "Rate paid", 12, turn=-90),
            put(484, 300, "per year", 12, turn=-90),
            put(200, 250, "High"),
            put(200, 200, "Low"),
            put(300, 20, "3/9"),
        ]),
        put(100, 120, "Rate", 12, turn=90),
    ])
    assert "raey" in today(pdf)[0]
    pages = extract_pdf(pdf, tmp_path / "unit")
    assert pages[0].text.split("\n") == [
        "Growth", "High", "Low", "Savings of a year", "per person", "Rate paid", "per year", "3/9",
    ]
    assert pages[0].label == "3"
    assert pages[1].text == "Rate"
    with pdfplumber.open(pdf) as doc:
        assert [tuple(read_page(page)) for page in doc.pages] == [(p.text, p.text, 1) for p in pages]


def test_turned_blanks_alone_leave_an_ordinary_page(tmp_path, monkeypatch):
    pdf = make_pdf_from_streams(tmp_path, ["\n".join([slide(50, 300, "one"), put(300, 100, "   ", turn=90)])])
    expected = today(pdf)
    monkeypatch.setattr(pdfplumber.page.Page, "filter", None)
    assert texts_of(extract_pdf(pdf, tmp_path / "unit")) == expected == [text("one")]


def test_a_cloud_of_points_is_looked_through_once(tmp_path, monkeypatch):
    # A plotting tool can draw every point as one and the same letter, thousands of them on top of each other.
    monkeypatch.setattr(pdfpage, "_stretch_end", None)  # no stretch of one letter alone is worth a try
    points = [put(100 + 7 * k % 90, 100 + 11 * k % 70, "o", 8) for k in range(400)]
    pdf = make_pdf_from_streams(tmp_path, ["\n".join([put(100, 60, "0 5 10"), *points])])
    assert texts_of(extract_pdf(pdf, tmp_path / "unit")) == today(pdf)
