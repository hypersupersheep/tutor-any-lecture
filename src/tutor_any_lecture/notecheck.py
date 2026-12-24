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
from .passages import (
    BLOCKQUOTE_PREFIX_RE,
    CALLOUT_START_RE,
    CALLOUT_TAG_RE,
    DETAILS_TAG_RE,
    HEADING_RE,
    TOC_MARKDOWN_RE,
    TOC_OBSIDIAN_RE,
    CutNote,
    cut,
    groups_in,
    is_toc_line,
    shows_only_pictures,
)
from .passages import CODE_HOLD_RE as HELD_CODE_RE
from .plan import QUOTE_DENSITIES
from .textstats import (
    ANGLE_URL_RE,
    BARE_URL_RE,
    CJK_RE,
    DISPLAY_MATH_RE,
    HTML_TAG_RE,
    INLINE_CODE_RE,
    INLINE_MATH_RE,
    MARK_RE,
    MD_LINK_URL_RE,
    _outside_code,
    _short,
    fenced_lines,
    is_cjk_language,
    mask_math,
    strip_code,
    strip_markup,
    units,
    unsegmented,
)
from .transcript import primary_subtag

THRESHOLDS = {
    "length_per_min": {"deep": {"cjk": (44, 89), "words": (26, 53)},
                       "exam": {"cjk": (30, 70), "words": (18, 42)},
                       "quick": {"cjk": (10, 25), "words": (6, 15)}},
    # The upper length bound, in total units, is never below this: a short lecture may have real paragraphs.
    "length_ceiling_min": {"cjk": 800, "words": 400},
    # At most one topic (H2) for every five minutes, and never fewer than 16 allowed.
    "minutes_per_topic": 5,
    "topics_max": 16,
    "thin_section": {"cjk": 150, "words": 90},
    "long_paragraph": {"cjk": 300, "words": 180},
    # More quotations in a paragraph FAIL; more than one WARN, unless quote_density is dense.
    "quotes_per_paragraph": 3,
    # This much text without a citation or the tutor's mark after it is named.
    "uncited_text": {"cjk": 25, "words": 15},
    "quote_min_chars": 15,
    # A quoted span that holds a CJK character is a quote from this many characters.
    "quote_min_cjk_chars": 6,
    "bold_max": 15,
    "highlights_max": 8,
    "bullet_share_max": 0.10,
    # The most quoted characters per CJK character of prose, for a CJK note of a non-CJK lecture, and per
    # non-space character of prose for any other, by quote_density (plan.QUOTE_DENSITIES, in that order).
    "cross_language_quote_ratio": {"light": 0.2, "standard": 0.6, "dense": 1.2},
    "same_language_quote_share": {"light": 0.10, "standard": 0.25, "dense": 0.40},
    # A stretch of the recording of this many seconds or more is cited, or listed as not covered.
    "uncited_stretch_s": 45,
    # A range longer than this says nothing about where the words stand: it reaches nothing.
    "cited_range_s": 300,
}

GOALS = ("deep", "exam", "quick")
MARKER_NAMES = ("pretest", "check", "not-covered", "errata")
SINGLE_MARKERS = ("pretest", "not-covered", "errata")
CALLOUT_TYPES = {"NOTE", "IMPORTANT", "WARNING", "CAUTION"}
# The H2s that are no topics, in any note, letter case aside.
FIXED_SECTIONS = frozenset({
    "about the course", "exercises", "formula table", "pretest", "not covered and errata",
    "课程与考试", "习题", "公式表", "课前测", "未讲到的内容和勘误",
})
# In a note in one of these languages every section that is no topic has one of these names.
FIXED_SECTION_LANGS = ("en", "zh")

MARKER_RE = re.compile(r"^\s*<!--\s*(/?)tal:([a-z-]+)\s*-->\s*$")
H4_RE = re.compile(r"^#{4,6} ")
# An outline prefix before a space: "1.", "2)", "1.2", "1.2.3". "2008 crisis" is not one.
NUMBERED_HEADING_RE = re.compile(r"^#+ *(?:\d+[.)]|\d+(?:\.\d+)+[.)]?) ")
CALLOUT_RE = re.compile(r"^\s*>\s*\[!([A-Za-z]+)\]")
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
BOLD_RE = re.compile(r"\*\*[^*\n]+\*\*")
HIGHLIGHT_RE = re.compile(r"==[^=\n]+==")
BULLET_RE = re.compile(r"^\s*[-*+] ")
# A list item line, as the paragraph splitter breaks on it.
LIST_ITEM_RE = re.compile(r"^\s*(?:[-*]|\d+\.) ")
NONSPACE_RE = re.compile(r"\S")
# cited_quotes holds each inline code span as <CODE_HOLD><index><CODE_HOLD> (a private-use character).
CODE_HOLD = "\ue001"
CODE_HOLD_RE = re.compile(rf"{CODE_HOLD}(\d+){CODE_HOLD}")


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


def cut_note(md: str) -> CutNote:
    """``md`` in blocks, its marker sections apart."""
    return cut(md, marker_section_lines(md.split("\n")))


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


def _counted(text: str, keeps_formulas: bool) -> str:
    """``text`` without what never counts: citation groups, the tutor's mark, a box's ``[!TYPE]``, HTML tags and
    held code. What looks like one of them inside a formula belongs to the formula, which stays or goes whole."""
    masked = mask_math(text)
    spans = [(start, end) for start, end, _ in groups_in(masked)]
    spans += [m.span() for pattern in (MARK_RE, CALLOUT_TAG_RE, HTML_TAG_RE, HELD_CODE_RE) for m in pattern.finditer(masked)]
    kept, at = [], 0
    for start, end in sorted(spans):
        kept.append((text if keeps_formulas else masked)[at:start])
        at = max(at, end)
    return " ".join([*kept, (text if keeps_formulas else masked)[at:]])


def _measured(text: str) -> str:
    """``text`` as the quote measures count it (``_counted``, its formulas kept): a Markdown link or image
    as its text only, no angle or bare URLs, no held picture. Other markup stays."""
    text = MD_LINK_URL_RE.sub(lambda m: m.group(1).lstrip("!")[1:-1], _counted(text, keeps_formulas=True))
    text = ANGLE_URL_RE.sub(" ", text)
    return BARE_URL_RE.sub(" ", text).replace(PICTURE_HOLD, "")


def _length(text: str, lang: str) -> int:
    """The ``units`` of ``text`` that count (``_counted``)."""
    return units(_counted(text, keeps_formulas=False), lang)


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


_CLOSERS = r"""[*_"'”’»」』）)\]]*"""
SENTENCE_END_RE = re.compile(rf"[。！？]+{_CLOSERS}|[.!?]+{_CLOSERS}(?=\s|$|{CJK_RE.pattern})")
QUESTION_END_RE = re.compile(rf"[?？]{_CLOSERS}$")


def _without_questions(text: str) -> str:
    """``text`` without its sentences that end in a question mark."""
    kept, at = [], 0
    for end in [*(m.end() for m in SENTENCE_END_RE.finditer(text)), len(text)]:
        if not QUESTION_END_RE.search(text[at:end]):
            kept.append(text[at:end])
        at = end
    return "".join(kept)


def _uncited_paragraphs(note: CutNote, lang: str) -> list[str]:
    """The passages and boxes of the body that neither cite nor carry the tutor's mark, or go on for long after it."""
    cjk = is_cjk_language(lang)
    limit = THRESHOLDS["uncited_text"]["cjk" if cjk else "words"]

    def problem(name: str, blocks, is_box: bool) -> str | None:
        cites, is_marked, rest = note.after_last_citation(blocks)
        if name.startswith("NOTE ") and not is_marked:
            return "has no (tutor)"
        n = sum(_length(_without_questions(text), lang) for text in rest)
        if not cites and not is_marked:
            return "has neither a citation nor (tutor)" if is_box or n >= limit else None
        unit = "CJK characters" if cjk else "words"
        return f"goes on for {n} {unit} after its last citation" if n >= limit else None

    found: list[tuple[int, str]] = []
    for passage in note.passages:
        text = next((b for b in passage if b.kind == "text"), None)
        if text is None or passage[0].start < note.body or passage[0].details:
            continue
        if message := problem("paragraph", passage, is_box=False):
            found.append((text.start, f"paragraph '{_short(note.written(text.start, text.end))}' {message}"))
    for box in note.blocks:
        if box.kind != "box" or box.start < note.body or box.details:
            continue
        kind = CALLOUT_TAG_RE.search(note.raw[box.start])
        name = f"{kind.group(1).upper()} box" if kind else "box"
        if message := problem(name, box.inner, is_box=True):
            found.append((box.start, f"{name} '{_short(note.written(box.start, box.end))}' {message}"))
    return [message for _, message in sorted(found)]


# "equation (3)" and its like. 式 after one of the characters in brackets is another word: 形式, 方式, 模式 and so on.
EQUATION_RE = re.compile(
    r"(?:(?<![^\W_])(?ai:equations?|eqs?\.|formulas?|formulae)|公式|等式|方程|(?<![形方模格样款版正])式)"
    r"\s*[(（]([0-9]{1,3})[)）]")


def _equation_numbers(note: CutNote) -> list[str]:
    """The numbers of formulas that the note names and no ``\\tag`` gives, each once.

    Quotations and blockquotes are the lecture's words, and so is the errata section.
    """
    left_out = {i for name, a, b in _sections(note.raw) if name == "errata" for i in range(a, b)}
    for a, b in _blockquotes(note.lines):
        if not CALLOUT_START_RE.match(note.lines[a]):
            left_out |= set(range(a, b))
    text = "\n".join("" if i in left_out else line for i, line in enumerate(note.lines))
    own = "\n".join(INLINE_QUOTE_RE.sub(" ", line) for line in mask_math(text).split("\n"))
    named = dict.fromkeys(str(int(n)) for n in EQUATION_RE.findall(own))
    tags = {n.strip() for n in re.findall(r"\\tag\*?\{([^{}]*)\}", "\n".join(note.lines))}
    return [f"equation ({n}) has no \\tag{{{n}}}" for n in named if n not in tags]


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


def _joined(note: CutNote, indexes) -> str:
    return "\n".join(note.lines[i] for i in indexes)


def _is_topic(note: CutNote, start: int, end: int) -> bool:
    """Whether the H2 section of these lines is one of the lecture's topics, by its heading and what stands in it."""
    if note.raw[start][3:].strip().casefold() in FIXED_SECTIONS:
        return False
    # The line below a table that holds its citation belongs to the table.
    kinds = {b.kind for b in note.blocks if start < b.start < end and not note.only_cites(b)}
    return kinds not in ({"marker"}, {"table"})


def _topics(note: CutNote, lang: str) -> list[tuple[int, int]]:
    """(index of the heading, index after the last line) of each H2 section that is one of the lecture's topics."""
    heads = [b.start for b in note.blocks if b.kind == "heading" and note.lines[b.start].startswith(("# ", "## "))]
    sections = [(a, b) for a, b in zip(heads, [*heads[1:], len(note.lines)]) if note.lines[a].startswith("## ")]
    if primary_subtag(lang) not in FIXED_SECTION_LANGS:
        # The names of the sections after the topics are translated there: the last questions tell where they begin.
        asks = {start for name, start, _ in _sections(note.raw) if name == "check"}
        with_questions = [k for k, (a, b) in enumerate(sections) if not asks.isdisjoint(range(a, b))]
        if with_questions:
            sections = sections[: with_questions[-1] + 1]
    return [(a, b) for a, b in sections if _is_topic(note, a, b)]


def _counts(note: CutNote, lang: str) -> dict:
    """The raw numbers of the per-minute and quote rules, from the prose of ``note`` (``CutNote.prose_lines``).

    Quoted characters and the prose's non-space characters are both counted on the ``_measured`` text, so
    citations and link addresses count on neither side.
    """
    indexes = note.prose_lines()
    prose = _joined(note, indexes)
    inline = [q for i in indexes for q in _inline_quotes(note.lines[i])]
    blocks = [note.lines[b.start : b.end] for b in note.blocks if b.kind == "quote" and b.start in set(indexes)]
    blocks = [lines for lines in blocks if not shows_only_pictures("\n".join(lines))]
    return {
        "units": _length(prose, lang),
        "times": sum(1 for c in parse(prose) if c.kind == "time"),
        "quotes": len(inline) + len(blocks),
        "quote_chars": sum(_nonspace(_measured(q)) for q in inline) + sum(
            _nonspace(_measured(BLOCKQUOTE_PREFIX_RE.sub("", line))) for lines in blocks for line in lines
        ),
        "nonspace": _nonspace(_measured(prose)),
    }


def _length_window(goal: str, unit_key: str, duration_min: float) -> tuple[float, float]:
    lo, hi = THRESHOLDS["length_per_min"][goal][unit_key]
    return lo, max(hi, THRESHOLDS["length_ceiling_min"][unit_key] / duration_min)


def _topics_cap(duration_min: float) -> int:
    return max(THRESHOLDS["topics_max"], math.ceil(duration_min / THRESHOLDS["minutes_per_topic"]))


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

    ``length``: the units of the note's own prose (``CutNote.prose_lines``, counted by ``_length``),
    in all and per minute, with the window. ``time_citations`` and ``quotes``: per minute.
    One of ``quote_ratio`` (a CJK note of a non-CJK lecture: quoted characters per
    CJK character of prose) and ``quote_share`` (quoted characters over the prose's non-space
    characters) is set, with the most that ``quote_density`` allows; the other is None.
    ``h2``: the number of topics (``_topics``) and the most allowed. Per-minute values and their
    limits are None when the duration is unknown. When the prose is ``unsegmented`` (a script the checks
    cannot split into words), ``length`` keeps its unit and its other values are None.
    Numbers are rounded to two decimals.
    """
    _check_args(goal, quote_density)
    cjk = is_cjk_language(lang)
    unit_key = "cjk" if cjk else "words"
    known = duration_min is not None and duration_min > 0
    note = cut_note(md)
    n = _counts(note, lang)

    def per_min(count: int) -> float | None:
        return _round(count / duration_min) if known else None

    if _is_cross(lang, lecture_lang):
        ratio = {"value": _round(n["quote_chars"] / n["units"]) if n["units"] else None,
                 "max": THRESHOLDS["cross_language_quote_ratio"][quote_density]}
        share = None
    else:
        ratio = None
        share = {"value": _round(n["quote_chars"] / n["nonspace"]) if n["nonspace"] else None,
                 "max": THRESHOLDS["same_language_quote_share"][quote_density]}
    if unsegmented(strip_markup(_prose(md)[0])):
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
        "time_citations": {"per_min": per_min(n["times"])},
        "quotes": {"per_min": per_min(n["quotes"])},
        "quote_ratio": ratio,
        "quote_share": share,
        "h2": {"count": len(_topics(note, lang)), "max": _topics_cap(duration_min) if known else None},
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

    ``quote_density`` (light, standard or dense) picks the most that quotations may take of
    the note, and whether a paragraph may hold more than one.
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
    note = cut_note(md)
    prose = set(note.prose_lines())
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

    crowded, too_many = [], False
    for place in note.paragraphs():
        n = sum(len(_inline_quotes(note.lines[i])) for i in range(place.start, place.end))
        shown = f"{n} quotes in paragraph '{_short(note.written(place.start, place.end))}'"
        if n > THRESHOLDS["quotes_per_paragraph"]:
            too_many = True
            crowded.append(shown)
        elif n > 1 and quote_density != "dense":
            crowded.append(f"{shown}, at most 1 for {quote_density}")
    results.append(_result("quotes_per_paragraph", "FAIL" if too_many else "WARN", crowded))

    para_quotes = [[q for i in para for q in _inline_quotes(quote_lines[i])] for para in para_indexes]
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
    counts = _counts(note, lang)
    quote_chars, p_units = counts["quote_chars"], counts["units"]
    topics = _topics(note, lang)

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
        cap = _topics_cap(duration_min)
        too_many_topics = [f"{len(topics)} topics (H2), at most {cap}"] if len(topics) > cap else []
        results.append(_result("h2_count", "WARN", too_many_topics))
    else:
        for name in ("length", "h2_count"):
            results.append(_skipped(name, "duration unknown"))

    def length_of(start: int, end: int) -> int:
        return _length(_joined(note, [i for i in range(start, end) if i in prose]), lang)

    thin = []
    for start, end in topics:
        if prose.isdisjoint(range(start + 1, end)):
            continue  # nothing but pictures, code or marker sections
        n = length_of(start + 1, end)
        if n < THRESHOLDS["thin_section"][unit_key]:
            thin.append(f"section '{_short(note.raw[start][3:])}' has {n} {unit_name}")
    results.append(_result("thin_section", "WARN", thin) if words_apply else _not_applied("thin_section"))

    long_limit = THRESHOLDS["long_paragraph"][unit_key]
    long_paras = []
    for place in note.paragraphs():
        n = length_of(place.start, place.end)
        if n > long_limit:
            long_paras.append(f"paragraph '{_short(note.written(place.start, place.end))}' has {n} {unit_name}")
    results.append(_result("long_paragraph", "WARN", long_paras) if words_apply else _not_applied("long_paragraph"))

    uncited = _uncited_paragraphs(note, lang)
    results.append(_result("uncited_paragraphs", "WARN", uncited) if words_apply
                   else _skipped("uncited_paragraphs", NOT_APPLIED))

    # The head has its own bold: "In short." and its like.
    first_h2 = next((i for i, line in enumerate(p_lines) if line.startswith("## ")), 0)
    bold = len(BOLD_RE.findall("\n".join(p_lines[first_h2:])))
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
    bullets = sum(1 for line in p_lines if BULLET_RE.match(line) and not is_toc_line(line))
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
    results.append(_result("equation_number", "WARN", _equation_numbers(note)))

    if _is_cross(lang, lecture_lang):
        top = THRESHOLDS["cross_language_quote_ratio"][quote_density]
        ratio_problems = []
        if p_units:
            ratio = quote_chars / p_units
            if ratio > top:
                ratio_problems.append(f"quote characters / {unit_name} = {ratio:.2f}, at most {top} for {quote_density}")
        results.append(_result("quote_ratio", "WARN", ratio_problems))
        results.append(_skipped("quote_share", "cross-language note uses quote_ratio"))
    else:
        results.append(_skipped("quote_ratio", "same-language note uses quote_share"))
        top = THRESHOLDS["same_language_quote_share"][quote_density]
        share_problems = []
        total = counts["nonspace"]
        if total:
            qshare = quote_chars / total
            if qshare > top:
                share_problems.append(
                    f"quote characters are {qshare:.0%} of the prose, at most {top:.0%} for {quote_density}")
        results.append(_result("quote_share", "WARN", share_problems))

    if not known:
        results.append(CheckResult("duration", "WARN", ["duration unknown: per-minute checks skipped"]))
    return results
