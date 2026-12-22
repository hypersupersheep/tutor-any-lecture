"""The figure of the bundled handout samples, computed and written as SVG.

    python tools/sample_figures.py --out src/tutor_any_lecture/data/sample/figures

It writes growth.svg into DIR: 100 at 5% over ten years, compound interest as a solid line and
simple interest as a dashed one. The figure holds numbers and no words, so the English and the
Chinese sample show the same file. Its colours are the handout's own variables. It uses the
standard library only.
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write the figure of the bundled handout samples.")
    parser.add_argument("--out", type=Path, required=True, metavar="DIR", help=f"the folder that gets {NAME}")
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / NAME
    path.write_text(growth_svg(), encoding="utf-8", newline="\n")
    # Non-ASCII is escaped only on Windows, where the console may not be UTF-8.
    print(json.dumps({"path": str(path)}, ensure_ascii=sys.platform == "win32"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
