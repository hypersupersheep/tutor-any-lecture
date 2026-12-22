"""The handout: reading handout.md, and the checks of handout validate. No test here starts a browser."""
import json
import shutil
from importlib import resources

import pytest

from conftest import fx
from tutor_any_lecture import handout, markup
from tutor_any_lecture.cli import main
from tutor_any_lecture.unit import UnitPaths

HEAD = "@label Lecture 2\n# Sets (slides 1-9)\n## A page (slides 1-9)\n"  # what follows stands from line 4 on


def read(text):
    return handout.read_handout(text)


def problems(text):
    return [str(p) for p in read(text)[1]]


def raws(texts):
    return [t.raw for t in texts]


# ---- the document (M2) ------------------------------------------------------------------

EVERY_ELEMENT = """@lang en
@label Lecture 7
# Matrices (slides 1-24)
@map
a  b
.  c
a: a *line*
a: ![](figures/a.svg)

## Eigenvalues (slides 3-9, 04:10-17:35)
::: definition Eigenvalue {#a #b}
A *scalar*.
$$Av=\\lambda v$$
:::
> plain note
>> pen note
::: theorem Lemma 4 | Distinct {#c}
Text.
:::
::: example Lemma 4 | A matrix
Find it.
| x | $m$ | value |
|:--|:-:|--:|
| a | b | c |
{right}
---
Solved.
:::
::: algorithm Power
Input: numbers.
1. Loop
  1. Again
    1. Deep
:::
::: proof Idea
Short.
:::
!! key One.
> on the remark
!! note Two.
!! exam Three.
| p | q |
|--|:-:|
| 1 | 2 |
> on the table
![A *plot*](figures/p.svg)
> on the figure
```python
x = 1

y = "*"
```
> on the code
::: definition Last
![](figures/q.svg) {right}
:::
"""


def test_reads_every_element():
    doc, found = read(EVERY_ELEMENT)
    assert found == []
    assert (doc.lang, doc.label.raw, doc.title.raw, doc.title.line, doc.source.raw) == (
        "en", "Lecture 7", "Matrices", 3, "(slides 1-24)")
    (section,) = doc.maps
    assert (section.view, section.line) == ("", 4)
    assert [(row.line, row.cells) for row in section.grid] == [(5, ["a", "b"]), (6, [None, "c"])]
    assert [(t.line, t.raw) for t in section.details["a"]] == [(7, "a *line*")]
    assert [(f.line, f.path) for f in section.figures["a"]] == [(8, "figures/a.svg")]

    (page,) = doc.pages
    assert (page.line, page.title.raw, page.source.raw) == (10, "Eigenvalues", "(slides 3-9, 04:10-17:35)")
    assert [(item.kind, item.line) for item in page.items] == [
        ("definition", 11), ("theorem", 17), ("example", 20), ("algorithm", 29), ("proof", 35),
        ("remark", 38), ("remark", 40), ("remark", 41), ("table", 42), ("figure", 46), ("code", 48), ("definition", 54)]
    definition, theorem, example, algorithm, proof, key, note, exam, table, figure, code, last = page.items

    assert (definition.ids, definition.title.raw, definition.name) == (["a", "b"], "Eigenvalue", None)
    assert [(p.kind, p.line) for p in definition.parts] == [("paragraph", 12), ("display", 13)]
    assert definition.parts[1].tex == r"Av=\lambda v"
    assert [(n.line, n.pen, n.text.raw) for n in definition.notes] == [(15, False, "plain note"), (16, True, "pen note")]
    assert (theorem.name.raw, theorem.title.raw, theorem.ids) == ("Lemma 4", "Distinct", ["c"])
    assert [(p.kind, p.line) for p in example.parts] == [
        ("paragraph", 21), ("table", 22), ("solution", 26), ("paragraph", 27)]
    inner = example.parts[1]
    assert (inner.align, inner.right, raws(inner.head)) == ("lcr", True, ["x", "$m$", "value"])
    assert [(row.line, raws(row.cells)) for row in inner.rows] == [(24, ["a", "b", "c"])]
    assert [(p.kind, p.line, getattr(p, "level", None)) for p in algorithm.parts] == [
        ("paragraph", 30, None), ("step", 31, 0), ("step", 32, 1), ("step", 33, 2)]
    assert (proof.label.raw, proof.title) == ("Idea", None)
    assert [(r.mark, r.text.raw) for r in (key, note, exam)] == [("key", "One."), ("note", "Two."), ("exam", "Three.")]
    assert (table.align, table.right) == ("lc", False)
    assert (figure.caption.raw, figure.path, figure.right) == ("A *plot*", "figures/p.svg", False)
    assert markup.count(figure.caption.nodes, "term") == 1
    assert (code.lang, code.text, code.right) == ("python", 'x = 1\n\ny = "*"', False)
    assert last.parts[0].right is True
    assert [[(n.line, n.text.raw) for n in item.notes] for item in (key, note, exam, table, figure, code, last)] == [
        [(39, "on the remark")], [], [], [(45, "on the table")], [(47, "on the figure")], [(53, "on the code")], []]


def test_a_bar_in_a_cell():
    doc, found = read(HEAD + "| $|x|$ | a\\|b |\n|--|--|\n| $\\|y\\|$ | c |\n")
    (table,) = doc.pages[0].items
    assert (found, raws(table.head), raws(table.rows[0].cells)) == ([], ["$|x|$", "a|b"], [r"$\|y\|$", "c"])


SOURCE = "a page title ends with its source, such as (slides 12-18, 14:20-31:05)"
OPEN = "the ::: block opened here is not closed"
RIGHT = "{right} works inside a block only"
LANG = "write @lang TAG, such as @lang en or @lang zh"
TABLE = "| a | b |\n|--|--|\n| 1 | 2 |\n"


@pytest.mark.parametrize("text, detail", [
    (HEAD + "===\n", "line 4: === belongs to the review sheet; in a handout a new page starts with ## TITLE"),
    (HEAD + "Loose words.\n", "line 4: text stands in a block (::: ... :::), in a !! line or in a side note (> )"),
    (HEAD + "::: definition A\nText.\n", f"line 4: {OPEN}"),
    (HEAD + "::: definition A\nText.\n## B (slide 2)\n::: proof\nText.\n:::\n", f"line 4: {OPEN}"),
    (HEAD + "::: example A sum\nAdd.\n:::\n",
     "line 4: write ::: example PRINCIPLE | TITLE: an example names what it is an example of"),
    (HEAD + "::: theorem Uniqueness\nText.\n:::\n",
     "line 4: write ::: theorem NAME | TITLE (such as Proposition 1 | Characteristic equation)"),
    ("# T\n## A page\n", f"line 2: {SOURCE}"),
    ("# T\n## A page (slide 14-16)\n", f"line 2: {SOURCE}"),
    (HEAD + "| a | b |\n| 1 | 2 |\n",
     "line 4: a table needs a second line that sets each column: |:--|:-:|--:|"),
    (HEAD + "| a | b |\n|--|--|\n| 1 |\n", "line 6: this table row has 1 cells and the head has 2"),
    (HEAD + "| a | b |\n|--|\n| 1 | 2 |\n", "line 5: this table row has 1 cells and the head has 2"),
    (HEAD + "::: definition A\n![](a.svg) {right}\n![](b.svg) {right}\n:::\n",
     "line 4: a block takes one element at the right"),
    (HEAD + ":::\n", "line 4: this ::: closes no block"),
    (HEAD + "::: lemma A | B {#a}\n[x](#a)\n---\n1. One\n:::\n",
     "line 4: a block is one of: definition, theorem, example, algorithm, proof"),
    ("", "the file is empty"),
    (" \n\n", "the file is empty"),
    (HEAD + "@map\na  b\na: text\n", "line 4: @lang, @label and @map stand before the first ## page"),
    (HEAD + "@label Late\n", "line 4: @lang, @label and @map stand before the first ## page"),
    ("@lang\n# T\n", f"line 1: {LANG}"),
    ("@lang chinese\n# T\n", f"line 1: {LANG}"),
    (HEAD + TABLE + "{right}\n", f"line 7: {RIGHT}"),
    (HEAD + "```python {right}\nx\n```\n", f"line 4: {RIGHT}"),
    (HEAD + "![](a.svg) {right}\n", f"line 4: {RIGHT}"),
    ("# T\n@map\na\n@map v\na\n@map v\na\n", "line 6: @map v stands twice; keep one"),
    ("# T\n@map\na\na-b\n",
     "line 4: in the @map section a line is a grid row (node ids and dots) or a detail (ID: text)"),
    ("# T\n# U\n", "line 2: the title (# ) may appear once; a page starts with ## TITLE"),
    ("## A page (slide 1)\n", "line 1: the handout needs a title line: # TITLE (source)"),
    ("# T\nLoose.\n\nMore.\n", "line 2: this line stands before the first page; start a page with ## TITLE (source)"),
    (HEAD + "> A note.\n", "line 4: a side note follows the block it explains; this one follows nothing"),
    (HEAD + "!! hint Text.\n", "line 4: write !! key TEXT, !! note TEXT or !! exam TEXT"),
    (HEAD + "![a](b c.svg)\n",
     "line 4: a figure is ![caption](figures/NAME.svg), with {right} to set it at the right of its block"),
    (HEAD + "::: definition\nText.\n:::\n", "line 4: a definition needs a title: ::: definition TITLE"),
    (HEAD + "::: proof {#p}\nText.\n:::\n", "line 4: a proof takes no {#id}; put it on the theorem"),
    (HEAD + "::: definition A\n---\n:::\n", "line 5: --- opens the solution of an example, once"),
    (HEAD + "::: definition A\n$$x$$.\n:::\n", "line 5: a display formula is one line: $$...$$"),
])
def test_markup_problems(text, detail):
    assert problems(text) == [detail]


def test_a_block_left_open_does_not_swallow_the_pages_after_it():
    doc, _ = read(HEAD + "::: definition A\nText.\n## B (slide 2)\n::: proof\nText.\n:::\n")
    assert [(p.title.raw, [item.kind for item in p.items]) for p in doc.pages] == [
        ("A page", ["definition"]), ("B", ["proof"])]


@pytest.mark.parametrize("line", ["> a note", "!! key a remark"])
def test_a_block_that_is_not_closed_before_its_notes_is_said_once(line):
    where = "its side notes" if line.startswith(">") else "a !! line"
    text = HEAD + f"::: definition A\nText.\n{line}\n{line}\n::: proof\nText.\n:::\n"
    assert problems(text) == [f"line 6: close the block (:::) before {where}"]


def test_a_code_block_left_open_does_not_swallow_the_pages_after_it():
    fence = "a code block opens with ```LANGUAGE and closes with ``` on its own line"
    text = HEAD + "::: definition A\n```python\nx = 1\n:::\n## B (slide 2)\n```python\ny = 2\n```\n"
    doc, found = read(text)
    assert [str(p) for p in found] == [f"line 5: {fence}"]
    assert [code.text for code in (doc.pages[0].items[0].parts[0], doc.pages[1].items[0])] == ["x = 1", "y = 2"]


@pytest.mark.parametrize("tag, chinese", [
    ("en", False), ("zh", True), ("zh-Hans", True), ("ZH-hant-TW", True), ("fil", False), ("pt-BR", False)])
def test_a_language_tag(tag, chinese):
    doc, found = read(f"@lang {tag}\n# T\n")
    assert (doc.lang, doc.chinese, found) == (tag, chinese, [])


def test_the_language_is_english_unless_the_file_says_otherwise():
    assert read("# T\n")[0].lang == "en"


def test_problems_stand_in_line_order():
    found = problems("## A\n===\n::: proof\n[x](#no) and $y\n")
    assert [p.split(":")[0] for p in found] == ["line 1", "line 1", "line 2", "line 3", "line 4", "line 4"]


# ---- the text inside a line (M3) --------------------------------------------------------


def paragraph(line):
    """The nodes of ``line`` as the paragraph of a block, which must have no problem."""
    doc, found = read(HEAD + f"::: definition A {{#a}}\n{line}\n:::\n")
    assert found == []
    return doc.pages[0].items[0].parts[0].text.nodes


def plain(nodes):
    return "".join(n.text if n.kind == "text" else plain(n.children) for n in nodes)


def counts(line):
    nodes = paragraph(line)
    return {kind: n for kind in ("term", "strong", "hl", "fix", "formula", "link") if (n := markup.count(nodes, kind))}


def test_inline_marks():
    assert counts("按*本金*计息") == {"term": 1}
    assert counts("2 * 3 * 4") == counts("2*3*4") == {}
    assert counts("**a** and ==b==") == {"strong": 1, "hl": 1}
    (fix,) = [n for n in paragraph("so ~~162.98~~{{162.89}}.") if n.kind == "fix"]
    assert [(part.kind, plain(part.children)) for part in fix.children] == [("wrong", "162.98"), ("right", "162.89")]


@pytest.mark.parametrize("line, expected", [
    ("*a **b** c*", {"term": 1, "strong": 1}),
    ("***a***", {"term": 1, "strong": 1}),
    ("a *b * c", {}),
    ("$a*b$ and $c*d$", {"formula": 2}),
    ("*a $x*y$ b*", {"term": 1, "formula": 1}),
    ("costs \\$5, then \\$6", {}),
    ("see [the first](#a) and [](#a)", {"link": 2}),
    ("see [the *first*](https://example.org/#a)", {"term": 1}),
    ("~~$x$~~{{$y$}}", {"fix": 1, "formula": 2}),
])
def test_marks_beside_each_other(line, expected):
    assert counts(line) == expected


def test_a_page_link_keeps_its_block_and_its_text():
    (link,) = [n for n in paragraph("see [the first](#a)") if n.kind == "link"]
    assert (link.text, plain(link.children)) == ("a", "the first")


FIX = "~~wrong~~{{right}} takes one word or one number in each part"
TEX_FIX = r"\fix{wrong}{right} takes one word or one number in each part"
WHY = r"\why{reason}{sign} is not closed"
STACKED = ("a reason above a relation sign cannot hold a stacked fraction; "
           "move it into the sentence before the formula")


@pytest.mark.parametrize("line, message", [
    ("a ==b", "a highlight ==...== is not closed"),
    ("a $b", "an inline formula $...$ is not closed"),
    ("a [[b]]", "[[...]] is the review sheet's answer mark; a handout has no blanks"),
    ("$a=[[b]]$", "[[...]] is the review sheet's answer mark; a handout has no blanks"),
    ("~~two words~~{{b}}", FIX),
    ("~~a~~{{two words}}", FIX),
    ("~~x~~", FIX),
    ("~~x~~ {{y}}", FIX),
    ("~~wrong", FIX),
    (r"$\fix{a b}{c}$", TEX_FIX),
    (r"$\fix{a}$", TEX_FIX),
    (r"$$x=\fix{a}{b c}$$", TEX_FIX),
    (r"$a\why{by 1}{=$", WHY),
    (r"$a\why{by 1$", WHY),
    (r"$$a\why{by \{1\}{=}b$$", WHY),
    (r"$a\why{\frac{1}{2}}{=}b$", STACKED),
    (r"$a\why{\dfrac12}{=}b$", STACKED),
    (r"$a\why{\tfrac12}{=}b$", STACKED),
    (r"$a\why{1 \over 2}{=}b$", STACKED),
    (r"$$a\why{\binom{n}{k}}{=}b$$", STACKED),
    ("[x](#foo)", "no block is named #foo"),
    ("[x](#foo-bar)", "no block is named #foo-bar"),
])
def test_inline_problems(line, message):
    assert problems(HEAD + f"::: definition A\n{line}\n:::\n") == [f"line 5: {message}"]


@pytest.mark.parametrize("line", [
    r"$a\why{by \overline{x}}{=}b$", r"$$a\why{$v\neq0$}{\iff}b\why{ii}=c$$", r"$\tfrac12\fix{4}{3}$",
])
def test_reasons_and_corrections_of_a_formula(line):
    assert problems(HEAD + f"::: definition A\n{line}\n:::\n") == []


def test_inline_problems_of_a_side_note():
    assert problems(HEAD + "!! key Text.\n> " + r"$a\why{\frac12}{=}b$" + "\n") == [f"line 5: {STACKED}"]


def test_an_id_on_two_blocks():
    block = "::: definition A {#x}\nText.\n:::\n"
    assert problems(HEAD + block + block) == ["line 7: #x names two blocks; the first stands at line 4"]


# ---- the command and the map (M4, M5) ---------------------------------------------------

CLEAN = """@label Lecture 1
# Savings (slides 1-3, 0:00-2:58)

@map
simple  compound  frequency
.       quoted    ear
compound: interest on *interest*

## Interest on interest (slide 1, 0:30-2:00)

::: definition Simple interest {#simple}
Interest is paid on the deposit only.
:::

::: definition Compound interest {#compound}
Interest is paid on the balance: $B_{n+1}=(1+r)B_n$.
:::
> “the interest you earned is added to the balance” (1:00)

## Frequency (slide 2, 2:00-2:58)

::: algorithm Comparing two accounts {#frequency #ear #quoted}
1. Compute both effective annual rates.
1. Take the higher one.
:::
"""
GRID = "simple  compound  frequency\n.       quoted    ear\n"
NAMES = ["markup", "map", "citations", "figures", "characters", "limits"]


def write_handout(unit, text):
    UnitPaths(unit).handout.write_text(text, encoding="utf-8", newline="\n")


def edit_json(path, change):
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8", newline="\n")


@pytest.fixture
def unit(tmp_path):
    """The unit ``ok`` with the clean handout."""
    folder = tmp_path / "课程 资料"
    shutil.copytree(fx("units", "ok"), folder)
    write_handout(folder, CLEAN)
    return folder


def replaced(old, new, text=CLEAN):
    assert old in text
    return text.replace(old, new, 1)


def found(unit, name):
    """(status, details) of each entry of the check ``name``."""
    return [(r.status, r.details) for r in handout.validate_unit(unit) if r.name == name]


def validate(unit):
    return main(["handout", "validate", "--unit", str(unit)])


def test_a_clean_handout_passes(unit, capsys):
    assert [(r.name, r.status, r.details) for r in handout.validate_unit(unit)] == [(name, "PASS", []) for name in NAMES]
    before = UnitPaths(unit).map.read_bytes()
    assert validate(unit) == 0
    assert capsys.readouterr().out.splitlines() == [f"PASS {name}" for name in NAMES]
    assert UnitPaths(unit).map.read_bytes() == before


CORNER = "the top left corner of the map is empty; reading starts there, so put the first node of the main line in it"


def test_validate_prints_problems_and_warnings_apart(unit, capsys):
    write_handout(unit, replaced(GRID, ".  compound  frequency\nsimple  quoted  .\n"))
    assert validate(unit) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[1:5] == ["FAIL map", "  line 4: node ear is not placed in the grid", "WARN map", f"  line 4: {CORNER}"]
    write_handout(unit, replaced(GRID, ".  compound  frequency\nsimple  quoted  ear\n"))
    assert validate(unit) == 0
    assert capsys.readouterr().out.splitlines()[1:3] == ["WARN map", f"  line 4: {CORNER}"]


def test_validate_without_a_handout(unit, capsys):
    UnitPaths(unit).handout.unlink()
    assert validate(unit) == 1
    out, err = capsys.readouterr()
    assert (out, err) == ("", f"handout.md: not found in {unit}\n")


def test_validate_a_handout_that_is_not_utf8(unit, capsys):
    UnitPaths(unit).handout.write_bytes("# Caf\u00e9".encode("latin-1"))
    assert validate(unit) == 1
    assert capsys.readouterr() == ("", "handout.md: not valid UTF-8\n")


def test_an_empty_handout_has_one_problem(unit):
    write_handout(unit, "\n")
    results = handout.validate_unit(unit)
    assert [(r.name, r.status, r.details) for r in results if r.details] == [("markup", "FAIL", ["the file is empty"])]
    assert [r.name for r in results] == NAMES


def add_edge(a, b, verb="is"):
    return lambda m: m["edges"].append({"from": a, "to": b, "verb": verb})


def two_views(m):
    """Views left and right that share simple and compound, and with them an edge from a node to itself."""
    add_edge("simple", "simple")(m)
    m["views"] = [{"id": "left", "nodes": ["simple", "compound", "frequency"]},
                  {"id": "right", "nodes": ["simple", "compound", "frequency", "ear", "quoted"]}]


START = "start from this one, a row to a line, and move the nodes: simple  compound  frequency  ear / quoted"
NO_BLOCK = "has no block in the handout; add {#ear} to the block that explains it"
SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="9mm" height="9mm" viewBox="0 0 9 9"/>'


@pytest.mark.parametrize("old, new, change, expected", [
    ("ear\n", "ear  zz\n", None, ["line 6: zz is not a node of map.json"]),
    ("ear\n", "ear  simple\n", None, ["line 6: node simple is placed twice"]),
    ("    ear\n", "\n", None, ["line 4: node ear is not placed in the grid"]),
    ("@map\n", "@map left\n",
     lambda m: m.update(views=[{"id": "left", "nodes": ["simple", "compound", "frequency", "ear"]},
                               {"id": "rest", "nodes": ["quoted"]}]),
     ["line 1: no grid for @map rest; start from this one, a row to a line, and move the nodes: quoted",
      "line 6: node quoted is not in view left"]),
    (GRID, "", None, [f"line 4: no grid for @map; {START}"]),
    ("@map\n" + GRID + "compound: interest on *interest*\n", "", None, [f"line 1: no grid for @map; {START}"]),
    ("ear\n", "ear  .  .  .\n", None, ["line 4: the grid has 6 columns and 2 rows; 5 and 6 are the limits"]),
    ("ear\n", "ear\n" + ".\n" * 5, None, ["line 4: the grid has 3 columns and 7 rows; 5 and 6 are the limits"]),
    ("*interest*\n", "*interest*\ncompound: two\ncompound: three\n", None,
     ["line 9: node compound has 3 detail lines; two is the limit"]),
    ("*interest*\n", "*interest*\near: ![](a.svg)\near: ![](a.svg)\n", None,
     ["line 9: node ear has 2 figures; one is the limit"]),
    ("*interest*\n", "*interest*\nzz: one\nzz: ![](a.svg)\n", None, ["line 8: zz is not a node of map.json"]),
    (" #ear", "", None, [f"line 4: node ear {NO_BLOCK}"]),
    ("", "", add_edge("ear", "ear"), ["map.json: edge ear -> ear joins a node to itself"]),
    ("", "", add_edge("simple", "compound"),
     ["map.json: compound -> simple and simple -> compound: keep one edge and put both relations in its verb"]),
    ("@map\n", "@map foo\n", None, ["line 4: @map foo: map.json has no view of that name"]),
    ("", "", two_views, ["map.json: edge simple -> simple joins a node to itself",
                         "line 4: map.json has views; write one grid for each: @map VIEW"]),
    ("@map\n" + GRID, "@map left\nsimple  compound  frequency\n@map right\n" + GRID, two_views,
     ["map.json: edge simple -> simple joins a node to itself"]),
    ("@map\n" + GRID, "@map left\nsimple  compound  frequency\n@map right\n" + GRID,
     lambda m: m.update(views=[{"id": "left", "nodes": ["simple"]}]),
     ["map.json: orphans: compound", "map.json: orphans: frequency", "map.json: orphans: ear", "map.json: orphans: quoted"]),
    ("", "", lambda m: m.update(edges=None), ["map.json: schema: edges is missing or not a list"]),
])
def test_map_problems(unit, old, new, change, expected):
    (unit / "a.svg").write_text(SVG, encoding="utf-8", newline="\n")
    write_handout(unit, replaced(old, new))
    if change:
        edit_json(UnitPaths(unit).map, change)
    assert found(unit, "map") == [("FAIL", expected)]


def test_two_sections_place_a_node_without_a_block(unit):
    """The node is named once, at the first section that places it."""
    edit_json(UnitPaths(unit).map, lambda m: (two_views(m), m["edges"].pop()))
    text = replaced("@map\n" + GRID, "@map left\nsimple  compound  frequency\n@map right\n" + GRID)
    write_handout(unit, replaced("#frequency ", "", replaced(" #ear", "", text)))
    assert found(unit, "map") == [("FAIL", [
        "line 4: node frequency has no block in the handout; add {#frequency} to the block that explains it",
        f"line 6: node ear {NO_BLOCK}"])]


def test_a_map_section_without_map_json(unit):
    UnitPaths(unit).map.unlink()
    assert found(unit, "map") == [("FAIL", ["line 4: @map needs the unit's map.json"])]


def test_an_unreadable_map_json(unit):
    UnitPaths(unit).map.write_bytes(b"{")
    ((status, details),) = found(unit, "map")
    assert (status, len(details)) == ("FAIL", 1)
    assert details[0].startswith("map.json: not valid JSON: ")


def test_a_view_that_is_too_large_is_said_once(unit):
    many = [{"id": f"n{i}", "label": "N", "type": "method"} for i in range(8)]
    edit_json(UnitPaths(unit).map, lambda m: m["nodes"].extend(many))
    assert found(unit, "map") == [("FAIL", ["map.json: view_size: map: 13 nodes and no views"])]


@pytest.mark.parametrize("grid, change, expected", [
    (GRID, lambda m: m["edges"].pop(1), "main line: no edge joins compound (2) and frequency (3)"),
    (".  compound  frequency\nsimple  quoted  ear\n", None, CORNER),
])
def test_map_warnings(unit, grid, change, expected):
    write_handout(unit, replaced(GRID, grid))
    if change:
        edit_json(UnitPaths(unit).map, change)
    assert found(unit, "map") == [("WARN", [f"line 4: {expected}"])]


def test_an_empty_first_column_is_no_empty_corner(unit):
    write_handout(unit, replaced(GRID, ".  simple  compound  frequency\n.  .  quoted  ear\n"))
    assert found(unit, "map") == [("PASS", [])]


def test_a_handout_without_a_map(unit):
    UnitPaths(unit).map.unlink()
    write_handout(unit, replaced("@map\n" + GRID + "compound: interest on *interest*\n", ""))
    assert found(unit, "map") == [("PASS", [])]


# ---- citations and quotations (M6) ------------------------------------------------------

NO_PLACE = "is not in the transcript or the slides"
UNKNOWN_LENGTH = "duration unknown: time citations not range-checked"
UNCHECKED = "sources/transcript.json missing: quotations cited by a time are not checked"
QUOTE = "> “the interest you earned is added to the balance” (1:00)\n"
TIMELESS = replaced(QUOTE, "> “Interest on the deposit only” (slide 1)\n", replaced(
    "(slides 1-3, 0:00-2:58)", "(slides 1-3)", replaced("(slide 1, 0:30-2:00)", "(slide 1)", replaced(
        "(slide 2, 2:00-2:58)", "(slide 2)"))))


def slides_only(unit):
    UnitPaths(unit).transcript.unlink()
    edit_json(UnitPaths(unit).source, lambda s: s.update(kind="slides-only", acquisition="slides", duration=None))


def after_the_text(line):
    """The clean handout with ``line`` below the block Compound interest, on line 18."""
    return replaced(QUOTE, line)


def test_citation_outside_the_lecture(unit):
    write_handout(unit, replaced("(slide 1, 0:30-2:00)", "(slide 40)"))
    assert found(unit, "citations") == [("FAIL", ["line 9: slide 40 > 3"])]
    write_handout(unit, after_the_text("| a | b |\n|--|--|\n| c | d (15:00) |\n"))
    assert found(unit, "citations") == [("FAIL", ["line 20: 15:00 > duration 3:00"])]


def test_each_citation_has_the_line_it_stands_in(unit):
    write_handout(unit, replaced("interest on *interest*", "see (slide 7)", replaced(
        "Take the higher one.", "Take $f(9:00)$ and (slides 2-8), (9:00).")))
    assert found(unit, "citations") == [("FAIL", [
        "line 7: slide 7 > 3", "line 24: slide 8 > 3", "line 24: 9:00 > duration 3:00"])]


def test_quotations_are_checked(unit):
    write_handout(unit, replaced("is added to the balance", "is taken from the balance"))
    ((status, details),) = found(unit, "citations")
    assert (status, len(details)) == ("FAIL", 1)
    assert details[0].startswith("line 18: quote 'the interest you earned is taken") and NO_PLACE in details[0]

    write_handout(unit, after_the_text("> “savers should compare effective rates” (0:10)\n"))
    assert found(unit, "citations") == [("WARN", [
        "line 18: quote 'savers should compare effective rates' is not at (0:10); found at 2:30"])]

    row = "| “the interest you earned is taken from the balance” | (1:00) |\n"
    write_handout(unit, after_the_text("| Words | Time |\n|--|--|\n" + row))
    ((status, details),) = found(unit, "citations")
    assert (status, len(details)) == ("FAIL", 1)
    assert details[0].startswith("line 20: quote") and NO_PLACE in details[0]


def test_a_quotation_in_a_cell_after_a_greater_sign(unit):
    """The first cell's sign does not turn the row into a Markdown quotation."""
    row = "| > 5% | “the interest you earned is added to the balance” | (1:00) |\n"
    write_handout(unit, after_the_text("| Rate | Words | Time |\n|--|--|--|\n" + row))
    assert found(unit, "citations") == [("PASS", [])]


def test_a_side_note_without_a_source_takes_none(unit):
    write_handout(unit, after_the_text("> A remark of four words\n!! exam “or even every day” (2:00)\n"))
    assert found(unit, "citations") == [("PASS", [])]


def test_slides_only_unit(unit):
    slides_only(unit)
    write_handout(unit, TIMELESS)
    assert found(unit, "citations") == [("PASS", [])]
    write_handout(unit, replaced("(slide 2)", "(slide 2, 2:00)", TIMELESS))
    assert found(unit, "citations") == [("FAIL", ["line 20: time citation in a slides-only unit: (slide 2, 2:00)"])]


def test_missing_transcript_and_duration_warn(unit, capsys):
    UnitPaths(unit).transcript.unlink()
    edit_json(UnitPaths(unit).plan, lambda p: p.update(duration_s=None))
    edit_json(UnitPaths(unit).source, lambda s: s.update(duration=None))
    assert found(unit, "citations") == [("WARN", [f"line 2: {UNKNOWN_LENGTH}", f"line 2: {UNCHECKED}"])]
    assert validate(unit) == 0
    capsys.readouterr()


def test_without_a_transcript_times_and_slide_quotations_are_still_checked(unit):
    UnitPaths(unit).transcript.unlink()
    write_handout(unit, after_the_text(
        "> “words that only the speaker said” (slide 1, 1:00)\n> “words that no slide holds” (slide 1)\n> Late (15:00)\n"))
    (status, details), warning = found(unit, "citations")
    assert (status, len(details)) == ("FAIL", 2)
    assert details[0].startswith("line 19: quote 'words that no slide holds'")
    assert details[1] == "line 20: 15:00 > duration 3:00"
    assert warning == ("WARN", [f"line 2: {UNCHECKED}"])


def test_handout_without_a_plan(unit):
    UnitPaths(unit).plan.unlink()
    assert found(unit, "citations") == [("PASS", [])]
    write_handout(unit, replaced("(1:00)", "(15:00)"))
    assert "line 18: 15:00 > duration 3:00" in found(unit, "citations")[0][1]


# ---- figures (M7) -----------------------------------------------------------------------


def svg(inside="", attributes="", head='width="9mm" height="9mm" viewBox="0 0 9 9"'):
    return f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" {head} {attributes}>{inside}</svg>'


def with_figure(unit, content, path="figures/f.svg"):
    """Write ``content`` as the figure and a handout that shows it on line 18."""
    if content is not None:
        (unit / "figures").mkdir(exist_ok=True)
        data = content if isinstance(content, bytes) else content.encode("utf-8")
        (unit / "figures" / "f.svg").write_bytes(data)
    write_handout(unit, after_the_text(f"![]({path})\n"))
    return found(unit, "figures")


PLAIN = "a figure is plain shapes and text"
SIZE = "figure figures/f.svg needs width and height in mm and a viewBox on its <svg>"


@pytest.mark.parametrize("content, message", [
    (None, "figure figures/f.svg: no such file in the unit folder"),
    ("<svg><g></svg>", "figure figures/f.svg: not well-formed XML (mismatched tag: line 1, column 10)"),
    (svg("<text>\u00e9</text>").encode("latin-1"), "figure figures/f.svg: not well-formed XML (not UTF-8)"),
    *[(content, f"figure figures/f.svg holds {what}; {PLAIN}") for what, content in [
        ("<script>", svg("<script>1</script>")),
        ("<script>", svg('<s:SCRIPT xmlns:s="http://www.w3.org/2000/svg"/>')),
        ("<foreignobject>", svg("<g><foreignObject/></g>")),
        ("<image>", svg('<image href="#a"/>')),
        ("<style>", svg("<style>g{}</style>")),
        ("<iframe>", svg("<iframe/>")),
        ("onload=", svg(attributes='ONLOAD="x()"')),
        ("href=", svg('<use xlink:href="https://example.org/a.svg"/>')),
        ("href=", svg('<a href="java&#115;cript:x()"/>')),
        ("src=", svg('<g SRC="a.png"/>')),
        ("url(...)", svg('<g fill="url(https://example.org/x)"/>')),
        ("url(...)", svg("<g fill=\"URL( 'https://example.org/x')\"/>")),
        ("url(...)", svg('<g fill="url(#a) url(b.svg#c)"/>')),
        ("url(...)", svg('<g fill="&#117;rl(&quot;b.svg&quot;)"/>')),
        ("style=", svg(r'<g style="fill:u\72l(https://example.org/x)"/>')),
        ("<!DOCTYPE>", '<!DOCTYPE svg [<!ENTITY a "b">]>' + svg()),
        ("<!DOCTYPE>", "<!doctype svg>" + svg()),
        ("<!ENTITY>", '<!ENTITY a "b">' + svg()),
        ("onclick=", svg('<g onclick="x()"><script/></g>')),
    ]],
    (svg(head='width="9" height="9mm" viewBox="0 0 9 9"'), SIZE),
    (svg(head='width="0mm" height="9mm" viewBox="0 0 9 9"'), SIZE),
    (svg(head='width="9mm" height="-9mm" viewBox="0 0 9 9"'), SIZE),
    (svg(head='width="9mm" viewBox="0 0 9 9"'), SIZE),
    (svg(head='width="9mm" height="9mm"'), SIZE),
    (svg(head='width="9mm" height="9mm" viewBox="0 0 9"'), SIZE),
    ('<g width="9mm" height="9mm" viewBox="0 0 9 9"/>', SIZE),
])
def test_figure_problems(unit, content, message):
    assert with_figure(unit, content) == [("FAIL", [f"line 18: {message}"])]


@pytest.mark.parametrize("path, message", [
    ("../out.svg", "use an .svg file inside the unit folder"),
    ("../no.svg", "no such file in the unit folder"),
    ("map.json", "use an .svg file inside the unit folder"),
    ("figures", "no such file in the unit folder"),
])
def test_a_figure_is_an_svg_file_of_the_unit(unit, path, message):
    (unit.parent / "out.svg").write_text(svg(), encoding="utf-8", newline="\n")
    assert with_figure(unit, svg(), path) == [("FAIL", [f"line 18: figure {path}: {message}"])]


def test_a_figure_with_an_absolute_path(unit):
    (unit.parent / "in").mkdir()
    path = unit.parent / "in" / "f.svg"
    path.write_text(svg(), encoding="utf-8", newline="\n")
    where = path.as_posix()
    if any(c in where for c in " ()"):
        pytest.skip("the temporary folder's path cannot stand in the markup")
    assert with_figure(unit, svg(), where) == [
        ("FAIL", [f"line 18: figure {where}: use an .svg file inside the unit folder"])]


def test_a_figure_behind_a_symbolic_link(unit):
    (unit.parent / "out.svg").write_text(svg(), encoding="utf-8", newline="\n")
    try:
        (unit / "link.svg").symlink_to(unit.parent / "out.svg")
    except (OSError, NotImplementedError):
        pytest.skip("this system makes no symbolic links here")
    assert with_figure(unit, None, "link.svg") == [
        ("FAIL", ["line 18: figure link.svg: use an .svg file inside the unit folder"])]


def test_a_plain_figure_passes(unit):
    inside = ("""<defs><linearGradient id="g"/></defs><g fill="url(#g)"/><g fill="url('#g')" stroke="var(--ink)"/>"""
              '<use xlink:href="#g"/><text style="fill: var(--mute)" class="fm">\u00e9</text>')
    assert with_figure(unit, "\ufeff" + svg(inside)) == [("PASS", [])]


def test_a_figure_used_twice_is_reported_once(unit):
    text = replaced("*interest*\n", "*interest*\near: ![](no.svg)\n", after_the_text("![](no.svg)\n"))
    write_handout(unit, text)
    assert found(unit, "figures") == [("FAIL", ["line 8: figure no.svg: no such file in the unit folder"])]


# ---- characters without a font (M8) -----------------------------------------------------

FORMULA = "write it as a formula ($...$)"
SYSTEM = "a system font will print it"


def no_font(char, hint):
    return f"'{char}' (U+{ord(char):04X}) is in none of the handout's fonts; {hint}"


def test_characters_table():
    sets = json.loads((resources.files("tutor_any_lecture") / "data" / "handout" / "characters.json")
                      .read_text(encoding="utf-8"))
    latin, mono, zh = (markup.code_points(sets[name]) for name in ("latin", "mono", "zh"))
    assert list(sets) == ["latin", "mono", "zh"]
    assert (len(latin), len(zh)) == (321, 7946)
    assert {ord(c) for c in "éőß×·€−"} <= latin and not {ord(c) for c in "±λ"} & latin
    assert {ord(c) for c in "复鑫"} <= zh
    assert ord("±") in mono


def test_characters_warn_and_never_fail(unit, capsys):
    write_handout(unit, after_the_text("> The rate λ is ≤ 5, ± one; λ again\n"))
    assert found(unit, "characters") == [("WARN", [f"line 18: {no_font(c, FORMULA)}" for c in "λ≤±"])]
    write_handout(unit, after_the_text("> Теорема\n"))
    assert found(unit, "characters") == [
        ("WARN", [*(f"line 18: {no_font(c, SYSTEM)}" for c in "Теорм"), "and 1 more"])]
    assert validate(unit) == 0
    capsys.readouterr()


def test_a_whole_handout_in_russian_or_greek_passes(unit, capsys):
    for words in ("Процентная ставка", "Επιτόκιο και κεφάλαιο"):
        text = f"@lang {'ru' if words[0] == 'П' else 'el'}\n" + replaced("Interest is paid on the deposit only", words)
        write_handout(unit, replaced("Comparing two accounts", words, text))
        assert validate(unit) == 0
    assert "FAIL" not in capsys.readouterr().out


def test_names_and_chinese_pass(unit):
    write_handout(unit, after_the_text("> Erdős, Łukasiewicz, 复利\n> $λ$ and \\$5, with ± beside the Chinese\n"))
    assert found(unit, "characters") == [("PASS", [])]


def test_a_chinese_handout_has_the_chinese_fonts(unit):
    write_handout(unit, after_the_text("> ± one\n"))
    assert found(unit, "characters") == [("WARN", [f"line 18: {no_font('±', FORMULA)}"])]
    write_handout(unit, "@lang zh\n" + after_the_text("> ± one\n"))
    assert found(unit, "characters") == [("PASS", [])]


def test_a_decomposed_accent_is_one_character(unit):
    write_handout(unit, after_the_text("> cafe\u0301 and o\u030b, x\u0332\n"))
    assert found(unit, "characters") == [("WARN", [f"line 18: {no_font(chr(0x332), SYSTEM)}"])]


def test_code_has_the_code_font_and_an_address_is_not_printed(unit):
    write_handout(unit, after_the_text("```python\nx = '± λ'\n```\n> [the ± page](https://example.org/λ)\n"))
    assert found(unit, "characters") == [("WARN", [f"line 19: {no_font('λ', FORMULA)}", f"line 21: {no_font('±', FORMULA)}"])]


def test_characters_of_the_map(unit):
    def change(m):
        m["nodes"][0]["label"] = "Rate λ, ставка"
        m["edges"][0]["verb"] = "≥ λ"

    edit_json(UnitPaths(unit).map, change)
    write_handout(unit, after_the_text("> а\n"))  # a Cyrillic letter that a label holds too
    assert found(unit, "characters") == [("WARN", [
        *(f"map.json: {no_font(c, FORMULA if c == 'λ' else SYSTEM)}" for c in "λствк"), "and 2 more"])]
    edit_json(UnitPaths(unit).map, lambda m: m["nodes"][0].update(label="复利"))
    edit_json(UnitPaths(unit).map, lambda m: m["edges"][0].update(verb="±"))
    write_handout(unit, CLEAN)
    assert found(unit, "characters") == [("PASS", [])]
    UnitPaths(unit).map.write_bytes(b"{")
    assert found(unit, "characters") == [("PASS", [])]


# ---- limits (M9) ------------------------------------------------------------------------


def one_page(lines):
    """A handout without a map whose one page, on line 2, holds a proof with ``lines`` from line 4 on."""
    return f"# T\n## P (slide 1)\n::: proof\n{lines}\n:::\n"


def limits(unit, text):
    UnitPaths(unit).map.unlink(missing_ok=True)
    write_handout(unit, text)
    assert validate(unit) == 0
    return found(unit, "limits")


def page_words(n, line=2, page=1):
    return [("WARN", [f"line {line}: page {page} has {n} words outside formulas; 190 is the limit"])]


PASS = [("PASS", [])]


@pytest.mark.parametrize("lines, expected", [
    ("word " * 190, PASS),
    ("word " * 191, page_words(191)),
    ("word " * 100 + "\n" + "word " * 91, page_words(191)),
    ("字" * 380, PASS),
    ("字" * 381, page_words(191)),
    ("word " * 190 + "$a b c$\n$$x y z$$\n```python\na b c\n```", PASS),
    ("word " * 187 + "(0:36-2:48)", page_words(191)),
    ("word " * 189 + "([2:36](https://v.example.org/?t=156))", page_words(191)),
    ("word " * 189 + "caf\u0065\u0301", PASS),
])
def test_limits_warn(unit, lines, expected, capsys):
    assert limits(unit, one_page(lines)) == expected


def test_words_of_every_item_count_and_those_of_titles_and_notes(unit, capsys):
    text = ("# T\n## Not counted here (slide 1)\n::: theorem Lemma 4 | Two words\n" + "word " * 180 + "\n:::\n"
            "> not counted\n| a | b |\n|--|--|\n| c | d |\n![one caption](f.svg)\n!! key One\n")
    (unit / "f.svg").write_text(SVG, encoding="utf-8", newline="\n")
    assert limits(unit, text) == page_words(4 + 180 + 4 + 2 + 1)


def test_the_words_of_a_side_note(unit, capsys):
    note = "::: proof\nText.\n:::\n> "
    assert limits(unit, "# T\n## P (slide 1)\n" + note + "word " * 34 + "\n") == PASS
    assert limits(unit, "# T\n## P (slide 1)\n" + note + "word " * 35 + "$x$\n") == [
        ("WARN", ["line 6: this side note has 35 words; 34 is the limit"])]


def test_highlights_of_a_page(unit, capsys):
    assert limits(unit, one_page("==a==")) == PASS
    assert limits(unit, one_page("==a==\n==b== and ==c==")) == [
        ("WARN", ["line 5: this page has 3 highlights; one is the limit"])]


def test_the_number_of_pages(unit, capsys):
    """The map page counts: with it the twelfth content page is the thirteenth."""
    pages = "".join(f"\n## Page {n} (slide 1)\n" for n in range(3, 13))
    write_handout(unit, CLEAN + pages)
    assert found(unit, "limits") == [("WARN", [f"line {25 + 20}: the handout has 13 pages; 12 is the limit"])]
    write_handout(unit, CLEAN + pages.replace("## Page 12 (slide 1)\n", ""))
    assert found(unit, "limits") == PASS
    write_handout(unit, replaced("Take the higher one.", "word " * 200))
    assert found(unit, "limits")[0][1][0].startswith("line 20: page 3 has ")
