import json
import os
import re
import shutil
from pathlib import Path
from importlib import resources

import pytest

from tutor_any_lecture import citations, doctor, notecheck, selftest, textstats
from tutor_any_lecture.cli import main
from tutor_any_lecture.selftest import run_selftest

SAMPLE_FILES = [
    "lecture.vtt", "slides.pdf", "plan.json", "explanation.md",
    "items.json", "cards.json", "map.json", "handout.md",
    "figures/growth.svg", "figures/thirty-years.svg",
]
GATE_ENTRIES = ["citations", "coverage", "items", "cards", "map"]


def test_selftest_passes():
    assert run_selftest()["ok"] is True


def test_selftest_keep_leaves_unit(tmp_path, tmp_cfg):
    unit = tmp_path / "unit"
    assert main(["selftest", "--keep", str(unit)]) == 0
    assert (unit / "verify.json").exists()
    assert (unit / "explanation.md").exists()


def test_sample_in_package():
    data = resources.files("tutor_any_lecture").joinpath("data")
    assert [n for n in SAMPLE_FILES if not data.joinpath("sample", n).is_file()] == []
    zh = data.joinpath("sample-zh")
    assert [n for n in ROOT_NAMES if not zh.joinpath(n).is_file()] == []
    # the Chinese sample shares the lecture, the slides and the handout's figure with data/sample/
    assert [n for n in (*SOURCE_NAMES, *FIGURE_NAMES) if zh.joinpath(n).is_file()] == []


def test_sample_gate_entries_pass(tmp_path):
    unit = tmp_path / "课程 资料" / "unit"
    result = run_selftest(unit)
    assert result["ok"] is True
    assert [s["name"] for s in result["steps"]] == [
        "import", "slides", "items assign", "cards export", "map mermaid", "handout validate", "verify",
    ]
    checks = json.loads((unit / "verify.json").read_text(encoding="utf-8"))["checks"]
    status = {c["name"]: c["status"] for c in checks}
    assert [status[n] for n in GATE_ENTRIES] == ["PASS"] * 5


def test_selftest_refuses_nonempty_dir(tmp_path):
    mine = tmp_path / "plan.json"
    mine.write_text("mine\n", encoding="utf-8", newline="\n")
    assert main(["selftest", "--keep", str(tmp_path)]) == 3
    assert mine.read_text(encoding="utf-8") == "mine\n"
    assert not (tmp_path / "sources").exists()


# ---- the sample models good work ----

SAMPLE_TOPICS = ["Simple and compound interest", "Growth over n years", "Interest paid several times a year"]
SAMPLE_CLOSING = ["About the course", "Pretest", "Not covered and errata"]
# The bundled samples by note language, and each one's folder under data/.
SAMPLES = {"en": "sample", "zh": "sample-zh"}
SOURCE_NAMES = ("lecture.vtt", "slides.pdf")
FIGURE_NAMES = ("figures/growth.svg",)
ROOT_NAMES = (
    "plan.json", "explanation.md", "items.json", "cards.json", "map.json", "handout.md",
    "figures/thirty-years.svg",
)


def sample_text(sample: str, name: str) -> str:
    """One of a sample's own files; lecture.vtt and slides.pdf always come from data/sample/."""
    folder = "sample" if name in SOURCE_NAMES else SAMPLES[sample]
    return resources.files("tutor_any_lecture").joinpath("data", folder, name).read_text(encoding="utf-8")


def sample_json(name: str, sample: str = "en"):
    return json.loads(sample_text(sample, name))


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """sample -> (unit folder, verify.json) of one selftest run; each sample is generated once."""
    cache: dict = {}

    def build(sample: str):
        if sample not in cache:
            unit = tmp_path_factory.mktemp(f"sample-{sample}") / "unit"
            assert run_selftest(unit, sample=sample)["ok"] is True
            cache[sample] = unit, json.loads((unit / "verify.json").read_text(encoding="utf-8"))
        return cache[sample]

    return build


def test_sample_note_has_one_h2_per_topic(tmp_path):
    unit = tmp_path / "unit"
    assert run_selftest(unit)["ok"] is True
    md = (unit / "explanation.md").read_text(encoding="utf-8")
    h2 = [line[3:].strip() for line in md.split("\n") if line.startswith("## ")]
    assert h2 == [*SAMPLE_TOPICS, *SAMPLE_CLOSING]
    assert [s["title"] for s in sample_json("plan.json")["sections"]] == SAMPLE_TOPICS


# ---- S1. a fourteen-minute lecture on the same slides ----

VTT_TIME = r"(\d\d):(\d\d):(\d\d)\.(\d\d\d)"
CUE_RE = re.compile(rf"^{VTT_TIME} --> {VTT_TIME}$", re.MULTILINE)


def seconds(h, m, s, ms) -> float:
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def test_sample_lecture_is_fourteen_minutes():
    vtt = sample_text("en", "lecture.vtt")
    lines = [line for line in vtt.split("\n") if "-->" in line]
    assert lines[0].startswith("00:00:00.000 ")
    assert lines[-1].endswith(" 00:14:00.000")
    spans = [(seconds(*c[:4]), seconds(*c[4:])) for c in CUE_RE.findall(vtt)]
    assert len(spans) == len(lines)
    assert [i for i, (a, b) in enumerate(spans) if not 6 <= b - a <= 12] == []
    assert [i for i in range(1, len(spans)) if spans[i][0] != spans[i - 1][1]] == []
    assert "effect of annual rate" in vtt
    for sample in SAMPLES:
        assert sample_json("plan.json", sample)["duration_s"] == 840


# ---- S2. the notes sit in the middle of their length windows ----


@pytest.mark.parametrize("sample", SAMPLES)
def test_samples_sit_mid_window(built, sample):
    """High enough that nothing is missing, and far enough under the top that a small edit keeps the gate quiet."""
    measures = built(sample)[1]["measures"]
    lo, hi = (w * measures["minutes"] for w in measures["length"]["window"])
    assert lo + 0.3 * (hi - lo) <= measures["length"]["total"] <= hi - 10


# ---- S3. both notes show the elements of the contract ----


def h2_sections(md: str) -> dict[str, str]:
    """Each H2's text, by its heading, up to the next H2."""
    out: dict[str, str] = {}
    heading = None
    for line in md.split("\n"):
        if line.startswith("## "):
            heading = line[3:].strip()
            out[heading] = ""
        elif heading is not None:
            out[heading] += line + "\n"
    return out


def next_nonblank(lines: list[str], i: int) -> str:
    return next(x for x in lines[i + 1:] if x.strip())


QUOTE_RE = re.compile(r"\"([^\"\n]+)\"|“([^”\n]+)”")


def quotes_of(text: str) -> list[str]:
    return [a or b for a, b in QUOTE_RE.findall(text)]


NOTE_FORMS = {
    "en": {
        "in_short": "**In short.** ", "how_to_read": "How to read this note: ", "why": r"\*Why .+\?\*",
        "answer": "Answer", "mark": " (tutor).", "errata": "Transcript and slide errata",
        "errata_head": "| Place | As given | Should be |",
    },
    "zh": {
        "in_short": "**本讲概要。** ", "how_to_read": "阅读说明：", "why": r"\*为什么.+？\*",
        "answer": "答案", "mark": "（助教）。", "errata": "转写稿和课件勘误",
        "errata_head": "| 位置 | 原文 | 应为 |",
    },
}


def goes_on_after_its_citation(line: str, mark: str) -> bool:
    """The line cites the lecture, says something more and ends with the tutor's mark."""
    cited = citations.parse(line)
    if not cited or not line.endswith(mark):
        return False
    rest = line[line.rindex(cited[-1].raw) + len(cited[-1].raw):]
    return re.search(r"\w", rest.removesuffix(mark)) is not None


def assert_body_elements(sample: str) -> None:
    """The elements that both notes show, in the forms of the note's language."""
    md, forms = sample_text(sample, "explanation.md"), NOTE_FORMS[sample]
    lines = notecheck.strip_marker_sections(md).split("\n")
    in_short = [line for line in lines if line.startswith(forms["in_short"])]
    assert len(in_short) == 1
    assert citations.parse(in_short[0]) != [] and "$" not in in_short[0]
    assert len([line for line in lines if line.startswith(forms["how_to_read"])]) == 1
    h2 = [line[3:] for line in lines if line.startswith("## ")]
    assert re.findall(r"^- \[([^\]]+)\]\(#[^)]+\)$", md, re.MULTILINE) == h2
    assert [line for line in lines if line.startswith("###")] == []
    assert sorted(line for line in lines if line.startswith("> [!")) == ["> [!IMPORTANT]", "> [!WARNING]"]
    prompts = [i for i, line in enumerate(lines) if re.fullmatch(forms["why"], line)]
    assert len(prompts) == 1
    assert next_nonblank(lines, prompts[0]) == f"<details><summary>{forms['answer']}</summary>"
    assert [md.count(rf"\tag{{{n}}}") for n in (1, 2, 3)] == [1, 1, 0]
    pictures = [i for i, line in enumerate(lines) if "![" in line]
    assert len(pictures) == 1
    assert re.fullmatch(r"!\[[^\]]+\]\(figures/thirty-years\.svg\)", lines[pictures[0]])
    caption = next_nonblank(lines, pictures[0])
    assert re.fullmatch(r"\*[^*]+\*", caption) and caption.endswith(forms["mark"] + "*")
    assert [line for line in lines if goes_on_after_its_citation(line, forms["mark"])] != []
    quotes = quotes_of(md)
    assert len(quotes) == 1
    assert not textstats.CJK_RE.search(quotes[0])


def errata_rows(md: str) -> list[list[str]]:
    """The data rows of the tal:errata table, as stripped cells."""
    body = "\n".join(notecheck.marker_sections(md)["errata"])
    rows = [line.strip() for line in body.split("\n") if line.startswith("|")]
    return [[c.strip() for c in row.strip("|").split("|")] for row in rows[2:]]


def assert_closing_sections(sample: str) -> None:
    """One stretch left out, and the two slips in a folded table."""
    md, forms = sample_text(sample, "explanation.md"), NOTE_FORMS[sample]
    bodies = notecheck.marker_sections(md)
    assert len(bodies["not-covered"]) == 1
    assert re.search(r"^- \d+:\d\d–\d+:\d\d(: |：)", bodies["not-covered"][0], re.MULTILINE)
    assert len(bodies["errata"]) == 1
    errata = bodies["errata"][0].strip().split("\n")
    assert (errata[0], errata[-1]) == (f"<details><summary>{forms['errata']}</summary>", "</details>")
    assert forms["errata_head"] in errata
    assert [row[0] for row in errata_rows(md)] == ["8:12", "10:55"]


def test_english_sample_shows_every_contract_element():
    assert_body_elements("en")
    assert_closing_sections("en")


# ---- S4. pretest answers state the result and its idea ----

SENTENCE_END_RE = re.compile(r"[.!?。！？](?=\s|$)")
DETAILS_RE = re.compile(r"<details><summary>[^<\n]*</summary>(.*?)</details>", re.DOTALL)


def without_citations(text: str) -> str:
    for c in citations.parse(text):
        text = text.replace(c.raw, " ")
    return text


@pytest.mark.parametrize("sample", SAMPLES)
def test_pretest_answers_state_result_and_idea(sample):
    pretest = notecheck.marker_sections(sample_text(sample, "explanation.md"))["pretest"]
    assert len(pretest) == 1
    answers = [without_citations(a).strip() for a in DETAILS_RE.findall(pretest[0])]
    assert len(answers) == len(sample_json("plan.json", sample)["tracked"])
    assert [a for a in answers if len(SENTENCE_END_RE.findall(a)) > 2] == []
    assert [a for a in answers if "=" in a] == []


# ---- the questions are fair, and both samples follow the contract to the word ----

# What each variant asks about: deposit and rate in per cent; or quoted rate in per cent and payments a year.
CASES = {
    "en": {"compound_interest": {"A": (200, 10), "B": (1000, 4), "C": (400, 20)},
           "growth_formula": {"A": (500, 4), "B": (600, 7), "C": (1000, 2)},
           "effective_rate": {"A": (8, 4), "B": (6, 4), "C": (16, 4)}},
    "zh": {"compound_interest": {"A": (2000, 3), "B": (5000, 2), "C": (600, 10)},
           "growth_formula": {"A": (1500, 3), "B": (400, 8), "C": (2500, 4)},
           "effective_rate": {"A": (4, 4), "B": (18, 4), "C": (6, 4)}},
}
YEARS = 4  # every variant of growth_formula runs as long, and effective_rate has as many payments in each


def shown(x: float) -> str:
    """A number as the samples write it: whole, or with two decimals."""
    return f"{x:.0f}" if abs(x - round(x)) < 1e-9 else f"{x:.2f}"


def right_and_usual(concept: str, a: float, b: float) -> tuple[list[str], list[str]]:
    """The right numbers of a variant, and those that the usual mistakes give."""
    if concept == "compound_interest":  # the interest of the second year; the first year's added to it
        first, second = a * b / 100, a * (1 + b / 100) * b / 100
        return [shown(first), shown(second)], [shown(2 * first), shown(first + second)]
    if concept == "growth_formula":  # simple interest; a year too many
        growth = 1 + b / 100
        return [shown(a * growth ** YEARS)], [shown(a * (1 + YEARS * b / 100)), shown(a * growth ** (YEARS + 1))]
    year, whole = 100 * (1 + a / 100 / b) ** b, 100 * (1 + a / 100) ** b
    # the one not taken away; the quoted rate; the whole rate at each payment
    return [f"{shown(year - 100)}%"], [f"{shown(year)}%", f"{a}%", f"{shown(whole - 100)}%"]


@pytest.mark.parametrize("sample", SAMPLES)
def test_sample_variants_are_fair(sample):
    tracked = sample_json("items.json", sample)["tracked"]
    assert {cid: list(variants) for cid, variants in tracked.items()} == {c: ["A", "B", "C"] for c in CASES[sample]}
    for cid, variants in tracked.items():
        for letter, item in variants.items():
            right, usual = right_and_usual(cid, *CASES[sample][cid][letter])
            assert not set(right) & set(usual), item["id"]
            assert [n for n in right if n not in item["answer"]] == [], item["id"]
            assert [n for n in right + usual if n not in item["rubric"]] == [], item["id"]
            answer = without_citations(item["answer"])
            assert "=" not in answer and len(SENTENCE_END_RE.findall(answer)) <= 2, item["id"]
            if cid == "growth_formula":
                assert re.search(rf"\b{YEARS} years|year {YEARS}\b|{YEARS} 年", item["prompt"]), item["id"]
            if cid == "compound_interest":  # the full score needs a reason, so the prompt asks for it
                assert re.search("Give a reason for each amount\\.$|各说一句理由。$", item["prompt"]), item["id"]
    assert len({payments for _, payments in CASES[sample]["effective_rate"].values()}) == 1  # as many steps by hand
    deposits = [set(CASES[sample][cid].values()) for cid in ("compound_interest", "growth_formula")]
    assert deposits[0] & deposits[1] == set()  # asked in one sitting


@pytest.mark.parametrize("sample", SAMPLES)
def test_sample_rubrics_name_the_usual_mistake(sample):
    bank = sample_json("items.json", sample)
    items = [it for variants in bank["tracked"].values() for it in variants.values()] + bank["practice"]
    lines = {"en": ("1: ", "; 0.5: ", "; 0: "), "zh": ("1 分：", "；0.5 分：", "；0 分：")}[sample]
    assert [it["id"] for it in items if [s for s in lines if s not in it["rubric"]]] == []


@pytest.mark.parametrize("sample", SAMPLES)
def test_sample_says_how_to_read_it_in_the_contracts_words(sample):
    writing = (Path(__file__).resolve().parents[1] / "skills" / "tutor-any-lecture" / "references" / "writing.md")
    label = {"en": "How to read this note: ", "zh": "阅读说明："}[sample]
    (contract,) = [line for line in writing.read_text(encoding="utf-8").split("\n") if line.startswith(label + "it follows")
                   or line.startswith(label + "这份笔记")]
    # The lecture has no title, no lecturer and no institution: the first sentence goes.
    rest = contract.split(">", 1)[1][1:].strip()
    (line,) = [line for line in sample_text(sample, "explanation.md").split("\n") if line.startswith(label)]
    assert line == label + rest[0].lower() + rest[1:]


@pytest.mark.parametrize("sample", SAMPLES)
def test_sample_handout_marks_what_is_the_tutors(sample):
    (note,) = [line for line in sample_text(sample, "handout.md").split("\n") if line.startswith("> ") and "0.065" in line]
    assert note.endswith({"en": " (tutor).", "zh": "（助教）。"}[sample])


# ---- S5. the worked example fades ----


@pytest.mark.parametrize("sample", SAMPLES)
def test_growth_section_fades_its_worked_example(sample):
    practice = {it["id"]: it for it in sample_json("items.json", sample)["practice"]}
    faded, setup = practice["faded-growth"], practice["setup-growth"]
    for item in (faded, setup):
        assert (item["kind"], item["concept"]) == ("apply", "growth_formula")
    title = sample_json("plan.json", sample)["sections"][1]["title"]
    md = sample_text(sample, "explanation.md")
    checks = notecheck.marker_sections(h2_sections(md)[title])["check"]
    assert len(checks) == 1
    assert checks[0].count(faded["prompt"]) == 1
    assert setup["prompt"] not in md  # it is there for practice in chat
    assert len(faded["prompt"]) > len(setup["prompt"])


CHECK_QUESTION_RE = re.compile(
    r"^\d+\. (?P<prompt>.+)\n\s*<details><summary>.*</summary>(?P<answer>[^<]*)</details>", re.MULTILINE
)


@pytest.mark.parametrize("sample", SAMPLES)
def test_check_questions_are_their_items(sample):
    practice = {it["id"]: it for it in sample_json("items.json", sample)["practice"]}
    checks = "\n".join(notecheck.marker_sections(sample_text(sample, "explanation.md"))["check"])
    printed = [(m["prompt"], m["answer"].strip()) for m in CHECK_QUESTION_RE.finditer(checks)]
    assert printed == [(practice[i]["prompt"], practice[i]["answer"]) for i in ("interest-taken-out", "faded-growth")]


# ---- S6. real paragraphs ----

AFTER_THE_TOPICS = {"en": "About the course", "zh": "课程与考试"}
PARAGRAPH_UNITS = {"en": (40, 150), "zh": (60, 250)}
NOT_A_PARAGRAPH_RE = re.compile(r"^(#|!\[|>|<|\$\$|\||- |\d+\. )")


def paragraphs(md: str, sample: str) -> list[list[str]]:
    """The prose paragraphs of the topics, outside <details> blocks; pictures and lines in italics are none."""
    lines = DETAILS_RE.sub("", notecheck.strip_marker_sections(md)).split("\n")
    first = lines.index("## " + sample_json("plan.json", sample)["sections"][0]["title"])
    lines = lines[first:lines.index("## " + AFTER_THE_TOPICS[sample])]
    blocks: list[list[str]] = []
    block: list[str] = []
    for line in lines + [""]:
        if line.strip():
            block.append(line)
        elif block:
            blocks.append(block)
            block = []
    return [
        b for b in blocks
        if not NOT_A_PARAGRAPH_RE.match(b[0]) and not (len(b) == 1 and re.fullmatch(r"\*[^*]+\*", b[0]))
    ]


@pytest.mark.parametrize("sample", SAMPLES)
def test_sample_paragraphs_are_real_paragraphs(sample):
    found = paragraphs(sample_text(sample, "explanation.md"), sample)
    assert len(found) >= 3
    lo, hi = PARAGRAPH_UNITS[sample]
    for para in found:
        assert [line for line in para[1:] if not line.startswith("$$")] == [], para[0][:40]
        assert lo <= textstats.units("\n".join(para), sample) <= hi, para[0][:40]


# ---- S7. errata come from the transcript ----


@pytest.mark.parametrize("sample", SAMPLES)
def test_sample_errata_rows_come_from_the_transcript(sample):
    vtt = sample_text(sample, "lecture.vtt").casefold()
    rows = errata_rows(sample_text(sample, "explanation.md"))
    assert len(rows) >= 2
    assert [r for r in rows if r[1].strip().casefold() not in vtt] == []


# ---- S7b. quotations stand where they were said ----


def spoken(text: str) -> str:
    """The words of ``text`` in one line, case and punctuation aside."""
    return " " + " ".join(re.findall(r"[^\W_]+", text.casefold())) + " "


def segments() -> list[tuple[float, float, str]]:
    """(start, end, words) of each segment of the bundled transcript."""
    vtt = sample_text("en", "lecture.vtt")
    cues = list(CUE_RE.finditer(vtt))
    ends = [m.start() for m in cues[1:]] + [len(vtt)]
    return [(seconds(*m.groups()[:4]), seconds(*m.groups()[4:]), vtt[m.end():end]) for m, end in zip(cues, ends)]


def said_at(cited: list[citations.Citation]) -> list[str]:
    """What is said inside each time of one citation; a single time is the segment that begins there."""
    out = []
    for c in cited:
        if c.kind == "time":
            inside = [text for start, end, text in segments()
                      if (start == c.start if c.end is None else c.start <= start and end <= c.end)]
            out.append(spoken(" ".join(inside)))
    return out


@pytest.mark.parametrize("name", ["explanation.md", "handout.md"])
@pytest.mark.parametrize("sample", SAMPLES)
def test_sample_quotes_stand_inside_their_citations(sample, name):
    text = sample_text(sample, name)
    quotes = list(QUOTE_RE.finditer(text))
    assert quotes != []
    for m in quotes:
        after = citations.parse(text[m.end():])
        first = [c for c in after if (c.raw, c.line) == (after[0].raw, after[0].line)]
        words = spoken(m.group(1) or m.group(2))
        assert [said for said in said_at(first) if words in said] != [], m.group()


# ---- the gate has nothing to say about the samples ----


def assert_no_warnings(unit: Path) -> None:
    result = json.loads((unit / "verify.json").read_text(encoding="utf-8"))
    assert [(c["name"], c["details"]) for c in result["checks"] if c["status"] != "PASS"] == []
    assert (result["overall"], result["warnings"]) == ("PASS", 0)


def test_sample_gate_has_no_warnings(tmp_path):
    unit = tmp_path / "unit"
    assert run_selftest(unit)["ok"] is True
    assert_no_warnings(unit)


@pytest.mark.parametrize("sample", SAMPLES)
def test_sample_variants_are_parallel(sample):
    """A, B and C of each concept share a kind, and all ask for a number or none does;
    in the English sample at least one effective_rate answer holds a percentage."""
    for cid, variants in sample_json("items.json", sample)["tracked"].items():
        assert len({v["kind"] for v in variants.values()}) == 1, cid
        # a digit in the answer once its citations are removed: the item asks for a number
        numeric = {bool(re.search(r"\d", re.sub(r"\([^)]*\)", "", v["answer"]))) for v in variants.values()}
        assert len(numeric) == 1, cid
    if sample == "en":
        # the effective rate is asked as a number: at least one answer holds a percentage
        answers = [v["answer"] for v in sample_json("items.json")["tracked"]["effective_rate"].values()]
        assert [a for a in answers if re.search(r"\d+(?:\.\d+)?%", a)] != []


# ---- S8. the Chinese sample's files and plan ----


def test_chinese_sample_plan():
    plan, en = sample_json("plan.json", "zh"), sample_json("plan.json", "en")
    assert {k: plan[k] for k in (
        "course", "unit", "goal", "content_type", "note_language", "lecture_language",
        "duration_s", "outputs", "output_target", "quote_density",
    )} == {
        "course": "Sample", "unit": "compound-interest-zh", "goal": "deep", "content_type": "formula",
        "note_language": "zh", "lecture_language": "en", "duration_s": 840,
        "outputs": ["explanation", "pretest", "quiz", "cards", "map"],
        "output_target": "markdown", "quote_density": "standard",
    }
    assert [c["id"] for c in plan["concepts"]] == [c["id"] for c in en["concepts"]]
    assert plan["tracked"] == en["tracked"]
    assert [s["title"] for s in plan["sections"]] == ["单利和复利", "多年后的余额", "一年付几次息"]
    assert [c["name"] for c in plan["concepts"] if not textstats.CJK_RE.search(c["name"])] == []


# ---- S9. the Chinese note, in Chinese forms ----


def test_chinese_sample_shows_every_contract_element():
    md = sample_text("zh", "explanation.md")
    lines = md.split("\n")
    assert [line for line in lines if line.startswith("# ")] == ["# 复利"]
    h2 = [line[3:].strip() for line in lines if line.startswith("## ")]
    titles = [s["title"] for s in sample_json("plan.json", "zh")["sections"]]
    assert h2 == [*titles, "课程与考试", "课前测", "未讲到的内容和勘误"]
    summaries = re.findall(r"<details><summary>([^<]*)</summary>", md)
    assert set(summaries) == {"答案", "转写稿和课件勘误"}
    assert md.count("<details") == len(summaries)
    assert_body_elements("zh")
    assert_closing_sections("zh")
    # terms are bilingual: the Chinese term, then the lecturer's English where the topics first explain it
    prose = notecheck.strip_marker_sections(md)
    topics = prose[prose.index("## " + titles[0]):]
    body = "\n".join(line for line in topics.split("\n") if not line.startswith("#"))
    assert body.index("复利") == body.index("**复利** (compound interest)") + len("**")


# ---- S10. items, cards and map in Chinese ----


def test_chinese_sample_is_written_in_chinese():
    cjk = textstats.CJK_RE.search
    items = sample_json("items.json", "zh")
    every = [it for variants in items["tracked"].values() for it in variants.values()] + items["practice"]
    texts = [it[k] for it in every for k in ("prompt", "answer", "rubric")]
    cards = sample_json("cards.json", "zh")
    texts += [c[k] for c in cards for k in ("front", "back")]
    graph = sample_json("map.json", "zh")
    texts += [n["label"] for n in graph["nodes"]]
    verbs = [e["verb"] for e in graph["edges"]]
    assert [t for t in texts + verbs if not cjk(t)] == []
    assert [v for v in verbs if re.search(r"[A-Za-z]", v)] == []


# ---- S11. the gate passes the Chinese sample ----


def test_chinese_sample_passes_the_gate(tmp_path):
    unit = tmp_path / "课程 资料" / "zh"
    assert run_selftest(unit, sample="zh")["ok"] is True
    assert_no_warnings(unit)


# ---- S12. selftest --sample ----


def test_selftest_runs_the_chinese_sample_on_request(monkeypatch, tmp_path, tmp_cfg):
    monkeypatch.setattr(doctor, "run_doctor", lambda: doctor_report(True))
    unit = tmp_path / "unit"
    assert main(["selftest", "--keep", str(unit), "--sample", "zh"]) == 0
    assert "## 课前测" in (unit / "explanation.md").read_text(encoding="utf-8")
    assert json.loads((unit / "plan.json").read_text(encoding="utf-8"))["note_language"] == "zh"


def test_selftest_rejects_an_unknown_sample(tmp_path):
    with pytest.raises(SystemExit) as exc:
        main(["selftest", "--sample", "fr"])
    assert exc.value.code == 2
    with pytest.raises(ValueError, match="fr"):
        run_selftest(tmp_path / "u", sample="fr")
    assert not (tmp_path / "u").exists()


def test_read_sample_names_a_missing_chinese_file(monkeypatch):
    monkeypatch.setattr(selftest, "ROOT_FILES", (*selftest.ROOT_FILES, "missing.json"))
    with pytest.raises(FileNotFoundError, match="data/sample-zh/missing.json"):
        selftest._read_sample("zh")


def test_read_sample_takes_the_sources_from_the_english_sample():
    files = selftest._read_sample("zh")
    data = resources.files("tutor_any_lecture").joinpath("data")
    assert sorted(files) == sorted(SOURCE_NAMES + FIGURE_NAMES + ROOT_NAMES)
    for name in SOURCE_NAMES + FIGURE_NAMES:
        assert files[name] == data.joinpath("sample", name).read_bytes()
    for name in ROOT_NAMES:
        assert files[name] == data.joinpath("sample-zh", name).read_bytes()


# ---- S13. READMEs, CHANGELOG and writing.md follow ----

ROOT = Path(__file__).resolve().parents[1]


def readme_section(path: Path, heading: str) -> str:
    lines = path.read_text(encoding="utf-8").split("\n")
    start = lines.index("## " + heading)
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return "\n".join(lines[start + 1:end])


def test_readmes_and_writing_follow_the_samples():
    en = readme_section(ROOT / "README.md", "A look at the bundled sample")
    zh = readme_section(ROOT / "README.zh-CN.md", "内置样例节选")
    assert "fourteen-minute" in en and "three-minute" not in en
    assert "十四分钟" in zh
    assert [w for w in ("三分钟", "3 分钟", "3分钟") if w in zh] == []
    md = sample_text("en", "explanation.md")
    first_two = ["\n".join(p) for p in paragraphs(md, "en")[:2]]
    section = h2_sections(md)[SAMPLE_TOPICS[0]]
    assert [p for p in first_two if p not in section] == []
    for text in (en, zh):
        assert "selftest --keep DIR --sample zh" in text
        quoted = [line[1:].lstrip(" ") if line.startswith("> ") else line[1:]
                  for line in text.split("\n") if line.startswith(">")]
        assert [q for q in quoted if q.strip()] == first_two
    writing = (ROOT / "skills" / "tutor-any-lecture" / "references" / "writing.md").read_text(encoding="utf-8")
    assert "for a complete example, in Chinese with `--sample zh`." in writing


# ---- failure paths and cleanup ----

STEP_NAMES = ["import", "slides", "items assign", "cards export", "map mermaid", "handout validate", "verify"]


def fail_cards_export(monkeypatch, seen: list | None = None) -> None:
    """Make the "cards export" step raise RuntimeError; record the unit folder it was given."""

    def boom(unit):
        if seen is not None:
            seen.append(unit)
        raise RuntimeError("boom")

    monkeypatch.setattr("tutor_any_lecture.selftest.export_tsv", boom)


def test_selftest_stops_at_the_first_failing_step(monkeypatch, tmp_path):
    fail_cards_export(monkeypatch)
    result = run_selftest(tmp_path / "unit")
    assert result["ok"] is False
    assert [s["name"] for s in result["steps"]] == STEP_NAMES[:4]
    assert [s["ok"] for s in result["steps"]] == [True, True, True, False]
    assert not (tmp_path / "unit" / "verify.json").exists()


def test_selftest_reports_the_exception_name(monkeypatch, tmp_path, tmp_cfg):
    fail_cards_export(monkeypatch)
    assert run_selftest(tmp_path / "unit")["steps"][-1]["detail"] == "RuntimeError: boom"
    assert main(["selftest"]) == 1


def test_selftest_removes_its_folder_after_a_failure(monkeypatch):
    seen: list = []
    fail_cards_export(monkeypatch, seen)
    assert run_selftest()["ok"] is False
    assert len(seen) == 1
    assert not seen[0].exists() and not seen[0].parent.exists()


def test_selftest_ignores_cleanup_errors(monkeypatch):
    """The temporary folder cannot be removed: run_selftest still returns its result."""
    refused: list[Path] = []

    def rmtree(path, *args, **kwargs):
        refused.append(Path(path))
        raise PermissionError(13, "Permission denied", os.fspath(path))

    monkeypatch.setattr("tutor_any_lecture.selftest.rmtree", rmtree)
    try:
        result = run_selftest()
        # The cleanup was attempted, once, on the folder the run used, and it failed.
        assert len(refused) == 1 and (refused[0] / "unit" / "verify.json").is_file()
        assert result["ok"] is True
        assert [s["name"] for s in result["steps"]] == STEP_NAMES
    finally:
        # The refused folder is removed even when an assertion above fails.
        for path in refused:
            shutil.rmtree(path, ignore_errors=True)



# ---- the steps call the commands' own functions (Task 9b) ----


def test_selftest_uses_the_commands_functions(monkeypatch, tmp_path):
    calls: dict[str, list] = {"assign_unit": [], "export_mermaid": []}
    for name in calls:
        real = getattr(selftest, name)

        def wrapper(unit, *args, _real=real, _name=name, **kwargs):
            calls[_name].append(unit)
            return _real(unit, *args, **kwargs)

        monkeypatch.setattr(f"tutor_any_lecture.selftest.{name}", wrapper)
    unit = tmp_path / "unit"
    result = run_selftest(unit)
    assert result["ok"] is True
    assert calls == {"assign_unit": [unit], "export_mermaid": [unit]}
    details = {s["name"]: s["detail"] for s in result["steps"]}
    # The English sample's map has no views, so the whole map goes to overview.mmd.
    assert (details["items assign"], details["map mermaid"]) == ("assignment.json", "overview.mmd")


def test_selftest_map_step_validates_the_map(monkeypatch, tmp_path):
    real = selftest._read_sample

    def broken_map(*args, **kwargs):
        files = real(*args, **kwargs)
        m = json.loads(files["map.json"].decode("utf-8"))
        m["edges"][0]["verb"] = ""
        files["map.json"] = (json.dumps(m, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        return files

    monkeypatch.setattr("tutor_any_lecture.selftest._read_sample", broken_map)
    result = run_selftest(tmp_path / "unit")
    assert result["steps"][-1] == {"name": "map mermaid", "ok": False, "detail": "MapInvalid: map.json failed validation"}
    assert result["ok"] is False


# ---- the handout (Task 15cb) ----


def test_selftest_validates_the_handout(monkeypatch, tmp_path, tmp_cfg, capsys):
    real = selftest._read_sample

    def broken_handout(*args, **kwargs):
        files = real(*args, **kwargs)
        files["handout.md"] += b"===\n"
        return files

    monkeypatch.setattr("tutor_any_lecture.selftest._read_sample", broken_handout)
    monkeypatch.setattr(doctor, "run_doctor", lambda: doctor_report(True))
    unit = tmp_path / "unit"
    assert main(["selftest", "--keep", str(unit)]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[lines.index("doctor: ready") - 1] == "FAIL  handout validate: handout.md FAIL: markup"
    assert not (unit / "verify.json").exists()


@pytest.mark.parametrize("sample", SAMPLES)
def test_selftest_leaves_the_handout_and_its_figure(monkeypatch, tmp_path, capsys, sample):
    monkeypatch.setattr(doctor, "run_doctor", lambda: doctor_report(True))
    unit = tmp_path / "课程 资料" / "unit"
    assert main(["selftest", "--keep", str(unit), "--sample", sample]) == 0
    assert "ok    handout validate: handout.md" in capsys.readouterr().out.splitlines()
    data = resources.files("tutor_any_lecture").joinpath("data")
    assert (unit / "handout.md").read_bytes() == data.joinpath(SAMPLES[sample], "handout.md").read_bytes()
    figure = unit / "figures" / "growth.svg"
    assert figure.read_bytes() == data.joinpath("sample", "figures", "growth.svg").read_bytes()


@pytest.mark.parametrize("sample", SAMPLES)
def test_selftest_leaves_the_notes_own_figure(built, sample):
    """The figure's labels are in the note's language, so each unit gets the file of its own sample."""
    data = resources.files("tutor_any_lecture").joinpath("data")
    own = {s: data.joinpath(folder, "figures", "thirty-years.svg").read_bytes() for s, folder in SAMPLES.items()}
    assert (built(sample)[0] / "figures" / "thirty-years.svg").read_bytes() == own[sample]
    assert own["en"] != own["zh"]


# ---- the doctor line ----


def doctor_report(ready, failing=()):
    """A doctor report: python ok, and each (name, fix) in ``failing`` not ok."""
    checks = [{"name": "python", "ok": True, "detail": "3.12", "fix": ""}]
    checks += [{"name": name, "ok": False, "detail": "not found", "fix": fix} for name, fix in failing]
    return {"ready": ready, "checks": checks, "version": "0.0.0"}


@pytest.mark.parametrize(
    "report, line",
    [
        pytest.param(
            doctor_report(False, [("ffmpeg", "Reinstall tutor-any-lecture."), ("browser", "Optional: install Chrome.")]),
            "doctor: not ready; required not ok: ffmpeg; optional not ok: browser",
            id="required-and-optional",
        ),
        pytest.param(doctor_report(True), "doctor: ready", id="all-ok"),
    ],
)
def test_selftest_prints_one_doctor_line(monkeypatch, tmp_path, capsys, report, line):
    monkeypatch.setattr(doctor, "run_doctor", lambda: report)
    unit = tmp_path / "unit"
    assert main(["selftest", "--keep", str(unit)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [ln for ln in lines if ln.startswith("doctor:")] == [line]
    i = lines.index(line)
    assert lines[i - 1].startswith("ok    verify: ")
    assert lines[i + 1] == f"unit folder: {unit}"


def test_selftest_doctor_line_keeps_the_failing_exit_code(monkeypatch, capsys):
    fail_cards_export(monkeypatch)
    monkeypatch.setattr(doctor, "run_doctor", lambda: doctor_report(True))
    assert main(["selftest"]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert "doctor: ready" in lines
    assert lines[-1] == "doctor: ready"


@pytest.mark.parametrize("sample", sorted(SAMPLES))
def test_samples_need_no_picture(built, sample):
    """The three sample slides hold text only, so the gate asks for none of them; each note's one picture is drawn."""
    checks = {c["name"]: c for c in built(sample)[1]["checks"]}
    assert checks["coverage"]["details"] == []
    assert [d for d in checks["structure"]["details"] if d.startswith("picture_")] == []
