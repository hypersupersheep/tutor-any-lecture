r"""``note github``: a copy of the note with its formulas in GitHub's own notation.

GitHub reads a text as Markdown first and looks for formulas afterwards. Inside $…$ and $$…$$ it so drops the
backslash before a punctuation mark (\%, \{, \| and, inside a line, the row break \\), takes the _ of
\hat{\beta}_1 and of a later x_{ij} for the two ends of italic text, and finds no formula in italic text, beside
a Chinese character or a quotation mark. Inside $`…`$ and a ```math block every character stays. Other viewers
do not know these two forms, so the note itself keeps $…$ and $$…$$ and only this copy has them.
"""

from __future__ import annotations

import re
from pathlib import Path

from .passages import BLOCKQUOTE_PREFIX_RE, fenced_in_quotes
from .plan import read_text
from .textstats import (
    DISPLAY_MATH_RE,
    HTML_COMMENT_RE,
    INLINE_CODE_RE,
    INLINE_MATH_RE,
    fenced_lines,
    hide_escaped_dollars,
)
from .unit import UnitPaths

COPY_NAME = "explanation.github.md"
NOTICE = (
    "<!-- Written by `tutor-any-lecture note github` from explanation.md: "
    "edit explanation.md and run it again. -->\n\n"
)

_HIDDEN = "\ue00b"  # stands for each character in which no formula is looked for
# GitHub leaves the text of an HTML block, up to the next empty line, as it is: it reads $…$ there, but not $`…`$.
_HTML_BLOCK_RE = re.compile(r"\s*</?(?:details|summary|div|p|table|figure)\b", re.IGNORECASE)
# What stands before the text of a line: the marks of blockquotes and of list items.
_LEAD_RE = re.compile(r"\s*(?:(?:>|[-*+](?=\s)|\d{1,9}[.)](?=\s))\s*)*")
_BARE_BAR_RE = re.compile(r"(?<!\\)\|")
_TAG_RE = re.compile(r"\\tag(\*?)\s*\{([^{}]*)\}")


def _hide(m: re.Match) -> str:
    return re.sub(r"[^\n]", _HIDDEN, m.group())


def _searched(md: str) -> str:
    """``md`` with all that holds no formula hidden, so that a position stays the same position."""
    raw = md.split("\n")
    fenced = fenced_lines(raw)
    code = [a or b for a, b in zip(fenced, fenced_in_quotes(raw, fenced))]
    lines, in_html = [], False
    for line, is_code in zip(raw, code):
        text = BLOCKQUOTE_PREFIX_RE.sub("", line)
        in_html = not is_code and bool(text.strip()) and (in_html or bool(_HTML_BLOCK_RE.match(text)))
        lines.append(_HIDDEN * len(line) if is_code or in_html else INLINE_CODE_RE.sub(_hide, line))
    return hide_escaped_dollars(HTML_COMMENT_RE.sub(_hide, "\n".join(lines)), _HIDDEN * 2)


def _numbered(m: re.Match) -> str:
    """The number of an equation as text at its right: on GitHub, Chrome shows one with \\tag letter under letter."""
    return rf"\qquad\text{{{m[2]}}}" if m[1] else rf"\qquad\text{{({m[2]})}}"


def to_github(md: str) -> tuple[str, int]:
    """``md`` with its formulas in GitHub's notation, and how many there are.

    A display formula becomes a ```math block on lines of its own, with the marks of the quote or the list it
    stands in; in a table row, which has one line, it is written like an inline one.
    """
    searched = _searched(md)
    out, pos, count = [], 0, 0
    display = [(m.start(), m.end(), True) for m in DISPLAY_MATH_RE.finditer(searched)]
    inline = [(m.start(), m.end(), False) for m in INLINE_MATH_RE.finditer(DISPLAY_MATH_RE.sub(_hide, searched))]
    for start, end, displayed in sorted(display + inline):
        line_start = md.rfind("\n", 0, start) + 1
        lead = _LEAD_RE.match(md, line_start, start).group()
        in_table = md.startswith("|", line_start + len(lead))
        tex = md[start + 2 : end - 2] if displayed else md[start + 1 : end - 1]
        if "`" in tex or not tex.strip():
            continue
        tex = _TAG_RE.sub(_numbered, tex)
        count += 1
        if displayed and not in_table:
            under = re.sub(r"[^>\s]", " ", lead)  # what the next lines of the same quote or list item begin with
            before = md[max(pos, line_start + len(lead)) : start].strip()
            head = md[pos:start].rstrip(" \t") + "\n" + under if before else md[pos:start]
            rows = [BLOCKQUOTE_PREFIX_RE.sub("", row).strip() if n else row.strip()
                    for n, row in enumerate(tex.split("\n"))]
            block = "".join(f"\n{under}{row}" for row in rows if row)
            out.append(f"{head}```math{block}\n{under}```")
            pos = end + len(md[end:]) - len(md[end:].lstrip(" \t"))
            if pos < len(md) and md[pos] != "\n":  # text goes on behind the formula
                out.append("\n" + under)
        else:
            tex = _BARE_BAR_RE.sub(r"\\|", tex) if in_table else tex
            out.append(f"{md[pos:start]}$`{tex.strip()}`$")
            pos = end
    return "".join(out) + md[pos:], count


def write_copy(unit: Path) -> dict:
    """Write the unit's explanation.github.md; ``{"path", "formulas"}``."""
    paths = UnitPaths(unit)
    if not paths.explanation.exists():
        raise FileNotFoundError(f"explanation.md: not found in {paths.root}")
    text, count = to_github(read_text(paths.explanation, "explanation.md"))
    path = paths.root / COPY_NAME
    path.write_text(NOTICE + text, encoding="utf-8", newline="\n")
    return {"path": str(path), "formulas": count}
