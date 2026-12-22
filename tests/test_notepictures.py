"""The pictures of a note: which ones are read, what the gate says about them, and that they count nothing."""

import os

import pytest

from tutor_any_lecture.notepictures import check_pictures, find_pictures

FENCE = "```"


# ---- local helpers ----

def note_unit(tmp_path, *files):
    """A unit folder with these files; what they hold is never looked at."""
    unit = tmp_path / "课程 资料" / "第1周"
    (unit / "figures").mkdir(parents=True)
    for name in files:
        (unit / name).write_bytes(b"not a picture")
    return unit


def results(md, unit, target="markdown"):
    """(details of picture_file, details of picture_text), their names and statuses checked."""
    file, text = check_pictures(md, target, unit)
    assert (file.name, text.name) == ("picture_file", "picture_text")
    assert file.status == ("FAIL" if file.details else "PASS")
    assert text.status == ("WARN" if text.details else "PASS")
    return file.details, text.details


# ---- G1. which pictures are read ----

NOTE = "\n".join([
    "# Demand",
    "",
    "![Demand curve](figures/a.png)",
    "![Density on [0, 1]](<figures/my chart.png>)",
    '![Two titles](figures/a.png "The curve (again)") and ![b](figures/b.png \'x\')',
    "A space ![](figures/my chart.png) and parentheses ![c](figures/a(1).png).",
    "![d](figures/my%20chart.png)",
    '<img src="https://example.org/a.png" alt="x" width="600">',
    "<IMG alt='a \"b\" > c' data-src='no.png' SRC='figures/a.png'/>",
    FENCE,
    "![no](figures/fenced.png)",
    FENCE,
    "`![no](figures/span.png)` then <!-- ![no](figures/comment.png) -->",
    "<!--",
    "![no](figures/comment.png)",
    "--> ![x][ref] ![[map.excalidraw]] \\![no](figures/escaped.png)",
    "> ![Wide|600](figures/a.png)",
    "| ![e\\|600x400](figures/a.png) | x |",
    "![[figures/a.png]] ![[figures/B.SVG|Demand \\| supply|600]]",
    "| ![[figures/a.png\\|600]] | x |",
    "![`f(x)` and its slope](figures/f.png)",
])
BOTH = [
    (3, "Demand curve", "figures/a.png", "figures/a.png"),
    (4, "Density on [0, 1]", "figures/my chart.png", "figures/my chart.png"),
    (5, "Two titles", "figures/a.png", "figures/a.png"),
    (5, "b", "figures/b.png", "figures/b.png"),
    (6, "", "figures/my chart.png", "figures/my chart.png"),
    (6, "c", "figures/a(1).png", "figures/a(1).png"),
    (7, "d", "figures/my%20chart.png", "figures/my chart.png"),
    (8, "x", "https://example.org/a.png", "https://example.org/a.png"),
    (9, 'a "b" > c', "figures/a.png", "figures/a.png"),
]
LAST = (21, "`f(x)` and its slope", "figures/f.png", "figures/f.png")


@pytest.mark.parametrize("target, more", [
    ("markdown", [
        (17, "Wide|600", "figures/a.png", "figures/a.png"),
        (18, "e\\|600x400", "figures/a.png", "figures/a.png"),
    ]),
    ("obsidian", [
        (17, "Wide", "figures/a.png", "figures/a.png"),
        (18, "e", "figures/a.png", "figures/a.png"),
        (19, "", "figures/a.png", "figures/a.png"),
        (19, "Demand | supply", "figures/B.SVG", "figures/B.SVG"),
        (20, "", "figures/a.png", "figures/a.png"),
    ]),
])
def test_pictures_of_a_note(target, more):
    found = [(p.line, p.text, p.written, p.path) for p in find_pictures(NOTE, target)]
    assert found == [*BOTH, *more, LAST]


# ---- G2. what the gate says ----

NO_PATH = "a picture without a path; write it as figures/NAME.png"
ADDRESS = "the picture {} is an address, not a file of the unit; show a picture of the lecture from figures/"
OUTSIDE = "the picture {} is not a path inside the unit folder; write it as figures/NAME.png"
SPACE = "the picture {} has a space in its path; write it as figures/NAME.png"
MISSING = "the picture {} is not in the unit folder; cut it with slides figure, or correct the path"


@pytest.mark.parametrize("path, problem", [
    ("", NO_PATH),
    ("<>", NO_PATH),
    ("https://example.org/a.png", ADDRESS),
    ("HTTPS://example.org/a.png", ADDRESS),
    ("data:image/png;base64,AAAA", ADDRESS),
    ("file:///figures/a.png", ADDRESS),
    ("//example.org/a.png", ADDRESS),
    ("/a.png", OUTSIDE),
    ("C:\\a.png", OUTSIDE),
    ("C:/a.png", OUTSIDE),
    ("C:a.png", OUTSIDE),
    ("figures\\a.png", OUTSIDE),
    ("figures%5Ca.png", OUTSIDE),
    ("../a.png", OUTSIDE),
    ("%2e%2e/a.png", OUTSIDE),
    ("figures/../../a.png", OUTSIDE),
    ("../my chart.png", OUTSIDE),
    ("figures/my chart.png", SPACE),
    ("figures", MISSING),
    ("figures/a.png/", MISSING),
    ("figures/a%00.png", MISSING),
    ("figures/none.png", MISSING),
    ("figures/A.PNG", MISSING),
    ("Figures/a.png", MISSING),
    ("figures/" + "x" * 300 + ".png", MISSING),
])
def test_a_picture_must_be_a_file_of_the_unit(tmp_path, path, problem):
    unit = note_unit(tmp_path, "figures/a.png", "figures/my chart.png")
    (unit.parent / "a.png").write_bytes(b"outside")
    (unit.parent / "my chart.png").write_bytes(b"outside")
    shown = path if len(path) <= 60 else path[:59] + "…"
    assert results(f"# Demand\n\n![A curve]({path})\n", unit)[0] == [f"line 3: {problem.format(shown)}"]


@pytest.mark.parametrize("picture", [
    "![A curve](figures/a.png)",
    "![A curve](figures/my%20chart.png)",
    "![A curve](<figures/my chart.png>)",
    "![A curve](figures/a(1).png)",
    "![A curve](figures/../figures/a.svg)",
    "![A curve](./figures/a.png 'A title')",
    '<img src="figures/my chart.png" alt="A curve">',
])
def test_a_file_of_the_unit_passes(tmp_path, picture):
    unit = note_unit(tmp_path, "figures/a.png", "figures/a.svg", "figures/my chart.png", "figures/a(1).png")
    assert results(picture, unit)[0] == []


def test_the_other_forms_are_judged_too(tmp_path):
    unit = note_unit(tmp_path, "figures/a.png", "figures/my chart.png")
    md = '<img src="https://example.org/a.png" alt="A curve">\n\n<img alt="A curve">\n\n![[none.png]] ![[figures/my chart.png]]'
    first = [f"line 1: {ADDRESS.format('https://example.org/a.png')}", f"line 3: {NO_PATH}"]
    assert results(md, unit)[0] == first
    assert results(md, unit, "obsidian")[0] == [*first, f"line 5: {MISSING.format('none.png')}"]


def test_a_link_out_of_the_unit_is_outside(tmp_path):
    unit = note_unit(tmp_path, "figures/a.png")
    outside = tmp_path / "outside.png"
    outside.write_bytes(b"outside")
    try:
        os.symlink(outside, unit / "figures" / "link.png")
        os.symlink(unit / "figures" / "a.png", unit / "figures" / "inside.png")
        os.symlink(unit / "figures" / "circle.png", unit / "figures" / "circle.png")
    except (OSError, NotImplementedError) as e:
        pytest.skip(f"no symbolic links here: {e}")
    md = "![A curve](figures/link.png) ![A curve](figures/inside.png) ![A curve](figures/circle.png)"
    assert results(md, unit)[0] == [
        f"line 1: {OUTSIDE.format('figures/link.png')}", f"line 1: {MISSING.format('figures/circle.png')}"]


NO_TEXT = "the picture {} has no description; say in the brackets what it shows"
NO_CAPTION = ("the picture {} has no caption; put it on a line of its own and below it a line in italics "
              "with a citation")
A = "figures/a.png"
CAPTION = "*It falls (slide 1).*"
LINKED = "_It falls ([0:42](https://video.example.com/watch_it?v=a_b&t=42s))._"


def test_descriptions_and_captions(tmp_path):
    unit = note_unit(tmp_path, A, "figures/my chart.png")

    def text(md, target="markdown"):
        return results(md, unit, target)[1]

    for picture in (f"![]({A})", f"![ ]({A})", f"![A.PNG]({A})", f"![a]({A})", f"![{A}]({A})", f'<img src="{A}">'):
        assert text(f"{picture}\n{CAPTION}") == [f"line 1: {NO_TEXT.format(A)}"], picture
    assert text(f"![[{A}|600]]\n{CAPTION}", "obsidian") == [f"line 1: {NO_TEXT.format(A)}"]
    spaced = "figures/my%20chart.png"
    for name in ("my chart", "my%20chart.png", "figures/my chart.png"):
        assert text(f"![{name}]({spaced})\n{CAPTION}") == [f"line 1: {NO_TEXT.format(spaced)}"], name
    assert text("![]()") == [] and results("![]()", unit)[0] == [f"line 1: {NO_PATH}"]

    for caption in (
        CAPTION, f"\n{CAPTION}", f"\n \n{CAPTION}", "*It **falls** (slide 1).*", "***It falls** (slide 1)*",
        f"  {CAPTION}  ", LINKED, "_The take_up rate (slide 1)_", "*Where $a * b$ and 2 * 3 meet (slide 1)*",
        "*`f(x)` (slide 1)*",
    ):
        assert text(f"  ![A curve]({A})  \n{caption}\n") == [], caption

    missing = [f"line 1: {NO_CAPTION.format(A)}"]
    for caption in (
        "", "**It falls (slide 1).**", "__It falls (slide 1).__", "*It falls.*", "(see slide 1)",
        "It falls (slide 1).", "*a* b *c (slide 1)*", "**a** b **c (slide 1)**", "_a_ b _c (slide 1)_",
        "* It falls (slide 1)*", "*It falls (slide 1) *", "*It falls (slide 1)", "*It falls `(slide 1)`*",
        "*(slides 1–2, 0:10–1:00)*", "*(slide 1), (0:10).*", f"{FENCE}\n{CAPTION}\n{FENCE}", f"Then:\n\n{CAPTION}",
        f"<!-- tal:check -->\n{CAPTION}",
    ):
        assert text(f"![A curve]({A})\n{caption}\n") == missing, caption
    assert text(f"See ![A curve]({A}) here.\n{CAPTION}") == missing
    assert text(f"`x` ![A curve]({A})\n{CAPTION}") == missing
    assert text(f"![A curve]({A})\n\n![A curve]({A})\n{CAPTION}") == missing
    assert text(f"![A curve]({A}) ![A curve]({A})\n{CAPTION}") == missing * 2
    # Both lines when both apply.
    assert text(f"![]({A})") == [f"line 1: {NO_TEXT.format(A)}", *missing]
