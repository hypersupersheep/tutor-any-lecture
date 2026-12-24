"""``note obsidian``: a copy of the note with its answers in callouts that Obsidian folds.

Obsidian takes an HTML block only up to the first empty line, so in its reading view the answer of a ``<details>``
stands open below the summary, and its live preview shows the formulas and tables of the answer as source. A folded
callout, ``> [!question]- Answer``, is right in both views. Other viewers do not know the ``-``, so the note itself
keeps ``<details>``, the form that the gate checks, and only this copy has callouts.
"""

from __future__ import annotations

import re
import sys
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from itertools import accumulate
from pathlib import Path

from .notecheck import marker_section_lines
from .notegithub import LEAD_RE, ItemList, Layout, without_code, write_converted
from .passages import DETAILS_TAG_RE

COPY_NAME = "explanation.obsidian.md"

_SUMMARY_RE = re.compile(r"\s*<summary(?:\s[^>\n]*)?>(.*?)</summary\s*>", re.IGNORECASE)
_ATTRIBUTE_VALUE_RE = re.compile(r"\"[^\"]*\"|'[^']*'")
_OPEN_RE = re.compile(r"\sopen(?=[\s=/>])", re.IGNORECASE)
_ELEMENT_TAG_RE = re.compile(r"<(?P<close>/?)(?!details[\s>])(?P<name>[a-z][a-z0-9-]*)(?:\s[^<>]*)?>", re.IGNORECASE)
_MARK_RE = re.compile(r"[^\s>]")  # in the lead of a line: a character of an item's mark
_NUMBER_RE = re.compile(r"\d+")


def _elements(shown: str) -> list[tuple[int, int]]:
    """Where each other HTML element that has a closing tag begins and ends."""
    opened: dict[str, list[int]] = defaultdict(list)
    spans = []
    for tag in _ELEMENT_TAG_RE.finditer(shown):
        name = tag["name"].lower()
        if not tag["close"]:
            opened[name].append(tag.start())
        elif opened[name]:
            spans.append((opened[name].pop(), tag.end()))
    return spans


def _behind_marks(line: str, quotes: int) -> str | None:
    """``line`` without the marks of ``quotes`` quotes; None when it has text and fewer marks."""
    m = re.match(rf"(?:\s*>){{{quotes}}}", line)
    if m is None:
        return None if line.replace(">", "").strip() else ""
    return line[m.end() :].removeprefix(" ") if quotes else line


def _dedented(line: str, width: int) -> str:
    """``line`` without the first ``width`` columns of its indentation, or without all of a shorter one."""
    column = 0
    for at, character in enumerate(line):
        if column >= width or character not in " \t":
            return " " * (column - width) + line[at:]
        column += 1 if character == " " else 4 - column % 4
    return ""


def _is_empty(line: str, quotes: int) -> bool:
    """Whether ``line`` ends a paragraph inside ``quotes`` quotes and opens no deeper one."""
    return not line.replace(">", "").strip() and line.count(">") <= quotes


@dataclass
class _Details:
    """A <details> that stands in no other: where its tags are, as line and column, and what stands before it."""

    begin: tuple[int, int]
    inside: tuple[int, int]
    end: tuple[int, int]
    behind: int  # the column behind its closing tag
    is_open: bool
    in_html: bool  # whether another element stands round it
    lead: str  # the marks of the quotes and items that its line begins with
    inner: list[int]  # the lines of the <details> in it

    def __post_init__(self) -> None:
        quote = self.lead[: self.lead.rfind(">") + 1]
        self.quotes = quote.count(">")
        self.quote = _MARK_RE.sub(" ", quote)  # what another line in the same quotes begins with
        indent = self.lead[len(quote) :].removeprefix(" ") if quote else self.lead
        self.width = len(indent.expandtabs(4))
        self.begins_line = self.begin[1] == len(self.lead)
        self.is_item = self.begins_line and _MARK_RE.search(indent) is not None  # whether an item begins with it
        self.keeps_lead = self.begins_line and _MARK_RE.search(self.lead) is not None  # or the quote round it does


def _find_details(lines: list[str]) -> tuple[list[_Details], list[int]]:
    """The <details> of ``lines`` in order, and the lines of those that nothing closes."""
    shown = without_code(lines)[1]
    starts = [0, *accumulate(len(line) + 1 for line in lines)]

    def place(position: int) -> tuple[int, int]:
        i = bisect_right(starts, position) - 1
        return i, position - starts[i]

    opened: list[re.Match] = []
    spans: list[tuple[re.Match, re.Match, list[int]]] = []  # both tags, and where those in it begin
    for tag in DETAILS_TAG_RE.finditer(shown):
        if not tag.group().startswith("</"):
            opened.append(tag)
        elif opened:
            begin = opened.pop()
            inner: list[int] = []
            while spans and spans[-1][0].start() > begin.start():
                within, _, deeper = spans.pop()
                inner += [within.start(), *deeper]
            spans.append((begin, tag, inner))
    elements = _elements(shown) if spans else []
    found = [_Details(place(begin.start()), place(begin.end()), place(end.start()), place(end.end())[1],
                      _OPEN_RE.search(_ATTRIBUTE_VALUE_RE.sub("", begin.group())) is not None,
                      any(a < begin.start() and end.end() < b for a, b in elements),
                      LEAD_RE.match(lines[place(begin.start())[0]]).group(),
                      [place(position)[0] for position in inner])
             for begin, end, inner in spans]
    return found, [place(tag.start())[0] for tag in opened]


def _frame(lines: list[str], found: list[_Details]) -> list[str]:
    """``lines`` with each <details> as a block of one line, so that its text and its tags, which as HTML would
    swallow the lines below them, change nothing about the lists round it."""
    frame = list(lines)
    for details in reversed(found):
        (i, column), last = details.begin, details.end[0]
        rest = frame[last][details.behind :]
        head = frame[i][:column] + ("# x" if details.begins_line else "x")
        if i == last:
            frame[i] = head + rest
        else:
            frame[last] = _MARK_RE.sub(" ", details.lead) + rest.lstrip() if rest.strip() else details.quote
            frame[i:last] = [head, *[details.quote] * (last - i - 1)]
    return frame


def _answer(lines: list[str], details: _Details) -> tuple[str, list[str], int] | None:
    """The words of the summary, the lines of the answer and the index of the first of them; None without a
    summary on one line at the beginning, when a <details> begins in the summary, or when a line of the answer
    leaves the quote round it."""
    (first, inside), (last, stop) = details.inside, details.end
    whole = [*lines[first:last], lines[last][:stop]]
    content = [whole[0][inside:]]
    for line in whole[1:]:
        text = _behind_marks(line, details.quotes)
        if text is None:
            return None
        content.append(_dedented(text, details.width))
    summary = _SUMMARY_RE.match(without_code(content)[1])
    if summary is None or DETAILS_TAG_RE.search(summary[1]):
        return None
    text = "\n".join(content)
    offset = first + text.count("\n", 0, summary.end())
    content = text[summary.end() :].rstrip().split("\n")
    content[0] = content[0].lstrip()
    while content and not content[0].strip():
        del content[0]
        offset += 1
    return text[slice(*summary.span(1))].strip(), content, offset


def _goes_on_below(items: ItemList, layout: Layout, frame: list[str], at: dict[int, _Details]) -> bool:
    """Whether an item of the list goes on below a <details> in it, with a text or a list of its own. A callout at
    the margin ends the item: deep text below it would become code, an item of the inner list one of the outer, and
    a number right below a text is no item at all. The same holds below an item whose new number is wider."""
    first = items.items[0][2]
    is_wider = {i: number is not None and len(str(first + k)) > len(str(number))
                for k, (i, _, number) in enumerate(items.items)}
    is_cut = False
    for i in range(items.items[0][0], len(frame)):
        if items not in layout.lines[i].lists or not frame[i].strip(" \t>"):
            continue
        details = at.get(i)
        if i in is_wider:
            is_cut = is_wider[i]
        elif is_cut and not (details and details.begins_line and not details.is_item):
            return True
        if details and details.quotes == items.quotes and not details.is_item:
            is_cut = True
    return False


def _write_numbers(items: ItemList, lines: list[str], out: list[list[str]]) -> None:
    """Writes the numbers that a reader sees into the items of a list that callouts interrupt: what stands below one
    is a list of its own, which begins with the number that is written there."""
    first = items.items[0][2]
    for k, (i, column, number) in enumerate(items.items):
        if number is not None and number != first + k:
            at = next(at for at in range(len(lines[i])) if len(lines[i][:at].expandtabs(4)) >= column)
            line = out[i][0]
            out[i][0] = line[:at] + str(first + k) + line[_NUMBER_RE.match(line, at).end() :]


class _Folder:
    """Makes callouts of the <details> of a text, and of the text inside each.

    ``unread`` gains the line numbers of the <details> that stay, from 0.
    """

    def __init__(self, errata: set[int]) -> None:
        self.errata = errata
        self.unread: list[int] = []
        self.folded = 0

    def fold(self, lines: list[str], numbers: list[int]) -> list[str]:
        """``lines`` with callouts; ``numbers`` holds the number of each in the note."""
        found, unclosed = _find_details(lines)
        self.unread += [numbers[i] for i in unclosed]
        if not found:
            return lines
        frame = _frame(lines, found)
        layout = Layout("\n".join(frame))
        answers = []
        for details in found:
            i = details.begin[0]
            answer = _answer(lines, details)
            if answer is None or details.in_html or layout.lines[i].in_table and not details.begins_line:
                self.unread += [numbers[at] for at in (i, *details.inner)]  # those in it stay with it
            else:
                answers.append((details, answer))

        # A callout stands in its list item when it is all of the item, or when an item of the list goes on below one.
        at = {details.begin[0]: details for details, _ in answers}
        lists = {i: next((known for known in layout.lines[i].lists if known.quotes == details.quotes), None)
                 for i, details in at.items()}
        kept = {known for known in set(lists.values()) - {None} if _goes_on_below(known, layout, frame, at)}

        # What each line becomes. From the last <details> to the first, so that what stands before one is unchanged.
        out = [[line] for line in lines]
        for details, (title, content, offset) in reversed(answers):
            i, column = details.begin
            last = details.end[0]
            kind = "info" if numbers[i] in self.errata else "question"
            callout = [f"> [!{kind}]{'+' if details.is_open else '-'} {title}".rstrip()]
            callout += [f"> {line}" if line else ">" for line in self.fold(content, numbers[offset:])]
            self.folded += 1

            under = details.quote + " " if details.quote else ""
            if details.is_item:
                under += " " * details.width
            elif lists[i] in kept:
                under = layout.lines[i].under
            head = details.lead if details.keeps_lead else under
            block = [head + callout[0], *(under + line for line in callout[1:])]
            if not details.begins_line:
                block = [lines[i][:column].rstrip(), details.quote, *block]
            elif not details.keeps_lead and i and not _is_empty(lines[i - 1], details.quotes):
                block = [details.quote, *block]
            rest, below = out[last][0][details.behind :].strip(), out[last][1:]
            following = next((lines_of[0] for lines_of in out[last + 1 :] if lines_of), "")
            if rest:
                block += [details.quote, under + rest]
            elif not below and not _is_empty(following, details.quotes):
                block.append(details.quote)
            out[i : last + 1] = [[*block, *below], *([] for _ in range(i, last))]

        for known in set(lists.values()) - kept - {None}:
            if any(lists[i] is known and not details.is_item and i < known.items[-1][0] for i, details in at.items()):
                _write_numbers(known, lines, out)
        return [line for lines_of in out for line in lines_of]


def _converted(md: str) -> tuple[str, _Folder]:
    lines = md.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    folder = _Folder(marker_section_lines(lines, ("errata",)))
    return "\n".join(folder.fold(lines, list(range(len(lines))))), folder


def to_obsidian(md: str) -> tuple[str, int]:
    """``md`` with each <details> as a folded callout, and how many there are.

    A callout stands at the margin, behind the marks of the quotes round it. It stays in its list item when it is
    all of the item, and so do all callouts of a list with an item that goes on below one.
    """
    text, folder = _converted(md)
    return text, folder.folded


def write_copy(unit: Path) -> dict:
    """Write the unit's explanation.obsidian.md; ``{"path", "folded"}``. One line on stderr for each <details> that
    stays as it is."""

    def convert(md: str) -> tuple[str, int]:
        text, folder = _converted(md)
        for i in sorted(folder.unread):
            print(f"warning: explanation.md: line {i + 1}: this <details> stays as it is, which Obsidian does not fold: "
                  "close it, begin it with <summary>…</summary> on one line, keep it out of tables, of other HTML and "
                  "of a <details> that stays, and in a quote begin each of its lines with >",
                  file=sys.stderr)
        return text, folder.folded

    path, folded = write_converted(unit, COPY_NAME, convert)
    return {"path": path, "folded": folded}
