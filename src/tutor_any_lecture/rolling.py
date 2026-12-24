"""Rolling captions: automatic captions that show each line again in the next cue."""

from __future__ import annotations

from dataclasses import replace

from .textstats import unspaced
from .transcript import Segment


def _caption_units(text: str) -> list[tuple[int, str]]:
    """The units of a caption and where each starts: every ``unspaced`` character is one unit,
    and every maximal run of other characters that are not whitespace is one; whitespace
    separates units."""
    units: list[tuple[int, str]] = []
    word_start: int | None = None
    for i, ch in enumerate(text):
        if ch.isspace() or unspaced(ch):
            if word_start is not None:
                units.append((word_start, text[word_start:i]))
                word_start = None
            if not ch.isspace():
                units.append((i, ch))
        elif word_start is None:
            word_start = i
    if word_start is not None:
        units.append((word_start, text[word_start:]))
    return units


def _overlap(previous: list[str], words: list[str]) -> int:
    """How many units at the start of ``words`` repeat the end of ``previous``: the longest such run.

    A run made only of unspaced characters counts from two units on, so one shared character
    is not taken for a repeat.
    """
    for k in range(min(len(words), len(previous)), 0, -1):
        if k == 1 and unspaced(words[0][0]):
            break
        if words[:k] == previous[-k:]:
            return k
    return 0


def is_rolling(segments: list[Segment]) -> bool:
    """Whether more than half of the cues begin with the end of the cue before them and are not equal to it.

    A cue equal to the one before does not count: speech recognition stuck in a loop repeats
    whole cues, and the health check must still see them.
    """
    texts = [[unit for _, unit in _caption_units(s.text)] for s in segments]
    rolling = sum(words != previous and _overlap(previous, words) > 0 for previous, words in zip(texts, texts[1:]))
    return 2 * rolling > len(texts)


def unroll(segments: list[Segment]) -> list[Segment]:
    """Remove the repeats of rolling captions.

    A cue's units are its ``unspaced`` characters (Chinese and Japanese), one unit each, and
    the runs of other characters between whitespace (words, Korean included). Each cue loses
    the leading units that repeat the end of the preceding input cue (``_overlap``), taken
    before that cue's own trimming. What remains is the cue's text from its next unit on, as
    written; cues left empty are dropped.
    """
    out: list[Segment] = []
    previous: list[str] = []
    for seg in segments:
        units = _caption_units(seg.text)
        words = [unit for _, unit in units]
        k = _overlap(previous, words)
        if k < len(units):
            out.append(replace(seg, text=seg.text[units[k][0]:]))
        previous = words
    return out
