"""The typeset handout: ``handout.md``, read into pages.

``read_handout`` turns the file into a ``Handout``: the map sections, then one idea a page, each page
a list of items (blocks, tables, figures, code, remarks) with the side notes that follow them.
Every piece keeps its line, and every text is held as ``markup`` nodes beside the text as written,
so whoever draws the pages never reads the file again. ``handout_checks`` checks what it holds.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import ClassVar, NamedTuple

from . import citations, markup
from .conceptmap import NODE_ID_RE
from .markup import DISPLAY_RE, FORMULA_RE, LINK_RE, Mark, Node, mask_formulas, numbered_lines

BLOCKS = ("definition", "question", "theorem", "example", "algorithm", "proof")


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
    """One ``@map`` section; ``view`` is "" when it names none, ``title`` None when it has none of its own."""

    line: int
    view: str
    title: Text | None = None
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
        """Whether the pages have the fonts and the line breaks of Chinese."""
        return self.lang.lower().startswith("zh")

    def blocks(self) -> list[Block]:
        return [item for page in self.pages for item in page.items if isinstance(item, Block)]


def item_fields(item: Item | Part) -> Iterator[list[Text]]:
    """The text fields of an item without its side notes; the cells of a table row come together."""
    if isinstance(item, Block):
        yield from ([text] for text in (item.name, item.title, item.label) if text is not None)
        for part in item.parts:
            yield from item_fields(part)
    elif isinstance(item, Table):
        yield item.head
        yield from (row.cells for row in item.rows)
    elif isinstance(item, Figure):
        yield [item.caption]
    elif isinstance(item, (Paragraph, Step, Remark)):
        yield [item.text]


def page_fields(page: Page) -> Iterator[list[Text]]:
    yield from ([text] for text in (page.title, page.source) if text is not None)
    for item in page.items:
        yield from item_fields(item)
        yield from ([note.text] for note in item.notes)


def text_fields(doc: Handout) -> Iterator[list[Text]]:
    """Every text field of the handout; the cells of a table row come together."""
    yield from ([text] for text in (doc.label, doc.title, doc.source) if text is not None)
    for section in doc.maps:
        if section.title is not None:
            yield [section.title]
        yield from ([text] for texts in section.details.values() for text in texts)
    for page in doc.pages:
        yield from page_fields(page)


def all_parts(doc: Handout) -> Iterator[Item | Part]:
    """What the blocks hold and what stands beside them, in file order."""
    for page in doc.pages:
        for item in page.items:
            yield from item.parts if isinstance(item, Block) else [item]


# ---- the text inside a line -------------------------------------------------------------

_INLINE = {  # in the order the problems of one line are given
    "formula": markup.FORMULA_OPEN,
    "price": markup.PRICE,
    "percent": markup.PERCENT,
    "highlight": markup.HIGHLIGHT_OPEN,
    "blank": "[[...]] is the review sheet's answer mark; a handout has no blanks",
    "fix": "~~wrong~~{{right}} takes one word or one number in each part",
    "tex fix": r"\fix{wrong}{right} takes one word, number or symbol in each part, without spaces or braces inside",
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


def _has_fix(nodes: list[Node]) -> bool:
    r"""Whether a text corrects something, with ``~~wrong~~{{right}}`` or with ``\fix`` in a formula."""
    return any(node.kind == "fix" or node.kind == "formula" and _fixes(node.text) or _has_fix(node.children)
               for node in nodes)


def _fixes(tex: str) -> bool:
    return any(token[0] == r"\fix" for token in _TEX_TOKEN_RE.finditer(tex))


def correction_lines(page: Page) -> list[int]:
    """The lines of ``page`` that correct something, in their order."""
    lines = {text.line for texts in page_fields(page) for text in texts if _has_fix(text.nodes)}
    formulas = (part for item in page.items if isinstance(item, Block) for part in item.parts
                if isinstance(part, Display))
    return sorted(lines | {part.line for part in formulas if _fixes(part.tex)})


def _atom(s: str, i: int, problems: set[str]) -> tuple[list[Node], int] | None:
    """What starts at ``i`` and is never cut by a mark, with the position after it."""
    if shared := markup.atom(s, i):
        return shared
    if s[i] == "$" and (m := FORMULA_RE.match(s, i)):
        problems |= _tex_problems(m[1]) | markup.formula_problems(m)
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
# All applied with fullmatch to a line without the spaces around it, a step's line and _BAD_IDS_RE excepted.
_HEAD_RE = re.compile(r"(##?)\s+(.*)")
_LANG_RE = re.compile(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*")
_BLOCK_RE = re.compile(r":::\s*(\w*)\s*(.*)")
_IDS_RE = re.compile(rf"(.*?)\s*\{{((?:#{_ID}\s*)+)\}}")
_BAD_IDS_RE = re.compile(r"\s*\{\s*#[^{}|]*\}?")  # with finditer, on what _IDS_RE leaves
_STEP_RE = re.compile(r"( *)\d+\.\s+(.*)")
_REMARK_RE = re.compile(r"!!\s+(key|note|exam)\s+(.+)")
_FIGURE_RE = re.compile(r"!\[(.*)\]\(([^()\s]+)\)\s*(\{right\})?")
_FENCE_RE = re.compile(r"```\s*([A-Za-z0-9_+-]*)\s*(\{right\})?")
_DETAIL_RE = re.compile(rf"({_ID}):\s+(.*)")
_SLIDES_RE = re.compile(r"[(（]\s*(?:slides?|课件)\s*[0-9]", re.IGNORECASE)  # with match, on a group that is no citation
_CELL_RE = re.compile(rf"{_ID}|\.")
_ALIGN_RE = re.compile(r":?-+:?")
_SETTINGS = ("@lang", "@label", "@map")

_OPEN = "the ::: block opened here is not closed"
_RIGHT = "{right} works inside a block only"
_SOURCE = "a page title ends with its source, such as (slides 12-18, 14:20-31:05)"
_SLIDES = ("write slides before every range and slide before a single number: "
           "(slide 3, slides 22-26, slides 31-32, 49:07-54:58)")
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


def _miswrites_slides(s: str) -> bool:
    """Whether the last parenthesis of a title line names slides and is no citation, such as (slide 14-16)."""
    last = [group[0] for group in citations.GROUP_RE.finditer(s)][-1:]
    return any(_SLIDES_RE.match(group) and not citations.parse(group) for group in last)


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
            self._bad(n, _SLIDES if _miswrites_slides(rest) else _SOURCE)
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
            bar = mask_formulas(value).find("|")
            view, title = (value[:bar].strip(), value[bar + 1:].strip()) if bar >= 0 else (value, "")
            self.section = MapSection(n, view, self._text(title, n) if title else None)
            if any(section.view == view for section in self.doc.maps):
                self._bad(n, f"{f'@map {view}'.strip()} stands twice; keep one")
            else:
                self.doc.maps.append(self.section)

    def _map_line(self, section: MapSection, s: str, n: int) -> bool:
        """Read a line of an @map section; False when it ends the section: a ``:::`` line, or any line
        that is not of a map when the section stands among the pages."""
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
        elif self.page is not None or s.startswith(":::"):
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
            rest, ids = found[1], [name[1:] for name in found[2].split()]
        malformed = [m.span() for m in _BAD_IDS_RE.finditer(mask_formulas(rest))]
        for start, end in reversed(malformed):  # the names still count, so that no link to them is a second problem
            ids += re.findall(r"#([^\s,;#{}]+)", rest[start:end])
            rest = (rest[:start] + rest[end:]).strip()
        ids = list(dict.fromkeys(ids))
        if malformed and kind != "proof":
            self._bad(n, "write the ids as {#one #two}: letters, digits and underscores, separated by spaces")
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
            if ids or malformed:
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
                self._skip_formula(s)
                return
            self._bad_inline(n, _tex_problems(formula[1]) | markup.percent_problems(formula[1])
                             | ({"blank"} if "[[" in formula[1] else set()))
            self._add(Display(n, formula[1].strip()))
        elif block.kind == "algorithm" and (m := _STEP_RE.fullmatch(raw.rstrip())):
            self._add(Step(n, min(len(m[1]) // 2, 2), self._text(m[2], n)))
        else:
            self._add(Paragraph(n, self._text(s, n)))

    def _skip_formula(self, s: str) -> None:
        """Pass over the rest of a display formula that ``s`` opens and does not close, up to its closing ``$$``.

        Without one a lone ``$$`` ends at the next blank line. Neither goes past a fence, ``:::`` or ``## ``."""
        if "$$" in s[2:]:
            return
        rest = [line.strip() for line in self.lines[self.at:]]
        rest = rest[:next((k for k, line in enumerate(rest) if line.startswith(("```", ":::", "## "))), len(rest))]
        closing = (k for k, line in enumerate(rest, 1)
                   if line == "$$" or line.endswith("$$") and not line.startswith("$$"))
        if end := next(closing, 0):
            self.at += end
        elif s == "$$":
            self.at += rest.index("") if "" in rest else len(rest)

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
        for texts in text_fields(self.doc):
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
