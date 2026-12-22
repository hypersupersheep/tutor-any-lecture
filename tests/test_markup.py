"""The markup that the review sheet and the handout share."""
from tutor_any_lecture import markup
from tutor_any_lecture.markup import Mark, Node


def no_atom(s, i, problems):
    return None


def formula_atom(s, i, problems):
    m = markup.FORMULA_RE.match(s, i)
    return ([Node("formula", m[1])], m.end()) if m else None


def test_lines_are_numbered_as_an_editor_shows_them():
    assert markup.numbered_lines("a\r\nb\rc\nd\u2028e") == [(1, "a"), (2, "b"), (3, "c"), (4, "d\u2028e")]


def test_a_citation_keeps_its_link():
    nodes, end = markup.atom("([6:12](https://v.example.org/?t=372), slide 3)", 0)
    assert end == len("([6:12](https://v.example.org/?t=372), slide 3)")
    # Each part of the group is a "src" of its own, so that the page can keep it on one line.
    linked, plain = [node for node in nodes if node.kind == "src"]
    (link,) = [child for child in linked.children if child.kind == "a"]
    assert link.text == "https://v.example.org/?t=372"
    assert link.children == [Node("text", "6:12")]
    assert plain.children == [Node("text", "slide 3)")]


def test_a_mark_is_not_closed_inside_a_formula():
    problems = set()
    nodes = markup.inline("==a $x==y$ b==", {"==": Mark("hl", "highlight")}, formula_atom, problems)
    assert nodes == [Node("hl", children=[Node("text", "a "), Node("formula", "x==y"), Node("text", " b")])]
    assert (markup.count(nodes, "hl"), markup.count(nodes, "formula"), problems) == (1, 1, set())


def test_a_mark_that_is_not_closed_stays_as_text_and_is_reported():
    problems = set()
    marks = {"==": Mark("hl", "highlight"), "**": Mark("em")}
    assert markup.inline("a == **b", marks, no_atom, problems) == [Node("text", "a == **b")]
    assert problems == {"highlight"}


def test_only_a_citation_and_an_escaped_dollar_are_atoms_of_every_file():
    assert markup.atom(r"\$5", 0) == ([Node("dollar")], 2)
    assert markup.atom("(slide 14-16)", 0) is None
    assert markup.atom("(a remark)", 0) is None


def test_formulas_are_masked_in_place():
    masked = markup.mask_formulas(r"a $x$ \$5 $y")
    assert masked == "a " + markup.MASK * 3 + " " + markup.MASK * 2 + "5 $y"


def test_code_points_of_a_string_of_ranges():
    assert markup.code_points("0041-0043 0131") == {0x41, 0x42, 0x43, 0x131}
    assert markup.code_points("") == set()
