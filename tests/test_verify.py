import json
import re
import shutil

import pytest
from conftest import fx
from tutor_any_lecture.citations import NO_SLIDES, link_unit
from tutor_any_lecture.cli import main
from tutor_any_lecture.unit import UnitPaths
from tutor_any_lecture.notecheck import cited_quote_contexts, cut_note, measure_note
from tutor_any_lecture.verify import format_measures, run_verify

CHECK_NAMES = ["citations", "coverage", "terms", "numbers", "structure",
               "items", "cards", "map", "banned_phrases"]


# ---------------------------------------------------------------- local helpers


def copy_fixture(name, tmp_path):
    """A copy of a fixture unit; tests never run verify on the committed folders."""
    dst = tmp_path / name
    shutil.copytree(fx("units", name), dst)
    return dst


def _read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def drop_duration(u):
    paths = UnitPaths(u)
    plan = _read_json(paths.plan)
    plan["duration_s"] = None
    _write_json(paths.plan, plan)
    source = _read_json(paths.source)
    source["duration"] = None
    _write_json(paths.source, source)


def append_to_note(u, text):
    path = UnitPaths(u).explanation
    path.write_text(path.read_text(encoding="utf-8") + text, encoding="utf-8", newline="\n")


def set_outputs(u, outputs):
    path = UnitPaths(u).plan
    plan = _read_json(path)
    plan["outputs"] = outputs
    _write_json(path, plan)


def entry(r, name):
    return next(c for c in r["checks"] if c["name"] == name)


def terms_not_found(r):
    """The terms that the check ``terms`` names, without the words around them."""
    found = [re.fullmatch(r'not in the transcript or slides: (.+?) \(".*"\)', d) for d in entry(r, "terms")["details"]]
    assert all(found)
    return [m[1] for m in found]


# ---------------------------------------------------------------- tests


def test_ok_unit_passes(tmp_path):
    r = run_verify(copy_fixture("ok", tmp_path))
    assert r["overall"] == "PASS" and r["report"] == "Automated checks passed; not visually reviewed."


def test_bad_unit_fails_named_checks(tmp_path):
    r = run_verify(copy_fixture("bad", tmp_path))
    assert r["overall"] == "FAIL"
    assert {"citations", "coverage", "items"} <= {c["name"] for c in r["checks"] if c["status"] == "FAIL"}
    assert r["report"] == "Automated checks failed."


def test_cli_exit_codes(tmp_path):
    assert main(["verify", "--unit", str(copy_fixture("bad", tmp_path))]) == 1


def test_cli_json_and_pass_exit(tmp_path, capsys):
    code = main(["verify", "--unit", str(copy_fixture("ok", tmp_path)), "--json"])
    out = capsys.readouterr().out
    assert code == 0
    assert out.endswith("\n") and out.count("\n") == 1
    r = json.loads(out)
    assert r["overall"] == "PASS" and [c["name"] for c in r["checks"]] == CHECK_NAMES


def test_unknown_duration_degrades(tmp_path):
    u = copy_fixture("ok", tmp_path)
    drop_duration(u)
    r = run_verify(u)
    assert r["overall"] == "PASS"
    assert entry(r, "citations") == {"name": "citations", "status": "PASS", "details": []}
    assert entry(r, "structure") == {"name": "structure", "status": "WARN", "details": [
        "duration: the lecture's length was read off the end of the transcript (2:58); "
        "the per-minute values are close, not exact"]}


def empty_transcript(u):
    """Local helper: a transcript.json without a segment."""
    path = UnitPaths(u).transcript
    _write_json(path, {**_read_json(path), "segments": []})


def test_times_are_checked_against_the_end_of_the_transcript(tmp_path):
    u = copy_fixture("ok", tmp_path)
    drop_duration(u)
    append_to_note(u, "\n\nThe lecture ends there (3:00).\n")
    assert entry(run_verify(u), "citations")["status"] == "PASS"
    append_to_note(u, "\n\nThe lecture went on (15:00).\n")
    assert entry(run_verify(u), "citations") == {
        "name": "citations", "status": "FAIL", "details": ["15:00 > duration 2:58"]}


def test_the_greatest_end_is_the_length_and_loses_no_second(tmp_path):
    u = copy_fixture("ok", tmp_path)
    drop_duration(u)
    # 492 / 60 * 60 is just below 492; the last segment of the file is not the one that ends last.
    assert int(492 / 60 * 60) == 491
    add_segment(u, 480, 492, "That is the end of the lecture.")
    add_segment(u, 470, 480, "One more word.")
    paths = [UnitPaths(u).plan, UnitPaths(u).source]
    before = [path.read_bytes() for path in paths]
    r = run_verify(u)
    assert any("(8:12)" in d for d in entry(r, "structure")["details"] if d.startswith("duration: "))
    assert [path.read_bytes() for path in paths] == before


def test_no_length_at_all(tmp_path):
    u = copy_fixture("ok", tmp_path)
    drop_duration(u)
    empty_transcript(u)
    r = run_verify(u)
    assert "duration unknown: time citations not range-checked" in entry(r, "citations")["details"]
    assert "duration: duration unknown: per-minute checks skipped" in entry(r, "structure")["details"]
    add_segment(u, 0, 0, "A stamp without a length.")
    assert "duration: duration unknown: per-minute checks skipped" in entry(run_verify(u), "structure")["details"]


def test_slides_only_unit_passes(tmp_path):
    r = run_verify(copy_fixture("slides_only", tmp_path))
    assert r["overall"] == "PASS"


def test_slides_only_time_citation_fails(tmp_path):
    u = copy_fixture("slides_only", tmp_path)
    append_to_note(u, "\n\nThe balance is updated once a month (0:30).\n")
    assert entry(run_verify(u), "citations")["status"] == "FAIL"


def test_code_is_not_a_citation(tmp_path):
    u = copy_fixture("slides_only", tmp_path)
    append_to_note(u, "\n\nCall `rev(1:20)` to reverse a vector.\n\n```r\ntotal <- sum(1:10)\n```\n")
    assert entry(run_verify(u), "citations")["status"] == "PASS"


def test_missing_transcript_fails(tmp_path):
    u = copy_fixture("ok", tmp_path)
    UnitPaths(u).transcript.unlink()
    c = entry(run_verify(u), "citations")
    assert c["status"] == "FAIL" and "sources/transcript.json missing" in c["details"]


def test_nine_checks_in_order(tmp_path):
    u = copy_fixture("bad", tmp_path)
    r = run_verify(u)
    assert [c["name"] for c in r["checks"]] == CHECK_NAMES
    assert r["warnings"] == sum(c["status"] == "WARN" for c in r["checks"])
    assert json.loads(UnitPaths(u).verify.read_text(encoding="utf-8")) == r


def test_structure_folds_sub_results(tmp_path):
    u = copy_fixture("ok", tmp_path)
    append_to_note(u, "\n\n#### Too deep\n\nA short paragraph (slide 1).\n")
    c = entry(run_verify(u), "structure")
    assert c["status"] == "FAIL" and any(d.startswith("h4: ") for d in c["details"])


def test_outputs_skip_checks(tmp_path):
    u = copy_fixture("ok", tmp_path)
    set_outputs(u, ["explanation"])
    paths = UnitPaths(u)
    for f in (paths.items, paths.assignment, paths.cards_json, paths.map):
        f.unlink()
    r = run_verify(u)
    assert r["overall"] == "PASS"
    for name in ("items", "cards", "map"):
        assert entry(r, name) == {"name": name, "status": "PASS", "details": ["skipped: not in plan.outputs"]}


def test_listed_output_missing_file_fails(tmp_path):
    u = copy_fixture("ok", tmp_path)
    paths = UnitPaths(u)
    for f in (paths.items, paths.cards_json, paths.map):
        f.unlink()
    r = run_verify(u)
    assert {"items", "cards", "map"} <= {c["name"] for c in r["checks"] if c["status"] == "FAIL"}


def test_inline_math_is_not_currency(tmp_path):
    u = copy_fixture("ok", tmp_path)
    before = entry(run_verify(u), "numbers")
    append_to_note(u, "\n\nThe count doubles at each step, $2^n$ in total (slide 1).\n")
    assert entry(run_verify(u), "numbers") == before


def test_terms_numbers_and_banned_phrases_warn(tmp_path):
    u = copy_fixture("ok", tmp_path)
    append_to_note(u, "\n\nIn practice the Monte Carlo run took 3 days, a tapestry of GBM output (slide 1).\n")
    r = run_verify(u)
    assert r["overall"] == "PASS"
    assert entry(r, "terms") == {"name": "terms", "status": "WARN", "details": [
        'not in the transcript or slides: Monte Carlo ("In practice the Monte Carlo run took 3 days, a tapestry …")',
        'not in the transcript or slides: GBM ("… took 3 days, a tapestry of GBM output (slide 1).")']}
    assert entry(r, "numbers") == {"name": "numbers", "status": "WARN", "details": [
        "in the note, not in the sources: 3 days"]}
    assert entry(r, "banned_phrases") == {"name": "banned_phrases", "status": "WARN", "details": [
        "banned phrase: tapestry"]}


def test_malformed_files_fail_their_checks(tmp_path):
    u = copy_fixture("ok", tmp_path)
    paths = UnitPaths(u)
    paths.map.write_text("{", encoding="utf-8", newline="\n")
    paths.cards_json.write_text('{"id": "card-1"}\n', encoding="utf-8", newline="\n")
    paths.assignment.write_text("not json\n", encoding="utf-8", newline="\n")
    r = run_verify(u)
    for name, file_name in (("items", "assignment.json"), ("cards", "cards.json"), ("map", "map.json")):
        c = entry(r, name)
        assert c["status"] == "FAIL" and len(c["details"]) == 1 and c["details"][0].startswith(file_name + ": ")


def test_cli_table_ends_with_report(tmp_path, capsys):
    code = main(["verify", "--unit", str(copy_fixture("bad", tmp_path))])
    lines = capsys.readouterr().out.splitlines()
    assert code == 1
    assert lines[0] == "FAIL  citations" and "      slide 9 > 3" in lines
    assert lines[-1] == "Automated checks failed."



def five_slide_unit(tmp_path, not_covered):
    """Local helper: the ok unit with slides 4 and 5 added and this not-covered line."""
    u = copy_fixture("ok", tmp_path)
    pages_path = UnitPaths(u).pages
    pages = _read_json(pages_path)
    pages += [{"n": n, "label": str(n), "text": f"Extra slide {n}", "image": None} for n in (4, 5)]
    _write_json(pages_path, pages)
    path = UnitPaths(u).explanation
    md = path.read_text(encoding="utf-8")
    assert "- slide 3\n" in md
    path.write_text(md.replace("- slide 3\n", not_covered), encoding="utf-8", newline="\n")
    return u


def test_not_covered_accepts_ranges(tmp_path):
    assert entry(run_verify(five_slide_unit(tmp_path / "a", "- slides 3–5\n")), "coverage") == {
        "name": "coverage", "status": "PASS", "details": []}
    assert entry(run_verify(five_slide_unit(tmp_path / "b", "- slide 3, slides 4-5\n")), "coverage")[
        "status"] == "PASS"
    assert entry(run_verify(five_slide_unit(tmp_path / "c", "")), "coverage") == {
        "name": "coverage", "status": "FAIL", "details": [
            f"slide {n} is neither cited nor listed in the not-covered section" for n in (3, 4, 5)]}



def test_pages_that_share_a_number(tmp_path):
    def unit(name, note):
        # A deck that builds slide 2 in two steps: four pages with the numbers 1, 2, 2, 3.
        u = copy_fixture("ok", tmp_path / name)
        pages_path = UnitPaths(u).pages
        first, second, third = _read_json(pages_path)
        step = {**second, "text": "Compounding frequency\nMonthly beats yearly in the long run"}
        pages = [{**page, "n": n} for n, page in enumerate([first, second, step, third], start=1)]
        assert [page["label"] for page in pages] == ["1", "2", "2", "3"]
        _write_json(pages_path, pages)
        path = UnitPaths(u).explanation
        path.write_text(note(path.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
        return run_verify(u)

    for k, words in enumerate(("APR versus effective annual rate", "Monthly beats yearly in the long run")):
        r = unit(f"quoted-{k}", lambda md: md + f'\n\nThe slide says "{words}" (slide 2).\n')
        assert quote_source_details(r) == []
        assert entry(r, "citations") == {"name": "citations", "status": "PASS", "details": []}
        assert entry(r, "coverage") == {"name": "coverage", "status": "PASS", "details": []}
    r = unit("uncited", lambda md: md.replace("(slide 2, 2:40)", "(2:40)"))
    assert entry(r, "coverage")["details"] == ["slide 2 is neither cited nor listed in the not-covered section"]


def test_coverage_expands_slide_ranges(tmp_path):
    def unit(name, extra):
        u = copy_fixture("ok", tmp_path / name)
        path = UnitPaths(u).explanation
        md = path.read_text(encoding="utf-8").replace("- slide 3\n", "")
        path.write_text(md + extra, encoding="utf-8", newline="\n")
        return u

    assert entry(run_verify(unit("bare", "")), "coverage")["details"] == [
        "slide 3 is neither cited nor listed in the not-covered section"]
    cited = unit("cited", "\nThe limit case is continuous compounding (slides 2–3).\n")
    assert entry(run_verify(cited), "coverage") == {"name": "coverage", "status": "PASS", "details": []}


def test_escaped_dollar_is_currency(tmp_path):
    u = copy_fixture("ok", tmp_path)
    # Unescaped, "$5 a month, or $" would read as inline math and vanish.
    append_to_note(u, "\n\nThe fee is \\$5 a month, or \\$x for the year (slide 1).\n")
    assert "in the note, not in the sources: $5" in entry(run_verify(u), "numbers")["details"]


# ---------------------------------------------------------------- quote_source (Task 23)


def quote_source_details(r):
    """Local helper: the quote_source details folded into the citations entry, prefix removed."""
    return [d[len("quote_source: "):] for d in entry(r, "citations")["details"] if d.startswith("quote_source: ")]


def add_segment(u, start, end, text):
    """Local helper: append one segment to the unit's transcript.json."""
    path = UnitPaths(u).transcript
    data = _read_json(path)
    data["segments"].append({"start": start, "end": end, "text": text})
    _write_json(path, data)


def test_invented_blockquote_fails_quote_source(tmp_path):
    u = copy_fixture("ok", tmp_path)
    append_to_note(u, "\n\n> The bank pays a bonus rate to every customer who never withdraws. (slide 1, 1:15)\n")
    c = entry(run_verify(u), "citations")
    assert c["status"] == "FAIL"
    assert quote_source_details(run_verify(u)) == [
        "quote 'The bank pays a bonus rate to every cust…' cited (slide 1, 1:15) "
        "is not in the transcript or the slides"
    ]


def test_invented_inline_quote_fails_quote_source(tmp_path):
    u = copy_fixture("ok", tmp_path)
    append_to_note(u, '\n\nThe lecturer warned that "banks always round the rate down" (slide 2, 2:40).\n')
    r = run_verify(u)
    assert entry(r, "citations")["status"] == "FAIL"
    assert quote_source_details(r) == [
        "quote 'banks always round the rate down' cited (slide 2, 2:40) is not in the transcript or the slides"
    ]


FEES = "the fees are taken before any interest is paid"


@pytest.mark.parametrize("text, details", [
    (f'It says "{FEES}" (0:42). It goes on (2:40).', ["is not at (0:42); found at 2:30"]),
    (f'It goes on (2:40). It says "{FEES}" (0:42).', ["is not at (0:42); found at 2:30"]),
    (f'It goes on (2:40). It says "{FEES}".', []),
    (f'It says "{FEES}" (2:40). It goes on (0:42).', []),
    (f'- one: "{FEES}"\n- two (2:40)', []),
    (f'The words of both sides (2:40):\n\n| a | b |\n|---|---|\n| 1 | "{FEES}" |\n\nThey differ (0:12).', []),
    (f'The words of both sides (0:42):\n\n| a | b |\n|---|---|\n| 1 | "{FEES}" |\n\nThey differ (0:12).',
     ["is not at (0:42), (0:12); found at 2:30"]),
    (f"It says (0:42):\n\n> {FEES}\n\nSo it is (2:40).", []),
    (f"> {FEES} (0:42)\n\nSo it is (2:40).", ["is not at (0:42); found at 2:30"]),
])
def test_a_quotation_is_held_against_its_own_citation(tmp_path, text, details):
    u = copy_fixture("ok", tmp_path)
    add_segment(u, 150, 155, f"And {FEES}.")
    append_to_note(u, f"\n\n{text}\n")
    r = run_verify(u)
    assert quote_source_details(r) == [f"quote '{FEES[:40]}…' {detail}" for detail in details]
    assert entry(r, "citations")["status"] == ("WARN" if details else "PASS")


def test_a_page_named_once_in_a_section(tmp_path):
    words = "Simple: interest on the deposit only"
    later = f'\n\nThe page says "{words}" (2:40).\n'

    def result(name, text):
        u = copy_fixture("ok", tmp_path / name)
        append_to_note(u, text)
        return quote_source_details(run_verify(u))

    assert result("same", "\n\nInterest grows (slide 1, 0:42)." + later) == []
    assert result("line", "\n\n## Rates\n\n*(slide 1, 0:42)*" + later) == []
    assert result("new", "\n\nInterest grows (slide 1, 0:42).\n\n## Rates" + later) == [
        f"quote '{words}' is not at (2:40); found on slide 1"]
    # Only the page named last, and only before the quotation; the places looked at are shown.
    assert result("last", "\n\nIt grows (slide 1). It stops (slide 2, 0:42)." + later) == [
        f"quote '{words}' is not at (2:40), (slide 2); found on slide 1"]
    assert result("after", later + "\nInterest grows (slide 1, 0:42).\n") == [
        f"quote '{words}' is not at (2:40); found on slide 1"]


def errata(place, words, before=""):
    """Local helper: an errata section with one row, each line after ``before``."""
    rows = ["| Place | As given | Should be |", "|---|---|---|", f"| {place} | {words} | the loan effect |"]
    return "\n\n" + "\n".join(["<!-- tal:errata -->", *(before + row for row in rows), "<!-- /tal:errata -->"]) + "\n"


@pytest.mark.parametrize("place, words, detail", [
    ("3:30", "the loaning effect", None),
    ("3:32", "the loaning effect", None),
    ("3:28", "the loaning effect", None),
    ("3:20–3:40", "the loaning effect", None),
    ("[3:30](https://www.youtube.com/watch?v=x&t=210s)", "the loaning effect", None),
    ("3:30", "The Loaning Effect!", None),
    ("3:30", "“the loaning effect”", None),
    ("3:30", "the … effect", None),
    ("3:30", "… the loaning effect", None),
    ("3:30", "[so] the loaning [e]ffect", None),
    ("slide 2", "says loaning", None),
    ("slide 2, 9:00", "says loaning", None),
    ("the title", "says loaning", None),
    ("3:30", "", None),
    ("3:33", "the loaning effect", "errata 3:33: 'the loaning effect' stands at 3:30"),
    ("3:27", "the loaning effect", "errata 3:27: 'the loaning effect' stands at 3:30"),
    ("9:00", "… the loaning effect", "errata 9:00: 'the loaning effect' stands at 3:30"),
    ("3:30", "says loaning", "errata 3:30: 'says loaning' is not in the transcript: copy the words as it has them"),
    ("3:30", "loan", "errata 3:30: 'loan' is not in the transcript: copy the words as it has them"),
])
def test_errata_times(tmp_path, place, words, detail):
    for before in ("", "> "):
        u = stretch_unit(tmp_path / f"unit{len(before)}", [(180, 210), (540, 600)])
        add_segment(u, 210.6, 240, "here is the loaning effect again")
        append_to_note(u, errata(place, words, before))
        r = entry(run_verify(u), "citations")
        assert r["details"] == ([] if detail is None else [f"errata_time: {detail}"])
        assert r["status"] == ("PASS" if detail is None else "WARN")


@pytest.mark.parametrize("sample", ["en", "zh"])
def test_errata_times_leave_out_what_the_board_shows(tmp_path, sample):
    from tutor_any_lecture.selftest import run_selftest

    u = tmp_path / "sample"
    assert run_selftest(u, sample=sample)["ok"] is True
    note = UnitPaths(u).explanation
    text = note.read_text(encoding="utf-8")
    details = {}
    for place in ("board 12:40", "Board, 12:40", "12:40", "boards 12:40", "aboard 12:40"):
        at = text.index("|---|---|---|\n", text.index("<!-- tal:errata -->")) + len("|---|---|---|\n")
        row = f"| {place} | hard work pays | hard work counts |\n"
        note.write_text(text[:at] + row + text[at:], encoding="utf-8", newline="\n")
        details[place] = [d for d in entry(run_verify(u), "citations")["details"] if d.startswith("errata_time")]
    said = "is not in the transcript: copy the words as it has them"
    assert details == {
        "board 12:40": [], "Board, 12:40": [], "boards 12:40": [],
        "12:40": [f"errata_time: errata 12:40: 'hard work pays' {said}"],
        "aboard 12:40": [f"errata_time: errata aboard 12:40: 'hard work pays' {said}"],
    }


def test_errata_times_come_after_the_links(tmp_path):
    u = copy_fixture("ok", tmp_path)
    set_source(u, "url", YT)
    append_to_note(u, errata("0:42", "says loaning"))
    assert [d.partition(":")[0] for d in entry(run_verify(u), "citations")["details"]] == ["time_links", "errata_time"]
    UnitPaths(u).transcript.unlink()
    assert "errata_time" not in " ".join(entry(run_verify(u), "citations")["details"])


@pytest.mark.parametrize("text", [
    '\n\n- The lecturer warned that "banks always round the rate down" (slide 2, 2:40).\n',
    '\n\n> [!WARNING] Rounding\n> The lecturer warned that "banks always round the rate down".\n'
    "> (slide 2, 2:40)\n",
    "\n\n| Claim | Where |\n|---|---|\n"
    '| "banks always round the rate down" | (slide 2, 2:40) |\n',
], ids=["bullet", "callout", "table"])
def test_invented_inline_quote_outside_paragraphs_fails_quote_source(tmp_path, text):
    u = copy_fixture("ok", tmp_path)
    append_to_note(u, text)
    r = run_verify(u)
    assert entry(r, "citations")["status"] == "FAIL"
    assert quote_source_details(r) == [
        "quote 'banks always round the rate down' cited (slide 2, 2:40) is not in the transcript or the slides"
    ]


def test_quote_far_from_cited_time_warns(tmp_path):
    u = copy_fixture("ok", tmp_path)
    add_segment(u, 600.0, 630.0, "Some banks print the effective annual rate next to every advertised APR.")
    append_to_note(u, '\n\nAs the lecturer put it, "some banks print the effective annual rate" (0:30).\n')
    r = run_verify(u)
    assert entry(r, "citations")["status"] == "WARN"
    assert quote_source_details(r) == [
        "quote 'some banks print the effective annual ra…' is not at (0:30); found at 10:00"
    ]


def test_quote_on_another_slide_warns(tmp_path):
    u = copy_fixture("ok", tmp_path)
    append_to_note(u, '\n\nThe deck ends on "Continuous compounding: the limit as the period shrinks to zero" (slide 1).\n')
    r = run_verify(u)
    assert entry(r, "citations")["status"] == "WARN"
    assert quote_source_details(r) == [
        "quote 'Continuous compounding: the limit as the…' is not at (slide 1); found on slide 3"
    ]


def test_quote_with_ellipsis_and_brackets_passes(tmp_path):
    u = copy_fixture("ok", tmp_path)
    add_segment(u, 178.0, 180.0, "Remember: the balance on your statement already has interest included.")
    append_to_note(
        u,
        '\n\nThe statement shows "the balance on your statement … [that is] already has interest included" (2:59).\n\n'
        "> With compound interest … the interest you earned [it is] added to the balance (1:15)\n",
    )
    r = run_verify(u)
    assert entry(r, "citations") == {"name": "citations", "status": "PASS", "details": []}


def test_a_column_can_be_quoted_line_by_line(tmp_path):
    # Two columns on a slide, as a PDF page is read: straight across.
    columns = (
        "Marginal cost is the cost of Average cost is the total cost\n"
        "producing one more unit of the divided by the number of units\n"
        "good in the short run that the firm produces"
    )
    lines = ["Marginal cost is the cost of", "producing one more unit of the", "good in the short run"]
    not_found = ["quote 'Marginal cost is the cost of producing o…' cited (slide 1) is not in the transcript or the slides"]
    for name, joint, status, details in (("cut", " … ", "PASS", []), ("whole", " ", "FAIL", not_found)):
        u = copy_fixture("ok", tmp_path / name)
        change_page(u, 1, text=columns)
        append_to_note(u, f'\n\nThe slide says "{joint.join(lines)}" (slide 1).\n')
        r = run_verify(u)
        assert entry(r, "citations")["status"] == status
        assert quote_source_details(r) == details


def test_quote_punctuation_and_case_do_not_matter(tmp_path):
    u = copy_fixture("ok", tmp_path)
    append_to_note(
        u,
        "\n\n> WITH COMPOUND INTEREST — the interest you earned is added to the balance; "
        "and next period, it earns interest too! (1:15)\n\n"
        "The slide reads “Simple — interest on the DEPOSIT only.” (slide 1).\n",
    )
    r = run_verify(u)
    assert entry(r, "citations") == {"name": "citations", "status": "PASS", "details": []}


def test_cjk_quote_ignores_spaces(tmp_path):
    u = copy_fixture("ok", tmp_path)
    add_segment(u, 170.0, 178.0, "复利 就是 利息 也会 生出 利息。")
    append_to_note(u, "\n\n> 复利就是利息也会生出利息 (2:55)\n")
    assert quote_source_details(run_verify(u)) == []
    append_to_note(u, "\n\n> 单利就是本金永远不会变多 (2:55)\n")
    assert quote_source_details(run_verify(u)) == [
        "quote '单利就是本金永远不会变多' cited (2:55) is not in the transcript or the slides"
    ]


def test_time_only_quote_without_transcript_has_no_quote_source(tmp_path):
    u = copy_fixture("slides_only", tmp_path)
    append_to_note(u, "\n\n> The balance is updated once a month by the bank. (0:30)\n")
    append_to_note(u, '\nThe lecturer said "rate … balance … interest" (0:30).\n')
    c = entry(run_verify(u), "citations")
    assert c["status"] == "FAIL" and quote_source_details(run_verify(u)) == []


def test_bundled_sample_passes_quote_source(tmp_path):
    from tutor_any_lecture.selftest import run_selftest

    unit = tmp_path / "sample"
    assert run_selftest(unit)["ok"] is True
    r = _read_json(UnitPaths(unit).verify)
    assert quote_source_details(r) == []
    assert entry(r, "citations")["status"] in ("PASS", "WARN")


def test_quote_parts_match_whole_words(tmp_path):
    u = copy_fixture("ok", tmp_path)
    add_segment(u, 178.0, 180.0, "The interest rate is now fixed.")
    append_to_note(u, '\n\nThe lecturer said "interest rate is now fixed" (2:59).\n')
    assert entry(run_verify(u), "citations") == {"name": "citations", "status": "PASS", "details": []}
    append_to_note(u, '\n\nAn invented quote reads "rest rate is now fix" (2:59).\n')
    r = run_verify(u)
    assert entry(r, "citations")["status"] == "FAIL"
    assert quote_source_details(r) == [
        "quote 'rest rate is now fix' cited (2:59) is not in the transcript or the slides"
    ]


def test_quote_with_inline_code_matches(tmp_path):
    u = copy_fixture("ok", tmp_path)
    add_segment(u, 178.0, 180.0, "Use np.mean to average the column.")
    append_to_note(u, '\n\nThe tip was "use `np.mean` to average the column" (2:59).\n')
    assert entry(run_verify(u), "citations") == {"name": "citations", "status": "PASS", "details": []}


def test_an_icon_character_is_not_a_held_code_span(tmp_path):
    """Slides with an icon font bring along characters of plane 15, where the view of a note holds its code spans."""
    u = copy_fixture("ok", tmp_path)
    paths = UnitPaths(u)
    pages = _read_json(paths.pages)
    pages[0]["text"] += "\n\U000f0000 Leave the interest \U000f0010 in the account every year"
    _write_json(paths.pages, pages)
    said = 'Run `np.mean` first, then "\U000f0000 Leave the interest \U000f0010 in the account every year" (slide 1).'
    append_to_note(u, f"\n\n{said}\n")
    r = run_verify(u)
    assert entry(r, "citations") == {"name": "citations", "status": "PASS", "details": []}
    [(quote, cited, lead_in, _)] = cited_quote_contexts(said)
    assert (lead_in, [c.raw for c in cited]) == ("Run `np.mean` first, then ", ["(slide 1)"])
    assert quote == "\ufffd Leave the interest \ufffd in the account every year"
    # The span comes back as it was written, whatever stands in it or before it, and so do the note's own lines.
    text = "\U000f0000 \U00100000 is `a \U000f0001 b`, not `c`"
    note = cut_note(text)
    assert note.raw == [text] and note.lines[0].startswith("\ufffd \ufffd is ")
    assert note.restore(note.lines[0]) == "\ufffd \ufffd is `a \U000f0001 b`, not `c`"


def test_quote_with_markdown_link_matches(tmp_path):
    u = copy_fixture("ok", tmp_path)
    add_segment(u, 178.0, 180.0, "Read the chapter on compound growth before the next lecture.")
    append_to_note(
        u,
        '\n\nThe homework: "read the [chapter on compound growth](https://example.org/ch3) '
        'before the next lecture" (2:59).\n',
    )
    assert entry(run_verify(u), "citations") == {"name": "citations", "status": "PASS", "details": []}


def test_quote_in_list_item_with_citation_on_next_line_is_checked(tmp_path):
    u = copy_fixture("ok", tmp_path)
    append_to_note(u, '\n\n- The lecturer warned that "banks always round the rate down"\n  (slide 2, 2:40).\n')
    r = run_verify(u)
    assert entry(r, "citations")["status"] == "FAIL"
    assert quote_source_details(r) == [
        "quote 'banks always round the rate down' cited (slide 2, 2:40) is not in the transcript or the slides"
    ]


# ---------------------------------------------------------------- prose-only numbers and terms (Task 23)


def test_numbers_ignore_marker_sections_and_notes(tmp_path):
    u = copy_fixture("ok", tmp_path)
    before = entry(run_verify(u), "numbers")
    append_to_note(
        u,
        "\n\n<!-- tal:errata -->\n> [!CAUTION]\n> The slide says 5% a month. (slide 1)\n<!-- /tal:errata -->\n"
        "\n> [!NOTE]\n> Over 3 years the gap grows to £40 or more.\n",
    )
    assert entry(run_verify(u), "numbers") == before
    append_to_note(u, "\nOver 3 years the gap grows (slide 1).\n")
    assert "in the note, not in the sources: 3 years" in entry(run_verify(u), "numbers")["details"]


def test_terms_ignore_marker_sections(tmp_path):
    u = copy_fixture("ok", tmp_path)
    before = entry(run_verify(u), "terms")
    append_to_note(
        u,
        "\n\n<!-- tal:check -->\n1. Would a Monte Carlo run of GBM paths change the answer?\n\n"
        "<details><summary>Answer</summary>\n\nNo.\n\n</details>\n<!-- /tal:check -->\n",
    )
    assert entry(run_verify(u), "terms") == before
    append_to_note(u, "\nIn the end a Monte Carlo run would agree (slide 1).\n")
    assert terms_not_found(run_verify(u)) == ["Monte Carlo"]


def test_a_page_not_yet_transcribed_warns(tmp_path):
    not_yet = "slide 2 is not yet transcribed: read sources/slides/photo-002.jpg, then run slides text --page 2"

    def unit(name, image, extra_page=False):
        u = copy_fixture("slides_only", tmp_path / name)
        path = UnitPaths(u).pages
        pages = _read_json(path)
        pages[1].update(text="", image=image)
        if extra_page:
            pages.append({"n": 4, "label": "4", "text": "Annuities", "image": None})
        _write_json(path, pages)
        return u

    assert entry(run_verify(unit("photo", "photo-002.jpg")), "coverage") == {
        "name": "coverage", "status": "WARN", "details": [not_yet]}
    assert entry(run_verify(unit("none", None)), "coverage") == {"name": "coverage", "status": "PASS", "details": []}
    assert entry(run_verify(unit("frame", "../keyframes/frame-002.jpg")), "coverage") == {
        "name": "coverage", "status": "PASS", "details": []}
    assert entry(run_verify(unit("uncited", "photo-002.jpg", extra_page=True)), "coverage") == {
        "name": "coverage", "status": "FAIL",
        "details": ["slide 4 is neither cited nor listed in the not-covered section", not_yet]}


def test_pages_that_are_pictures_warn_in_runs(tmp_path):
    def coverage(name, changes, extra=()):
        """The coverage entry when the pages in ``changes`` (by n) wait for their text, each with its own changes."""
        u = copy_fixture("slides_only", tmp_path / name)
        path = UnitPaths(u).pages
        pages = _read_json(path)
        for n, change in changes.items():
            waits = {"text": "ii", "image": f"page-{n:03d}.png", "has_picture": True, "words_in_picture": True}
            pages[n - 1].update({**waits, **change})
        _write_json(path, [*pages, *extra])
        return entry(run_verify(u), "coverage")

    def warns(*details):
        return {"name": "coverage", "status": "WARN", "details": list(details)}

    pictures = "read sources/slides/page-002.png to sources/slides/page-003.png, then give each page its text with slides text"
    run = f"slides 2-3 are not yet transcribed: {pictures}"
    one = "slide {0} is not yet transcribed: read sources/slides/page-00{0}.png, then run slides text --page {0}"
    no_picture = ("slide {0} is not yet transcribed: its picture is missing, so read page {0} of the slide PDF, "
                  "then run slides text --page {0}")
    assert coverage("run", {2: {}, 3: {}}) == warns(run)
    assert coverage("apart", {1: {}, 3: {}}) == warns(one.format(1), one.format(3))
    assert coverage("one_number", {2: {}, 3: {"label": "2"}})["details"][-1] == (
        f"slide 2 is not yet transcribed: {pictures}")
    assert coverage("no_picture", {2: {"image": None}}) == warns(no_picture.format(2))
    assert coverage("no_pictures", {2: {"image": None}, 3: {"image": None}}) == warns(
        "slides 2-3 are not yet transcribed: their pictures are missing, so read pages 2 to 3 of the slide PDF, "
        "then give each page its text with slides text")
    assert coverage("mixed", {2: {}, 3: {"image": None}}) == warns(one.format(2), no_picture.format(3))
    # Read by now, they wait no longer; the section that cites slide 2 is asked for its picture instead.
    assert coverage("read", {2: {"words_in_picture": None}, 3: {"words_in_picture": None}}) == warns(
        "section 'Interest on interest' rests on slide 2, which holds a picture, and shows none")
    # A blank page of a PDF has a picture too, and waits for nothing.
    assert coverage("blank", {2: {"text": "", "has_picture": None, "words_in_picture": None}})["status"] == "PASS"
    # The FAIL comes first, and the runs follow by n, whatever the numbers on the slides.
    uncited = {"n": 4, "label": "4", "text": "Annuities", "image": None}
    assert coverage("order", {1: {"label": "3"}, 3: {"label": "1"}}, [uncited]) == {
        "name": "coverage", "status": "FAIL", "details": [
            "slide 4 is neither cited nor listed in the not-covered section",
            "slide 3 is not yet transcribed: read sources/slides/page-001.png, then run slides text --page 1",
            "slide 1 is not yet transcribed: read sources/slides/page-003.png, then run slides text --page 3"]}
    assert coverage("numbers", {1: {"label": "3"}, 2: {}, 3: {"label": "1"}})["details"] == [
        "slides 1-3 are not yet transcribed: read sources/slides/page-001.png to sources/slides/page-003.png, "
        "then give each page its text with slides text"]


def test_a_slide_that_is_not_covered_still_waits_for_its_text(tmp_path):
    u = five_slide_unit(tmp_path, "- slides 3–5: their words stand only in a picture\n")
    path = UnitPaths(u).pages
    pages = _read_json(path)
    for page in pages[2:]:
        page.update(text="", image=f"page-{page['n']:03d}.png", has_picture=True, words_in_picture=True)
    _write_json(path, pages)
    assert entry(run_verify(u), "coverage") == {"name": "coverage", "status": "WARN", "details": [
        "slides 3-5 are not yet transcribed: read sources/slides/page-003.png to sources/slides/page-005.png, "
        "then give each page its text with slides text"]}


def test_not_covered_singular_takes_one_number(tmp_path):
    u = five_slide_unit(tmp_path / "a", "- slide 3 - 5 worked examples skipped\n")
    assert entry(run_verify(u), "coverage") == {"name": "coverage", "status": "FAIL", "details": [
        f"slide {n} is neither cited nor listed in the not-covered section" for n in (4, 5)]}
    reversed_range = five_slide_unit(tmp_path / "b", "- slides 5–3\n")
    assert entry(run_verify(reversed_range), "coverage")["details"] == [
        f"slide {n} is neither cited nor listed in the not-covered section" for n in (3, 4)]


# ---------------------------------------------------------------- broken sources files (Task 23)


@pytest.mark.parametrize("name, breakage", [
    ("source.json", lambda d: d.pop("acquisition")),
    ("source.json", lambda d: d.update(duration="long")),
    ("transcript.json", lambda d: d["segments"][0].pop("start")),
    ("transcript.json", lambda d: d["segments"][1].update(text=None)),
    ("pages.json", lambda d: d[0].pop("text")),
    ("pages.json", lambda d: d[2].update(n="3")),
])
def test_cli_verify_broken_sources_files_are_one_line(tmp_path, capsys, name, breakage):
    u = copy_fixture("ok", tmp_path)
    paths = UnitPaths(u)
    path = {"source.json": paths.source, "transcript.json": paths.transcript, "pages.json": paths.pages}[name]
    data = _read_json(path)
    breakage(data)
    _write_json(path, data)
    assert main(["verify", "--unit", str(u)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.endswith("\n") and captured.err.count("\n") == 1
    assert captured.err.startswith(name)


# ---- what the gate measured; the reader's guide (Task 29, L7, L9) ---------------


MEASURE_KEYS = {"minutes", "minutes_basis", "length", "time_citations", "quotes", "quote_share", "quote_ratio", "h2",
                "read_off_pictures"}


def test_measures_are_reported_on_pass(tmp_path, capsys):
    u = copy_fixture("ok", tmp_path)
    r = run_verify(u)
    assert r["overall"] == "PASS"
    m = r["measures"]
    assert set(m) == MEASURE_KEYS
    assert m["minutes"] == 3.0 and m["minutes_basis"] == "lecture"
    assert m["length"]["unit"] == "words" and m["length"]["window"] == [26, 133.33]
    assert m["length"]["total"] == 145 and m["length"]["per_min"] == 48.33
    assert m["time_citations"] == {"per_min": 1.33}
    assert m["quotes"] == {"per_min": 0.33}
    assert m["quote_ratio"] is None and m["quote_share"] == {"value": 0.13, "max": 0.25}
    assert m["h2"] == {"count": 1, "max": 16}
    assert [c["name"] for c in r["checks"] if c["status"] != "PASS"] == []
    assert json.loads(UnitPaths(u).verify.read_text(encoding="utf-8"))["measures"] == m
    # the table: one measures line after the checks, before the report line
    assert main(["verify", "--unit", str(u)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[-1] == "Automated checks passed; not visually reviewed."
    assert lines[-2].startswith("measures: ") and sum(x.startswith("measures:") for x in lines) == 1
    assert lines[-2] == (
        "measures: length 48.33 words/min (26-133.33); time citations 1.33/min; quotes 0.33/min; "
        "quote share 0.13 (<= 0.25); H2 1 (<= 16)"
    )


def test_measures_are_reported_on_fail_and_without_duration(tmp_path):
    r = run_verify(copy_fixture("bad", tmp_path))
    assert r["overall"] == "FAIL" and set(r["measures"]) == MEASURE_KEYS
    u = copy_fixture("ok", tmp_path / "unknown")
    drop_duration(u)
    m = run_verify(u)["measures"]
    assert m["minutes"] == 2.97 and m["minutes_basis"] == "transcript"
    assert m["length"]["window"] == [26, 134.83]
    assert m["time_citations"]["per_min"] == 1.35 and m["h2"] == {"count": 1, "max": 16}
    assert format_measures(m).endswith("; lecture 2.97 min, read off the transcript")
    empty_transcript(u)
    m = run_verify(u)["measures"]
    assert m["minutes"] is None and m["minutes_basis"] is None
    assert m["length"]["per_min"] is None and m["length"]["window"] is None
    assert m["time_citations"]["per_min"] is None and m["h2"] == {"count": 1, "max": None}
    assert "read off the transcript" not in format_measures(m)


def test_a_panopto_length_was_read_off_the_transcript(tmp_path):
    u = copy_fixture("ok", tmp_path)
    paths = UnitPaths(u)
    _write_json(paths.source, {**_read_json(paths.source), "health": {"length_basis": "transcript"}})
    r = run_verify(u)
    assert r["measures"]["minutes_basis"] == "transcript"
    assert not [d for d in entry(r, "structure")["details"] if d.startswith("duration:")]
    assert format_measures(r["measures"]).endswith("; lecture 3.0 min, read off the transcript")
    _write_json(paths.plan, {**_read_json(paths.plan), "duration_s": 200})
    m = run_verify(u)["measures"]
    assert m["minutes_basis"] == "lecture" and "read off" not in format_measures(m)


def in_head(u, text):
    """Local helper: ``text`` stands between the H1 and the first H2 of the unit's note."""
    path = UnitPaths(u).explanation
    md = path.read_text(encoding="utf-8")
    first_h2 = md.index("## ")
    path.write_text(f"{md[:first_h2]}{text}\n\n{md[first_h2:]}", encoding="utf-8", newline="\n")


def test_terms_read_in_short(tmp_path):
    """In short is the note's own prose; the rest of the head is not. The numbers are read the same way."""
    u = copy_fixture("ok", tmp_path)
    in_head(u, "How to read this: the Reading Guide says 7%.\n\n- [Monte Carlo at 8%](#interest-on-interest)")
    r = run_verify(u)
    assert entry(r, "terms")["details"] == [] and entry(r, "numbers")["details"] == []
    in_head(u, "**In short.** With a Monte Carlo run it is 9% (slide 1).")
    r = run_verify(u)
    assert terms_not_found(r) == ["Monte Carlo"]
    assert entry(r, "numbers")["details"] == ["in the note, not in the sources: 9%"]


RATES = "| Bank | Rate |\n|---|---|\n| first | 7% |"


@pytest.mark.parametrize("text, named", [
    ("Banks pay a rate (slide 1). A rate of 7% is common (tutor).", False),
    ("A rate of 7% is common (tutor).", False),
    ("- a rate of 7%\n- another (tutor)", False),
    (f"Take these rates (tutor):\n\n{RATES}", False),
    (f"Banks pay a rate (slide 1). Take another one:\n\n{RATES}\n\nThey are high (tutor).", False),
    (f"{RATES}\n\nThey are high (tutor).", False),
    ("Take a rate of 7%:\n\n$$x$$\n\n(tutor)", False),
    ("> [!WARNING]\n> Banks pay a rate (slide 1).\n>\n> A rate of 7% is common (tutor).", False),
    ("<details><summary>Answer</summary>\n\nIt is 7%.\n\nSo it is (tutor).\n\n</details>", False),
    (f"Banks pay a rate (slide 1):\n\n{RATES.replace('7%', '7% (tutor)')}", False),
    ("> [!NOTE]\n> It is 7%.", False),
    ("A rate of 7% is common (slide 1). Banks pay it (tutor).", True),
    ("- a rate of 7% (slide 1)\n- another (tutor)", True),
    ("A helper (tutor) said 7%.", True),
    (f"Take these rates (slide 1):\n\n{RATES}\n\nThey are high (tutor).", True),
    (f"Take these rates (tutor):\n\n{RATES}\n\n(slide 1)", True),
    ("A rate of 7% is common.\n\nBanks pay it (tutor).", True),
    ("> [!WARNING]\n> A rate of 7% is common (slide 1).\n>\n> Banks pay it (tutor).", True),
    ("`(tutor)` stands after 7%. It is `7% (tutor)`.", True),
])
def test_what_the_mark_covers(tmp_path, text, named):
    u = copy_fixture("ok", tmp_path)
    append_to_note(u, f"\n\n{text}\n")
    assert ("in the note, not in the sources: 7%" in entry(run_verify(u), "numbers")["details"]) is named


def test_the_mark_covers_terms_and_answers_for_the_sources(tmp_path):
    u = copy_fixture("ok", tmp_path)
    add_segment(u, 170, 175, "it was 45% back then")
    asked = "in the sources, not in the note: 45%"
    append_to_note(u, "\n\nA Monte Carlo run gives another number (tutor).\n")
    r = run_verify(u)
    assert entry(r, "terms")["status"] == "PASS" and entry(r, "numbers")["details"] == [asked]
    # What the mark covers still holds a number of the lecture; a NOTE box does not.
    append_to_note(u, "\n\n> [!NOTE]\n> That is 45% (tutor).\n")
    assert entry(run_verify(u), "numbers")["details"] == [asked]
    append_to_note(u, "\n\nThat is less than 45% (tutor).\n")
    assert entry(run_verify(u), "numbers")["details"] == []


def test_terms_ignore_the_how_to_read_paragraph(tmp_path):
    u = copy_fixture("ok", tmp_path)
    path = UnitPaths(u).explanation
    md = path.read_text(encoding="utf-8")
    guide = (
        "How to read this note: WARNING boxes mark common mistakes, CAUTION boxes hold errata "
        "and IMPORTANT boxes key results, as the Reading Guide Convention says.\n\n"
    )
    first_h2 = md.index("## ")
    path.write_text(md[:first_h2] + guide + md[first_h2:], encoding="utf-8", newline="\n")
    assert entry(run_verify(u), "terms") == {"name": "terms", "status": "PASS", "details": []}
    # callout type names are no terms in the body either; an invented term still is
    append_to_note(u, "\n\nThe note marks a common mistake with a WARNING box and a tutor addition with a NOTE box (slide 1).\n")
    assert entry(run_verify(u), "terms")["status"] == "PASS"
    append_to_note(u, "\n\nHere the Reading Guide Convention applies (slide 1).\n")
    assert terms_not_found(run_verify(u)) == ["Reading Guide Convention"]


def test_card_with_an_unknown_concept_fails_the_gate(tmp_path):
    u = copy_fixture("ok", tmp_path)
    path = UnitPaths(u).cards_json
    cards = _read_json(path)
    (first,) = [c for c in cards if c["id"] == "card-1"]
    first["concept"] = "nope"
    _write_json(path, cards)
    cards_entry = entry(run_verify(u), "cards")
    assert cards_entry["status"] == "FAIL"
    assert cards_entry["details"] == ["concept: card-1: concept 'nope' is not a concept id in plan.json"]


# ---------------------------------------------------------------- time links


YT = "https://www.youtube.com/watch?v=x"


def set_source(u, kind, url):
    """Local helper: give the unit's source.json this kind and address."""
    path = UnitPaths(u).source
    source = _read_json(path)
    source.update(kind=kind, url=url)
    _write_json(path, source)


def replace_in_note(u, old, new):
    path = UnitPaths(u).explanation
    md = path.read_text(encoding="utf-8")
    assert old in md
    path.write_text(md.replace(old, new), encoding="utf-8", newline="\n")


def test_unlinked_times_in_a_video_unit_warn(tmp_path):
    u = copy_fixture("ok", tmp_path)
    set_source(u, "url", YT)
    assert entry(run_verify(u), "citations") == {"name": "citations", "status": "WARN", "details": [
        "time_links: 4 time citations are not linked to the video: run tutor-any-lecture cite link --unit DIR"]}
    link_unit(u)
    assert entry(run_verify(u), "citations") == {"name": "citations", "status": "PASS", "details": []}
    other = copy_fixture("ok", tmp_path / "other")
    set_source(other, "url", "https://video.example.com/watch?v=x")
    assert entry(run_verify(other), "citations") == {"name": "citations", "status": "PASS", "details": []}


def test_one_unlinked_time_is_one_citation(tmp_path):
    u = copy_fixture("ok", tmp_path)
    set_source(u, "platform", YT)
    link_unit(u)
    append_to_note(u, "\n\nThe rate is fixed for the year (slide 1, 0:50).\n")
    assert entry(run_verify(u), "citations")["details"] == [
        "time_links: 1 time citation is not linked to the video: run tutor-any-lecture cite link --unit DIR"]


def test_a_time_link_that_points_elsewhere_warns(tmp_path):
    u = copy_fixture("ok", tmp_path)
    set_source(u, "url", YT)
    link_unit(u)
    replace_in_note(u, "&t=42s)", "&t=40s)")
    assert entry(run_verify(u), "citations") == {"name": "citations", "status": "WARN", "details": [
        "time_links: time link 0:42 points at 0:40"]}
    replace_in_note(u, "&t=40s", "")
    assert entry(run_verify(u), "citations") == {"name": "citations", "status": "WARN", "details": [
        "time_links: time link 0:42 has no time in its address"]}


def test_quote_source_detail_shows_citations_without_addresses(tmp_path):
    u = copy_fixture("ok", tmp_path)
    set_source(u, "url", YT)
    append_to_note(u, '\n\nThe lecturer warned that "banks always round the rate down" (slide 2, 2:40).\n')
    link_unit(u)
    assert quote_source_details(run_verify(u)) == [
        "quote 'banks always round the rate down' cited (slide 2, 2:40) is not in the transcript or the slides"
    ]


# ---------------------------------------------------------------- quotation marks; short quotes


def test_guillemet_quote_is_checked_against_the_transcript(tmp_path):
    u = copy_fixture("ok", tmp_path)
    append_to_note(u, "\n\nThe lecturer warned that «banks always round the rate down» (slide 2, 2:40).\n")
    r = run_verify(u)
    assert entry(r, "citations")["status"] == "FAIL"
    assert quote_source_details(r) == [
        "quote 'banks always round the rate down' cited (slide 2, 2:40) is not in the transcript or the slides"
    ]


def test_quote_with_no_checkable_part_warns(tmp_path):
    u = copy_fixture("ok", tmp_path)
    append_to_note(u, '\n\nThe lecturer said "rate … balance … interest" (1:15).\n')
    r = run_verify(u)
    assert entry(r, "citations")["status"] == "WARN"
    assert quote_source_details(r) == [
        "quote 'rate … balance … interest' cited (1:15) has no part of three words or six CJK characters to check"
    ]


# ---------------------------------------------------------------- the speaker of a quote


COMPUTER = "It depends on the strength of your computer"
LABELLED = [(100, 105, "STUDENT: [INAUDIBLE]"), (105, 110, f"LECTURER: {COMPUTER}.")]
STUDENT_ANSWERED = f'\n\nA student answered: "{COMPUTER}" (1:45).\n'


def speaker_unit(tmp_path, segments, note):
    """Local helper: the ok unit with these segments added and this text appended to the note."""
    u = copy_fixture("ok", tmp_path)
    for start, end, text in segments:
        add_segment(u, start, end, text)
    append_to_note(u, note)
    return u


def test_quote_given_to_a_student_but_labelled_lecturer_warns(tmp_path):
    r = run_verify(speaker_unit(tmp_path, LABELLED, STUDENT_ANSWERED))
    assert entry(r, "citations")["status"] == "WARN"
    assert quote_source_details(r) == ["quote 'It depends on the strength of your compu…' is LECTURER's words at 1:45"]


def test_student_words_given_to_no_student_warn(tmp_path):
    segments = [(100, 105, "STUDENT: Does the rate change every single year?"), (105, 110, "LECTURER: Good question.")]
    quote = '"does the rate change every single year" (1:40).\n'
    r = run_verify(speaker_unit(tmp_path / "a", segments, "\n\nThe lecturer was asked " + quote))
    assert quote_source_details(r) == ["quote 'does the rate change every single year' is STUDENT's words at 1:40"]
    r = run_verify(speaker_unit(tmp_path / "b", segments, "\n\nA student asked " + quote))
    assert quote_source_details(r) == []


def test_speaker_check_is_silent_without_labels(tmp_path):
    unlabelled = [(start, end, text.split(": ", 1)[1]) for start, end, text in LABELLED]
    assert quote_source_details(run_verify(speaker_unit(tmp_path / "a", unlabelled, STUDENT_ANSWERED))) == []
    # labels exist, but none is in force at the segment the quote starts in
    segments = [(100, 105, f"{COMPUTER}."), (105, 110, "STUDENT: Thanks."), (110, 115, "LECTURER: Right.")]
    assert quote_source_details(run_verify(speaker_unit(tmp_path / "b", segments, STUDENT_ANSWERED))) == []


def test_students_without_a_speech_verb_make_no_speaker_claim(tmp_path):
    note = f'\n\nFor n students, "{COMPUTER.lower()}" (1:45).\n'
    assert quote_source_details(run_verify(speaker_unit(tmp_path, LABELLED, note))) == []


def test_speaker_check_never_reads_blockquotes_or_other_languages(tmp_path):
    # a student's words as a blockquote, and the first test's claim in a note in French
    asked = [(100, 105, "STUDENT: Does the rate change every single year?"), (105, 110, "LECTURER: Good question.")]
    block = speaker_unit(tmp_path / "block", asked, "\n\n> Does the rate change every single year? (1:40)\n")
    assert quote_source_details(run_verify(block)) == []
    french = speaker_unit(tmp_path / "fr", LABELLED, STUDENT_ANSWERED)
    plan = _read_json(UnitPaths(french).plan)
    plan["note_language"] = "fr"
    _write_json(UnitPaths(french).plan, plan)
    assert quote_source_details(run_verify(french)) == []


# ---------------------------------------------------------------- scripts the checks cannot split

# synthetic: "compound interest is interest that comes from interest"
THAI = "ดอกเบี้ยทบต้นคือดอกเบี้ยที่เกิดจากดอกเบี้ย"
THAI_NOTE = "## ดอกเบี้ย\n\n" + (THAI + " ") * 40 + "(0:30)\n"


def test_measures_line_when_length_is_not_applied():
    line = format_measures(measure_note(THAI_NOTE, "th", "deep", 3.0, "th"))
    assert line.startswith("measures: length not applied for this language; time citations ")
    unknown = format_measures(measure_note(THAI_NOTE, "th", "deep", None, "th"))
    assert unknown.startswith("measures: length not applied for this language; quote share ")


def set_languages(u, note_language, lecture_language=None):
    """Local helper: set plan.json's note_language, and lecture_language when given."""
    path = UnitPaths(u).plan
    plan = _read_json(path)
    plan["note_language"] = note_language
    if lecture_language is not None:
        plan["lecture_language"] = lecture_language
    _write_json(path, plan)


def test_thai_quote_is_not_looked_up(tmp_path):
    u = copy_fixture("ok", tmp_path)
    add_segment(u, 178.0, 180.0, THAI)
    append_to_note(u, '\n\nThe lecturer said "ต้นคือดอกเบี้ยที่เกิดจากดอกเบี้ย" (2:59).\n')
    r = run_verify(u)
    assert r["overall"] == "PASS" and entry(r, "citations")["status"] == "WARN"
    assert quote_source_details(r) == ["quote 'ต้นคือดอกเบี้ยที่เกิดจากดอกเบี้ย': not applied for this language"]


def test_terms_not_applied_for_german(tmp_path):
    sentence = "\n\nDie Zinsen werden Im Zweiten Jahr berechnet (slide 1).\n"
    en = copy_fixture("ok", tmp_path / "en")
    append_to_note(en, sentence)
    r = run_verify(en)
    assert entry(r, "terms")["status"] == "WARN" and terms_not_found(r) == ["Die Zinsen", "Im Zweiten Jahr"]
    de = copy_fixture("ok", tmp_path / "de")
    set_languages(de, "de")
    append_to_note(de, sentence)
    assert entry(run_verify(de), "terms") == {
        "name": "terms", "status": "WARN", "details": ["not applied for this language"]}


def test_terms_not_applied_to_unsegmented_prose(tmp_path):
    u = copy_fixture("ok", tmp_path)
    set_languages(u, "th")
    path = UnitPaths(u).explanation
    md = path.read_text(encoding="utf-8")
    body = md[md.index("## Interest on interest"):md.index("<!-- tal:check -->")]
    thai_body = "## ดอกเบี้ย\n\n" + (THAI + " ") * 30 + "Reading Guide Convention (slide 1, 0:42).\n\n"
    path.write_text(md.replace(body, thai_body), encoding="utf-8", newline="\n")
    assert entry(run_verify(u), "terms") == {
        "name": "terms", "status": "WARN", "details": ["not applied for this language"]}


@pytest.mark.parametrize("language, segment, sentence", [
    ("ja", "複利とは利息にも利息がつくことです。", "講師は「複利とは利息にも利息がつく」と述べる (2:59)。"),
    ("ko", "복리는 이자에도 이자가 붙는 것입니다.", "강사는 “복리는 이자에도 이자가 붙는 것”이라고 말한다 (2:59)."),
    ("es", "El interés compuesto genera interés sobre el interés.",
     "El profesor dice «el interés compuesto genera interés sobre el interés» (2:59)."),
    ("de", "Zinseszins bedeutet Zinsen auf Zinsen.", "Der Dozent sagt „Zinseszins bedeutet Zinsen auf Zinsen“ (2:59)."),
])
def test_other_language_notes_get_no_false_fail(tmp_path, language, segment, sentence):
    u = copy_fixture("ok", tmp_path)
    set_languages(u, language, language)
    add_segment(u, 178.0, 180.0, segment)
    append_to_note(u, "\n\n" + sentence + "\n")
    r = run_verify(u)
    assert [c["name"] for c in r["checks"] if c["status"] == "FAIL"] == []
    assert r["overall"] != "FAIL"
    assert quote_source_details(r) == []


# ---------------------------------------------------------------- numbers across widths and languages


def test_numbers_match_across_widths_and_languages(tmp_path):
    u = copy_fixture("ok", tmp_path)
    add_segment(u, 170.0, 175.0, "A rate of 3% for 5 years, then 3 months more.")
    append_to_note(u, "\n\n利率是３％，存5年，再存3个月 (2:52).\n")
    assert entry(run_verify(u), "numbers") == {"name": "numbers", "status": "PASS", "details": []}


def test_chinese_percent_and_cjk_units(tmp_path):
    u = copy_fixture("ok", tmp_path)
    add_segment(u, 170.0, 175.0, "That is 5 percent a year.")
    append_to_note(u, "\n\n百分之5的利率，等了10年 (2:52).\n")
    assert entry(run_verify(u), "numbers") == {
        "name": "numbers", "status": "WARN", "details": ["in the note, not in the sources: 10年"]}


def test_calendar_years_ordinals_and_month_names_are_not_numbers(tmp_path):
    u = copy_fixture("ok", tmp_path)
    append_to_note(u, "\n\n2008年的危机在第3周讲到，3月开始 (slide 1).\n")
    assert entry(run_verify(u), "numbers") == {"name": "numbers", "status": "PASS", "details": []}


def test_numbers_are_shown_as_written(tmp_path):
    u = copy_fixture("ok", tmp_path)
    append_to_note(u, "\n\nIt took 20  years (slide 1).\n")
    assert entry(run_verify(u), "numbers") == {
        "name": "numbers", "status": "WARN", "details": ["in the note, not in the sources: 20 years"]}


def test_english_units_ignore_ascii_case_only(tmp_path):
    # Turkish dotless ı and dotted İ equal i only when case is folded beyond ASCII: they are
    # not unit forms and must not crash the check. ASCII case is still ignored.
    u = copy_fixture("ok", tmp_path)
    add_segment(u, 170.0, 175.0, "It took 5 MINUTES.")
    append_to_note(u, "\n\nIt took 5 Minutes, then 7 mınutes and 9 MİNUTES (2:52).\n")
    assert entry(run_verify(u), "numbers") == {"name": "numbers", "status": "PASS", "details": []}


# ---------------------------------------------------------------- stock phrases

EN_PHRASES = [
    "delve", "it's worth noting", "in conclusion", "in summary", "navigate the complexities", "tapestry",
    "a testament to", "delves", "delved", "delving", "it is worth noting", "it's important to note",
    "it is important to note", "it's important to remember", "to summarize", "to sum up", "let's dive in",
    "let's dive into", "deep dive", "dive deep", "in today's fast-paced world", "in the realm of",
    "plays a crucial role", "plays a pivotal role", "unlock the power", "harness the power", "game-changer",
    "game changer", "embark on a journey", "ever-evolving", "I hope this helps", "great question",
]
ZH_PHRASES = [
    "值得注意的是", "总而言之", "综上所述", "不难发现", "让我们一起",
    "值得一提的是", "需要注意的是", "总的来说", "不言而喻", "毋庸置疑", "至关重要", "扮演着重要的角色",
    "深入探讨", "让我们来看看", "希望对你有所帮助", "在当今社会", "随着科技的发展", "一言以蔽之",
]


def set_note_language(u, lang):
    path = UnitPaths(u).plan
    plan = _read_json(path)
    plan["note_language"] = lang
    _write_json(path, plan)


def test_stock_phrase_lists_per_language():
    from importlib import resources

    data = resources.files("tutor_any_lecture").joinpath("data")
    for name, expected in (("en.txt", EN_PHRASES), ("zh.txt", ZH_PHRASES)):
        text = data.joinpath("banned_phrases", name).read_text(encoding="utf-8")
        lines = text.split("\n")
        if lines[-1] == "":
            lines = lines[:-1]
        assert lines == expected
        assert all(line and line == line.strip() for line in lines)
        assert len({line.casefold() for line in lines}) == len(lines)
    assert len(EN_PHRASES) == 32 and len(ZH_PHRASES) == 18
    assert not data.joinpath("banned_phrases.txt").is_file()


def test_stock_phrases_follow_the_note_language(tmp_path):
    u = copy_fixture("ok", tmp_path / "a")
    set_note_language(u, "zh")
    append_to_note(u, "\n\n让我们一起看 delve 的例子 (slide 1)。\n")
    assert entry(run_verify(u), "banned_phrases") == {
        "name": "banned_phrases", "status": "WARN", "details": ["banned phrase: 让我们一起"]}

    u = copy_fixture("ok", tmp_path / "b")
    set_note_language(u, "zh")
    append_to_note(u, "\n\n让我们\n一起看 (slide 1)。\n")
    assert entry(run_verify(u), "banned_phrases")["details"] == ["banned phrase: 让我们一起"]

    u = copy_fixture("ok", tmp_path / "c")
    set_note_language(u, "ja")
    append_to_note(u, "\n\n让我们一起看 delve 的例子 (slide 1)。\n")
    assert entry(run_verify(u), "banned_phrases") == {
        "name": "banned_phrases", "status": "PASS", "details": ["not applied for this language: ja"]}


def test_stock_phrases_match_whole_words(tmp_path):
    u = copy_fixture("ok", tmp_path)
    append_to_note(u, "\n\nThe result was a testament towards care, and the tapestrylike grid helped (slide 1).\n")
    assert entry(run_verify(u), "banned_phrases") == {"name": "banned_phrases", "status": "PASS", "details": []}
    append_to_note(u, "\n\nDelve into it. It’s worth noting the rate, in\nsummary, compounds (slide 1).\n")
    assert entry(run_verify(u), "banned_phrases")["details"] == [
        "banned phrase: delve", "banned phrase: it's worth noting", "banned phrase: in summary"]


def test_stock_phrases_skip_quotations_code_and_links(tmp_path):
    u = copy_fixture("ok", tmp_path)
    append_to_note(u, "\n\n".join([
        "",
        'He said "in summary" twice (0:10).',
        "The slide says “in conclusion” (slide 1).",
        "> It is a tapestry of ideas. (0:10)",
        "The word `delve` is code (slide 1).",
        "```\ndelve\n```",
        "See [rates](https://example.org/delve) (slide 1).",
    ]) + "\n")
    assert entry(run_verify(u), "banned_phrases") == {"name": "banned_phrases", "status": "PASS", "details": []}
    append_to_note(u, "\n> [!NOTE]\n> In summary, the rate compounds.\n")
    assert entry(run_verify(u), "banned_phrases") == {
        "name": "banned_phrases", "status": "WARN", "details": ["banned phrase: in summary"]}


def test_measures_line_says_n_a_without_prose():
    from tutor_any_lecture.notecheck import measure_note
    from tutor_any_lecture.verify import format_measures

    line = format_measures(measure_note("## A\n\nplain words\n", "zh", "deep", 90.0, "en"))
    assert "quote ratio n/a (<= 0.6)" in line
    assert "None" not in line


def test_quotes_with_newly_counted_cjk_characters_are_found(tmp_path):
    u = copy_fixture("ok", tmp_path)
    set_languages(u, "ja", "ja")
    add_segment(u, 178.0, 180.0, "人々は〇から複利を学ぶ。")
    append_to_note(u, "\n\n講師は「人々は〇から複利を学ぶ」と述べる (2:59)。\n")
    r = run_verify(u)
    assert [c["name"] for c in r["checks"] if c["status"] == "FAIL"] == []
    assert quote_source_details(r) == []


# ---- slides with equations ----------------------------------------------------------


def change_page(u, n, **changes):
    """Local helper: change keys of page ``n`` of pages.json; a value of None removes the key."""
    path = UnitPaths(u).pages
    pages = _read_json(path)
    page = next(p for p in pages if p["n"] == n)
    page.update(changes)
    for key in [k for k, v in changes.items() if v is None]:
        del page[key]
    _write_json(path, pages)
    return page


def test_terms_and_numbers_leave_formulas_out(tmp_path):
    u = copy_fixture("ok", tmp_path)
    text = next(p for p in _read_json(UnitPaths(u).pages) if p["n"] == 2)["text"]
    change_page(u, 2, text=text + "\n" + r"Fee \$7 $\text{GrossRate over 5 years}$", formulas=1)
    append_to_note(u, "\n\nIt moves the GrossRate (slide 2).\n")
    r = run_verify(u)
    assert "GrossRate" in terms_not_found(r)
    numbers = entry(r, "numbers")["details"]
    assert "in the sources, not in the note: $7" in numbers
    assert not any("5 years" in d for d in numbers)
    change_page(u, 2, formulas=None)
    r = run_verify(u)
    assert "GrossRate" not in terms_not_found(r)
    assert "in the sources, not in the note: 5 years" in entry(r, "numbers")["details"]


FORMULA_PAGE = r"If the $\hat{X}_{1}$ and $X_{2}$ are not too large then $R_{j}^{2}$ is small"
OTHER_SPELLING = r"If the $\widehat{X}_1$ and $X_2$ are not too large then"
NOT_FOUND = "is not in the transcript or the slides"


@pytest.mark.parametrize("quote, formulas, status, message", [
    ("are not too large then", 3, "PASS", None),
    (r"If the $\hat{X}_{1}$ and $X_{2}$ are not too large then", 3, "PASS", None),
    (OTHER_SPELLING, 3, "PASS", None),
    ("If the and are not too large then", 3, "PASS", None),
    (r"If the $X_1$ and $X_2$ are very large indeed", 3, "FAIL", NOT_FOUND),
    (r"where $\beta_1$ is positive", 3, "WARN", "has no part of three words or six CJK characters to check"),
    (r"are not too large, a fee of $5 and $10", 3, "FAIL", NOT_FOUND),
    (OTHER_SPELLING, None, "FAIL", NOT_FOUND),
    (OTHER_SPELLING, 0, "FAIL", NOT_FOUND),
    (OTHER_SPELLING.replace("are not", "[a]re not"), 3, "PASS", None),
])
def test_quotes_with_formulas(tmp_path, quote, formulas, status, message):
    u = copy_fixture("ok", tmp_path)
    if formulas is None:
        change_page(u, 2, text=FORMULA_PAGE)
    else:
        change_page(u, 2, text=FORMULA_PAGE, formulas=formulas)
    append_to_note(u, f'\n\nThe slide says "{quote}" (slide 2).\n')
    r = run_verify(u)
    details = quote_source_details(r)
    assert entry(r, "citations")["status"] == status
    if message is None:
        assert details == []
    else:
        [detail] = details
        assert message in detail
        assert detail.startswith(f"quote '{quote[:40]}")


def test_a_quote_with_formulas_from_another_slide_warns(tmp_path):
    u = copy_fixture("ok", tmp_path)
    change_page(u, 2, text=FORMULA_PAGE, formulas=3)
    change_page(u, 3, text="The variance $\\sigma^{2}$ stays the same here", formulas=1)
    append_to_note(u, '\n\nThe slide says "The variance $s^2$ stays the same here" (slide 2).\n')
    assert quote_source_details(run_verify(u)) == [
        "quote 'The variance $s^2$ stays the same here' is not at (slide 2); found on slide 3"]


# ---- the pictures of a note (M2a Task 17c) ----


def test_pictures_stand_under_structure(tmp_path):
    u = copy_fixture("ok", tmp_path)
    append_to_note(u, "\n\n![A savings account over ten years](figures/growth.png)\n")
    line = UnitPaths(u).explanation.read_text(encoding="utf-8").split("\n").index(
        "![A savings account over ten years](figures/growth.png)") + 1
    r = run_verify(u)
    assert r["overall"] == "FAIL" and [c["name"] for c in r["checks"]] == CHECK_NAMES
    structure = entry(r, "structure")
    assert structure["status"] == "FAIL"
    assert structure["details"][-2:] == [  # after those of check_note
        f"picture_file: line {line}: the picture figures/growth.png is not in the unit folder; "
        "cut it with slides figure, or correct the path",
        f"picture_text: line {line}: the picture figures/growth.png has no caption; "
        "put it on a line of its own and below it a line in italics that ends with a citation or (tutor)",
    ]


def test_a_caption_is_cited_and_not_measured(tmp_path):
    u = copy_fixture("ok", tmp_path)
    paths = UnitPaths(u)
    (u / "figures").mkdir()
    (u / "figures" / "growth.png").write_bytes(b"not looked at")
    note = paths.explanation.read_text(encoding="utf-8")
    before = run_verify(u)
    first = "How often the bank adds interest matters"

    def verified(block, text=note):
        """verify.json with ``block`` above the paragraph on how often interest is added."""
        paths.explanation.write_text(text.replace(first, f"{block}\n\n{first}", 1), encoding="utf-8", newline="\n")
        return run_verify(u)

    picture = "![Growth of a deposit](figures/growth.png)"
    r = verified(f"{picture}\n\n*The Monte Carlo line ends 45% higher (slide 1).*")
    assert r == before
    r = verified(f"{picture}\n\n*The line ends higher (slide 9).*")
    assert entry(r, "citations")["details"] == ["slide 9 > 3"]
    without = note.replace("- slide 3\n", "")
    assert entry(verified(f"{picture}\n\n*The line ends higher (slide 1).*", without), "coverage")["status"] == "FAIL"
    assert entry(verified(f"{picture}\n\n*The line ends higher (slide 3).*", without), "coverage")["status"] == "PASS"
    r = verified(f'{picture}\n\n*It shows "a rate that nobody ever quoted" (slide 1).*')
    assert entry(r, "citations")["status"] == "FAIL"
    assert quote_source_details(r) == [
        "quote 'a rate that nobody ever quoted' cited (slide 1) is not in the transcript or the slides"]

    invented = '"a rate that nobody ever quoted"'
    described = f"![Growth, {invented}](figures/growth.png {invented})"
    html = f"<img src=\"figures/growth.png\" alt='Growth, {invented}, over a long time'>"
    for block in (
        f"{described}\n*The line ends higher (slide 1).*", f"It grows {described} fast (slide 1).",
        f"{html}\n*The line ends higher (slide 1).*", f"It grows {html} fast (slide 1).",
    ):
        assert entry(verified(block), "citations") == entry(before, "citations"), block


# ---- a section that shows no picture ----


def picture_unit(tmp_path, name):
    """Local helper: the ok unit, every page with a picture in a file."""
    u = copy_fixture("ok", tmp_path / name)
    for n in (1, 2, 3):
        change_page(u, n, has_picture=True, image=f"page-{n:03d}.png")
    return u


def test_a_section_that_shows_no_picture_warns(tmp_path):
    def coverage(name, change=lambda u: None):
        u = picture_unit(tmp_path, name)
        change(u)
        return entry(run_verify(u), "coverage")

    def warns(*details):
        return {"name": "coverage", "status": "WARN", "details": list(details)}

    passes = {"name": "coverage", "status": "PASS", "details": []}
    both = "section 'Interest on interest' rests on slides 1–2, which hold a picture, and shows none"
    one = "section 'Interest on interest' rests on slide 1, which holds a picture, and shows none"
    assert coverage("both") == warns(both)
    # Digits count, spaces and signs do not.
    assert coverage("200", lambda u: change_page(u, 2, text="a1 " * 100)) == warns(one)
    assert coverage("199", lambda u: change_page(u, 2, text="a1 " * 99 + "a - (+)")) == warns(both)

    def waits(u):
        change_page(u, 2, words_in_picture=True, text="ii")

    def given(u):
        waits(u)
        text = tmp_path / "page-2.txt"
        text.write_text("a" * 50 + "\n", encoding="utf-8", newline="\n")
        assert main(["slides", "text", "--unit", str(u), "--page", "2", "--file", str(text)]) == 0

    not_yet = "slide 2 is not yet transcribed: read sources/slides/page-002.png, then run slides text --page 2"
    assert coverage("waits", waits) == warns(not_yet, one)
    assert coverage("given", given) == warns(both)

    def shows(u, picture="![](nowhere.png)"):
        replace_in_note(u, "The lecturer sums this up", f"{picture} The lecturer sums this up")

    def every_page(**changes):
        return lambda u: [change_page(u, n, **changes) for n in (1, 2, 3)]

    def no_image(u):
        path = UnitPaths(u).pages
        _write_json(path, [{**p, "image": None} for p in _read_json(path)])

    assert coverage("shows", shows) == passes
    assert coverage("embed", lambda u: shows(u, "![[figures/a.png]]")) == warns(both)  # no picture in Markdown
    assert coverage("no_image", no_image) == passes
    assert coverage("no_key", every_page(has_picture=None)) == passes
    assert coverage("listed", lambda u: replace_in_note(u, "- slide 3\n", "- slides 1–3\n")) == passes
    assert coverage("same_number", lambda u: (
        change_page(u, 1, has_picture=None), change_page(u, 3, label="2"))) == warns(
        "section 'Interest on interest' rests on slide 2, which holds a picture, and shows none")
    # The section has the name that stands in the note, code marks included.
    assert coverage("code", lambda u: replace_in_note(u, "## Interest on interest", "## The `lm` function"))[
        "details"] == ["section 'The `lm` function' rests on slides 1–2, which hold a picture, and shows none"]
    # A slide that is neither cited nor listed still fails, and its line comes first.
    assert coverage("fails", lambda u: replace_in_note(u, "- slide 3\n", "")) == {
        "name": "coverage", "status": "FAIL",
        "details": ["slide 3 is neither cited nor listed in the not-covered section", both]}


def test_every_section_answers_for_its_own_pages(tmp_path):
    u = picture_unit(tmp_path, "sections")
    pages = _read_json(UnitPaths(u).pages)
    _write_json(UnitPaths(u).pages, [{**pages[0], "n": n, "label": str(n)} for n in range(1, 13)])
    long = "A heading that is far too long to be printed whole in one line of the report"
    append_to_note(u, "\n".join([
        "", "## Shown", "*(slides 4–5)*", "", "`# no heading`", "![A chart](figures/a.png)", "",
        f"## {long}", "*(slides 7–9, 0:10)*", "", "Text (slide 3, 0:42) and (slides 12–11).", "",
        "```", "## No heading", "![A chart](figures/a.png)", "```", "",
        "<!-- tal:check -->", "1. Why? <details><summary>Answer</summary>So (slide 6).</details>", "<!-- /tal:check -->",
        "# The end", "", "Text (slide 10).", ""]))
    assert [d for d in entry(run_verify(u), "coverage")["details"] if d.startswith("section ")] == [
        "section 'Interest on interest' rests on slides 1–2, which hold a picture, and shows none",
        f"section '{long[:59]}…' rests on slides 7–9, 11–12, which hold a picture, and shows none"]


# ---- stretches of the recording that the note leaves out ----


def stretch_unit(tmp_path, spans):
    """Local helper: the ok unit with a segment for each (start, end) added to its transcript."""
    u = copy_fixture("ok", tmp_path)
    for start, end in spans:
        add_segment(u, start, end, "The lecture goes on.")
    return u


def halves(start, end):
    """Local helper: spans of 30 seconds from ``start`` to ``end``."""
    return [(t, t + 30) for t in range(start, end, 30)]


def long_unit(tmp_path):
    """Local helper: the ok unit, ten minutes long; its note cites nothing after 2:40."""
    return stretch_unit(tmp_path, halves(180, 600))


def coverage_with(u, text=""):
    """Local helper: the coverage entry after ``text`` was added to the note."""
    append_to_note(u, text)
    return entry(run_verify(u), "coverage")


ALL_OF_IT = "(3:00–8:00, 8:00–10:00)"  # no range is longer than five minutes
COVERED = {"name": "coverage", "status": "PASS", "details": []}


def left_out(times, more=""):
    return {"name": "coverage", "status": "WARN", "details": [
        f"the recording at {times}{more} is neither cited nor listed in the not-covered section"]}


def test_a_stretch_that_no_citation_reaches_warns(tmp_path):
    u = long_unit(tmp_path)
    assert coverage_with(u) == left_out("3:00–10:00")
    assert coverage_with(u, "\n\nThe rate is fixed (5:00).\n") == left_out("3:00–5:00, 5:30–10:00")


def test_a_stretch_counts_from_45_seconds(tmp_path):
    assert coverage_with(
        long_unit(tmp_path / "a"), "\n\nThe rate is fixed (3:00–3:15, 4:00–8:00, 8:00–10:00).\n") == left_out("3:15–4:00")
    assert coverage_with(
        long_unit(tmp_path / "b"), "\n\nThe rate is fixed (3:00–3:16, 4:00–8:00, 8:00–10:00).\n") == COVERED


LIST = "The rates are\n- fixed\n- not fixed"
TOO_LONG = "ranges over five minutes reach nothing: {}; cite the places the text uses"


@pytest.mark.parametrize("text, reached", [
    (f"The rate is fixed {ALL_OF_IT}.", True),
    (f"> The rate is fixed. {ALL_OF_IT}", True),
    (f"{LIST}\n\n{ALL_OF_IT}", True),
    (f"{LIST}\n{ALL_OF_IT}", True),
    (f"The rate is\n\n$$x = 1$$\n\n{ALL_OF_IT}.", True),
    (f"The rate is fixed.\n\n{ALL_OF_IT}", False),
    (f"The rate is fixed.\n\n*{ALL_OF_IT}.*\n\nIt is.", False),
    (f"The rate is fixed.\n\n**{ALL_OF_IT}**; (slide 1)", False),
])
def test_what_reaches_the_recording(tmp_path, text, reached):
    u = long_unit(tmp_path)
    assert coverage_with(u, f"\n\n{text}\n") == (COVERED if reached else left_out("3:00–10:00"))


def test_in_short_and_long_ranges_reach_nothing(tmp_path):
    u = long_unit(tmp_path / "a")
    in_head(u, f"**In short.** The rate is fixed {ALL_OF_IT}.")
    assert coverage_with(u) == left_out("3:00–10:00")
    u = long_unit(tmp_path / "b")
    c = coverage_with(u, "\n\nThe rate is fixed (3:00–8:01, 8:01–10:00).\n")
    assert c == {"name": "coverage", "status": "WARN", "details": [
        TOO_LONG.format("3:00–8:01"), *left_out("3:00–8:01")["details"]]}
    # Each is named once, in time order; those of the head and of bare lines are no part of the text.
    in_head(u, "**In short.** The rate is fixed (0:00–9:00).")
    c = coverage_with(u, "\n\nIt is (4:00–10:00) and is (3:00–8:01).\n\n(1:00–9:30)\n")
    assert c["details"] == [TOO_LONG.format("3:00–8:01, 4:00–10:00"), *left_out("3:00–8:01")["details"]]


def test_slides_named_only_in_short_or_on_a_bare_line(tmp_path):
    def details(name, not_covered="", n=3, **parts):
        u = copy_fixture("ok", tmp_path / name)
        pages = _read_json(UnitPaths(u).pages)
        _write_json(UnitPaths(u).pages, [{**pages[0], "n": k, "label": str(k)} for k in range(1, n + 1)])
        replace_in_note(u, "- slide 3\n", not_covered)
        if "head" in parts:
            in_head(u, parts["head"])
        return coverage_with(u, parts.get("text", ""))["details"]

    one = ("slide 3 is named only in In short or on a line of its own: cite it where the text uses it, "
           "or list it as not covered")
    several = ("slides 3–5 are named only in In short or on a line of their own: cite them where the text uses them, "
               "or list them as not covered")
    assert details("head", head="**In short.** It grows (slide 3).") == [one]
    assert details("bare", text="\n\nIt grows.\n\n*(slide 3)*\n") == [one]
    assert details("several", n=5, head="**In short.** It grows (slides 3–4).", text="\n\n(slide 5)\n") == [several]
    assert details("apart", n=6, not_covered="- slide 4\n", head="**In short.** It grows (slides 3–6).") == [
        several.replace("3–5", "3, 5–6")]
    assert details("used", head="**In short.** It grows (slide 3).", text="\n\nIt grows (slide 3).\n") == []
    assert details("listed", "- slide 3\n", head="**In short.** It grows (slide 3).") == []
    # The answer of a question counts for the slides.
    answer = "\n\n<!-- tal:check -->\n1. Why?\n<details><summary>A</summary>So (slide 3).</details>\n<!-- /tal:check -->\n"
    assert details("answer", text=answer) == []
    # The slides that nothing names come first, and they fail.
    assert details("order", n=4, head="**In short.** It grows (slide 3).", text="\n\nIt is (3:00–8:01).\n") == [
        "slide 4 is neither cited nor listed in the not-covered section", one, TOO_LONG.format("3:00–8:01")]


def test_the_eight_longest_stretches_are_named(tmp_path):
    u = stretch_unit(tmp_path, halves(180, 3600))
    starts = range(180, 48 * 60 + 1, 300)
    left = [(start, start + 100 + 10 * k) for k, start in enumerate(starts)]
    assert len(left) == 10 and left[-1] == (2880, 3070)
    edges = [180, *(t for span in left for t in span), 3330, 3330, 3600]
    cited = [(a, b) for a, b in zip(edges[::2], edges[1::2]) if a < b]
    text = "\n".join(f"The rate is fixed ({a // 60}:{a % 60:02d}–{b // 60}:{b % 60:02d})." for a, b in cited)
    c = coverage_with(u, f"\n\n{text}\n")
    assert c["status"] == "WARN"
    (line,) = c["details"]
    assert line.startswith("the recording at 13:00–15:00, 18:00–20:10, ")
    assert line.endswith(", 48:00–51:10 (and 2 more) is neither cited nor listed in the not-covered section")
    assert line.count("–") == 8


def test_of_equal_stretches_the_earlier_is_named(tmp_path):
    u = stretch_unit(tmp_path, halves(180, 1950) + [(1950, 1960)])
    # Nine stretches of 180 seconds, with 20 seconds cited between them.
    text = " ".join(f"({t // 60}:{t % 60:02d}–{(t + 20) // 60}:{(t + 20) % 60:02d})" for t in range(360, 1960, 200))
    (line,) = coverage_with(u, f"\n\nThe rate is fixed {text}.\n")["details"]
    assert line.startswith("the recording at 3:00–6:00, 6:20–9:20, ")
    assert line.endswith(", 26:20–29:20 (and 1 more) is neither cited nor listed in the not-covered section")


def test_silence_is_no_stretch(tmp_path):
    cited = "\n\nThe rate is fixed (3:00–5:00).\n"
    assert coverage_with(stretch_unit(tmp_path / "a", [*halves(180, 300), (600, 640)]), cited) == COVERED
    assert coverage_with(stretch_unit(tmp_path / "b", [*halves(180, 300), (600, 700)]), cited) == left_out(
        "10:00–11:40")


def test_nothing_is_missing_before_the_first_word(tmp_path):
    u = copy_fixture("ok", tmp_path / "a")
    empty_transcript(u)
    add_segment(u, 600, 700, "Good morning.")
    assert coverage_with(u, "\n\nThe rate is fixed (10:00–11:40).\n") == COVERED
    u = long_unit(tmp_path / "b")
    path = UnitPaths(u).plan
    _write_json(path, {**_read_json(path), "duration_s": 1200})
    assert coverage_with(u, f"\n\nThe rate is fixed {ALL_OF_IT}.\n") == COVERED


def test_the_stretch_line_comes_after_the_slides(tmp_path):
    u = long_unit(tmp_path)
    change_page(u, 1, has_picture=True, image="page-001.png")
    path = UnitPaths(u).pages
    _write_json(path, [*_read_json(path), {"n": 4, "label": "4", "text": "Annuities", "image": None}])
    assert coverage_with(u) == {"name": "coverage", "status": "FAIL", "details": [
        "slide 4 is neither cited nor listed in the not-covered section",
        "section 'Interest on interest' rests on slide 1, which holds a picture, and shows none",
        *left_out("3:00–10:00")["details"]]}


def test_a_slides_only_unit_has_no_stretch(tmp_path):
    assert coverage_with(copy_fixture("slides_only", tmp_path)) == COVERED
    u = long_unit(tmp_path)
    empty_transcript(u)
    assert coverage_with(u) == COVERED
    UnitPaths(u).transcript.unlink()
    assert coverage_with(u) == COVERED


LINKED = "[3:00](https://www.youtube.com/watch?v=x&t=180s)–8:00, 8:00–10:00"
PICTURE = "![A chart](figures/a.png)"


@pytest.mark.parametrize("text, reached", [
    (f"> The rate is fixed. {ALL_OF_IT}", True),
    (f"> [!NOTE]\n> The rate is fixed. {ALL_OF_IT}", True),
    (f"| Rate | Where |\n|---|---|\n| fixed | {ALL_OF_IT} |", True),
    (f"<details><summary>Answer</summary>\n\nThe rate is fixed {ALL_OF_IT}.\n\n</details>", True),
    (f"{PICTURE}\n\n*The rate is fixed {ALL_OF_IT}.*", True),
    ("The rate is fixed (~3:00–8:00, 8:00–10:00).", True),
    (f"The rate is fixed ({LINKED}).", True),
    ("The rate is fixed (8:00–3:00, 10:00–8:00).", True),
    (f"`{ALL_OF_IT}`", False),
    (f"<!-- tal:pretest -->\n1. Why?\n\n<details><summary>Answer</summary>\n\nSo {ALL_OF_IT}.\n\n</details>\n"
     "<!-- /tal:pretest -->", False),
    (f"<!-- tal:errata -->\n> [!CAUTION]\n> | Time | Heard |\n> |---|---|\n> | {ALL_OF_IT} | rat |\n"
     "<!-- /tal:errata -->", False),
    (f"## Rates\n\n*({LINKED})*\n\nThe rate is fixed.", False),
], ids=["blockquote", "note", "table", "answer", "caption", "estimated", "linked", "backwards", "code", "pretest",
        "errata", "anchor"])
def test_which_citations_reach_the_recording(tmp_path, text, reached):
    u = long_unit(tmp_path)
    if "tal:pretest" in text:  # at most one in a note
        path = UnitPaths(u).explanation
        md = path.read_text(encoding="utf-8")
        start, end = md.index("<!-- tal:pretest -->"), md.index("<!-- /tal:pretest -->")
        path.write_text(md[:start] + md[end + len("<!-- /tal:pretest -->"):], encoding="utf-8", newline="\n")
    assert coverage_with(u, f"\n\n{text}\n") == (COVERED if reached else left_out("3:00–10:00"))


def test_anchor_lines_and_quiz_answers_reach_nothing(tmp_path):
    missing = left_out("3:00–10:00")
    anchor = f"\n\n## Rates\n\n*(slide 1, {ALL_OF_IT[1:]}*\n\nThe rate is fixed.\n"
    assert coverage_with(long_unit(tmp_path / "a"), anchor) == missing
    assert coverage_with(long_unit(tmp_path / "b"), anchor.replace("## Rates", "### Worked example: rates")) == missing
    check = (f"\n\n<!-- tal:check -->\n1. Why?\n\n<details><summary>Answer</summary>\n\nSo {ALL_OF_IT}.\n\n"
             "</details>\n<!-- /tal:check -->\n")
    assert coverage_with(long_unit(tmp_path / "c"), check) == missing
    sentence = f"\n\n## Rates\n\nThe rate is fixed (slide 1, {ALL_OF_IT[1:]}.\n"
    assert coverage_with(long_unit(tmp_path / "d"), sentence) == COVERED
    # A line of nothing but citations below a paragraph is none either.
    second = f"\n\n## Rates\n\nThe rate is fixed.\n\n*(slide 1, {ALL_OF_IT[1:]}*\n"
    assert coverage_with(long_unit(tmp_path / "e"), second) == missing


def test_a_time_belongs_to_the_segment_that_starts_in_its_second(tmp_path):
    u = stretch_unit(tmp_path, [(180, 300.6), (300.6, 420), (420, 430)])
    assert coverage_with(u, "\n\nThe rate is fixed (3:00) for the year (5:00).\n") == COVERED


def test_the_times_that_are_named_settle_the_stretch(tmp_path):
    spans = [(180, 200.4), (200.4, 299.8), (299.8, 330.7), (330.7, 420)]
    cited = "\n\nThe rate is fixed (3:00) for the year (4:59) or two (5:30).\n"
    u = stretch_unit(tmp_path / "a", spans)
    assert coverage_with(u, cited) == left_out("3:20–4:59")
    assert coverage_with(u, "\n\nThe rate is fixed (3:20–4:59).\n") == COVERED
    u = stretch_unit(tmp_path / "b", spans)
    replace_in_note(u, "- slide 3\n", "- slide 3\n- 3:20–4:59: a film\n")
    assert coverage_with(u, cited) == COVERED


@pytest.mark.parametrize("spans", [
    [(180, 300.6), (600.2, 640)],
    [*((t + 0.2, t + 0.7) for t in range(180, 301)), (600.2, 640)],  # a segment for each word
], ids=["sentence", "words"])
def test_the_rest_of_a_cited_second_is_no_speech(tmp_path, spans):
    u = stretch_unit(tmp_path, spans)
    assert coverage_with(u, "\n\nThe rate is fixed (3:00–5:00).\n") == COVERED


def test_segments_shorter_than_a_second_are_speech(tmp_path):
    u = stretch_unit(tmp_path, [(t + 0.2, t + 0.7) for t in range(180, 301)])
    assert coverage_with(u) == left_out("3:00–5:00")


@pytest.mark.parametrize("line, details", [
    ("- 3:00–10:00: a film", []),
    ("- 3:00 - 10:00: a film", []),
    ("- 3:00—10:00: a film", []),
    ("- ([3:00](https://www.youtube.com/watch?v=x&t=180s)–10:00): a film", []),
    ("- 3:00: the lights went out", left_out("3:30–10:00")["details"]),
    ("- 3:00\n- 10:00", left_out("3:30–10:00")["details"]),
])
def test_a_range_in_the_not_covered_section_is_no_stretch(tmp_path, line, details):
    u = long_unit(tmp_path)
    replace_in_note(u, "- slide 3\n", f"- slide 3\n{line}\n")
    assert entry(run_verify(u), "coverage")["details"] == details


def test_a_range_past_the_hour_in_the_not_covered_section(tmp_path):
    u = stretch_unit(tmp_path, [(3600, 3723), (3723, 3900)])
    replace_in_note(u, "- slide 3\n", "- slide 3\n- 1:02:03 - 1:05:00: a film\n")
    assert coverage_with(u) == left_out("1:00:00–1:02:03")


# ---- an insertion inside a word of a quotation ----


CLINIC = ("The unit of randomization is the clinic, and the rate rises every year. The value n1 is small. "
          "It stays unresolved for years. The cost is rising in every region we measured.")
NO_PART = "has no part of three words or six CJK characters to check"


@pytest.mark.parametrize("quote, cited, status, message", [
    ("[T]he unit of randomization is the clinic", "(2:59)", "PASS", None),
    ("the clinic, and the rate[s] rises every year", "(2:59)", "PASS", None),
    ("[A]n unit of randomization is the clinic", "(2:59)", "PASS", None),
    ("[A]n unit of randomization is the clinic, and the rate[s] rises every year", "(2:59)", "PASS", None),
    ("stays un[re]solved for years", "(2:59)", "PASS", None),
    ("[I]t's rising in every region we measured", "(2:59)", "PASS", None),
    ("[I]t’s rising in every region we measured", "(2:59)", "PASS", None),
    ("the unit of [r]andomi[z]ation is the clinic", "(2:59)", "PASS", None),
    ("[T]he unit of random[ization] is the clin[ic], and the rate rise[s] ever[y] year", "(2:59)", "PASS", None),
    ("[A]n unit of random[ization] is the clin[ic], and the rate[s] rises ever[y] year", "(2:59)", "FAIL",
     f"quote '[A]n unit of random[ization] is the clin…' cited (2:59) {NOT_FOUND}"),
    ("[T]he unit of analysis is the village", "(2:59)", "FAIL",
     f"quote '[T]he unit of analysis is the village' cited (2:59) {NOT_FOUND}"),
    ("[T]he unit of randomization is the clinic", "(0:30)", "WARN",
     "quote '[T]he unit of randomization is the clini…' is not at (0:30); found at 2:58"),
    ("rat[e] of [c]hange", "(2:59)", "FAIL", f"quote 'rat[e] of [c]hange' cited (2:59) {NOT_FOUND}"),
    ("value n[1] is small", "(2:59)", "WARN", f"quote 'value n[1] is small' cited (2:59) {NO_PART}"),
    ("and [the rate] rises every", "(2:59)", "WARN", f"quote 'and [the rate] rises every' cited (2:59) {NO_PART}"),
    ("is [the] clinic, and", "(2:59)", "WARN", f"quote 'is [the] clinic, and' cited (2:59) {NO_PART}"),
])
def test_an_insertion_inside_a_word(tmp_path, quote, cited, status, message):
    u = copy_fixture("ok", tmp_path)
    add_segment(u, 178, 180, CLINIC)
    append_to_note(u, f'\n\nThe lecturer said "{quote}" {cited}.\n')
    r = run_verify(u)
    assert quote_source_details(r) == ([] if message is None else [message])
    assert entry(r, "citations")["status"] == status


def test_brackets_in_a_chinese_quotation_stay_a_mark(tmp_path):
    u = copy_fixture("ok", tmp_path)
    add_segment(u, 178, 180, "利率一旦变化时价格会下降。")
    append_to_note(u, "\n\n讲师说“利率一旦[上升]时价格会下降” (2:59)。\n")
    assert quote_source_details(run_verify(u)) == []
    append_to_note(u, "\n\n讲师说“利率一旦[变化]时价格” (2:59)。\n")
    r = run_verify(u)
    assert entry(r, "citations")["status"] == "WARN"
    assert quote_source_details(r) == [f"quote '利率一旦[变化]时价格' cited (2:59) {NO_PART}"]


# ---- numbers read whole; the numbers of charts ----


def numbers_of(tmp_path, said, sentence):
    """Local helper: the numbers entry when a segment says ``said`` and the note adds ``sentence``."""
    u = copy_fixture("ok", tmp_path)
    add_segment(u, 170, 175, said)
    append_to_note(u, f"\n\n{sentence}\n")
    return entry(run_verify(u), "numbers")


ALL_NUMBERS_MEET = {"name": "numbers", "status": "PASS", "details": []}


@pytest.mark.parametrize("said, written, missing", [
    ("£1,250", "£1,900", ("£1,250", "£1,900")),
    ("1,000 years", "3,000 years", ("1,000 years", "3,000 years")),
    ("$2.5 billion", "\\$2.5 million", ("$2.5 billion", "$2.5 million")),
    ("$2.5bn", "\\$2,500 million", None),
    ("$2.5 billion", "\\$25亿", None),
    ("£1.10", "£1.1", None),
    ("5.0%", "5%", None),
    ("$1.5 trillion", "\\$1.5万亿", None),
    ("$3 million", "\\$3百万", None),
    ("$300 billion", "\\$3千亿", None),
    ("$2.5 billion", "\\$2.5B", None),
    ("$2.5 billion", "\\$2.5bn的市场", None),
    ("$5 million", "\\$5M", None),
    ("$2 thousand", "\\$2K", None),
    ("$5meals", "\\$5", None),
    ("$25億", "\\$2.5 Billion", None),
    ("1,000 years", "1000 years", None),
    ("€3,5 and 3,5%, 百分之3,5", "nothing", None),
    ("€35,5 and €1,250,5 and €1.25,3 and 1,0005 years", "nothing", None),
    ("$5 m", "\\$5", None),
    ("$5 millionaires", "\\$5", None),
    ("百分之1.50", "1.5%", None),
])
def test_amounts_and_large_numbers_are_read_whole(tmp_path, said, written, missing):
    assert numbers_of(tmp_path, f"It was {said}, they said.", f"It was {written} (2:52).") == (
        ALL_NUMBERS_MEET if missing is None else {"name": "numbers", "status": "WARN", "details": [
            f"in the sources, not in the note: {missing[0]}", f"in the note, not in the sources: {missing[1]}"]})


def test_fractions_powers_and_signs_are_no_digits(tmp_path):
    said = "The exam lasts 2½ hours and costs $2½. ①5% a year, 10² years, 7 minutes¹."
    assert numbers_of(tmp_path, said, "It is 5%, and 7 minutes (2:52).") == ALL_NUMBERS_MEET


@pytest.mark.parametrize("sentence, citations, numbers", [
    ("The Sun lives $10^{10}$ years (slide 1).", "PASS", "PASS"),
    ('"The Sun lives $10^{10}$ years" (slide 1).', "PASS", "PASS"),
    ("The Sun lives 1010 years (slide 1).", "PASS", "WARN"),
])
def test_a_power_of_a_slide_is_no_other_number(tmp_path, sentence, citations, numbers):
    u = copy_fixture("ok", tmp_path)
    change_page(u, 1, text="The Sun lives 10^{10} years")
    append_to_note(u, f"\n{sentence}\n")
    result = run_verify(u)
    assert entry(result, "citations")["status"] == citations
    assert entry(result, "numbers")["status"] == numbers


def chart_unit(tmp_path, has_picture=True):
    """Local helper: the ok unit with a chart on slide 2 whose marks are in the slide's text."""
    u = copy_fixture("ok", tmp_path)
    text = next(p for p in _read_json(UnitPaths(u).pages) if p["n"] == 2)["text"]
    change_page(u, 2, text=text + "\n10% 20% $1", has_picture=has_picture or None)
    add_segment(u, 170, 175, "it is 20% here")
    return u


def test_numbers_of_a_chart_page_are_not_asked_for(tmp_path):
    asked = "in the sources, not in the note: "
    u = chart_unit(tmp_path / "chart")
    assert entry(run_verify(u), "numbers")["details"] == [asked + "20%"]
    append_to_note(u, "\n\nOne group stands at 10% (slide 1).\n")
    assert entry(run_verify(u), "numbers")["details"] == [asked + "20%"]
    u = chart_unit(tmp_path / "words", has_picture=False)
    assert entry(run_verify(u), "numbers")["details"] == [asked + "20%", asked + "10%", asked + "$1"]


SHARE = "Of the first group 64% came (slide 2)."


@pytest.mark.parametrize("text, has_picture, listed", [
    (SHARE, True, False),
    (SHARE.replace("slide 2", "slides 1–2"), True, False),
    (SHARE.replace("(slide 2)", "(slide 1)"), True, True),
    (SHARE.replace(" (slide 2)", ""), True, True),
    (f"{SHARE}\n\nSo 64% is a lot.", True, True),
    (SHARE, False, True),
    (f"- {SHARE}\n- The others: 64%.", True, False),
    ("- Of the first group 64% came\n  (slide 2).", True, False),
    ("| Group | Share |\n|---|---|\n| first | 64% (slide 2) |", True, False),
    ("| Group | Share |\n|---|---|\n| first | 64% |\n| second | (slide 2) |", True, False),
    ("> [!WARNING]\n> Not 64% of all.\n> See the chart (slide 2).", True, False),
    ("> It was 64% then\n\n(slide 2)", True, False),
    ("Of the first group 64% came, as in\n$$\nx\n\ny\n$$\n(slide 2).", True, False),
    (f"{SHARE}\n\n> [!NOTE]\n> That is 64% of ten.", True, False),
    # A formula over several lines does not end its callout, blockquote, list item or paragraph.
    ("> [!WARNING]\n> Of the group 64% came.\n> $$\n> x\n> $$\n> See the chart (slide 2).", True, False),
    ("> [!WARNING]\n> Of the group 64% came.\n> $$\n> x\n> $$\n> See the chart (slide 1).", True, True),
    ("> It was 64% then\n> $$\n> x\n> $$\n\n(slide 2)", True, False),
    ("- Of the group 64% came, as in\n  $$\n  x\n  $$\n  (slide 2).", True, False),
    ("- Of the group 64% came, as in\n  $$\n  x\n\n  y\n  $$\n  (slide 2).", True, False),
    ("- Of the group 64% came, as in\n  $$\n  x\n  $$\n- See the chart (slide 2).", True, False),
    # A number has the slide of its own citation, and where that names none the one the section named last.
    ("Of the group 64% came (slide 1). See the chart (slide 2).", True, True),
    ("See the chart (slide 2). Of the group 64% came (slide 1).", True, True),
    ("See the chart (slide 2). Of the group 64% came (2:40).", True, False),
    ("See the chart (slide 2).\n\nOf the group 64% came (2:40).", True, False),
    ("See the chart (slide 2).\n\n## Next\n\nOf the group 64% came (2:40).", True, True),
    ("See the chart (slide 2).\n\n| a | b |\n|---|---|\n| 1 | 64% |", True, False),
    (f"{SHARE}\n\n> [!NOTE]\n> By the rule\n> $$\n> x\n> $$\n> that is 64% of ten.", True, False),
    ("Of the first group 64% came, as in\n$$\nx\n> y\n$$\n(slide 2).", True, False),
])
def test_a_number_read_off_a_chart_is_not_called_invented(tmp_path, text, has_picture, listed):
    u = copy_fixture("ok", tmp_path)
    if has_picture:
        change_page(u, 2, has_picture=True)
    append_to_note(u, f"\n\n{text}\n")
    r = run_verify(u)
    warns = {"name": "numbers", "status": "WARN", "details": ["in the note, not in the sources: 64%"]}
    assert entry(r, "numbers") == (warns if listed else ALL_NUMBERS_MEET)
    # What is not called invented is named, to be compared with the picture.
    assert r["measures"]["read_off_pictures"] == ([] if listed else ["64%"])
    printed = format_measures(r["measures"])
    assert printed.endswith("(<= 16)" if listed else "(<= 16); read off a picture, compare with it: 64%")


def test_numbers_read_off_pictures_stand_in_note_order(tmp_path):
    u = copy_fixture("ok", tmp_path)
    change_page(u, 2, has_picture=True)
    append_to_note(u, "\n\nOf the group 64% came, and 41% later (slide 2). Of the rest it is 23% (tutor).\n")
    r = run_verify(u)
    assert r["measures"]["read_off_pictures"] == ["64%", "41%"]
    assert format_measures(r["measures"]).endswith("; read off a picture, compare with it: 64%, 41%")


def test_a_formula_that_ends_in_a_row_break_is_a_formula(tmp_path):
    u = copy_fixture("ok", tmp_path)
    append_to_note(u, "\n\nThe wait is $$\\text{5 years} \\\\$$ in all (slide 1).\n")
    assert entry(run_verify(u), "numbers") == ALL_NUMBERS_MEET


# ---------------------------------------------------------------- key frames of a recording


def key_frame(n, seconds, text=""):
    """Local helper: the entry of pages.json for key frame ``n``."""
    return {"n": n, "label": None, "text": text, "image": f"../keyframes/frame-{n:03d}.jpg", "time": seconds}


def board_unit(tmp_path, pages, text):
    """Local helper: the ok unit as an hour's recording with ``pages``; its note says only ``text``."""
    u = copy_fixture("ok", tmp_path)
    paths = UnitPaths(u)
    plan = _read_json(paths.plan)
    plan["duration_s"] = 3600
    _write_json(paths.plan, plan)
    _write_json(paths.pages, pages)
    paths.explanation.write_text(f"# At the board\n\n## A theorem\n\n{text}\n", encoding="utf-8", newline="\n")
    return u


ALL_THAT_IS_SAID = "(0:00–3:00)"  # reaches the whole transcript of the ok unit


def test_no_key_frame_has_to_be_cited(tmp_path):
    pages = [key_frame(1, 60.0), key_frame(2, 300.0, "Theorem"), key_frame(3, 700.0), key_frame(4, 1100.0),
             {"n": 5, "label": None, "text": "Proof", "image": "photo-005.jpg", "time": 1200.0}]
    text = f"The theorem stands on the board {ALL_THAT_IS_SAID}."
    missing = "slide 5 is neither cited nor listed in the not-covered section"
    u = board_unit(tmp_path / "cited", pages, text)
    assert entry(run_verify(u), "coverage") == {"name": "coverage", "status": "FAIL", "details": [missing]}

    # Named in In short alone, a key frame is not asked for either; the photo is.
    u = board_unit(tmp_path / "head", pages, text)
    replace_in_note(u, "# At the board\n", "# At the board\n\nThe theorem and its proof (slides 2–5).\n")
    apart = ("slide 5 is named only in In short or on a line of its own: cite it where the text uses it, "
             "or list it as not covered")
    assert entry(run_verify(u), "coverage") == {"name": "coverage", "status": "WARN", "details": [apart]}


def test_a_key_frame_cited_as_a_slide(tmp_path):
    def citations(name, pages, text):
        return entry(run_verify(board_unit(tmp_path / name, pages, text)), "citations")

    def warns(detail):
        return {"name": "citations", "status": "WARN", "details": [detail]}

    two = [key_frame(8, 378.0), key_frame(9, 400.0), key_frame(57, 1924.0)]
    assert citations("one", two, "The claim (slide 8). Its proof (slide 8, 6:00).") == warns(
        "slide 8 is a key frame: cite its time, 6:18, which the learner can open")
    assert citations("two", two, "The claim (slide 57). Its proof (slide 8).") == warns(
        "slides 8, 57 are key frames: cite their times, 6:18, 32:04, which the learner can open")
    ten = ", ".join(map(str, range(1, 11)))
    times = ", ".join(f"{n}:00" for n in range(1, 11))
    many = [key_frame(n, 60.0 * n) for n in range(1, 15)]
    assert citations("many", many, "The proof (slides 1–14).") == warns(
        f"slides {ten}, and 4 more are key frames: cite their times, {times}, and 4 more, which the learner can open")
    assert citations("ten", many, "The proof (slides 1–10).") == warns(
        f"slides {ten} are key frames: cite their times, {times}, which the learner can open")
    # Before the recording is acquired the unit is still slides-only, and a time citation would be a FAIL there.
    u = copy_fixture("slides_only", tmp_path / "early")
    _write_json(UnitPaths(u).pages, [key_frame(n, 60.0 * n) for n in range(1, 10)])
    assert not any("key frame" in d for d in entry(run_verify(u), "citations")["details"])
    # A photo of the board is a page, with a time or without.
    photo = {"n": 1, "label": None, "text": "Proof", "image": "photo-001.jpg", "time": 60.0}
    assert citations("photo", [photo], "The proof (slide 1).") == {"name": "citations", "status": "PASS", "details": []}


THEOREM = "The set of real numbers is uncountable"
BOARDS = [key_frame(1, 60.0), key_frame(2, 300.0, f"Theorem. {THEOREM}"),
          key_frame(3, 700.0, "Assume that a list holds every number between zero and one"), key_frame(4, 1100.0)]


@pytest.mark.parametrize("quote, cited, status, message", [
    (THEOREM, "(2:00)", "PASS", None),
    (THEOREM, "(4:30)", "PASS", None),
    (THEOREM, "(5:50)", "PASS", None),
    (THEOREM, "(3:00–3:20)", "PASS", None),
    (THEOREM, "(slide 2)", "PASS", None),
    (THEOREM, "(6:01)", "WARN", "is not at (6:01); found at 5:00"),
    (THEOREM, "(9:00)", "WARN", "is not at (9:00); found at 5:00"),
    (THEOREM, "(slide 3)", "WARN", "is not at (slide 3); found at 5:00"),
    ("Every set of numbers can be counted", "(4:30)", "FAIL", "cited (4:30) is not in the transcript or the slides"),
])
def test_a_quotation_from_the_board_is_found_by_its_time(tmp_path, quote, cited, status, message):
    r = run_verify(board_unit(tmp_path, BOARDS, f'On the board stands "{quote}" {cited}.'))
    assert quote_source_details(r) == ([] if message is None else [f"quote '{quote}' {message}"])
    if "slide" not in cited:
        assert entry(r, "citations")["status"] == status


def test_the_board_is_read_without_a_transcript_too(tmp_path):
    def details(name, pages, text):
        u = board_unit(tmp_path / name, pages, text)
        UnitPaths(u).transcript.unlink()
        return quote_source_details(run_verify(u))

    assert details("there", BOARDS, f'On the board stands "{THEOREM}" (4:30).') == []
    assert details("elsewhere", BOARDS, f'On the board stands "{THEOREM}" (9:00).') == [
        f"quote '{THEOREM}' is not at (9:00); found at 5:00"]
    # Frames that nobody has read tell nothing about a quotation.
    unread = [key_frame(1, 60.0), key_frame(2, 300.0)]
    assert details("unread", unread, f'The lecturer says "{THEOREM}" (4:30).') == []


def test_a_photo_with_a_time_is_found_by_it_too(tmp_path):
    photos = [{"n": 1, "label": None, "text": THEOREM, "image": "photo-001.jpg", "time": 300.0},
              {"n": 2, "label": None, "text": "Assume that a list exists", "image": "photo-002.jpg", "time": None}]
    text = f'On the board stands "{THEOREM}" {{}}, and under it a proof (slides 1–2).'
    assert quote_source_details(run_verify(board_unit(tmp_path / "near", photos, text.format("(4:30)")))) == []
    assert quote_source_details(run_verify(board_unit(tmp_path / "far", photos, text.format("(9:00)")))) == [
        f"quote '{THEOREM}' is not at (9:00); found on slide 1"]


# ---- quotations that say something else than their source ----


SAME_RATE = "The rate is the same, the base is bigger, so the second year pays more."


def quoted(tmp_path, quote, cited, page=None, formulas=None):
    """Local helper: (status, quote_source details) of the ok unit with this quotation added to its note."""
    u = copy_fixture("ok", tmp_path)
    add_segment(u, 178, 180, SAME_RATE)
    if page is not None:
        change_page(u, 3, text=page, formulas=formulas)
    append_to_note(u, f"\n\nIt says {quote} {cited}.\n")
    r = run_verify(u)
    return entry(r, "citations")["status"], quote_source_details(r)


def test_a_quotation_in_typed_single_marks_is_looked_up(tmp_path):
    assert quoted(tmp_path / "a", f"'{SAME_RATE[:-1]}'", "(2:59)") == ("PASS", [])
    status, [detail] = quoted(tmp_path / "b", "'The rate is the same, the base is smaller'", "(2:59)")
    assert status == "FAIL" and NOT_FOUND in detail


def test_marks_that_open_no_quotation_hide_none(tmp_path):
    def details(name, text):
        u = copy_fixture("ok", tmp_path / name)
        add_segment(u, 178, 180, SAME_RATE)
        append_to_note(u, f"\n\n{text}\n")
        return quote_source_details(run_verify(u))

    assert details("transpose", r"$\hat\beta=(\mathbf{X}'\mathbf{X})^{-1}\mathbf{X}'y$ solves the normal equations "
                                r"$\mathbf{X}'\mathbf{X}b=\mathbf{X}'y$ (2:59).") == []
    assert details("right", 'A pipe of 5" wide.\n"The base is bigger, so the second year pays" is what he says (2:59).') == []
    [detail] = details("wrong", 'A pipe of 5" wide.\n"The base is smaller than before" is what he says (2:59).')
    assert NOT_FOUND in detail


@pytest.mark.parametrize("quote, missing", [
    ("The rate is the same … always smaller", "always smaller"),
    ("Never … the base is bigger", "never"),
    ("The rate is the same … is bigger", None),
    ("[T]he rate is the same … [and] base", None),
])
def test_a_short_part_must_stand_at_the_cited_place(tmp_path, quote, missing):
    expected = [] if missing is None else [f"quote '{quote}': its part '{missing}' is not at (2:59)"]
    assert quoted(tmp_path, f'"{quote}"', "(2:59)") == ("WARN" if missing else "PASS", expected)


SIGNS_PAGE = "P(A) < P(B) for every such event, and x ≥ 3 → the rate is −0.5 percent, well-known since 2008–2009"


@pytest.mark.parametrize("quote, same", [
    ("P(A) < P(B) for every such event", True),
    ("P(A)<P(B) for every such event, and x >= 3, the rate is -0.5 percent", True),
    ("percent, well known since 2008-2009", True),
    ("P(A) > P(B) for every such event", False),
    ("P(A) = P(B) for every such event", False),
    ("and x > 3 → the rate", False),
    ("the rate is 0.5 percent", False),
])
def test_the_signs_of_a_quotation_from_a_slide(tmp_path, quote, same):
    expected = [] if same else [f"quote '{quote}' has other signs (<, >, =, + or −) than (slide 3)"]
    assert quoted(tmp_path, f'"{quote}"', "(slide 3)", SIGNS_PAGE) == ("PASS" if same else "WARN", expected)


@pytest.mark.parametrize("page, quote, same", [
    ("(1+r) − 1 is the gain", "(1+r)-1 is the gain", True),
    ("(1+r)-1 is the gain", "(1+r) − 1 is the gain", True),
    ("so x > -1 holds here", "so x > 1 holds here", False),
    ("so x > 1 holds here", "so x > -1 holds here", False),
])
def test_a_minus_is_read_alike_however_it_is_spaced(tmp_path, page, quote, same):
    expected = [] if same else [f"quote '{quote}' has other signs (<, >, =, + or −) than (slide 3)"]
    assert quoted(tmp_path, f'"{quote}"', "(slide 3)", page) == ("PASS" if same else "WARN", expected)


ON_THE_BOARD = "We know x > 3 and the profit is always rising"


@pytest.mark.parametrize("sentence, slide_2, warns", [
    # The words are not on the slide at all: the page that the section names comes along with the time.
    ('The page is about compounding (slide 2). On the board stands "the profit is always rising" (1:35).', None, False),
    (f'On the board stands "{ON_THE_BOARD}" (slide 2, 1:35).', None, False),
    # The slide has another sign, and the board has the one of the quotation.
    (f'On the board stands "{ON_THE_BOARD}" (slide 2, 1:35).', ON_THE_BOARD.replace(">", "<"), False),
    (f'On the slide stands "{ON_THE_BOARD}" (slide 2).', ON_THE_BOARD.replace(">", "<"), True),
    (f'On the slide stands "{ON_THE_BOARD.replace(">", "=")}" (slide 2, 1:35).', ON_THE_BOARD.replace(">", "<"), True),
])
def test_the_signs_of_a_quotation_from_a_key_frame(tmp_path, sentence, slide_2, warns):
    u = copy_fixture("ok", tmp_path)
    pages = _read_json(UnitPaths(u).pages)
    _write_json(UnitPaths(u).pages, [*pages, key_frame(4, 100.0, ON_THE_BOARD)])
    if slide_2 is not None:
        change_page(u, 2, text=slide_2)
    append_to_note(u, f"\n\n{sentence}\n")
    assert [d for d in quote_source_details(run_verify(u)) if "other signs" not in d] == []
    assert len(quote_source_details(run_verify(u))) == warns


def test_signs_are_not_asked_of_what_was_said(tmp_path):
    page = "The rate is the same = the base is bigger"
    quote = f'"{SAME_RATE[:-1]}"'
    assert quoted(tmp_path / "a", quote, "(slide 3, 2:59)", page) == ("PASS", [])
    # An equation that is spelled in another way: the words around it decide.
    page, quote = r"If $a_{1}<b$ then the rate is fixed", r'"If $a_1<b$ then the rate is fixed"'
    assert quoted(tmp_path / "b", quote, "(slide 3)", page, 1) == ("PASS", [])


# ---- the first word of a sentence ----


def test_a_word_that_opens_a_sentence_is_no_part_of_the_name(tmp_path):
    u = copy_fixture("ok", tmp_path)
    add_segment(u, 178, 180, "keynes friedman python java alice pays bob bob gains monte carlo suppose theorem")
    append_to_note(u, "\n\nDid Keynes agree? When Friedman wrote, Keynes had died. Only Python has it. Unlike Java, "
                      "Python is slow. If Alice pays Bob, Bob gains. But Monte Carlo works. Suppose Alice pays (2:59).\n"
                      "\n- As Keynes said (2:59)\n\n| a | b |\n|---|---|\n| Unlike Java | x (2:59) |\n")
    assert entry(run_verify(u), "terms") == {"name": "terms", "status": "PASS", "details": []}
    append_to_note(u, "\n\nWhen Friedmann wrote, Bayes Theorem was old, and The Theorem too (2:59). Bayes Theorem holds.\n")
    assert terms_not_found(run_verify(u)) == ["When Friedmann", "Bayes Theorem", "The Theorem"]


def test_what_is_left_of_a_name_is_a_whole_word(tmp_path):
    u = copy_fixture("ok", tmp_path)
    add_segment(u, 178, 180, "Monitoring is Friedman's idea, and two Keynesians agreed; ask Nash.")
    append_to_note(u, "\n\nWhen Friedman wrote, it was new. When Keynesian ideas came, he left. But Nash stayed (2:59).\n")
    assert entry(run_verify(u), "terms") == {"name": "terms", "status": "PASS", "details": []}
    append_to_note(u, "\n\nWhen Ito wrote, it was new (2:59).\n")
    assert terms_not_found(run_verify(u)) == ["When Ito"]


# ---- Chinese ordinals, decades and school years ----


def test_chinese_ordinals_with_a_space_and_longer_words_are_no_amounts(tmp_path):
    u = copy_fixture("ok", tmp_path)
    add_segment(u, 178, 180, "In the 1990s it took 10 years.")
    append_to_note(u, "\n\n我们在第 7 周再见，第 4 天复习；20 世纪 90 年代，3 年级的学生，20 周年，18 周岁；第 10 年年末 (2:59)。\n")
    assert entry(run_verify(u), "numbers") == {"name": "numbers", "status": "PASS", "details": []}
    append_to_note(u, "\n\n等了 6 周 (2:59)。\n")
    assert entry(run_verify(u), "numbers")["details"] == ["in the note, not in the sources: 6 周"]


def test_a_spaced_ordinal_of_the_transcript_is_not_asked_for(tmp_path):
    u = copy_fixture("ok", tmp_path)
    add_segment(u, 178, 180, "我们在第 7 周再见。")
    assert entry(run_verify(u), "numbers") == {"name": "numbers", "status": "PASS", "details": []}


# ---- a reason in the not-covered section lists nothing ----


IN_A_REASON = "slide {} stands only in a reason of the not-covered section: give it an entry of its own"


@pytest.mark.parametrize("line, missing", [
    ("- slide 3: says the same as slide 4, unlike slides 5–6", [4, 5]),
    ("- slide 3：与 slide 4 相同\n- slide 5：2 道题", [4]),
    ("- **slides 3–4:** a joke, taken up on slide 5", [5]),
    ("- slide 3: a joke; slides 4–5: small talk", []),
    # Places side by side share the colon behind the last of them.
    ("- 0:00–0:20: a joke; slide 3 (0:21–0:30): small talk\n- slides 4–5", []),
    ("- 0:00–0:20: a joke; **slide 3**, slides 4–5 (0:21–0:30): small talk", []),
    ("- 0:00–0:20: a joke; slide 3 is one too, slides 4–5: small talk", [3]),
    # A line that begins no entry goes on with the one before it.
    ("- 0:00–0:20: says the same as\n  slide 3\n- slides 4–5", [3]),
    ("- 0:00–0:20: says the same\n\nslide 3\n\n| slides 4–5 | a joke |", []),
    ("Left out:\nslides\n3–5", []),
    ("- Jokes: 0:00–0:20; ads: slide 3\n- slides 4–5", [3]),
    ("- Left out: slide 3 and slides 4–5", []),
    ("- slide 3, slides 4-5: the title pages", []),
])
def test_a_slide_named_in_a_reason_is_not_listed(tmp_path, line, missing):
    assert entry(run_verify(five_slide_unit(tmp_path, line + "\n")), "coverage")["details"] == [
        IN_A_REASON.format(n) for n in missing]


@pytest.mark.parametrize("line, details", [
    ("- 3:00–5:00: a story, taken up again at 5:00–10:00", left_out("5:00–10:00")["details"]),
    ("- 3:00–5:00：故事，5:00–10:00 接着讲", left_out("5:00–10:00")["details"]),
    ("- 3:00–5:00: a story; 5:00–10:00: a film", []),
])
def test_a_time_named_in_a_reason_is_not_listed(tmp_path, line, details):
    u = long_unit(tmp_path)
    replace_in_note(u, "- slide 3\n", f"- slide 3\n{line}\n")
    assert entry(run_verify(u), "coverage")["details"] == details


# ---- what a note in another language writes alike, slides that are not there, answers and wrapped lines ----


NOT_APPLIED_NUMBERS = (
    "units of time, amounts of money and decimals: not applied for this language, compare them yourself")


@pytest.mark.parametrize("lang, right, wrong", [
    ("es", "Tras 5 años y 30 días, 3,5 % y 5 %, unos 100 €", "Tras 50 años, 6 %"),
    ("ru", "Через 5 лет и 30 дней, 3,5 % и 5 %, это 100 €", "Через 50 лет, 6 %"),
])
def test_numbers_compares_only_what_a_note_in_another_language_writes_alike(tmp_path, lang, right, wrong):
    said = "After 5 years and 30 days it is 3.5% and 5%, about €100."
    for i, (written, missing) in enumerate(((right, []), (wrong, [
            "in the sources, not in the note: 5%", "in the note, not in the sources: 6 %"]))):
        u = copy_fixture("ok", tmp_path / str(i))
        set_languages(u, lang)
        add_segment(u, 170, 175, said)
        append_to_note(u, f"\n\n{written} (2:52).\n")
        assert entry(run_verify(u), "numbers") == {
            "name": "numbers", "status": "WARN", "details": [*missing, NOT_APPLIED_NUMBERS]}


@pytest.mark.parametrize("lang, said, written, details", [
    # A separator may stand before decimals or thousands: such a percentage is not compared.
    ("es", "It is 3.125% and 0.125% here.", "Es 3,125 % y 0,125 %", []),
    ("es", "It is 1500% here.", "Es 1.500 % o 1500 %", []),
    ("en", "It is 3.125% here.", "It is 3,125 %", [
        "in the sources, not in the note: 3.125%", "in the note, not in the sources: 3,125 %"]),
    ("fr", "It is 1,000% here.", "C'est 1\u202f000 %, ou 1 000 000 %", []),
    ("de", "It is 1,000,000% here.", "Es sind 1.000.000 % oder 1'000 %", []),
    ("tr", "It is 5% and 7% here.", "Oran %5, sonra %7 ve %3,5", []),
    ("tr", "It is 5% here.", "Oran %6", [
        "in the sources, not in the note: 5%", "in the note, not in the sources: %6"]),
    ("es", "It is 5% here.", "Es %5", ["in the sources, not in the note: 5%"]),
])
def test_percentages_that_other_languages_write_in_their_own_way(tmp_path, lang, said, written, details):
    u = copy_fixture("ok", tmp_path)
    set_languages(u, lang)
    add_segment(u, 170, 175, said)
    append_to_note(u, f"\n\n{written} (2:52).\n")
    more = [] if lang == "en" else [NOT_APPLIED_NUMBERS]
    assert entry(run_verify(u), "numbers")["details"] == [*details, *more]


@pytest.mark.parametrize("lang", ["yue", "cmn", "zh"])
def test_numbers_reads_every_tag_of_chinese(tmp_path, lang):
    u = copy_fixture("ok", tmp_path)
    set_languages(u, lang)
    add_segment(u, 170, 175, "After 5 years it is 3.5%.")
    append_to_note(u, "\n\n5 年之后是 3.5% (2:52)。\n")
    assert entry(run_verify(u), "numbers") == {"name": "numbers", "status": "PASS", "details": []}
    append_to_note(u, "\n\n等了 6 周 (2:52)。\n")
    assert entry(run_verify(u), "numbers")["details"] == ["in the note, not in the sources: 6 周"]


def test_a_slide_below_the_first_one_of_the_deck_fails(tmp_path):
    u = copy_fixture("ok", tmp_path)
    for n in (1, 2, 3):
        change_page(u, n, label=str(40 + n))
    path = UnitPaths(u).explanation
    path.write_text("# A part\n\n## The rate\n\nIt is fixed (slides 41–43), as before (slide 7).\n",
                    encoding="utf-8", newline="\n")
    assert entry(run_verify(u), "citations")["details"] == ["slide 7 < 41"]


def test_banned_phrases_pair_quotation_marks_over_the_end_of_a_line(tmp_path):
    def details(name, text):
        u = copy_fixture("ok", tmp_path / name)
        append_to_note(u, f"\n\n{text}\n")
        return entry(run_verify(u), "banned_phrases")["details"]

    delve = ["banned phrase: delve"]
    assert details("wrapped", 'He says "the rate is the same, let us delve\ninto the base" (2:59).') == []
    assert details("box", '> [!WARNING]\n> He says "the rate, let us delve\n> into the base" (2:59).') == []
    assert details("own words", 'He says "the rate is the same\nhere" (2:59), so we delve into "the base".') == delve
    assert details("next paragraph", 'A pipe of "5 inches.\n\nWe delve into "the base".') == delve
    # The closing mark right behind an address, and the description of a picture.
    assert details("address", 'See "https://example.org/a" and then we delve into "the base".') == delve
    assert details("picture", "![We delve](figures/a.png)") == delve
    assert details("question", '<!-- tal:check -->\n1. He asks "will you\n   delve"?\n<!-- /tal:check -->') == []


def test_a_slide_cited_in_a_unit_without_slides_fails(tmp_path):
    u = copy_fixture("ok", tmp_path)
    UnitPaths(u).pages.unlink()
    e = entry(run_verify(u), "citations")
    assert e["status"] == "FAIL"
    assert [d for d in e["details"] if "no slides" in d] == [f"slide 1: {NO_SLIDES}"]


ANSWER = "He says \"{}\" ({})."


@pytest.mark.parametrize("section", ["pretest", "check"])
@pytest.mark.parametrize("answer, name, status", [
    (ANSWER.format("compounding means interest on interest", "1:35"), "citations", "PASS"),
    (ANSWER.format("compounding means interest on nothing", "1:35"), "citations", "FAIL"),
    (ANSWER.format("compounding means interest on interest", "0:05"), "citations", "WARN"),
    ("He says \"compounding means interest on interest\".", "structure", "FAIL"),
])
def test_quotations_in_the_answers_of_the_questions(tmp_path, section, answer, name, status):
    u = copy_fixture("ok", tmp_path)
    path = UnitPaths(u).explanation
    md = path.read_text(encoding="utf-8")
    old = {"pretest": "220.50", "check": "The effective annual rate of each account."}[section]
    assert md.count(old) == 1
    path.write_text(md.replace(old, answer), encoding="utf-8", newline="\n")
    before = measure_note(md, "en", "deep", 3)
    assert entry(run_verify(u), name)["status"] == status
    assert measure_note(path.read_text(encoding="utf-8"), "en", "deep", 3) == before  # no prose of the note


def test_a_question_and_the_other_marker_sections_hold_no_quotation(tmp_path):
    u = copy_fixture("ok", tmp_path)
    path = UnitPaths(u).explanation
    md = path.read_text(encoding="utf-8")
    md = md.replace("1. Someone invests", "1. A friend says \"the bank keeps all of it\". Someone invests")
    md = md.replace("- slide 3\n", "- slide 3: \"what the bank does at night\"\n")
    path.write_text(md, encoding="utf-8", newline="\n")
    r = run_verify(u)
    assert entry(r, "citations")["status"] == "PASS"
    assert not any("quote" in d for d in entry(r, "structure")["details"])


@pytest.mark.parametrize("text, details", [
    # The lines of a paragraph, a list item and a box are read as one text.
    ('He says "compounding means\ninterest on interest" (1:35), and the slide says "interest on the\ndeposit only" (slide 1).',
     []),
    ('- He says "compounding means\n  interest on interest" (1:35).', []),
    ('> [!WARNING]\n> He says "compounding means\n> interest on interest" (1:35).', []),
    ('He says "compounding means\ninterest on nothing" (1:35).',
     ["quote 'compounding means interest on nothing' cited (1:35) is not in the transcript or the slides"]),
    ('It is "compounding means\ninterest on interest" (0:05), and more\nof it (1:35).',
     ["quote 'compounding means interest on interest' is not at (0:05); found at 1:30"]),
    # A lone mark reaches no further than its paragraph, item or row.
    ('> [!WARNING]\n> A pipe of 5" is wide.\n>\n> He says "compounding means interest on interest" (1:35).', []),
    ('> [!WARNING]\n> - a pipe of 5"\n> - he says "compounding means interest on interest" (1:35)', []),
])
def test_a_quotation_goes_on_over_the_end_of_a_line(tmp_path, text, details):
    u = copy_fixture("ok", tmp_path)
    append_to_note(u, f"\n\n{text}\n")
    assert quote_source_details(run_verify(u)) == details


# ---- Task 20n: warnings that nobody could cure ----------------------------------------------

def test_a_slides_only_unit_is_not_warned_about_its_length(tmp_path):
    u = copy_fixture("slides_only", tmp_path)
    paths = UnitPaths(u)
    drop_duration(u)
    r = run_verify(u)
    assert not any(d.startswith("duration") for d in entry(r, "structure")["details"])
    assert not any("duration" in d for c in r["checks"] for d in c["details"])
    # a recording that came to nothing is another matter
    source = _read_json(paths.source)
    _write_json(paths.source, {**source, "kind": "local"})
    assert "duration: duration unknown: per-minute checks skipped" in entry(run_verify(u), "structure")["details"]


def test_a_quick_note_is_not_asked_for_every_number(tmp_path):
    u = copy_fixture("ok", tmp_path)
    add_segment(u, 170, 178, "We waited 17 weeks for it.")
    append_to_note(u, "\n\nIn practice it took 3 days (slide 1).\n")
    missing, invented = "in the sources, not in the note: 17 weeks", "in the note, not in the sources: 3 days"
    details = entry(run_verify(u), "numbers")["details"]
    assert missing in details and invented in details
    plan = _read_json(UnitPaths(u).plan)
    _write_json(UnitPaths(u).plan, {**plan, "goal": "quick"})
    assert entry(run_verify(u), "numbers") == {"name": "numbers", "status": "WARN", "details": [invented]}


def test_the_gate_says_what_quick_and_slides_alone_leave_out():
    from pathlib import Path

    gate = Path("skills/tutor-any-lecture/references/gate.md").read_text(encoding="utf-8")
    row = next(line for line in gate.splitlines() if line.startswith("| `numbers` |"))
    assert "at `quick`" in row
    paragraph = next(line for line in gate.splitlines() if line.startswith("**Unknown duration.**"))
    assert "slides alone" in paragraph and len(paragraph) <= 829


def terms_of(tmp_path, text, said=""):
    """The details of ``terms`` for the unit ``ok`` whose note ends with ``text`` and whose lecture ends with ``said``."""
    u = copy_fixture("ok", tmp_path)
    assert entry(run_verify(u), "terms")["details"] == []
    if said:
        add_segment(u, 170, 178, said)
    append_to_note(u, f"\n\n{text}\n")
    return entry(run_verify(u), "terms")["details"]


def test_a_term_is_shown_with_the_words_around_it(tmp_path):
    said = "not in the transcript or slides: "
    text = ("Every plant of the first cross looked the same, and the second Mendel's Law says that\npairs are split "
            "again at random when the plant grows (slide 1), as Mendel's Law is no Monte Carlo run.")
    assert terms_of(tmp_path / "a", text) == [
        f"""{said}Mendel's Law ("… the same, and the second Mendel's Law says that pairs are split …")""",
        f"""{said}Monte Carlo ("… 1), as Mendel's Law is no Monte Carlo run.")"""]
    for n, (words, shown) in enumerate({
        "Monte Carlo runs": "Monte Carlo runs",  # the whole paragraph
        "这一段讲的是一个很长很长的例子，它没有任何空格，所以在这里只能从中间切开Monte Carlo方法":
            "…一个很长很长的例子，它没有任何空格，所以在这里只能从中间切开Monte Carlo方法",
    }.items()):
        assert terms_of(tmp_path / str(n), words) == [f'{said}Monte Carlo ("{shown}")']


def test_the_words_round_a_term_are_at_most_60_characters(tmp_path):
    [detail] = terms_of(tmp_path, "abcd " * 30 + "Monte Carlo" + " efgh" * 30)
    before, after = re.fullmatch(r'.*\("… (.*)Monte Carlo(.*) …"\)', detail).groups()
    assert 50 <= len(before + after) <= 60 and set((before + after).split()) == {"abcd", "efgh"}


@pytest.mark.parametrize("text, terms", [
    ("The cross gives La F1 and then La F2 seeds.", ["La F1", "La F2"]),
    ("En el siglo XX y en el XIV la red creció. XX fue largo.", []),
    ("Siglo XX fue largo, y el siglo fue frío.", []),
    ("It was World War II, then came the MMX chip and the IIX.", ["World War II", "MMX", "IIX"]),
    ("The kings of the XIX, the XXI and the IV are here.", []),
    ("We read the CI and the ML of the MC, the CD and the DL are here.", ["CI", "ML", "MC", "CD", "DL"]),  # no numbers
    ("En los siglos XIX-XX, en los siglos XIX XX y en los siglos V-X la red creció.", []),
    ("It was World War II-III and the war of Louis XIV.", ["World War II-III", "Louis XIV"]),
    ("Unless X grows, the rest is small.", ["Unless X"]),  # one letter alone is no number
    ("It is Newton's method, and Today's Lecture is here; today's.", []),
    ("Keynes's General Theory is long.", ["General Theory"]),
    ("So the second Mendel’s Law holds.", ["Mendel’s Law"]),
    ("We look at Canada's GDP and at OPEC's CO2 in 2008.", ["GDP", "OPEC", "CO2"]),  # an abbreviation stands alone
    ("We look at Canada's M2 in 2008.", []),
])
def test_what_is_a_term(tmp_path, text, terms):
    details = terms_of(tmp_path, text)
    assert [re.match(r"[^:]*: (.*?) \(\"", d)[1] for d in details] == terms


@pytest.mark.parametrize("said", ["mendel's law", "Mendel’s laws", "the Mendel law"])
def test_a_law_by_its_owner_is_found_however_it_is_written(tmp_path, said):
    assert terms_of(tmp_path, "So the second Mendel's Law holds.", said) == []


@pytest.mark.parametrize("text, said, terms", [
    ("Here is Canada's Parliament.", "the Parliament of Canada met", []),
    ("Here is Canada’s Parliament.", "a parliament of the Canada of today", []),
    ("Here is IBM's Watson.", "we saw Watson by IBM", []),
    ("Here is Mendel's Law.", "Mendel grew peas, and this is a law of nature", ["Mendel's Law"]),  # both words, apart
    ("Here is Mendel's Law.", "an outlaw of Mendel and the law of Mendelssohn", ["Mendel's Law"]),  # whole words
])
def test_what_an_owner_has_is_found_the_other_way_round(tmp_path, text, said, terms):
    assert [re.match(r"[^:]*: (.*?) \(\"", d)[1] for d in terms_of(tmp_path, text, said)] == terms


def test_a_term_with_a_digit_is_found_in_the_sources(tmp_path):
    assert terms_of(tmp_path, "The cross gives La F1 seeds.", "we call it la F1") == []


@pytest.mark.parametrize("text, said", [
    ("We look at Canada's GDP in 2008.", "the GDP of Canada fell"),
    ("We hear Apple’s CEO speak.", "the CEO of Apple"),
])
def test_an_owner_before_an_abbreviation_makes_no_term(tmp_path, text, said):
    assert terms_of(tmp_path, text, said) == []


@pytest.mark.parametrize("said", [
    "Emissions of CO rose in H O too\n2 2",  # a PDF puts the subscripts on a line of their own
    "Emissions of CO 2 rose in H 2O too",
    "Emissions of CO 2, and H 2 O too",
    "Emissions of CO2 rose in H2O too",
])
def test_a_term_is_found_when_its_digits_stand_apart(tmp_path, said):
    assert terms_of(tmp_path, "The share of CO2 rose, and so did H2O and the CO2 Emissions.", said + ", CO emissions") == []


@pytest.mark.parametrize("text, said, term", [
    ("The cross gives La F1 seeds.", "la falla, la F2", "La F1"),
    ("The share of CO2 rose.", "the disco 2 and the cost", "CO2"),
    ("The share of H2O rose.", "with other words", "H2O"),
])
def test_a_term_with_digits_that_no_source_holds_is_named_whole(tmp_path, text, said, term):
    [detail] = terms_of(tmp_path, text, said)
    assert detail.startswith(f"not in the transcript or slides: {term} (")
