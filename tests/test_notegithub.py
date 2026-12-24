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
    ("| $P(A)$ | $$x$$ |", "| $`P(A)`$ | $`x`$ |"),
    ("| $P(A|B)$ | $P(A\\|B)$ |", "| $`P(A\\|B)`$ | $`P(A\\|B)`$ |"),
], ids=["inline", "backslash-and-subscript", "chinese-and-italics", "currency", "table", "bar-in-a-table"])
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
], ids=["alone", "under-text", "inside-a-line", "rows", "in-a-box", "list-item", "under-a-list-item", "two"])
def test_a_display_formula_becomes_a_block_of_its_own(note, copy):
    assert to_github(note)[0] == copy


def test_the_number_of_an_equation_stands_at_its_right():
    # Chrome shows an equation with \tag on GitHub letter under letter.
    assert to_github(r"$$P(1+r)^n \tag{1}$$")[0] == "```math\nP(1+r)^n \\qquad\\text{(1)}\n```"
    assert to_github(r"$$x \tag*{see 2}$$")[0] == "```math\nx \\qquad\\text{see 2}\n```"


@pytest.mark.parametrize("note", [
    "`$x$` and ``$y$``",
    "```tex\n$x$\n$$y$$\n```",
    "> ```\n> $x$\n> ```",
    "<!-- $x$\n$$y$$ -->",
    "<details><summary>What is $x$?</summary>",  # HTML up to the next empty line: GitHub reads $x$ there
    "It costs \\$5 or \\$3.",
    "$`x`$ stays",
    "No formula.",
])
def test_what_is_no_formula_stays(note):
    assert to_github(note) == (note, 0)


def test_the_answer_of_a_question_is_converted():
    note = "<details><summary>What is $x$?</summary>\n\nIt is $x$.\n\n</details>\n"
    assert to_github(note) == (note.replace("It is $x$", "It is $`x`$"), 1)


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
