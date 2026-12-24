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
# ... or this many turned letters, the name of an axis.
_TURNED_LETTERS = 4
# A page has its words only in a picture when one own image covers this share of it ...
_WHOLE_PAGE_SHARE = 0.5
# ... and its text has fewer letters and digits than this: a page number, a stray label.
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
    middle = {kind: sorted(look.drawn[kind] for look in looks)[len(looks) // 2] for kind in _DRAWN_KINDS}
    pictures: list[int] = []
    wordless: list[int] = []
    for n, look in enumerate(looks, start=1):
        if not look.has_area:
            continue
        own = [image.share for image in look.images if pages_with[image.key] <= most]
        drawn_more = sum(max(0, look.drawn[kind] - middle[kind]) for kind in _DRAWN_KINDS)
        if sum(own) >= _PICTURE_SHARE or drawn_more >= _DRAWN_MORE or look.turned >= _TURNED_LETTERS:
            pictures.append(n)
        if look.has_no_letters or (max(own, default=0) >= _WHOLE_PAGE_SHARE and look.letters < _FEW_LETTERS):
            wordless.append(n)
    return pictures, wordless


def _look(page, text: str) -> _Look:
    return _Look(
        has_area=page.width > 0 and page.height > 0,
        images=[_Image(_share(page, image), _key(image)) for image in page.images],
        drawn={kind: len(getattr(page, kind)) for kind in _DRAWN_KINDS},
        turned=sum(1 for char in page.chars if not char["upright"] and char["text"].strip()),
        letters=sum(char.isalnum() for char in text),
        has_no_letters=has_no_letters(visible_chars(page)),
    )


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
