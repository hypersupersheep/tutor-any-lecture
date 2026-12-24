import json
from importlib import resources

import pytest

from tutor_any_lecture.cli import main
from tutor_any_lecture.notegithub import COPY_NAME, NOTICE, to_github


@pytest.mark.parametrize("note, copy", [
    (r"The mean $\mu$ of $n$ values.", r"The mean $`\mu`$ of $`n`$ values."),
    (r"It is $5\%$, so $\hat{\beta}_1$ and $x_{ij}$.", r"It is $`5\%`$, so $`\hat{\beta}_1`$ and $`x_{ij}`$."),
    (r"设$x$为总体，*则$P(A\mid B)$*。", r"设$`x`$为总体，*则$`P(A\mid B)`$*。"),
    (r"costs \$5 and \$3, $\text{\$5}$", r"costs \$5 and \$3, $`\text{\$5}`$"),
    ("## The $x$ axis", "## The $`x`$ axis"),
    ("[the $x$ axis](a.md)", "[the $`x`$ axis](a.md)"),
    ("> so $x$ holds", "> so $`x`$ holds"),
    ("- so $x$ holds", "- so $`x`$ holds"),
    ("$a$$b$ and $c$", "$`a`$$`b`$ and $`c`$"),
], ids=["inline", "backslash-and-subscript", "chinese-and-italics", "currency", "heading", "link", "quote", "list-item",
        "side-by-side"])
def test_an_inline_formula_is_set_in_githubs_notation(note, copy):
    assert to_github(note)[0] == copy


@pytest.mark.parametrize("note, copy", [
    ("$$x = 1$$", "```math\nx = 1\n```"),
    ("so that\n$$x = 1$$\nholds", "so that\n```math\nx = 1\n```\nholds"),
    ("so that $$x = 1$$ holds (slide 3)", "so that\n```math\nx = 1\n```\nholds (slide 3)"),
    ("$$\n\\begin{aligned}\na &= b \\\\\n\nc &= d\n\\end{aligned}\n$$",
     "```math\n\\begin{aligned}\na &= b \\\\\nc &= d\n\\end{aligned}\n```"),
    ("> [!NOTE]\n> Take $x$:\n> $$\\begin{cases} 1 & x>0 \\\\\n> 0 & x<0 \\end{cases}$$\n> and go on.",
     "> [!NOTE]\n> Take $`x`$:\n> ```math\n> \\begin{cases} 1 & x>0 \\\\\n> 0 & x<0 \\end{cases}\n> ```\n> and go on."),
    ("- $$x = 1$$\n- see $y$", "- ```math\n  x = 1\n  ```\n- see $`y`$"),
    ("1. text\n\n   $$x = 1$$\n\n2. next", "1. text\n\n   ```math\n   x = 1\n   ```\n\n2. next"),
    ("$$a$$\n$$b$$", "```math\na\n```\n```math\nb\n```"),
    ("$$\nx\n> 0\n$$", "```math\nx\n> 0\n```"),
    ("> $$\n> x\n> > 0\n> $$", "> ```math\n> x\n> > 0\n> ```"),
    ("$a$$b$ and $$x$$", "$`a`$$`b`$ and\n```math\nx\n```"),
    ("so\r\n$$x$$\r\nholds", "so\n```math\nx\n```\nholds"),
], ids=["alone", "under-text", "inside-a-line", "rows", "in-a-box", "list-item", "under-a-list-item", "two",
        "row-with-a-greater-sign", "the-same-in-a-quote", "behind-two-inline", "windows-line-ends"])
def test_a_display_formula_becomes_a_block_of_its_own(note, copy):
    assert to_github(note)[0] == copy


@pytest.mark.parametrize("note, copy", [
    ("- text\n $$x$$", "- text\n  ```math\n  x\n  ```"),
    ("- text\n      $$x$$", "- text\n  ```math\n  x\n  ```"),
    ("text\n $$x$$", "text\n```math\nx\n```"),
    ("text\n    $$x$$", "text\n```math\nx\n```"),
    ("- a\n  - b\n    $$x$$\n  - $y$", "- a\n  - b\n    ```math\n    x\n    ```\n  - $`y`$"),
    ("> - a\n>     $$x$$", "> - a\n>   ```math\n>   x\n>   ```"),
    ("-\ta\n\t$$x$$", "-\ta\n    ```math\n    x\n    ```"),
    # The lines below it belong to the item too, although they have no indent.
    ("1. a\n$$\nx\n$$\nmore\n2. b", "1. a\n   ```math\n   x\n   ```\n   more\n2. b"),
], ids=["item", "item-far", "text", "text-far", "item-in-item", "item-in-quote", "tab", "text-below"])
def test_the_block_begins_where_the_text_of_its_container_does(note, copy):
    # Indented by four columns or more it would be text with inline code.
    assert to_github(note)[0] == copy


RULE = "\n|---|:---:|\n"


@pytest.mark.parametrize("note, copy", [
    ("| $P(A)$ | $$x$$ |" + RULE + "| a | $$y$$ |", "| $`P(A)`$ | $`x`$ |" + RULE + "| a | $`y`$ |"),
    ("| $P(A|B)$ | $P(A\\|B)$ |" + RULE, "| $`P(A\\|B)`$ | $`P(A\\|B)`$ |" + RULE),
    ("a | $$x$$\n--- | ---\nb | $P(A|B)$", "a | $`x`$\n--- | ---\nb | $`P(A\\|B)`$"),
    ("> a | $$x$$\n> --- | ---\n> b | $y$", "> a | $`x`$\n> --- | ---\n> b | $`y`$"),
    ("|x| is $P(A|B)$", "|x| is $`P(A|B)`$"),
    ("a | b\n--- | ---\n\n|x| is $P(A|B)$", "a | b\n--- | ---\n\n|x| is $`P(A|B)`$"),
    ("| a | b |" + RULE + "$$\nx\n$$", "| a | b |" + RULE + "```math\nx\n```"),
], ids=["table", "bar", "no-outer-bars", "in-a-quote", "no-table", "below-the-empty-line", "rows-of-a-formula"])
def test_only_in_a_table_a_bar_is_escaped_and_a_display_formula_kept_on_its_line(note, copy):
    assert to_github(note)[0] == copy


def test_the_number_of_an_equation_stands_at_its_right():
    # Chrome shows an equation with \tag on GitHub letter under letter.
    assert to_github(r"$$P(1+r)^n \tag{1}$$")[0] == "```math\nP(1+r)^n \\qquad\\text{(1)}\n```"
    assert to_github(r"$$x \tag*{see 2}$$")[0] == "```math\nx \\qquad\\text{see 2}\n```"


@pytest.mark.parametrize("tex, rows", [
    (r"\tag{3} x = y", r"x = y \qquad\text{(3)}"),
    (r"x = y \tag{\text{a}}", r"x = y \qquad\text{(\text{a})}"),
    ("\\begin{align}\n\\tag{1} a &= \\{b\\} \\\\\nc &= d \\tag{2}\n\\end{align}",
     "\\begin{align}\na &= \\{b\\} \\qquad\\text{(1)} \\\\\nc &= d \\qquad\\text{(2)}\n\\end{align}"),
    (r"\tag{3} f = \begin{cases} a \\ b \end{cases}", r"f = \begin{cases} a \\ b \end{cases} \qquad\text{(3)}"),
    (r"\tag{3} \sum_{a \\ b} c", r"\sum_{a \\ b} c \qquad\text{(3)}"),
], ids=["first", "braces-inside", "a-number-in-each-row", "rows-inside-the-row", "row-break-inside-braces"])
def test_the_number_goes_to_the_end_of_its_row(tex, rows):
    assert to_github(f"$${tex}$$")[0] == f"```math\n{rows}\n```"


@pytest.mark.parametrize("note", [
    "`$x$` and ``$y$``",
    "```tex\n$x$\n$$y$$\n```",
    "> ```\n> $x$\n> ```",
    "<!-- $x$\n$$y$$ -->",
    "<details><summary>What is $x$?</summary>",  # HTML up to the next empty line: GitHub reads $x$ there
    "It costs \\$5 or \\$3.",
    "<center>$x$</center>",
    "<h3>$x$</h3>",
    "<li>$x$</li>",
    "- <details><summary>$x$</summary>",
    "<!-- note --> It is $x$.",
    "<pre>\n\n$x$</pre>",
    "<br>\n$x$",  # any tag alone on its line begins an HTML block
    "1. a\n   </details>\n   $x$",  # still inside the item and the block
    "> </details>\n> $x$",
    "[u](https://a.b/$c$/d)",
    "![alt](p$q$.png)",
    "<https://a.b/$c$>",
    "https://a.b/$c$",
    "- ```tex\n  $x$\n  ```",
    "$`x`$ stays",
    "No formula.",
])
def test_what_is_no_formula_stays(note):
    assert to_github(note) == (note, 0)


def test_the_answer_of_a_question_is_converted():
    note = "<details><summary>What is $x$?</summary>\n\nIt is $x$.\n\n</details>\n"
    assert to_github(note) == (note.replace("It is $x$", "It is $`x`$"), 1)


@pytest.mark.parametrize("note", [
    "1. What is @?\n   <details><summary>Answer</summary>\n\n   It is @.\n\n   </details>\n2. What is @?",
    "> <details><summary>Answer</summary>\n>\n> It is @.\n>\n> </details>\nSo @ holds.",
    "- <div>\n- @",
    "<!-- note -->\nIt is @.",
    "text\n<br>\n@",
    "- ```\n  a\n  ```\n- @",
], ids=["next-item", "outside-the-quote", "item-above", "comment-above", "tag-in-a-paragraph", "code-in-an-item"])
def test_a_formula_behind_the_end_of_html_or_code_is_converted(note):
    assert to_github(note.replace("@", "$x$")) == (note.replace("@", "$`x`$"), note.count("@"))


def test_the_copy_is_written_beside_the_note(tmp_path, capsys):
    note = "# T\n\nThe mean $\\mu$.\n\n$$x \\tag{1}$$\n"
    (tmp_path / "explanation.md").write_text(note, encoding="utf-8", newline="\n")
    assert main(["note", "github", "--unit", str(tmp_path)]) == 0
    path = tmp_path / COPY_NAME
    assert json.loads(capsys.readouterr().out) == {"path": str(path), "formulas": 2}
    assert path.read_text(encoding="utf-8") == NOTICE + to_github(note)[0]
    assert (tmp_path / "explanation.md").read_text(encoding="utf-8") == note
    assert main(["note", "github", "--unit", str(tmp_path)]) == 0  # it writes over its own copy


def test_a_unit_without_a_note(tmp_path, capsys):
    assert main(["note", "github", "--unit", str(tmp_path)]) == 1
    assert capsys.readouterr().err.startswith("explanation.md: not found in ")
    assert not (tmp_path / COPY_NAME).exists()


@pytest.mark.parametrize("sample", ["sample", "sample-zh"])
def test_the_samples_copies_are_up_to_date(sample):
    # The READMEs link to them, because GitHub does not show explanation.md as it is written.
    data = resources.files("tutor_any_lecture").joinpath("data", sample)
    note, copy = (data.joinpath(name).read_text(encoding="utf-8") for name in ("explanation.md", COPY_NAME))
    assert copy == NOTICE + to_github(note)[0]
