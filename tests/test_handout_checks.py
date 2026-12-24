"""The checks of handout validate. No test here starts a browser."""
import json
import shutil
from importlib import resources

import pytest

from conftest import fx
from tutor_any_lecture import handout_checks, markup
from tutor_any_lecture.citations import NO_SLIDES
from tutor_any_lecture.cli import main
from tutor_any_lecture.handout_checks import validate_unit
from tutor_any_lecture.unit import UnitPaths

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
    return [(r.status, r.details) for r in validate_unit(unit) if r.name == name]


def validate(unit):
    return main(["handout", "validate", "--unit", str(unit)])


def test_a_clean_handout_passes(unit, capsys):
    words = "words outside formulas: page 2 17, page 3 12"  # page 1 is the map
    assert [(r.name, r.status, r.details) for r in validate_unit(unit)] == [
        *((name, "PASS", []) for name in NAMES[:-1]), ("limits", "PASS", [words])]
    before = UnitPaths(unit).map.read_bytes()
    assert validate(unit) == 0
    assert capsys.readouterr().out.splitlines() == [*(f"PASS {name}" for name in NAMES), f"  {words}"]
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
    results = validate_unit(unit)
    assert [(r.name, r.status, r.details) for r in results if r.details] == [("markup", "FAIL", ["the file is empty"])]
    assert [r.name for r in results] == NAMES


def add_edge(a, b, verb="is"):
    return lambda m: m["edges"].append({"from": a, "to": b, "verb": verb})


def two_views(m):
    """Views left and right that share simple and compound, and with them an edge from a node to itself."""
    add_edge("simple", "simple")(m)
    m["views"] = [{"id": "left", "nodes": ["simple", "compound", "frequency"]},
                  {"id": "right", "nodes": ["simple", "compound", "frequency", "ear", "quoted"]}]


def main_line_of_four(m):
    """The last node, ``quoted``, stands beside the main line."""
    del m["nodes"][-1]["order"]


START = "start from this one, a row to a line, and move the nodes: simple  compound  frequency / .  .  ear / quoted"
TURNED = START.replace(".  .  ear / quoted", ".  quoted  ear")  # with all five nodes on the main line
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
    (GRID, "", main_line_of_four, [f"line 4: no grid for @map; {START}"]),
    ("@map\n" + GRID + "compound: interest on *interest*\n", "", main_line_of_four,
     [f"line 1: no grid for @map; {START}"]),
    (GRID, "", None, [f"line 4: no grid for @map; {TURNED}"]),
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


def test_the_grid_to_start_from_turns_at_the_end_of_a_row():
    """Each node of the main line stands beside the one before it; the others follow from the left."""
    main, rest = [{"id": f"m{n}", "order": n} for n in range(8, 0, -1)], [{"id": f"r{n}"} for n in range(1, 5)]
    assert handout_checks._starter_grid([*rest, *main]) == (
        "m1  m2  m3 / m6  m5  m4 / m7  m8 / r1  r2  r3 / r4")
    assert handout_checks._starter_grid(main[-5:]) == "m1  m2  m3 / .  m5  m4"
    assert handout_checks._starter_grid(rest) == "r1  r2  r3 / r4"


def test_two_sections_place_a_node_without_a_block(unit):
    """The node is named once, at the first section that places it."""
    edit_json(UnitPaths(unit).map, lambda m: (two_views(m), m["edges"].pop()))
    text = replaced("@map\n" + GRID, "@map left\nsimple  compound  frequency\n@map right\n" + GRID)
    write_handout(unit, replaced("#frequency ", "", replaced(" #ear", "", text)))
    assert found(unit, "map") == [("FAIL", [
        "line 4: node frequency has no block in the handout; add {#frequency} to the block that explains it",
        f"line 6: node ear {NO_BLOCK}"])]


def test_a_block_with_malformed_ids_is_not_said_to_have_none(unit):
    write_handout(unit, replaced("{#compound}", "{#compound, #x}"))
    assert found(unit, "map") == [("PASS", [])]
    assert found(unit, "markup") == [("FAIL", [
        "line 15: write the ids as {#one #two}: letters, digits and underscores, separated by spaces"])]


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
    (GRID, lambda m: m["edges"].pop(1), "main line: no edge joins compound (2) and frequency (3); "
     "leave it so when the lecture does not join them"),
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


# ---- what a block of a page lacks ---------------------------------------------------------

NO_PROOF = "has no proof below it; add ::: proof, or what supports it as ::: proof Evidence"
NO_SOLUTION = "this example has no solution; write --- and the answer below the question"
NO_RED_NOTE = "this page corrects a slip and no red note (>>) says where the slip stands"


@pytest.mark.parametrize("node_type, block", [("question", "question"), ("question", "definition"), ("definition", "question")])
def test_a_question_and_its_block_need_not_agree(unit, node_type, block):
    edit_json(UnitPaths(unit).map, lambda m: next(n for n in m["nodes"] if n["id"] == "simple").update(type=node_type))
    write_handout(unit, replaced("::: definition Simple", f"::: {block} Simple"))
    assert [(entry.name, entry.status, entry.details) for entry in validate_unit(unit)][:5] == [
        (name, "PASS", []) for name in NAMES[:5]]


def marked_up(unit, blocks):
    """The entries of the check ``markup`` for a page whose blocks stand from line 3 on."""
    UnitPaths(unit).map.unlink(missing_ok=True)
    write_handout(unit, f"# T\n## P (slide 1)\n{blocks}")
    return found(unit, "markup")


def claim(n):
    return f"::: theorem Claim {n} | It grows\nText.\n:::\n"


EVIDENCE = "::: proof Evidence\nText.\n:::\n"


def test_a_claim_without_support_is_a_warning(unit, capsys):
    assert marked_up(unit, claim(1) + "> a note\n!! key One.\n" + EVIDENCE) == [("PASS", [])]
    assert marked_up(unit, claim(1) + EVIDENCE + claim(2) + claim(3) + EVIDENCE) == [
        ("WARN", [f"line 9: Claim 2 {NO_PROOF}"])]
    assert marked_up(unit, EVIDENCE + claim(1) + "## Q (slide 2)\n" + EVIDENCE) == [
        ("WARN", [f"line 6: Claim 1 {NO_PROOF}"])]
    assert validate(unit) == 0
    capsys.readouterr()


def test_an_example_without_an_answer_is_a_warning(unit):
    example = "::: example Claim 1 | Ten years\nHow much?\n"
    assert marked_up(unit, example + "---\n$$x$$\n:::\n") == [("PASS", [])]
    assert marked_up(unit, "!! key One.\n" + example + ":::\n") == [("WARN", [f"line 4: {NO_SOLUTION}"])]
    assert marked_up(unit, example + "---\n:::\n") == [("WARN", [f"line 3: {NO_SOLUTION}"])]
    # An element at the right stands beside the column: with nothing else the word Solution has nothing after it.
    for element in ("| a |\n|:--|\n| b |\n{right}\n", "```python {right}\nx = 1\n```\n"):
        assert marked_up(unit, example + f"---\n{element}:::\n") == [("WARN", [f"line 3: {NO_SOLUTION}"])]
        for solution in ("It doubles.\n" + element, element + "It doubles.\n", element + "$$x$$\n"):
            assert marked_up(unit, example + f"---\n{solution}:::\n") == [("PASS", [])]


@pytest.mark.parametrize("line", [
    "so ~~3~~{{4}}", r"so $x=\fix{3}{4}$", r"$$x=\fix{3}{4}$$", r"$$a\why{by $\fix{3}{4}$}{=}b$$", "**so ~~3~~{{4}}**"])
def test_a_correction_without_a_red_note_is_a_warning(unit, line):
    block = f"::: definition A\nText.\n{line}\n{line}\n:::\n> plain\n"
    assert marked_up(unit, block) == [("WARN", [f"line 5: {NO_RED_NOTE}"])]
    assert marked_up(unit, block + ">> 8:12 a slip\n") == [("PASS", [])]
    assert marked_up(unit, block + "## Q (slide 2)\n!! key One.\n>> 8:12 a slip\n") == [
        ("WARN", [f"line 5: {NO_RED_NOTE}"])]


def test_what_only_looks_like_a_correction_needs_no_red_note(unit):
    block = "::: definition A\n" + r"$\fixed$ and $\\fix$" + "\n```\n~~3~~{{4}}\n```\n:::\n"
    assert marked_up(unit, block) == [("PASS", [])]


NO_MARK, TEX = "a handout has no such mark", "a formula stands in $...$"


@pytest.mark.parametrize("line, mark, instead", [
    ("the method `append`", "`", NO_MARK), ("- first item", "-", NO_MARK), ("* first item", "*", NO_MARK),
    ("### a heading", "###", NO_MARK), ("a<br>b", "<br>", NO_MARK), (r"so \(a+b\)", r"\(", TEX),
    (r"then \frac{a}{b} and \sigma", r"\frac", TEX), (r"$x$ is 2\sigma", r"\sigma", TEX),
    (r"C:\Users\me and \alpha here", r"\alpha", TEX), (r"see C:\a\b, then \beta", r"\beta", TEX),
    (r"公式\alpha 是", r"\alpha", TEX),
    (r"C:\Users\me and `code`", "`", NO_MARK),
    (r"5\% off", r"\%", "outside a formula a % needs no backslash"),
    # A colon before a formula makes no drive of the letter in front of it.
    (r"Model:\(a+b\) holds", r"\(", TEX), (r"Model:\[a+b\]", r"\[", TEX), (r"mean:\(x\)", r"\(", TEX),
    (r"a:\(x\)", r"\(", TEX), (r"a:\alpha and 2\sigma", r"\sigma", TEX), (r"a:\alpha is 2\frac{1}{3}", r"\frac", TEX),
    (r"C:\Users\bob and 2\sigma", r"\sigma", TEX),
])
def test_a_mark_that_is_printed_as_typed_is_a_warning(unit, line, mark, instead):
    warned = f"'{mark}' is printed as typed; {instead}"
    assert marked_up(unit, f"::: definition A\n{line}\n:::\n") == [("WARN", [f"line 4: {warned}"])]
    assert marked_up(unit, f"!! key One.\n> {line}\n") == [("WARN", [f"line 4: {warned}"])]


@pytest.mark.parametrize("line", [
    "*term* first", "-5 and 3 - 2", r"C:\Users\bob and \n", r"D:\课程\week", r"D:\1\data",
    r"C:\Program Files (x86)\Common Files", r"in D:\课程\第1周\讲义", r"C:\\Users\\bob", r"$5\%$ and 5%",
    r"(D:\notes\new)", r'"C:\n"', r"C:\Users\bob", r"D:\Lecture 3\notes", r"C:\v2\beta", "在D:\\课程\\第1周",
    r"$\sigma$ and \$5", "3 * 4 < 13", "```\n- `x` \\frac\n```"])
def test_what_is_no_mark_is_not_warned_of(unit, line):
    assert marked_up(unit, f"::: definition A\n{line}\n:::\n") == [("PASS", [])]


def test_problems_and_warnings_of_the_markup_stand_apart(unit):
    assert marked_up(unit, claim(1) + "## Q (slide 2)\nstray\n") == [
        ("FAIL", ["line 7: text stands in a block (::: ... :::), in a !! line or in a side note (> )"]),
        ("WARN", [f"line 3: Claim 1 {NO_PROOF}"])]


def test_a_page_with_a_markup_fault_gets_no_advice(unit):
    misspelt = EVIDENCE.replace("proof", "prof")
    assert marked_up(unit, claim(1) + misspelt + "## Q (slide 2)\n" + claim(2)) == [
        ("FAIL", ["line 6: a block is one of: definition, question, theorem, example, algorithm, proof"]),
        ("WARN", [f"line 10: Claim 2 {NO_PROOF}"])]
    # None of the three warnings stands on such a page, and all of them stand on a page after it.
    lacking = claim(1) + "::: example Claim 1 | Ten years\nHow ~~3~~{{4}}?\n:::\n"
    warned = [f"Claim 1 {NO_PROOF}", NO_SOLUTION, NO_RED_NOTE]
    assert marked_up(unit, lacking) == [
        ("WARN", [f"line {line}: {text}" for line, text in zip((3, 6, 7), warned)])]
    assert marked_up(unit, "stray\n" + lacking) == [
        ("FAIL", ["line 3: text stands in a block (::: ... :::), in a !! line or in a side note (> )"])]
    [(failed, _), (status, details)] = marked_up(unit, "stray\n## Q (slide 2)\n" + lacking)
    assert (failed, status) == ("FAIL", "WARN")
    assert details == [f"line {line}: {text}" for line, text in zip((5, 8, 9), warned)]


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


def test_a_slide_cited_in_a_unit_without_slides(unit):
    UnitPaths(unit).pages.unlink()
    assert found(unit, "citations") == [("FAIL", [f"line 2: slide 1: {NO_SLIDES}"])]  # once for all of them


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
        ("image-set(...)", svg("""<g style="mask: image-set('https://example.org/a.png' 1x)"/>""")),
        ("image-set(...)", svg('<g mask="-webkit-IMAGE-SET(&quot;a.png&quot; 1x)"/>')),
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
LETTER, SIGN = (f'give it class="{name}", as a formula prints it' for name in ("fm", "fn"))  # in a figure


def no_font(char, hint):
    return f"'{char}' (U+{ord(char):04X}) is in none of the handout's fonts; {hint}"


def test_characters_table():
    sets = json.loads((resources.files("tutor_any_lecture") / "data" / "handout" / "characters.json")
                      .read_text(encoding="utf-8"))
    latin, mono, zh, letters, signs = (markup.code_points(ranges) for ranges in sets.values())
    assert list(sets) == ["latin", "mono", "zh", "fm", "fn"]
    assert (len(latin), len(zh), len(letters), len(signs)) == (321, 7946, 107, 283)
    assert {ord(c) for c in "σβμx"} <= letters and not {ord(c) for c in "≤²"} & letters
    assert {ord(c) for c in "≤±∞5"} <= signs and not {ord(c) for c in "σ²"} & signs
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


def figure_with(inside):
    return SVG.replace("/>", f">{inside}</svg>")


def test_a_refused_figure_is_not_read_for_its_characters(unit):
    (unit / "a.svg").write_text(figure_with("<text>≤</text><script/>"), encoding="utf-8", newline="\n")
    write_handout(unit, after_the_text("![](a.svg)\n"))
    assert [status for status, _ in found(unit, "figures")] == ["FAIL"]
    assert found(unit, "characters") == [("PASS", [])]


def test_characters_of_figures_are_said_once_at_the_first_line(unit):
    (unit / "a.svg").write_text(figure_with("<text>1 ≤ <tspan>σ</tspan></text>"), encoding="utf-8", newline="\n")
    (unit / "b.svg").write_text(figure_with("<text>σ ≥ 2</text>"), encoding="utf-8", newline="\n")
    write_handout(unit, replaced("*interest*\n", "*interest*\near: ![](a.svg)\n",
                                 after_the_text("![](b.svg)\n![](a.svg)\n> ± λ ∞\n")))
    warned = [f"line 8: figure a.svg: {no_font(c, hint)}" for c, hint in (("≤", SIGN), ("σ", LETTER))]
    warned += [f"line 19: figure b.svg: {no_font('≥', SIGN)}"]
    warned += [f"line 21: {no_font(c, FORMULA)}" for c in "±λ"]
    assert found(unit, "characters") == [("WARN", [*warned, "and 1 more"])]


def test_chinese_in_a_figure_loads_the_chinese_fonts(unit):
    (unit / "a.svg").write_text(figure_with("<text>复利 ±</text>"), encoding="utf-8", newline="\n")
    write_handout(unit, after_the_text("![](a.svg)\n> ± one\n"))
    assert found(unit, "characters") == [("PASS", [])]


def test_only_the_words_of_a_figure_are_printed(unit):
    inside = ("<g>≤<rect/>≥</g><desc>σ<text>σ</text></desc><text>x<title>λ</title><tspan>y<desc>λ</desc></tspan></text>"
              "<g><a><text>1<title>x</title> ± <a>2 <tspan>∞</tspan></a></text></a></g>")
    (unit / "a.svg").write_text(figure_with(inside), encoding="utf-8", newline="\n")
    write_handout(unit, after_the_text("![](a.svg)\n"))
    expected = [f"line 18: figure a.svg: {no_font(c, SIGN)}" for c in "±∞"]
    assert found(unit, "characters") == [("WARN", expected)]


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
    return [("WARN", [f"line {line}: page {page} has {n} words outside formulas; write about 190, 200 at most"])]


def within(*words):
    """The entry of a handout whose pages, from page 1 on, hold these numbers of words."""
    shown = ", ".join(f"page {number} {n}" for number, n in enumerate(words, 1))
    return [("PASS", [f"words outside formulas: {shown}"])]


@pytest.mark.parametrize("lines, expected", [
    ("word " * 200, within(200)),
    ("word " * 201, page_words(201)),
    ("word " * 100 + "\n" + "word " * 101, page_words(201)),
    ("字" * 400, within(200)),
    ("字" * 401, page_words(201)),
    ("word " * 200 + "$a b c$\n$$x y z$$\n```python\na b c\n```", within(200)),
    ("word " * 197 + "(0:36-2:48)", page_words(201)),
    ("word " * 199 + "([2:36](https://v.example.org/?t=156))", page_words(201)),
    ("word " * 199 + "caf\u0065\u0301", within(200)),
])
def test_limits_warn(unit, lines, expected, capsys):
    assert limits(unit, one_page(lines)) == expected


def test_the_words_of_every_page_are_shown(unit, capsys):
    """The pages as they are printed; the map page has none."""
    text = replaced("Interest is paid on the deposit only.", "word " * 190, replaced(
        "1. Take the higher one.\n", "$x$ (1:00)\n"))
    write_handout(unit, text)
    assert validate(unit) == 0
    assert capsys.readouterr().out.splitlines()[-2:] == [
        "PASS limits", "  words outside formulas: page 2 200, page 3 10"]
    UnitPaths(unit).map.unlink()
    assert limits(unit, "# T\n") == [("PASS", [])]


def test_words_of_every_item_count_and_those_of_titles_and_notes(unit, capsys):
    text = ("# T\n## Not counted here (slide 1)\n::: theorem Lemma 4 | Two words\n" + "word " * 190 + "\n:::\n"
            "> not counted\n| a | b |\n|--|--|\n| c | d |\n![one caption](f.svg)\n!! key One\n")
    (unit / "f.svg").write_text(SVG, encoding="utf-8", newline="\n")
    assert limits(unit, text) == page_words(4 + 190 + 4 + 2 + 1)


def test_the_words_of_a_side_note(unit, capsys):
    note = "::: proof\nText.\n:::\n> "
    assert limits(unit, "# T\n## P (slide 1)\n" + note + "word " * 34 + "\n") == within(1)
    assert limits(unit, "# T\n## P (slide 1)\n" + note + "word " * 35 + "$x$\n") == [
        ("WARN", ["line 6: this side note has 35 words; 34 is the limit"])]


def test_highlights_of_a_page(unit, capsys):
    assert limits(unit, one_page("==a==")) == within(1)
    assert limits(unit, one_page("==a==\n==b== and ==c==")) == [
        ("WARN", ["line 5: this page has 3 highlights; one is the limit"])]


def test_the_number_of_pages(unit, capsys):
    """The map page counts: with it the twelfth content page is the thirteenth."""
    pages = "".join(f"\n## Page {n} (slide 1)\n" for n in range(3, 13))
    write_handout(unit, CLEAN + pages)
    assert found(unit, "limits") == [("WARN", [f"line {25 + 20}: the handout has 13 pages; 12 is the limit"])]
    write_handout(unit, CLEAN + pages.replace("## Page 12 (slide 1)\n", ""))
    ((status, (shown,)),) = found(unit, "limits")
    assert status == "PASS" and shown.endswith(", page 11 0, page 12 0")
    write_handout(unit, replaced("Take the higher one.", "word " * 200))
    assert found(unit, "limits")[0][1][0].startswith("line 20: page 3 has ")


# ---- Task 20n: a title that takes two lines is said before any browser starts ----

def title_warnings(unit, title, old="## "):
    """What ``limits`` says of titles when the first page's, or the handout's, is ``title``."""
    lines = CLEAN.split("\n")
    at = next(n for n, line in enumerate(lines) if line.startswith(old))
    source = lines[at][lines[at].rindex(" ("):]
    lines[at] = f"{old}{title}{source}"
    write_handout(unit, "\n".join(lines))
    return at + 1, [d for _, details in found(unit, "limits") for d in details if "the page title" in d]


@pytest.mark.parametrize("title, size", [
    ("a" * 62, None), ("a" * 63, 63), ("ab " * 24 + "ab", 74),
    ("复" * 31, None),
    ("*" + "a" * 62 + "*", None), ("==" + "a" * 63 + "==", 63),
    ("a" * 50 + r" $\frac{\alpha}{\beta}+\log x$", None),  # 51 and 7: a formula counts by what it prints
    ("a" * 60 + r" $\alpha\beta$", 63), ("a" * 60 + " \\$5", 63), ("e\u0301" * 40, None),
])
def test_a_long_page_title(unit, title, size):
    line, said = title_warnings(unit, title)
    assert said == ([f'line {line}: the page title "{title}" has {size} characters; about 60 fit on one line']
                    if size else [])


def test_a_long_chinese_title_says_how_it_is_counted(unit):
    line, said = title_warnings(unit, "复" * 32)
    assert said == [f'line {line}: the page title "{"复" * 32}" has 64 characters; about 60 fit on one line; '
                    "a Chinese, Japanese or Korean character counts as two"]


def test_the_title_of_a_map_page_has_more_room(unit):
    assert title_warnings(unit, "a" * 94, "# ")[1] == []
    line, said = title_warnings(unit, "a" * 95, "# ")
    assert said == [f'line {line}: the page title "{"a" * 95}" has 95 characters; about 90 fit on one line']
