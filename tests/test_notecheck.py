import re
from importlib import resources
from pathlib import Path

import pytest
from conftest import fx, names_by_status, status_of

from tutor_any_lecture.citations import link_times
from tutor_any_lecture.notecheck import (
    QUOTE_PAIRS,
    check_note,
    cited_quote_contexts,
    cited_quotes,
    marker_sections,
    measure_note,
    strip_marker_sections,
)
from tutor_any_lecture.textstats import units

BAD_NOTE = fx("notes", "bad_note.md").read_text(encoding="utf-8")
QUICK_NOTE_1200_WORDS_90MIN = fx("notes", "quick_note_1200_words_90min.md").read_text(encoding="utf-8")

MARKED = """## Part one

Prose one.

<!-- tal:check -->
1. First question?
<details><summary>Answer</summary>Because.</details>
<!-- /tal:check -->

## Part two

Prose two.

<!-- tal:check -->
1. Second question?
<details><summary>Answer</summary>Indeed.</details>
<!-- /tal:check -->
"""

F = "`" * 3
CODE_NOTE = (
    "## A\n\nText (slide 1).\n\n"
    + F
    + "python\n# 1.2 not a heading\n#### nor this\nprint(\"a string literal that is long enough\")\n<!-- tal:check -->\n"
    + F
    + "\n\n"
    + "Use `print(\"another long string literal here\")` now.\n"
)

# 68 CJK characters of prose (2 in the heading, 3 x 22 in the paragraph); the blockquote has
# 38 non-whitespace characters once its citation is left out, so the ratio is 0.56
ZH_NOTE = (
    "## 复利\n\n"
    + "本金每一期都把利息并入,下一期按更大的本金计息。" * 3
    + "\n\n> Interest is added to the balance each period. (slide 2, 0:40)\n"
)


def test_fail_rules():
    r = names_by_status(check_note(BAD_NOTE, "en", "deep", 90, "markdown"))
    assert {
        "h4",
        "numbered_heading",
        "quotes_per_paragraph",
        "callout_type",
        "uncited_blockquote",
        "toc_mismatch",
        "details_missing",
        "uncited_quote",
    } <= r["FAIL"]


def test_warns_scale_with_goal():
    assert 1150 <= units(QUICK_NOTE_1200_WORDS_90MIN, "en") <= 1250
    quick = names_by_status(check_note(QUICK_NOTE_1200_WORDS_90MIN, "en", "quick", 90, "markdown"))
    assert "length" not in quick.get("WARN", set())
    deep = names_by_status(check_note(QUICK_NOTE_1200_WORDS_90MIN, "en", "deep", 90, "markdown"))
    assert "length" in deep.get("WARN", set())


def test_unknown_duration_warns():
    r = names_by_status(check_note(QUICK_NOTE_1200_WORDS_90MIN, "en", "quick", None, "markdown"))
    assert "duration" in r["WARN"] and "length" not in r["WARN"]


def test_marker_sections_repeated_check():
    s = marker_sections(MARKED)
    assert set(s) == {"pretest", "check", "not-covered", "errata"}
    assert s["check"] == [
        "1. First question?\n<details><summary>Answer</summary>Because.</details>",
        "1. Second question?\n<details><summary>Answer</summary>Indeed.</details>",
    ]
    assert s["pretest"] == [] and s["not-covered"] == [] and s["errata"] == []
    assert status_of(check_note(MARKED, "en", "deep", 90, "markdown"), "markers") == "PASS"


def test_strip_marker_sections():
    assert strip_marker_sections(MARKED) == "## Part one\n\nProse one.\n\n\n## Part two\n\nProse two.\n\n"


def test_unclosed_marker_fails():
    md = "## A\n\n<!-- tal:pretest -->\n1. Q?\n"
    assert status_of(check_note(md, "en", "deep", 90, "markdown"), "markers") == "FAIL"
    assert marker_sections(md)["pretest"] == []
    assert strip_marker_sections(md) == md


def test_code_is_ignored():
    assert "FAIL" not in names_by_status(check_note(CODE_NOTE, "en", "deep", 90, "markdown"))
    assert marker_sections(CODE_NOTE)["check"] == []
    assert strip_marker_sections(CODE_NOTE) == CODE_NOTE


def test_quote_rule_follows_lecture_language():
    # A ratio of 0.56 is above the top of light (0.2) alone; standard allows 0.6, dense 1.2.
    light = check_note(ZH_NOTE, "zh", "deep", 90, "markdown", "en", quote_density="light")
    assert details_of(light, "quote_ratio") == ["quote characters / CJK characters = 0.56, at most 0.2 for light"]
    assert status_of(light, "quote_ratio") == "WARN" and status_of(light, "quote_share") == "PASS"
    for density in ("standard", "dense"):
        fine = check_note(ZH_NOTE, "zh", "deep", 90, "markdown", "en", quote_density=density)
        assert status_of(fine, "quote_ratio") == "PASS", density
    assert status_of(check_note(ZH_NOTE, "zh", "deep", 90, "markdown"), "quote_ratio") == "PASS"


def zh_note_with_quote(chars):
    """Local helper: 100 CJK characters of prose and one English blockquote of ``chars`` letters.

    The citation stands on the line after the blockquote, so the quote ratio is ``chars / 100``.
    """
    return "## A\n\n" + "利" * 100 + "\n\n> " + "x" * chars + "\n\n(slide 2, 0:40)\n"


@pytest.mark.parametrize("density, share_top, ratio_top", [
    ("light", 0.10, 0.2),
    ("standard", 0.25, 0.6),
    ("dense", 0.40, 1.2),
])
def test_quote_window_follows_quote_density(density, share_top, ratio_top):
    """Each measure has a top and no bottom: no quotation at all is fine."""
    def ratio(chars):
        note = zh_note_with_quote(chars) if chars else "## A\n\n" + "利" * 100 + "\n"
        return check_note(note, "zh", "deep", 90, "markdown", "en", quote_density=density)

    def share(chars):
        # 200 characters that are no space: 3 of the heading, the quotation, its two marks, the rest
        quote = f' "{"x" * chars}" (0:30)' if chars else ""
        note = "## A\n\n" + "y" * (200 - 3 - chars - (2 if chars else 0)) + quote + "\n"
        return check_note(note, "en", "deep", 90, "markdown", "en", quote_density=density)

    for results, name, top, base in ((ratio, "quote_ratio", ratio_top, 100), (share, "quote_share", share_top, 200)):
        most = round(top * base)
        assert status_of(results(0), name) == "PASS"
        assert status_of(results(most), name) == "PASS"
        assert status_of(results(most + round(0.05 * base)), name) == "WARN"
    (detail,) = details_of(ratio(round(ratio_top * 100) + 5), "quote_ratio")
    assert detail == f"quote characters / CJK characters = {ratio_top + 0.05:.2f}, at most {ratio_top} for {density}"
    (detail,) = details_of(share(round(share_top * 200) + 10), "quote_share")
    assert detail == f"quote characters are {share_top + 0.05:.0%} of the prose, at most {share_top:.0%} for {density}"


def test_same_language_share_follows_quote_density():
    note = "## A\n\n" + " ".join(["word"] * 20) + ' "a quotation of some length here, long enough to count" (0:30).\n'
    for d, top in (("light", 0.1), ("standard", 0.25), ("dense", 0.4)):
        results = check_note(note, "en", "deep", 90, "markdown", "en", quote_density=d)
        assert status_of(results, "quote_share") == ("PASS" if d == "dense" else "WARN")
        # 44 quoted characters over the prose's 130 non-space characters (the citation is left out)
        assert measure_note(note, "en", "deep", 90, "en", quote_density=d)["quote_share"] == {"value": 0.34, "max": top}
    with pytest.raises(ValueError):
        check_note(note, "en", "deep", 90, "markdown", "en", quote_density="heavy")


QUOTATION = '"the rate stays fixed" '


@pytest.mark.parametrize("density, count, status, detail", [
    ("standard", 1, "PASS", None),
    ("standard", 2, "WARN", "2 quotes in paragraph 'It says {}', at most 1 for standard"),
    ("standard", 4, "FAIL", "4 quotes in paragraph 'It says {}'"),
    ("light", 3, "WARN", "3 quotes in paragraph 'It says {}', at most 1 for light"),
    ("dense", 3, "PASS", None),
    ("dense", 4, "FAIL", "4 quotes in paragraph 'It says {}'"),
])
def test_quotations_in_a_paragraph(density, count, status, detail):
    paragraph = "It says " + QUOTATION * count + "(0:42)."
    results = check_note(f"## A\n\n{paragraph}\n", "en", "deep", 90, "markdown", "en", quote_density=density)
    assert status_of(results, "quotes_per_paragraph") == status
    start = paragraph.removeprefix("It says ")[:51] + "…"
    assert details_of(results, "quotes_per_paragraph") == ([detail.format(start)] if detail else [])


def test_a_paragraph_with_too_many_quotations_hides_no_other():
    """The worst paragraph gives the status, and each has its line."""
    md = f"## A\n\nTwo: {QUOTATION * 2}(0:42).\n\nFour: {QUOTATION * 4}(0:42).\n"
    results = check_note(md, "en", "deep", 90, "markdown", "en")
    assert status_of(results, "quotes_per_paragraph") == "FAIL"
    assert [d[:20] for d in details_of(results, "quotes_per_paragraph")] == ["2 quotes in paragrap", "4 quotes in paragrap"]


def test_h2_count_cap_scales_with_duration():
    def results(n, minutes):
        note = "\n\n".join(f"## Part {i}\n\nSome prose." for i in range(n)) + "\n"
        return check_note(note, "en", "deep", minutes, "markdown")

    # the top is max(16, ceil(minutes / 5)): 18 at 90 minutes, 36 at 180
    assert status_of(results(18, 90), "h2_count") == "PASS"
    assert details_of(results(19, 90), "h2_count") == ["19 topics (H2), at most 18"]
    assert status_of(results(36, 180), "h2_count") == "PASS"
    assert status_of(results(37, 180), "h2_count") == "WARN"
    assert status_of(results(16, 20), "h2_count") == "PASS"
    assert status_of(results(17, 20), "h2_count") == "WARN"


FIXED_EN = ("About the course", "Exercises", "Formula table", "Pretest", "Not covered and errata")
FIXED_ZH = ("课程与考试", "习题", "公式表", "课前测", "未讲到的内容和勘误")
CHECK = "<!-- tal:check -->\n1. Why?\n   <details><summary>Answer</summary>\n\n   So (0:42).\n\n   </details>\n<!-- /tal:check -->"


def test_topics_are_counted_not_the_fixed_sections():
    def topics(md, lang="en"):
        count = measure_note(md, lang, "deep", 90, lang)["h2"]["count"]
        return count, details_of(check_note(md, lang, "deep", 90, "markdown", lang), "thin_section")

    def part(heading, body):
        return f"## {heading}\n\n{body}\n\n"

    three = "".join(part(f"Topic {n}", f"{words_and(90)} (0:42).\n\n{CHECK}") for n in (1, 2, 3))
    fixed = "".join(part(heading, "Two words.") for heading in FIXED_EN)
    assert topics("# Title\n\n" + three + fixed) == (3, [])
    assert topics("# Title\n\n" + three + fixed.lower() + part("PRETEST", "Two words.")) == (3, [])
    assert topics(three + part("Part", "two words"))[1] == ["section 'Part' has 2 words"]
    assert topics(three + part("Part", "two words"))[0] == 4
    # the fixed strings hold in any note, whatever its language
    zh = "".join(part(f"主题{n}", "利" * 150 + "（0:42）。") for n in "一二三")
    assert topics(zh + "".join(part(heading, "两个字。") for heading in FIXED_ZH), "zh") == (3, [])
    assert topics(three + "".join(part(heading, "Two words.") for heading in FIXED_ZH)) == (3, [])
    # a section of nothing but a table, or of marker sections, is no topic
    table = "| Number | Formula |\n|---|---|\n| 1 | $x$ |"
    assert topics(three + part("All formulas", table)) == (3, [])
    assert topics(three + part("Questions", CHECK) + part("More questions", f"{CHECK}\n\n{CHECK}")) == (3, [])
    assert topics(three + part("Rates", f"See this.\n\n{table}"))[0] == 4
    # in another language nothing after the last questions is a topic
    german = part("Zins", f"{words_and(90)}\n\n{CHECK}") + part("Zinseszins", f"{words_and(90)}\n\n{CHECK}")
    assert topics(german + part("Zum Kurs", "Zwei Wörter.") + part("Übungen", "Zwei Wörter."), "de") == (2, [])
    assert topics(german + part("Zum Kurs", "Zwei Wörter.")) == (3, ["section 'Zum Kurs' has 2 words"])
    assert topics(part("Zins", words_and(90)) + part("Zum Kurs", "Zwei Wörter."), "de") == (
        2, ["section 'Zum Kurs' has 2 words"])


def test_bold_counts_from_the_first_topic():
    def bold(md):
        return details_of(check_note(md, "en", "deep", 90, "markdown"), "bold")

    head = "# Title\n\n**In short.** " + "**one** " * 20 + "(0:42).\n\n"
    assert bold(head + "## A\n\n" + "**one** " * 15 + "\n") == []
    assert bold(head + "## A\n\n" + "**one** " * 16 + "\n") == ["16 bold spans, at most 15"]
    assert bold(head) == ["21 bold spans, at most 15"]


def test_unknown_goal_raises():
    with pytest.raises(ValueError):
        check_note("## A\n\nText.\n", "en", "fast", 90, "markdown")


def details_of(results, name):
    """Local helper: the details of the result called ``name``."""
    return next(r.details for r in results if r.name == name)


def test_marker_problem_reports_raw_line():
    # line 1 heading; lines 2-8 a fenced block (five code lines); line 9 an unclosed marker
    md = "# Title\n" + F + "python\n" + "x = 1\n" * 5 + F + "\n<!-- tal:check -->\n1. Q?\n"
    assert md.split("\n")[8] == "<!-- tal:check -->"
    results = check_note(md, "en", "deep", 90, "markdown")
    assert details_of(results, "markers") == ["line 9: <!-- tal:check --> is never closed"]



# ---- rules that had no test (Task 21) ---------------------------------------


def test_nested_marker_is_a_problem():
    md = ("## A\n\nText.\n\n<!-- tal:check -->\n<!-- tal:pretest -->\n1. Q?\n"
          "<!-- /tal:pretest -->\n<!-- /tal:check -->\n")
    results = check_note(md, "en", "deep", 90, "markdown")
    assert status_of(results, "markers") == "FAIL"
    assert "line 5: <!-- tal:check --> is not closed before the next marker" in details_of(results, "markers")


def test_unknown_marker_name_is_a_problem():
    md = "## A\n\n<!-- tal:quiz -->\n1. Q?\n<!-- /tal:quiz -->\n"
    assert details_of(check_note(md, "en", "deep", 90, "markdown"), "markers") == [
        "line 3: unknown marker <!-- tal:quiz -->",
        "line 5: unknown marker <!-- /tal:quiz -->",
    ]


def test_close_without_open_is_a_problem():
    md = "## A\n\nText.\n<!-- /tal:check -->\n"
    assert details_of(check_note(md, "en", "deep", 90, "markdown"), "markers") == [
        "line 4: <!-- /tal:check --> closes nothing"
    ]


def test_second_errata_section_is_a_problem():
    section = "<!-- tal:errata -->\n> [!CAUTION]\n> The slide says 5%. (slide 1)\n<!-- /tal:errata -->\n"
    md = "## A\n\nText.\n\n" + section + "\n" + section
    assert details_of(check_note(md, "en", "deep", 90, "markdown"), "markers") == [
        "line 10: second 'errata' section"
    ]


def test_toc_mismatch_on_obsidian_target():
    md = "- [[#Present]]\n- [[#Missing|shown]]\n\n## Present\n\nText.\n"
    results = check_note(md, "en", "deep", 90, "obsidian")
    assert details_of(results, "toc_mismatch") == ["TOC link [[#Missing]] matches no H2"]
    fixed = md.replace("[[#Missing|shown]]", "[[#Present|again]]")
    assert status_of(check_note(fixed, "en", "deep", 90, "obsidian"), "toc_mismatch") == "PASS"


def test_duplicate_heading_slugs_get_suffixes():
    md = ("- [Intro](#intro)\n- [Intro again](#intro-1)\n- [Third](#intro-2)\n\n"
          "## Intro\n\nA.\n\n## Intro\n\nB.\n")
    assert details_of(check_note(md, "en", "deep", 90, "markdown"), "toc_mismatch") == [
        "TOC link #intro-2 matches no H2"
    ]


@pytest.mark.parametrize("heading, right, wrong", [
    ("The `lm` function", "the-lm-function", "the--function"),
    ("`read_csv()` and `summary`", "read_csv-and-summary", "-and-"),
    ("ดอกเบี้ยทบต้นคืออะไร", "ดอกเบี้ยทบต้นคืออะไร", "ดอกเบยทบตนคออะไร"),
    ("चक्रवृद्धि ब्याज", "चक्रवृद्धि-ब्याज", "चकरवदध-बयज"),
    # Every mark stays: an emoji's variation selector, the dot of a small Turkish İ.
    ("\u26a0\ufe0f Warning", "\ufe0f-warning", "-warning"),
    ("\u2764\ufe0f Contributing", "\ufe0f-contributing", "-contributing"),
    ("İki yöntem", "i\u0307ki-yöntem", "iki-yöntem"),
    # Superscripts, subscripts, circled numbers and fractions go; letter numbers and enclosed letters stay.
    ("R² Score", "r-score", "r²-score"),
    ("CO₂ Emissions", "co-emissions", "co₂-emissions"),
    ("① Using a class", "-using-a-class", "①-using-a-class"),
    ("The ½ rule for x_1", "the--rule-for-x_1", "the-½-rule-for-x_1"),
    ("Ⅱ. Pre-compiled", "ⅱ-pre-compiled", "-pre-compiled"),
    ("\U0001f172 CO₂ & Air", "\U0001f172-co--air", "-co--air"),
])
def test_a_slug_is_the_one_of_github(heading, right, wrong):
    for slug, problems in ((right, []), (wrong, [f"TOC link #{wrong} matches no H2"])):
        md = f"- [x](#{slug})\n\n## {heading}\n\nText.\n"
        assert details_of(check_note(md, "en", "deep", 90, "markdown"), "toc_mismatch") == problems


# ---- headings and length (Task 23) -------------------------------------------


@pytest.mark.parametrize("heading, status", [
    ("## 1. Present value", "FAIL"),
    ("## 2) Discounting", "FAIL"),
    ("## 1.2 Annuities", "FAIL"),
    ("## 1.2.3 Perpetuities", "FAIL"),
    ("## 2008 financial crisis", "PASS"),
    ("## 3 worked examples", "PASS"),
])
def test_numbered_heading_means_an_outline_prefix(heading, status):
    md = f"{heading}\n\nSome prose.\n"
    assert status_of(check_note(md, "en", "deep", 90, "markdown"), "numbered_heading") == status


def test_length_ceiling_has_a_floor():
    def note(words):
        return "## Part\n\n" + " ".join(["word"] * (words - 1)) + "\n"

    assert units(note(300), "en") == 300
    assert status_of(check_note(note(300), "en", "deep", 3, "markdown"), "length") == "PASS"
    assert status_of(check_note(note(500), "en", "deep", 3, "markdown"), "length") == "WARN"
    # the lower bound is unchanged: 26 words a minute for deep
    assert status_of(check_note(note(70), "en", "deep", 3, "markdown"), "length") == "WARN"
    cjk = "## 复利\n\n" + "利" * 700 + "\n"
    assert status_of(check_note(cjk, "zh", "deep", 3, "markdown"), "length") == "PASS"
    assert status_of(check_note(cjk + "利" * 200 + "\n", "zh", "deep", 3, "markdown"), "length") == "WARN"


EVERY_PART = {
    "en": """# Interest grows

**In short.** Money grows over time (slide 1, 0:42).

How to read this note: nothing here counts.

- [Rates and time](#rates-and-time)

## Rates and time

A rate $r = 0.05$ is paid `every single day` on<br>your money (slide 1, [1:00](https://example.org/w?t=60)–1:15).
$$
B = P(1+r)^n \\text{ after the years}
$$

<!-- a comment says nothing -->
- one point
- two <b>more</b> points (tutor)

| Year | Balance |
|---|---|
| first | \\$105 |

> Interest earns interest too. (slide 2, 1:15)

> [!NOTE]
> This box is mine ( Tutor ).

### Worked example: one year

```python
nothing = "in here counts"
```

![A chart of the balance](figures/a.png)

*It grows every year (slide 1).*

<details><summary>Answer</summary>

It is 105.

</details>

<!-- tal:check -->
1. What does this count?
<details><summary>Answer</summary>Nothing.</details>
<!-- /tal:check -->
""",
    "zh": """# 复利增长

**本讲概要。**钱会随时间变多（slide 1, 0:42）。

阅读说明：这里什么都不算。

- [利率和时间](#利率和时间)

## 利率和时间

利率 $r = 0.05$ 每年付 `代码不算` 一次<br>利息（slide 1, 1:00–1:15）。

$$B = P(1+r)^n \\text{本金}$$

- 第一点
- 第<b>二</b>点（ 助教 ）

| 年份 | 余额 |
|---|---|
| 第一年 | 105 元 |

> 利息也会生息。（slide 2, 1:15）

> [!NOTE]
> 这一框是我的(助教)。

### 例题：第一年

~~~python
没有 = "一个字算"
~~~

![余额的折线图](figures/a.png)

*每年都在变多（slide 1）。*

<details><summary>答案</summary>

是 105 元。

</details>

<!-- tal:check -->
1. 这里算多少？
<details><summary>答案</summary>不算。</details>
<!-- /tal:check -->
""",
}


@pytest.mark.parametrize("lang, head, section", [
    # H1 2, In short 6; heading 3, text 7, list 2 + 3, table 4, blockquote 4, box 4, H3 4, details 4
    ("en", 2 + 6, 7 + 2 + 3 + 4 + 4 + 4 + 4 + 4),
    # H1 4, In short 4 + 7; heading 5, text 9, list 3 + 3, table 2 + 2 + 3 + 1, blockquote 6, box 6, H3 5, details 4
    ("zh", 4 + 11, 9 + 3 + 3 + 8 + 6 + 6 + 5 + 4),
])
def test_what_counts_in_the_length(lang, head, section):
    md = EVERY_PART[lang]
    heading = {"en": 3, "zh": 5}[lang]
    assert measure_note(md, lang, "deep", 3.0, lang)["length"]["total"] == head + heading + section
    results = check_note(md, lang, "deep", 3.0, "markdown", lang)
    name, unit = {"en": ("Rates and time", "words"), "zh": ("利率和时间", "CJK characters")}[lang]
    assert details_of(results, "thin_section") == [f"section '{name}' has {section} {unit}"]


def test_a_note_without_a_heading_is_all_body():
    assert measure_note("How to read this: count me.\n", "en", "deep", 3.0, "en")["length"]["total"] == 6
    assert measure_note("How to read this: count me.\n\n## A\n\nb\n", "en", "deep", 3.0, "en")["length"]["total"] == 2


def test_long_paragraphs_leave_the_mark_and_formulas_out():
    def details(tail):
        md = f"## Part\n\n{words_and(180)}{tail}\n"
        return details_of(check_note(md, "en", "deep", 90, "markdown"), "long_paragraph")

    assert details(" $a b c$ (tutor)") == []
    assert details("\n$$\na = b\n$$\n(slide 1)") == []
    assert details("\n$$\na = b\n$$\none more (slide 1)") != []


def words_and(count, after=""):
    """Local helper: that many words, then ``after``."""
    return " ".join(["word"] * count) + after


def test_a_citation_counts_nothing_in_the_length():
    def total(md):
        return measure_note(md, "en", "deep", 3.0, "en")["length"]["total"]

    plain = "## Part\n\n" + words_and(299)
    cited = plain + " (slide 1, 0:42) (~13:40) (1:02:03–1:05:00)\n"
    assert total(plain + "\n") == 300
    assert total(cited) == 300
    linked, count = link_times(cited, YT)
    assert count == 3 and total(linked) == 300
    assert total(plain + " (see slide 4)\n") == 303
    # What reads like a citation inside a formula goes with the formula, and leaves no letter of it behind.
    assert total(plain + " $f(1:20)$\n") == 300


def test_section_and_paragraph_limits_leave_citations_out():
    def details(name, words):
        md = f"## Part\n\n{words_and(words, ' (slide 1, 0:42)')}\n"
        return details_of(check_note(md, "en", "deep", 90, "markdown"), name)

    assert details("thin_section", 89) == ["section 'Part' has 89 words"]
    assert details("thin_section", 90) == []
    assert details("long_paragraph", 180) == []
    (detail,) = details("long_paragraph", 181)
    assert detail.endswith("has 181 words")


# ---- quote measures without citations or addresses ---------------------------

YT = "https://www.youtube.com/watch?v=abc"
PANOPTO = "https://example.hosted.panopto.com/Panopto/Pages/Viewer.aspx?id=0f3c9a2e-1b4d-4e5f-8a6b-7c8d9e0f1a2b"


def share(md):
    return measure_note(md, "en", "deep", 3.0, "en")["quote_share"]["value"]


def test_quote_measures_are_the_same_before_and_after_cite_link():
    md = resources.files("tutor_any_lecture").joinpath("data", "sample", "explanation.md").read_text(encoding="utf-8")
    plain = measure_note(md, "en", "deep", 3.0, "en")
    assert plain["quote_share"]["value"] == 0.01
    for url in (YT, PANOPTO):
        linked, count = link_times(md, url)
        assert count > 0
        assert measure_note(linked, "en", "deep", 3.0, "en") == plain


def test_quote_share_leaves_citations_and_link_addresses_out():
    inline = "## A\n\nxxxxxxxxxx “abcdefghijklmnopqrst” (0:30)\n"
    assert share(inline) == 0.57
    assert share(link_times(inline, YT)[0]) == 0.57
    block = "## A\n\n" + "x" * 40 + "\n\n> " + "y" * 20 + " (0:30)\n"
    assert share(block) == 0.31
    assert share(link_times(block, YT)[0]) == 0.31
    assert share("## A\n\n[xxxxxxxxxx](https://example.org/a/long/address) “abcdefghijklmnopqrst” (0:30)\n") == 0.57


def test_quote_ratio_leaves_citations_out():
    md = "## A\n\n" + "利" * 100 + "\n\n> " + "x" * 40 + " (slide 2, [0:40](https://www.youtube.com/watch?v=abc&t=40s))\n"
    assert measure_note(md, "zh", "deep", 3.0, "en")["quote_ratio"]["value"] == 0.4


# ---- quotation marks of other languages; short CJK quotes ----------------------


def quotes_in(sentence):
    return [q for q, _ in cited_quotes("## A\n\n" + sentence + "\n")]


@pytest.mark.parametrize("o, c", QUOTE_PAIRS)
def test_quotation_marks_of_other_languages_are_quotes(o, c):
    md = f"## A\n\nThe lecturer put it {o}interest earns interest too{c} plainly.\n"
    assert status_of(check_note(md, "en", "deep", 90, "markdown"), "uncited_quote") == "FAIL"
    cited = md.replace(" plainly.", " plainly (0:30).")
    assert [q for q, _ in cited_quotes(cited)] == ["interest earns interest too"]


def test_low_and_high_marks_pair():
    assert quotes_in("„interest earns interest too“ and „the balance grows each year“ (0:30).") == [
        "interest earns interest too", "the balance grows each year"]


def test_apostrophe_does_not_close_a_single_quote():
    assert quotes_in("‘the lecturer’s rate is fixed now’ (0:30).") == ["the lecturer’s rate is fixed now"]


@pytest.mark.parametrize("sentence, quotes", [
    ("He says 'the lecturer's rate is fixed now' (0:30).", ["the lecturer's rate is fixed now"]),
    ("*'[T]he rate is fixed now'*, 'the base is bigger now' (0:30).", ["[T]he rate is fixed now", "the base is bigger now"]),
    ("他说'the rate is fixed now' (0:30)。", ["the rate is fixed now"]),
    ("The students' answers and the banks' long list of rates (0:30).", []),
    ("In the '90s the students' loans grew (0:30).", []),
    ("L'intérêt des banques et l'argent des clients' (0:30).", []),
])
def test_typed_single_marks_are_quotes_and_apostrophes_are_not(sentence, quotes):
    assert quotes_in(sentence) == quotes


SAME = "the rate is the same here"


@pytest.mark.parametrize("sentence, quotes", [
    # A ' in a formula, behind code, bold text, a link or a formula, and in an elision is an apostrophe or a prime.
    (r"The estimator $\hat\beta=(\mathbf{X}'\mathbf{X})^{-1}\mathbf{X}'y$ solves the normal equations "
     r"$\mathbf{X}'\mathbf{X}b=\mathbf{X}'y$", []),
    ("Here `lm()`'s output is a table, and the functions' names stay the same", []),
    ("**Keynes**'s view of the rate is older than the banks' view of it", []),
    ("[Keynes](https://x.org/a)'s view of the rate is older than the banks' view", []),
    ("The slope is $x$'s value here and the errors' sum is zero", []),
    ("He pays more, 'cause the rate is the same as the banks' own rates", []),
    ("'Tis the same rate as in the banks' own book, he says", []),
    ("'Til then the banks' rates stay the same", []),
    ("'Round here the banks' rates stay the same", []),
    ("Rock 'n' roll is what the banks' own people play at night", []),
    ("the students' answers and the teachers' answers are the same here", []),
    (f"The '90s were good and '{SAME}' he says", [SAME]),
    ("f'(x) and g'(x) are the derivatives, he says 'the slope is what counts here'", ["the slope is what counts here"]),
    # Where a ' does open one.
    (f"He says '{SAME}, the base is bigger'", [f"{SAME}, the base is bigger"]),
    (f"He says ('{SAME}, the base is bigger') and stops", [f"{SAME}, the base is bigger"]),
    (f"He says: *'{SAME}, the base is bigger'*", [f"{SAME}, the base is bigger"]),
    ("He says '...the base is smaller than before'", ["...the base is smaller than before"]),
    ("He says '(the base) is smaller than before'", ["(the base) is smaller than before"]),
    ("He says '$x$ is smaller than before, always'", ["$x$ is smaller than before, always"]),
    ("他说'基数变大了所以利息更多'", ["基数变大了所以利息更多"]),
    # An inch mark opens none, a " behind a letter or digit only when words follow it.
    ('A pipe of 5" wide. "The base is smaller than before" is what he says', ["The base is smaller than before"]),
    (f'The pipe is 5" wide. He says "{SAME}, the base is bigger"', [f"{SAME}, the base is bigger"]),
    (f'A board of 5"x3" and he says "{SAME}"', [SAME]),
    (f'He is 6\'2" tall and says "{SAME}"', [SAME]),
    ('他说GDP"增长了三个百分点以上"，然后停下', ["增长了三个百分点以上"]),
    ('他说2008年"经济增长了三个百分点"，然后停下', ["经济增长了三个百分点"]),
    ('He says "we grow 5 percent a year", then "the rate is the same"', ["we grow 5 percent a year", "the rate is the same"]),
    (f'He writes `x = "a b c d"` and says "{SAME}"', [SAME]),
])
def test_which_marks_open_a_quotation(sentence, quotes):
    assert quotes_in(f"{sentence} (2:59).") == quotes


def test_a_formula_over_two_lines_hides_its_marks():
    assert quotes_in(f"The sum $$X'X\n= 'a + b + c + d + e'$$ is what counts, and '{SAME}' (2:59).") == [SAME]


def test_short_cjk_quote_counts_from_six_characters():
    def uncited(md, lang):
        return status_of(check_note(md, lang, "deep", 90, "markdown"), "uncited_quote")

    assert uncited("## A\n\n" + "利" * 20 + "“复利就是利滚利”。\n", "zh") == "FAIL"
    assert uncited("## A\n\n" + "利" * 20 + "“利滚利效应”。\n", "zh") == "PASS"
    assert uncited('## A\n\nThe phrase "abcdefghijklmn" here.\n', "en") == "PASS"


LONG = '"the rate applies to the balance"'


@pytest.mark.parametrize("text, place", [
    (f"- A point: {LONG}", "list item '- A point: \"the rate applies to the balance\"'"),
    (f"Two points:\n\n1. one\n2. {LONG}\n   and more", "list item '2. \"the rate applies to the balance\" and more'"),
    (f"> [!WARNING] Rates\n> It says {LONG} (tutor).", "box 'Rates It says \"the rate applies to the balance\" (tutor).'"),
    (f"| a | b |\n|---|---|\n| 1 | {LONG} |", "table row '| 1 | \"the rate applies to the balance\" |'"),
    (f"It says {LONG}.", "paragraph 'It says \"the rate applies to the balance\".'"),
    (f"<details><summary>It says {LONG}</summary>\n\nYes (0:42).\n\n</details>",
     "paragraph '<details><summary>It says \"the rate applies to the balance\"…'"),
    (f"<details><summary>A</summary>It says {LONG}</details>\nYes (0:42).",
     "paragraph '<details><summary>A</summary>It says \"the rate applies to t…'"),
    (f"It says {LONG}.\n\nSo it is (0:42).", "paragraph 'It says \"the rate applies to the balance\".'"),
    (f"![Two lines](figures/a.png)\n*It says {LONG} (tutor).*\n\nSo it is (0:42).",
     "caption '*It says \"the rate applies to the balance\" (tutor).*'"),
    (f"![两条线](figures/a.png)\n\n*老师说{LONG}（助教）。*",
     "caption '*老师说\"the rate applies to the balance\"（助教）。*'"),
])
def test_a_quotation_needs_a_citation_wherever_it_stands(text, place):
    def uncited_quote(md):
        results = check_note(f"## Part\n\n{md}\n", "en", "deep", 90, "markdown", "en")
        return status_of(results, "uncited_quote"), details_of(results, "uncited_quote")

    assert uncited_quote(text) == ("FAIL", [f"quote in {place} has no citation"])
    assert uncited_quote(text.replace(LONG, f"{LONG} (0:42)")) == ("PASS", [])


@pytest.mark.parametrize("text", [
    f"- one: {LONG}\n- two (2:40)",
    f"Two points (2:40):\n\n- one: {LONG}\n- two",
    f"The words of both sides (2:40):\n\n| a | b |\n|---|---|\n| 1 | {LONG} |",
    f"| a | b |\n|---|---|\n| 1 | {LONG} |\n\nThey differ (0:12).",
    f"It says {LONG}:\n\n$$x$$\n\n(0:42)",
    f"It says {LONG}:\n\n> A definition of it. (0:42)",
    f"- [{LONG}](#part)",
    f"### {LONG}",
    f"`{LONG}`",
    f"<!-- tal:check -->\n- {LONG}\n<!-- /tal:check -->",
    f"<details><summary>Answer</summary> It says {LONG}\n(0:42).</details>",
    f"<details><summary>Answer</summary> It says {LONG}\n- one (0:42)\n</details>",
    f"<details><summary>It says {LONG} (0:42)</summary>\n\nYes.\n\n</details>",
])
def test_the_citation_of_the_passage_is_enough(text):
    results = check_note(f"## Part\n\n{text}\n", "en", "deep", 90, "markdown", "en")
    assert details_of(results, "uncited_quote") == [] and details_of(results, "uncited_blockquote") == []


def test_a_blockquote_is_cited_by_its_passage():
    def uncited_blockquote(text):
        return details_of(check_note(f"## Part\n\n{text}\n", "en", "deep", 90, "markdown", "en"), "uncited_blockquote")

    quote = "> A definition of it."
    assert uncited_blockquote(quote) == ["blockquote 'A definition of it.' has no citation"]
    assert uncited_blockquote(f"{quote}\n\n$$x$$\n\nSo it is (0:42).") == []
    assert uncited_blockquote(f"The rate has a definition (0:42):\n\n{quote}") == []
    assert uncited_blockquote(f"{quote}\n\nSo it is (tutor).") != []
    # The line below it counts even when that begins something else, a picture passed over.
    assert uncited_blockquote(f"{quote}\n\n> [!WARNING] Not so (0:42)\n> Never.") == []
    assert uncited_blockquote(f"{quote}\n\n![A chart](figures/a.png)\n\n*It grows (slide 1).*\n\nSo it is (0:42).") == []


def test_cited_quote_contexts_give_the_lead_in_and_the_tail():
    md = (
        "## A\n\n> A blockquote of some length here. (0:10)\n\n"
        'It rose. Then a student asked: "does the rate change every year" in class (0:30); later.\n'
    )
    contexts = cited_quote_contexts(md)
    assert [q for q, _, _, _ in contexts] == [q for q, _ in cited_quotes(md)][1:]
    ((quote, cits, lead_in, tail),) = contexts
    assert quote == "does the rate change every year" and [c.raw for c in cits] == ["(0:30)"]
    assert lead_in == " Then a student asked: " and tail == " in class (0:30)"


# ---- scripts the checks cannot split into words --------------------------------

# synthetic: "compound interest is interest that comes from interest"
THAI = "ดอกเบี้ยทบต้นคือดอกเบี้ยที่เกิดจากดอกเบี้ย"
THAI_NOTE = "## ดอกเบี้ย\n\n" + (THAI + " ") * 40 + "(0:30)\n"


def test_word_rules_are_not_applied_to_thai():
    results = check_note(THAI_NOTE, "th", "deep", 3.0, "markdown", "th")
    for name in ("length", "thin_section", "long_paragraph"):
        assert status_of(results, name) == "WARN", name
        assert details_of(results, name) == ["not applied for this language"], name
    unknown = check_note(THAI_NOTE, "th", "deep", None, "markdown", "th")
    assert details_of(unknown, "length") == ["skipped: duration unknown"]
    assert status_of(unknown, "thin_section") == "WARN"
    assert measure_note(THAI_NOTE, "th", "deep", 3.0, "th")["length"] == {
        "unit": "words", "total": None, "per_min": None, "window": None}


# ---- details blocks and math forms -----------------------------------------------


def sample_note():
    return resources.files("tutor_any_lecture").joinpath("data", "sample", "explanation.md").read_text(encoding="utf-8")


def details_shape(md):
    results = check_note(md, "en", "deep", 90, "markdown")
    return status_of(results, "details_shape"), details_of(results, "details_shape")


def test_details_must_be_balanced_and_have_a_summary():
    assert details_shape("## A\n\nText.\n\n<details>\nAnswer.\n") == (
        "FAIL", ["line 5: <details> has no <summary>", "line 5: <details> is never closed"])
    assert details_shape("## A\n\nText.\n</details>\n") == ("FAIL", ["line 4: </details> closes nothing"])
    assert details_shape("## A\n\n```\nx\n```\n\n<details>\nAnswer.\n</details>\n") == (
        "FAIL", ["line 7: <details> has no <summary>"])
    assert details_shape("## A\n\n<details>\n\n<summary>Answer</summary>\n\nYes.\n\n</details>\n") == ("PASS", [])
    assert details_shape("## A\n\n```html\n<details>\nAnswer.\n```\n") == ("PASS", [])
    assert details_shape(sample_note()) == ("PASS", [])


def test_details_shape_comes_after_details_missing():
    names = [r.name for r in check_note(sample_note(), "en", "deep", 90, "markdown")]
    assert names[names.index("details_missing") + 1] == "details_shape"


MATH_NOTE = "## A\n\nThe rate \\(r\\) grows.\n\n\\[ x^2 \\]\n\nIt costs $5 today.\n\nFine: $r$, $$x$$ and \\$5.\n"


def test_math_forms_github_does_not_render_warn():
    def math_form(md):
        results = check_note(md, "en", "deep", 90, "markdown")
        return status_of(results, "math_form"), details_of(results, "math_form")

    three = [
        "line 3: \\( … \\) does not render on GitHub: write $…$",
        "line 5: \\[ … \\] does not render on GitHub: write $$…$$",
        "line 7: unescaped $ outside math: write \\$ for a currency sign",
    ]
    assert math_form(MATH_NOTE) == ("WARN", three)
    assert math_form(MATH_NOTE + "$$\nx\n$$\n\nIt costs $5.\n") == (
        "WARN", three + ["line 14: unescaped $ outside math: write \\$ for a currency sign"])
    assert math_form(sample_note()) == ("PASS", [])
    percent = r"write \% for a percent sign in a formula"
    assert math_form("## A\n\nIt pays $r=5%$ and 5%.\n\n$$\nx \\\\\n5% y\n$$\n") == (
        "WARN", [f"line 3: {percent}", f"line 7: {percent}"])
    assert math_form("## A\n\nIt pays $r=5\\%$, 5% and `$5%$`.\n") == ("PASS", [])
    # The row spacing of an aligned block, and a row that starts with a bracket, are no \[ and \(.
    rows = ["\\begin{aligned}", "a &= b \\\\[2pt]", "&= (c) \\\\(c) &= d", "\\end{aligned}"]
    for block in ("\n".join(["$$", *rows, "$$"]), "$$" + " ".join(rows) + "$$"):
        assert "\\\\[2pt]" in block and "\\\\(c)" in block
        assert math_form(f"## A\n\nThe rows follow.\n\n{block}\n") == ("PASS", [])
    assert math_form("## A\n\nA break \\\\[2pt] in prose.\n") == ("PASS", [])
    # A row break right before the closing signs hides none of them; one backslash does.
    assert math_form("## A\n\nThe rows follow.\n\n$$a \\\\$$\n") == ("PASS", [])
    assert math_form("## A\n\nIt costs \\$5.\n") == ("PASS", [])
    # A line break or a currency sign never forms a mark with what stands behind it.
    paren = ["line 3: \\( … \\) does not render on GitHub: write $…$"]
    for fine in (r"a \\$(c)$ b", r"a \\\$(c) b", r"a $\$5$ b", r"a $x \\$ b", r"a $x$\$5 b"):
        assert math_form(f"## A\n\n{fine}\n") == ("PASS", []), fine
    for wrong in (r"\$5 and \(x\)", r"a \\\(x\)", r"a \\$x$\(y\)"):
        assert math_form(f"## A\n\n{wrong}\n") == ("WARN", paren), wrong
    names = [r.name for r in check_note(MATH_NOTE, "en", "deep", 90, "markdown")]
    assert names[names.index("bullets") + 1] == "math_form"


def test_bold_that_keeps_its_asterisks_warns():
    def bold_form(md):
        results = check_note(md, "zh", "deep", 90, "markdown")
        return status_of(results, "bold_form"), details_of(results, "bold_form")

    def warned(n, *pieces):
        return "WARN", [f"line {n}: {piece} keeps its asterisks in most viewers: put the punctuation outside the bold "
                        "text, or a space beside it" for piece in pieces]

    for line, piece in (("**“复利”**是指利滚利。", "**“复利”**"), ("**注意：**先看这里。", "**注意：**"),
                        ("**例 1（银行）**算一下", "**例 1（银行）**"), ("用**`verify`**检查", "**`verify`**"),
                        ("用**$r$**表示", "**$r$**"), ("- **Rate:**the price", "**Rate:**"),
                        ("涨了**\\$5**元", "**\\$5**"), ("> **复利**是**“利滚利”**的", "**“利滚利”**"),
                        ("**注意：**先看，**“复利”**是指", "**注意：**")):  # one detail for a line
        assert bold_form(f"## A\n\n{line}\n") == warned(3, piece), line
    for line in ("**复利**是指", "“**复利**”是指", "**注意**：先看", "**“复利”** 是指", "- **Rate:** the price",
                 "是：**“复利”**。", "| **注意：**|", "***“复利”***是指", "写成 `**“复利”**是指利滚利。` 时",
                 "$a**(b)**c$", "$$\na**(b)**c\n$$", f"{F}\n**“复利”**是指利滚利。\n{F}",
                 f"> [!NOTE]\n> {F}\n> **“复利”**是指利滚利。\n> {F}"):
        assert bold_form(f"## A\n\n{line}\n") == ("PASS", []), line
    several = f"{F}\n**注意：**先看\n{F}\n\n**注意：**先看\n\n用**`verify`**检查\n"  # the note's own line numbers
    assert bold_form(several) == ("WARN", [*warned(5, "**注意：**")[1], *warned(7, "**`verify`**")[1]])
    names = [r.name for r in check_note(MATH_NOTE, "en", "deep", 90, "markdown")]
    assert names[names.index("math_form") + 1] == "bold_form"
    for folder in ("sample", "sample-zh"):
        note = resources.files("tutor_any_lecture").joinpath("data", folder, "explanation.md")
        assert bold_form(note.read_text(encoding="utf-8")) == ("PASS", []), folder


def test_quote_densities_have_one_source():
    from tutor_any_lecture import notecheck, plan

    assert notecheck.QUOTE_DENSITIES is plan.QUOTE_DENSITIES
    assert tuple(notecheck.THRESHOLDS["cross_language_quote_ratio"]) == plan.QUOTE_DENSITIES


# ---- every paragraph has a citation or the tutor's mark ----

W15 = words_and(15)
C25 = "利" * 25
LIST = "- one\n- two{}"
TABLE = "| a | b |\n|---|---|\n| 1 | 2{} |"
BLOCK = "> A definition of it.{}"
FENCE = f"{F}python\nx = 1\n{F}"


def uncited(text, lang="en", head=""):
    md = f"{head}## Part\n\n{text}\n"
    results = check_note(md, lang, "deep", 90, "markdown", lang)
    details = details_of(results, "uncited_paragraphs")
    assert status_of(results, "uncited_paragraphs") == ("WARN" if details else "PASS")
    return details


@pytest.mark.parametrize("text", [
    words_and(14, "."),
    f"Why does {words_and(13)}?",
    f"*Why does {words_and(13)}?*",
    f"{words_and(14)}. Why does {words_and(13)}?",
    f"{W15} (tutor).",
    f"{W15} (0:42).",
    f"**{W15} ( TUTOR )**.",
    f"{W15}\n\n$$x = 1$$\n\n(0:42)",
    f"{W15}\n\n$$x = 1$$ (0:42)",
    f"{W15}\n$$\nx = 1\n$$\n(0:42)",
    f"{W15}\n\n$$x = 1$$\n\n{W15} (0:42).",
    f"{W15}\n\n{LIST.format(' (0:42)')}",
    f"{W15}\n{LIST.format('')}\n\n(0:42)",
    f"{W15}\n\n{TABLE.format(' (0:42)')}",
    f"{W15}\n\n{TABLE.format('')}\n\n*(slide 1)*",
    f"{W15}\n\n{BLOCK.format(' (0:42)')}",
    f"{W15}\n\n{BLOCK.format('')}\n\nThis is why (tutor).",
    f"{W15}\n\n{FENCE}\n\n(slide 1)",
    f"{W15}\n{FENCE}\nIt runs (slide 1).",
    f"Interest grows (0:42). {words_and(14)}.",
    f"Interest grows (0:42). $a b c$ {words_and(14)}.",
    f"Interest grows (0:42). {words_and(14)}.\n\n- {W15}",
    f"<details><summary>Answer</summary>\n\n{W15}\n\n> [!NOTE]\n> No mark.\n\n</details>",
    f"<!-- tal:check -->\n{W15}\n<!-- /tal:check -->",
    f"- {W15}\n- {W15}",
    f"> [!NOTE]\n> {W15} (tutor).",
    "> [!WARNING]\n> Too short (0:42).",
    "> [!IMPORTANT]\n> Mine (tutor).",
    f"### {W15}",
])
def test_paragraphs_that_cite_nothing(text):
    assert uncited(text) == []


@pytest.mark.parametrize("text, detail", [
    (W15, "paragraph '{}' has neither a citation nor (tutor)"),
    (f"{W15} (see slide 4)", "paragraph '{}' has neither a citation nor (tutor)"),
    (f"{W15} (slide 1, tutor)", "paragraph '{}' has neither a citation nor (tutor)"),
    (f"Why? {W15}.", "paragraph '{}' has neither a citation nor (tutor)"),
    (f"{W15}\n\n{LIST.format('')}", "paragraph '{}' has neither a citation nor (tutor)"),
    (f"{W15}\n\nInterest grows (0:42).", "paragraph '{}' has neither a citation nor (tutor)"),
    (f"{W15}\n\n![A chart](figures/a.png)\n\n*It grows (slide 1).*",
     "paragraph '{}' has neither a citation nor (tutor)"),
    (f"Interest grows (0:42). {W15}.", "paragraph '{}' goes on for 15 words after its last citation"),
    (f"Interest grows (tutor).\n\n$$x$$\n\n{W15}.", "paragraph '{}' goes on for 15 words after its last citation"),
    ("> [!NOTE]\n> No mark.", "NOTE box '{}' has no (tutor)"),
    ("> [!note]\n> With a source (0:42).", "NOTE box '{}' has no (tutor)"),
    ("> [!WARNING]\n> Watch out.", "WARNING box '{}' has neither a citation nor (tutor)"),
    (f"> [!CAUTION]\n> See (0:42). {W15}.", "CAUTION box '{}' goes on for 15 words after its last citation"),
])
def test_paragraphs_that_cite_nothing_are_named(text, detail):
    first = text.split("\n\n")[0].replace("> [!NOTE]\n> ", "").replace("> [!note]\n> ", "")
    first = first.replace("> [!WARNING]\n> ", "").replace("> [!CAUTION]\n> ", "")
    start = first if len(first) <= 60 else first[:59] + "…"
    assert uncited(text) == [detail.format(start)]


MODEL = (
    "Why does an account that pays 10% on its balance grow by more than the same £10 every year? Put in £100. After one "
    "year it holds £110. The second year pays 10% on all of that, £11 and not £10, so it holds £121: the extra pound is "
    "interest on last year's interest. Every year multiplies the balance by 1.10, so after $n$ years it is "
    "$100\\times1.10^n$. In general, a deposit $P$ at the yearly rate $r$ becomes $P(1+r)^n$ (slide 15, 44:38–45:19). "
    "After 30 years that is £1,745, against £400 if only the deposit earned interest (tutor)."
)


@pytest.mark.parametrize("text", [
    MODEL,
    MODEL.replace(" (slide 15, 44:38–45:19)", "").replace("$P(1+r)^n$.", "\n\n$$P(1+r)^n \\tag{1}$$\n\n(slide 15, 44:38–45:19)"),
    f"{W15}:\n\n$$\nx = 1\n$$\n\nwhere {W15} (slide 15).",
    f"{W15}:\n\n{TABLE.format('')}\n\n(slide 15, 44:38–45:19)\n\n{W15} (tutor).",
])
def test_what_the_contract_allows_warns_nothing(text):
    results = check_note(f"## Growth\n\n{text}\n\n{words_and(60)} (tutor).\n", "en", "deep", 3, "markdown", "en")
    assert {r.name: r.details for r in results if r.status != "PASS"} == {}


def test_characters_count_in_a_cjk_note():
    assert uncited("利" * 24 + "。", "zh") == []
    assert uncited("利" * 24 + "？", "zh") == [] and uncited(C25 + "？", "zh") == []
    assert uncited(f"为什么{C25}？因为利息（0:42）。", "zh") == []
    assert uncited(f"{C25}（助教）。", "zh") == [] and uncited(f"{C25}(助教)。", "zh") == []
    assert uncited(C25, "zh") == [f"paragraph '{C25}' has neither a citation nor (tutor)"]
    (detail,) = uncited(f"利息（0:42）。{C25}", "zh")
    assert detail.endswith("goes on for 25 CJK characters after its last citation")


def test_the_head_and_unsplit_scripts_are_not_read():
    assert uncited("Yes (0:42).", head=f"# Title\n\n{W15}\n\n> [!NOTE]\n> No mark.\n\n") == []
    assert check_note(W15, "en", "deep", 90, "markdown", "en")  # a note without an H2 is all body
    assert details_of(check_note(W15, "en", "deep", 90, "markdown", "en"), "uncited_paragraphs") != []
    results = check_note(THAI_NOTE.replace("(0:30)", ""), "th", "deep", 3.0, "markdown", "th")
    assert status_of(results, "uncited_paragraphs") == "PASS"


def test_equation_numbers_need_their_tag():
    def found(text, tag="$$x = 1 \\tag{1}$$"):
        results = check_note(f"## A\n\n{tag}\n\n{text}\n", "en", "deep", 90, "markdown", "en")
        details = details_of(results, "equation_number")
        assert status_of(results, "equation_number") == ("WARN" if details else "PASS")
        return details

    for fine in (
        "By equation (1) it grows.", "由式（1）得", "这种方式 (2)", "formula (1930)", "The formula of 2 (3) parts",
        '"Put the rate into equation (3)" (slide 1)', "> Put the rate into equation (3) (slide 1)", "`equation (3)`",
        "$\\text{equation (3)}$",
    ):
        assert found(fine) == [], fine
    for text, n in (
        ("Equations (3) say so.", 3), ("See eq. (3).", 3), ("See Eqs. (3).", 3), ("公式 (2)", 2), ("代入式（2）", 2),
        ("formulae (12)", 12), ("方程(2)和公式（2）", 2), ("> [!NOTE]\n> By equation (3) (tutor).", 3),
        ("<!-- tal:check -->\n1. Use equation (3).\n<!-- /tal:check -->", 3),
    ):
        assert found(text) == [f"equation ({n}) has no \\tag{{{n}}}"], text
    assert found("equation (3), formula (2)") == ["equation (3) has no \\tag{3}", "equation (2) has no \\tag{2}"]
    # A quotation goes on over the end of a line, and the note's own words stand behind it.
    assert found('He says "put the rate\ninto equation (3)" (slide 1).') == []
    assert found('> [!NOTE]\n> He says "put the rate\n> into equation (3)" (slide 1).') == []
    assert found('He says "put the rate\ninto it" (slide 1), so by equation (3) it is "the same".') == [
        "equation (3) has no \\tag{3}"]
    # The words of a slip are the lecture's, not the note's.
    errata = "<!-- tal:errata -->\n| Place | As given | Should be |\n|---|---|---|\n| 5:22 | equation (3) | (1) |\n<!-- /tal:errata -->"
    assert found(errata) == []


# ---- Task 20n: the length counts for the writer ------------------------------------------

def words_note(count, unit="word"):
    """A note of ``count`` words with its heading, or of ``count`` CJK characters."""
    if unit == "word":
        return "## Part\n\n" + " ".join(["word"] * (count - 1)) + "\n"
    return "## 利\n\n" + "利" * (count - 1) + "\n"


@pytest.mark.parametrize("count, goal, minutes, message", [
    (1051, "quick", 47.86, "1,051 words, 94 too many: at most 957 for quick (22.0 a minute, 8–20)"),
    (300, "quick", 47.86, "300 words, 83 too few: at least 383 for quick (6.3 a minute, 8–20)"),
    (957, "quick", 47.86, None),
    (383, "quick", 47.86, None),
    # one word outside: 20.02 and 7.98 a minute are not shown as 20.0 and 8.0
    (958, "quick", 47.86, "958 words, 1 too many: at most 957 for quick (20.1 a minute, 8–20)"),
    (382, "quick", 47.86, "382 words, 1 too few: at least 383 for quick (7.9 a minute, 8–20)"),
    (2000, "quick", 100, None),
    (800, "quick", 100, None),
    (401, "deep", 3, "401 words, 1 too many: at most 400 for deep (133.7 a minute, 26–133.3)"),
    (400, "deep", 3, None),
])
def test_the_length_names_the_total_and_the_way_to_go(count, goal, minutes, message):
    note = words_note(count)
    assert units(note, "en") == count
    results = check_note(note, "en", goal, minutes, "markdown")
    assert details_of(results, "length") == ([message] if message else [])
    assert status_of(results, "length") == ("WARN" if message else "PASS")


def test_the_length_of_a_chinese_note_counts_characters():
    results = check_note(words_note(3400, "利"), "zh", "quick", 100, "markdown")
    assert details_of(results, "length") == [
        "3,400 CJK characters, 100 too many: at most 3,300 for quick (34.0 a minute, 13–33)"]


def test_a_length_message_never_contradicts_itself():
    """Every total next to a border, for lectures of many lengths."""
    for tenths in range(20, 1300, 7):
        minutes = tenths / 10
        for goal, (lo, hi) in {"quick": (8, 20), "exam": (18, 42), "deep": (26, 53)}.items():
            top = max(hi, 400 / minutes)
            for count in {round(lo * minutes) + d for d in (-1, 0, 1)} | {round(top * minutes) + d for d in (-1, 0, 1)}:
                found = details_of(check_note(words_note(count), "en", goal, minutes, "markdown"), "length")
                rate = count / minutes
                assert bool(found) == (rate < lo - 1e-9 or rate > top + 1e-9), (count, goal, minutes)
                if found:
                    total, off, limit, shown, low, high = (float(x.replace(",", "")) for x in re.fullmatch(
                        r"([\d,]+) words, (\d+) too (?:many|few): at (?:most|least) ([\d,]+) for \w+ "
                        r"\(([\d.]+) a minute, ([\d.]+)–([\d.]+)\)", found[0]).groups())
                    assert total == count and off == abs(total - limit) >= 1
                    assert shown < low if count < limit else shown > high


def test_the_documents_print_the_quick_window():
    refs = Path("skills/tutor-any-lecture/references")
    writing = (refs / "writing.md").read_text(encoding="utf-8")
    assert "| words | 26–53 | 18–42 | 8–20 |" in writing
    assert "| CJK characters | 44–89 | 30–70 | 13–33 |" in writing
    assert "13–33 / 8–20 per minute" in (refs / "profile.md").read_text(encoding="utf-8")


def test_slides_alone_have_no_length_to_miss():
    results = check_note(words_note(300), "en", "deep", None, "markdown", slides_only=True)
    assert status_of(results, "duration") == "PASS"
    assert details_of(results, "duration") == ["skipped: slides alone have no duration"]
