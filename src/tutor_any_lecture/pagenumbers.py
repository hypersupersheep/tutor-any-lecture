"""The number printed on each page of a deck, found by its place on the page.

A slide prints its number anywhere: alone in a corner, or at the end of a footer line with other
words. What marks it is that it stands at one place on most pages and counts them. The numbers
below were settled on real lecture files.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from collections.abc import Iterable
from typing import NamedTuple

# "7", "12/31", either with a dash or a bar on one side or both; "第7页", with or without more behind it.
# Three digits at most: 2026 is a year.
_NUMBER_WORD_RE = re.compile(r"[-–—|]?(\d{1,3})(?:/\d{1,3})?[-–—|]?|第(\d{1,3})[页頁].*")

# A page's number stands in its top or its bottom fifth; between them stand formulas and tables.
_MARGIN = 0.2
# Two words stand at one place when they are no further apart than this share of the page's width
# and height: about 3 points on a slide, less than the width of a digit.
_ONE_PLACE = 0.004
# A number higher than this share of the page, with a word as high beside it, belongs to a title:
# "Problem 5". A footer such as "Slide 5" is smaller.
_TITLE_HEIGHT = 0.04
# Two words of one line are as high as each other, and stand as low, within this share of their height.
_ONE_LINE = 0.1

# From one page to the next a number rises by 1. Hidden slides leave gaps: 1 + 3 is allowed there, and
# 3 more for each page passed over.
_RISE, _RISE_A_PAGE = 1, 3
# How many pages of a row the search looks back, past pages that print another number at the place.
_LOOK_BACK = 8

# Two pages with 1 and 2 at one place can be chance.
_FEWEST_PAGES = 3
# Title pages and full-page pictures print no number; what stands on fewer pages than this is a chart's.
_SHARE_OF_PAGES = 0.6
# A deck built step by step repeats its numbers, but a year or a chapter stands still.
_SHARE_DIFFERENT = 0.5
# Steps of 0 or 1 a page. The numbers of the slides on a handout rise by 2 or 4 a page.
_SHARE_OF_SMALL_STEPS = 0.6


class NumberWord(NamedTuple):
    """A word that can be a page's number. Its places are shares of the page's width and height."""

    number: int
    left: float
    centre: float
    right: float
    bottom: float


class _Chain(NamedTuple):
    """Numbers at one place in page order, held by the last one."""

    length: int
    page: int
    number: int
    before: _Chain | None


def number_words(words: Iterable[dict], page_box: tuple[float, float, float, float]) -> list[NumberWord]:
    """The number words among ``words``, as pdfplumber's ``extract_words()`` gives them, near the page's edges.

    The number in a title is none of them. ``page_box`` is ``page.bbox``: left, top, right, bottom.
    A page need not start at 0.
    """
    words = list(words)
    page_left, page_top, page_right, page_bottom = page_box
    width, height = page_right - page_left, page_bottom - page_top
    found = []
    for word in words:
        match = _NUMBER_WORD_RE.fullmatch(word["text"])
        if match is None or _is_in_a_title(word, words, height):
            continue
        top, bottom = (word["top"] - page_top) / height, (word["bottom"] - page_top) / height
        if bottom < _MARGIN or top > 1 - _MARGIN:
            left, right = (word["x0"] - page_left) / width, (word["x1"] - page_left) / width
            found.append(NumberWord(int(match[1] or match[2]), left, (left + right) / 2, right, bottom))
    return found


def _is_in_a_title(number: dict, words: list[dict], page_height: float) -> bool:
    """Whether ``number``, one of ``words``, is large and has another word directly beside it on its line."""
    height = number["bottom"] - number["top"]
    if height <= _TITLE_HEIGHT * page_height:
        return False
    return any(
        word is not number
        and abs(word["bottom"] - word["top"] - height) <= _ONE_LINE * height
        and abs(word["bottom"] - number["bottom"]) <= _ONE_LINE * height
        and max(word["x0"] - number["x1"], number["x0"] - word["x1"]) <= height
        for word in words
    )


def printed_numbers(pages: list[list[NumberWord]]) -> list[int | None]:
    """The number each page prints, ``None`` for a page without one; all ``None`` when the deck is not numbered.

    ``pages`` holds the number words of each page. The longest numbering wins, the first found of equal ones.
    """
    enough = max(_FEWEST_PAGES, _SHARE_OF_PAGES * len(pages))
    best: list[tuple[int, int]] = []
    for row in _rows(pages):
        if len(row) < enough:
            continue  # most places of a chart's numbers; no chain is longer than its row
        chain = _longest_chain(row)
        if len(chain) >= enough and len(chain) > len(best) and _counts_the_pages(chain):
            best = chain
    number_of = dict(best)
    return [number_of.get(page) for page in range(len(pages))]


def number_every_page(printed: list[int | None]) -> list[int | None]:
    """``printed`` with a number for every page; unchanged when no page has one.

    A page without a number takes the one after the page before it, or that page's own when the
    next printed number is that one already. Before the first printed number they count down to 1.
    """
    numbers: list[int | None] = []
    for page, number in enumerate(printed):
        if number is None and numbers and numbers[-1] is not None:
            following = next((later for later in printed[page:] if later is not None), math.inf)
            number = numbers[-1] + 1 if numbers[-1] + 1 < following else numbers[-1]
        numbers.append(number)
    for page in range(len(numbers) - 2, -1, -1):
        if numbers[page] is None and numbers[page + 1] is not None:
            numbers[page] = max(1, numbers[page + 1] - 1)
    return numbers


def _rows(pages: list[list[NumberWord]]) -> Iterable[dict[int, set[int]]]:
    """The number words that stand at one place: for each place, the numbers there by page, in page order.

    A number at the right of a footer grows to the left and one in the middle to both sides, so the
    left edge, the centre and the right edge are each a place. Places are the cells of a grid, and
    of a second one half a cell further on: two words on the two sides of a line of one grid share
    a cell of the other.
    """
    rows: defaultdict[tuple, defaultdict[int, set[int]]] = defaultdict(lambda: defaultdict(set))
    for page, words in enumerate(pages):
        for word in words:
            for edge, x in enumerate((word.left, word.centre, word.right)):
                for shift_x in (0, 0.5):
                    for shift_y in (0, 0.5):
                        column = math.floor(x / _ONE_PLACE + shift_x)
                        line = math.floor(word.bottom / _ONE_PLACE + shift_y)
                        rows[edge, shift_x, shift_y, column, line][page].add(word.number)
    return rows.values()


def _longest_chain(row: dict[int, set[int]]) -> list[tuple[int, int]]:
    """The longest chain of pages and numbers in a row: the numbers never fall and never rise too far."""
    pages = list(row)
    chains: dict[int, list[_Chain]] = {}
    for place, page in enumerate(pages):
        earlier = [chain for other in pages[max(0, place - _LOOK_BACK):place] for chain in chains[other]]
        chains[page] = []
        for number in sorted(row[page]):
            fitting = [chain for chain in earlier
                       if 0 <= number - chain.number <= _RISE + _RISE_A_PAGE * (page - chain.page)]
            # Of equally long chains the one with the nearest number: gaps are the exception.
            before = max(fitting, key=lambda chain: (chain.length, chain.number), default=None)
            chains[page].append(_Chain(before.length + 1 if before else 1, page, number, before))
    last = max((chain for ending in chains.values() for chain in ending), key=lambda chain: chain.length)
    links = []
    link: _Chain | None = last
    while link is not None:
        links.append((link.page, link.number))
        link = link.before
    return links[::-1]


def _counts_the_pages(chain: list[tuple[int, int]]) -> bool:
    """Whether the numbers of a chain count pages: they neither stand still nor run ahead of them."""
    if len({number for _, number in chain}) < _SHARE_DIFFERENT * len(chain):
        return False
    small = [later - number <= next_page - page
             for (page, number), (next_page, later) in zip(chain, chain[1:])]
    return sum(small) >= _SHARE_OF_SMALL_STEPS * len(small)
