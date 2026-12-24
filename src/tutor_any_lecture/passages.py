"""explanation.md cut into the pieces that a citation or the tutor's mark covers.

``cut(md, marked)`` reads the note once and gives its blocks, passages and places, by line. A
passage is a paragraph with what it introduces: display formulas, blockquotes, lists, tables and
code. A place is what one citation stands in: a paragraph, a box, a list item, a table row, a
blockquote, a heading or a caption. Every number of a line is an index, from 0. Pure functions,
standard library only; ``notecheck`` and ``verify`` import this module.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace

from .citations import GROUP_RE, Citation, parse
from .notepictures import PICTURE_HOLD, hold_pictures, picture_blocks
from .textstats import HTML_COMMENT_RE, HTML_TAG_RE, INLINE_CODE_RE, MARK_RE, fenced_lines, hide_escaped_dollars, mask_math

HEADING_RE = re.compile(r"^#{1,6} ")
CALLOUT_START_RE = re.compile(r"^\s*>\s*\[!")
CALLOUT_TAG_RE = re.compile(r"\[!([A-Za-z]+)\][+-]?")
BLOCKQUOTE_PREFIX_RE = re.compile(r"^(\s*>)+")
LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)]) ")
TOC_OBSIDIAN_RE = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+\[\[#([^\]|]*)")
TOC_MARKDOWN_RE = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+\[[^\]]*\]\(#([^)]*)\)")
DETAILS_TAG_RE = re.compile(r"<details(?:\s[^>]*)?>|</details\s*>", re.IGNORECASE)
_DETAILS_LINE_RE = re.compile(r"\s*</?(?:details|summary)(?=[\s>])", re.IGNORECASE)
_SUMMARY_RE = re.compile(r"<summary(?:\s[^>]*)?>.*?</summary\s*>", re.IGNORECASE)
_TABLE_LINE_RE = re.compile(r"^\s{0,3}\|")
_TABLE_RULE_RE = re.compile(r"^\s*\|[\s|:-]*-[\s|:-]*$")
_RULE_RE = re.compile(r"^ {0,3}(?:-{3,}|\*{3,}|_{3,})\s*$")
# What may stand round a citation that is alone on its line: marks of italics and bold, spaces, closing punctuation.
_ROUND_A_CITATION_RE = re.compile(r"""[*_\s.,;:!?…。，、；：！？)\]}）】》」』"'”’]+""")
WORD_CHARACTER_RE = re.compile(r"[^\W_]")

# The blocks that a paragraph introduces, or that stand on their own.
INTRODUCED = ("formula", "quote", "list", "table", "code")
# The view of a note holds each inline code span as one character from here on (plane 15, private use): no
# letter, no digit, no mark of any kind.
_CODE_HOLD = 0xF0000
CODE_HOLD_RE = re.compile("[\U000F0000-\U000FFFFD]")
# A character of the note itself from there on, which slides with an icon font bring along, is U+FFFD in the view.
_CODE_OR_ICON_RE = re.compile(f"{INLINE_CODE_RE.pattern}|(?P<icon>[\U000F0000-\U0010FFFF])")


@dataclass(frozen=True)
class Block:
    """A run of lines from ``start`` up to ``end``: a text (one paragraph), one of ``INTRODUCED``, or what ends a
    passage: a heading, box, picture (its caption is the last line), rule, marker section or ``<details>`` line.
    The words behind the tags of a ``<details>`` line are a text that begins on the same line."""

    kind: str
    start: int
    end: int
    details: int = 0  # the number of the outermost <details> it stands in, or 0
    inner: tuple[Block, ...] = ()  # of a box: what stands in it
    has_caption: bool = False


@dataclass(frozen=True)
class Place:
    """What one citation stands in, and the lines of the passage round it (its own lines outside passages)."""

    kind: str  # "paragraph", "box", "list item", "table row", "blockquote", "heading" or "caption"
    start: int
    end: int
    passage: tuple[int, int]


@dataclass(frozen=True)
class Group:
    """A citation group: where it stands and what it cites."""

    line: int
    start: int
    end: int
    citations: list[Citation]


def groups_in(text: str) -> list[tuple[int, int, list[Citation]]]:
    """(start, end, citations) of each citation group of ``text``."""
    return [(m.start(), m.end(), cited) for m in GROUP_RE.finditer(text) if (cited := parse(m.group()))]


def is_toc_line(line: str) -> bool:
    return bool(TOC_OBSIDIAN_RE.match(line) or TOC_MARKDOWN_RE.match(line))


def _only_cites(text: str) -> bool:
    """Whether ``text`` is nothing but citations, and at least one."""
    groups = groups_in(text)
    for start, end, _ in reversed(groups):
        text = text[:start] + text[end:]
    return bool(groups) and not _ROUND_A_CITATION_RE.sub("", text)


# ---------------------------------------------------------------- blocks


def _formula(lines: list[str], i: int, stop: set[int]) -> tuple[int, bool] | None:
    """The index after the ``$$…$$`` that opens line ``i``, and whether nothing but citations and marks follows it."""
    text = hide_escaped_dollars(lines[i].strip(), "  ")
    if not text.startswith("$$"):
        return None
    j, text = i, text[2:]
    while "$$" not in text:
        j += 1
        if j == len(lines) or j in stop or HEADING_RE.match(lines[j]):
            return None
        text = hide_escaped_dollars(lines[j], "  ")
    rest = MARK_RE.sub("", text.partition("$$")[2])
    return j + 1, _only_cites(rest) or not _ROUND_A_CITATION_RE.sub("", rest)


class _Cutter:
    """Cuts ``lines`` (the view of a note, or of the inside of a box) into blocks."""

    def __init__(self, lines: list[str], fenced: list[bool], marked: set[int], pictures: dict[int, int | None]) -> None:
        self.lines, self.fenced, self.marked, self.pictures = lines, fenced, marked, pictures
        self.stop = marked | {i for i, is_code in enumerate(fenced) if is_code}
        self.blocks: list[Block] = []
        self.open_details = self.details_seen = 0

    def cut(self) -> list[Block]:
        i = 0
        while i < len(self.lines):
            i = i + 1 if self._is_blank(i) else self._next(i)
        return self.blocks

    def _is_blank(self, i: int) -> bool:
        return i not in self.stop and not self.lines[i].strip()

    def _add(self, kind: str, start: int, end: int, **more) -> int:
        self.blocks.append(Block(kind, start, end, self.details_seen if self.open_details else 0, **more))
        return end

    def _run(self, i: int, belongs) -> int:
        while i < len(self.lines) and belongs(i):
            i += 1
        return i

    def _kind(self, i: int) -> str:
        """What begins at line ``i``, which is not blank."""
        line = self.lines[i]
        if i in self.marked:
            return "marker"
        if self.fenced[i]:
            return "code"
        if i in self.pictures:
            return "picture"
        if HEADING_RE.match(line):
            return "heading"
        if line.lstrip().startswith(">"):
            return "box" if CALLOUT_START_RE.match(line) else "quote"
        if _DETAILS_LINE_RE.match(line):
            return "details"
        if (formula := _formula(self.lines, i, self.stop)) and formula[1]:
            return "formula"
        if _TABLE_LINE_RE.match(line):
            return "table"
        if _RULE_RE.match(line):
            return "rule"
        return "list" if LIST_ITEM_RE.match(line) else "text"

    def _next(self, i: int) -> int:
        kind = self._kind(i)
        if kind == "marker":
            return self._add(kind, i, self._run(i, lambda j: j in self.marked))
        if kind == "code":
            return self._add(kind, i, self._run(i, lambda j: j not in self.marked and self.fenced[j]))
        if kind == "picture":
            caption = self.pictures[i]
            return self._add(kind, i, (i if caption is None else caption) + 1, has_caption=caption is not None)
        if kind == "heading":
            return self._add(kind, i, i + 1)
        if kind == "rule":
            return self._add(kind, i, i + 1)
        if kind in ("box", "quote"):
            end = self._run(i, lambda j: j not in self.stop and self.lines[j].lstrip().startswith(">"))
            return self._add(kind, i, end, inner=self._inside(i, end) if kind == "box" else ())
        if kind == "formula":
            return self._add(kind, i, _formula(self.lines, i, self.stop)[0])
        if kind == "table":
            return self._add(kind, i, self._run(i, lambda j: not self._is_blank(j) and self._kind(j) == "table"))
        if kind == "details":
            return self._details_line(i)
        return self._list(i) if kind == "list" else self._text(i)

    def _inside(self, start: int, end: int) -> tuple[Block, ...]:
        """The blocks in a box, with the line numbers of the note."""
        inside = [BLOCKQUOTE_PREFIX_RE.sub("", line) for line in self.lines[start:end]]
        inside[0] = CALLOUT_TAG_RE.sub("", inside[0], count=1)
        inside = [line.removeprefix(" ") for line in inside]
        blank = [""] * start
        return tuple(_Cutter(blank + inside, [False] * end, set(), {}).cut())

    def _details_line(self, i: int) -> int:
        """A line that begins with a <details> or <summary> tag ends the passage. What follows its tags on the line
        is a text, which goes on over the next lines when no </details> stands in between."""
        line = self.lines[i]
        before = self.open_details
        self._follow_details(i, i + 1)
        after = self.open_details
        self.open_details = max(before, after, 1)  # the line's own words stand inside
        if not before and not after and DETAILS_TAG_RE.search(line):
            self.details_seen += 1  # it opens and closes on this line
        self._add("details", i, i + 1)
        if not HTML_TAG_RE.sub("", _SUMMARY_RE.sub("", line)).strip():
            self.open_details = after
            return i + 1
        end = self._end_of_text(i + 1) if after else i + 1
        self._add("text", i, end)
        self.open_details = after
        self._follow_details(i + 1, end)
        if not self.open_details:
            self._add("details", end, end)  # closed behind the text: nothing after it belongs to it
        return end

    @staticmethod
    def _depth_after(line: str, depth: int) -> int:
        for m in DETAILS_TAG_RE.finditer(line):
            depth = max(0, depth - 1) if m.group().startswith("</") else depth + 1
        return depth

    def _follow_details(self, start: int, end: int) -> None:
        """Keeps count of the <details> tags in these lines."""
        for line in self.lines[start:end]:
            depth = self._depth_after(line, self.open_details)
            if depth and not self.open_details:
                self.details_seen += 1
            self.open_details = depth

    def _list(self, i: int) -> int:
        """A list goes on over its indented lines, and over empty lines when one of its own lines follows them."""
        end = j = i + 1
        while j < len(self.lines):
            if self._is_blank(j):
                j += 1
                continue
            kind = self._kind(j)
            is_indented = self.lines[j][:1] in (" ", "\t") and kind in ("text", "formula", "table", "rule")
            if kind != "list" and not is_indented:
                break
            end = j = _formula(self.lines, j, self.stop)[0] if kind == "formula" else j + 1
        self._add("list", i, end)
        self._follow_details(i, end)
        return end

    def _end_of_text(self, end: int) -> int:
        while end < len(self.lines) and not self._is_blank(end) and self._kind(end) == "text":
            formula = _formula(self.lines, end, self.stop)
            end = formula[0] if formula else end + 1
        return end

    def _text(self, i: int) -> int:
        end = self._end_of_text(i)
        self._add("text", i, end)
        self._follow_details(i, end)
        return end


def _passages(blocks: Iterable[Block]) -> list[list[Block]]:
    """Each text with the introduced blocks after it, and a text right after such a block with them; an introduced
    block without a text before it begins a passage of its own."""
    passages: list[list[Block]] = []
    is_open = False
    for block in blocks:
        if block.kind != "text" and block.kind not in INTRODUCED:
            is_open = False
            continue
        if is_open and not (block.kind == "text" and passages[-1][-1].kind == "text"):
            passages[-1].append(block)
        else:
            passages.append([block])
        is_open = True
    return passages


# ---------------------------------------------------------------- the note


@dataclass
class CutNote:
    """A note in blocks. ``lines`` is its view, line for line: no fenced code, no HTML comment, each picture held
    as in ``hold_pictures``, each inline code span as one character that ``restore`` turns back."""

    raw: list[str]
    lines: list[str]
    marked: set[int]  # the lines of the marker sections
    blocks: list[Block]
    code_spans: list[str]
    passages: list[list[Block]] = field(init=False)
    body: int = field(init=False)  # the line of the first H2; 0 in a note without one, which is all body

    def __post_init__(self) -> None:
        self.passages = _passages(self.blocks)
        self.body = next((b.start for b in self.blocks if b.kind == "heading" and self.lines[b.start].startswith("## ")), 0)

    def restore(self, text: str) -> str:
        return CODE_HOLD_RE.sub(lambda m: self.code_spans[ord(m.group()) - _CODE_HOLD], text)

    def text(self, start: int, end: int) -> str:
        return "\n".join(self.lines[start:end])

    def written(self, start: int, end: int) -> str:
        """The words of these lines as the author wrote them, on one line, without quote marks and a box's type."""
        text = " ".join(BLOCKQUOTE_PREFIX_RE.sub("", line).strip() for line in self.raw[start:end])
        return (CALLOUT_TAG_RE.sub("", text, count=1) if CALLOUT_START_RE.match(self.raw[start]) else text).strip()

    # ---- what the lines are

    def in_short(self) -> set[int]:
        """The lines of the head's paragraphs that cite: the summary."""
        return {i for b in self.blocks if b.kind == "text" and b.start < self.body and groups_in(self.text(b.start, b.end))
                for i in range(b.start, b.end)}

    def prose_lines(self) -> list[int]:
        """The lines that count as the note's own prose: the H1, In short, and the body without its marker
        sections, pictures, contents lines and code."""
        summary = self.in_short()
        left_out = {i for b in self.blocks if b.kind in ("marker", "picture", "code") for i in range(b.start, b.end)}
        return [i for i, line in enumerate(self.lines)
                if i not in left_out and line.strip() and not is_toc_line(line)
                and (i >= self.body or i in summary or line.startswith("# "))]

    def only_cites(self, block: Block) -> bool:
        """Whether ``block`` is a text of nothing but citations."""
        return block.kind == "text" and _only_cites(self.text(block.start, block.end))

    def bare_lines(self) -> set[int]:
        """The lines of the texts that are nothing but citations. Right after an introduced block such a text is
        that block's citation, and no bare line."""
        first = [passage[0] for passage in self.passages if self.only_cites(passage[0])]
        return {i for b in first for i in range(b.start, b.end)}

    def paragraphs(self) -> list[Place]:
        """Every run of texts and display formulas without an empty line between them."""
        out: list[Place] = []
        for passage in self.passages:
            whole = (passage[0].start, passage[-1].end)
            run: list[Block] = []
            for block in [*passage, None]:
                if block is not None and block.kind in ("text", "formula") and (not run or run[-1].end == block.start):
                    run.append(block)
                    continue
                if run:
                    out.append(Place("paragraph", run[0].start, run[-1].end, whole))
                run = [block] if block is not None and block.kind in ("text", "formula") else []
        return out

    def places(self) -> list[Place]:
        """Every place of the note outside the marker sections, in order; contents lines are none."""
        out = self.paragraphs()
        for passage in self.passages:
            whole = (passage[0].start, passage[-1].end)
            for block in passage:
                if block.kind == "quote":
                    out.append(Place("blockquote", block.start, block.end, whole))
                elif block.kind == "table":
                    out += [Place("table row", i, i + 1, whole) for i in range(block.start, block.end)
                            if not _TABLE_RULE_RE.match(self.lines[i])]
                elif block.kind == "list":
                    heads = [i for i in range(block.start, block.end) if LIST_ITEM_RE.match(self.lines[i])]
                    out += [Place("list item", a, b, whole) for a, b in zip(heads, [*heads[1:], block.end])
                            if not is_toc_line(self.lines[a])]
        texts = {block.start for block in self.blocks if block.kind == "text"}
        for block in self.blocks:
            if block.kind == "details" and block.start < block.end and block.start not in texts:  # the words of its <summary>
                out.append(Place("paragraph", block.start, block.end, (block.start, block.end)))
            elif block.kind in ("heading", "box"):
                out.append(Place(block.kind, block.start, block.end, (block.start, block.end)))
            elif block.has_caption:
                out.append(Place("caption", block.end - 1, block.end, (block.end - 1, block.end)))
        return sorted(out, key=lambda place: place.start)

    # ---- what a citation covers

    def groups(self, start: int, end: int) -> list[Group]:
        """The citation groups of these lines, in order."""
        return [Group(i, a, b, cited) for i in range(start, end) for a, b, cited in groups_in(self.lines[i])]

    def cited_by(self, place: Place, start: tuple[int, int], end: tuple[int, int]) -> list[Group]:
        """The groups that the words of ``place`` from ``start`` to ``end``, each a (line, position), are held against.

        The first group after them in the place, else the last one before them; for a blockquote, which is one
        quotation, all it has. In a place without one: the last of its passage before the place and the first
        after it, and for a blockquote whose passage has none, those of the next line with text.
        """
        own = self.groups(place.start, place.end)
        if own and place.kind != "blockquote":
            after = [g for g in own if (g.line, g.start) >= end]
            return after[:1] or [g for g in own if (g.line, g.end) <= start][-1:]
        near = own or self.groups(place.passage[0], place.start)[-1:] + self.groups(place.end, place.passage[1])[:1]
        return near or (self._cited_below(place) if place.kind == "blockquote" else [])

    def _cited_below(self, place: Place) -> list[Group]:
        """The groups of the first line with text below ``place``, pictures and marker sections passed over."""
        passed = {i for b in self.blocks if b.kind in ("marker", "picture") for i in range(b.start, b.end)}
        below = next((i for i in range(place.end, len(self.lines)) if i not in passed and self.lines[i].strip()), None)
        return [] if below is None else self.groups(below, below + 1)

    def page_named(self, line: int, start: int) -> list[Citation]:
        """The slides of the last group before this point that names one, in the same H2 section and outside its
        marker sections."""
        first = next((i for i in range(line, -1, -1) if i not in self.marked and self.lines[i].startswith(("# ", "## "))), 0)
        for group in reversed(self.groups(first, line + 1)):
            slides = [c for c in group.citations if c.kind == "slide"]
            if slides and group.line not in self.marked and (group.line, group.end) <= (line, start):
                return slides
        return []

    def citations_of(self, place: Place, start: tuple[int, int], end: tuple[int, int]) -> list[Citation]:
        """What the words from ``start`` to ``end``, each a (line, position), cite (``cited_by``). When that names no
        slide, the page that the section named last (``page_named``) comes after it, each slide as a group of its own."""
        cited = [c for group in self.cited_by(place, start, end) for c in group.citations]
        if not cited or any(c.kind == "slide" for c in cited):
            return cited
        return cited + [replace(c, raw=f"(slides {c.start}–{c.end})" if c.end else f"(slide {c.start})")
                        for c in self.page_named(*start)]

    def after_last_citation(self, blocks: Sequence[Block]) -> tuple[bool, bool, list[str]]:
        """Of a passage or the inside of a box: whether it cites, whether it has a mark, and the texts after the
        last of these, their formulas masked."""
        return _Run(list(blocks), self.lines).after_last()

    # ---- what the tutor's mark covers

    def tutor_spans(self) -> dict[int, list[tuple[int, int]]]:
        """For each line, the spans (start, end) that a mark covers."""
        spans: dict[int, list[tuple[int, int]]] = {}
        details: dict[int, list[Block]] = {}
        wholes: list[list[Block]] = []
        for passage in self.passages:
            if passage[0].details:
                details.setdefault(passage[0].details, []).extend(passage)
            else:
                wholes.append(passage)
        wholes += [*details.values(), *(list(b.inner) for b in self.blocks if b.kind == "box" and b.inner)]
        for whole in wholes:
            for line, start, end in _Run(whole, self.lines).marked_spans():
                spans.setdefault(line, []).append((start, end))
        return spans

    def without_tutor_words(self) -> list[str]:
        """``lines`` with spaces in place of what a mark covers."""
        lines = list(self.lines)
        for i, spans in self.tutor_spans().items():
            for start, end in spans:
                lines[i] = lines[i][:start] + " " * (end - start) + lines[i][end:]
        return lines


class _Run:
    """The lines of ``blocks`` as one text, formulas masked so that nothing in them is a citation or a mark."""

    def __init__(self, blocks: list[Block], lines: list[str]) -> None:
        self.blocks, self.lines = blocks, lines
        self.numbers = [i for block in blocks for i in range(block.start, block.end)]
        self.starts: list[int] = []  # where each of the lines begins in the text
        size = 0
        for i in self.numbers:
            self.starts.append(size)
            size += len(lines[i]) + 1
        self.text = mask_math("\n".join(lines[i] for i in self.numbers))
        self.bounds: list[tuple[int, int]] = []  # of each block
        k = 0
        for block in blocks:
            n = block.end - block.start
            self.bounds.append((self.starts[k], self.starts[k + n] if k + n < len(self.starts) else size))
            k += n
        # Each citation and each mark: (start, end, whether it is a mark).
        self.events = sorted([(a, b, False) for a, b, _ in groups_in(self.text)]
                             + [(m.start(), m.end(), True) for m in MARK_RE.finditer(self.text)])

    def marked_spans(self) -> list[tuple[int, int, int]]:
        """(line, start, end) of what the marks cover.

        A mark covers everything back to the citation or the mark before it, or to the start, but no introduced
        block that follows directly on a citation: of such a block a mark in it covers its own list item or table
        row. An introduced block with neither is covered when the last of them before it is a mark.
        """
        covered: list[tuple[int, int]] = []
        before, is_cited = 0, False
        for start, end, is_mark in self.events:
            if is_mark:
                covered += self._back_from(start, end, before, is_cited)
            before, is_cited = end, not is_mark
        for k, (block, (a, b)) in enumerate(zip(self.blocks, self.bounds)):
            if block.kind == "text" or any(a <= start < b for start, _, _ in self.events):
                continue
            earlier = [is_mark for _, end, is_mark in self.events if end <= a]
            if earlier and earlier[-1] and not self._is_citation(k + 1):
                covered.append((a, b))
        return [(i, max(a - s, 0), min(b - s, len(self.lines[i])))
                for a, b in covered for i, s in zip(self.numbers, self.starts) if a < s + len(self.lines[i]) and b > s]

    def _is_citation(self, k: int) -> bool:
        """Whether block ``k`` is the citation below an introduced block."""
        return k < len(self.blocks) and self.blocks[k].kind == "text" and _only_cites(self.text[slice(*self.bounds[k])])

    def _back_from(self, start: int, end: int, before: int, is_cited: bool) -> list[tuple[int, int]]:
        """What the mark at ``start`` covers, back to ``before``, where a citation ends when ``is_cited``."""
        spans = []
        is_direct = is_cited  # nothing but the citation stands before the next block
        for block, (a, b) in zip(self.blocks, self.bounds):
            low, high = max(a, before), min(b, end)
            if low >= high:
                continue
            if block.kind == "text" or not is_direct:
                spans.append((low, high))
                is_direct = is_direct and not WORD_CHARACTER_RE.search(self.text[low : min(b, start)])
            elif start < b:
                own = [s for i, s in zip(self.numbers, self.starts)
                       if low <= s <= start and (block.kind != "list" or LIST_ITEM_RE.match(self.lines[i]))]
                spans.append((own[-1] if own else low, high))
        return spans

    def after_last(self) -> tuple[bool, bool, list[str]]:
        """Whether a citation stands in the text, whether a mark does, and what the paragraphs say after the last one."""
        last = self.events[-1][1] if self.events else 0
        rest = [self.text[max(a, last) : b] for block, (a, b) in zip(self.blocks, self.bounds)
                if block.kind == "text" and b > last]
        return any(not is_mark for _, _, is_mark in self.events), any(is_mark for _, _, is_mark in self.events), rest


def _comment_out(m: re.Match) -> str:
    return "\n" * m.group().count("\n")


def cut(md: str, marked: set[int]) -> CutNote:
    """The note ``md`` in blocks; ``marked`` holds the indexes of the lines of its marker sections."""
    spans: list[str] = []

    def hold(m: re.Match) -> str:
        if m["icon"]:
            return "\ufffd"
        spans.append(m.group())
        return chr(_CODE_HOLD + len(spans) - 1)

    raw = md.split("\n")
    held = hold_pictures(md).split("\n")
    fenced = fenced_lines(raw)
    in_quote = _fenced_in_quotes(raw, fenced)
    view = [line[: line.index(">") + 1] if quoted else "" if is_code else _CODE_OR_ICON_RE.sub(hold, line)
            for line, is_code, quoted in zip(held, fenced, in_quote)]
    lines = HTML_COMMENT_RE.sub(_comment_out, "\n".join(view)).split("\n")
    pictures = {block.picture: block.caption for block in picture_blocks(md)}
    return CutNote(raw, lines, marked, _Cutter(lines, fenced, marked, pictures).cut(), spans)


def _fenced_in_quotes(raw: list[str], fenced: list[bool]) -> list[bool]:
    """For each line, whether it is code in a fence inside a blockquote or a box."""
    out = [False] * len(raw)
    i = 0
    while i < len(raw):
        end = i
        while end < len(raw) and not fenced[end] and raw[end].lstrip().startswith(">"):
            end += 1
        if end > i:
            out[i:end] = fenced_lines([BLOCKQUOTE_PREFIX_RE.sub("", line) for line in raw[i:end]])
        i = max(end, i + 1)
    return out


def shows_only_pictures(text: str) -> bool:
    """Whether the lines of a blockquote hold nothing but pictures and citations: they quote nothing."""
    text = "\n".join(BLOCKQUOTE_PREFIX_RE.sub("", line) for line in text.split("\n"))
    for start, end, _ in reversed(groups_in(text)):
        text = text[:start] + text[end:]
    return PICTURE_HOLD in text and not text.replace(PICTURE_HOLD, "").strip()
