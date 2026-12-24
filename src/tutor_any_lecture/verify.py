"""The delivery gate: nine checks over one unit folder, written to verify.json.

``run_verify(unit)`` reads only files inside the unit and the packaged
``data/banned_phrases/<language>.txt``. The checks always come in the same order and under the
same names; a check whose output is not in plan.json is a PASS entry marked skipped.
"""

from __future__ import annotations

import json
import math
import re
import unicodedata
from bisect import bisect_right
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal
from importlib import resources
from itertools import product
from pathlib import Path

from .cards import load_cards, miss_rewritten, validate_cards
from .checks import NOT_APPLIED, CheckResult
from .citations import (
    TIME,
    TIME_RE,
    Citation,
    format_seconds,
    link_time_problems,
    link_times,
    parse,
    resolve,
    time_link_platform,
)
from .conceptmap import load_map, validate_map
from .items import load_items, validate_items
from .notecheck import (
    CALLOUT_START_RE,
    CALLOUT_TYPES,
    THRESHOLDS,
    check_note,
    cited_quote_contexts,
    cited_quotes,
    cut_note,
    marker_section_lines,
    marker_sections,
    measure_note,
    without_quotations,
)
from .notepictures import check_pictures, find_pictures
from .passages import BLOCKQUOTE_PREFIX_RE, LIST_ITEM_RE, CutNote
from .plan import Plan, load_plan, read_json, read_text
from .slides import PHOTO_COPY_RE, Page, is_key_frame, load_pages, max_label, min_label, page_ranges, page_words
from .source import SourceInfo

# verify removes code exactly as check_note and units() do.
from .textstats import (
    ANGLE_URL_RE,
    BARE_URL_RE,
    BRACKET_MATH_RE,
    CJK_RE,
    DISPLAY_MATH_RE,
    HTML_COMMENT_RE,
    HTML_TAG_RE,
    INLINE_CODE_RE,
    INLINE_MATH_RE,
    MD_LINK_URL_RE,
    PAREN_MATH_RE,
    _outside_code,
    _short,
    hide_escaped_dollars,
    mask_math,
    strip_code,
    unsegmented,
)
from .transcript import Segment, Transcript, clock_seconds
from .unit import UnitPaths

REPORT_PASS = "Automated checks passed; not visually reviewed."
REPORT_FAIL = "Automated checks failed."
SKIPPED = "skipped: not in plan.outputs"
MISSING_TRANSCRIPT = "sources/transcript.json missing"
DURATION_UNKNOWN = "duration unknown: time citations not range-checked"
SEVERITY = {"PASS": 0, "WARN": 1, "FAIL": 2}

# "\$" is a literal currency sign: hidden behind this placeholder while math is removed.
_DOLLAR_PLACEHOLDER = "\ue000"

# "slides N–M" (en dash or hyphen-minus) is a range when N <= M; "slide N" takes one number.
# Any number of them on a line.
NOT_COVERED_SLIDE_RE = re.compile(r"slides\s+(\d+)\s*[–-]\s*(\d+)|slides?\s+(\d+)", re.IGNORECASE)
# "3:00–10:00" or "3:00": two times joined by a hyphen, an en dash or an em dash are a range.
NOT_COVERED_TIME_RE = re.compile(rf"(?<!\d)(?<!\d:)({TIME})(?:[^\S\n]*[-–—][^\S\n]*({TIME}))?(?!:?\d)")
# The colon behind what an entry of the not-covered section names: its reason follows. "3:00" holds none.
ENTRY_END_RE = re.compile(r"：|:(?!\d)")
# What may stand between two places that share a colon, and before the colon: "slide 3 (0:21–0:30): small talk".
BESIDE_PLACES_RE = re.compile(r"[\s,，、()（）\[\]*_]*")
# coverage names this many stretches of the recording and counts the rest.
STRETCHES_NAMED = 8
# The citations check names this many key frames cited as slides, and counts the rest.
KEY_FRAMES_NAMED = 10

# terms
NOTE_CALLOUT_RE = re.compile(r"^\s*>\s*\[!NOTE\]", re.IGNORECASE)
CALLOUT_TAG_RE = re.compile(r"\[![A-Za-z]+\][+-]?")
LINK_TARGET_RE = re.compile(r"\]\([^)\n]*\)")
URL_RE = re.compile(r"<https?://[^>\s]*>|https?://\S+")
LATIN_WORD_RE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ɏḀ-ỿ]+")
# A word of a term: a letter first, and the digits behind it belong to it ("F1").
TERM_WORD_RE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ɏḀ-ỿ][A-Za-zÀ-ÖØ-öø-ɏḀ-ỿ0-9]*")
# "Mendel's Law" is one term, although a small letter stands in it.
_OWNED_RE = re.compile(r"['’]s ")
# A number up to XXXIX, as the Romans wrote it: centuries, kings, chapters and wars need no more, and with the
# larger letters CI, ML, MC and CD would be numbers too.
ROMAN_NUMBER_RE = re.compile(r"(?=[IVX])X{0,3}(?:IX|IV|V?I{0,3})")
# What stands before the first word of a sentence, a line or a cell, bullets and opening marks aside.
SENTENCE_START_RE = re.compile(r"(?:^|[.!?:;|…。！？：；])[^\w\n]*\Z", re.MULTILINE)
# Words that open a sentence and are no name. A lecture may never say them, so its text cannot show that.
SENTENCE_OPENERS = frozenset((
    "although as because but despite did does hence if like neither once only since so though thus under unless "
    "unlike until when whereas while without yet"
).split())
# Languages that capitalise every noun: a capital marks no term there.
NOUN_CAPITAL_LANGS = ("de", "lb")
# A Markdown link inside a citation group: shown as its text.
CITATION_LINK_RE = re.compile(r"\[([^\]\n]*)\]\([^()\s]*\)")

# quote_source: editorial marks split a quote; a cited time looks this far either side.
EDITORIAL_RE = re.compile(r"…|\.\.\.|\[[^\]\n]*\]")
NOT_LETTER_OR_DIGIT_RE = re.compile(r"[\W_]+")
CJK_SPACE_RE = re.compile(rf" (?={CJK_RE.pattern})|(?<={CJK_RE.pattern}) ")
# In normalised text a word ends at a space, at a CJK character or at either end.
_CJK_CHARS = CJK_RE.pattern[1:-1]
WORD_EDGE_BEFORE = rf"(?<![^ {_CJK_CHARS}])"
WORD_EDGE_AFTER = rf"(?![^ {_CJK_CHARS}])"
# The signs that turn a statement round. An arrow, "==", and the ">>" of a caption file are none, and a minus is one
# only right before a digit and not behind a letter, a digit or a closing bracket: "(1+r)-1" is also written "(1+r) - 1".
NO_SIGN_RE = re.compile(r"<?[-=]+>|<-+(?!\d)|<<+|>>+|={2,}")
SIGN_RE = re.compile(r"[<>!]=|[<>=≤≥≦≧⩽⩾≠+±]|(?<![^\W_])(?<![)\]}])[-−–](?=\d)")
_SIGN_WORDS = {
    "<": "lessthan", ">": "greaterthan", "=": "equals", "+": "plus", "±": "plusminus",
    **dict.fromkeys(("<=", "≤", "≦", "⩽"), "atmost"), **dict.fromkeys((">=", "≥", "≧", "⩾"), "atleast"),
    **dict.fromkeys(("!=", "≠"), "notequal"), **dict.fromkeys("-−–", "minus"),
}
QUOTE_WINDOW_S = 60
QUOTE_MIN_WORDS = 3
QUOTE_SHOWN_CHARS = 40
# errata_time: the words begin this near to the time beside them, in whole seconds.
ERRATA_REACH_S = 2
CELL_END_RE = re.compile(r"(?<!\\)\|")
# A place that names one of these holds what was seen there, not what was said.
SEEN_PLACE_RE = re.compile(r"\b(?:slide|board)s?\b", re.IGNORECASE)
# An insertion inside a word, as in "[T]he" or "rate[s]", is letters in brackets with a letter
# beside them. A word is letters and digits outside the CJK ranges, joined by inner apostrophes.
BRACKETED_LETTERS_RE = re.compile(r"\[[^\W\d_]+\]")
_WORD_CHARS = rf"(?:(?!{CJK_RE.pattern})[^\W_])+"
QUOTE_WORD_RE = re.compile(rf"{_WORD_CHARS}(?:['’]{_WORD_CHARS})*")
# With more insertions than this in a quotation, all are read the same way.
INSERTIONS_READ_APART = 4

# quote_source: who speaks. A transcript segment may begin with a speaker label of one to
# four words of capitals (each at least two characters), an optional number, then ": ".
SPEAKER_LABEL_RE = re.compile(r"([A-Z][A-Z.'-]+(?: [A-Z][A-Z.'-]+){0,3}(?: \d+)?): ")
STUDENT_LABEL_WORDS = ("STUDENT", "STUDENTS", "AUDIENCE")
SPEAKER_CHECK_LANGS = ("en", "zh")
# (English words, matched whole and ignoring case; Chinese words, matched as substrings)
STUDENT_WORDS = (("student", "students", "audience"), ("学生", "同学", "听众"))
SPEECH_WORDS = (
    ("says", "said", "asks", "asked", "answers", "answered", "replies", "replied", "responds", "responded",
     "suggests", "suggested", "adds", "added"),
    ("说", "问", "答", "提出", "指出"),
)
LECTURER_WORDS = (("lecturer", "professor", "teacher", "instructor"), ("讲师", "老师", "教授"))

# banned_phrases: a list file is named by a language's primary subtag; a space between two
# CJK characters is dropped, and a phrase end in a letter or digit outside CJK needs a word edge.
BANNED_LANG_RE = re.compile(r"[a-z]{2,8}")
CJK_PAIR_SPACE_RE = re.compile(rf"(?<={CJK_RE.pattern}) (?={CJK_RE.pattern})")
ALNUM_CHAR_RE = re.compile(r"[^\W_]")

# numbers, read after NFKC: digits, with or without groups of a comma and three digits and
# decimals, then optional spaces or tabs, then a unit; or 百分之 before the number (a percent);
# or a currency sign before it, with or without a scale word after it. A number is compared by
# its unit's key and its value. English forms ignore ASCII case only (so Turkish ı or İ is never
# read as i) and end at a word boundary; the rest are as written.
NUMBER_UNITS = {
    "%": ("%", "percent"),
    "bp": ("bp", "bps", "基点"),
    "year": ("year", "years", "年", "년"),
    "month": ("month", "months", "个月", "個月", "ヶ月", "か月", "カ月", "개월"),
    "week": ("week", "weeks", "周", "週", "星期", "个星期", "個星期", "週間"),
    "day": ("day", "days", "天", "日間"),
    "hour": ("hour", "hours", "小时", "小時", "个小时", "個小時", "時間", "시간"),
    "minute": ("minute", "minutes", "分钟", "分鐘", "分間"),
}
# The languages whose words for the units stand above (yue and cmn are Chinese too). A note in another one writes
# "5 años", "3,5 %" and "€ 1.250": only whole percentages and basis points can be compared with the sources there.
NUMBER_LANGS = ("en", "zh", "yue", "cmn", "ja", "ko")
_UNITS_OF_EVERY_LANGUAGE = ("%", "bp")
NUMBERS_NOT_APPLIED = f"units of time, amounts of money and decimals: {NOT_APPLIED}, compare them yourself"
_UNIT_KEY = {form: key for key, forms in NUMBER_UNITS.items() for form in forms}
_UNIT_FORMS_RE = "|".join(
    # (?ai:...) folds ASCII case inside the form only; \b after it keeps Unicode word rules
    rf"(?ai:{re.escape(form)})\b" if form.isascii() and form.isalpha() else re.escape(form)
    for form in sorted(_UNIT_KEY, key=len, reverse=True)  # longest first: 个星期 before 星期
)
# What a scale word after an amount multiplies it by: whole words after at most one space, and
# letters right after the digits.
_CJK_SCALES = {"万": 10**4, "百万": 10**6, "千万": 10**7, "亿": 10**8, "百亿": 10**10, "千亿": 10**11, "万亿": 10**12}
SCALE_WORDS = {
    "thousand": 10**3, "million": 10**6, "billion": 10**9, "trillion": 10**12,
    **_CJK_SCALES,
    **{word.replace("万", "萬").replace("亿", "億"): scale for word, scale in _CJK_SCALES.items()},
}
SCALE_LETTERS = {
    "k": 10**3, "m": 10**6, "mn": 10**6, "b": 10**9, "bn": 10**9, "t": 10**12, "tn": 10**12,
}
_SCALES = {**SCALE_WORDS, **SCALE_LETTERS}


def _scale_forms(forms) -> str:
    """The scale words as alternatives, the longest first; no letter or digit outside CJK follows a Latin one."""
    return "|".join(
        rf"(?ai:{form})(?!{_WORD_CHARS})" if form.isascii() else form for form in sorted(forms, key=len, reverse=True)
    )


# Stands for each fraction, power and circled or footnote number (½, ², ①), which NFKC would turn into digits.
NO_DIGIT = "^"
_NUMBER = r"[0-9]+(?:,[0-9]{3}(?![0-9]))*(?:\.[0-9]+)?"
# After an amount: more of a number that is written in a way not read here ("€3,5", "$2½").
_NUMBER_ENDS = r"(?![0-9^]|[.,][0-9])"
# 90 年代, 3 年级, 10 周年 and 18 周岁 are a decade, a school year, an anniversary and an age.
_LONGER_WORD = r"(?!(?<=年)[代级級]|(?<=[周週])[年岁歲])"


def _number_pattern(percent_before: str) -> re.Pattern:
    """The numbers with a unit; ``percent_before`` is what makes the number right behind it a percentage."""
    return re.compile(
        rf"(?:{percent_before})(?P<percent_of>{_NUMBER}){_NUMBER_ENDS}"
        rf"|(?<![0-9])(?<![0-9],)(?P<number>{_NUMBER})[ \t]*(?P<unit>{_UNIT_FORMS_RE}){_LONGER_WORD}"
        rf"|(?P<currency>[£$€¥])\s?(?P<amount>{_NUMBER}){_NUMBER_ENDS}"
        rf"(?:\s?(?P<scale_word>{_scale_forms(SCALE_WORDS)})|(?P<scale_letters>{_scale_forms(SCALE_LETTERS)}))?",
    )


NUMBER_RE = _number_pattern("百分之")
# Turkish writes %5.
TURKISH_NUMBER_RE = _number_pattern("百分之|(?<![0-9])%")
# In a language outside NUMBER_LANGS a comma or a full stop inside a number may part decimals or thousands. A blank, an
# apostrophe or one more full stop parts thousands: only the end of "1 000 %" is read as a number.
_SEPARATOR_RE = re.compile(r"[.,]")
_LONGER_NUMBER_RE = re.compile(r"[0-9][ .'’]\Z")
# Not numbers: a calendar year (1000 to 2999 before 年 or 년) and an ordinal (after 第).
CALENDAR_YEAR_UNITS = ("年", "년")
ORDINAL_PREFIX = "第"


# ---------------------------------------------------------------- text views


def _without_math(text: str, put) -> str:
    """``text`` with ``put`` (a text, or a function of the match) for each formula: $$…$$, \\[…\\],
    \\(…\\), then inline $…$ by the pandoc rule."""
    text = hide_escaped_dollars(text, _DOLLAR_PLACEHOLDER)
    for pattern in (DISPLAY_MATH_RE, BRACKET_MATH_RE, PAREN_MATH_RE, INLINE_MATH_RE):
        text = pattern.sub(put, text)
    return text.replace(_DOLLAR_PLACEHOLDER, "\\$")


def _own_words(note: CutNote, lines: list[str]) -> str:
    """The note's own prose, which the terms and numbers checks read: without NOTE boxes and formulas.

    ``lines`` are those of ``note``, whole or without what the tutor's mark covers. An empty line parts
    two that do not follow one another in the note, so that a paragraph can be told from the next.
    """
    boxes = {i for b in note.blocks if b.kind == "box" and NOTE_CALLOUT_RE.match(note.lines[b.start])
             for i in range(b.start, b.end)}
    text, last = "", -1
    for i in note.prose_lines():
        if i not in boxes:
            text += ("" if last < 0 else "\n" if i == last + 1 else "\n\n") + lines[i]
            last = i
    return _without_math(text, " ")


def _link_text(m: re.Match) -> str:
    """What a match of ``MD_LINK_URL_RE`` shows: the text of the link or the image."""
    return m.group(1).lstrip("!")[1:-1]


def _slide_number(page) -> int:
    return int(page.label) if page.label is not None else page.n


def _dedupe(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))


# ---------------------------------------------------------------- folding


def _entry(name: str, status: str, details: list[str]) -> dict:
    return {"name": name, "status": status, "details": details}


def _fold(name: str, results: list[CheckResult]) -> dict:
    """One entry: the worst sub-result, with each non-PASS detail as "<sub-name>: <detail>"."""
    status = max((r.status for r in results), key=SEVERITY.__getitem__, default="PASS")
    details: list[str] = []
    for r in results:
        if r.status == "PASS":
            continue
        if r.details:
            details.extend(f"{r.name}: {d}" for d in r.details)
        else:
            details.append(r.name)
    return _entry(name, status, details)


def _skipped(name: str) -> dict:
    return _entry(name, "PASS", [SKIPPED])


def _error_detail(file_name: str, e: Exception) -> str:
    message = str(e)
    return message if message.startswith(file_name) else f"{file_name}: {message}"


# ---------------------------------------------------------------- the lecture


@dataclass(frozen=True)
class LectureFacts:
    """What a unit knows about its lecture, for checking the citations and quotations of a text."""

    source: SourceInfo | None
    transcript: Transcript | None
    pages: list[Page]
    slides_only: bool
    duration: float | None  # in seconds; None when unknown, and in a slides-only unit
    duration_from_transcript: bool = False  # no file gives a duration: it is the end of the transcript


def _end_of_transcript(transcript: Transcript | None) -> float | None:
    """The greatest end of the segments, or None without one above 0."""
    end = max((s.end for s in transcript.segments), default=0) if transcript is not None else 0
    return end if end > 0 else None


def lecture_facts(unit: Path, plan: Plan | None) -> LectureFacts:
    """Read source.json, transcript.json and pages.json, each of which may be missing.

    The plan's duration comes before the source's; without a plan the source's is taken. When
    neither is known, the end of the transcript stands in for it.
    """
    p = UnitPaths(unit)
    source = SourceInfo.read(p.source) if p.source.exists() else None
    transcript = Transcript.from_json(p.transcript) if p.transcript.exists() else None
    slides_only = transcript is None and source is not None and source.kind == "slides-only"
    if slides_only:
        duration = None
    elif plan is not None and plan.duration_s is not None:
        duration = plan.duration_s
    elif source is not None:
        duration = source.duration
    else:
        duration = None
    end = _end_of_transcript(transcript) if duration is None else None
    if end is not None:
        duration = end
    return LectureFacts(source, transcript, load_pages(unit), slides_only, duration, end is not None)


def _length_line(facts: LectureFacts) -> list[CheckResult]:
    """The WARN for a length that was read off the transcript. ``check_note`` has the one for an unknown length."""
    if not facts.duration_from_transcript:
        return []
    return [CheckResult("duration", "WARN", [
        f"the lecture's length was read off the end of the transcript ({format_seconds(facts.duration)}); "
        "the per-minute values are close, not exact"])]


def _minutes_basis(facts: LectureFacts) -> str:
    """Where the known duration comes from: "transcript" or "lecture", as in ``health``'s ``length_basis``."""
    source = facts.source
    is_last_stamp = (source is not None and source.health.get("length_basis") == "transcript"
                     and facts.duration == source.duration)
    return "transcript" if facts.duration_from_transcript or is_last_stamp else "lecture"


# ---------------------------------------------------------------- checks


def time_in_slides_only(c: Citation) -> str:
    """The problem of the time citation ``c`` in a unit without a recording."""
    return f"time citation in a slides-only unit: {c.raw}"


def _citation_problems(cits, pages, duration, transcript, slides_only) -> dict:
    details = resolve(cits, max_label(pages), duration, min_label(pages))
    if transcript is None:
        if slides_only:
            details += [time_in_slides_only(c) for c in cits if c.kind == "time"]
        else:
            details.append(MISSING_TRANSCRIPT)
    if details:
        return _entry("citations", "FAIL", details)
    if duration is None and any(c.kind == "time" for c in cits):
        return _entry("citations", "WARN", [DURATION_UNKNOWN])
    return _entry("citations", "PASS", [])


def _check_citations(cits, pages, duration, transcript, slides_only, md: str, source, lang: str) -> dict:
    """The citation problems, the key frames cited as slides, then the quote_source, time_links and
    errata_time sub-results folded in as "<sub-name>: <detail>"."""
    entry = _citation_problems(cits, pages, duration, transcript, slides_only)
    if not slides_only and (key_frames := _cited_key_frames(cits, pages)):  # without a recording there is no time to cite
        entry["status"] = max(entry["status"], "WARN", key=SEVERITY.__getitem__)
        entry["details"] += key_frames
    for sub in (check_quote_source(md, transcript, pages, lang), _check_time_links(md, source),
                _check_errata_times(md, transcript)):
        if sub.status != "PASS":
            folded = _fold("citations", [sub])
            entry["status"] = max(entry["status"], folded["status"], key=SEVERITY.__getitem__)
            entry["details"] += folded["details"]
    return entry


def _cited_key_frames(cits, pages: list[Page]) -> list[str]:
    """One line that names the key frames cited as slides, with the times to cite in their place."""
    spans = _slide_spans(cits)
    cited = sorted((_slide_number(p), p.time) for p in pages
                   if is_key_frame(p) and p.time is not None and _is_in(_slide_number(p), spans))
    if not cited:
        return []
    named = cited[:KEY_FRAMES_NAMED]
    more = f", and {len(cited) - len(named)} more" if len(cited) > len(named) else ""
    numbers = ", ".join(str(n) for n, _ in named) + more
    times = ", ".join(format_seconds(time) for _, time in named) + more
    if len(cited) == 1:
        return [f"slide {numbers} is a key frame: cite its time, {times}, which the learner can open"]
    return [f"slides {numbers} are key frames: cite their times, {times}, which the learner can open"]


def _check_time_links(md: str, source) -> CheckResult:
    """WARN: times a video unit has not linked yet, and links that point at another time."""
    details: list[str] = []
    if source is not None and source.kind in ("url", "platform") and source.url and time_link_platform(source.url):
        n = link_times(md, source.url)[1]
        if n:
            citations = "time citation is" if n == 1 else "time citations are"
            details.append(
                f"{n} {citations} not linked to the video: run tutor-any-lecture cite link --unit DIR"
            )
    details += link_time_problems(md)
    return CheckResult("time_links", "WARN" if details else "PASS", details)


# ---------------------------------------------------------------- quote_source


def _quote_norm(text: str) -> str:
    """NFKC, casefold, every run of non-letters-or-digits one space, stripped; no space next to CJK."""
    text = unicodedata.normalize("NFKC", text).casefold()
    text = NOT_LETTER_OR_DIGIT_RE.sub(" ", text).strip()
    return CJK_SPACE_RE.sub("", text)


def _signs_as_words(text: str) -> str:
    """``text`` with a word for each mathematical sign, which ``_quote_norm`` would drop."""
    text = NO_SIGN_RE.sub(" ", unicodedata.normalize("NFKC", text))
    return SIGN_RE.sub(lambda m: f" sign{_SIGN_WORDS[m.group()]} ", text)


def _joined(texts) -> tuple[str, list[int]]:
    """``_quote_norm`` of the texts joined by spaces, and where each text starts in it.

    Built piece by piece, so the result equals ``_quote_norm(" ".join(texts))``.
    """
    out = ""
    starts: list[int] = []
    for t in texts:
        n = _quote_norm(t)
        if out and n and not (CJK_RE.match(out[-1]) or CJK_RE.match(n[0])):
            out += " "
        starts.append(len(out))
        out += n
    return out, starts


def _quote_text(quote: str) -> str:
    """``quote`` in NFC, inline code as its text (only the backticks go) and a Markdown link as its
    text: neither is an editorial mark."""
    text = INLINE_CODE_RE.sub(lambda m: NOT_LETTER_OR_DIGIT_RE.sub(" ", m.group(0).strip("`")), quote)
    return unicodedata.normalize("NFC", MD_LINK_URL_RE.sub(_link_text, text))


def _is_letter(ch: str) -> bool:
    """A letter outside the CJK ranges."""
    return ch.isalpha() and not CJK_RE.match(ch)


def _insertions(text: str) -> list[tuple[int, int]]:
    """(start, end) of each insertion inside a word, its brackets included."""
    return [
        (a, b)
        for a, b in (m.span() for m in BRACKETED_LETTERS_RE.finditer(text))
        if all(map(_is_letter, text[a + 1 : b - 1])) and any(map(_is_letter, text[max(a - 1, 0) : a] + text[b : b + 1]))
    ]


def _spellings(text: str) -> Iterator[str]:
    """``text`` with its insertions inside words read in every way, the joined words first.

    An insertion is joined to its word ("[T]he" is "the"), left as it stands, which makes it an
    editorial mark inside the word, or it turns its whole word into an editorial mark.
    """
    insertions = _insertions(text)
    letters = list(text)
    for a, b in insertions:
        letters[a] = letters[b - 1] = "x"  # so that a word is found with the insertions in it
    words = [m.span() for m in QUOTE_WORD_RE.finditer("".join(letters))]
    word_of = [next((a, b) for a, b in words if a <= start < b) for start, _ in insertions]
    joined, as_it_stands, whole_word = ways = range(3)
    if len(insertions) <= INSERTIONS_READ_APART:
        choices = product(ways, repeat=len(insertions))
    else:
        choices = ((way,) * len(insertions) for way in ways)
    for choice in choices:
        marks = {word for word, way in zip(word_of, choice) if way == whole_word}
        changes = [(a, b, " … ") for a, b in marks]
        changes += [(a, b, text[a + 1 : b - 1]) for (a, b), word, way in zip(insertions, word_of, choice)
                    if way == joined and word not in marks]
        spelling = text
        for a, b, new in sorted(changes, reverse=True):
            spelling = spelling[:a] + new + spelling[b:]
        yield spelling


def _is_long_enough(part: str) -> bool:
    """Whether a normalised part says enough to be looked for anywhere in the sources."""
    if CJK_RE.search(part):
        return len(part.replace(" ", "")) >= THRESHOLDS["quote_min_cjk_chars"]
    return len(part.split()) >= QUOTE_MIN_WORDS


def _all_readings(quote: str) -> list[list[str]]:
    """The normalised parts between editorial marks of each way to read ``quote`` (``_spellings``)."""
    readings = [list(filter(None, map(_quote_norm, EDITORIAL_RE.split(text)))) for text in _spellings(_quote_text(quote))]
    return [parts for i, parts in enumerate(readings) if parts and parts not in readings[:i]]


def _readings(quote: str) -> list[list[str]]:
    """The parts to check of each way to read ``quote``, without the ways that leave none."""
    readings: list[list[str]] = []
    for all_parts in _all_readings(quote):
        parts = list(filter(_is_long_enough, all_parts))
        if parts and parts not in readings:
            readings.append(parts)
    return readings


def _without_formulas(quote: str) -> str:
    """``quote`` with each $$…$$ and $…$ turned into an editorial mark; ``\\$`` is a currency sign."""
    text = hide_escaped_dollars(quote, _DOLLAR_PLACEHOLDER)
    for pattern in (DISPLAY_MATH_RE, INLINE_MATH_RE):
        text = pattern.sub(" … ", text)
    return text.replace(_DOLLAR_PLACEHOLDER, "\\$")


def _part_at(part: str, text: str) -> int:
    """Where ``part`` starts in the normalised ``text``, or -1.

    A part in a CJK script may start anywhere; any other part matches only as a run of
    whole words, so "rest rate is now fix" is not in "the interest rate is now fixed".
    """
    if CJK_RE.search(part):
        return text.find(part)
    m = re.search(WORD_EDGE_BEFORE + re.escape(part) + WORD_EDGE_AFTER, text)
    return m.start() if m else -1


def _speaker_labels(segments) -> list[str | None] | None:
    """The speaker label in force at each segment, or None when the transcript has no labels.

    A transcript has labels when at least two segments begin with one. The label in force
    at a segment is its own, else the nearest earlier labelled segment's.
    """
    own = [m.group(1) if (m := SPEAKER_LABEL_RE.match(s.text.lstrip())) else None for s in segments]
    if sum(label is not None for label in own) < 2:
        return None
    in_force: list[str | None] = []
    current = None
    for label in own:
        current = label or current
        in_force.append(current)
    return in_force


class _QuoteSources:
    """The transcript and the slides, normalised once for every quote of a note.

    ``slide_text`` gives the text of a page: all of it, or its words without equations.
    """

    def __init__(self, transcript, pages, slide_text=lambda page: page.text) -> None:
        self.segments = transcript.segments if transcript is not None else None
        self.slides = [(_slide_number(p), slide_text(p)) for p in pages]
        if self.segments is not None:
            self.all_text, self.starts = _joined(s.text for s in self.segments)
            self.labels = _speaker_labels(self.segments)
        else:
            self.all_text, self.starts = "", []
            self.labels = None
        texts = [_quote_norm(text) for _, text in self.slides]
        self.timed = [(p.time, text, shown) for p, text, (_, shown) in zip(pages, texts, self.slides)
                      if p.time is not None]
        # Where to cite each page: a key frame by its time.
        self.page_texts = [
            (f"at {format_seconds(p.time)}" if is_key_frame(p) and p.time is not None else f"on slide {n}", text)
            for p, (n, _), text in zip(pages, self.slides, texts)
        ]

    @staticmethod
    def _seconds(c) -> tuple[float, float]:
        """From when to when a time citation reaches."""
        return c.start - QUOTE_WINDOW_S, (c.end if c.end is not None else c.start) + QUOTE_WINDOW_S

    def _window(self, c) -> tuple[str, list[int], list[int]]:
        """The normalised transcript text around a time citation, where each segment starts
        in it, and those segments' indexes."""
        lo, hi = self._seconds(c)
        indexes = [i for i, s in enumerate(self.segments) if s.start <= hi and s.end >= lo]
        text, starts = _joined(self.segments[i].text for i in indexes)
        return text, starts, indexes

    def _in_the_picture(self, c) -> list[tuple[str, str]]:
        """Each page with a time and a text that was in the picture around a time citation: its text normalised, and
        as it is.

        The first page after the window counts: a frame is taken near the end of its time in the picture.
        """
        lo, hi = self._seconds(c)
        until = min((time for time, _, _ in self.timed if time > hi), default=hi)
        return [(text, shown) for time, text, shown in self.timed if lo <= time <= until and text]

    def shown_with_signs(self, cits) -> list[str]:
        """The text of each slide citation and of each page in the picture at a time citation, their signs as words."""
        shown = [[text for n, text in self.slides if lo <= n <= hi] for lo, hi in _slide_spans(cits)]
        shown += [[text] for c in cits if c.kind == "time" for _, text in self._in_the_picture(c)]
        return [_joined(map(_signs_as_words, texts))[0] for texts in shown]

    def cited(self, c) -> list[str]:
        """The texts at one citation: the slides as one, or what was said and what stood in the picture."""
        if c.kind == "slide":
            lo, hi = _span(c.start, c.end)
            return [_joined(text for n, text in self.slides if lo <= n <= hi)[0]]
        return self.said(c) + [text for text, _ in self._in_the_picture(c)]

    def said(self, c) -> list[str]:
        """What was said at a time citation, as one text; none when the unit has no transcript."""
        return [self._window(c)[0]] if self.segments is not None else []

    def cited_all(self, cits) -> list[str]:
        """The texts at a quote's citations; none when they are all times of which the unit has no text."""
        return [text for c in cits for text in self.cited(c)]

    def speaker(self, parts: list[str], cits) -> tuple[str, float] | None:
        """(label, segment start) of the speaker of a quote, or None when no label is in force.

        The first time citation, in citation order, whose window holds every part decides;
        the speaker is the label in force at the segment where the first part begins.
        """
        if self.labels is None:
            return None
        for c in cits:
            if c.kind != "time":
                continue
            text, starts, indexes = self._window(c)
            if all(_part_at(part, text) >= 0 for part in parts):
                k = indexes[bisect_right(starts, _part_at(parts[0], text)) - 1]
                label = self.labels[k]
                return (label, self.segments[k].start) if label else None
        return None

    def find(self, part: str) -> str | None:
        """Where ``part`` is: "at m:ss" in the transcript, else "on slide N" or a key frame's "at m:ss", else None."""
        pos = _part_at(part, self.all_text)
        if pos >= 0:
            return f"at {format_seconds(self.segments[bisect_right(self.starts, pos) - 1].start)}"
        return next((where for where, text in self.page_texts if _part_at(part, text) >= 0), None)


def _word_positions(text: str, words: tuple[tuple[str, ...], tuple[str, ...]]) -> list[int]:
    """Where the words occur in ``text``: English as whole words ignoring case, Chinese as substrings."""
    english, chinese = words
    pattern = r"(?<![A-Za-z])(?:" + "|".join(english) + r")(?![A-Za-z])"
    found = [m.start() for m in re.finditer(pattern, text, re.IGNORECASE)]
    for word in chinese:
        found += [m.start() for m in re.finditer(re.escape(word), text)]
    return found


def _wrong_speaker(lead_in: str, tail: str, label: str) -> bool:
    """The note gives a quote to a student and the label does not, or the other way round."""
    student_label = label.split()[0] in STUDENT_LABEL_WORDS
    students = _word_positions(lead_in, STUDENT_WORDS)
    if students:
        last = max(students)
        speech = any(pos > last for pos in _word_positions(lead_in, SPEECH_WORDS))
        lecturer = any(pos > last for pos in _word_positions(lead_in, LECTURER_WORDS))
        if speech and not lecturer and not student_label:
            return True
    return student_label and not students and not _word_positions(tail, STUDENT_WORDS)


def _primary_subtag(lang: str) -> str:
    return re.split(r"[-_]", (lang or "").lower(), maxsplit=1)[0]


def _checks_speakers(lang: str) -> bool:
    return _primary_subtag(lang) in SPEAKER_CHECK_LANGS


def _cites_formulas(cits, pages) -> bool:
    """A cited slide holds an equation."""
    spans = [_span(c.start, c.end) for c in cits if c.kind == "slide"]
    return any(p.formulas and lo <= _slide_number(p) <= hi for p in pages for lo, hi in spans)


def _missing(parts: list[str], places: list[str]) -> list[str]:
    return [part for part in parts if not any(_part_at(part, place) >= 0 for place in places)]


def _first_at(readings: list[list[str]], places: list[str]) -> list[str] | None:
    """The first reading whose parts are all at the cited places."""
    return next((parts for parts in readings if not _missing(parts, places)), None)


def _short_part_missing(quote: str, places: list[str]) -> str | None:
    """A part of ``quote`` too short to check that is at none of the cited places, where the longer ones are.

    None when one way to read the quotation has all its parts there.
    """
    missing = [_missing(parts, places) for parts in _all_readings(quote)]
    only_short = [parts for parts in missing if not any(map(_is_long_enough, parts))]
    return next((parts[0] for parts in only_short), None) if all(missing) else None


def _signs_differ(quote: str, cits, sources: _QuoteSources) -> bool:
    """The words of ``quote`` are on a cited slide, but at no cited place with these mathematical signs.

    Only a quotation from a slide is asked: a transcript spells out what was said. What a recording holds too is
    right, and so is what a page in the picture at a cited time shows.
    """
    slides = [text for c in cits if c.kind == "slide" for text in sources.cited(c)]
    if _first_at(_readings(quote), slides) is None:
        return False
    spoken = [text for c in cits if c.kind == "time" for text in sources.said(c)]
    if _first_at(_readings(quote), spoken) is not None:
        return False
    return _first_at(_readings(_signs_as_words(quote)), sources.shown_with_signs(cits) + spoken) is None


def _found_elsewhere(readings: list[list[str]], places: list[str], sources: _QuoteSources) -> str | None:
    """Where the first missing part is, of the first reading whose missing parts are all somewhere else."""
    for parts in readings:
        found = [sources.find(part) for part in _missing(parts, places)]
        if all(found):
            return found[0]
    return None


def check_quote_source(md: str, transcript, pages, lang: str, every_citation: bool = False) -> CheckResult:
    """Every cited quote is found at the place it cites (WARN when only elsewhere, FAIL when nowhere).

    A quote is held against its own citation, or with ``every_citation`` against all those of ``md``
    (``cited_quotes``). At a time it is looked up in the transcript and in the pages that were in
    the picture then.

    A quote with an insertion inside a word has several readings (``_readings``): one whose
    parts are all at the cited place is enough. A quote with no part long enough to check is a
    WARN, and so is an inline quote that the note gives to the wrong speaker (in an English or
    Chinese note, by the transcript's labels).
    A quote in a script the checks cannot split (``unsegmented``) is not looked up: WARN.
    A quote found at its place is a WARN when a part too short to check is not there with the rest
    (``_short_part_missing``), or when the slide has other signs (``_signs_differ``).

    When a part is missing and a cited slide holds equations, the quote is read again without
    its own equations, against the words of the slides (``page_words``): an equation can be
    spelled in several ways, so the words around it decide.
    """
    whole = _QuoteSources(transcript, pages)
    words = None  # the slides without equations, read when the first quote needs them
    details: list[str] = []
    worst = "PASS"
    quotes = cited_quotes(md, every_citation)
    inline = cited_quote_contexts(md, every_citation)
    # The inline quotes are the last entries of cited_quotes, in the same order.
    contexts = [None] * (len(quotes) - len(inline)) + [(lead, tail) for _, _, lead, tail in inline]
    for (quote, cits), context in zip(quotes, contexts):
        sources, readings = whole, _readings(quote)
        places = sources.cited_all(cits)
        if not places:
            continue  # only times in a unit without a transcript, and no page with a text was in the picture
        shown = quote if len(quote) <= QUOTE_SHOWN_CHARS else quote[:QUOTE_SHOWN_CHARS] + "…"
        if unsegmented(quote):
            details.append(f"quote '{shown}': {NOT_APPLIED}")
            worst = max(worst, "WARN", key=SEVERITY.__getitem__)
            continue
        there = _first_at(readings, places)
        words_only = False
        if readings and there is None and _cites_formulas(cits, pages):
            words = words or _QuoteSources(transcript, pages, page_words)
            sources, readings, words_only = words, _readings(_without_formulas(quote)), True
            places = sources.cited_all(cits)
            there = _first_at(readings, places)
        cited = ", ".join(_dedupe([CITATION_LINK_RE.sub(r"\1", c.raw) for c in cits]))
        if not readings:
            details.append(f"quote '{shown}' cited {cited} has no part of three words or six CJK characters to check")
            worst = max(worst, "WARN", key=SEVERITY.__getitem__)
            continue
        if there is not None:
            # Between equations that are spelled in another way, neither the short parts nor the signs can be compared.
            short = None if words_only else _short_part_missing(quote, places)
            if short is not None:
                details.append(f"quote '{shown}': its part '{short}' is not at {cited}")
                worst = max(worst, "WARN", key=SEVERITY.__getitem__)
            elif not words_only and _signs_differ(quote, cits, sources):
                details.append(f"quote '{shown}' has other signs (<, >, =, + or −) than {cited}")
                worst = max(worst, "WARN", key=SEVERITY.__getitem__)
            speaker = sources.speaker(there, cits) if context is not None and _checks_speakers(lang) else None
            if speaker is not None and _wrong_speaker(*context, speaker[0]):
                details.append(f"quote '{shown}' is {speaker[0]}'s words at {format_seconds(speaker[1])}")
                worst = max(worst, "WARN", key=SEVERITY.__getitem__)
            continue
        elsewhere = _found_elsewhere(readings, places, sources)
        if elsewhere is not None:
            details.append(f"quote '{shown}' is not at {cited}; found {elsewhere}")
            worst = max(worst, "WARN", key=SEVERITY.__getitem__)
        else:
            details.append(f"quote '{shown}' cited {cited} is not in the transcript or the slides")
            worst = "FAIL"
    return CheckResult("quote_source", worst, details)


def _errata_rows(md: str) -> list[tuple[str, str]]:
    """The first two cells of each data row of the errata tables, a link as its text."""
    rows = []
    for body in marker_sections(strip_code(md))["errata"]:
        is_data = False
        for line in body.split("\n"):
            line = BLOCKQUOTE_PREFIX_RE.sub("", line).strip()
            if not line.startswith("|"):
                is_data = False
                continue
            cells = [cell.strip() for cell in CELL_END_RE.split(MD_LINK_URL_RE.sub(_link_text, line))[1:]]
            if is_data and len(cells) > 1:
                rows.append((cells[0], cells[1]))
            is_data = is_data or not cells[0].strip(":-") and "-" in cells[0]  # the rule under the heads
    return rows


def _starts_of(part: str, sources: _QuoteSources) -> list[float]:
    """The start of each segment in which the normalised ``part`` begins."""
    edges = ("", "") if CJK_RE.search(part) else (WORD_EDGE_BEFORE, WORD_EDGE_AFTER)
    found = re.finditer(edges[0] + re.escape(part) + edges[1], sources.all_text)
    return [sources.segments[bisect_right(sources.starts, m.start()) - 1].start for m in found]


def _check_errata_times(md: str, transcript: Transcript | None) -> CheckResult:
    """WARN: words of the errata table that do not begin at the time beside them.

    Read are the words up to the first editorial mark that has words before it, spelled as in
    ``check_quote_source``. A row that names no time, or a slide or the board, is not read.
    """
    rows = _errata_rows(md) if transcript is not None else []
    sources = _QuoteSources(transcript, []) if rows else None
    details = []
    for place, words in rows:
        times = [clock_seconds(t) for t in TIME_RE.findall(place)]
        spoken = [part.strip() for part in EDITORIAL_RE.split(words) if _quote_norm(part)]
        if not times or SEEN_PLACE_RE.search(place) or not spoken or unsegmented(words):
            continue
        readings = (EDITORIAL_RE.split(text) for text in _spellings(_quote_text(words)))
        parts = [first for reading in readings if (first := next(filter(None, map(_quote_norm, reading)), None))]
        starts = [start for part in _dedupe(parts) for start in _starts_of(part, sources)]
        low, high = min(times) - ERRATA_REACH_S, max(times) + ERRATA_REACH_S
        if any(low <= int(start) <= high for start in starts):
            continue
        shown = f"errata {place}: '{_short(spoken[0], QUOTE_SHOWN_CHARS)}'"
        if starts:
            nearest = min(starts, key=lambda start: max(low - start, start - high))
            details.append(f"{shown} stands at {format_seconds(nearest)}")
        else:
            details.append(f"{shown} is not in the transcript: copy the words as it has them")
    return CheckResult("errata_time", "WARN" if details else "PASS", details)


def _span(start, end) -> tuple[int, int]:
    """The inclusive slide range from ``start`` to ``end`` (or ``start`` alone), in either order."""
    a = int(start)
    b = int(end) if end else a
    return min(a, b), max(a, b)


def _waits_for_text(page: Page) -> bool:
    """Whether the page's words are in an image and no one has read them yet: a photo copy, a page that is a picture.

    A blank page of a PDF does not wait. Nor does a key frame: an agent that cannot see leaves it
    blank, and that is no defect.
    """
    is_photo = page.image is not None and PHOTO_COPY_RE.fullmatch(page.image) is not None
    return bool(page.words_in_picture) or (is_photo and not page.text.strip())


def _waiting_runs(pages: list[Page]) -> list[list[Page]]:
    """The pages that wait for their text, by ``n``: neighbours together that all have an image, or all have none."""
    runs: list[list[Page]] = []
    for page in sorted(filter(_waits_for_text, pages), key=lambda p: p.n):
        last = runs[-1][-1] if runs else None
        if last is not None and page.n == last.n + 1 and (page.image is None) == (last.image is None):
            runs[-1].append(page)
        else:
            runs.append([page])
    return runs


def _not_yet_transcribed(run: list[Page]) -> str:
    """The warning for one of ``_waiting_runs``: where its words are, and what gives them to the pages."""
    first, last = run[0], run[-1]
    numbers = [_slide_number(p) for p in run]
    low, high = min(numbers), max(numbers)
    slides = f"slide {low} is" if low == high else f"slides {low}-{high} are"
    if len(run) == 1:
        where = (f"read sources/slides/{first.image}" if first.image is not None
                 else f"its picture is missing, so read page {first.n} of the slide PDF")
        then = f"run slides text --page {first.n}"
    else:
        where = (f"read sources/slides/{first.image} to sources/slides/{last.image}" if first.image is not None
                 else f"their pictures are missing, so read pages {first.n} to {last.n} of the slide PDF")
        then = "give each page its text with slides text"
    return f"{slides} not yet transcribed: {where}, then {then}"


# A page with a picture and this many letters and digits may rest on its words.
_WORDY_PAGE_CHARS = 200


def _slide_spans(cits) -> list[tuple[int, int]]:
    """The slides that citations name, as (low, high) pairs, so a huge range costs nothing."""
    return [_span(c.start, c.end) for c in cits if c.kind == "slide"]


def _is_in(n: int, spans: list[tuple[int, int]]) -> bool:
    return any(lo <= n <= hi for lo, hi in spans)


def _shows_a_picture_to_cut(page: Page) -> bool:
    """Whether the page has a picture to cut from, waits for no text and says little in words."""
    return (
        bool(page.has_picture)
        and not page.words_in_picture
        and page.image is not None
        and sum(ch.isalnum() for ch in page.text) < _WORDY_PAGE_CHARS
    )


def _h2_sections(lines: list[str]) -> list[tuple[int, int]]:
    """(index of the heading, index after the last line) of each H2 section; an H1 ends one too."""
    heads = [i for i, line in enumerate(lines) if line.startswith(("# ", "## "))]
    return [(i, end) for i, end in zip(heads, [*heads[1:], len(lines)]) if lines[i].startswith("## ")]


def _sections_without_a_picture(md: str, pages: list[Page], target: str, listed: list[tuple[int, int]]) -> list[str]:
    """One warning for each H2 section that cites slides with a picture and shows no picture.

    The citations count outside the marker sections, a picture anywhere in the section. A slide
    in ``listed``, the not-covered section, is not named.
    """
    numbers = sorted({_slide_number(p) for p in pages if _shows_a_picture_to_cut(p)})
    numbers = [n for n in numbers if not _is_in(n, listed)]
    if not numbers:
        return []
    lines = _outside_code(md).split("\n")
    in_markers = marker_section_lines(md.split("\n"))
    pictured = {picture.line - 1 for picture in find_pictures(md, target)}
    warnings = []
    for start, end in _h2_sections(lines):
        if not pictured.isdisjoint(range(start, end)):
            continue
        spans = _slide_spans(parse("\n".join(lines[i] for i in range(start, end) if i not in in_markers)))
        named = [n for n in numbers if _is_in(n, spans)]
        if named:
            slides = (f"slide {named[0]}, which holds" if len(named) == 1
                      else f"slides {page_ranges(named).replace('-', '–')}, which hold")
            heading = _short(md.split("\n")[start][3:])  # as the author wrote it, code included
            warnings.append(f"section '{heading}' rests on {slides} a picture, and shows none")
    return warnings


def _citations_in_the_text(note: CutNote) -> list[Citation]:
    """The citations of the body: not of the head, of the marker sections or of a line of nothing but citations."""
    left_out = note.marked | note.bare_lines()
    return [c for i in range(note.body, len(note.lines)) if i not in left_out for c in parse(note.lines[i])]


def _not_covered_entries(note: CutNote) -> list[str]:
    """The entries of the not-covered section, each as one line: a list item, a table row or a paragraph.

    A link is read as its text, because ``cite link`` links the times of this section too.
    """
    entries: list[str] = []
    goes_on = False
    for line in "\n".join(marker_sections("\n".join(note.raw))["not-covered"]).split("\n"):
        line = BLOCKQUOTE_PREFIX_RE.sub("", line)
        if goes_on and line.strip() and not LIST_ITEM_RE.match(line) and not line.lstrip().startswith("|"):
            entries[-1] += f" {line.strip()}"
        else:
            entries.append(line)
        goes_on = bool(line.strip())
    return [MD_LINK_URL_RE.sub(_link_text, entry) for entry in entries]


def _before_the_colon(piece: str) -> list[str]:
    """The slides and times at the end of ``piece``, which ends at a colon: the last one and those that nothing but
    ``BESIDE_PLACES_RE`` parts from the next."""
    places = [m for regex in (NOT_COVERED_SLIDE_RE, NOT_COVERED_TIME_RE) for m in regex.finditer(piece)]
    found, until = [], len(piece)
    for m in sorted(places, key=lambda m: m.start(), reverse=True):
        if not BESIDE_PLACES_RE.fullmatch(piece, m.end(), until):
            break
        found.append(m.group())
        until = m.start()
    return found


def _listed_not_covered(note: CutNote) -> str:
    """What the not-covered section lists, without the reasons: a slide or a time in a reason is not listed.

    An entry is read up to the first colon behind a slide or a time. Further on, only slides and times right before
    a colon count: "slide 2: a joke; slide 3 (0:21–0:30): small talk".
    """
    listed: list[str] = []
    for entry in _not_covered_entries(note):
        in_head = True
        *before_colons, rest = ENTRY_END_RE.split(entry)
        for piece in before_colons:
            if in_head:
                listed.append(piece)
                in_head = not (NOT_COVERED_SLIDE_RE.search(piece) or NOT_COVERED_TIME_RE.search(piece))
            else:
                listed += _before_the_colon(piece)
        if in_head:
            listed.append(rest)
    return "\n".join(listed)


def _slides_not_covered(text: str) -> list[tuple[int, int]]:
    """The slides that ``text``, of the not-covered section, names, as (low, high) pairs."""
    named = []
    for first, last, single in NOT_COVERED_SLIDE_RE.findall(text):
        # "slides 5–3" is not a range: it names slide 5.
        is_range = not single and int(first) <= int(last)
        named.append(_span(first, last) if is_range else _span(single or first, None))
    return named


def _is_too_long(c: Citation) -> bool:
    return c.kind == "time" and c.end is not None and abs(c.end - c.start) > THRESHOLDS["cited_range_s"]


def _cited_times(note: CutNote) -> list[tuple[float, float | None]]:
    """The times that the text cites and the not-covered section lists, as (start, end or None)."""
    times = [(c.start, c.end) for c in _citations_in_the_text(note) if c.kind == "time" and not _is_too_long(c)]
    for m in NOT_COVERED_TIME_RE.finditer(_listed_not_covered(note)):
        times.append((clock_seconds(m.group(1)), clock_seconds(m.group(2)) if m.group(2) else None))
    return times


def _long_range_warnings(note: CutNote) -> list[str]:
    """One line that names the ranges of the text that are too long to reach anything, in time order."""
    ranges = sorted({(min(c.start, c.end), max(c.start, c.end)) for c in _citations_in_the_text(note) if _is_too_long(c)})
    if not ranges:
        return []
    named = ", ".join(f"{format_seconds(a)}–{format_seconds(b)}" for a, b in ranges)
    return [f"ranges over five minutes reach nothing: {named}; cite the places the text uses"]


def _reach(start: float, end: float | None, segments: list[Segment]) -> tuple[int, int]:
    """The whole seconds of the recording that one cited time or range covers.

    A single time goes on to the end of its segment: of those that start before the next full
    second and end after the time, the one that starts last. Without such a segment it covers
    only itself.
    """
    if end is not None:
        return int(min(start, end)), int(max(start, end))
    held = [(s.start, s.end) for s in segments if s.start < start + 1 and s.end > start]
    return int(start), int(max(held)[1]) if held else int(start)


def _uncited_stretches(note: CutNote, segments: list[Segment]) -> list[tuple[int, int]]:
    """The stretches of the recording of ``uncited_stretch_s`` or longer that nothing reaches, in time order.

    All in whole seconds, as a note writes them: the times that name a stretch are then the
    times that settle it. A stretch begins and ends where something is said.
    """
    spoken = [(int(s.start), int(s.end)) for s in segments]
    stretches: list[tuple[int, int]] = []
    after = -math.inf  # nothing between this second and ``start`` is reached
    for start, end in [*sorted(_reach(a, b, segments) for a, b in _cited_times(note)), (math.inf, math.inf)]:
        said = [(a, b) for a, b in spoken if b > after and a < start]
        if said:
            first, last = max(after, min(a for a, _ in said)), min(start, max(b for _, b in said))
            if last - first >= THRESHOLDS["uncited_stretch_s"]:
                stretches.append((first, last))
        after = max(after, end)
    return stretches


def _stretch_warnings(note: CutNote, transcript: Transcript | None) -> list[str]:
    """One line that names the longest stretches of the recording the note leaves out; none without any."""
    stretches = _uncited_stretches(note, transcript.segments) if transcript is not None else []
    if not stretches:
        return []
    longest = sorted(stretches, key=lambda s: (s[0] - s[1], s[0]))[:STRETCHES_NAMED]
    named = ", ".join(f"{format_seconds(a)}–{format_seconds(b)}" for a, b in sorted(longest))
    rest = len(stretches) - len(longest)
    more = f" (and {rest} more)" if rest else ""
    return [f"the recording at {named}{more} is neither cited nor listed in the not-covered section"]


def _named_only_apart(note: CutNote, numbers: list[int]) -> list[str]:
    """One line for those of the slides ``numbers`` that only the head or a line of nothing but citations names."""
    spans = _slide_spans(_citations_in_the_text(note))
    spans += _slide_spans(c for i in note.marked for c in parse(note.lines[i]))  # the answers of the questions
    apart = [n for n in numbers if not _is_in(n, spans)]
    if not apart:
        return []
    if len(apart) == 1:
        return [f"slide {apart[0]} is named only in In short or on a line of its own: cite it where the text uses it, "
                "or list it as not covered"]
    return [f"slides {page_ranges(apart).replace('-', '–')} are named only in In short or on a line of their own: "
            "cite them where the text uses them, or list them as not covered"]


def _check_coverage(cits, pages, md, note: CutNote, target: str, transcript: Transcript | None) -> dict:
    cited = _slide_spans(cits)
    listed = _slides_not_covered(_listed_not_covered(note))
    in_reasons = _slides_not_covered("\n".join(_not_covered_entries(note)))  # of the slides that are not listed
    # A key frame is not asked for: a note on a recording is measured by its times, below.
    numbers = [n for n in sorted({_slide_number(p) for p in pages if not is_key_frame(p)}) if not _is_in(n, listed)]
    details = [f"slide {n} stands only in a reason of the not-covered section: give it an entry of its own"
               if _is_in(n, in_reasons) else f"slide {n} is neither cited nor listed in the not-covered section"
               for n in numbers if not _is_in(n, cited)]
    # Photo copies and pages of a PDF that are pictures, as long as no one has read them. One
    # that is listed as not covered warns too: its text is still missing.
    not_yet = [_not_yet_transcribed(run) for run in _waiting_runs(pages)]
    warnings = _named_only_apart(note, [n for n in numbers if _is_in(n, cited)])
    warnings += not_yet + _sections_without_a_picture(md, pages, target, listed)
    warnings += _long_range_warnings(note) + _stretch_warnings(note, transcript)
    status = "FAIL" if details else "WARN" if warnings else "PASS"
    return _entry("coverage", status, details + warnings)


def _normalise(text: str) -> str:
    return " ".join(text.casefold().replace("-", " ").split())


def _terms_text(note_text: str) -> str:
    text = HTML_COMMENT_RE.sub(" ", note_text)
    text = HTML_TAG_RE.sub(" ", text)
    text = CALLOUT_TAG_RE.sub(" ", text)
    text = LINK_TARGET_RE.sub("]", text)
    return URL_RE.sub(" ", text)


def _terms(text: str, in_lower_case: set[str]) -> list[tuple[int, str, str]]:
    """(where it stands first, term, what of it must be in a source): runs of 2+ Capitalized words joined by
    one space or hyphen, one such word and the one that is its own ("Mendel's Law"), and words with an internal
    capital that lie in no such term, in document order. Roman numbers alone are no term ("XX", "XIX-XX"), and
    an abbreviation stands alone behind its owner: "Canada's GDP" asks for "GDP".

    The first word of a sentence has its capital from there. When it is one of the words
    ``in_lower_case``, it need not belong to the name after it: "When Friedman" asks for "Friedman".
    """
    words = list(TERM_WORD_RE.finditer(text))
    found: list[tuple[int, str, str]] = []
    in_run: set[int] = set()
    i = 0
    while i < len(words):
        j = i
        if words[i].group()[0].isupper():
            while (
                j + 1 < len(words)
                and words[j + 1].group()[0].isupper()
                and text[words[j].end() : words[j + 1].start()] in (" ", "-")
            ):
                j += 1
        if j > i:
            start, end = words[i].start(), words[j].end()
            opens = words[i].group().lower() in in_lower_case and SENTENCE_START_RE.search(
                text[text.rfind("\n", 0, start) + 1 : start])
            found.append((start, text[start:end], text[words[i + 1].start() if opens else start : end]))
            in_run.update(range(i, j + 1))
        i = j + 1
    for k in range(len(words) - 2):  # the "s" is a word of its own
        owner, own = words[k], words[k + 2]
        if (owner.group()[0].isupper() and own.group()[0].isupper() and in_run.isdisjoint((k, k + 2))
                and owner.group().lower() not in in_lower_case
                and not any(ch.isupper() or ch.isdigit() for ch in own.group()[1:])
                and _OWNED_RE.fullmatch(text, owner.end(), own.start())):
            term = text[owner.start() : own.end()]
            found.append((owner.start(), term, term))
            in_run.update((k, k + 2))
    for k, w in enumerate(words):
        if k not in in_run and any(ch.isupper() for ch in w.group()[1:]):
            found.append((w.start(), w.group(), w.group()))
    first: dict[tuple[str, str], int] = {}
    for start, term, asked in sorted(found):
        # One letter alone is no number: "Unless X" asks for "X".
        if len(asked) == 1 or not all(map(ROMAN_NUMBER_RE.fullmatch, TERM_WORD_RE.findall(asked))):
            first.setdefault((term, asked), start)
    return [(start, term, asked) for (term, asked), start in first.items()]


# What the message on a term shows on each side of it.
CONTEXT_CHARACTERS = 30


def _in_context(text: str, start: int, end: int) -> str:
    """``text[start:end]`` with the words around it in its paragraph, "…" where they are cut."""
    top, bottom = text.rfind("\n\n", 0, start), text.find("\n\n", end)
    before = re.sub(r"\s+", " ", text[top + 1 : start]).lstrip()
    after = re.sub(r"\s+", " ", text[end : bottom if bottom >= 0 else len(text)]).rstrip()
    # A word that the cut would part goes with its blank; where there is none, as in Chinese, the cut stays.
    if len(before) > CONTEXT_CHARACTERS:
        kept = before[-CONTEXT_CHARACTERS - 1 :]
        before = "…" + (kept[kept.index(" ") :] if " " in kept[:-1] else kept[1:])
    if len(after) > CONTEXT_CHARACTERS:
        kept = after[: CONTEXT_CHARACTERS + 1]
        after = (kept[: kept.rindex(" ") + 1] if " " in kept[1:] else kept[:-1]) + "…"
    return f"{before}{text[start:end]}{after}"


# The callout type names (NOTE, WARNING, …) are the note's own vocabulary, not lecture terms.
_CALLOUT_NAMES = {name.casefold() for name in CALLOUT_TYPES}


def _check_terms(note_text: str, sources: str, lang: str) -> dict:
    """WARN: capitalised terms of the prose that are in no source; not applied where
    capitals do not mark terms (German, Luxembourgish) or the prose is ``unsegmented``."""
    text = _terms_text(note_text)
    if _primary_subtag(lang) in NOUN_CAPITAL_LANGS or unsegmented(text):
        return _entry("terms", "WARN", [NOT_APPLIED])
    haystack, words = _normalise(sources), _quote_norm(sources)

    def is_as_written(term: str, asked: str) -> bool:
        if _OWNED_RE.search(asked):  # "Mendel's Law", with either apostrophe or none
            if any(_quote_norm(_OWNED_RE.sub(joint, asked)) in words for joint in (" s ", " ")):
                return True
            # Or the other way round: "the law of Mendel", "a law by Mendel".
            owner, own = (re.escape(_quote_norm(part)) for part in _OWNED_RE.split(asked))
            return re.search(f"{WORD_EDGE_BEFORE}{own} (?:of|of the|by) {owner}{WORD_EDGE_AFTER}", words) is not None
        if asked == term or not TERM_WORD_RE.fullmatch(asked):
            return _normalise(asked) in haystack
        # One word is left of a name: it is no part of another word ("Ito" in "monitoring"), but may end in ’s or s.
        return re.search(f"{WORD_EDGE_BEFORE}{re.escape(_quote_norm(asked))}(?: ?s)?{WORD_EDGE_AFTER}", words) is not None

    def is_there(term: str, asked: str) -> bool:
        if is_as_written(term, asked):
            return True
        # The text of a PDF parts a subscript from its letters ("CO 2") or puts it on another line ("CO").
        letters_and_digits = re.findall("[0-9]+|[^0-9]+", _quote_norm(asked))
        if len(letters_and_digits) == 1:
            return False
        apart = " ?".join(map(re.escape, letters_and_digits))
        without = re.escape(" ".join(re.sub("[0-9]+", " ", _quote_norm(asked)).split()))
        return re.search(f"{WORD_EDGE_BEFORE}(?:{apart}|{without}){WORD_EDGE_AFTER}", words) is not None

    in_lower_case = {word for word in LATIN_WORD_RE.findall(f"{text}\n{sources}") if word.islower()}
    in_lower_case |= SENTENCE_OPENERS
    missing: dict[str, int] = {}  # a term once, where it stands first
    for start, term, asked in _terms(text, in_lower_case):
        if term.casefold() not in _CALLOUT_NAMES and not is_there(term, asked):
            missing.setdefault(term, start)
    details = [f'not in the transcript or slides: {term} ("{_in_context(text, start, start + len(term))}")'
               for term, start in missing.items()]
    return _entry("terms", "WARN" if details else "PASS", details)


def _is_calendar_year(number: str, unit: str) -> bool:
    return unit in CALENDAR_YEAR_UNITS and number.isdigit() and len(number) == 4 and 1000 <= int(number) <= 2999


NumberKey = tuple[str, Decimal]  # the unit's key or the currency sign, and the value


def _knows_units(lang: str) -> bool:
    return _primary_subtag(lang) in NUMBER_LANGS


def _numbers(text: str, lang: str, doubtful: bool = False) -> dict[NumberKey, str]:
    """Each number's key, in order of first use, with its first match as written: after
    NFKC, each run of whitespace one space. ``lang`` is the note's language.

    Two forms are read only with ``doubtful``: nothing asks for them, and they answer for a number of the
    other side. One is an ordinal written with a space (第 10 年), which may be "10 years"; any other ordinal
    is no number. The other, for a note outside ``NUMBER_LANGS``, is a number with a comma or a full stop
    inside, or behind a digit and a blank: "3,125 %" and "1 000 %".
    """
    text = "".join(NO_DIGIT if unicodedata.category(ch) == "No" else ch for ch in text)
    text = unicodedata.normalize("NFKC", text)
    found: dict[NumberKey, str] = {}
    pattern = TURKISH_NUMBER_RE if _primary_subtag(lang) == "tr" else NUMBER_RE
    for m in pattern.finditer(text):
        number = m.group("percent_of") or m.group("number") or m.group("amount")
        is_doubtful = _SEPARATOR_RE.search(number) or _LONGER_NUMBER_RE.search(text[max(m.start() - 2, 0) : m.start()])
        if is_doubtful and not doubtful and not _knows_units(lang):
            continue
        value = Decimal(number.replace(",", ""))
        if m.group("percent_of"):
            unit = "%"
        elif m.group("number"):
            before = text[max(m.start() - 8, 0) : m.start()]
            is_ordinal = before.rstrip(" \t").endswith(ORDINAL_PREFIX)
            if is_ordinal and not (doubtful and before[-1].isspace()):
                continue
            if _is_calendar_year(number, m.group("unit")):
                continue
            unit = _UNIT_KEY[m.group("unit").lower()]
        else:
            unit = m.group("currency")
            scale = m.group("scale_word") or m.group("scale_letters")
            value *= _SCALES[scale.lower()] if scale else 1
        found.setdefault((unit, value), " ".join(m.group().split()))
    return found


def _read_off_pictures(note: CutNote, pages: list[Page], lang: str) -> set[NumberKey]:
    """The numbers of the note's own prose that stand only where a slide with a picture is cited.

    A bar of a chart may show such a number, and no text of the unit holds it. A number is held against
    its own citation, as a quotation is (``CutNote.citations_of``).
    """
    pictured = {_slide_number(p) for p in pages if p.has_picture}
    if not pictured:
        return set()
    own_words = note.without_tutor_words()
    prose = set(note.prose_lines())
    beside_picture: set[NumberKey] = set()
    elsewhere: set[NumberKey] = set()
    for place in note.places():
        if place.start not in prose or NOTE_CALLOUT_RE.match(note.lines[place.start]):
            continue  # a NOTE box holds the tutor's numbers: not read
        for i, line in enumerate(mask_math("\n".join(own_words[place.start : place.end])).split("\n"), place.start):
            at = 0
            for end in [*(group.end for group in note.groups(i, i + 1)), len(line)]:
                if numbers := _numbers(line[at:end], lang):
                    spans = _slide_spans(note.citations_of(place, (i, at), (i, at)))
                    found = beside_picture if any(_is_in(n, spans) for n in pictured) else elsewhere
                    found.update(numbers)
                at = end
    return beside_picture - elsewhere


def _is_compared(key: NumberKey, lang: str) -> bool:
    """Whether a note in ``lang`` writes such a number with a unit that ``_numbers`` reads."""
    return _knows_units(lang) or key[0] in _UNITS_OF_EVERY_LANGUAGE


def _check_numbers(
    note: CutNote, transcript_text: str, pages: list[Page], lang: str, goal: str
) -> tuple[dict, list[str]]:
    """WARN: numbers with a unit or a currency sign on one side only, compared by key and
    shown as written. At the goal quick the note is asked for none: a short version leaves numbers out.

    A number that stands only on slides with a picture is mostly the mark of an axis: the note
    is not asked for it. Nor is a number called missing that the note reads off such a picture:
    those are returned beside the entry, in note order. What the tutor's mark covers is not
    looked for in the sources, but a number of the lecture may stand there. In a note in a language outside
    ``NUMBER_LANGS`` one detail says what is not compared.
    """
    def words_of(some: list[Page]) -> str:
        return "\n".join([transcript_text] + [page_words(page) for page in some])

    in_note = _numbers(_own_words(note, note.lines), lang, doubtful=True)
    in_sources = _numbers(words_of(pages), lang, doubtful=True)
    from_the_lecture = _numbers(_own_words(note, note.without_tutor_words()), lang)
    asked_for = _numbers(words_of([page for page in pages if not page.has_picture]), lang)
    off_pictures = _read_off_pictures(note, pages, lang)
    details = [f"in the sources, not in the note: {shown}" for key, shown in in_sources.items()
               if goal != "quick" and key in asked_for and key not in in_note and _is_compared(key, lang)]
    unknown = {key: shown for key, shown in from_the_lecture.items() if key not in in_sources}
    details += [f"in the note, not in the sources: {shown}" for key, shown in unknown.items()
                if key not in off_pictures and _is_compared(key, lang)]
    if not _knows_units(lang):
        details.append(NUMBERS_NOT_APPLIED)
    read_off = [shown for key, shown in unknown.items() if key in off_pictures]
    return _entry("numbers", "WARN" if details else "PASS", details), read_off


def _check_items(p: UnitPaths, plan, md: str, lang: str) -> dict:
    if "quiz" not in plan.outputs and "pretest" not in plan.outputs:
        return _skipped("items")
    if not p.items.exists():
        return _entry("items", "FAIL", ["items.json missing"])
    try:
        items = load_items(p.items)
    except ValueError as e:
        return _entry("items", "FAIL", [_error_detail("items.json", e)])
    assignment = None
    if p.assignment.exists():
        try:
            assignment = read_json(p.assignment, "assignment.json")
        except ValueError as e:
            return _entry("items", "FAIL", [_error_detail("assignment.json", e)])
    try:
        results = validate_items(items, plan, md, lang, assignment)
    except ValueError as e:
        return _entry("items", "FAIL", [_error_detail("assignment.json", e)])
    entry = _fold("items", results)
    if assignment is None:
        entry["status"] = "FAIL"
        entry["details"].append("assignment.json missing")
    return entry


def _check_cards(p: UnitPaths, plan, lang: str) -> dict:
    if "cards" not in plan.outputs:
        return _skipped("cards")
    if not p.cards_json.exists():
        return _entry("cards", "FAIL", ["cards.json missing"])
    try:
        cards = load_cards(p.cards_json)
    except ValueError as e:
        return _entry("cards", "FAIL", [_error_detail("cards.json", e)])
    concepts = [c["id"] for c in plan.concepts]
    results = validate_cards(cards, plan.goal, lang, concepts=concepts)
    # A missing or unreadable items.json adds nothing here.
    try:
        items = load_items(p.items)
    except (OSError, ValueError):
        items = None
    results.append(miss_rewritten(cards, items))
    return _fold("cards", results)


def _check_map(p: UnitPaths, plan) -> dict:
    if "map" not in plan.outputs:
        return _skipped("map")
    if not p.map.exists():
        return _entry("map", "FAIL", ["map.json missing"])
    try:
        m = load_map(p.map)
    except ValueError as e:
        return _entry("map", "FAIL", [_error_detail("map.json", e)])
    return _fold("map", validate_map(m))


def _banned_phrases(lang: str) -> list[str] | None:
    """The stock phrases listed for the note language's primary subtag, or None when it has no list."""
    subtag = _primary_subtag(lang)
    if not BANNED_LANG_RE.fullmatch(subtag):
        return None
    path = resources.files("tutor_any_lecture").joinpath("data", "banned_phrases", f"{subtag}.txt")
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8")
    return [line.strip() for line in text.split("\n") if line.strip()]


def _without_lecture_blockquotes(text: str) -> str:
    """``text`` without the lines of each blockquote that does not start as a callout."""
    kept: list[str] = []
    in_quote = keep = False
    for line in text.split("\n"):
        if line.lstrip().startswith(">"):
            if not in_quote:
                keep = bool(CALLOUT_START_RE.match(line))
            in_quote = True
            if keep:
                kept.append(line)
        else:
            in_quote = False
            kept.append(line)
    return "\n".join(kept)


def _phrase_norm(text: str) -> str:
    """NFKC, casefold, ’ read as ', every run of whitespace one space; no space between two CJK characters."""
    text = unicodedata.normalize("NFKC", text).casefold().replace("’", "'")
    return CJK_PAIR_SPACE_RE.sub("", " ".join(text.split()))


def _banned_text(md: str) -> str:
    """The agent's own words: the note without code, HTML comments, link targets and URLs,
    quoted spans (as the gate pairs quotation marks) and blockquotes that are not callouts."""
    text = HTML_COMMENT_RE.sub(" ", _outside_code(md))
    # What a picture's brackets say is the agent's own too: without its "!" it is read as text.
    text = without_quotations(MD_LINK_URL_RE.sub(r"\1", text).replace("![", "["))
    # The quotations go first: an address takes the closing mark behind it along, and a blockquote parts two paragraphs.
    text = BARE_URL_RE.sub(" ", ANGLE_URL_RE.sub(" ", _without_lecture_blockquotes(text)))
    return _phrase_norm(text)


def _phrase_re(phrase: str) -> re.Pattern:
    """``phrase`` normalised; an end in a letter or digit outside CJK sits at a word edge."""
    norm = _phrase_norm(phrase)

    def needs_edge(ch: str) -> bool:
        return bool(ALNUM_CHAR_RE.match(ch)) and not CJK_RE.match(ch)

    before = r"(?<![^\W_])" if needs_edge(norm[0]) else ""
    after = r"(?![^\W_])" if needs_edge(norm[-1]) else ""
    return re.compile(before + re.escape(norm) + after)


def _check_banned(md: str, lang: str) -> dict:
    """WARN: stock phrases of the note language's list in the agent's own words, matched as
    whole words; PASS, not applied, for a language with no list."""
    phrases = _banned_phrases(lang)
    if phrases is None:
        return _entry("banned_phrases", "PASS", [f"{NOT_APPLIED}: {lang}"])
    text = _banned_text(md)
    details = [f"banned phrase: {phrase}" for phrase in phrases if _phrase_re(phrase).search(text)]
    return _entry("banned_phrases", "WARN" if details else "PASS", details)


# ---------------------------------------------------------------- the gate


def _span_text(window) -> str:
    return f"{window[0]}-{window[1]}"


def format_measures(m: dict) -> str:
    """The ``measures:`` line verify prints after its table (ASCII only).

    A ``length`` without a ``total`` was not applied for the note's language; a quote
    ratio or share without a value (no prose to measure against) prints ``n/a``.
    """
    if m["length"]["total"] is None:
        length = f"length {NOT_APPLIED}"
    elif m["minutes"] is None:
        length = f"length {m['length']['total']} {m['length']['unit']} (duration unknown: no per-minute values)"
    else:
        length = f"length {m['length']['per_min']} {m['length']['unit']}/min ({_span_text(m['length']['window'])})"
    if m["minutes"] is None:
        parts = [length]
    else:
        parts = [
            length,
            f"time citations {m['time_citations']['per_min']}/min",
            f"quotes {m['quotes']['per_min']}/min",
        ]
    for key, name in (("quote_ratio", "quote ratio"), ("quote_share", "quote share")):
        if m[key] is not None:
            # A value of None: no prose to measure against.
            value = "n/a" if m[key]["value"] is None else m[key]["value"]
            parts.append(f"{name} {value} (<= {m[key]['max']})")
    h2 = m["h2"]
    parts.append(f"H2 {h2['count']}" + (f" (<= {h2['max']})" if h2["max"] is not None else ""))
    if m.get("minutes_basis") == "transcript":  # measure_note does not know where the minutes come from
        parts.append(f"lecture {m['minutes']} min, read off the transcript")
    if m.get("read_off_pictures"):  # nor what stands on the pictures
        parts.append(f"read off a picture, compare with it: {', '.join(m['read_off_pictures'])}")
    return "measures: " + "; ".join(parts)


def run_verify(unit: Path) -> dict:
    """Run the nine checks on ``unit``, write verify.json and return the same object.

    A missing or invalid plan.json, or a missing explanation.md, propagates and
    writes nothing.
    """
    unit = Path(unit)
    p = UnitPaths(unit)
    plan = load_plan(p.plan)
    md = read_text(p.explanation, "explanation.md")
    facts = lecture_facts(unit, plan)
    source, transcript, pages, duration = facts.source, facts.transcript, facts.pages, facts.duration
    minutes = duration / 60 if duration is not None else None
    lang = plan.note_language
    note = cut_note(md)
    cits = parse(strip_code(md))
    transcript_text = transcript.text() if transcript is not None else ""
    sources = "\n".join([transcript_text] + [page_words(pg) for pg in pages])

    numbers, read_off_pictures = _check_numbers(note, transcript_text, pages, lang, plan.goal)
    checks = [
        _check_citations(cits, pages, duration, transcript, facts.slides_only, md, source, lang),
        _check_coverage(cits, pages, md, note, plan.output_target, transcript),
        _check_terms(_own_words(note, note.without_tutor_words()), sources, lang),
        numbers,
        _fold(
            "structure",
            check_note(
                md,
                lang,
                plan.goal,
                minutes,
                plan.output_target,
                lecture_lang=plan.lecture_language,
                quote_density=plan.quote_density,
                slides_only=facts.slides_only and plan.duration_s is None and source.duration is None,
            )
            + _length_line(facts)
            + check_pictures(md, plan.output_target, unit),
        ),
        _check_items(p, plan, md, lang),
        _check_cards(p, plan, lang),
        _check_map(p, plan),
        _check_banned(md, lang),
    ]
    overall = "FAIL" if any(c["status"] == "FAIL" for c in checks) else "PASS"
    measured = measure_note(md, lang, plan.goal, minutes, plan.lecture_language, plan.quote_density)
    minutes_shown = measured.pop("minutes")
    basis = _minutes_basis(facts) if minutes_shown is not None else None
    result = {
        "checks": checks,
        "overall": overall,
        "warnings": sum(1 for c in checks if c["status"] == "WARN"),
        # What structure measured, recorded whether it passed or not.
        "measures": {"minutes": minutes_shown, "minutes_basis": basis, **measured,
                     "read_off_pictures": read_off_pictures},
        "report": REPORT_PASS if overall == "PASS" else REPORT_FAIL,
    }
    p.verify.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return result
