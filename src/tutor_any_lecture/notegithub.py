r"""``note github``: a copy of the note with its formulas in GitHub's own notation.

GitHub reads a text as Markdown first and looks for formulas afterwards. Inside $…$ and $$…$$ it so drops the
backslash before a punctuation mark (\%, \{, \| and, inside a line, the row break \\), takes the _ of
\hat{\beta}_1 and of a later x_{ij} for the two ends of italic text, and finds no formula in italic text, beside
a Chinese character or a quotation mark. Inside $`…`$ and a ```math block every character stays. Other viewers
do not know these two forms, so the note itself keeps $…$ and $$…$$ and only this copy has them.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

from .notepictures import TABLE_RULE_RE
from .passages import fenced_in_quotes
from .plan import read_text
from .textstats import (
    ANGLE_URL_RE,
    BARE_URL_RE,
    HTML_COMMENT_RE,
    INLINE_CODE_RE,
    INLINE_MATH_RE,
    MD_LINK_URL_RE,
    fenced_lines,
    hide_escaped_dollars,
)
from .unit import UnitPaths

COPY_NAME = "explanation.github.md"
NOTICE = (
    "<!-- Written by `tutor-any-lecture note github` from explanation.md: "
    "edit explanation.md and run it again. -->\n\n"
)

_HIDDEN = "\ue00b"  # stands for each character in which no formula is looked for
_HIDDEN_LINE = "\ue00c"  # the same in a line of code or HTML, over which no formula goes on
# A display formula, a $$ that nothing closes, or an inline formula, read from left to right: $a$$b$ is two inline ones.
_FORMULA_RE = re.compile(rf"\$\$[^{_HIDDEN_LINE}]*?\$\$|\$\$|{INLINE_MATH_RE.pattern}")
# A formula, which stays, or an address, which is hidden: whichever begins first.
_ADDRESS_RE = re.compile(
    rf"{_FORMULA_RE.pattern}|(?P<link>{MD_LINK_URL_RE.pattern})|{ANGLE_URL_RE.pattern}|{BARE_URL_RE.pattern}")

# How CommonMark begins what these lines stand in. Tabs before the text of a line are spaces by then.
LEAD_RE = re.compile(r"\s*(?:(?:>|[-*+](?=\s)|\d{1,9}[.)](?=\s))\s*)*")  # all marks of quotes and list items
_QUOTE_MARK_RE = re.compile(r" {0,3}> ?")
_LIST_MARK_RE = re.compile(r" {0,3}(?:[-*+]|(?P<number>\d{1,9})[.)])(?P<gap> +|$)")
_ONE_LINE_BLOCK_RE = re.compile(r" {0,3}(?:#{1,6}(?:\s|$)|(?:-\s*){3,}$|(?:\*\s*){3,}$|(?:_\s*){3,}$)")
# GitHub leaves the text of an HTML block as it is: it reads $…$ there, but not $`…`$. A block that begins with one
# of its block tags, or with any other tag alone on a line, lasts to the next empty line, the others to their end.
_HTML_ENDS = (
    (re.compile(r" {0,3}<!--"), re.compile(r"-->")),
    (re.compile(r" {0,3}<(?:script|pre|style|textarea)(?=[\s>]|$)", re.IGNORECASE),
     re.compile(r"</(?:script|pre|style|textarea)>", re.IGNORECASE)),
)
_HTML_BLOCK_RE = re.compile(
    r" {0,3}</?(?:address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup|dd|details|dialog|"
    r"dir|div|dl|dt|fieldset|figcaption|figure|footer|form|frame|frameset|h[1-6]|head|header|hr|html|iframe|legend|"
    r"li|link|main|menu|menuitem|nav|noframes|ol|optgroup|option|p|param|search|section|source|summary|table|tbody|"
    r"td|tfoot|th|thead|title|tr|track|ul)(?=\s|/?>|$)", re.IGNORECASE)
_LONE_TAG_RE = re.compile(r" {0,3}</?[a-z][a-z0-9-]*(?:\s[^<>]*)?/?>\s*$", re.IGNORECASE)
_EMPTY_RE = re.compile(r"\s*$")

_BARE_BAR_RE = re.compile(r"(?<!\\)\|")
_TAG_RE = re.compile(r"\\tag(\*?)\s*\{((?:[^{}]|\{[^{}]*\})*)\}")
_TEX_TOKEN_RE = re.compile(r"\\(?:begin|end)(?![A-Za-z])|\\.|[{}]", re.DOTALL)


def _hide(m: re.Match) -> str:
    return re.sub(r"[^\n]", _HIDDEN, m.group())


def _hide_address(m: re.Match) -> str:
    if m.group().startswith("$"):
        return m.group()
    text = m[2] if m["link"] else ""  # of a link or picture: it is still read
    return text + _HIDDEN * (len(m.group()) - len(text))


def without_code(lines: list[str]) -> tuple[list[bool], str]:
    """For each line whether it is one of a fence, in a quote too; and the text of ``lines`` with all code and
    comments hidden, in which every position is the same."""
    fenced = fenced_lines(lines)
    code = [a or b for a, b in zip(fenced, fenced_in_quotes(lines, fenced))]
    text = "\n".join(_HIDDEN_LINE * len(line) if is_code else INLINE_CODE_RE.sub(_hide, line)
                     for line, is_code in zip(lines, code))
    return code, HTML_COMMENT_RE.sub(_hide, text)


class Item(NamedTuple):
    """An item of a list. Its columns count tabs as spaces."""

    line: int
    column: int  # where its mark begins
    inside: int  # where its text begins
    number: int | None


@dataclass(eq=False)
class ItemList:
    """The items of a list, and how many quotes are round it."""

    quotes: int
    mark: str  # what an item's mark ends with: a list goes on only with the same
    items: list[Item] = field(default_factory=list)


@dataclass
class _Line:
    """Where a line stands."""

    under: str = ""  # what another line in the same quotes and list items begins with
    text_at: int = 0  # where its text begins
    marks: int = 0  # how many quote marks it has itself
    in_table: bool = False
    lists: tuple[ItemList, ...] = ()  # the lists it stands in, the outermost first


class Layout:
    """The lines of a note, and for each what it stands in.

    ``raw`` is the note. Only the lead of a line with a display formula is written anew, so that its text begins where
    the text of its quote or list item does, and that of the lines of the same paragraph below it: behind the block,
    which ends the paragraph, they would leave the item or become code. ``searched`` holds the same lines with all
    that is no place for a formula hidden, so that a position is the same in both.
    """

    def __init__(self, md: str) -> None:
        self.raw = md.split("\n")
        self.code, searched = without_code(self.raw)
        self.searched = hide_escaped_dollars(searched, _HIDDEN * 2).split("\n")
        self.lines = [_Line() for _ in self.raw]
        self.open: list[int] = []  # the quotes (0) and list items (the width of their mark) round the line
        self.lists: dict[int, ItemList] = {}  # those that may go on, by how many quotes and items are round them
        self.html: re.Pattern | None = None  # what ends the open HTML block
        self.in_formula = self.in_paragraph = self.in_table = False
        self.below_formula = False  # whether the open paragraph has had a display formula
        self.after_block = False  # whether the line above ends with one: in the copy no paragraph is open there
        for i in range(len(self.raw)):
            above = self.lines[i - 1] if i else _Line()
            self.lines[i].lists = above.lists  # of a line that is not read: one of a formula, a fence or HTML
            if self.in_formula:
                self.lines[i] = _Line(above.under, 0, above.marks, lists=above.lists)
                self._follow_formula(i)
            elif self.code[i] and i and self.code[i - 1]:
                if not (self.html and self.raw[i].strip()):  # else the fence is text of the HTML block
                    self._end_blocks()
            else:
                self._read(i)

    def _end_blocks(self) -> None:
        self.html = None
        self.in_paragraph = self.in_table = self.below_formula = self.after_block = False

    def _follow_formula(self, i: int) -> None:
        """Whether a display formula is open behind line ``i``, which it only is when one of the next lines ends it."""
        text = self.searched[i]
        if self.in_formula:
            _, closed, text = text.partition("$$")
            if not closed:
                return
        self.in_formula = any(m.group() == "$$" for m in _FORMULA_RE.finditer(text))
        if self.in_formula:
            below = next((j for j in range(i + 1, len(self.raw)) if self.code[j] or "$$" in self.searched[j]), None)
            self.in_formula = below is not None and not self.code[below]
        self.in_paragraph, self.in_table = True, False
        self.after_block = not self.in_formula and self.searched[i].rstrip().endswith("$$")

    def _goes_on(self, text: str) -> tuple[int, int]:
        """How many of the open quotes and list items this line goes on with, and where its text begins behind them."""
        at = 0
        for depth, width in enumerate(self.open):
            if width == 0:
                if not (m := _QUOTE_MARK_RE.match(text, at)):
                    return depth, at
                at = m.end()
            elif not text[at:].strip() or text[at : at + width].isspace():
                at += width
            else:
                return depth, at
        return len(self.open), at

    def _end_lists(self, depth: int) -> None:
        """No item goes on with a list that has ``depth`` quotes and items or more round it."""
        self.lists = {d: known for d, known in self.lists.items() if d < depth}

    def _add_item(self, i: int, m: re.Match, inside: int) -> None:
        """Item ``m`` of line ``i``, whose text begins at ``inside``, goes on with the list above
        it when that has the same mark, or begins one."""
        depth, mark = len(self.open), m.string[m.start("gap") - 1]
        known = self.lists.get(depth)
        self._end_lists(depth)
        if known is None or known.mark != mark:
            known = ItemList(self.open.count(0), mark)
        self.lists[depth] = known
        number = m["number"]
        known.items.append(Item(i, m.start("gap") - len(number or "") - 1, inside, int(number) if number else None))

    def _open_marks(self, i: int, text: str, at: int, depth: int) -> int:
        """Opens the quotes and list items of line ``i`` that begin at ``at``; where the text begins behind them."""
        while not _ONE_LINE_BLOCK_RE.match(text[at:]):
            if m := _QUOTE_MARK_RE.match(text, at):
                width, end = 0, m.end()
            elif m := _LIST_MARK_RE.match(text, at):
                is_empty = not text[m.end() :].strip()
                is_inside = self.in_paragraph and not self.after_block and depth == len(self.open)
                if is_inside and (is_empty or int(m["number"] or 1) != 1):
                    break  # a line of the paragraph's text
                gap = 1 if is_empty or len(m["gap"]) > 4 else len(m["gap"])
                width = m.start("gap") + gap - at
                end = at + width
            else:
                break
            del self.open[depth:]
            self._end_blocks()
            if width:
                self._add_item(i, m, end)
            else:
                self._end_lists(depth)
            self.open.append(width)
            depth, at = depth + 1, end
        return at

    def _set_lead(self, i: int, lead: str, rest: str) -> str:
        """Line ``i`` with ``lead`` before its text, which ``rest`` ends with."""
        rest = rest.lstrip()
        self.raw[i] = lead + rest
        self.searched[i] = lead + self.searched[i][-len(rest) :]
        return self.raw[i]

    def _begins_html(self, rest: str) -> re.Pattern | None:
        """What ends the HTML block that this text begins, if it begins one."""
        end = next((end for begin, end in _HTML_ENDS if begin.match(rest)), None)
        may_be_any_tag = self.after_block or not self.in_paragraph
        if end is None and (_HTML_BLOCK_RE.match(rest) or may_be_any_tag and _LONE_TAG_RE.match(rest)):
            end = _EMPTY_RE
        return end

    def _follow_html(self, i: int, rest: str) -> None:
        self.searched[i] = _HIDDEN_LINE * len(self.raw[i])
        if self.html is not _EMPTY_RE and self.html.search(rest):
            self.html = None

    def _read(self, i: int) -> None:
        """Reads line ``i``, which is no row of a formula and no line of code but the first."""
        lead = LEAD_RE.match(self.raw[i]).group()
        text = lead.expandtabs(4) + self.raw[i][len(lead) :]
        depth, at = self._goes_on(text)
        if self.html and depth == len(self.open) and not (self.html is _EMPTY_RE and not text[at:].strip()):
            self._follow_html(i, text[at:])
            return
        self.html = None
        if self.below_formula and text[at : at + 4] == "    " and text[at:].strip():
            text = self._set_lead(i, text[:at], text[at:])  # no code, though no paragraph is open above it now
        outside = depth < len(self.open)
        behind_marks = self._open_marks(i, text, at, depth)
        rest = text[behind_marks:]
        if behind_marks > at:
            outside = False
        html = None if self.code[i] else self._begins_html(rest)
        is_text = bool(rest.strip()) and not (self.code[i] or html or _ONE_LINE_BLOCK_RE.match(rest))
        if outside and not (is_text and self.in_paragraph):  # else the paragraph goes on without its marks
            del self.open[depth:]
            self._end_blocks()
            outside = False
        if rest.strip() and not outside:
            self._end_lists(len(self.open))
        under = "".join(" " * width or "> " for width in self.open)
        lists = tuple(self.lists[depth] for depth, width in enumerate(self.open) if width)
        self.lines[i] = _Line(under, behind_marks, text[:behind_marks].count(">"), lists=lists)
        if not is_text:
            self._end_blocks()
            if html:
                self.html = html
                self._follow_html(i, rest)
            return
        if self.in_paragraph and not outside and TABLE_RULE_RE.match(rest.strip()):
            self.lines[i - 1].in_table = self.in_table = True
        if self.in_table:
            self.in_paragraph = self.below_formula = False
        else:
            self.in_paragraph = True
        self.lines[i].in_table = self.in_table
        self.after_block = False
        if "$$" in self.searched[i] or self.below_formula:
            begin = under if outside else text[:behind_marks]
            self._set_lead(i, begin, rest)
            self.lines[i].text_at = len(begin)
            self.below_formula = not self.in_table
        if "$$" in self.searched[i]:
            in_table = self.in_table
            self._follow_formula(i)
            if in_table and not self.in_formula:
                self.in_paragraph, self.in_table, self.after_block = False, True, False


def _numbered(tex: str) -> str:
    """``tex`` with the number of an equation as text at the end of its row: on GitHub, Chrome shows an equation with
    \\tag letter under letter."""
    while m := _TAG_RE.search(tex):
        end, depth = len(tex), 0
        for token in _TEX_TOKEN_RE.finditer(tex, m.end()):
            word = token.group()
            if depth == 0 and word in ("\\\\", "\\end", "}"):  # the row ends, or the formula or the braces it is in
                end = token.start()
                break
            depth += {"{": 1, "\\begin": 1, "}": -1, "\\end": -1}.get(word, 0)
        number = rf"\qquad\text{{{m[2]}}}" if m[1] else rf"\qquad\text{{({m[2]})}}"
        row, rest = tex[: m.start()], tex[m.end() : end]
        if text := rest.strip():
            row, rest = f"{row}{text} ", rest[len(rest.rstrip()) :]
        tex = row + number + rest + tex[end:]
    return tex


def to_github(md: str) -> tuple[str, int]:
    """``md`` with its formulas in GitHub's notation, and how many there are.

    A display formula becomes a ```math block on lines of its own, where the text of the quote or the list item it
    stands in begins; in a table, whose rows have one line each, it is written like an inline one.
    """
    layout = Layout(md.replace("\r\n", "\n").replace("\r", "\n"))
    md = "\n".join(layout.raw)
    searched = _ADDRESS_RE.sub(_hide_address, "\n".join(layout.searched))
    out, pos, count = [], 0, 0
    line_start = number = 0
    for formula in _FORMULA_RE.finditer(searched):
        start, end = formula.span()
        displayed = formula.group().startswith("$$")
        number += md.count("\n", line_start, start)
        line_start = md.rfind("\n", 0, start) + 1
        line = layout.lines[number]
        tex = md[start + 2 : end - 2] if displayed else md[start + 1 : end - 1]
        if "`" in tex or not tex.strip():
            continue
        tex = _numbered(tex)
        count += 1
        if displayed and not (line.in_table and "\n" not in tex):
            before = md[max(pos, line_start + line.text_at) : start].strip()
            head = md[pos:start].rstrip(" \t") + "\n" + line.under if before else md[pos:start]
            first, *others = tex.split("\n")
            marks = re.compile(rf"(?:\s*>){{0,{line.marks}}}")  # a row may begin with a > of its own
            rows = [first.strip(), *(marks.sub("", row, count=1).strip() for row in others)]
            block = "".join(f"\n{line.under}{row}" for row in rows if row)
            out.append(f"{head}```math{block}\n{line.under}```")
            pos = end + len(md[end:]) - len(md[end:].lstrip(" \t"))
            if pos < len(md) and md[pos] != "\n":  # text goes on behind the formula
                out.append("\n" + line.under)
        else:
            tex = _BARE_BAR_RE.sub(r"\\|", tex) if line.in_table else tex
            out.append(f"{md[pos:start]}$`{tex.strip()}`$")
            pos = end
    return "".join(out) + md[pos:], count


def write_converted(unit: Path, name: str, convert: Callable[[str], tuple[str, int]]) -> tuple[str, int]:
    """Write what ``convert`` makes of the unit's explanation.md beside it as ``name``; its path, and the count."""
    paths = UnitPaths(unit)
    if not paths.explanation.exists():
        raise FileNotFoundError(f"explanation.md: not found in {paths.root}")
    text, count = convert(read_text(paths.explanation, "explanation.md"))
    path = paths.root / name
    path.write_text(text, encoding="utf-8", newline="\n")
    return str(path), count


def _with_notice(md: str) -> tuple[str, int]:
    text, count = to_github(md)
    return NOTICE + text, count


def write_copy(unit: Path) -> dict:
    """Write the unit's explanation.github.md; ``{"path", "formulas"}``."""
    path, count = write_converted(unit, COPY_NAME, _with_notice)
    return {"path": path, "formulas": count}
