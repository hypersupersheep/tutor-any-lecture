"""The review sheet: ``review-sheet.md`` in light markup, checked.

A line's first characters say what it is (a heading, a formula, a correction, a box);
inside a line stand formulas, one highlight per section, answers and citations. The
markup is read once, by ``_read``, for the check and for the page alike.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from . import citations
from .checks import CheckResult
from .plan import read_text
from .unit import UnitPaths

SHEET = "review-sheet.md"

# ---- reading the markup -----------------------------------------------------------------

_LINE_END_RE = re.compile(r"\r\n|\r|\n")  # not splitlines(): N must be the line an editor shows
_BLOCKS = (  # (kind, the whole line, its text in group 1), tried in this order
    ("tag", re.compile(r"@tag(?:\s+(.*))?")),
    ("title", re.compile(r"#(?:\s+(.*))?")),
    ("h2", re.compile(r"##(?:\s+(.*))?")),
    ("pagebreak", re.compile(r"===()")),
    ("box", re.compile(r":::\s*(.*)")),
    ("empty", re.compile(r"()")),
    ("display", re.compile(r"(\$\$.*)")),
    ("pitfall", re.compile(r"!!\s+(.*)")),
    ("red", re.compile(r">>\s+(.*)")),
    ("pencil", re.compile(r">\s+(.*)")),
    ("li", re.compile(r"-\s+(.*)")),
    ("text", re.compile(r"(.*)")),
)
_DISPLAY_RE = re.compile(r"\$\$((?:\\.|(?!\$\$)[^\\])+)\$\$(?:\s*<<\s*(.*))?")  # applied with fullmatch
_FORMULA_RE = re.compile(r"\$((?:\\.|[^$\\])+)\$")
_LINK_RE = re.compile(r"\[([^\]\n]*)\]\(((?:[^()\s]|\([^()\s]*\))*)\)")
_PLUS_RE = re.compile(r"(?<![A-Za-z0-9+])\+\+(?=\S).*?(?<=\S)\+\+")  # not the two names in "C++ and g++"
_MASK = "\ue000"  # stands for each character of a formula or of \$ while a line is searched

_MARKUP = {  # in the order the details of one line are given
    "title": "the title (# ) may appear once; use ## for a section",
    "display": "a display formula is one line: $$...$$, optionally followed by << note",
    "formula": "an inline formula $...$ is not closed",
    "highlight": "a highlight ==...== is not closed",
    "plus": "++...++ is not markup; use one ==...== per section",
    "answer": "an answer [[...]] is empty, nested or not closed",
    "box": "the ::: box opened here is not closed",
}


@dataclass
class _Node:
    """One piece of a line. ``text`` holds the characters of a "text", the TeX of a "formula",
    the raw text of an "answer" and the address of an "a"; ``children`` what stands inside."""

    kind: str  # "text", "dollar", "formula", "answer", "hl", "em", "src" or "a"
    text: str = ""
    children: list[_Node] = field(default_factory=list)


@dataclass
class _Line:
    number: int
    kind: str  # a kind of _BLOCKS, or "endbox"
    star: bool
    text: str
    nodes: list[_Node]  # the text's pieces; of a display formula, the note's
    tex: list[_Node]    # a display formula's pieces
    problems: set[str]  # keys of _MARKUP


def _answer_at(s: str, i: int, in_tex: bool) -> tuple[str, int] | None:
    """The answer whose ``[[`` stands at ``i`` and the position after its ``]]``; None when it is
    empty, nested or not closed. ``[[E[X]]]`` holds ``E[X]``."""
    j = i + 2
    while j < len(s):
        if s.startswith("[[", j):
            return None
        if s.startswith("]]", j):
            run = len(s) - j - len(s[j:].lstrip("]"))
            inner = s[i + 2:j]
            j += min(run - 2, max(0, inner.count("[") - inner.count("]")))
            answer = s[i + 2:j].strip()
            return (answer, j + 2) if answer else None
        formula = None if in_tex else _FORMULA_RE.match(s, j)
        j = formula.end() if formula else j + 1
    return None


def _tex(tex: str, problems: set[str]) -> list[_Node]:
    """A formula's pieces: its TeX and the answers in it."""
    nodes, start, i = [], 0, 0
    while (i := tex.find("[[", i)) >= 0:
        found = _answer_at(tex, i, in_tex=True)
        if found is None:
            problems.add("answer")
            i += 2
            continue
        nodes += [_Node("text", tex[start:i]), _Node("answer", found[0])]
        start = i = found[1]
    return [*nodes, _Node("text", tex[start:])]


def _citation(group: str) -> _Node:
    children, start = [], 0
    for link in _LINK_RE.finditer(group):
        children += [_Node("text", group[start:link.start()]), _Node("a", link[2], [_Node("text", link[1])])]
        start = link.end()
    return _Node("src", children=[*children, _Node("text", group[start:])])


def _atom(s: str, i: int, problems: set[str]) -> tuple[list[_Node], int] | None:
    """What starts at ``i`` and is never cut by ``==`` or ``**``, with the position after it."""
    if s.startswith("\\$", i):
        return [_Node("dollar")], i + 2
    if s[i] == "$" and (m := _FORMULA_RE.match(s, i)):
        return [_Node("formula", m[1], _tex(m[1], problems))], m.end()
    if s.startswith("[[", i):
        found = _answer_at(s, i, in_tex=False)
        return ([_Node("answer", found[0], _inline(found[0], problems))], found[1]) if found else None
    if s[i] == "[" and (m := _LINK_RE.match(s, i)):
        return _inline(m[1], problems), m.end()  # on paper a link is its text
    if s[i] in "(（" and (m := citations.GROUP_RE.match(s, i)) and citations.parse(m[0]):
        return [_citation(m[0])], m.end()
    return None


def _find(s: str, mark: str, i: int) -> int:
    """The position of the first ``mark`` from ``i`` on that is not inside an atom, or -1."""
    while i < len(s):
        if s.startswith(mark, i):
            return i
        atom = _atom(s, i, set())
        i = atom[1] if atom else i + 1
    return -1


def _inline(s: str, problems: set[str]) -> list[_Node]:
    """The pieces of a line's text; ``problems`` gains "highlight" and "answer" where they apply."""
    nodes: list[_Node] = []

    def literal(text: str) -> None:
        if nodes and nodes[-1].kind == "text":
            nodes[-1].text += text
        else:
            nodes.append(_Node("text", text))

    i = 0
    while i < len(s):
        atom = _atom(s, i, problems)
        if atom:
            nodes += atom[0]
            i = atom[1]
            continue
        two = s[i:i + 2]
        if two in ("==", "**"):
            end = _find(s, two, i + 2)
            if end > i + 2:
                nodes.append(_Node("hl" if two == "==" else "em", children=_inline(s[i + 2:end], problems)))
                i = end + 2
                continue
        problem = {"==": "highlight", "[[": "answer"}.get(two)
        if problem:
            problems.add(problem)
            literal(two)
            i += 2
        else:
            literal(s[i])
            i += 1
    return nodes


def _text_problems(s: str) -> set[str]:
    """"formula" and "plus": what is left in a line's text once the inline formulas are taken out."""
    masked = _FORMULA_RE.sub(lambda m: _MASK * len(m[0]), s.replace("\\$", _MASK * 2))
    return {name for name, found in (("formula", "$" in masked), ("plus", _PLUS_RE.search(masked))) if found}


def _read(text: str) -> list[_Line]:
    """Every line of the sheet, with the problems of its markup."""
    lines: list[_Line] = []
    box: _Line | None = None  # the one that is open
    titled = False
    for number, raw in enumerate(_LINE_END_RE.split(text), 1):
        s = raw.strip()
        star = s.startswith("★")
        if star:
            s = s[1:].lstrip()
        kind, body = next((kind, m[1] or "") for kind, block in _BLOCKS if (m := block.fullmatch(s)))
        line = _Line(number, kind, star, body, [], [], set())
        lines.append(line)
        if kind == "box" and box is not None:
            line.kind, line.text, box = "endbox", "", None
            continue
        if kind == "box":
            box = line
        elif kind == "title":
            if titled:
                line.problems.add("title")
            titled = True
        elif kind == "display":
            m = _DISPLAY_RE.fullmatch(s)
            if m is None or not m[1].strip():
                line.problems.add("display")
                line.nodes = [_Node("text", s)]
                continue
            line.tex = _tex(m[1].strip(), line.problems)
            line.text = m[2] or ""
        line.nodes = _inline(line.text, line.problems)
        line.problems |= _text_problems(line.text)
    if box is not None:
        box.problems.add("box")
    return lines


# ---- the check --------------------------------------------------------------------------


def _count(nodes: list[_Node], kind: str) -> int:
    return sum((node.kind == kind) + _count(node.children, kind) for node in nodes)


def _highlight_details(lines: list[_Line]) -> list[str]:
    details = []
    where, seen = "before the first ## heading", 0
    for line in lines:
        if line.kind == "h2":
            where, seen = f"in section '{line.text}'", 0
        for _ in range(_count(line.nodes, "hl")):
            seen += 1
            if seen > 1:
                details.append(f"line {line.number}: a second highlight {where}; keep one per section")
    return details


def validate_sheet(text: str) -> list[CheckResult]:
    """The checks ``markup`` and ``highlights``, each PASS or FAIL, with their details in line order."""
    lines = _read(text)
    markup = [f"line {line.number}: {message}" for line in lines
              for problem, message in _MARKUP.items() if problem in line.problems]
    if not text.strip():
        markup = ["the file is empty"]
    return [CheckResult(name, "FAIL" if details else "PASS", details)
            for name, details in (("markup", markup), ("highlights", _highlight_details(lines)))]


def _read_sheet(unit: Path) -> str:
    path = UnitPaths(unit).review_sheet
    if not path.exists():
        raise FileNotFoundError(f"{SHEET}: not found in {unit}")
    return read_text(path, SHEET)


def validate_unit(unit: Path) -> list[CheckResult]:
    """Validate the unit's review-sheet.md; a missing file raises FileNotFoundError."""
    return validate_sheet(_read_sheet(unit))
