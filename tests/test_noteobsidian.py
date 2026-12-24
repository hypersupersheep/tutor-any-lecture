import json
import re
from importlib import resources

import pytest

from tutor_any_lecture.cli import main
from tutor_any_lecture.notecheck import check_note
from tutor_any_lecture.noteobsidian import COPY_NAME, to_obsidian


def sample(name: str) -> str:
    return resources.files("tutor_any_lecture").joinpath("data", name, "explanation.md").read_text(encoding="utf-8")


def words(text: str) -> list[str]:
    """The words of a note or its copy, without the marks of quotes, of the answers' boxes and of <details>."""
    text = re.sub(r"\[!(?:question|info)\][-+]|</?(?:details|summary)[^>]*>", " ", text)
    return re.sub(r"^[ >]+", "", text, flags=re.MULTILINE).split()


@pytest.mark.parametrize("name", ["sample", "sample-zh"])
def test_every_answer_of_the_samples_becomes_a_callout(name):
    note = sample(name)
    copy, folded = to_obsidian(note)
    assert folded == 7
    assert "<details" not in copy and "</details>" not in copy
    callouts = [line for line in copy.split("\n") if re.match(r"> \[!(question|info)\]- \S", line)]
    assert len(callouts) == 7
    assert [line.startswith("> [!info]- ") for line in callouts] == [False] * 6 + [True]
    assert words(copy) == words(note)


@pytest.mark.parametrize("name", ["sample", "sample-zh"])
def test_outside_the_answers_the_samples_stay_as_they_are(name):
    note = sample(name)
    outside = re.sub(r"\n *<details>.*?</details>(?=\n)", "", note, flags=re.DOTALL)
    copy = re.sub(r"\n\n> \[!(?:question|info)\]- (?:.*\n)(?:>.*\n)*(?=\n)", "\n", to_obsidian(note)[0])
    lines = [[line for line in text.split("\n") if line] for text in (outside, copy)]
    assert lines[0] == lines[1]


@pytest.mark.parametrize("note, copy", [
    ("*Why?*\n\n<details><summary>Answer</summary>\n\nSo (0:42).\n\n</details>\n\nNext.\n",
     "*Why?*\n\n> [!question]- Answer\n> So (0:42).\n\nNext.\n"),
    ("Why?\n<details><summary>Answer</summary>\n\nSo.\n\n</details>\nNext.",
     "Why?\n\n> [!question]- Answer\n> So.\n\nNext."),
    ("<details><summary>Answer</summary>Because.</details>", "> [!question]- Answer\n> Because."),
    ("<details><summary>Answer</summary> One\ntwo.</details>\n", "> [!question]- Answer\n> One\n> two.\n"),
    ("<details>\n\n<summary>Answer</summary>\n\nYes.\n\n</details>\n", "> [!question]- Answer\n> Yes.\n"),
    ("<details>\n  <summary> <b>My</b> answer </summary>\n\n\nOne.\n\n\nTwo.\n\n\n</details>\n",
     "> [!question]- <b>My</b> answer\n> One.\n>\n>\n> Two.\n"),
    ('<DETAILS class="open">\n<Summary id="a">Answer</SUMMARY>\nYes.\n</Details >\n', "> [!question]- Answer\n> Yes.\n"),
    ("<details\n  id=\"a\"><summary>Answer</summary>\nYes.\n</details>\n", "> [!question]- Answer\n> Yes.\n"),
    ("Why? <details><summary>Answer</summary>So.</details> Go on.", "Why?\n\n> [!question]- Answer\n> So.\n\nGo on."),
    ("<details><summary>A</summary>1</details><details><summary>B</summary>2</details>",
     "> [!question]- A\n> 1\n\n> [!question]- B\n> 2"),
    ("<details><summary>A</summary>\n\n1\n\n</details>\n<details><summary>B</summary>\n\n2\n\n</details>",
     "> [!question]- A\n> 1\n\n> [!question]- B\n> 2"),
    ("<details><summary></summary>\n\nYes.\n\n</details>", "> [!question]-\n> Yes."),
    ("<details><summary>Answer</summary></details>", "> [!question]- Answer"),
    ("问题？\n<details><summary>答案</summary>\n\n一样多：只按本金付息（2:33）。\n\n</details>\n下一段。",
     "问题？\n\n> [!question]- 答案\n> 一样多：只按本金付息（2:33）。\n\n下一段。"),
    ("Why?\r\n<details><summary>Answer</summary>\r\n\r\nSo.\r\n\r\n</details>\r\nNext.\r\n",
     "Why?\n\n> [!question]- Answer\n> So.\n\nNext.\n"),
], ids=["empty-lines-round-it", "no-empty-line-round-it", "one-line", "text-behind-the-summary", "summary-below",
        "empty-lines-inside", "letter-case-and-attributes", "tag-over-two-lines", "inside-a-line", "two-on-a-line",
        "two-in-a-row", "no-words-in-the-summary", "nothing-in-it", "chinese", "windows-line-ends"])
def test_an_answer_becomes_a_folded_callout(note, copy):
    assert to_obsidian(note) == (copy, len(re.findall(r"<details", note, re.IGNORECASE)))
    if "\r" not in note:  # the gate reads the file with \n
        shape = next(r for r in check_note(note, "en", "deep", 90, "obsidian") if r.name == "details_shape")
        assert shape.status == "PASS"


@pytest.mark.parametrize("content", [
    "Take\n\n$$\n\\begin{aligned}\na &= b \\\\\nc &= d\n\\end{aligned}\n$$\n\nand go on.",
    "| a | b |\n|---|---|\n| $x$ | 2 |",
    "```html\n<details>\n\n  <summary>x</summary>\n</details>\n```",
    "> [!NOTE]\n> Take care (tutor).\n>\n> Twice.",
    "- one\n  - two\n\n    more of two",
    "<table>\n<tr><td>x</td></tr>\n</table>",
    "<!-- a note\nto myself -->",
], ids=["formula", "table", "fence", "box", "list", "html", "comment"])
@pytest.mark.parametrize("indent", ["", "   "], ids=["at-the-margin", "in-an-item"])
def test_what_an_answer_holds_stays(content, indent):
    lines = ["<details><summary>Answer</summary>", "", *content.split("\n"), "", "</details>"]
    note = "\n".join(["1. Why?", *(indent + line if line else "" for line in lines)])
    quoted = "\n".join("> " + line if line else ">" for line in content.split("\n"))
    assert to_obsidian(note) == (f"1. Why?\n\n> [!question]- Answer\n{quoted}", 1)


def test_an_answer_indented_less_or_with_a_tab():
    assert to_obsidian("1. Why?\n   <details><summary>A</summary>\n\n So.\n\n\t- one\n</details>")[0] == (
        "1. Why?\n\n> [!question]- A\n> So.\n>\n>  - one")


@pytest.mark.parametrize("opening, begins", [
    ("<details open>", "> [!question]+ A"),
    ('<details class="x" OPEN="">', "> [!question]+ A"),
    ('<details class="not open" data-open="open">', "> [!question]- A"),
])
def test_an_open_answer_stays_open(opening, begins):
    assert to_obsidian(f"{opening}<summary>A</summary>\n\nx\n\n</details>")[0] == f"{begins}\n> x"


def test_the_errata_are_an_info_box():
    table = "| Place | As given |\n|---|---|\n| 5:22 | hard |"
    details = f"<details><summary>Errata</summary>\n\n{table}\n\n</details>"
    quoted = "> " + table.replace("\n", "\n> ")
    assert to_obsidian(f"{details}\n\n<!-- tal:errata -->\n{details}\n<!-- /tal:errata -->\n")[0] == (
        f"> [!question]- Errata\n{quoted}\n\n"
        f"<!-- tal:errata -->\n\n> [!info]- Errata\n{quoted}\n\n<!-- /tal:errata -->\n")


@pytest.mark.parametrize("note, copy", [
    ("> Why?\n> <details><summary>A</summary>\n>\n> So.\n>\n> </details>\n> Next.",
     "> Why?\n>\n> > [!question]- A\n> > So.\n>\n> Next."),
    ("> [!NOTE]\n> <details><summary>A</summary>So.</details>\nNext.",
     "> [!NOTE]\n>\n> > [!question]- A\n> > So.\n>\nNext."),
    ("> > <details><summary>A</summary>\n> >\n> > So.\n> >\n> > </details>", "> > > [!question]- A\n> > > So."),
    ("> 1. Why?\n>    <details><summary>A</summary>\n>\n>    So.\n>\n>    </details>\n> 2. Next?",
     "> 1. Why?\n>\n> > [!question]- A\n> > So.\n>\n> 2. Next?"),
    ("1. > Why?\n   > <details><summary>A</summary>So.</details>\n2. Next?",
     "1. > Why?\n   >\n   > > [!question]- A\n   > > So.\n   >\n2. Next?"),
    ("> x\n>\n<details><summary>A</summary>So.</details>\n>\n> y", "> x\n>\n\n> [!question]- A\n> So.\n\n>\n> y"),
], ids=["quote", "box", "quote-in-a-quote", "list-in-a-quote", "quote-in-a-list", "between-quotes"])
def test_an_answer_in_a_quote_gets_one_more_level(note, copy):
    assert to_obsidian(note) == (copy, 1)


@pytest.mark.parametrize("summary, title", [
    ("1. Why?", "1\\. Why?"), ("2) How?", "2\\) How?"), ("- a dash", "\\- a dash"), ("# 3", "\\# 3"), ("> 0?", "\\> 0?"),
    ("*Why* this?", "*Why* this?"), ("**1.** Why?", "**1.** Why?"), ("1.5 m?", "1.5 m?"), ("-1 or 1?", "-1 or 1?"),
    ("#exam", "#exam"),
])
def test_a_title_begins_no_list_no_heading_and_no_quote(summary, title):
    # Obsidian reads a title as Markdown: "1. Why?" became a list of one item there, without its number
    assert to_obsidian(f"<details><summary>{summary}</summary>\n\nSo.\n\n</details>\n")[0] == (
        f"> [!question]- {title}\n> So.\n")


def test_an_answer_in_an_answer():
    note = ("1. Why?\n   <details><summary>A</summary>\n\n   So.\n   <details open><summary>B</summary>\n\n"
            "   ```\n     x\n   ```\n\n   </details>\n   Then.\n\n   </details>")
    assert to_obsidian(note) == (
        "1. Why?\n\n> [!question]- A\n> So.\n>\n> > [!question]+ B\n> > ```\n> >   x\n> > ```\n>\n> Then.", 2)


ANSWER = "   <details><summary>A</summary>\n\n   So.\n\n   </details>\n"
FOLDED = "\n> [!question]- A\n> So.\n\n"


@pytest.mark.parametrize("written, seen", [
    ((1, 2, 3), (1, 2, 3)),
    ((1, 1, 1), (1, 2, 3)),
    ((3, 3, 7), (3, 4, 5)),
])
def test_an_interrupted_list_keeps_the_numbers_a_reader_sees(written, seen):
    note = "".join(f"{n}. Why?\n{ANSWER}" for n in written)
    assert to_obsidian(note) == ("".join(f"{n}. Why?\n{FOLDED}" for n in seen).removesuffix("\n"), 3)


def test_the_gate_lets_a_list_of_ones_pass():
    note = "## T\n\n<!-- tal:check -->\n" + f"1. Why?\n{ANSWER}" * 3 + "<!-- /tal:check -->\n"
    assert [r.name for r in check_note(note, "en", "deep", 90, "obsidian") if r.status == "FAIL"] == []


@pytest.mark.parametrize("note, copy", [
    # No answer interrupts these.
    ("1. a\n1. b\n\ntext\n\n1. Why?\n" + ANSWER, "1. a\n1. b\n\ntext\n\n1. Why?\n" + FOLDED[:-1]),
    ("1. a\n1. b\n\n<details><summary>A</summary>So.</details>\n\n1. c", "1. a\n1. b\n\n> [!question]- A\n> So.\n\n1. c"),
    ("1. > <details><summary>A</summary>So.</details>\n1. b", "> > [!question]- 1\\. A\n> > So.\n\n2. b"),
    # A list of another kind, or behind a text, begins anew.
    (f"1. a\n{ANSWER}1. b\n1) c\n1) d", f"1. a\n{FOLDED}2. b\n1) c\n1) d"),
    (f"1. a\n{ANSWER}1. b\n\ntext\n\n1. c\n1. d", f"1. a\n{FOLDED}2. b\n\ntext\n\n1. c\n1. d"),
    ("> 1. a\n>    <details><summary>A</summary>\n>\n>    So.\n>\n>    </details>\n> 1. b",
     "> 1. a\n>\n> > [!question]- A\n> > So.\n>\n> 2. b"),
    # A list in the item, and lines that only look like items.
    (f"1. a\n   1. b\n   1. c\n{ANSWER}1. d", f"1. a\n   1. b\n   1. c\n{FOLDED}2. d"),
    (f"1. a\n\n   ```\n   1. x\n   ```\n{ANSWER}1. b", f"1. a\n\n   ```\n   1. x\n   ```\n{FOLDED}2. b"),
], ids=["another-list", "at-the-margin-already", "quote-in-the-item", "other-mark", "text-between", "in-a-quote", "list-in-an-item",
        "code"])
def test_only_the_items_of_the_interrupted_list_are_numbered(note, copy):
    assert to_obsidian(note)[0] == copy


def test_two_answers_in_one_list_and_a_text_below_it():
    note = f"1. First?\n{ANSWER}\n2. Second?\n\n{ANSWER}\nText."
    assert to_obsidian(note) == (f"1. First?\n{FOLDED}2. Second?\n{FOLDED}Text.", 2)


def test_a_wider_number_does_not_push_a_text_out_of_its_item():
    # Behind "10. " a text begins one column further on than behind "1. ".
    nine = f"1. a\n{ANSWER}" * 9
    assert to_obsidian(f"{nine}1. b\n{ANSWER}")[0].endswith(f"9. a\n{FOLDED}10. b\n{FOLDED[:-1]}")
    copy = to_obsidian(f"{nine}1. b\n\n   - c\n{ANSWER}")[0]
    assert copy.endswith("1. b\n\n   - c\n\n   > [!question]- A\n   > So.\n") and "\n2. " not in copy


@pytest.mark.parametrize("note, copy", [
    (f"1. a?\n{ANSWER}\n   b?\n{ANSWER}1. c?\n{ANSWER}",
     "1. a?\n\n   > [!question]- A\n   > So.\n\n   b?\n\n   > [!question]- A\n   > So.\n\n"
     "1. c?\n\n   > [!question]- A\n   > So.\n"),
    ("> 1. a?\n>    <details><summary>A</summary>\n>\n>    So.\n>\n>    </details>\n>\n>    b.",
     "> 1. a?\n>\n>    > [!question]- A\n>    > So.\n>\n>    b."),
    ("- a\n  - b\n    <details><summary>A</summary>\n\n    So.\n\n    </details>\n  - c\n- d",
     "- a\n  - b\n\n    > [!question]- A\n    > So.\n\n  - c\n- d"),
    # four blanks in front of the quote would make code of it below a callout at the margin
    ("10. a\n    <details><summary>A</summary>\n\n    So.\n\n    </details>\n    > <details><summary>B</summary>\n    >\n"
     "    > No.\n    >\n    > </details>\n",
     "10. a\n\n    > [!question]- A\n    > So.\n\n    >\n    > > [!question]- B\n    > > No.\n"),
], ids=["text-below", "text-below-in-a-quote", "list-in-a-list", "quote-below"])
def test_an_answer_stays_in_its_item_when_the_margin_would_break_the_list(note, copy):
    assert to_obsidian(note)[0] == copy


def whole(mark: str, title: str, lead: str = "") -> str:
    """An item that is a <details> and nothing else, behind ``lead``."""
    under = lead + " " * (len(mark) + 1)
    return (f"{lead}{mark} <details><summary>{title}</summary>\n{lead.rstrip()}\n{under}So.\n{lead.rstrip()}\n"
            f"{under}</details>\n")


@pytest.mark.parametrize("note, copy", [
    (whole("1.", "Why?") + whole("2.", "How?"), "> [!question]- 1\\. Why?\n> So.\n\n> [!question]- 2\\. How?\n> So.\n"),
    (whole("1.", "Why?") + whole("1.", "How?"), "> [!question]- 1\\. Why?\n> So.\n\n> [!question]- 2\\. How?\n> So.\n"),
    (whole("1)", "Why?") + "\n" + whole("2)", "How?"),
     "> [!question]- 1\\) Why?\n> So.\n\n> [!question]- 2\\) How?\n> So.\n"),
    (whole("-", "Why?") + whole("-", "How?"), "> [!question]- Why?\n> So.\n\n> [!question]- How?\n> So.\n"),
    (f"1. a\n{whole('1.', 'Why?')}1. b\n\nText.", "1. a\n\n> [!question]- 2\\. Why?\n> So.\n\n3. b\n\nText."),
    (f"{whole('1.', 'Why?')}1. a\n1. b", "> [!question]- 1\\. Why?\n> So.\n\n2. a\n3. b"),
    (f"1. a\n1. b\n{whole('1.', 'Why?')}", "1. a\n1. b\n\n> [!question]- 3\\. Why?\n> So.\n"),
    (f"1. a\n{ANSWER}{whole('1.', 'Why?')}1. b\n{ANSWER}",
     f"1. a\n{FOLDED}> [!question]- 2\\. Why?\n> So.\n\n3. b\n{FOLDED[:-1]}"),
    (f"1. a\n{whole('1.', 'Why?', '   ')}{whole('1.', 'How?', '   ')}   1. b\n1. c",
     "1. a\n\n   > [!question]- 1\\. Why?\n   > So.\n\n   > [!question]- 2\\. How?\n   > So.\n\n   3. b\n1. c"),
    (whole("1.", "Why?", "> ") + whole("1.", "How?", "> ") + "> 1. a",
     "> > [!question]- 1\\. Why?\n> > So.\n>\n> > [!question]- 2\\. How?\n> > So.\n>\n> 3. a"),
    (f"<!-- tal:errata -->\n{whole('1.', 'Errata')}<!-- /tal:errata -->",
     "<!-- tal:errata -->\n\n> [!info]- 1\\. Errata\n> So.\n\n<!-- /tal:errata -->"),
    ("Why?\n2. <details><summary>A</summary>So.</details>", "Why?\n\n> [!question]- 2\\. A\n> So."),
    ("1. - <details><summary>A</summary>So.</details>\n   - <details open><summary>B</summary>So.</details>\n2. a",
     "> [!question]- 1\\. A\n> So.\n\n> [!question]+ B\n> So.\n\n2. a"),
    (f"<details><summary>A</summary>\n\n{whole('1.', 'Why?')}\n</details>",
     "> [!question]- A\n> > [!question]- 1\\. Why?\n> > So."),
], ids=["numbered", "ones", "bracket", "bullets", "between-two-items", "first", "last", "beside-another-answer",
        "inner-list", "in-a-quote", "errata", "number-in-a-text", "list-that-begins-an-item", "in-an-answer"])
def test_an_answer_that_is_its_item_takes_the_place_of_the_item(note, copy):
    assert to_obsidian(note) == (copy, note.count("<details"))


@pytest.mark.parametrize("note, copy", [
    (f"{whole('1.', 'Why?')}\n   b\n1. c", "> [!question]- 1\\. Why?\n> So.\n\nb\n\n2. c"),
    (f"{whole('1.', 'Hint')}{ANSWER}1. c", "> [!question]- 1\\. Hint\n> So.\n\n> [!question]- A\n> So.\n\n2. c"),
    (f"{whole('10.', 'Why?')}\n    ```\n      x\n    ```\n\n    - b", "> [!question]- 10\\. Why?\n> So.\n\n```\n  x\n```\n\n- b"),
    (f"{whole('1.', 'Why?')}\n   > 1. a\n1. c", "> [!question]- 1\\. Why?\n> So.\n\n> 1. a\n\n2. c"),
], ids=["text", "answer", "deep-code-and-list", "quote"])
def test_what_else_the_item_holds_moves_with_it(note, copy):
    assert to_obsidian(note)[0] == copy


def test_the_text_of_an_item_follows_its_wider_number():
    copy = to_obsidian(whole("1.", "Why?") * 9 + "1. b\n\n   1. c\n\n   ```\n   x\n   ```\n1. d")[0]
    assert copy.endswith("- 9\\. Why?\n> So.\n\n10. b\n\n    1. c\n\n    ```\n    x\n    ```\n11. d")


@pytest.mark.parametrize("below", ["1. c", "Text.\n\n1. c"])
def test_an_item_that_ends_with_a_list_the_next_item_would_join(tmp_path, capsys, below):
    note = f"{whole('1.', 'Why?')}\n   1. a\n   1. b\n\n{below}"
    write_note(tmp_path, note)
    assert main(["note", "obsidian", "--unit", str(tmp_path)]) == 0
    copy, err = (tmp_path / COPY_NAME).read_text(encoding="utf-8"), capsys.readouterr().err
    if below == "1. c":  # c would be number 3
        assert copy == note
        assert err.startswith("warning: explanation.md: line 1: ") and "write a text before it" in err
    else:
        assert copy == f"> [!question]- 1\\. Why?\n> So.\n\n1. a\n1. b\n\n{below}" and err == ""


@pytest.mark.parametrize("note", [
    "```html\n<details><summary>A</summary>\n\nx\n\n</details>\n```",
    "- ~~~\n  <details><summary>A</summary>x</details>\n  ~~~",
    "> ```\n> <details><summary>A</summary>x</details>\n> ```",
    "Write `<details><summary>A</summary>x</details>`.",
    "<!-- <details><summary>A</summary>x</details> -->",
    "1. a\n1. b\n\n![[figures/a.png|text]] and [[#Heading]]\n\n> [!NOTE]\n> x  \n\ttab ",
    "",
])
def test_code_comments_and_the_rest_stay(note):
    assert to_obsidian(note) == (note, 0)


def test_the_words_of_a_summary_may_name_a_tag():
    assert to_obsidian("<details><summary>What is `</details>`?</summary>\n\nA `</summary>`.\n\n</details>")[0] == (
        "> [!question]- What is `</details>`?\n> A `</summary>`.")


def write_note(unit, note: str):
    path = unit / "explanation.md"
    path.write_text(note, encoding="utf-8", newline="\n")
    return path


@pytest.mark.parametrize("unreadable", [
    "<details>\nNo summary.\n</details>",
    "<details><summary>Never closed</summary>",
    "| a |\n|---|\n| <details><summary>A</summary>x</details> |",
    "<div>\n<details><summary>A</summary>x</details>\n</div>",
    "> <details><summary>A</summary>\nx\n> </details>",
], ids=["no-summary", "not-closed", "table", "other-html", "leaves-its-quote"])
def test_what_cannot_be_read_stays_and_is_named(tmp_path, capsys, unreadable):
    write_note(tmp_path, f"# T\n\n<details><summary>A</summary>x</details>\n\n{unreadable}\n")
    number = 5 + unreadable[: unreadable.index("<details")].count("\n")
    assert main(["note", "obsidian", "--unit", str(tmp_path)]) == 0
    out, err = capsys.readouterr()
    assert json.loads(out)["folded"] == 1
    assert (tmp_path / COPY_NAME).read_text(encoding="utf-8") == f"# T\n\n> [!question]- A\n> x\n\n{unreadable}\n"
    (line,) = err.splitlines()
    assert line.startswith(f"warning: explanation.md: line {number}: ")


IN_IT = "<details><summary>B</summary>\n<details><summary>C</summary>x</details>\n</details>"


@pytest.mark.parametrize("unreadable, numbers", [
    (f"<div>\n<details><summary>A</summary>\n{IN_IT}\n</details>\n</div>", [4, 5, 6]),
    (f"<details><summary>A\nor so</summary>\n{IN_IT}\n</details>", [3, 5, 6]),
    ("| a |\n|---|\n| <details><summary>A</summary><details><summary>B</summary>x</details></details> |", [5, 5]),
    ("<details><summary>A <details><summary>B</summary>x</details></summary></details>", [3, 3]),
], ids=["other-html", "summary-over-two-lines", "table", "in-a-summary"])
def test_those_inside_one_that_stays_are_named_too(tmp_path, capsys, unreadable, numbers):
    write_note(tmp_path, f"# T\n\n{unreadable}\n")
    assert main(["note", "obsidian", "--unit", str(tmp_path)]) == 0
    out, err = capsys.readouterr()
    assert json.loads(out)["folded"] == 0
    assert (tmp_path / COPY_NAME).read_text(encoding="utf-8") == f"# T\n\n{unreadable}\n"
    assert [int(re.match(r"warning: explanation\.md: line (\d+): ", line)[1]) for line in err.splitlines()] == numbers


def test_the_line_of_an_answer_in_an_answer_is_the_notes_own(tmp_path, capsys):
    write_note(tmp_path, "1. Why?\n   <details>\n\n   <summary>A</summary>\n\n   So.\n   <details>x</details>\n   </details>\n")
    assert main(["note", "obsidian", "--unit", str(tmp_path)]) == 0
    assert "explanation.md: line 7: " in capsys.readouterr().err
    assert (tmp_path / COPY_NAME).read_text(encoding="utf-8") == (
        "1. Why?\n\n> [!question]- A\n> So.\n> <details>x</details>\n")


def test_the_copy_is_written_beside_the_note(tmp_path, capsys):
    unit = tmp_path / "课程 资料" / "第1周"
    unit.mkdir(parents=True)
    note = "# T\r\n\r\n1. 为什么？\r\n   <details><summary>答案</summary>\r\n\r\n   $x$\r\n\r\n   </details>\r\n"
    (unit / "explanation.md").write_bytes(note.encode("utf-8"))
    assert main(["note", "obsidian", "--unit", str(unit)]) == 0
    out, err = capsys.readouterr()
    path = unit / COPY_NAME
    assert COPY_NAME == "explanation.obsidian.md"
    assert json.loads(out) == {"path": str(path), "folded": 1} and err == ""
    assert path.read_bytes().decode("utf-8") == "# T\n\n1. 为什么？\n\n> [!question]- 答案\n> $x$\n"
    assert (unit / "explanation.md").read_bytes().decode("utf-8") == note
    assert main(["note", "obsidian", "--unit", str(unit)]) == 0  # it writes over its own copy


def test_a_unit_without_a_note(tmp_path, capsys):
    assert main(["note", "obsidian", "--unit", str(tmp_path)]) == 1
    assert capsys.readouterr().err.startswith("explanation.md: not found in ")
    assert not (tmp_path / COPY_NAME).exists()
