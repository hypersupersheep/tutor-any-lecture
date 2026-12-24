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
from .notegithub import LEAD_RE, Item, ItemList, Layout, without_code, write_converted
from .passages import DETAILS_TAG_RE

COPY_NAME = "explanation.obsidian.md"

_SUMMARY_RE = re.compile(r"\s*<summary(?:\s[^>\n]*)?>(.*?)</summary\s*>", re.IGNORECASE)
_ATTRIBUTE_VALUE_RE = re.compile(r"\"[^\"]*\"|'[^']*'")
_OPEN_RE = re.compile(r"\sopen(?=[\s=/>])", re.IGNORECASE)
_ELEMENT_TAG_RE = re.compile(r"<(?P<close>/?)(?!details[\s>])(?P<name>[a-z][a-z0-9-]*)(?:\s[^<>]*)?>", re.IGNORECASE)
_MARK_RE = re.compile(r"[^\s>]")  # in the lead of a line: a character of an item's mark
_ITEM_MARK_RE = re.compile(r"(?P<number>\d+)(?P<end>[.)])|[-*+]")  # there: the mark of an item
_NUMBER_RE = re.compile(r"\d+")
# Up to the place of a backslash in a title that begins like an item, a heading or a quote.
_LIKE_A_BLOCK_RE = re.compile(r"[0-9]{1,9}(?=[.)](?:\s|$))|(?=(?:[-+*]|#{1,6})(?:\s|$)|>)")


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


def _moved(line: str, quotes: int, begin: int, end: int, width: int) -> str:
    """``line`` with ``width`` columns of indentation, behind the marks of ``quotes`` quotes, in place of those from
    ``begin`` to ``end``."""
    m = re.match(rf"(?:\s*>){{{quotes}}}{' ?' if quotes else ''}", line)
    if m is None:
        return line
    text = line[m.end() :].lstrip(" \t")
    indent = len(line[m.end() : len(line) - len(text)].expandtabs(4))
    if indent <= begin:
        return line
    return m.group() + " " * (indent - end + begin + width if indent >= end else min(indent, begin + width)) + text


def _is_empty(line: str, quotes: int) -> bool:
    """Whether ``line`` ends a paragraph inside ``quotes`` quotes and opens no deeper one."""
    return not line.replace(">", "").strip() and line.count(">") <= quotes


def _width(lead: str) -> int:
    """How many columns the lead of a line has behind the last mark of a quote."""
    quote = lead.rfind(">") + 1
    return len((lead[quote:].removeprefix(" ") if quote else lead).expandtabs(4))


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
        self.width = _width(self.lead)
        self.begins_line = self.begin[1] == len(self.lead)
        self.is_item = self.begins_line and _MARK_RE.search(self.lead) is not None  # whether an item begins with it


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


def _as_title(words: str) -> str:
    """``words`` as the title of a callout. Obsidian reads it as Markdown, and would make a list of "1. Why?"."""
    m = _LIKE_A_BLOCK_RE.match(words)
    return f"{words[: m.end()]}\\{words[m.end() :]}" if m else words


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
    return _as_title(text[slice(*summary.span(1))].strip()), content, offset


def _with_number(line: str, column: int, number: int) -> str:
    """``line`` with ``number`` as that of the item whose mark begins at ``column``."""
    at = next(at for at in range(len(line)) if len(line[:at].expandtabs(4)) >= column)
    return line[:at] + str(number) + line[_NUMBER_RE.match(line, at).end() :]


def _behind_quotes(line: str, item: Item, quotes: int) -> tuple[str, int, int]:
    """What another line in the ``quotes`` quotes round ``item`` begins with, and where, behind it, the mark and the
    text of the item begin."""
    lead = LEAD_RE.match(line).group().expandtabs(4)
    behind = 0
    for _ in range(quotes):
        behind = lead.index(">", behind) + 1
    quote = _MARK_RE.sub(" ", lead[:behind])
    behind += bool(quotes) and lead[behind : behind + 1] == " "
    return quote, item.column - behind, item.inside - behind


def _item_end(items: ItemList, k: int, layout: Layout) -> int:
    """The line behind the last one of item ``k``."""
    if k + 1 < len(items.items):
        return items.items[k + 1].line
    return 1 + max(i for i, line in enumerate(layout.lines) if items in line.lists)


def _joins_next(items: ItemList, k: int, layout: Layout, frame: list[str], whole: dict[int, _Details]) -> bool:
    """Whether the text of item ``k``, without the item round it, ends with a list that the item below would go on with.
    ``whole`` holds the <details> that take the place of their item."""
    end = _item_end(items, k, layout)
    texts = [i for i, line in enumerate(frame) if line.strip(" \t>")]
    last, below = max(i for i in texts if i < end), next((i for i in texts if i >= end), None)
    if below is None or below in whole:
        return False
    lists = layout.lines[last].lists
    depth = lists.index(items)
    inner = next((known for known in lists[depth + 1 :] if known.items[-1].line not in whole), None)
    begun = [any(item.line == below for item in known.items) for known in layout.lines[below].lists]
    if inner is None or True not in begun or begun.index(True) != depth:
        return False
    follower = layout.lines[below].lists[depth]
    return (inner.mark, inner.quotes) == (follower.mark, follower.quotes)


def _without_items(lines: list[str], numbers: list[int], layout: Layout, frame: list[str],
                   whole: dict[int, _Details]) -> tuple[list[str], list[int], dict[int, str]]:
    """``lines`` with each <details> of ``whole``, by line, in the place of the item that it begins; their ``numbers``;
    and by line what the title of each begins with, the number of its item.

    What else the item holds moves to the left with it. The items that stay get the numbers that a reader sees,
    because each part of the list is now one of its own. An item stays, with its <details>, when its text ends with a
    list that the item below it would join.
    """
    whole = dict(whole)
    begun = {i: [(known, k) for known in layout.lines[i].lists for k, item in enumerate(known.items) if item.line == i]
             for i in whole}
    for i in sorted(whole, reverse=True):
        if any(_joins_next(known, k, layout, frame, whole) for known, k in begun[i]):
            del whole[i]
    parts = [(item, k, known) for known in dict.fromkeys(known for i in whole for known, _ in begun[i])
             for k, item in enumerate(known.items)]
    seen = {item[:2]: known.items[0].number + k for item, k, known in parts if item.number is not None}
    rows = [[line] for line in lines]

    def move(first: int, end: int, *columns: int) -> None:
        for i in range(first, end):
            rows[i] = [_moved(line, *columns) for line in rows[i]]

    titles = {}
    for i, details in whole.items():
        lead, marks = details.lead, list(_ITEM_MARK_RE.finditer(details.lead))
        titles[i] = "".join(f"{seen.get((i, len(lead[: m.start()].expandtabs(4))), m['number'])}\\{m['end']} "
                            for m in marks if m["number"])
        begin = marks[0].start()
        lead = lead[:begin] + "> " * lead.count(">", begin)
        rows[i] = [lead + lines[i][len(details.lead) :]]
        move(i + 1, details.end[0] + 1, details.quotes, _width(lead), details.width, 0)

    # From the last item to the first and from the inner to the outer, so that the columns of the next stay the same.
    for item, k, known in sorted(parts, key=lambda part: part[0][:2], reverse=True):
        i, end = item.line, _item_end(known, k, layout)
        quote, begin, inside = _behind_quotes(lines[i], item, known.quotes)
        if i in whole:
            move(whole[i].end[0] + 1, end, known.quotes, begin, inside, 0)
            if (end < len(lines) and _behind_marks(lines[end], known.quotes)
                    and not any(_is_empty(line, known.quotes) for line in (rows[end][0], lines[end - 1]))):
                rows[end].insert(0, quote)  # else that line would go on with the text above it
        elif item.number not in (None, seen.get(item[:2])) and any(other.line in whole for other in known.items[:-1]):
            line = rows[i][-1]
            rows[i][-1] = _with_number(line, item.column, seen[item[:2]])
            move(i + 1, end, known.quotes, begin, inside, inside - begin + len(rows[i][-1]) - len(line))

    last_of = list(accumulate(len(row) for row in rows))
    return ([line for row in rows for line in row], [n for n, row in zip(numbers, rows) for _ in row],
            {last_of[i] - 1: title for i, title in titles.items()})


def _goes_on_below(items: ItemList, layout: Layout, frame: list[str], at: dict[int, _Details],
                   titles: dict[int, str]) -> bool:
    """Whether an item of the list goes on below a <details> in it, with a text or a list of its own. A callout at
    the margin ends the item: deep text below it would become code, an item of the inner list one of the outer, and
    a number right below a text is no item at all. The same holds below an item whose new number is wider. A callout
    with one of the ``titles``, by line, leaves the margin free."""
    first = items.items[0].number
    is_wider = {i: number is not None and len(str(first + k)) > len(str(number))
                for k, (i, _, _, number) in enumerate(items.items)}
    is_cut = False
    for i in range(items.items[0].line, len(frame)):
        if items not in layout.lines[i].lists or not frame[i].strip(" \t>"):
            continue
        details = at.get(i)
        if i in is_wider:
            is_cut = is_wider[i]
        ends_item = details is not None and details.quotes == items.quotes and i not in titles
        if i not in is_wider and is_cut and not (ends_item and details.begins_line):
            return True
        is_cut = is_cut or ends_item
    return False


def _write_numbers(items: ItemList, out: list[list[str]]) -> None:
    """Writes the numbers that a reader sees into the items of a list that callouts interrupt: what stands below one
    is a list of its own, which begins with the number that is written there."""
    first = items.items[0].number
    for k, (i, column, _, number) in enumerate(items.items):
        if number is not None and number != first + k:
            out[i][0] = _with_number(out[i][0], column, first + k)


class _Folder:
    """Makes callouts of the <details> of a text, and of the text inside each.

    ``unread`` gains the line numbers of the <details> that stay, from 0.
    """

    def __init__(self, errata: set[int]) -> None:
        self.errata = errata
        self.unread: list[int] = []
        self.folded = 0

    def fold(self, lines: list[str], numbers: list[int], titles: dict[int, str] | None = None) -> list[str]:
        """``lines`` with callouts; ``numbers`` holds the number of each in the note. ``titles`` is None until each
        <details> that a list item begins with has the item's place, then what ``_without_items`` says of them."""
        found, unclosed = _find_details(lines)
        if not found:
            self.unread += [numbers[i] for i in unclosed]
            return lines
        frame = _frame(lines, found)
        layout = Layout("\n".join(frame))
        answers, whole = [], {}
        stay = list(unclosed)
        for details in found:
            i = details.begin[0]
            answer = _answer(lines, details)
            if answer is None or details.in_html or layout.lines[i].in_table and not details.begins_line:
                stay += [i, *details.inner]  # those in it stay with it
            elif details.is_item:
                whole[i] = details
                stay += [i, *details.inner]
            else:
                answers.append((details, answer))
        if whole and titles is None:
            return self.fold(*_without_items(lines, numbers, layout, frame, whole))
        titles = titles or {}
        self.unread += [numbers[i] for i in stay]

        # A callout stands in its list item when it has the place of an item of an inner list, or when an item of the
        # list goes on below one.
        at = {details.begin[0]: details for details, _ in answers}
        lists = {i: next((known for known in layout.lines[i].lists if known.quotes == details.quotes), None)
                 for i, details in at.items()}
        kept = {known for known in set(lists.values()) - {None} if _goes_on_below(known, layout, frame, at, titles)}

        # What each line becomes. From the last <details> to the first, so that what stands before one is unchanged.
        out = [[line] for line in lines]
        for details, (title, content, offset) in reversed(answers):
            i, column = details.begin
            last = details.end[0]
            kind = "info" if numbers[i] in self.errata else "question"
            title = titles.get(i, "") * details.begins_line + title
            callout = [f"> [!{kind}]{'+' if details.is_open else '-'} {title}".rstrip()]
            callout += [f"> {line}" if line else ">" for line in self.fold(content, numbers[offset:])]
            self.folded += 1

            under = details.quote + " " if details.quote else ""
            if i in titles or lists[i] in kept:
                under = layout.lines[i].under
            block = [under + line for line in callout]
            if not details.begins_line:
                block = [lines[i][:column].rstrip(), details.quote, *block]
            elif i and not _is_empty(lines[i - 1], details.quotes):
                block = [details.quote, *block]
            rest, below = out[last][0][details.behind :].strip(), out[last][1:]
            following = next((lines_of[0] for lines_of in out[last + 1 :] if lines_of), "")
            if rest:
                block += [details.quote, under + rest]
            elif not below and not _is_empty(following, details.quotes):
                block.append(details.quote)
            out[i : last + 1] = [[*block, *below], *([] for _ in range(i, last))]

        for known in set(lists.values()) - kept - {None}:
            if any(lists[i] is known and i not in titles and i < known.items[-1].line for i in at):
                _write_numbers(known, out)
        return [line for lines_of in out for line in lines_of]


def _converted(md: str) -> tuple[str, _Folder]:
    lines = md.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    folder = _Folder(marker_section_lines(lines, ("errata",)))
    return "\n".join(folder.fold(lines, list(range(len(lines))))), folder


def to_obsidian(md: str) -> tuple[str, int]:
    """``md`` with each <details> as a folded callout, and how many there are.

    A callout stands at the margin, behind the marks of the quotes round it. All callouts of a list with an item that
    goes on below one stay in their items. Obsidian's live preview knows no callout that begins on the line of an item's
    mark: a <details> that begins an item takes the place of the item, and its title begins with the item's number.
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
                  "of a <details> that stays, in a quote begin each of its lines with >, and in a list item that ends "
                  "with a list write a text before it",
                  file=sys.stderr)
        return text, folder.folded

    path, folded = write_converted(unit, COPY_NAME, convert)
    return {"path": path, "folded": folded}
