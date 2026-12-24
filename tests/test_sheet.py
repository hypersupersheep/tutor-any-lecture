"""The review sheet: its markup, its page, and the two browser passes. No test here uses the network."""
import html
import json
import os
import re
import shutil
import socket
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

from conftest import fx
from tutor_any_lecture import citations, headless, markup, render_assets, sheet
from tutor_any_lecture.cli import main
from tutor_any_lecture.palette import load_palette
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
    ("A machine costs $5 and earns $3 a year.", f"line 1: {markup.PRICE}"),
    ("A $100 deposit and a $50 one.", f"line 1: {markup.PRICE}"),
    ("between $5–$10", f"line 1: {markup.PRICE}"),
    ("5 $ and 3 $", f"line 1: {markup.PRICE}"),
    ("pays $r=5%$ a year", f"line 1: {markup.PERCENT}"),
    ("$$100\\cdot 5% = 5$$ << note", f"line 1: {markup.PERCENT}"),
    ("$$x$$ << at $5%$", f"line 1: {markup.PERCENT}"),
    (r"$$a \\% b$$", f"line 1: {markup.PERCENT}"),  # a line break, then a comment
    ("==a", "line 1: a highlight ==...== is not closed"),
    ("**a ==b** c==", "line 1: a highlight ==...== is not closed"),
    ("++x++", "line 1: ++...++ is not markup; use one ==...== per section"),
    ("so ++$x$++, then", "line 1: ++...++ is not markup; use one ==...== per section"),
    ("[[]]", "line 1: an answer [[...]] is empty, nested or not closed"),
    ("[[ ]]", "line 1: an answer [[...]] is empty, nested or not closed"),
    ("[[a [[b]] c]]", "line 1: an answer [[...]] is empty, nested or not closed"),
    ("[[$x=[[y]]$]]", "line 1: an answer [[...]] is empty, nested or not closed"),
    ("so [[a $x$ and $[[y]]$ b]]", "line 1: an answer [[...]] is empty, nested or not closed"),
    ("[[a", "line 1: an answer [[...]] is empty, nested or not closed"),
    ("$x + [[y$", "line 1: an answer [[...]] is empty, nested or not closed"),
    ("$$x + [[]]$$", "line 1: an answer [[...]] is empty, nested or not closed"),
    ("::: Box\ninside", "line 1: the ::: box opened here is not closed"),
])
def test_validate_reports_each_markup_error(text, detail):
    assert details(text, "markup") == [detail]
    assert statuses(text) == [("markup", "FAIL"), ("highlights", "PASS")]


TEXT_BLANK = "a blank cannot stand inside \\text{...}: close the text before it"


@pytest.mark.parametrize("line", [
    r"so $x=\text{the [[rate]]}$",
    r"$$x=\mbox{the [[rate]]}$$ << a note",
    r"$\textbf {a {nested [[rate]]}}$",
    r"$\textit{a [[rate]] and a [[time]]}$",
    r"$\text[[rate]]$",
    r"$$\text{if $x$ is the [[rate]]}$$",
])
def test_a_blank_inside_the_text_of_a_formula_is_named(line):
    assert details(f"# T\n{line}\n", "markup") == [f"line 2: {TEXT_BLANK}"]


@pytest.mark.parametrize("line", [
    r"$x=\text{the }[[\text{rate}]]$",
    r"$x=\textit{the }[[r]] \text{ again}$",
    r"$\mathrm{[[x]]} + {\textstyle [[y]]} + \textcolor{red}{[[z]]}$",
    r"$$\text{if $[[x]]$ or \([[y]]\) is \{small\}} + [[z]]$$",
])
def test_a_blank_outside_the_text_of_a_formula_passes(line):
    assert statuses(line) == [("markup", "PASS"), ("highlights", "PASS")]


def test_markup_details_come_in_line_order():
    text = "::: Box\n$x\n++y++\n# A\n# B\n"
    assert [d.split(":")[0] for d in details(text, "markup")] == ["line 1", "line 2", "line 3", "line 5"]


@pytest.mark.parametrize("line", [
    "C++ and g++ are compilers",
    "costs \\$5",
    "$\\text{\\$5}$",
    "$$5\\$$$",
    "$5\\%$ of 5% and $x$, $y$: $x$",
    "costs \\$5 and earns \\$3 a year",
    "$$a$$ << see $b$",
    "so $a\\ $",
    "公式 $x$①",
    "f(x) = x**2",
    "[[E[X]]] and $[[E[X]]]$",
    "the half-open [[ [0, 1) ]]",
    "[[\\$5]] costs $x$",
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


# ---- the page (S2, S4, S5) ----------------------------------------------------------------


HAND = "fonts/PatrickHand-Regular-latin.woff2"
HAND_EXT = "fonts/PatrickHand-Regular-latin-ext.woff2"
WENKAI = "fonts/LXGWWenKai-Regular.ttf"
RED_PEN = "fonts/NanumPenScript-Regular-latin.woff2"
FONTS = {HAND: "Patrick Hand", HAND_EXT: "Patrick Hand", WENKAI: "LXGW WenKai", RED_PEN: "Nanum Pen Script"}


@pytest.fixture
def assets(tmp_path):
    names = ["katex-0.16.22/katex.min.js", "katex-0.16.22/katex.min.css", *FONTS]
    return {name: tmp_path / "资 料" / name for name in names}


@pytest.fixture
def build(assets):
    def build(text, cloze=False, lang="en"):
        return sheet.build_html(text, cloze=cloze, palette=load_palette(), assets=assets, lang=lang)

    return build


def rules(page):
    """(selector, body) of every CSS rule in the page's style element."""
    css = re.sub(r"/\*.*?\*/", "", page.split("<style>", 1)[1].split("</style>", 1)[0])
    return [(m[1].strip(), m[2]) for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css)]


def rule(page, selector):
    return next(body for name, body in rules(page) if name == selector)


@pytest.mark.parametrize("line, fragments", [
    ("## Growth", ['<div class="row h2">Growth</div>']),
    ("# Time value", ['<div class="title">Time value</div>']),
    (">> Not 1+2r", ['<div class="row red">Not 1+2r</div>']),
    ("> why?", ['<div class="row pencil">why?</div>']),
    ("- item", ['<div class="row li">item</div>']),
    ("!! Months, not years", ['<div class="row pitfall">Months, not years</div>']),
    ("★ Key", ['<div class="row star">Key</div>']),
    ("★ !! Key", ['<div class="row pitfall star">Key</div>']),
    ("==x== and **y**", ['<span class="hl">x</span> and <span class="em">y</span>']),
    ("==x **y**==", ['<span class="hl">x <span class="em">y</span></span>']),
    ("growth (0:54) (slide 2)", ['<span class="cite"><span class="src">(0:54)</span></span> <span class="cite"><span class="src">(slide 2)</span></span>']),
    ("增长（0:54）", ['增长<span class="cite"><span class="src">（0:54）</span></span>']),
    ("growth ([0:54](https://v.example/x?t=54))",
     ['<span class="src">(<a href="https://v.example/x?t=54">0:54</a>)</span>']),
    ("growth ([0:54](https://v.example/x?a=1&t=54), slide 2)",
     ['<span class="cite"><span class="src">(<a href="https://v.example/x?a=1&amp;t=54">0:54</a>,</span> '
      '<span class="src">slide 2)</span></span>']),
    ("growth ([3:06](https://v.example/x?t=1,2)–[3:54](https://v.example/x?t=3), 4:18，5:03)",
     ['<span class="src">(<a href="https://v.example/x?t=1,2">3:06</a>–<a href="https://v.example/x?t=3">3:54</a>,</span> '
      '<span class="src">4:18，</span><span class="src">5:03)</span>']),
    ("see [the **notes**](https://v.example/n) (not a time)",
     ['<div class="row">see the <span class="em">notes</span> (not a time)</div>']),
    ("costs \\$5", ['<span class="dollar">$</span>5']),
    ("a <b>", ["a &lt;b&gt;"]),
    ("$x^2$", ['<span class="m" data-line="1">x^2</span>']),
    ("$a<b$", ['<span class="m" data-line="1">a&lt;b</span>']),
    ("$$FV = PV(1+r)^n$$ << two years",
     ['<div class="fbox"><span class="m d" data-line="1">FV = PV(1+r)^n</span>', '<span class="note">two years</span>']),
    ("===", ['<div class="pagebreak"></div>']),
    ("a\n\nb", ['<div class="row">a</div>\n<div class="row"></div>\n<div class="row">b</div>']),
    ("::: Example\nx\n:::\ny", ['<div class="dash">\n<div class="row boxtitle">Example</div>\n<div class="row">x</div>\n'
                                '</div>\n<div class="row">y</div>']),
    (":::\nx\n:::", ['<div class="dash">\n<div class="row">x</div>\n</div>']),
    ("@tag FIN101 <1>", ['<div class="tag">FIN101 &lt;1&gt;</div>']),
])
def test_markup_becomes_blocks(build, line, fragments):
    page, answers = build(line)
    for fragment in fragments:
        assert fragment in page
    assert answers == []


def test_a_formula_without_a_note_has_none(build):
    assert 'class="note"' not in build("$$x$$")[0]


def test_inks_have_one_meaning_each(build, assets):
    page, _ = build(CLEAN, cloze=True)
    for name, selector in (("--red", ".red"), ("--hl", ".hl"), ("--src", ".src")):
        users = [s for s, body in rules(page) if f"var({name})" in body]
        assert users == [selector]
        assert page.count(f"var({name})") == rule(page, selector).count(f"var({name})")
    assert re.search(r"(?<![-\w])color: var\(--pen\);", rule(page, ".page"))
    for selector in (".pencil", ".note", ".tag", ".pageno"):
        assert re.search(r"(?<![-\w])color: var\(--pencil\);", rule(page, selector))
    palette = load_palette()
    assert "--pen: #1B2B4B" in page
    for variable, role in (("paper", "paper"), ("pen", "pen_ink"), ("pencil", "pencil"), ("red", "correction"),
                           ("hl", "highlight"), ("src", "source"), ("grid", "grid"), ("rule", "margin_rule")):
        assert f"--{variable}: {palette[role]};" in page
    assert set(re.findall(r"#[0-9A-Fa-f]{6}\b", page)) <= set(palette.values())
    assert "http://" not in page and "https://" not in page
    assert 'font-family: "Patrick Hand", "LXGW WenKai";' in rule(page, ".page")
    assert 'font-family: "Nanum Pen Script", "Patrick Hand", "LXGW WenKai";' in rule(page, ".red")
    assert 'font-family: "Patrick Hand", "LXGW WenKai";' in rule(page, ".src") and "font-size" not in rule(page, ".src")
    faces = [body for s, body in rules(page) if s == "@font-face"]
    assert len(faces) == 4
    assert ["size-adjust: 142%;" in body for body in faces] == [False, False, False, True]
    assert ["unicode-range: U+" in body for body in faces] == [True, True, False, False]
    for (name, family), body in zip(FONTS.items(), faces):
        assert f'font-family: "{family}";' in body and f'src: url("{assets[name].as_uri()}");' in body
    assert f'<link rel="stylesheet" href="{assets["katex-0.16.22/katex.min.css"].as_uri()}">' in page
    assert f'<script src="{assets["katex-0.16.22/katex.min.js"].as_uri()}"></script>' in page
    link = rule(page, ".src a")
    assert "color: inherit;" in link and "text-decoration: none;" in link


def test_page_template_holds_no_colour_and_no_address():
    text = (Path(sheet.__file__).parent / "data" / "sheet" / "page.html").read_text(encoding="utf-8")
    assert not re.search(r"#[0-9A-Fa-f]{6}\b", text)
    assert "http://" not in text and "https://" not in text


def test_placeholders_in_the_sheet_are_plain_text(build):
    page, _ = build("__ROOT__ and __KATEX_JS__")
    assert '<div class="row">__ROOT__ and __KATEX_JS__</div>' in page


def test_cloze_numbers_blanks_in_source_order(build):
    text = "# T\n[[alpha]] $x=[[\\beta]]$ [[compounding]]"
    page, answers = build(text, cloze=True)
    assert answers == ["alpha", "\\beta", "compounding"]
    assert '<span class="gap"><span class="blank" data-n="1"></span><span class="bn">1</span></span>' in page
    assert r'<span class="m" data-line="2">x=\blank{2}</span>' in page
    assert '<span class="gap"><span class="blank" data-n="3"></span><span class="bn">3</span></span>' in page
    before, after = page.split('<div class="answers">')
    assert before.rstrip().endswith('<div class="pagebreak"></div>')
    for answer in ("alpha", "\\beta", "compounding"):
        assert answer not in before and answer in after
    assert '<div class="row">1. alpha</div>' in after
    assert '<div class="row">2. <span class="m" data-line="2">\\beta</span></div>' in after
    assert '<div class="row">3. compounding</div>' in after
    assert build(text)[1] == answers


def test_cloze_blanks_every_place_an_answer_can_stand(build):
    text = "## [[one1]]\n==[[two2]]==\n$$x$$ << [[three3]]\n::: [[four4]]\n- [[$five5$]] (0:54)\n:::\n$$y=[[six6]]$$"
    page, answers = build(text, cloze=True)
    assert answers == ["one1", "two2", "three3", "four4", "$five5$", "six6"]
    before, after = page.split('<div class="answers">')
    assert not [a for a in answers if a.strip("$") in before]
    assert '<div class="row">5. <span class="m" data-line="5">five5</span></div>' in after


def test_plain_sheet_shows_answers_unmarked(build):
    page, answers = build("the [[compounding]] of $[[r]]^n$ and [[a <b>]]")
    assert '<div class="row">the compounding of <span class="m" data-line="1">{r}^n</span> and a &lt;b&gt;</div>' in page
    assert answers == ["compounding", "r", "a <b>"]
    assert '<span class="blank"' not in page and '<div class="answers">' not in page


@pytest.mark.parametrize("lang, heading", [("zh-CN", "答案"), ("ZH", "答案"), ("en", "Answers"), ("ja", "Answers")])
def test_answers_heading_follows_the_note_language(build, lang, heading):
    page, _ = build("[[x]]", cloze=True, lang=lang)
    assert f'<div class="answers">\n<div class="row h2">{heading}</div>' in page


def test_page_css_keeps_the_note_margin(build):
    page, _ = build("x")
    for text in ("@page { size: A4; margin: 0; }", "print-color-adjust: exact", "--sq: 5mm", "--gutter: 15mm",
                 "--margin: 50mm"):
        assert text in page
    line = rule(page, ".page::after")
    assert "right: var(--margin);" in line and "border-left: 0.3mm solid var(--rule);" in line


EXAMPLE = Path(__file__).resolve().parents[1] / "skills" / "handwritten-notes-pdf" / "examples" / "review-sheet.md"


def test_example_sheet_keeps_its_answers_secret(build):
    text = EXAMPLE.read_text(encoding="utf-8")
    _, answers = build(text)
    rest = text
    for answer in answers:
        assert f"[[{answer}]]" in rest, answer
        rest = rest.replace(f"[[{answer}]]", "[[]]", 1)
    assert len([answer for answer in answers if len(answer) >= 3]) >= 3
    assert [answer for answer in answers if len(answer) >= 3 and answer.casefold() in rest.casefold()] == []


def test_example_sheet_cites_what_its_note_cites():
    def cited(path):
        return {(c.kind, c.start, c.end) for c in citations.parse(path.read_text(encoding="utf-8"))}

    note = Path(sheet.__file__).parent / "data" / "sample" / "explanation.md"
    assert cited(EXAMPLE) and cited(EXAMPLE) - cited(note) == set()


def test_companion_example_validates(tmp_path, assets):
    unit = tmp_path / "unit"
    unit.mkdir()
    shutil.copy(EXAMPLE, unit / "review-sheet.md")
    assert [(r.name, r.status) for r in sheet.validate_unit(unit)] == [("markup", "PASS"), ("highlights", "PASS")]
    text = EXAMPLE.read_text(encoding="utf-8")
    page, answers = sheet.build_html(text, cloze=True, palette=load_palette(), assets=assets, lang="en")
    assert len(answers) >= 3
    in_formulas = re.findall(r"\$[^$\n]*\[\[(.+?)\]\][^$\n]*\$", text)
    assert in_formulas and set(in_formulas) <= set(answers)
    assert page.count(r"\blank{") == len(in_formulas)
    for s in ("@tag", "$$", "<<", ">> "):
        assert s in text, s
    assert len([line for line in text.splitlines() if line.startswith("##")]) >= 2


# ---- the pinned files (A1, A2) --------------------------------------------------------------


PROJECTS = {
    "KaTeX": ("MIT", "MIT License", "https://github.com/KaTeX/KaTeX"),
    "Patrick Hand": ("OFL-1.1", "SIL Open Font License 1.1", "https://github.com/google/fonts/tree/main/ofl/patrickhand"),
    "LXGW WenKai": ("OFL-1.1", "SIL Open Font License 1.1", "https://github.com/lxgw/LxgwWenKai"),
    "Nanum Pen Script": ("OFL-1.1", "SIL Open Font License 1.1",
                         "https://github.com/google/fonts/tree/main/ofl/nanumpenscript"),
}
FACES = """AMS-Regular Caligraphic-Bold Caligraphic-Regular Fraktur-Bold Fraktur-Regular Main-Bold Main-BoldItalic
    Main-Italic Main-Regular Math-BoldItalic Math-Italic SansSerif-Bold SansSerif-Italic SansSerif-Regular
    Script-Regular Size1-Regular Size2-Regular Size3-Regular Size4-Regular Typewriter-Regular""".split()


def test_sheet_assets_are_pinned_and_licensed():
    names = ["katex-0.16.22/katex.min.js", "katex-0.16.22/katex.min.css",
             *(f"katex-0.16.22/fonts/KaTeX_{face}.woff2" for face in FACES), *FONTS]
    assert len(names) == 26
    assert list(sheet.SHEET_ASSETS) == names
    assets = [a for a in render_assets.load_manifest() if a.name in names]
    assert [a.name for a in assets] == names
    assert [a.file for a in assets] == names
    assert [a.project for a in assets] == ["KaTeX"] * 22 + list(FONTS.values())
    assert all(a.licence == PROJECTS[a.project][0] for a in assets)
    assert all(a.url.startswith("https://") and "xiaolai" not in a.url.lower() for a in assets)
    notices = (Path(__file__).resolve().parents[1] / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    for project, (_, licence, source) in PROJECTS.items():
        section = notices.split(f"\n## {project}\n", 1)[1].split("\n## ", 1)[0]
        lines = section.splitlines()
        assert f"- Source: {source}" in lines and f"- License: {licence}" in lines
        fetched = lines[lines.index("- Fetched from:") + 1:]
        urls = [a.url for a in assets if a.project == project]
        assert fetched[:len(urls)] == [f"  - {url}" for url in urls]
    assert "xiaolai" not in notices.lower()


def test_fetch_maps_each_name_to_its_cached_file(monkeypatch):
    asked = []

    def ensure(names):
        asked.append(names)
        return [Path("cache") / name for name in names]

    monkeypatch.setattr(render_assets, "ensure", ensure)
    everything = "Łukasiewicz 复利\n>> no"
    assert sheet.fetch_sheet_assets(everything) == {name: Path("cache") / name for name in sheet.SHEET_ASSETS}
    assert asked == [list(sheet.SHEET_ASSETS)]


@pytest.mark.parametrize("text, fonts", [
    ("# Growth\r\n\t★ - 1–2 “x” … £5 €6 café (3:06–3:54)\n$$x^2$$ << n\u2009y\n", [HAND]),
    ("a >> b", [HAND]),
    ("- plain\n>> red", [HAND, RED_PEN]),
    ("★ >> red", [HAND, RED_PEN]),
    ("Łukasiewicz", [HAND, HAND_EXT]),
    ("Ł\n>> red", [HAND, HAND_EXT, RED_PEN]),
    ("复利", [HAND, WENKAI]),
    ("Привет", [HAND, WENKAI]),
    ("$x_{\\text{年}}$", [HAND, WENKAI]),
    ("a ★ in a line", [HAND, WENKAI]),
    ("Łukasiewicz 年", [HAND, HAND_EXT, WENKAI]),
])
def test_a_sheet_fetches_only_the_fonts_it_needs(monkeypatch, tmp_path, text, fonts):
    monkeypatch.setattr(render_assets, "ensure", lambda names: [tmp_path / name for name in names])
    assets = sheet.fetch_sheet_assets(text)
    assert list(assets) == [name for name in sheet.SHEET_ASSETS if name not in FONTS] + fonts
    assert len(assets) == 22 + len(fonts)
    page, _ = sheet.build_html(text, cloze=False, palette=load_palette(), assets=assets, lang="en")
    faces = [body for selector, body in rules(page) if selector == "@font-face"]
    assert [re.search(r'src: url\("([^"]*)"\)', body)[1] for body in faces] == [(tmp_path / n).as_uri() for n in fonts]


def test_no_font_with_a_doubtful_three(build):
    assert "Patrick Hand" in rule(build("x")[0], ".src")
    root, package = Path(__file__).resolve().parents[1], Path(sheet.__file__).parent
    for path in (package / "data" / "sheet" / "page.html", package / "sheet.py", package / "data" / "render_assets.json",
                 root / "THIRD_PARTY_NOTICES.md", root / "README.md", root / "README.zh-CN.md"):
        assert "xanh" not in path.read_text(encoding="utf-8").lower(), path.name


# ---- sheet render with the browser passes replaced (A2, B2, S6) -------------------------------


PDF = b"%PDF-1.4 a sheet\n"


def dom_of(status, body=""):
    return f'<html><head></head><body><div id="status">{html.escape(status)}</div>{body}</body></html>'


def file_of(uri):
    return Path(urllib.request.url2pathname(urllib.parse.urlsplit(uri).path))


class Passes:
    """A stand-in for ``sheet.browser_pass``: the first pass gives ``dom``, the second writes PDF."""

    def __init__(self):
        self.dom = dom_of("done pages=2 overflow=0")
        self.calls = []  # (the file's name, its text, the pass's flags, the timeout)
        self.fetches = 0
        self.fetched_for = None  # the text whose assets were asked for last

    def __call__(self, browser, uri, extra, timeout):
        page = file_of(uri)
        self.calls.append((page.name, page.read_text(encoding="utf-8"), list(extra), timeout))
        self.work = page.parent
        if "--dump-dom" in extra:
            return self.dom
        out = next(arg for arg in extra if arg.startswith("--print-to-pdf="))
        Path(out.split("=", 1)[1]).write_bytes(PDF)
        return ""


@pytest.fixture
def unit(tmp_path):
    return write_sheet(tmp_path / "课程 资料" / "第1周", CLEAN)


@pytest.fixture
def chrome_path(tmp_path, monkeypatch):
    path = tmp_path / "chrome"
    path.write_bytes(b"")
    monkeypatch.setenv("CHROME_PATH", str(path))
    return path


@pytest.fixture
def passes(chrome_path, assets, monkeypatch):
    fake = Passes()

    def fetch(text):
        fake.fetches += 1
        fake.fetched_for = text
        return assets

    monkeypatch.setattr(sheet, "browser_pass", fake)
    monkeypatch.setattr(sheet, "fetch_sheet_assets", fetch)
    return fake


def render(unit, *extra):
    return main(["sheet", "render", "--unit", str(unit), *extra])


def pdfs(unit):
    return sorted(p.name for p in unit.iterdir() if ".pdf" in p.name)


def test_render_offline_without_cached_assets_exits_3(unit, tmp_cfg, chrome_path, monkeypatch, capsys):
    def offline(*args, **kwargs):
        raise OSError("offline")

    monkeypatch.setattr(socket, "create_connection", offline)
    monkeypatch.setattr(socket, "getaddrinfo", offline)
    assert render(unit) == 3
    captured = capsys.readouterr()
    assert captured.out == ""
    assert len(captured.err.splitlines()) == 1
    assert captured.err.startswith("sheet render: katex-0.16.22/katex.min.js is not cached")
    assert "https://cdn.jsdelivr.net/npm/katex@0.16.22/dist/katex.min.js" in captured.err
    assert pdfs(unit) == []


def test_render_writes_the_pdf_and_prints_one_json_line(unit, passes, capsys):
    assert render(unit) == 0
    captured = capsys.readouterr()
    target = unit / "review-sheet.pdf"
    assert target.is_absolute() and captured.err == ""
    assert len(captured.out.splitlines()) == 1
    assert json.loads(captured.out) == {"path": str(target), "pages": 2, "overflow": 0}
    assert target.read_bytes() == PDF
    assert pdfs(unit) == ["review-sheet.pdf"]
    assert [call[0] for call in passes.calls] == ["page.html", "print.html"]
    assert [call[3] for call in passes.calls] == [120, 120]
    assert passes.calls[1][2][:2] == ["--no-pdf-header-footer", "--print-to-pdf-no-header"]
    assert not passes.work.exists()


def test_cloze_render_writes_the_cloze_pdf(unit, passes, capsys):
    assert render(unit, "--cloze") == 0
    assert json.loads(capsys.readouterr().out)["path"] == str(unit / "review-sheet-cloze.pdf")
    assert pdfs(unit) == ["review-sheet-cloze.pdf"]
    assert '<div class="answers">' in passes.calls[0][1]


@pytest.mark.parametrize("language, heading", [("zh", "答案"), ("en", "Answers"), (None, "Answers")])
def test_render_takes_the_language_from_the_plan(unit, passes, language, heading):
    if language:
        plan = json.loads(fx("units", "ok", "plan.json").read_text(encoding="utf-8"))
        text = json.dumps({**plan, "note_language": language})
        UnitPaths(unit).plan.write_text(text, encoding="utf-8", newline="\n")
    assert render(unit, "--cloze") == 0
    assert f'<div class="row h2">{heading}</div>' in passes.calls[0][1]
    assert f'<html lang="{language or "en"}">' in passes.calls[0][1]
    assert passes.fetched_for == f"{CLEAN}\n{heading}"  # the heading needs its font as the sheet's text does
    assert render(unit) == 0
    assert passes.fetched_for == CLEAN


def test_a_malformed_plan_ends_the_render(unit, passes, capsys):
    UnitPaths(unit).plan.write_text("{", encoding="utf-8", newline="\n")
    assert render(unit) == 1
    captured = capsys.readouterr()
    assert captured.err.startswith("plan.json: not valid JSON") and len(captured.err.splitlines()) == 1
    assert passes.calls == []


def test_overflow_is_warned(unit, passes, capsys):
    passes.dom = dom_of("done pages=1 overflow=2")
    assert render(unit) == 0
    captured = capsys.readouterr()
    assert captured.err == (
        "review-sheet.md: 2 formula(s) wider than the line; split a $$ line in two, "
        "and give a formula inside a text line a $$ line of its own\n")
    assert json.loads(captured.out) == {"path": str(unit / "review-sheet.pdf"), "pages": 1, "overflow": 2}


def test_render_keeps_an_existing_pdf(unit, passes, capsys):
    target = unit / "review-sheet.pdf"
    target.write_bytes(b"written on")
    assert render(unit) == 3
    assert capsys.readouterr().err == f"{target} already exists; rerun with --force to replace it\n"
    assert target.read_bytes() == b"written on"
    assert passes.calls == [] and passes.fetches == 0
    assert render(unit, "--force") == 0
    assert target.read_bytes() == PDF


def test_the_existing_pdf_is_found_before_the_sheet_is_read(tmp_path, passes, capsys):
    (tmp_path / "review-sheet-cloze.pdf").write_bytes(b"written on")
    assert render(tmp_path, "--cloze") == 3
    assert render(tmp_path) == 1
    assert capsys.readouterr().err.splitlines()[1] == f"review-sheet.md: not found in {tmp_path}"


def test_invalid_sheet_is_not_rendered(unit, passes, capsys):
    write_sheet(unit, "## Growth\n==a==\n==b==\n")
    assert render(unit) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and "FAIL highlights" in captured.err.splitlines()
    assert passes.calls == [] and passes.fetches == 0 and pdfs(unit) == []


def test_a_blank_inside_a_text_stops_the_render_before_the_browser(unit, passes, capsys):
    write_sheet(unit, "# T\n$x=\\text{the [[rate]]}$\n")
    assert render(unit, "--cloze") == 1
    assert f"line 2: {TEXT_BLANK}" in capsys.readouterr().err
    assert passes.calls == [] and passes.fetches == 0 and pdfs(unit) == []


def test_cloze_needs_an_answer(unit, passes, capsys):
    write_sheet(unit, "## Growth\n")
    assert render(unit, "--cloze") == 1
    assert capsys.readouterr().err == "review-sheet.md: --cloze needs at least one [[answer]]\n"
    assert passes.calls == [] and passes.fetches == 0
    assert render(unit) == 0


def test_no_browser_exits_3(unit, passes, monkeypatch, capsys):
    def must_not_run(url):
        raise AssertionError("nothing is fetched without a browser")

    monkeypatch.setattr(headless, "find_browser", lambda: None)
    monkeypatch.setattr(render_assets, "download", must_not_run)
    assert render(unit) == 3
    assert capsys.readouterr().err == (
        "sheet render: no Chromium-family browser found; install Chrome, Chromium or Edge, "
        "or set CHROME_PATH to the browser executable\n")
    assert passes.calls == [] and passes.fetches == 0


def test_page_error_is_reported_at_once(unit, passes, capsys):
    passes.dom = dom_of(r"error: line 4: KaTeX could not render \bad: Undefined control sequence")
    assert render(unit) == 1
    assert capsys.readouterr().err == (
        "review-sheet.md: the page reported an error: "
        "line 4: KaTeX could not render \\bad: Undefined control sequence\n")
    assert len(passes.calls) == 1
    assert pdfs(unit) == [] and not passes.work.exists()


@pytest.mark.parametrize("dom, status", [
    (dom_of("running"), "running"),
    ("<html><body></body></html>", ""),
    ("", ""),
], ids=["running", "no-status", "empty"])
def test_unfinished_page_is_named(unit, passes, capsys, dom, status):
    passes.dom = dom
    assert render(unit) == 1
    assert capsys.readouterr().err == f"review-sheet.md: the page did not finish rendering (status '{status}')\n"
    assert len(passes.calls) == 1


@pytest.mark.parametrize("doctype", ["", "<!DOCTYPE html>\n"])
def test_print_page_has_no_script(unit, passes, doctype):
    body = '<p id="kept">图</p><script src="a.js"></script><SCRIPT>\nlet a = "<p>";\n</SCRIPT><p>end</p>'
    passes.dom = doctype + dom_of("done pages=1 overflow=0", body)
    assert render(unit) == 0
    name, text, extra, _ = passes.calls[1]
    assert name == "print.html" and text.startswith("<!DOCTYPE html>\n<html>")
    assert text.count("<!DOCTYPE") == 1
    assert '<p id="kept">图</p><p>end</p>' in text and "<script" not in text.lower()


def test_a_browser_that_writes_no_pdf_is_one_line(unit, passes, monkeypatch, capsys):
    monkeypatch.setattr(sheet, "browser_pass", lambda *args: passes.dom)
    assert render(unit) == 1
    assert capsys.readouterr().err == "sheet render: the browser wrote no PDF\n"
    assert pdfs(unit) == []


def test_a_pdf_that_cannot_be_replaced_is_one_line(unit, passes, monkeypatch, capsys):
    target = unit / "review-sheet.pdf"
    target.write_bytes(b"written on")

    def held(src, dst):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(headless.os, "replace", held)
    assert render(unit, "--force") == 1
    captured = capsys.readouterr()
    assert captured.err.startswith(f"sheet render: could not write {target}: ")
    assert len(captured.err.splitlines()) == 1
    assert target.read_bytes() == b"written on" and pdfs(unit) == ["review-sheet.pdf"]


# ---- the two passes, with a fake browser (B1) ---------------------------------------------------


posix_only = pytest.mark.skipif(os.name == "nt", reason="the fake browser is a POSIX script")
FAKE_BROWSER = """#!{python}
import json, pathlib, sys, time
args = sys.argv[1:]
with open({log!r}, "a", encoding="utf-8") as f:
    f.write(json.dumps(args) + "\\n")
time.sleep({sleep})
if "--dump-dom" in args:
    print('<html><body><div id="status">done pages=1 overflow=0</div></body></html>')
for arg in args:
    if arg.startswith("--print-to-pdf="):
        pathlib.Path(arg.split("=", 1)[1]).write_bytes(b"%PDF-1.4 fake")
"""


@pytest.fixture
def fake_browser(tmp_path, assets, monkeypatch):
    """Installs the fake as CHROME_PATH; returns a function giving the arguments of each run."""
    log = tmp_path / "log.jsonl"
    monkeypatch.setattr(sheet, "fetch_sheet_assets", lambda text: assets)

    def install(sleep=0):
        path = tmp_path / "fake-chrome"
        text = FAKE_BROWSER.format(python=sys.executable, log=str(log), sleep=sleep)
        path.write_text(text, encoding="utf-8", newline="\n")
        path.chmod(0o755)
        monkeypatch.setenv("CHROME_PATH", str(path))
        return lambda: [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]

    return install


@posix_only
def test_browser_passes_use_only_command_line_flags(unit, fake_browser):
    runs = fake_browser()
    assert render(unit) == 0
    first, second = runs()
    for args in (first, second):
        for flag in ("--headless=new", "--host-resolver-rules=MAP * ~NOTFOUND", "--allow-file-access-from-files"):
            assert flag in args
        profile = next(a for a in args if a.startswith("--user-data-dir=")).split("=", 1)[1]
        assert profile and not Path(profile).exists()
        assert not [a for a in args if a.startswith("--remote-debugging")]
    assert "--dump-dom" in first
    assert first[-1].startswith("file:") and first[-1].endswith("page.html")
    assert [a for a in second if a.startswith("--print-to-pdf=")]
    assert second[-1].startswith("file:") and second[-1].endswith("print.html")
    assert not file_of(second[-1]).parent.exists()
    assert (unit / "review-sheet.pdf").read_bytes() == b"%PDF-1.4 fake"


@posix_only
def test_browser_timeout_is_one_line(unit, fake_browser, monkeypatch, capsys):
    monkeypatch.setattr(sheet, "BROWSER_TIMEOUT_S", 1)
    fake_browser(sleep=10)
    start = time.monotonic()
    assert render(unit) == 1
    assert time.monotonic() - start < 8
    err = capsys.readouterr().err
    assert len(err.splitlines()) == 1
    assert err.startswith("sheet render: ") and "did not finish within" in err


# ---- a real browser, where one is installed (S7) ----------------------------------------------------


SYSTEM_FONTS = ("/System/Library/Fonts/Supplemental/Arial.ttf", "C:/Windows/Fonts/arial.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans.ttf")
# Like KaTeX, it sets a formula in a .katex as pieces that never break, and a line may end after a "+". \tall is a box of 15 mm.
KATEX_STUB = r"""window.katex = {render: (tex, el) => {
  if (tex.includes("\\bad")) throw new Error("Undefined control sequence");
  el.textContent = "";
  const formula = el.appendChild(document.createElement("span"));
  formula.className = "katex";
  for (const piece of tex.split(/(?<=\+)/)) {
    const base = formula.appendChild(document.createElement("span"));
    base.textContent = piece;
    base.style.cssText = "display: inline-block; white-space: nowrap";
  }
  if (tex === "\\tall") el.style.cssText = "box-sizing: border-box; height: 15mm";
}};
"""


@pytest.fixture
def real_browser(tmp_path, monkeypatch):
    """The installed browser with a stub KaTeX and one system font for all; returns the asset map."""
    if headless.find_browser() is None:
        pytest.skip("no Chromium-family browser")
    font = next((path for path in SYSTEM_FONTS if Path(path).is_file()), None)
    if font is None:
        pytest.skip("none of the system fonts this test knows is installed")
    folder = tmp_path / "assets"
    folder.mkdir()
    files = {sheet.KATEX_JS: folder / "katex.min.js", sheet.KATEX_CSS: folder / "katex.min.css"}
    files[sheet.KATEX_JS].write_text(KATEX_STUB, encoding="utf-8", newline="\n")
    files[sheet.KATEX_CSS].write_text("", encoding="utf-8")
    for name in FONTS:
        files[name] = folder / Path(name).name
        shutil.copyfile(font, files[name])
    monkeypatch.setattr(sheet, "fetch_sheet_assets", lambda text: files)
    return files


def read_pdf(path):
    """(page sizes, the text of each page, the rightmost x1 of any character)"""
    import pdfplumber

    with pdfplumber.open(path) as pdf:
        sizes = [(page.width, page.height) for page in pdf.pages]
        texts = [page.extract_text() for page in pdf.pages]
        right = max(char["x1"] for page in pdf.pages for char in page.chars)
    return sizes, texts, right


def test_real_browser_renders_both_versions(unit, real_browser, capsys):
    write_sheet(unit, "# Growth\n## Interest\nInterest on interest is [[compounding]] " + "and on it goes " * 12 +
                "\n$$FV = PV(1+r)^n$$ << two years\n## Rates\n>> Not 1+2r\n")
    assert render(unit) == 0
    captured = capsys.readouterr()
    out = json.loads(captured.out)
    assert captured.err == "" and out["overflow"] == 0
    sizes, texts, right = read_pdf(out["path"])
    assert len(sizes) == out["pages"] == 1
    assert all(abs(w - 595) <= 2 and abs(h - 842) <= 2 for w, h in sizes)
    assert right <= 455
    assert "compounding" in texts[0]
    assert render(unit, "--cloze") == 0
    out = json.loads(capsys.readouterr().out)
    sizes, texts, right = read_pdf(out["path"])
    assert len(sizes) == out["pages"] == 2
    assert right <= 455
    assert "compounding" not in texts[0]
    assert "Answers" in texts[-1] and "compounding" in texts[-1]


def test_real_browser_reports_a_bad_formula_at_once(unit, real_browser, capsys):
    write_sheet(unit, "# T\n\n$$\\bad$$\n")
    start = time.monotonic()
    assert render(unit) == 1
    assert time.monotonic() - start < 60
    err = capsys.readouterr().err
    assert len(err.splitlines()) == 1 and "line 3: KaTeX could not render" in err


def test_real_browser_reports_a_font_that_did_not_load(unit, real_browser, capsys):
    for name in FONTS:
        real_browser[name].write_bytes(b"not a font")
    assert render(unit) == 1
    err = capsys.readouterr().err
    assert len(err.splitlines()) == 1
    assert "did not load" in err and "Patrick Hand" in err


def test_real_browser_reports_a_missing_katex(unit, real_browser, capsys):
    real_browser[sheet.KATEX_JS].unlink()
    assert render(unit) == 1
    assert capsys.readouterr().err == "review-sheet.md: the page reported an error: KaTeX did not load\n"


def test_real_browser_loses_nothing_at_the_page_ends(unit, real_browser, capsys):
    rows = "\n".join(f"- row{n:03d}" for n in range(70))
    box = "\n".join(f"in{n:03d}" for n in range(40))
    write_sheet(unit, f"{rows}\n::: Box\n{box}\n===\nafter\n:::\n===\n\n## End\n[[answer]]\n===\n")
    assert render(unit, "--cloze") == 0
    out = json.loads(capsys.readouterr().out)
    sizes, texts, _ = read_pdf(out["path"])
    assert len(sizes) == out["pages"]
    words = " ".join(texts).split()
    for word in [f"row{n:03d}" for n in range(70)] + [f"in{n:03d}" for n in range(40)] + ["after", "End", "Answers"]:
        assert words.count(word) == 1
    assert [text.split()[0] for text in texts[-4:]] == ["in025", "after", "End", "Answers"]
    assert all(len(text.split()) > 3 for text in texts)  # no page holds its number alone


def test_real_browser_keeps_a_heading_with_its_text(unit, real_browser, capsys):
    rows = "\n".join(f"- row{n:03d}" for n in range(26))  # a page holds 27 lines
    write_sheet(unit, f"{rows}\n## Late\nafter\n")
    assert render(unit) == 0
    _, texts, _ = read_pdf(json.loads(capsys.readouterr().out)["path"])
    assert "row025" in texts[0] and "Late" not in texts[0]
    assert texts[1].split()[:2] == ["Late", "after"]


def tokens(name, count):
    """Words so wide that each takes a line of its own, in a heading too, whichever system font is used."""
    return [f"{name}{n:02d}" + "0" * 26 for n in range(count)]


@pytest.mark.parametrize("heading, last", [(["Late"], "in023"), (tokens("h", 3), "in021")], ids=["one line", "three lines"])
def test_real_browser_cuts_a_long_box_to_fit_under_its_heading(unit, real_browser, capsys, heading, last):
    box = [f"in{n:03d}" for n in range(40)]
    write_sheet(unit, "before\n## " + " ".join(heading) + "\n::: Box\n" + "\n".join(box) + "\n:::\nafter\n")
    assert render(unit) == 0
    out = json.loads(capsys.readouterr().out)
    _, texts, _ = read_pdf(out["path"])
    pages = [text.split()[:-3] for text in texts]  # without the page's number, "2 / 3"
    assert out["overflow"] == 0
    assert pages[0] == ["before"]
    assert pages[1][:len(heading) + 2] == [*heading, "Box", "in000"]
    assert pages[1][-1] == last  # one more line would leave the 54 squares of the page
    assert sum(pages, []) == ["before", *heading, "Box", *box, "after"]


def test_real_browser_leaves_a_heading_that_does_not_fit_above_its_text(unit, real_browser, capsys):
    heading, words = tokens("h", 3), tokens("w", 26)  # 6 and 52 squares; a page holds 54
    write_sheet(unit, "before\n## " + " ".join(heading) + "\n" + " ".join(words) + "\n")
    assert render(unit) == 0
    _, texts, _ = read_pdf(json.loads(capsys.readouterr().out)["path"])
    assert [text.split()[:-3] for text in texts] == [["before", *heading], words]


def test_real_browser_names_a_block_taller_than_a_page(unit, real_browser, capsys):
    write_sheet(unit, "start " + "word " * 3000)
    assert render(unit) == 1
    err = capsys.readouterr().err
    assert len(err.splitlines()) == 1 and "taller than a page" in err and "start word" in err


def test_real_browser_counts_a_formula_that_stays_too_wide(unit, real_browser, capsys):
    write_sheet(unit, f"$${'x' * 300}$$\n$${'y' * 60}$$\n")
    assert render(unit) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out)["overflow"] == 1
    assert captured.err.startswith("review-sheet.md: 1 formula(s) wider than the line; split a $$ line in two, ")


# ---- what the finished page looks like: positions read from it, not from its source ---------------------


def look(tmp_path, files, text, script, cloze=False, lang="en"):
    """The value of the JavaScript function body ``script`` on the finished page, the one that is printed."""
    def dump(name, page):
        path = tmp_path / name
        path.write_text(page, encoding="utf-8", newline="\n")
        return sheet.browser_pass(headless.find_browser(), path.as_uri(), ["--dump-dom"], 60)

    page, _ = sheet.build_html(text, cloze=cloze, palette=load_palette(), assets=files, lang=lang)
    dom = dump("look-1.html", page)
    assert '<div id="status">done ' in dom
    probe = """<script>
const all = (selector, root = document) => [...root.querySelectorAll(selector)];
const box = (el) => { const r = document.createRange(); r.selectNodeContents(el); return r.getBoundingClientRect(); };
const size = (el) => parseFloat(getComputedStyle(el).fontSize);
Promise.all([...document.fonts].map((face) => face.load())).then(() => {
  document.getElementById("status").textContent = JSON.stringify((() => { %s })());
});
</script></body>""" % script
    dom = dump("look-2.html", sheet._print_page(dom).replace("</body>", probe))
    return json.loads(html.unescape(re.search(r'<div id="status">(.*?)</div>', dom, re.DOTALL)[1]))


@pytest.mark.parametrize("lang, turned", [("ar", True), ("en", False)])
def test_a_language_from_right_to_left_starts_at_the_right(tmp_path, real_browser, lang, turned):
    rows = look(tmp_path, real_browser, "- DNA هو الحامل، و $x+y$ هي النتيجة\n", """
        const at = (el, from, to) => {
            const r = document.createRange(); r.setStart(el, from); r.setEnd(el, to); return r.getBoundingClientRect(); };
        return all(".li").map((li) => at(li.firstChild, 0, 3).left > at(li.lastChild, 4, 11).left);""", lang=lang)
    assert rows == [turned]


# The left end of each character, but the spaces, in the elements of ``selector``.
LEFTS = """return all("%s").map((el) => {
  const lefts = [], walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), r = document.createRange();
  for (let t = walk.nextNode(); t; t = walk.nextNode()) for (let i = 0; i < t.length; i++) {
    r.setStart(t, i); r.setEnd(t, i + 1);
    if (r.toString().trim()) lefts.push(r.getBoundingClientRect().left);
  }
  return lefts;
});"""


def test_a_citation_in_arabic_reads_from_left_to_right(tmp_path, real_browser):
    text = "- نص قصير (3:06–3:54) ثم (3:06–3:54, 1:05:03–1:05:51, slide 12) نهاية\n"
    alone, *parts = look(tmp_path, real_browser, text, LEFTS % ".src", lang="ar")
    assert len(alone) == len("(3:06–3:54)") and len(parts) == 3
    for lefts in (alone, sum(parts, [])):
        assert lefts == sorted(lefts)


@pytest.mark.parametrize("lang, piece", [("ar", "isolate"), ("en", "normal"), ("zh", "normal")])
def test_a_citation_is_a_piece_of_its_own_only_where_the_text_turns(tmp_path, real_browser, lang, piece):
    """Elsewhere it stands in the text as ever: isolated, "）" and the "，" after it would stand further apart."""
    found = look(tmp_path, real_browser, "增长（3:06），再 [[x]]\n", """return all(".cite, .gap").map(
        (el) => getComputedStyle(el).unicodeBidi);""", cloze=True, lang=lang)
    assert found == [piece, piece]


def test_a_formula_in_arabic_reads_from_left_to_right(tmp_path, real_browser):
    [lefts] = look(tmp_path, real_browser, "- نص $x+y+z$ نهاية\n", LEFTS % ".m", lang="ar")
    assert len(lefts) == 5 and lefts == sorted(lefts)


@pytest.mark.parametrize("word", ["نص", "DNA"])  # the word on both sides of the blank
def test_the_number_of_a_blank_keeps_its_distance_in_arabic(tmp_path, real_browser, word):
    [apart] = look(tmp_path, real_browser, f"- {word} [[كلمة]] {word}\n", """return all(".gap").map((gap) =>
        (gap.children[0].getBoundingClientRect().left - box(gap.children[1]).right) / size(gap));""", cloze=True, lang="ar")
    assert apart == pytest.approx(0.15, abs=0.02)


def shifted(tail, count=60):
    """Lines whose ``tail`` starts a little further right each time, so that it meets the line's end everywhere."""
    return "".join(f"- {'n ' * k}{tail}\n" for k in range(count))


@pytest.mark.parametrize("lang", ["en", "ar"])
def test_a_time_range_never_breaks(tmp_path, real_browser, lang):
    text = shifted("(3:06–3:54, 1:05:03–1:05:51, slide 12)")
    rows = look(tmp_path, real_browser, text, """return all(".li").map((li) => all(".src", li).map(
        (part) => [part.textContent, part.getClientRects().length, part.getBoundingClientRect().top]));""", lang=lang)
    assert len(rows) == 60
    for row in rows:
        assert [(part, lines) for part, lines, _ in row] == [("(3:06–3:54,", 1), ("1:05:03–1:05:51,", 1), ("slide 12)", 1)]
    # it does break between two parts, after either comma
    assert any(a[2] < b[2] for a, b, _ in rows) and any(b[2] < c[2] for _, b, c in rows)


BLANKS = """return all(".gap").map((gap) => {
  const [blank, number] = gap.children, line = blank.getBoundingClientRect(), n = box(number);
  return {n: number.textContent, width: line.width / size(gap), apart: (n.left - line.right) / size(gap),
          size: size(number) / size(gap), beside: n.top < line.bottom && line.bottom < n.bottom + 1,
          answer: (() => {
            const row = all(".answers .row:not(.h2)")[number.textContent - 1], r = document.createRange();
            r.setStart(row.firstChild, number.textContent.length + 2);
            r.setEndAfter(row.lastChild);
            return r.getBoundingClientRect().width / size(row);
          })()};
});"""


def test_a_blank_keeps_its_number(tmp_path, real_browser):
    text = shifted("[[compounding]], and") + "# [[of]] a title\n## [[deposits]]\n>> **[[a word]]**\n[[a $x+y$ b]]\n"
    blanks = look(tmp_path, real_browser, text, BLANKS, cloze=True)
    assert [blank["n"] for blank in blanks] == [str(n) for n in range(1, 65)]
    for blank in blanks:
        assert blank["beside"], blank
        assert blank["apart"] == pytest.approx(0.15, abs=0.02), blank
        assert blank["size"] == pytest.approx(0.62, abs=0.01), blank
        assert blank["width"] >= 2.19, blank
        # the answer as it would stand in that line: in the red pen, which is set at 142%, it is wider than in the list
        answer = blank["answer"] * (1.42 if blank["n"] == "63" else 1)
        assert blank["width"] < 2.21 or answer - 0.02 <= blank["width"] <= 1.25 * answer, blank
    assert blanks[60]["width"] == pytest.approx(2.2, abs=0.01)


def test_a_blank_longer_than_a_line_stays_in_the_column(tmp_path, real_browser):
    text = f"- [[{'long ' * 40}answer]] end\n"
    [[number, end]] = look(tmp_path, real_browser, text, """return all(".gap").map((gap) =>
        [box(gap).right, gap.closest(".li").getBoundingClientRect().right]);""", cloze=True)
    assert number <= end


@pytest.fixture
def pinned():
    """Gives the pinned assets a test names, where this machine has them cached; nothing is fetched."""
    if headless.find_browser() is None:
        pytest.skip("no Chromium-family browser")

    def files(names):
        manifest = {asset.name: asset for asset in render_assets.load_manifest()}
        missing = [name for name in names if not render_assets.is_cached(manifest[name])]
        if missing:
            pytest.skip(f"not cached on this machine: {', '.join(missing)}")
        return {name: render_assets.cache_dir() / manifest[name].file for name in names}

    return files


def test_a_blank_in_a_formula_is_like_one_in_text(tmp_path, pinned):
    text = "$$P[[(1+r)^n]]$$\nso $x^{[[k]]}$ and $\\frac{1}{[[1+r+r^2+r^3]]}$\n"
    files = pinned([name for name in sheet.SHEET_ASSETS if name not in FONTS] + [HAND])  # KaTeX and the Latin letters
    blanks = look(tmp_path, files, text, """return all(".m .bn").map((number) => {
      const m = number.closest(".m"), row = size(m), n = box(number);
      const lines = all(".rule", m).map((rule) => rule.getBoundingClientRect()).filter((r) => r.width);
      const line = lines[all(".bn", m).indexOf(number)];
      const answer = all(".answers .row .m .katex-html")[number.textContent - 1];
      return {width: line.width / row, answer: box(answer).width / row, height: line.height / row,
              apart: (n.left - line.right) / row, size: size(number) / row, beside: n.top < line.bottom && line.bottom < n.bottom + 1};
    });""", cloze=True)
    assert len(blanks) == 3
    for blank in blanks:
        assert blank["beside"], blank
        assert blank["apart"] == pytest.approx(0.15, abs=0.03), blank
        assert blank["size"] == pytest.approx(0.62, abs=0.01), blank
        assert blank["height"] < 0.1, blank
    assert blanks[0]["answer"] - 0.02 <= blanks[0]["width"] <= 1.25 * blanks[0]["answer"]
    assert blanks[1]["width"] == pytest.approx(2.2 * 1.21, abs=0.03)  # an em of a formula is 1.21 em of the text
    assert 0.5 * blanks[2]["answer"] <= blanks[2]["width"] <= 0.7 * blanks[2]["answer"]  # a small fraction's size and spaces


def test_a_star_keeps_its_dash(tmp_path, real_browser):
    text = f"★ - {'item ' * 40}\n- item\n★ item\n"
    marks = look(tmp_path, real_browser, text, """return all(".row:not(:empty)").map((row) => ["::before", "::after"].map((which) => {
      const style = getComputedStyle(row, which);
      return style.content === "none" ? null : [JSON.parse(style.content), Math.sign(parseFloat(style.left)), parseFloat(style.top)];
    }));""")
    assert marks == [[["★", -1, 0], ["–", 1, 0]], [None, ["–", 1, 0]], [["★", -1, 0], None]]


@pytest.mark.parametrize("rows", [25, 26])  # a page holds 27 lines: the empty one is the last, or has no room
def test_a_heading_goes_with_its_block_over_an_empty_line(unit, real_browser, capsys, rows):
    write_sheet(unit, "\n".join(f"- row{n:03d}" for n in range(rows)) + "\n## Late\n\nafter\n")
    assert render(unit) == 0
    _, texts, _ = read_pdf(json.loads(capsys.readouterr().out)["path"])
    assert len(texts) == 2
    assert f"row{rows - 1:03d}" in texts[0] and "Late" not in texts[0]
    assert texts[1].split()[:2] == ["Late", "after"]


def test_a_heading_goes_with_a_long_box_over_an_empty_line(unit, real_browser, capsys):
    box = [f"in{n:03d}" for n in range(40)]
    write_sheet(unit, "before\n## Late\n\n::: Box\n" + "\n".join(box) + "\n:::\nafter\n")
    assert render(unit) == 0
    _, texts, _ = read_pdf(json.loads(capsys.readouterr().out)["path"])
    pages = [text.split()[:-3] for text in texts]  # without the page's number, "2 / 3"
    assert pages[0] == ["before"] and pages[1][:3] == ["Late", "Box", "in000"]
    assert sum(pages, []) == ["before", "Late", "Box", *box, "after"]


def test_a_heading_goes_with_a_block_that_leaves_no_room_for_the_empty_line(unit, real_browser, capsys):
    words = tokens("w", 26)  # 52 squares; with the heading's two the page is full
    write_sheet(unit, "before\n## Late\n\n" + " ".join(words) + "\n")
    assert render(unit) == 0
    _, texts, _ = read_pdf(json.loads(capsys.readouterr().out)["path"])
    assert [text.split()[:-3] for text in texts] == [["before"], ["Late", *words]]


@pytest.mark.parametrize("lang", ["en", "ar"])
@pytest.mark.parametrize("line, overflow", [
    (f"- so ${'x' * 300}$ ends", 1),
    (f"!! ${'x' * 300}$", 1),
    (f"$$a$$ << ${'x' * 300}$", 1),
    (f"- so ${'x + ' * 100}x$ ends", 0),
    (f"- {'so ' * 30}${'x' * 30}$ ends", 0),
])
def test_a_long_inline_formula_counts(unit, real_browser, capsys, line, overflow, lang):
    plan = json.loads(fx("units", "ok", "plan.json").read_text(encoding="utf-8"))
    UnitPaths(unit).plan.write_text(json.dumps({**plan, "note_language": lang}), encoding="utf-8", newline="\n")
    write_sheet(unit, f"# T\n{line}\n")
    assert render(unit) == 0
    assert json.loads(capsys.readouterr().out)["overflow"] == overflow


def test_two_boxes_do_not_share_a_border(tmp_path, real_browser):
    text = "!! one\n!! two\n::: three\n:::\n:::\nfour\n:::\n$$\\tall$$\n$$\\tall$$\n!! five\n"
    boxes = look(tmp_path, real_browser, text, """return all(".pitfall, .dash, .d").map((el) => {
      const r = el.getBoundingClientRect(), border = getComputedStyle(el, "::after"), em = size(document.querySelector(".page"));
      const [top, bottom] = el.matches(".d") ? [0, 0] : [parseFloat(border.top), parseFloat(border.bottom)];
      return [(r.top + top) / em, (r.bottom - bottom) / em];
    });""")
    assert len(boxes) == 7
    assert all(lower[0] - upper[1] >= 0.3 for upper, lower in zip(boxes, boxes[1:]))
