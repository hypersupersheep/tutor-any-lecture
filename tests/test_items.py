import dataclasses
import json

import pytest
from conftest import names_by_status, status_of

from tutor_any_lecture.cli import main
from tutor_any_lecture.items import (
    Item, assign_variants, find_item, load_items, next_items, validate_items,
)
from tutor_any_lecture.plan import Plan
from tutor_any_lecture.unit import UnitPaths

CHECKS = ["variants", "apply_share", "citation", "prompt_overlap",
          "tracked_leak", "tracked_vs_practice", "pretest_complete"]

# (concept, letter) -> (kind, prompt, answer). No prompt has an inner . ! or ?
# The variants of one concept are parallel: the same kind and form, other numbers or wording.
TRACKED = {
    ("c1", "A"): ("apply", "A sum of 200 is invested at 5% a year with yearly compounding; what is it worth two years later?",
                  "220 point 5"),
    ("c1", "B"): ("apply", "A deposit of 100 earns 10% a year compounded yearly, so what is the balance after two years?",
                  "121"),
    ("c1", "C"): ("apply", "Starting from 400 and growing 20% each year with interest reinvested, how much is there after two years?",
                  "576"),
    ("c2", "A"): ("apply", "If money earns 10% a year, what is 330 received a year from now worth at present?",
                  "300"),
    ("c2", "B"): ("apply", "At a rate of 5% a year, what is 210 due in one year worth today?",
                  "200"),
    ("c2", "C"): ("apply", "A payment of 104 arrives in twelve months and the yearly rate is 4%, so what is its value now?",
                  "100"),
    ("c3", "A"): ("apply", "Four yearly payments of 25 are made at year ends with no interest, so what is the stream worth today?",
                  "100"),
    ("c3", "B"): ("apply", "Three payments of 50 arrive at the end of each year and the rate is zero, so what are they worth today?",
                  "150"),
    ("c3", "C"): ("apply", "With a zero rate, what present value do five end-of-year payments of 10 have?",
                  "50"),
    ("c4", "A"): ("apply", "A loan quotes 8% a year charged twice a year; what effective annual rate does it carry?",
                  "8 point 16 percent"),
    ("c4", "B"): ("apply", "A card charges 1% per month, so what is its effective annual rate to the nearest tenth of a percent?",
                  "About 12 point 7 percent"),
    ("c4", "C"): ("apply", "A savings account pays 2% each quarter; what yearly rate does it really earn, to a tenth of a percent?",
                  "About 8 point 2 percent"),
    ("c5", "A"): ("recall", "What limit defines continuous compounding?",
                  "The limit of (1 + r/m)^m as m grows without bound"),
    ("c5", "B"): ("recall", "Which expression gives the growth of one unit over t years at a continuously compounded rate r?",
                  "e to the power rt"),
    ("c5", "C"): ("recall", "As interest is paid more and more often within a year, what does the compounding approach?",
                  "Continuous compounding"),
}
PRACTICE = [
    ("p1", "c1", "apply", "A balance doubles in eight years; roughly what yearly rate does that imply?",
     "About nine percent, by the rule of 72"),
    ("p2", "c3", "which_method", "Which tool values a level stream of payments most quickly?",
     "The annuity formula"),
]


def item(id, concept, kind, prompt, answer, variant):
    """Local helper: one Item; the citation names the concept's slide."""
    return Item(id=id, concept=concept, kind=kind, prompt=prompt, answer=answer,
                rubric="Full marks for the key idea", citation=f"(slide {concept[1:]})",
                difficulty=2, variant=variant)


def bank(tracked=TRACKED, practice=PRACTICE):
    """Local helper: a load_items-shaped dict built from the tables above."""
    out = {"tracked": {}, "practice": []}
    for (cid, letter), (kind, prompt, answer) in tracked.items():
        out["tracked"].setdefault(cid, {})[letter] = item(f"{cid}-{letter}", cid, kind, prompt, answer, letter)
    out["practice"] = [item(id, cid, kind, prompt, answer, None) for id, cid, kind, prompt, answer in practice]
    return out


def plan(concepts, lang):
    """Local helper: a Plan whose concepts are all tracked."""
    return Plan(course="C", unit="U1", goal="deep", content_type="concept", note_language=lang,
                lecture_language=lang, duration_s=180.0,
                outputs=["explanation", "pretest", "quiz", "cards", "map"], sections=[],
                concepts=[{"id": c, "name": c, "type": "definition", "citations": ["(slide 1)"]} for c in concepts],
                tracked=list(concepts), output_target="markdown")


ITEMS = bank()
# 8 of 17 items in APPLY_KINDS: every variant of c3 and c4 is labelled recall, as c5's are
ITEMS_MOSTLY_RECALL = bank(tracked={**TRACKED, **{(c, x): ("recall",) + TRACKED[(c, x)][1:]
                                                  for c in ("c3", "c4") for x in "ABC"}})
# c5-A reworded from the prose sentence "Letting the number of periods grow without bound gives
# continuous compounding, with growth factor e to the power rt"; c2-A keeps its apply item
ITEMS_COPYING_NOTE = bank(tracked={**TRACKED, ("c5", "A"): (
    "recall",
    "Letting the number of periods grow without bound gives continuous compounding with what growth factor?",
    "e to the power rt")})
PLAN = plan(["c1", "c2", "c3", "c4", "c5"], "en")

NOTE = """# Compound interest

## Growth of a deposit

Interest compounds when each period's interest joins the balance and starts to earn interest of its own (slide 1, 0:20). Over two years at ten percent, a deposit gains twenty-one percent rather than twenty (slide 1, 0:45).

## Discounting

A discount factor converts a future amount into its value today (slide 2, 1:05). At five percent, one unit due next year is worth about 95 cents now (slide 2, 1:30).

## Annuities

A level stream of payments made at regular dates is called an annuity (slide 3, 2:00). Its value is the sum of the discounted payments (slide 3, 2:20).

## Effective rates

The effective annual rate states the yearly growth once compounding within the year is counted (slide 4, 2:40). Monthly charges of one percent add up to more than twelve percent over a year (slide 4, 3:00).

## Continuous compounding

Letting the number of periods grow without bound gives continuous compounding, with growth factor e to the power rt (slide 5, 3:20).

<!-- tal:check -->
1. A balance doubles in eight years; roughly what yearly rate does that imply?
<details><summary>Answer</summary>About nine percent, by the rule of 72</details>
2. Which tool values a level stream of payments most quickly?
<details><summary>Answer</summary>The annuity formula</details>
<!-- /tal:check -->
"""

ZH_PLAN = plan(["c1"], "zh")
ZH_NOTE = "## 复利\n\n本金每一期都把利息并入下一期的本金(slide 1, 0:20)。利率越高,复利的效果越明显(slide 1, 0:40)。\n"
ZH_ITEMS_COPYING = bank(
    tracked={("c1", "A"): ("recall", "本金每一期都把利息并入下一期的本金吗？", "是"),
             ("c1", "B"): ("apply", "存入100元,年利率10%,按年复利,两年后余额是多少？", "121元"),
             ("c1", "C"): ("transfer", "为什么按月计息的贷款比按年计息的贷款更贵？", "利滚利的次数更多")},
    practice=[])


QUESTION_KEYS = ["id", "concept", "kind", "difficulty", "variant", "prompt"]
NEXT_NOTE = ("answers and rubrics are left out: after the learner has answered, "
             "run items get --unit DIR --id ID")


def pre_items(items, assignment):
    """Local helper: the pre variant of each assigned concept, in sorted concept-id order."""
    return [items["tracked"][cid][a["pre"]] for cid, a in sorted(assignment["concepts"].items())]


def with_pretest(md, printed):
    """Local helper: md with a pretest section printing these items first."""
    rows = "".join(f"{n}. {it.prompt}\n<details><summary>Answer</summary>{it.answer}</details>\n"
                   for n, it in enumerate(printed, 1))
    return f"<!-- tal:pretest -->\n{rows}<!-- /tal:pretest -->\n\n{md}"


def items_to_json(items):
    """Local helper: the on-disk form of a load_items-shaped dict."""
    return {"tracked": {cid: {letter: dataclasses.asdict(it) for letter, it in v.items()}
                        for cid, v in items["tracked"].items()},
            "practice": [dataclasses.asdict(it) for it in items["practice"]]}


def write_json(path, obj):
    """Local helper."""
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def unit_with_items(tmp_path, items=ITEMS, note=NOTE):
    """Local helper: a unit folder (name differs from plan.unit) with plan.json, items.json, explanation.md."""
    u = tmp_path / "课程 资料" / "第1周"
    u.mkdir(parents=True)
    p = UnitPaths(u)
    write_json(p.plan, dataclasses.asdict(PLAN))
    write_json(p.items, items_to_json(items))
    p.explanation.write_text(note, encoding="utf-8", newline="\n")
    return u


def test_assignment_deterministic():
    a = assign_variants(ITEMS, "C|U1")
    b = assign_variants(ITEMS, "C|U1")
    assert a == b and set(a["concepts"]["c1"].values()) == {"A", "B", "C"}


def test_apply_share_below_half_fails():
    assert status_of(validate_items(ITEMS_MOSTLY_RECALL, PLAN, NOTE, "en"), "apply_share") == "FAIL"


def test_prompt_copied_from_note_fails():
    results = validate_items(ITEMS_COPYING_NOTE, PLAN, NOTE, "en")
    assert status_of(results, "prompt_overlap") == "FAIL"
    details = next(r.details for r in results if r.name == "prompt_overlap")
    assert len(details) == 1
    assert details[0].startswith("c5-A: prompt overlaps the lecture prose at 0.86")


def test_cjk_overlap_uses_char_ngrams():
    assert status_of(validate_items(ZH_ITEMS_COPYING, ZH_PLAN, ZH_NOTE, "zh"), "prompt_overlap") == "FAIL"


def test_d1_without_variant_reports_missing():
    assert next_items(ITEMS, assign_variants(ITEMS, "s"), "d1") == []


def test_assign_reuses_existing_file(tmp_path):
    u = unit_with_items(tmp_path)
    path = UnitPaths(u).assignment
    assert main(["items", "assign", "--unit", str(u)]) == 0
    assert json.loads(path.read_text(encoding="utf-8"))["seed"] == "C|U1"
    edited = json.loads(path.read_text(encoding="utf-8"))
    edited["seed"] = "edited"
    write_json(path, edited)
    first = path.read_text(encoding="utf-8")
    assert main(["items", "assign", "--unit", str(u)]) == 0
    assert path.read_text(encoding="utf-8") == first
    assert main(["items", "assign", "--unit", str(u), "--force"]) == 0
    assert json.loads(path.read_text(encoding="utf-8"))["seed"] == "C|U1"


def test_clean_bank_passes():
    a = assign_variants(ITEMS, "C|U1")
    r = validate_items(ITEMS, PLAN, with_pretest(NOTE, pre_items(ITEMS, a)), "en", a)
    assert [x.name for x in r] == CHECKS
    assert names_by_status(r) == {"PASS": set(CHECKS)}
    r = validate_items(ITEMS, PLAN, NOTE, "en")
    assert names_by_status(r) == {"PASS": set(CHECKS)}
    assert [x.details for x in r if x.name == "pretest_complete"] == [["skipped: no assignment"]]
    assert [x.details for x in r if x.name == "tracked_leak"] == [["skipped: pretest part, no assignment"]]


def test_tracked_prompt_reused_as_practice_fails():
    reused = PRACTICE + [("p3", "c2", "transfer", TRACKED[("c2", "C")][1], "Discount both to today")]
    assert status_of(validate_items(bank(practice=reused), PLAN, NOTE, "en"), "tracked_vs_practice") == "FAIL"


def test_tracked_prompt_in_check_section_leaks():
    leak = NOTE + ("\n<!-- tal:check -->\n1. " + TRACKED[("c1", "B")][1]
                   + "\n<details><summary>Answer</summary>121</details>\n<!-- /tal:check -->\n")
    assert status_of(validate_items(ITEMS, PLAN, leak, "en"), "tracked_leak") == "FAIL"


def test_non_pre_variant_in_pretest_leaks():
    a = assign_variants(ITEMS, "C|U1")
    printed = pre_items(ITEMS, a)
    printed[0] = ITEMS["tracked"]["c1"][a["concepts"]["c1"]["post"]]
    md = with_pretest(NOTE, printed)
    assert status_of(validate_items(ITEMS, PLAN, md, "en", a), "tracked_leak") == "FAIL"
    assert status_of(validate_items(ITEMS, PLAN, md, "en"), "tracked_leak") == "PASS"


def test_pretest_missing_pre_prompt_warns():
    a = assign_variants(ITEMS, "C|U1")
    r = validate_items(ITEMS, PLAN, with_pretest(NOTE, pre_items(ITEMS, a)[1:]), "en", a)
    assert status_of(r, "pretest_complete") == "WARN"
    assert status_of(r, "tracked_leak") == "PASS"


def test_assignment_must_hold_the_tracked_concepts():
    def variants(assigned, items=ITEMS):
        (result,) = [r for r in validate_items(items, PLAN, None, "en", assigned) if r.name == "variants"]
        return result.status, result.details

    redraw = ("before the pretest has been asked, run `tutor-any-lecture items assign --unit DIR --force` and write "
              "the pretest section again; afterwards the tracked concepts stay as they were asked")
    a = assign_variants(ITEMS, "C|U1")
    assert variants(a) == ("PASS", [])
    # c5 got its variants after the assignment: no phase would ask it
    older = {"seed": "s", "concepts": {c: a["concepts"][c] for c in ("c1", "c2", "c3", "c4")}}
    assert variants(older) == ("FAIL", [f"c5: not in assignment.json, so it would never be asked; {redraw}"])
    # c5 took the place of c0
    replaced = {"seed": "s", "concepts": {**older["concepts"], "c0": a["concepts"]["c5"]}}
    assert variants(replaced)[1] == [
        f"c5: not in assignment.json, so it would never be asked; {redraw}",
        f"c0: in assignment.json but no longer tracked; {redraw}",
    ]
    # without its variants the concept is named once: a new draw would not help yet
    four = {**ITEMS, "tracked": {c: v for c, v in ITEMS["tracked"].items() if c != "c5"}}
    for assigned in (a, older):
        assert variants(assigned, four) == ("FAIL", ["c5: tracked in plan.json but has no variants in items.json"])


def test_a_replaced_concept_is_named_while_its_variants_remain():
    """The draw is made over items.json, so a concept left there would be asked again."""
    def variants(items, assigned):
        (result,) = [r for r in validate_items(items, newer, None, "en", assigned) if r.name == "variants"]
        return result.status, [d.split(":")[0] for d in result.details], result.details

    old = assign_variants(ITEMS, "C|U1")  # c1 to c5
    c6 = {letter: dataclasses.replace(it, id=f"c6-{letter}", concept="c6")
          for letter, it in ITEMS["tracked"]["c5"].items()}
    both = {**ITEMS, "tracked": {**ITEMS["tracked"], "c6": c6}}
    newer = dataclasses.replace(PLAN, tracked=["c1", "c2", "c3", "c4", "c6"])
    status, named, details = variants(both, old)
    assert (status, named) == ("FAIL", ["c6", "c5"])
    assert "take them out first, because the draw is made over items.json" in details[1]
    # a draw over both keeps c5, and the check still says so
    assert variants(both, assign_variants(both, "C|U1"))[:2] == ("FAIL", ["c5"])
    without = {**both, "tracked": {c: v for c, v in both["tracked"].items() if c != "c5"}}
    drawn = assign_variants(without, "C|U1")
    assert len(drawn["concepts"]) == 5
    assert variants(without, drawn)[:2] == ("PASS", [])


def test_find_item_and_get(tmp_path, capsys):
    assert find_item(ITEMS, "c2-B").variant == "B"
    assert find_item(ITEMS, "p1").variant is None
    with pytest.raises(KeyError):
        find_item(ITEMS, "nope")
    u = unit_with_items(tmp_path)
    assert load_items(UnitPaths(u).items) == ITEMS
    assert main(["items", "get", "--unit", str(u), "--id", "p1"]) == 0
    assert json.loads(capsys.readouterr().out) == dataclasses.asdict(ITEMS["practice"][0])
    assert main(["items", "get", "--unit", str(u), "--id", "nope"]) == 2


def test_items_next_prints_phase_items_missing(tmp_path, capsys):
    with_d = dict(TRACKED)
    with_d[("c1", "D")] = ("apply", "What does 1000 at 3% a year, compounded yearly, grow to over two years?", "1060 point 9")
    u = unit_with_items(tmp_path, items=bank(tracked=with_d))
    assert main(["items", "assign", "--unit", str(u)]) == 0
    capsys.readouterr()
    assert main(["items", "next", "--unit", str(u), "--phase", "d1"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["phase"] == "d1" and [i["id"] for i in out["items"]] == ["c1-D"]
    assert out["missing"] == ["c2", "c3", "c4", "c5"]
    assert list(out) == ["phase", "items", "missing", "note"]
    assert [list(i) for i in out["items"]] == [QUESTION_KEYS]
    assert out["note"] == NEXT_NOTE
    assert main(["items", "next", "--unit", str(u), "--phase", "pre"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert [i["concept"] for i in out["items"]] == ["c1", "c2", "c3", "c4", "c5"] and out["missing"] == []
    assert [list(i) for i in out["items"]] == [QUESTION_KEYS] * 5
    assert out["note"] == NEXT_NOTE


@pytest.mark.parametrize("phase", ["pre", "post", "d1", "d7", "d21", "practice"])
def test_items_next_gives_no_answer_away(tmp_path, capsys, phase):
    items = {"tracked": {}, "practice": [
        Item(f"p{n}", f"c{n}", "contrast", f"Practice question {n}?", f"the practice answer {n}",
             f"the practice rubric {n}", f"(slide 8{n})", 2, None)
        for n in range(1, 6)
    ]}
    for cid in ITEMS["tracked"]:
        items["tracked"][cid] = {
            letter: Item(f"{cid}-{letter}", cid, "apply", f"Question {letter} on {cid}?", f"the answer {cid}{letter}",
                         f"the rubric {cid}{letter}", f"(slide 9{n}, {cid}{letter})", 2, letter)
            for n, letter in enumerate("ABCDE")
        }
    u = unit_with_items(tmp_path, items=items)
    assert main(["items", "assign", "--unit", str(u)]) == 0
    capsys.readouterr()
    assert main(["items", "next", "--unit", str(u), "--phase", phase]) == 0
    printed = capsys.readouterr().out
    out = json.loads(printed)
    assert len(out["items"]) == 5 and out["note"] == NEXT_NOTE
    everything = [it for variants in items["tracked"].values() for it in variants.values()] + items["practice"]
    for it in everything:
        assert not any(secret in printed for secret in (it.answer, it.rubric, it.citation))
    for entry in out["items"]:
        whole = dataclasses.asdict(find_item(items, entry["id"]))
        assert entry == {key: whole[key] for key in QUESTION_KEYS}
        assert main(["items", "get", "--unit", str(u), "--id", entry["id"]]) == 0
        assert json.loads(capsys.readouterr().out) == whole


def test_items_next_without_items_has_no_note(tmp_path, capsys):
    u = unit_with_items(tmp_path)
    assert main(["items", "next", "--unit", str(u), "--phase", "d21"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out == {"phase": "d21", "items": [], "missing": ["c1", "c2", "c3", "c4", "c5"]}


def test_items_next_lists_the_practice_questions(tmp_path, capsys):
    """The practice list in the order of items.json; no assignment.json is needed."""
    items = {"tracked": ITEMS["tracked"], "practice": list(reversed(ITEMS["practice"]))}
    u = unit_with_items(tmp_path, items=items)
    assert not UnitPaths(u).assignment.exists()
    assert main(["items", "next", "--unit", str(u), "--phase", "practice"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert list(out) == ["phase", "items", "missing", "note"]
    assert out["phase"] == "practice" and [i["id"] for i in out["items"]] == ["p2", "p1"]
    assert [list(i) for i in out["items"]] == [QUESTION_KEYS] * 2
    assert out["missing"] == [] and out["note"] == NEXT_NOTE
    write_json(UnitPaths(u).items, items_to_json({**items, "practice": []}))
    assert main(["items", "next", "--unit", str(u), "--phase", "practice"]) == 0
    assert json.loads(capsys.readouterr().out) == {"phase": "practice", "items": [], "missing": []}


def test_items_next_help_names_practice(capsys):
    with pytest.raises(SystemExit):
        main(["items", "next", "--help"])
    text = " ".join(capsys.readouterr().out.split())
    assert ("pre (before the note), post (after it), or the review 1, 7 or 21 days later, "
            "or practice (the practice list)") in text


def test_items_help_says_which_command_shows_answers(capsys):
    with pytest.raises(SystemExit):
        main(["items", "--help"])
    text = " ".join(capsys.readouterr().out.split())
    assert "print the questions to ask in one phase, without their answers" in text
    assert "print one item by id, with its answer and rubric" in text


def test_malformed_assignment_structure_raises_value_error(tmp_path):
    with pytest.raises(ValueError, match="concepts"):
        validate_items(ITEMS, PLAN, NOTE, "en", {"seed": "s"})
    with pytest.raises(ValueError, match="post"):
        next_items(ITEMS, {"seed": "s", "concepts": {"c1": {"pre": "A"}}}, "post")
    u = unit_with_items(tmp_path)
    write_json(UnitPaths(u).assignment, {"seed": "s"})
    assert main(["items", "validate", "--unit", str(u)]) == 1
    assert main(["items", "next", "--unit", str(u), "--phase", "pre"]) == 1
    assert main(["items", "assign", "--unit", str(u)]) == 1


def test_validate_cli_exit_codes(tmp_path):
    u = unit_with_items(tmp_path)
    assert main(["items", "validate", "--unit", str(u)]) == 0
    write_json(UnitPaths(u).items, items_to_json(ITEMS_COPYING_NOTE))
    assert main(["items", "validate", "--unit", str(u)]) == 1


# ---- field types and unreadable files (Task 21) -----------------------------


def one_line_error(capsys):
    """Local helper: the captured stderr, asserting it is exactly one line and stdout is empty."""
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.endswith("\n") and captured.err.count("\n") == 1
    return captured.err


def items_json_with(field, value):
    """Local helper: the on-disk ITEMS with one field of tracked item c1-A replaced."""
    obj = items_to_json(ITEMS)
    obj["tracked"]["c1"]["A"][field] = value
    return obj


def test_load_items_rejects_null_citation(tmp_path):
    path = tmp_path / "items.json"
    write_json(path, items_json_with("citation", None))
    with pytest.raises(ValueError) as e:
        load_items(path)
    assert str(e.value).endswith("citation must be a string")


def test_load_items_rejects_non_string_prompt(tmp_path):
    path = tmp_path / "items.json"
    write_json(path, items_json_with("prompt", 5))
    with pytest.raises(ValueError):
        load_items(path)


def test_cli_items_validate_bad_types_is_one_line(tmp_path, capsys):
    u = unit_with_items(tmp_path)
    write_json(UnitPaths(u).items, items_json_with("citation", None))
    assert main(["items", "validate", "--unit", str(u)]) == 1
    assert one_line_error(capsys).startswith("items.json:")


def test_cli_items_not_utf8_is_one_line(tmp_path, capsys):
    u = unit_with_items(tmp_path)
    UnitPaths(u).items.write_bytes(b"\xff\xfe")
    assert main(["items", "validate", "--unit", str(u)]) == 1
    assert one_line_error(capsys).startswith("items.json")


def test_cli_assignment_not_utf8_is_one_line(tmp_path, capsys):
    u = unit_with_items(tmp_path)
    UnitPaths(u).assignment.write_bytes(b"\xff\xfe")
    assert main(["items", "next", "--unit", str(u), "--phase", "pre"]) == 1
    assert one_line_error(capsys).startswith("assignment.json")



# ---- rules that had no test (Task 21) ---------------------------------------


def _bad_kind(obj):
    obj["tracked"]["c1"]["A"]["kind"] = "essay"


def _wrong_keys(obj):
    del obj["practice"][0]["rubric"]


def _letter_f(obj):
    obj["tracked"]["c1"]["F"] = dict(obj["tracked"]["c1"]["A"], id="c1-F", variant="F")


def _other_concept(obj):
    obj["tracked"]["c1"]["A"]["concept"] = "c2"


def _practice_variant(obj):
    obj["practice"][0]["variant"] = "A"


def _duplicate_id(obj):
    obj["practice"][1]["id"] = "p1"


@pytest.mark.parametrize(
    "fault",
    [_bad_kind, _wrong_keys, _letter_f, _other_concept, _practice_variant, _duplicate_id],
    ids=["bad-kind", "wrong-keys", "letter-outside-A-E", "variant-of-other-concept",
         "practice-variant-not-null", "duplicate-id"],
)
def test_load_items_structural_faults(tmp_path, fault):
    obj = items_to_json(ITEMS)
    fault(obj)
    path = tmp_path / "items.json"
    write_json(path, obj)
    with pytest.raises(ValueError):
        load_items(path)


# ---- validate before the note exists (Task 23) -------------------------------


def test_cli_items_validate_without_note(tmp_path, capsys):
    u = unit_with_items(tmp_path, items=ITEMS_COPYING_NOTE)
    UnitPaths(u).explanation.unlink()
    assert main(["items", "assign", "--unit", str(u)]) == 0
    capsys.readouterr()
    assert main(["items", "validate", "--unit", str(u)]) == 0
    out = json.loads(capsys.readouterr().out)
    by_name = {r["name"]: r for r in out["results"]}
    skipped = ["skipped: explanation.md not written yet"]
    for name in ("prompt_overlap", "tracked_leak", "pretest_complete"):
        assert by_name[name] == {"name": name, "status": "PASS", "details": skipped}
    for name in ("variants", "apply_share", "citation", "tracked_vs_practice"):
        assert by_name[name]["details"] != skipped
    assert out["status"] == "PASS"


# ---- Task 28: the variants of one concept are parallel ---------------------------


def test_variants_of_one_concept_share_a_kind():
    assert status_of(validate_items(ITEMS, PLAN, NOTE, "en"), "variants") == "PASS"
    mixed = bank(tracked={**TRACKED, ("c3", "B"): ("transfer",) + TRACKED[("c3", "B")][1:]})
    r = validate_items(mixed, PLAN, NOTE, "en")
    assert status_of(r, "variants") == "FAIL"
    assert [x.details for x in r if x.name == "variants"] == [
        ["c3: variants differ in kind: A apply, B transfer, C apply"]
    ]
    # an optional D variant is a variant of the concept too
    with_d = bank(tracked={**TRACKED, ("c5", "D"): ("apply",) + TRACKED[("c5", "A")][1:]})
    assert [x.details for x in validate_items(with_d, PLAN, NOTE, "en") if x.name == "variants"] == [
        ["c5: variants differ in kind: A recall, B recall, C recall, D apply", "c5: variants A and D overlap at 1.00"]
    ]


def test_items_validate_checks_d_and_e_like_a_to_c(tmp_path, capsys):
    import shutil

    from conftest import fx

    u = tmp_path / "unit"
    shutil.copytree(fx("units", "ok"), u)
    path = UnitPaths(u).items
    data = json.loads(path.read_text(encoding="utf-8"))
    ci = data["tracked"]["compound-interest"]
    ci["D"] = {**ci["A"], "id": "ci-D", "variant": "D", "kind": "apply", "citation": "",
               "prompt": "Which grows faster over a decade: simple growth at nine or compound growth at eight?"}
    ci["E"] = {**ci["A"], "id": "ci-E", "variant": "E", "kind": "apply", "citation": "(slide 1)"}
    write_json(path, data)
    assert main(["items", "validate", "--unit", str(u)]) == 1
    capsys.readouterr()
    from tutor_any_lecture.items import validate_unit

    results = validate_unit(u)
    details = {r.name: r.details for r in results}
    assert "ci-D: empty citation" in details["citation"]
    assert "compound-interest: variants A and E overlap at 1.00" in details["variants"]


def test_ok_fixture_variants_do_not_overlap(tmp_path):
    from conftest import fx

    from tutor_any_lecture.items import validate_unit

    assert status_of(validate_unit(fx("units", "ok")), "variants") == "PASS"


# ---- Task 20n: the questions come in the lecture's order -----------------------------------------

@pytest.mark.parametrize("phase", ["pre", "post", "d1", "d7", "d21"])
def test_items_next_follows_the_plan(tmp_path, capsys, phase):
    """plan.tracked first, then what plan.json does not name in the order of items.json."""
    letters = dict(zip("ABCDE", "ABCAB"))
    tracked = {cid: {new: dataclasses.replace(ITEMS["tracked"][cid][old], id=f"{cid}-{new}", variant=new)
                     for new, old in letters.items()} for cid in ("c5", "c3", "c1", "c4", "c2")}
    u = unit_with_items(tmp_path, items={"tracked": tracked, "practice": []})
    paths = UnitPaths(u)
    assert main(["items", "assign", "--unit", str(u)]) == 0

    def order():
        capsys.readouterr()
        assert main(["items", "next", "--unit", str(u), "--phase", phase]) == 0
        return [i["concept"] for i in json.loads(capsys.readouterr().out)["items"]]

    stored = json.loads(paths.plan.read_text(encoding="utf-8"))
    write_json(paths.plan, {**stored, "tracked": ["c4", "c2", "c5", "c1", "c3"]})
    assert order() == ["c4", "c2", "c5", "c1", "c3"]
    # a concept that the plan no longer tracks is still asked
    others = [{**c, "id": {"c1": "c8", "c3": "c9"}.get(c["id"], c["id"])} for c in stored["concepts"]]
    write_json(paths.plan, {**stored, "concepts": others, "tracked": ["c9", "c2", "c5", "c4", "c8"]})
    assert order() == ["c2", "c5", "c4", "c3", "c1"]
    paths.plan.write_text("{", encoding="utf-8", newline="\n")
    assert order() == ["c5", "c3", "c1", "c4", "c2"]
    paths.plan.unlink()
    assert order() == ["c5", "c3", "c1", "c4", "c2"]


def test_a_concept_without_variants_still_stops_the_quiz(tmp_path, capsys):
    u = unit_with_items(tmp_path, items={"tracked": {"c1": ITEMS["tracked"]["c1"]}, "practice": []})
    write_json(UnitPaths(u).assignment, assign_variants(ITEMS, "s"))
    assert main(["items", "next", "--unit", str(u), "--phase", "post"]) == 1
    assert "names concept c2, which has no tracked variants" in capsys.readouterr().err
