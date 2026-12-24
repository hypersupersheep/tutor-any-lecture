"""Which pages of a slide PDF hold a picture, and which have words that only a look at the page gives.

The text of a page does not tell of a chart or a photograph on it, and says nothing at all of a
scanned page. A font that does not say which letters it prints gives no text either. The numbers
below were settled on real lecture files.

An image is a page's *own* when it is not a logo or a background: the same data at the same place
stands on few pages of the PDF only.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from typing import NamedTuple

# An image on more pages than this is a logo or a background: 3, or this share of a long PDF.
_LOGO_PAGES = 3
_LOGO_SHARE = 0.3
# A page holds a picture when its own images together cover this share of it ...
_PICTURE_SHARE = 0.05
# ... or when it has this many curves, lines and boxes more than the PDF's middle page, a chart ...
_DRAWN_MORE = 12
_DRAWN_KINDS = ("curves", "lines", "rects")
# ... or, for a deck where the middle page is a chart itself, this many more than the page a quarter of
# the way up from the emptiest one. With 7 to 9 the boxes around theorems would count. Flat rules, at most
# this many points high, are left out here: they underline titles and rule tables ...
_DRAWN_MORE_THAN_LOW = 10
_FLAT_RULE = 1.5
# ... or when an axis is drawn on it: an upright line of at least this share of the page's height, met by
# a flat one of at least this share of its width. Both are no thicker than this share of its longer side ...
_AXIS_HEIGHT = 0.15
_AXIS_WIDTH = 0.125
_AXIS_THIN = 0.005
# ... and may miss each other by these shares of the page's width and height ...
_AXIS_MISS_X = 0.03
_AXIS_MISS_Y = 0.05
# ... or this many turned letters, the name of an axis.
_TURNED_LETTERS = 4
# A page has its words only in a picture when one own image covers this share of it ...
_WHOLE_PAGE_SHARE = 0.5
# ... and its text has fewer letters and digits than this: a page number, a stray label. Some scanners
# store a page in strips: own images that cover this share only together count when the text has none.
_FEW_LETTERS = 40
# ... or when this share of its signs are unknown ones: a few are a symbol here and there.
_UNKNOWN_SHARE = 0.5
# What pdfminer writes for a sign whose font does not say which letter it is.
_UNKNOWN_SIGN_RE = re.compile(r"\(cid:[0-9]+\)")


class _Image(NamedTuple):
    """An image on a page: how much of the page it covers, and what tells whether another page has it too."""

    share: float
    key: tuple  # its data and its place


class _Look(NamedTuple):
    """What decides about one page."""

    has_area: bool
    images: list[_Image]
    drawn: dict[str, int]  # how many curves, lines and rects it has
    drawn_unruled: dict[str, int]  # the same without the flat rules
    uprights: set[tuple]  # the places of the upright lines as high as an axis
    axes: set[tuple]  # those of them that a flat line meets
    turned: int
    letters: int
    has_no_letters: bool


def picture_pages(pages, texts: list[str]) -> tuple[list[int], list[int]]:
    """The pages that hold a picture, and those whose words stand only in one or in a font without letters.

    ``pages`` are all pdfplumber pages of one PDF, ``texts`` the text ``read_page`` found on each.
    Both lists hold page numbers counted from 1, ascending.
    """
    looks = [_look(page, text) for page, text in zip(pages, texts)]
    if not looks:
        return [], []
    pages_with = Counter(key for look in looks for key in {image.key for image in look.images})
    most = max(_LOGO_PAGES, _LOGO_SHARE * len(looks))
    pages_with_upright = Counter(place for look in looks for place in look.uprights)
    middle = {kind: sorted(look.drawn[kind] for look in looks)[len(looks) // 2] for kind in _DRAWN_KINDS}
    low = {kind: sorted(look.drawn_unruled[kind] for look in looks)[len(looks) // 4] for kind in _DRAWN_KINDS}
    pictures: list[int] = []
    wordless: list[int] = []
    for n, look in enumerate(looks, start=1):
        if not look.has_area:
            continue
        own = [image.share for image in look.images if pages_with[image.key] <= most]
        has_chart = (
            _count_above(look.drawn, middle) >= _DRAWN_MORE
            or _count_above(look.drawn_unruled, low) >= _DRAWN_MORE_THAN_LOW
            or any(pages_with_upright[place] <= most for place in look.axes)
        )
        if sum(own) >= _PICTURE_SHARE or has_chart or look.turned >= _TURNED_LETTERS:
            pictures.append(n)
        is_scan = (
            max(own, default=0) >= _WHOLE_PAGE_SHARE and look.letters < _FEW_LETTERS
            or sum(own) >= _WHOLE_PAGE_SHARE and not look.letters
        )
        if is_scan or look.has_no_letters:
            wordless.append(n)
    return pictures, wordless


def _count_above(drawn: dict[str, int], usual: dict[str, int]) -> int:
    """How many drawn objects a page has above ``usual``, kind by kind: fewer of one make up for no other."""
    return sum(max(0, drawn[kind] - usual[kind]) for kind in _DRAWN_KINDS)


def _look(page, text: str) -> _Look:
    uprights, axes = _uprights_and_axes(page)
    return _Look(
        has_area=page.width > 0 and page.height > 0,
        images=[_Image(_share(page, image), _key(image)) for image in page.images],
        drawn={kind: len(getattr(page, kind)) for kind in _DRAWN_KINDS},
        drawn_unruled={kind: sum(not _is_flat_rule(drawn) for drawn in getattr(page, kind)) for kind in _DRAWN_KINDS},
        uprights=uprights,
        axes=axes,
        turned=sum(1 for char in page.chars if not char["upright"] and char["text"].strip()),
        letters=sum(char.isalnum() for char in text),
        has_no_letters=has_no_letters(visible_chars(page)),
    )


def _is_flat_rule(drawn: dict) -> bool:
    height = drawn["bottom"] - drawn["top"]
    return height <= _FLAT_RULE and drawn["x1"] - drawn["x0"] > height


def _uprights_and_axes(page) -> tuple[set[tuple], set[tuple]]:
    """The places of the upright lines as high as an axis, and of those that a flat line meets, as an axis does.

    A place is x, top and bottom in whole points. An upright line at one place on many pages is the template's.
    """
    width, height = page.width, page.height
    thin = _AXIS_THIN * max(width, height)
    miss_x, miss_y = _AXIS_MISS_X * width, _AXIS_MISS_Y * height
    drawn = [found for kind in _DRAWN_KINDS for found in getattr(page, kind)]
    flat = [line for line in drawn
            if line["bottom"] - line["top"] <= thin and line["x1"] - line["x0"] >= _AXIS_WIDTH * width]
    uprights: set[tuple] = set()
    axes: set[tuple] = set()
    for line in drawn:
        x, top, bottom = line["x0"], line["top"], line["bottom"]
        if line["x1"] - x > thin or bottom - top < _AXIS_HEIGHT * height:
            continue
        place = round(x), round(top), round(bottom)
        uprights.add(place)
        if place not in axes and any(
            other["x0"] - miss_x <= x <= other["x1"] + miss_x and top - miss_y <= other["top"] <= bottom + miss_y
            for other in flat
        ):
            axes.add(place)
    return uprights, axes


def is_unknown_sign(char: dict) -> bool:
    """Whether the font of ``char``, an entry of ``page.chars``, does not say which letter it prints."""
    return _UNKNOWN_SIGN_RE.fullmatch(char["text"]) is not None


def has_no_letters(chars: list[dict]) -> bool:
    """Whether so many of ``chars`` are unknown signs, white space aside, that they are no text.

    ``read_page`` leaves the unknown signs of such a page out, and ``picture_pages`` lists it.
    """
    signs = [char for char in chars if char["text"].strip()]
    return bool(signs) and sum(map(is_unknown_sign, signs)) >= _UNKNOWN_SHARE * len(signs)


def visible_box(page) -> tuple:
    """The part of a pdfplumber page that a viewer shows: left, top, right, bottom, in the page's coordinates.

    That is the CropBox, where it lies on the MediaBox. pdfplumber swaps the sides of the CropBox of
    a turned page but does not turn it, so it is mirrored here. A page without a CropBox, or with an
    empty one, shows its whole MediaBox.
    """
    page_left, page_top, page_right, page_bottom = page.mediabox
    left, top, right, bottom = page.cropbox
    if page.rotation in (180, 270):
        left, right = page_left + page_right - right, page_left + page_right - left
    if page.rotation in (90, 180):
        top, bottom = page_top + page_bottom - bottom, page_top + page_bottom - top
    left, right = max(left, page_left), min(right, page_right)
    top, bottom = max(top, page_top), min(bottom, page_bottom)
    return (left, top, right, bottom) if left < right and top < bottom else tuple(page.mediabox)


def visible_chars(page) -> list[dict]:
    """The entries of ``page.chars`` that a viewer shows, those whose centre lies in ``visible_box``."""
    box = visible_box(page)
    if box == tuple(page.mediabox):
        return page.chars
    left, top, right, bottom = box
    return [
        char for char in page.chars
        if left <= (char["x0"] + char["x1"]) / 2 <= right and top <= (char["top"] + char["bottom"]) / 2 <= bottom
    ]


def _share(page, image: dict) -> float:
    """The part of ``image`` that a viewer shows, as a share of what it shows of the page; 0 without area."""
    left, top, right, bottom = visible_box(page)
    area = (right - left) * (bottom - top)
    if not area:
        return 0.0
    width = min(image["x1"], right) - max(image["x0"], left)
    height = min(image["bottom"], bottom) - max(image["top"], top)
    return max(0.0, width) * max(0.0, height) / area


def _key(image: dict) -> tuple:
    """What two prints of one image at one place have in common: the stored data, and the corner in whole points."""
    try:
        data = image["stream"].get_rawdata()
    except Exception:  # a damaged stream: pdfminer raises many unrelated types
        data = None
    same = str(image.get("name")) if data is None else hashlib.sha256(data).digest()
    return same, round(image["x0"]), round(image["top"])
