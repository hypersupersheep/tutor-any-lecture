import subprocess
import sys

import pytest

from tutor_any_lecture.rolling import is_rolling, unroll
from tutor_any_lecture.transcript import Segment, parse_vtt

# YouTube automatic-caption shape: a single-space payload line, <c> and
# timestamp tags, 10 ms filler cues, two-line rolling cues. Built from a list
# so the single-space lines survive editors.
YT_AUTO_VTT = "\n".join([
    "WEBVTT",
    "Kind: captions",
    "Language: en",
    "",
    "00:00:00.160 --> 00:00:02.389 align:start position:0%",
    " ",
    "hello<00:00:00.480><c> and</c><00:00:00.960><c> welcome</c><00:00:01.440><c> back</c>",
    "",
    "00:00:02.389 --> 00:00:02.399 align:start position:0%",
    "hello and welcome back",
    " ",
    "",
    "00:00:02.399 --> 00:00:04.710 align:start position:0%",
    "hello and welcome back",
    "today<00:00:02.880><c> we</c><00:00:03.360><c> study</c><00:00:03.840><c> graphs</c>",
    "",
    "00:00:04.710 --> 00:00:04.720 align:start position:0%",
    "today we study graphs",
    " ",
    "",
    "00:00:04.720 --> 00:00:07.000 align:start position:0%",
    "today we study graphs",
    "first<00:00:05.200><c> the</c><00:00:05.680><c> shortest</c><00:00:06.160><c> path</c>",
    "",
    "00:00:07.000 --> 00:00:07.010 align:start position:0%",
    "first the shortest path",
    " ",
    "",
])

# Shaped like YT_AUTO_VTT, with the same times.
ZH_AUTO_VTT = "\n".join([
    "WEBVTT",
    "Kind: captions",
    "Language: zh",
    "",
    "00:00:00.160 --> 00:00:02.389 align:start position:0%",
    " ",
    "布朗<00:00:00.480><c>运动</c><00:00:00.960><c>是一个</c>",
    "",
    "00:00:02.389 --> 00:00:02.399 align:start position:0%",
    "布朗运动是一个",
    " ",
    "",
    "00:00:02.399 --> 00:00:04.710 align:start position:0%",
    "布朗运动是一个",
    "随机<00:00:03.000><c>过程</c>",
    "",
    "00:00:04.710 --> 00:00:04.720 align:start position:0%",
    "随机过程",
    " ",
    "",
    "00:00:04.720 --> 00:00:07.000 align:start position:0%",
    "随机过程",
    "我们<00:00:05.500><c>先看</c><00:00:06.000><c>定义</c>",
    "",
    "00:00:07.000 --> 00:00:07.010 align:start position:0%",
    "我们先看定义",
    " ",
    "",
])


def test_auto_rolling_captions_unrolled():
    segs = unroll(parse_vtt(YT_AUTO_VTT))
    assert [s.text for s in segs] == [
        "hello and welcome back",
        "today we study graphs",
        "first the shortest path",
    ]
    assert [s.start for s in segs] == pytest.approx([0.16, 2.399, 4.72])
    assert [s.end for s in segs] == pytest.approx([2.389, 4.71, 7.0])
    assert all("<" not in s.text for s in segs)


def test_chinese_rolling_captions_unrolled():
    segs = unroll(parse_vtt(ZH_AUTO_VTT))
    assert [s.text for s in segs] == ["布朗运动是一个", "随机过程", "我们先看定义"]
    assert [s.start for s in segs] == pytest.approx([0.16, 2.399, 4.72])
    assert [s.end for s in segs] == pytest.approx([2.389, 4.71, 7.0])
    assert all("<" not in s.text for s in segs)


def test_partial_cjk_overlap_is_trimmed():
    segs = unroll([Segment(0, 2, "我们今天讲布朗运动"), Segment(2, 4, "布朗运动是一个随机过程")])
    assert [s.text for s in segs] == ["我们今天讲布朗运动", "是一个随机过程"]


def test_one_shared_cjk_character_is_not_an_overlap():
    segs = unroll([Segment(0, 2, "这是我们要看的"), Segment(2, 4, "的确如此")])
    assert [s.text for s in segs] == ["这是我们要看的", "的确如此"]


def test_korean_rolling_captions_trim_words():
    segs = unroll([Segment(0, 2, "확률과정은 시간에"), Segment(2, 4, "시간에 따라 변한다")])
    assert [s.text for s in segs] == ["확률과정은 시간에", "따라 변한다"]


def cues(*texts):
    """Local helper: one cue of 2 s for each text."""
    return [Segment(2.0 * i, 2.0 * i + 2, text) for i, text in enumerate(texts)]


def test_is_rolling():
    assert not is_rolling(cues(*["Thank you."] * 9))
    assert not is_rolling(cues("Thank you."))
    assert not is_rolling([])
    assert is_rolling(parse_vtt(YT_AUTO_VTT))
    assert is_rolling(parse_vtt(ZH_AUTO_VTT))


def test_one_overlap_among_plain_cues_is_not_rolling():
    assert not is_rolling(cues("and so we go on", "we go on to the next slide", "a graph has edges", "the end"))


def test_the_importer_does_not_load_yt_dlp():
    code = "import sys, tutor_any_lecture.acquire.importer; sys.exit('yt_dlp' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0
