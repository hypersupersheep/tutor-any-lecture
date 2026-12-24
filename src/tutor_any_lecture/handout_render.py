"""The typeset handout as a PDF: ``render_handout`` checks handout.md, measures its pages and prints them.

The browser runs twice. In the first pass, ``measure``, the page of ``handout_page.build_html`` sets its formulas,
places its map and its side notes, and reports every place where something does not fit, with its line of
handout.md. The second pass prints the page that the first one left, without its scripts: what was measured is
what is printed.
"""

from __future__ import annotations

import html
import json
import logging
import re
import sys
import unicodedata
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from . import handout_page, headless, render_assets
from .checks import CheckResult
from .conceptmap import load_map
from .handout import Handout, Problem, read_handout
from .handout_checks import HANDOUT, characters_without_font, validate_unit
from .markup import numbered_lines
from .plan import read_text
from .profile import load_profile
from .sheet import BROWSER_TIMEOUT_S
from .unit import UnitPaths
from .words import language

_STATUS_RE = re.compile(r'<div id="status">(.*?)</div>', re.DOTALL)
_DONE_RE = re.compile(r"done pages=[0-9]+ problems=[0-9]+")  # applied with fullmatch
_REPORT_RE = re.compile(r'<pre id="report">(.*?)</pre>', re.DOTALL)


class RenderFailed(ValueError):
    """The handout could not be rendered; the message is one line that says why."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"handout render: {reason}")


@dataclass(frozen=True)
class Measured:
    """The finished page and what its script reports of it; all lengths are in mm."""

    dom: str
    problems: list[Problem]
    warnings: list[Problem]
    pages: list[dict]  # {page, title}, and for a content page {used_mm, room_mm, notes_end_mm}
    maps: list[dict]   # {id, nodes, edges, curves} and the sizes of its columns, rows and gaps


def _read_report(dom: str) -> Measured:
    found = _REPORT_RE.search(dom)
    try:
        report = json.loads(html.unescape(found[1]) if found else "")
        problems, warnings = ([Problem(entry["line"], entry["text"]) for entry in report[name]]
                              for name in ("problems", "warnings"))
        return Measured(dom, problems, warnings, report["pages"], report["maps"])
    except (ValueError, KeyError, TypeError):
        raise RenderFailed("the page's report cannot be read") from None


def measure(browser: str, page: str, folder: Path, timeout: float) -> Measured:
    """Load ``page``, written to ``folder/page.html``, and read what does not fit.

    Problems are not an error here: the caller reads them. RenderFailed when the page or the browser fails."""
    file = Path(folder).absolute() / "page.html"
    file.write_text(page, encoding="utf-8", newline="\n")
    try:
        dom = headless.load_page(browser, file.as_uri(), ["--dump-dom"], timeout)
    except headless.HeadlessFailed as e:
        raise RenderFailed(str(e)) from None
    found = _STATUS_RE.search(dom)
    status = html.unescape(found[1]) if found else ""
    if status.startswith("error: "):
        raise RenderFailed(f"the page reported an error: {status.removeprefix('error: ')}")
    if not _DONE_RE.fullmatch(status):
        raise RenderFailed(f"the page did not finish rendering (status '{status}')")
    return _read_report(dom)


# ---- the fonts --------------------------------------------------------------------------


def _fetch(names: list[str]) -> dict[str, Path]:
    """The named render assets by name; one line on stderr comes before a download, which can take a while."""
    manifest = {asset.name: asset for asset in render_assets.load_manifest()}
    missing = [name for name in names if not render_assets.is_cached(manifest[name])]
    if missing:
        size = 6 if any(name.startswith("fonts/Noto") for name in missing) else 1  # in MB; the Chinese fonts have 5.3
        files = "1 file" if len(missing) == 1 else f"{len(missing)} files"
        print(f"handout render: fetching {files}, about {size} MB, once; after that a render works offline",
              file=sys.stderr)
    return dict(zip(names, render_assets.ensure(names)))


def _build(doc: Handout, m: dict | None, unit: Path, theme: str) -> str:
    """The page of the first pass, once every font file it needs is at hand."""
    pages = handout_page.build_pages(doc, m, unit)
    faces = handout_page.faces(theme, pages.html, doc.lang, pages.pen)
    return handout_page.build_html(doc, m, unit, theme, _fetch(handout_page.assets_of(faces)))


# ---- the PDF ----------------------------------------------------------------------------


def _count_pages(pdf: Path) -> int | None:
    """The number of pages of ``pdf``, None when there is no such file or it cannot be opened."""
    import pypdfium2  # it comes with pdfplumber

    if not pdf.exists():
        return None
    try:
        with closing(pypdfium2.PdfDocument(pdf)) as doc:
            return len(doc)
    except pypdfium2.PdfiumError:
        return None


def _print_pdf(browser: str, measured: Measured, folder: Path) -> Path:
    """The second pass: the measured page as a PDF in ``folder``, with as many pages as were measured."""
    page, pdf = folder / "print.html", folder / "out.pdf"
    page.write_text(headless.static_page(measured.dom, drop=("status", "report")), encoding="utf-8", newline="\n")
    flags = ["--no-pdf-header-footer", "--print-to-pdf-no-header", "--generate-pdf-document-outline",
             f"--print-to-pdf={pdf}"]
    try:
        headless.load_page(browser, page.as_uri(), flags, BROWSER_TIMEOUT_S)
    except headless.HeadlessFailed as e:
        raise RenderFailed(str(e)) from None
    printed = _count_pages(pdf)
    if printed is None:
        raise RenderFailed("the browser wrote no PDF")
    if printed != len(measured.pages):
        raise RenderFailed(f"the PDF has {printed} pages, expected {len(measured.pages)}")
    return pdf


# ---- the characters of the PDF ----------------------------------------------------------

# How the names of the pinned fonts begin inside a PDF, after the prefix of a subset.
PINNED_FONTS = ("KaTeX_", "Literata", "InstrumentSans", "LibertinusSerif", "FiraSans", "FiraMono", "NanumPen",
                "NotoSansSC", "NotoSerifSC")
_SUBSET_RE = re.compile(r"[A-Z]{6}\+")


def _printed_characters(pdf: Path) -> list[tuple[str, str]]:
    """Every character of ``pdf`` with the name of its font; none when the PDF cannot be read back."""
    import pdfplumber

    disabled = logging.root.manager.disable
    logging.disable()  # pdfminer logs what it finds odd about a font, and an unhandled line goes to stderr
    try:
        with pdfplumber.open(pdf) as doc:
            return [(char["text"], char["fontname"]) for page in doc.pages for char in page.chars]
    except Exception:  # pdfplumber and pdfminer raise many unrelated types; the PDF itself is good
        return []
    finally:
        logging.disable(disabled)


def _is_foreign(char: str, font: str) -> bool:
    return (len(char) == 1 and not char.isspace() and unicodedata.category(char) not in ("Cc", "Cf")
            and not _SUBSET_RE.sub("", font, count=1).startswith(PINNED_FONTS))


def foreign_characters(chars: Iterable[tuple[str, str]], text: str, known: Iterable[str]) -> str | None:
    """The warning about the characters that a font of this computer printed, None when there are none.

    ``chars`` are those of the PDF, each with its font's name, ``text`` is handout.md, and ``known`` holds the
    characters that the check ``characters`` has already named or counted."""
    foreign = sorted({char for char, font in chars if _is_foreign(char, font)} - set(known))
    if not foreign:
        return None
    lines = [(n, unicodedata.normalize("NFC", line)) for n, line in numbered_lines(text)]
    named = []
    for char in foreign:
        where = next((f", line {n}" for n, words in lines if char in words), "")
        named.append(f"'{char}' (U+{ord(char):04X}{where})")
    return ("these characters are in none of the handout's fonts, and a font of this computer prints them: "
            + ", ".join(named))


# ---- the command ------------------------------------------------------------------------


@dataclass(frozen=True)
class Rendered:
    path: Path
    pages: int  # the map pages counted
    theme: str


def _layout(status: str, found: list[Problem]) -> list[CheckResult]:
    """The entry of what the page reports, in line order and each detail once; none when it reports nothing."""
    lines = [str(Problem(line, " ".join(text.split()))) for line, text in sorted(found, key=lambda p: p.line)]
    return [CheckResult("layout", status, list(dict.fromkeys(lines)))] if lines else []


def render_handout(unit: Path, theme: str | None, force: bool, results: list[CheckResult]) -> Rendered | None:
    """Write handout.pdf into the unit, in ``theme`` or in that of the profile. None when something is wrong with it.

    What the checks and the page say is added to ``results`` as it is found, so that the caller has it also when
    this raises: FileExistsError for an existing PDF without ``force`` (the learner may have written on it), then
    BrowserMissing or AssetUnavailable when the machine lacks something, and RenderFailed when the page, the browser
    or the writing fails. Without a PDF the unit is left as it was.
    """
    paths = UnitPaths(Path(unit).absolute())
    target = paths.handout_pdf
    if target.exists() and not force:
        raise FileExistsError(f"{target} already exists; rerun with --force to replace it")
    results += validate_unit(paths.root)
    if any(result.status == "FAIL" for result in results):
        return None
    browser = headless.find_browser()
    if browser is None:
        raise headless.BrowserMissing()
    theme = theme or load_profile().handout_theme
    text = read_text(paths.handout, HANDOUT)
    doc, _ = read_handout(text)
    if language(doc.lang) is None:
        print(f"the words the tool adds are in English: there are none for '{doc.lang}' yet", file=sys.stderr)
    m = load_map(paths.map) if paths.map.exists() else None
    page = _build(doc, m, paths.root, theme)
    with headless.temp_folder() as work:
        measured = measure(browser, page, work, BROWSER_TIMEOUT_S)
        results += [*_layout("FAIL", measured.problems), *_layout("WARN", measured.warnings)]
        if measured.problems:
            return None
        pdf = _print_pdf(browser, measured, work)
        known = characters_without_font(doc, text, m, paths.root)
        foreign = foreign_characters(_printed_characters(pdf), text, known)
        if foreign:
            results.append(CheckResult("fonts", "WARN", [foreign]))
        try:
            headless.replace_file(pdf, target)
        except OSError as e:
            raise RenderFailed(f"could not write {target}: {e.strerror or e}") from None
    return Rendered(target, len(measured.pages), theme)
