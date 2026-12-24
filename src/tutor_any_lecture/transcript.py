"""The transcript contract: segments, transcript.json, the input parsers and the health check."""

from __future__ import annotations

import html
import json
import math
import re
from dataclasses import dataclass, field, replace
from pathlib import Path

from .plan import read_json
from .textstats import join_lines


class EmptyTranscript(ValueError):
    """A transcript file, or speech recognition, gave no segment with a time."""


# The message of EmptyTranscript when speech recognition returned nothing.
NO_SPEECH = "speech recognition found no speech: check that this is the right recording and that it has sound"


def no_times_message(name: str) -> str:
    """The message of EmptyTranscript for the transcript file ``name``.

    True of a file without times and of one whose times stand in a layout the parsers do not read.
    """
    return (
        f"{name} holds no times that can be read: export the transcript as VTT or SRT, or as text whose lines "
        "start with a time in brackets such as [1:05], or use the recording"
    )


class AcquireError(RuntimeError):
    """An input could not be read, or an external tool or ASR backend failed."""


@dataclass
class Segment:
    start: float
    end: float
    text: str
    words: list[dict] | None = None
    # The file states no end for this line, its last one: the end is _last_end's. Never written out.
    end_assumed: bool = field(default=False, compare=False, repr=False)


@dataclass
class Transcript:
    segments: list[Segment]
    language: str | None

    def to_json(self) -> str:
        """The exact text of transcript.json."""
        segments = []
        for s in self.segments:
            d = {"start": s.start, "end": s.end, "text": s.text}
            if s.words is not None:
                d["words"] = s.words
            segments.append(d)
        return json.dumps({"language": self.language, "segments": segments}, ensure_ascii=False, indent=2) + "\n"

    @classmethod
    def from_json(cls, path: Path) -> Transcript:
        """Read transcript.json. A missing key or a wrong type raises ValueError("transcript.json: …")."""
        data = read_json(path, "transcript.json")
        if not isinstance(data, dict) or "segments" not in data or "language" not in data:
            raise ValueError('transcript.json: the top level must be an object with "language" and "segments"')
        if not isinstance(data["language"], (str, type(None))):
            raise ValueError(f"transcript.json: language must be text or null, got {data['language']!r}")
        if not isinstance(data["segments"], list):
            raise ValueError("transcript.json: segments must be a list")
        segments = [_segment(d, n) for n, d in enumerate(data["segments"])]
        return cls(segments, data["language"])

    def text(self) -> str:
        return " ".join(s.text for s in self.segments)


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _segment(d, n: int) -> Segment:
    where = f"transcript.json: segment {n}"
    if not isinstance(d, dict):
        raise ValueError(f"{where} is not an object")
    missing = [k for k in ("start", "end", "text") if k not in d]
    if missing:
        raise ValueError(f"{where} is missing {', '.join(missing)}")
    if not (_is_number(d["start"]) and _is_number(d["end"])):
        raise ValueError(f"{where}: start and end must be numbers")
    if not isinstance(d["text"], str):
        raise ValueError(f"{where}: text must be text, got {d['text']!r}")
    words = d.get("words")
    if words is not None and not isinstance(words, list):
        raise ValueError(f"{where}: words must be a list or null")
    return Segment(d["start"], d["end"], d["text"], words)


# What stands where a language code would and names none: the profile's "auto", the code for an
# undetermined language, and yt-dlp's names for a track without one.
_NO_LANGUAGE = ("auto", "und", "default", "unknown")


def primary_subtag(code: str | None) -> str | None:
    """"en-orig" -> "en", "zh-Hans" -> "zh", "ai-zh" -> "zh"; None, "" and ``_NO_LANGUAGE`` -> None."""
    if not code:
        return None
    # "ai-": how Bilibili marks the captions it made itself.
    tag = code.strip().lower().replace("_", "-").removeprefix("ai-").split("-")[0]
    if not tag or tag in _NO_LANGUAGE:
        return None
    return tag


# --- text input -------------------------------------------------------------


def _normalise(text: str) -> str:
    """Strip one leading BOM and turn CR CR LF (a file converted twice), CRLF, then lone CR, into LF."""
    if text.startswith("\ufeff"):
        text = text[1:]
    return text.replace("\r\r\n", "\n").replace("\r\n", "\n").replace("\r", "\n")


def _collapse(text: str) -> str:
    return " ".join(text.split())


# Several subtitle programs write one-digit minutes, or a fraction of fewer than three digits or none.
_TS = r"(?:(\d+):)?(\d{1,2}):(\d{2})(?:[.,](\d{1,3}))?"
_TIMING = re.compile(rf"\s*{_TS}\s*-->\s*{_TS}(?:\s+.*)?")
# Only real WebVTT tags; only v and lang take an annotation after a space, so "<c and y>" is text.
_VTT_TAG = re.compile(r"</?(?:c|i|b|u|ruby|rt)(?:\.[^\s>]+)?>|</?(?:v|lang)(?:\.[^\s>]+)?(?:[ \t][^>]*)?>")
_VTT_TIME_TAG = re.compile(r"<(\d+:)?\d{2}:\d{2}\.\d{3}>")
# What SRT files carry: b, i, u and font tags in any letter case, and in braces the marks for a
# place on the screen and for bold, italic and underline. Any other "{\...}" is text: "{\alpha}".
_SRT_TAG = re.compile(r"</?(?:b|i|u|font)>|<font\s[^>]*>", re.IGNORECASE)
_SRT_MARKS = re.compile(r"\{(?:\\an?\d{1,2}|\\[ibu][01]|\\pos\([^()]*\))+\}")
_WEBVTT_SIGNATURE = re.compile(r"WEBVTT(?:[ \t].*)?")
_CUE_NUMBER = re.compile(r"[0-9]+")


def _ms_to_seconds(h: str | None, m: str, s: str, fraction: str | None) -> float:
    # Only the first three digits of the fraction count, padded on the right: ".5" is 500 ms.
    ms = (fraction or "")[:3].ljust(3, "0")
    # Integer milliseconds divided once, so "00:00:03.010" is exactly 3.01.
    return (int(h or 0) * 3_600_000 + int(m) * 60_000 + int(s) * 1_000 + int(ms)) / 1000


def _blocks(text: str) -> list[list[str]]:
    """Blocks of lines; only a zero-length line ends one (a space-only line is payload)."""
    blocks: list[list[str]] = []
    current: list[str] = []
    for line in _normalise(text).split("\n"):
        if line == "":
            if current:
                blocks.append(current)
            current = []
        else:
            current.append(line)
    if current:
        blocks.append(current)
    return blocks


def _cues(block: list[str]) -> list[list[str]]:
    """``block`` cut before every timing line, or before the line of digits right above it, the cue's number."""
    cuts = [0]
    for i, line in enumerate(block):
        if _TIMING.fullmatch(line):
            cuts.append(i - 1 if i and _CUE_NUMBER.fullmatch(block[i - 1].strip()) else i)
    return [block[start:end] for start, end in zip(cuts, [*cuts[1:], len(block)])]


def _read_cues(blocks: list[list[str]]) -> list[Segment]:
    """The cue reader shared by SRT and VTT.

    A timing line begins a new cue, also where no blank line stands before it.

    Each payload line is cleaned first, so a tag at a line end cannot hide a character from
    ``join_lines``; the lines are then joined with ``join_lines`` (no space at a break between
    two characters of a script written without spaces) and whitespace is collapsed.
    """
    segments: list[Segment] = []
    for block in (cue for block in blocks for cue in _cues(block)):
        idx = next((i for i, line in enumerate(block) if "-->" in line), None)
        if idx is None:  # WEBVTT header, NOTE, STYLE, REGION
            continue
        m = _TIMING.fullmatch(block[idx])
        if m is None:
            continue
        start = _ms_to_seconds(*m.group(1, 2, 3, 4))
        end = _ms_to_seconds(*m.group(5, 6, 7, 8))
        payload = _collapse(join_lines([_clean_cue(line) for line in block[idx + 1:]]))
        if payload:
            segments.append(Segment(start, end, payload))
    return segments


def _clean_cue(payload: str) -> str:
    """A line of a cue without the tags and marks of VTT and SRT files."""
    for tag in (_VTT_TAG, _VTT_TIME_TAG, _SRT_TAG, _SRT_MARKS):
        payload = tag.sub("", payload)
    # Entities are decoded after the tags are removed, so "&lt;i&gt;" stays as text.
    return html.unescape(payload)


def _without_inner_breaks(blocks: list[list[str]]) -> list[list[str]]:
    """The cues of an SRT file, each with the lines that follow it after a blank line.

    SRT has no comments, so a block without a timing line is the rest of the cue before it.
    Dropped are a block before the first cue, and one line of digits alone right before a block
    that begins with a timing line: that is the cue's number.

    Lines above the first timing line of a block are the cue's identifier ("cue-2", "2."), and
    dropped. Only when that cue has a number of its own are they the rest of the cue before.
    """
    cues: list[list[str]] = []
    for block, following in zip(blocks, [*blocks[1:], [""]]):
        above, *timed = _cues(block)
        if timed:
            is_text = _CUE_NUMBER.fullmatch(timed[0][0].strip())
        else:
            lines = [line.strip() for line in block if line.strip()]
            is_number = len(lines) == 1 and _CUE_NUMBER.fullmatch(lines[0])
            is_text = not (is_number and _TIMING.fullmatch(following[0]))
        if cues and is_text:
            cues[-1] += above
        cues += timed
    return cues


def parse_srt(text: str) -> list[Segment]:
    blocks = _blocks(text)
    # A WebVTT file under an SRT name may hold NOTE blocks: a block without a time is none of its text.
    if blocks and not _WEBVTT_SIGNATURE.fullmatch(blocks[0][0].strip()):
        blocks = _without_inner_breaks(blocks)
    return _read_cues(blocks)


def parse_vtt(text: str) -> list[Segment]:
    return _read_cues(_blocks(text))


def clock_seconds(text: str) -> float:
    """A clock time to seconds: ``m:ss``, ``mm:ss`` or ``h:mm:ss`` (the first part may be longer).

    The one parser of written clock times, for transcripts, Panopto stamps and citations.
    Any other number of parts raises ``ValueError``, and so does a part that is not a number.
    """
    parts = [int(p) for p in text.split(":")]
    if len(parts) == 2:
        return float(parts[0] * 60 + parts[1])
    if len(parts) == 3:
        return float(parts[0] * 3600 + parts[1] * 60 + parts[2])
    raise ValueError(f"not a clock time (m:ss or h:mm:ss): {text!r}")


_STAMP = re.compile(r"^\s*\[(\d+:\d{2}(?::\d{2})?)\]\s*(.*)$")


def parse_stamped_txt(text: str, duration: float | None) -> list[Segment]:
    """Lines like ``[m:ss] text`` or ``[h:mm:ss] text``; unstamped lines continue the previous one,
    joined to it with ``join_lines``."""
    stamped: list[list] = []  # [start, text]
    for line in _normalise(text).split("\n"):
        m = _STAMP.match(line)
        if m:
            stamp, rest = m.groups()
            stamped.append([clock_seconds(stamp), rest])
        elif line.strip() and stamped:
            stamped[-1][1] = join_lines([stamped[-1][1], line])
    return _close_stamped(stamped, duration)


def _close_stamped(stamped: list[list], duration: float | None) -> list[Segment]:
    """``[start, text]`` pairs to segments: empty texts are dropped, each segment ends where the
    next starts, and the last ends 5 s after its start, or at ``duration`` when that is sooner.

    Shared by ``parse_stamped_txt`` and the header layout of ``parse_meeting_export``.
    """
    kept = [(start, _collapse(t)) for start, t in stamped if _collapse(t)]
    segments: list[Segment] = []
    for (start, t), (following, _) in zip(kept, kept[1:]):
        segments.append(Segment(start, following, t))
    if kept:
        start, t = kept[-1]
        segments.append(Segment(start, _last_end(start, duration), t, end_assumed=True))
    return segments


def _last_end(start: float, duration: float | None) -> float:
    """The end of a last line that has none: 5 s after its start, or ``duration`` when that is sooner."""
    return max(start, min(start + 5, duration or start + 5))


# A meeting export's time: [h:]m:s, with an optional fraction whose first three digits are ms.
_RANGE_TIME = r"(?:(\d+):)?(\d{1,2}):(\d{1,2})(?:[.,](\d{1,7}))?"
_RANGE = re.compile(rf"{_RANGE_TIME}\s*-->\s*{_RANGE_TIME}")
# A header: a speaker (optional) and a start time [h:]m:ss, alone on its line.
_HEADER = re.compile(r"(?:(.+?)\s+)?((?:\d+:)?\d+:\d{2})")
# A pair of square brackets around a name, which may itself hold a pair: "[Jan [Host]]".
_IN_BRACKETS = re.compile(r"\[((?:[^\[\]]|\[[^\[\]]*\])+)\]")
_SPEAKER_NUMBER = re.compile(r"\d{1,3}")
# The English words, in lower case, that lead to the clock time at the end of a sentence.
_BEFORE_A_CLOCK_TIME = frozenset(
    ("at", "by", "until", "till", "from", "to", "is", "before", "after", "around", "about")
)
_TRANSCRIPTION_NOTICES = ("started transcription", "stopped transcription")


def _is_speaker(name: str) -> bool:
    """1 to 60 characters and 1 to 6 words, not starting lowercase, a digit only in a last word of 1 to 3 digits.

    One pair of surrounding ``[]`` or ``()`` is removed first. The guards keep sentences
    ("the meeting ends at 5:30"), dates ("03/11/2026 14:00") and numbered lines
    ("Week 12 starts 9:00") out of the headers, and let "Speaker 2" in. A last word such as
    "at" or "until" (``_BEFORE_A_CLOCK_TIME``) is refused too: "Class starts at 10:30" is a
    sentence. Letter case counts there, so "Johnny To" stays a speaker. That guard is for
    English only, and "Lunch 12:30" still passes.
    """
    if len(name) >= 2 and (name[0], name[-1]) in (("[", "]"), ("(", ")")):
        name = name[1:-1].strip()
    words = name.split()
    if not 1 <= len(name) <= 60 or not 1 <= len(words) <= 6 or name[0].islower():
        return False
    if any(c.isdigit() for word in words[:-1] for c in word):
        return False
    last = words[-1]
    if last in _BEFORE_A_CLOCK_TIME:
        return False
    return not any(c.isdigit() for c in last) or _SPEAKER_NUMBER.fullmatch(last) is not None


def _is_name_in_brackets(name: str) -> bool:
    """1 to 60 characters inside one pair of square brackets, at least one of them a letter."""
    m = _IN_BRACKETS.fullmatch(name)
    return m is not None and len(m.group(1)) <= 60 and any(c.isalpha() for c in m.group(1))


def _is_name_before_a_gap(name: str, gap: str) -> bool:
    """A name of up to 60 characters with a letter, and two or more spaces between it and the time.

    A tab is no such gap. A last word such as "at" is refused, as in ``_is_speaker``.
    """
    return (
        sum(c != "\t" for c in gap) >= 2
        and len(name) <= 60
        and any(c.isalpha() for c in name)
        and name.split()[-1] not in _BEFORE_A_CLOCK_TIME
    )


def _header_seconds(line: str) -> float | None:
    """The start time of a header line (``Alice Smith   0:03``, ``[Alice Smith] 00:00:03``, ``0:03``), else None."""
    m = _HEADER.fullmatch(line)
    if m is None:
        return None
    name = m.group(1)
    # A display name may be anything ("iPhone", "van den Berg, Jan", "Room 305 Laptop"), so its shape
    # (_is_speaker) cannot refuse it alone. Zoom's square brackets and the wide gap of Teams decide:
    # a sentence that ends in a clock time has neither.
    if name is None or _is_speaker(name) or _is_name_in_brackets(name) or _is_name_before_a_gap(
        name, line[m.end(1):m.start(2)]
    ):
        return clock_seconds(m.group(2))
    return None


def has_range_or_stamp(lines: list[str]) -> bool:
    """Whether a line is a range (``<t> --> <t>``), starts with a ``[m:ss]`` stamp, or is a Zoom header.

    A text that gives segments without one has its times alone on a line, or after a name
    without brackets, or in brackets but without seconds: "[Bob Jones] 11:00".
    """
    return any(
        _TIMING.fullmatch(line) or _RANGE.fullmatch(line.strip()) or _STAMP.match(line) or _is_zoom_header(line.strip())
        for line in lines
    )


def _is_zoom_header(line: str) -> bool:
    """A name in square brackets and a time with its seconds (``[Alice Smith] 14:02:33``), as no timetable has."""
    m = _HEADER.fullmatch(line)
    return m is not None and m.group(2).count(":") == 2 and _is_name_in_brackets(m.group(1) or "")


def parse_meeting_export(lines: list[str], duration: float | None) -> list[Segment]:
    """The lines of a meeting transcript export (a Teams DOCX, a Zoom TXT), read in one layout.

    Range layout, when any line is ``<t> --> <t>``: the lines up to the next range are its
    text, the first of them the speaker when there are two or more; a line of digits alone
    right before a range is a cue number and is dropped. Header layout, else,
    when any line is a speaker and a start time, or a time alone: the lines up to the next
    header are its text, and a segment ends where the next starts. Stamped layout, else:
    ``parse_stamped_txt``. The text lines of one segment are joined with ``join_lines``.
    Speaker names never reach the text; lines before the first time,
    and the "started transcription" and "stopped transcription" notices, are dropped.
    """
    lines = [line.strip() for line in lines]
    lines = [line for line in lines if line and not line.casefold().endswith(_TRANSCRIPTION_NOTICES)]

    ranges = [_RANGE.fullmatch(line) for line in lines]
    if any(ranges):
        # A line of digits alone right before a range is a cue number, not text.
        keep = [
            not (_CUE_NUMBER.fullmatch(line) and i + 1 < len(lines) and ranges[i + 1] is not None)
            for i, line in enumerate(lines)
        ]
        lines = [line for line, k in zip(lines, keep) if k]
        ranges = [m for m, k in zip(ranges, keep) if k]
        segments: list[Segment] = []
        starts = [i for i, m in enumerate(ranges) if m is not None]
        for k, i in enumerate(starts):
            block = lines[i + 1:starts[k + 1] if k + 1 < len(starts) else len(lines)]
            if len(block) >= 2:
                block = block[1:]  # the speaker
            text = _collapse(join_lines(block))
            if text:
                m = ranges[i]
                start, end = _ms_to_seconds(*m.group(1, 2, 3, 4)), _ms_to_seconds(*m.group(5, 6, 7, 8))
                segments.append(Segment(start, end, text))
        return segments

    headers = [_header_seconds(line) for line in lines]
    if any(start is not None for start in headers):
        stamped: list[list] = []  # [start, text]
        for line, start in zip(lines, headers):
            if start is not None:
                stamped.append([start, ""])
            elif stamped:
                stamped[-1][1] = join_lines([stamped[-1][1], line])
        return _close_stamped(stamped, duration)

    return parse_stamped_txt("\n".join(lines), duration)


# The caption timing parse_srt reads: two-digit hours or none, two-digit minutes and seconds, and
# three digits after a comma or a dot, on both sides. One-digit parts are a meeting export's.
_SRT_TS = r"(?:\d{2}:)?\d{2}:\d{2}[.,]\d{3}"
_SRT_TIMING = re.compile(rf"\s*{_SRT_TS}\s*-->\s*{_SRT_TS}(?:\s+.*)?")


def parse_txt(text: str, duration: float | None) -> list[Segment]:
    """A ``.txt`` transcript, as ``acquire import`` and the router read it.

    Lines stamped ``[m:ss]`` read with ``parse_stamped_txt``, as a .txt always has. Failing
    that, a caption file saved as .txt reads as one: ``parse_vtt`` when its first line (after a
    BOM and blank lines) is ``WEBVTT``, ``parse_srt`` when its first timing line is SRT timing.
    Anything else is read in the layouts of a meeting export (``parse_meeting_export``).
    """
    stamped = parse_stamped_txt(text, duration)
    if stamped:
        return stamped
    lines = _normalise(text).splitlines()
    first = next((line.strip() for line in lines if line.strip()), "")
    if _WEBVTT_SIGNATURE.fullmatch(first):
        return parse_vtt(text)
    timing = next((line for line in lines if "-->" in line), None)
    if timing is not None and _SRT_TIMING.fullmatch(timing):
        return parse_srt(text)
    return parse_meeting_export(lines, duration)


def parse_whisper_json(obj) -> list[Segment]:
    """Accepts ``{"segments": [...]}`` or a bare list of segment objects.

    Malformed input raises ``ValueError`` (never ``KeyError`` or ``TypeError``), so the
    CLI reports it as one error line. Items are counted from 1 in the messages.
    """
    items = obj.get("segments", []) if isinstance(obj, dict) else obj
    if not isinstance(items, list):
        raise ValueError("expected a list of segments")
    segments: list[Segment] = []
    for i, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"segment {i} is not an object")
        text = item.get("text")
        text = text.strip() if isinstance(text, str) else ""
        if not text:
            continue
        if item.get("start") is None or item.get("end") is None:
            raise ValueError(f"segment {i} has no start or end time")
        try:
            start, end = float(item["start"]), float(item["end"])
            if not (math.isfinite(start) and math.isfinite(end)):
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError(f"segment {i} has a start or end time that is not a number") from None
        segments.append(Segment(start, end, text, item.get("words")))
    return segments


# --- times of day -------------------------------------------------------------

_HOUR, _DAY = 3600, 86400


def starts_late(segments: list[Segment], duration: float | None) -> bool:
    """Whether the times may be times of day, or a clock's that ran before the recording.

    So when the first line stands at an hour or later and the lecture, as long as ``duration``,
    ends more than 2 s before the last line starts, or its length is unknown.
    """
    if segments[0].start < _HOUR:
        return False
    return not duration or max(s.start for s in segments) > duration + 2


def _on_the_day_of(t: float, before: float) -> float:
    """The time of day ``t``, moved to the next day while it lies more than twelve hours before ``before``."""
    return t + _DAY * max(0, math.ceil((before - t) / _DAY - 0.5))


def first_line_at(segments: list[Segment], second: float, duration: float | None) -> list[Segment]:
    """``segments`` with every time moved so that the first line stands at ``second``, across midnight too.

    The times inside ``words`` move with their segment, no time becomes negative, and a last line
    without an end of its own is closed again, by the lecture's length ``duration``.
    """
    shift = second - segments[0].start

    def moved(t: float) -> float:
        return max(0.0, round(t + shift, 3))

    def moved_word(word, start: float):
        if not isinstance(word, dict):
            return word
        times = {k: word[k] for k in ("start", "end") if _is_number(word.get(k)) and math.isfinite(word[k])}
        return {**word, **{k: moved(_on_the_day_of(t, start)) for k, t in times.items()}}

    out: list[Segment] = []
    previous = segments[0].start
    for s in segments:
        start = _on_the_day_of(s.start, previous)
        previous = _on_the_day_of(s.end, start)
        end = _last_end(moved(start), duration) if s.end_assumed else moved(previous)
        words = [moved_word(w, start) for w in s.words] if isinstance(s.words, list) else s.words
        out.append(replace(s, start=moved(start), end=end, words=words))
    return out


# --- health -----------------------------------------------------------------


@dataclass
class Health:
    coverage: float
    repetition: float
    spots_ok: bool
    overrun: bool
    loop: bool
    ok: bool
    duration_known: bool
    # What coverage, spot checks and overrun were measured against: "lecture" (a length from
    # outside the transcript: the recording, the video page, --duration), "transcript" (the
    # transcript's own last stamp, so coverage and overrun hold by construction) or "none" (no length).
    length_basis: str


def health(segments: list[Segment], duration: float | None, from_transcript: bool = False) -> Health:
    """The health of ``segments`` against the lecture length ``duration``.

    ``from_transcript`` says that ``duration`` was read from the transcript itself.
    """
    has_length = duration is not None and duration > 0
    length_basis = ("transcript" if from_transcript else "lecture") if has_length else "none"
    if not segments:
        return Health(
            coverage=0.0, repetition=0.0, spots_ok=False, overrun=False, loop=False, ok=False,
            duration_known=duration is not None, length_basis=length_basis,
        )

    norm = [" ".join(s.text.casefold().split()) for s in segments]
    repeats = 0
    run = longest = 1
    for prev, cur in zip(norm, norm[1:]):
        if cur == prev:
            repeats += 1
            run += 1
            longest = max(longest, run)
        else:
            run = 1
    repetition = repeats / len(segments)
    loop = longest >= 5

    duration_known = has_length
    if duration_known:
        coverage = (max(s.end for s in segments) - min(s.start for s in segments)) / duration
        spots_ok = all(
            any(abs(s.start - frac * duration) <= 60 for s in segments) for frac in (0.1, 0.5, 0.9)
        )
        overrun = any(s.end > duration + 2 for s in segments)
    else:
        coverage, spots_ok, overrun = 1.0, True, False

    ok = coverage >= 0.9 and repetition <= 0.5 and spots_ok and not overrun and not loop
    return Health(coverage, repetition, spots_ok, overrun, loop, ok, duration_known, length_basis)
