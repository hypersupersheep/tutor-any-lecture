import json
import zipfile
from pathlib import Path

import pytest

from fixtures.make_office import make_pptx, office_zip
from fixtures.make_pdf import make_pdf
from tutor_any_lecture import cli
from tutor_any_lecture.acquire import router
from tutor_any_lecture.acquire.importer import import_transcript
from tutor_any_lecture.cli import main
from tutor_any_lecture.slides import Page, extract_pdf, extract_pptx, load_pages, page_words, term_list
from tutor_any_lecture.source import SLIDE_DECK_SUFFIXES, sha256_file
from tutor_any_lecture.transcript import AcquireError
from tutor_any_lecture.unit import UnitPaths


def shape(paragraphs, placeholder=None):
    # local helper: one p:sp; each paragraph is a list of runs (str) or the XML of a:p's content
    ph = f'<p:ph type="{placeholder}"/>' if placeholder else ""
    body = "".join(
        "<a:p>" + ("".join(f"<a:r><a:t>{run}</a:t></a:r>" for run in p) if isinstance(p, list) else p) + "</a:p>"
        for p in paragraphs
    )
    return (
        f'<p:sp><p:nvSpPr><p:cNvPr id="9" name="s"/><p:cNvSpPr/><p:nvPr>{ph}</p:nvPr></p:nvSpPr>'
        f"<p:spPr/><p:txBody><a:bodyPr/>{body}</p:txBody></p:sp>"
    )


def presentation_ids(path):
    # local helper: the attributes of every sldId in presentation.xml, as written
    import xml.etree.ElementTree as ET

    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("ppt/presentation.xml"))
    return [dict(e.attrib) for e in root.iter() if e.tag.endswith("}sldId")]


@pytest.mark.parametrize("strict", [False, True], ids=["transitional", "strict"])
@pytest.mark.parametrize("absolute", [False, True], ids=["relative", "absolute"])
def test_slides_follow_the_presentation_order(tmp_path, absolute, strict):
    deck = make_pptx(tmp_path / "a", ["Alpha", "Beta", "Gamma"], order=[3, 1, 2], absolute=absolute, strict=strict)
    pages = extract_pptx(deck, tmp_path / "unit-a")
    assert [p.text for p in pages] == ["Gamma", "Alpha", "Beta"]
    assert [p.n for p in pages] == [1, 2, 3]
    assert all(p.label is None and p.image is None for p in pages)
    ids = presentation_ids(deck)
    assert [{k.rpartition("}")[2]: v for k, v in a.items() if "}" not in k} for a in ids] == [
        {"id": "256"}, {"id": "257"}, {"id": "258"}]
    assert [next(v for k, v in a.items() if k.endswith("}id")) for a in ids] == ["rId3", "rId1", "rId2"]

    ten = [f"S{k}" for k in range(1, 11)]
    deck = make_pptx(tmp_path / "b", ten, absolute=absolute, strict=strict)
    assert [p.text for p in extract_pptx(deck, tmp_path / "unit-b")] == ten


def test_missing_slides_are_errors(tmp_path):
    deck = make_pptx(tmp_path / "a", ["Alpha"], order=[1, 2])
    with pytest.raises(AcquireError) as caught:
        extract_pptx(deck, tmp_path / "unit-a")
    assert str(caught.value) == "deck.pptx is not a readable .pptx file: slide 2 is missing"
    assert not (tmp_path / "unit-a").exists()

    deck = make_pptx(tmp_path / "b", [])
    with pytest.raises(AcquireError) as caught:
        extract_pptx(deck, tmp_path / "unit-b")
    assert str(caught.value) == "deck.pptx has no slides"
    assert not (tmp_path / "unit-b").exists()

    with pytest.raises(FileNotFoundError) as caught:
        extract_pptx(tmp_path / "gone.pptx", tmp_path / "unit-c")
    assert str(caught.value) == f"PPTX not found: {tmp_path / 'gone.pptx'}"
    assert not (tmp_path / "unit-c").exists()


def test_slide_text_in_reading_order(tmp_path):
    tree = "".join([
        shape([["Compound interest"]], "title"),
        shape([["Rate applies to the balance"], ["Past interest", " included"]]),
        shape(['<a:fld id="{1}" type="slidenum"><a:t>3</a:t></a:fld>'], "sldNum"),
        '<p:grpSp><p:nvGrpSpPr><p:cNvPr id="20" name="g"/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
        + shape([["Grouped note"]]) + "</p:grpSp>",
        '<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="21" name="t"/><p:cNvGraphicFramePr/><p:nvPr/>'
        '</p:nvGraphicFramePr><p:xfrm/><a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/'
        'drawingml/2006/table"><a:tbl><a:tblGrid/><a:tr h="1">'
        "<a:tc><a:txBody><a:bodyPr/><a:p><a:r><a:t>Year</a:t></a:r></a:p></a:txBody></a:tc>"
        "<a:tc><a:txBody><a:bodyPr/><a:p><a:r><a:t>Balance</a:t></a:r></a:p></a:txBody></a:tc>"
        "</a:tr></a:tbl></a:graphicData></a:graphic></p:graphicFrame>",
        shape([["Week 3 footer"]], "ftr"),
        shape([["1/12/2026"]], "dt"),
        shape(["<a:r><a:t>Line one</a:t></a:r><a:br/><a:r><a:t>line two</a:t></a:r>"]),
        '<mc:AlternateContent><mc:Choice Requires="a14">'
        + shape(["<a:r><a:t>Rate r</a:t></a:r><a14:m><m:oMath><m:r><m:t>x</m:t></m:r></m:oMath></a14:m>"])
        + "</mc:Choice><mc:Fallback>" + shape([["Rate r"]]) + "</mc:Fallback></mc:AlternateContent>",
        shape(["", "<a:r><a:t>   </a:t></a:r>"]),
    ])
    deck = make_pptx(tmp_path, [tree])
    [page] = extract_pptx(deck, tmp_path / "unit")
    assert page.text == (
        "Compound interest\nRate applies to the balance\nPast interest included\nGrouped note\n"
        "Year\nBalance\nLine one\nline two\nRate r$x$"
    )
    assert page.text.count("Rate r") == 1 and page.formulas == 1


# ---- equations ------------------------------------------------------------------


def a_run(text):
    return f"<a:r><a:t>{text}</a:t></a:r>"


def omath(content):
    # local helper: one m:oMath; a str that is not XML is one run
    if content and not content.startswith("<"):
        content = f"<m:r><m:t>{content}</m:t></m:r>"
    return f"<m:oMath>{content}</m:oMath>"


def a14(content):
    return f"<a14:m>{content}</a14:m>"


def x_sub(number):
    return ("<m:sSub><m:e><m:r><m:t>𝑋</m:t></m:r></m:e>"
            f"<m:sub><m:r><m:t>{number}</m:t></m:r></m:sub></m:sSub>")


def test_formulas_stand_at_their_place(tmp_path):
    tree = "".join([
        shape([
            a_run("If the ") + a14(omath(x_sub(1))) + a_run(" and ") + a14(omath(x_sub(2)))
            + a_run(" are not too large then"),
            a_run("Model:") + a14("<m:oMathPara><m:oMathParaPr/>" + omath("𝑦=𝑥") + omath("𝑧") + "</m:oMathPara>")
            + a_run(" end"),
            a14(omath("𝑥")) + "<mc:AlternateContent><mc:Choice Requires=\"a14\">" + a14(omath("𝑦"))
            + "</mc:Choice><mc:Fallback>" + a_run("picture") + "</mc:Fallback></mc:AlternateContent>" + a_run("5"),
            a_run("a") + omath("") + a_run("b"),
        ]),
        '<p:graphicFrame><a:graphic><a:graphicData><a:tbl><a:tr h="1"><a:tc><a:txBody><a:bodyPr/><a:p>'
        + a14(omath("𝑥")) + "</a:p></a:txBody></a:tc></a:tr></a:tbl></a:graphicData></a:graphic></p:graphicFrame>",
    ])
    unit = tmp_path / "unit"
    [page] = extract_pptx(make_pptx(tmp_path, [tree]), unit)
    assert page.text.split("\n") == [
        "If the $X_{1}$ and $X_{2}$ are not too large then",
        "Model:", "$y=x$", "$z$", "end",
        "$x$ $y$ 5",
        "ab",
        "$x$",
    ]
    assert page.formulas == 7
    [stored] = json.loads(UnitPaths(unit).pages.read_text(encoding="utf-8"))
    assert stored["formulas"] == 7
    assert load_pages(unit) == [page]


def test_an_unfilled_equation_changes_nothing(tmp_path):
    tree = shape([
        a_run("Costs $5") + a14("<m:oMathPara>" + omath("") + "</m:oMathPara>") + a_run(" or $6"),
        a14(omath("<m:sSub><m:e/><m:sub/></m:sSub>")),
    ])
    [page] = extract_pptx(make_pptx(tmp_path, [tree]), tmp_path / "unit")
    assert page.text == "Costs $5 or $6" and page.formulas is None


def test_formulas_in_notes_are_read_not_counted(tmp_path):
    deck = make_pptx(tmp_path / "a", ["Plain $5"], notes={1: "NOTES LINE"})
    with zipfile.ZipFile(deck) as z:
        parts = {name: z.read(name) for name in z.namelist()}
    part = "ppt/notesSlides/notesSlide1.xml"
    line = "<a:p><a:r><a:t>NOTES LINE</a:t></a:r></a:p>"
    xml = parts[part].decode("utf-8")
    assert xml.count(line) == 1
    parts[part] = xml.replace(line, "<a:p>" + a_run("Costs $5 and ") + a14(omath("𝑥")) + "</a:p>")
    unit = tmp_path / "unit"
    [page] = extract_pptx(office_zip(tmp_path / "b", "deck.pptx", parts), unit)
    assert page.notes == r"Costs \$5 and $x$"
    assert page.text == "Plain $5" and page.formulas is None
    [stored] = json.loads(UnitPaths(unit).pages.read_text(encoding="utf-8"))
    assert "formulas" not in stored


def test_dollars_beside_formulas(tmp_path):
    with_formulas = shape([
        a_run("Costs $5 or $") + a14(omath("𝑥")) + a_run(" and C:\\") + a14(omath("𝑦")),
    ])
    unit = tmp_path / "unit"
    first, second, third = extract_pptx(make_pptx(tmp_path, [
        with_formulas,
        "Costs $5 or C:\\$6",
        shape([["C:\\", "$6"], a14(omath("𝑥"))]),
    ]), unit)
    assert first.text == r"Costs \$5 or \$$x$ and C:\ $y$" and first.formulas == 2
    assert page_words(first) == "Costs $5 or $  and C:\\  "
    assert second.text == "Costs $5 or C:\\$6" and second.formulas is None
    assert third.text == "C:\\ \\$6\n$x$" and third.formulas == 1  # a backslash and a dollar sign from two runs
    stored = json.loads(UnitPaths(unit).pages.read_text(encoding="utf-8"))
    assert [entry.get("formulas", "absent") for entry in stored] == [2, "absent", 1]


# ---- raised runs, and the symbol fonts ---------------------------------------------


UP, DOWN = 'baseline="30000"', 'baseline="-25000"'


def styled(text, attributes="", fonts=""):
    # local helper: one a:r with an a:rPr; ``fonts`` stands inside it
    return f"<a:r><a:rPr {attributes}>{fonts}</a:rPr><a:t>{text}</a:t></a:r>"


def in_font(text, typeface, tag="sym", attributes=""):
    # local helper: one a:r set in ``typeface``, named in a:sym (AutoCorrect) or a:latin (Insert Symbol)
    return styled(text, attributes, f'<a:{tag} typeface="{typeface}"/>')


def page_of(folder, runs):
    # local helper: the page of a deck with one slide of one paragraph
    [page] = extract_pptx(make_pptx(folder, [shape([runs])]), folder / "unit")
    return page


@pytest.mark.parametrize("runs, text", [
    (a_run("There are 10") + styled("6", UP) + a_run(" cells and 10") + styled("-", UP) + styled("3", UP)
     + a_run(" mol of CO") + styled("2", DOWN), "There are 10^{6} cells and 10^{-3} mol of CO2"),
    (a_run("2") + styled("n", UP), "2^{n}"),
    (a_run("e") + styled("-x", UP), "e^{-x}"),
    (a_run("10") + styled("6 ", UP) + a_run("cells"), "10^{6} cells"),
    (a_run("10") + styled("6", 'baseline="30%"'), "10^{6}"),
    (a_run("19") + styled("th", UP) + a_run(" century"), "19th century"),
    (a_run("1") + styled("er", UP) + a_run(" mai"), "1er mai"),
    (a_run("Word") + styled("TM", UP), "WordTM"),
    (a_run("1") + styled("a", UP), "1a"),
    (a_run("10") + styled("6", 'baseline="x"'), "106"),
    (a_run("10") + styled("6", 'baseline="0"'), "106"),
    (a_run("10") + styled(" ", UP) + a_run("cells"), "10 cells"),
])
def test_raised_digits_are_powers(tmp_path, runs, text):
    page = page_of(tmp_path, runs)
    assert page.text == text and page.formulas is None
    assert [term for term in term_list([page]) if "^" in term or "{" in term] == []


def test_a_power_beside_an_equation_is_no_equation(tmp_path):
    page = page_of(tmp_path, a_run("10") + styled("6", UP) + a14(omath("𝑥")) + styled("2", UP) + a_run(" costs $5"))
    assert page.text == r"10^{6}$x$^{2} costs \$5" and page.formulas == 1


def test_a_power_ends_with_its_line(tmp_path):
    assert page_of(tmp_path, a_run("10") + styled("6", UP) + "<a:br/>" + styled("7", UP)).text == "10^{6}\n^{7}"


def test_terms_leave_powers_out(tmp_path):
    page = page_of(tmp_path, a_run("GBM") + styled("12", UP) + a_run(" has L2 loss"))
    assert page.text == "GBM^{12} has L2 loss" and term_list([page]) == ["GBM", "L2"]


@pytest.mark.parametrize("runs, text", [
    (a_run("Price up ") + in_font("à", "Wingdings") + a_run(" demand down"), "Price up → demand down"),
    (a_run("Price up ") + in_font("à", "Wingdings", "latin") + a_run(" demand down"), "Price up → demand down"),
    (a_run("The rate ") + in_font("\uf062", "Symbol") + a_run(" = 2"), "The rate β = 2"),
    (a_run("The rate ") + in_font("\uf062", "Symbol", "latin") + a_run(" = 2"), "The rate β = 2"),
    (in_font("\uf0b3", "Symbol"), "≥"),
    (in_font("\uf0e0", "Wingdings"), "→"),
    (in_font("\uf032\uf02b", "Symbol"), "2+"),
    (a_run("10") + in_font("\uf02d", "Symbol", attributes=UP) + styled("3", UP), "10^{-3}"),
    (in_font(" ß ", "Wingdings") + a_run("a"), "← a"),
    ("".join(in_font(sign, "Wingdings") for sign in "ßàáâçèó"), "←→↑↓←→⇔"),
    (in_font("\uf0df\uf0e4\uf0ea\uf0f3", "Wingdings"), "←↗↓⇔"),
    (in_font("\uf044\uf0a3\uf0ab\uf0ac\uf0ae\uf0de\uf0e5\uf0ce", "Symbol"), "Δ≤↔←→⇒∑∈"),
    # Office names the font of a symbol in a:sym; what a:latin says is for the other letters.
    (styled("\uf062", fonts='<a:latin typeface="Wingdings"/><a:sym typeface="Symbol"/>'), "β"),
    # Unchanged.
    (a_run("Price up,") + in_font(" demand down", "Wingdings"), "Price up, demand down"),
    (in_font("à la carte", "Wingdings"), "à la carte"),
    (in_font("J", "Wingdings"), "J"),
    (in_font("\uf0fe", "Wingdings"), "\uf0fe"),
    (in_font("\uf022\uf024", "Symbol"), "\uf022\uf024"),  # the signs for all and there is: no entry, no " and $
    (in_font("β as it is", "Symbol"), "β as it is"),
    (in_font("à", "Symbol"), "à"),
    (a_run("à"), "à"),
    (a_run("\uf062"), "\uf062"),
    (in_font("\uf062", "Arial"), "\uf062"),
])
def test_arrows_and_greek_letters_of_symbol_fonts(tmp_path, runs, text):
    assert page_of(tmp_path, runs).text == text


# ---- SmartArt, and what the text leaves out -------------------------------------


DGM = "http://schemas.openxmlformats.org/drawingml/2006/diagram"
STRICT_DGM = "http://purl.oclc.org/ooxml/drawingml/diagram"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
STRICT_A = "http://purl.oclc.org/ooxml/drawingml/main"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
DATA_PART = "ppt/diagrams/data1.xml"


def frame(content):
    # local helper: one p:graphicFrame whose a:graphicData holds ``content``
    return (
        '<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="30" name="f"/><p:cNvGraphicFramePr/><p:nvPr/>'
        f"</p:nvGraphicFramePr><p:xfrm/><a:graphic><a:graphicData>{content}</a:graphicData></a:graphic></p:graphicFrame>"
    )


def smartart(rel_id, strict=False):
    return frame(f'<dgm:relIds xmlns:dgm="{STRICT_DGM if strict else DGM}" r:dm="{rel_id}" r:lo="rId92"/>')


def point(kind, *paragraphs, model_id="1"):
    # local helper: one dgm:pt; kind None: no type attribute; no paragraphs: no dgm:t
    body = "".join(f"<a:p>{p}</a:p>" for p in paragraphs)
    text = f"<dgm:t><a:bodyPr/><a:lstStyle/>{body}</dgm:t>" if paragraphs else ""
    attribute = f' type="{kind}"' if kind else ""
    return f'<dgm:pt modelId="{model_id}"{attribute}><dgm:prSet/>{text}</dgm:pt>'


def connection(source, target, order=None, kind=None):
    # local helper: one dgm:cxn; without a kind it has no type attribute, which means parOf
    attributes = "".join(f' {name}="{value}"' for name, value in (("srcOrd", order), ("type", kind)) if value is not None)
    return f'<dgm:cxn modelId="{source}-{target}" srcId="{source}" destId="{target}"{attributes} destOrd="0"/>'


def data_model(*points, strict=False, connections=()):
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<dgm:dataModel xmlns:dgm="{STRICT_DGM if strict else DGM}" xmlns:a="{STRICT_A if strict else A}" '
        'xmlns:a14="http://schemas.microsoft.com/office/drawing/2010/main" '
        'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">'
        f"<dgm:ptLst>{''.join(points)}</dgm:ptLst><dgm:cxnLst>{''.join(connections)}</dgm:cxnLst></dgm:dataModel>"
    )


@pytest.mark.parametrize("strict", [False, True], ids=["transitional", "strict"])
def test_smartart_text_is_read(tmp_path, strict):
    data = data_model(
        point("doc", ""),
        point(None, a_run("Collect data")),
        point("pres", a_run("Not shown")),
        point("node", a_run("Estimate"), a_run("the model")),
        point("sibTrans"),
        point("asst", a_run("Check")),
        point(None, a_run("Rate ") + a14(omath("𝑥"))),
        point(None, ""),
        strict=strict,
    )
    tree = shape([["Steps"]]) + smartart("rId7", strict) + shape([["After"]])
    deck = make_pptx(tmp_path, [tree], strict=strict, notes={1: "Ask the class"},
                     related={1: [("rId7", "diagramData", DATA_PART, data)]})
    [page] = extract_pptx(deck, tmp_path / "unit")
    assert page.text == "Steps\nCollect data\nEstimate\nthe model\nCheck\nRate $x$\nAfter"
    assert page.formulas == 1
    assert page.notes == "Ask the class"


def test_smartart_point_in_alternate_content_is_read(tmp_path):
    # PowerPoint wraps a point that holds an equation; the fallback shows the equation as a picture.
    def alternate(*versions):
        return f'<mc:AlternateContent xmlns:mc="{MC}">{"".join(versions)}</mc:AlternateContent>'

    data = data_model(
        point(None, a_run("Collect data")),
        alternate(
            '<mc:Choice Requires="a14">' + point(None, a_run("Rate ") + a14(omath("𝑥")))
            + point("pres", a_run("Not shown")) + point(None, a_run("Growth")) + "</mc:Choice>",
            f'<mc:Choice Requires="p14">{point(None, a_run("Second choice"))}</mc:Choice>',
            f"<mc:Fallback>{point(None, a_run('Fallback'))}</mc:Fallback>",
        ),
        alternate(f"<mc:Fallback>{point(None, a_run('Fallback alone'))}</mc:Fallback>"),
        point(None, a_run("Check")),
    )
    alone = data_model(alternate(
        f'<mc:Choice Requires="a14">{point(None, a14(omath("𝑦")))}</mc:Choice>',
        f"<mc:Fallback>{point(None, a_run(' '))}</mc:Fallback>",
    ))
    pages = extract_pptx(make_pptx(tmp_path, [smartart("rId7"), smartart("rId7")], related={
        1: [("rId7", "diagramData", DATA_PART, data)],
        2: [("rId7", "diagramData", "ppt/diagrams/data2.xml", alone)],
    }), tmp_path / "unit")
    assert [p.text for p in pages] == ["Collect data\nRate $x$\nGrowth\nCheck", "$y$"]
    assert [p.formulas for p in pages] == [1, 1]
    assert [p.unread for p in pages] == [None, None]


def tree_text(folder, points, connections):
    # local helper: the text of a slide with one SmartArt; ``points``: (model id, type, text), None for no text
    data = data_model(
        *(point(kind, *([] if words is None else [a_run(words)]), model_id=model_id) for model_id, kind, words in points),
        connections=connections,
    )
    deck = make_pptx(folder, [smartart("rId7")], related={1: [("rId7", "diagramData", DATA_PART, data)]})
    [page] = extract_pptx(deck, folder / "unit")
    return page.text


STEPS = [
    ("D", "doc", None), ("T", None, "Third"), ("F", None, "First"), ("S", "node", "Second"),
    ("FD", None, "Detail of First"), ("L", None, "Loose"),
]
STEP_CONNECTIONS = [
    connection("D", "T", 2), connection("D", "F", 0, "parOf"), connection("D", "S", 1), connection("F", "FD", 0),
    connection("D", "L", 0, "presOf"),
]


def test_smartart_text_stands_in_the_order_of_the_tree(tmp_path):
    text = tree_text(tmp_path, STEPS, STEP_CONNECTIONS)
    assert text.split("\n") == ["First", "Detail of First", "Second", "Third", "Loose"]


def test_a_circle_in_a_smartart_ends(tmp_path):
    text = tree_text(tmp_path, STEPS, [*STEP_CONNECTIONS, connection("FD", "F", 0)])
    assert text.split("\n") == ["First", "Detail of First", "Second", "Third", "Loose"]


def test_smartart_order_is_a_number(tmp_path):
    points = [("D", "doc", None), *((name, None, name) for name in "abcde")]
    connections = [
        connection("D", "a", 10), connection("D", "b", 9), connection("D", "c"), connection("D", "d", "x"),
        connection("D", "e", 0), connection("D", "missing", 1),
    ]
    assert tree_text(tmp_path, points, connections).split("\n") == ["c", "d", "e", "b", "a"]


def test_smartart_without_a_root_keeps_the_order_of_the_file(tmp_path):
    points = [("D", None, "Top"), *STEPS[1:]]
    assert tree_text(tmp_path, points, STEP_CONNECTIONS).split("\n") == [
        "Top", "Third", "First", "Second", "Detail of First", "Loose",
    ]


@pytest.mark.parametrize("related", [
    [],
    [("rId7", "diagramData", DATA_PART, None)],
    [("rId7", "diagramData", DATA_PART, "<dgm:dataModel")],
    [("rId7", "diagramData", DATA_PART, data_model(point("doc", ""), point(None, a_run("  ")), point("sibTrans")))],
], ids=["no-relationship", "no-part", "not-xml", "no-text"])
def test_broken_smartart_does_not_stop_the_deck(tmp_path, related):
    tree = shape([["Steps"]]) + smartart("rId7") + shape([["After"]])
    pages = extract_pptx(make_pptx(tmp_path, [tree, "Summary"], related={1: related}), tmp_path / "unit")
    assert [p.text for p in pages] == ["Steps\nAfter", "Summary"]
    assert [p.unread for p in pages] == [{"pictures": 0, "charts": 0, "objects": 1}, None]


def blip(rel_id):
    return f'<a:blip r:embed="{rel_id}"/>' if rel_id else "<a:blip/>"


def picture(rel_id, media=""):
    # local helper: one p:pic; ``media`` stands in its p:nvPr
    return (
        f'<p:pic><p:nvPicPr><p:cNvPr id="40" name="p"/><p:cNvPicPr/><p:nvPr>{media}</p:nvPr></p:nvPicPr>'
        f"<p:blipFill>{blip(rel_id)}<a:stretch/></p:blipFill><p:spPr/></p:pic>"
    )


def group(content):
    return ('<p:grpSp><p:nvGrpSpPr><p:cNvPr id="20" name="g"/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
            f"{content}</p:grpSp>")


def alternate(choice, fallback):
    return (f'<mc:AlternateContent><mc:Choice Requires="v">{choice}</mc:Choice>'
            f"<mc:Fallback>{fallback}</mc:Fallback></mc:AlternateContent>")


CHART = frame('<c:chart xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" r:id="rId90"/>')


def image(rel_id, name):
    # local helper: one ``related`` entry, an image part
    return (rel_id, "image", f"ppt/media/{name}", b"image bytes of " + name.encode("ascii"))


def test_left_out_content_is_counted(tmp_path):
    filled = shape([["Filled"]]).replace("<p:spPr/>", f"<p:spPr><a:blipFill>{blip('rId13')}</a:blipFill></p:spPr>")
    assert "a:blipFill" in filled
    ole = '<p:oleObj progId="Equation.3" r:id="rId91">{}</p:oleObj>'
    tree = "".join([
        shape([["Results"]]),
        picture("rId11"),
        group(picture("rId12")),
        filled,
        picture("rId14", '<a:audioFile r:link="rId15"/>'),
        CHART,
        frame(alternate(ole.format("<p:embed/>"), ole.format("<p:embed/>" + picture("rId16")))),
        alternate('<p:contentPart r:id="rId17"/>', picture("rId18")),
        frame('<a:tbl><a:tr h="1"><a:tc><a:txBody><a:bodyPr/><a:p>' + a_run("Year")
              + "</a:p></a:txBody></a:tc></a:tr></a:tbl>"),
    ])
    related = [image(f"rId{k}", f"image{k}.png") for k in (11, 12, 13, 14, 16, 18)]
    unit = tmp_path / "unit"
    [page] = extract_pptx(make_pptx(tmp_path, [tree], related={1: related}), unit)
    assert page.text == "Results\nFilled\nYear"
    assert page.unread == {"pictures": 3, "charts": 1, "objects": 2}
    [stored] = json.loads(UnitPaths(unit).pages.read_text(encoding="utf-8"))
    assert stored["unread"] == page.unread
    assert load_pages(unit) == [page]


def test_repeated_pictures_are_not_counted(tmp_path):
    def unread(name, slides):
        # ``slides``: the image parts each slide shows. The relationship ids differ from slide to slide.
        trees, related = [], {}
        for number, parts in enumerate(slides, start=1):
            ids = [f"rId{number * 10 + k}" for k in range(len(parts))]
            trees.append(shape([[f"Slide {number}"]]) + "".join(picture(i) for i in ids))
            related[number] = [image(i, part) for i, part in zip(ids, parts, strict=True)]
        pages = extract_pptx(make_pptx(tmp_path / name, trees, related=related), tmp_path / name / "unit")
        return {p.n: p.unread for p in pages if p.unread is not None}

    one = {"pictures": 1, "charts": 0, "objects": 0}
    assert unread("eight", [["logo.png"]] * 5 + [["graph.png"]] * 2 + [[]]) == {6: one, 7: one}
    assert unread("twelve", [["logo.png"]] * 6 + [[]] * 6) == {n: one for n in range(1, 7)}
    assert unread("three", [["dot.png"] * 3, [], []]) == {1: {**one, "pictures": 3}}
    assert unread("two", [["logo.png"]] * 2) == {1: one, 2: one}  # on every slide, but on two only

    # A picture whose image part is not known counts on every slide.
    pages = extract_pptx(make_pptx(tmp_path, [picture(None) + picture("rId99")] * 4), tmp_path / "unit")
    assert [p.unread for p in pages] == [{**one, "pictures": 2}] * 4


def test_speaker_notes_are_kept_apart(tmp_path):
    notes = "Mention the 1626 example\nAsk the class"
    deck = make_pptx(tmp_path, ["Compound interest\nRate applies", "Summary"], notes={1: notes})
    unit = tmp_path / "unit"
    pages = extract_pptx(deck, unit)
    assert [p.notes for p in pages] == [notes, ""]
    assert "Mention" not in pages[0].text
    stored = json.loads(UnitPaths(unit).pages.read_text(encoding="utf-8"))
    assert stored == [
        {"n": 1, "label": None, "text": "Compound interest\nRate applies", "image": None, "notes": notes},
        {"n": 2, "label": None, "text": "Summary", "image": None, "notes": ""},
    ]
    assert load_pages(unit) == pages


def test_pages_json_notes_must_be_text(tmp_path):
    path = UnitPaths(tmp_path).pages
    path.parent.mkdir(parents=True)
    entry = {"n": 1, "label": None, "text": "Summary", "image": None, "notes": 3}
    path.write_text(json.dumps([entry]) + "\n", encoding="utf-8", newline="\n")
    with pytest.raises(ValueError) as caught:
        load_pages(tmp_path)
    assert str(caught.value) == "pages.json: entry 0: notes must be text or null, got 3"
    entry["notes"] = None
    path.write_text(json.dumps([entry]) + "\n", encoding="utf-8", newline="\n")
    assert load_pages(tmp_path) == [Page(1, None, "Summary", None, None)]


def test_deck_digests_follow_the_newest_deck(tmp_path):
    unit = tmp_path / "unit"
    deck = make_pptx(tmp_path, ["Compound interest"])
    vtt = tmp_path / "cues.vtt"
    vtt.write_text("WEBVTT\n\n00:00:01.000 --> 00:00:04.000\nCompound interest\n", encoding="utf-8", newline="\n")
    pdf = make_pdf(tmp_path, ["Compound interest\n1/1"])

    def inputs():
        return json.loads(UnitPaths(unit).source.read_text(encoding="utf-8"))["inputs_sha256"]

    extract_pptx(deck, unit)
    import_transcript(vtt, unit, None, False)
    assert inputs() == {"cues.vtt": sha256_file(vtt), "deck.pptx": sha256_file(deck)}
    extract_pdf(pdf, unit)
    assert inputs() == {"cues.vtt": sha256_file(vtt), "slides.pdf": sha256_file(pdf)}
    extract_pptx(deck, unit)
    assert inputs() == {"cues.vtt": sha256_file(vtt), "deck.pptx": sha256_file(deck)}

    other = UnitPaths(tmp_path / "other")
    other.ensure()
    other.source.write_bytes(b'{"kind": "transcript"}\n')
    with pytest.raises(ValueError, match="source.json"):
        extract_pptx(deck, tmp_path / "other")
    assert not other.pages.exists()

    assert {s for s, cls in router._BY_SUFFIX.items() if cls == "slides"} == set(SLIDE_DECK_SUFFIXES)


def test_slides_only_source_from_a_deck(tmp_path):
    deck = make_pptx(tmp_path, ["Compound interest"], name="Week Deck.pptx")
    extract_pptx(deck, tmp_path / "unit")
    src = json.loads(UnitPaths(tmp_path / "unit").source.read_text(encoding="utf-8"))
    from tutor_any_lecture import __version__

    assert src["kind"] == "slides-only" and src["acquisition"] == "slides" and src["title"] == "Week Deck"
    assert src["tool_versions"] == {"tutor-any-lecture": __version__}
    assert src["inputs_sha256"] == {"Week Deck.pptx": sha256_file(deck)}


# ---- hidden slides --------------------------------------------------------------


def test_hidden_slides_are_named(tmp_path, capsys):
    texts = ["Compound interest", "Discounting", "Annuities", "Perpetuities", "Summary"]
    deck = make_pptx(tmp_path, texts, show={2: "0", 3: "1", 4: "false"})
    unit = tmp_path / "unit"
    assert main(["slides", "--pptx", str(deck), "--unit", str(unit)]) == 0
    captured = capsys.readouterr()
    printed = json.loads(captured.out)
    assert list(printed) == ["status", "pages", "labelled", "notes", "hidden", "unread", "path"]
    assert printed["hidden"] == [2, 4] and captured.err == ""
    stored = json.loads(UnitPaths(unit).pages.read_text(encoding="utf-8"))
    assert [entry.get("hidden", "absent") for entry in stored] == ["absent", True, "absent", True, "absent"]
    assert [entry["n"] for entry in stored] == [1, 2, 3, 4, 5]
    assert [entry["text"] for entry in stored] == texts
    assert load_pages(unit) == extract_pptx(deck, unit)


def test_pages_json_hidden_is_true_false_or_null(tmp_path):
    path = UnitPaths(tmp_path).pages
    path.parent.mkdir(parents=True)

    def load(value):
        entry = {"n": 1, "label": None, "text": "Summary", "hidden": value}
        path.write_text(json.dumps([entry]) + "\n", encoding="utf-8", newline="\n")
        [page] = load_pages(tmp_path)
        return page.hidden

    assert [load(value) for value in (True, False, None)] == [True, None, None]
    with pytest.raises(ValueError) as caught:
        load("yes")
    assert str(caught.value) == "pages.json: entry 0: hidden must be true, false or null, got 'yes'"


# ---- slides --pptx on the command line ------------------------------------------


def test_cli_slides_pptx(tmp_path, capsys):
    folder = tmp_path / "课程 资料"
    deck = make_pptx(folder, ["Compound interest", "Discounting", "Summary"], name="Lecture Deck.PPTX",
                     notes={2: "Ask the class"})
    unit = folder / "第1周"
    assert main(["slides", "--pptx", str(deck), "--unit", str(unit)]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {
        "status": "ok", "pages": 3, "labelled": 0, "notes": 1, "hidden": [],
        "unread": {kind: {"count": 0, "pages": []} for kind in ("pictures", "charts", "objects")},
        "path": str(UnitPaths(unit).pages),
    }
    assert captured.err == ""
    src = json.loads(UnitPaths(unit).source.read_text(encoding="utf-8"))
    assert src["kind"] == "slides-only" and src["title"] == "Lecture Deck"
    assert src["inputs_sha256"] == {"Lecture Deck.PPTX": sha256_file(deck)}


def test_cli_slides_pptx_names_what_is_left_out(tmp_path, capsys):
    trees = ["Compound interest", picture("rId21") + picture("rId22"), "Summary", picture("rId41") + CHART]
    deck = make_pptx(tmp_path, trees, related={
        2: [image("rId21", "a.png"), image("rId22", "b.png")], 4: [image("rId41", "c.png")]})
    assert main(["slides", "--pptx", str(deck), "--unit", str(tmp_path / "unit")]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out)["unread"] == {
        "pictures": {"count": 3, "pages": [2, 4]},
        "charts": {"count": 1, "pages": [4]},
        "objects": {"count": 0, "pages": []},
    }
    assert captured.err == ""


def test_cli_slides_pptx_usage(tmp_path, capsys):
    deck = make_pptx(tmp_path, ["Compound interest"])
    pdf = make_pdf(tmp_path, ["Compound interest\n1/1"])
    unit, a, b = tmp_path / "unit", tmp_path / "A", tmp_path / "B"
    for argv in (
        ["slides"],
        ["slides", "--pptx", str(deck)],
        ["slides", "--pdf", str(pdf), "--pptx", str(deck), "--unit", str(unit)],
        ["slides", "--pptx", str(deck), "--unit", str(a), "suspects", "--unit", str(b)],
    ):
        assert main(argv) == 2, argv
        captured = capsys.readouterr()
        assert captured.err == cli._SLIDES_USAGE + "\n" and captured.out == ""
    assert not unit.exists() and not a.exists() and not b.exists()


@pytest.mark.parametrize("flag, name", [
    ("--pptx", "notes.docx"), ("--pdf", "deck.pptx"), ("--pptx", "slides.pdf"), ("--pdf", "deck.key"),
])
def test_cli_slides_names_what_it_reads(tmp_path, capsys, flag, name):
    path = tmp_path / name
    path.write_bytes(b"not read")
    unit = tmp_path / "unit"
    assert main(["slides", flag, str(path), "--unit", str(unit)]) == 1
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {"status": "error", "message": (
        f"{name} cannot be read with {flag}: slides reads a .pdf file with --pdf, a .pptx file with --pptx "
        "and .jpg, .jpeg or .png photos with --photos (save .ppt, .key and .odp decks as PDF first)"
    )}
    assert captured.err == ""
    assert not unit.exists()


def broken_not_a_zip(path):
    path.write_bytes(b"not a zip")


def broken_compound_file(path):
    path.write_bytes(bytes.fromhex("D0CF11E0A1B11AE1") + bytes(504))


def broken_no_presentation(path):
    office_zip(path.parent, path.name, {"[Content_Types].xml": "<Types/>"})


@pytest.mark.parametrize("build, message", [
    (broken_not_a_zip, "deck.pptx is not a readable .pptx file: it is not a zip archive"),
    (broken_compound_file, "deck.pptx is password-protected or an old .ppt file: "
                           "save it as a .pptx file without a password, then try again"),
    (broken_no_presentation, "deck.pptx is not a readable .pptx file: it has no ppt/presentation.xml"),
], ids=["not-a-zip", "compound-file", "no-presentation"])
def test_cli_broken_pptx_is_the_error_object(tmp_path, capsys, build, message):
    path = tmp_path / "deck.pptx"
    build(path)
    unit = tmp_path / "unit"
    assert main(["slides", "--pptx", str(path), "--unit", str(unit)]) == 1
    captured = capsys.readouterr()
    lines = captured.out.splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0]) == {"status": "error", "message": message}
    assert captured.err == ""
    assert not unit.exists()
    path.unlink()
    assert not path.exists()


# ---- the documents send decks to slides --pptx ------------------------------------


ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = ROOT / "skills" / "tutor-any-lecture"


def doc(*parts):
    return (ROOT.joinpath(*parts)).read_text(encoding="utf-8")


def test_documents_send_pptx_decks_to_slides():
    command = "`tutor-any-lecture slides --pptx F --unit DIR`"
    skill = doc("skills", "tutor-any-lecture", "SKILL.md")
    assert command in skill and "then `slides`, then `acquire local`" in skill and "a PPTX deck" not in skill
    adapters = SKILL_DIR / "references" / "adapters"
    local = (adapters / "local.md").read_text(encoding="utf-8")
    moodle = (adapters / "moodle.md").read_text(encoding="utf-8")
    for text in (local, moodle):
        assert command in text
        assert "run an acquisition first` on stderr" not in text
        assert "an existing source.json gains the deck's digest" in text
        assert "never overwrites an existing source.json" not in text
        assert "an existing source.json is left alone" not in text
    for name in ("url.md", "import.md"):
        assert "--pptx F" in (adapters / name).read_text(encoding="utf-8"), name
    gate = (SKILL_DIR / "references" / "gate.md").read_text(encoding="utf-8")
    commands = (SKILL_DIR / "references" / "commands.md").read_text(encoding="utf-8")
    for text in (
        (SKILL_DIR / "references" / "output-targets" / "markdown.md").read_text(encoding="utf-8"),
        gate,
        commands,
        (adapters / "TEMPLATE.md").read_text(encoding="utf-8"),
    ):
        assert "`slides --pptx`" in text
    assert "Speaker notes" in gate and "never put them in quotation marks" in gate
    readme = doc("README.md")
    assert "PowerPoint (.pptx)" in readme and "A PPTX deck or photos of slides must be exported to PDF first" not in readme
    readme_zh = doc("README.zh-CN.md")
    assert "PowerPoint(.pptx)" in readme_zh and "PPTX 课件或课件照片要先导出成 PDF" not in readme_zh
    changelog = doc("CHANGELOG.md")
    newest = changelog.split("\n## ")[1]
    assert "PowerPoint" in newest


def test_documents_say_how_equations_are_read():
    references = SKILL_DIR / "references"
    gate = (references / "gate.md").read_text(encoding="utf-8")
    assert "**Equations on slides.**" in gate and "the words around it decide" in gate
    assert "an equation with its `$` signs" in (references / "writing.md").read_text(encoding="utf-8")
    local = (references / "adapters" / "local.md").read_text(encoding="utf-8")
    assert "equations as LaTeX" in local and "`formulas` in pages.json" in local
    assert (
        "and `formulas` in pages.json counts the equations. A power typed as raised text stands as `10^{6}`; "
        "write it as a formula in the note.") in local
    markdown = (references / "output-targets" / "markdown.md").read_text(encoding="utf-8")
    assert "equations as LaTeX" in markdown
    assert "its equations come out as LaTeX" in doc("CHANGELOG.md").split("\n## ")[1]


def test_documents_say_what_a_deck_leaves_out():
    references = SKILL_DIR / "references"
    skill = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    local = (references / "adapters" / "local.md").read_text(encoding="utf-8")
    moodle = (references / "adapters" / "moodle.md").read_text(encoding="utf-8")
    commands = (references / "commands.md").read_text(encoding="utf-8")
    for text in (skill, local, moodle, commands):
        assert "`unread`" in text or '"unread"' in text
    assert "ask the learner for a PDF export" in skill
    for words in ("SmartArt", "is not counted", "Keep pages.json as the deck gave it"):
        assert words in local, words
    for words in (
        '`"hidden": […]`',
        "`hidden` lists the slides, by `n`, that a slide show leaves out: they were probably not shown, so list "
        "them as not covered unless the recording speaks of them.",
        "look at the page there if you can view images; find it by its title, because an export can leave hidden "
        "slides out.",
    ):
        assert words in local, words
    [printed] = [line for line in commands.splitlines() if line.startswith("**Commands that write a file**")]
    assert "`slides --pptx` also with `hidden`" in printed
    markdown = (references / "output-targets" / "markdown.md").read_text(encoding="utf-8")
    assert "the text leaves out" in markdown
