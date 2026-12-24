"""The pictures of explanation.md: where they stand, their captions, and what the gate says about them.

A picture is ``![text](path)``, an ``<img …>`` on one line and, in an obsidian note,
``![[path|text]]``. Standard library only. No picture and no address is ever opened: the gate
reads the note and the names in the unit folder. ``notecheck`` and ``verify`` import this module.
"""

from __future__ import annotations

import os
import re
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

from .checks import CheckResult
from .citations import GROUP_RE, parse
from .textstats import (
    ANGLE_URL_RE,
    BRACKET_MATH_RE,
    DISPLAY_MATH_RE,
    HTML_COMMENT_RE,
    INLINE_CODE_RE,
    INLINE_MATH_RE,
    MARK_RE,
    MD_LINK_URL_RE,
    PAREN_MATH_RE,
    _short,
    fenced_lines,
)

# What is not read (code, comments, math) is masked with this private-use character, one for each
# of its own, so that a position in the masked text is the same position in the note.
_MASK = "\ue003"

_START_RE = re.compile(r"!\[|<img(?=[\s/>])", re.IGNORECASE)
_EMBED_RE = re.compile(r"!\[\[([^\[\]]*)\]\]")
_EMBED_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg")
_WIDTH_RE = re.compile(r"\|\s*\d+(?:x\d+)?\s*$")
# A title after a path, and the closing parenthesis.
_TITLE = r"""\s+(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')"""
_TITLE_END_RE = re.compile(rf"{_TITLE}\s*\)")
_ANGLE_PATH_RE = re.compile(rf"\(\s*<([^<>]*)>(?:{_TITLE})?\s*\)")
_IMG_RE = re.compile(r"""<img(?=[\s/>])((?:[^"'>]|"[^"]*"|'[^']*')*)>""", re.IGNORECASE)
_ATTRIBUTE_RE = re.compile(r"""([^\s"'=/]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|[^\s"']+))?""")


@dataclass(frozen=True)
class Picture:
    line: int  # the note's own line number, from 1
    text: str  # what stands for the picture: the brackets, or alt
    written: str  # the path as written
    path: str  # the path with its percent escapes decoded
    start: int  # where it stands in its line
    end: int
    has_bare_space: bool = False  # a space in the path of ![text](path) without < >: Markdown shows no picture


# ---------------------------------------------------------------- finding them


def _blank_out(m: re.Match) -> str:
    return re.sub(r"[^\n]", _MASK, m.group())


def _masked_lines(md: str) -> list[str]:
    """The lines of ``md`` with code and HTML comments masked."""
    lines = md.split("\n")
    masked = [
        _MASK * len(line) if fenced else INLINE_CODE_RE.sub(_blank_out, line)
        for line, fenced in zip(lines, fenced_lines(lines))
    ]
    return HTML_COMMENT_RE.sub(_blank_out, "\n".join(masked)).split("\n")


def _closing(line: str, at: int, opening: str, closing: str) -> int | None:
    """Where the ``opening`` mark at ``at`` is closed, inner pairs and backslash escapes passed over."""
    depth = 0
    i = at
    while i < len(line):
        if line[i] == "\\":
            i += 1
        elif line[i] == opening:
            depth += 1
        elif line[i] == closing:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return None


def _path_span(line: str, at: int) -> tuple[int, int, bool, int] | None:
    """The path in the parentheses that open at ``at``: (start, end, whether in < >, the end of the parentheses)."""
    if m := _ANGLE_PATH_RE.match(line, at):
        return m.start(1), m.end(1), True, m.end()
    close = _closing(line, at, "(", ")")
    # A title may hold a parenthesis of its own, so it is looked for before the closing one counts.
    for space in re.finditer(r"(?<!\s)\s", line[at + 1 : close]):
        if m := _TITLE_END_RE.match(line, at + 1 + space.start()):
            return at + 1, m.start(), False, m.end()
    return None if close is None else (at + 1, close, False, close + 1)


def _markdown_picture(line: str, masked: str, n: int, at: int, obsidian: bool) -> Picture | None:
    """``![text](path)`` at ``at``."""
    close = _closing(masked, at + 1, "[", "]")
    if close is None or masked[close + 1 : close + 2] != "(":
        return None
    span = _path_span(masked, close + 1)
    if span is None:
        return None
    start, end, is_angled, after = span
    text = line[at + 2 : close]
    if obsidian:
        text = _WIDTH_RE.sub("", text.replace("\\|", "|"))
    written = line[start:end].strip()
    has_bare_space = not is_angled and (" " in written or "\t" in written)
    return Picture(n, text.strip(), written, unquote(written), at, after, has_bare_space)


def _embedded_picture(line: str, masked: str, n: int, at: int) -> Picture | None:
    """``![[path|text]]`` at ``at``; an embedded note or drawing is no picture."""
    m = _EMBED_RE.match(masked, at)
    if m is None:
        return None
    path, bar, text = line[m.start(1) : m.end(1)].replace("\\|", "|").partition("|")
    written = path.strip()
    if not written.lower().endswith(_EMBED_SUFFIXES):
        return None
    text = _WIDTH_RE.sub("", bar + text).removeprefix("|")
    return Picture(n, text.strip(), written, unquote(written), at, m.end())


def _html_picture(line: str, masked: str, n: int, at: int) -> Picture | None:
    """``<img …>`` at ``at``. Of an attribute given twice the first counts, as in a browser."""
    m = _IMG_RE.match(masked, at)
    if m is None:
        return None
    values: dict[str, str] = {}
    for a in _ATTRIBUTE_RE.finditer(masked, m.start(1), m.end(1)):
        group = 2 if a.group(2) is not None else 3
        value = line[a.start(group) : a.end(group)] if a.group(group) is not None else ""
        values.setdefault(a.group(1).lower(), value.strip())
    written = values.get("src", "")
    return Picture(n, values.get("alt", ""), written, unquote(written), at, m.end())


def _is_escaped(line: str, at: int) -> bool:
    before = line[:at]
    return (len(before) - len(before.rstrip("\\"))) % 2 == 1


def _pictures_in(line: str, masked: str, n: int, obsidian: bool) -> list[Picture]:
    """The pictures of line ``n``, left to right."""
    found: list[Picture] = []
    at = 0
    while m := _START_RE.search(masked, at):
        picture = None
        if _is_escaped(masked, m.start()):
            pass  # a backslash in front: the mark is printed as it is
        elif m.group() != "![":
            picture = _html_picture(line, masked, n, m.start())
        else:
            if obsidian:
                picture = _embedded_picture(line, masked, n, m.start())
            picture = picture or _markdown_picture(line, masked, n, m.start(), obsidian)
        if picture is not None:
            found.append(picture)
        at = picture.end if picture is not None else m.end()
    return found


def _by_line(md: str, masked: list[str], obsidian: bool) -> list[list[Picture]]:
    return [_pictures_in(line, m, n, obsidian) for n, (line, m) in enumerate(zip(md.split("\n"), masked), 1)]


def find_pictures(md: str, target: str) -> list[Picture]:
    """The pictures of the note ``md`` for the output target ``target``, outside code and HTML comments, in order.

    ``![[path|text]]`` is read for obsidian only, and there a last part ``|600`` or ``|600x400``
    in the brackets is a width. The reference form ``![text][ref]``, an ``<img …>`` over several
    lines and a picture whose description runs over several lines are not read; the last one
    renders all the same, so ``check_pictures`` names it.
    """
    return [picture for line in _by_line(md, _masked_lines(md), target == "obsidian") for picture in line]


# ---------------------------------------------------------------- captions

_BOLD_RE = re.compile(r"(\*\*|__)(?!\s)(?:(?!\1).)+?(?<!\s)\1")
# A mark with a space on both sides marks nothing.
_LOOSE_MARKS_RE = re.compile(r"(?<!\S)[*_]+(?!\S)")
_WORD_UNDERSCORE_RE = re.compile(r"(?<=[^\W_])_+(?=[^\W_])")


def _enclosed(line: str) -> tuple[str, str] | None:
    """The ``*`` or ``_`` at both ends of ``line`` and what stands between them, or None without such a pair.

    There every mark that ends no italics is masked: one of bold, in math, in the address of a link, after
    a backslash, with a space on both sides, and a ``_`` inside a word.
    """
    text = line.replace("\\$", _MASK * 2)
    for pattern in (DISPLAY_MATH_RE, BRACKET_MATH_RE, PAREN_MATH_RE, INLINE_MATH_RE, ANGLE_URL_RE):
        text = pattern.sub(_blank_out, text)
    text = re.sub(r"\\.", _MASK * 2, text)
    text = MD_LINK_URL_RE.sub(lambda m: m.group(1) + _MASK, text).strip()
    mark, inner = text[:1], text[1:-1]
    if mark not in ("*", "_") or text[-1:] != mark or not inner or inner != inner.strip():
        return None
    inner = _LOOSE_MARKS_RE.sub(_MASK, _BOLD_RE.sub(_MASK, inner))
    if mark == "_":
        inner = _WORD_UNDERSCORE_RE.sub(_MASK, inner)
    return mark, inner


def _is_italic(line: str) -> bool:
    """Whether one pair of ``*`` or ``_`` encloses the whole of ``line``; bold inside is allowed."""
    enclosed = _enclosed(line)
    return enclosed is not None and enclosed[0] not in enclosed[1]


def _mark_inside(line: str) -> str | None:
    """The mark that ends the italics of ``line`` before its end, or None.

    A line whose mark is doubled at both ends, as in bold from end to end, has none.
    """
    mark, inner = _enclosed(line) or ("", "")
    if not mark or mark not in inner or inner[0] == inner[-1] == mark:
        return None
    return mark if any(map(str.isalnum, inner)) else None


def _is_caption(masked: str) -> bool:
    """Whether a line is in italics from end to end, says something and ends with a citation or the tutor's mark.

    A line that holds nothing but them is no caption.
    """
    ends = [m.span() for m in GROUP_RE.finditer(masked) if parse(m.group())]
    ends = sorted(ends + [m.span() for m in MARK_RE.finditer(masked)])
    if not ends or not _is_italic(masked):
        return False
    pieces = [masked[a:b] for (_, a), (b, _) in zip([(0, 0), *ends], [*ends, (len(masked), 0)])]
    says = [any(ch.isalnum() or ch == _MASK for ch in piece) for piece in pieces]
    return any(says) and not says[-1]


@dataclass(frozen=True)
class PictureBlock:
    """A picture alone on its line, its caption if it has one, and the empty lines between them (indexes from 0)."""

    picture: int
    caption: int | None

    @property
    def end(self) -> int:
        """The index after the block's last line."""
        return (self.picture if self.caption is None else self.caption) + 1


def _line_below(masked: list[str], i: int) -> int | None:
    """The index of the first line below line ``i`` that is not empty."""
    return next((k for k in range(i + 1, len(masked)) if masked[k].strip()), None)


def _blocks(masked: list[str], pictures: list[list[Picture]]) -> list[PictureBlock]:
    blocks = []
    for i, found in enumerate(pictures):
        if len(found) != 1 or masked[i].strip() != masked[i][found[0].start : found[0].end]:
            continue
        below = _line_below(masked, i)
        blocks.append(PictureBlock(i, below if below is not None and _is_caption(masked[below]) else None))
    return blocks


def picture_blocks(md: str) -> list[PictureBlock]:
    """The pictures of ``md`` that stand alone on their line, in every form, whatever the note's target."""
    masked = _masked_lines(md)
    return _blocks(masked, _by_line(md, masked, obsidian=True))


# ---------------------------------------------------------------- the note without them

# Stands for a picture in the text that quotations are read from.
PICTURE_HOLD = "\ue004"


def without_picture_blocks(md: str) -> str:
    """``md`` without the pictures that stand alone on their line, their captions and the empty lines after them.

    An empty line stays or comes in where a block stood, so the texts above and below it are never
    one paragraph. Line numbers are not kept.
    """
    lines = md.split("\n")
    out: list[str] = []
    i = 0
    for block in picture_blocks(md):
        out += lines[i : block.picture]
        if out and out[-1].strip():
            out.append("")
        i = block.end
        while i < len(lines) and not lines[i].strip():
            i += 1
    return "\n".join(out + lines[i:])


def hold_pictures(md: str) -> str:
    """``md`` with each picture replaced by ``PICTURE_HOLD`` and the citations in it, line for line.

    Nothing a picture says is then read as a quotation, and its citations count as before.
    """
    masked = _masked_lines(md)
    lines = md.split("\n")
    for i, found in enumerate(_by_line(md, masked, obsidian=True)):
        for picture in reversed(found):
            cited = dict.fromkeys(c.raw for c in parse(masked[i][picture.start : picture.end]))
            lines[i] = lines[i][: picture.start] + "".join([PICTURE_HOLD, *cited]) + lines[i][picture.end :]
    return "\n".join(lines)


# ---------------------------------------------------------------- what the gate says

_ADDRESS_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]+:|//")
_DRIVE_RE = re.compile(r"[A-Za-z]:")


def _leaves(unit: Path, path: str) -> bool:
    """Whether ``path`` is outside the unit folder once resolved, symbolic links included."""
    try:
        root, target = unit.resolve(), (unit / path).resolve()
    except (OSError, ValueError, RuntimeError):  # a NUL, a circle of links: no such file, which is said later
        return False
    return target != root and root not in target.parents


def _is_file_of(unit: Path, path: str) -> bool:
    """Whether ``path`` is a file, each part spelled as its folder lists it, whatever the system takes."""
    here = str(unit)
    try:
        for part in path.split("/"):
            if not os.path.isdir(here):
                return False
            if part in ("", "."):
                continue
            if part != ".." and part not in os.listdir(here):
                return False
            here = os.path.join(here, part)
        return os.path.isfile(here)
    except (OSError, ValueError):
        return False


def _file_problem(picture: Picture, unit: Path) -> str | None:
    """The first thing that is wrong with the path of ``picture``, or None."""
    path = picture.path
    if not picture.written:
        return "a picture without a path; write it as figures/NAME.png"
    shown = f"the picture {_short(picture.written)}"
    if _ADDRESS_RE.match(path):
        return f"{shown} is an address, not a file of the unit; show a picture of the lecture from figures/"
    if path.startswith("/") or "\\" in path or _DRIVE_RE.match(path) or _leaves(unit, path):
        return f"{shown} is not a path inside the unit folder; write it as figures/NAME.png"
    if picture.has_bare_space:
        return f"{shown} has a space in its path; write it as figures/NAME.png"
    if not _is_file_of(unit, path):
        return f"{shown} is not in the unit folder; cut it with slides figure, or correct the path"
    return None


def _describes(picture: Picture) -> bool:
    """Whether the text says more than the path or the file's name."""
    names = {""}
    for path in (picture.written, picture.path):
        name = path.rpartition("/")[2]
        names |= {path.casefold(), name.casefold(), name.rpartition(".")[0].casefold()}
    return picture.text.casefold() not in names


# The lines that begin or end a paragraph, as CommonMark and GitHub's tables have them. All but the
# first are matched against a line without its quote marks and the spaces around it.
_QUOTE_MARKS_RE = re.compile(r"(?:[ \t]*> ?)*")
_LIST_MARK_RE = re.compile(r"(?:[-*+]|([0-9]{1,9})[.)])(?:[ \t]+|$)")
_ONE_LINE_BLOCK_RE = re.compile(r"#{1,6}(?:[ \t]|$)|```|~~~|(?:-[ \t]*)+$|(?:\*[ \t]*){3,}$|(?:_[ \t]*){3,}$")
_UNDERLINE_RE = re.compile(r"=+$")
_HTML_BLOCK_RE = re.compile(
    r"<!--|</?(?:blockquote|details|div|figure|h[1-6]|hr|li|ol|p|pre|summary|table|ul)(?=[\s/>]|$)", re.IGNORECASE)
TABLE_RULE_RE = re.compile(r"(?=.*\|)\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*\|?$")


def _paragraph_numbers(lines: list[str]) -> list[int]:
    """For each line the number of its paragraph; a heading, a table row and a line of code count as one each."""
    numbers: list[int] = []
    number = 0
    depth = indent = 0  # of the open paragraph: its quote marks, and where its text begins inside its list item
    is_open = in_table = False
    texts = [_QUOTE_MARKS_RE.sub("", line, count=1).strip() for line in lines]
    for i, (line, text, fenced) in enumerate(zip(lines, texts, fenced_lines(lines))):
        if fenced or not text:
            is_open = in_table = False
            number += 1
            numbers.append(number)
            continue
        marks = _QUOTE_MARKS_RE.match(line).group()
        inner = line[len(marks) :].expandtabs(4)
        lead = len(inner) - len(inner.lstrip())
        quotes = marks.count(">")
        # A line that is outside the quote or the list item goes on with the paragraph all the same,
        # unless it begins a block; there any list mark does, inside only "1." and one with a text.
        is_outside = quotes < depth or lead < indent
        item = _LIST_MARK_RE.match(text)
        is_item = item is not None and (is_outside or item.end() < len(text) and int(item.group(1) or 1) == 1)
        begins_block = lead - indent < 4 and (
            is_item
            or _ONE_LINE_BLOCK_RE.match(text) is not None
            or _HTML_BLOCK_RE.match(text) is not None
            or not is_outside and _UNDERLINE_RE.match(text) is not None
        )
        below = texts[i + 1] if i + 1 < len(texts) else ""
        is_table_head = (
            TABLE_RULE_RE.match(below) is not None and text.strip("|").count("|") == below.strip("|").count("|")
        )
        in_table = is_table_head or in_table and not begins_block
        if not is_open or quotes > depth or begins_block or in_table:
            number += 1
            depth, indent = quotes, min(indent, lead)
            # What stands behind the marks of a list item, or of a quote in one, is the paragraph.
            while not _ONE_LINE_BLOCK_RE.match(text) and (
                mark := _LIST_MARK_RE.match(text) or re.match(r"> ?", text)
            ):
                depth += mark.group().startswith(">")
                indent = 0 if mark.group().startswith(">") else lead + mark.end()
                lead, text = indent, text[mark.end() :]
            is_open = not (in_table or _ONE_LINE_BLOCK_RE.match(text) or _UNDERLINE_RE.match(text))
        numbers.append(number)
    return numbers


def _wrapped_descriptions(md: str, masked: list[str]) -> list[int]:
    """The lines (from 1) with a ``![`` that is closed by ``](`` only further down in its paragraph."""
    paragraphs = _paragraph_numbers(md.split("\n"))
    found = []
    for i, line in enumerate(masked):
        for m in re.finditer(r"!\[", line):
            if _is_escaped(line, m.start()) or _closing(line, m.start() + 1, "[", "]") is not None:
                continue
            end = bisect_right(paragraphs, paragraphs[i])
            rest = "\n".join([line[m.start() + 1 :], *masked[i + 1 : end]])
            close = _closing(rest, 0, "[", "]")
            if close is not None and rest[close + 1 : close + 2] == "(":
                found.append(i + 1)
                break
    return found


def check_pictures(md: str, target: str, unit: Path) -> list[CheckResult]:
    """``picture_file`` (FAIL) and ``picture_text`` (WARN) of the note ``md`` in the folder ``unit``, in line order."""
    masked = _masked_lines(md)
    pictures = _by_line(md, masked, target == "obsidian")
    captioned = {block.picture + 1: block.caption is not None for block in _blocks(masked, pictures)}  # those alone
    files = [(n, "a picture's description runs over several lines; write the whole picture on one line")
             for n in _wrapped_descriptions(md, masked)]
    texts: list[str] = []
    for picture in (p for line in pictures for p in line):
        problem = _file_problem(picture, Path(unit))
        if problem is not None:
            files.append((picture.line, problem))
        if not picture.written:
            continue
        shown = f"line {picture.line}: the picture {_short(picture.written)}"
        if not _describes(picture):
            texts.append(f"{shown} has no description; say in the brackets what it shows")
        if captioned.get(picture.line):
            continue
        below = _line_below(masked, picture.line - 1) if picture.line in captioned else None
        if below is not None and (mark := _mark_inside(masked[below])):
            texts.append(f"{shown}: its caption has a {mark} inside it; write a title there without marks")
        else:
            texts.append(f"{shown} has no caption; put it on a line of its own and below it a line in italics "
                         "that ends with a citation or (tutor)")
    problems = [f"line {n}: {problem}" for n, problem in sorted(files, key=lambda file: file[0])]
    return [CheckResult("picture_file", "FAIL" if problems else "PASS", problems),
            CheckResult("picture_text", "WARN" if texts else "PASS", texts)]
