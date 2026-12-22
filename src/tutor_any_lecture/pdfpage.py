"""The text of one PDF page: a line printed twice is read once, turned text in its own direction.

An ordinary page is read with pdfplumber's own ``page.extract_text()``. The numbers below were
settled on real lecture files.

A *letter* is an entry of ``page.chars`` whose text is not white space.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from typing import NamedTuple

# A footer such as "3/12" or " 3 / 12 " on the last non-empty line of a page.
FOOTER_RE = re.compile(r"^\s*(\d+)\s*/\s*\d+\s*$")

# How pdfplumber reads turned letters: the direction of the lines, then that of the letters in a line.
_UPWARD = {"line_dir": "ltr", "line_dir_rotated": "ltr", "char_dir": "btt", "char_dir_rotated": "btt",
           "line_dir_render": "ttb", "char_dir_render": "ltr"}
_DOWNWARD = {"line_dir": "rtl", "line_dir_rotated": "rtl", "char_dir": "ttb", "char_dir_rotated": "ttb",
             "line_dir_render": "ttb", "char_dir_render": "ltr"}


class PageText(NamedTuple):
    """What ``read_page`` found on a page."""

    text: str
    number_text: str  # the part of ``text`` in which the page's own number is looked for
    slides: int  # how many slides the page holds; 1 for an ordinary page


def read_page(page) -> PageText:
    """Read a pdfplumber page. An ordinary one gives ``page.extract_text()`` and nothing else."""
    chars = _without_second_printings(page.chars)
    if len(chars) == len(page.chars) and not any(_turn(char) for char in chars if not _is_blank(char)):
        text = page.extract_text() or ""
    else:
        text = _read_part(page, chars)
    return PageText(text, text, 1)


def _is_blank(char: dict) -> bool:
    return not char["text"].strip()


def _turn(char: dict) -> int:
    """1 for a character that reads upwards, -1 for one that reads downwards, 0 for any other.

    The matrix tells: pdfplumber's ``upright`` is also false for a mirrored font, whose lines run level.
    """
    a, b, c, d = char["matrix"][:4]
    if abs(b) > 10 * abs(a) and abs(c) > 10 * abs(d) and b * c < 0:
        return 1 if b > 0 else -1
    return 0


# ---- a line that is in the file twice --------------------------------------------


class _Twin(NamedTuple):
    """An earlier letter that a letter may repeat, and the shift from it to the letter."""

    index: int
    dx: float
    dy: float


def _twins(letters: list[dict]) -> list[list[_Twin]]:
    """For each letter the earlier ones with its text, about its size and about its place.

    The letters are kept in a dictionary by text and by the square of a grid they stand in. The
    grid's squares are as wide as the power of 2 above the letter's size, so a letter has to look
    in a few of them only, whatever its size.
    """
    seen: defaultdict[tuple, list[int]] = defaultdict(list)
    twins: list[list[_Twin]] = []
    for index, letter in enumerate(letters):
        text, size, x, y = letter["text"], letter["size"], letter["x0"], letter["top"]
        reach_x, reach_y = (0.3 * size, 0.6 * size) if _turn(letter) else (0.6 * size, 0.3 * size)
        found = []
        for level in {math.frexp(0.9 * size)[1], math.frexp(1.1 * size)[1]}:
            square = 2.0**level
            for column in range(math.floor((x - reach_x) / square), math.floor((x + reach_x) / square) + 1):
                for row in range(math.floor((y - reach_y) / square), math.floor((y + reach_y) / square) + 1):
                    for earlier in seen[text, level, column, row]:
                        other = letters[earlier]
                        dx, dy = x - other["x0"], y - other["top"]
                        if (abs(dx) <= reach_x and abs(dy) <= reach_y
                                and abs(size - other["size"]) <= 0.1 * size):
                            found.append(_Twin(earlier, dx, dy))
        twins.append(found)
        level = math.frexp(size)[1]
        square = 2.0**level
        seen[text, level, math.floor(x / square), math.floor(y / square)].append(index)
    return twins


def _worth_a_try(letters: list[dict], twins: list[list[_Twin]]) -> list[bool]:
    """For each letter whether three different letters follow, itself included, before one without a twin.

    No stretch starts at any other letter. It spares the thousands of points of a chart, which
    can be one letter drawn again and again at nearly one place, a try each.
    """
    worth = [False] * len(letters)
    different: set[str] = set()
    for index in range(len(letters) - 1, -1, -1):
        if twins[index]:
            different.add(letters[index]["text"])
        else:
            different.clear()
        worth[index] = len(different) >= 3
    return worth


def _stretch_end(letters: list[dict], twins: list[list[_Twin]], start: int) -> int:
    """The end of the longest stretch from ``start`` whose letters repeat, at one shift, letters before it.

    The shift may drift: by at most 0.2 of the size from one letter to the next. All twins of the
    first letter are followed at the same time, and of each next letter every twin that continues one.
    """
    end = start
    going = twins[start]
    while going:
        end += 1
        if end == len(letters):
            break
        slack = 0.2 * letters[end]["size"]
        going = [
            twin for twin in twins[end] if twin.index < start
            and any(abs(twin.dx - last.dx) <= slack and abs(twin.dy - last.dy) <= slack for last in going)
        ]
    return end


def _without_second_printings(chars: list[dict]) -> list[dict]:
    """``chars`` without each stretch of letters that prints earlier ones again, and the white space in it.

    A file can hold a line twice, the second time hidden, or a little larger as a shadow. A stretch
    has at least four letters, three of them different: "ll" and "00" repeat nothing.
    """
    places = [place for place, char in enumerate(chars) if not _is_blank(char)]
    letters = [chars[place] for place in places]
    twins = _twins(letters)
    worth_a_try = _worth_a_try(letters, twins)
    kept: list[dict] = []
    copied = 0  # chars before this place are kept or dropped
    start = 0
    while start < len(letters):
        end = _stretch_end(letters, twins, start) if worth_a_try[start] else start
        if end - start >= 4 and len({letter["text"] for letter in letters[start:end]}) >= 3:
            kept += chars[copied:places[start]]
            copied = places[end - 1] + 1
            start = end
        else:
            start += 1
    return kept + chars[copied:]


# ---- reading a part of a page ----------------------------------------------------


def _extract(page, chars: list[dict], **options) -> str:
    """The text of ``chars``, entries of ``page.chars``, as pdfplumber reads them with ``options``."""
    wanted = {id(char) for char in chars}
    return page.filter(lambda obj: id(obj) in wanted).extract_text(**options) or ""


def _read_part(page, chars: list[dict]) -> str:
    """The text of ``chars``: the upright lines, then the turned ones, those that read upwards first.

    A page number such as "3/12" stays the last line.
    """
    by_turn: dict[int, list[dict]] = {0: [], 1: [], -1: []}
    for char in chars:
        by_turn[_turn(char)].append(char)
    upright = _extract(page, by_turn[0])
    turned = [_extract(page, by_turn[1], **_UPWARD), _extract(page, by_turn[-1], **_DOWNWARD)]
    above, _, last = upright.rpartition("\n")
    blocks = [above, *turned, last] if FOOTER_RE.match(last) else [upright, *turned]
    return "\n".join(block for block in blocks if block)
