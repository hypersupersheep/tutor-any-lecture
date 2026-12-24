"""Which characters the fonts of the typeset handout hold, written to a JSON file.

    python tools/font_characters.py --fonts DIR --katex DIR --out src/tutor_any_lecture/data/handout/characters.json

The first DIR holds the pinned woff2 files, the second those of KaTeX. The file has five sets, each
a string of hexadecimal ranges: "latin", what every text face of both themes holds; "mono", the code
face; "zh", what every Chinese file holds; "fm" and "fn", what the KaTeX face of that class in a
figure holds. Run it again when a pinned font changes. It needs Pillow, takes about half
a minute and uses no network.
"""

import argparse
import json
import sys
from pathlib import Path

from tutor_any_lecture.markup import code_points

# Each face is two files, <face>-latin.woff2 and <face>-latin-ext.woff2.
LATIN_FACES = (
    "Literata-Regular", "Literata-Italic", "Literata-SemiBold",
    "LibertinusSerif-Regular", "LibertinusSerif-Italic", "LibertinusSerif-SemiBold",
    "InstrumentSans-Regular", "InstrumentSans-SemiBold", "FiraSans-Regular", "FiraSans-SemiBold",
)
MONO_FACE = "FiraMono-Regular"
ZH_FILES = tuple(
    f"{face}-chinese-simplified.woff2"
    for face in ("NotoSerifSC-Regular", "NotoSerifSC-SemiBold", "NotoSansSC-Regular", "NotoSansSC-SemiBold")
)
KATEX_FILES = {"fm": "KaTeX_Math-Italic.woff2", "fn": "KaTeX_Main-Regular.woff2"}
MISSING = "\U0010fffe"  # no font holds it, so it is drawn as the box for a missing character
LAST = 0xFFFF  # the pinned files hold nothing beyond: all of them were read up to U+2FFFF once
SURROGATES = range(0xD800, 0xE000)


def font_characters(path: Path) -> set[int]:
    """The code points that the font file holds: those drawn unlike a missing character."""
    from PIL import ImageFont

    font = ImageFont.truetype(str(path), 40, layout_engine=ImageFont.Layout.BASIC)

    def drawn(char: str) -> tuple:
        mask = font.getmask(char)
        return mask.size, bytes(mask), font.getlength(char)

    missing = drawn(MISSING)
    return {cp for cp in range(LAST + 1) if cp not in SURROGATES and drawn(chr(cp)) != missing}


def to_ranges(points: set[int]) -> str:
    """The other direction of ``markup.code_points``: ``{0x41, 0x42, 0x131}`` is ``0041-0042 0131``."""
    ranges: list[list[int]] = []
    for point in sorted(points):
        if ranges and point == ranges[-1][1] + 1:
            ranges[-1][1] = point
        else:
            ranges.append([point, point])
    return " ".join(f"{a:04X}" if a == b else f"{a:04X}-{b:04X}" for a, b in ranges)


def read_sets(fonts: Path, katex: Path) -> dict[str, set[int]]:
    def face(name: str) -> set[int]:
        return font_characters(fonts / f"{name}-latin.woff2") | font_characters(fonts / f"{name}-latin-ext.woff2")

    return {
        "latin": set.intersection(*map(face, LATIN_FACES)),
        "mono": face(MONO_FACE),
        "zh": set.intersection(*(font_characters(fonts / name) for name in ZH_FILES)),
        **{name: font_characters(katex / file) for name, file in KATEX_FILES.items()},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write which characters the handout's fonts hold.")
    parser.add_argument("--fonts", type=Path, required=True, help="the folder of the pinned woff2 files")
    parser.add_argument("--katex", type=Path, required=True, help="the folder of KaTeX's woff2 files")
    parser.add_argument("--out", type=Path, required=True, help="the JSON file to write")
    args = parser.parse_args(argv)
    sets = {name: to_ranges(points) for name, points in read_sets(args.fonts, args.katex).items()}
    args.out.write_text(json.dumps(sets, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"path": str(args.out), **{name: len(code_points(ranges)) for name, ranges in sets.items()}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
