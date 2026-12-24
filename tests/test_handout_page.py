"""The typeset handout's pages: their fonts, their HTML and what the browser says of them. No test here uses the network."""
import html
import json
import re
import shutil
from pathlib import Path

import pytest

from tutor_any_lecture import handout_page, handout_render, headless, render_assets, sheet
from tutor_any_lecture.handout import read_handout

ROOT = Path(__file__).resolve().parents[1]

# ---- the fonts (A1, A2) -----------------------------------------------------------------

SOURCES = {
    "Literata": "literata", "Instrument Sans": "instrumentsans", "Libertinus Serif": "libertinusserif",
    "Fira Sans": "firasans", "Fira Mono": "firamono", "Noto Serif SC": "notoserifsc", "Noto Sans SC": "notosanssc",
}
KATEX = [name for name in sheet.SHEET_ASSETS if name.startswith("katex-")]
INK = [f"fonts/{name}-latin.woff2" for name in (
    "Literata-Regular", "Literata-Italic", "Literata-SemiBold", "InstrumentSans-Regular", "InstrumentSans-SemiBold",
    "FiraMono-Regular")]
PENS = [f"fonts/{name}-latin.woff2" for name in (
    "LibertinusSerif-Regular", "LibertinusSerif-Italic", "LibertinusSerif-SemiBold", "FiraSans-Regular",
    "FiraSans-SemiBold", "FiraMono-Regular")]
NOTO = [f"fonts/{name}-chinese-simplified.woff2" for name in (
    "NotoSerifSC-Regular", "NotoSerifSC-SemiBold", "NotoSansSC-Regular", "NotoSansSC-SemiBold")]
NANUM = "fonts/NanumPenScript-Regular-latin.woff2"
LATIN = {"ink": INK, "pens": PENS}


def extended(names):
    return [name.replace("-latin.woff2", "-latin-ext.woff2") for name in names]


def test_handout_fonts_are_pinned_and_licensed():
    names = list(handout_page.HANDOUT_FONTS)
    assert len(names) == len(set(names)) == 26
    assert all(name.startswith("fonts/") and name.endswith(".woff2") for name in names)
    assert set(names) == {*INK, *PENS, *extended(INK), *extended(PENS), *NOTO}
    assets = [asset for asset in render_assets.load_manifest() if asset.name in names]
    assert [asset.name for asset in assets] == [asset.file for asset in assets] == names
    assert {asset.licence for asset in assets} == {"OFL-1.1"}
    assert {asset.project for asset in assets} == set(SOURCES)
    assert all(asset.name.startswith(f"fonts/{asset.project.replace(' ', '')}-") for asset in assets)
    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    for project, folder in SOURCES.items():
        lines = notices.split(f"\n## {project}\n", 1)[1].split("\n## ", 1)[0].splitlines()
        assert f"- Source: https://github.com/google/fonts/tree/main/ofl/{folder}" in lines
        assert "- License: SIL Open Font License 1.1" in lines
        assert [line for line in lines if line.startswith("  - ")] == [
            f"  - {asset.url}" for asset in assets if asset.project == project]


def test_a_latin_handout_asks_for_no_chinese_font():
    faces = handout_page.faces("ink", "<p>Growth over “n” years – café, $x^2$ …</p>", "en", False)
    assert [(face.family, face.weight, face.style) for face in faces] == [
        ("Literata", 400, "normal"), ("Literata", 400, "italic"), ("Literata", 600, "normal"),
        ("Instrument Sans", 400, "normal"), ("Instrument Sans", 600, "normal"), ("Fira Mono", 400, "normal")]
    assert {face.sample for face in faces} == {"Aa1"}
    names = handout_page.assets_of(faces)
    assert len(names) == len(set(names)) == 28
    assert names == [*KATEX, *INK]
    assert not any(part in name for name in names for part in ("SC", "Nanum", "latin-ext"))


@pytest.mark.parametrize("theme", ["ink", "pens"])
@pytest.mark.parametrize("text, lang, pen, more", [
    ("Erdős", "en", False, "ext"),
    ("ˇ", "en", False, "ext"),
    ("†", "en", False, "ext"),
    ("é", "en", False, None),
    ("λ", "en", False, None),
    ("\u3400", "en", False, None),  # a Chinese character that the fonts do not hold
    ("每", "en", False, "zh"),
    ("カ", "en", False, "zh"),
    ("a", "zh", False, "zh"),
    ("a", "zh-CN", False, "zh"),
    ("a", "ZH", False, "zh"),
    ("a", "en", True, "pen"),
])
def test_faces_follow_the_text(theme, text, lang, pen, more):
    faces = handout_page.faces(theme, text, lang, pen)
    latin = LATIN[theme]
    added = {"ext": extended(latin), "zh": NOTO, "pen": [NANUM], None: []}[more]
    assert [face.file for face in faces] == [*latin, *added]
    sample = {"ext": "ő", "zh": "复利", "pen": "Aa1", None: None}[more]
    assert [face.sample for face in faces[len(latin):]] == [sample] * len(added)
    assert [face.family for face in faces if face.file in extended(latin)] == [
        face.family for face in faces[:6] if more == "ext"]
    assert all(name in {asset.name for asset in render_assets.load_manifest()} for name in handout_page.assets_of(faces))


# ---- the pages (P1) ---------------------------------------------------------------------

DATA = Path(handout_page.__file__).parent / "data" / "handout"
ASSETS = {name: ROOT / "资 料" / name for name in [*KATEX, NANUM, *handout_page.HANDOUT_FONTS]}


def read(text):
    doc, problems = read_handout(text)
    assert problems == []
    return doc


def pages_of(text, m=None, unit=ROOT):
    return handout_page.build_pages(read(text), m, unit)


def page_of(text, m=None, unit=ROOT, theme="ink"):
    return handout_page.build_html(read(text), m, unit, theme, ASSETS)


def rules(page):
    """(selector, body) of every CSS rule in the page's style element."""
    css = re.sub(r"/\*.*?\*/", "", page.split("<style>", 1)[1].split("</style>", 1)[0], flags=re.DOTALL)
    return [(m[1].strip(), m[2].strip()) for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css)]


def rule(page, selector):
    return next(body for name, body in rules(page) if name == selector)


HEAD = "@label Lecture 1\n# Growth (slides 1-3)\n## A page (slide 1)\n"
ANCHOR = "## Another page (slide 2)\n::: definition The set {#a}\nx\n:::\n"


def in_block(line):
    return f"{HEAD}::: definition D\n{line}\n:::\n{ANCHOR}"


@pytest.mark.parametrize("text, fragment", [
    (in_block("*set* and **all**"), '<p data-line="5"><em>set</em> and <b>all</b></p>'),
    (in_block("==one *big* idea=="), "<mark>one <em>big</em> idea</mark>"),
    (in_block("[the set](#a)"), '<a class="pl" href="#p2">the set, p.\u00a02</a>'),
    (in_block("[](#a)"), '<a class="pl" href="#p2">p.\u00a02</a>'),
    (in_block("~~3~~{{4}}"), '<span class="wrong">3</span><span class="pen">4</span>'),
    (in_block("$x<y$,"), '<span class="nb"><span class="math">x&lt;y</span>,</span>'),
    (in_block("$x$). Then"), '<span class="nb"><span class="math">x</span>).</span> Then'),
    (in_block("$x$ is"), '<span class="math">x</span> is'),
    (in_block("costs \\$5"), "costs $5"),
    (in_block("a <b> & c"), "a &lt;b&gt; &amp; c"),
    (in_block("$$x<y$$"), '<div class="math display" data-line="5">x&lt;y</div>'),
    (in_block(r"$$a\why {take $b$, \$1 or $c$}{=}b\text{ if $d$}$$"),
     r"a\why {take $\scriptstyle b$, \$1 or $\scriptstyle c$}{=}b\text{ if $d$}"),
    (in_block("grows ([6:12](https://v.example.org/?t=372), slide 3)."),
     'grows <span class="ref">(<a href="https://v.example.org/?t=372">6:12</a>, slide 3)</span>.'),
    (in_block("([6:12](https://v.example.org/?a=1&t=372) - 7:00) (Slides 3 - 9)"),
     '<span class="ref">(<a href="https://v.example.org/?a=1&amp;t=372">6:12</a>–7:00)</span> '
     '<span class="ref">(slides 3–9)</span>'),
    (in_block("grows（~6:12，slide 3）"), 'grows<span class="ref">(~6:12, slide 3)</span>'),
    (f"{HEAD}## B (slides 3-9, 04:10-17:35)\n", '<span class="src">slides 3–9, 04:10–17:35</span>'),
    (f"{HEAD}## B ([6:12](https://v.example.org/?t=372), slide 3)\n", '<span class="src">6:12, slide 3</span>'),
    (f"{HEAD}## *Growth* of $x$ (slide 1)\n", '<h1><em>Growth</em> of <span class="math">x</span></h1>'),
    (f"{HEAD}::: question Does it *last*? {{#q}}\nWhat then?\n:::\n> why\n",
     '<div class="blk question" data-line="4"><div class="bh"><span class="kind">Question</span>'
     '<span class="bt">Does it <em>last</em>?</span></div><div class="bb"><p data-line="5">What then?</p></div></div></div>'
     '</div><div class="side"><div class="s" data-for="0" data-line="7"><p class="note" data-line="7">why</p>'),
    (f"{HEAD}::: proof\nIt holds.\n:::\n",
     '<div class="proof" data-line="4"><p data-line="5"><span class="kind">Proof</span>It holds.</p>'
     '<span class="qed"></span></div>'),
    (f"{HEAD}::: proof\n$$x$$\n:::\n", '<p data-line="5"><span class="kind">Proof</span></p><div class="math display"'),
    (f"{HEAD}::: proof *Idea*\nIt holds.\n:::\n",
     '<p data-line="5"><span class="kind"><em>Idea</em></span>It holds.</p></div>'),
    (f"{HEAD}::: theorem Lemma $4$ | It *grows*\nx\n:::\n",
     '<span class="chip">Lemma <span class="math">4</span></span><span class="bt">It <em>grows</em></span>'),
    (f"{HEAD}::: example Lemma 4 | Ten years\nHow?\n---\nSo.\n:::\n",
     '<div class="bh"><span class="kind">Example</span><span class="tag">Lemma 4</span><span class="bt">Ten years</span></div>'
     '<div class="bb"><p data-line="5">How?</p>'
     '<div class="sol"><p data-line="7"><span class="kind">Solution</span>So.</p></div></div>'),
    (f"{HEAD}::: algorithm Compare\nInput: x.\n1. One\n    1. Two\n:::\n",
     '<p data-line="5">Input: x.</p><ol class="steps"><li class="in0" data-line="6"><span>One</span></li>'
     '<li class="in2" data-line="7"><span>Two</span></li></ol>'),
    (f"{HEAD}!! exam Compare\n",
     '<div class="rem" data-line="4"><span class="chip o">Exam</span><span>Compare</span></div>'),
    (f"{HEAD}!! key Compare\n", '<span class="chip">Key</span>'),
    (f"{HEAD}| a | b | c |\n|:--|:-:|--:|\n| 1 | 2 | *3* |\n",
     '<div class="tblwrap"><table class="tbl" data-line="4"><thead><tr><th>a</th><th class="c">b</th><th class="r">c</th>'
     '</tr></thead><tbody><tr data-line="6"><td>1</td><td class="c">2</td><td class="r"><em>3</em></td></tr></tbody></table></div>'),
    (f"{HEAD}!! key x\n> *why*\n>> not 3\n",
     '<div class="side"><div class="s" data-for="0" data-line="5"><p class="note" data-line="5"><em>why</em></p>'
     '<p class="note penote" data-line="6">not 3</p></div></div>'),
    (f"{HEAD}```python\nx < 1\n```\n",
     '<div class="code" data-line="4"><span class="lang">Python</span><pre>x &lt; 1</pre></div>'),
])
def test_markup_becomes_pages(text, fragment):
    assert fragment in pages_of(text).html


def test_an_element_at_the_right_cuts_no_list():
    text = f"{HEAD}::: algorithm Compare\n1. One\n| a |\n|:--|\n| b |\n{{right}}\n1. Two\n:::\n"
    pages = pages_of(text).html
    assert '<div class="blk algorithm split" data-line="4"><div class="bl">' in pages
    assert pages.count('<ol class="steps">') == 1
    assert '</div><div class="rt" data-line="6"><table class="tbl"' in pages


@pytest.mark.parametrize("element, shown", [
    ("| a |\n|:--|\n| cell |\n{right}", '<table class="tbl" data-line="6">'),
    ("![A *plot*](0.svg) {right}", '<div class="rfig" data-line="6"><svg'),
    ("```python {right}\nx = 1\n```", '<div class="code" data-line="6">'),
])
@pytest.mark.parametrize("label, qed", [("", '<span class="qed"></span>'), (" Idea", "")])
def test_an_element_at_the_right_of_a_proof(tmp_path, element, shown, label, qed):
    (tmp_path / "0.svg").write_text(svg(), encoding="utf-8", newline="\n")
    pages = pages_of(f"{HEAD}::: proof{label}\nIt holds.\n{element}\nSo it ends.\n:::\n", unit=tmp_path).html
    assert (f'<div class="proof" data-line="4"><div class="blk split"><div class="bl"><p data-line="5">'
            f'<span class="kind">{label.strip() or "Proof"}</span>It holds.</p>') in pages
    assert f'So it ends.</p>{qed}</div><div class="rt" data-line="6">{shown}' in pages  # the square ends the text
    assert pages.count("qed") == bool(qed)


@pytest.mark.parametrize("opening, word", [
    ("::: proof", "Proof"), ("::: proof Idea", "Idea"), ("::: example Lemma 4 | Ten years\nHow?\n---", "Solution")])
def test_an_element_at_the_right_alone_keeps_the_kind_word(opening, word):
    pages = pages_of(f"{HEAD}{opening}\n```python {{right}}\nx = 1\n```\n:::\n").html
    assert re.search(rf'<p data-line="\d"><span class="kind">{word}</span></p>', pages)
    assert "<pre>x = 1</pre>" in pages


def test_a_page_of_the_handout():
    pages = pages_of(in_block("x")).html
    assert re.findall(r'<section [^>]*>', pages) == [
        '<section class="page" id="p1" data-page="1" data-line="3">',
        '<section class="page" id="p2" data-page="2" data-line="7">']
    assert '<div class="foot"><span>Lecture 1: Growth</span><span>2</span></div>' in pages
    assert '<div class="m" data-k="0" data-line="4"><div class="blk definition" data-line="4">' in pages


def test_the_title_is_plain_text():
    page = page_of("@label $L$ 1\n# *Growth* of $x$ \\$5 & ~~3~~{{4}} [here](#a) (slide 1)\n" + ANCHOR)
    assert "<title>L 1: Growth of x $5 &amp; 4 here</title>" in page
    assert '<div class="foot"><span>L 1: Growth of x $5 &amp; 4 here</span>' in page
    page = page_of("# *Growth* of $x$\n" + ANCHOR)
    assert "<title>Growth of x</title>" in page
    assert '<div class="foot"><span>Growth of x</span><span>1</span></div>' in page


@pytest.mark.parametrize("line, pen", [
    ("~~3~~{{4}}", True), (r"$\fix{3}{4}$", True), (r"$$\why{by $\fix{3}{4}$}{=}$$", True), (r"$\fixed$ $\\fix$", False),
    ("x\n:::\n>> no\n::: definition E\ny", True), ("x\n:::\n> yes\n::: definition E\ny", False),
])
def test_the_pen_is_asked_for_by_a_correction(line, pen):
    assert pages_of(in_block(line)).pen is pen


@pytest.mark.parametrize("tex, shown", [
    (r"\fix{\sigma}{\mu}", r"\f@x{\sigma}{\mu}"), (r"a\fix{x_1}{x_2}b", r"a\f@x{x_1}{x_2}b"),
    (r"\fix{\le}{\ge}", r"\f@x{\le}{\ge}"), (r"\fix{3}{b^2}", r"\f@x{3}{b^2}"), (r"\fix{≤}{≥}", r"\f@x{≤}{≥}"),
    (r"\fix{A}{ℝ}", r"\f@x{A}{ℝ}"), (r"\fix{h}{ℓ_1}", r"\f@x{h}{ℓ_1}"),
    (r"\why{by $\fix{a}{\mu}$}{=}", r"\why{by $\scriptstyle \f@x{a}{\mu}$}{=}"),
    *((tex, tex) for tex in (r"\fix{3}{4}", r"\fix{\sigma}{s}", r"\fix{5\%}{6\%}", r"\fix{\sigma}{$\mu$}", r"\\fix{a}{\mu}",
                             r"\fixed{a}{\mu}")),
])
def test_the_right_part_of_a_fix_is_a_formula_when_it_is_a_symbol(tex, shown):
    """The pen's font has letters and digits only, and KaTeX sets no symbol as text."""
    pages = pages_of(in_block(f"$${tex}$$"))
    assert f">{html.escape(shown, quote=False)}</div>" in pages.html
    assert pages.pen is (r"{" in shown and not shown.startswith((r"\\", r"\fixed")))


def test_decomposed_letters_are_composed():
    pages = pages_of(in_block("Erdo\u030bs $o\u030b$ \u0338")).html
    assert "Erdős" in pages and '<span class="math">ő</span>' in pages and "\u0338" in pages


CHINESE = """@lang zh
@label 第一讲
# 增长 (slides 1-3)
## 一页 (slides 3-9, 04:10)
::: theorem 公式 1 | 增长 {#b}
见[定义](#a)（slide 3）。
:::
::: proof
“对”，就是 “它”。
:::
::: example 公式 1 | 例
多少？
---
$1$。
:::
## 又一页 (slide 2)
::: definition 集合 {#a}
x
:::
"""


def test_a_chinese_handout_uses_chinese_words():
    page = page_of(CHINESE)
    for fragment in ('<span class="kind">定义</span>', '<span class="kind">证明</span>', '<span class="kind">解</span>',
                     '<a class="pl" href="#p2">定义, 第 2 页</a><span class="ref">(课件 3)</span>。',
                     '<span class="src">课件 3–9，04:10</span>', "<title>第一讲：增长</title>",
                     '<div class="foot"><span>第一讲：增长</span><span>1</span></div>',
                     '<span class="nb"><span class="math">1</span>。</span>',
                     '<span class="cq hang">“</span>对<span class="cq">”</span>，就是 <span class="cq">“</span>它'):
        assert fragment in page
    assert 'class="cq' not in pages_of(CHINESE.replace("@lang zh", "@lang en")).html


@pytest.mark.parametrize("lang, printed", [
    ("es-MX", ["Definición", "Demostración", "Teorema 1, pág.\u00a01", "(diapositiva 3)", "diapositivas 3–9, 04:10",
               "Lección 1: Crecimiento"]),
    ("fr", ["Définition", "Démonstration", "Teorema 1, p.\u00a01", "(diapo 3)", "diapos 3–9, 04:10",
            "Lección 1\u00a0: Crecimiento"]),
    ("sv", ["Definition", "Proof", "Teorema 1, p.\u00a01", "(slide 3)", "slides 3–9, 04:10", "Lección 1: Crecimiento"]),
])
def test_a_handout_uses_the_words_of_its_language(lang, printed):
    page = page_of(f"@lang {lang}\n@label Lección 1\n# Crecimiento (slides 1-3)\n## Una página (slides 3-9, 04:10)\n"
                   "::: theorem Teorema 1 | Crece {#b}\nx\n:::\n::: proof\nx\n:::\n"
                   "::: definition Conjunto\nVéase [Teorema 1](#b) (slide 3).\n:::\n")
    definition, proof, link, cited, source, title = printed
    for fragment in (f'<span class="kind">{definition}</span>', f'<span class="kind">{proof}</span>', f">{link}</a>",
                     f'<span class="ref">{cited}</span>', f'<span class="src">{source}</span>', f"<title>{title}</title>",
                     f'<div class="foot"><span>{title}</span>'):
        assert fragment in page


MAP = {
    "nodes": [{"id": "a", "label": "Set", "type": "definition", "order": 1},
              {"id": "b", "label": "It grows", "type": "theorem", "order": 2},
              {"id": "c", "label": "Ten <years>", "type": "example"}, {"id": "d", "label": "Subset", "type": "definition"}],
    "edges": [{"from": "a", "to": "b", "verb": "leads to"}, {"from": "b", "to": "c", "verb": "shown by"},
              {"from": "a", "to": "d", "verb": "holds"}],
}
MAPPED = """# Growth (slides 1-3)
@map
. . . .
. a . b
. d . c
a: a [thing](#b) of $x$ (slide 3, [1:00](https://v.example.org/?t=60))
## Sets (slide 1)
::: definition Set {#a #d}
x
:::
::: theorem Lemma *4* | It grows {#b}
x
:::
::: example Lemma 4 | Ten years {#c}
x
:::
"""


def test_the_map_page_comes_first():
    pages = pages_of(MAPPED, MAP).html
    first, second = pages.split("</section>")[:2]
    assert '<section class="page map" id="p1" data-page="1" data-line="1">' in first
    assert '<section class="page" id="p2" data-page="2" data-line="7">' in second
    assert '<span class="src">slides 1–3</span>' in first and "<h1>Growth</h1>" in first
    assert '<div class="mapc" id="map1" data-line="2">' in first
    nodes = {m[1]: m[0] for m in re.finditer(r'<a class="node .*?data-id="(\w+)".*?</a>', first)}
    assert {name: re.search(r'data-col="(\d)" data-row="(\d)"', node).groups() for name, node in nodes.items()} == {
        "a": ("0", "0"), "b": ("1", "0"), "d": ("0", "1"), "c": ("1", "1")}
    assert all('href="#p2"' in node and '<span class="pg">p.\u00a02</span>' in node for node in nodes.values())
    assert re.findall(r'class="(node [^"]*)"', first) == [
        "node k-definition main", "node k-theorem main", "node k-definition", "node k-example"]
    assert '<span class="no">2</span><span class="ty">Lemma <em>4</em></span>' in nodes["b"]
    assert '<span class="ty">Example</span>' in nodes["c"] and "of Lemma 4" in nodes["c"]
    assert '<span class="lab">Ten &lt;years&gt;</span>' in nodes["c"]
    data = json.loads(re.search(r'<script type="application/json" class="map-data">(.*?)</script>', first)[1])
    assert data == {"edges": [{"from": "a", "to": "b", "kind": "main"}, {"from": "b", "to": "c", "kind": "eg"},
                              {"from": "a", "to": "d", "kind": "uses"}]}
    assert '<div class="rel main" data-i="0">leads to</div><div class="rel eg" data-i="1">shown by</div>' in first


def test_a_node_is_one_link():
    """A link inside a link would end the outer one."""
    first = pages_of(MAPPED, MAP).html.split("</section>")[0]
    assert ('<span class="det" data-line="6">a thing, p.\u00a02 of <span class="math">x</span> '
            '<span class="ref">(slide 3, 1:00)</span></span>') in first
    assert first.count("<a ") == first.count("</a>") == 4


def test_the_key_node_is_the_focus():
    m = {"nodes": [{**node, "key": node["id"] == "a"} for node in MAP["nodes"]], "edges": MAP["edges"]}
    first = pages_of(MAPPED.replace("a: a", "a: one\na: a"), m).html.split("</section>")[0]
    assert re.search(r'<a class="node focus" data-id="a" data-col="0" data-row="0" href="#p2"><span class="no">1</span><span class="lab">Set</span>'
                     r'<span class="det" data-line="6">one</span><span class="sub"><span class="det" data-line="7">a thing',
                     first)


def top_lines(text, m):
    """What stands above the label of each node, tags left out, by the node's id."""
    pages = pages_of(text, m).html
    return {name: re.sub(r"<[^>]*>", "|", above).strip("|") for name, above in
            re.findall(r'<a class="node [^>]*data-id="(\w+)"[^>]*>(.*?)<span class="lab">', pages)}


def test_the_numbers_of_the_main_line():
    nodes = [{**node, "key": node["id"] == "c", **({"order": 11} if node["id"] == "c" else {})} for node in MAP["nodes"]]
    m = {"nodes": nodes, "edges": MAP["edges"],
         "views": [{"id": "left", "nodes": ["a", "d"]}, {"id": "right", "nodes": ["b", "c"]}]}
    text = MAPPED.replace("@map\n. . . .\n. a . b\n. d . c\n", "@map left\na\nd\n@map right\nb c\n")
    first, second = pages_of(text, m).html.split("</section>")[:2]
    assert '<span class="kd"><span class="no">1</span><span class="ty">Definition</span></span>' in first
    assert first.count('class="no"') == 1  # a node beside the main line has none
    assert '<span class="kd"><span class="no">2</span><span class="ty">Lemma <em>4</em></span></span>' in second
    assert re.search(r'<a class="node focus" [^>]*><span class="no">11</span><span class="lab">Ten', second)


NAMED = """# Growth (slides 1-3)
@map
a b c
d e f
g
## Sets (slide 1)
::: theorem Claim 1 | It *grows* {#a #d #g}
x
:::
::: definition Set {#b}
x
:::
::: example Claim 1 | Ten years {#c}
x
:::
::: algorithm Count {#e #f}
1. One
:::
"""


@pytest.mark.parametrize("lang, words", [
    ("en", {"a": "Claim 1", "b": "Definition", "c": "Example||of Claim 1", "d": "Pitfall", "e": "Method",
            "f": "Algorithm", "g": "Claim 1"}),
    ("zh", {"a": "Claim 1", "b": "定义", "c": "例题||（Claim 1）", "d": "易错", "e": "方法", "f": "算法",
            "g": "Claim 1"}),
    ("fr", {"a": "Claim 1", "b": "Définition", "c": "Exemple||(Claim 1)", "d": "Piège", "e": "Méthode",
            "f": "Algorithme", "g": "Claim 1"}),
])
def test_the_top_line_names_the_block(lang, words):
    types = {"a": "example", "b": "example", "c": "theorem", "d": "pitfall", "e": "method", "f": "theorem", "g": "definition"}
    m = {"nodes": [{"id": name, "label": name.upper(), "type": kind} for name, kind in types.items()], "edges": []}
    text = f"@lang {lang}\n{NAMED}"
    page = "第 2 页" if lang == "zh" else "p.\u00a02"
    assert {name: line.removesuffix(page).strip("|") for name, line in top_lines(text, m).items()} == words
    pages = pages_of(text, m).html
    assert [f'class="node k-{kind}"' in pages for kind in types.values()] == [True] * 7  # the shape is the type's


@pytest.mark.parametrize("lang, word", [("en", "Question"), ("es", "Pregunta"), ("zh", "问题")])
def test_the_word_above_a_question(lang, word):
    """A node of the type has it whatever its block is, and so has a node of another type with such a block."""
    m = {"nodes": [{"id": name, "label": name.upper(), "type": kind, "order": n} for n, (name, kind) in
                   enumerate({"a": "question", "b": "question", "c": "definition", "d": "pitfall"}.items(), 1)], "edges": []}
    text = (f"@lang {lang}\n# T (slide 1)\n@map\na b c d\n## Sets (slide 1)\n::: question Does it last? {{#a #c #d}}\nx\n:::\n"
            "::: theorem Claim 1 | It lasts {#b}\nx\n:::\n")
    pages = pages_of(text, m).html
    lines = top_lines(text, m)
    assert [lines[name].split("|")[2] for name in "abc"] == [word] * 3
    assert word not in lines["d"]
    assert pages.count('class="node k-question main"') == 2


def test_a_map_with_views_has_a_page_for_each():
    m = {**MAP, "views": [{"id": "left", "nodes": ["a", "d"]}, {"id": "right", "nodes": ["b", "c", "b"]}]}
    text = MAPPED.replace("@map\n. . . .\n. a . b\n. d . c\n", "@map right\nb c\n@map left\na\nd\n")
    first, second, third = pages_of(text, m).html.split("</section>")[:3]
    assert re.findall(r'data-id="(\w)"', first) == ["a", "d"] and 'id="map1" data-line="4"' in first
    assert re.findall(r'data-id="(\w)"', second) == ["b", "c"] and 'id="map2" data-line="2"' in second
    assert 'href="#p3"' in first and 'id="p3" data-page="3"' in third
    assert first.count('class="rel ') == second.count('class="rel ') == 1


def test_a_map_page_prints_its_title():
    m = {**MAP, "views": [{"id": "left", "nodes": ["a", "d"]}, {"id": "right", "nodes": ["b", "c"]}]}
    text = "@label Lecture 1\n" + MAPPED.replace(
        "@map\n. . . .\n. a . b\n. d . c\n", "@map right\nb c\n@map left | How *it* starts, $x$\na\nd\n")
    first, second = pages_of(text, m).html.split("</section>")[:2]
    assert '<section class="page map" id="p1" data-page="1" data-line="5">' in first
    assert '<h1>How <em>it</em> starts, <span class="math">x</span></h1>' in first
    assert '<section class="page map" id="p2" data-page="2" data-line="2">' in second
    assert "<h1>Growth</h1>" in second
    for page, number in ((first, 1), (second, 2)):  # the rest is that of the handout
        assert '<span class="lec" data-line="1">Lecture 1</span><span class="src">slides 1–3</span>' in page
        assert f'<div class="foot"><span>Lecture 1: Growth</span><span>{number}</span></div>' in page


def test_learner_text_cannot_leave_its_place():
    names = re.findall(r"__[A-Z_]+__", (DATA / "page.html").read_text(encoding="utf-8"))
    assert len(names) == len(set(names)) >= 9
    evil = "</script><b> " + " ".join(names)
    m = {"nodes": [{"id": "a", "label": evil, "type": "definition"}], "edges": []}
    page = page_of(f"@label {evil}\n# {evil} (slide 1)\n@map\na\n## {evil} (slide 1)\n::: definition D {{#a}}\nx\n:::\n"
                   f"```\n{evil}\n```\n", m)
    shown = html.escape(evil, quote=False)
    assert "</script><b>" not in page
    for place in ("<title>{0}: {0}</title>", "<h1>{0}</h1>", "<pre>{0}</pre>", '<span class="lab">{0}</span>'):
        assert place.format(shown) in page
    assert page.count("</script>") == 4  # the map's data, the configuration, KaTeX and the page script


# ---- figures (P2) -----------------------------------------------------------------------


def svg(inside="", attributes=""):
    return ('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="9mm" height="8mm" '
            f'viewBox="0 0 9 8" {attributes}>{inside}</svg>')


def with_figures(folder, *figures):
    """The two pages of a handout that shows ``figures``, each one the text of a file, on the first."""
    for n, content in enumerate(figures):
        (folder / f"{n}.svg").write_text(content, encoding="utf-8", newline="\n")
    shown = "".join(f"![Figure *{n}*]({n}.svg)\n" for n in range(len(figures)))
    return pages_of(HEAD + shown + ANCHOR, unit=folder).html


def test_a_figure_stands_on_its_page(tmp_path):
    pages = with_figures(tmp_path, '\ufeff<?xml version="1.0" encoding="UTF-8"?>' + svg('<path d="M0 0"/>'))
    assert ('<div class="figure" data-line="4"><svg width="9mm" height="8mm" viewBox="0 0 9 8" class="fig">'
            '<path d="M0 0"></path></svg><div class="cap">Figure <em>0</em></div></div>') in pages


def test_a_figure_brings_no_script(tmp_path):
    pages = with_figures(tmp_path, svg("<!--> <script>alert(1)</script> --><g/>"),
                         svg("<?x <script>alert(2)</script> ?><g/>"))
    assert pages.count("<g></g>") == 2
    assert "alert" not in pages and "<!--" not in pages and "<?" not in pages


def test_a_figure_brings_only_what_is_drawn(tmp_path):
    """An HTML parser ends the figure at a <li> or <sub>, and a class of the page would draw it otherwise."""
    inside = ('<metadata><r:li xmlns:r="https://example.org/rdf">x</r:li></metadata><title>T</title>'
              '<text class="node fm big" xml:space="preserve">a<sub>2</sub>b <tspan>c</tspan>d<sup>3</sup>e</text>'
              '<g class="page" xmlns:i="https://example.org/i" i:label="l"><object data="file:///a"/></g>')
    pages = with_figures(tmp_path, svg(inside, 'class="node"'))
    figure = re.search(r'<svg width.*?</svg>', pages)[0]
    assert figure == ('<svg width="9mm" height="8mm" viewBox="0 0 9 8" class="fig">'
                      '<text class="fm" xml:space="preserve">ab <tspan>c</tspan>de</text><g></g></svg>')


def test_the_text_of_a_figure_is_composed(tmp_path):
    inside = "<text>Erdo\u030bs<tspan>o\u030b</tspan>u\u030b<title>T</title>o<desc>D</desc>\u030b</text>"
    pages = with_figures(tmp_path, svg(inside))
    assert "<text>Erd\u0151s<tspan>\u0151</tspan>\u0171\u0151</text>" in pages
    assert "\u030b" not in pages
    for theme in ("ink", "pens"):
        files = [face.file for face in handout_page.faces(theme, pages, "en", False)]
        assert files == [*LATIN[theme], *extended(LATIN[theme])]


def test_figure_ids_never_meet(tmp_path):
    clip = '<clipPath id="clip"><path d="M0 0"/></clipPath>'
    pages = with_figures(
        tmp_path, svg(clip + '<g clip-path="url(#clip)"/><use xlink:href="#clip"/>'),
        svg(clip + "<g clip-path=\"url('#clip')\"/>" + '<g style="fill: URL( &quot;#clip&quot; )"/><use href="#clip"/>'),
        svg('<g ID="p2"/>') + "\n")
    figures = re.findall(r'<svg width.*?</svg>', pages)
    ids = re.findall(r'\bid="([^"]*)"', pages, re.IGNORECASE)
    assert len(ids) == len(set(ids)) == 5 and "p2" in ids
    own = [re.findall(r'\bid="([^"]*)"', figure, re.IGNORECASE) for figure in figures]
    assert [len(names) for names in own] == [1, 1, 1]
    for figure, (name,), uses in zip(figures, own, (2, 3, 0)):
        references = re.findall(r"""(?:url\((?:'|&quot;|\s)*|href=")#([^'"&)\s]*)""", figure, re.IGNORECASE)
        assert references == [name] * uses


# ---- code (P3) --------------------------------------------------------------------------


@pytest.mark.parametrize("lang, line, comment", [
    ("python", 'x = "#fff"  # white', "# white"),
    ("Python", 'x = "#fff"  # white', "# white"),
    ("R", "x <- '#a \"b' # \"c\" # d", '# "c" # d'),
    ("yaml", r'a: "\"#1" #2', "#2"),
    ("sh", 'echo "# open', None),
    ("c", "#include <stdio.h>", None),
    ("", "# text", None),
])
def test_code_comments_are_grey_only_where_the_language_has_them(lang, line, comment):
    pages = pages_of(f"{HEAD}```{lang}\n{line}\ny = 'it\n# last\n```\n").html
    first, _, last = re.search(r"<pre>(.*?)</pre>", pages, re.DOTALL)[1].split("\n")
    shown = html.escape(line, quote=False)
    if comment:
        grey = html.escape(comment, quote=False)
        assert first == shown.removesuffix(grey) + f'<span class="cm">{grey}</span>'
    else:
        assert first == shown
    assert last == ("# last" if lang in ("c", "") else '<span class="cm"># last</span>')


# ---- the style sheet (C1) ---------------------------------------------------------------

COLOURS = {
    "ink": "#121212 #FDFDFC #5F5F5F #3C3C3C #B8B8B8 #C4C4C0 #ECECE9 #1D2BD6 #D3222A #FFF24A",
    "pens": "#1F2430 #FFFFFF #6B7280 #B5382A #FDF4F2 #2563A6 #EFF5FC #2F7D32 #4B5563 #F3F4F6 #D5D8DD #CDD0D6 #C3C7CF #FFF24A",
}


@pytest.mark.parametrize("theme", ["ink", "pens"])
def test_theme_colours_are_those_of_the_specification(theme):
    page = page_of(HEAD, theme=theme)
    assert f'<body class="theme-{theme}">' in page
    body = re.sub(r"--fig-\w: [^;]*;", "", rule(page, f".theme-{theme}"))
    assert set(re.findall(r"#[0-9A-Fa-f]{6}\b", body)) == set(COLOURS[theme].split())


def test_page_files_hold_no_address():
    for name in ("page.html", "handout.css", "layout.js"):
        text = (DATA / name).read_text(encoding="utf-8")
        assert "http" not in text.replace("http://www.w3.org/2000/svg", ""), name


def test_the_page_has_the_handout_language():
    page = page_of(CHINESE)
    assert page.startswith('<!DOCTYPE html>\n<html lang="zh">')
    assert '<html lang="zh-Hant">' in page_of(CHINESE.replace("@lang zh", "@lang zh-Hant"))
    for theme in ("ink", "pens"):
        assert '--hand: "Nanum Pen Script", var(--sans);' in rule(page, f".theme-{theme}")
    assert "font-family: KaTeX_Main, var(--serif);" in rule(page, ".katex")
    assert rule(page, ".ref a") == "color: inherit; text-decoration: none;"
    assert rule(page, ":lang(zh)") == "--lh: 1.62;"
    selectors = [selector for selector, _ in rules(page)]
    assert selectors.index(":lang(zh)") > selectors.index(".theme-pens")  # both name the body: the later one wins


def test_the_language_of_a_code_block_stands_on_its_border():
    body = rule(page_of(HEAD), ".code .lang")
    assert "top: 0; transform: translateY(-50%);" in body and "background: var(--paper);" in body


def test_a_number_inside_a_letter_of_a_figure_is_upright():
    body = rule(page_of(HEAD), "svg.fig .fn")  # KaTeX_Main has no slanted sign, so the slant of .fm would lose it
    assert "font-family: KaTeX_Main, var(--serif);" in body and "font-style: normal;" in body


@pytest.mark.parametrize("theme", ["ink", "pens"])
def test_the_extended_face_has_a_range(theme):
    page = page_of(in_block("Erdős 每 ~~3~~{{4}}"), theme=theme)
    declared = [body for selector, body in rules(page) if selector == "@font-face"]
    files = [re.search(r'src: url\("([^"]*)"\);', body)[1] for body in declared]
    names = [*LATIN[theme], *extended(LATIN[theme]), NANUM, *NOTO]
    assert files == [ASSETS[name].as_uri() for name in names]
    face = [re.match(r'font-family: "[^"]*"; font-weight: \d+; font-style: \w+;', body)[0] for body in declared]
    assert face[6:12] == face[:6]
    ranges = [re.search(r"unicode-range: ([^;]*);", body) for body in declared]
    assert [found is not None for found in ranges] == [6 <= n < 12 for n in range(17)]
    assert {found[1] for found in ranges if found} == {
        "U+0100-0130, U+0132-0151, U+0154-02AF, U+02B9-02BA, U+02C7, U+02C9, U+02DD, U+1E00-1EFF, U+2020, "
        "U+20A0-20AB, U+20AD-20CF, U+2113"}
    config = json.loads(re.search(r'id="handout-config">(.*?)</script>', page)[1])
    assert [sample for *_, sample in config["faces"]] == ["Aa1"] * 6 + ["ő"] * 6 + ["Aa1"] + ["复利"] * 4
    assert config["faces"][0] == [*{"ink": ["Literata"], "pens": ["Libertinus Serif"]}[theme], 400, "normal", "Aa1"]
    assert f'<link rel="stylesheet" href="{ASSETS[sheet.KATEX_CSS].as_uri()}">' in page
    assert f'<script src="{ASSETS[sheet.KATEX_JS].as_uri()}"></script>' in page


@pytest.mark.parametrize("theme", ["ink", "pens"])
def test_only_the_pen_face_is_enlarged(theme):
    page = page_of(in_block("Erdős 每 ~~3~~{{4}}"), theme=theme)
    declared = [body for selector, body in rules(page) if selector == "@font-face"]
    enlarged = [body for body in declared if "size-adjust" in body]
    assert [re.match(r'font-family: "([^"]*)";', body)[1] for body in enlarged] == ["Nanum Pen Script"]
    assert "size-adjust: 142%;" in enlarged[0] and len(declared) == 17


# ---- the browser and its report, without a browser (B1, B2) -------------------------------


def test_a_page_is_loaded_with_the_network_rule(monkeypatch):
    seen = {}

    def run(argv, timeout):
        seen.update(argv=argv, timeout=timeout)
        seen["profile"] = Path(next(arg for arg in argv if arg.startswith("--user-data-dir=")).partition("=")[2])
        assert seen["profile"].is_dir()
        return "the page"

    monkeypatch.setattr(headless, "run", run)
    assert headless.load_page("chrome", "file:///page.html", ["--dump-dom"], 7) == "the page"
    assert "--host-resolver-rules=MAP * ~NOTFOUND" in seen["argv"]
    assert "--allow-file-access-from-files" in seen["argv"]
    assert seen["argv"][0] == "chrome" and seen["argv"][-2:] == ["--dump-dom", "file:///page.html"]
    assert seen["timeout"] == 7 and not seen["profile"].exists()


def test_a_failed_browser_leaves_no_profile(monkeypatch):
    profiles = []

    def run(argv, timeout):
        profiles.append(Path(next(arg for arg in argv if arg.startswith("--user-data-dir=")).partition("=")[2]))
        raise headless.HeadlessFailed("no")

    monkeypatch.setattr(headless, "run", run)
    with pytest.raises(headless.HeadlessFailed):
        headless.load_page("chrome", "file:///page.html", [], 7)
    assert len(profiles) == 1 and not profiles[0].exists()


def dom_of(status, report=None):
    shown = "" if status is None else f'<div id="status">{html.escape(status, quote=False)}</div>\n'
    if report is not None:
        report = report if isinstance(report, str) else json.dumps(report, ensure_ascii=False)
        shown += f'<pre id="report">{html.escape(report, quote=False)}</pre>'
    return f"<html><head></head><body>{shown}</body></html>"


REPORT = {"problems": [], "warnings": [], "maps": [], "pages": [{"page": 1, "title": "A"}], "doc_width_mm": 297}


def test_a_report_is_read(tmp_path, monkeypatch):
    text = "“a” &lt; b < c & \u00a0d"
    page = {"page": 1, "title": "A", "used_mm": 91.1, "room_mm": 163, "notes_end_mm": 80.2}
    dom = dom_of("done pages=1 problems=1", {
        **REPORT, "problems": [{"line": 4, "text": text}], "warnings": [{"line": 0, "text": "w"}], "pages": [page],
        "maps": [{"id": "map1", "nodes": 2}]})
    asked = []

    def load_page(*args):
        asked.append(args)
        return dom

    monkeypatch.setattr(headless, "load_page", load_page)
    found = handout_render.measure("chrome", "<p>每 page</p>\n", tmp_path, 9)
    assert asked == [("chrome", (tmp_path / "page.html").as_uri(), ["--dump-dom"], 9)]
    assert (tmp_path / "page.html").read_bytes() == "<p>每 page</p>\n".encode()
    assert found.dom == dom
    assert found.problems == [(4, text)] and found.warnings == [(0, "w")]
    assert found.pages == [page] and found.maps == [{"id": "map1", "nodes": 2}]


FAILED = "handout render: "
UNFINISHED = FAILED + "the page did not finish rendering (status '{}')"
UNREADABLE = FAILED + "the page's report cannot be read"


@pytest.mark.parametrize("dom, message", [
    (dom_of("error: KaTeX did not load"), FAILED + "the page reported an error: KaTeX did not load"),
    (dom_of("error: a < b", REPORT), FAILED + "the page reported an error: a < b"),
    (dom_of("running", ""), UNFINISHED.format("running")),
    (dom_of("done pages=1", REPORT), UNFINISHED.format("done pages=1")),
    (dom_of(None, REPORT), UNFINISHED.format("")),
    ("", UNFINISHED.format("")),
    (dom_of("done pages=1 problems=0"), UNREADABLE),
    (dom_of("done pages=1 problems=0", "{"), UNREADABLE),
    (dom_of("done pages=1 problems=0", []), UNREADABLE),
    (dom_of("done pages=1 problems=0", {"problems": []}), UNREADABLE),
    (dom_of("done pages=1 problems=0", {**REPORT, "problems": [{"line": 1}]}), UNREADABLE),
    (headless.HeadlessFailed("the browser exited with 4: bad"), FAILED + "the browser exited with 4: bad"),
])
def test_a_page_that_did_not_finish_is_one_line(tmp_path, monkeypatch, dom, message):
    def load_page(*args):
        if isinstance(dom, Exception):
            raise dom
        return dom

    monkeypatch.setattr(headless, "load_page", load_page)
    with pytest.raises(handout_render.RenderFailed) as caught:
        handout_render.measure("chrome", "", tmp_path, 9)
    assert str(caught.value) == message
    assert isinstance(caught.value, ValueError)


# ---- a real browser, where one is installed (J1, B2) --------------------------------------

SYSTEM_FONTS = ("/System/Library/Fonts/Supplemental/Arial.ttf", "C:/Windows/Fonts/arial.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans.ttf")
KATEX_STUB = r"""window.katex = {render: (tex, el) => {
  if (tex.includes("\\bad")) throw new Error("KaTeX parse error: Undefined control sequence");
  el.textContent = tex;
}};
"""


@pytest.fixture
def real_browser(tmp_path):
    """The installed browser's assets: a stub KaTeX and one system font for every face."""
    if headless.find_browser() is None:
        pytest.skip("no Chromium-family browser")
    font = next((path for path in SYSTEM_FONTS if Path(path).is_file()), None)
    if font is None:
        pytest.skip("none of the system fonts this test knows is installed")
    folder = tmp_path / "资 料"
    folder.mkdir()
    files = {sheet.KATEX_JS: folder / "katex.min.js", sheet.KATEX_CSS: folder / "katex.min.css"}
    files[sheet.KATEX_JS].write_text(KATEX_STUB, encoding="utf-8", newline="\n")
    files[sheet.KATEX_CSS].write_text("", encoding="utf-8")
    for name in (NANUM, *handout_page.HANDOUT_FONTS):
        files[name] = folder / Path(name).name
        shutil.copyfile(font, files[name])
    return files


@pytest.fixture(params=["ink", "pens"])
def measured(request, tmp_path, real_browser):
    """Measures a handout in each theme."""
    def measured(text, m=None):
        page = handout_page.build_html(read(text), m, tmp_path, request.param, real_browser)
        return handout_render.measure(headless.find_browser(), page, tmp_path, 60)

    return measured


def probe(found, tmp_path, expression):
    """The value of a JavaScript expression on the page that is printed, once its fonts are there."""
    script = ("<script>Promise.all([...document.fonts].map((face) => face.load())).then(() => { "
              f"document.body.dataset.probe = JSON.stringify({expression}); }});</script></body>")
    file = tmp_path / "probe.html"
    file.write_text(headless.static_page(found.dom).replace("</body>", script), encoding="utf-8", newline="\n")
    dom = headless.load_page(headless.find_browser(), file.as_uri(), ["--dump-dom"], 60)
    return json.loads(html.unescape(re.search(r'data-probe="([^"]*)"', dom)[1]))


TOP = "@label Lecture 1\n# Growth (slides 1-9)\n\n## A page (slides 1-9)\n\n"  # the first definition starts on line 6


def definitions(count, ids=""):
    return "".join(f"::: definition Set {n}{ids}\nA *set* is a collection of things.\n:::\n" for n in range(1, count + 1))


def words(count):
    return " ".join(["word"] * count)


def test_a_clean_page_has_no_problem(measured):
    found = measured(TOP + definitions(1) + "> A set has no order.\n!! key Order does not count.\n")
    assert found.problems == found.warnings == []
    assert found.maps == []
    assert [(page["page"], page["title"], page["room_mm"]) for page in found.pages] == [(1, "A page", 163)]
    assert 10 < found.pages[0]["used_mm"] < 60
    assert not any("words" in page for page in found.pages)


def test_words_and_highlights_are_no_problem(measured):
    text = TOP + definitions(1) + f"> {' '.join(['a set'] * 20)}\n!! key ==One== and ==two==.\n"
    found = measured(text)
    assert found.problems == found.warnings == []


def test_an_element_stands_beside_the_text_of_a_proof(measured):
    def height(text):
        found = measured(f"{TOP}::: proof\n{text}:::\n")
        assert found.problems == found.warnings == []
        return found.pages[0]["used_mm"]

    text, code = "It holds.\n" * 8, "x = 1\n" * 4 + "```\n"
    assert height(text + "```python {right}\n" + code) == height(text)  # no room of its own, and no box around it
    assert height(text + "```python\n" + code) > height(text) + 10


def test_an_element_that_leaves_a_proof_no_room(measured):
    found = measured(f"{TOP}::: proof\nIt holds.\n```python {{right}}\n{'wide ' * 17}\n```\n:::\n")
    assert [line for line, _ in found.problems] == [8]
    assert found.problems[0][1].startswith("the element at the right leaves ")


def test_an_overfull_page_is_one_problem(measured):
    [(line, text)] = measured(TOP + definitions(14)).problems
    assert line == 4
    assert text.startswith('page 1 "A page" is ')
    assert text.endswith(" mm too tall: start a new page (## TITLE) before line 30, or cut text")


def test_a_block_that_is_taller_than_a_page_is_split(measured):
    """A new page before the first block would be an empty one, and the same message again."""
    [(line, text)] = measured(TOP + "::: definition Set\n" + "A line.\n" * 40 + ":::\n" + definitions(1)).problems
    assert line == 4
    assert text.endswith(" mm too tall: what starts at line 6 is taller than a page; split it in two, "
                         "the second part on a new page (## TITLE), or cut text")


def test_a_block_taller_than_a_page_that_is_not_the_first_needs_both(measured):
    """A new page alone would bring the message that the block is taller than a page, and only then."""
    text = TOP + definitions(1) + "::: definition Set\n" + "A line.\n" * 40 + ":::\n" + definitions(1)
    [(line, text)] = measured(text).problems
    assert line == 4
    assert text.endswith(" mm too tall: what starts at line 9 is taller than a page; start a new page (## TITLE) before it "
                         "and split it in two, the second part on one more page, or cut text")


def test_what_leaves_an_overfull_page_at_the_right_is_still_said(measured):
    found = measured(TOP + definitions(14) + f"```\n{'wide ' * 200}\n```\n")
    assert [line for line, text in found.problems if text == "this line of code runs off the page"] == [48]
    assert [line for line, _ in found.problems] == [4, 48, 48]  # too tall; wider than its place, off the page


def test_notes_that_end_below_the_page(measured):
    [(line, text)] = measured(TOP + definitions(7) + f"> {words(30)}\n" * 5).problems
    assert line == 27
    assert text.startswith("the side notes of page 1 end ")
    assert text.endswith(" mm below the page; shorten the notes from this line on")


def map_of(labels, edges):
    return {"nodes": [{"id": name, "label": label, "type": "definition"} for name, label in labels.items()],
            "edges": [{"from": a, "to": b, "verb": verb} for a, b, verb in edges]}


def with_map(grid, m):
    """A handout with this grid from line 4 on, where one block explains all nodes, and its map."""
    ids = " ".join(f"#{node['id']}" for node in m["nodes"])
    page = f"## A page (slides 1-9)\n{definitions(1, f' {{{ids}}}')}"
    return f"@label Lecture 1\n# Growth (slides 1-9)\n@map\n{grid}\n{page}", m


def test_a_map_that_is_too_wide(measured):
    names = [f"n{n}" for n in range(5)]
    m = map_of({name: f"A rather long statement about convergence number {name[1:]}" for name in names},
               [(a, b, "is the reason behind") for a, b in zip(names, names[1:])])
    found = measured(*with_map(" ".join(names), m))
    assert len([text for line, text in found.problems
                if line == 3 and " mm too wide: its columns are as wide as n0 (" in text]) == 1


def test_a_title_of_a_map_page_that_is_too_long(measured):
    text, m = with_map("a", map_of({"a": "Set"}, []))
    found = measured(text.replace("@map", f"@map | {words(80)}"), m)
    [(line, detail)] = found.problems
    assert line == 3 and detail.startswith(f'the page title "{words(80)}" takes ')
    assert [page["title"] for page in found.pages] == [words(80), "A page"]


LABELS = """<text x="1" y="3">plain</text><text x="1" y="6" fill="var(--mute)">grey</text>
<g fill="var(--mute)"><text x="1" y="9">group</text><g fill="none"><text x="1" y="12">none</text>
<g><text x="1" y="15">inner</text></g><g fill="var(--fig-c)"><text x="1" y="18">deep</text></g></g></g>
<g fill="none"><text x="1" y="21">alone</text></g><text x="1" y="24" fill="var(--fig-a)">a</text>
<text x="1" y="27" fill="var(--fig-b)">b</text><text x="1" y="30" fill="var(--paper)">paper</text>
<text x="1" y="33" style="fill: var(--fig-b)" fill="var(--mute)">styled</text>"""
FIGURE_COLOURS = {  # ink, mute, the three curves, paper
    ("ink", "page"): "#121212 #5F5F5F #121212 #5F5F5F #B8B8B8 #FDFDFC",
    ("ink", "key"): "#FDFDFC #C9C9C6 #FDFDFC #B8B8B8 #8A8A8A #121212",
    ("ink", "main"): "#121212 #5F5F5F #121212 #5F5F5F #B8B8B8 #FDFDFC",
    ("pens", "page"): "#1F2430 #6B7280 #1F2430 #6B7280 #AEB4BE #FFFFFF",
    ("pens", "key"): "#FFFFFF #C3C7CF #FFFFFF #AEB4BE #7F8794 #1F2430",
    ("pens", "main"): "#FFFFFF #F6DAD6 #FFFFFF #F6DAD6 #E3A69F #B5382A",
}


def hex_of(rgb):
    return "#" + "".join(f"{int(n):02X}" for n in re.findall(r"\d+", rgb))


@pytest.mark.parametrize("root", ["", ' fill="none"'], ids=["plain", "none"])
def test_the_colours_of_a_figure(measured, tmp_path, root):
    """On a page, in the key node and in a theorem of the main line, the red card of the theme pens."""
    (tmp_path / "f.svg").write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="20mm" height="36mm" viewBox="0 0 20 36" font-size="2"{root}>'
        f"{LABELS}</svg>", encoding="utf-8", newline="\n")
    m = {"nodes": [{"id": "a", "label": "Set", "type": "theorem", "order": 1, "key": True},
                   {"id": "b", "label": "Map", "type": "theorem", "order": 2}],
         "edges": [{"from": "a", "to": "b", "verb": "gives"}]}
    text, m = with_map("a b\na: ![](f.svg)\nb: ![](f.svg)", m)
    found = measured(text + "![](f.svg)\n", m)
    assert found.problems == found.warnings == []
    colours = probe(found, tmp_path, """[document.body.className].concat([".figure", ".node.focus", ".k-theorem.main"].map(
        (place) => Object.fromEntries([...document.querySelectorAll(place + " svg.fig text")].map(
            (t) => [t.textContent, getComputedStyle(t).fill]))))""")
    theme = colours[0].removeprefix("theme-")
    for place, shown in zip(("page", "key", "main"), colours[1:]):
        ink, mute, a, b, c, paper = FIGURE_COLOURS[theme, place].split()
        assert {name: hex_of(colour) for name, colour in shown.items()} == {
            "plain": ink, "grey": mute, "group": mute, "none": ink, "inner": ink, "deep": c, "alone": ink,
            "a": a, "b": b, "paper": paper, "styled": b}, (theme, place)


@pytest.mark.parametrize("element", ["| a |\n|:--|\n| b |", "![](f.svg)", "```python\nx = 1\n```"])
@pytest.mark.parametrize("opening", ["::: example Lemma 4 | Ten years\nHow?\n---", "::: proof\nIt holds."])
def test_what_follows_an_element_keeps_its_distance(measured, tmp_path, opening, element):
    (tmp_path / "f.svg").write_text(svg('<path d="M0 0"/>'), encoding="utf-8", newline="\n")
    found = measured(f"{TOP}{opening}\n{element}\nSo it is.\n{element}\n$$x$$\n{element}\n```\ny\n```\n:::\n")
    assert found.problems == found.warnings == []
    gaps = probe(found, tmp_path, """[...document.querySelectorAll(".tbl, .figure, .code")].map((el) => {
        const next = el.nextElementSibling;
        return next && !next.matches(".qed") ? (next.getBoundingClientRect().top - el.getBoundingClientRect().bottom) * 25.4 / 96 : null;
    })""")
    assert len(gaps) == 4 and gaps[-1] is None
    assert all(1.6 <= gap <= 1.8 for gap in gaps[:3])


def test_the_solution_keeps_its_distance_from_a_table_of_the_question(measured, tmp_path):
    found = measured(f"{TOP}::: example Lemma 4 | Ten years\n| a |\n|:--|\n| b |\n---\nSo.\n:::\n")
    gap = probe(found, tmp_path, """(document.querySelector(".sol p").getBoundingClientRect().top
        - document.querySelector(".tbl").getBoundingClientRect().bottom) * 25.4 / 96""")
    assert 1.6 <= gap <= 1.8


def test_a_top_line_that_is_too_wide(measured):
    m = map_of({name: name.upper() for name in "abcde"}, [])
    text, m = with_map("a b c d e", m)
    text = text.replace("::: definition Set 1", f"::: theorem {words(12)} | Set 1")
    found = measured(text, m)
    assert len(found.problems) == 5
    assert all(re.fullmatch(r"node \w: its top line is [\d.]+ mm wider than a node may be with 5 columns; "
                            r"shorten the NAME or PRINCIPLE of its block, or use fewer columns", detail)
               for _, detail in found.problems)


@pytest.mark.parametrize("label", ["Set", "A label that takes two lines"])
def test_the_number_of_the_key_node_stands_clear_of_its_label(measured, tmp_path, label):
    """It costs the node 1.5 mm, and a key node without a number keeps its height."""
    def boxes(**order):
        m = {"nodes": [{"id": "a", "label": label, "type": "theorem", "key": True, **order}], "edges": []}
        return probe(measured(*with_map("a", m)), tmp_path, """[".node.focus", ".node.focus .no", ".node.focus .lab"].map(
            (part) => { const r = document.querySelector(part)?.getBoundingClientRect();
                        return r && [r.top, r.bottom, r.height].map((px) => px * 25.4 / 96); })""")

    plain, _, _ = boxes()
    numbered, number, lab = boxes(order=12)
    assert numbered[2] - plain[2] == pytest.approx(1.5, abs=0.05)
    assert numbered[0] < number[0] and number[1] < lab[0]


def test_a_question_is_told_apart_without_colour(measured, tmp_path):
    """Its block and its card alone have a dotted line round them; on the map a pitfall's is dashed."""
    kinds = ["question", "pitfall", "definition", "theorem", "method", "example"]
    m = {"nodes": [{"id": kind, "label": kind, "type": kind, "order": n} for n, kind in enumerate(kinds, 1)], "edges": []}
    blocks = "".join(f"::: {opening} {{#{kind}}}\nx\n:::\n" for kind, opening in zip(kinds, (
        "question Does it last?", "algorithm Count", "definition Set", "theorem Claim 1 | It lasts", "algorithm Add",
        "example Claim 1 | Ten")))
    found = measured(f"# T (slide 1)\n@map\n{' '.join(kinds[:3])}\n{' '.join(kinds[3:])}\n## P (slide 1)\n{blocks}", m)
    assert found.problems == []
    line = ("Object.fromEntries([...document.querySelectorAll('.node, .blk')].map((el) => [el.className.split(' ')[1], "
            "[...new Set(['::before', '::after'].map((part) => getComputedStyle(el, part)).filter((style) => "
            "style.content !== 'none' && parseFloat(style.borderTopWidth) > 0).map((style) => style.borderTopStyle))]]))")
    styles = probe(found, tmp_path, line)
    assert styles.pop("k-question") == styles.pop("question") == ["dotted"]
    assert styles.pop("k-pitfall") == ["dashed"]
    assert len(styles) == 8 and all(set(style) <= {"solid"} for style in styles.values())


def test_edges_that_cross(measured):
    labels = {"a": "Set", "b": "A pair whose order counts", "c": "Union of two sets", "d": "Subset"}
    m = map_of(labels, [("a", "d", "needs"), ("b", "c", "gives")])
    found = measured(*with_map("a b\nc d", m))
    assert found.problems == [
        (3, "edges a -> d and b -> c cross: swap two of these nodes in the grid, or drop one edge")]
    assert [(drawn["id"], drawn["nodes"], drawn["edges"]) for drawn in found.maps] == [("map1", 4, 2)]


@pytest.mark.parametrize("grid", ["a b\nc d", "a . b\nc . d"])
@pytest.mark.parametrize("labels", [("A", "B", "C", "D"), ("Set", "Map", "Sum", "Set two")])
def test_edges_that_cross_in_a_symmetrical_map(measured, grid, labels):
    """Nodes of one size: both edges have their middle at the crossing."""
    m = map_of(dict(zip("abcd", labels)), [("a", "d", "needs"), ("b", "c", "gives")])
    assert measured(*with_map(grid, m)).problems == [
        (3, "edges a -> d and b -> c cross: swap two of these nodes in the grid, or drop one edge")]


def test_a_diagonal_that_crosses_a_straight_edge(measured):
    m = map_of({name: name.upper() for name in "abcdef"}, [("a", "d", "needs"), ("e", "f", "gives")])
    crossing = (3, "edges e -> f and a -> d cross: swap two of these nodes in the grid, or drop one edge")
    assert crossing in measured(*with_map("a e b\nc f d", m)).problems  # beside it: a relation word has no free place


def test_edges_that_do_not_cross(measured):
    m = map_of({name: name.upper() for name in "abcdef"}, [(a, b, "x") for a, b in ("ab", "ad", "ae", "be", "cf", "bc")])
    assert measured(*with_map("a b c\nd e f", m)).problems == []


def test_the_empty_top_left_corner_is_not_said_twice(measured):
    m = map_of({name: name.upper() for name in "abcde"}, [("a", "b", "x"), ("c", "d", "x"), ("d", "e", "x")])
    found = measured(*with_map(". . a\n. . b\nc d e", m))
    assert not any("top left" in text for _, text in found.warnings)


def test_another_empty_corner_is_fine(measured):
    m = map_of({name: name.upper() for name in "abcde"}, [("a", "b", "x"), ("c", "d", "x"), ("d", "e", "x")])
    found = measured(*with_map("c d e\n. . b\n. . a", m))
    assert found.warnings == []


def test_a_formula_that_cannot_be_set(measured):
    found = measured(TOP + "::: definition Set\n$x$ and $\\bad$ here.\n:::\n")
    assert found.problems == [(7, "formula \\bad: Undefined control sequence")]


def test_a_title_with_a_formula_is_reported_with_its_tex(measured, real_browser):
    # like KaTeX, this stub leaves the formula's text more than once
    stub = "window.katex = {render: (tex, el) => { el.innerHTML = `<i>x2</i><i>${tex}</i><i>x2</i>`; }};\n"
    real_browser[sheet.KATEX_JS].write_text(stub, encoding="utf-8", newline="\n")
    found = measured(TOP.replace("## A page", "## Growth of $x^2$") + definitions(14))
    assert [page["title"] for page in found.pages] == ["Growth of x^2"]
    [(line, text)] = found.problems
    assert line == 4 and text.startswith('page 1 "Growth of x^2" is ')


def test_a_font_that_did_not_load(measured, real_browser):
    for name in ("fonts/FiraMono-Regular-latin.woff2",):
        real_browser[name].write_bytes(b"not a font")
    found = measured(TOP + definitions(1))
    assert any(line == 0 and text.startswith("font not loaded: ") for line, text in found.problems)


def test_a_missing_katex_is_one_line(measured, real_browser):
    real_browser[sheet.KATEX_JS].unlink()
    with pytest.raises(handout_render.RenderFailed) as caught:
        measured(TOP + "::: definition Set\n$x$ and $y$\n:::\n")
    assert str(caught.value) == "handout render: the page reported an error: KaTeX did not load"


# ---- Task 20n: messages that say which line, and by how much ----

@pytest.mark.parametrize("title, on_map, room, more", [
    ("word " * 24 + "end", False, 60, ""),
    ("word " * 40 + "end", True, 90, ""),
    ("复利与贴现" * 12, False, 60, "; a Chinese, Japanese or Korean character counts as two"),
])
def test_a_title_of_two_lines_is_named_with_its_room(measured, title, on_map, room, more):
    if on_map:
        text, m = with_map("a", map_of({"a": "Set"}, []))
        found, line = measured(text.replace("@map", f"@map | {title}"), m), 3
    else:
        found, line = measured(TOP.replace("A page", title) + definitions(1)), 4
    [(at, text)] = [(at, text) for at, text in found.problems if text.startswith("the page title ")]
    assert at == line
    assert re.fullmatch(re.escape(f'the page title "{title}" takes ') + r"\d+"
                        + re.escape(f" lines; about {room} characters fit on one{more}"), text)


WIDE = "A rather long statement on convergence in the mean of a bounded sequence of sums"


def test_a_map_that_is_too_wide_says_which_lines_make_it_so(measured, tmp_path):
    (tmp_path / "wide.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="42mm" height="5mm" '
                                       'viewBox="0 0 42 5"><path d="M0 0h42"/></svg>', encoding="utf-8")
    m = map_of({"lab": WIDE, "det": "D", "top": "T", "fig": "F", "short": "S"}, [])
    m["nodes"][2]["type"] = "example"
    text = (f"@label Lecture 1\n# Growth (slides 1-9)\n@map\nlab det top fig short\ndet: {WIDE}\nfig: ![](wide.svg)\n\n"
            f"## A page (slides 1-9)\n{definitions(1, ' {#lab #det #fig #short}')}"
            "::: example Sums of a bounded sequence | Three sums {#top}\nA question.\n---\nAn answer.\n:::\n")
    m["edges"] = [{"from": a, "to": b, "verb": "is the reason behind"}
                  for a, b in (("lab", "det"), ("det", "top"), ("top", "fig"), ("fig", "short"))]
    [text] = [text for _, text in measured(text, m).problems if " mm too wide: " in text]
    found = re.fullmatch(
        r"the map is ([\d.]+) mm too wide: its columns are as wide as lab \([\d.]+ mm, its label\), "
        r"det \([\d.]+ mm, its detail\), top \([\d.]+ mm, its top line \"Example of Sums of a bounded sequence\"\), "
        r"fig \([\d.]+ mm, its figure\), short \([\d.]+ mm, its (?:top line \"Definition\"|label)\) and the gaps between them "
        r"hold .*; shorten these by about (\d+) characters in all, or use fewer columns", text)
    assert found, text
    over, characters = float(found[1]), int(found[2])
    assert over / 1.6 <= characters <= over / 1.15 + 1
