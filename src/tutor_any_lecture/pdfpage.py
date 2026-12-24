"""The text of one PDF page, and the words on it that can be its number.

An ordinary page is read with pdfplumber's own ``page.extract_text()``, told how wide a gap parts two
words. Of a cropped page only the part a viewer shows is read. What is printed twice, line by line or
letter by letter, is read once, turned text in its own direction, and a handout that prints several
slides on one page slide by slide. Where most signs have no letter in the file they are left out. The
numbers below were settled on real lecture files.

A *letter* is an entry of ``page.chars`` whose text is not white space. Its *size* is the height of
its line. A box *holds* a letter when the centre of the letter lies inside.
"""

from __future__ import annotations

import itertools
import math
import re
from collections import defaultdict
from typing import NamedTuple

from .pagenumbers import NumberWord, number_words
from .pdfpictures import has_no_letters, is_unknown_sign, visible_chars

# A footer such as "3/12" or " 3 / 12 " on the last non-empty line of a page: the number and the total.
FOOTER_RE = re.compile(r"^\s*(\d+)\s*/\s*(\d+)\s*$")

# How pdfplumber reads turned letters: the direction of the lines, then that of the letters in a line.
_UPWARD = {"line_dir": "ltr", "line_dir_rotated": "ltr", "char_dir": "btt", "char_dir_rotated": "btt",
           "line_dir_render": "ttb", "char_dir_render": "ltr"}
_DOWNWARD = {"line_dir": "rtl", "line_dir_rotated": "rtl", "char_dir": "ttb", "char_dir_rotated": "ttb",
             "line_dir_render": "ttb", "char_dir_render": "ltr"}

# Handouts are printed on paper, whichever way up: A4, Letter, Legal, A3. No usual slide has such a size.
_PAPERS = ((595, 842), (612, 792), (612, 1008), (842, 1191))


# The gap that parts two words for pdfplumber at every size, in points.
_FIXED_GAP = 3.0
# No text that anyone reads is smaller than this, in points. A size below it is the font's own unit: that of
# a bitmap font can be one pixel, and pdfplumber then calls letters of 12 points 0.12 high.
_LEAST_SIZE = 2


class _Gap(float):
    """pdfplumber multiplies this by the letters' size: a share of the size, but never more than 3 points.

    A size too small to be true tells nothing of the letters, so the gap is then 3 points.
    """

    def __mul__(self, size):
        if size < _LEAST_SIZE:
            return _FIXED_GAP
        return min(_FIXED_GAP, float(self) * size)

    __rmul__ = __mul__


# Two words are parted by a gap of this share of the letters' size, or of 3 points where that is less.
# pdfplumber's own gap of 3 points at every size runs small words together: a line of 8 points on a
# slide typeset with LaTeX, a shrunken slide on a handout. The share alone does so with large ones.
# Turned lines keep the gap of 3 points: pdfplumber's size of a turned letter is its own width.
_WORD_GAP = {"x_tolerance_ratio": _Gap(0.2)}


class PageText(NamedTuple):
    """What ``read_page`` found on a page."""

    text: str
    number_text: str  # the part of ``text`` in which the page's own number is looked for
    slides: int  # how many slides the page holds; 1 for an ordinary page
    numbers: list[NumberWord]  # the words that can be the page's own number, by where they stand


def read_page(page) -> PageText:
    """Read a pdfplumber page. The text of an ordinary one is ``page.extract_text(**_WORD_GAP)`` and nothing else.

    Its number is looked for among all its words, on a page of several slides among those outside
    the slides only: the number of one slide on it is not the page's.
    """
    chars = visible_chars(page)
    if has_no_letters(chars):
        chars = [char for char in chars if not is_unknown_sign(char)]
    chars = _without_second_printings(chars)
    letters = [char for char in chars if not _is_blank(char)]
    handout = None
    if _is_paper(page):
        handout = _split_by_frames(page, chars, letters) or _split_by_cells(page, chars, letters)
    if handout is not None:
        slides = [_read_part(page, slide) for slide in handout.slides]
        outside = _read_part(page, handout.outside)
        words = _only(page, handout.outside).extract_words(**_WORD_GAP)
        return PageText("\n\n".join(part for part in [*slides, outside] if part), outside, len(slides),
                        number_words(words, page.bbox))
    if len(chars) == len(page.chars) and not any(map(_turn, letters)):
        text = page.extract_text(**_WORD_GAP) or ""
    else:
        text = _read_part(page, chars)
    # A footer struck twice reads "77" for 7: what the text leaves out is left out here too.
    printed_once = page if len(chars) == len(page.chars) else _only(page, chars)
    # Its words are parted by pdfplumber's own gap: with the smaller one of the text a footer
    # "3 / 14" in 6 points falls into three words, and none of them is the number of the page.
    return PageText(text, text, 1, number_words(printed_once.extract_words(), page.bbox))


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


def _size(char: dict) -> float:
    """The height of the character's line: pdfplumber's ``size`` of a turned character is its own width."""
    return char["x1"] - char["x0"] if _turn(char) else char["size"]


# ---- text that is in the file twice ----------------------------------------------


def _can_be_a_stretch(letters: list[dict]) -> bool:
    """Whether the letters are enough for a second printing: "ll" and "00" repeat nothing."""
    return len(letters) >= 4 and len({letter["text"] for letter in letters}) >= 3


def _strikes_again(first: dict, letter: dict) -> bool:
    """Whether ``letter`` prints ``first`` again at its place. The next letter of a word is further away."""
    if letter["text"] != first["text"]:
        return False
    size = _size(first)
    return (abs(_size(letter) - size) <= 0.1 * size
            and abs(letter["x0"] - first["x0"]) <= 0.1 * size and abs(letter["top"] - first["top"]) <= 0.1 * size)


def _without_letters_struck_again(chars: list[dict]) -> list[dict]:
    """``chars`` with one print of each letter where a stretch of letters is printed letter by letter twice or more.

    The white space stays: a blank printed twice still parts two words once.
    """
    prints: list[list[dict]] = []  # for each letter its prints, the first one first
    for char in chars:
        if _is_blank(char):
            continue
        if prints and _strikes_again(prints[-1][0], char):
            prints[-1].append(char)
        else:
            prints.append([char])
    dropped: set[int] = set()
    for is_struck_again, group in itertools.groupby(prints, key=lambda same: len(same) > 1):
        stretch = list(group)
        if is_struck_again and _can_be_a_stretch([same[0] for same in stretch]):
            dropped.update(id(char) for same in stretch for char in same[1:])
    return [char for char in chars if id(char) not in dropped]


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
    sizes = [_size(letter) for letter in letters]
    seen: defaultdict[tuple, list[int]] = defaultdict(list)
    twins: list[list[_Twin]] = []
    for index, letter in enumerate(letters):
        text, size, x, y = letter["text"], sizes[index], letter["x0"], letter["top"]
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
                                and abs(size - sizes[earlier]) <= 0.1 * size):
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
        slack = 0.2 * _size(letters[end])
        going = [
            twin for twin in twins[end] if twin.index < start
            and any(abs(twin.dx - last.dx) <= slack and abs(twin.dy - last.dy) <= slack for last in going)
        ]
    return end


def _without_second_printings(chars: list[dict]) -> list[dict]:
    """``chars`` without the letters that print earlier ones again.

    A file can print each letter again at once, before the next one, as a shadow or to make it
    bold. It can also hold a whole line twice, the second time hidden, or a little larger as a
    shadow; such a stretch goes with the white space in it. Letters struck again go first: the
    search for whole lines needs an earlier print of the whole stretch and finds none there.
    """
    chars = _without_letters_struck_again(chars)
    places = [place for place, char in enumerate(chars) if not _is_blank(char)]
    letters = [chars[place] for place in places]
    twins = _twins(letters)
    worth_a_try = _worth_a_try(letters, twins)
    kept: list[dict] = []
    copied = 0  # chars before this place are kept or dropped
    start = 0
    while start < len(letters):
        end = _stretch_end(letters, twins, start) if worth_a_try[start] else start
        if _can_be_a_stretch(letters[start:end]):
            kept += chars[copied:places[start]]
            copied = places[end - 1] + 1
            start = end
        else:
            start += 1
    return kept + chars[copied:]


# ---- a page that holds several slides --------------------------------------------


class _Handout(NamedTuple):
    """The entries of ``page.chars`` on a page of several slides, each in exactly one of the lists."""

    slides: list[list[dict]]  # row by row, each row from left to right
    outside: list[dict]  # what belongs to no slide: a course name, the page's number


def _is_paper(page) -> bool:
    short, long = sorted((page.width, page.height))
    return any(abs(short - a) <= 0.02 * a and abs(long - b) <= 0.02 * b for a, b in _PAPERS)


def _centre(box: dict) -> tuple[float, float]:
    return (box["x0"] + box["x1"]) / 2, (box["top"] + box["bottom"]) / 2


def _holds(frame: dict, box: dict) -> bool:
    x, y = _centre(box)
    return frame["x0"] <= x <= frame["x1"] and frame["top"] <= y <= frame["bottom"]


def _overlap(one: dict, other: dict) -> bool:
    """Whether two frames overlap by more than 3 points in both directions."""
    return (min(one["x1"], other["x1"]) - max(one["x0"], other["x0"]) > 3
            and min(one["bottom"], other["bottom"]) - max(one["top"], other["top"]) > 3)


def _are_frames(frames: list[dict], letters: list[dict]) -> bool:
    """Whether ``frames``, all of one size, are the slides of a handout and not boxes on a slide."""
    if len(frames) < 2 or any(_overlap(one, other) for one, other in itertools.combinations(frames, 2)):
        return False
    inside: list[float] = []
    outside: list[float] = []
    for letter in letters:
        sizes = inside if any(_holds(frame, letter) for frame in frames) else outside
        sizes.append(_size(letter))
    if len(inside) < 0.8 * len(letters):
        return False
    # A slide's own title is larger than the text in its boxes; a handout has only small text outside.
    return not outside or max(outside) <= 1.02 * max(inside)


def _find_frames(page, letters: list[dict]) -> list[dict]:
    """The frames of the slides on a page, in no order; empty when it has none."""
    page_area = page.width * page.height
    boxes = [box for box in page.rects if 0.04 * page_area <= box["width"] * box["height"] <= 0.6 * page_area]
    boxes.sort(key=lambda box: -box["width"] * box["height"])
    for width, height in dict.fromkeys((box["width"], box["height"]) for box in boxes):
        frames: list[dict] = []
        for box in boxes:
            alike = abs(box["width"] - width) <= 0.02 * width and abs(box["height"] - height) <= 0.02 * height
            # A box whose centre a frame holds is that frame drawn again, as a shadow is.
            if alike and not any(_holds(frame, box) for frame in frames):
                frames.append(box)
        if _are_frames(frames, letters):
            return frames
    return []


def _in_reading_order(frames: list[dict]) -> list[dict]:
    rows: list[list[dict]] = []
    for frame in sorted(frames, key=lambda frame: frame["top"]):
        if rows and frame["top"] < rows[-1][0]["top"] + rows[-1][0]["height"] / 2:
            rows[-1].append(frame)
        else:
            rows.append([frame])
    return [frame for row in rows for frame in sorted(row, key=lambda frame: frame["x0"])]


def _split_by_frames(page, chars: list[dict], letters: list[dict]) -> _Handout | None:
    """The slides of a page that draws a frame around each; ``None`` for any other page."""
    frames = _in_reading_order(_find_frames(page, letters))
    if not frames:
        return None
    handout = _Handout([[] for _ in frames], [])
    for char in chars:
        place = next((k for k, frame in enumerate(frames) if _holds(frame, char)), None)
        (handout.outside if place is None else handout.slides[place]).append(char)
    return handout


def _page_number(page, letters: list[dict]) -> tuple[list[dict], list[dict]]:
    """``letters`` in two lists: the page's number, at most ten in the middle of the lowest line, and the others."""
    lowest = max(letter["bottom"] for letter in letters)
    number: list[dict] = []
    others: list[dict] = []
    for letter in letters:
        (number if letter["bottom"] >= lowest - 3 else others).append(letter)
    if len(number) > 10 or not all(_is_in_the_middle(page, letter) for letter in number):
        return [], letters
    return number, others


def _is_in_the_middle(page, char: dict) -> bool:
    return 0.45 * page.width <= _centre(char)[0] - page.bbox[0] <= 0.55 * page.width


def _white_band(spans: list[tuple[float, float]], at: float, start: float, end: float) -> float:
    """How wide the band around ``at`` is that no span enters, between ``start`` and ``end``; 0 if one crosses it."""
    for low, high in spans:
        if high <= at:
            start = max(start, high)
        elif low >= at:
            end = min(end, low)
        else:
            return 0
    return end - start


def _cell_of(page, rows: int, char: dict) -> int:
    """The number of the cell that holds ``char``, or is nearest to it; each of ``rows`` rows has two cells."""
    x, y = _centre(char)
    left, top, right, _ = page.bbox
    row = min(max(math.floor((y - top) * rows / page.height), 0), rows - 1)
    return 2 * row + (x >= (left + right) / 2)


def _start_at_one_height(cells: list[list[dict]], page_top: float, cell_height: float) -> bool:
    """Whether enough of the cells, two in a row, start at the same height, as the titles of slides do."""
    starts = [
        (place // 2, min(letter["top"] for letter in cell) - page_top - place // 2 * cell_height)
        for place, cell in enumerate(cells) if len(cell) >= 10
    ]
    for _, height in starts:
        rows = [row for row, other in starts if abs(other - height) <= 0.08 * cell_height]
        if len(rows) < 3 or len(rows) < 0.6 * len(starts):
            continue
        # Four rows that start only in the first and the third are two rows, each slide cut in half.
        if len(cells) != 8 or any(row % 2 for row in rows):
            return True
    return False


def _split_by_cells(page, chars: list[dict], letters: list[dict]) -> _Handout | None:
    """The slides of a page that sets them in two columns, without frames; ``None`` for any other page.

    The columns of a document do not pass: a white band between the rows, and titles at one height
    in them, are what slides of one deck have.
    """
    if not letters:
        return None
    number, others = _page_number(page, letters)
    left, top, right, bottom = page.bbox
    widths = [(letter["x0"], letter["x1"]) for letter in others]
    if _white_band(widths, (left + right) / 2, left, right) < 0.02 * page.width:
        return None
    heights = [(letter["top"], letter["bottom"]) for letter in others]
    for rows in (2,) if page.width > page.height else (4, 3, 2):
        cell_height = page.height / rows
        cuts = [top + cell_height * k for k in range(1, rows)]
        if any(_white_band(heights, cut, top, bottom) < 0.03 * page.height for cut in cuts):
            continue
        cells: list[list[dict]] = [[] for _ in range(2 * rows)]
        for letter in others:
            cells[_cell_of(page, rows, letter)].append(letter)
        if _start_at_one_height(cells, top, cell_height):
            break
    else:
        return None
    handout = _Handout([[] for _ in cells], [])
    number_line = min((letter["bottom"] for letter in number), default=math.inf)
    for char in chars:
        # White space on the number's line, in its place, goes with the number.
        of_number = char["bottom"] >= number_line and _is_in_the_middle(page, char)
        (handout.outside if of_number else handout.slides[_cell_of(page, rows, char)]).append(char)
    return handout


# ---- reading a part of a page ----------------------------------------------------


def _only(page, chars: list[dict]):
    """The page with ``chars``, entries of ``page.chars``, and nothing else on it."""
    wanted = {id(char) for char in chars}
    return page.filter(lambda obj: id(obj) in wanted)


def _extract(page, chars: list[dict], **options) -> str:
    """The text of ``chars``, entries of ``page.chars``, as pdfplumber reads them with ``options``."""
    return _only(page, chars).extract_text(**options) or ""


def _read_part(page, chars: list[dict]) -> str:
    """The text of ``chars``: the upright lines, then the turned ones, those that read upwards first.

    A page number such as "3/12" stays the last line.
    """
    by_turn: dict[int, list[dict]] = {0: [], 1: [], -1: []}
    for char in chars:
        by_turn[_turn(char)].append(char)
    upright = _extract(page, by_turn[0], **_WORD_GAP)
    turned = [_extract(page, by_turn[1], **_UPWARD), _extract(page, by_turn[-1], **_DOWNWARD)]
    above, _, last = upright.rpartition("\n")
    blocks = [above, *turned, last] if FOOTER_RE.match(last) else [upright, *turned]
    return "\n".join(block for block in blocks if block)
