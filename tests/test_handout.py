"""The handout: reading handout.md. ``test_handout_checks.py`` holds the checks."""
import json
import shutil
from pathlib import Path

import pytest

from conftest import fx
from tutor_any_lecture import handout, markup
from tutor_any_lecture.cli import main
from tutor_any_lecture.handout_checks import validate_unit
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
SLIDES = ("write slides before every range and slide before a single number: "
          "(slide 3, slides 22-26, slides 31-32, 49:07-54:58)")
OPEN = "the ::: block opened here is not closed"
RIGHT = "{right} works inside a block only"
LANG = "write @lang TAG, such as @lang en or @lang zh"
IDS = "write the ids as {#one #two}: letters, digits and underscores, separated by spaces"
DISPLAY = "a display formula is one line: $$...$$"
EARLY = "this line stands before the first page; start a page with ## TITLE (source)"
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
    ("# T\n## A page (slide 14-16)\n", f"line 2: {SLIDES}"),
    ("# T\n## A page (slides 22-26, 31-32, 49:07-54:58)\n", f"line 2: {SLIDES}"),
    ("# T\n## A page (Slides 4)\n", f"line 2: {SLIDES}"),
    ("# T\n## 一页（课件 3-9）\n", f"line 2: {SLIDES}"),
    ("# T\n## A page (slides 1-3) and (slide 5-6)\n", f"line 2: {SLIDES}"),
    ("# T\n## A page (slide 5-6) and (slides 1-3) here\n", f"line 2: {SOURCE}"),
    ("# T\n## The (slider crank)\n", f"line 2: {SOURCE}"),
    ("# T\n## The slide 14-16\n", f"line 2: {SOURCE}"),
    (HEAD + "| a | b |\n| 1 | 2 |\n",
     "line 4: a table needs a second line that sets each column: |:--|:-:|--:|"),
    (HEAD + "| a | b |\n|--|--|\n| 1 |\n", "line 6: this table row has 1 cells and the head has 2"),
    (HEAD + "| a | b |\n|--|\n| 1 | 2 |\n", "line 5: this table row has 1 cells and the head has 2"),
    (HEAD + "::: definition A\n![](a.svg) {right}\n![](b.svg) {right}\n:::\n",
     "line 4: a block takes one element at the right"),
    (HEAD + ":::\n", "line 4: this ::: closes no block"),
    (HEAD + "::: lemma A | B {#a}\n[x](#a)\n---\n1. One\n:::\n",
     "line 4: a block is one of: definition, question, theorem, example, algorithm, proof"),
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
    (HEAD + "::: question {#a}\nText.\n:::\n", "line 4: a question needs a title: ::: question TITLE"),
    (HEAD + "::: question A\n---\n:::\n", "line 5: --- opens the solution of an example, once"),
    (HEAD + "::: proof {#p}\nText.\n:::\n", "line 4: a proof takes no {#id}; put it on the theorem"),
    (HEAD + "::: definition A\n---\n:::\n", "line 5: --- opens the solution of an example, once"),
    (HEAD + "::: definition A\n$$x$$.\n:::\n", "line 5: a display formula is one line: $$...$$"),
])
def test_markup_problems(text, detail):
    assert problems(text) == [detail]


@pytest.mark.parametrize("line, title, ids", [
    ("definition A {#a}", "A", ["a"]),
    ("definition A {#a #b}", "A", ["a", "b"]),
    ("question Does it last? {#a}", "Does it last?", ["a"]),
    (r"definition A $\{#\}$ {#a}", r"A $\{#\}$", ["a"]),
])
def test_the_ids_of_a_block(line, title, ids):
    doc, found = read(HEAD + f"::: {line}\nText.\n:::\n")
    (block,) = doc.pages[0].items
    assert (found, block.title.raw, block.ids) == ([], title, ids)


@pytest.mark.parametrize("line, title, links", [
    ("definition A {#foo-bar}", "A", ["foo-bar"]),
    ("definition A {#a, #b}", "A", ["a", "b"]),
    ("definition A {#a} {#b}", "A", ["a", "b"]),
    ("definition A {#a", "A", ["a"]),
    ("definition A { #a }", "A", ["a"]),
    ("definition A {  #a #b}", "A", ["a", "b"]),
    ("theorem Lemma 4 {#a} | A", "A", ["a"]),
    ("theorem Lemma 4 {#a | A", "A", ["a"]),
])
def test_ids_that_are_not_written_as_ids(line, title, links):
    """One problem: the braces are not printed, and a link to the block is not reported as well."""
    text = HEAD + f"::: {line}\n" + " ".join(f"[x](#{name})" for name in links) + "\n:::\n"
    doc, found = read(text)
    assert [str(p) for p in found] == [f"line 4: {IDS}"]
    assert doc.pages[0].items[0].title.raw == title


def test_a_proof_takes_no_ids_however_they_are_written():
    assert problems(HEAD + "::: proof {#a, #b}\nText.\n:::\n") == [
        "line 4: a proof takes no {#id}; put it on the theorem"]


@pytest.mark.parametrize("lines", ["$$\nx\n$$", "$$\nx\n\n+y\n$$", "$$x\n+y\n+z$$", "$$\n$x\n+z$$"])
def test_a_display_formula_over_several_lines_is_said_once(lines):
    doc, found = read(HEAD + f"::: definition A\n{lines}\nText.\n$$y$$\n:::\n")
    assert [str(p) for p in found] == [f"line 5: {DISPLAY}"]
    assert [part.kind for part in doc.pages[0].items[0].parts] == ["paragraph", "display"]


@pytest.mark.parametrize("after, kinds", [
    ("\nText.\n$$y$$\n:::\n", ["paragraph", "display"]),
    ("```python\nx\n```\n:::\n", ["code"]),
    (":::\n", []),
    ("$$y$$\n\nText.\n:::\n", ["paragraph"]),
])
def test_a_display_formula_that_nothing_closes_is_said_once(after, kinds):
    """It ends at a blank line, a fence or a ``:::``; the ``$$`` of the next block does not close it."""
    doc, found = read(HEAD + "::: definition A\n$$\n$x\n" + after + "::: proof\n$$\nx\n$$\n:::\n")
    assert [p.text for p in found] == [DISPLAY, DISPLAY]
    first, second = doc.pages[0].items
    assert [part.kind for part in first.parts] == kinds
    assert [p.line for p in found] == [5, second.line + 1]


def test_a_display_formula_left_open_does_not_swallow_the_pages_after_it():
    doc, found = read(HEAD + "::: definition A\n$$\nx\n## B (slide 2)\n::: proof\nText.\n:::\n")
    assert [str(p) for p in found] == [f"line 4: {OPEN}", f"line 5: {DISPLAY}"]
    assert [[item.kind for item in page.items] for page in doc.pages] == [["definition"], ["proof"]]


def test_a_forgotten_first_page_after_the_map_is_said_once():
    blocks = "::: definition A {#a}\nText.\n\nMore.\n:::\n> A note.\n\n::: proof\na\n:::\n"
    doc, found = read("# T\n@map\na\n\n" + blocks + "## B (slide 2)\n")
    assert [str(p) for p in found] == [f"line 5: {EARLY}"]
    assert [row.line for row in doc.maps[0].grid] == [3]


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


@pytest.mark.parametrize("line, view, title", [
    ("@map", "", None),
    ("@map left", "left", None),
    ("@map left | How *mutants* arise", "left", "How *mutants* arise"),
    ("@map | The whole lecture", "", "The whole lecture"),
    ("@map left |", "left", None),
    ("@map |", "", None),
    ("@map left | Where $|x|$ | $y$ grows", "left", "Where $|x|$ | $y$ grows"),
    ("@map $|x|$ | One", "$|x|$", "One"),
])
def test_a_map_section_has_a_title(line, view, title):
    doc, found = read(f"# T\n{line}\na\n")
    (section,) = doc.maps
    assert (found, section.view, section.line) == ([], view, 2)
    assert (section.title and (section.title.line, section.title.raw)) == (title and (2, title))


@pytest.mark.parametrize("line, detail", [
    ("@map left | See [it](#no)", "no block is named #no"),
    ("@map left | A ==part", "a highlight ==...== is not closed"),
])
def test_the_title_of_a_map_section_is_read_as_text(line, detail):
    assert problems(f"# T\n{line}\na\n") == [f"line 2: {detail}"]


def test_two_sections_of_one_view_are_one_too_many():
    assert problems("# T\n@map v | One\na\n@map v | Two\na\n@map w | One\na\n") == [
        "line 4: @map v stands twice; keep one"]
    assert problems("# T\n@map | One\na\n@map\na\n") == ["line 4: @map stands twice; keep one"]


def test_the_title_of_a_map_section_is_checked(tmp_path):
    unit = tmp_path / "课程 资料"
    shutil.copytree(fx("units", "ok"), unit)
    text = ("# Sets (slides 1-3)\n@map | The rate λ “that no slide holds at all” (slide 9)\n"
            "simple compound frequency\n. quoted ear\n## A page (slides 1-3)\n"
            "::: definition All {#simple #compound #frequency #quoted #ear}\nText.\n:::\n")
    UnitPaths(unit).handout.write_text(text, encoding="utf-8", newline="\n")
    found = {(r.name, r.status): r.details for r in validate_unit(unit) if r.status != "PASS"}
    assert found["characters", "WARN"] == [
        "line 2: 'λ' (U+03BB) is in none of the handout's fonts; write it as a formula ($...$)"]
    assert found["citations", "FAIL"][0] == "line 2: slide 9 > 3"
    assert found["citations", "FAIL"][1].startswith("line 2: quote 'that no slide holds at all'")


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
TEX_FIX = r"\fix{wrong}{right} takes one word, number or symbol in each part, without spaces or braces inside"
WHY = r"\why{reason}{sign} is not closed"
STACKED = ("a reason above a relation sign cannot hold a stacked fraction; "
           "move it into the sentence before the formula")


@pytest.mark.parametrize("line, message", [
    ("a ==b", "a highlight ==...== is not closed"),
    ("a $b", "an inline formula $...$ is not closed"),
    ("costs $5 and earns $3 a year", markup.PRICE),
    ("a $100 deposit and a $50 one", markup.PRICE),
    ("5 $ and 3 $", markup.PRICE),
    ("pays $r=5%$ a year", markup.PERCENT),
    ("$$5% = x$$", markup.PERCENT),
    (r"so $a\why{add 5%}{=}b$", markup.PERCENT),
    ("a [[b]]", "[[...]] is the review sheet's answer mark; a handout has no blanks"),
    ("$a=[[b]]$", "[[...]] is the review sheet's answer mark; a handout has no blanks"),
    ("$$a=[[b]]$$", "[[...]] is the review sheet's answer mark; a handout has no blanks"),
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


def test_percent_signs_and_prices_that_are_written_as_they_should_be():
    line = r"It pays $5\%$ of 100% or \$5 and earns \$3: $x$, $y$ and $\$5$."
    assert problems(HEAD + f"::: definition A\n{line}\n$$5\\% = x$$\n:::\n") == []


@pytest.mark.parametrize("line, found", [
    (r"so $a\ $", []), ("公式 $x$①", []), ("$x$²", []),
    (r"so $a\  $", [markup.PRICE]), (r"so $a\\ $", [markup.PRICE]), ("so $x$5", [markup.PRICE]), ("so $x$٥", [markup.PRICE])])
def test_what_stands_at_the_end_of_a_formula(line, found):
    r"""The space of TeX's own ``\ `` is written on purpose; after ``\\`` it is one like any other."""
    assert problems(HEAD + f"::: definition A\n{line}\n:::\n") == [f"line 5: {text}" for text in found]


def test_inline_problems_of_a_side_note():
    assert problems(HEAD + "!! key Text.\n> " + r"$a\why{\frac12}{=}b$" + "\n") == [f"line 5: {STACKED}"]


def test_an_id_on_two_blocks():
    block = "::: definition A {#x}\nText.\n:::\n"
    assert problems(HEAD + block + block) == ["line 7: #x names two blocks; the first stands at line 4"]


# ---- the characters of a figure ----------------------------------------------------------


def test_characters_of_a_figure_are_checked(tmp_path, capsys):
    unit = tmp_path / "课程 资料"
    shutil.copytree(fx("units", "ok"), unit)
    (unit / "figures").mkdir(exist_ok=True)
    UnitPaths(unit).map.unlink()

    def characters(inside, more=""):
        """What ``handout validate`` prints for the check, with ``inside`` in the figure and ``more`` below it."""
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="9mm" height="9mm" viewBox="0 0 9 9">{inside}</svg>'
        (unit / "figures" / "x.svg").write_text(svg, encoding="utf-8", newline="\n")
        text = "# Sets (slides 1-3)\n## A page (slides 1-3)\n![](figures/x.svg)\n" + more
        UnitPaths(unit).handout.write_text(text, encoding="utf-8", newline="\n")
        assert main(["handout", "validate", "--unit", str(unit)]) == 0
        lines = capsys.readouterr().out.splitlines()
        start = next(i for i, line in enumerate(lines) if line.endswith(" characters"))
        end = next(i for i, line in enumerate(lines) if line.endswith(" limits"))
        return lines[start:end]

    def warns(char, hint):
        return ["WARN characters", f"  line 3: figure figures/x.svg: '{char}' (U+{ord(char):04X}) is in none of the "
                                   f"handout's fonts; {hint}"]

    letter, sign = (f'give it class="{name}", as a formula prints it' for name in ("fm", "fn"))
    assert characters("<text>x ≤ 5</text>") == warns("≤", sign)
    assert characters("<text>μ</text>") == warns("μ", letter)
    assert characters("<text>σ</text>") == warns("σ", letter)
    assert characters("<text>10²</text>") == warns("²", "a system font will print it")
    assert characters('<text>1 + <tspan class="fm">σ</tspan> é</text>') == ["PASS characters"]
    assert characters('<text class="fn">x ≤ 5</text>') == ["PASS characters"]
    assert characters('<text class="fm">x ≤ 5</text>') == warns("≤", sign)
    # The innermost class counts, and a class of another name is none.
    assert characters('<text class="big fn">≤ <tspan class="fm">σ</tspan> <tspan class="big">≥</tspan></text>') == [
        "PASS characters"]
    assert characters('<text class="fn">≤ <tspan class="fm">≥</tspan></text>') == warns("≥", sign)
    assert characters('<text class="big">σ</text>') == warns("σ", letter)
    # What stands after the marked part has the class of the element round it again.
    assert characters('<text>1 <tspan class="fn">≤</tspan> ≥</text>') == warns("≥", sign)
    # The style sheet sets the font of every <text> itself, so a class on a group round it does nothing.
    assert characters('<g class="fm"><text>σ</text></g>') == warns("σ", letter)
    assert characters("<title>x ≤ 5</title><text>x</text>") == ["PASS characters"]
    assert characters("<text>Erdős</text>") == ["PASS characters"]
    assert characters("<text>Erdo\u030bs</text>") == ["PASS characters"]
    assert characters("<text>x ≤ 5</text>", "::: definition Small\nHere x ≤ 5.\n:::\n") == [
        "WARN characters",
        "  line 5: '≤' (U+2264) is in none of the handout's fonts; write it as a formula ($...$)",
    ]


def test_the_document_names_the_classes_of_a_figure():
    path = Path(__file__).resolve().parent.parent / "skills" / "tutor-any-lecture" / "references" / "handout.md"
    text = path.read_text(encoding="utf-8")
    assert 'class="fm"' in text and 'class="fn"' in text
    assert len(text.splitlines()) <= 200


# ---- a lecture whose length nobody gave ---------------------------------------------------

SAVINGS = """@label Lecture 1
# Savings (slides 1-3, 0:00-2:58)

## Interest on interest (slide 1, 0:30-2:00)

::: definition Compound interest
Interest is paid on the balance.
:::
> “the interest you earned is added to the balance” (1:00)
"""


def test_times_without_a_known_length(tmp_path):
    unit = tmp_path / "ok"
    shutil.copytree(fx("units", "ok"), unit)
    paths = UnitPaths(unit)
    for path, key in ((paths.plan, "duration_s"), (paths.source, "duration")):
        data = {**json.loads(path.read_text(encoding="utf-8")), key: None}
        path.write_text(json.dumps(data), encoding="utf-8", newline="\n")

    def cited(text):
        paths.handout.write_text(text, encoding="utf-8", newline="\n")
        return [(r.status, r.details) for r in validate_unit(unit) if r.name == "citations"]

    assert cited(SAVINGS) == [("PASS", [])]
    assert cited(SAVINGS + "!! note Later (15:00)\n") == [("FAIL", ["line 10: 15:00 > duration 2:58"])]
