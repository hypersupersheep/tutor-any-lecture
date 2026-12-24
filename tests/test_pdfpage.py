"""How one page of a slide PDF is read: ordinary pages, second printings, turned text, handouts."""

import hashlib
import json
from pathlib import Path

import pdfplumber
import pypdfium2
import pytest

from fixtures.make_pdf import make_pdf, make_pdf_from_streams
from tutor_any_lecture import pdfpage, slides
from tutor_any_lecture.pdfpage import read_page
from tutor_any_lecture.slides import extract_pdf
from tutor_any_lecture.unit import UnitPaths

LETTER = (612, 792)
A4 = (595, 842)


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
    # what pdfplumber gives for each page as a whole, with the gap between two words that read_page uses
    with pdfplumber.open(pdf) as doc:
        return [page.extract_text(**pdfpage._WORD_GAP) for page in doc.pages]


def plain(pdf):
    # what pdfplumber gives for each page with its own fixed gap of 3 points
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
        assert [tuple(read_page(page)) for page in doc.pages] == [(t, t, 1, []) for t in expected]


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


def test_a_turned_line_printed_twice_is_read_once(tmp_path):
    line = "Savings of a year"
    pdf = make_pdf_from_streams(tmp_path, [
        "\n".join([put(100, 120, line, 12, turn=90), put(x, y, line, size, turn=90)])
        for x, y, size in ((101, 121, 12), (101, 121, 12.6), (100, 126, 12))
    ])
    assert texts_of(extract_pdf(pdf, tmp_path / "unit")) == [line] * 3


def test_the_shift_of_a_turned_line_may_drift(tmp_path):
    # Between the words the shift grows by 2: under a fifth of the line's height, over a fifth of a letter's width.
    first = [put(100, 120, "Savings", 12, turn=90), put(100, 170, "of", 12, turn=90)]
    second = [put(100, 121, "Savings", 12, turn=90), put(100, 173, "of", 12, turn=90)]
    pdf = make_pdf_from_streams(tmp_path, ["\n".join(first + second)])
    assert texts_of(extract_pdf(pdf, tmp_path / "unit")) == ["Savings of"]


# How far Helvetica moves on after a letter, in thousandths of the size.
ADVANCE = {**dict.fromkeys("0123456789", 556), "O": 778, "p": 556,
           "F": 611, "I": 278, "G": 778, "U": 722, "R": 722, "E": 667, " ": 278,
           "o": 556, "n": 556, "e": 556, "a": 556, "b": 556, "c": 500, "u": 556, "l": 222,
           "S": 667, "r": 333, "i": 222, "t": 278, "x": 500, "f": 278, "h": 556, "s": 500, "d": 556, "/": 278}


def set_apart(x, y, words, size, gap):
    # local helper: ``words`` in one line, ``gap`` points between two of them and no space character
    placed = []
    for word in words:
        placed.append(put(round(x, 3), y, word, size))
        x += sum(ADVANCE[char] for char in word) * size / 1000 + gap
    return "\n".join(placed)


@pytest.mark.parametrize("size, gap, fixed_gap, expected", [
    (8, 2.4, "Scripttextoftheslide", "Script text of the slide"),
    (40, 4, "Script text of the slide", "Script text of the slide"),
    (8, 1.2, "Scripttextoftheslide", "Scripttextoftheslide"),
], ids=["small", "large", "one-word"])
@pytest.mark.parametrize("turned", [False, True])
def test_words_keep_their_blanks_at_every_size(tmp_path, size, gap, fixed_gap, expected, turned):
    stream = set_apart(20, 200, ["Script", "text", "of", "the", "slide"], size, gap)
    if turned:
        stream += "\n" + put(620, 60, "per year", turn=90)
    pdf = make_pdf_from_streams(tmp_path, [stream])
    assert fixed_gap in plain(pdf)[0]
    [page] = extract_pdf(pdf, tmp_path / "unit")
    assert page.text.split("\n") == [expected, *(["per year"] if turned else [])]


def bitmap_font_pdf(folder, words):
    # local helper: ``words`` in 12 points as ps2pdf writes the bitmap fonts of an old LaTeX file. The unit of
    # the page and of the font is a pixel, 600 to the inch; every letter is 50 pixels wide and set by itself.
    letters = sorted(set("".join(words)))
    first, last = ord(letters[0]), ord(letters[-1])
    placed, x = [], 600
    for word in words:
        for k, letter in enumerate(word):
            placed.append(f"BT /F1 1 Tf 1 0 0 1 {x} 1500 Tm ({letter}) Tj ET")
            x += 50 + k % 2  # rounding: after every second letter one pixel more than its width
        x += 33  # about 4 points
    stream = "\n".join(["0.12 0 0 0.12 0 0 cm", *placed])
    glyph = "50 0 0 0 40 70 d1 0 0 40 70 re f"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [4 0 R] /Count 1 >>",
        f"<< /Type /Font /Subtype /Type3 /FontMatrix [1 0 0 1 0 0] /FontBBox [0 0 50 70] /Resources << >> "
        f"/FirstChar {first} /LastChar {last} /Widths [{' '.join(['50'] * (last - first + 1))}] "
        f"/Encoding << /Type /Encoding /Differences [{' '.join(f'{ord(c)} /{c}' for c in letters)}] >> "
        f"/CharProcs << {' '.join(f'/{c} 6 0 R' for c in letters)} >> >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 640 360] "
        "/Resources << /Font << /F1 3 0 R >> >> /Contents 5 0 R >>",
        *(f"<< /Length {len(data)} >>\nstream\n{data}\nendstream" for data in (stream, glyph)),
    ]
    out, offsets = "%PDF-1.4\n", []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n"
    table = "".join(f"{offset:010d} 00000 n \n" for offset in offsets)
    size = len(objects) + 1
    out += (f"xref\n0 {size}\n0000000000 65535 f \n{table}"
            f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{len(out)}\n%%EOF\n")
    path = folder / "bitmap.pdf"
    path.write_bytes(out.encode("ascii"))
    return path


def test_a_bitmap_font_measured_in_pixels_keeps_its_words(tmp_path):
    pdf = bitmap_font_pdf(tmp_path, ["Script", "text", "of", "the", "slide"])
    with pdfplumber.open(pdf) as doc:
        [page] = doc.pages
        assert {round(char["size"], 6) for char in page.chars} == {0.12}  # and 12 points to the eye
        assert read_page(page).text == "Script text of the slide"


@pytest.mark.parametrize("size, gap", [(0.12, 3), (1.99, 3), (2, 0.4), (8, 1.6), (20, 3)])
def test_the_gap_between_two_words(size, gap):
    assert pdfpage._Gap(0.2) * size == pytest.approx(gap)
    assert size * pdfpage._Gap(0.2) == pytest.approx(gap)


def struck(x, y, line, turn=0, again=((-0.6, 0.5),)):
    # local helper: ``line`` at size 10, each character printed again at once, at each shift of ``again``
    prints = []
    for char in line:
        prints += [put(round(x + dx, 2), round(y + dy, 2), char, turn=turn) for dx, dy in ((0, 0), *again)]
        step = ADVANCE[char] / 100
        x, y = (x, y + step) if turn else (x + step, y)
    return "\n".join(prints)


def test_letters_struck_twice_are_read_once(tmp_path):
    pdf = make_pdf_from_streams(tmp_path, [
        "\n".join([struck(100, 300, "FIGURE one"), struck(300, 100, "FIGURE one", turn=90)]),
        struck(100, 300, "abc"),
        struck(100, 300, "FIGURE one", again=((-0.6, 0.5), (0.6, -0.5))),
        struck(100, 300, "Full bell"),
    ])
    assert "FFIIGG" in today(pdf)[0]
    assert texts_of(extract_pdf(pdf, tmp_path / "unit")) == [
        "FIGURE one\nFIGURE one", "aabbcc", "FIGURE one", "Full bell",
    ]


@pytest.mark.parametrize("stream", [
    # Set so tight that every letter has the one three places before it as a twin, but none before a stretch.
    ["-0.4 Tc", put(40, 300, "lijlijlijlij", 12)],
    # The same word at two sizes.
    [put(300, 200, "first", 8.5), put(300, 198, "first", 10)],
    # Two stretches with two shifts: four letters with two different ones, and three letters.
    [put(80, 300, "1100", 20), put(80, 260, "abc", 20), put(80.5, 300, "1100", 20), put(85.5, 260, "abc", 20)],
    # Each letter with a larger one at its place.
    [put(x, y, char, size) for x, char in ((100, "F"), (110, "I"), (120, "G"), (130, "U"))
     for y, size in ((300, 10), (299, 11.5))],
], ids=["period", "two-sizes", "two-shifts", "a-larger-letter-on-each"])
def test_these_are_no_second_printings(tmp_path, stream):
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
        read = [read_page(page) for page in doc.pages]
    assert [tuple(page)[:3] for page in read] == [(p.text, p.text, 1) for p in pages]
    assert [[word.number for word in page.numbers] for page in read] == [[3], []]


def test_turned_blanks_alone_leave_an_ordinary_page(tmp_path, monkeypatch):
    pdf = make_pdf_from_streams(tmp_path, ["\n".join([slide(50, 300, "one"), put(300, 100, "   ", turn=90)])])
    expected = today(pdf)
    monkeypatch.setattr(pdfplumber.page.Page, "filter", None)
    assert texts_of(extract_pdf(pdf, tmp_path / "unit")) == expected == [text("one")]


def test_mirrored_text_is_not_turned(tmp_path):
    mirrored = "BT /F1 12 Tf 0 1 1 0 100 120 Tm (Rate) Tj ET"
    pdf = make_pdf_from_streams(tmp_path, ["\n".join([slide(50, 300, "one"), mirrored])])
    assert texts_of(extract_pdf(pdf, tmp_path / "unit")) == today(pdf)


def test_a_cloud_of_points_is_looked_through_once(tmp_path, monkeypatch):
    # A plotting tool can draw every point as one and the same letter, thousands of them on top of each other.
    points = [put(100 + 7 * k % 90, 100 + 11 * k % 70, "o", 8) for k in range(400)]
    pdf = make_pdf_from_streams(tmp_path, ["\n".join([put(100, 60, "0 5 10"), *points])])
    stretch_end = pdfpage._stretch_end
    tries = []

    def counted(letters, twins, start):
        tries.append(start)
        return stretch_end(letters, twins, start)

    monkeypatch.setattr(pdfpage, "_stretch_end", counted)
    with pdfplumber.open(pdf) as doc:
        [found] = [read_page(page).text for page in doc.pages]
    assert [found] == today(pdf)
    assert len(tries) == 0  # no stretch of one letter alone is worth a try


@pytest.mark.parametrize("framed", [False, True])
def test_a_cropped_page_gives_the_text_a_viewer_shows(tmp_path, framed):
    # Two slides on one sheet, cut into two pages: each page still holds the letters of both.
    stream = "\n".join([
        put(40, 400, "Left slide on supply", 14), put(460, 400, "Right slide on demand", 14),
        *([box(20, 150, 380, 300), box(440, 150, 380, 300)] if framed else []),
    ])
    whole = make_pdf_from_streams(tmp_path, [stream, stream], "whole.pdf", size=(842, 595))
    doc = pypdfium2.PdfDocument(whole)
    doc[0].set_cropbox(0, 0, 421, 595)
    doc[1].set_cropbox(421, 0, 842, 595)
    pdf = tmp_path / "halves.pdf"
    doc.save(pdf)
    doc.close()
    assert texts_of(extract_pdf(pdf, tmp_path / "unit")) == ["Left slide on supply", "Right slide on demand"]


# ---- several slides on a page: in frames -----------------------------------------


def framed(names, number=None):
    # local helper: a Letter page of up to four slides, each in a frame drawn twice
    parts = []
    for name, (x, y) in zip(names, [(30, 410), (316, 410), (30, 40), (316, 40)]):
        parts += [box(x, y, 266, 340), box(x + 1, y - 1, 266, 340), slide(x + 20, y + 300, name)]
    if number is not None:
        parts.append(put(300, 20, number))
    return "\n".join(parts)


def parts(*blocks):
    return "\n\n".join(blocks)


def test_framed_slides_are_read_one_by_one(tmp_path):
    pdf = make_pdf_from_streams(tmp_path, [
        "\n".join([framed(["one", "two", "three", "four"], "1/2"), put(40, 770, "Course notes")]),
        framed(["five", "six"], "2/2"),
    ], size=LETTER)
    assert "Title one Title two" in today(pdf)[0]
    unit = tmp_path / "unit"
    pages = extract_pdf(pdf, unit)
    assert texts_of(pages) == [
        parts(text("one"), text("two"), text("three"), text("four"), "Course notes\n1/2"),
        parts(text("five"), text("six"), "2/2"),
    ]
    assert labels_of(pages) == ["1", "2"]
    assert slides_of(pdf) == [4, 2]
    stored = json.loads(UnitPaths(unit).pages.read_text(encoding="utf-8"))
    assert [sorted(entry) for entry in stored] == [["image", "label", "n", "text"]] * 2


def test_small_frames_count(tmp_path):
    pdf = make_pdf_from_streams(tmp_path, ["\n".join([
        box(40, 600, 240, 160), box(315, 600, 240, 160), slide(60, 730, "one"), slide(335, 730, "two"),
    ])], size=A4)
    assert texts_of(extract_pdf(pdf, tmp_path / "unit")) == [parts(text("one"), text("two"))]
    assert slides_of(pdf) == [2]


def test_turned_text_stays_in_its_frame(tmp_path):
    stream = "\n".join([framed(["one", "two"], "1"), put(40, 500, "Rate", turn=90)])
    pdf = make_pdf_from_streams(tmp_path, [stream], size=LETTER)
    [page] = extract_pdf(pdf, tmp_path / "unit")
    assert page.text == parts(text("one") + "\nRate", text("two"), "1")


def test_a_large_turned_title_outside_the_boxes_is_no_handout(tmp_path):
    # Its letters are narrow, but its line is higher than the largest line in the boxes.
    stream = "\n".join([framed(["one", "two"]), put(26, 500, "still", 24, turn=90)])
    pdf = make_pdf_from_streams(tmp_path, [stream], size=LETTER)
    [page] = extract_pdf(pdf, tmp_path / "unit")
    assert page.text.startswith("Title one Title two\n")
    assert page.text.endswith("\nstill")
    assert slides_of(pdf) == [1]


def test_frames_that_touch_share_no_letter(tmp_path):
    # The centre of the "o" stands on the common edge (x 306) of the two frames.
    shared = put(306 - 0.5 * 5.56, 600, "o")
    pdf = make_pdf_from_streams(tmp_path, ["\n".join([
        box(40, 410, 266, 340), box(306, 410, 266, 340), slide(60, 710, "one"), slide(326, 710, "two"), shared,
    ])], size=LETTER)
    assert texts_of(extract_pdf(pdf, tmp_path / "unit")) == [parts(text("one") + "\no", text("two"))]


SIDE_BY_SIDE = [slide(50, 700, "one"), slide(336, 700, "two")]
TWO_BOXES_ON_A_SLIDE = [
    put(60, 540, "Two kinds of error", 28), box(60, 120, 340, 340), box(440, 120, 340, 340),
    *(put(75, 430 - 22 * k, "a false alarm is one of them here", 16) for k in range(6)),
    *(put(455, 430 - 22 * k, "a missed case is another of them", 16) for k in range(6)),
    put(780, 20, "3/9"),
]


@pytest.mark.parametrize("stream, size, label", [
    ([box(30, 410, 266, 340), box(316, 410, 266, 320), *SIDE_BY_SIDE], LETTER, None),
    ([box(30, 410, 300, 340), box(300, 410, 300, 340), *SIDE_BY_SIDE], LETTER, None),
    ([box(30, 410, 540, 340), *SIDE_BY_SIDE], LETTER, None),
    ([framed(["one", "two"])], (700, 792), None),
    ([framed(["one", "two"]), put(40, 300, "A long paragraph that runs under both of the boxes on this page")],
     LETTER, None),
    (TWO_BOXES_ON_A_SLIDE, (842, 595), "3"),
], ids=["two-heights", "overlap", "one-frame", "no-paper", "text-outside", "slide-with-boxes"])
def test_these_are_no_frames(tmp_path, stream, size, label):
    pdf = make_pdf_from_streams(tmp_path, ["\n".join(stream)], size=size)
    pages = extract_pdf(pdf, tmp_path / "unit")
    assert texts_of(pages) == today(pdf)
    assert slides_of(pdf) == [1]
    assert labels_of(pages) == [label]
    if stream is not TWO_BOXES_ON_A_SLIDE:
        assert "Title one Title two" in pages[0].text


# ---- several slides on a page: without frames ------------------------------------


def grid(rows, size, without=""):
    # local helper: two columns of slides without frames, named a, b, c, ... row by row
    width, height = size
    slides = []
    for number, name in enumerate("abcdefgh"[:2 * rows]):
        row, column = divmod(number, 2)
        if name not in without:
            slides.append(slide(column * width / 2 + 30, height - row * height / rows - 40, name))
    return "\n".join(slides)


@pytest.mark.parametrize("rows, size, without, slides", [
    (2, (792, 612), "d", 4),
    (2, LETTER, "d", 4),
    (3, A4, "def", 6),
    (4, A4, "defgh", 8),
])
def test_slides_without_frames_are_read_one_by_one(tmp_path, rows, size, without, slides):
    x = size[0] / 2 - 8
    pdf = make_pdf_from_streams(tmp_path, [
        "\n".join([grid(rows, size), put(x, 14, "1/2")]),
        "\n".join([grid(rows, size, without), put(x, 14, "2/2")]),
    ], size=size)
    pages = extract_pdf(pdf, tmp_path / "unit")
    assert texts_of(pages) == [
        parts(*map(text, "abcdefgh"[:2 * rows]), "1/2"),
        parts(*map(text, "abc"), "2/2"),
    ]
    assert labels_of(pages) == ["1", "2"]
    assert slides_of(pdf) == [slides, slides]


def test_two_rows_are_not_cut_into_four(tmp_path):
    stream = "\n".join([grid(2, LETTER), put(30, 520, "A note low on slide a")])
    pdf = make_pdf_from_streams(tmp_path, [stream], size=LETTER)
    assert texts_of(extract_pdf(pdf, tmp_path / "unit")) == [
        parts(text("a") + "\nA note low on slide a", text("b"), text("c"), text("d"))
    ]
    assert slides_of(pdf) == [4]


def test_a_page_need_not_start_at_0(tmp_path):
    stream = "1 0 0 1 100 50 cm\n" + grid(2, LETTER)
    pdf = make_pdf_from_streams(tmp_path, [stream], size=LETTER, origin=(100, 50))
    assert texts_of(extract_pdf(pdf, tmp_path / "unit")) == [parts(*map(text, "abcd"))]
    assert slides_of(pdf) == [4]


def test_small_words_keep_their_spaces(tmp_path):
    stream = "\n".join([grid(3, A4), put(30, 680, "small", 6), put(46, 680, "words", 6)])
    pdf = make_pdf_from_streams(tmp_path, [stream], size=A4)
    assert "smallwords" in plain(pdf)[0]
    [page] = extract_pdf(pdf, tmp_path / "unit")
    assert "small words" in page.text.split("\n")


def rows_of(left, right, count, size, step):
    return [
        put(x, 580 - step * k, f"{words} {k}", size)
        for k in range(count) for x, words in ((40, left), (440, right))
    ]


@pytest.mark.parametrize("stream, size", [
    ([grid(2, (792, 612)), put(200, 596, "One title that runs across the whole of the page", 18)], (792, 612)),
    (rows_of("left column line", "right column line", 38, 10, 14), (792, 612)),
    (rows_of("Name of row", "Meaning of row", 23, 12, 24), (792, 612)),
    ([put(30, y, "x" * 72) + "\n" + put(399, y, "right") for y in (570, 550, 530, 260, 240, 220)], (792, 612)),
    ([slide(30, 570, "a"), slide(420, 480, "b"), slide(30, 260, "c"), slide(420, 180, "d")], (792, 612)),
    ([grid(2, (792, 612), without="cd"), put(30, 266, "Fig 2", 14)], (792, 612)),
    ([grid(2, (720, 540))], (720, 540)),
    ([grid(3, A4, without="def"), slide(327, 461, "d"), slide(30, 141, "e"), slide(327, 101, "f")], A4),
], ids=[
    "title-across", "columns", "table", "narrow-gap", "titles-at-any-height", "two-cells", "no-paper",
    "half-of-the-titles",
])
def test_these_are_no_cells(tmp_path, stream, size):
    pdf = make_pdf_from_streams(tmp_path, ["\n".join(stream)], size=size)
    assert texts_of(extract_pdf(pdf, tmp_path / "unit")) == today(pdf)
    assert slides_of(pdf) == [1]


# ---- the page's number -----------------------------------------------------------


def test_labels_of_a_handout(tmp_path):
    a = "\n".join([framed(["one", "two"]), put(50, 415, "1/9", 8), put(340, 415, "2/9", 8)])
    b = "\n".join([slide(50, 700, "nine"), put(50, 400, "9/9")])
    for streams, labels in (([a, b], [None, None]), ([a, b, b], [None, "9", "9"])):
        pdf = make_pdf_from_streams(tmp_path, streams, size=LETTER)
        assert labels_of(extract_pdf(pdf, tmp_path / "unit")) == labels


def test_the_number_at_the_end_of_a_footer(tmp_path):
    pdf = make_pdf_from_streams(tmp_path, [
        "\n".join([slide(50, 300, name), put(400, 12, f"A. Name (Some School) Savings Autumn {n}/31", 6)])
        for n, name in enumerate(["one", "two", "three", "four"], start=1)
    ])
    unit = tmp_path / "unit"
    pages = extract_pdf(pdf, unit)
    assert labels_of(pages) == ["1", "2", "3", "4"]
    assert texts_of(pages) == today(pdf)
    stored = json.loads(UnitPaths(unit).pages.read_text(encoding="utf-8"))
    assert [entry["label"] for entry in stored] == ["1", "2", "3", "4"]


def test_a_small_footer_keeps_its_number(tmp_path):
    # With the gap of the text the footer would be three words: "1", "/" and "14".
    pdf = make_pdf_from_streams(tmp_path, [
        "\n".join([slide(50, 300, "one"), put(500, 12, "Autumn", 6), set_apart(540, 12, [str(n), "/", "14"], 6, 2)])
        for n in range(1, 11)
    ])
    pages = extract_pdf(pdf, tmp_path / "unit")
    assert pages[0].text.endswith("\nAutumn 1 / 14")
    assert labels_of(pages) == [str(n) for n in range(1, 11)]


def test_a_bare_number_at_the_top_right(tmp_path):
    pdf = make_pdf_from_streams(tmp_path, [
        "\n".join([put(610 - 5.56 * len(str(n)), 340, str(n)), slide(50, 300, "one")]) for n in (8, 9, 9, 10)
    ] + [slide(50, 300, "the end")])
    pages = extract_pdf(pdf, tmp_path / "unit")
    assert pages[0].text == "8\n" + text("one")
    assert labels_of(pages) == ["8", "9", "9", "10", "11"]
    assert texts_of(pages) == today(pdf)


def test_a_handout_takes_the_number_outside_its_slides(tmp_path):
    def page(n, number):
        # the slides' own numbers rise by 4 a page at each place, and stand in the page's top and bottom fifth
        corners = [(280, 730), (566, 730), (280, 45), (566, 45)]
        own = [put(x, y, str(4 * n - 3 + k), 6) for k, (x, y) in enumerate(corners)]
        return "\n".join([framed(["one", "two", "three", "four"], number), *own])

    for numbered, labels in ((True, ["1", "2", "3"]), (False, [None] * 3)):
        streams = [page(n, str(n) if numbered else None) for n in (1, 2, 3)]
        pdf = make_pdf_from_streams(tmp_path, streams, size=LETTER)
        assert slides_of(pdf) == [4, 4, 4]
        assert labels_of(extract_pdf(pdf, tmp_path / "unit")) == labels


def test_a_number_inside_a_slide_is_not_the_pages(tmp_path):
    # Two pages of one slide twice: its number rises by 1 a page, as a page's own does.
    streams = ["\n".join([framed(["one", "two"]), put(280, 730, str(n), 6)]) for n in (1, 2, 3)]
    pdf = make_pdf_from_streams(tmp_path, streams, size=LETTER)
    assert slides_of(pdf) == [2, 2, 2]
    assert labels_of(extract_pdf(pdf, tmp_path / "unit")) == [None] * 3


def test_a_number_on_a_page_that_does_not_start_at_0(tmp_path):
    # Near the right edge and in the bottom fifth of the page, wherever the page starts.
    streams = ["\n".join(["1 0 0 1 100 50 cm", slide(50, 300, "one"), put(600, 40, str(n))]) for n in (1, 2, 3)]
    pdf = make_pdf_from_streams(tmp_path, streams, origin=(100, 50))
    assert labels_of(extract_pdf(pdf, tmp_path / "unit")) == ["1", "2", "3"]
    with pdfplumber.open(pdf) as doc:
        moved = [read_page(page).numbers for page in doc.pages]
    pdf = make_pdf_from_streams(tmp_path, [stream.split("\n", 1)[1] for stream in streams])
    with pdfplumber.open(pdf) as doc:
        for page, [there] in zip(doc.pages, moved):
            assert read_page(page).numbers == [pytest.approx(there)]


def test_a_number_printed_twice_is_read_once(tmp_path):
    footers = [struck(400, 20, "One place ") + "\n" + struck(470, 20, str(n)) for n in (1, 2, 3)]
    pdf = make_pdf_from_streams(tmp_path, footers)
    assert today(pdf)[0].endswith("11")
    pages = extract_pdf(pdf, tmp_path / "unit")
    assert labels_of(pages) == ["1", "2", "3"]


def test_every_page_is_read_once(tmp_path, monkeypatch):
    pdf = make_pdf_from_streams(tmp_path, [put(600, 20, str(n)) for n in (1, 2, 3)])
    opened = []
    open_pdf = pdfplumber.open
    monkeypatch.setattr(pdfplumber, "open", lambda *args: opened.append(args) or open_pdf(*args))
    read = []
    monkeypatch.setattr(slides, "read_page", lambda page: read.append(page.page_number) or read_page(page))
    assert labels_of(extract_pdf(pdf, tmp_path / "unit")) == ["1", "2", "3"]
    assert len(opened) == 1
    assert read == [1, 2, 3]


# ---- the documents ---------------------------------------------------------------


def test_documents_say_how_a_handout_is_read():
    references = Path(__file__).resolve().parent.parent / "skills" / "tutor-any-lecture" / "references"
    local = (references / "adapters" / "local.md").read_text(encoding="utf-8")
    for words in ("is read slide by slide", "(slide N) means the page of the PDF", "one slide a page"):
        assert words in local, words
    writing = (references / "writing.md").read_text(encoding="utf-8")
    for words in ("never the footer of one slide on it", "On a handout with several slides on a page it is the page's"):
        assert words in writing, words


def test_documents_say_which_number_is_cited():
    skills = Path(__file__).resolve().parent.parent / "skills"
    documents = {path: path.read_text(encoding="utf-8") for path in skills.rglob("*.md")}
    writing = documents[skills / "tutor-any-lecture" / "references" / "writing.md"]
    assert "or the page's `n` where `label` is null" in writing
    assert [path for path, words in documents.items() if "footer number" in words.lower()] == []
