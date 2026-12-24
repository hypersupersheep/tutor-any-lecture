import json

import pytest

from fixtures.make_pdf import make_pdf
from tutor_any_lecture.acquire.importer import import_transcript
from tutor_any_lecture.cli import main
from tutor_any_lecture.slides import Page, extract_pdf
from tutor_any_lecture.suspects import flag_suspects
from tutor_any_lecture.textstats import cjk_runs
from tutor_any_lecture.transcript import Segment, Transcript
from tutor_any_lecture.unit import UnitPaths

SLIDE = "A martingale has constant expectation"
VTT = "WEBVTT\n\n00:00:01.000 --> 00:00:04.000\nThe martingail property holds\n"


def spoken(*texts, language="en"):
    """A transcript with one segment per text, starting at 0, 10, 20 ... seconds."""
    return Transcript([Segment(10.0 * i, 10.0 * i + 5.0, text) for i, text in enumerate(texts)], language)


def make_unit(tmp_path):
    unit = tmp_path / "unit"
    vtt = tmp_path / "lecture.vtt"
    vtt.write_text(VTT, encoding="utf-8", newline="\n")
    import_transcript(vtt, unit, None, False)
    extract_pdf(make_pdf(tmp_path, [SLIDE + "\n1/1"]), unit)
    return unit


def test_flags_near_miss():
    transcript = Transcript([Segment(12.0, 15.0, "the martingail property holds")], "en")
    found = flag_suspects(transcript, [Page(1, None, SLIDE)], "en")
    assert len(found) == 1
    assert found[0]["times"] == [12.0]
    assert found[0]["heard"] == "martingail" and found[0]["nearest"] == "martingale"
    assert found[0]["ratio"] == pytest.approx(0.9)



def test_inflections_of_a_slide_term_are_not_suspects():
    transcript = Transcript(
        [Segment(0.0, 4.0, "the payments were includes"), Segment(5.0, 8.0, "a schedual of payment")], "en"
    )
    found = flag_suspects(transcript, [Page(1, None, "Annuity payment schedule\nincluded")], "en")
    assert [s["heard"] for s in found] == ["schedual"]


@pytest.mark.parametrize(
    "slide, texts, expected",
    [
        ("Sample size", ["a simple idea"], [("simple", "Sample")]),
        ("Sample size", ["a simple idea", "THE SAMPLE"], []),
        ("Sample size", ["a simple idea", "draw two samples"], []),
        ("Sample size", ["draw a sample", "a simple idea"], []),
        ("Black-Scholes", ["the blackscholes price", "a black box"], [("blackscholes", "Black-Scholes")]),
        ("Black-Scholes", ["the blackscholes price", "Black wrote it", "with Scholes"], []),
        ("Die Erwartung", ["zwei Erwartungen"], [("Erwartungen", "Erwartung")]),
        ("Die Erwartung", ["zwei Erwartungen", "eine Erwartung"], []),
        ("The Poincaré inequality", ["Poincarre said"], [("Poincarre", "Poincaré")]),
        ("The Poincaré inequality", ["Poincarre said", "by Poincare"], []),
        # The nearest term is heard; the next one (Rodrik, 0.857) is not tried.
        ("Rodrik Roderic", ["Roderick said"], [("Roderick", "Roderic")]),
        ("Rodrik Roderic", ["Roderick said", "Roderic wrote"], []),
    ],
)
def test_a_term_the_transcript_also_has_raises_no_suspect(slide, texts, expected):
    found = flag_suspects(spoken(*texts), [Page(1, None, slide)], "en")
    assert [(s["heard"], s["nearest"]) for s in found] == expected


def test_a_derived_form_does_not_make_the_term_heard():
    found = flag_suspects(spoken("estimating it", "the estimatian"), [Page(1, None, "estimation error")], "en")
    assert [(s["heard"], s["nearest"]) for s in found] == [("estimatian", "estimation")]


@pytest.mark.parametrize(
    "word, term",
    [
        ("certainly", "certain"),
        ("theoretically", "theoretical"),
        ("actually", "actual"),
        ("possibly", "possible"),
        ("systematically", "systematic"),
        ("justifiable", "justified"),
        ("informing", "information"),
        ("estimating", "estimation"),
    ],
)
def test_derived_forms_of_the_nearest_term_are_not_suspects(word, term):
    assert flag_suspects(spoken(word), [Page(1, None, term)], "en") == []


@pytest.mark.parametrize(
    "word, term, ratio",
    [
        ("Roderick", "Rodrik", 0.857),
        ("covariant", "covariance", 0.842),
        ("mission", "missing", 0.857),
        ("since", "science", 0.833),
        ("independent", "independence", 0.87),
    ],
)
def test_words_that_only_look_alike_stay_suspects(word, term, ratio):
    found = flag_suspects(spoken(word), [Page(1, None, term)], "en")
    assert [(s["heard"], s["nearest"], s["ratio"]) for s in found] == [(word, term, ratio)]


def test_only_the_nearest_term_decides_a_derived_form():
    # "certainly" is a derived form of "certain", but "certainty" is nearer.
    found = flag_suspects(spoken("certainly"), [Page(1, None, "certain certainty")], "en")
    assert [(s["heard"], s["nearest"], s["ratio"]) for s in found] == [("certainly", "certainty", 0.889)]


def test_no_slide_terms_no_suspects():
    transcript = Transcript([Segment(0.0, 2.0, "the martingail property")], None)
    assert flag_suspects(transcript, [Page(1, None, "a b c")], "") == []
    assert flag_suspects(transcript, [], "") == []


def test_ignores_diacritics_only():
    transcript = Transcript([Segment(0.0, 4.0, "by the Poincare inequality we get a bound")], "en")
    assert flag_suspects(transcript, [Page(1, None, "The Poincaré inequality")], "en") == []


def test_one_entry_per_pair():
    transcript = spoken("The Martingail and the martingail", *["martingail again"] * 6)
    found = flag_suspects(transcript, [Page(1, None, SLIDE)], "en")
    assert found == [{"heard": "Martingail", "nearest": "martingale", "ratio": 0.9, "count": 7,
                      "times": [0.0, 10.0, 20.0, 30.0, 40.0]}]
    assert list(found[0]) == ["heard", "nearest", "ratio", "count", "times"]


def test_entries_come_in_the_order_of_their_first_time():
    transcript = Transcript(
        [
            Segment(40.0, 44.0, "the varience"),
            Segment(5.0, 9.0, "a martingail and the varience"),
            Segment(20.0, 24.0, "Varience and martingail"),
        ],
        "en",
    )
    found = flag_suspects(transcript, [Page(1, None, "A martingale and its variance")], "en")
    assert [(s["heard"], s["count"], s["times"]) for s in found] == [
        ("martingail", 2, [5.0, 20.0]), ("varience", 3, [5.0, 20.0, 40.0])]
    assert [segment.start for segment in transcript.segments] == [40.0, 5.0, 20.0]


def test_transcript_unchanged(tmp_path):
    unit = make_unit(tmp_path)
    paths = UnitPaths(unit)
    before = paths.transcript.read_bytes()
    assert main(["slides", "suspects", "--unit", str(unit)]) == 0
    assert paths.transcript.read_bytes() == before
    found = json.loads(paths.suspects.read_text(encoding="utf-8"))
    assert [(s["times"], s["heard"], s["nearest"]) for s in found] == [([1.0], "martingail", "martingale")]


def test_cli_suspects_counts_pairs(tmp_path, capsys):
    unit = tmp_path / "unit"
    vtt = tmp_path / "lecture.vtt"
    vtt.write_text(
        "WEBVTT\n\n00:00:01.000 --> 00:00:04.000\nThe martingail property holds\n"
        "\n00:00:05.000 --> 00:00:08.000\nSo a martingail is fair\n"
        "\n00:00:09.000 --> 00:00:12.000\nWe stop the martingail\n",
        encoding="utf-8", newline="\n",
    )
    import_transcript(vtt, unit, None, False)
    extract_pdf(make_pdf(tmp_path, [SLIDE + "\n1/1"]), unit)
    paths = UnitPaths(unit)
    before = paths.transcript.read_bytes()
    capsys.readouterr()
    assert main(["slides", "suspects", "--unit", str(unit)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "ok" and out["suspects"] == 1
    (entry,) = json.loads(paths.suspects.read_text(encoding="utf-8"))
    assert entry["count"] == 3 and entry["times"] == [1.0, 5.0, 9.0]
    assert paths.transcript.read_bytes() == before


def test_cli_suspects_needs_transcript(tmp_path):
    assert main(["slides", "suspects", "--unit", str(tmp_path)]) == 1
    assert not UnitPaths(tmp_path).suspects.exists()


def test_cjk_punctuation_ends_a_run():
    assert cjk_runs("ブラック・ショールズ") == [("ブラック", "katakana"), ("ショールズ", "katakana")]
    assert cjk_runs("ブラック゠ショールズ") == [("ブラック", "katakana"), ("ショールズ", "katakana")]


ZH_PAGE = Page(1, "1", "随机微积分\n布朗运动、伊藤引理\n期权定价\n1/1")
ZH_SEGMENTS = [(10.0, 14.0, "今天讲布朗运动和伊藤引理"), (95.0, 100.0, "然后用它们来推导弃权定价的公式")]
ZH_SUSPECT = {"heard": "弃权定价", "nearest": "期权定价", "ratio": 0.75, "count": 1, "times": [95.0]}


def test_chinese_mishearing_is_flagged():
    # 期权 (option) and 弃权 (abstain) are both read qiquan; the slide says option pricing.
    transcript = Transcript([Segment(*s) for s in ZH_SEGMENTS], "zh")
    assert flag_suspects(transcript, [ZH_PAGE], "zh") == [ZH_SUSPECT]


def test_japanese_and_korean_mishearings_are_flagged():
    # 確率 and 確立 are both read kakuritsu.
    ja = Transcript([Segment(3.0, 6.0, "確立過程を定義します")], "ja")
    assert flag_suspects(ja, [Page(1, None, "確率過程の定義")], "ja") == [
        {"heard": "確立過程", "nearest": "確率過程", "ratio": 0.75, "count": 1, "times": [3.0]}]
    ko = Transcript([Segment(7.0, 9.0, "확율과정은 시간에 따라 변한다")], "ko")
    assert flag_suspects(ko, [Page(1, None, "확률과정")], "ko") == [
        {"heard": "확율과정", "nearest": "확률과정", "ratio": 0.75, "count": 1, "times": [7.0]}]


def test_cjk_terms_said_right_are_not_suspects():
    transcript = Transcript([Segment(0.0, 5.0, "我们讲布朗运动，然后讲伊藤引理和期权定价")], "zh")
    assert flag_suspects(transcript, [ZH_PAGE], "zh") == []


def test_a_cjk_term_the_transcript_also_has_stays_a_suspect():
    transcript = Transcript(
        [
            Segment(10.0, 14.0, "期权定价的公式"),
            Segment(95.0, 100.0, "推导弃权定价的公式"),
            Segment(120.0, 124.0, "弃权定价"),
        ],
        "zh",
    )
    assert flag_suspects(transcript, [ZH_PAGE], "zh") == [
        {"heard": "弃权定价", "nearest": "期权定价", "ratio": 0.75, "count": 2, "times": [95.0, 120.0]}]


def test_words_in_letters_in_a_chinese_lecture_follow_the_latin_rules():
    # The script of the run decides, not the language: blackscholes is dropped because Black
    # and Scholes are heard, certainly because it is a derived form of certain.
    transcript = spoken("我们用 blackscholes 公式", "Black 和 Scholes, certainly", "弃权定价", language="zh")
    assert flag_suspects(transcript, [Page(1, None, "Black-Scholes certain 期权定价")], "zh") == [
        {"heard": "弃权定价", "nearest": "期权定价", "ratio": 0.75, "count": 1, "times": [20.0]}]


def test_short_cjk_terms_are_never_compared():
    transcript = Transcript([Segment(0.0, 3.0, "方叉和期望")], "zh")
    assert flag_suspects(transcript, [Page(1, None, "方差 期望")], "zh") == []


def test_cli_suspects_on_a_chinese_deck(tmp_path, capsys):
    unit = tmp_path / "课程 资料" / "第1周"
    vtt = tmp_path / "讲座.vtt"
    vtt.write_text(
        "WEBVTT\n\n00:00:10.000 --> 00:00:14.000\n" + ZH_SEGMENTS[0][2]
        + "\n\n00:01:35.000 --> 00:01:40.000\n" + ZH_SEGMENTS[1][2] + "\n",
        encoding="utf-8", newline="\n",
    )
    import_transcript(vtt, unit, None, False)
    paths = UnitPaths(unit)
    paths.pages.parent.mkdir(parents=True, exist_ok=True)
    pages = [{"n": ZH_PAGE.n, "label": ZH_PAGE.label, "text": ZH_PAGE.text, "image": None}]
    paths.pages.write_text(json.dumps(pages, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    before = paths.transcript.read_bytes()
    capsys.readouterr()
    assert main(["slides", "suspects", "--unit", str(unit)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "ok" and out["suspects"] == 1
    assert json.loads(paths.suspects.read_text(encoding="utf-8")) == [ZH_SUSPECT]
    assert paths.transcript.read_bytes() == before


def test_formulas_are_not_slide_terms():
    text = r"Estimator $\text{under homoskedasticity}$ consistent"
    transcript = Transcript([Segment(0.0, 4.0, "the homoskedastisity holds")], "en")
    assert flag_suspects(transcript, [Page(1, None, text, formulas=1)], "en") == []
    assert [s["heard"] for s in flag_suspects(transcript, [Page(1, None, text)], "en")] == ["homoskedastisity"]
    # the words of a formula do not count as slide text either
    heard = Transcript([Segment(0.0, 4.0, "a consistant estimate")], "en")
    page = Page(1, None, r"consistent $\text{consistant}$", formulas=1)
    assert [s["heard"] for s in flag_suspects(heard, [page], "en")] == ["consistant"]


@pytest.mark.parametrize("slide, said, found", [
    ("AP", "a map of it", []), ("AP and SD", "a map, and sad", []), ("SUP", "the soup", [("soup", "SUP")]),
    ("AP SUP", "a map of soup", [("soup", "SUP")]),
])
def test_a_term_of_one_or_two_letters_flags_nothing(slide, said, found):
    assert [(s["heard"], s["nearest"]) for s in flag_suspects(spoken(said), [Page(1, None, slide)], "en")] == found
