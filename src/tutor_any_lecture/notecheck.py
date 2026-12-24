"""Structure and length checks for explanation.md, scaled by goal and duration.

Pure functions, standard library only. Three text views are built once:
W (the note with code removed), P (W without marker sections and without the pictures that
stand alone, with their captions: the lecture prose) and the marker bodies of W.
"""

from __future__ import annotations

import math
import re

from .checks import NOT_APPLIED, CheckResult
from .citations import Citation, parse
from .notepictures import CAPTION_MARK, PICTURE_HOLD, hold_pictures, with_captions_only, without_picture_blocks
from .plan import QUOTE_DENSITIES
from .textstats import (
    ANGLE_URL_RE,
    BARE_URL_RE,
    CJK_RE,
    DISPLAY_MATH_RE,
    INLINE_CODE_RE,
    INLINE_MATH_RE,
    MD_LINK_URL_RE,
    _outside_code,
    _short,
    fenced_lines,
    is_cjk_language,
    strip_code,
    strip_markup,
    units,
    unsegmented,
)

THRESHOLDS = {
    "length_per_min": {"deep": {"cjk": (44, 89), "words": (26, 53)},
                       "exam": {"cjk": (30, 70), "words": (18, 42)},
                       "quick": {"cjk": (10, 25), "words": (6, 15)}},
    # The upper length bound, in total units, is never below this: a short lecture may have real paragraphs.
    "length_ceiling_min": {"cjk": 800, "words": 400},
    "timestamps_per_min": {"deep": 0.67, "exam": 0.5, "quick": 0.2},
    "quotes_per_min": {"deep": 0.22, "exam": 0.15, "quick": 0.07},
    "h2_per_90min": 16,
    "thin_section": {"cjk": 150, "words": 90},
    "long_paragraph": {"cjk": 300, "words": 180},
    "quotes_per_paragraph": 3,
    "quote_min_chars": 15,
    # A quoted span that holds a CJK character is a quote from this many characters.
    "quote_min_cjk_chars": 6,
    "bold_max": 15,
    "highlights_max": 8,
    "bullet_share_max": 0.10,
    # Quoted characters per unit of prose, for a CJK note of a non-CJK lecture, by quote_density
    # (its keys are plan.QUOTE_DENSITIES, in that order).
    "cross_language_quote_ratio": {"light": (0.15, 0.6), "standard": (0.4, 1.2), "dense": (1.0, 2.0)},
    "same_language_quote_share": (0.10, 0.40),
    # A stretch of the recording of this many seconds or more is cited, or listed as not covered.
    "uncited_stretch_s": 90,
}

GOALS = ("deep", "exam", "quick")
MARKER_NAMES = ("pretest", "check", "not-covered", "errata")
SINGLE_MARKERS = ("pretest", "not-covered", "errata")
CALLOUT_TYPES = {"NOTE", "IMPORTANT", "WARNING", "CAUTION"}

MARKER_RE = re.compile(r"^\s*<!--\s*(/?)tal:([a-z-]+)\s*-->\s*$")
H4_RE = re.compile(r"^#{4,6} ")
# An outline prefix before a space: "1.", "2)", "1.2", "1.2.3". "2008 crisis" is not one.
NUMBERED_HEADING_RE = re.compile(r"^#+ *(?:\d+[.)]|\d+(?:\.\d+)+[.)]?) ")
HEADING_RE = re.compile(r"^#{1,6} ")
CALLOUT_RE = re.compile(r"^\s*>\s*\[!([A-Za-z]+)\]")
CALLOUT_START_RE = re.compile(r"^\s*>\s*\[!")
TOC_OBSIDIAN_RE = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+\[\[#([^\]|]*)")
TOC_MARKDOWN_RE = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+\[[^\]]*\]\(#([^)]*)\)")
NUMBERED_ITEM_RE = re.compile(r"^\s*\d+[.)]\s+")
PARA_BREAK_RE = re.compile(r"^(#|\||>|\s*[-*] |\s*\d+\. |---)")
# The (open, close) quotation mark pairs. On one line marks pair left to right, never
# nested: an opening mark takes the first closing mark of its pair after it.
QUOTE_PAIRS = (
    ('"', '"'), ("“", "”"), ("„", "“"), ("„", "”"), ("«", "»"), ("»", "«"),
    ("‘", "’"), ("‚", "‘"), ("‹", "›"), ("「", "」"), ("『", "』"), ("＂", "＂"),
)


def _inline_quote_pattern(pairs) -> re.Pattern:
    """One alternative per opening mark, its text in a group, up to the first of its closing marks.

    An ’ followed by a letter or digit is an apostrophe and closes nothing.
    """
    closers: dict[str, list[str]] = {}
    for o, c in pairs:
        closers.setdefault(o, []).append(c)
    alternatives = []
    for o, cs in closers.items():
        close = "|".join(r"’(?![^\W_])" if c == "’" else re.escape(c) for c in cs)
        alternatives.append(f"{re.escape(o)}(.*?)(?:{close})")
    return re.compile("|".join(alternatives))


INLINE_QUOTE_RE = _inline_quote_pattern(QUOTE_PAIRS)
# Where a quote's lead-in starts and its tail ends.
CLAUSE_END_RE = re.compile(r"[.!?;。！？；]")
BLOCKQUOTE_PREFIX_RE = re.compile(r"^(\s*>)+")
BOLD_RE = re.compile(r"\*\*[^*\n]+\*\*")
HIGHLIGHT_RE = re.compile(r"==[^=\n]+==")
BULLET_RE = re.compile(r"^\s*[-*+] ")
# A list item line, as the paragraph splitter breaks on it.
LIST_ITEM_RE = re.compile(r"^\s*(?:[-*]|\d+\.) ")
# details_shape: an opening tag with or without attributes, and a closing tag, any letter case.
DETAILS_TAG_RE = re.compile(r"<details(?:\s[^>]*)?>|</details\s*>", re.IGNORECASE)
NONSPACE_RE = re.compile(r"\S")
# cited_quotes holds each inline code span as <CODE_HOLD><index><CODE_HOLD> (a private-use character).
CODE_HOLD = "\ue001"
CODE_HOLD_RE = re.compile(rf"{CODE_HOLD}(\d+){CODE_HOLD}")
# Stands for a citation group where words are counted (a private-use character: no word, no space).
_CITATION_HOLD = "\ue006"


# ---------------------------------------------------------------- markers


Mark = tuple[int, bool, str]  # (line index, is_close, name)


def _marker_lines(lines: list[str]) -> list[Mark]:
    """(line index, is_close, name) of every marker line outside fenced code blocks."""
    out: list[Mark] = []
    for i, (line, fenced) in enumerate(zip(lines, fenced_lines(lines))):
        if fenced:
            continue
        m = MARKER_RE.match(line)
        if m:
            out.append((i, m.group(1) == "/", m.group(2)))
    return out


def _opens_section(mark: Mark, nxt: Mark | None) -> bool:
    """The pairing rule: a known open marker whose next marker line closes the same name."""
    _, close, name = mark
    return not close and name in MARKER_NAMES and nxt is not None and nxt[1] and nxt[2] == name


def _sections(lines: list[str]) -> list[tuple[str, int, int]]:
    """(name, open index, close index) of every section."""
    marks = _marker_lines(lines)
    return [(mark[2], mark[0], nxt[0]) for mark, nxt in zip(marks, marks[1:]) if _opens_section(mark, nxt)]


def marker_sections(md: str) -> dict[str, list[str]]:
    """The bodies of the marker sections, by name, in document order. Never raises."""
    lines = md.split("\n")
    out: dict[str, list[str]] = {name: [] for name in MARKER_NAMES}
    for name, start, end in _sections(lines):
        out[name].append("\n".join(lines[start + 1 : end]))
    return out


def marker_section_lines(lines: list[str]) -> set[int]:
    """The indexes of the lines that belong to a marker section, its two marker lines included."""
    return {i for _, start, end in _sections(lines) for i in range(start, end + 1)}


def strip_marker_sections(md: str) -> str:
    """`md` without its marker sections (marker lines and bodies): the lecture prose."""
    lines = md.split("\n")
    drop = marker_section_lines(lines)
    return "\n".join(line for i, line in enumerate(lines) if i not in drop)


def _marker_problems(lines: list[str], line_numbers: list[int]) -> list[str]:
    """Marker problems of ``lines``; ``line_numbers[i]`` is the note's own 1-based number of ``lines[i]``."""
    marks = _marker_lines(lines)
    problems: list[str] = []
    paired: set[int] = set()  # positions in `marks` that belong to a section
    seen: dict[str, int] = {}
    for k, mark in enumerate(marks):
        i, _, name = mark
        if _opens_section(mark, marks[k + 1] if k + 1 < len(marks) else None):
            paired.update((k, k + 1))
            seen[name] = seen.get(name, 0) + 1
            if name in SINGLE_MARKERS and seen[name] == 2:
                problems.append(f"line {line_numbers[i]}: second '{name}' section")
    for k, (i, close, name) in enumerate(marks):
        if k in paired:
            continue
        where = f"line {line_numbers[i]}"
        tag = f"<!-- {'/' if close else ''}tal:{name} -->"
        if name not in MARKER_NAMES:
            problems.append(f"{where}: unknown marker {tag}")
        elif close:
            problems.append(f"{where}: {tag} closes nothing")
        elif k + 1 < len(marks):
            problems.append(f"{where}: {tag} is not closed before the next marker")
        else:
            problems.append(f"{where}: {tag} is never closed")
    return problems


# ---------------------------------------------------------------- text helpers


def _split(lines: list[str]) -> tuple[list[list[int]], list[int]]:
    """Port of the v1 note_stats.sh splitter, by line index: $$ blocks join the current paragraph;
    headings, tables, blockquotes, list items and rules end one and belong to none.

    Returns the paragraphs and the non-blank lines that belong to none.
    """
    paras: list[list[int]] = []
    breaks: list[int] = []
    cur: list[int] = []
    in_math = False

    def flush() -> None:
        nonlocal cur
        if cur:
            paras.append(cur)
            cur = []

    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("$$"):
            if s == "$$":
                in_math = not in_math
            cur.append(i)
        elif in_math:
            cur.append(i)
        elif not s:
            flush()
        elif PARA_BREAK_RE.match(line):
            flush()
            breaks.append(i)
        else:
            cur.append(i)
    flush()
    return paras, breaks


def _is_quote_line(line: str) -> bool:
    return line.lstrip().startswith(">")


def _inline_quotes(line: str) -> list[str]:
    """The quoted spans on one line that is not a '>' line."""
    return [q for q, _, _ in _inline_contexts(line)]


def _inline_contexts(line: str) -> list[tuple[str, str, str]]:
    """(quote, lead-in, tail) of each quote on one line that is not a '>' line."""
    return [] if _is_quote_line(line) else _quote_contexts(line)


def _is_quote(inner: str) -> bool:
    """A quoted span counts as a quote from 15 characters, or from 6 when it holds a CJK character."""
    key = "quote_min_cjk_chars" if CJK_RE.search(inner) else "quote_min_chars"
    return len(inner) >= THRESHOLDS[key]


def _quote_contexts(line: str) -> list[tuple[str, str, str]]:
    """(quote, lead-in, tail) of each quoted span long enough to be a quote on one line,
    marks paired left to right.

    The lead-in is the text before the opening mark back to the last clause end; the tail
    is the text after the closing mark up to the next clause end or the line's end.
    """
    out = []
    for m in INLINE_QUOTE_RE.finditer(line):
        inner = next(g for g in m.groups() if g is not None)
        if _is_quote(inner):
            out.append((inner, CLAUSE_END_RE.split(line[: m.start()])[-1], CLAUSE_END_RE.split(line[m.end() :])[0]))
    return out


def _blockquotes(lines: list[str]) -> list[tuple[int, int]]:
    """(start, end) index ranges, end exclusive, of maximal runs of '>' lines."""
    out: list[tuple[int, int]] = []
    i = 0
    while i < len(lines):
        if _is_quote_line(lines[i]):
            j = i
            while j < len(lines) and _is_quote_line(lines[j]):
                j += 1
            out.append((i, j))
            i = j
        else:
            i += 1
    return out


def _without_citations(text: str) -> str:
    for c in parse(text):
        text = text.replace(c.raw, " ")
    return " ".join(text.split())


def _measured(text: str) -> str:
    """``text`` as the quote measures count it: no citation groups, a Markdown link or image
    as its text only, no angle or bare URLs, no held picture. Other markup stays."""
    for raw in dict.fromkeys(c.raw for c in parse(text)):
        text = text.replace(raw, " ")
    text = MD_LINK_URL_RE.sub(lambda m: m.group(1).lstrip("!")[1:-1], text)
    text = ANGLE_URL_RE.sub(" ", text)
    return BARE_URL_RE.sub(" ", text).replace(PICTURE_HOLD, "")


def _length(text: str, lang: str) -> int:
    """The ``units`` of ``text`` without its citation groups.

    A group leaves a mark that is no space, so a formula that holds one (``$f(1:20)$``) stays a formula.
    """
    for raw in dict.fromkeys(c.raw for c in parse(text)):
        text = text.replace(raw, _CITATION_HOLD)
    return units(text, lang)


def _quoted_words(text: str) -> str:
    """The quoted ``text`` without its citations and without the pictures held in it."""
    return _without_citations(text.replace(PICTURE_HOLD, " "))


def _shows_only_pictures(quote_lines: list[str]) -> bool:
    """Whether a blockquote, its pictures held, has nothing but pictures and citations: it quotes nothing."""
    text = " ".join(BLOCKQUOTE_PREFIX_RE.sub("", line) for line in quote_lines)
    return PICTURE_HOLD in text and not _quoted_words(text)


def _hold_inline_code(md: str) -> tuple[str, list[str]]:
    """``md`` without fenced code blocks, each inline code span replaced by a placeholder.

    The placeholder holds no quote mark and no parenthesis, so code is never read as a
    quote or a citation; ``_restore_inline_code`` puts each span back as written. One line
    is kept per line outside fenced blocks, as in strip_code.
    """
    spans: list[str] = []

    def hold(m: re.Match) -> str:
        spans.append(m.group(0))
        return f"{CODE_HOLD}{len(spans) - 1}{CODE_HOLD}"

    lines = md.split("\n")
    kept = [INLINE_CODE_RE.sub(hold, line) for line, fenced in zip(lines, fenced_lines(lines)) if not fenced]
    return "\n".join(kept), spans


def _restore_inline_code(text: str, spans: list[str]) -> str:
    return CODE_HOLD_RE.sub(lambda m: spans[int(m.group(1))], text)


def _list_items(lines: list[str], breaks: list[int]) -> list[list[int]]:
    """Each list item among ``breaks``: its bullet line, then the indented lines that continue it."""
    items: list[list[int]] = []
    for i in breaks:
        if not LIST_ITEM_RE.match(lines[i]):
            continue
        item = [i]
        j = i + 1
        while (
            j < len(lines)
            and lines[j][:1] in (" ", "\t")
            and lines[j].strip()
            and not LIST_ITEM_RE.match(lines[j])
            and not _is_quote_line(lines[j])
        ):
            item.append(j)
            j += 1
        items.append(item)
    return items


def _inline_places(lines: list[str]) -> list[list[int]]:
    """The lines of each place outside the '>' lines that its citations cover together: a paragraph,
    a list item (its bullet line and its indented continuation lines), any other line by itself."""
    paras, breaks = _split(lines)
    items = _list_items(lines, breaks)
    continued = {i for item in items for i in item[1:]}  # read with their list item, not as a paragraph
    places = [rest for para in paras if (rest := [i for i in para if i not in continued])]
    bullet_lines = {item[0] for item in items}
    return places + items + [[i] for i in breaks if i not in bullet_lines and not _is_quote_line(lines[i])]


def _blockquote_citations(lines: list[str], a: int, b: int) -> list[Citation]:
    """The citations of the blockquote ``lines[a:b]``: inside it, or on the next line with text that is no caption."""
    after = next((x for x in lines[b:] if x.strip() and not x.startswith(CAPTION_MARK)), "")
    return parse("\n".join(lines[a:b])) or parse(after)


def cited_places(prose: str) -> list[tuple[str, list[Citation]]]:
    """Every place of ``prose`` (its text) with the citations that cover it, as ``cited_quotes`` pairs them:
    a paragraph, a list item, a table row, a callout, a blockquote."""
    lines = prose.split("\n")
    places = []
    for a, b in _blockquotes(lines):
        text = "\n".join(lines[a:b])
        places.append((text, parse(text) if CALLOUT_START_RE.match(lines[a]) else _blockquote_citations(lines, a, b)))
    for place in _inline_places(lines):
        text = "\n".join(lines[i] for i in place if not _is_quote_line(lines[i]))
        places.append((text, parse("\n".join(lines[i] for i in place))))
    return places


def cited_quotes(md: str) -> list[tuple[str, list[Citation]]]:
    """The quotes of the lecture prose that carry a citation, each with the citations that cover it.

    Read as check_note reads them: fenced code and the marker sections are left out, and
    code is never a quote or a citation. Inline code inside a quote stays in its text as
    written. A blockquote that is not a callout is cited inside or on its next non-empty
    line. An inline quote (``_is_quote``) is cited by its paragraph; in a list item by the
    item (its bullet line and its indented continuation lines); on another line outside
    paragraphs (a table row, a heading) by that line; inside a callout by the whole
    callout. Citation groups are removed from the quote text. Blockquotes come first, then
    inline quotes, each in document order.

    Nothing inside a picture (its description, its title, an attribute) is a quote. A
    picture alone on its line is left out, and its caption is a paragraph of its own.
    """
    return [(q, cits) for q, cits, _ in _cited(md)]


def cited_quote_contexts(md: str) -> list[tuple[str, list[Citation], str, str]]:
    """(quote, citations, lead-in, tail) of each inline quote, in the order ``cited_quotes``
    uses; blockquotes are left out, so these are the last entries of ``cited_quotes``.

    The lead-in is the text on the quote's line before its opening mark, back to the last
    ``.``, ``!``, ``?``, ``;``, ``。``, ``！``, ``？`` or ``；``; the tail is the text after its
    closing mark up to the next such mark or the line's end.
    """
    return [(q, cits, *context) for q, cits, context in _cited(md) if context is not None]


def _cited(md: str) -> list[tuple[str, list[Citation], tuple[str, str] | None]]:
    """``cited_quotes`` with the (lead-in, tail) of each inline quote; None for a blockquote."""
    held, spans = _hold_inline_code(hold_pictures(with_captions_only(md)))
    p_lines = strip_marker_sections(held).split("\n")
    out: list[tuple[str, list[Citation], tuple[str, str] | None]] = []
    inline: list[tuple[int, tuple[str, str, str], list[Citation]]] = []  # (line index, context, citations)

    def add(group: list[int], quotes_on) -> None:
        """The quotes on the lines of ``group``, each cited by the citations of the whole group."""
        cits = parse("\n".join(p_lines[i] for i in group))
        if cits:
            inline.extend((i, q, cits) for i in group for q in quotes_on(p_lines[i]))

    for a, b in _blockquotes(p_lines):
        if CALLOUT_START_RE.match(p_lines[a]):
            add(list(range(a, b)), lambda line: _quote_contexts(BLOCKQUOTE_PREFIX_RE.sub("", line)))
            continue
        if _shows_only_pictures(p_lines[a:b]):
            continue
        cits = _blockquote_citations(p_lines, a, b)
        if cits:
            text = " ".join(BLOCKQUOTE_PREFIX_RE.sub("", line) for line in p_lines[a:b])
            out.append((_quoted_words(text), cits, None))
    for place in _inline_places(p_lines):
        add(place, _inline_contexts)
    inline.sort(key=lambda t: t[0])  # stable: quotes on one line keep their order
    out.extend((_quoted_words(q), cits, (lead, tail)) for _, (q, lead, tail), cits in inline)

    def restore(text: str) -> str:
        return _restore_inline_code(text, spans).replace(PICTURE_HOLD, "").replace(CAPTION_MARK, "")

    return [
        (restore(q), cits, None if context is None else (restore(context[0]), restore(context[1])))
        for q, cits, context in out
    ]


def _is_toc_line(line: str) -> bool:
    return bool(TOC_OBSIDIAN_RE.match(line) or TOC_MARKDOWN_RE.match(line))


def _nonspace(s: str) -> int:
    return sum(1 for c in s if not c.isspace())


def _slug(h: str) -> str:
    return re.sub(r"[^\w\- ]", "", h.strip().lower()).replace(" ", "-")


def _num(x: float) -> str:
    """At most one decimal, without a trailing zero: 53, 133.3."""
    return f"{x:.1f}".rstrip("0").rstrip(".")


def _result(name: str, status: str, offences: list[str]) -> CheckResult:
    return CheckResult(name, status if offences else "PASS", offences)


def _skipped(name: str, reason: str) -> CheckResult:
    return CheckResult(name, "PASS", [f"skipped: {reason}"])


def _not_applied(name: str) -> CheckResult:
    return CheckResult(name, "WARN", [NOT_APPLIED])


# ---------------------------------------------------------------- rules


def _toc_problems(w_lines: list[str], target: str) -> list[str]:
    h2 = [line[3:].strip() for line in w_lines if line.startswith("## ")]
    problems: list[str] = []
    if target == "obsidian":
        names = set(h2)
        for line in w_lines:
            m = TOC_OBSIDIAN_RE.match(line)
            if m and m.group(1).strip() not in names:
                problems.append(f"TOC link [[#{m.group(1).strip()}]] matches no H2")
        return problems
    counts: dict[str, int] = {}
    h2_slugs: set[str] = set()
    for line in w_lines:
        if not HEADING_RE.match(line):
            continue
        base = _slug(line.lstrip("#"))
        n = counts.get(base, 0)
        counts[base] = n + 1
        slug = base if n == 0 else f"{base}-{n}"
        if line.startswith("## "):
            h2_slugs.add(slug)
    for line in w_lines:
        m = TOC_MARKDOWN_RE.match(line)
        if m and m.group(1) not in h2_slugs:
            problems.append(f"TOC link #{m.group(1)} matches no H2")
    return problems


def _details_problems(bodies: dict[str, list[str]]) -> list[str]:
    problems: list[str] = []
    for name in ("pretest", "check"):
        for body in bodies[name]:
            # numbered items outside <details>…</details>, as (line index, text)
            lines = body.split("\n")
            items: list[int] = []
            depth = 0
            for i, line in enumerate(lines):
                if depth == 0 and NUMBERED_ITEM_RE.match(line):
                    items.append(i)
                depth = max(0, depth + line.count("<details") - line.count("</details>"))
            for k, i in enumerate(items):
                end = items[k + 1] if k + 1 < len(items) else len(lines)
                first = NUMBERED_ITEM_RE.sub("", lines[i], count=1)
                segment = "\n".join([first, *lines[i + 1 : end]])
                if "<details" not in segment:
                    problems.append(f"{name}: item '{_short(lines[i])}' has no <details> answer")
    return problems


def _line_of(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _has_summary(text: str, end: int) -> bool:
    """The next non-space text after ``end`` starts with <summary, and its line closes it."""
    m = NONSPACE_RE.search(text, end)
    if m is None or text[m.start() : m.start() + len("<summary")].lower() != "<summary":
        return False
    eol = text.find("\n", m.start())
    return "</summary>" in text[m.start() : eol if eol >= 0 else len(text)].lower()


def _details_shape_problems(text: str) -> list[str]:
    """Unbalanced <details> tags and blocks that do not open with a summary, in line order.

    ``text`` is the note outside code (``_outside_code``). Blocks may nest. For one tag the
    summary problem comes before the unclosed one.
    """
    problems: list[tuple[int, int, str]] = []  # (position, order for one tag, message)
    open_tags: list[int] = []
    for m in DETAILS_TAG_RE.finditer(text):
        where = f"line {_line_of(text, m.start())}"
        if m.group().startswith("</"):
            if open_tags:
                open_tags.pop()
            else:
                problems.append((m.start(), 0, f"{where}: </details> closes nothing"))
            continue
        open_tags.append(m.start())
        if not _has_summary(text, m.end()):
            problems.append((m.start(), 0, f"{where}: <details> has no <summary>"))
    problems += [(pos, 1, f"line {_line_of(text, pos)}: <details> is never closed") for pos in open_tags]
    return [message for _, _, message in sorted(problems)]


# \( and \[ that open math; after another backslash they are a line break, as in \\[4pt].
_PAREN_MATH_OPEN_RE = re.compile(r"(?<!\\)\\\(")
_BRACKET_MATH_OPEN_RE = re.compile(r"(?<!\\)\\\[")
# A line break or an escaped dollar sign, read in pairs from left to right, and what stands for its two
# characters: no space, so that $a \\$ and $\$5$ stay formulas.
_BREAK_OR_DOLLAR_RE = re.compile(r"\\[\\$]")
_PAIR_HOLD = "\ue008" * 2


def _math_form_problems(text: str) -> list[str]:
    """Math that GitHub does not render, and stray dollar signs, at most one of each per line.

    ``text`` is the note outside code. A stray $ is one left after \\$ and the line breaks are
    hidden and display math (across lines) and inline math removed; each removed span keeps its
    newlines. \\( and \\[ are looked for in the same rest, so the row spacing of an aligned block
    gives nothing.
    """
    def keep_newlines(m: re.Match) -> str:
        return "\n" * m.group().count("\n")

    rest = DISPLAY_MATH_RE.sub(keep_newlines, _BREAK_OR_DOLLAR_RE.sub(_PAIR_HOLD, text))
    rest = INLINE_MATH_RE.sub(keep_newlines, rest)
    problems: list[str] = []
    for n, left in enumerate(rest.split("\n"), 1):
        if _PAREN_MATH_OPEN_RE.search(left):
            problems.append(f"line {n}: \\( … \\) does not render on GitHub: write $…$")
        if _BRACKET_MATH_OPEN_RE.search(left):
            problems.append(f"line {n}: \\[ … \\] does not render on GitHub: write $$…$$")
        if "$" in left:
            problems.append(f"line {n}: unescaped $ outside math: write \\$ for a currency sign")
    return problems


def _round(x: float | None) -> float | None:
    return None if x is None else round(x, 2)


def _check_args(goal: str, quote_density: str) -> None:
    if goal not in GOALS:
        raise ValueError(f"unknown goal {goal!r}; expected one of {', '.join(GOALS)}")
    if quote_density not in QUOTE_DENSITIES:
        raise ValueError(f"unknown quote_density {quote_density!r}; expected one of {', '.join(QUOTE_DENSITIES)}")


def _prose(md: str) -> tuple[str, list[str]]:
    """The lecture prose P of ``md``, and its lines as quotes are read from them, their pictures held."""
    md = without_picture_blocks(md)
    quote_lines = strip_marker_sections(strip_code(hold_pictures(md))).split("\n")
    return strip_marker_sections(strip_code(md)), quote_lines


def _lecture_blockquotes(quote_lines: list[str]) -> list[tuple[int, int]]:
    """The ``_blockquotes`` that quote the lecture: no callout, and more than a picture."""
    return [
        (a, b) for a, b in _blockquotes(quote_lines)
        if not CALLOUT_START_RE.match(quote_lines[a]) and not _shows_only_pictures(quote_lines[a:b])
    ]


def _counts(p: str, quote_lines: list[str], w_lines: list[str], lang: str) -> dict:
    """The raw numbers the per-minute and quote rules use, from the prose P (``_prose``) and the note W.

    Quotes are found on the raw lines; quoted characters and the prose's non-space
    characters are both counted on the ``_measured`` text, so citations and link
    addresses count on neither side.
    """
    inline_all = [q for line in quote_lines for q in _inline_quotes(line)]
    blocks = _lecture_blockquotes(quote_lines)
    return {
        "units": _length(p, lang),
        "times": sum(1 for c in parse(p) if c.kind == "time"),
        "quotes": len(inline_all) + len(blocks),
        "quote_chars": sum(_nonspace(_measured(q)) for q in inline_all) + sum(
            _nonspace(_measured(BLOCKQUOTE_PREFIX_RE.sub("", line))) for a, b in blocks for line in quote_lines[a:b]
        ),
        "nonspace": _nonspace(_measured(p)),
        "h2": sum(1 for line in w_lines if line.startswith("## ")),
    }


def _length_window(goal: str, unit_key: str, duration_min: float) -> tuple[float, float]:
    lo, hi = THRESHOLDS["length_per_min"][goal][unit_key]
    return lo, max(hi, THRESHOLDS["length_ceiling_min"][unit_key] / duration_min)


def _h2_cap(duration_min: float) -> int:
    return max(THRESHOLDS["h2_per_90min"], math.ceil(THRESHOLDS["h2_per_90min"] * duration_min / 90))


def _is_cross(lang: str, lecture_lang: str | None) -> bool:
    """A CJK note of a non-CJK lecture: its quotes are measured as a ratio, not a share."""
    return lecture_lang is not None and is_cjk_language(lang) and not is_cjk_language(lecture_lang)


def measure_note(
    md: str,
    lang: str,
    goal: str,
    duration_min: float | None,
    lecture_lang: str | None = None,
    quote_density: str = "standard",
) -> dict:
    """What the per-minute and quote rules of ``check_note`` measure, with their limits.

    ``length``: the units of the lecture prose (the note without code, marker sections and
    the pictures that stand alone with their captions, counted by ``units`` with the citation
    groups left out), in all and per minute, with the window. ``time_citations`` and
    ``quotes``: per minute, with the minimum.
    One of ``quote_ratio`` (a CJK note of a non-CJK lecture: quoted characters per
    CJK character of prose) and ``quote_share`` (quoted characters over the prose's non-space
    characters) is set, the other is None.
    ``h2``: the number of H2 headings and the cap. Per-minute values and limits are None
    when the duration is unknown. When the prose is ``unsegmented`` (a script the checks
    cannot split into words), ``length`` keeps its unit and its other values are None.
    Numbers are rounded to two decimals.
    """
    _check_args(goal, quote_density)
    cjk = is_cjk_language(lang)
    unit_key = "cjk" if cjk else "words"
    known = duration_min is not None and duration_min > 0
    p, quote_lines = _prose(md)
    n = _counts(p, quote_lines, strip_code(md).split("\n"), lang)

    def per_min(count: int) -> float | None:
        return _round(count / duration_min) if known else None

    if _is_cross(lang, lecture_lang):
        ratio = {"value": _round(n["quote_chars"] / n["units"]) if n["units"] else None,
                 "window": list(THRESHOLDS["cross_language_quote_ratio"][quote_density])}
        share = None
    else:
        ratio = None
        share = {"value": _round(n["quote_chars"] / n["nonspace"]) if n["nonspace"] else None,
                 "window": list(THRESHOLDS["same_language_quote_share"])}
    if unsegmented(strip_markup(p)):
        length = {"unit": "CJK characters" if cjk else "words", "total": None, "per_min": None, "window": None}
    else:
        length = {
            "unit": "CJK characters" if cjk else "words",
            "total": n["units"],
            "per_min": per_min(n["units"]),
            "window": [_round(x) for x in _length_window(goal, unit_key, duration_min)] if known else None,
        }
    return {
        "minutes": _round(duration_min) if known else None,
        "length": length,
        "time_citations": {"per_min": per_min(n["times"]), "min": THRESHOLDS["timestamps_per_min"][goal] if known else None},
        "quotes": {"per_min": per_min(n["quotes"]), "min": THRESHOLDS["quotes_per_min"][goal] if known else None},
        "quote_ratio": ratio,
        "quote_share": share,
        "h2": {"count": n["h2"], "max": _h2_cap(duration_min) if known else None},
    }


def check_note(
    md: str,
    lang: str,
    goal: str,
    duration_min: float | None,
    target: str,
    lecture_lang: str | None = None,
    quote_density: str = "standard",
) -> list[CheckResult]:
    """One CheckResult per rule, in a fixed order; `duration` is appended when unknown.

    When the lecture prose is ``unsegmented``, the word rules (length, thin_section,
    long_paragraph) are WARN with the one detail NOT_APPLIED; length stays skipped when
    the duration is unknown.

    ``quote_density`` (light, standard or dense) picks the quote-ratio window of a CJK
    note of a non-CJK lecture; the same-language share does not depend on it.
    """
    _check_args(goal, quote_density)
    cjk = is_cjk_language(lang)
    unit_key = "cjk" if cjk else "words"
    unit_name = "CJK characters" if cjk else "words"
    known = duration_min is not None and duration_min > 0

    w = strip_code(md)
    # strip_code keeps one line per line outside fenced blocks: map W's lines back to the note's.
    raw_lines = md.split("\n")
    w_line_numbers = [n for n, fenced in enumerate(fenced_lines(raw_lines), 1) if not fenced]
    p, quote_lines = _prose(md)
    bodies = marker_sections(w)
    w_lines = w.split("\n")
    p_lines = p.split("\n")
    para_indexes = _split(p_lines)[0]
    paras = [[p_lines[i] for i in para] for para in para_indexes]
    outside_code = _outside_code(md)
    # Words cannot be counted in a script the checks cannot split.
    words_apply = not unsegmented(strip_markup(p))

    results: list[CheckResult] = []

    # -- FAIL rules
    results.append(_result("markers", "FAIL", _marker_problems(w_lines, w_line_numbers)))
    results.append(_result("h4", "FAIL", [f"H4 or deeper: {_short(x)}" for x in w_lines if H4_RE.match(x)]))
    results.append(
        _result(
            "numbered_heading",
            "FAIL",
            [f"numbered heading: {_short(x)}" for x in w_lines if NUMBERED_HEADING_RE.match(x)],
        )
    )
    bad_callouts = []
    for line in w_lines:
        m = CALLOUT_RE.match(line)
        if m and m.group(1).upper() not in CALLOUT_TYPES:
            bad_callouts.append(f"callout type [!{m.group(1)}] is not allowed")
    results.append(_result("callout_type", "FAIL", bad_callouts))
    results.append(_result("toc_mismatch", "FAIL", _toc_problems(w_lines, target)))
    results.append(_result("details_missing", "FAIL", _details_problems(bodies)))
    results.append(_result("details_shape", "FAIL", _details_shape_problems(outside_code)))

    para_quotes = [[q for i in para for q in _inline_quotes(quote_lines[i])] for para in para_indexes]
    results.append(
        _result(
            "quotes_per_paragraph",
            "FAIL",
            [
                f"{len(qs)} quotes in paragraph '{_short(para[0])}'"
                for para, qs in zip(paras, para_quotes)
                if len(qs) > THRESHOLDS["quotes_per_paragraph"]
            ],
        )
    )

    uncited_blocks = []
    for a, b in _lecture_blockquotes(quote_lines):
        text = "\n".join(p_lines[a:b])
        after = next((x for x in p_lines[b:] if x.strip()), "")
        if not parse(text) and not parse(after):
            uncited_blocks.append(f"blockquote '{_short(p_lines[a])}' has no citation")
    results.append(_result("uncited_blockquote", "FAIL", uncited_blocks))
    results.append(
        _result(
            "uncited_quote",
            "FAIL",
            [
                f"quote in paragraph '{_short(para[0])}' has no citation"
                for para, qs in zip(paras, para_quotes)
                if qs and not parse("\n".join(para))
            ],
        )
    )

    # -- WARN rules
    counts = _counts(p, quote_lines, w_lines, lang)
    quote_count, quote_chars, p_units = counts["quotes"], counts["quote_chars"], counts["units"]

    if known:
        lo, hi = _length_window(goal, unit_key, duration_min)
        rate = p_units / duration_min
        if not words_apply:
            results.append(_not_applied("length"))
        else:
            results.append(
                _result(
                    "length",
                    "WARN",
                    []
                    if lo <= rate <= hi
                    else [f"{rate:.1f} {unit_name} per minute, expected {lo}–{_num(hi)} for {goal}"],
                )
            )
        times = counts["times"]
        t_min = THRESHOLDS["timestamps_per_min"][goal]
        results.append(
            _result(
                "timestamps",
                "WARN",
                []
                if times / duration_min >= t_min
                else [f"{times / duration_min:.2f} timestamps per minute, expected at least {t_min}"],
            )
        )
        q_min = THRESHOLDS["quotes_per_min"][goal]
        results.append(
            _result(
                "quotes",
                "WARN",
                []
                if quote_count / duration_min >= q_min
                else [f"{quote_count / duration_min:.2f} quotes per minute, expected at least {q_min}"],
            )
        )
        cap, h2 = _h2_cap(duration_min), counts["h2"]
        results.append(_result("h2_count", "WARN", [] if h2 <= cap else [f"{h2} H2 headings, at most {cap}"]))
    else:
        for name in ("length", "timestamps", "quotes", "h2_count"):
            results.append(_skipped(name, "duration unknown"))

    thin = []
    heading: str | None = None
    buf: list[str] = []

    def close_section() -> None:
        if heading is None:
            return
        text = "\n".join(x for x in buf if not _is_toc_line(x))
        if not text.strip():
            return
        n = _length(text, lang)
        if n < THRESHOLDS["thin_section"][unit_key]:
            thin.append(f"section '{_short(heading)}' has {n} {unit_name}")

    for line in p_lines:
        if line.startswith("## ") or line.startswith("# "):
            close_section()
            heading = line[3:].strip() if line.startswith("## ") else None
            buf = []
        else:
            buf.append(line)
    close_section()
    results.append(_result("thin_section", "WARN", thin) if words_apply else _not_applied("thin_section"))

    long_limit = THRESHOLDS["long_paragraph"][unit_key]
    long_paras = []
    for para in paras:
        n = _length("\n".join(para), lang)
        if n > long_limit:
            long_paras.append(f"paragraph '{_short(para[0])}' has {n} {unit_name}")
    results.append(_result("long_paragraph", "WARN", long_paras) if words_apply else _not_applied("long_paragraph"))

    bold = len(BOLD_RE.findall(p))
    results.append(
        _result(
            "bold",
            "WARN",
            [] if bold <= THRESHOLDS["bold_max"] else [f"{bold} bold spans, at most {THRESHOLDS['bold_max']}"],
        )
    )
    hl = len(HIGHLIGHT_RE.findall(p))
    hl_max = THRESHOLDS["highlights_max"] if target == "obsidian" else 0
    results.append(
        _result("highlights", "WARN", [] if hl <= hl_max else [f"{hl} ==highlights==, at most {hl_max} for {target}"])
    )
    bullets = sum(1 for line in p_lines if BULLET_RE.match(line) and not _is_toc_line(line))
    share = bullets / len(p_lines)
    results.append(
        _result(
            "bullets",
            "WARN",
            []
            if share <= THRESHOLDS["bullet_share_max"]
            else [f"{bullets} bullet lines of {len(p_lines)} ({share:.0%}), at most {THRESHOLDS['bullet_share_max']:.0%}"],
        )
    )
    results.append(_result("math_form", "WARN", _math_form_problems(outside_code)))

    if _is_cross(lang, lecture_lang):
        lo, hi = THRESHOLDS["cross_language_quote_ratio"][quote_density]
        ratio_problems = []
        if p_units:
            ratio = quote_chars / p_units
            if not lo <= ratio <= hi:
                ratio_problems.append(f"quote characters / {unit_name} = {ratio:.2f}, expected {lo}–{hi}")
        results.append(_result("quote_ratio", "WARN", ratio_problems))
        results.append(_skipped("quote_share", "cross-language note uses quote_ratio"))
    else:
        results.append(_skipped("quote_ratio", "same-language note uses quote_share"))
        lo, hi = THRESHOLDS["same_language_quote_share"]
        share_problems = []
        total = counts["nonspace"]
        if total:
            qshare = quote_chars / total
            if not lo <= qshare <= hi:
                share_problems.append(f"quote characters are {qshare:.0%} of the prose, expected {lo:.0%}–{hi:.0%}")
        results.append(_result("quote_share", "WARN", share_problems))

    if not known:
        results.append(CheckResult("duration", "WARN", ["duration unknown: per-minute checks skipped"]))
    return results
