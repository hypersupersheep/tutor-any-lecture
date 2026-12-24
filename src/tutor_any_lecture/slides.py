"""Slides: PDF pages, PowerPoint slides or photos of slides → sources/slides/pages.json, page numbers, and slide terms."""

from __future__ import annotations

import dataclasses
import hashlib
import io
import itertools
import json
import math
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import __version__
from .office import OfficePackage, child, children, local_name, namespace, namespaced_attribute
from .omml import to_latex
from .pagenumbers import number_every_page, printed_numbers
from .pdfjoin import JoinedPart, is_joined, join_pdfs, write_joined
from .pdfpage import FOOTER_RE, PageText, read_page
from .pdfpictures import picture_pages, visible_box
from .plan import read_json
from .source import SLIDE_PHOTO_SUFFIXES, SourceInfo, set_slide_digests, sha256_file, slide_digests
from .symbolfonts import shown_text
from .textstats import cjk_runs, cjk_script
from .transcript import AcquireError
from .unit import UnitPaths


@dataclass
class Page:
    n: int  # 1-based PDF page number, or the slide's position in a .pptx deck
    label: str | None  # the page's number as printed on it, or counted on from the pages before it; None: none found
    text: str
    image: str | None = None
    notes: str | None = None  # a .pptx slide's speaker notes ("" for none); None for a PDF page
    time: float | None = None  # the second of the recording the page is shown at, when known
    # How many equations ``text`` holds, as LaTeX between $ signs; None: none, or not known, so $ may be a price.
    formulas: int | None = None
    # On a .pptx slide, what ``text`` leaves out: {"pictures": P, "charts": C, "objects": O}; None: nothing, or not known.
    unread: dict | None = None
    has_picture: bool | None = None  # True: a PDF page with a picture, a drawing or a chart; None: none found
    # True: a PDF page whose words stand only in a picture, or in a font that does not tell its letters, and to
    # which nobody has given its text yet.
    words_in_picture: bool | None = None
    hidden: bool | None = None  # True: a .pptx slide that the slide show leaves out; None: any other page


def _last_nonempty_line(text: str) -> str | None:
    for line in reversed(text.split("\n")):
        if line.strip():
            return line
    return None


def _footer_labels(read: list[PageText]) -> list[str | None]:
    """The label of each page by its last line, "3/12" and nothing else; all ``None`` when these lines count no pages.

    They do when half the pages or more have one, all with the same total and none with a number
    above it, and at least half of the numbers are different. So a date ("12/11") on the title
    page, a fraction in a formula or a chapter's number on every page gives no label.
    """
    found = [FOOTER_RE.match(_last_nonempty_line(page.number_text) or "") for page in read]
    numbers = [int(footer[1]) for footer in found if footer]
    totals = {int(footer[2]) for footer in found if footer}
    if (2 * len(numbers) < len(read) or len(totals) != 1 or max(numbers) > max(totals)
            or 2 * len(set(numbers)) < len(numbers)):
        return [None] * len(read)
    return [footer[1] if footer else None for footer in found]


def _page_labels(read: list[PageText]) -> list[str | None]:
    """The label of each page of a PDF: the page's own number, never that of a slide inside a handout.

    In a deck whose numbers are found by their place (``pagenumbers``) every page has one, printed
    or counted on. In any other deck the last lines of the text give the labels, where they count
    the pages (``_footer_labels``). There, when half the pages or more hold several slides and one
    of these has no number, no page gets a label: the numbers of the other pages would count
    something else.
    """
    printed = printed_numbers([page.numbers for page in read])
    if any(number is not None for number in printed):
        return [str(number) for number in number_every_page(printed)]
    labels = _footer_labels(read)
    handout = [label for page, label in zip(read, labels) if page.slides > 1]
    if None in handout and 2 * len(handout) >= len(read):
        return [None] * len(read)
    return labels


# The picture of a PDF page in sources/slides/, as ``extract_pdf`` names it.
PAGE_PICTURE_RE = re.compile(r"page-[0-9]{3,}\.png")
# The longest side, in pixels, of a picture an agent is asked to read.
_LONGEST_SIDE = 2000
# Pillow warns above this many pixels and refuses a picture above twice as many. Its own limit, 89
# million, is for pictures from strangers; a phone's photo has up to 200 million.
_PHOTO_PIXELS = 300_000_000


def _draw_page(page) -> bytes | None:
    """The picture of what a viewer shows of a pdfplumber page, or ``None`` when it cannot be drawn.

    A PNG with 2000 px on its longer side.
    """
    left, top, right, bottom = visible_box(page)
    out = io.BytesIO()
    # Drawing (pypdfium2) and encoding (Pillow) raise many unrelated types, as opening a PDF does.
    try:
        # In pdfplumber's own order for to_image(width=...): a last bit more makes the picture a pixel larger.
        resolution = 72 * _LONGEST_SIDE / max(right - left, bottom - top)
        page.to_image(resolution=resolution, antialias=True).save(out)
    except Exception:
        return None
    return out.getvalue()


def _is_text_lost(unit: Path, read: list[PageText], wordless: set[int]) -> bool:
    """Whether the unit's pages hold text that the PDF cannot give back.

    That is the text of a photo or a key frame, and the text given to a page which ``read`` finds
    blank or in ``wordless``. A pages.json that cannot be read holds none.
    """
    try:
        old = load_pages(unit)
    except ValueError:
        return False
    if any(_is_own_image(p) and p.text.strip() for p in old):
        return True
    given = {p.n: p.text for p in old if p.text.strip() and not p.words_in_picture}
    return any(
        n in given and given[n] != found.text and (n in wordless or not found.text.strip())
        for n, found in enumerate(read, start=1)
    )


def _silent(line: str) -> None:
    """The default of ``say``: a caller that prints no line."""


def extract_pdf(pdf: Path, unit: Path, force: bool = False, say: Callable[[str], None] = _silent) -> list[Page]:
    """Read every page of ``pdf`` into the unit's pages.json and save a picture of each.

    ``pdfpage.read_page`` reads a page: a line printed twice once, turned text in its own
    direction, a handout with several slides a page slide by slide. One entry per page of the PDF,
    its ``label`` the number printed on the page (``_page_labels``). ``has_picture`` and
    ``words_in_picture`` come from ``pdfpictures.picture_pages``.

    The picture of page n is ``sources/slides/page-<n:03d>.png``; those of an earlier run go
    first, other files stay. A page that cannot be drawn keeps its text, and its ``image`` is
    ``None``.

    The PDF is opened and its text read before anything is created in the unit, so an
    unreadable file (not a PDF, damaged, encrypted) raises ``AcquireError`` and writes nothing.
    Text given to a photo, to a key frame or to a page that is blank or a picture stops the run
    (``FileExistsError``) unless ``force``.

    The PDF's sha256 goes into source.json's ``inputs_sha256``: a new slides-only
    source.json when the unit has none, else an entry added to the existing one (a
    malformed one raises ``ValueError`` before anything is written). ``say`` gets the line
    that names the slides which this deck replaces.
    """
    pdf = Path(pdf)
    if not pdf.is_file():
        raise FileNotFoundError(f"PDF not found: {pdf}")
    data = pdf.read_bytes()
    pages = _read_pdf(data, lambda n: pdf.name, UnitPaths(unit), force)
    _record_deck(UnitPaths(unit), {pdf.name: hashlib.sha256(data).hexdigest()}, pdf.stem, _pdf_tools(), say)
    return pages


def extract_joined_pdfs(
    pdfs: list[Path], unit: Path, force: bool = False, say: Callable[[str], None] = _silent
) -> tuple[list[Page], list[JoinedPart]]:
    """``extract_pdf`` for a deck in several PDFs, joined in the order given into ``sources/slides-joined.pdf``.

    Returns also where each file stands in it. Page n is the page of the joined file, and none has a
    ``label``: the numbers of the second file would start again. source.json gets one digest for each
    file given. The joined file is written once everything has been read; one of an earlier run is
    replaced, and any other file at its place stops the run before anything changes (``ValueError``).
    """
    pdfs = [Path(pdf) for pdf in pdfs]
    paths = UnitPaths(unit)
    data, parts = join_pdfs(pdfs, paths.slides_joined)
    everything = ", ".join(part.name for part in parts)
    pages = _read_pdf(
        data, lambda n: next((part.name for part in parts if part.first <= n <= part.last), everything),
        paths, force, joined_to=paths.slides_joined,
    )
    _record_deck(paths, {part.name: part.sha256 for part in parts}, pdfs[0].stem, _pdf_tools("pypdfium2"), say)
    return pages, parts


def _pdf_tools(*more: str) -> dict[str, str]:
    import importlib.metadata

    return {name: importlib.metadata.version(name) for name in ("pdfplumber", *more)}


def _read_pdf(
    data: bytes, file_of: Callable[[int], str], paths: UnitPaths, force: bool, joined_to: Path | None = None
) -> list[Page]:
    """The work of ``extract_pdf`` on the PDF ``data``, but for source.json.

    ``file_of`` gives the name of the file that page n came from, for an error; 0 stands for the whole PDF.
    With ``joined_to`` the PDF itself is written there too, before anything else in the unit changes.
    """
    if paths.source.exists():
        SourceInfo.read(paths.source)  # a malformed source.json stops the run here, unchanged

    import pdfplumber  # imported here so the rest of this module stays cheap to import

    try:
        doc = pdfplumber.open(io.BytesIO(data))
    # pdfplumber and pdfminer raise many unrelated types on a bad file (PdfminerException,
    # PSEOF, KeyError, zlib.error, ...); this try and the next hold only the calls that read the file.
    except Exception as e:
        raise AcquireError(f"{file_of(0)} is not a readable PDF") from e
    with doc:
        at = 0
        read: list[PageText] = []
        try:
            for at, page in enumerate(doc.pages, start=1):
                read.append(read_page(page))
            at = 0
            with_picture, wordless = map(set, picture_pages(doc.pages, [found.text for found in read]))
        except Exception as e:
            raise AcquireError(f"{file_of(at)} is not a readable PDF") from e

        if not force and _is_text_lost(paths.root, read, wordless):
            raise FileExistsError(f"{paths.pages} already holds page text; rerun with --force to replace it")
        paths.ensure()
        if joined_to is not None:
            write_joined(joined_to, data)
        slides_dir = paths.pages.parent
        slides_dir.mkdir(exist_ok=True)  # before the first picture or pages.json
        for old in slides_dir.iterdir():
            if PAGE_PICTURE_RE.fullmatch(old.name) and old.is_file():
                old.unlink()
        labels = [None] * len(read) if is_joined(data) else _page_labels(read)
        pages: list[Page] = []
        for n, (page, found, label) in enumerate(zip(doc.pages, read, labels), start=1):
            picture, image = _draw_page(page), None
            if picture is not None:
                image = f"page-{n:03d}.png"
                (slides_dir / image).write_bytes(picture)
            pages.append(Page(
                n, label, found.text, image,
                has_picture=n in with_picture or None, words_in_picture=n in wordless or None,
            ))

    write_pages(paths.pages, pages)
    return pages


# Keys left out of a pages.json entry when they are None, so a plain page's entry keeps its four keys.
_OMITTED_WHEN_NONE = ("notes", "time", "formulas", "unread", "has_picture", "words_in_picture", "hidden")


def write_pages(path: Path, pages: list[Page]) -> None:
    """Write ``pages`` to the pages.json at ``path``, creating its folder.

    The keys in ``_OMITTED_WHEN_NONE`` are written only where they are not ``None``.
    Every writer of pages.json goes through this function.
    """
    path = Path(path)
    payload = [
        {k: v for k, v in dataclasses.asdict(p).items() if not (k in _OMITTED_WHEN_NONE and v is None)}
        for p in pages
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def _named(names: list[str]) -> str:
    """Up to three file names, or the first and how many more there are."""
    return ", ".join(names) if len(names) <= 3 else f"{names[0]} and {len(names) - 1} more"


def _record_deck(
    paths: UnitPaths, digests: dict[str, str], title: str, tool_versions: dict,
    say: Callable[[str], None], given: list[str] | None = None,
) -> None:
    """Put the sha256 of the slide files into source.json, or write a slides-only source.json when there is none.

    ``say`` gets one line when source.json named other slide files. ``given`` are the photos as the
    learner named them: ``digests`` has the names of their copies, which other photos had before, so
    photos are other ones when their digests are.
    """
    if not paths.source.exists():
        SourceInfo(
            kind="slides-only",
            title=title,
            url=None,
            platform=None,
            duration=None,
            lecture_language=None,
            acquisition="slides",
            health={},
            tool_versions=tool_versions,
            inputs_sha256=digests,
        ).write(paths.source)
        return
    old = slide_digests(paths.source)
    set_slide_digests(paths.source, digests, title)
    is_other = old.keys() != digests.keys() if given is None else old != digests
    if old and is_other:
        say(f"{_named(given or list(digests))} replaces {_named(list(old))} as the slides of this unit")


# Placeholders whose text is not the slide's: the slide number, the date, the footer.
_SKIPPED_PLACEHOLDERS = frozenset({"sldNum", "dt", "ftr"})
# OMML, how an equation is stored: read as a whole (omml.to_latex), so its m:t is not taken for an a:t.
_MATH_NAMESPACES = frozenset({
    "http://schemas.openxmlformats.org/officeDocument/2006/math",
    "http://purl.oclc.org/ooxml/officeDocument/math",
})
_PRESENTATION = "ppt/presentation.xml"


def _placeholder_type(sp) -> str | None:
    """The ``p:ph`` type of a shape (``"obj"`` when the placeholder names none); ``None`` for no placeholder."""
    ph = child(child(child(sp, "nvSpPr"), "nvPr"), "ph")
    if ph is None:
        return None
    return ph.get("type", "obj")


def _first_choice(alternate):
    """The first ``mc:Choice`` of an ``mc:AlternateContent``; ``mc:Fallback`` is never read."""
    return child(alternate, "Choice")


@dataclass
class _Piece:
    """A part of one line: ordinary text, or the LaTeX of one equation."""

    text: str
    is_formula: bool = False
    is_raised: bool = False  # ordinary text that stands above the line


_Line = list[_Piece]


def _is_raised(run) -> bool:
    """Whether the ``baseline`` of a run's ``a:rPr`` is above 0: ``30000``, or ``30%`` in Strict OOXML."""
    properties = child(run, "rPr")
    if properties is None:
        return False
    try:
        return float(properties.get("baseline", "0").removesuffix("%")) > 0
    except ValueError:
        return False


# One raised letter is a power (2 to the n, e to the -x), but for the letters of an ordinal (1a, 2e, 3o).
_RAISED_LETTER_RE = re.compile(r"[-+\u2212\u2013]?[a-zA-Z]")
_ORDINAL_LETTERS = frozenset("aeo")


def _as_power(raised: str) -> str:
    """Raised text as ``^{…}``, its outer blanks outside, when it holds a digit or is one letter; else as it is.

    So 10 with a raised 10 is not read as 1010, while 19th and a trademark's TM stay plain.
    """
    power = raised.strip()
    if not re.search(r"\d", power) and (power in _ORDINAL_LETTERS or not _RAISED_LETTER_RE.fullmatch(power)):
        return raised
    before, _, after = raised.partition(power)
    return f"{before}^{{{power}}}{after}"


def _with_powers(line: _Line) -> _Line:
    """``line`` with each stretch of neighbouring raised pieces as one piece, read by ``_as_power``."""
    pieces: _Line = []
    for is_raised, group in itertools.groupby(line, key=lambda piece: piece.is_raised):
        if is_raised:
            pieces.append(_Piece(_as_power("".join(piece.text for piece in group))))
        else:
            pieces += group
    return pieces


def _paragraph_lines(p) -> list[_Line]:
    """One ``a:p``: the ``a:t`` of its runs and fields and its equations, a line ended at each ``a:br``.

    An equation (``m:oMath``) stands where it is in the paragraph; each one of an
    ``m:oMathPara`` is a line of its own. One that prints nothing adds nothing. A run set in a
    symbol font gives the signs it shows (``symbolfonts``), and a raised number is a power.
    """
    lines: list[_Line] = [[]]

    def walk(container, displayed: bool) -> None:
        for el in container:
            name = local_name(el.tag)
            if name == "oMath":
                latex = to_latex(el)
                if latex and displayed:
                    lines.extend([[_Piece(latex, is_formula=True)], []])
                elif latex:
                    lines[-1].append(_Piece(latex, is_formula=True))
            elif name == "oMathPara":
                walk(el, displayed=True)
            elif name == "AlternateContent":
                choice = _first_choice(el)
                if choice is not None:
                    walk(choice, displayed)
            elif namespace(el.tag) in _MATH_NAMESPACES:
                continue
            elif name == "m":  # a14:m, which holds an m:oMath or an m:oMathPara
                walk(el, displayed)
            elif name in ("r", "fld"):
                t = child(el, "t")
                if t is not None and t.text:
                    lines[-1].append(_Piece(shown_text(el, t.text), is_raised=_is_raised(el)))
            elif name == "br":
                lines.append([])

    walk(p, displayed=False)
    return [_with_powers(line) for line in lines]


def _body_lines(tx_body) -> list[_Line]:
    return [line for p in children(tx_body, "p") for line in _paragraph_lines(p)]


# A $ of ordinary text, with the backslash right before it, if any.
_DOLLAR_RE = re.compile(r"(\\?)\$")


def _print_line(line: _Line) -> str:
    """One line of a text that holds an equation: equations between ``$`` signs, every other ``$`` as ``\\$``.

    A ``$`` with no backslash before it always opens or closes an equation: ordinary text that
    ends in a backslash gets a space before a ``$``. An equation gets one after it when another
    equation or a digit follows, so that its last ``$`` reads as a closing one.
    """
    out = ""
    for is_formula, group in itertools.groupby(line, key=lambda piece: piece.is_formula):
        if is_formula:
            formulas = " ".join(f"${piece.text}$" for piece in group)
            out += f" {formulas}" if out.endswith("\\") else formulas
        else:
            text = _DOLLAR_RE.sub(lambda m: (m[1] and m[1] + " ") + "\\$", "".join(piece.text for piece in group))
            out += f" {text}" if out and text[0].isdecimal() else text
    return out


def _shapes(container):
    """The shapes in ``container`` (an spTree, a group, an mc:Choice) in document order.

    A group is not a shape but what it holds; of an ``mc:AlternateContent`` only the first Choice is read.
    """
    if container is None:
        return
    for el in container:
        name = local_name(el.tag)
        if name == "grpSp":
            yield from _shapes(el)
        elif name == "AlternateContent":
            yield from _shapes(_first_choice(el))
        else:
            yield el


def _graphic(frame, name: str):
    """The element ``name`` (``tbl``, ``chart``, ``relIds``) that a ``p:graphicFrame`` shows, or ``None``."""
    return child(child(child(frame, "graphic"), "graphicData"), name)


def _points(container):
    """The ``pt`` elements in ``container`` (a ptLst, an mc:Choice) in document order.

    PowerPoint puts a point that holds an equation in an ``mc:AlternateContent``: only its first Choice is read.
    """
    if container is None:
        return
    for el in container:
        name = local_name(el.tag)
        if name == "AlternateContent":
            yield from _points(_first_choice(el))
        elif name == "pt":
            yield el


def _source_order(cxn) -> int:
    """The place of a connection among those of its source; 0 when it names none that is a number."""
    try:
        return int(cxn.get("srcOrd", "0"))
    except ValueError:
        return 0


def _points_in_tree_order(data) -> list:
    """Every point of a SmartArt's data part once, in the order of the picture.

    The ``doc`` point is the root, and each ``parOf`` connection (the type of one that names none)
    makes a point the child of another. A point comes before its children, each with all below it.
    Points the tree does not reach come last, in the order of the file.
    """
    points = list(_points(child(data, "ptLst")))
    by_id: dict = {}
    for pt in points:
        by_id.setdefault(pt.get("modelId"), pt)
    below: dict = {}
    links = [cxn for cxn in children(child(data, "cxnLst"), "cxn") if cxn.get("type", "parOf") == "parOf"]
    for cxn in sorted(links, key=_source_order):
        if cxn.get("destId") in by_id:
            below.setdefault(cxn.get("srcId"), []).append(by_id[cxn.get("destId")])
    ordered: dict = {}  # used as an ordered set: a point under two others, or in a circle, comes once
    stack = [pt for pt in points if pt.get("type") == "doc"][:1]
    while stack:
        pt = stack.pop()
        if pt not in ordered:
            ordered[pt] = None
            stack += reversed(below.get(pt.get("modelId"), []))
    return list(ordered | dict.fromkeys(points))


def _smartart_lines(pkg: OfficePackage, rels: dict[str, tuple[str, str]], rel_ids) -> list[_Line]:
    """The text lines of a SmartArt diagram, from the data part that ``dgm:relIds`` names in ``r:dm``.

    The points of the data part in the order of its tree, without the ``pres`` ones, which hold no
    text of their own. A diagram whose data part is missing or broken has no text: it does not stop
    the deck.
    """
    rel = rels.get(namespaced_attribute(rel_ids, "dm"))
    if rel is None:
        return []
    try:
        data = pkg.xml(rel[1], required=False)
    except AcquireError:
        return []
    points = _points_in_tree_order(data)
    return [line for pt in points if pt.get("type") != "pres" for line in _body_lines(child(pt, "t"))]


def _tree_lines(tree, keep, smartart: dict) -> list[_Line]:
    """The text lines of the shapes in ``tree``, in document order.

    ``keep`` takes a shape's placeholder type and says whether its text is read. A table's cells
    are read row by row; ``smartart`` holds the lines of each SmartArt frame. Pictures, charts and
    embedded objects have no text here.
    """
    lines: list[_Line] = []
    for el in _shapes(tree):
        name = local_name(el.tag)
        if name == "sp":
            if keep(_placeholder_type(el)):
                lines += _body_lines(child(el, "txBody"))
        elif name == "graphicFrame":
            for row in children(_graphic(el, "tbl"), "tr"):
                for cell in children(row, "tc"):
                    lines += _body_lines(child(cell, "txBody"))
            lines += smartart.get(el, [])
    return lines


def _sp_tree(root):
    """The shape tree of a slide or notes slide, or ``None``."""
    return child(child(root, "cSld"), "spTree")


def _shape_text(tree, keep, smartart: dict) -> tuple[str, int]:
    """The text of the shape tree of a slide or notes slide, and the number of equations in it.

    Stripped lines, blank ones dropped, joined with "\\n". A text without an equation is as the
    slide has it, dollar signs included.
    """
    lines = _tree_lines(tree, keep, smartart)
    formulas = sum(piece.is_formula for line in lines for piece in line)
    if formulas:
        printed = [_print_line(line).strip() for line in lines]
    else:
        printed = ["".join(piece.text for piece in line).strip() for line in lines]
    return "\n".join(line for line in printed if line), formulas


# What a slide's text can leave out, as ``Page.unread`` counts it.
UNREAD_KINDS = ("pictures", "charts", "objects")


@dataclass
class _LeftOut:
    """What the text of one slide leaves out."""

    pictures: list[str | None]  # the image part of each picture; None when it names none
    charts: int = 0
    objects: int = 0


def _image_part(filled, rels: dict[str, tuple[str, str]]) -> str | None:
    """The image part of the ``blipFill`` in ``filled``: the target of its ``a:blip``'s ``r:embed``, or ``None``."""
    blip = child(child(filled, "blipFill"), "blip")
    rel = None if blip is None else rels.get(namespaced_attribute(blip, "embed"))
    return None if rel is None else rel[1]


def _is_sound(pic) -> bool:
    """Whether a ``p:pic`` is the icon of a sound."""
    properties = child(child(pic, "nvPicPr"), "nvPr")
    return any(child(properties, name) is not None for name in ("audioFile", "wavAudioFile"))


def _left_out(tree, rels: dict[str, tuple[str, str]], smartart: dict) -> _LeftOut:
    """The pictures, charts and other objects of a slide. SmartArt counts, as an object, only when it gave no text."""
    found = _LeftOut([])
    for el in _shapes(tree):
        name = local_name(el.tag)
        if name == "pic":
            if not _is_sound(el):
                found.pictures.append(_image_part(el, rels))
        elif name == "sp":
            properties = child(el, "spPr")
            if child(properties, "blipFill") is not None:
                found.pictures.append(_image_part(properties, rels))
        elif name == "graphicFrame":
            if _graphic(el, "chart") is not None:
                found.charts += 1
            elif _graphic(el, "tbl") is None and not any(
                piece.text.strip() for line in smartart.get(el, []) for piece in line
            ):
                found.objects += 1
        elif name == "contentPart":  # ink
            found.objects += 1
    return found


def _repeated_images(slides: list[_LeftOut]) -> set[str]:
    """The image parts of a logo or a background: on at least three slides, and on more than half of them."""
    shown_on = Counter(part for slide in slides for part in set(slide.pictures) if part is not None)
    return {part for part, count in shown_on.items() if count >= 3 and count * 2 > len(slides)}


def _unread(slide: _LeftOut, repeated: set[str]) -> dict | None:
    """``Page.unread`` of one slide, its pictures without the ``repeated`` ones."""
    pictures = sum(part not in repeated for part in slide.pictures)
    counts = dict(zip(UNREAD_KINDS, (pictures, slide.charts, slide.objects)))
    return counts if any(counts.values()) else None


def unread_totals(pages: list[Page]) -> dict:
    """``{kind: {"count": …, "pages": [n, …]}}`` over a deck, for each of ``UNREAD_KINDS``."""
    totals = {}
    for kind in UNREAD_KINDS:
        counts = {p.n: p.unread.get(kind, 0) for p in pages if p.unread is not None}
        totals[kind] = {"count": sum(counts.values()), "pages": sorted(n for n, count in counts.items() if count)}
    return totals


def _read_deck(pkg: OfficePackage) -> list[Page]:
    """Every slide of the deck, in the order of ``p:sldIdLst``, each ``r:id`` resolved through the relationships."""
    rels = pkg.relationships(_PRESENTATION)
    ids = children(child(pkg.xml(_PRESENTATION), "sldIdLst"), "sldId")
    if not ids:
        raise AcquireError(f"{pkg.name} has no slides")
    pages: list[Page] = []
    left_out: list[_LeftOut] = []
    for n, sld_id in enumerate(ids, start=1):
        rel = rels.get(namespaced_attribute(sld_id, "id"))  # r:id; the unqualified id is not read
        slide = pkg.xml(rel[1], required=False) if rel is not None and rel[0].endswith("/slide") else None
        if slide is None:
            raise AcquireError(f"{pkg.name} is not a readable .pptx file: slide {n} is missing")
        slide_rels = pkg.relationships(rel[1])
        tree = _sp_tree(slide)
        smartart = {
            el: _smartart_lines(pkg, slide_rels, _graphic(el, "relIds"))
            for el in _shapes(tree) if _graphic(el, "relIds") is not None
        }
        text, formulas = _shape_text(tree, lambda kind: kind not in _SKIPPED_PLACEHOLDERS, smartart)
        notes = ""
        for rel_type, target in slide_rels.values():
            if rel_type.endswith("/notesSlide"):
                notes_slide = pkg.xml(target, required=False)
                if notes_slide is not None:
                    notes, _ = _shape_text(_sp_tree(notes_slide), lambda kind: kind == "body", {})
                break
        hidden = slide.get("show") in ("0", "false") or None
        pages.append(Page(n, None, text, None, notes, formulas=formulas or None, hidden=hidden))
        left_out.append(_left_out(tree, slide_rels, smartart))
    repeated = _repeated_images(left_out)
    for page, slide_left_out in zip(pages, left_out):
        page.unread = _unread(slide_left_out, repeated)
    return pages


def extract_pptx(pptx: Path, unit: Path, say: Callable[[str], None] = _silent) -> list[Page]:
    """Read every slide of ``pptx`` into the unit's pages.json: text (SmartArt too) and speaker notes, no images.

    Equations stand in the text as LaTeX between ``$`` signs; ``formulas`` counts a slide's. A
    power typed as raised text is ``^{…}``, which counts as no equation.
    ``unread`` counts the pictures, charts and objects that a slide's text leaves out. A slide that
    the slide show leaves out is read as any other, and ``hidden`` marks it.

    The whole deck is read before anything is created in the unit, so a broken file
    (not a zip, password-protected, a missing or damaged part) raises ``AcquireError``
    and writes nothing; only a SmartArt diagram that cannot be read is passed over.
    source.json and ``say`` are handled as ``extract_pdf`` handles them.
    """
    pptx = Path(pptx)
    if not pptx.is_file():
        raise FileNotFoundError(f"PPTX not found: {pptx}")
    paths = UnitPaths(unit)
    if paths.source.exists():
        SourceInfo.read(paths.source)  # a malformed source.json stops the run here, unchanged
    with OfficePackage(pptx, ".pptx") as pkg:
        pages = _read_deck(pkg)
    paths.ensure()
    write_pages(paths.pages, pages)
    _record_deck(paths, {pptx.name: sha256_file(pptx)}, pptx.stem, {"tutor-any-lecture": __version__}, say)
    return pages


# The copy of a photo of a slide in sources/slides/, as ``extract_photos`` names it.
PHOTO_COPY_RE = re.compile(r"photo-[0-9]{3,}\.(?:jpg|png)")
# EXIF orientations 2 to 8 mean the camera stored the picture mirrored or turned.
_ORIENTATION_TAG = 0x0112
# Pillow reads a JPEG that holds more than one image (a phone's HDR gain map) as MPO.
_SUFFIX_OF_FORMAT = {"JPEG": "jpg", "MPO": "jpg", "PNG": "png"}


def _natural_key(name: str) -> list:
    """``IMG_2`` before ``IMG_10``: digit runs compare as numbers, the rest without letter case.

    ``re.split`` with a group gives text at even places and digits at odd ones, so two keys
    never compare a number with text.
    """
    return [int(part) if i % 2 else part.casefold() for i, part in enumerate(re.split(r"([0-9]+)", name))]


def photo_order(paths) -> list[Path]:
    """``paths`` in natural file-name order; equal keys are ordered by the whole path."""
    return sorted((Path(p) for p in paths), key=lambda p: (_natural_key(p.name), str(p)))


def _check_photo_names(photos: list[Path]) -> None:
    """The checks that need no image read: suffix, existence, a photo given twice."""
    for photo in photos:
        suffix = photo.suffix.lower()
        if suffix == ".heic":
            raise ValueError(f"{photo.name}: HEIC photos are not read; export them as JPEG or PNG")
        if suffix not in SLIDE_PHOTO_SUFFIXES:
            raise ValueError(f"{photo.name}: photos must be JPEG or PNG (.jpg, .jpeg, .png)")
        if not photo.is_file():
            raise FileNotFoundError(f"photo not found: {photo}")
    seen: set[Path] = set()
    for photo in photos:
        resolved = photo.resolve()
        if resolved in seen:
            raise ValueError(f"the same photo is given twice: {photo.name}")
        seen.add(resolved)


def _photo_copy(photo: Path, data: bytes) -> tuple[bytes, str]:
    """The bytes of the copy of one photo and its suffix (``jpg`` or ``png``, from its format).

    A photo stored turned (EXIF orientation 2 to 8) or longer than 2000 px is re-encoded:
    upright, scaled to 2000 px on its longer side, JPEG at quality 90 or PNG. Any other photo
    is copied byte for byte. A file Pillow cannot open or verify, or one that is neither a
    JPEG nor a PNG, raises ``AcquireError``.
    """
    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = _PHOTO_PIXELS
    unreadable = f"{photo.name} is not a readable JPEG or PNG image"
    # Pillow raises many unrelated types on a bad file (UnidentifiedImageError, SyntaxError,
    # OSError, struct.error, ...); these tries hold only Pillow calls.
    try:
        with Image.open(io.BytesIO(data)) as image:
            fmt = image.format
            image.verify()
    except Exception as e:
        raise AcquireError(unreadable) from e
    if fmt not in _SUFFIX_OF_FORMAT:
        raise AcquireError(unreadable)
    suffix = _SUFFIX_OF_FORMAT[fmt]
    try:
        with Image.open(io.BytesIO(data)) as image:  # verify() leaves the image unusable: open it again
            turned = image.getexif().get(_ORIENTATION_TAG) in range(2, 9)
            if not turned and max(image.size) <= _LONGEST_SIDE:
                return data, suffix
            upright = ImageOps.exif_transpose(image)
        if max(upright.size) > _LONGEST_SIDE:
            scale = _LONGEST_SIDE / max(upright.size)
            size = (max(1, round(upright.width * scale)), max(1, round(upright.height * scale)))
            upright = upright.resize(size, Image.Resampling.LANCZOS)
        out = io.BytesIO()
        if suffix == "jpg":  # an MPO keeps only its first image, as a plain JPEG
            upright.save(out, "JPEG", quality=90)
        else:
            upright.save(out, "PNG")
    except Exception as e:
        raise AcquireError(unreadable) from e
    return out.getvalue(), suffix


def extract_photos(photos, unit: Path, force: bool = False, say: Callable[[str], None] = _silent) -> list[Page]:
    """Copy one or more photos of slides into the unit's sources/slides/ and write pages.json.

    Page k is the k-th photo in natural file-name order (``photo_order``), copied to
    ``photo-<k:03d>.jpg`` or ``.png``; its text stays empty until ``set_page_text`` gives it.
    Every photo is checked and read into memory before the unit changes, so an error
    (``ValueError``, ``FileNotFoundError``, ``AcquireError``) writes nothing, and a photo that
    lives in sources/slides/ survives the removal of the old copies. Page text already given
    stops the run (``FileExistsError``) unless ``force``. source.json records the sha256 of
    each original photo under its copy's name: a new slides-only one when the unit has none,
    else in place of the slide entries of the existing one, and then ``say`` gets the line that
    names the slides which these photos replace.
    """
    import PIL

    given = [Path(p) for p in photos]
    _check_photo_names(given)
    ordered = photo_order(given)
    copies = []
    for k, photo in enumerate(ordered, start=1):
        data = photo.read_bytes()
        copy, suffix = _photo_copy(photo, data)
        copies.append((f"photo-{k:03d}.{suffix}", copy, hashlib.sha256(data).hexdigest()))

    paths = UnitPaths(unit)
    if paths.source.exists():
        SourceInfo.read(paths.source)  # a malformed source.json stops the run here, unchanged
    existing = load_pages(unit)  # a malformed pages.json stops the run here, unchanged
    if not force and any(p.text.strip() for p in existing):
        raise FileExistsError(f"{paths.pages} already holds page text; rerun with --force to replace it")

    paths.ensure()
    slides_dir = paths.pages.parent
    slides_dir.mkdir(exist_ok=True)  # before the first copy
    for old in slides_dir.iterdir():
        if PHOTO_COPY_RE.fullmatch(old.name) and old.is_file():
            old.unlink()
    pages: list[Page] = []
    for k, (name, copy, _) in enumerate(copies, start=1):
        (slides_dir / name).write_bytes(copy)
        pages.append(Page(k, None, "", name))
    write_pages(paths.pages, pages)

    _record_deck(
        paths, {name: digest for name, _, digest in copies}, ordered[0].absolute().parent.name,
        {"Pillow": PIL.__version__}, say, given=[photo.name for photo in ordered],
    )
    return pages


def _read_page_text(path: Path) -> str:
    """The text an agent wrote for one page: UTF-8 (a BOM allowed), line ends made ``\\n``, stripped."""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"text file not found: {path}")
    try:
        text = path.read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError(f"{path.name} is not UTF-8 text") from None
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        raise ValueError(f"{path.name} holds no text")
    return text


def set_page_text(
    unit: Path, n: int | tuple[int, int], text_file: Path, time: float | None = None, force: bool = False
) -> list[Page]:
    """Give page ``n`` of the unit's pages.json the text in ``text_file`` (and its ``time``, when given).

    ``n`` may be a run of pages, ``(first, last)``: each gets the whole text, or none does.
    Any page may be given, from photos, a PDF or a deck. The page's ``formulas`` goes, because it
    counts the equations of the text that is replaced, and so does ``words_in_picture``; every
    other key of every entry stays. A page that already has text is replaced only with ``force``
    (else ``FileExistsError``); the few letters of a page with ``words_in_picture`` are no such text.
    Returns every page, as written.
    """
    first, last = n if isinstance(n, tuple) else (n, n)
    text = _read_page_text(text_file)
    path = UnitPaths(unit).pages
    if not path.is_file():
        raise FileNotFoundError(f"{path} not found; run slides --photos or slides --pdf first")
    pages = load_pages(unit)
    by_number = {p.n: p for p in pages}
    for number in range(first, last + 1):
        if number not in by_number:
            raise ValueError(f"pages.json has no page {number}")
    given = [by_number[number] for number in range(first, last + 1)]
    have_text = [p.n for p in given if p.text.strip() and not p.words_in_picture]
    if have_text and not force:
        named = f"page {have_text[0]} already has" if len(have_text) == 1 else (
            f"pages {page_ranges(have_text)} already have")
        raise FileExistsError(f"{named} text; rerun with --force to replace it")
    for page in given:
        page.text, page.formulas, page.words_in_picture = text, None, None
        if time is not None:
            page.time = float(time)
    write_pages(path, pages)
    return pages


def remaining_pages(pages: list[Page]) -> list[int]:
    """The ``n`` of the pages that wait for the text an agent reads in their image, ascending.

    These are the pages with ``words_in_picture``, and the photos without text. A page of a PDF
    that has a picture but no text can be a blank one, so it does not wait. Nor does a key frame:
    an agent reads the ones it uses.
    """
    return sorted(p.n for p in pages if not is_key_frame(p) and (p.words_in_picture or _is_unread_image(p)))


def is_key_frame(page: Page) -> bool:
    """Whether the page is a key frame of the recording. A photo is none, also when it has a ``time``."""
    return page.image is not None and page.image.startswith("../keyframes/")


def _is_own_image(page: Page) -> bool:
    """Whether the page is an image of its own, a photo or a key frame, not the picture of a PDF page."""
    return page.image is not None and not PAGE_PICTURE_RE.fullmatch(page.image)


def _is_unread_image(page: Page) -> bool:
    """Whether the page is an image of its own that has no text yet."""
    return _is_own_image(page) and not page.text.strip()


def load_pages(unit: Path) -> list[Page]:
    """The pages stored in the unit's pages.json, or ``[]`` when there is none."""
    path = UnitPaths(unit).pages
    if not path.exists():
        return []
    data = read_json(path, "pages.json")
    if not isinstance(data, list):
        raise ValueError("pages.json: the top level must be a list of pages")
    return [_page(d, k) for k, d in enumerate(data)]


def _page(d, k: int) -> Page:
    """One entry of pages.json; a missing key or a wrong type raises ValueError("pages.json: …")."""
    where = f"pages.json: entry {k}"
    if not isinstance(d, dict):
        raise ValueError(f"{where} is not an object")
    missing = [key for key in ("n", "label", "text") if key not in d]
    if missing:
        raise ValueError(f"{where} is missing {', '.join(missing)}")
    if not isinstance(d["n"], int) or isinstance(d["n"], bool):
        raise ValueError(f"{where}: n must be a whole number, got {d['n']!r}")
    for key in ("label", "image", "notes"):
        if not isinstance(d.get(key), (str, type(None))):
            raise ValueError(f"{where}: {key} must be text or null, got {d[key]!r}")
    if d["label"] is not None and not d["label"].isdecimal():
        raise ValueError(f"{where}: label must be digits or null, got {d['label']!r}")
    if not isinstance(d["text"], str):
        raise ValueError(f"{where}: text must be text, got {d['text']!r}")
    time = d.get("time")
    if time is not None:
        # bool is a subclass of int, but true/false is not a time.
        if isinstance(time, bool) or not isinstance(time, (int, float)) or not math.isfinite(time) or time < 0:
            raise ValueError(f"{where}: time must be seconds (a number from 0) or null, got {time!r}")
        time = float(time)
    formulas = d.get("formulas")
    if formulas is not None and (isinstance(formulas, bool) or not isinstance(formulas, int) or formulas < 0):
        raise ValueError(f"{where}: formulas must be a whole number or null, got {formulas!r}")
    unread = d.get("unread")
    if unread is not None and not (
        isinstance(unread, dict)
        and all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in unread.values())
    ):
        raise ValueError(f"{where}: unread must be an object of counts or null, got {unread!r}")
    for key in ("has_picture", "words_in_picture", "hidden"):
        if not isinstance(d.get(key), (bool, type(None))):
            raise ValueError(f"{where}: {key} must be true, false or null, got {d[key]!r}")
    return Page(
        d["n"], d["label"], d["text"], d.get("image"), d.get("notes"), time=time, formulas=formulas, unread=unread,
        has_picture=d.get("has_picture") or None, words_in_picture=d.get("words_in_picture") or None,
        hidden=d.get("hidden") or None,
    )


# An equation in the text of a page that counts formulas. A backslash takes the next
# character with it, so a \$ inside an equation does not end it.
_FORMULA_RE = re.compile(r"(?<!\\)\$(?:\\.|[^$\\\n])+\$")


def page_words(page: Page) -> str:
    """The text of ``page`` as words: each equation one space, ``\\$`` a plain dollar sign.

    Only for a page whose ``formulas`` is above 0; the text of any other page is returned as
    it is, because its dollar signs may be prices.
    """
    if not page.formulas:
        return page.text
    return _FORMULA_RE.sub(" ", page.text).replace("\\$", "$")


def page_ranges(numbers) -> str:
    """Page numbers, ascending, as text: ``1-2, 4`` for 1, 2 and 4."""
    runs: list[list[int]] = []
    for n in numbers:
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    return ", ".join(str(first) if first == last else f"{first}-{last}" for first, last in runs)


def _slide_numbers(pages: list[Page]) -> list[int]:
    """The slide number of each page: its label when it has one, else its place in the file."""
    return [int(p.label) if p.label is not None else p.n for p in pages]


def max_label(pages: list[Page]) -> int:
    """The highest slide number; 0 without pages."""
    return max(_slide_numbers(pages), default=0)


def min_label(pages: list[Page]) -> int:
    """The lowest slide number; 1 without pages."""
    return min(_slide_numbers(pages), default=1)


def _strip_outer(chunk: str) -> str:
    """Drop leading and trailing characters that are not letters or digits."""
    start, end = 0, len(chunk)
    while start < end and not chunk[start].isalnum():
        start += 1
    while end > start and not chunk[end - 1].isalnum():
        end -= 1
    return chunk[start:end]


def _term_class(token: str) -> int | None:
    """1: inner capital or a digit (GBM, Black-Scholes, L2); 2: a word of 6+ letters; else None."""
    if any(c.isupper() for c in token[1:]) or any(c.isdigit() for c in token):
        return 1
    if token.isalpha() and len(token) >= 6:
        return 2
    return None


def _pieces(chunk: str) -> list[tuple[str, bool]]:
    """``chunk`` cut into maximal stretches of CJK letters (True) and of other characters (False)."""
    pieces: list[tuple[str, bool]] = []
    for ch in chunk:
        cjk = cjk_script(ch) is not None
        if pieces and pieces[-1][1] == cjk:
            pieces[-1] = (pieces[-1][0] + ch, cjk)
        else:
            pieces.append((ch, cjk))
    return pieces


def _chunk_terms(chunk: str) -> list[tuple[str, int]]:
    """The terms of one whitespace chunk, in order, with their class.

    A stretch of other characters goes through the Latin rules (outer strip, then
    ``_term_class``). A stretch of CJK letters is cut into its runs of one script; a run of
    2 to 10 characters that is not hiragana is a class 2 term, as written. Unclassed tokens
    are not recorded, so they never block a later spelling.
    """
    terms: list[tuple[str, int]] = []
    for piece, cjk in _pieces(chunk):
        if not cjk:
            token = _strip_outer(piece)
            cls = _term_class(token) if token else None
            if cls is not None:
                terms.append((token, cls))
            continue
        for run, script in cjk_runs(piece):
            if script != "hiragana" and 2 <= len(run) <= 10:
                terms.append((run, 2))
    return terms


# A power in the text of a slide, as ``_as_power`` writes it.
_POWER_RE = re.compile(r"\^\{[^}\n]*\}")


def term_list(pages: list[Page]) -> list[str]:
    """Distinctive slide terms, uncapped: class 1 in first-seen order, then class 2.

    Equations (``page_words``) and powers are left out. Each whitespace chunk is read as pieces
    (``_chunk_terms``), so a deck in Chinese, Japanese or Korean gives its runs of one script
    between punctuation as terms.
    """
    seen: set[str] = set()
    by_class: dict[int, list[str]] = {1: [], 2: []}
    for page in pages:
        lines = _POWER_RE.sub("", page_words(page)).split("\n")
        # Skip the footer line ("3/12"), tested on the text itself rather than page.label.
        for i in range(len(lines) - 1, -1, -1):
            if lines[i].strip():
                if FOOTER_RE.match(lines[i]):
                    lines = lines[:i] + lines[i + 1:]
                break
        for line in lines:
            for chunk in line.split():
                for token, cls in _chunk_terms(chunk):
                    key = token.casefold()
                    if key in seen:
                        continue
                    seen.add(key)
                    by_class[cls].append(token)
    return by_class[1] + by_class[2]


def slide_terms(pages: list[Page], limit_chars: int = 200) -> str:
    """Slide terms joined by ", ", at most ``limit_chars`` long, never cutting a term."""
    out = ""
    for term in term_list(pages):
        candidate = f"{out}, {term}" if out else term
        if len(candidate) > limit_chars:
            break
        out = candidate
    return out
