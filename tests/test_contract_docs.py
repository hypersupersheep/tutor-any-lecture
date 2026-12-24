"""The writing contract, the rules for the teaching data and for the quizzes, and the gate, as the skill's documents state them."""

import re
from pathlib import Path

import pytest

SKILL_DIR = Path(__file__).resolve().parent.parent / "skills" / "tutor-any-lecture"
HEADING_RE = re.compile(r"^(#{1,6}) ")
FENCE_RE = re.compile(r"^\s*(```|~~~)")
CJK_RE = re.compile(r"[㐀-䶿一-鿿぀-ヿ가-힯]")


# ---------------------------------------------------------------- local helpers


def read(rel: str) -> str:
    """A file under skills/tutor-any-lecture/."""
    return (SKILL_DIR / rel).read_text(encoding="utf-8")


def _outside_fences(lines: list[str]) -> list[bool]:
    """For each line, whether it lies outside a fenced block (a fence line is inside)."""
    out, fence = [], None
    for line in lines:
        if fence is not None:
            out.append(False)
            if line.lstrip().startswith(fence):
                fence = None
            continue
        m = FENCE_RE.match(line)
        if m:
            fence = m.group(1)
        out.append(m is None)
    return out


def section(text: str, heading: str) -> str:
    """From the line equal to ``heading`` to the next heading of the same or a higher level.

    Lines inside fenced blocks are never headings.
    """
    lines = text.split("\n")
    outside = _outside_fences(lines)
    (start,) = [i for i, line in enumerate(lines) if line == heading and outside[i]]
    level = len(HEADING_RE.match(heading).group(1))
    end = next(
        (
            i
            for i in range(start + 1, len(lines))
            if outside[i] and (m := HEADING_RE.match(lines[i])) and len(m.group(1)) <= level
        ),
        len(lines),
    )
    return "\n".join(lines[start:end])


def fences(text: str) -> list[list[str]]:
    """The lines inside each fenced block of ``text``, fence lines left out."""
    lines = text.split("\n")
    out: list[list[str]] = []
    current: list[str] | None = None
    fence = None
    for line in lines:
        if fence is not None:
            if line.lstrip().startswith(fence):
                out.append(current)
                fence, current = None, None
            else:
                current.append(line)
            continue
        m = FENCE_RE.match(line)
        if m:
            fence, current = m.group(1), []
    return out


def paragraph_starting(text: str, start: str) -> str:
    """The paragraph (up to the next blank line) whose first line starts with ``start``."""
    (para,) = [p for p in text.split("\n\n") if p.startswith(start)]
    return para


# ---------------------------------------------------------------- the writing contract


def chinese_strings(writing: str) -> list[str]:
    """The code spans in the Chinese column of the table of fixed strings."""
    rows = [line for line in section(writing, "## Language and terms").split("\n") if line.startswith("| `")]
    return [span for row in rows for span in re.findall(r"`([^`]+)`", row.split("|")[2])]


def note_skeleton(writing: str) -> list[str]:
    """The lines of the note's skeleton."""
    (lines,) = [x for x in fences(section(writing, "## The shape of the note")) if "# <Unit title>" in x]
    return lines


def test_writing_states_attribution_rules():
    writing = read("references/writing.md")
    own = section(writing, "## Your own words")
    for s in (
        "**Never give the lecturer what they did not say.** When they name one side of a contrast, the other side is "
        "yours.",
        "Add no date, number, name, study or session number from memory.",
    ):
        assert s in own, s
    assert writing.count("to whoever made it") == 1
    errata = section(writing, "## Not covered and errata")
    assert "`Should be` says whose slip it was only when that is certain." in errata


def test_writing_places_why_prompts_and_faded_examples():
    writing = read("references/writing.md")
    heading = "## Derivations, formulas, code, exercises"
    assert writing.split("\n").count(heading) == 1
    part = section(writing, heading)
    for s in (
        "End with one question about a step whose reason the lecturer gave",
        "After at most 15 steps a sentence says what has been shown.",
    ):
        assert s in part, s
    assert "*为什么<那一步>？*" in chinese_strings(writing)
    assert "a parallel case with new numbers, the first steps done, at least two left." in section(
        writing, "## Questions in the note")
    assert "before the first sentence that needs it" in section(writing, "## How a section explains")
    teaching = read("references/teaching.md")
    assert "faded example" in teaching and "setup-only" in teaching
    assert "**Why prompts.**" not in teaching
    assert "printed only when the lecture is about that calculation" in teaching


NOTE_LANGUAGE_STRINGS = (
    "## 课前测",
    "## 未讲到的内容和勘误",
    "答案",
    "转写稿和课件勘误",
    "位置",
    "原文",
    "应为",
    "阅读说明：",
    "（助教）",
)


def test_writing_allows_note_language_strings():
    writing = read("references/writing.md")
    language = section(writing, "## Language and terms")
    assert "Use these strings as they stand. In another language translate them, but keep `(tutor)`." in language
    assert [s for s in NOTE_LANGUAGE_STRINGS if s not in chinese_strings(writing)] == []
    stripped = [line.strip() for line in note_skeleton(writing)]
    (start,) = [i for i, line in enumerate(stripped) if line == "<details><summary>Answer</summary>"]
    end = stripped.index("</details>", start)
    assert end - start > 3
    assert stripped[start + 1] == "" and stripped[end - 1] == ""
    assert "Use one spelling of each term across the note, items.json, cards.json and map.json." in language
    overview = section(read("references/teaching.md"), "## Overview map")
    assert "Node labels and edge verbs are written in plan.note_language" in overview
    assert '"用于"' in overview
    # the setting handout_language holds for a handout asked for later too
    assert "when a handout is asked for later and map.json is in another language, they are rewritten first" in overview


def test_the_contract_keeps_its_own_rules():
    from tutor_any_lecture.notecheck import MARKER_NAMES, MARKER_RE, check_note, marker_sections

    writing = read("references/writing.md")
    ((paragraph,),) = fences(section(writing, "## How a section explains"))
    assert paragraph.startswith("Why does an account that pays 10% ")
    note = f"# Interest\n\n## Why savings grow faster every year\n\n{paragraph}\n"
    found = {r.name: r.details for r in check_note(note, "en", "deep", None, "markdown")}
    names = ("uncited_paragraphs", "long_paragraph", "quotes_per_paragraph", "math_form")
    assert {name: found[name] for name in names} == {name: [] for name in names}

    skeleton = note_skeleton(writing)
    comments = [line for line in skeleton if "<!--" in line]
    marks = [m.groups() for line in comments if (m := MARKER_RE.match(line))]
    assert sorted(marks) == sorted((slash, name) for slash in ("", "/") for name in MARKER_NAMES)
    assert len(marks) == len(comments)
    assert {name: len(bodies) for name, bodies in marker_sections("\n".join(skeleton)).items()} == dict.fromkeys(
        MARKER_NAMES, 1)


def test_the_map_holds_the_question_and_the_answer():
    overview = section(read("references/teaching.md"), "## Overview map")
    for start, phrases in {
        "- Node types: ": ("a claim or finding that the lecture argues for", 'the drawing calls it "theorem or result"',
                           "The one case or experiment that shows it is an example. `question` is for what the lecture asks."),
        "- Every edge ": ("Node, verb, node reads as one true sentence.", "only one of the two has an `order`"),
        "- `order` ": ("the question, of type `question`, near its start, and the answer, a theorem",),
        "- Node labels ": ("can be cut inside a word. When a handout is made, keep an English label to 45 characters, "
                           "that of the key node to 28 and a verb to 22",),
    }.items():
        (bullet,) = [line for line in overview.split("\n") if line.startswith(start)]
        for phrase in phrases:
            assert phrase in bullet, phrase
    assert "a finding that a study has shown" not in overview


def test_writing_settles_quotes_measures_and_targets():
    quotations = section(read("references/writing.md"), "## Quotations: few and whole")
    for s in (
        "**In a blockquote** stands a definition or theorem in words, of a sentence or more",
        "`light` quotes definitions and results only, up to a tenth",
    ):
        assert s in quotations, s
    gate = read("references/gate.md")
    for s in (
        "`quote_ratio` is for a Chinese, Japanese or Korean note of a lecture in another script, `quote_share` for "
        "every other note, a Japanese one of a Chinese lecture included.",
        "The obsidian target's `[[#…]]` links and `==highlights==` do not render on GitHub: write for the markdown "
        "target when the note will be read there.",
        "On the markdown target never write `[[#…]]` links: the gate does not check them there, and GitHub shows "
        "them as text.",
    ):
        assert s in gate, s
    assert "do not render on GitHub" in read("references/output-targets/obsidian.md")


def test_documents_agree_on_checks_suspects_and_duration():
    questions = section(read("references/writing.md"), "## Questions in the note")
    assert "one section in a topic, with one or two questions" in questions
    skill = read("SKILL.md")
    assert (
        "With a transcript and slides, run `tutor-any-lecture slides suspects --unit DIR`; "
        "a unit without slides skips it."
    ) in skill
    imp = read("references/adapters/import.md")
    assert "do not ask for it on the first run" in imp
    assert "ask for the media length" not in imp


# ---------------------------------------------------------------- teaching


def test_teaching_states_what_the_pretest_changes():
    quizzing = read("references/quizzing.md")
    for s in (
        "read closely",
        "below 0.4",
        "0.4 to 0.8",
        "above 0.8",
        "a level set in the profile always wins",
        "with the note closed",
        "never triggers a rewrite of the note",
    ):
        assert s in quizzing, s
    teaching = read("references/teaching.md")
    for s in ("in at most two sentences", "no worked steps"):
        assert s in teaching, s
    assert (
        "has at most two sentences: the result, the idea it rests on, its citation, no worked steps"
    ) in section(read("references/writing.md"), "## Questions in the note")
    (level_row,) = [line for line in read("references/profile.md").splitlines() if line.startswith("| `level` |")]
    assert "newest earlier unit's pretest mean (see [quizzing](quizzing.md), Pretest)" in level_row
    assert ", later," not in level_row


def test_teaching_grades_by_rubric_line_and_interleaves_quiz_units():
    quizzing = read("references/quizzing.md")
    assert "name the rubric line you applied" in quizzing
    assert 'whose plan.json lists "quiz"' in quizzing
    assert 'whose plan.json lists "quiz"' in read("SKILL.md")


def h2(text: str) -> list[str]:
    """The H2 headings of ``text``, fenced blocks aside, without their ``##``."""
    lines = text.split("\n")
    return [line[3:] for line, out in zip(lines, _outside_fences(lines)) if out and line.startswith("## ")]


def test_quizzing_answers_what_a_tutor_has_to_decide():
    quizzing = read("references/quizzing.md")
    assert h2(quizzing) == [
        "One question, from asking to logging",
        "What the log does",
        "Pretest",
        "Post quiz",
        'Reviews and "quiz me"',
        "The progress page",
    ]
    for s in (
        'only guessing and "half guessing" are 1; "not very sure", "little sure" and "half sure" are 2; "fairly", '
        '"quite" and "very sure" are 3; in another language go by the same three steps.',
        "surer of one part of what the question asks than of another gets the lower number",
        "a doubt that they say they overcame, or about something the question does not ask, changes nothing",
        "give the lower one and say what was missing",
        "Grade the answer the learner settles on",
        "the learner is right",
        "is an answer: score 0, confidence 1",
        "in one reply with a verdict for each",
        "score 0 with confidence 3",
        "the last one of its first day counts",
        "ask once whether they attended",
        "when there is still none, log 2",
        "that is no hint",
        "An answer that meets no line of it scores 0.",
        "for a slip in arithmetic the right number is enough",
        "Log the answer they had before it, with that number, and not the one after it.",
        "ask for a number beside each answer, and for the missing ones before the first verdict",
        "the next session asks only that and counts on",
        "ask the other `pre` items first and then give the note",
        "at most two for a concept",
        "Say a score that stayed or fell as plainly as a gain, idea by idea.",
        "Say when the next one falls, and offer practice.",
        "delete it from cards.json",
        "Fetch the answers in one go once every reply is in.",
    ):
        assert s in quizzing, s
    for heading, phrases in {
        "## Pretest": (
            "when the answers come without a word on it, leave the flag out and grade",
            "scored below 1 or right by a guess (confidence 1)",
            "the section that teaches what the answer missed when that is another one",
            "Say again that a low score is normal only when one was low.",
            "no gain can show because there is no room for one",
            "a question at its end on the point they missed",
            "What the learner has said about the new topic goes before that mean",
        ),
        "## Post quiz": (
            "when it added none, there is nothing to rewrite or export",
            "name the section of a right but unsure one as optional",
            "Ask whether they want the review tomorrow. After a yes write its D variants",
            "no answer means no",
        ),
        '## Reviews and "quiz me"': ("When d7 and d21 are both open, ask d7, and offer d21 only afterwards.",),
    }.items():
        assert [s for s in phrases if s not in section(quizzing, heading)] == [], heading
    assert 0 <= quizzing.find("items get --unit DIR --id ID") < quizzing.index("**Grade**")
    assert "palette" not in quizzing


def test_teaching_holds_the_data_files_only():
    teaching = read("references/teaching.md")
    assert teaching.startswith("# Teaching data: plan, items, cards, map\n")
    assert [title for title in h2(teaching)
            if title in ("Asking one item", "Pretest", "Post quiz", 'Reviews and "quiz me"')] == []
    opening = section(teaching, "# Teaching data: plan, items, cards, map").split("\n## ")[0]
    for s in ("plan.json", "items.json", "cards.json", "map.json", "suspects", "[quizzing](quizzing.md)"):
        assert s in opening, s
    for heading, s in {
        "## plan.json": "List a concept in a section only when that section teaches it: the pretest sends the learner "
                        "there, by this title, so it is the H2 as the note prints it.",
        "## items.json": "When it asks for a reason, it says which reasons count, and whether naming the flaw of the "
                         "wrong way is enough.",
        "## Practice items": "Give a practice item another form than the variants of its concept where you can: where "
                             "they ask for a number, let it ask for a reason, a contrast or the step that fails. "
                             "Otherwise the later scores show a practised routine.",
        "## Tracked concepts and variants": "are written when their review is wanted: the D variants after the "
                                            "post quiz, once the learner has said that they want the review.",
        "## Cards": "in a post, d1, d7 or d21 attempt of the unit (of an item logged again, the line that counts: "
                    "[quizzing](quizzing.md), What the log does)",
    }.items():
        assert s in section(teaching, heading), heading


def test_teaching_says_what_makes_a_question_fair():
    teaching = read("references/teaching.md")
    for heading, phrases in {
        "## items.json": (
            "among them the usual mistake and a right answer by another way",
            "says whether equality counts, and uses no term that the note has not explained",
            "not that something is wrong (`What is wrong with …`), nor how large the result is",
            "no two tracked concepts use the same case",
            "The calculation goes into the rubric",
            "an item that is wholly yours has `(tutor)` as its citation",
        ),
        "## Tracked concepts and variants": (
            "equally hard (as many steps, as much given)",
            "Make the usual mistake on purpose in each variant before you write its answer",
            "at least one that asks for a step of an argument",
        ),
        "## Cards": ("true by itself: with its condition, and with its letters explained",),
        "## Overview map": (
            "Neighbours on it need no edge: leave the gap rather than invent a verb.",
            "the arrows into it, read aloud, say the lecture's thesis",
        ),
    }.items():
        assert [s for s in phrases if s not in section(teaching, heading)] == [], heading


# ---------------------------------------------------------------- the how-to-read text

HOW_TO_READ_TITLE = {
    "en": (" it follows <title of the lecture, lecturer, institution>.", " it follows Saving and Interest, A. Lecturer, B."),
    "zh": ("这份笔记讲的是<讲座的题目、讲者、学校>。", "这份笔记讲的是《储蓄与利息》，某位讲者。"),
}
HOW_TO_READ_FORMS = {
    "en": {
        "slides and recording": {},
        "recording alone": {"the number of the slide and the time in the recording": "the time in the recording"},
        "slides alone": {"the number of the slide and the time in the recording": "the number of the slide",
                         "is not from the lecture": "is not on the slides"},
        "several slides on a page": {"the number of the slide and": "the number of the page and"},
    },
    "zh": {
        "slides and recording": {},
        "recording alone": {"slide 后面是课件页码，其余是录像时间": "录像时间"},
        "slides alone": {"slide 后面是课件页码，其余是录像时间": "slide 后面是课件页码", "课上没有讲": "课件上没有"},
        "several slides on a page": {"课件页码": "讲义的页码"},
    },
}


@pytest.mark.parametrize("lang, form", [(lang, form) for lang, forms in HOW_TO_READ_FORMS.items() for form in forms])
def test_the_how_to_read_text_is_left_out_of_the_length(lang, form):
    from tutor_any_lecture.notecheck import measure_note

    shape = section(read("references/writing.md"), "## The shape of the note")
    start = {"en": "How to read this note: it follows", "zh": "阅读说明："}[lang]
    (text,) = [line for line in shape.split("\n") if line.startswith(start)]
    for old, new in HOW_TO_READ_FORMS[lang][form].items():
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    title, filled = HOW_TO_READ_TITLE[lang]
    assert text.count(title) == 1

    def length(head: str) -> int:
        note = f"# A unit\n\n{head}- [Interest](#interest)\n\n## Interest\n\nTwo words (1:00).\n"
        return measure_note(note, lang, "deep", 30.0, lang)["length"]["total"]

    without = length("")
    for shown in (text.replace(title, filled), text.replace(title, "")):
        assert length(shown + "\n\n") == without, shown


def test_writing_says_how_the_how_to_read_text_changes():
    bullet = paragraph_starting(read("references/writing.md"), "- **In short**")
    for s in ("goes when the source names neither title nor lecturer", "Without slides the brackets give the time",
              "on slides alone the number of the slide", "`(tutor)` marks what is not on the slides (`课件上没有`)",
              "on a handout with several slides on a page, the number is the page's"):
        assert s in bullet, s


def test_writing_holds_what_the_rehearsals_taught():
    writing = read("references/writing.md")
    for heading, phrases in {
        "## Whom you write for": ("**Show it before you discuss it.**", "are named once, in How to read this note",
                                  "what the lecturer calls important is never an aside",
                                  "one NOTE names the claim most open to dispute"),
        "## How a section explains": ("is taken up where it comes true", "A condition stays with its statement",
                                      "at `quick` too", "set the others in italics"),
        "## Your own words": ("a summary that joins what the lecture leaves apart", "One exception: ",
                              "that this is general knowledge, with `(tutor)`"),
        "## Pictures": ("names all that you added or left out, and what the lecture's own leaves blank",
                        "No asterisk stands inside it"),
        "## Derivations, formulas, code, exercises": ("a question that the lecturer sets for the next class is one",
                                                      "the condition under which it holds"),
        "## Questions in the note": ("take first one for each tracked concept, then one faded example, then the rest",
                                     "the negation of a definition when a question turns it round"),
        "## Not covered and errata": ("neither passes it on nor mends it in silence", "a slip often comes twice",
                                      "`board 12:40`", "`Slide errata` on slides alone (`转写稿勘误`, `课件勘误`)",
                                      "what the note leaves out inside a cited stretch"),
        "## Slides alone": ("Cite the page in every paragraph that is not yours", "Never say what was or was not said in class.",
                            "As a guide, not a check: 60 to 170 words (100 to 300 CJK characters)"),
        "## Length": ("leave out whole points, the least important first, and list them as not covered",
                      "Never shorten by dropping a condition, a doubt, a definition or the step between two others.",
                      "four to six topics an hour, one example to a topic, three questions at most"),
        "## Order of work": ("the slips, the turns the lecturer announces", "At `quick` plan.json can take its place.",
                             "5. Last, the second reading."),
    }.items():
        assert [s for s in phrases if s not in section(writing, heading)] == [], heading


# ---------------------------------------------------------------- the gate

VISUAL_POINT_WORDS = ("callout", "<details>", "formula", "table of contents", "time link", "table", "prose", "map")
NUMBERED_RE = re.compile(r"^(\d+)\. ")


def test_gate_lists_the_eight_visual_points():
    gate = read("references/gate.md")
    visual = read("references/visual-check.md")
    assert visual.startswith("# The visual check\n")
    assert h2(visual) == ["How to render", "The eight points", "One round"]
    points = [line for line in section(visual, "## The eight points").split("\n") if NUMBERED_RE.match(line)]
    assert [int(NUMBERED_RE.match(line).group(1)) for line in points] == list(range(1, 9))
    for line, word in zip(points, VISUAL_POINT_WORDS):
        assert word in line.lower(), (word, line)
    for s in ("never uploaded", "cannot see the rendered page", "there is no second visual round"):
        assert s in visual, s
    after = paragraph_starting(gate, "**After a visual check.**")
    for s in ("[The visual check](visual-check.md)", "a showcase unit", "only rendering can confirm"):
        assert s in after, s
    assert "**Visual check.**" not in gate and "The visual check" not in h2(gate)
    assert "only after [the visual check](references/visual-check.md)" in section(read("SKILL.md"), "## Gate")


# About what a shell tool prints before it cuts a file off.
MAX_DOCUMENT_CHARACTERS = 26_000


def test_every_document_can_be_read_in_one_go():
    lengths = {rel: len(text) for rel, text in skill_documents().items()}
    assert "references/visual-check.md" in lengths
    assert {rel: n for rel, n in lengths.items() if n > MAX_DOCUMENT_CHARACTERS} == {}


def test_gate_has_the_second_report_line():
    from tutor_any_lecture import verify

    assert verify.REPORT_PASS == "Automated checks passed; not visually reviewed."
    assert verify.REPORT_FAIL == "Automated checks failed."
    gate = read("references/gate.md")
    for s in (
        verify.REPORT_PASS,
        verify.REPORT_FAIL,
        "Automated checks passed; reviewed once visually.",
        "Say it only when you rendered the note and walked the eight points yourself in this session",
    ):
        assert s in gate, s


def test_gate_loop_stops_and_explains_warnings():
    gate = read("references/gate.md")
    for s in (
        "If three verify runs in a row end in FAIL with the same check and the same details, stop fixing",
        "one plain sentence per WARN left, in the note language",
        "one for each check, which names what the note leaves out or gets wrong and only sums up points of style",
    ):
        assert s in gate, s
    assert CJK_RE.search(paragraph_starting(gate, "**Honest reporting.**"))


def skill_body() -> str:
    """SKILL.md after its front matter."""
    text = read("SKILL.md")
    return text.split("\n---\n", 1)[1]


def test_skill_points_to_the_new_rules():
    body = skill_body()
    gate = section(body, "## Gate")
    for s in (
        "three verify runs in a row",
        "one plain sentence per WARN left, in the note language",
        "`Automated checks passed; reviewed once visually.`",
        "[gate](references/gate.md)",
    ):
        assert s in gate, s
    assert "which sections to read closely" in section(body, "## Pretest, then deliver")
    assert "with the note closed" in section(body, "## Post quiz")
    assert not CJK_RE.search(body)


def test_skill_md_points_to_quizzing():
    body = skill_body()
    references = section(body, "## References")
    assert ("- [quizzing](references/quizzing.md): asking, grading, logging; the pretest, the post quiz, the reviews, "
            "the progress page.") in references.split("\n")
    introduction = body.split("\n## ", 1)[0].strip()
    assert "Read a reference whole before the step that names it, one file in a call" in introduction
    first, second = [line for line in section(body, "## Step 0: Check the tool").split("\n") if line.startswith("- ")][:2]
    assert first.startswith("- Find the command first: `tutor-any-lecture` on PATH, else the absolute path in ")
    assert first.endswith("Use it for every call. If neither works, offer to install it (below).")
    assert second.startswith('- For a quiz only, go on to "Quiz me and reviews". For a unit that an earlier session '
                             "finished, run doctor once")
    assert "`tutor-any-lecture verify --unit DIR`" in second and "look yourself at what a WARN asks you" in second
    for heading, phase in (("## Pretest, then deliver", "pre"), ("## Post quiz", "post")):
        part = section(body, heading)
        assert "[quizzing](references/quizzing.md) says" in part
        assert (f"`tutor-any-lecture progress log --unit DIR --item ID --phase {phase} --score S --confidence K "
                "--answer TEXT`") in part


def test_skill_says_what_the_delivery_and_the_end_of_a_quiz_hold():
    body = skill_body()
    delivery = section(body, "## Pretest, then deliver")
    (drawing,) = [line for line in delivery.split("\n") if line.startswith("Map drawing: ")]
    assert drawing.startswith('Map drawing: with "map" in plan.outputs and no drawing there yet, run ')
    (deliver,) = [line for line in delivery.split("\n") if line.startswith("Only then deliver the files")]
    message = ("The delivery message starts with what the lecture does not hold, if anything is missing, then the note and "
               "the sections to read closely, if there are any. It holds the "
               "gate's `report` line, one line on the second reading and one plain sentence for each WARN left; "
               "`verify.json` holds the line and what each WARN found.")
    assert 0 <= deliver.find(message) < deliver.index('With "quiz" listed')
    post = section(body, "## Post quiz")
    for s in ("cards add-misses", "the score beside the pretest's", "the days of the reviews, which it prints under `next`",
              "due already is not under `next` but in `progress due`"):
        assert s in post, s
    reviews = section(body, "## Quiz me and reviews")
    assert "`tutor-any-lecture items next --unit DIR --phase practice`" in reviews
    assert [rel for rel, text in skill_documents().items() if "fetches one by id" in text] == []


# ---------------------------------------------------------------- suspects and the speech prompt


def skill_documents() -> dict[str, str]:
    """Every .md file under skills/tutor-any-lecture/: its path there, and its text."""
    return {
        path.relative_to(SKILL_DIR).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(SKILL_DIR.rglob("*.md"))
    }


def test_documents_say_how_to_use_suspects():
    expected = {
        "SKILL.md": (
            "check each pair at its times before you use it",
            "spell a name that is on a slide as the slide has it",
        ),
        "references/teaching.md": (
            "Each entry is one pair",
            "There a pair is listed even when the transcript also has the term.",
            "`count` (how many transcript segments have the word)",
            "`times` (when the first five of them start, in seconds)",
            "A suspect that the lecturer really said is not listed",
            "`times` are seconds; the section writes m:ss.",
        ),
        "references/writing.md": (
            "sources/suspects.json holds leads, not findings",
            "`Place` is the start of the transcript line that holds the words",
        ),
        "references/adapters/local.md": ('`{"heard", "nearest", "ratio", "count", "times"}`',),
        "references/output-targets/markdown.md": (
            "one entry per pair with the nearest slide term, a count and the first times",
        ),
    }
    documents = skill_documents()
    for rel, sentences in expected.items():
        for s in sentences:
            assert s in documents[rel], (rel, s)
    assert [rel for rel, text in documents.items() if '{"time", "heard"' in text] == []


POINTER_RE = re.compile(r"\]\(([^)\s:]+\.md)\), ([A-Z].*?)(?=[).;]| \||$)", re.MULTILINE)


def headings(text: str) -> list[str]:
    """The headings of ``text``, of every level, without their ``#``."""
    lines = text.split("\n")
    return [HEADING_RE.sub("", line) for line, out in zip(lines, _outside_fences(lines)) if out and HEADING_RE.match(line)]


def names_a_heading(words: str, text: str) -> bool:
    """Whether ``words`` begin a heading of ``text``, or a heading of ``text`` begins them."""
    return any(title.startswith(words) or words.startswith(title) for title in headings(text))


def test_every_pointer_names_a_heading():
    pointers = [
        (rel, target, words)
        for rel, text in skill_documents().items()
        for target, words in POINTER_RE.findall(text)
    ]
    assert ("references/writing.md", "gate.md", "Time links") in pointers
    assert [
        (rel, target, words)
        for rel, target, words in pointers
        if not names_a_heading(words, (SKILL_DIR / rel).parent.joinpath(target).read_text(encoding="utf-8"))
    ] == []
    assert not names_a_heading("Derivations, examples and teaching order", read("references/writing.md"))


ROOT = SKILL_DIR.parent.parent
LINK_RE = re.compile(r"\]\(([^)\s]+)\)")
MOVED_RE = re.compile(r"pretest|post quiz|quizz|grad(?:e|ing)|review|confidence|interleav|ask(?:ing)? one item", re.IGNORECASE)


def clauses_naming_teaching(text: str) -> list[str]:
    """Each stretch of ``text`` around ``teaching.md``, up to the nearest bracket, stop, semicolon or cell border."""
    masked = re.sub(r"\[([^\]\n]*)\]\(([^)\s]*)\)", r"<\1 \2>", text)
    return re.findall(r"(?:(?!\. )[^\n;()|])*teaching\.md(?:(?!\. )[^\n;()|])*", masked)


def test_no_document_points_to_a_section_that_moved():
    paths = [*sorted((ROOT / "skills").rglob("*.md")), ROOT / "README.md", ROOT / "README.zh-CN.md"]
    texts = {path: path.read_text(encoding="utf-8") for path in paths}
    clauses = [(path.relative_to(ROOT).as_posix(), clause)
               for path, text in texts.items() for clause in clauses_naming_teaching(text)]
    assert len(clauses) >= 10
    assert [(rel, clause) for rel, clause in clauses if MOVED_RE.search(clause)] == []
    # The search finds the pointers that stood in these documents before the sections moved.
    for old in ("mean (see [teaching](teaching.md), Pretest) |",
                "Grading, confidence, variants and interleaving: [teaching](references/teaching.md)."):
        (clause,) = clauses_naming_teaching(old)
        assert MOVED_RE.search(clause), old
    broken = [
        (path.relative_to(ROOT).as_posix(), target)
        for path, text in texts.items()
        for line, out in zip(text.split("\n"), _outside_fences(text.split("\n"))) if out
        for target in LINK_RE.findall(re.sub(r"`[^`]*`", "", line))
        if not re.match(r"[A-Za-z][A-Za-z0-9+.-]*:|#", target)
        and not (path.parent / target.split("#", 1)[0]).exists()
    ]
    assert broken == []


OLD_CONTRACT = ("0.67", "0.22", "0.15–0.6", "10–40%", "anchor line", "Heard", "quotes.md", "quoting the lecturer")


def test_no_document_states_a_rule_of_the_old_contract():
    documents = skill_documents()
    assert [(rel, s) for rel, text in documents.items() for s in OLD_CONTRACT if s in text] == []


def test_the_other_documents_follow_the_contract():
    documents = skill_documents()
    expected = {
        "SKILL.md": (
            "Errors that would mislead a reader go in the errata section",
            "- [writing](references/writing.md): the note contract: how a section explains, citations and the `(tutor)` "
            "mark, quotations, pictures, questions, length.",
        ),
        "references/teaching.md": (
            "It says how much the note may quote",
            "A practice prompt that needs the picture or the table of its section is asked with the note open.",
            "A prompt may hold `$…$`, but prefer words and plain numbers",
            "List in the errata section only what would mislead a reader who listens or reads along",
            "the copied words begin at the time of their row (`errata_time`)",
        ),
        "references/profile.md": (
            "light definitions and results only, dense the lecturer's key explanations too",
            "every slide cited or listed as not covered",
        ),
        "references/gate.md": (
            "`markers` (an unknown name, one that is never closed or not before the next one, a close without an open, "
            "a second pretest, not-covered or errata section)",
        ),
        "references/output-targets/markdown.md": (
            "A note that will be shared leaves out every picture whose licence does not allow it.",
        ),
        "references/output-targets/obsidian.md": (
            "an exercise uses the formula or convention directly",
            "After verify reports PASS and the pretest is done, copy the note",
        ),
        "references/handout.md": (
            "a CAUTION box at its place: look in both",
            "goes into the note first",
        ),
    }
    assert [(rel, s) for rel, sentences in expected.items() for s in sentences if s not in documents[rel]] == []


def test_the_contents_links_of_the_documents_are_right():
    from tutor_any_lecture.notecheck import check_note

    contents = paragraph_starting(read("references/output-targets/markdown.md"), "- **Table of contents.**")
    examples = re.findall(r"`## ([^`]+)` becomes `#([^`]+)`", contents)
    assert ("What R² measures", "what-r-measures") in examples and len(examples) == 2
    for heading, slug in examples:
        results = check_note(f"- [x](#{slug})\n\n## {heading}\n\nText.\n", "en", "deep", 90, "markdown")
        assert [r.status for r in results if r.name == "toc_mismatch"] == ["PASS"], heading


def test_documents_say_what_the_speech_prompt_does():
    documents = skill_documents()
    local = documents["references/adapters/local.md"]
    assert "steer only about the first half minute of a recording" in local
    assert "take the spelling of names and terms from the slides" in local
    assert [rel for rel, text in documents.items() if "The slide terms in the ASR prompt help" in text] == []


def test_documents_say_what_the_gate_reads():
    documents = skill_documents()
    gate, writing = documents["references/gate.md"], documents["references/writing.md"]
    assert "minutes_basis" in gate and "stands in for it" in gate

    def row(name):
        (line,) = [line for line in gate.split("\n") if line.startswith(f"| `{name}` |")]
        return line

    assert "45 seconds or longer" in row("coverage")
    for s in ("compared by its value and its unit", "has_picture", "`$25亿`"):
        assert s in row("numbers"), s
    for heading, s in {
        "## Length": "code, formulas, citations, pictures, contents, the how-to-read text and marker sections count "
                     "nothing",
        "## Quotations: few and whole": "[T]he",
        "## Not covered and errata": "45 seconds or longer",
    }.items():
        assert s in section(writing, heading), s
    for s in ("is four words", "only for slide numbers"):
        assert s not in writing, s
    assert [rel for rel, text in documents.items() if "per-minute checks become warnings" in text] == []


def test_documents_fetch_the_answer_after_the_question():
    skill = read("SKILL.md")
    pretest = section(skill, "## Pretest, then deliver")
    post = section(skill, "## Post quiz")
    asking = section(read("references/quizzing.md"), "## One question, from asking to logging")
    (step,) = [line for line in asking.split("\n") if line.startswith("3. ")]
    for text, grading in ((pretest, "grade"), (post, "grade"), (asking, "**Grade**")):
        assert 0 <= text.find("items get") < text.index(grading)
    assert step == (
        "3. **Fetch the answer** with `tutor-any-lecture items get --unit DIR --id ID`, now and not earlier: its "
        "output holds the answer and the rubric, and the learner may be able to open it. items.json and cards.json "
        "stay closed until the quiz is over: `items next` prints all you need to ask. Never fetch and log in one "
        "command: the score comes after you have read the rubric.")
    (write,) = [line for line in section(skill, "## Write").split("\n") if line.startswith("2. ")]
    (order,) = [line for line in section(read("references/teaching.md"), "## Order of work").split("\n")
                if line.startswith("3. ")]
    for line in (write, order):
        assert "--phase pre`" in line and "items.json" in line
    skeleton = note_skeleton(read("references/writing.md"))
    assert "items.json" in skeleton[skeleton.index("<!-- tal:pretest -->") + 1]


def test_a_new_assignment_only_before_the_pretest_was_asked():
    (step,) = [line for line in section(read("references/gate.md"), "## The loop").split("\n") if "items assign" in line]
    assert "unless a tracked concept changed; then, before the pretest has been asked, rerun `tutor-any-lecture items assign" in step


def test_documents_name_hidden_slides_and_the_chart_file():
    markdown = read("references/output-targets/markdown.md")
    (pages,) = [line for line in markdown.split("\n") if line.startswith("| `sources/slides/pages.json` |")]
    (step,) = [line for line in read("references/adapters/moodle.md").split("\n") if line.startswith("4. ")]
    for text in (pages, step):
        assert "`slides --pptx`" in text or "with `--pptx`" in text
        assert "unread" in text and "hidden" in text and "not shown in the lecture" in text
    (chart,) = [line for line in markdown.split("\n") if line.startswith("- `<workspace>/progress/<course>.svg`")]
    said = "a # or % of the course's name as ＃ or ％"
    assert said in read("references/quizzing.md") and said in chart
