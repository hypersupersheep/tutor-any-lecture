"""Where everything on a drawn map stands: the texts, and arrows and verbs that keep clear of each other."""

import json
import time
from pathlib import Path

import pytest

from tutor_any_lecture import maplayout
from tutor_any_lecture.maplayout import LABEL_LIMIT, LABEL_SIZE, VERB_LIMIT, VERB_SIZE, text_width, wrap


def sample_map(sample):
    path = Path(maplayout.__file__).parent / "data" / sample / "map.json"
    return json.loads(path.read_text(encoding="utf-8"))


# ---- L2: text --------------------------------------------------------------------


def test_text_width_uses_the_font():
    assert text_width("ab引", 20) == 42.24
    assert text_width("，", 16) == 16.0
    assert text_width("ij", 20) == 8.88
    assert text_width("ｶ", 20) == 12.0  # neither wide nor in the table


def test_wrap_breaks_at_spaces_and_between_wide_characters():
    assert wrap("Effective annual rate of interest compounded", 220, 20) == [
        "Effective annual rate of", "interest compounded"]
    assert wrap("实际年利率与名义利率的比较方法", 220, 20) == ["实际年利率与名义", "利率的比较方法"]
    assert wrap("Itô 引理", 220, 20) == ["Itô 引理"]
    assert wrap("Supercalifragilisticexpialidocious", 220, 20) == ["Supercalifragilisticexpiali", "docious"]


def test_wrap_collapses_whitespace():
    assert wrap("  Effective \n\t annual  ", 220, 20) == ["Effective annual"]


def test_wrap_balances_the_lines():
    assert wrap("Effective coverage falls with price, use does not", 220, 20) == [
        "Effective coverage falls", "with price, use does not"]
    assert wrap("(3) Balance after n years", 220, 20) == ["(3) Balance after n years"]
    assert wrap("Convergence in law of X", 220, 20) == ["Convergence in law of X"]
    assert wrap("把 n 年利息直接相加的错误算法", 220, 20) == ["把 n 年利息直接", "相加的错误算法"]
    assert wrap("Supercalifragilist balanced balanced is", 220, 20) == [
        "Supercalifragilist", "balanced balanced is"]
    assert wrap("Supercalifragilistics rebalanced lines of text it is", 220, 20) == [
        "Supercalifragilistics", "rebalanced", "lines of text it is"]
    assert wrap("repeats the step of", 160, 16) == ["repeats the step of"]
    assert wrap("if replaced by another place, brings a result that", 160, 16) == [
        "if replaced by", "another place,", "brings a result that"]


def test_wrap_avoids_a_last_line_of_one_or_two_characters():
    assert wrap("复利与连续复利的终值公式", 220, 20) == ["复利与连续复", "利的终值公式"]
    assert wrap("(7) 把 n 年利息直接相加", 220, 20) == ["(7) 把 n 年利息直接相加"]
    assert wrap("a characteristics is", 220, 20) == ["a characteristics is"]
    assert wrap("a counterrevolutionaries is", 220, 20) == ["a", "counterrevolutionaries is"]
    assert wrap("S" * 37, 220, 20) == ["S" * 16, "S" * 16, "S" * 5]
    assert wrap("a " + "S" * 19, 220, 20) == ["a", "S" * 16, "SSS"]
    assert wrap("Supercalifragilist of", 220, 20) == ["Supercalifragilist of"]
    assert wrap("S" * 16 + " of", 220, 20) == ["S" * 16, "of"]  # there is no other break


def test_wrap_of_a_very_long_label():
    text = "复利" * 200
    start = time.perf_counter()
    lines = wrap(text, 220, 20)
    assert time.perf_counter() - start < 2
    assert len(lines) == 37
    assert "".join(lines) == text
    assert max(text_width(line, 20) for line in lines) <= 220


def test_wrap_with_a_limit_below_three_characters():
    assert wrap("abcde", 24, 20) == ["ab", "cd", "e"]
    assert wrap("利息", 10, 20) == ["利", "息"]


@pytest.mark.parametrize("sample", ["sample", "sample-zh"])
def test_sample_maps_have_no_stray_last_line(sample):
    m = sample_map(sample)
    labels = [f"({n['order']}) {n['label']}" if "order" in n else n["label"] for n in m["nodes"]]
    wrapped = [wrap(label, LABEL_LIMIT, LABEL_SIZE) for label in labels]
    wrapped += [wrap(e["verb"], VERB_LIMIT, VERB_SIZE) for e in m["edges"]]
    broken = [lines for lines in wrapped if len(lines) > 1]
    if sample == "sample-zh":  # a longer Chinese label would be broken by width, inside a word
        assert [lines for lines in wrapped[:len(labels)] if len(lines) > 1] == []
    else:
        assert broken
    assert [lines for lines in broken if len(lines[-1].replace(" ", "")) <= 2] == []
