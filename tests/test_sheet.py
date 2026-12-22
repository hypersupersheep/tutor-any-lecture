"""The review sheet: its markup, its page, and the two browser passes. No test here uses the network."""
import pytest

from tutor_any_lecture import sheet
from tutor_any_lecture.cli import main
from tutor_any_lecture.unit import UnitPaths

CLEAN = """@tag FIN101 · 2026-10-06
# Time value of money
★ ## Growth
==£1 today > £1 next year== (0:54) (slide 2)
$$FV = PV(1+r)^n$$ << two years: $(1+r)^2$
- the rate is per [[period]], and **n** counts periods; it costs \\$5
>> Not $1+2r$
::: Worked example
!! Months, not years
:::
===
## Discounting
==divide== by $[[(1+r)^n]]$
"""


def write_sheet(unit, text):
    unit.mkdir(parents=True, exist_ok=True)
    UnitPaths(unit).review_sheet.write_text(text, encoding="utf-8", newline="\n")
    return unit


def details(text, name):
    return next(r.details for r in sheet.validate_sheet(text) if r.name == name)


def statuses(text):
    return [(r.name, r.status) for r in sheet.validate_sheet(text)]


# ---- the check (S3) -------------------------------------------------------------------


def test_unit_paths_of_the_review_sheet(tmp_path):
    paths = UnitPaths(tmp_path)
    assert paths.review_sheet == tmp_path / "review-sheet.md"
    assert paths.review_sheet_pdf == tmp_path / "review-sheet.pdf"
    assert paths.review_sheet_cloze_pdf == tmp_path / "review-sheet-cloze.pdf"


@pytest.mark.parametrize("text, detail", [
    ("", "the file is empty"),
    (" \n\n", "the file is empty"),
    ("# A\n# A", "line 2: the title (# ) may appear once; use ## for a section"),
    ("$$a", "line 1: a display formula is one line: $$...$$, optionally followed by << note"),
    ("$$a$$ and $$b$$", "line 1: a display formula is one line: $$...$$, optionally followed by << note"),
    ("$$$$", "line 1: a display formula is one line: $$...$$, optionally followed by << note"),
    ("$x", "line 1: an inline formula $...$ is not closed"),
    ("$x$ and $y", "line 1: an inline formula $...$ is not closed"),
    ("==a", "line 1: a highlight ==...== is not closed"),
    ("**a ==b** c==", "line 1: a highlight ==...== is not closed"),
    ("++x++", "line 1: ++...++ is not markup; use one ==...== per section"),
    ("so ++$x$++, then", "line 1: ++...++ is not markup; use one ==...== per section"),
    ("[[]]", "line 1: an answer [[...]] is empty, nested or not closed"),
    ("[[ ]]", "line 1: an answer [[...]] is empty, nested or not closed"),
    ("[[a [[b]] c]]", "line 1: an answer [[...]] is empty, nested or not closed"),
    ("[[a", "line 1: an answer [[...]] is empty, nested or not closed"),
    ("$x + [[y$", "line 1: an answer [[...]] is empty, nested or not closed"),
    ("$$x + [[]]$$", "line 1: an answer [[...]] is empty, nested or not closed"),
    ("::: Box\ninside", "line 1: the ::: box opened here is not closed"),
])
def test_validate_reports_each_markup_error(text, detail):
    assert details(text, "markup") == [detail]
    assert statuses(text) == [("markup", "FAIL"), ("highlights", "PASS")]


def test_markup_details_come_in_line_order():
    text = "::: Box\n$x\n++y++\n# A\n# B\n"
    assert [d.split(":")[0] for d in details(text, "markup")] == ["line 1", "line 2", "line 3", "line 5"]


@pytest.mark.parametrize("line", [
    "C++ and g++ are compilers",
    "costs \\$5",
    "$\\text{\\$5}$",
    "$$5\\$$$",
    "$$a$$ << see $b$",
    "f(x) = x**2",
    "[[E[X]]] and $[[E[X]]]$",
    "the half-open [[ [0, 1) ]]",
    "[[$x == y$]]",
    "a link [here](https://v.example/?a==b)",
])
def test_ordinary_text_is_not_a_markup_error(line):
    assert statuses(line) == [("markup", "PASS"), ("highlights", "PASS")]


def test_line_numbers_are_those_of_the_file():
    assert details("a\r\n\r\n$x\r\n", "markup") == ["line 3: an inline formula $...$ is not closed"]
    assert details("a\u2028b\x0cc\n$x", "markup") == ["line 2: an inline formula $...$ is not closed"]


def test_one_highlight_per_section():
    second = "line 5: a second highlight in section 'Growth'; keep one per section"
    assert details("# T\n## Growth\n==a==\n\n==b==\n", "highlights") == [second]
    assert statuses("## Growth\n==a==\n## Discounting\n==b==\n") == [("markup", "PASS"), ("highlights", "PASS")]
    assert statuses("## Growth\n$a == b$\n$a == b$\n") == [("markup", "PASS"), ("highlights", "PASS")]
    assert details("==a==\n==b==\n## Growth\n==c==\n", "highlights") == [
        "line 2: a second highlight before the first ## heading; keep one per section"]
    assert statuses("==a== ==b==") == [("markup", "PASS"), ("highlights", "FAIL")]


def test_highlights_are_counted_wherever_they_stand():
    text = "## Growth\n**so ==a==** \n$$x$$ << ==b==\n[[==c==]]\n"
    assert details(text, "highlights") == [
        f"line {n}: a second highlight in section 'Growth'; keep one per section" for n in (3, 4)]


def test_sheet_validate_command(tmp_path, capsys):
    unit = write_sheet(tmp_path / "课程 资料" / "第1周", CLEAN)
    argv = ["sheet", "validate", "--unit", str(unit)]
    assert main(argv) == 0
    assert capsys.readouterr().out == "PASS markup\nPASS highlights\n"
    write_sheet(unit, "++x++\n")
    assert main(argv) == 1
    assert capsys.readouterr().out == (
        "FAIL markup\n  line 1: ++...++ is not markup; use one ==...== per section\nPASS highlights\n")
    UnitPaths(unit).review_sheet.unlink()
    assert main(argv) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == f"review-sheet.md: not found in {unit}\n"


def test_a_sheet_that_is_not_utf8_is_one_line(tmp_path, capsys):
    UnitPaths(tmp_path).review_sheet.write_bytes(b"\xff\xfe\x00")
    assert main(["sheet", "validate", "--unit", str(tmp_path)]) == 1
    assert capsys.readouterr().err == "review-sheet.md: not valid UTF-8\n"
