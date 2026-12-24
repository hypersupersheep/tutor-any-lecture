"""The arrows, Greek letters and signs that Office sets in the fonts Wingdings and Symbol, as Unicode characters.

Such a run holds not the sign it shows but the sign's place in the font: as a private-use character,
0xF000 above the place (Insert Symbol), or as the Latin-1 letter at the place (AutoCorrect turns ``-->``
into an ``à`` set in Wingdings).
"""

from __future__ import annotations

from .office import child

_PRIVATE_USE = 0xF000

# Place in the font → what it shows. Only the arrows of Wingdings are here: thin ones, thick ones, and
# hollow ones, which stand for double arrows.
_WINGDINGS = dict(zip(range(0xDF, 0xF5), "←→↑↓↖↗↙↘←→↑↓↖↗↙↘⇐⇒⇑⇓⇔⇕", strict=True))
# The places of Wingdings whose Latin-1 letter, alone in a run, is an arrow.
_ARROW_LETTERS = frozenset("ßàáâçèó")

_SYMBOL = {
    # Symbol shows these ASCII characters as themselves; at the other places it has another sign.
    **{ord(sign): sign for sign in " !#%&()*+,-./0123456789:;<=>?[]_{|}"},
    **dict(zip(range(0x41, 0x5B), "ΑΒΧΔΕΦΓΗΙϑΚΛΜΝΟΠΘΡΣΤΥςΩΞΨΖ", strict=True)),
    **dict(zip(range(0x61, 0x7B), "αβχδεφγηιϕκλμνοπθρστυϖωξψζ", strict=True)),
    0xA3: "≤", 0xA5: "∞", 0xAB: "↔", 0xAC: "←", 0xAE: "→", 0xB1: "±", 0xB3: "≥", 0xB4: "×", 0xB6: "∂", 0xB9: "≠",
    0xBB: "≈", 0xCE: "∈", 0xD5: "∏", 0xD6: "√", 0xDE: "⇒", 0xE5: "∑", 0xF2: "∫",
}
_TABLES = {"Wingdings": _WINGDINGS, "Symbol": _SYMBOL}


def _symbol_font(properties) -> str | None:
    """Which of the two fonts an ``a:rPr`` names: in ``a:sym``, the font of its symbols, or else in ``a:latin``."""
    for name in ("sym", "latin"):
        font = child(properties, name)
        if font is not None and font.get("typeface") in _TABLES:
            return font.get("typeface")
    return None


def shown_text(run, text: str) -> str:
    """``text``, that of the run ``run``, with the signs its font shows; without either font it stays as it is.

    A private-use character with no entry in the table stays too. A Latin-1 letter is an arrow only
    as the one character of a run, because ordinary words can stand in a run that names Wingdings.
    """
    font = _symbol_font(child(run, "rPr"))
    if font is None:
        return text
    table = _TABLES[font]
    alone = text.strip()
    if font == "Wingdings" and alone in _ARROW_LETTERS:
        return text.replace(alone, table[ord(alone)])
    return "".join(table.get(ord(char) - _PRIVATE_USE, char) for char in text)
