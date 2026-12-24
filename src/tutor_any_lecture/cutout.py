"""``slides figure``: cut a picture out of a page of the unit into its ``figures/``, for the note to show."""

from __future__ import annotations

import io
from pathlib import Path

from .slides import Page, load_pages, max_label
from .unit import UnitPaths

# LEFT, TOP, RIGHT, BOTTOM in percent of the picture's width and height.
Box = tuple[float, float, float, float]
WHOLE_PICTURE: Box = (0.0, 0.0, 100.0, 100.0)

# A pixel differs from the edge colour when the gray value of the difference is above this.
_SAME_COLOUR = 18
# So many pixels stay round what differs from the edge colour.
_MARGIN = 16
# A box with fewer pixels than this on a side shows nothing.
_SHORTEST_SIDE = 16
_WIDEST = 1600
# Pillow's names for a photo (an MPO is a JPEG with a second image): saved as PNG it would be several megabytes.
_JPEG_FORMATS = ("JPEG", "MPO")


def page_with_picture(unit: Path, n: int) -> Page:
    """Page ``n`` of the unit's pages.json, which must have a picture."""
    path = UnitPaths(unit).pages
    if not path.is_file():
        raise FileNotFoundError(f"{path} not found; run slides --photos or slides --pdf first")
    page = next((p for p in load_pages(unit) if p.n == n), None)
    if page is None:
        raise ValueError(f"pages.json has no page {n}")
    if page.image is None:
        raise ValueError(f"page {n} has no picture: run slides --pdf F --unit DIR again, "
                         "or ask for a PDF export of a .pptx deck")
    return page


def read_picture(unit: Path, page: Page):
    """(the picture of ``page`` as RGB, transparent parts laid on white; whether it is a JPEG).

    ``ValueError`` when it is missing or cannot be read."""
    from PIL import Image

    # Pillow raises many unrelated types on a bad file (UnidentifiedImageError, SyntaxError, OSError, ...).
    try:
        with Image.open(UnitPaths(unit).pages.parent / page.image) as image:
            layer = image.convert("RGBA")  # reads the whole file
            ground = Image.new("RGBA", layer.size, "white")
            return Image.alpha_composite(ground, layer).convert("RGB"), image.format in _JPEG_FORMATS
    except Exception as e:
        raise ValueError(f"page {page.n}: its picture {page.image} is missing or cannot be read; "
                         "run the slides command that made it again") from e


def _cut(image, box: Box):
    """The part of ``image`` in ``box`` without its edges of one colour, or None when it shows nothing."""
    from PIL import Image, ImageChops

    left, top, right, bottom = box
    width, height = image.size
    part = image.crop((round(width * left / 100), round(height * top / 100),
                       round(width * right / 100), round(height * bottom / 100)))
    if min(part.size) < _SHORTEST_SIDE:
        return None
    edge = Image.new("RGB", part.size, part.getpixel((1, 1)))
    differs = ImageChops.difference(part, edge).convert("L").point(lambda gray: 255 if gray > _SAME_COLOUR else 0)
    shown = differs.getbbox()
    if shown is None:
        return None
    part = part.crop((max(0, shown[0] - _MARGIN), max(0, shown[1] - _MARGIN),
                      min(part.width, shown[2] + _MARGIN), min(part.height, shown[3] + _MARGIN)))
    if part.width > _WIDEST:
        part = part.resize((_WIDEST, max(1, round(part.height * _WIDEST / part.width))), Image.Resampling.LANCZOS)
    return part


def cut_picture(unit: Path, n: int, name: str, box: Box = WHOLE_PICTURE, force: bool = False) -> dict:
    """Cut ``box`` out of the picture of page ``n`` (its ``n`` in pages.json) into ``figures/<name>``.

    The file is a JPEG when the page's picture is one, else a PNG. Returns what ``slides figure``
    prints: the page, the slide number to cite, the file, its size in pixels and the Markdown line
    that shows it. A page without a picture that can be read, or a cut that shows nothing, raises
    ``ValueError``; an existing file raises ``FileExistsError`` unless ``force``. Then nothing is written.
    """
    page = page_with_picture(unit, n)
    image, is_jpeg = read_picture(unit, page)
    picture = _cut(image, box)
    if picture is None:
        raise ValueError(f"page {n}: the cut shows nothing; choose another --box or --page")

    in_unit = f"figures/{name}.{'jpg' if is_jpeg else 'png'}"
    target = UnitPaths(unit).root / in_unit
    if target.exists() and not force:
        raise FileExistsError(f"{target} already exists; rerun with --force to replace it")
    out = io.BytesIO()
    if is_jpeg:
        picture.save(out, "JPEG", quality=90)
    else:
        picture.save(out, "PNG", optimize=True)
    target.parent.mkdir(exist_ok=True)
    target.write_bytes(out.getvalue())
    return {
        "page": n,
        "slide": max_label([page]),  # of one page: its label, or its n without one
        "path": str(target),
        "in_unit": in_unit,
        "width": picture.width,
        "height": picture.height,
        "markdown": f"![]({in_unit})",
    }
