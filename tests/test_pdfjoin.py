"""slides --pdf with several PDFs, and the line that says which slides are replaced."""

import json
import os
import re
from pathlib import Path

import pdfplumber
import pytest
from PIL import Image

from fixtures.make_pdf import make_pdf, make_pdf_from_streams
from tutor_any_lecture import cli
from tutor_any_lecture.cli import main
from tutor_any_lecture.slides import Page, load_pages, write_pages
from tutor_any_lecture.source import SourceInfo, sha256_file
from tutor_any_lecture.unit import UnitPaths

SKILL = Path("skills/tutor-any-lecture")


# ---- local helpers ----

@pytest.fixture
def folder(tmp_path):
    """The learner's folder, with two decks whose pages are numbered 1/3 … and 1/2 …."""
    folder = tmp_path / "课程 资料" / "第1周"
    make_pdf(folder, [f"Compound interest {n}\n{n}/3" for n in (1, 2, 3)], "A.pdf")
    make_pdf(folder, [f"Discounting {n}\n{n}/2" for n in (1, 2)], "B.pdf")
    return folder


def run(capsys, *argv):
    """(exit code, stdout, stderr) of one ``slides``."""
    code = main(["slides", *map(str, argv)])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def files_of(folder):
    """Every file below ``folder`` with its bytes."""
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def blank_page(folder, name):
    return make_pdf_from_streams(folder, ["0 0 0 rg 10 10 30 30 re f"], name)


# ---- 1. several PDFs are one deck ----

def test_two_pdfs_are_read_as_one_deck(folder, tmp_path, capsys):
    unit = tmp_path / "unit"
    code, out, err = run(capsys, "--pdf", folder / "A.pdf", folder / "B.pdf", "--unit", unit)
    assert code == 0 and err == ""
    printed = json.loads(out)
    joined = UnitPaths(unit).slides_joined
    assert joined == unit / "sources" / "slides-joined.pdf"
    assert printed["pdf"] == str(joined)
    assert printed["joined"] == [{"file": "A.pdf", "pages": "1-3"}, {"file": "B.pdf", "pages": "4-5"}]
    assert (printed["status"], printed["pages"], printed["labelled"]) == ("ok", 5, 0)
    assert [(p.n, p.label, p.text) for p in load_pages(unit)] == [
        (1, None, "Compound interest 1\n1/3"), (2, None, "Compound interest 2\n2/3"),
        (3, None, "Compound interest 3\n3/3"), (4, None, "Discounting 1\n1/2"), (5, None, "Discounting 2\n2/2")]
    with pdfplumber.open(joined) as deck:
        assert [page.extract_text() for page in deck.pages] == [p.text for p in load_pages(unit)]
    source = SourceInfo.read(UnitPaths(unit).source)
    assert source.kind == "slides-only" and source.title == "A"
    assert source.inputs_sha256 == {name: sha256_file(folder / name) for name in ("A.pdf", "B.pdf")}


def test_the_order_given_is_the_order_of_the_pages(folder, tmp_path, capsys):
    one = make_pdf(folder, ["Outline"], "C.pdf")
    printed = json.loads(run(capsys, "--pdf", folder / "B.pdf", one, folder / "A.pdf", "--unit", tmp_path / "unit")[1])
    assert printed["joined"] == [
        {"file": "B.pdf", "pages": "1-2"}, {"file": "C.pdf", "pages": "3"}, {"file": "A.pdf", "pages": "4-6"}]
    assert load_pages(tmp_path / "unit")[2].text == "Outline"


def test_the_flag_given_twice_joins_too(folder, tmp_path, capsys):
    printed = json.loads(run(capsys, "--pdf", folder / "A.pdf", "--pdf", folder / "B.pdf", "--unit", tmp_path / "unit")[1])
    assert [part["file"] for part in printed["joined"]] == ["A.pdf", "B.pdf"]


def test_one_pdf_prints_what_it_did(folder, tmp_path, capsys):
    unit = tmp_path / "unit"
    printed = json.loads(run(capsys, "--pdf", folder / "A.pdf", "--unit", unit)[1])
    assert set(printed) == {"status", "pages", "labelled", "has_picture", "words_in_picture", "pictures", "path"}
    assert printed["labelled"] == 3 and not UnitPaths(unit).slides_joined.exists()


def test_a_joined_file_read_alone_has_no_labels_either(tmp_path, capsys):
    a = make_pdf(tmp_path, ["Gains\n1/2", "Trade\n2/2"], "A.pdf")
    b = make_pdf(tmp_path, ["Costs\n1/2", "Prices\n2/2"], "B.pdf")
    run(capsys, "--pdf", a, b, "--unit", tmp_path / "unit")
    joined = UnitPaths(tmp_path / "unit").slides_joined
    code, out, _ = run(capsys, "--pdf", joined, "--unit", tmp_path / "other")
    assert code == 0 and json.loads(out)["labelled"] == 0


@pytest.mark.parametrize("names, message", [
    (["A.pdf", "A.pdf"], "the same PDF is given twice: A.pdf"),
    (["A.pdf", "../more/A.pdf"], "two PDFs have the name A.pdf; rename one of them"),
    (["A.pdf", "broken.pdf"], "broken.pdf is not a readable PDF"),
    (["broken.pdf", "A.pdf"], "broken.pdf is not a readable PDF"),
    (["A.pdf", "gone.pdf"], "PDF not found: {folder}/gone.pdf"),
    (["A.pdf", "notes.txt"], "notes.txt cannot be read with --pdf: slides reads a .pdf file with --pdf, a .pptx file "
                             "with --pptx and .jpg, .jpeg or .png photos with --photos "
                             "(save .ppt, .key and .odp decks as PDF first)"),
])
def test_a_file_that_cannot_be_joined_is_named(folder, tmp_path, capsys, names, message):
    make_pdf(folder.parent / "more", ["Another deck"], "A.pdf")
    (folder / "broken.pdf").write_bytes(b"no PDF")
    (folder / "notes.txt").write_text("a", encoding="utf-8")
    unit = tmp_path / "unit"
    code, out, err = run(capsys, "--pdf", *(folder / name for name in names), "--unit", unit)
    assert code == 1 and err == ""
    assert json.loads(out) == {"status": "error", "message": message.replace("{folder}/", str(folder / "x")[:-1])}
    assert not unit.exists()


def test_one_pdf_under_two_names_is_given_twice(folder, tmp_path, capsys):
    try:
        os.link(folder / "A.pdf", folder / "Copy.pdf")
    except OSError:
        pytest.skip("this file system makes no hard links")
    code, out, _ = run(capsys, "--pdf", folder / "A.pdf", folder / "B.pdf", folder / "Copy.pdf", "--unit", tmp_path / "unit")
    assert code == 1
    assert json.loads(out) == {"status": "error", "message": "the same PDF is given twice: Copy.pdf"}
    assert not (tmp_path / "unit").exists()


def test_one_pdf_in_another_letter_case_is_given_twice(folder, tmp_path, capsys):
    if not (folder / "a.PDF").exists():
        pytest.skip("this file system tells a.PDF from A.pdf")
    code, out, _ = run(capsys, "--pdf", folder / "A.pdf", folder / "a.PDF", "--unit", tmp_path / "unit")
    assert code == 1
    assert json.loads(out) == {"status": "error", "message": "the same PDF is given twice: a.PDF"}
    assert not (tmp_path / "unit").exists()


def test_a_failed_run_leaves_the_old_deck(folder, tmp_path, capsys):
    unit = tmp_path / "unit"
    run(capsys, "--pdf", folder / "A.pdf", folder / "B.pdf", "--unit", unit)
    before = files_of(unit)
    (folder / "broken.pdf").write_bytes(b"no PDF")
    assert run(capsys, "--pdf", folder / "A.pdf", folder / "broken.pdf", "--unit", unit)[0] == 1
    assert files_of(unit) == before


def test_a_joined_file_of_an_earlier_run_is_replaced(folder, tmp_path, capsys):
    unit = tmp_path / "unit"
    run(capsys, "--pdf", folder / "A.pdf", folder / "B.pdf", "--unit", unit)
    code, out, err = run(capsys, "--pdf", folder / "B.pdf", folder / "A.pdf", "--unit", unit)
    assert code == 0 and err == ""  # the same files in another order
    with pdfplumber.open(json.loads(out)["pdf"]) as deck:
        assert deck.pages[0].extract_text() == "Discounting 1\n1/2"
    assert not list((unit / "sources").glob("*.partial"))


def test_a_file_of_the_learner_is_never_replaced(folder, tmp_path, capsys):
    unit = tmp_path / "unit"
    own = make_pdf(unit / "sources", ["My own file"], "slides-joined.pdf")
    before = files_of(unit)
    for decks in ([folder / "A.pdf", folder / "B.pdf"], [own, folder / "B.pdf"]):
        code, out, err = run(capsys, "--pdf", *decks, "--unit", unit)
        assert code == 1 and err == "" and str(own) in json.loads(out)["message"]
        assert files_of(unit) == before


def test_the_joined_file_is_no_part_of_the_next_one(folder, tmp_path, capsys):
    unit = tmp_path / "unit"
    run(capsys, "--pdf", folder / "A.pdf", folder / "B.pdf", "--unit", unit)
    before = files_of(unit)
    code, out, _ = run(capsys, "--pdf", UnitPaths(unit).slides_joined, folder / "A.pdf", "--unit", unit)
    assert code == 1 and "give the PDFs it was joined from" in json.loads(out)["message"]
    assert files_of(unit) == before


def test_decks_in_the_units_own_sources_stay(folder, tmp_path, capsys):
    unit = tmp_path / "unit"
    decks = [make_pdf(unit / "sources", [f"Deck {name}"], f"{name}.pdf") for name in "AB"]
    before = [deck.read_bytes() for deck in decks]
    assert run(capsys, "--pdf", *decks, "--unit", unit)[0] == 0
    assert [deck.read_bytes() for deck in decks] == before


def test_text_given_to_a_page_is_guarded_in_a_joined_deck(folder, tmp_path, capsys):
    unit = tmp_path / "unit"
    decks = [folder / "A.pdf", blank_page(folder, "C.pdf")]
    run(capsys, "--pdf", *decks, "--unit", unit)
    pages = load_pages(unit)
    pages[3].text = "What the drawing says"
    write_pages(UnitPaths(unit).pages, pages)
    before = files_of(unit)
    code, out, err = run(capsys, "--pdf", *decks, "--unit", unit)
    assert code == 3 and out == "" and err.endswith("already holds page text; rerun with --force to replace it\n")
    assert files_of(unit) == before
    assert run(capsys, "--pdf", *decks, "--unit", unit, "--force")[0] == 0
    assert load_pages(unit)[3].text == ""


@pytest.mark.parametrize("command", [
    ["suspects"], ["figure", "--page", "1", "--name", "chart"], ["text", "--page", "1", "--file", "x.txt"]])
def test_a_command_behind_several_pdfs_is_usage(folder, tmp_path, capsys, command):
    unit = tmp_path / "unit"
    assert run(capsys, "--pdf", folder / "A.pdf", folder / "B.pdf", *command, "--unit", unit) == (
        2, "", cli._SLIDES_USAGE + "\n")
    assert not unit.exists()


# ---- 2. the slides that are replaced are named ----

def replaced(capsys, *argv):
    code, _, err = run(capsys, *argv)
    assert code == 0
    return err


def test_a_deck_that_replaces_another_says_so(folder, tmp_path, capsys):
    unit = tmp_path / "unit"
    a, b = folder / "A.pdf", folder / "B.pdf"
    assert replaced(capsys, "--pdf", a, "--unit", unit) == ""
    assert replaced(capsys, "--pdf", a, "--unit", unit) == ""
    assert replaced(capsys, "--pdf", b, "--unit", unit) == "B.pdf replaces A.pdf as the slides of this unit\n"
    source = SourceInfo.read(UnitPaths(unit).source)
    assert source.title == "B" and list(source.inputs_sha256) == ["B.pdf"]
    assert replaced(capsys, "--pdf", a, b, "--unit", unit) == "A.pdf, B.pdf replaces B.pdf as the slides of this unit\n"
    assert SourceInfo.read(UnitPaths(unit).source).title == "B"  # it is still one of the slides


def test_more_than_three_names_are_counted(folder, tmp_path, capsys):
    unit = tmp_path / "unit"
    decks = [make_pdf(folder, [f"Part {n}"], f"part{n}.pdf") for n in range(1, 5)]
    run(capsys, "--pdf", *decks, "--unit", unit)
    assert replaced(capsys, "--pdf", folder / "A.pdf", "--unit", unit) == (
        "A.pdf replaces part1.pdf and 3 more as the slides of this unit\n")
    assert replaced(capsys, "--pdf", *decks[:3], "--unit", unit) == (
        "part1.pdf, part2.pdf, part3.pdf replaces A.pdf as the slides of this unit\n")
    assert SourceInfo.read(UnitPaths(unit).source).title == "part1"


def test_photos_say_what_they_replace(folder, tmp_path, capsys):
    unit = tmp_path / "unit"
    photos = []
    for n in range(1, 13):
        photos.append(folder / f"IMG_{n}.png")
        Image.new("RGB", (40, 30), (n, 40, 40)).save(photos[-1])
    run(capsys, "--pdf", folder / "A.pdf", "--unit", unit)
    assert replaced(capsys, "--photos", *photos, "--unit", unit, "--force") == (
        "IMG_1.png and 11 more replaces A.pdf as the slides of this unit\n")
    assert SourceInfo.read(UnitPaths(unit).source).title == folder.name  # as in a new unit
    assert replaced(capsys, "--photos", *photos, "--unit", unit) == ""
    assert replaced(capsys, "--pdf", folder / "B.pdf", "--unit", unit) == (
        "B.pdf replaces photo-001.png and 11 more as the slides of this unit\n")


def test_the_title_of_a_recording_stays(folder, tmp_path, capsys):
    unit = tmp_path / "unit"
    run(capsys, "--pdf", folder / "A.pdf", "--unit", unit)
    path = UnitPaths(unit).source
    stored = json.loads(path.read_text(encoding="utf-8"))
    for changes, title in (({"kind": "local", "title": "A"}, "A"), ({"title": "Week 1"}, "Week 1")):
        path.write_text(json.dumps({**stored, **changes}) + "\n", encoding="utf-8", newline="\n")
        assert replaced(capsys, "--pdf", folder / "B.pdf", "--unit", unit).startswith("B.pdf replaces A.pdf")
        assert SourceInfo.read(path).title == title


def test_a_deck_of_powerpoint_says_what_it_replaces(folder, tmp_path, capsys, monkeypatch):
    from tutor_any_lecture import slides

    unit = tmp_path / "unit"
    run(capsys, "--pdf", folder / "A.pdf", "--unit", unit)
    deck = folder / "C.pptx"
    deck.write_bytes(b"read by a stand-in")
    monkeypatch.setattr(slides, "OfficePackage", lambda *_: open(deck, "rb"))
    monkeypatch.setattr(slides, "_read_deck", lambda _: [Page(1, None, "Gains")])
    assert replaced(capsys, "--pptx", deck, "--unit", unit) == "C.pptx replaces A.pdf as the slides of this unit\n"
    assert SourceInfo.read(UnitPaths(unit).source).title == "C"


# ---- 3. the documents ----

def test_the_adapters_say_what_a_second_deck_changes():
    for name in ("local", "moodle", "import", "photos"):
        text = (SKILL / f"references/adapters/{name}.md").read_text(encoding="utf-8")
        assert "in place of any earlier slides'" in text or "take the place of any earlier slides'" in text, name
        assert "nothing else in it changes" not in text and "nothing else changes" not in text, name
        assert ("a slides-only unit's title that was an earlier deck's file name" in text) == (name != "import"), name  # an import is never slides-only


def test_the_documents_name_the_form_with_several_files():
    form = "slides --pdf F [F ...] --unit DIR"
    assert f"tutor-any-lecture {form} [--force]" in cli._SLIDES_USAGE
    local = (SKILL / "references/adapters/local.md").read_text(encoding="utf-8")
    first_step = re.search(r"(?m)^1\. .*(?:\n   .*)*", local)[0]
    for text in (first_step, (SKILL / "references/commands.md").read_text(encoding="utf-8")):
        assert "`slides --pdf A.pdf B.pdf --unit DIR`" in text
        assert "`joined`" in text and "sources/slides-joined.pdf" in text
