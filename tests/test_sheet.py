"""The review sheet: its markup, its page, and the two browser passes. No test here uses the network."""
import re
from pathlib import Path

import pytest

from tutor_any_lecture import render_assets, sheet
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


# ---- the page (S2, S4, S5) ----------------------------------------------------------------


FONTS = {
    "Patrick Hand": "fonts/PatrickHand-Regular-latin.woff2",
    "LXGW WenKai": "fonts/LXGWWenKai-Regular.ttf",
    "Nanum Pen Script": "fonts/NanumPenScript-Regular-latin.woff2",
    "Xanh Mono": "fonts/XanhMono-Regular-latin.woff2",
}


@pytest.fixture
def assets(tmp_path):
    names = ["katex-0.16.22/katex.min.js", "katex-0.16.22/katex.min.css", *FONTS.values()]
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
    ("growth (0:54) (slide 2)", ['<span class="src">(0:54)</span>', '<span class="src">(slide 2)</span>']),
    ("增长（0:54）", ['增长<span class="src">（0:54）</span>']),
    ("growth ([0:54](https://v.example/x?t=54))",
     ['<span class="src">(<a href="https://v.example/x?t=54">0:54</a>)</span>']),
    ("growth ([0:54](https://v.example/x?a=1&t=54), slide 2)",
     ['<span class="src">(<a href="https://v.example/x?a=1&amp;t=54">0:54</a>, slide 2)</span>']),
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
    assert 'font-family: "Nanum Pen Script", "LXGW WenKai";' in rule(page, ".red")
    assert 'font-family: "Xanh Mono", "LXGW WenKai";' in rule(page, ".src")
    faces = [body for s, body in rules(page) if s == "@font-face"]
    assert len(faces) == 4
    for (family, name), body in zip(FONTS.items(), faces):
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
    assert '<span class="blank" style="width:3.0em"></span><sub class="bn">1</sub>' in page
    assert r"\underset{\scriptscriptstyle 2}{\underline{\hspace{3.0em}}}" in page
    assert '<span class="blank" style="width:6.6em"></span><sub class="bn">3</sub>' in page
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


@pytest.mark.parametrize("answer, width", [
    ("ab", "3.0"), ("compounding", "6.6"), ("复利计算公式", "6.0"), ("x" * 32, "12.0"),
])
def test_blank_width(build, answer, width):
    page, _ = build(f"[[{answer}]]", cloze=True)
    assert f'<span class="blank" style="width:{width}em"></span>' in page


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


# ---- the pinned files (A1, A2) --------------------------------------------------------------


PROJECTS = {
    "KaTeX": ("MIT", "MIT License", "https://github.com/KaTeX/KaTeX"),
    "Patrick Hand": ("OFL-1.1", "SIL Open Font License 1.1", "https://github.com/google/fonts/tree/main/ofl/patrickhand"),
    "LXGW WenKai": ("OFL-1.1", "SIL Open Font License 1.1", "https://github.com/lxgw/LxgwWenKai"),
    "Nanum Pen Script": ("OFL-1.1", "SIL Open Font License 1.1",
                         "https://github.com/google/fonts/tree/main/ofl/nanumpenscript"),
    "Xanh Mono": ("OFL-1.1", "SIL Open Font License 1.1", "https://github.com/google/fonts/tree/main/ofl/xanhmono"),
}
FACES = """AMS-Regular Caligraphic-Bold Caligraphic-Regular Fraktur-Bold Fraktur-Regular Main-Bold Main-BoldItalic
    Main-Italic Main-Regular Math-BoldItalic Math-Italic SansSerif-Bold SansSerif-Italic SansSerif-Regular
    Script-Regular Size1-Regular Size2-Regular Size3-Regular Size4-Regular Typewriter-Regular""".split()


def test_sheet_assets_are_pinned_and_licensed():
    names = ["katex-0.16.22/katex.min.js", "katex-0.16.22/katex.min.css",
             *(f"katex-0.16.22/fonts/KaTeX_{face}.woff2" for face in FACES), *FONTS.values()]
    assert len(names) == 26
    assert list(sheet.SHEET_ASSETS) == names
    assets = [a for a in render_assets.load_manifest() if a.name in names]
    assert [a.name for a in assets] == names
    assert [a.file for a in assets] == names
    assert [a.project for a in assets] == ["KaTeX"] * 22 + list(FONTS)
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
    assert sheet.fetch_sheet_assets() == {name: Path("cache") / name for name in sheet.SHEET_ASSETS}
    assert asked == [list(sheet.SHEET_ASSETS)]
