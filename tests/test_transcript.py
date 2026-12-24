import json
import pickle
import re
from pathlib import Path

import pytest

from conftest import fx
from tutor_any_lecture.acquire.importer import import_transcript
from tutor_any_lecture.transcript import (
    Health,
    Segment,
    Transcript,
    clock_seconds,
    health,
    parse_srt,
    parse_stamped_txt,
    parse_vtt,
    parse_whisper_json,
    primary_subtag,
)
from tutor_any_lecture.unit import UnitPaths

# UTF-8 BOM, CRLF line ends, "," before the milliseconds. Built in the test; never a committed file.
CRLF_BOM_SRT: bytes = (
    b"\xef\xbb\xbf"
    b"1\r\n00:00:01,500 --> 00:00:03,000\r\nGood morning\r\n\r\n"
    b"2\r\n00:00:03,200 --> 00:00:06,000\r\nToday we study\r\ncompound interest\r\n"
)

BASE = [Segment(i * 10, i * 10 + 9, f"s{i}") for i in range(60)]


def read(name):
    if name == "crlf_bom.srt":
        return CRLF_BOM_SRT.decode("utf-8")
    return fx("transcripts", name).read_bytes().decode("utf-8")


def test_srt_crlf_bom_comma_ms():
    segs = parse_srt(read("crlf_bom.srt"))
    assert segs[0].start == 1.5 and segs[0].text == "Good morning"


def test_vtt_header_and_settings():
    segs = parse_vtt(read("cues.vtt"))
    assert segs[1].start == 62.0 and "align:start" not in segs[1].text


def test_stamped_txt_hours():
    segs = parse_stamped_txt("[1:02:03] a\n[1:02:10] b\n", None)
    assert segs[0].start == 3723 and segs[0].end == 3730 and segs[1].end == 3735


def test_health_thresholds():
    segs = [Segment(i * 10, i * 10 + 9, f"s{i}") for i in range(60)]
    h = health(segs, 600.0)
    assert h.ok and h.coverage >= 0.9


def test_health_detects_loop():
    segs = [Segment(i, i + 1, "thank you") for i in range(6)] + [Segment(7, 600, "x")]
    assert health(segs, 600.0).loop


def test_health_unknown_duration():
    h = health([Segment(0, 5, "a")], None)
    assert h.ok and not h.duration_known


@pytest.mark.parametrize(
    "segs, failed",
    [
        ([Segment(i * 10, i * 10 + 9, f"s{i}") for i in range(3, 57)], lambda h: h.coverage < 0.9),
        ([Segment(i * 10, i * 10 + 9, f"s{i // 4}") for i in range(60)], lambda h: h.repetition > 0.5 and not h.loop),
        ([s for i, s in enumerate(BASE) if not 24 <= i <= 36], lambda h: not h.spots_ok),
        (BASE + [Segment(600, 603, "tail")], lambda h: h.overrun),
    ],
    ids=["coverage", "repetition", "spots", "overrun"],
)
def test_health_fails_each_threshold(segs, failed):
    h = health(segs, 600.0)
    assert not h.ok and failed(h)


def test_health_empty_segments():
    assert health([], 600.0) == Health(0.0, 0.0, False, False, False, False, True, "lecture")
    assert health([], None) == Health(0.0, 0.0, False, False, False, False, False, "none")


def test_clock_seconds():
    assert clock_seconds("0:45") == 45.0
    assert clock_seconds("12:05") == 725.0
    assert clock_seconds("1:02:03") == 3723.0
    assert clock_seconds("120:00") == 7200.0
    with pytest.raises(ValueError):
        clock_seconds("1:2:3:4")


def test_clock_times_have_one_parser():
    import ast

    import tutor_any_lecture

    package = Path(tutor_any_lecture.__file__).parent

    def function_names(rel):
        tree = ast.parse((package / rel).read_text(encoding="utf-8"))
        return {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}

    assert "_seconds" not in function_names("citations.py")
    assert "_stamp_seconds" not in function_names("acquire/panopto.py")
    assert "clock_seconds" in function_names("transcript.py")


def test_health_names_its_length_basis():
    segments = [Segment(0, 5, "a")]
    assert health(segments, 600.0).length_basis == "lecture"
    assert health(segments, None).length_basis == "none"
    assert health(segments, 0.0).length_basis == "none"
    assert health(segments, 600.0, from_transcript=True).length_basis == "transcript"
    assert health([], None).length_basis == "none"


def test_variants_parse_identically():
    lf = "1\n00:00:01,500 --> 00:00:03,000\nGood morning\n"
    crlf = "\ufeff" + lf.replace("\n", "\r\n").replace(",", ".")
    vtt = "WEBVTT\n\n00:00:01.500 --> 00:00:03.000 align:start\nGood morning\n"
    assert parse_srt(lf) == parse_srt(crlf) == parse_vtt(vtt) == [Segment(1.5, 3.0, "Good morning")]


def test_vtt_inline_tags_and_cue_end():
    vtt = (
        "WEBVTT\n\n"
        "00:00:01.000 --> 00:00:03.000\n"
        "<v Ann>hi<00:00:01.500><c> there</c></v>\n\n"
        "00:00:03.000 --> 00:00:03.010\n"
        " \n\n"
        "00:00:03.010 --> 00:00:05.000 align:start position:0%\n"
        " \n"
        "a < b holds\n"
    )
    segs = parse_vtt(vtt)
    assert [s.text for s in segs] == ["hi there", "a < b holds"]
    assert segs[1].start == 3.01


def test_stamped_txt_continuation_and_last_end():
    segs = parse_stamped_txt(read("stamped.txt"), 3725.0)
    assert [s.start for s in segs] == [0.0, 7.0, 62.0, 3723.0]
    assert segs[1].text == "Today we cover discounting and why it matters"
    assert segs[1].end == 62.0 and segs[3].end == 3725.0
    assert parse_stamped_txt("no time stamps here\n", None) == []


def test_whisper_json_shapes():
    obj = json.loads(read("whisper.json"))
    segs = parse_whisper_json(obj)
    assert segs == parse_whisper_json(obj["segments"])
    assert segs[0].text == "Compound interest grows on itself." and segs[0].words[0]["word"] == " Compound"
    assert segs[1].start == 4.2 and segs[1].words is None


def test_transcript_json_round_trip(tmp_path):
    t = Transcript(
        [Segment(0.0, 1.5, "复利 grows", [{"word": "复利", "start": 0.0, "end": 0.7}]), Segment(1.5, 3.0, "fast")],
        "zh",
    )
    p = tmp_path / "transcript.json"
    p.write_text(t.to_json(), encoding="utf-8", newline="\n")
    raw = p.read_bytes()
    assert Transcript.from_json(p) == t and t.text() == "复利 grows fast"
    assert raw.endswith(b"\n") and b"\r" not in raw and "复利".encode("utf-8") in raw
    data = json.loads(raw.decode("utf-8"))
    assert list(data) == ["language", "segments"] and "words" not in data["segments"][1]


def test_primary_subtag():
    assert primary_subtag("en-orig") == "en"
    assert primary_subtag("zh-Hans") == "zh"
    assert primary_subtag("ZH_hant") == "zh"
    assert primary_subtag("ja") == "ja"
    # Bilibili marks the captions it made itself with a leading "ai-".
    assert primary_subtag("ai-zh") == "zh"
    assert primary_subtag(None) is None and primary_subtag("") is None and primary_subtag("auto") is None
    # Names that stand where a language code would and name none.
    for name in ("und", "default", "unknown", "Default", "und-orig"):
        assert primary_subtag(name) is None, name


def test_import_crlf_bom_srt_file(tmp_path):
    f = tmp_path / "crlf_bom.srt"
    f.write_bytes(CRLF_BOM_SRT)
    unit = tmp_path / "unit"
    import_transcript(f, unit, None, False)
    first = Transcript.from_json(UnitPaths(unit).transcript).segments[0]
    assert first.start == 1.5 and first.text == "Good morning"


def test_vtt_keeps_text_in_angle_brackets():
    vtt = (
        "WEBVTT\n\n00:00:01.000 --> 00:00:03.000\n"
        "if x <c and y> d then <code> stays, <v Ann>Hello <c.loud>there</c></v>\n"
    )
    assert parse_vtt(vtt) == [Segment(1.0, 3.0, "if x <c and y> d then <code> stays, Hello there")]


CROWDED = """1
00:00:01,000 --> 00:00:03,000
Hello there.
2
00:00:03,000 --> 00:00:05,000
In 2024
it was
3
00:00:05,000 --> 00:00:07,500
Bye.
"""


@pytest.mark.parametrize("text", [CROWDED, CROWDED.replace("2\n00", " \n2\n00")], ids=["none", "a space"])
def test_cues_without_blank_lines(text):
    cues = [Segment(1.0, 3.0, "Hello there."), Segment(3.0, 5.0, "In 2024 it was"), Segment(5.0, 7.5, "Bye.")]
    assert parse_srt(text) == cues
    assert parse_vtt("WEBVTT\n\n" + text.replace(",", ".")) == cues
    assert parse_vtt("WEBVTT\n" + text.replace(",", ".")) == cues


def test_an_arrow_in_a_cue_is_text():
    srt = "1\n00:00:01,000 --> 00:00:03,000\nx --> y\n7\n00:00:01 --> later\n"
    assert parse_srt(srt) == [Segment(1.0, 3.0, "x --> y 7 00:00:01 --> later")]


def test_cue_times_with_a_short_fraction_or_none():
    srt = (
        "1\n00:00:01 --> 00:00:04\nHello\n\n"
        "2\n00:00:05,5 --> 00:00:08,25\nIt earns interest.\n\n"
        "3\n0:01:09.500 --> 0:01:12\nBye.\n"
    )
    assert parse_srt(srt) == [
        Segment(1.0, 4.0, "Hello"), Segment(5.5, 8.25, "It earns interest."), Segment(69.5, 72.0, "Bye."),
    ]
    assert parse_vtt("WEBVTT\n\n00:01 --> 00:04\nHello\n") == [Segment(1.0, 4.0, "Hello")]


def test_a_cue_without_thousandths_among_others_is_a_cue_of_its_own():
    srt = (
        "1\n00:00:01,000 --> 00:00:04,000\nHello\n\n"
        "2\n00:00:05 --> 00:00:08\nIt earns interest.\n\n"
        "3\n00:00:09,000 --> 00:00:12,000\nBye.\n"
    )
    assert parse_srt(srt) == [
        Segment(1.0, 4.0, "Hello"), Segment(5.0, 8.0, "It earns interest."), Segment(9.0, 12.0, "Bye."),
    ]


def test_vtt_entities_decoded():
    vtt = "WEBVTT\n\n00:00:01.000 --> 00:00:03.000\nQ&amp;A: a &lt; b &gt; c&nbsp;d &lt;i&gt;\n"
    assert parse_vtt(vtt) == [Segment(1.0, 3.0, "Q&A: a < b > c d <i>")]


def test_stamped_last_segment_never_ends_before_start():
    assert parse_stamped_txt("[10:00] late\n", 300.0) == [Segment(600.0, 600.0, "late")]


def test_no_literal_bom_in_python_files():
    root = Path(__file__).resolve().parents[1]
    folders = (root / "src", root / "tests", root / "tools")
    files = sorted(f for folder in folders for f in folder.rglob("*.py"))
    assert files
    offenders = [str(f) for f in files if "\ufeff" in f.read_text(encoding="utf-8")]
    assert offenders == []


def test_no_private_use_characters_in_python_files():
    root = Path(__file__).resolve().parents[1]
    files = sorted(f for folder in (root / "src", root / "tests") for f in folder.rglob("*.py"))
    assert files
    private_use = re.compile("[\ue000-\uf8ff]")
    offenders = [str(f) for f in files if private_use.search(f.read_text(encoding="utf-8"))]
    assert offenders == []


def test_transcript_pickles():
    t = Transcript([Segment(0.0, 1.0, "hi", [{"word": "hi", "start": 0.0, "end": 1.0}])], "en")
    assert pickle.loads(pickle.dumps(t)) == t


def test_whisper_json_missing_times_is_value_error():
    with pytest.raises(ValueError) as exc:
        parse_whisper_json([{"start": 0, "text": "a"}])
    assert str(exc.value) == "segment 1 has no start or end time"


@pytest.mark.parametrize(
    "obj, message",
    [
        ({"segments": 5}, "expected a list of segments"),
        ([{"start": 0, "end": 1, "text": "a"}, 7], "segment 2 is not an object"),
        ([{"start": "x", "end": 1, "text": "a"}], "segment 1 has a start or end time that is not a number"),
        ([{"start": 0, "end": None, "text": "a"}], "segment 1 has no start or end time"),
        ([{"start": float("inf"), "end": 1, "text": "a"}], "segment 1 has a start or end time that is not a number"),
    ],
    ids=["segments-not-list", "item-not-object", "time-not-number", "end-null", "infinite"],
)
def test_whisper_json_malformed_is_value_error(obj, message):
    with pytest.raises(ValueError) as exc:
        parse_whisper_json(obj)
    assert str(exc.value) == message


def test_whisper_json_item_without_text_is_skipped_before_time_check():
    assert parse_whisper_json([{"start": 0}, {"start": 0, "end": 1, "text": "a"}]) == [Segment(0.0, 1.0, "a")]


def test_cue_lines_join_without_a_space_between_cjk():
    vtt = "WEBVTT\n\n00:00:01.000 --> 00:00:04.000\n<c>布朗</c>运动是一个\n随机过程，\n也叫 Wiener process\n"
    assert [s.text for s in parse_vtt(vtt)] == ["布朗运动是一个随机过程，也叫 Wiener process"]
    srt = "1\n00:00:01,000 --> 00:00:04,000\n確率過程は\nマルチンゲールです\n"
    assert [s.text for s in parse_srt(srt)] == ["確率過程はマルチンゲールです"]
    srt = "1\n00:00:01,000 --> 00:00:04,000\n확률과정은\n시간에 따라\n"
    assert [s.text for s in parse_srt(srt)] == ["확률과정은 시간에 따라"]


def test_stamped_continuation_joins_cjk():
    segments = parse_stamped_txt("[0:05] 布朗运动是一个\n随机过程\n[0:09] 下一句\n", None)
    assert [s.text for s in segments] == ["布朗运动是一个随机过程", "下一句"]


# ---- SRT cues: tags, entities and blank lines -------------------------------------

T1, T2 = "00:00:01,000 --> 00:00:04,000", "00:00:05,000 --> 00:00:08,000"


def srt_texts(srt):
    """Local helper: the texts parse_srt reads from ``srt``, in which "/" is a line end."""
    return [s.text for s in parse_srt(srt.replace("/", "\n").replace("T1", T1).replace("T2", T2))]


@pytest.mark.parametrize("payload, text", [
    ("<i>Compound interest</i> grows &amp; grows.", "Compound interest grows & grows."),
    ('{\\an8}<font color="#ffffff">It earns <b>interest</b></font>', "It earns interest"),
])
def test_srt_and_vtt_cues_are_cleaned_alike(payload, text):
    assert parse_srt(f"1\n{T1}\n{payload}\n") == [Segment(1.0, 4.0, text)]
    assert parse_vtt(f"WEBVTT\n\n{T1.replace(',', '.')}\n{payload}\n") == [Segment(1.0, 4.0, text)]


def test_srt_tags_and_entities_are_removed():
    def read_cue(payload):
        return [s.text for s in parse_srt(f"1\n{T1}\n{payload}\n")]

    for payload, text in (
        ("<i>Compound interest</i> grows &amp; grows.", "Compound interest grows & grows."),
        ('{\\an8}<font color="#ffffff">It earns <b>interest</b></font>', "It earns interest"),
        ("{\\an8\\i1}Hi", "Hi"),
        ("<I>Hi</I>", "Hi"),
        ("<FONT COLOR=red><U>Hi</U></FONT>", "Hi"),
        ("{\\a6}{\\pos(192,240)}{\\b1}Hi{\\b0}", "Hi"),
        ("&lt;i&gt;", "<i>"),
    ):
        assert read_cue(payload) == [text], payload
    for text in ("a <b and c> d", "if x < 3 and y > 2", "{\\alpha} {\\bf x}", "R&D", "AT&T", "{x} and {\\beta1}"):
        assert read_cue(text) == [text]
    assert read_cue("{\\an8}<i></i>") == []


def test_srt_blank_line_inside_a_cue_loses_no_words():
    assert srt_texts("1/T1/The rate is//not five percent//2/T2/Next.") == ["The rate is not five percent", "Next."]
    assert srt_texts("1/T1/Hello//2/T2/Next./".replace("/", "\r\r\n")) == ["Hello", "Next."]
    assert srt_texts("1//T1//Hello//2//T2//Next.//") == ["Hello", "Next."]
    assert srt_texts("1/T1/It is//5//2/T2/Next.") == ["It is 5", "Next."]
    # No blank line before the next cue's number: the rest of the first cue is still its own.
    assert srt_texts("1/T1/It is//five/2/T2/Next.") == ["It is five", "Next."]
    assert srt_texts("made by x//1/T1/Hello//2/T2/Next.") == ["Hello", "Next."]
    assert srt_texts("WEBVTT//T1/Hello//NOTE by x//T2/Next.") == ["Hello", "Next."]


@pytest.mark.parametrize("srt", [
    "cue-1/T1/Hello//cue-2/T2/Next.",
    "1./T1/Hello//2./T2/Next.",
    "ab-1/T1/Hello//ab-2/T2/Next.",
    "1/T1/Hello//2/ /T2/Next.",
    "1/T1/Hello//2/ //T2/Next.",
], ids=["cue-2", "2.", "ab-2", "a space-only line after the number", "a space-only and a blank line after it"])
def test_srt_cue_identifier_is_no_text(srt):
    assert srt_texts(srt) == ["Hello", "Next."]


def test_srt_cue_with_an_identifier_keeps_its_text_after_a_blank_line():
    srt = "cue-1/T1/The rate is//not five percent//cue-2/T2/Next."
    assert srt_texts(srt) == ["The rate is not five percent", "Next."]


def test_vtt_note_after_a_cue_stays_out():
    vtt = f"WEBVTT\n\n{T1.replace(',', '.')}\nHello\n\nNOTE by x\n"
    assert [s.text for s in parse_vtt(vtt)] == ["Hello"]
