"""The figures of the bundled samples, computed and written as SVG.

    python tools/sample_figures.py --out src/tutor_any_lecture/data/sample/figures
    python tools/sample_figures.py --out src/tutor_any_lecture/data/sample/figures --note en
    python tools/sample_figures.py --out src/tutor_any_lecture/data/sample-zh/figures --note zh

The first line writes the handouts' figure, growth.svg: 100 at 5% over ten years, compound
interest as a solid line and simple interest as a dashed one. It holds numbers and no words, so
the English and the Chinese sample show the same file. Its colours are the handout's own
variables. With --note it writes the figure of the note in that language, thirty-years.svg: the
same two lines over thirty years. Its labels are words, so each language has its own file, and it
brings its own colours, because a note's page has no variables. The script uses the standard
library only.
"""

import argparse
import json
import sys
from pathlib import Path

NAME = "growth.svg"
DEPOSIT, RATE, YEARS = 100, 0.05, 10
# One unit is one millimetre. The plot area starts at its lower left corner.
WIDTH, HEIGHT = 50, 33
LEFT, BOTTOM, PLOT_WIDTH, PLOT_HEIGHT = 8, 28, 30, 24
LOWEST, HIGHEST = 100, 170  # the balances at the bottom and at the top of the plot area
TEXT_SIZE = 2.60
DIGIT_HEIGHT = 0.7 * TEXT_SIZE  # about right for every face the handout uses
GAP = 1  # between a number and what it stands at

NOTE_NAME = "thirty-years.svg"
NOTE_YEARS, NOTE_DOTS = 30, 10  # the last year, and the year with a dot on each line
# The note's figure is in pixels. The plot area lies between these edges.
NOTE_WIDTH, NOTE_HEIGHT = 860, 390
NOTE_LEFT, NOTE_RIGHT, NOTE_TOP, NOTE_BOTTOM = 70, 620, 30, 330
NOTE_LOWEST, NOTE_HIGHEST = 100, 450  # the balances at the bottom and at the top of the plot area
NOTE_INK, NOTE_GRID, NOTE_SIMPLE, NOTE_COMPOUND = "#333333", "#dddddd", "#8a5a00", "#1f77b4"
NOTE_WORDS = {
    "en": {
        "years": "years",
        "balance": "balance",
        "dots": "year {year}: {simple:.0f} and {compound:.0f}",
        "simple": "simple: {balance:.0f} after {year} years",
        "compound": "compound: {balance:.0f} after {year} years",
    },
    "zh": {
        "years": "年数",
        "balance": "余额",
        "dots": "第 {year} 年：{simple:.0f} 和 {compound:.0f}",
        "simple": "单利：{year} 年后 {balance:.0f}",
        "compound": "复利：{year} 年后 {balance:.0f}",
    },
}


def _x(year: float) -> float:
    return LEFT + PLOT_WIDTH * year / YEARS


def _y(balance: float) -> float:
    return BOTTOM - PLOT_HEIGHT * (balance - LOWEST) / (HIGHEST - LOWEST)


def _points(balances: list[tuple[int, float]]) -> str:
    return " ".join(f"{_x(year):.2f},{_y(balance):.2f}" for year, balance in balances)


def _number(text: str, x: float, middle: float, anchor: str, colour: str) -> str:
    """A number whose digits are centred on the height ``middle``."""
    return (f'<text x="{x:.2f}" y="{middle + DIGIT_HEIGHT / 2:.2f}" font-size="{TEXT_SIZE:.2f}" '
            f'text-anchor="{anchor}" fill="var({colour})">{text}</text>')


def growth_svg() -> str:
    """The text of growth.svg."""
    simple = DEPOSIT * (1 + YEARS * RATE)
    compound = [(n, DEPOSIT * (1 + RATE) ** n) for n in range(YEARS + 1)]
    end = compound[-1][1]
    right, top = LEFT + PLOT_WIDTH, BOTTOM - PLOT_HEIGHT
    under = BOTTOM + GAP + DIGIT_HEIGHT / 2
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}mm" height="{HEIGHT}mm" '
        f'viewBox="0 0 {WIDTH:.1f} {HEIGHT:.1f}">',
        f'<path d="M{LEFT:.2f} {top:.2f}V{BOTTOM:.2f}H{right:.2f}" fill="none" stroke="var(--fig-c)" '
        'stroke-width="0.20"/>',
        f'<polyline points="{_points([(0, DEPOSIT), (YEARS, simple)])}" fill="none" stroke="var(--fig-b)" '
        'stroke-width="0.35" stroke-dasharray="1.2 0.9"/>',
        f'<polyline points="{_points(compound)}" fill="none" stroke="var(--fig-a)" stroke-width="0.50"/>',
        _number(f"{DEPOSIT}", LEFT - GAP, _y(DEPOSIT), "end", "--mute"),
        _number("0", _x(0), under, "middle", "--mute"),
        _number(f"{YEARS}", _x(YEARS), under, "middle", "--mute"),
        _number(f"{simple:.0f}", right + GAP, _y(simple), "start", "--mute"),
        _number(f"{end:.2f}", right + GAP, _y(end), "start", "--ink"),
        "</svg>",
    ]
    return "\n".join(lines) + "\n"


def _note_x(year: float) -> float:
    return NOTE_LEFT + (NOTE_RIGHT - NOTE_LEFT) * year / NOTE_YEARS


def _note_y(balance: float) -> float:
    return NOTE_BOTTOM - (NOTE_BOTTOM - NOTE_TOP) * (balance - NOTE_LOWEST) / (NOTE_HIGHEST - NOTE_LOWEST)


def _note_text(text: str, x: float, y: float, anchor: str = "start", colour: str = NOTE_INK) -> str:
    return f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" fill="{colour}">{text}</text>'


def _note_line(balances: list[float], colour: str, more: str = "") -> str:
    points = " ".join(f"{_note_x(year):.1f},{_note_y(balance):.1f}" for year, balance in enumerate(balances))
    return f'<polyline points="{points}" fill="none" stroke="{colour}" stroke-width="2.5"{more}/>'


def note_svg(lang: str) -> str:
    """The text of thirty-years.svg with its labels in ``lang``, "en" or "zh"."""
    words = NOTE_WORDS[lang]
    simple = [DEPOSIT * (1 + RATE * n) for n in range(NOTE_YEARS + 1)]
    compound = [DEPOSIT * (1 + RATE) ** n for n in range(NOTE_YEARS + 1)]
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {NOTE_WIDTH} {NOTE_HEIGHT}" '
        'font-family="sans-serif" font-size="15">',
        f'<rect width="{NOTE_WIDTH}" height="{NOTE_HEIGHT}" fill="#ffffff"/>',
    ]
    for balance in range(NOTE_LOWEST, NOTE_HIGHEST, 100):
        y = _note_y(balance)
        lines.append(f'<line x1="{NOTE_LEFT}" x2="{NOTE_RIGHT}" y1="{y:.1f}" y2="{y:.1f}" stroke="{NOTE_GRID}"/>')
        lines.append(_note_text(f"{balance}", NOTE_LEFT - 10, y + 5, "end"))
    for year in range(0, NOTE_YEARS + 1, 10):
        lines.append(_note_text(f"{year}", _note_x(year), NOTE_BOTTOM + 22, "middle"))
    lines += [
        _note_text(words["years"], _note_x(NOTE_YEARS / 2), NOTE_BOTTOM + 46, "middle"),
        _note_text(words["balance"], NOTE_LEFT - 10, NOTE_TOP - 8, "end"),
        _note_line(simple, NOTE_SIMPLE, ' stroke-dasharray="7 5"'),
        _note_line(compound, NOTE_COMPOUND),
    ]
    at_dots = {"simple": simple[NOTE_DOTS], "compound": compound[NOTE_DOTS]}
    for balance in at_dots.values():
        lines.append(f'<circle cx="{_note_x(NOTE_DOTS):.1f}" cy="{_note_y(balance):.1f}" r="4" fill="{NOTE_INK}"/>')
    lines.append(_note_text(words["dots"].format(year=NOTE_DOTS, **at_dots),
                            _note_x(NOTE_DOTS) - 10, _note_y(at_dots["compound"]) - 10, "end"))
    for name, balances, colour in (("simple", simple, NOTE_SIMPLE), ("compound", compound, NOTE_COMPOUND)):
        label = words[name].format(year=NOTE_YEARS, balance=balances[-1])
        lines.append(_note_text(label, NOTE_RIGHT + 8, _note_y(balances[-1]) + 5, colour=colour))
    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write a figure of the bundled samples.")
    parser.add_argument("--out", type=Path, required=True, metavar="DIR", help="the folder that gets the figure")
    parser.add_argument("--note", choices=NOTE_WORDS, metavar="LANG",
                        help=f"write {NOTE_NAME}, the figure of the note in LANG (en or zh), and not {NAME}")
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    name, text = (NOTE_NAME, note_svg(args.note)) if args.note else (NAME, growth_svg())
    path = args.out / name
    path.write_text(text, encoding="utf-8", newline="\n")
    # Non-ASCII is escaped only on Windows, where the console may not be UTF-8.
    print(json.dumps({"path": str(path)}, ensure_ascii=sys.platform == "win32"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
