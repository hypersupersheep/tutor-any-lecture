"""The documents on the typeset handout say what the code does: its writing contract, the skill, the
other references, both READMEs and the changelog."""
import json
import re
import shlex
import statistics
from pathlib import Path

import pytest
import yaml

from conftest import fx
from tutor_any_lecture import conceptmap, handout, handout_checks
from tutor_any_lecture.cli import main
from tutor_any_lecture.profile import load_profile
from tutor_any_lecture.render_assets import load_manifest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "tutor-any-lecture" / "SKILL.md"
REFERENCES = SKILL.parent / "references"
CONTRACT = REFERENCES / "handout.md"
HEADINGS = [
    "What it is, and when to make it",
    "Order of work",
    "The pages",
    "The map page",
    "What stands on a page",
    "Lectures without formulas",
    "Examples, derivations and answers",
    "Side notes and corrections",
    "Figures and numbers",
    "Markup",
    "Example",
    "Render and look",
]
FENCE_RE = re.compile(r"\s*(`{3}|~{3})")
CODE_SPAN_RE = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")
CJK_RE = re.compile("[\u3000-\u30ff\u3400-\u9fff\uac00-\ud7af\uff00-\uffef]+")


# ---- local helpers ----


def read(path: Path) -> str:
    return Path(path).read_text(encoding="utf-8")


def sections(text: str) -> dict[str, str]:
    """The H2 sections of ``text`` by their titles, in order; a heading inside a fence is none."""
    found, title, fence = {}, None, None
    for line in text.splitlines():
        if mark := FENCE_RE.match(line):
            fence = mark[1] if fence is None else None if mark[1] == fence else fence
        elif fence is None and line.startswith("## "):
            title = line[3:]
            assert title not in found, title
            found[title] = ""
            continue
        if title is not None:
            found[title] += line + "\n"
    return found


def contract(*titles: str) -> str:
    """Sections of the writing contract, one after the other."""
    found = sections(read(CONTRACT))
    return "\n".join(found[title] for title in titles)


def missing(strings, text: str) -> list[str]:
    return [s for s in strings if s not in text]


def fenced(text: str, opening: str) -> str:
    """What the one fence of ``text`` that opens with the line ``opening`` holds."""
    lines = text.splitlines()
    (start,) = [i for i, line in enumerate(lines) if line == opening]
    end = lines.index(opening[:3], start + 1)
    return "\n".join(lines[start + 1:end]) + "\n"


# ---- the writing contract ----


def test_handout_contract_has_its_sections():
    text = read(CONTRACT)
    assert text.splitlines()[0] == "# Writing contract for handout.md"
    assert list(sections(text)) == HEADINGS
    assert len(text.splitlines()) <= 200
    assert set(CJK_RE.findall(text)) <= {"精排", "讲义", "（助教）"}


def test_handout_contract_says_when_and_how_much():
    text = contract("What it is, and when to make it", "Order of work", "The pages")
    assert missing([
        "The handout is for reading and writing on: the whole lecture by topic, typeset. "
        "The review sheet is for recall: a page or two an hour, as handwriting.",
        "not the order of the talk", "5 to 9", "explanation.md", "needs map.json", "map validate",
        "before map.json is written", "@lang TAG", "after the pretest", "精排",
        # the values of handout_language and the goal: what a page is written in
        "Write in the language that the profile's `handout_language` gives: at `auto` the lecture's language for the goal "
        "`exam`, because the exam is in it, and else plan.note_language; what the learner asks for goes before both.",
        "then say so when you deliver", "write its labels and verbs in that language",
        # asked for later, the handout's language is still the setting's: the map follows it
        "When the learner asks for a handout later, decide its language in the same way; if map.json is in another "
        "language, rewrite its labels and verbs first",
        f"about {handout_checks.PAGE_WORDS} words", "above 200", f"{handout_checks.MAX_PAGES} pages",
    ], text) == []
    assert (handout_checks.PAGE_WORDS, handout_checks.MAX_PAGE_WORDS, handout_checks.MAX_PAGES) == (190, 200, 12)


def test_handout_contract_after_the_first_trial():
    """One phrase of each point that a fresh agent went wrong on."""
    for title, phrases in {
        "The pages": ["two statements holds two ideas", "each range with its word"],
        "What stands on a page": ["never its title or its claim again", "one true sentence"],
        "Lectures without formulas": ["the lecturer's caution", "who ran it, where, on whom", "a claim of its own"],
        "Examples, derivations and answers": ["never the result", "Try it"],
        "Side notes and corrections": ["many need none", "put right at once"],
    }.items():
        assert missing(phrases, contract(title)) == [], title


def test_handout_contract_after_the_rehearsals():
    for title, phrases in {
        "Order of work": ["keeps its conditions and doubts", "[second reading](second-reading.md), which reads handout.md",
                          "only then run `handout render`", "The map is drawn after the handout"],
        "The pages": ["a lecture of proofs or derivations takes up to 8 an hour"],
        "Examples, derivations and answers": ["The last remark or remarks of the handout (`!! note Answer: …`) give"],
        "Side notes and corrections": ["ends with `(tutor)`, in Chinese `（助教）`, as in the note"],
        "Figures and numbers": ["A figure of the note is drawn again for the handout", "the English fonts have no `½`"],
    }.items():
        assert missing(phrases, contract(title)) == [], title
    fonts = handout_checks._font_sets()
    assert [name for name in ("latin", "fm", "fn") if ord("½") in fonts[name]] == []


def test_handout_contract_covers_any_subject():
    blocks = contract("What stands on a page")
    assert handout.BLOCKS
    assert [name for name in handout.BLOCKS if not re.search(rf"\b{name}\b", blocks)] == []
    assert missing(["::: theorem Claim 1 | ", "::: proof Evidence", "history", "biology"],
                   contract("Lectures without formulas")) == []
    assert missing([
        "{#id}", "pitfall", f"{handout_checks.MAX_COLUMNS} columns", f"{handout_checks.MAX_ROWS} rows",
        f"{conceptmap.MAX_VIEW_NODES} nodes",
    ], contract("The map page")) == []
    assert (handout_checks.MAX_COLUMNS, handout_checks.MAX_ROWS, conceptmap.MAX_VIEW_NODES) == (5, 6, 12)


def test_handout_contract_states_the_owners_rules():
    assert missing(["names the principle", r"`\why{reason}{=}`"], contract("Examples, derivations and answers")) == []
    assert missing([f"{handout_checks.NOTE_WORDS} words", r"`\fix{wrong}{right}`", "`~~wrong~~{{right}}`"],
                   contract("Side notes and corrections")) == []
    assert missing(["figures/", "viewBox", "code that ran"], contract("Figures and numbers")) == []
    assert handout_checks.NOTE_WORDS == 34


MARKUP = [
    "@lang zh", "@label", "# TITLE (", "@map [VIEW]", "## PAGE TITLE (", "::: definition", "::: question TITLE",
    "::: theorem NAME | TITLE", "::: example PRINCIPLE | TITLE", "::: algorithm", "::: proof", "{#id}", "---", "> side note",
    ">> red pen note",
    "!! key", "!! note", "!! exam", "![caption](figures/x.svg)", "{right}", "$$...$$", r"\why{reason}{=}",
    r"\fix{wrong}{right}", "*term*", "**strong**", "==highlight==", "~~wrong~~{{right}}", "[text](#id)", r"\$",
]


def test_handout_markup_is_complete():
    items = [line for line in contract("Markup").splitlines() if line.lstrip().startswith("- ")]
    spans = [span for line in items for span in CODE_SPAN_RE.findall(line)]
    assert [form for form in MARKUP if not any(form in span for span in spans)] == []


# ---- its example ----

QUOTATION = "The virus is the exam, not the teacher."


def example_map() -> dict:
    return json.loads(fenced(contract("Example"), "```json"))


@pytest.fixture
def example_unit(tmp_path) -> Path:
    """The unit that the example of the contract belongs to: map, plan, nine slides and a transcript."""
    unit = tmp_path / "课程 资料" / "第1周"
    slides = unit / "sources" / "slides"
    slides.mkdir(parents=True)
    plan = json.loads(read(fx("units", "ok", "plan.json"))) | {"duration_s": 1180}
    segments = [{"start": start, "end": end, "text": text} for start, end, text in (
        (0.0, 485.0, "Today we ask where resistant bacteria come from."),
        (485.0, 490.0, QUOTATION),
        (490.0, 1178.0, "Then we look at the test of eighty years ago."))]
    pages = [{"n": n, "label": str(n), "text": f"Resistance {n}", "image": None} for n in range(1, 10)]
    for path, data in ((unit / "plan.json", plan), (unit / "map.json", example_map()), (slides / "pages.json", pages),
                       (unit / "sources" / "transcript.json", {"language": "en", "segments": segments})):
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return unit


def validate(unit: Path, text: str) -> int:
    (unit / "handout.md").write_text(text, encoding="utf-8", newline="\n")
    return main(["handout", "validate", "--unit", str(unit)])


def test_handout_example_validates(example_unit, capsys):
    text = fenced(contract("Example"), "~~~text")
    assert validate(example_unit, text) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 7
    assert [line for line in lines[:6] if not line.startswith("PASS")] == []
    assert re.fullmatch(r"  words outside formulas: page 2 \d+", lines[6])

    assert text.count(QUOTATION) == 1
    assert validate(example_unit, text.replace(QUOTATION, QUOTATION.replace("exam", "test"))) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[lines.index("FAIL citations") + 1].startswith("  line 21: ")


def test_handout_example_has_its_map():
    m = example_map()
    assert [(n["id"], n["type"], n["label"], n.get("order"), n.get("key")) for n in m["nodes"]] == [
        ("resistance", "definition", "Resistant mutant", 1, None),
        ("before", "theorem", "Mutants come first", 2, True),
        ("fluct", "example", "The fluctuation test", None, None),
        ("adapt", "pitfall", "Getting used to it", None, None),
    ]
    assert [(e["from"], e["verb"], e["to"]) for e in m["edges"]] == [
        ("resistance", "is explained by", "before"), ("before", "is shown by", "fluct"), ("before", "rules out", "adapt")]


def test_handout_example_numbers_are_computed():
    text = fenced(contract("Example"), "~~~text")
    counts = [int(n) for n in re.findall(r"\d+", re.search(r"give ([\d, ]+ and \d+) survivors", text)[1])]
    assert len(counts) == 5
    assert (round(statistics.mean(counts), 1), round(statistics.variance(counts))) == (22.2, 2249)
    assert f"The mean is {statistics.mean(counts):.1f}, the variance {statistics.variance(counts):.0f}:" in text

    asked = [int(n) for n in re.findall(r"\d+", re.search(r"would ([\d, ]+ and \d+) survivors", text)[1])]
    assert asked == [17, 28, 20, 26, 20]
    assert (round(statistics.mean(asked), 1), round(statistics.variance(asked), 1)) == (22.2, 21.2)
    answer = text.rstrip().splitlines()[-1]
    assert answer.startswith("!! note Answer: ") and "mean 22.2, variance 21.2" in answer


def test_handout_contract_names_the_bundled_sample(tmp_path, capsys):
    text = contract("Example")
    assert "selftest --keep DIR" in text and "`--sample zh`" in text
    kept = tmp_path / "kept"
    assert main(["selftest", "--keep", str(kept)]) == 0
    assert list(kept.rglob("handout.md"))
    capsys.readouterr()


def test_handout_contract_ends_with_a_look():
    assert missing(["`tutor-any-lecture handout validate --unit DIR`", "`tutor-any-lecture handout render --unit DIR`",
                    "--theme", "--force", "exit 3", "every page", "now with `--force`"], contract("Render and look")) == []


# ---- the skill ----


def skill_section(title: str) -> str:
    return sections(read(SKILL))[title]


def line_starting(text: str, start: str) -> str:
    (line,) = [line for line in text.splitlines() if line.startswith(start)]
    return line


def test_skill_offers_the_handout():
    extras = skill_section("Optional extras")
    assert missing(["handout validate --unit DIR", "handout render --unit DIR", "sheet render --unit DIR",
                    "(references/handout.md)", "every page", "pretest"], extras) == []
    deliver = line_starting(skill_section("Pretest, then deliver"), "Only then deliver the files")
    assert missing(["handout", "make them first"], deliver) == []
    assert "unless a handout is made" in line_starting(skill_section("Write"), "For each output plan.json leaves out")


def test_skill_description_names_the_handout():
    description = yaml.safe_load(read(SKILL).split("---\n")[1])["description"]
    assert missing(["lecture", "notes", "quiz"], description[:180].lower()) == []
    assert missing(["handout", "精排"], description) == []
    assert len(description) <= 1024


# ---- the other references ----


def table_row(text: str, first: str) -> str:
    """The one table row whose first cell is ``first``."""
    return line_starting(text, f"| {first} |")


def test_references_name_the_handout():
    assert "[handout](references/handout.md)" in read(SKILL)

    teaching = sections(read(REFERENCES / "teaching.md"))
    outputs = line_starting(teaching["plan.json"], "- `outputs`: a list of strings from")
    assert missing(["review_sheet", "handout"], outputs) == []
    assert "audio" not in outputs
    assert "handout" in teaching["Overview map"]

    profile = read(REFERENCES / "profile.md")
    assert missing(["ink", "pens"], table_row(profile, "`handout_theme`")) == []
    assert "handout" not in table_row(profile, "`outputs`").split("|")[2]
    members = line_starting(profile, "  - for `outputs`, a value that is not a YAML list")
    assert missing(["review_sheet", "handout"], members) == []
    assert "audio" not in members

    gate = read(REFERENCES / "gate.md")
    commands = read(REFERENCES / "commands.md")
    codes = sections(commands)["Exit codes"]
    assert missing(["`handout validate`", "`handout render`"], table_row(codes, "1")) == []
    assert "`handout render`" in table_row(codes, "3")
    assert '{"path", "pages", "theme", "warnings"}' in line_starting(commands, "**Commands that write a file**")
    assert "every page of a handout or review sheet" in line_starting(gate, "**After a visual check.**")

    markdown = sections(read(REFERENCES / "output-targets" / "markdown.md"))
    for name, writer in (("handout.md", "you"), ("figures/", "you"), ("handout.pdf", "`handout render`")):
        assert writer in table_row(markdown["Unit folder"], f"`{name}`").split("|")[2], name
    assert "handout.pdf" in markdown["Delivering"]

    assert missing(["handout.pdf", "after the pretest"], read(REFERENCES / "output-targets" / "obsidian.md")) == []
    assert "tutor-any-lecture handout render" in read(REFERENCES / "agents" / "generic.md")


def test_profile_suggestions_run(tmp_cfg, capsys):
    paragraph = line_starting(read(REFERENCES / "profile.md"), "**First run asks nothing.**")
    commands = [span for span in CODE_SPAN_RE.findall(paragraph) if "KEY VALUE" not in span and "profile set" in span]
    assert commands == [
        'tutor-any-lecture profile set outputs "[explanation, pretest, quiz, cards, map, handout]"',
        "tutor-any-lecture profile set handout_theme pens",
    ]
    for command in commands:
        assert main(shlex.split(command)[1:]) == 0
    capsys.readouterr()
    profile = load_profile()
    assert "handout" in profile.outputs
    assert profile.handout_theme == "pens"


# ---- the READMEs and the changelog ----

READMES = {
    ROOT / "README.md": {"becomes": "What one lecture becomes", "extras": "Optional extras", "thanks": "Acknowledgements",
                         "bullet": "- **Handout.**"},
    ROOT / "README.zh-CN.md": {"becomes": "一节课会变成什么", "extras": "可选的附加产出", "thanks": "致谢",
                               "bullet": "- **排版讲义**"},
}


@pytest.mark.parametrize("path, names", READMES.items(), ids=lambda value: getattr(value, "name", ""))
def test_readmes_describe_the_handout(path, names):
    found = sections(read(path))
    bullet = line_starting(found[names["extras"]], names["bullet"])
    assert missing(["`tutor-any-lecture handout render --unit DIR`", "`handout.pdf`", "`--theme pens`",
                    "`skills/tutor-any-lecture/references/handout.md`"], bullet) == []
    assert missing(["`handout`", "`review_sheet`"], found[names["becomes"]]) == []


def test_readmes_credit_every_font():
    fonts = {asset.project for asset in load_manifest() if asset.file.startswith("fonts/")}
    assert len(fonts) >= 10
    for path, names in READMES.items():
        assert missing(sorted(fonts), sections(read(path))[names["thanks"]]) == [], path.name


def test_changelog_names_the_handout():
    newest = next(iter(sections(read(ROOT / "CHANGELOG.md")).values()))
    (bullet,) = [line for line in newest.splitlines() if line.startswith("- ") and "handout" in line.lower()]
    assert bullet.startswith("- Get Anki cards")
    assert bullet.endswith("Ask for a handout and you get the lecture as a few typeset pages by topic, with a map of the "
                           "ideas first and room for your own notes.")
