"""Structure and length checks for explanation.md, scaled by goal and duration.

Pure functions, standard library only. ``passages`` cuts the note into blocks (``cut_note``),
which the rules on length, quotations and citations read. The others read W (the note with code
removed), P (W without marker sections and without the pictures that stand alone, with their
captions) and the marker bodies of W.
"""

from __future__ import annotations

import math
import re
import unicodedata
from bisect import bisect_right
from typing import NamedTuple

from . import markup
from .checks import NOT_APPLIED, CheckResult
from .citations import Citation, parse
from .notepictures import PICTURE_HOLD, without_picture_blocks
from .passages import (
    BLOCKQUOTE_PREFIX_RE,
    CALLOUT_START_RE,
    CALLOUT_TAG_RE,
    CODE_HOLD_RE,
    DETAILS_TAG_RE,
    HEADING_RE,
    LIST_ITEM_RE,
    TOC_MARKDOWN_RE,
    TOC_OBSIDIAN_RE,
    CutNote,
    Place,
    cut,
    groups_in,
    is_toc_line,
    shows_only_pictures,
)
from .plan import QUOTE_DENSITIES
from .textstats import (
    ANGLE_URL_RE,
    BARE_URL_RE,
    CJK_CLASS,
    CJK_RE,
    DISPLAY_MATH_RE,
    HTML_TAG_RE,
    INLINE_MATH_RE,
    MARK_RE,
    MATH_MASK,
    MD_LINK_URL_RE,
    _outside_code,
    _short,
    fenced_lines,
    hide_escaped_dollars,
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
                       "quick": {"cjk": (13, 33), "words": (8, 20)}},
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
# The (open, close) quotation mark pairs. In one paragraph marks pair left to right, never
# nested: an opening mark takes the first closing mark of its pair after it.
QUOTE_PAIRS = (
    ('"', '"'), ("'", "'"), ("“", "”"), ("„", "“"), ("„", "”"), ("«", "»"), ("»", "«"),
    ("‘", "’"), ("‚", "‘"), ("‹", "›"), ("「", "」"), ("『", "』"), ("＂", "＂"),
)


# What stands right before a typed ' that opens a quotation: the start of the text, a blank, an opening bracket or
# mark, a dash, emphasis, one of = / | : ~ > or a CJK character, the punctuation of these scripts included.
_BEFORE_SINGLE = (rf"(?:(?<![\s\S])|(?<=[\s(\[{{<\"“‘„‚«‹\-\u2010-\u2015*_=/|:~>{CJK_CLASS}"
                  r"\u3001-\u303f\uff01-\uff0f\uff1a-\uff20\uff3b-\uff40\uff5b-\uff65]))")
# 's behind code, bold text, a link or a formula, and the words that English writes with an apostrophe in front,
# all but 's and 'n with a capital too, as at the start of a sentence.
_ELISION = (r"(?!(?:s|n|[Ee]m|[Bb]out|[Rr]ound|[Cc](?:ause|os|oz)|[Tt](?:ill?|is|was|were|will|would))"
            r"(?![^\W_]))")
_NO_WORD_BEFORE = rf"(?<!(?![{CJK_CLASS}])[^\W_])"
_BRACKET_CUT_OR_FORMULA = rf"[\[(（…{MATH_MASK}]|\.\.\."


def _inline_quote_pattern(pairs) -> re.Pattern:
    """One alternative per opening mark, its text in a group, up to the first of its closing marks.

    It is for a text whose formulas are masked (``mask_math``): a ' in one is a prime or a transpose.
    An ’ or a ' followed by a letter or digit is an apostrophe and closes nothing. A ' opens a quotation only
    where one can begin (``_BEFORE_SINGLE``), before a letter, a bracket, a cut or a formula: those in "the
    students' answers", "the '90s", "**Keynes**'s" and "'cause" open none. A " behind a letter or digit
    outside CJK opens one only when a letter, a digit, a bracket, a cut or a formula follows: 5" is a length.
    """
    opening = {
        "'": rf"{_BEFORE_SINGLE}'{_ELISION}(?=[^\W\d_]|{_BRACKET_CUT_OR_FORMULA})",
        '"': rf'(?:{_NO_WORD_BEFORE}"|"(?=[^\W_]|{_BRACKET_CUT_OR_FORMULA}))',
    }
    closers: dict[str, list[str]] = {}
    for o, c in pairs:
        closers.setdefault(o, []).append(c)
    alternatives = []
    for o, cs in closers.items():
        close = "|".join(rf"{c}(?![^\W_])" if c in "'’" else re.escape(c) for c in cs)
        alternatives.append(f"{opening.get(o, re.escape(o))}(.*?)(?:{close})")
    return re.compile("|".join(alternatives))


_INLINE_QUOTE_RE = _inline_quote_pattern(QUOTE_PAIRS)
# Where a quote's lead-in starts and its tail ends.
CLAUSE_END_RE = re.compile(r"[.!?;。！？；]")
BOLD_RE = re.compile(r"\*\*[^*\n]+\*\*")
HIGHLIGHT_RE = re.compile(r"==[^=\n]+==")
BULLET_RE = re.compile(r"^\s*[-*+] ")
NONSPACE_RE = re.compile(r"\S")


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


def marker_section_lines(lines: list[str], names: tuple[str, ...] = MARKER_NAMES) -> set[int]:
    """The indexes of the lines that belong to a marker section of ``names``, its two marker lines included."""
    return {i for name, start, end in _sections(lines) if name in names for i in range(start, end + 1)}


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


def _answer_lines(lines: list[str]) -> set[int]:
    """The indexes of the lines of the folded answers in the pretest and check sections."""
    found: set[int] = set()
    for name, start, end in _sections(lines):
        depth = 0
        for i in range(start + 1, end) if name in ("pretest", "check") else ():
            if depth or lines[i].lstrip().startswith("<details"):
                found.add(i)
            depth = max(0, depth + lines[i].count("<details") - lines[i].count("</details>"))
    return found


def _quoting_places(md: str) -> list[tuple[CutNote, list[Place]]]:
    """The places whose quotations are looked up: those of the note, then those of the answers of its questions."""
    lines = md.split("\n")
    answers = _answer_lines(lines)
    note, with_answers = cut_note(md), cut(md, marker_section_lines(lines) - answers)
    return [(note, note.places()), (with_answers, [p for p in with_answers.places() if p.start in answers])]


# ---------------------------------------------------------------- text helpers


def _is_quote(inner: str) -> bool:
    """A quoted span counts as a quote from 15 characters, or from 6 when it holds a CJK character."""
    key = "quote_min_cjk_chars" if CJK_RE.search(inner) else "quote_min_chars"
    return len(inner) >= THRESHOLDS[key]


class _Quoted(NamedTuple):
    """A quoted span of a text: its words, where its marks begin and end, and the text round it."""

    words: str
    start: int
    end: int
    lead_in: str  # the text before the opening mark back to the last clause end
    tail: str  # the text after the closing mark up to the next clause end or the text's end


def _quoted_spans(lines: list[str]) -> list[_Quoted]:
    """The quoted spans of ``lines``, read as one text with a space between two of them, marks paired left to right.

    The marks of a formula pair with none; the words are the text's own, formulas included.
    """
    masked = mask_math("\n".join(lines)).replace("\n", " ")
    text = " ".join(lines)
    out = []
    for m in _INLINE_QUOTE_RE.finditer(masked):
        out.append(_Quoted(text[slice(*m.span(m.lastindex))], *m.span(), CLAUSE_END_RE.split(text[: m.start()])[-1],
                           CLAUSE_END_RE.split(text[m.end() :])[0]))
    return out


def _is_quote_line(line: str) -> bool:
    return line.lstrip().startswith(">")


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
    spans += [m.span() for pattern in (MARK_RE, CALLOUT_TAG_RE, HTML_TAG_RE, CODE_HOLD_RE) for m in pattern.finditer(masked)]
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


def _quoted_in(note: CutNote, place: Place) -> list[tuple[tuple[int, int], tuple[int, int], _Quoted]]:
    """(start, end, span) of each quoted span in ``place``, a blockquote apart; start and end are (line, position).

    A span goes on over the end of a line as its paragraph does: up to an empty line, a list item or a table row.
    """
    runs: list[list[tuple[int, str]]] = [[]]
    for i in range(place.start, place.end):
        line = note.lines[i]
        if place.kind == "box":  # its marks go, the positions stay
            line = BLOCKQUOTE_PREFIX_RE.sub(lambda m: " " * len(m.group()), line)
        elif _is_quote_line(line):
            line = ""
        if not line.strip() or LIST_ITEM_RE.match(line) or line.lstrip().startswith("|"):
            runs.append([])
        runs[-1].append((i, line))
    found = []
    for run in runs:
        starts = [0]
        for _, line in run:
            starts.append(starts[-1] + len(line) + 1)

        def at(position: int) -> tuple[int, int]:
            k = bisect_right(starts, position) - 1
            return run[k][0], position - starts[k]

        found += [(at(q.start), at(q.end), q) for q in _quoted_spans([line for _, line in run])]
    return found


def _quotes_in(note: CutNote, place: Place) -> list[tuple[tuple[int, int], tuple[int, int], _Quoted]]:
    """Those of ``_quoted_in`` that are long enough to be a quotation."""
    return [found for found in _quoted_in(note, place) if _is_quote(found[2].words)]


def without_quotations(md: str) -> str:
    """The view of ``md`` (``CutNote.lines``), marker sections included, with spaces in place of every quoted span.

    Marks pair as they do for the quotations that are looked up (``_quoted_in``), and short spans go too. Lines and
    positions stay, and so does the ``>`` of a box. A blockquote that is no box stays whole.
    """
    note = cut(md, set())
    places = note.places()
    in_place = {i for place in places for i in range(place.start, place.end)}
    places += [Place("line", i, i + 1, (i, i + 1)) for i in range(len(note.lines)) if i not in in_place]
    lines = list(note.lines)
    for place in places:
        for (first, start), (last, end), _ in _quoted_in(note, place):
            for i in range(first, last + 1):
                a = start if i == first else len(lines[i]) - len(BLOCKQUOTE_PREFIX_RE.sub("", lines[i]))
                b = end if i == last else len(lines[i])
                lines[i] = lines[i][:a] + " " * (b - a) + lines[i][b:]
    return "\n".join(lines)


def cited_quotes(md: str, every_citation: bool = False) -> list[tuple[str, list[Citation]]]:
    """The quotations of the lecture prose that carry a citation, each with what it is held against.

    Code and contents lines are not read, and of the marker sections only the answers in ``pretest`` and
    ``check``, which come last. Inline code inside a quotation stays in its text as written, and citation
    groups are removed from it. A blockquote that is no box is one quotation. Each is held against its
    own citation (``CutNote.citations_of``), or with ``every_citation`` against all the citations of
    ``md``. Blockquotes come first, then inline quotations, each in document order.

    Nothing inside a picture (its description, its title, an attribute) is a quotation; a caption is a
    place of its own.
    """
    return [(q, cits) for q, cits, _ in _cited(md, every_citation)]


def cited_quote_contexts(md: str, every_citation: bool = False) -> list[tuple[str, list[Citation], str, str]]:
    """(quotation, citations, lead-in, tail) of each inline quotation, in the order ``cited_quotes``
    uses; blockquotes are left out, so these are the last entries of ``cited_quotes``.

    The lead-in is the text of the quotation's paragraph before its opening mark, back to the last
    ``.``, ``!``, ``?``, ``;``, ``。``, ``！``, ``？`` or ``；``; the tail is the text after its
    closing mark up to the next such mark or the paragraph's end.
    """
    return [(q, cits, *context) for q, cits, context in _cited(md, every_citation) if context is not None]


def _cited(md: str, every_citation: bool) -> list[tuple[str, list[Citation], tuple[str, str] | None]]:
    """``cited_quotes`` with the (lead-in, tail) of each inline quotation; None for a blockquote."""
    quoting = _quoting_places(md)
    note = quoting[0][0]
    every = [c for group in note.groups(0, len(note.lines)) for c in group.citations] if every_citation else []

    def restore(text: str) -> str:
        return note.restore(text).replace(PICTURE_HOLD, "")

    blocks, inline = [], []
    for note, place in ((note, place) for note, places in quoting for place in places):
        if place.kind == "blockquote":
            text = note.text(place.start, place.end)
            cits = every or note.citations_of(place, (place.start, 0), (place.start, 0))
            if cits and not shows_only_pictures(text):
                words = " ".join(BLOCKQUOTE_PREFIX_RE.sub("", line) for line in text.split("\n"))
                blocks.append((restore(_quoted_words(words)), cits, None))
            continue
        for start, end, q in _quotes_in(note, place):
            if cits := every or note.citations_of(place, start, end):
                inline.append((restore(_quoted_words(q.words)), cits, (restore(q.lead_in), restore(q.tail))))
    return blocks + inline


def _uncited_quotes(md: str) -> tuple[list[str], list[str]]:
    """The blockquotes, and the places with a quotation, that neither cite nor stand in a passage that does."""
    blocks, inline = [], []
    for note, place in ((note, place) for note, places in _quoting_places(md) for place in places):
        shown = f"'{_short(note.written(place.start, place.end))}' has no citation"
        if place.kind == "blockquote":
            cited = note.cited_by(place, (place.start, 0), (place.start, 0))
            if not cited and not shows_only_pictures(note.text(place.start, place.end)):
                blocks.append(f"blockquote {shown}")
        elif place.kind in ("paragraph", "box", "list item", "table row", "caption"):
            if not note.groups(*place.passage) and _quotes_in(note, place):
                inline.append(f"quote in {place.kind} {shown}")
    return blocks, inline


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
    lines = without_quotations("\n".join(note.raw)).split("\n")
    own = mask_math("\n".join("" if i in left_out else line for i, line in enumerate(lines)))
    named = dict.fromkeys(str(int(n)) for n in EQUATION_RE.findall(own))
    tags = {n.strip() for n in re.findall(r"\\tag\*?\{([^{}]*)\}", "\n".join(note.lines))}
    return [f"equation ({n}) has no \\tag{{{n}}}" for n in named if n not in tags]


def _nonspace(s: str) -> int:
    return sum(1 for c in s if not c.isspace())


# The enclosed letters (Ⓐ, 🄰, 🅐, 🅰), which are symbols to Unicode and letters to GitHub.
_ENCLOSED_LETTER_RE = re.compile("[\u24b6-\u24e9\U0001f130-\U0001f149\U0001f150-\U0001f169\U0001f170-\U0001f189]")


def _stays_in_a_slug(c: str) -> bool:
    """Whether GitHub keeps ``c`` in the link of a heading: letters, every mark (vowel signs, an emoji's variation
    selector), decimal digits, letter numbers (Ⅱ), connectors (_), hyphens and spaces. A superscript, a subscript,
    a circled number and a fraction go, as punctuation does."""
    category = unicodedata.category(c)
    return (c in "- " or category[0] in "LM" or category in ("Nd", "Nl", "Pc")
            or _ENCLOSED_LETTER_RE.match(c) is not None)


def _slug(h: str) -> str:
    return "".join(filter(_stays_in_a_slug, h.strip().lower())).replace(" ", "-")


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


def _toc_problems(w_lines: list[str], written: list[str], target: str) -> list[str]:
    """``written`` holds the lines of ``w_lines`` with their inline code: a slug keeps its words."""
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
    for line in written:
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
    """Math that GitHub does not render, a percent sign that hides the rest of its formula, and stray dollar
    signs, at most one of each per line.

    ``text`` is the note outside code. A stray $ is one left after \\$ and the line breaks are
    hidden and display math (across lines) and inline math removed; each removed span keeps its
    newlines. \\( and \\[ are looked for in the same rest, so the row spacing of an aligned block
    gives nothing.
    """
    in_comment: set[int] = set()

    def keep_newlines(m: re.Match) -> str:
        if percent := markup.BARE_PERCENT_RE.match(m.group()):
            in_comment.add(m.string.count("\n", 0, m.start() + percent.end()) + 1)
        return "\n" * m.group().count("\n")

    rest = DISPLAY_MATH_RE.sub(keep_newlines, _BREAK_OR_DOLLAR_RE.sub(_PAIR_HOLD, text))
    rest = INLINE_MATH_RE.sub(keep_newlines, rest)
    problems: list[str] = []
    for n, left in enumerate(rest.split("\n"), 1):
        if _PAREN_MATH_OPEN_RE.search(left):
            problems.append(f"line {n}: \\( … \\) does not render on GitHub: write $…$")
        if _BRACKET_MATH_OPEN_RE.search(left):
            problems.append(f"line {n}: \\[ … \\] does not render on GitHub: write $$…$$")
        if n in in_comment:
            problems.append(f"line {n}: {markup.PERCENT}")
        if "$" in left:
            problems.append(f"line {n}: unescaped $ outside math: write \\$ for a currency sign")
    return problems


_BOLD_MARK_RE = re.compile(r"(?<!\*)\*\*(?!\*)")
_DOLLAR_MATH_RE = re.compile(f"{DISPLAY_MATH_RE.pattern}|{INLINE_MATH_RE.pattern}", re.DOTALL)


def _is_punctuation(c: str) -> bool:
    return unicodedata.category(c)[0] in "PS"


def _bold_form_problems(note: CutNote) -> list[str]:
    """The first bold text of each line that a CommonMark viewer shows with its asterisks.

    There a ``**`` before punctuation opens only after a space, punctuation or the line's beginning, and one behind
    punctuation closes only before a space, punctuation or the line's end. None opens before a space or closes
    behind one.
    """
    # Held code shows a backtick and a held picture a bracket to what stands beside it; every position stays.
    text = CODE_HOLD_RE.sub("`", "\n".join(note.lines)).replace(PICTURE_HOLD, ")")
    text = _DOLLAR_MATH_RE.sub(lambda m: m.group().replace("*", "x"), hide_escaped_dollars(text, _PAIR_HOLD))
    text = text.replace(_PAIR_HOLD, "\\$")
    problems = []
    for i, line in enumerate(text.split("\n")):
        marks = [m.start() for m in _BOLD_MARK_RE.finditer(line)]
        for start, end in zip(marks[::2], marks[1::2]):
            before, first, last, after = f" {line} "[start], line[start + 2], line[end - 1], f"{line} "[end + 2]
            opens = not first.isspace() and (not _is_punctuation(first) or before.isspace() or _is_punctuation(before))
            closes = not last.isspace() and (not _is_punctuation(last) or after.isspace() or _is_punctuation(after))
            if not (opens and closes):
                problems.append(f"line {i + 1}: {_short(note.restore(note.lines[i][start : end + 2]))} keeps its asterisks "
                                "in most viewers: put the punctuation outside the bold text, or a space beside it")
                break
    return problems


def _round(x: float | None) -> float | None:
    return None if x is None else round(x, 2)


def _check_args(goal: str, quote_density: str) -> None:
    if goal not in GOALS:
        raise ValueError(f"unknown goal {goal!r}; expected one of {', '.join(GOALS)}")
    if quote_density not in QUOTE_DENSITIES:
        raise ValueError(f"unknown quote_density {quote_density!r}; expected one of {', '.join(QUOTE_DENSITIES)}")


def _prose(md: str) -> str:
    """``md`` without code, marker sections and the pictures that stand alone, with their captions."""
    return strip_marker_sections(strip_code(without_picture_blocks(md)))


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
    own = set(indexes)
    inline = [q.words for place in note.places() if place.kind != "box" and place.start in own
              for _, _, q in _quotes_in(note, place)]
    blocks = [note.lines[b.start : b.end] for b in note.blocks if b.kind == "quote" and b.start in own]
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


def _length_problem(count: int, unit_name: str, goal: str, window: tuple[float, float], duration_min: float) -> str | None:
    """The detail for a note of ``count`` units outside ``window``, or None for one inside it.

    It counts in whole units, for the writer. The rate behind them is shown with one decimal, moved by one
    where the rounding would put it inside the window; the top of a window is cut, not rounded, to one decimal.
    """
    lo, hi = window
    # The small term keeps a product such as 8.2 * 50 = 409.99999999999994 from moving the border by one.
    least, most = math.ceil(lo * duration_min - 1e-6), math.floor(hi * duration_min + 1e-6)
    if least <= count <= most:
        return None
    top = math.floor(hi * 10 + 1e-6) / 10
    if count > most:
        off, limit, rate = f"{count - most:,} too many", f"at most {most:,}", max(count / duration_min, top + 0.1)
    else:
        off, limit, rate = f"{least - count:,} too few", f"at least {least:,}", min(count / duration_min, lo - 0.1)
    return f"{count:,} {unit_name}, {off}: {limit} for {goal} ({rate:.1f} a minute, {_num(lo)}–{_num(top)})"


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
    if unsegmented(strip_markup(_prose(md))):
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
    slides_only: bool = False,
) -> list[CheckResult]:
    """One CheckResult per rule, in a fixed order; `duration` is appended when unknown.

    An unknown duration is a WARN, but not of a unit made from slides alone, which has none to find.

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
    unfenced = [raw_lines[n - 1] for n in w_line_numbers]
    p = _prose(md)
    bodies = marker_sections(w)
    w_lines = w.split("\n")
    p_lines = p.split("\n")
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
    results.append(_result("toc_mismatch", "FAIL", _toc_problems(w_lines, unfenced, target)))
    results.append(_result("details_missing", "FAIL", _details_problems(bodies)))
    results.append(_result("details_shape", "FAIL", _details_shape_problems(outside_code)))

    crowded, too_many = [], False
    for place in note.paragraphs():
        n = len(_quotes_in(note, place))
        shown = f"{n} quotes in paragraph '{_short(note.written(place.start, place.end))}'"
        if n > THRESHOLDS["quotes_per_paragraph"]:
            too_many = True
            crowded.append(shown)
        elif n > 1 and quote_density != "dense":
            crowded.append(f"{shown}, at most 1 for {quote_density}")
    results.append(_result("quotes_per_paragraph", "FAIL" if too_many else "WARN", crowded))

    uncited_blocks, uncited_quotes = _uncited_quotes(md)
    results.append(_result("uncited_blockquote", "FAIL", uncited_blocks))
    results.append(_result("uncited_quote", "FAIL", uncited_quotes))

    # -- WARN rules
    counts = _counts(note, lang)
    quote_chars, p_units = counts["quote_chars"], counts["units"]
    topics = _topics(note, lang)

    if known:
        if not words_apply:
            results.append(_not_applied("length"))
        else:
            window = _length_window(goal, unit_key, duration_min)
            problem = _length_problem(p_units, unit_name, goal, window, duration_min)
            results.append(_result("length", "WARN", [problem] if problem else []))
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
    results.append(_result("bold_form", "WARN", _bold_form_problems(note)))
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
        results.append(_skipped("duration", "slides alone have no duration") if slides_only
                       else CheckResult("duration", "WARN", ["duration unknown: per-minute checks skipped"]))
    return results
