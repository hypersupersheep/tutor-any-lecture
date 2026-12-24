"""The pages of the typeset handout: the document of ``handout.read_handout`` as one HTML page.

``build_pages`` writes the page sections, one map page for each view and then one idea a page. ``faces`` says
which pinned fonts they need, and ``build_html`` puts everything into ``data/handout/page.html``. Nothing is
checked here (``handout_checks`` has done it) and nothing is placed: ``layout.js`` places the map and the side
notes in the browser and measures every page.
"""

from __future__ import annotations

import html
import json
import re
import unicodedata
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from importlib import resources
from pathlib import Path
from typing import NamedTuple

from . import citations
from .handout import (Block, Code, Display, Figure, Handout, Item, MapSection, Page, Paragraph, Remark, Solution, Step,
                      Table, Text)
from .markup import FORMULA_RE, Node, code_points
from .sheet import FONTS, KATEX_CSS, KATEX_JS, RED_PEN, SHEET_ASSETS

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


# ---- figures ----------------------------------------------------------------------------

# What an SVG draws with; every "fe..." is a part of a filter. The rest of a file is the notes of its editor, or
# HTML such as <sub>, at which an HTML parser would end the figure.
_DRAWN = frozenset("""a circle clipPath defs ellipse filter g line linearGradient marker mask path pattern polygon
    polyline radialGradient rect stop svg switch symbol text textPath tspan use view""".split())
_PREFIXES = {"": "", "{http://www.w3.org/1999/xlink": "xlink:", "{http://www.w3.org/XML/1998/namespace": "xml:"}
_REFERENCE_RE = re.compile(r"(url\([\"'\s]*#)", re.IGNORECASE)
_FIGURE_CLASSES = ("fm", "fn")  # those of the style sheet: letters set as in a formula, italic and upright
_IN_TEXT = frozenset({"tspan", "textPath", "a"})  # the elements that set a part of a <text>


def _attributes(element: ET.Element, prefix: str) -> dict[str, str]:
    """The attributes for the page: ids and references get ``prefix``, a class of the page's own goes out."""
    found = {}
    for name, value in element.attrib.items():
        space, _, local = name.rpartition("}")
        if space not in _PREFIXES:
            continue  # an editor's own
        value = _REFERENCE_RE.sub(lambda m: m[1] + prefix, value)
        if local.lower() == "id":
            value = prefix + value
        elif local.lower() == "href" and value.startswith("#"):
            value = f"#{prefix}{value[1:]}"
        elif local.lower() == "class":
            value = " ".join(name for name in value.split() if name in _FIGURE_CLASSES)
            if not value:
                continue
        found[_PREFIXES[space] + local] = value
    return found


def _composed(text: str) -> str:
    """``text`` composed (NFC), as the check of the characters reads it."""
    return unicodedata.normalize("NFC", text)


def _redrawn(element: ET.Element, prefix: str) -> ET.Element:
    """A copy of a figure's element that holds only what is drawn, in names an HTML parser reads."""
    copy = ET.Element(element.tag.rpartition("}")[2], _attributes(element, prefix))
    copy.text = element.text
    for child in element:
        name = child.tag.rpartition("}")[2]
        if name in _DRAWN or name.startswith("fe"):
            copy.append(_redrawn(child, prefix))
            copy[-1].tail = child.tail
        elif len(copy):  # the text after it stays
            copy[-1].tail = (copy[-1].tail or "") + (child.tail or "")
        else:
            copy.text = (copy.text or "") + (child.tail or "")
    copy.text = _composed(copy.text or "")
    for child in copy:
        child.tail = _composed(child.tail or "")
    return copy


def _figure_tree(file: Path, prefix: str) -> ET.Element:
    """The tree of the figure in ``file`` as the page gets it."""
    return _redrawn(ET.fromstring(file.read_bytes().decode("utf-8-sig")), prefix)


def _pieces_of_text(element: ET.Element, around: str) -> Iterator[tuple[str, str]]:
    own = element.get("class", "").split()
    name = next((name for name in reversed(_FIGURE_CLASSES) if name in own), around)  # the later rule wins
    yield element.text, name
    for child in element:
        if child.tag in _IN_TEXT:
            yield from _pieces_of_text(child, name)
        yield child.tail, name


def figure_text(file: Path) -> Iterator[tuple[str, str]]:
    """The pieces of text that the figure in ``file`` prints, in their order, each with its class.

    That is the class of ``_FIGURE_CLASSES`` that the innermost element gives it, or "". The style sheet sets
    the font of a <text> itself, so the class of a group round it does not count.
    """
    for text in _figure_tree(file, "").iter("text"):
        yield from _pieces_of_text(text, "")


def _figure_svg(file: Path, prefix: str) -> str:
    """The figure as an element of the page, written out from its tree: a comment, for one, never comes along."""
    root = _figure_tree(file, prefix)
    root.set("class", "fig")
    root.tail = None
    return ET.tostring(root, encoding="unicode", short_empty_elements=False)


# ---- the pages --------------------------------------------------------------------------

_WORDS = {
    "en": {"definition": "Definition", "theorem": "Theorem", "method": "Method", "example": "Example",
           "pitfall": "Pitfall", "of": "of {}", "algorithm": "Algorithm", "proof": "Proof", "solution": "Solution",
           "key": "Key", "exam": "Exam", "note": "Note", "page": "p.\u00a0{}", "slides": "slides", "slide": "slide",
           "source comma": ", ", "colon": ": "},
    "zh": {"definition": "定义", "theorem": "定理", "method": "方法", "example": "例题",
           "pitfall": "易错", "of": "（{}）", "algorithm": "算法", "proof": "证明", "solution": "解",
           "key": "要点", "exam": "考点", "note": "注意", "page": "第 {} 页", "slides": "课件", "slide": "课件",
           "source comma": "，", "colon": "："},
}
_TAGS = {"term": "em", "strong": "b", "hl": "mark"}
_GLUED = ",.;:!?)’”，。；：）"  # never starts a line: it stays with the formula before it
_QUOTES_RE = re.compile("[‘’“”]+")
_CLOSING = (")", "）")
_AROUND_SOURCE = "()（）,， \t\u00a0\u3000"  # what stands around one part of a citation
_TEX_TOKEN_RE = re.compile(r"\\(?:[A-Za-z]+|.)|.", re.DOTALL)
_TEX_FORMULA_RE = re.compile(rf"\\.|{FORMULA_RE.pattern}", re.DOTALL)
# A \fix whose right part is no word and no number but a symbol, such as \mu, x_2 or ≥; else one other command.
_TEX_FIX_SYMBOL_RE = re.compile(r"\\(?:fix(\{[^{}\s]+\}\{[^{}\s$]*"
                                r"(?:\\[A-Za-z]|[_^·\u0370-\u03ff\u2100-\u214f\u2190-\u22ff])[^{}\s$]*\})"
                                r"|[A-Za-z]+|.)", re.DOTALL)
_COMMENTED = frozenset({"python", "r", "julia", "ruby", "bash", "sh", "yaml"})  # where # begins a comment
_COMMENT_RE = re.compile(r"""((?:[^"'#]|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')*)(#.*)""")  # with fullmatch, on one line


def _escape(text: str) -> str:
    """``text`` for the page."""
    return html.escape(_composed(text), quote=False)


def _plain(nodes: list[Node]) -> str:
    """The text without its marks: a formula gives its TeX, a correction the right word."""
    shown = ""
    for node in nodes:
        if node.kind in ("text", "formula"):
            shown += node.text
        elif node.kind == "dollar":
            shown += "$"
        else:
            shown += _plain(node.children[1:] if node.kind == "fix" else node.children)
    return shown


def _aligned(tag: str, align: str, inside: str) -> str:
    return f'<{tag}>{inside}</{tag}>' if align == "l" else f'<{tag} class="{align}">{inside}</{tag}>'


def _json(value: object) -> str:
    """JSON for a script element, which only its own end tag may end."""
    return json.dumps(value, ensure_ascii=False).replace("</", "<\\/")


def _map_sections(doc: Handout, m: dict | None) -> list[MapSection]:
    """The section of each map page, in the order of the map's views."""
    sections = {section.view: section for section in doc.maps}
    views = [view["id"] for view in (m or {}).get("views") or []] or [""]
    return [sections[view] for view in views if m and view in sections]


def _cells(section: MapSection) -> dict[str, tuple[int, int]]:
    """Each node's column and row, once the columns and rows that hold no node are closed up."""
    placed = {name: (column, row) for row, line in enumerate(section.grid)
              for column, name in enumerate(line.cells) if name}
    columns, rows = (sorted(set(numbers)) for numbers in zip(*placed.values()))
    return {name: (columns.index(column), rows.index(row)) for name, (column, row) in placed.items()}


def _running_title(doc: Handout, colon: str) -> str:
    """The line of every footer, also the document's title: "LABEL: TITLE"."""
    return _escape(colon.join(filter(None, (_plain(doc.label.nodes), _plain(doc.title.nodes)))))


class _Writer:
    """Writes the page sections; ``pen`` turns true when a tutor's correction is set."""

    def __init__(self, doc: Handout, m: dict | None, unit: Path) -> None:
        self.doc, self.map, self.unit = doc, m, unit
        self.words = _WORDS["zh" if doc.chinese else "en"]
        self.maps = _map_sections(doc, m)
        self.places = {name: (number, item) for number, page in enumerate(doc.pages, len(self.maps) + 1)
                       for item in page.items if isinstance(item, Block) for name in item.ids}  # id -> page and block
        self.figures = 0
        self.pen = False

    def write(self) -> str:
        pages = [self.map_page(number, section) for number, section in enumerate(self.maps, 1)]
        pages += [self.page(number, page) for number, page in enumerate(self.doc.pages, len(pages) + 1)]
        return "\n".join(pages)

    # -- the text inside a line --

    def inline(self, nodes: list[Node], linked: bool = True) -> str:
        """The HTML of a text. ``linked`` is False inside a node of the map, a link that can hold no other."""
        shown = self._pieces(nodes, linked)
        if self.doc.chinese and nodes and nodes[0].kind == "text" and nodes[0].text[:1] in ("‘", "“"):
            shown = shown.replace('class="cq"', 'class="cq hang"', 1)  # an opening mark at the start of a line hangs
        return shown

    def _pieces(self, nodes: list[Node], linked: bool) -> str:
        out, i = [], 0
        while i < len(nodes):
            node, end = nodes[i], i + 1
            if node.kind == "src":  # the parts up to the one that closes the parenthesis are one citation
                while not _plain(nodes[i:end]).rstrip().endswith(_CLOSING):
                    end += 1
                out.append(f'<span class="ref">({self.source(nodes[i:end], ", ", linked)})</span>')
            elif node.kind == "formula" and end < len(nodes) and nodes[end].kind == "text":
                rest = nodes[end].text.lstrip(_GLUED)
                glued = nodes[end].text.removesuffix(rest) if rest else nodes[end].text
                formula = self.formula(node.text)
                out.append(f'<span class="nb">{formula}{self._text(glued)}</span>' if glued else formula)
                out.append(self._text(rest))
                end += 1
            else:
                out.append(self._piece(node, linked))
            i = end
        return "".join(out)

    def _piece(self, node: Node, linked: bool) -> str:
        if node.kind == "text":
            return self._text(node.text)
        if node.kind == "dollar":
            return "$"
        if node.kind == "formula":
            return self.formula(node.text)
        if node.kind == "fix":
            self.pen = True
            wrong, right = (self._pieces(part.children, linked) for part in node.children)
            return f'<span class="fix"><span class="wrong">{wrong}</span><span class="pen">{right}</span></span>'
        inside = self._pieces(node.children, linked)
        if node.kind == "link":
            number = self.places[node.text][0]
            shown = (f"{inside}, " if inside else "") + self.words["page"].format(number)
            return f'<a class="pl" href="#p{number}">{shown}</a>' if linked else shown
        return f"<{_TAGS[node.kind]}>{inside}</{_TAGS[node.kind]}>"

    def _text(self, text: str) -> str:
        shown = _escape(text)
        return _QUOTES_RE.sub(r'<span class="cq">\g<0></span>', shown) if self.doc.chinese else shown

    def source(self, nodes: list[Node], comma: str, linked: bool) -> str:
        """The parts of a citation without its parentheses: "slides 3–9, 04:10–17:35"."""
        return comma.join("".join(self._cited(child, linked) for child in node.children)
                          for node in nodes if node.kind == "src")

    def _cited(self, node: Node, linked: bool) -> str:
        if node.kind == "a":
            time = _escape(_plain(node.children))
            return f'<a href="{html.escape(node.text)}">{time}</a>' if linked else time
        text = re.sub(citations.DASH, "–", node.text.strip(_AROUND_SOURCE))
        return _escape(" ".join(self.words.get(word.lower(), word) for word in text.split()))

    def formula(self, tex: str) -> str:
        return f'<span class="math">{self.tex(tex)}</span>'

    def tex(self, tex: str) -> str:
        r"""The TeX for KaTeX. ``\why{reason}{=}`` sets a reason above a relation sign: a formula inside the
        reason, written ``$...$``, keeps the reason's small size. ``\f@x`` is a ``\fix`` whose right part is set as a
        formula, as the pen's font has letters and digits only; layout.js calls it ``\fix`` in its messages."""
        out, reason, depth = [], None, 0
        for token in _TEX_TOKEN_RE.findall(tex):
            self.pen |= token == r"\fix"
            if reason is None:
                out.append(token)
                reason = "" if token == r"\why" else None
                continue
            reason += token
            depth += (token == "{") - (token == "}")
            if depth == 0 and token.strip():
                out.append(_TEX_FORMULA_RE.sub(lambda m: rf"$\scriptstyle {m[1]}$" if m[1] else m[0], reason))
                reason = None
        return _escape(_TEX_FIX_SYMBOL_RE.sub(lambda m: rf"\f@x{m[1]}" if m[1] else m[0], "".join(out)))

    # -- what stands on a page --

    def head(self, title: Text, source: Text | None) -> str:
        cited = self.source(source.nodes, self.words["source comma"], linked=False) if source else ""
        line = f' data-line="{source.line}"' if source else ""  # on a map page it is not always the title's
        return (f'<div class="head"><div class="eyebrow"{line}>'
                f'<span class="lec" data-line="{self.doc.label.line}">{self.inline(self.doc.label.nodes)}</span>'
                f'<span class="src">{cited}</span></div>'
                f'<h1>{self.inline(title.nodes)}</h1><div class="rule"></div></div>')

    def foot(self, number: int) -> str:
        return (f'<div class="foot"><span>{_running_title(self.doc, self.words["colon"])}</span>'
                f"<span>{number}</span></div>")

    def table(self, table: Table) -> str:
        head = "".join(_aligned("th", align, self.inline(cell.nodes)) for cell, align in zip(table.head, table.align))
        rows = "".join(f'<tr data-line="{row.line}">' + "".join(
            _aligned("td", align, self.inline(cell.nodes)) for cell, align in zip(row.cells, table.align)) + "</tr>"
            for row in table.rows)
        return (f'<table class="tbl" data-line="{table.line}"><thead><tr>{head}</tr></thead>'
                f"<tbody>{rows}</tbody></table>")

    def code(self, code: Code) -> str:
        lines = []
        for line in code.text.split("\n"):
            found = _COMMENT_RE.fullmatch(line) if code.lang.lower() in _COMMENTED else None
            lines.append(f'{_escape(found[1])}<span class="cm">{_escape(found[2])}</span>' if found else _escape(line))
        return (f'<div class="code" data-line="{code.line}"><span class="lang">{_escape(code.lang.capitalize())}</span>'
                "<pre>{}</pre></div>".format("\n".join(lines)))

    def svg(self, path: str) -> str:
        self.figures += 1
        return _figure_svg(self.unit / path, f"f{self.figures}-")

    def figure(self, figure: Figure) -> str:
        caption = f'<div class="cap">{self.inline(figure.caption.nodes)}</div>' if figure.caption.nodes else ""
        name = "rfig" if figure.right else "figure"
        return f'<div class="{name}" data-line="{figure.line}">{self.svg(figure.path)}{caption}</div>'

    def element(self, part: Table | Figure | Code) -> str:
        """A table, a figure or a code block, inside a block or between blocks."""
        if isinstance(part, Table):
            return self.table(part)
        return self.code(part) if isinstance(part, Code) else self.figure(part)

    def item(self, item: Item) -> str:
        if isinstance(item, Block):
            return self.block(item)
        if isinstance(item, Remark):
            chip = "chip" if item.mark == "key" else "chip o"
            return (f'<div class="rem" data-line="{item.line}"><span class="{chip}">{self.words[item.mark]}</span>'
                    f"<span>{self.inline(item.text.nodes)}</span></div>")
        shown = self.element(item)
        return f'<div class="tblwrap">{shown}</div>' if isinstance(item, Table) else shown

    def block(self, block: Block) -> str:
        body, right = self._body(block)
        if block.kind == "proof":
            qed = "" if block.label else '<span class="qed"></span>'  # an idea or a sketch does not end a proof
            body += qed
            if right:  # the columns of a block; the square ends the text, not the element
                body = f'<div class="blk split"><div class="bl">{body}</div>{right}</div>'
            return f'<div class="proof" data-line="{block.line}">{body}</div>'
        word = self.words[block.kind]
        if block.kind == "theorem":
            head = f'<span class="chip">{self.inline(block.name.nodes)}</span>'
        elif block.kind == "algorithm":
            head = f'<span class="chip">{word}</span>'
        else:
            head = f'<span class="kind">{word}</span>'
        if block.kind == "example":
            head += f'<span class="tag">{self.inline(block.name.nodes)}</span>'
        head += f'<span class="bt">{self.inline(block.title.nodes)}</span>'
        inner = f'<div class="bh">{head}</div><div class="bb">{body}</div>'
        if right:  # it runs from the top of the block
            return (f'<div class="blk {block.kind} split" data-line="{block.line}"><div class="bl">{inner}</div>'
                    f"{right}</div>")
        return f'<div class="blk {block.kind}" data-line="{block.line}">{inner}</div>'

    def _body(self, block: Block) -> tuple[str, str]:
        """The parts of a block one under the other, and the one that stands at the right, "" without one."""
        flow, right, steps = [], "", []
        label = ""  # the kind word that the next part starts with
        if block.kind == "proof":
            label = self.inline(block.label.nodes) if block.label else self.words["proof"]
        solution = False

        def close_steps() -> None:
            if steps:
                flow.append(f'<ol class="steps">{"".join(steps)}</ol>')
                steps.clear()

        for part in block.parts:
            if getattr(part, "right", False):
                right = f'<div class="rt" data-line="{part.line}">{self.element(part)}</div>'
                continue
            if isinstance(part, Step):
                steps.append(f'<li class="in{part.level}" data-line="{part.line}">'
                             f"<span>{self.inline(part.text.nodes)}</span></li>")
                continue
            close_steps()
            if isinstance(part, Solution):
                flow.append('<div class="sol">')
                label, solution = self.words["solution"], True
                continue
            kind = f'<span class="kind">{label}</span>' if label else ""
            label = ""
            if isinstance(part, Paragraph):
                flow.append(f'<p data-line="{part.line}">{kind}{self.inline(part.text.nodes)}</p>')
                continue
            if kind:  # before a formula or a table it has a line of its own
                flow.append(f'<p data-line="{part.line}">{kind}</p>')
            flow.append(f'<div class="math display" data-line="{part.line}">{self.tex(part.tex)}</div>'
                        if isinstance(part, Display) else self.element(part))
        close_steps()
        if right and label:  # nothing but the element at the right follows: the word stands alone
            flow.append(f'<p data-line="{block.line}"><span class="kind">{label}</span></p>')
        return "".join(flow) + ("</div>" if solution else ""), right

    def page(self, number: int, page: Page) -> str:
        column, side = [], []
        for k, item in enumerate(page.items):
            column.append(f'<div class="m" data-k="{k}" data-line="{item.line}">{self.item(item)}</div>')
            if item.notes:
                self.pen |= any(note.pen for note in item.notes)
                notes = "".join(f'<p class="note{" penote" if note.pen else ""}" data-line="{note.line}">'
                                f"{self.inline(note.text.nodes)}</p>" for note in item.notes)
                side.append(f'<div class="s" data-for="{k}" data-line="{item.notes[0].line}">{notes}</div>')
        return (f'<section class="page" id="p{number}" data-page="{number}" data-line="{page.line}">'
                f'<svg class="dots" viewBox="0 0 297 210"><path d=""></path></svg>{self.head(page.title, page.source)}'
                f'<div class="body"><div class="col">{"".join(column)}</div><div class="side">{"".join(side)}</div></div>'
                f"{self.foot(number)}</section>")

    # -- the map --

    def map_page(self, number: int, section: MapSection) -> str:
        nodes = {node["id"]: node for node in self.map["nodes"]}
        cells = _cells(section)
        line = sorted((name for name in cells if "order" in nodes[name]), key=lambda name: nodes[name]["order"])
        drawn = "".join(self.node(nodes[name], section, cell, name in line) for name, cell in cells.items())
        edges, verbs = [], []
        for edge in self.map["edges"]:
            a, b = edge["from"], edge["to"]
            if a not in cells or b not in cells:
                continue
            kind = "uses"
            if a in line and b in line and abs(line.index(a) - line.index(b)) == 1:
                kind = "main"  # the main line joins nodes whose numbers follow one another
            elif "example" in (nodes[a]["type"], nodes[b]["type"]):
                kind = "eg"
            verbs.append(f'<div class="rel {kind}" data-i="{len(edges)}">{_escape(edge["verb"])}</div>')
            edges.append({"from": a, "to": b, "kind": kind})
        title = section.title or self.doc.title
        return (f'<section class="page map" id="p{number}" data-page="{number}" data-line="{title.line}">'
                f"{self.head(title, self.doc.source)}"
                f'<div class="mapc" id="map{number}" data-line="{section.line}">'
                f'<script type="application/json" class="map-data">{_json({"edges": edges})}</script>'
                f'{drawn}{"".join(verbs)}</div>{self.foot(number)}</section>')

    def node(self, node: dict, section: MapSection, cell: tuple[int, int], main: bool) -> str:
        name = node["id"]
        number, block = self.places[name]
        page = f'<span class="pg">{self.words["page"].format(number)}</span>'
        label = f'<span class="lab">{_escape(node["label"])}</span>'
        details = [f'<span class="det" data-line="{text.line}">{self.inline(text.nodes, linked=False)}</span>'
                   for text in section.details.get(name, [])]
        figure = "".join(f'<span class="nfig" data-line="{figure.line}">{self.svg(figure.path)}</span>'
                         for figure in section.figures.get(name, []))
        place = f'data-id="{name}" data-col="{cell[0]}" data-row="{cell[1]}" href="#p{number}"'
        order = f'<span class="no">{node["order"]}</span>' if "order" in node else ""
        if node.get("key"):
            below = f'<span class="sub">{"".join(details[1:])}{page}</span>'
            return f'<a class="node focus" {place}>{order}{label}{"".join(details[:1])}{below}{figure}</a>'
        # The top line says what the reader finds on that page: a method or a pitfall, and for any other node its block,
        # a theorem by its name, an example with what it is one of. The shape of the card is the type's.
        kind, of = node["type"], ""
        found = kind if kind in ("method", "pitfall") else block.kind
        shown = self.inline(block.name.nodes, linked=False) if found == "theorem" else self.words[found]
        if found == "example":
            of = f'<span class="of">{self.words["of"].format(self._pieces(block.name.nodes, linked=False))}</span>'
        return (f'<a class="node k-{kind}{" main" if main else ""}" {place}><span class="kick"><span class="kd">'
                f'{order}<span class="ty">{shown}</span>{of}</span>{page}</span>{label}{"".join(details)}{figure}</a>')


class Pages(NamedTuple):
    html: str  # the page sections, one after the other
    pen: bool  # whether a tutor's correction was set, which needs the pen's font


def build_pages(doc: Handout, m: dict | None, unit: Path) -> Pages:
    """The pages of ``doc``, a handout that ``handout validate`` lets through, the map pages first.

    ``m`` is the unit's map.json, None when it has none; the figures are read from the folder ``unit``."""
    writer = _Writer(doc, m, Path(unit))
    return Pages(writer.write(), writer.pen)


# ---- the page ---------------------------------------------------------------------------

# For the page script, in mm: how far the notes of a box stand below its top, and the dot grid of the side column.
_CONFIG = {"noteLead": 2.3, "dots": {"x0": 200, "x1": 285, "y0": 15, "y1": 195, "step": 5, "size": 0.3, "clear": 1.7}}


def _uri(path: Path) -> str:
    return Path(path).absolute().as_uri()


def _face_rule(face: Face, file: Path) -> str:
    characters = f" unicode-range: {face.characters};" if face.characters else ""
    # The pen face draws small in its square, and what it lacks, such as Chinese, comes from a face that does not.
    size = " size-adjust: 142%;" if face == _PEN else ""
    return (f'@font-face {{ font-family: "{face.family}"; font-weight: {face.weight}; font-style: {face.style}; '
            f'src: url("{_uri(file)}");{characters}{size} }}')


def build_html(doc: Handout, m: dict | None, unit: Path, theme: str, assets: dict[str, Path]) -> str:
    """The whole page in ``theme``, "ink" or "pens", as the browser loads it.

    ``assets`` maps the names that ``assets_of`` gives for the pages' ``faces`` to files."""
    pages = build_pages(doc, m, unit)
    needed = faces(theme, pages.html, doc.lang, pages.pen)
    parts = {
        "__LANG__": html.escape(doc.lang),
        "__TITLE__": _running_title(doc, _WORDS["zh" if doc.chinese else "en"]["colon"]),
        "__KATEX_CSS__": _uri(assets[KATEX_CSS]),
        "__KATEX_JS__": _uri(assets[KATEX_JS]),
        "__FACES__": "\n".join(_face_rule(face, assets[face.file]) for face in needed),
        "__STYLE__": _data("handout.css"),
        "__THEME__": theme,
        "__PAGES__": pages.html,
        "__CONFIG__": _json({**_CONFIG, "faces": [[f.family, f.weight, f.style, f.sample] for f in needed]}),
        "__SCRIPT__": _data("layout.js"),
    }
    return re.sub("|".join(parts), lambda found: parts[found.group()], _data("page.html"))
