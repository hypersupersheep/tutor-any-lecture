import json

import pytest

from fixtures.make_pdf import make_pdf, make_pdf_from_streams
from tutor_any_lecture.acquire.importer import import_transcript
from tutor_any_lecture.cli import main
from tutor_any_lecture.slides import (
    Page,
    extract_pdf,
    load_pages,
    max_label,
    min_label,
    page_words,
    set_page_text,
    slide_terms,
    term_list,
    write_pages,
)
from tutor_any_lecture.source import sha256_file
from tutor_any_lecture.transcript import AcquireError
from tutor_any_lecture.unit import UnitPaths


def test_labels_from_footer(tmp_path):
    pdf = make_pdf(tmp_path, ["Compound interest\n1/3", "Discounting\n2/3", "Summary\n3/3"])
    pages = extract_pdf(pdf, tmp_path)
    assert [p.label for p in pages] == ["1", "2", "3"] and max_label(pages) == 3


def line(y, size, text):
    # local helper: one line of a page's content stream, y from the bottom
    return f"BT /F1 {size} Tf 1 0 0 1 40 {y} Tm ({text}) Tj ET"


def labels_in(tmp_path, pages):
    return [p.label for p in extract_pdf(make_pdf(tmp_path, pages), tmp_path / "unit")]


def test_numbered_titles_number_no_slides(tmp_path):
    titles = ["Problem class"]
    for k in range(1, 9):
        titles += [f"Problem {k}", f"Problem {k} solution"]
    pdf = make_pdf_from_streams(tmp_path, [f"{line(300, 32, title)}\n{line(200, 18, 'Show')}" for title in titles])
    assert [p.label for p in extract_pdf(pdf, tmp_path / "unit")] == [None] * 17


def test_a_date_or_a_fraction_numbers_no_deck(tmp_path):
    body = "Gains from trade\nA country sells what it makes best"
    assert labels_in(tmp_path / "date", [f"{body}\n12/11"] + [body] * 8) == [None] * 9
    assert labels_in(tmp_path / "fraction", [body] * 6 + [f"{body}\n3/4"] + [body] * 3) == [None] * 10
    assert labels_in(tmp_path / "chapter", [f"{body}\n3/12"] * 9) == [None] * 9


# The last lines stand at another height on each page, so no number is found by its place.
def moving(footers):
    return ["Gains\n" * (1 + n % 3) + (footer or "from trade") for n, footer in enumerate(footers)]


def test_a_footer_that_moves_still_numbers(tmp_path):
    footers = [None] + [f"{n}/9" for n in range(2, 10)]
    assert labels_in(tmp_path, moving(footers)) == [None, "2", "3", "4", "5", "6", "7", "8", "9"]


@pytest.mark.parametrize("footers, numbered", [
    (["1/4", None, "3/4", None], True), (["1/5", None, "3/5", None, None], False),  # half of the pages
    (["1/4", "2/4", "3/4", "4/4"], True), (["1/4", "2/4", "3/4", "4/5"], False),  # one total
    (["1/4", "2/4", "3/4", "5/4"], False),  # no number above it
    (["1/4", "1/4", "2/4", "2/4"], True), (["1/5", "1/5", "1/5", "2/5", "2/5"], False),  # half are different
])
def test_when_the_last_lines_number_a_deck(tmp_path, footers, numbered):
    expected = [footer and footer[0] for footer in footers] if numbered else [None] * len(footers)
    assert labels_in(tmp_path, moving(footers)) == expected


def test_no_labels_falls_back_to_count(tmp_path):
    pages = extract_pdf(make_pdf(tmp_path, ["a", "b"]), tmp_path)
    assert max_label(pages) == 2


def test_slide_terms_limit():
    assert len(slide_terms([Page(1, None, "Black-Scholes GBM martingale " * 30)], 200)) <= 200


def test_max_label_counts_unlabelled_page_by_position():
    pages = [Page(1, "1", "a\n1/2"), Page(2, "2", "b\n2/2"), Page(3, None, "Appendix")]
    assert max_label(pages) == 3
    assert max_label([]) == 0


def test_a_deck_may_count_from_zero():
    title, second = Page(1, "0", "a"), Page(2, "1", "b")
    assert (min_label([title, second]), min_label([second]), min_label([])) == (0, 1, 1)


def test_the_lowest_slide_number_is_counted_as_the_highest():
    part = [Page(n, str(40 + n), "a") for n in (1, 2, 3)]
    assert (min_label(part), max_label(part)) == (41, 43)
    assert min_label([Page(1, None, "Title"), *(Page(n, str(39 + n), "a") for n in (2, 3))]) == 1
    assert min_label([Page(1, None, "a"), Page(2, None, "b")]) == 1


def test_term_list_order_dedup_and_footer():
    page = Page(1, "1", "martingale pricing under Black-Scholes\nGBM paths, Martingale\n1/3")
    assert term_list([page]) == ["Black-Scholes", "GBM", "martingale", "pricing"]


def test_term_list_unclassed_token_does_not_block_later_spelling():
    assert term_list([Page(1, None, "gbm GBM")]) == ["GBM"]


def test_slide_terms_cut_at_term_boundary():
    page = Page(1, None, "Black-Scholes GBM martingale")
    assert slide_terms([page], 200) == "Black-Scholes, GBM, martingale"
    assert slide_terms([page], 20) == "Black-Scholes, GBM"
    assert slide_terms([page], 5) == ""
    assert slide_terms([]) == ""


def test_pages_json_roundtrip(tmp_path):
    assert load_pages(tmp_path) == []
    pages = extract_pdf(make_pdf(tmp_path, ["Compound interest\n1/2", "Summary"]), tmp_path)
    assert pages == [
        Page(1, "1", "Compound interest\n1/2", "page-001.png"), Page(2, None, "Summary", "page-002.png")]
    assert load_pages(tmp_path) == pages
    stored = json.loads(UnitPaths(tmp_path).pages.read_text(encoding="utf-8"))
    assert stored[1] == {"n": 2, "label": None, "text": "Summary", "image": "page-002.png"}


def test_pages_carry_an_optional_time(tmp_path):
    pages_json = UnitPaths(tmp_path).pages
    pages_json.parent.mkdir(parents=True)

    def store(entries):
        pages_json.write_text(json.dumps(entries) + "\n", encoding="utf-8", newline="\n")

    store([{"n": 1, "label": None, "text": "a", "time": 75}, {"n": 2, "label": None, "text": "b"}])
    pages = load_pages(tmp_path)
    assert pages == [Page(1, None, "a", time=75.0), Page(2, None, "b")]
    assert isinstance(pages[0].time, float)
    for bad, shown in ((-1, "-1"), ("1:15", "'1:15'"), (True, "True"), (float("nan"), "nan")):
        store([{"n": 1, "label": None, "text": "a", "time": bad}])
        with pytest.raises(ValueError) as exc:
            load_pages(tmp_path)
        assert str(exc.value) == (
            f"pages.json: entry 0: time must be seconds (a number from 0) or null, got {shown}"
        )


def test_source_json_written_when_absent(tmp_path):
    pdf = make_pdf(tmp_path / "课程 资料", ["Compound interest\n1/2", "Discounting\n2/2"])
    unit = tmp_path / "课程 资料" / "第1周"
    extract_pdf(pdf, unit)
    src = json.loads(UnitPaths(unit).source.read_text(encoding="utf-8"))
    assert src["kind"] == "slides-only" and src["acquisition"] == "slides"
    assert src["title"] == "slides" and src["duration"] is None and src["health"] == {}
    assert src["inputs_sha256"] == {"slides.pdf": sha256_file(pdf)}
    assert "pdfplumber" in src["tool_versions"]


def test_malformed_source_json_stops_slides_before_writing(tmp_path):
    # Task 25: slides --pdf now adds its digest to an existing source.json, so a file it
    # cannot read is an error (before Task 25 it was left untouched and not read).
    paths = UnitPaths(tmp_path / "unit")
    paths.ensure()
    sentinel = b'{"kind": "transcript"}\n'
    paths.source.write_bytes(sentinel)
    with pytest.raises(ValueError, match="source.json"):
        extract_pdf(make_pdf(tmp_path, ["a", "b"]), tmp_path / "unit")
    assert paths.source.read_bytes() == sentinel
    assert not paths.pages.exists()


def test_pdf_digest_is_added_to_an_existing_source(tmp_path):
    unit = tmp_path / "unit"
    vtt = tmp_path / "lecture.vtt"
    vtt.write_text("WEBVTT\n\n00:00:01.000 --> 00:00:04.000\nCompound interest\n", encoding="utf-8", newline="\n")
    import_transcript(vtt, unit, None, False)
    before = json.loads(UnitPaths(unit).source.read_text(encoding="utf-8"))
    pdf = make_pdf(tmp_path, ["Compound interest\n1/1"])
    extract_pdf(pdf, unit)
    after = json.loads(UnitPaths(unit).source.read_text(encoding="utf-8"))
    assert after["inputs_sha256"] == {"lecture.vtt": sha256_file(vtt), "slides.pdf": sha256_file(pdf)}
    assert {k: v for k, v in after.items() if k != "inputs_sha256"} == {
        k: v for k, v in before.items() if k != "inputs_sha256"}
    # Another deck replaces the slide-deck entry; the transcript's entry stays.
    other = tmp_path / "deck2.pdf"
    other.write_bytes(make_pdf(tmp_path / "b", ["Discounting\n1/1"]).read_bytes())
    extract_pdf(other, unit)
    after = json.loads(UnitPaths(unit).source.read_text(encoding="utf-8"))
    assert after["inputs_sha256"] == {"lecture.vtt": sha256_file(vtt), "deck2.pdf": sha256_file(other)}


def test_cli_slides_pdf(tmp_path, capsys):
    pdf = make_pdf(tmp_path, ["Compound interest\n1/3", "Discounting\n2/3", "Summary"])
    unit = tmp_path / "unit"
    assert main(["slides", "--pdf", str(pdf), "--unit", str(unit)]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "status": "ok", "pages": 3, "labelled": 2, "has_picture": [], "words_in_picture": [],
        "pictures": str(UnitPaths(unit).pages.parent), "path": str(UnitPaths(unit).pages),
    }
    assert [p.label for p in load_pages(unit)] == ["1", "2", None]


def test_cli_slides_usage(tmp_path, capsys):
    for argv in (["slides"], ["slides", "--pdf", str(tmp_path / "x.pdf")]):
        assert main(argv) == 2
        captured = capsys.readouterr()
        assert captured.out == ""
        lines = captured.err.splitlines()
        assert len(lines) == 1
        assert "slides --pdf" in lines[0] and "slides suspects" in lines[0]


def test_cli_slides_missing_pdf(tmp_path):
    unit = tmp_path / "unit"
    assert main(["slides", "--pdf", str(tmp_path / "missing.pdf"), "--unit", str(unit)]) == 1
    assert not unit.exists()


def test_not_a_pdf_is_acquire_error_and_writes_nothing(tmp_path):
    pdf = tmp_path / "notes.pdf"
    pdf.write_bytes(b"not a pdf")
    unit = tmp_path / "unit"
    with pytest.raises(AcquireError) as exc:
        extract_pdf(pdf, unit)
    assert str(exc.value) == "notes.pdf is not a readable PDF"
    assert exc.value.__cause__ is not None
    assert not unit.exists()


def test_cli_slides_not_a_pdf_exits_1(tmp_path, capsys):
    pdf = tmp_path / "notes.pdf"
    pdf.write_bytes(b"not a pdf")
    unit = tmp_path / "unit"
    assert main(["slides", "--pdf", str(pdf), "--unit", str(unit)]) == 1
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {"status": "error", "message": "notes.pdf is not a readable PDF"}
    assert captured.err == ""
    assert not unit.exists()


def test_cli_slides_errors_are_json_objects(tmp_path, capsys):
    missing = tmp_path / "missing.pdf"
    unit = tmp_path / "unit"
    assert main(["slides", "--pdf", str(missing), "--unit", str(unit)]) == 1
    captured = capsys.readouterr()
    lines = captured.out.splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0]) == {"status": "error", "message": f"PDF not found: {missing}"}
    assert captured.err == ""

    # slides suspects on a unit with no transcript.
    unit.mkdir()
    assert main(["slides", "suspects", "--unit", str(unit)]) == 1
    captured = capsys.readouterr()
    lines = captured.out.splitlines()
    assert len(lines) == 1
    out = json.loads(lines[0])
    assert out["status"] == "error" and out["message"].startswith("transcript not found: ")
    assert captured.err == ""


def test_cli_slides_pdf_with_suspects_is_usage(tmp_path, capsys):
    pdf = make_pdf(tmp_path, ["Compound interest\n1/1"])
    a = tmp_path / "A"
    b = tmp_path / "B"
    vtt = tmp_path / "lecture.vtt"
    vtt.write_text("WEBVTT\n\n00:00:01.000 --> 00:00:04.000\nCompound interes\n", encoding="utf-8", newline="\n")
    import_transcript(vtt, b, None, False)   # so that "suspects --unit B" could have run
    before = sorted(p.relative_to(b) for p in b.rglob("*"))
    assert main(["slides", "--pdf", str(pdf), "--unit", str(a), "suspects", "--unit", str(b)]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    lines = captured.err.splitlines()
    assert len(lines) == 1 and "slides --pdf" in lines[0] and "slides suspects" in lines[0]
    assert not a.exists()
    assert sorted(p.relative_to(b) for p in b.rglob("*")) == before
    assert not UnitPaths(b).suspects.exists()


def test_cjk_slide_terms_are_runs_between_punctuation():
    page = Page(1, "1", "随机微积分\n布朗运动、伊藤引理\n期权定价\n1/1")
    assert term_list([page]) == ["随机微积分", "布朗运动", "伊藤引理", "期权定价"]
    assert slide_terms([page]) == "随机微积分, 布朗运动, 伊藤引理, 期权定价"
    assert term_list([Page(1, None, "確率過程の定義\nブラック・ショールズ")]) == ["確率過程", "定義", "ブラック", "ショールズ"]
    assert term_list([Page(1, None, "확률과정 마르코프 연쇄")]) == ["확률과정", "마르코프", "연쇄"]
    # one character, sixteen characters, hiragana
    assert term_list([Page(1, None, "鞅\n布朗运动是一个连续时间的随机过程\nについて")]) == []


def test_mixed_chunks_keep_latin_rules():
    page = Page(1, None, "GBM的定义 Black-Scholes模型 martingale鞅过程")
    assert term_list([page]) == ["GBM", "Black-Scholes", "的定义", "模型", "martingale", "鞅过程"]


# ---- pages of a deck with equations -----------------------------------------------


def test_pages_json_counts_formulas(tmp_path):
    pages_json = UnitPaths(tmp_path).pages
    pages_json.parent.mkdir(parents=True)

    def store(entries):
        pages_json.write_text(json.dumps(entries) + "\n", encoding="utf-8", newline="\n")

    def stored():
        return json.loads(pages_json.read_text(encoding="utf-8"))

    first = {"n": 1, "label": None, "text": "$x$ and $y$", "image": None, "notes": "Ask", "formulas": 2}
    second = {"n": 2, "label": None, "text": "Summary", "image": None}
    third = {"n": 3, "label": None, "text": "$z$", "image": None, "formulas": 1}
    store([first, second, third])
    pages = load_pages(tmp_path)
    assert [p.formulas for p in pages] == [2, None, 1]
    write_pages(pages_json, pages)
    assert stored() == [first, second, third]
    store([{**second, "formulas": None}, {**second, "formulas": 0}])
    assert [p.formulas for p in load_pages(tmp_path)] == [None, 0]
    for bad, shown in (("2", "'2'"), (-1, "-1"), (True, "True"), (1.0, "1.0")):
        store([{**first, "formulas": bad}])
        with pytest.raises(ValueError) as caught:
            load_pages(tmp_path)
        assert str(caught.value) == (
            f"pages.json: entry 0: formulas must be a whole number or null, got {shown}"
        )

    store([first, second, third])
    text = tmp_path / "page.txt"
    text.write_text("Costs $5 and $10", encoding="utf-8", newline="\n")
    pages = set_page_text(tmp_path, 1, text, force=True)
    assert stored() == [
        {"n": 1, "label": None, "text": "Costs $5 and $10", "image": None, "notes": "Ask"}, second, third]
    assert page_words(pages[0]) == "Costs $5 and $10"


def test_pages_json_records_what_is_left_out(tmp_path):
    pages_json = UnitPaths(tmp_path).pages
    pages_json.parent.mkdir(parents=True)

    def store(entries):
        pages_json.write_text(json.dumps(entries) + "\n", encoding="utf-8", newline="\n")

    def stored():
        return json.loads(pages_json.read_text(encoding="utf-8"))

    counts = {"pictures": 2, "charts": 0, "objects": 0}
    first = {"n": 1, "label": None, "text": "Results", "image": None, "notes": "", "unread": counts}
    second = {"n": 2, "label": None, "text": "Summary", "image": None, "notes": ""}
    store([first, second])
    pages = load_pages(tmp_path)
    assert [p.unread for p in pages] == [counts, None]
    write_pages(pages_json, pages)
    assert stored() == [first, second]
    store([{**second, "unread": None}])
    assert load_pages(tmp_path)[0].unread is None
    for bad in (3, {"pictures": "2"}, {"pictures": True}, {"pictures": -1}, [1]):
        store([second, {**first, "unread": bad}])
        with pytest.raises(ValueError) as caught:
            load_pages(tmp_path)
        assert str(caught.value) == (
            f"pages.json: entry 1: unread must be an object of counts or null, got {bad!r}"
        )

    # Text given to the page later changes nothing about what the deck's text leaves out.
    store([first, second])
    text = tmp_path / "page.txt"
    text.write_text("Results of the test", encoding="utf-8", newline="\n")
    set_page_text(tmp_path, 1, text, force=True)
    assert stored() == [{**first, "text": "Results of the test"}, second]


def test_page_words_leave_formulas_out():
    text = r"Costs \$5 or \$$x$ and C:\ $y$"
    assert page_words(Page(1, None, text, formulas=2)) == "Costs $5 or $  and C:\\  "
    assert page_words(Page(1, None, text)) == text
    prices = "Costs $5 and $10"
    assert page_words(Page(1, None, prices, formulas=0)) == prices
    assert page_words(Page(1, None, r"Fee $\text{5\% of \$3}$ due", formulas=1)) == "Fee   due"
    text = r"Estimator $\text{under homoskedasticity}$ consistent"
    assert term_list([Page(1, None, text, formulas=1)]) == ["Estimator", "consistent"]
    assert term_list([Page(1, None, text)]) == ["Estimator", "homoskedasticity", "consistent"]
