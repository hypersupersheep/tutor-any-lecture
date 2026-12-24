"""ASR suspects: transcript words, or stretches of CJK text, that look like a misheard slide term.

Flag only, never fix: the transcript is read and left byte-identical. sources/suspects.json
lists each pair of heard word and slide term once, with its count and first times. To keep
the list short, a word in letters is left out when the transcript also has its slide term, or
when it is a plain derived form of that term. The agent checks each pair, and the real errors
go in the note's errata section.
"""

from __future__ import annotations

import difflib
import json
import unicodedata
from pathlib import Path

from .slides import Page, load_pages, page_words, term_list
from .textstats import cjk_runs, cjk_script
from .transcript import Transcript
from .unit import UnitPaths

THRESHOLD = 0.8
# Word endings cut off to find a plain inflection of a slide term ("payments", "included").
INFLECTION_ENDINGS = ("ing", "ed", "es", "s", "e", "d")
# Word endings cut off to find a plain English derived form of the nearest slide term ("certainly").
DERIVED_ENDINGS = ("ly", "ally", "able", "ably", "ible", "ibly", "ation", "ating")
# A slide term of fewer letters is as close to a common word as to a mishearing ("map" for "AP").
LETTERS_MIN = 3
# The lengths of a CJK slide term that is compared: a shorter one leaves too little to tell
# a mishearing from another word, and term_list keeps no run longer than 10.
CJK_TERM_MIN, CJK_TERM_MAX = 4, 10
# An entry keeps the start times of this many segments at most; its count covers them all.
MAX_TIMES = 5


def norm(s: str) -> str:
    """Compare form: NFKD, combining marks removed, casefolded (ignores case and diacritics)."""
    decomposed = unicodedata.normalize("NFKD", s)
    return "".join(c for c in decomposed if unicodedata.combining(c) == 0).casefold()


def _nfkc(text: str) -> str:
    return unicodedata.normalize("NFKC", text)


def _stems(word: str) -> set[str]:
    """``word`` and ``word`` minus each of ``INFLECTION_ENDINGS`` it ends with, when 4+ characters remain.

    Two words whose stems meet are inflections of one another ("includes" and "included"
    share "include"); a word that differs in its middle ("schedual") shares none.
    """
    stems = {word}
    for ending in INFLECTION_ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= 4:
            stems.add(word[: -len(ending)])
    return stems


def _derived_forms(word: str) -> set[str]:
    """``_stems`` of ``word``, and ``word`` minus each of ``DERIVED_ENDINGS`` it ends with, when
    4+ characters remain. Only one ending is cut."""
    return _stems(word) | {
        word[: -len(ending)]
        for ending in DERIVED_ENDINGS
        if word.endswith(ending) and len(word) - len(ending) >= 4
    }


def _latin_words(text: str) -> list[str]:
    """The runs of letters of no CJK script in ``text``, as written."""
    return [run for run, script in cjk_runs(text) if script is None]


def _is_heard(term: str, heard_stems: set[str]) -> bool:
    """Whether every word of ``term`` (one at least) shares a stem with ``heard_stems``, the
    stems of the whole transcript's words; the words need not stand side by side."""
    words = _latin_words(norm(term))
    return bool(words) and all(_stems(word) & heard_stems for word in words)


def _best_match(key: str, matchers: list[tuple[str, difflib.SequenceMatcher]]) -> tuple[str, float]:
    """The slide term closest to ``key`` and its ratio, -1 without one; ties go to the earlier term.

    Each matcher holds one normalised term as its second sequence. Terms whose quick
    upper bounds are already below the threshold are skipped: they cannot be flagged,
    and a best ratio below the threshold is never reported.
    """
    best_term, best = "", -1.0
    for term, matcher in matchers:
        matcher.set_seq1(key)
        if matcher.real_quick_ratio() < THRESHOLD or matcher.quick_ratio() < THRESHOLD:
            continue
        ratio = matcher.ratio()
        if ratio > best:
            best_term, best = term, ratio
    return best_term, best


# CJK terms keyed by (written length, free position, NFKC form without that position); each
# entry is (order in term_list, the term, its NFKC character at the free position).
CjkIndex = dict[tuple[int, int, str], list[tuple[int, str, str]]]


def _cjk_index(terms: list[str]) -> CjkIndex:
    """The CJK terms (every character has a ``cjk_script``, 4 to 10 characters), indexed by
    length and by the one position a window may differ in."""
    index: CjkIndex = {}
    for order, term in enumerate(terms):
        if not CJK_TERM_MIN <= len(term) <= CJK_TERM_MAX or any(cjk_script(c) is None for c in term):
            continue
        form = _nfkc(term)
        for i, ch in enumerate(form):
            index.setdefault((len(term), i, form[:i] + form[i + 1:]), []).append((order, term, ch))
    return index


def _cjk_nearest(window: str, form: str, index: CjkIndex) -> str | None:
    """The first term (in term_list order) of ``window``'s written length whose NFKC form
    differs from ``form`` (the window's NFKC form) in exactly one position, else None."""
    best: tuple[int, str] | None = None
    for i, ch in enumerate(form):
        for order, term, term_ch in index.get((len(window), i, form[:i] + form[i + 1:]), ()):
            if term_ch != ch and (best is None or order < best[0]):
                best = (order, term)
    return best[1] if best is not None else None


def flag_suspects(transcript: Transcript, pages: list[Page], lang: str) -> list[dict]:
    """Transcript tokens close to, but not found in, the slides (their words, without equations).

    Latin path: each run of letters of no CJK script (``cjk_runs``) is a token, compared
    after ``norm`` with every slide term of ``LETTERS_MIN`` letters or more; a ratio of ``THRESHOLD`` or more is a suspect. A
    token whose stems meet the stems of a slide term is a plain inflection of that term
    ("payments" for "payment"), not a suspect. Its nearest term, chosen among all slide terms,
    then decides alone: the token is no suspect when the transcript has that term anywhere, as
    written or inflected (``_is_heard``: it was heard correctly), or when the token is a plain
    derived form of it (``_derived_forms``: "certainly" for "certain").

    CJK path: every window of a CJK run as long as a CJK term (``_cjk_index``) is compared,
    after NFKC (``norm``'s NFKD would split a Hangul syllable), with the terms of that length;
    it is a suspect when it is not in the NFKC slide text and differs from a term in exactly
    one position. Its ratio is ``(L - 1) / L`` for a term of L characters; ``THRESHOLD`` does
    not apply. Whether the transcript also has the term makes no difference here.

    One entry per pair of compared form and nearest term: ``heard`` (as the earliest segment
    has it), ``nearest``, ``ratio``, ``count`` (the segments that have the word) and ``times``
    (the start times of the first ``MAX_TIMES`` of them). Segments are read in time order.
    Entries come in the order of their first time, then of where the heard text starts, the
    shorter first.

    ``lang`` is kept for the interface; tokens are chosen by script, so it has no effect.
    """
    terms = term_list(pages)
    if not terms:
        return []
    term_stems = set().union(*(_stems(norm(t)) for t in terms))
    # Token first, term second, as in SequenceMatcher(None, norm(token), norm(term), autojunk=False).
    matchers = [(t, difflib.SequenceMatcher(None, "", norm(t), autojunk=False)) for t in terms
                if sum(map(str.isalpha, norm(t))) >= LETTERS_MIN]
    page_text = "\n".join(page_words(p) for p in pages)
    slide_text = norm(page_text)
    slide_nfkc = _nfkc(page_text)
    index = _cjk_index(terms)
    lengths = sorted({length for length, _, _ in index})

    heard_stems: set[str] = set()
    for segment in transcript.segments:
        for word in _latin_words(segment.text):
            heard_stems |= _stems(norm(word))

    # One computation per distinct compared form: None means "not a suspect".
    cache: dict[str, tuple[str, float] | None] = {}
    cjk_cache: dict[tuple[int, str], str | None] = {}
    # Entries by (compared form, nearest term), in the order they are first heard.
    entries: dict[tuple[str, str], dict] = {}
    for segment in sorted(transcript.segments, key=lambda segment: segment.start):
        # The segment's suspects by pair, as (heard, ratio): a word said twice counts once.
        hits: dict[tuple[str, str], tuple[str, float]] = {}
        for run, script in cjk_runs(segment.text):
            if script is not None:
                for offset in range(len(run)):
                    for length in lengths:
                        if offset + length > len(run):
                            break
                        window = run[offset:offset + length]
                        form = _nfkc(window)
                        if (length, form) not in cjk_cache:
                            cjk_cache[length, form] = None if form in slide_nfkc else _cjk_nearest(window, form, index)
                        nearest = cjk_cache[length, form]
                        if nearest is not None:
                            hits.setdefault((form, nearest), (window, (length - 1) / length))
                continue
            key = norm(run)
            if key not in cache:
                cache[key] = None
                if key not in slide_text and not _stems(key) & term_stems:
                    term, ratio = _best_match(key, matchers)
                    if (
                        ratio >= THRESHOLD
                        and not _is_heard(term, heard_stems)
                        and not _derived_forms(key) & _derived_forms(norm(term))
                    ):
                        cache[key] = (term, ratio)
            hit = cache[key]
            if hit is not None:
                hits.setdefault((key, hit[0]), (run, hit[1]))
        for pair, (heard, ratio) in hits.items():
            entry = entries.setdefault(
                pair, {"heard": heard, "nearest": pair[1], "ratio": round(ratio, 3), "count": 0, "times": []}
            )
            entry["count"] += 1
            if len(entry["times"]) < MAX_TIMES:
                entry["times"].append(float(segment.start))
    return list(entries.values())


def write_suspects(unit: Path) -> list[dict]:
    """Flag the unit's transcript against its slides and write sources/suspects.json."""
    paths = UnitPaths(unit)
    if not paths.transcript.is_file():
        raise FileNotFoundError(f"transcript not found: {paths.transcript}; run an acquisition first")
    transcript = Transcript.from_json(paths.transcript)
    pages = load_pages(unit)
    found = flag_suspects(transcript, pages, transcript.language or "")
    paths.suspects.parent.mkdir(parents=True, exist_ok=True)
    paths.suspects.write_text(json.dumps(found, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return found
