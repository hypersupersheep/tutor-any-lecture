"""The pictures of a note: which ones are read, what the gate says about them, and that they count nothing."""

import os

import pytest

from conftest import status_of
from tutor_any_lecture.notecheck import check_note, cited_quotes, measure_note
from tutor_any_lecture.notepictures import check_pictures, find_pictures

FENCE = "```"


# ---- local helpers ----

def note_unit(tmp_path, *files):
    """A unit folder with these files; what they hold is never looked at."""
    unit = tmp_path / "课程 资料" / "第1周"
    (unit / "figures").mkdir(parents=True)
    for name in files:
        (unit / name).write_bytes(b"not a picture")
    return unit


def results(md, unit, target="markdown"):
    """(details of picture_file, details of picture_text), their names and statuses checked."""
    file, text = check_pictures(md, target, unit)
    assert (file.name, text.name) == ("picture_file", "picture_text")
    assert file.status == ("FAIL" if file.details else "PASS")
    assert text.status == ("WARN" if text.details else "PASS")
    return file.details, text.details


# ---- G1. which pictures are read ----

NOTE = "\n".join([
    "# Demand",
    "",
    "![Demand curve](figures/a.png)",
    "![Density on [0, 1]](<figures/my chart.png>)",
    '![Two titles](figures/a.png "The curve (again)") and ![b](figures/b.png \'x\')',
    "A space ![](figures/my chart.png) and parentheses ![c](figures/a(1).png).",
    "![d](figures/my%20chart.png)",
    '<img src="https://example.org/a.png" alt="x" width="600">',
    "<IMG alt='a \"b\" > c' data-src='no.png' SRC='figures/a.png'/>",
    FENCE,
    "![no](figures/fenced.png)",
    FENCE,
    "`![no](figures/span.png)` then <!-- ![no](figures/comment.png) -->",
    "<!--",
    "![no](figures/comment.png)",
    "--> ![x][ref] ![[map.excalidraw]] \\![no](figures/escaped.png)",
    "> ![Wide|600](figures/a.png)",
    "| ![e\\|600x400](figures/a.png) | x |",
    "![[figures/a.png]] ![[figures/B.SVG|Demand \\| supply|600]]",
    "| ![[figures/a.png\\|600]] | x |",
    "![`f(x)` and its slope](figures/f.png)",
])
BOTH = [
    (3, "Demand curve", "figures/a.png", "figures/a.png"),
    (4, "Density on [0, 1]", "figures/my chart.png", "figures/my chart.png"),
    (5, "Two titles", "figures/a.png", "figures/a.png"),
    (5, "b", "figures/b.png", "figures/b.png"),
    (6, "", "figures/my chart.png", "figures/my chart.png"),
    (6, "c", "figures/a(1).png", "figures/a(1).png"),
    (7, "d", "figures/my%20chart.png", "figures/my chart.png"),
    (8, "x", "https://example.org/a.png", "https://example.org/a.png"),
    (9, 'a "b" > c', "figures/a.png", "figures/a.png"),
]
LAST = (21, "`f(x)` and its slope", "figures/f.png", "figures/f.png")


@pytest.mark.parametrize("target, more", [
    ("markdown", [
        (17, "Wide|600", "figures/a.png", "figures/a.png"),
        (18, "e\\|600x400", "figures/a.png", "figures/a.png"),
    ]),
    ("obsidian", [
        (17, "Wide", "figures/a.png", "figures/a.png"),
        (18, "e", "figures/a.png", "figures/a.png"),
        (19, "", "figures/a.png", "figures/a.png"),
        (19, "Demand | supply", "figures/B.SVG", "figures/B.SVG"),
        (20, "", "figures/a.png", "figures/a.png"),
    ]),
])
def test_pictures_of_a_note(target, more):
    found = [(p.line, p.text, p.written, p.path) for p in find_pictures(NOTE, target)]
    assert found == [*BOTH, *more, LAST]


# ---- G2. what the gate says ----

NO_PATH = "a picture without a path; write it as figures/NAME.png"
ADDRESS = "the picture {} is an address, not a file of the unit; show a picture of the lecture from figures/"
OUTSIDE = "the picture {} is not a path inside the unit folder; write it as figures/NAME.png"
SPACE = "the picture {} has a space in its path; write it as figures/NAME.png"
MISSING = "the picture {} is not in the unit folder; cut it with slides figure, or correct the path"


@pytest.mark.parametrize("path, problem", [
    ("", NO_PATH),
    ("<>", NO_PATH),
    ("https://example.org/a.png", ADDRESS),
    ("HTTPS://example.org/a.png", ADDRESS),
    ("data:image/png;base64,AAAA", ADDRESS),
    ("file:///figures/a.png", ADDRESS),
    ("//example.org/a.png", ADDRESS),
    ("/a.png", OUTSIDE),
    ("C:\\a.png", OUTSIDE),
    ("C:/a.png", OUTSIDE),
    ("C:a.png", OUTSIDE),
    ("figures\\a.png", OUTSIDE),
    ("figures%5Ca.png", OUTSIDE),
    ("../a.png", OUTSIDE),
    ("%2e%2e/a.png", OUTSIDE),
    ("figures/../../a.png", OUTSIDE),
    ("../my chart.png", OUTSIDE),
    ("figures/my chart.png", SPACE),
    ("figures", MISSING),
    ("figures/a.png/", MISSING),
    ("figures/a%00.png", MISSING),
    ("figures/none.png", MISSING),
    ("figures/A.PNG", MISSING),
    ("Figures/a.png", MISSING),
    ("figures/" + "x" * 300 + ".png", MISSING),
])
def test_a_picture_must_be_a_file_of_the_unit(tmp_path, path, problem):
    unit = note_unit(tmp_path, "figures/a.png", "figures/my chart.png")
    (unit.parent / "a.png").write_bytes(b"outside")
    (unit.parent / "my chart.png").write_bytes(b"outside")
    shown = path if len(path) <= 60 else path[:59] + "…"
    assert results(f"# Demand\n\n![A curve]({path})\n", unit)[0] == [f"line 3: {problem.format(shown)}"]


@pytest.mark.parametrize("picture", [
    "![A curve](figures/a.png)",
    "![A curve](figures/my%20chart.png)",
    "![A curve](<figures/my chart.png>)",
    "![A curve](figures/a(1).png)",
    "![A curve](figures/../figures/a.svg)",
    "![A curve](./figures/a.png 'A title')",
    '<img src="figures/my chart.png" alt="A curve">',
])
def test_a_file_of_the_unit_passes(tmp_path, picture):
    unit = note_unit(tmp_path, "figures/a.png", "figures/a.svg", "figures/my chart.png", "figures/a(1).png")
    assert results(picture, unit)[0] == []


def test_a_description_over_several_lines_is_named(tmp_path):
    unit = note_unit(tmp_path, "figures/a.png")
    wrapped = "![a long\ndescription](https://example.org/a.png)"

    def line(n):
        return f"line {n}: a picture's description runs over several lines; write the whole picture on one line"

    assert results(wrapped, unit) == ([line(1)], [])
    assert results(wrapped, unit, "obsidian") == ([line(1)], [])
    assert results(f"> Text ![a [long]\n> and\n> wide{wrapped[8:]}", unit) == ([line(1)], [])
    # In the order of the lines, beside the other problems.
    files, _ = results(f"![b](https://example.org/b.png)\n\n{wrapped}\n\n![](x.png)", unit)
    assert [detail.partition(":")[0] for detail in files] == ["line 1", "line 3", "line 6"]
    assert files[1] == line(3)
    for fine in (
        "![a long\n\ndescription](https://example.org/a.png)",
        "> ![a long\n>\n> description](https://example.org/a.png)",
        "`![a long`\ndescription](https://example.org/a.png)",
        f"{FENCE}\n{wrapped}\n{FENCE}",
        f"<!-- {wrapped} -->",
        "\\" + wrapped,
        "The mark ![ opens a picture\nand [a link](https://example.org) does not close it.",
        "![a long\ndescription] (https://example.org/a.png)",
        "![closed]\n(https://example.org/a.png) and x](y)",
    ):
        assert results(fine, unit) == ([], []), fine


WRAPPED_END = "description](https://example.org/a.png)"


@pytest.mark.parametrize("fine", [
    f"![a long\n- {WRAPPED_END}",
    f"- ![a long\n- {WRAPPED_END}",
    f"- ![a long\n    - {WRAPPED_END}",
    f"![a long\n1. {WRAPPED_END}",
    f"3. ![a long\n4. {WRAPPED_END}",
    f"3. x\n\n   ![a long\n4. {WRAPPED_END}",
    f"> * ![a long\n> * {WRAPPED_END}",
    f"![a long\n## {WRAPPED_END}",
    f"## ![a long\n{WRAPPED_END}",
    f"![a long\n---\n{WRAPPED_END}",
    f"![a long\n===\n{WRAPPED_END}",
    f"![a long\n* * *\n{WRAPPED_END}",
    f"![a long\n{FENCE}\ncode\n{FENCE}\n{WRAPPED_END}",
    f"> ![a long\n> {FENCE}\n> code\n> {FENCE}\n> {WRAPPED_END}",
    f"![a long\n> {WRAPPED_END}",
    f"![a long\n<details>\n{WRAPPED_END}",
    f"![a long\n<!-- a comment -->\n{WRAPPED_END}",
    f"| ![a long | b |\n|---|---|\n| {WRAPPED_END} | c |",
    f"| a | b |\n|---|---|\n| ![a long | b |\n| {WRAPPED_END} | c |",
])
def test_a_description_ends_with_its_paragraph(tmp_path, fine):
    assert results(fine, note_unit(tmp_path)) == ([], [])


@pytest.mark.parametrize("wrapped", [
    f"- ![a long\n  {WRAPPED_END}",
    f"- ![a long\n{WRAPPED_END}",
    f"> ![a long\n{WRAPPED_END}",
    f"![a long\n2. {WRAPPED_END}",
    f"![a long\n    - {WRAPPED_END}",
    f"![P(A\n| B), a {WRAPPED_END}",
    f"![a long\n#1 {WRAPPED_END}",
    f"![a long\n-1 {WRAPPED_END}",
    f"![a long\n`code`\n{WRAPPED_END}",
    f"![a long\n**bold** {WRAPPED_END}",
])
def test_a_line_that_only_looks_like_a_new_block_ends_nothing(tmp_path, wrapped):
    files, _ = results(wrapped, note_unit(tmp_path))
    assert files == ["line 1: a picture's description runs over several lines; write the whole picture on one line"]


def test_the_other_forms_are_judged_too(tmp_path):
    unit = note_unit(tmp_path, "figures/a.png", "figures/my chart.png")
    md = '<img src="https://example.org/a.png" alt="A curve">\n\n<img alt="A curve">\n\n![[none.png]] ![[figures/my chart.png]]'
    first = [f"line 1: {ADDRESS.format('https://example.org/a.png')}", f"line 3: {NO_PATH}"]
    assert results(md, unit)[0] == first
    assert results(md, unit, "obsidian")[0] == [*first, f"line 5: {MISSING.format('none.png')}"]


def test_a_link_out_of_the_unit_is_outside(tmp_path):
    unit = note_unit(tmp_path, "figures/a.png")
    outside = tmp_path / "outside.png"
    outside.write_bytes(b"outside")
    try:
        os.symlink(outside, unit / "figures" / "link.png")
        os.symlink(unit / "figures" / "a.png", unit / "figures" / "inside.png")
        os.symlink(unit / "figures" / "circle.png", unit / "figures" / "circle.png")
    except (OSError, NotImplementedError) as e:
        pytest.skip(f"no symbolic links here: {e}")
    md = "![A curve](figures/link.png) ![A curve](figures/inside.png) ![A curve](figures/circle.png)"
    assert results(md, unit)[0] == [
        f"line 1: {OUTSIDE.format('figures/link.png')}", f"line 1: {MISSING.format('figures/circle.png')}"]


NO_TEXT = "the picture {} has no description; say in the brackets what it shows"
NO_CAPTION = ("the picture {} has no caption; put it on a line of its own and below it a line in italics "
              "that ends with a citation or (tutor)")
A = "figures/a.png"
CAPTION = "*It falls (slide 1).*"
LINKED = "_It falls ([0:42](https://video.example.com/_watch_/?v=a_b&t=42s))._"


def test_descriptions_and_captions(tmp_path):
    unit = note_unit(tmp_path, A, "figures/my chart.png")

    def text(md, target="markdown"):
        return results(md, unit, target)[1]

    for picture in (f"![]({A})", f"![ ]({A})", f"![A.PNG]({A})", f"![a]({A})", f"![{A}]({A})", f'<img src="{A}">'):
        assert text(f"{picture}\n{CAPTION}") == [f"line 1: {NO_TEXT.format(A)}"], picture
    assert text(f"![[{A}|600]]\n{CAPTION}", "obsidian") == [f"line 1: {NO_TEXT.format(A)}"]
    spaced = "figures/my%20chart.png"
    for name in ("my chart", "my%20chart.png", "figures/my chart.png"):
        assert text(f"![{name}]({spaced})\n{CAPTION}") == [f"line 1: {NO_TEXT.format(spaced)}"], name
    assert text("![]()") == [] and results("![]()", unit)[0] == [f"line 1: {NO_PATH}"]

    for caption in (
        CAPTION, f"\n{CAPTION}", f"\n \n{CAPTION}", "*It **falls** (slide 1).*", "***It falls** (slide 1)*",
        f"  {CAPTION}  ", LINKED, "_The take_up rate (slide 1)_", "*Where $a*b$ and 2 * 3 meet (slide 1)*",
        "*`f(x)` (slide 1)*", "*Two lines part after year ten (tutor).*", "*两条线越分越开（助教）。*",
        "*It falls (slide 1), redrawn (tutor)*",
    ):
        assert text(f"  ![A curve]({A})  \n{caption}\n") == [], caption

    missing = [f"line 1: {NO_CAPTION.format(A)}"]
    for caption in (
        "", "**It falls (slide 1).**", "__It falls (slide 1).__", "*It falls.*", "(see slide 1)",
        "It falls (slide 1).", "**a** b **c (slide 1)**", "***", "* * *",
        "* It falls (slide 1)*", "*It falls (slide 1) *", "*It falls (slide 1)", "*It falls `(slide 1)`*",
        "*(tutor)*", "*(slide 1) (tutor).*", "*It falls (slide 1) and then it stops.*", "*(slides 1–2, 0:10–1:00)*", "*(slide 1), (0:10).*",
        "**A bold line (slide 3)**", "***Title* falls (slide 3).**", f"{FENCE}\n{CAPTION}\n{FENCE}", f"Then:\n\n{CAPTION}",
        f"<!-- tal:check -->\n{CAPTION}",
    ):
        assert text(f"![A curve]({A})\n{caption}\n") == missing, caption
    for caption, mark in (
        ("*Take-up falls, see *Slide title* (slide 3).*", "*"), ("_Take-up falls, see _Slide title_ (slide 3)._", "_"),
        ("*a* b *c (slide 1)*", "*"), ("_a_ b _c (slide 1)_", "_"), ("*Take-up *falls.*", "*"),
        ("\n  *Take-up falls, see *Slide title* and `*x*` (slide 3).*  ", "*"),
        ("**Slide title* falls (slide 3).*", "*"), ("__Slide title_ falls (slide 3)._", "_"),  # a title comes first
        ("***Slide title* falls (slide 3).*", "*"),
    ):
        said = f"line 1: the picture {A}: its caption has a {mark} inside it; write a title there without marks"
        assert text(f"![A curve]({A})\n{caption}\n") == [said], caption
    assert text(f"See ![A curve]({A}) here.\n{CAPTION}") == missing
    assert text(f"`x` ![A curve]({A})\n{CAPTION}") == missing
    assert text(f"![A curve]({A})\n\n![A curve]({A})\n{CAPTION}") == missing
    assert text(f"![A curve]({A}) ![A curve]({A})\n{CAPTION}") == missing * 2
    # Both lines when both apply.
    assert text(f"![]({A})") == [f"line 1: {NO_TEXT.format(A)}", *missing]


# ---- G3. pictures and captions count nothing ----

PICTURE = "![Line chart: the balance over ten years](figures/a.png)"
ENGLISH = (
    "# Interest\n\n## Growth\n\nThe balance grows (slide 1, 0:42), because \"the interest you earned earns interest\" "
    "(slide 1).\n\n",
    "The gap between the two **widens** every year (slide 2, 1:10).\n\n- one\n- two\n",
)
CHINESE = (
    "# 复利\n\n## 增长\n\n余额会增长（slide 1, 0:42），因为“上一年的利息也会产生利息”（slide 1）。\n\n",
    "两种算法的**差距**每年都在变大（slide 2, 1:10）。\n\n- 一\n- 二\n",
)
ENGLISH_CAPTION = (
    "*" + "word " * 200 + 'with **bold** and **more bold** and "a first long quotation" and "a second long quotation" '
    'and "a third long quotation" and "a fourth long quotation" (slide 1, 0:42)*')
CHINESE_CAPTION = "*" + "图" * 300 + "**粗体**和**粗体**“第一句引用的话”“第二句引用的话”“第三句引用的话”“第四句引用的话”（slide 1, 0:42）*"


@pytest.mark.parametrize("between", ["\n", "\n\n"], ids=["caption below", "after an empty line"])
@pytest.mark.parametrize("lang, note, caption", [
    ("en", ENGLISH, ENGLISH_CAPTION), ("zh", CHINESE, CHINESE_CAPTION)], ids=["en", "zh"])
def test_a_picture_block_counts_nothing(lang, note, caption, between):
    before, after = note

    def measured(md, target="markdown"):
        return check_note(md, lang, "deep", 1.0, target, "en"), measure_note(md, lang, "deep", 1.0, "en")

    plain = before + after
    for picture in (PICTURE, "![[figures/a.png|600]]", '<img src="figures/a.png" alt="A chart" width="600">'):
        block = f"{picture}{between}{caption}"
        assert len(cited_quotes(before + block + "\n\n" + after)) == len(cited_quotes(plain)) + 4
        for md in (
            before + block + "\n\n" + after,
            before.rstrip("\n") + "\n" + block + "\n" + after,
            plain + "\n" + block + "\n",
            block + "\n\n" + plain,
            before + block + "\n" + block + "\n\n\n" + after,
            before + f"{picture}\n\n" + after,
        ):
            assert measured(md) == measured(plain)
            assert measured(md, "obsidian") == measured(plain, "obsidian")
    # The same words count when they are no caption.
    assert measured(before + caption + "\n\n" + after) != measured(plain)


def test_a_block_ends_a_paragraph():
    words = " ".join(["word"] * 100)
    md = f"# Interest\n\n## Growth\n\n{words}\n{PICTURE}\n*It grows (slide 1).*\n{words}\n"
    assert status_of(check_note(md, "en", "deep", 10, "markdown"), "long_paragraph") == "PASS"
    joined = md.replace(f"{PICTURE}\n*It grows (slide 1).*\n", "")
    assert status_of(check_note(joined, "en", "deep", 10, "markdown"), "long_paragraph") == "WARN"


def test_lines_below_a_picture_keep_their_numbers():
    md = "\n".join([
        "# Interest", "", PICTURE, "", "*It grows by $5 (slide 1).*", "", "It costs $5 (slide 1).", "", "<!-- tal:check -->",
        "", "<details>",
    ])
    details = {r.name: r.details for r in check_note(md, "en", "deep", 10, "markdown")}
    stray = "unescaped $ outside math: write \\$ for a currency sign"
    assert details["math_form"] == [f"line 5: {stray}", f"line 7: {stray}"]
    assert details["markers"] == ["line 9: <!-- tal:check --> is never closed"]
    assert details["details_shape"] == [
        "line 11: <details> has no <summary>", "line 11: <details> is never closed"]


INVENTED = '"a chart title that nobody said"'


@pytest.mark.parametrize("picture", [
    f"![Chart {INVENTED}](figures/a.png)",
    f"![Chart](figures/a.png {INVENTED})",
    f"<img src=\"figures/a.png\" alt='{INVENTED}'>",
    '<img alt="a very long description of a chart" src="figures/a.png">',
])
@pytest.mark.parametrize("line", [
    "It grows {} fast (slide 1).", "- It grows {} (slide 1)", "| {} | (slide 1) |",
    "> [!NOTE]\n> It grows {} (slide 1).", "> {} (slide 1)", "> {}\n\nText (slide 1).",
    "{}\n\n*It grows (slide 1).*",
])
def test_nothing_in_a_picture_is_a_quotation(picture, line):
    md = "# Interest\n\n## Growth\n\n" + line.format(picture) + "\n"
    assert cited_quotes(md) == []
    measures = measure_note(md, "en", "deep", 1.0, "en")
    assert measures["quotes"]["per_min"] == 0 and not measures["quote_share"]["value"]
    uncited = {r.name: r.details for r in check_note(md.replace("(slide 1)", ""), "en", "deep", 1.0, "markdown", "en")}
    assert uncited["uncited_quote"] == [] and uncited["uncited_blockquote"] == []


def test_a_quotation_round_a_picture_keeps_its_own_words():
    md = f'It is "the rate ![Chart {INVENTED}](figures/a.png) stays the same" (slide 1).'
    assert [(q, [c.raw for c in cits]) for q, cits in cited_quotes(md)] == [
        ("the rate stays the same", ["(slide 1)"])]
    # A citation in a description still counts for the sentence round it.
    md = 'It is "the rate that stays the same" ![Chart (slide 2)](figures/a.png).'
    assert [(q, [c.raw for c in cits]) for q, cits in cited_quotes(md)] == [
        ("the rate that stays the same", ["(slide 2)"])]


def test_only_the_captions_quotations_are_looked_up():
    """The caption's citation covers the caption, and a picture hides no quotation of the text round it."""
    caption = '*Then "the balance runs away from the deposit" (slide 2).*'
    md = f"> An invented definition.\n\n![Chart {INVENTED}](figures/a.png)\n{caption}\nThe text goes on (slide 1)."
    assert [(q, [c.raw for c in cits]) for q, cits in cited_quotes(md)] == [
        ("An invented definition.", ["(slide 1)"]), ("the balance runs away from the deposit", ["(slide 2)"])]
