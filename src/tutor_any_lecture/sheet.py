"""The review sheet: ``review-sheet.md`` in light markup, checked, laid out as a page and printed.

A line's first characters say what it is (a heading, a formula, a correction, a box);
inside a line stand formulas, one highlight per section, answers and citations. The
markup is read once, by ``_read``, for the check and for the page alike. ``build_html``
fills ``data/sheet/page.html``, whose script sets the formulas and cuts the sheet into A4
pages: pen ink on squared paper, red for corrections only, a margin kept for notes.
``render_sheet`` runs the browser twice: the first run finishes the page and prints its
DOM, the second prints that DOM, now without scripts, to the PDF.
"""

from __future__ import annotations

import html
import os
import re
import shutil
import unicodedata
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

from . import citations, headless, render_assets
from .checks import CheckResult
from .palette import load_palette
from .plan import load_plan, read_text
from .unit import UnitPaths

SHEET = "review-sheet.md"
BROWSER_TIMEOUT_S = 120  # for each pass; a page that fails says so long before


class SheetError(ValueError):
    """The sheet could not be rendered; the message is one line that says why."""


class SheetInvalid(Exception):
    """Raised by ``render_sheet`` when a check fails; ``results`` holds them all."""

    def __init__(self, results: list[CheckResult]) -> None:
        super().__init__(f"{SHEET} failed validation")
        self.results = results


# ---- reading the markup -----------------------------------------------------------------

_LINE_END_RE = re.compile(r"\r\n|\r|\n")  # not splitlines(): N must be the line an editor shows
_BLOCKS = (  # (kind, the whole line, its text in group 1), tried in this order
    ("tag", re.compile(r"@tag(?:\s+(.*))?")),
    ("title", re.compile(r"#(?:\s+(.*))?")),
    ("h2", re.compile(r"##(?:\s+(.*))?")),
    ("pagebreak", re.compile(r"===()")),
    ("box", re.compile(r":::\s*(.*)")),
    ("empty", re.compile(r"()")),
    ("display", re.compile(r"(\$\$.*)")),
    ("pitfall", re.compile(r"!!\s+(.*)")),
    ("red", re.compile(r">>\s+(.*)")),
    ("pencil", re.compile(r">\s+(.*)")),
    ("li", re.compile(r"-\s+(.*)")),
    ("text", re.compile(r"(.*)")),
)
_DISPLAY_RE = re.compile(r"\$\$((?:\\.|(?!\$\$)[^\\])+)\$\$(?:\s*<<\s*(.*))?")  # applied with fullmatch
_FORMULA_RE = re.compile(r"\$((?:\\.|[^$\\])+)\$")
_LINK_RE = re.compile(r"\[([^\]\n]*)\]\(((?:[^()\s]|\([^()\s]*\))*)\)")
_PLUS_RE = re.compile(r"(?<![A-Za-z0-9+])\+\+(?=\S).*?(?<=\S)\+\+")  # not the two names in "C++ and g++"
# The tokens of a formula that decide whether a place in it is text; group 1 is a command that sets its argument as text.
_TEX_RE = re.compile(
    r"(\\(?:text(?:rm|sf|tt|normal|bf|md|it|up)?|emph|[hm]box)(?![A-Za-z]))\s*|\\.|.", re.DOTALL)
_MASK = "\ue000"  # stands for each character of a formula or of \$ while a line is searched

_MARKUP = {  # in the order the details of one line are given
    "title": "the title (# ) may appear once; use ## for a section",
    "display": "a display formula is one line: $$...$$, optionally followed by << note",
    "formula": "an inline formula $...$ is not closed",
    "highlight": "a highlight ==...== is not closed",
    "plus": "++...++ is not markup; use one ==...== per section",
    "answer": "an answer [[...]] is empty, nested or not closed",
    "text": "a blank cannot stand inside \\text{...}: close the text before it",
    "box": "the ::: box opened here is not closed",
}


@dataclass
class _Node:
    """One piece of a line. ``text`` holds the characters of a "text", the TeX of a "formula",
    the raw text of an "answer" and the address of an "a"; ``children`` what stands inside."""

    kind: str  # "text", "dollar", "formula", "answer", "hl", "em", "src" or "a"
    text: str = ""
    children: list[_Node] = field(default_factory=list)


@dataclass
class _Line:
    number: int
    kind: str  # a kind of _BLOCKS, or "endbox"
    star: bool
    text: str
    nodes: list[_Node]  # the text's pieces; of a display formula, the note's
    tex: list[_Node]    # a display formula's pieces
    problems: set[str]  # keys of _MARKUP


def _answer_at(s: str, i: int, in_tex: bool) -> tuple[str, int] | None:
    """The answer whose ``[[`` stands at ``i`` and the position after its ``]]``; None when it is
    empty, nested or not closed. ``[[E[X]]]`` holds ``E[X]``."""
    j = i + 2
    while j < len(s):
        if s.startswith("[[", j):
            return None
        if s.startswith("]]", j):
            run = len(s) - j - len(s[j:].lstrip("]"))
            inner = s[i + 2:j]
            j += min(run - 2, max(0, inner.count("[") - inner.count("]")))
            answer = s[i + 2:j].strip()
            return (answer, j + 2) if answer else None
        if not in_tex and s.startswith("\\$", j):  # a dollar sign opens no formula
            j += 2
            continue
        formula = None if in_tex else _FORMULA_RE.match(s, j)
        if formula and "[[" in formula[1]:
            return None
        j = formula.end() if formula else j + 1
    return None


def _ends_in_text(tex: str) -> bool:
    """Whether what follows ``tex``, the start of a formula, is set as text: KaTeX can set no blank there."""
    groups, command = [False], False  # for each open brace, whether it holds text; whether a text command came last
    for token in _TEX_RE.finditer(tex):
        if token[0] == "{":
            groups.append(command or groups[-1])
        elif token[0] == "}" and len(groups) > 1:
            groups.pop()
        elif token[0] in ("$", r"\(", r"\)"):  # a formula inside the text opens or closes
            groups[-1] = not groups[-1]
        command = token[1] is not None
    return command or groups[-1]


def _tex(tex: str, problems: set[str]) -> list[_Node]:
    """A formula's pieces: its TeX and the answers in it. ``problems`` gains "answer" and "text" where they apply."""
    nodes, start, i = [], 0, 0
    while (i := tex.find("[[", i)) >= 0:
        found = _answer_at(tex, i, in_tex=True)
        if found is None:
            problems.add("answer")
            i += 2
            continue
        if _ends_in_text(tex[:i]):
            problems.add("text")
        nodes += [_Node("text", tex[start:i]), _Node("answer", found[0])]
        start = i = found[1]
    return [*nodes, _Node("text", tex[start:])]


def _citation(group: str) -> list[_Node]:
    """The citation's parts, each a "src" that the page keeps on one line; a comma ends the part before it."""
    _, *later = (part.start() for part in citations.PART_RE.finditer(group))
    nodes = []
    for start, end in zip([0, *later], [*later, len(group)]):
        part = group[start:end].rstrip()
        children, done = [], 0
        for link in _LINK_RE.finditer(part):
            children += [_Node("text", part[done:link.start()]), _Node("a", link[2], [_Node("text", link[1])])]
            done = link.end()
        nodes += [_Node("src", children=[*children, _Node("text", part[done:])]), _Node("text", group[start + len(part):end])]
    return nodes


def _atom(s: str, i: int, problems: set[str]) -> tuple[list[_Node], int] | None:
    """What starts at ``i`` and is never cut by ``==`` or ``**``, with the position after it."""
    if s.startswith("\\$", i):
        return [_Node("dollar")], i + 2
    if s[i] == "$" and (m := _FORMULA_RE.match(s, i)):
        return [_Node("formula", m[1], _tex(m[1], problems))], m.end()
    if s.startswith("[[", i):
        found = _answer_at(s, i, in_tex=False)
        return ([_Node("answer", found[0], _inline(found[0], problems))], found[1]) if found else None
    if s[i] == "[" and (m := _LINK_RE.match(s, i)):
        return _inline(m[1], problems), m.end()  # on paper a link is its text
    if s[i] in "(（" and (m := citations.GROUP_RE.match(s, i)) and citations.parse(m[0]):
        return _citation(m[0]), m.end()
    return None


def _find(s: str, mark: str, i: int) -> int:
    """The position of the first ``mark`` from ``i`` on that is not inside an atom, or -1."""
    while i < len(s):
        if s.startswith(mark, i):
            return i
        atom = _atom(s, i, set())
        i = atom[1] if atom else i + 1
    return -1


def _inline(s: str, problems: set[str]) -> list[_Node]:
    """The pieces of a line's text; ``problems`` gains "highlight" and "answer" where they apply."""
    nodes: list[_Node] = []

    def literal(text: str) -> None:
        if nodes and nodes[-1].kind == "text":
            nodes[-1].text += text
        else:
            nodes.append(_Node("text", text))

    i = 0
    while i < len(s):
        atom = _atom(s, i, problems)
        if atom:
            nodes += atom[0]
            i = atom[1]
            continue
        two = s[i:i + 2]
        if two in ("==", "**"):
            end = _find(s, two, i + 2)
            if end > i + 2:
                nodes.append(_Node("hl" if two == "==" else "em", children=_inline(s[i + 2:end], problems)))
                i = end + 2
                continue
        problem = {"==": "highlight", "[[": "answer"}.get(two)
        if problem:
            problems.add(problem)
            literal(two)
            i += 2
        else:
            literal(s[i])
            i += 1
    return nodes


def _text_problems(s: str) -> set[str]:
    """"formula" and "plus": what is left in a line's text once the inline formulas are taken out."""
    masked = _FORMULA_RE.sub(lambda m: _MASK * len(m[0]), s.replace("\\$", _MASK * 2))
    return {name for name, found in (("formula", "$" in masked), ("plus", _PLUS_RE.search(masked))) if found}


def _read(text: str) -> list[_Line]:
    """Every line of the sheet, with the problems of its markup."""
    lines: list[_Line] = []
    box: _Line | None = None  # the one that is open
    titled = False
    for number, raw in enumerate(_LINE_END_RE.split(text), 1):
        s = raw.strip()
        star = s.startswith("★")
        if star:
            s = s[1:].lstrip()
        kind, body = next((kind, m[1] or "") for kind, block in _BLOCKS if (m := block.fullmatch(s)))
        line = _Line(number, kind, star, body, [], [], set())
        lines.append(line)
        if kind == "box" and box is not None:
            line.kind, line.text, box = "endbox", "", None
            continue
        if kind == "box":
            box = line
        elif kind == "title":
            if titled:
                line.problems.add("title")
            titled = True
        elif kind == "display":
            m = _DISPLAY_RE.fullmatch(s)
            if m is None or not m[1].strip():
                line.problems.add("display")
                line.nodes = [_Node("text", s)]
                continue
            line.tex = _tex(m[1].strip(), line.problems)
            line.text = m[2] or ""
        line.nodes = _inline(line.text, line.problems)
        line.problems |= _text_problems(line.text)
    if box is not None:
        box.problems.add("box")
    return lines


# ---- the check --------------------------------------------------------------------------


def _count(nodes: list[_Node], kind: str) -> int:
    return sum((node.kind == kind) + _count(node.children, kind) for node in nodes)


def _highlight_details(lines: list[_Line]) -> list[str]:
    details = []
    where, seen = "before the first ## heading", 0
    for line in lines:
        if line.kind == "h2":
            where, seen = f"in section '{line.text}'", 0
        for _ in range(_count(line.nodes, "hl")):
            seen += 1
            if seen > 1:
                details.append(f"line {line.number}: a second highlight {where}; keep one per section")
    return details


def validate_sheet(text: str) -> list[CheckResult]:
    """The checks ``markup`` and ``highlights``, each PASS or FAIL, with their details in line order."""
    lines = _read(text)
    markup = [f"line {line.number}: {message}" for line in lines
              for problem, message in _MARKUP.items() if problem in line.problems]
    if not text.strip():
        markup = ["the file is empty"]
    return [CheckResult(name, "FAIL" if details else "PASS", details)
            for name, details in (("markup", markup), ("highlights", _highlight_details(lines)))]


def _read_sheet(unit: Path) -> str:
    path = UnitPaths(unit).review_sheet
    if not path.exists():
        raise FileNotFoundError(f"{SHEET}: not found in {unit}")
    return read_text(path, SHEET)


def validate_unit(unit: Path) -> list[CheckResult]:
    """Validate the unit's review-sheet.md; a missing file raises FileNotFoundError."""
    return validate_sheet(_read_sheet(unit))


# ---- the page ---------------------------------------------------------------------------

KATEX_JS = "katex-0.16.22/katex.min.js"
KATEX_CSS = "katex-0.16.22/katex.min.css"
HAND = "fonts/PatrickHand-Regular-latin.woff2"
HAND_EXT = "fonts/PatrickHand-Regular-latin-ext.woff2"
WENKAI = "fonts/LXGWWenKai-Regular.ttf"
RED_PEN = "fonts/NanumPenScript-Regular-latin.woff2"
FONTS = {  # each font file among the render assets -> its family
    HAND: "Patrick Hand",
    HAND_EXT: "Patrick Hand",
    WENKAI: "LXGW WenKai",
    RED_PEN: "Nanum Pen Script",
}
_CHARACTERS = {  # the characters of Patrick Hand's two files, read from the fonts: hexadecimal code points
    HAND: (
        "0000 000D 0020-007E 00A0-00B4 00B6-00FF 0131 0152-0153 02BC 02C6 02DA 02DC 0300-0301 0303 0309 "
        "0323 2013-2014 2018-201A 201C-201E 2022 2026 2039-203A 2044 2074 20AC 2122 2212"
    ),
    HAND_EXT: (
        "0000 000D 0100-0130 0132-0151 0154-017F 0192 01A0-01A1 01AF-01B0 01CD-01D4 01F0 01FA-01FF "
        "0218-021B 0237 0300-0301 0303 0309 0323 1E00-1E01 1E3E-1E3F 1E80-1E85 1EF2-1EF9 2020 20A3-20A4 "
        "20A7 20AB"
    ),
}
_KATEX_FACES = (
    "AMS-Regular", "Caligraphic-Bold", "Caligraphic-Regular", "Fraktur-Bold", "Fraktur-Regular", "Main-Bold",
    "Main-BoldItalic", "Main-Italic", "Main-Regular", "Math-BoldItalic", "Math-Italic", "SansSerif-Bold",
    "SansSerif-Italic", "SansSerif-Regular", "Script-Regular", "Size1-Regular", "Size2-Regular", "Size3-Regular",
    "Size4-Regular", "Typewriter-Regular",
)
# Every file a page may load; the KaTeX fonts lie beside its stylesheet, which names them by relative address.
SHEET_ASSETS = (
    KATEX_JS, KATEX_CSS, *(f"katex-0.16.22/fonts/KaTeX_{face}.woff2" for face in _KATEX_FACES), *FONTS,
)
_INKS = {  # the page's CSS variable -> the palette's role
    "paper": "paper", "pen": "pen_ink", "pencil": "pencil", "red": "correction",
    "hl": "highlight", "src": "source", "grid": "grid", "rule": "margin_rule",
}
_CLASSES = {
    "tag": "tag", "title": "title", "h2": "row h2", "pagebreak": "pagebreak", "box": "dash", "empty": "row",
    "display": "fbox", "pitfall": "row pitfall", "red": "row red", "pencil": "row pencil", "li": "row li", "text": "row",
}


def _code_points(ranges: str) -> set[int]:
    """The code points of one entry of _CHARACTERS."""
    points: set[int] = set()
    for item in ranges.split():
        first, _, last = item.partition("-")
        points.update(range(int(first, 16), int(last or first, 16) + 1))
    return points


def _fonts_for(text: str) -> set[str]:
    """The font files that the sheet ``text`` needs, decided by its characters and its red lines."""
    lines = [line.strip() for line in _LINE_END_RE.split(text)]
    # The star of a starred line is markup: the page draws it with KaTeX's own font. Controls and spaces need no glyph.
    printed = {c for line in lines for c in line.removeprefix("★") if unicodedata.category(c)[0] not in "CZ"}
    left = {ord(c) for c in printed} - _code_points(_CHARACTERS[HAND])
    fonts = {HAND}
    if left & _code_points(_CHARACTERS[HAND_EXT]):
        fonts.add(HAND_EXT)
    if left - _code_points(_CHARACTERS[HAND_EXT]):
        fonts.add(WENKAI)
    if any(line.kind == "red" for line in _read(text)):
        fonts.add(RED_PEN)
    return fonts


def fetch_sheet_assets(text: str) -> dict[str, Path]:
    """The assets that the sheet ``text`` needs, each name with its cached file: KaTeX and the fonts of its characters.

    Each is fetched at its first use; AssetUnavailable when one cannot be had.
    """
    fonts = _fonts_for(text)
    names = [name for name in SHEET_ASSETS if name not in FONTS or name in fonts]
    return dict(zip(names, render_assets.ensure(names)))


class _Writer:
    """Turns the pieces of the lines into HTML, in file order, and numbers the answers as they come.

    With ``cloze`` an answer leaves a blank with its number: an element in text, ``\\blank{n}`` in
    a formula. The page's script makes each blank as wide as its answer, which it finds in the answers block.
    """

    def __init__(self, cloze: bool) -> None:
        self.cloze = cloze
        self.answers: list[str] = []
        self.shown: list[str] = []  # each answer as HTML, for the answers block

    def inline(self, nodes: list[_Node], line: int) -> str:
        return "".join(self._piece(node, line) for node in nodes)

    def _piece(self, node: _Node, line: int) -> str:
        if node.kind == "text":
            return html.escape(node.text)
        if node.kind == "dollar":
            return '<span class="dollar">$</span>'
        if node.kind == "formula":
            return self.formula(node.children, line)
        if node.kind == "a":
            return f'<a href="{html.escape(node.text)}">{self.inline(node.children, line)}</a>'
        inside = self.inline(node.children, line)
        if node.kind != "answer":
            return f'<span class="{node.kind}">{inside}</span>'
        self.answers.append(node.text)
        self.shown.append(inside)
        if not self.cloze:
            return inside
        n = len(self.answers)
        return f'<span class="gap"><span class="blank" data-n="{n}"></span><span class="bn">{n}</span></span>'

    def formula(self, nodes: list[_Node], line: int, display: bool = False) -> str:
        tex = ""
        for node in nodes:
            if node.kind == "text":
                tex += node.text
                continue
            self.answers.append(node.text)
            self.shown.append(self._math(node.text, line))
            tex += rf"\blank{{{len(self.answers)}}}" if self.cloze else f"{{{node.text}}}"
        return self._math(tex, line, "m d" if display else "m")

    @staticmethod
    def _math(tex: str, line: int, classes: str = "m") -> str:
        return f'<span class="{classes}" data-line="{line}">{html.escape(tex)}</span>'

    def block(self, line: _Line) -> str:
        if line.kind == "endbox":
            return "</div>"
        inside = self.formula(line.tex, line.number, display=True) if line.tex else ""
        text = self.inline(line.nodes, line.number)
        opening = f'<div class="{_CLASSES[line.kind]}{" star" if line.star else ""}">'
        if line.kind == "box":
            return opening + (f'\n<div class="row boxtitle">{text}</div>' if text else "")
        if line.tex and text:
            text = f'<span class="note">{text}</span>'
        return f"{opening}{inside}{text}</div>"


def _face(name: str, file: Path) -> str:
    more = ""
    if name in _CHARACTERS:  # two files of one family: each says which characters are its own
        ranges = ", ".join(f"U+{item}" for item in _CHARACTERS[name].split())
        more = f" unicode-range: {ranges};"
    elif name == RED_PEN:  # its x is 0.331 em high, Patrick Hand's 0.469 em
        more = " size-adjust: 142%;"
    return f'@font-face {{ font-family: "{FONTS[name]}"; src: url("{_uri(file)}");{more} }}'


def _css(palette: dict[str, str], assets: dict[str, Path]) -> dict[str, str]:
    faces = [_face(name, assets[name]) for name in FONTS if name in assets]
    inks = " ".join(f"--{name}: {palette[role]};" for name, role in _INKS.items())
    return {"__FACES__": "\n".join(faces), "__INKS__": f":root {{ {inks} }}"}


def _uri(path: Path) -> str:
    return Path(path).absolute().as_uri()


def _answers_heading(lang: str) -> str:
    return "答案" if lang.lower().startswith("zh") else "Answers"


def build_html(text: str, *, cloze: bool, palette: dict[str, str], assets: dict[str, Path],
               lang: str) -> tuple[str, list[str]]:
    """The sheet's page and its answers in the order of the file; reads nothing but the page template.

    With ``cloze`` each answer is a numbered blank, and the answers follow on a page of
    their own. ``assets`` maps KATEX_JS, KATEX_CSS and names of FONTS to files; the page declares
    the fonts that are in it and no other.
    """
    writer = _Writer(cloze)
    lines = _read(text)
    blocks = [writer.block(line) for line in lines]
    if cloze and writer.answers:
        rows = [f'<div class="row">{n}. {answer}</div>' for n, answer in enumerate(writer.shown, 1)]
        blocks += ['<div class="pagebreak"></div>', '<div class="answers">',
                   f'<div class="row h2">{_answers_heading(lang)}</div>', *rows, "</div>"]
    parts = {
        "__LANG__": html.escape(lang), "__KATEX_CSS__": _uri(assets[KATEX_CSS]), "__KATEX_JS__": _uri(assets[KATEX_JS]),
        "__BLOCKS__": "\n".join(blocks), **_css(palette, assets),
    }
    template = resources.files("tutor_any_lecture").joinpath("data", "sheet", "page.html").read_text(encoding="utf-8")
    return re.sub("|".join(parts), lambda m: parts[m.group()], template), writer.answers


# ---- the PDF ------------------------------------------------------------------------------

_STATUS_RE = re.compile(r'<div id="status">(.*?)</div>', re.DOTALL)
_DONE_RE = re.compile(r"done pages=([0-9]+) overflow=([0-9]+)")  # applied with fullmatch
_DOCTYPE_RE = re.compile(r"\s*<!doctype[^>]*>\s*", re.IGNORECASE)
_SCRIPT_RE = re.compile(r"<script\b.*?</script\s*>", re.DOTALL | re.IGNORECASE)


@dataclass(frozen=True)
class Rendered:
    path: Path
    pages: int
    overflow: int  # the formulas wider than the line: a display formula even at 60%, an inline one as it is


def browser_pass(browser: str, uri: str, extra: list[str], timeout: float) -> str:
    """One headless run on the page at ``uri``, with a profile of its own; the browser's stdout."""
    with headless.temp_folder() as profile:
        # A page from a file may load the cached fonts, files outside its own folder, only with this flag.
        argv = headless.chrome_argv(browser, profile, uri, "--allow-file-access-from-files", *extra)
        try:
            return headless.run(argv, timeout=timeout)
        except headless.HeadlessFailed as e:
            raise SheetError(f"sheet render: {e}") from None


def _page_result(dom: str) -> tuple[int, int]:
    """(pages, overflow) from the finished page's status; SheetError with the page's own error, or its status."""
    found = _STATUS_RE.search(dom)
    status = html.unescape(found[1]) if found else ""
    if status.startswith("error: "):
        raise SheetError(f"{SHEET}: the page reported an error: {status.removeprefix('error: ')}")
    done = _DONE_RE.fullmatch(status)
    if done is None:
        raise SheetError(f"{SHEET}: the page did not finish rendering (status '{status}')")
    return int(done[1]), int(done[2])


def _print_page(dom: str) -> str:
    """The finished page as the second pass loads it: standards mode, no script to run again."""
    return "<!DOCTYPE html>\n" + _SCRIPT_RE.sub("", _DOCTYPE_RE.sub("", dom, count=1))


def _put(pdf: Path, target: Path) -> None:
    """Copy ``pdf`` onto ``target`` in one step, so that no failure leaves half a file there."""
    part = target.with_name(f"{target.name}.part")
    try:
        shutil.copyfile(pdf, part)
        os.replace(part, target)
    except OSError as e:
        raise SheetError(f"sheet render: could not write {target}: {e.strerror or e}") from None
    finally:
        part.unlink(missing_ok=True)


def render_sheet(unit: Path, cloze: bool = False, force: bool = False) -> Rendered:
    """Write review-sheet.pdf, or with ``cloze`` review-sheet-cloze.pdf, into the unit.

    An existing PDF raises FileExistsError unless ``force``: the learner may have written on
    it. A failing check raises SheetInvalid; then BrowserMissing or AssetUnavailable when the
    machine lacks something, and SheetError when the page or the browser fails. Whatever is
    raised, the unit is left as it was.
    """
    paths = UnitPaths(Path(unit).absolute())
    target = paths.review_sheet_cloze_pdf if cloze else paths.review_sheet_pdf
    if target.exists() and not force:
        raise FileExistsError(f"{target} already exists; rerun with --force to replace it")
    text = _read_sheet(paths.root)
    results = validate_sheet(text)
    if any(r.status == "FAIL" for r in results):
        raise SheetInvalid(results)
    if cloze and not any(_count(line.nodes + line.tex, "answer") for line in _read(text)):
        raise SheetError(f"{SHEET}: --cloze needs at least one [[answer]]")
    lang = load_plan(paths.plan).note_language if paths.plan.exists() else "en"
    browser = headless.find_browser()
    if browser is None:
        raise headless.BrowserMissing()
    # The page adds one text of its own that is not in the sheet: the heading over the answers.
    assets = fetch_sheet_assets(f"{text}\n{_answers_heading(lang)}" if cloze else text)
    page, _ = build_html(text, cloze=cloze, palette=load_palette(), assets=assets, lang=lang)
    with headless.temp_folder() as work:
        first, second, pdf = work / "page.html", work / "print.html", work / "out.pdf"
        first.write_text(page, encoding="utf-8", newline="\n")
        dom = browser_pass(browser, first.as_uri(), ["--dump-dom"], BROWSER_TIMEOUT_S)
        pages, overflow = _page_result(dom)
        second.write_text(_print_page(dom), encoding="utf-8", newline="\n")
        flags = ["--no-pdf-header-footer", "--print-to-pdf-no-header", f"--print-to-pdf={pdf}"]
        browser_pass(browser, second.as_uri(), flags, BROWSER_TIMEOUT_S)
        if not pdf.exists():
            raise SheetError("sheet render: the browser wrote no PDF")
        _put(pdf, target)
    return Rendered(target, pages, overflow)
