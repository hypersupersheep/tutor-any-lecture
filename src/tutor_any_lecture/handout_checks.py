"""The checks of ``handout validate``: the unit's handout.md, before any browser starts.

``validate_unit`` reads the file with ``handout.read_handout`` and holds it against the unit: the
map, the citations and quotations, the figures, the characters of the pinned fonts and the limits.
"""

from __future__ import annotations

import json
import math
import os
import re
import unicodedata
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from importlib import resources
from pathlib import Path
from typing import NamedTuple

from . import citations
from .checks import CheckResult
from .conceptmap import load_map, validate_map
from .handout import (Block, Code, Figure, GridRow, Handout, MapSection, Page, Problem, all_parts, correction_lines,
                      item_fields, page_fields, read_handout, text_fields)
from .handout_page import figure_text
from .markup import LINK_RE, MASK, Node, code_points, count, mask_formulas, numbered_lines
from .notecheck import cited_quotes
from .plan import load_plan, read_text
from .slides import max_label, min_label
from .textstats import cjk_range_script
from .unit import UnitPaths
from .verify import (DURATION_UNKNOWN, MISSING_TRANSCRIPT, LectureFacts, check_quote_source, lecture_facts,
                     time_in_slides_only)

HANDOUT = "handout.md"
MAX_COLUMNS, MAX_ROWS = 5, 6  # of the grid of one map page; conceptmap.MAX_VIEW_NODES limits its nodes
MAX_PAGES = 12
NOTE_WORDS = 34
PAGE_WORDS = 190      # what a page is meant to hold
MAX_PAGE_WORDS = 200  # above it the check warns
# The title of a page and of a map page: what is said to fit on one line, and the most that brings no warning.
TITLE_ROOM, MAP_TITLE_ROOM = (60, 62), (90, 94)

# ---- the blocks of a page ---------------------------------------------------------------


def _unsupported(page: Page) -> Iterator[Block]:
    """The theorem blocks that no proof follows before the next one or the end of the page."""
    waiting = None
    for item in page.items:
        if waiting and item.kind == "theorem":
            yield waiting
        if item.kind in ("theorem", "proof"):
            waiting = item if item.kind == "theorem" else None
    if waiting:
        yield waiting


def _has_solution(example: Block) -> bool:
    """Whether something stands below its ``---`` in the column itself, not at the right."""
    kinds = [part.kind for part in example.parts]
    below = example.parts[kinds.index("solution") + 1:] if "solution" in kinds else []
    return any(not getattr(part, "right", False) for part in below)


def _pages_without(doc: Handout, problems: list[Problem]) -> Iterator[Page]:
    """The pages on whose lines none of ``problems`` stands."""
    ends = [page.line for page in doc.pages[1:]] + [math.inf]
    for page, end in zip(doc.pages, ends):
        if not any(page.line <= problem.line < end for problem in problems):
            yield page


def _markup_warnings(doc: Handout, problems: list[Problem]) -> Iterator[Problem]:
    """What the writing contract asks of every page and the markup alone does not need.

    A page with one of ``problems``, those of the markup, is left out: the advice may only follow from its mistake."""
    for page in _pages_without(doc, problems):
        for block in _unsupported(page):
            yield Problem(block.line, f"{block.name.raw or 'this theorem'} has no proof below it; add ::: proof, "
                                      "or what supports it as ::: proof Evidence")
        for item in page.items:
            if item.kind == "example" and not _has_solution(item):
                yield Problem(item.line, "this example has no solution; write --- and the answer below the question")
        corrected = correction_lines(page)
        if corrected and not any(note.pen for item in page.items for note in item.notes):
            yield Problem(corrected[0], "this page corrects a slip and no red note (>>) says where the slip stands")


# Marks of other files that an agent brings along: a list, a heading, code, a line break, TeX outside a formula.
# In "\n" the backslash begins no TeX, and none does in a path.
_TYPED_RE = re.compile(r"^(?:[-*]|#{3,})(?=\s)|`|<br\s*/?>|\\[(\[%]|(?<![A-Za-z:\\])\\[A-Za-z]{2,}")
# What stands behind a backslash in a formula and hardly in a path: a Greek letter, a sign, a command with "{".
_TEX_NAME = (
    r"(?:(?:alpha|beta|[Gg]amma|[Dd]elta|(?:var)?epsilon|zeta|eta|(?:var)?theta|Theta|iota|kappa|[Ll]ambda|mu|nu|[Xx]i|"
    r"[Pp]i|rho|[Ss]igma|tau|[Uu]psilon|(?:var)?phi|Phi|chi|[Pp]si|[Oo]mega|times|cdot|infty)(?![A-Za-z])|[A-Za-z]+\{)"
)
# A path such as "C:\Program Files (x86)\Common Files". A letter before the drive makes a word of it ("Model:\(a\)"),
# and "\(" and "\[" begin a formula. The path goes on at a backslash right after a letter, a digit or ")", so that a
# TeX command after a space behind the path is still found; behind a space it does not go on at a TeX name ("2\sigma").
_PATH_RE = re.compile(
    r"(?<![A-Za-z])[A-Za-z]:\\+(?![\\(\[])"
    rf"(?:[^\\\s]*(?<=[\w)])\\+|[^\\\n]*(?<=[\w)])\\+(?!\\|{_TEX_NAME}))*[^\\\n]*"
)


def _typed_mark(raw: str) -> re.Match | None:
    """The first mark in the text of a line that a page prints as it is typed."""
    return _TYPED_RE.search(_PATH_RE.sub(lambda path: path[0].replace("\\", "/"), mask_formulas(raw)))


def _typed_marks(doc: Handout, problems: list[Problem]) -> Iterator[Problem]:
    """The first mark of each text that the pages print as it is typed; a line with one of ``problems`` is left out."""
    faulty = {problem.line for problem in problems}
    for text in (text for texts in text_fields(doc) for text in texts):
        if text.line not in faulty and (mark := _typed_mark(text.raw)):
            instead = ("outside a formula a % needs no backslash" if mark[0] == r"\%" else
                       "a formula stands in $...$" if mark[0].startswith("\\") else "a handout has no such mark")
            yield Problem(text.line, f"'{mark[0]}' is printed as typed; {instead}")


# ---- the map ----------------------------------------------------------------------------


def _read_map(path: Path) -> tuple[dict | None, list[Problem]]:
    """The unit's map.json and what is wrong with it. None when there is none or it cannot be read."""
    if not path.exists():
        return None, []
    try:
        m = load_map(path)
    except ValueError as e:  # its message starts with the file's name
        return None, [Problem(0, str(e))]
    failed = [result for result in validate_map(m) if result.status == "FAIL"]
    problems = [Problem(0, f"map.json: {result.name}: {detail}") for result in failed for detail in result.details]
    return (None if any(result.name == "schema" for result in failed) else m), problems


def _starter_grid(nodes: list[dict]) -> str:
    """A grid to start from: the main line in rows of three, every second one from right to left, so that each node
    stands beside the one before it; then the other nodes."""
    main = sorted((node for node in nodes if "order" in node), key=lambda node: node["order"])
    rest = [node for node in nodes if "order" not in node]
    line, others = ([[node["id"] for node in part[i:i + 3]] for i in range(0, len(part), 3)] for part in (main, rest))
    line[1::2] = [["."] * (3 - len(row)) + row[::-1] for row in line[1::2]]
    return " / ".join("  ".join(row) for row in line + others)


def _edge_problems(edges: list[dict]) -> Iterator[Problem]:
    seen: set[tuple[str, str]] = set()
    for edge in edges:
        a, b = edge["from"], edge["to"]
        if a == b:
            yield Problem(0, f"map.json: edge {a} -> {a} joins a node to itself")
        elif (b, a) in seen:
            yield Problem(0, f"map.json: {b} -> {a} and {a} -> {b}: keep one edge and put both relations in its verb")
        else:
            seen.add((a, b))


def _section_problems(section: MapSection, nodes: dict[str, dict], view: list[str]) -> Iterator[Problem]:
    """What is wrong with one section, which has a grid; ``view`` holds the ids of the nodes it draws."""
    placed: set[str] = set()
    strangers: dict[str, int] = {}  # an id that is no node of the view -> the first line that names it
    for row in section.grid:
        for name in filter(None, row.cells):
            if name not in view:
                strangers.setdefault(name, row.line)
            elif name in placed:
                yield Problem(row.line, f"node {name} is placed twice")
            placed.add(name)
    for name, lines in [*section.details.items(), *section.figures.items()]:
        if name not in view:
            strangers[name] = min(strangers.get(name, lines[0].line), lines[0].line)
    for name, line in strangers.items():
        where = f"node {name} is not in view {section.view}" if name in nodes else f"{name} is not a node of map.json"
        yield Problem(line, where)
    for name in view:
        if name not in placed:
            yield Problem(section.line, f"node {name} is not placed in the grid")
    columns, rows = max(len(row.cells) for row in section.grid), len(section.grid)
    if columns > MAX_COLUMNS or rows > MAX_ROWS:
        yield Problem(section.line, f"the grid has {columns} columns and {rows} rows; "
                                    f"{MAX_COLUMNS} and {MAX_ROWS} are the limits")
    for name, lines in section.details.items():
        if len(lines) > 2:
            yield Problem(lines[2].line, f"node {name} has {len(lines)} detail lines; two is the limit")
    for name, figures in section.figures.items():
        if len(figures) > 1:
            yield Problem(figures[1].line, f"node {name} has {len(figures)} figures; one is the limit")


def _corner_is_empty(grid: list[GridRow]) -> bool:
    """Whether the top left cell holds no node once empty rows and columns are closed up."""
    rows = [row.cells for row in grid if any(row.cells)]
    first = min((k for cells in rows for k, name in enumerate(cells) if name), default=0)
    return bool(rows) and rows[0][first] is None


def _section_warnings(section: MapSection, nodes: dict[str, dict], view: list[str],
                      edges: list[dict]) -> Iterator[Problem]:
    joined = {frozenset((edge["from"], edge["to"])) for edge in edges}
    main = sorted((nodes[name] for name in view if "order" in nodes[name]), key=lambda node: node["order"])
    for a, b in zip(main, main[1:]):
        if frozenset((a["id"], b["id"])) not in joined:
            pair = f"{a['id']} ({a['order']}) and {b['id']} ({b['order']})"
            yield Problem(section.line, f"main line: no edge joins {pair}; "
                                        "leave it so when the lecture does not join them")
    if _corner_is_empty(section.grid):
        yield Problem(section.line, "the top left corner of the map is empty; reading starts there, "
                                    "so put the first node of the main line in it")


def _check_map(doc: Handout, m: dict | None, unusable: list[Problem]) -> tuple[list[Problem], list[Problem]]:
    """The problems and the warnings of the map pages; ``unusable`` is what ``_read_map`` found."""
    if unusable:
        return unusable, []
    if m is None:
        return [Problem(doc.maps[0].line, "@map needs the unit's map.json")] if doc.maps else [], []
    nodes = {node["id"]: node for node in m["nodes"]}
    views = {view["id"]: list(dict.fromkeys(view["nodes"])) for view in m.get("views") or []} or {"": list(nodes)}
    sections = {section.view: section for section in doc.maps}
    explained = {name for block in doc.blocks() for name in block.ids}
    problems, warnings = list(_edge_problems(m["edges"])), []
    unknown = [section for section in doc.maps if section.view not in views]
    for section in unknown:
        problems.append(Problem(section.line, f"@map {section.view}: map.json has no view of that name" if section.view
                                else "map.json has views; write one grid for each: @map VIEW"))
    for view_id, view in views.items():
        section = sections.get(view_id)
        if section is None and unknown:
            continue  # its section is most likely the one with the wrong name
        if section is None or not section.grid:
            grid = _starter_grid([nodes[name] for name in view])
            problems.append(Problem(section.line if section else 1, f"no grid for {f'@map {view_id}'.strip()}; "
                                    f"start from this one, a row to a line, and move the nodes: {grid}"))
            continue
        problems += _section_problems(section, nodes, view)
        warnings += _section_warnings(section, nodes, view, m["edges"])
    for section in doc.maps:
        for name in dict.fromkeys(name for row in section.grid for name in row.cells):
            if name in views.get(section.view, ()) and name not in explained:
                explained.add(name)  # said once, at the first section that places the node
                problems.append(Problem(section.line, f"node {name} has no block in the handout; "
                                        f"add {{#{name}}} to the block that explains it"))
    return problems, warnings


# ---- citations and quotations -----------------------------------------------------------


def _check_citations(doc: Handout, facts: LectureFacts) -> tuple[list[Problem], list[Problem]]:
    """Every citation against the lecture, then every quotation at the place it cites, field by field."""
    problems, warnings = [], []
    last_slide, first_slide = max_label(facts.pages), min_label(facts.pages)
    time_lines = []  # of the fields that cite a time
    for texts in text_fields(doc):
        for text in texts:
            for c in citations.parse(mask_formulas(text.raw)):
                problems += [Problem(text.line, detail)
                             for detail in citations.resolve([c], last_slide, facts.duration, first_slide)]
                if c.kind == "slide" and not facts.pages:
                    last_slide = None  # that there are no slides is said once
                if c.kind == "time":
                    time_lines.append(text.line)
                    if facts.slides_only:
                        problems.append(Problem(text.line, time_in_slides_only(c)))
    if time_lines and not facts.slides_only:
        first = min(time_lines)
        if facts.duration is None:
            warnings.append(Problem(first, DURATION_UNKNOWN))
        if facts.transcript is None:
            warnings.append(Problem(first, f"{MISSING_TRANSCRIPT}: quotations cited by a time are not checked"))
    for texts in text_fields(doc):
        # A quotation and its source often stand in two cells, so a table row is one text. A ">" at its
        # start, as in the cell "> 5%", would make a Markdown quotation of the whole.
        raw = " | ".join(text.raw for text in texts).lstrip("> ")
        if not cited_quotes(raw, every_citation=True):
            continue
        if facts.transcript is None and any(c.kind == "time" for c in citations.parse(raw)):
            continue  # the words may be the speaker's
        result = check_quote_source(raw, facts.transcript, facts.pages, doc.lang, every_citation=True)
        found = [Problem(texts[0].line, detail) for detail in result.details]
        if result.status == "FAIL":
            problems += found
        else:
            warnings += found
    return problems, warnings


# ---- figures ----------------------------------------------------------------------------

_DECLARATION_RE = re.compile(r"<!(DOCTYPE|ENTITY)", re.IGNORECASE)
_REFUSED_ELEMENTS = frozenset({"script", "foreignobject", "image", "style", "iframe"})
_URL_RE = re.compile(r"url\([\"'\s]*", re.IGNORECASE)
_IMAGE_SET_RE = re.compile(r"image-set\(", re.IGNORECASE)  # it takes an address without url(
_MM_RE = re.compile(r"([0-9]+(?:\.[0-9]*)?|\.[0-9]+)mm")  # applied with fullmatch
_VIEW_BOX_NUMBER_RE = re.compile(r"[-+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][-+]?[0-9]+)?")  # with fullmatch


def _local(name: str) -> str:
    """An element's or attribute's name without its namespace, in lower case."""
    return name.rpartition("}")[2].lower()


def _refused_in(root: ET.Element) -> str | None:
    """The first thing in document order that is more than shapes and text, as its message names it."""
    for element in root.iter():
        if _local(element.tag) in _REFUSED_ELEMENTS:
            return f"<{_local(element.tag)}>"
        for name, value in element.attrib.items():
            local = _local(name)
            if local.startswith("on") or local in ("href", "src") and not value.startswith("#"):
                return f"{local}="
            if any(value[m.end():m.end() + 1] != "#" for m in _URL_RE.finditer(value)):
                return "url(...)"
            if _IMAGE_SET_RE.search(value):
                return "image-set(...)"
            if "\\" in value and not name.startswith("{"):  # CSS reads escapes there: u\72l( is url(
                return f"{local}="
    return None


def _has_size(root: ET.Element) -> bool:
    sizes = [_MM_RE.fullmatch(root.get(name, "").strip()) for name in ("width", "height")]
    box = re.split(r"\s*,\s*|\s+", root.get("viewBox", "").strip())
    return (_local(root.tag) == "svg" and all(size and float(size[1]) > 0 for size in sizes)
            and len(box) == 4 and all(map(_VIEW_BOX_NUMBER_RE.fullmatch, box)))


def _figure_problem(unit: Path, path: str) -> str | None:
    """The first thing that is wrong with the figure at ``path``, or None."""
    file = unit / path
    if not os.path.isfile(file):
        return f"figure {path}: no such file in the unit folder"
    inside = unit.resolve() in file.resolve().parents
    if Path(path).is_absolute() or not inside or file.suffix.lower() != ".svg":
        return f"figure {path}: use an .svg file inside the unit folder"
    try:
        text = file.read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError:
        return f"figure {path}: not well-formed XML (not UTF-8)"
    refused = None
    if declaration := _DECLARATION_RE.search(text):  # before parsing: an entity can hold anything
        refused = f"<!{declaration[1].upper()}>"
    else:
        try:
            root = ET.fromstring(text)
        except ET.ParseError as e:
            return f"figure {path}: not well-formed XML ({e})"
        refused = _refused_in(root)
    if refused:
        return f"figure {path} holds {refused}; a figure is plain shapes and text"
    return None if _has_size(root) else f"figure {path} needs width and height in mm and a viewBox on its <svg>"


def _figure_lines(doc: Handout) -> dict[str, int]:
    """Every figure of the maps and the pages by its path, with the first line that shows it."""
    figures = [figure for section in doc.maps for group in section.figures.values() for figure in group]
    figures += [part for part in all_parts(doc) if isinstance(part, Figure)]
    lines: dict[str, int] = {}
    for figure in figures:
        lines[figure.path] = min(figure.line, lines.get(figure.path, figure.line))
    return lines


def _check_figures(doc: Handout, unit: Path) -> tuple[list[Problem], list[Problem]]:
    found = ((line, _figure_problem(unit, path)) for path, line in _figure_lines(doc).items())
    return [Problem(line, text) for line, text in found if text], []


# ---- characters and limits --------------------------------------------------------------

SHOWN_CHARACTERS = 5
_CHINESE_FROM = 0x3000
_IN_FORMULAS = frozenset({*range(0x0370, 0x0400), *range(0x2190, 0x2300), *map(ord, "±²³¹µ¼½¾¬")})
_SYSTEM_FONT = "a system font will print it"
_WORD_RE = re.compile(r"[^\W_]+")


def _printed(raw: str) -> str:
    """The characters of a text field that a page sets in a text font: no formula, no address, after NFC."""
    return unicodedata.normalize("NFC", LINK_RE.sub(r"\1", mask_formulas(raw)).replace(MASK, " "))


def _font_sets() -> dict[str, set[int]]:
    """What the pinned fonts hold; ``tools/font_characters.py`` writes the file."""
    path = resources.files("tutor_any_lecture").joinpath("data", "handout", "characters.json")
    return {name: code_points(ranges) for name, ranges in json.loads(path.read_text(encoding="utf-8")).items()}


def _figure_texts(doc: Handout, unit: Path) -> list[tuple[int, str, list[tuple[str, str]]]]:
    """The line, the path and the pieces of text of every figure that the check ``figures`` accepts."""
    return [(line, path, list(figure_text(unit / path)))
            for path, line in _figure_lines(doc).items() if _figure_problem(unit, path) is None]


class Unheld(NamedTuple):
    """The first place of a character that no pinned font holds."""

    line: int    # 0 for map.json
    where: str   # "" for the text of handout.md, else the name of the file
    hint: str


def _hint(c: str, in_figure: bool, fonts: dict[str, set[int]]) -> str:
    """What to do about ``c``, which the font at its place does not hold."""
    if in_figure:  # it has no formulas, but two classes that set a part of its text as one
        name = next((name for name in ("fm", "fn") if ord(c) in fonts[name]), None)
        return f'give it class="{name}", as a formula prints it' if name else _SYSTEM_FONT
    return "write it as a formula ($...$)" if ord(c) in _IN_FORMULAS else _SYSTEM_FONT


def characters_without_font(doc: Handout, text: str, m: dict | None, unit: Path) -> dict[str, Unheld]:
    """The characters outside formulas that no pinned font holds, each with the first place that has it.

    They come in the order of their lines; those that only the map has come first, with line 0. A figure is the
    place of a character only when neither the text nor the map has it. ``text`` is the whole file, ``m`` the
    unit's map.json when it can be read."""
    fonts = _font_sets()
    of_map = [node["label"] for node in m["nodes"]] + [edge.get("verb") for edge in m["edges"]] if m else []
    of_map = [unicodedata.normalize("NFC", words) for words in of_map if isinstance(words, str)]
    of_figures = _figure_texts(doc, unit)
    everything = "".join([text, *of_map, *(words for _, _, pieces in of_figures for words, _ in pieces)])
    held = fonts["latin"]
    if doc.chinese or any(ord(c) >= _CHINESE_FROM and ord(c) in fonts["zh"] for c in everything):
        held = held | fonts["zh"]  # the Chinese fonts are loaded, for the whole document
    texts = [(field.line, _printed(field.raw), held) for fields in text_fields(doc) for field in fields]
    for code in (part for part in all_parts(doc) if isinstance(part, Code)):
        texts += [(code.line + n, unicodedata.normalize("NFC", line), held | fonts["mono"])
                  for n, line in numbered_lines(code.text)]
    places = [(line, "", words, known) for line, words, known in sorted(texts, key=lambda entry: entry[0])]
    places += [(0, "map.json", words, held) for words in of_map]
    places += [(line, f"figure {path}", words, held | fonts[name] if name else held)
               for line, path, pieces in sorted(of_figures) for words, name in pieces]
    first: dict[str, Unheld] = {}
    for line, where, words, known in places:
        for c in words:
            if ord(c) not in known and not c.isspace():
                first.setdefault(c, Unheld(line, where, _hint(c, where.startswith("figure "), fonts)))
    return dict(sorted(first.items(), key=lambda entry: entry[1].line))


def _check_characters(doc: Handout, text: str, m: dict | None, unit: Path) -> tuple[list[Problem], list[Problem], int]:
    """Warn of the characters that no pinned font holds, and count those past the first five."""
    found, warnings = characters_without_font(doc, text, m, unit), []
    for c, (line, where, hint) in list(found.items())[:SHOWN_CHARACTERS]:
        where = where and f"{where}: "
        warnings.append(Problem(line, f"{where}'{c}' (U+{ord(c):04X}) is in none of the handout's fonts; {hint}"))
    return [], warnings, len(found) - len(warnings)


def _words(raw: str) -> int:
    """The words of a text field: runs of letters or digits, and two Chinese characters are one word."""
    chinese, rest = 0, ""
    for c in _printed(raw):
        if cjk_range_script(c) == "han":
            chinese += 1
            rest += " "
        elif not unicodedata.category(c).startswith("M"):  # a vowel sign or an accent does not end its word
            rest += c
    return len(_WORD_RE.findall(rest)) + (chinese + 1) // 2


# A TeX command that prints no character of its own: one with an argument in braces, and those that size or space.
_SILENT_TEX_RE = re.compile(r"\\[A-Za-z]+\*?(?=\s*[{\[])|\\(?:left|right|big|Big|bigg|Bigg|quad|qquad|displaystyle)(?![A-Za-z])")
# The names that a formula prints as they are written.
_NAMED_TEX_RE = re.compile(r"\\(arg|cos|cov|deg|det|dim|exp|gcd|inf|ker|lim|liminf|limsup|ln|log|max|min|Pr|sin|sup|tan)"
                           r"(?![A-Za-z])")
_WIDE_NOTE = "; a Chinese, Japanese or Korean character counts as two"


def _is_wide(c: str) -> bool:
    return unicodedata.east_asian_width(c) in ("W", "F")


def _title_length(nodes: list[Node]) -> int:
    """How many characters a title prints: a wide one is two, an accent of its own none, a formula roughly its signs."""
    length = 0
    for node in nodes:
        shown = "$" if node.kind == "dollar" else node.text if node.kind == "text" else ""
        if node.kind == "formula":
            tex = _NAMED_TEX_RE.sub(r"\1", _SILENT_TEX_RE.sub("", node.text))
            shown = re.sub(r"\\[,;:! ]|[{}^_&~\s]", "", re.sub(r"\\[A-Za-z]+", "x", tex)).replace("\\", "")
        length += sum(2 if _is_wide(c) else 1 for c in shown if not unicodedata.category(c).startswith("M"))
        length += _title_length(node.children)
    return length


def _long_titles(doc: Handout) -> Iterator[Problem]:
    """The titles that most likely take two lines; ``handout render`` measures them and lets none pass."""
    titles = [(section.title or doc.title, *MAP_TITLE_ROOM) for section in doc.maps]
    titles += [(page.title, *TITLE_ROOM) for page in doc.pages]
    for title, room, most in titles:
        if (length := _title_length(title.nodes)) > most:
            yield Problem(title.line, f'the page title "{title.raw}" has {length} characters; about {room} fit on one line'
                                      + (_WIDE_NOTE if any(map(_is_wide, title.raw)) else ""))


def _check_limits(doc: Handout) -> tuple[list[Problem], list[Problem], int, list[str]]:
    """The warnings, and what is said when there are none: the words of every page."""
    warnings, counts = list(_long_titles(doc)), []
    for number, page in enumerate(doc.pages, len(doc.maps) + 1):  # the map pages come first
        words = sum(_words(text.raw) for item in page.items for texts in item_fields(item) for text in texts)
        counts.append(f"page {number} {words}")
        if words > MAX_PAGE_WORDS:
            warnings.append(Problem(page.line, f"page {number} has {words} words outside formulas; "
                                               f"write about {PAGE_WORDS}, {MAX_PAGE_WORDS} at most"))
        for item in page.items:
            for note in item.notes:
                if (words := _words(note.text.raw)) > NOTE_WORDS:
                    warnings.append(Problem(note.line, f"this side note has {words} words; {NOTE_WORDS} is the limit"))
        highlights = sorted(text.line for texts in page_fields(page) for text in texts
                            for _ in range(count(text.nodes, "hl")))
        if len(highlights) > 1:
            warnings.append(Problem(highlights[1], f"this page has {len(highlights)} highlights; one is the limit"))
    lines = [page.line for page in [*doc.maps, *doc.pages]]
    if len(lines) > MAX_PAGES:
        warnings.append(Problem(lines[MAX_PAGES], f"the handout has {len(lines)} pages; {MAX_PAGES} is the limit"))
    return [], warnings, 0, [f"words outside formulas: {', '.join(counts)}"] if counts else []


# ---- the checks -------------------------------------------------------------------------

CHECKS = ("markup", "map", "citations", "figures", "characters", "limits")


def _results(name: str, problems: list[Problem], warnings: list[Problem], more: int = 0,
             passed: list[str] | None = None) -> list[CheckResult]:
    """The entries of one check: FAIL with its problems, then WARN with its warnings, or one PASS.

    ``more`` is the number of warnings that are counted and not shown, ``passed`` what a PASS says."""
    entries = [CheckResult(name, status, [str(p) for p in dict.fromkeys(sorted(found, key=lambda p: p.line))])
               for status, found in (("FAIL", problems), ("WARN", warnings)) if found]
    if more:
        entries[-1].details.append(f"and {more} more")
    return entries or [CheckResult(name, "PASS", passed or [])]


def validate_unit(unit: Path) -> list[CheckResult]:
    """The six CHECKS of the unit's handout.md, always all and in their order.

    A check with problems and warnings gives two entries. A missing handout.md raises FileNotFoundError.
    """
    paths = UnitPaths(unit)
    if not paths.handout.exists():
        raise FileNotFoundError(f"{HANDOUT}: not found in {unit}")
    text = read_text(paths.handout, HANDOUT)
    doc, problems = read_handout(text)
    found = {name: ([], []) for name in CHECKS}
    found["markup"] = (problems, [*_markup_warnings(doc, problems), *_typed_marks(doc, problems)])
    if text.strip():  # of an empty file nothing more can be said
        m, unusable = _read_map(paths.map)
        found["map"] = _check_map(doc, m, unusable)
        plan = load_plan(paths.plan) if paths.plan.exists() else None
        found["citations"] = _check_citations(doc, lecture_facts(paths.root, plan))
        found["figures"] = _check_figures(doc, paths.root)
        found["characters"] = _check_characters(doc, text, m, paths.root)
        found["limits"] = _check_limits(doc)
    return [entry for name in CHECKS for entry in _results(name, *found[name])]
