"""The light markup that ``review-sheet.md`` and ``handout.md`` share.

A file is split into the lines an editor shows, and the text of a line is read into
``Node`` pieces. What both files write alike is here: formulas, links, citations and the loop
that finds the marks around a piece of text. Each file format brings its own marks and its own
function for the pieces that no mark can cut (its atoms).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

from . import citations

_LINE_END_RE = re.compile(r"\r\n|\r|\n")  # not splitlines(): N must be the line an editor shows
FORMULA_RE = re.compile(r"\$((?:\\.|[^$\\])+)\$")
DISPLAY_RE = re.compile(r"\$\$((?:\\.|(?!\$\$)[^\\])+)\$\$")  # applied with fullmatch
LINK_RE = re.compile(r"\[([^\]\n]*)\]\(((?:[^()\s]|\([^()\s]*\))*)\)")
# From the start of a formula to its first % without a backslash.
BARE_PERCENT_RE = re.compile(r"(?:\\.|[^\\%])*%", re.DOTALL)
_ESCAPED_RE = re.compile(r"\\.", re.DOTALL)  # a backslash and the character that belongs to it
MASK = "\ue000"  # stands for each character of a formula or of \$ while a line is searched

# The details that both checks give for a mark that is not closed.
FORMULA_OPEN = "an inline formula $...$ is not closed"
HIGHLIGHT_OPEN = "a highlight ==...== is not closed"
# The details that both give for a formula that would print something else than what is written.
PRICE = r"write \$ for a dollar sign; a formula has no space inside its two $ signs and no digit after them"
PERCENT = r"write \% for a percent sign in a formula"


@dataclass
class Node:
    """One piece of a line. ``text`` holds the characters of a "text", the TeX of a "formula" and
    the address of an "a"; ``children`` what stands inside. A file format adds kinds of its own."""

    kind: str
    text: str = ""
    children: list[Node] = field(default_factory=list)


def numbered_lines(text: str) -> list[tuple[int, str]]:
    """The lines of ``text``, each with its number from 1. LF, CRLF and CR end a line, nothing else."""
    return list(enumerate(_LINE_END_RE.split(text), 1))


def count(nodes: list[Node], kind: str) -> int:
    """How many nodes of ``kind`` there are, at any depth."""
    return sum((node.kind == kind) + count(node.children, kind) for node in nodes)


def mask_formulas(s: str) -> str:
    """``s`` with each inline formula and each ``\\$`` masked, every position kept.

    A ``$`` that is left opens nothing."""
    return FORMULA_RE.sub(lambda m: MASK * len(m[0]), s.replace("\\$", MASK * 2))


def formula_problems(m: re.Match) -> set[str]:
    """What makes ``m``, a match of ``FORMULA_RE``, print something else than what is written: "price" when its
    signs are those of two amounts, as in "$5 and $3" (the rule by which Pandoc reads them), or "percent".
    The space of TeX's own ``\\ `` is no space at the end, and ① is no digit."""
    ends_in_space = _ESCAPED_RE.sub("", m[1])[-1:].isspace()
    if m[1][0].isspace() or ends_in_space or m.string[m.end():m.end() + 1].isdecimal():
        return {"price"}
    return percent_problems(m[1])


def percent_problems(tex: str) -> set[str]:
    r"""{"percent"} for a % without its backslash: TeX reads it, and all that follows, as a comment."""
    return {"percent"} if BARE_PERCENT_RE.match(tex) else set()


def code_points(ranges: str) -> set[int]:
    """The code points of a string of hexadecimal ranges, such as ``0041-0043 0131``."""
    points: set[int] = set()
    for item in ranges.split():
        first, _, last = item.partition("-")
        points.update(range(int(first, 16), int(last or first, 16) + 1))
    return points


# ---- the text of a line -----------------------------------------------------------------

# What starts at a position and is never cut by a mark, with the position after it; the set gains
# the names of the problems inside it.
Atom = Callable[[str, int, set[str]], "tuple[list[Node], int] | None"]


def _anywhere(s: str, i: int) -> bool:
    return True


@dataclass(frozen=True)
class Mark:
    """A mark around a piece of text, such as ``==``.

    ``problem`` is the name reported when the mark is not closed, None when it is then plain text.
    ``opens`` and ``closes`` say whether the mark at a position can do so.
    """

    kind: str | None  # of the node; None for a mark that opens nothing and is always a problem
    problem: str | None = None
    opens: Callable[[str, int], bool] = _anywhere
    closes: Callable[[str, int], bool] = _anywhere


def _citation(group: str) -> list[Node]:
    """The citation's parts, each a "src" that a page keeps on one line; a comma ends the part before it."""
    _, *later = (part.start() for part in citations.PART_RE.finditer(group))
    nodes = []
    for start, end in zip([0, *later], [*later, len(group)]):
        part = group[start:end].rstrip()
        children, done = [], 0
        for link in LINK_RE.finditer(part):
            children += [Node("text", part[done:link.start()]), Node("a", link[2], [Node("text", link[1])])]
            done = link.end()
        nodes += [Node("src", children=[*children, Node("text", part[done:])]),
                  Node("text", group[start + len(part):end])]
    return nodes


def atom(s: str, i: int) -> tuple[list[Node], int] | None:
    """The atoms of every file: ``\\$`` and a citation group."""
    if s.startswith("\\$", i):
        return [Node("dollar")], i + 2
    if s[i] in "(（" and (m := citations.GROUP_RE.match(s, i)) and citations.parse(m[0]):
        return _citation(m[0]), m.end()
    return None


def _find(s: str, name: str, mark: Mark, i: int, atom_at: Atom) -> int:
    """The position from ``i`` on where the mark closes, outside every atom, or -1."""
    while i < len(s):
        if s.startswith(name, i) and mark.closes(s, i):
            return i
        found = atom_at(s, i, set())
        i = found[1] if found else i + 1
    return -1


def inline(s: str, marks: dict[str, Mark], atom_at: Atom, problems: set[str]) -> list[Node]:
    """The pieces of a line's text. ``marks`` are tried in their order, a longer one before its own beginning;
    ``problems`` gains the names of the marks that are not closed and what ``atom_at`` adds."""
    nodes: list[Node] = []

    def literal(text: str) -> None:
        if nodes and nodes[-1].kind == "text":
            nodes[-1].text += text
        else:
            nodes.append(Node("text", text))

    i = 0
    while i < len(s):
        found = atom_at(s, i, problems)
        if found:
            nodes += found[0]
            i = found[1]
            continue
        name = next((name for name in marks if s.startswith(name, i)), "")
        mark = marks.get(name)
        if mark and mark.kind and mark.opens(s, i):
            start = i + len(name)
            end = _find(s, name, mark, start, atom_at)
            if end > start:
                nodes.append(Node(mark.kind, children=inline(s[start:end], marks, atom_at, problems)))
                i = end + len(name)
                continue
        if mark and mark.problem:
            problems.add(mark.problem)
            literal(name)
            i += len(name)
        else:
            literal(s[i])
            i += 1
    return nodes
