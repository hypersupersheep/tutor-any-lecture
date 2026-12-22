"""The pages of the typeset handout: the document of ``handout.read_handout`` as one HTML page.

``build_pages`` writes the page sections, one map page for each view and then one idea a page. ``faces`` says
which pinned fonts they need, and ``build_html`` puts everything into ``data/handout/page.html``. Nothing is
checked here (``handout_checks`` has done it) and nothing is placed: ``layout.js`` places the map and the side
notes in the browser and measures every page.
"""

from __future__ import annotations

import json
from importlib import resources
from typing import NamedTuple

from .markup import code_points
from .sheet import FONTS, RED_PEN, SHEET_ASSETS

# ---- the fonts --------------------------------------------------------------------------


class Face(NamedTuple):
    """One font face that a page declares."""

    family: str
    weight: int
    style: str
    file: str             # its name among the render assets
    sample: str           # the text that the page script loads it with
    characters: str = ""  # its unicode-range; "" for a face that serves every character


def _latin(family: str, *cuts: tuple[int, str, str]) -> tuple[Face, ...]:
    stem = family.replace(" ", "")
    return tuple(Face(family, weight, style, f"fonts/{stem}-{cut}-latin.woff2", "Aa1") for weight, style, cut in cuts)


def _chinese(family: str) -> tuple[Face, ...]:
    stem = family.replace(" ", "")
    return tuple(Face(family, weight, "normal", f"fonts/{stem}-{cut}-chinese-simplified.woff2", "复利")
                 for weight, cut in ((400, "Regular"), (600, "SemiBold")))


# The characters of the "-latin-ext" files. With them every character that ``handout validate`` counts as
# held by a Latin or the code font stands in a declared file.
_EXTENDED_RANGE = ("U+0100-0130, U+0132-0151, U+0154-02AF, U+02B9-02BA, U+02C7, U+02C9, U+02DD, U+1E00-1EFF, U+2020, "
                   "U+20A0-20AB, U+20AD-20CF, U+2113")
_EXTENDED = code_points(_EXTENDED_RANGE.replace("U+", "").replace(",", ""))


def _extended(face: Face) -> Face:
    return face._replace(file=face.file.replace("-latin.", "-latin-ext."), sample="ő", characters=_EXTENDED_RANGE)


_REGULAR, _ITALIC, _SEMIBOLD = (400, "normal", "Regular"), (400, "italic", "Italic"), (600, "normal", "SemiBold")
_TEXT = {  # theme -> the faces of its content and of its titles, labels and side notes
    "ink": _latin("Literata", _REGULAR, _ITALIC, _SEMIBOLD) + _latin("Instrument Sans", _REGULAR, _SEMIBOLD),
    "pens": _latin("Libertinus Serif", _REGULAR, _ITALIC, _SEMIBOLD) + _latin("Fira Sans", _REGULAR, _SEMIBOLD),
}
_MONO = _latin("Fira Mono", _REGULAR)
_PEN = Face(FONTS[RED_PEN], 400, "normal", RED_PEN, "Aa1")
_CHINESE = _chinese("Noto Serif SC") + _chinese("Noto Sans SC")
_CHINESE_FROM = 0x3000

# The handout's own files among the render assets, in the manifest's order; it also uses KaTeX and the red pen.
HANDOUT_FONTS = tuple(face.file for face in (
    *_TEXT["ink"], *_TEXT["pens"], *_CHINESE, *_MONO, *map(_extended, (*_TEXT["ink"], *_TEXT["pens"], *_MONO))))


def _data(name: str) -> str:
    return resources.files("tutor_any_lecture").joinpath("data", "handout", name).read_text(encoding="utf-8")


def _holds_chinese(points: set[int]) -> bool:
    """Whether a Chinese font holds one of ``points``: the condition of the check ``characters``."""
    return bool({point for point in points if point >= _CHINESE_FROM}
                & code_points(json.loads(_data("characters.json"))["zh"]))


def faces(theme: str, pages: str, lang: str, pen: bool) -> list[Face]:
    """The font faces that ``pages``, the HTML of ``build_pages``, needs in ``theme``.

    ``pen`` says whether a tutor's correction was set. A file that no character needs is not asked for."""
    points = set(map(ord, pages))
    latin = [*_TEXT[theme], *_MONO]
    needed = list(latin)
    if points & _EXTENDED:
        needed += map(_extended, latin)  # after its Latin face: for the characters of its range the later face wins
    if pen:
        needed.append(_PEN)
    if lang.lower().startswith("zh") or _holds_chinese(points):
        needed += _CHINESE
    return needed


def assets_of(faces: list[Face]) -> list[str]:
    """The names of the render assets a page with ``faces`` loads: KaTeX with all its fonts, then the faces' files."""
    return [*(name for name in SHEET_ASSETS if name not in FONTS), *(face.file for face in faces)]
