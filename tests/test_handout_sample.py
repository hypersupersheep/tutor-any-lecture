"""The bundled handouts, English and Chinese, the figure that both show, and the figure of each note."""
import json
import re
import sys
import xml.etree.ElementTree as ET
from importlib import resources

import pytest

from tools import sample_figures
from tutor_any_lecture.cli import main
from tutor_any_lecture.handout import Block, read_handout
from tutor_any_lecture.handout_checks import CHECKS, validate_unit
from tutor_any_lecture.selftest import run_selftest

# The bundled samples by note language, and each one's folder under data/.
SAMPLES = {"en": "sample", "zh": "sample-zh"}
DATA = resources.files("tutor_any_lecture").joinpath("data")
FIGURE = DATA.joinpath("sample", "figures", "growth.svg")
SVG = "{http://www.w3.org/2000/svg}"
# The words on each note's figure, in the order they stand in the file.
NOTE_LABELS = {
    "en": ["years", "balance", "year 10: 150 and 163", "simple: 250 after 30 years", "compound: 432 after 30 years"],
    "zh": ["年数", "余额", "第 10 年：150 和 163", "单利：30 年后 250", "复利：30 年后 432"],
}


def sample_text(sample: str, name: str = "handout.md") -> str:
    return DATA.joinpath(SAMPLES[sample], name).read_text(encoding="utf-8")


# ---- S1. the figure ----


def test_the_figure_is_the_scripts():
    assert FIGURE.read_text(encoding="utf-8") == sample_figures.growth_svg()


def test_the_script_writes_the_figure(tmp_path, capsys):
    out = tmp_path / "课程 资料" / "figures"
    assert sample_figures.main(["--out", str(out)]) == 0
    assert json.loads(capsys.readouterr().out) == {"path": str(out / "growth.svg")}
    assert (out / "growth.svg").read_bytes() == sample_figures.growth_svg().encode("utf-8")


@pytest.mark.skipif(sys.platform == "win32", reason="the line is escaped on Windows")
def test_the_script_prints_the_path_as_it_is(tmp_path, capsys):
    out = tmp_path / "课程 资料"
    assert sample_figures.main(["--out", str(out)]) == 0
    assert capsys.readouterr().out == f'{{"path": "{out / "growth.svg"}"}}\n'


def test_the_figure_holds_no_words():
    root = ET.fromstring(FIGURE.read_text(encoding="utf-8"))
    assert [e.text for e in root.iter() if e.tag.endswith("}text")] == ["100", "0", "10", "150", "162.89"]
    assert [e.tag for e in root.iter() if e.text and e.text.strip() and not e.tag.endswith("}text")] == []


# ---- F1. the notes' own figures ----


def note_figure(sample: str) -> bytes:
    return DATA.joinpath(SAMPLES[sample], "figures", "thirty-years.svg").read_bytes()


@pytest.mark.parametrize("sample", SAMPLES)
def test_the_notes_figures_are_the_scripts(tmp_path, capsys, sample):
    drawn = sample_figures.note_svg(sample).encode("utf-8")
    assert note_figure(sample) == drawn
    assert drawn.endswith(b"</svg>\n")
    out = tmp_path / "课程 资料" / "figures"
    assert sample_figures.main(["--out", str(out), "--note", sample]) == 0
    assert json.loads(capsys.readouterr().out) == {"path": str(out / "thirty-years.svg")}
    assert [path.name for path in out.iterdir()] == ["thirty-years.svg"]
    assert (out / "thirty-years.svg").read_bytes() == drawn


@pytest.mark.parametrize("sample", SAMPLES)
def test_a_notes_figure_stands_alone(sample):
    """A note's page has none of the handout's variables, so the file brings its own colours and background."""
    text = note_figure(sample).decode("utf-8")
    assert "var(" not in text
    root = ET.fromstring(text)
    assert root.get("font-family") == "sans-serif"
    assert (root[0].tag, root[0].get("fill")) == (f"{SVG}rect", "#ffffff")
    lines = root.findall(f"{SVG}polyline")
    assert [line.get("stroke-dasharray") is not None for line in lines] == [True, False]
    labels = [element.text for element in root.iter(f"{SVG}text")]
    assert [label for label in labels if not label.isdigit()] == NOTE_LABELS[sample]


# ---- S2. the two texts ----


@pytest.mark.parametrize("sample", SAMPLES)
def test_samples_validate_clean(tmp_path, capsys, sample):
    unit = tmp_path / "课程 资料" / "unit"
    assert run_selftest(unit, sample=sample)["ok"] is True
    capsys.readouterr()
    assert main(["handout", "validate", "--unit", str(unit)]) == 0
    printed = capsys.readouterr()
    *checks, words = printed.out.splitlines()
    assert checks == [f"PASS {name}" for name in CHECKS]
    assert re.fullmatch(r"  words outside formulas: page 2 \d+, page 3 \d+, page 4 \d+", words)
    assert (len(CHECKS), printed.err) == (6, "")


def test_sample_handouts_are_really_read(tmp_path):
    unit = tmp_path / "unit"
    assert run_selftest(unit)["ok"] is True
    text = (unit / "handout.md").read_text(encoding="utf-8")
    assert text.count("the base is bigger") == 1
    (unit / "handout.md").write_text(text.replace("bigger", "larger", 1), encoding="utf-8", newline="\n")
    assert [r.name for r in validate_unit(unit) if r.status == "FAIL"] == ["citations"]


def shape(sample: str) -> tuple:
    """The parts of a handout that do not depend on its language."""
    doc, problems = read_handout(sample_text(sample))
    assert problems == []
    grids = [(m.view, [row.cells for row in m.grid]) for m in doc.maps]
    pages = [(page.source.raw, [(item.kind, item.ids if isinstance(item, Block) else []) for item in page.items])
             for page in doc.pages]
    return doc.source.raw, grids, pages


def test_samples_have_the_same_shape():
    source, grids, pages = shape("en")
    assert (len(grids), len(pages)) == (1, 3)
    assert shape("zh") == (source, grids, pages)


def test_sample_numbers_are_computed():
    def effective(times: int) -> float:
        """The effective yearly rate, in per cent, of 12% paid ``times`` times a year."""
        return 100 * ((1 + 0.12 / times) ** times - 1)

    simple, compound = (lambda n: 100 * (1 + n * 0.05)), (lambda n: 100 * 1.05 ** n)
    computed = [
        f"{simple(2):.0f}", f"{compound(2):.2f}", f"{simple(10):.0f}", f"{compound(10):.2f}",
        f"{compound(10) - simple(10):.2f}", *(f"{effective(m):.2f}" for m in (1, 4, 12, 365)),
        f"{effective(365) - effective(12):.3f}", f"{compound(20):.2f}", f"{simple(20):.0f}",
    ]
    assert computed == ["110", "110.25", "150", "162.89", "12.89", "12.00", "12.55", "12.68", "12.75", "0.065", "265.33", "200"]
    for sample in SAMPLES:
        # whole numbers only: the 110 of 110.25 does not count
        written = re.findall(r"\d+(?:\.\d+)?", sample_text(sample))
        assert [number for number in computed if number not in written] == []


@pytest.mark.parametrize("sample", SAMPLES)
def test_samples_ask_before_they_answer(sample):
    """As the writing contract says: nothing beside a question gives its answer, and the pen has something to do."""
    doc, _ = read_handout(sample_text(sample))
    examples = [block for block in doc.blocks() if block.kind == "example"]
    assert len(examples) == 3
    for block in examples:
        assert [part.kind for part in block.parts[:2]] == ["paragraph", "solution"]
    assert re.search("^> (Try it: |试一试：)", sample_text(sample), re.MULTILINE)
    assert re.fullmatch("!! note (Answer: |答案：).*", sample_text(sample).rstrip().splitlines()[-1])


@pytest.mark.parametrize("sample", SAMPLES)
def test_sample_main_line(sample):
    graph = json.loads(sample_text(sample, "map.json"))
    main_line = sorted((node["order"], node["id"]) for node in graph["nodes"] if "order" in node)
    assert [order for order, _ in main_line] == [1, 2, 3, 4, 5, 6]
    ids = [node_id for _, node_id in main_line]
    joined = {frozenset((edge["from"], edge["to"])) for edge in graph["edges"]}
    assert [pair for pair in zip(ids, ids[1:]) if frozenset(pair) not in joined] == []
