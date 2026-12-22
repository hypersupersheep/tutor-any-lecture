"""The typeset handout: ``handout.md``, read into pages and checked before any browser starts.

``read_handout`` turns the file into a ``Handout``: the map sections, then one idea a page, each page
a list of items (blocks, tables, figures, code, remarks) with the side notes that follow them.
Every piece keeps its line, and every text is held as ``markup`` nodes beside the text as written,
so whoever draws the pages never reads the file again.
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import ClassVar, NamedTuple

from . import citations, markup
from .checks import CheckResult
from .conceptmap import NODE_ID_RE, load_map, validate_map
from .markup import DISPLAY_RE, FORMULA_RE, LINK_RE, MASK, Mark, Node, code_points, count, mask_formulas, numbered_lines
from .notecheck import cited_quotes
from .plan import load_plan, read_text
from .slides import max_label
from .textstats import cjk_range_script
from .unit import UnitPaths
from .verify import (DURATION_UNKNOWN, MISSING_TRANSCRIPT, LectureFacts, check_quote_source, lecture_facts,
                     time_in_slides_only)

HANDOUT = "handout.md"
BLOCKS = ("definition", "theorem", "example", "algorithm", "proof")
MAX_COLUMNS, MAX_ROWS = 5, 6  # of the grid of one map page; conceptmap.MAX_VIEW_NODES limits its nodes
MAX_PAGES = 12
NOTE_WORDS = 34
PAGE_WORDS = 190


class Problem(NamedTuple):
    """One line that says what to change. ``line`` is a line of handout.md, 0 for a problem of the
    whole file or of another file."""

    line: int
    text: str

    def __str__(self) -> str:
        return f"line {self.line}: {self.text}" if self.line else self.text


# ---- the document -----------------------------------------------------------------------


@dataclass
class Text:
    """One text field. ``raw`` is the text as written; ``nodes`` are its pieces: those of ``markup``, and
    "formula" (``text`` holds the TeX), "term", "strong", "hl", "fix" (its children are one "wrong" and
    one "right") and "link" (``text`` holds the id of a block)."""

    line: int = 0
    raw: str = ""
    nodes: list[Node] = field(default_factory=list)


@dataclass
class SideNote:
    line: int
    pen: bool  # written with >>: a tutor's correction, in red
    text: Text


@dataclass
class Paragraph:
    kind: ClassVar[str] = "paragraph"
    line: int
    text: Text


@dataclass
class Step:
    kind: ClassVar[str] = "step"
    line: int
    level: int  # 0, 1 or 2
    text: Text


@dataclass
class Display:
    kind: ClassVar[str] = "display"
    line: int
    tex: str


@dataclass
class Solution:
    """The ``---`` of an example: the parts after it are the solution."""

    kind: ClassVar[str] = "solution"
    line: int


@dataclass
class Row:
    line: int
    cells: list[Text]


@dataclass
class Table:
    kind: ClassVar[str] = "table"
    line: int
    head: list[Text]
    align: str  # one of l, c, r for each column
    rows: list[Row]
    right: bool = False
    notes: list[SideNote] = field(default_factory=list)


@dataclass
class Figure:
    kind: ClassVar[str] = "figure"
    line: int
    caption: Text
    path: str
    right: bool = False
    notes: list[SideNote] = field(default_factory=list)


@dataclass
class Code:
    kind: ClassVar[str] = "code"
    line: int
    lang: str
    text: str
    right: bool = False
    notes: list[SideNote] = field(default_factory=list)


@dataclass
class Remark:
    kind: ClassVar[str] = "remark"
    line: int
    mark: str  # "key", "note" or "exam"
    text: Text
    notes: list[SideNote] = field(default_factory=list)


Part = Paragraph | Step | Display | Solution | Table | Figure | Code


@dataclass
class Block:
    line: int
    kind: str  # one of BLOCKS in a file without problems
    ids: list[str]
    name: Text | None = None   # a theorem's name, or the principle that an example shows
    title: Text | None = None  # None for a proof
    label: Text | None = None  # a proof's own word, such as Idea; None for any other block
    parts: list[Part] = field(default_factory=list)
    notes: list[SideNote] = field(default_factory=list)


Item = Block | Table | Figure | Code | Remark


@dataclass
class Page:
    line: int
    title: Text
    source: Text | None
    items: list[Item] = field(default_factory=list)


@dataclass
class GridRow:
    line: int
    cells: list[str | None]  # node ids; None for an empty cell


@dataclass
class MapFigure:
    line: int
    path: str


@dataclass
class MapSection:
    """One ``@map`` section; ``view`` is "" when it names none."""

    line: int
    view: str
    grid: list[GridRow] = field(default_factory=list)
    details: dict[str, list[Text]] = field(default_factory=dict)       # node id -> its lines
    figures: dict[str, list[MapFigure]] = field(default_factory=dict)  # node id -> its figures


@dataclass
class Handout:
    lang: str = "en"
    label: Text = field(default_factory=Text)
    title: Text = field(default_factory=Text)
    source: Text | None = None
    maps: list[MapSection] = field(default_factory=list)
    pages: list[Page] = field(default_factory=list)

    @property
    def chinese(self) -> bool:
        """Whether the words that the pages add (Definition, Proof) are Chinese."""
        return self.lang.lower().startswith("zh")

    def blocks(self) -> list[Block]:
        return [item for page in self.pages for item in page.items if isinstance(item, Block)]


def _item_fields(item: Item | Part) -> Iterator[list[Text]]:
    """The text fields of an item without its side notes; the cells of a table row come together."""
    if isinstance(item, Block):
        yield from ([text] for text in (item.name, item.title, item.label) if text is not None)
        for part in item.parts:
            yield from _item_fields(part)
    elif isinstance(item, Table):
        yield item.head
        yield from (row.cells for row in item.rows)
    elif isinstance(item, Figure):
        yield [item.caption]
    elif isinstance(item, (Paragraph, Step, Remark)):
        yield [item.text]


def _page_fields(page: Page) -> Iterator[list[Text]]:
    yield from ([text] for text in (page.title, page.source) if text is not None)
    for item in page.items:
        yield from _item_fields(item)
        yield from ([note.text] for note in item.notes)


def _fields(doc: Handout) -> Iterator[list[Text]]:
    """Every text field of the handout; the cells of a table row come together."""
    yield from ([text] for text in (doc.label, doc.title, doc.source) if text is not None)
    for section in doc.maps:
        yield from ([text] for texts in section.details.values() for text in texts)
    for page in doc.pages:
        yield from _page_fields(page)


def _parts(doc: Handout) -> Iterator[Item | Part]:
    """What the blocks hold and what stands beside them, in file order."""
    for page in doc.pages:
        for item in page.items:
            yield from item.parts if isinstance(item, Block) else [item]


# ---- the text inside a line -------------------------------------------------------------

_INLINE = {  # in the order the problems of one line are given
    "formula": markup.FORMULA_OPEN,
    "highlight": markup.HIGHLIGHT_OPEN,
    "blank": "[[...]] is the review sheet's answer mark; a handout has no blanks",
    "fix": "~~wrong~~{{right}} takes one word or one number in each part",
    "tex fix": r"\fix{wrong}{right} takes one word or one number in each part",
    "why": r"\why{reason}{sign} is not closed",
    "stacked": "a reason above a relation sign cannot hold a stacked fraction; "
               "move it into the sentence before the formula",
}
_FIX_RE = re.compile(r"~~((?:(?!~~).)+)~~\{\{((?:(?!\}\}).)+)\}\}")  # applied to a line whose formulas are masked
_TEX_TOKEN_RE = re.compile(r"\\(?:[A-Za-z]+|.)|.", re.DOTALL)
_TEX_FIX_RE = re.compile(r"(?:\{[^{}\s]+\}){2}")
_STACKED = frozenset({r"\frac", r"\dfrac", r"\tfrac", r"\over", r"\binom"})


def _star_opens(s: str, i: int) -> bool:
    before = s[i - 1:i]
    return bool(s[i + 1:i + 2].strip()) and not (before == "*" or before.isascii() and before.isalnum())


def _star_closes(s: str, i: int) -> bool:
    """A star after a character that is not a space; of ``**`` neither, of ``***`` the last."""
    run = i + 1 - len(s[:i + 1].rstrip("*"))  # the stars up to this one
    return bool(s[i - 1].strip()) and s[i + 1:i + 2] != "*" and run != 2


_MARKS = {
    "**": Mark("strong", closes=lambda s, i: s[i + 2:i + 3] != "*"),
    "*": Mark("term", opens=_star_opens, closes=_star_closes),
    "==": Mark("hl", "highlight"),
}


def _tex_argument(tex: str, i: int) -> tuple[str, int] | None:
    """What a command takes from ``i`` on, one token or one group in braces, with the position after it."""
    depth = 0
    for token in _TEX_TOKEN_RE.finditer(tex, i):
        depth += (token[0] == "{") - (token[0] == "}")
        if depth < 0:
            return None
        if depth == 0 and not token[0].isspace():
            return tex[i:token.end()], token.end()
    return None


def _tex_problems(tex: str) -> set[str]:
    r"""What is wrong with the two commands of the handout, ``\fix`` and ``\why``: keys of _INLINE."""
    problems = set()
    for token in _TEX_TOKEN_RE.finditer(tex):
        if token[0] == r"\fix" and not _TEX_FIX_RE.match(tex, token.end()):
            problems.add("tex fix")
        elif token[0] == r"\why":
            reason = _tex_argument(tex, token.end())
            if reason is None or _tex_argument(tex, reason[1]) is None:
                problems.add("why")
            elif _STACKED & {t[0] for t in _TEX_TOKEN_RE.finditer(reason[0])}:
                problems.add("stacked")
    return problems


def _atom(s: str, i: int, problems: set[str]) -> tuple[list[Node], int] | None:
    """What starts at ``i`` and is never cut by a mark, with the position after it."""
    if shared := markup.atom(s, i):
        return shared
    if s[i] == "$" and (m := FORMULA_RE.match(s, i)):
        problems |= _tex_problems(m[1])
        return [Node("formula", m[1])], m.end()
    if s.startswith("~~", i):
        m = _FIX_RE.match(mask_formulas(s), i)
        if m is None or re.search(r"\s", m[1] + m[2]):
            problems.add("fix")
        if m is None:
            return [Node("text", "~~")], i + 2
        parts = [Node(kind, children=_inline(s[m.start(n):m.end(n)], problems))
                 for n, kind in ((1, "wrong"), (2, "right"))]
        return [Node("fix", children=parts)], m.end()
    if s[i] == "[" and (m := LINK_RE.match(s, i)):
        inside = _inline(m[1], problems)  # on paper a link out of the handout is its text
        return ([Node("link", m[2][1:], inside)] if m[2].startswith("#") else inside), m.end()
    return None


def _inline(s: str, problems: set[str]) -> list[Node]:
    return markup.inline(s, _MARKS, _atom, problems)


def _links(nodes: list[Node]) -> Iterator[str]:
    """The ids that the page links among ``nodes`` name."""
    for node in nodes:
        if node.kind == "link":
            yield node.text
        yield from _links(node.children)


# ---- reading the file -------------------------------------------------------------------

_ID = NODE_ID_RE.pattern
# All applied with fullmatch to a line without the spaces around it, a step's line excepted.
_HEAD_RE = re.compile(r"(##?)\s+(.*)")
_LANG_RE = re.compile(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*")
_BLOCK_RE = re.compile(r":::\s*(\w*)\s*(.*)")
_IDS_RE = re.compile(rf"(.*?)\s*\{{((?:#{_ID}\s*)+)\}}")
_STEP_RE = re.compile(r"( *)\d+\.\s+(.*)")
_REMARK_RE = re.compile(r"!!\s+(key|note|exam)\s+(.+)")
_FIGURE_RE = re.compile(r"!\[(.*)\]\(([^()\s]+)\)\s*(\{right\})?")
_FENCE_RE = re.compile(r"```\s*([A-Za-z0-9_+-]*)\s*(\{right\})?")
_DETAIL_RE = re.compile(rf"({_ID}):\s+(.*)")
_CELL_RE = re.compile(rf"{_ID}|\.")
_ALIGN_RE = re.compile(r":?-+:?")
_SETTINGS = ("@lang", "@label", "@map")

_OPEN = "the ::: block opened here is not closed"
_RIGHT = "{right} works inside a block only"
_FIGURE = "a figure is ![caption](figures/NAME.svg), with {right} to set it at the right of its block"
_NAMED = {
    "theorem": "write ::: theorem NAME | TITLE (such as Proposition 1 | Characteristic equation)",
    "example": "write ::: example PRINCIPLE | TITLE: an example names what it is an example of",
}


def _split_source(s: str) -> tuple[str, str]:
    """A title line's text and the citation group that ends it, "" without one."""
    for group in citations.GROUP_RE.finditer(s):
        if group.end() == len(s) and citations.parse(group[0]):
            return s[:group.start()].rstrip(), group[0]
    return s, ""


def split_row(line: str) -> list[str]:
    r"""The cells of a table row. A bar inside a formula does not split; elsewhere ``\|`` is a bar."""
    s = line.strip().removeprefix("|")
    cells, cell, i = [], "", 0
    while i < len(s):
        if s[i] == "|":
            cells.append(cell.strip())
            cell, i = "", i + 1
            if i == len(s):
                return cells
        elif s.startswith(r"\|", i):
            cell, i = cell + "|", i + 2
        else:
            formula = FORMULA_RE.match(s, i)
            end = formula.end() if formula else i + (2 if s[i] == "\\" else 1)
            cell, i = cell + s[i:end], end
    return [*cells, cell.strip()]


def _alignment(cell: str) -> str:
    return "l" if not cell.endswith(":") else "c" if cell.startswith(":") else "r"


class _Reader:
    """Reads the file line by line; ``doc`` and ``problems`` hold what it found."""

    def __init__(self, text: str) -> None:
        self.doc = Handout()
        self.problems: list[Problem] = []
        self.lines = [line for _, line in numbered_lines(text)]
        self.at = 0  # the lines read so far, so the number of the current one
        self.page: Page | None = None
        self.block: Block | None = None         # the one that is open
        self.section: MapSection | None = None  # the @map section being read
        self.last: Item | None = None           # the item that a side note belongs to
        self.told = False   # a missing ::: of the open block is already reported
        self.loose = False  # text before the first page is already reported
        self.stray = 0      # the last line that stands where no line can

    def read(self) -> None:
        while self.at < len(self.lines):
            raw = self.lines[self.at]
            self.at += 1
            if raw.strip():
                self._line(raw, raw.strip(), self.at)
        self._end_block()
        if not self.doc.title.raw:
            self._bad(1, "the handout needs a title line: # TITLE (source)")
        self._check_blocks()
        self.problems.sort(key=lambda p: p.line)

    def _bad(self, line: int, text: str) -> None:
        if (problem := Problem(line, text)) not in self.problems:
            self.problems.append(problem)

    def _bad_run(self, line: int, text: str) -> None:
        """Like ``_bad``, but lines in a row without a blank one between them are one mistake."""
        if self.stray != line - 1:
            self._bad(line, text)
        self.stray = line

    def _text(self, raw: str, line: int) -> Text:
        problems: set[str] = set()
        nodes = _inline(raw, problems)
        if "$" in mask_formulas(raw):
            problems.add("formula")
        if "[[" in raw:
            problems.add("blank")
        self._bad_inline(line, problems)
        return Text(line, raw, nodes)

    def _bad_inline(self, line: int, problems: set[str]) -> None:
        for name, message in _INLINE.items():
            if name in problems:
                self._bad(line, message)

    # -- one line --

    def _line(self, raw: str, s: str, n: int) -> None:
        word = s.split()[0]
        if head := _HEAD_RE.fullmatch(s):
            self._heading(head[1], head[2], n)
        elif word in _SETTINGS:
            self._setting(word, s[len(word):].strip(), n)
        elif s == "===":
            self._bad(n, "=== belongs to the review sheet; in a handout a new page starts with ## TITLE")
        elif self.section is not None and self._map_line(self.section, s, n):
            pass
        elif self.page is None:
            if not self.loose:
                self._bad(n, "this line stands before the first page; start a page with ## TITLE (source)")
            self.loose = True
        elif s == ":::":
            self._close(n)
        elif s.startswith(":::"):
            self._open(s, n)
        elif s.startswith(">"):
            self._side_note(s, n)
        elif s.startswith("!!"):
            self._remark(s, n)
        elif s.startswith("|"):
            self._table(n)
        elif s.startswith("!["):
            self._figure(s, n)
        elif s.startswith("```"):
            self._code(s, n)
        elif self.block is None:
            self._bad_run(n, "text stands in a block (::: ... :::), in a !! line or in a side note (> )")
        else:
            self._block_line(self.block, raw, s, n)

    def _heading(self, marks: str, rest: str, n: int) -> None:
        self._end_block()
        self.section, self.loose = None, False
        raw, cited = _split_source(rest)
        source = Text(n, cited, markup.atom(cited, 0)[0]) if cited else None
        if marks == "#":
            if self.doc.title.raw:
                self._bad(n, "the title (# ) may appear once; a page starts with ## TITLE")
            else:
                self.doc.title, self.doc.source = self._text(raw, n), source
            return
        if source is None:
            self._bad(n, "a page title ends with its source, such as (slides 12-18, 14:20-31:05)")
        self.page, self.last = Page(n, self._text(raw, n), source), None
        self.doc.pages.append(self.page)

    def _setting(self, word: str, value: str, n: int) -> None:
        self.section, self.loose = None, False
        if self.page is not None:
            self._bad(n, "@lang, @label and @map stand before the first ## page")
        if word == "@label":
            self.doc.label = self._text(value, n)
        elif word == "@lang":
            if _LANG_RE.fullmatch(value):
                self.doc.lang = value
            elif self.page is None:
                self._bad(n, "write @lang TAG, such as @lang en or @lang zh")
        elif self.block is None:
            self.section = MapSection(n, value)
            if any(section.view == value for section in self.doc.maps):
                self._bad(n, f"{f'@map {value}'.strip()} stands twice; keep one")
            else:
                self.doc.maps.append(self.section)

    def _map_line(self, section: MapSection, s: str, n: int) -> bool:
        """Read a line of an @map section; False when it ends a section that stands among the pages."""
        if detail := _DETAIL_RE.fullmatch(s):
            node, rest = detail.groups()
            if not rest.startswith("!["):
                section.details.setdefault(node, []).append(self._text(rest, n))
            elif figure := _FIGURE_RE.fullmatch(rest):
                if figure[3]:
                    self._bad(n, _RIGHT)
                section.figures.setdefault(node, []).append(MapFigure(n, figure[2]))
            else:
                self._bad(n, _FIGURE)
        elif all(_CELL_RE.fullmatch(cell) for cell in s.split()):
            section.grid.append(GridRow(n, [None if cell == "." else cell for cell in s.split()]))
        elif self.page is not None:
            self.section = None
            return False
        else:
            self._bad_run(n, "in the @map section a line is a grid row (node ids and dots) or a detail (ID: text)")
        return True

    # -- blocks and what stands in them --

    def _add(self, item: Item | Part) -> None:
        if self.block is not None:
            self.block.parts.append(item)
        else:
            self.page.items.append(item)
            self.last = item

    def _end_block(self) -> None:
        """The open block, if there is one, ends without its ``:::``."""
        if self.block is not None and not self.told:
            self._bad(self.block.line, _OPEN)
        self.block, self.told = None, False

    def _close(self, n: int) -> None:
        if self.block is None:
            self._bad(n, "this ::: closes no block")
        else:
            self.last, self.block, self.told = self.block, None, False

    def _open(self, s: str, n: int) -> None:
        self._end_block()
        kind, rest = _BLOCK_RE.fullmatch(s).groups()
        ids: list[str] = []
        if found := _IDS_RE.fullmatch(rest):
            rest, ids = found[1], list(dict.fromkeys(name[1:] for name in found[2].split()))
        block = self.block = Block(n, kind, ids)
        self.page.items.append(block)
        if kind not in BLOCKS:
            self._bad(n, "a block is one of: " + ", ".join(BLOCKS))
        elif kind in _NAMED:
            bar = mask_formulas(rest).find("|")
            name, title = (rest[:bar].strip(), rest[bar + 1:].strip()) if bar >= 0 else (rest, "")
            if not name or not title:
                self._bad(n, _NAMED[kind])
            block.name, block.title = self._text(name, n), self._text(title, n)
        elif kind == "proof":
            block.label = self._text(rest, n) if rest else None
            if ids:
                self._bad(n, "a proof takes no {#id}; put it on the theorem")
        else:
            block.title = self._text(rest, n)
            if not rest:
                self._bad(n, f"a {kind} needs a title: ::: {kind} TITLE")

    def _in_open_block(self, n: int, what: str) -> bool:
        """Whether a block is open, where ``what`` cannot stand; said once for a block, its missing ``:::`` with it."""
        if self.block is not None and not self.told:
            self._bad(n, f"close the block (:::) before {what}")
            self.told = True
        return self.block is not None

    def _side_note(self, s: str, n: int) -> None:
        pen = s.startswith(">>")
        body = s[2 if pen else 1:].strip()
        if self._in_open_block(n, "its side notes"):
            return
        if self.last is None:
            self._bad_run(n, "a side note follows the block it explains; this one follows nothing")
        elif body:
            self.last.notes.append(SideNote(n, pen, self._text(body, n)))

    def _remark(self, s: str, n: int) -> None:
        if self._in_open_block(n, "a !! line"):
            return
        if m := _REMARK_RE.fullmatch(s):
            self._add(Remark(n, m[1], self._text(m[2], n)))
        else:
            self._bad(n, "write !! key TEXT, !! note TEXT or !! exam TEXT")

    def _at_right(self, wanted: bool, n: int) -> bool:
        """Whether an element that asks for the right side, at line ``n``, stands there."""
        if wanted and self.block is None:
            self._bad(n, _RIGHT)
        return wanted and self.block is not None

    def _table(self, n: int) -> None:
        rows = [(n, split_row(self.lines[n - 1]))]
        while self.at < len(self.lines) and self.lines[self.at].strip().startswith("|"):
            self.at += 1
            rows.append((self.at, split_row(self.lines[self.at - 1])))
        width = len(rows[0][1])
        align = "l" * width
        body = rows[1:]
        for line, cells in body:
            if len(cells) != width:
                self._bad(line, f"this table row has {len(cells)} cells and the head has {width}")
        if body and all(_ALIGN_RE.fullmatch(cell) for cell in body[0][1]):
            align = "".join(map(_alignment, body[0][1]))[:width].ljust(width, "l")
            body = body[1:]
        else:
            self._bad(n, "a table needs a second line that sets each column: |:--|:-:|--:|")
        right = self.at < len(self.lines) and self.lines[self.at].strip() == "{right}"
        self.at += right
        self._add(Table(n, [self._text(cell, n) for cell in rows[0][1]], align,
                        [Row(line, [self._text(cell, line) for cell in cells]) for line, cells in body],
                        self._at_right(right, self.at)))

    def _figure(self, s: str, n: int) -> None:
        if m := _FIGURE_RE.fullmatch(s):
            self._add(Figure(n, self._text(m[1], n), m[2], self._at_right(bool(m[3]), n)))
        else:
            self._bad(n, _FIGURE)

    def _code(self, s: str, n: int) -> None:
        fence = _FENCE_RE.fullmatch(s)
        end = self.at
        while end < len(self.lines) and not self.lines[end].strip().startswith("```"):
            end += 1
        closed = end < len(self.lines) and self.lines[end].strip() == "```"
        if not closed:  # the code ends where the handout visibly goes on, so that no page is lost in it
            end = next((k for k in range(self.at, end) if self.lines[k].strip().startswith((":::", "## "))), end)
        if not closed or fence is None:
            self._bad(n, "a code block opens with ```LANGUAGE and closes with ``` on its own line")
        text = "\n".join(self.lines[self.at:end])
        self.at = end + closed
        self._add(Code(n, fence[1] if fence else "", text, self._at_right(bool(fence and fence[2]), n)))

    def _block_line(self, block: Block, raw: str, s: str, n: int) -> None:
        if s == "---":
            if block.kind == "example" and not any(isinstance(part, Solution) for part in block.parts):
                self._add(Solution(n))
            elif block.kind in BLOCKS:
                self._bad(n, "--- opens the solution of an example, once")
        elif s.startswith("$$"):
            formula = DISPLAY_RE.fullmatch(s)
            if formula is None or not formula[1].strip():
                self._bad(n, "a display formula is one line: $$...$$")
                return
            self._bad_inline(n, _tex_problems(formula[1]))
            self._add(Display(n, formula[1].strip()))
        elif block.kind == "algorithm" and (m := _STEP_RE.fullmatch(raw.rstrip())):
            self._add(Step(n, min(len(m[1]) // 2, 2), self._text(m[2], n)))
        else:
            self._add(Paragraph(n, self._text(s, n)))

    # -- the whole file --

    def _check_blocks(self) -> None:
        """What needs every block: ids that two blocks carry, links, elements at the right."""
        first: dict[str, int] = {}
        for block in self.doc.blocks():
            for name in block.ids:
                if name in first:
                    self._bad(block.line, f"#{name} names two blocks; the first stands at line {first[name]}")
                first.setdefault(name, block.line)
            if sum(getattr(part, "right", False) for part in block.parts) > 1:
                self._bad(block.line, "a block takes one element at the right")
        for texts in _fields(self.doc):
            for text in texts:
                for name in _links(text.nodes):
                    if name not in first:
                        self._bad(text.line, f"no block is named #{name}")


def read_handout(text: str) -> tuple[Handout, list[Problem]]:
    """The document that ``text`` holds and the problems of its markup, in line order. Never raises."""
    if not text.strip():
        return Handout(), [Problem(0, "the file is empty")]
    reader = _Reader(text)
    reader.read()
    return reader.doc, reader.problems


# ---- the map ----------------------------------------------------------------------------


def _read_map(path: Path) -> tuple[dict | None, list[Problem]]:
    """The unit's map.json and what is wrong with it. None when there is none or it cannot be read."""
    if not path.exists():
        return None, []
    try:
        m = load_map(path)
    except ValueError as e:  # its message starts with the file's name
        return None, [Problem(0, str(e))]
    failed = [result for result in validate_map(m) if result.status == "FAIL"]
    problems = [Problem(0, f"map.json: {result.name}: {detail}") for result in failed for detail in result.details]
    return (None if any(result.name == "schema" for result in failed) else m), problems


def _starter_grid(nodes: list[dict]) -> str:
    """A grid to start from: the main line in rows of four, then the other nodes."""
    main = sorted((node for node in nodes if "order" in node), key=lambda node: node["order"])
    rest = [node for node in nodes if "order" not in node]
    rows = [line[i:i + 4] for line in (main, rest) for i in range(0, len(line), 4)]
    return " / ".join("  ".join(node["id"] for node in row) for row in rows)


def _edge_problems(edges: list[dict]) -> Iterator[Problem]:
    seen: set[tuple[str, str]] = set()
    for edge in edges:
        a, b = edge["from"], edge["to"]
        if a == b:
            yield Problem(0, f"map.json: edge {a} -> {a} joins a node to itself")
        elif (b, a) in seen:
            yield Problem(0, f"map.json: {b} -> {a} and {a} -> {b}: keep one edge and put both relations in its verb")
        else:
            seen.add((a, b))


def _section_problems(section: MapSection, nodes: dict[str, dict], view: list[str]) -> Iterator[Problem]:
    """What is wrong with one section, which has a grid; ``view`` holds the ids of the nodes it draws."""
    placed: set[str] = set()
    strangers: dict[str, int] = {}  # an id that is no node of the view -> the first line that names it
    for row in section.grid:
        for name in filter(None, row.cells):
            if name not in view:
                strangers.setdefault(name, row.line)
            elif name in placed:
                yield Problem(row.line, f"node {name} is placed twice")
            placed.add(name)
    for name, lines in [*section.details.items(), *section.figures.items()]:
        if name not in view:
            strangers[name] = min(strangers.get(name, lines[0].line), lines[0].line)
    for name, line in strangers.items():
        where = f"node {name} is not in view {section.view}" if name in nodes else f"{name} is not a node of map.json"
        yield Problem(line, where)
    for name in view:
        if name not in placed:
            yield Problem(section.line, f"node {name} is not placed in the grid")
    columns, rows = max(len(row.cells) for row in section.grid), len(section.grid)
    if columns > MAX_COLUMNS or rows > MAX_ROWS:
        yield Problem(section.line, f"the grid has {columns} columns and {rows} rows; "
                                    f"{MAX_COLUMNS} and {MAX_ROWS} are the limits")
    for name, lines in section.details.items():
        if len(lines) > 2:
            yield Problem(lines[2].line, f"node {name} has {len(lines)} detail lines; two is the limit")
    for name, figures in section.figures.items():
        if len(figures) > 1:
            yield Problem(figures[1].line, f"node {name} has {len(figures)} figures; one is the limit")


def _corner_is_empty(grid: list[GridRow]) -> bool:
    """Whether the top left cell holds no node once empty rows and columns are closed up."""
    rows = [row.cells for row in grid if any(row.cells)]
    first = min((k for cells in rows for k, name in enumerate(cells) if name), default=0)
    return bool(rows) and rows[0][first] is None


def _section_warnings(section: MapSection, nodes: dict[str, dict], view: list[str],
                      edges: list[dict]) -> Iterator[Problem]:
    joined = {frozenset((edge["from"], edge["to"])) for edge in edges}
    main = sorted((nodes[name] for name in view if "order" in nodes[name]), key=lambda node: node["order"])
    for a, b in zip(main, main[1:]):
        if frozenset((a["id"], b["id"])) not in joined:
            pair = f"{a['id']} ({a['order']}) and {b['id']} ({b['order']})"
            yield Problem(section.line, f"main line: no edge joins {pair}")
    if _corner_is_empty(section.grid):
        yield Problem(section.line, "the top left corner of the map is empty; reading starts there, "
                                    "so put the first node of the main line in it")


def _check_map(doc: Handout, m: dict | None, unusable: list[Problem]) -> tuple[list[Problem], list[Problem]]:
    """The problems and the warnings of the map pages; ``unusable`` is what ``_read_map`` found."""
    if unusable:
        return unusable, []
    if m is None:
        return [Problem(doc.maps[0].line, "@map needs the unit's map.json")] if doc.maps else [], []
    nodes = {node["id"]: node for node in m["nodes"]}
    views = {view["id"]: list(dict.fromkeys(view["nodes"])) for view in m.get("views") or []} or {"": list(nodes)}
    sections = {section.view: section for section in doc.maps}
    explained = {name for block in doc.blocks() for name in block.ids}
    problems, warnings = list(_edge_problems(m["edges"])), []
    unknown = [section for section in doc.maps if section.view not in views]
    for section in unknown:
        problems.append(Problem(section.line, f"@map {section.view}: map.json has no view of that name" if section.view
                                else "map.json has views; write one grid for each: @map VIEW"))
    for view_id, view in views.items():
        section = sections.get(view_id)
        if section is None and unknown:
            continue  # its section is most likely the one with the wrong name
        if section is None or not section.grid:
            grid = _starter_grid([nodes[name] for name in view])
            problems.append(Problem(section.line if section else 1, f"no grid for {f'@map {view_id}'.strip()}; "
                                    f"start from this one, a row to a line, and move the nodes: {grid}"))
            continue
        problems += _section_problems(section, nodes, view)
        warnings += _section_warnings(section, nodes, view, m["edges"])
    for section in doc.maps:
        for name in dict.fromkeys(name for row in section.grid for name in row.cells):
            if name in views.get(section.view, ()) and name not in explained:
                explained.add(name)  # said once, at the first section that places the node
                problems.append(Problem(section.line, f"node {name} has no block in the handout; "
                                        f"add {{#{name}}} to the block that explains it"))
    return problems, warnings


# ---- citations and quotations -----------------------------------------------------------


def _check_citations(doc: Handout, facts: LectureFacts) -> tuple[list[Problem], list[Problem]]:
    """Every citation against the lecture, then every quotation at the place it cites, field by field."""
    problems, warnings = [], []
    last_slide = max_label(facts.pages) if facts.pages else None
    time_lines = []  # of the fields that cite a time
    for texts in _fields(doc):
        for text in texts:
            for c in citations.parse(mask_formulas(text.raw)):
                problems += [Problem(text.line, detail)
                             for detail in citations.resolve([c], last_slide, facts.duration)]
                if c.kind == "time":
                    time_lines.append(text.line)
                    if facts.slides_only:
                        problems.append(Problem(text.line, time_in_slides_only(c)))
    if time_lines and not facts.slides_only:
        first = min(time_lines)
        if facts.duration is None:
            warnings.append(Problem(first, DURATION_UNKNOWN))
        if facts.transcript is None:
            warnings.append(Problem(first, f"{MISSING_TRANSCRIPT}: quotations cited by a time are not checked"))
    for texts in _fields(doc):
        # A quotation and its source often stand in two cells, so a table row is one text. A ">" at its
        # start, as in the cell "> 5%", would make a Markdown quotation of the whole.
        raw = " | ".join(text.raw for text in texts).lstrip("> ")
        if not cited_quotes(raw):
            continue
        if facts.transcript is None and any(c.kind == "time" for c in citations.parse(raw)):
            continue  # the words may be the speaker's
        result = check_quote_source(raw, facts.transcript, facts.pages, doc.lang)
        found = [Problem(texts[0].line, detail) for detail in result.details]
        if result.status == "FAIL":
            problems += found
        else:
            warnings += found
    return problems, warnings


# ---- figures ----------------------------------------------------------------------------

_DECLARATION_RE = re.compile(r"<!(DOCTYPE|ENTITY)", re.IGNORECASE)
_REFUSED_ELEMENTS = frozenset({"script", "foreignobject", "image", "style", "iframe"})
_URL_RE = re.compile(r"url\([\"'\s]*", re.IGNORECASE)
_MM_RE = re.compile(r"([0-9]+(?:\.[0-9]*)?|\.[0-9]+)mm")  # applied with fullmatch
_VIEW_BOX_NUMBER_RE = re.compile(r"[-+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][-+]?[0-9]+)?")  # with fullmatch


def _local(name: str) -> str:
    """An element's or attribute's name without its namespace, in lower case."""
    return name.rpartition("}")[2].lower()


def _refused_in(root: ET.Element) -> str | None:
    """The first thing in document order that is more than shapes and text, as its message names it."""
    for element in root.iter():
        if _local(element.tag) in _REFUSED_ELEMENTS:
            return f"<{_local(element.tag)}>"
        for name, value in element.attrib.items():
            local = _local(name)
            if local.startswith("on") or local in ("href", "src") and not value.startswith("#"):
                return f"{local}="
            if any(value[m.end():m.end() + 1] != "#" for m in _URL_RE.finditer(value)):
                return "url(...)"
            if "\\" in value and not name.startswith("{"):  # CSS reads escapes there: u\72l( is url(
                return f"{local}="
    return None


def _has_size(root: ET.Element) -> bool:
    sizes = [_MM_RE.fullmatch(root.get(name, "").strip()) for name in ("width", "height")]
    box = re.split(r"\s*,\s*|\s+", root.get("viewBox", "").strip())
    return (_local(root.tag) == "svg" and all(size and float(size[1]) > 0 for size in sizes)
            and len(box) == 4 and all(map(_VIEW_BOX_NUMBER_RE.fullmatch, box)))


def _figure_problem(unit: Path, path: str) -> str | None:
    """The first thing that is wrong with the figure at ``path``, or None."""
    file = unit / path
    if not os.path.isfile(file):
        return f"figure {path}: no such file in the unit folder"
    inside = unit.resolve() in file.resolve().parents
    if Path(path).is_absolute() or not inside or file.suffix.lower() != ".svg":
        return f"figure {path}: use an .svg file inside the unit folder"
    try:
        text = file.read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError:
        return f"figure {path}: not well-formed XML (not UTF-8)"
    refused = None
    if declaration := _DECLARATION_RE.search(text):  # before parsing: an entity can hold anything
        refused = f"<!{declaration[1].upper()}>"
    else:
        try:
            root = ET.fromstring(text)
        except ET.ParseError as e:
            return f"figure {path}: not well-formed XML ({e})"
        refused = _refused_in(root)
    if refused:
        return f"figure {path} holds {refused}; a figure is plain shapes and text"
    return None if _has_size(root) else f"figure {path} needs width and height in mm and a viewBox on its <svg>"


def _figure_lines(doc: Handout) -> dict[str, int]:
    """Every figure of the maps and the pages by its path, with the first line that shows it."""
    figures = [figure for section in doc.maps for group in section.figures.values() for figure in group]
    figures += [part for part in _parts(doc) if isinstance(part, Figure)]
    lines: dict[str, int] = {}
    for figure in figures:
        lines[figure.path] = min(figure.line, lines.get(figure.path, figure.line))
    return lines


def _check_figures(doc: Handout, unit: Path) -> tuple[list[Problem], list[Problem]]:
    found = ((line, _figure_problem(unit, path)) for path, line in _figure_lines(doc).items())
    return [Problem(line, text) for line, text in found if text], []


# ---- characters and limits --------------------------------------------------------------

SHOWN_CHARACTERS = 5
_CHINESE_FROM = 0x3000
_IN_FORMULAS = frozenset({*range(0x0370, 0x0400), *range(0x2190, 0x2300), *map(ord, "±²³¹µ¼½¾¬")})
_WORD_RE = re.compile(r"[^\W_]+")


def _printed(raw: str) -> str:
    """The characters of a text field that a page sets in a text font: no formula, no address, after NFC."""
    return unicodedata.normalize("NFC", LINK_RE.sub(r"\1", mask_formulas(raw)).replace(MASK, " "))


def _font_sets() -> dict[str, set[int]]:
    """What the pinned fonts hold; ``tools/font_characters.py`` writes the file."""
    path = resources.files("tutor_any_lecture").joinpath("data", "handout", "characters.json")
    return {name: code_points(ranges) for name, ranges in json.loads(path.read_text(encoding="utf-8")).items()}


def _check_characters(doc: Handout, text: str, m: dict | None) -> tuple[list[Problem], list[Problem], int]:
    """Warn of the characters that no pinned font holds, and count those past the first five.

    ``text`` is the whole file, ``m`` the unit's map.json when it can be read."""
    fonts = _font_sets()
    of_map = [node["label"] for node in m["nodes"]] + [edge.get("verb") for edge in m["edges"]] if m else []
    of_map = [unicodedata.normalize("NFC", words) for words in of_map if isinstance(words, str)]
    held = fonts["latin"]
    if doc.chinese or any(ord(c) >= _CHINESE_FROM and ord(c) in fonts["zh"] for c in text + "".join(of_map)):
        held = held | fonts["zh"]  # the Chinese fonts are loaded, for the whole document
    texts = [(field.line, _printed(field.raw), held) for fields in _fields(doc) for field in fields]
    for code in (part for part in _parts(doc) if isinstance(part, Code)):
        texts += [(code.line + n, unicodedata.normalize("NFC", line), held | fonts["mono"])
                  for n, line in numbered_lines(code.text)]
    first: dict[str, int] = {}
    for line, words, known in sorted(texts, key=lambda entry: entry[0]):
        for c in words:
            if ord(c) not in known and not c.isspace():
                first.setdefault(c, line)
    only_in_map = {c: 0 for words in of_map for c in words if ord(c) not in held and not c.isspace() and c not in first}
    warnings = []
    for c, line in [*only_in_map.items(), *first.items()][:SHOWN_CHARACTERS]:
        hint = "write it as a formula ($...$)" if ord(c) in _IN_FORMULAS else "a system font will print it"
        where = "" if line else "map.json: "
        warnings.append(Problem(line, f"{where}'{c}' (U+{ord(c):04X}) is in none of the handout's fonts; {hint}"))
    return [], warnings, len(only_in_map) + len(first) - len(warnings)


def _words(raw: str) -> int:
    """The words of a text field: runs of letters or digits, and two Chinese characters are one word."""
    chinese, rest = 0, ""
    for c in _printed(raw):
        if cjk_range_script(c) == "han":
            chinese += 1
            rest += " "
        elif not unicodedata.category(c).startswith("M"):  # a vowel sign or an accent does not end its word
            rest += c
    return len(_WORD_RE.findall(rest)) + (chinese + 1) // 2


def _check_limits(doc: Handout) -> tuple[list[Problem], list[Problem]]:
    warnings = []
    for number, page in enumerate(doc.pages, len(doc.maps) + 1):  # the map pages come first
        words = sum(_words(text.raw) for item in page.items for texts in _item_fields(item) for text in texts)
        if words > PAGE_WORDS:
            warnings.append(Problem(page.line, f"page {number} has {words} words outside formulas; "
                                               f"{PAGE_WORDS} is the limit"))
        for item in page.items:
            for note in item.notes:
                if (words := _words(note.text.raw)) > NOTE_WORDS:
                    warnings.append(Problem(note.line, f"this side note has {words} words; {NOTE_WORDS} is the limit"))
        highlights = sorted(text.line for texts in _page_fields(page) for text in texts
                            for _ in range(count(text.nodes, "hl")))
        if len(highlights) > 1:
            warnings.append(Problem(highlights[1], f"this page has {len(highlights)} highlights; one is the limit"))
    lines = [page.line for page in [*doc.maps, *doc.pages]]
    if len(lines) > MAX_PAGES:
        warnings.append(Problem(lines[MAX_PAGES], f"the handout has {len(lines)} pages; {MAX_PAGES} is the limit"))
    return [], warnings


# ---- the checks -------------------------------------------------------------------------

CHECKS = ("markup", "map", "citations", "figures", "characters", "limits")


def _results(name: str, problems: list[Problem], warnings: list[Problem], more: int = 0) -> list[CheckResult]:
    """The entries of one check: FAIL with its problems, then WARN with its warnings, or one PASS.

    ``more`` is the number of warnings that are counted and not shown."""
    entries = [CheckResult(name, status, [str(p) for p in dict.fromkeys(sorted(found, key=lambda p: p.line))])
               for status, found in (("FAIL", problems), ("WARN", warnings)) if found]
    if more:
        entries[-1].details.append(f"and {more} more")
    return entries or [CheckResult(name, "PASS", [])]


def validate_unit(unit: Path) -> list[CheckResult]:
    """The six CHECKS of the unit's handout.md, always all and in their order.

    A check with problems and warnings gives two entries. A missing handout.md raises FileNotFoundError.
    """
    paths = UnitPaths(unit)
    if not paths.handout.exists():
        raise FileNotFoundError(f"{HANDOUT}: not found in {unit}")
    text = read_text(paths.handout, HANDOUT)
    doc, problems = read_handout(text)
    found = {name: ([], []) for name in CHECKS}
    found["markup"] = (problems, [])
    if text.strip():  # of an empty file nothing more can be said
        m, unusable = _read_map(paths.map)
        found["map"] = _check_map(doc, m, unusable)
        plan = load_plan(paths.plan) if paths.plan.exists() else None
        found["citations"] = _check_citations(doc, lecture_facts(paths.root, plan))
        found["figures"] = _check_figures(doc, paths.root)
        found["characters"] = _check_characters(doc, text, m)
        found["limits"] = _check_limits(doc)
    return [entry for name in CHECKS for entry in _results(name, *found[name])]
