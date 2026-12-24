"""``handout render``: its order, what it refuses and the PDF it writes. No test here uses the network."""
import ctypes
import hashlib
import html
import json
import logging
import re
import shutil
import socket
import time
import urllib.parse
import urllib.request
from contextlib import closing
from pathlib import Path

import pytest

from conftest import needs_to_draw
from tutor_any_lecture import handout_page, handout_render, headless, render_assets, sheet
from tutor_any_lecture.cli import main
from tutor_any_lecture.conceptmap import load_map
from tutor_any_lecture.config import config_dir
from tutor_any_lecture.handout import read_handout
from tutor_any_lecture.selftest import run_selftest
from tutor_any_lecture.slides import Page, write_pages
from tutor_any_lecture.unit import UnitPaths

# ---- the page of the second pass (K1) ---------------------------------------------------


def test_a_static_page_has_no_script_and_no_report():
    dom = """<!DOCTYPE html>
<html><head><script type="application/json" id="handout-config">{"a": "<b>"}</script></head><body>
<p id="kept">图</p><pre>&lt;script&gt;x = 1&lt;/script&gt;</pre><script>
let a = "<p>";
</script><SCRIPT src="a.js"></SCRIPT>
<div id="status">done pages=1 problems=0</div>
<pre id="report">{"problems": [],
"warnings": []}</pre><p id="end">end</p></body></html>
"""
    page = headless.static_page(dom, drop=("status", "report"))
    assert page.startswith("<!DOCTYPE html>\n<html>") and page.count("<!DOCTYPE") == 1
    assert "<script" not in page.lower() and "let a" not in page and '"a"' not in page
    assert 'id="status"' not in page and "done pages" not in page
    assert 'id="report"' not in page and "problems" not in page
    assert '<p id="kept">图</p><pre>&lt;script&gt;x = 1&lt;/script&gt;</pre>' in page
    assert '<p id="end">end</p></body></html>' in page
    kept = headless.static_page(dom.removeprefix("<!DOCTYPE html>\n"))
    assert kept.startswith("<!DOCTYPE html>\n<html>") and 'id="status"' in kept and 'id="report"' in kept


def test_a_static_page_keeps_an_empty_first_line_of_code():
    page = headless.static_page('<html><body><pre class="c">\n\nx = 1\n</pre><pre>y</pre></body></html>')
    assert '<pre class="c">\n\n\nx = 1\n</pre><pre>y</pre>' in page  # a parser drops the first of the three


def test_a_file_is_replaced_in_one_step(tmp_path, monkeypatch):
    source, target = tmp_path / "out.pdf", tmp_path / "handout.pdf"
    source.write_bytes(b"new")
    target.write_bytes(b"old")
    headless.replace_file(source, target)
    assert target.read_bytes() == source.read_bytes() == b"new"

    def held(src, dst):
        assert Path(src).name == "handout.pdf.part"
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(headless.os, "replace", held)
    source.write_bytes(b"newer")
    with pytest.raises(PermissionError):
        headless.replace_file(source, target)
    assert target.read_bytes() == b"new"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["handout.pdf", "out.pdf"]


# ---- the command with the browser passes replaced (R1 to R5) ----------------------------

CLEAN = """@label Lecture 1
# Growth (slides 1-3)

## Interest (slide 1)

::: definition Interest
It is paid on the balance.
:::
"""
LONG_NOTE = f"> {' '.join(['word'] * 35)}\n"  # line 9: one warning of the check "limits"
LIMITS = "WARN limits\n  line 9: this side note has 35 words; 34 is the limit\n"
NO_BROWSER = ("handout render: no Chromium-family browser found; install Chrome, Chromium or Edge, "
              "or set CHROME_PATH to the browser executable\n")


def write_handout(unit, text):
    unit.mkdir(parents=True, exist_ok=True)
    UnitPaths(unit).handout.write_text(text, encoding="utf-8", newline="\n")
    if not UnitPaths(unit).pages.exists():  # the slides that the handouts here cite
        write_pages(UnitPaths(unit).pages, [Page(n, None, f"Slide {n}") for n in range(1, 10)])
    return unit


def file_of(uri):
    return Path(urllib.request.url2pathname(urllib.parse.urlsplit(uri).path))


def write_pdf(path, pages):
    import pypdfium2

    pdf = pypdfium2.PdfDocument.new()
    for _ in range(pages):
        pdf.new_page(842, 595)
    pdf.save(path)
    pdf.close()


class Passes:
    """A stand-in for ``headless.load_page``: the first pass gives a page and its report, the second writes a PDF."""

    def __init__(self):
        self.problems, self.warnings = [], []  # of the report: (line, text)
        self.pages = 2
        self.pdf = 2  # the pages of the PDF, or the bytes to write in its place, or None for no file
        self.calls = []  # (the file's name, its text, the pass's flags, the timeout)
        self.asked = []  # the names of the assets asked for

    def dom(self):
        report = {"problems": [{"line": line, "text": text} for line, text in self.problems],
                  "warnings": [{"line": line, "text": text} for line, text in self.warnings],
                  "pages": [{"page": n, "title": "A"} for n in range(1, self.pages + 1)], "maps": []}
        return (f'<!DOCTYPE html>\n<html><body><section class="page" id="p1">measured 图</section><script>x</script>'
                f'<div id="status">done pages={self.pages} problems={len(self.problems)}</div>'
                f'<pre id="report">{html.escape(json.dumps(report), quote=False)}</pre></body></html>')

    def __call__(self, browser, uri, extra, timeout):
        page = file_of(uri)
        self.calls.append((page.name, page.read_text(encoding="utf-8"), list(extra), timeout))
        self.work = page.parent
        if "--dump-dom" in extra:
            return self.dom()
        out = Path(next(arg for arg in extra if arg.startswith("--print-to-pdf=")).split("=", 1)[1])
        if isinstance(self.pdf, bytes):
            out.write_bytes(self.pdf)
        elif self.pdf is not None:
            write_pdf(out, self.pdf)
        return ""


@pytest.fixture
def unit(tmp_path):
    return write_handout(tmp_path / "课程 资料" / "第1周", CLEAN)


@pytest.fixture
def chrome_path(tmp_path, monkeypatch):
    path = tmp_path / "chrome"
    path.write_bytes(b"")
    monkeypatch.setenv("CHROME_PATH", str(path))
    return path


@pytest.fixture
def passes(chrome_path, tmp_cfg, monkeypatch):
    fake = Passes()

    def ensure(names):
        fake.asked += names
        return [tmp_cfg / name for name in names]

    monkeypatch.setattr(headless, "load_page", fake)
    monkeypatch.setattr(render_assets, "ensure", ensure)
    monkeypatch.setattr(render_assets, "is_cached", lambda asset: True)
    return fake


def render(unit, *extra):
    return main(["handout", "render", "--unit", str(unit), *extra])


def pdfs(unit):
    return sorted(path.name for path in unit.iterdir() if ".pdf" in path.name)


def test_render_keeps_an_existing_pdf(unit, passes, capsys):
    target = unit / "handout.pdf"
    target.write_bytes(b"written on")
    refusal = f"{target} already exists; rerun with --force to replace it\n"
    assert render(unit) == 3
    captured = capsys.readouterr()
    assert (captured.out, captured.err) == ("", refusal)
    text = UnitPaths(unit).handout
    text.unlink()
    assert render(unit) == 3
    assert capsys.readouterr().err == refusal
    assert target.read_bytes() == b"written on"
    assert passes.calls == [] and passes.asked == []
    write_handout(unit, CLEAN)
    assert render(unit, "--force") == 0
    assert target.read_bytes().startswith(b"%PDF-") and pdfs(unit) == ["handout.pdf"]


def test_a_missing_handout_is_the_line_of_validate(unit, passes, capsys):
    UnitPaths(unit).handout.unlink()
    assert render(unit) == 1
    line = capsys.readouterr().err
    assert line == f"handout.md: not found in {unit}\n"
    assert main(["handout", "validate", "--unit", str(unit)]) == 1
    assert capsys.readouterr().err == line
    assert passes.calls == [] and passes.asked == []


def test_an_invalid_handout_starts_no_browser(unit, passes, capsys):
    write_handout(unit, CLEAN + LONG_NOTE + "stray text\n")
    assert render(unit) == 1
    captured = capsys.readouterr()
    lines = captured.err.splitlines()
    assert captured.out == ""
    assert lines[0] == "FAIL markup" and lines[1].startswith("  line 10: ")
    assert captured.err.endswith(LIMITS) and "PASS" not in captured.err
    assert passes.calls == [] and passes.asked == [] and pdfs(unit) == []


def test_no_browser_exits_3(unit, passes, monkeypatch, capsys):
    monkeypatch.setattr(headless, "find_browser", lambda: None)
    assert render(unit) == 3
    captured = capsys.readouterr()
    assert (captured.out, captured.err) == ("", NO_BROWSER)
    write_handout(unit, CLEAN + LONG_NOTE)
    assert render(unit) == 3
    assert capsys.readouterr().err == LIMITS + NO_BROWSER
    assert passes.calls == [] and passes.asked == [] and pdfs(unit) == []


def test_render_offline_without_cached_fonts_exits_3(unit, chrome_path, tmp_cfg, monkeypatch, capsys):
    def offline(*args, **kwargs):
        raise OSError("offline")

    monkeypatch.setattr(socket, "create_connection", offline)
    monkeypatch.setattr(socket, "getaddrinfo", offline)
    write_handout(unit, CLEAN + LONG_NOTE)
    assert render(unit) == 3
    captured = capsys.readouterr()
    assert captured.out == ""
    fetching, *warned, last = captured.err.splitlines()
    assert fetching.startswith("handout render: fetching 28 files, ")
    assert warned == LIMITS.splitlines()
    assert last.startswith("handout render: katex-0.16.22/katex.min.js is not cached")
    assert pdfs(unit) == []


def test_the_theme_comes_from_the_flag_then_the_profile(unit, passes, capsys):
    profile = config_dir() / "profile.yaml"
    for written, extra, theme in ((None, [], "ink"), ("pens", [], "pens"), ("pens", ["--theme", "ink"], "ink")):
        if written:
            profile.parent.mkdir(parents=True, exist_ok=True)
            profile.write_text(f"handout_theme: {written}\n", encoding="utf-8", newline="\n")
        passes.calls.clear()
        assert render(unit, "--force", *extra) == 0
        assert json.loads(capsys.readouterr().out)["theme"] == theme
        assert f'<body class="theme-{theme}">' in passes.calls[0][1]
    with pytest.raises(SystemExit) as stopped:
        render(unit, "--force", "--theme", "blue")
    assert stopped.value.code == 2


def test_a_pdf_that_cannot_be_replaced_is_one_line(unit, passes, monkeypatch, capsys):
    target = unit / "handout.pdf"
    target.write_bytes(b"written on")

    def held(src, dst):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(headless.os, "replace", held)
    line = f"handout render: could not write {target}: Permission denied\n"
    assert render(unit, "--force") == 1
    captured = capsys.readouterr()
    assert (captured.out, captured.err) == ("", line)
    write_handout(unit, CLEAN + LONG_NOTE)
    assert render(unit, "--force") == 1
    assert capsys.readouterr().err == LIMITS + line
    assert target.read_bytes() == b"written on" and pdfs(unit) == ["handout.pdf"]


@pytest.mark.parametrize("failing", ["--dump-dom", "--no-pdf-header-footer"])
def test_a_failed_browser_is_one_line(unit, passes, monkeypatch, capsys, failing):
    def load_page(browser, uri, extra, timeout):
        if failing in extra:
            raise headless.HeadlessFailed("the browser exited with 1")
        return passes(browser, uri, extra, timeout)

    monkeypatch.setattr(headless, "load_page", load_page)
    (unit / "handout.pdf").write_bytes(b"written on")
    write_handout(unit, CLEAN + LONG_NOTE)
    assert render(unit, "--force") == 1
    captured = capsys.readouterr()
    assert (captured.out, captured.err) == ("", LIMITS + "handout render: the browser exited with 1\n")
    assert (unit / "handout.pdf").read_bytes() == b"written on" and pdfs(unit) == ["handout.pdf"]


@pytest.fixture
def small_assets(chrome_path, tmp_cfg, monkeypatch):
    """Every pinned file is a few bytes that a stand-in for ``download`` gives; returns the addresses it was asked for."""
    body = b"a font"
    manifest = [render_assets.Asset(asset.name, asset.file, asset.url, hashlib.sha256(body).hexdigest(), asset.licence,
                                    asset.project) for asset in render_assets.load_manifest()]
    asked = []

    def download(url):
        asked.append(url)
        return body

    monkeypatch.setattr(headless, "load_page", Passes())
    monkeypatch.setattr(render_assets, "load_manifest", lambda: manifest)
    monkeypatch.setattr(render_assets, "download", download)
    return asked


@pytest.mark.parametrize("first, line", [
    ("", "handout render: fetching 28 files, about 1 MB, once; after that a render works offline\n"),
    ("@lang zh\n", "handout render: fetching 32 files, about 6 MB, once; after that a render works offline\n"),
], ids=["en", "zh"])
def test_the_first_render_says_what_it_fetches(unit, small_assets, capsys, first, line):
    write_handout(unit, first + CLEAN)
    assert render(unit, "--force") == 0
    assert capsys.readouterr().err == line
    asked = len(small_assets)
    assert render(unit, "--force") == 0
    assert capsys.readouterr().err == "" and len(small_assets) == asked
    write_handout(unit, first + CLEAN + ">> not 5\n")
    assert render(unit, "--force") == 0
    assert capsys.readouterr().err.startswith("handout render: fetching 1 file, about 1 MB, once; ")


def test_an_english_render_fetches_no_chinese_font(unit, small_assets, passes):
    assert render(unit) == 0
    assert len(passes.asked) == 28 and not any("SC" in name for name in passes.asked)


def test_a_problem_after_measuring_means_no_pdf(unit, passes, capsys):
    write_handout(unit, CLEAN + LONG_NOTE)
    passes.problems = [(9, "too long"), (4, "too tall"), (0, "too  wide\nfor all"), (4, "too tall")]
    expected = "FAIL layout\n  too wide for all\n  line 4: too tall\n  line 9: too long\n" + LIMITS
    assert render(unit) == 1
    captured = capsys.readouterr()
    assert (captured.out, captured.err) == ("", expected)
    assert len(passes.calls) == 1 and pdfs(unit) == [] and not passes.work.exists()
    (unit / "handout.pdf").write_bytes(b"written on")
    assert render(unit, "--force") == 1
    captured = capsys.readouterr()
    assert (captured.out, captured.err) == ("", expected)
    assert (unit / "handout.pdf").read_bytes() == b"written on" and pdfs(unit) == ["handout.pdf"]


NO_WORDS = "the words the tool adds are in English: there are none for 'sv' yet\n"


@pytest.mark.parametrize("tag, line", [("sv", NO_WORDS), ("sv-FI", NO_WORDS.replace("sv", "sv-FI")), ("es", ""), ("zh-Hant", "")])
def test_a_language_without_words_is_said(unit, passes, capsys, tag, line):
    write_handout(unit, f"@lang {tag}\n{CLEAN}")
    assert render(unit) == 0
    captured = capsys.readouterr()
    assert captured.err == line
    assert json.loads(captured.out)["warnings"] == 0


def test_an_invalid_handout_says_nothing_of_its_words(unit, passes, capsys):
    write_handout(unit, f"@lang sv\n{CLEAN}text\n")
    assert render(unit) == 1
    assert "the words the tool adds" not in capsys.readouterr().err


def test_warnings_do_not_stop_the_render(unit, passes, capsys):
    write_handout(unit, CLEAN + LONG_NOTE)
    assert render(unit) == 0
    captured = capsys.readouterr()
    assert captured.err == LIMITS
    assert json.loads(captured.out)["warnings"] == 1 and pdfs(unit) == ["handout.pdf"]


def test_warnings_of_the_report_follow_those_of_the_checks(unit, passes, capsys):
    write_handout(unit, CLEAN + LONG_NOTE)
    passes.warnings = [(6, "narrow"), (4, "empty"), (6, "narrow")]
    assert render(unit) == 0
    captured = capsys.readouterr()
    assert captured.err == LIMITS + "WARN layout\n  line 4: empty\n  line 6: narrow\n"
    assert json.loads(captured.out)["warnings"] == 3


def test_the_second_pass_prints_the_first_ones_page(unit, passes):
    assert render(unit) == 0
    first, second = passes.calls
    assert first[0] == "page.html" and first[2] == ["--dump-dom"]
    name, text, extra, _ = second
    assert name == "print.html" and text.startswith("<!DOCTYPE html>\n<html>")
    assert '<section class="page" id="p1">measured 图</section>' in text
    assert "<script" not in text and 'id="report"' not in text and 'id="status"' not in text
    assert extra[:3] == ["--no-pdf-header-footer", "--print-to-pdf-no-header", "--generate-pdf-document-outline"]
    assert len(extra) == 4 and extra[3].startswith("--print-to-pdf=")
    assert [call[3] for call in passes.calls] == [120, 120]
    assert not passes.work.exists()


@pytest.mark.parametrize("pdf, line", [
    (None, "handout render: the browser wrote no PDF\n"),
    (b"%PDF-1.4 broken", "handout render: the browser wrote no PDF\n"),
    (1, "handout render: the PDF has 1 pages, expected 2\n"),
], ids=["no file", "broken", "short"])
def test_a_missing_or_short_pdf_is_an_error(unit, passes, capsys, pdf, line):
    passes.pdf = pdf
    assert render(unit) == 1
    captured = capsys.readouterr()
    assert (captured.out, captured.err) == ("", line)
    assert pdfs(unit) == []
    (unit / "handout.pdf").write_bytes(b"written on")
    assert render(unit, "--force") == 1
    assert (unit / "handout.pdf").read_bytes() == b"written on" and pdfs(unit) == ["handout.pdf"]


def test_render_prints_one_json_line(unit, passes, capsys):
    passes.pages = passes.pdf = 3
    assert render(unit) == 0
    captured = capsys.readouterr()
    assert captured.err == "" and len(captured.out.splitlines()) == 1
    target = unit / "handout.pdf"
    assert target.is_absolute() and target.is_file()
    assert json.loads(captured.out) == {"path": str(target), "pages": 3, "theme": "ink", "warnings": 0}


# ---- characters that no pinned font holds (G1) ------------------------------------------


def test_a_character_of_a_figure_is_warned_of_once(unit, passes, monkeypatch, capsys):
    (unit / "f.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="9mm" height="9mm" viewBox="0 0 9 9">'
                                '<text>☃</text></svg>', encoding="utf-8", newline="\n")
    write_handout(unit, CLEAN + "![](f.svg)\n")
    monkeypatch.setattr(handout_render, "_printed_characters", lambda pdf: [("☃", "SomeSystemFont")])
    assert render(unit) == 0
    captured = capsys.readouterr()
    assert captured.err.count("☃") == 1 and "WARN characters" in captured.err and "WARN fonts" not in captured.err
    assert json.loads(captured.out)["warnings"] == 1


def test_foreign_characters_are_named_once():
    text = "# T\n" * 11 + "$\\text{λ}$\n$λ$\n"
    chars = [("☃", "AAAAAA+Times-Roman"), ("λ", "BAAAAA+Times-Roman"), ("λ", "Times-Roman"), ("λ", "CAAAAA+Helvetica"),
             ("e", "DAAAAA+KaTeX_Main-Regular"), ("e", "EAAAAA+Literata-Regular"), ("用", "NotoSansSC-Regular"),
             (" ", "Times-Roman"), ("\u00a0", "Times-Roman"), ("\x00", "Times-Roman"), ("\u200b", "Times-Roman"),
             ("fi", "Times-Roman"), ("(cid:3)", "Times-Roman"), ("", "Times-Roman")]
    assert handout_render.foreign_characters(chars, text, set()) == (
        "these characters are in none of the handout's fonts, and a font of this computer prints them: "
        "'λ' (U+03BB, line 12), '☃' (U+2603)")
    assert handout_render.foreign_characters(chars, text, {"λ", "☃"}) is None
    assert handout_render.foreign_characters(chars, text, {"λ"}).endswith(" prints them: '☃' (U+2603)")
    pinned = ["KaTeX_AMS-Regular", "Literata-Italic", "InstrumentSans-SemiBold", "LibertinusSerif-Regular",
              "FiraSans-Regular", "FiraMono-Regular", "NanumPen", "NotoSansSC-Regular", "NotoSerifSCExtraLight-Regular"]
    for font in pinned:
        assert handout_render.foreign_characters([("☃", font), ("☃", f"ABCDEF+{font}")], text, set()) is None
    assert handout_render.foreign_characters([("☃", "MyLiterata")], text, set()) is not None


class Characters:
    """A stand-in for what ``pdfplumber.open`` gives: a PDF of one page with these characters."""

    def __init__(self, *characters):
        self.pages = [self]
        self.chars = [{"text": text, "fontname": "AAAAAA+Times-Roman"} for text in characters]

    def __enter__(self):
        return self

    def __exit__(self, *raised):
        pass

    def close(self):
        pass


def test_what_the_check_of_the_characters_says_is_not_said_again(unit, passes, monkeypatch, capsys):
    import pdfplumber

    six = "☀☁☂☃☄★"  # the check names five of them and counts the sixth
    write_handout(unit, CLEAN + f"!! note {six} and $\\text{{☎}}$\n")
    monkeypatch.setattr(pdfplumber, "open", lambda path: Characters(*six, "☎"))
    assert render(unit) == 0
    captured = capsys.readouterr()
    lines = captured.err.splitlines()
    assert lines[0] == "WARN characters" and lines[6] == "  and 1 more"
    assert lines[7:] == ["WARN fonts", "  these characters are in none of the handout's fonts, and a font of this "
                                       "computer prints them: '☎' (U+260E, line 9)"]
    assert json.loads(captured.out)["warnings"] == 7


def test_reading_back_never_stops_a_render(unit, passes, monkeypatch, capsys):
    import pdfplumber

    def broken(path):
        raise KeyError("Font")

    def odd(path):
        logging.getLogger("pdfminer.pdffont").warning("Could not get FontBBox")
        return Characters()

    monkeypatch.setattr(logging.getLogger(), "handlers", [])  # pytest's own would keep the line from stderr
    for reader in (broken, odd):
        monkeypatch.setattr(pdfplumber, "open", reader)
        assert render(unit, "--force") == 0
        captured = capsys.readouterr()
        assert captured.err == "" and json.loads(captured.out)["warnings"] == 0
    logging.getLogger("pdfminer.pdffont").warning("heard again")
    assert capsys.readouterr().err == "heard again\n"


# ---- a real browser with a stub font, where one is installed (B1) -----------------------

SYSTEM_FONTS = ("/System/Library/Fonts/Supplemental/Arial.ttf", "C:/Windows/Fonts/arial.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans.ttf")
# Like KaTeX, it sets a formula as pieces in a .katex; the page then waits for the font KaTeX_Main.
KATEX_STUB = r"""window.katex = {render: (tex, el) => {
  el.innerHTML = '<span class="katex"><span class="katex-html"></span></span>';
  for (const piece of tex.split(/(?<=[+=])/)) {
    const base = el.querySelector(".katex-html").appendChild(document.createElement("span"));
    base.textContent = piece;
    base.style.display = "inline-block";
  }
}};
"""


@pytest.fixture
def real_browser(tmp_path, tmp_cfg, monkeypatch):
    """The installed browser, a stub KaTeX and one system font for every face, all of them "cached"."""
    needs_to_draw()
    font = next((path for path in SYSTEM_FONTS if Path(path).is_file()), None)
    if font is None:
        pytest.skip("none of the system fonts this test knows is installed")
    folder = tmp_path / "资 料"
    folder.mkdir()
    files = {sheet.KATEX_JS: folder / "katex.min.js", sheet.KATEX_CSS: folder / "katex.min.css"}
    files[sheet.KATEX_JS].write_text(KATEX_STUB, encoding="utf-8", newline="\n")
    shutil.copyfile(font, folder / "main.ttf")
    files[sheet.KATEX_CSS].write_text('@font-face { font-family: KaTeX_Main; src: url("main.ttf"); }\n', encoding="utf-8",
                                      newline="\n")
    for name in (sheet.RED_PEN, *handout_page.HANDOUT_FONTS):
        files[name] = folder / Path(name).name
        shutil.copyfile(font, files[name])
    monkeypatch.setattr(render_assets, "ensure", lambda names: [files.get(name, folder / name) for name in names])
    monkeypatch.setattr(render_assets, "is_cached", lambda asset: True)
    monkeypatch.setattr(handout_render, "PINNED_FONTS", (*handout_render.PINNED_FONTS, "Arial", "DejaVuSans"))


MAP = {"nodes": [{"id": "a", "label": "Set", "type": "definition", "order": 1},
                 {"id": "b", "label": "Union", "type": "definition", "order": 2}],
       "edges": [{"from": "a", "to": "b", "verb": "joins"}]}
MAPPED = """@label Lecture 1
# Growth (slides 1-9)

@map
a b

## The first page (slides 1-4)

::: definition Set {#a}
A *set* is a collection of things.
:::

## The second page (slides 5-9)

::: definition Union {#b}
It holds what is in one of them; see [the set](#a).
:::
"""


def page_links(doc, number):
    """The pages that the links of page ``number`` lead to, from the left to the right."""
    import pypdfium2.raw as raw

    page, found, position, link = doc[number], [], ctypes.c_int(0), raw.FPDF_LINK()
    while raw.FPDFLink_Enumerate(page.raw, ctypes.byref(position), ctypes.byref(link)):
        area = raw.FS_RECTF()
        assert raw.FPDFLink_GetAnnotRect(link, ctypes.byref(area))
        found.append((area.left, raw.FPDFDest_GetDestPageIndex(doc.raw, raw.FPDFLink_GetDest(doc.raw, link))))
    return [target for _, target in sorted(found)]


@pytest.mark.parametrize("theme", ["ink", "pens"])
def test_real_browser_prints_a_handout(unit, real_browser, capsys, theme):
    import pypdfium2

    write_handout(unit, MAPPED)
    UnitPaths(unit).map.write_text(json.dumps(MAP), encoding="utf-8", newline="\n")
    assert render(unit, "--theme", theme) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert json.loads(captured.out) == {"path": str(unit / "handout.pdf"), "pages": 3, "theme": theme, "warnings": 0}
    with closing(pypdfium2.PdfDocument(unit / "handout.pdf")) as doc:
        assert len(doc) == 3
        for size in map(doc.get_page_size, range(3)):
            assert [length / 72 * 25.4 for length in size] == pytest.approx([297, 210], abs=0.5)
        outline = [(entry.get_title(), entry.get_dest().get_index()) for entry in doc.get_toc()]
        assert outline == [("Growth", 0), ("The first page", 1), ("The second page", 2)]
        assert [page_links(doc, number) for number in range(3)] == [[1, 2], [], [1]]
        assert "A set is a collection of things." in doc[1].get_textpage().get_text_range()


def test_real_browser_refuses_an_overfull_page(unit, real_browser, capsys):
    blocks = "".join(f"::: definition Set {n}\nA *set* is a collection of things.\n:::\n" for n in range(14))
    write_handout(unit, f"@label Lecture 1\n# Growth (slides 1-9)\n\n## A page (slides 1-9)\n\n{blocks}")
    assert render(unit) == 1
    captured = capsys.readouterr()
    name, detail = captured.err.splitlines()
    assert captured.out == "" and name == "FAIL layout"
    assert detail.startswith("  line 4: ") and " too tall" in detail
    assert pdfs(unit) == []


def measured(unit, theme):
    """The first pass over the handout of ``unit``, without the PDF."""
    paths = UnitPaths(unit)
    doc, problems = read_handout(paths.handout.read_text(encoding="utf-8"))
    assert problems == []
    page = handout_render._build(doc, load_map(paths.map) if paths.map.exists() else None, unit, theme)
    return handout_render.measure(headless.find_browser(), page, unit, 60)


def probed(unit, theme, script):
    """The words of the text that the JavaScript function body ``script`` returns on the finished page."""
    script = f"""<script>document.fonts.ready.then(() => {{
        document.body.dataset.probe = (() => {{ {script} }})(); }});</script></body>"""
    file = unit / "probe.html"
    file.write_text(headless.static_page(measured(unit, theme).dom).replace("</body>", script),
                    encoding="utf-8", newline="\n")
    dom = headless.load_page(headless.find_browser(), file.as_uri(), ["--dump-dom"], 60)
    return re.search(r'data-probe="([^"]*)"', dom)[1].split()


@pytest.mark.parametrize("theme", ["ink", "pens"])
def test_a_red_note_is_level_in_chinese(unit, real_browser, theme):
    write_handout(unit, "@lang zh\n" + CLEAN + ">> 8:12 应为 9\n")
    found = probed(unit, theme, """const note = document.querySelector(".s .penote");
        return [getComputedStyle(note).fontSize, note.getBoundingClientRect().height].join(" ");""")
    size, height = (float(px.removesuffix("px")) * 72 / 96 for px in found)
    assert size == pytest.approx(10.56, abs=0.01)
    assert height == pytest.approx(10.56 * 1.449, abs=0.1)  # one line


ARABIC = """@lang ar
@label المحاضرة 6
# المقاومة (slides 1-3)

## المقاومة ثم الفيروس (slide 1)

::: definition خلية
DNA هو الحامل $x+y$ للجين.
:::
> ملاحظة DNA أخيرا
"""


@pytest.mark.parametrize("tag, turned", [("ar", True), ("he-IL", True), ("en", False)])
def test_a_language_from_right_to_left_starts_at_the_right(unit, real_browser, tag, turned):
    write_handout(unit, ARABIC.replace("@lang ar", f"@lang {tag}"))
    order = probed(unit, "ink", """const at = (el, from, to) => {
            const r = document.createRange(); r.setStart(el, from); r.setEnd(el, to); return r.getBoundingClientRect(); };
        return [...document.querySelectorAll(".blk p, .s p")].map((p) => {
            const end = p.lastChild.length;
            return at(p.firstChild, 0, 3).left > at(p.lastChild, end - 5, end).left; }).join(" ")
            + " " + getComputedStyle(document.querySelector(".blk p .math").parentElement).direction;""")
    assert order == [str(turned).lower()] * 2 + ["rtl" if turned else "ltr"]


@pytest.mark.parametrize("line, selector, length", [
    ("نص $x+y=z$ نهاية", ".math", 5), ("نص (slide 1, 3:06–3:54) نهاية", ".ref", 18),
    ("```c\nf(x) = 1;\n```", ".code pre", 7), ("![](f.svg)", "svg.fig text", 7)],
    ids=["formula", "citation", "code", "figure"])
def test_what_never_turns_reads_from_left_to_right_in_arabic(unit, real_browser, line, selector, length):
    (unit / "f.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="40mm" height="9mm" viewBox="0 0 40 9" '
                                'font-size="4"><text x="9" y="5">f(x) = 1;</text></svg>', encoding="utf-8", newline="\n")
    write_handout(unit, ARABIC.replace("DNA هو الحامل $x+y$ للجين.", line))
    lefts = [float(left) for left in probed(unit, "ink", f"""const lefts = [], r = document.createRange();
        const walk = document.createTreeWalker(document.querySelector("{selector}"), NodeFilter.SHOW_TEXT);
        for (let t = walk.nextNode(); t; t = walk.nextNode()) for (let i = 0; i < t.length; i++) {{
            r.setStart(t, i); r.setEnd(t, i + 1);
            if (r.toString().trim()) lefts.push(t.parentElement.getStartPositionOfChar
                ? t.parentElement.getStartPositionOfChar(i).x : r.getBoundingClientRect().left); }}
        return lefts.join(" ");""")]
    assert len(lefts) == length and lefts == sorted(lefts)


def test_a_word_too_wide_for_its_node_is_named_in_arabic_too(unit, real_browser):
    m = {**MAP, "nodes": [{**MAP["nodes"][0], "label": "W" * 60}, MAP["nodes"][1]]}
    UnitPaths(unit).map.write_text(json.dumps(m), encoding="utf-8", newline="\n")
    told = {}
    for tag in ("en", "ar"):
        write_handout(unit, f"@lang {tag}\n{MAPPED}")
        told[tag] = [text for _, text in measured(unit, "ink").problems if text.startswith("node a: its label is ")]
    assert len(told["en"]) == 1 and told["ar"] == told["en"]


TURNED_MAP = """@lang {}
# T (slides 1-9)
@map
a b
c .
## P (slide 1)
::: definition A {{#a}}
x
:::
::: theorem Claim 1 | B {{#b}}
x
:::
::: example Claim 1 | C {{#c}}
x
---
y
:::
"""


@pytest.mark.parametrize("theme", ["ink", "pens"])
@pytest.mark.parametrize("name", ["القانون 1", "Claim 1"])
def test_the_top_line_of_a_node_keeps_its_gaps_in_arabic(unit, real_browser, name, theme):
    """Between the number and the name, and before what an example is one of; in the key node both ends keep their places."""
    nodes = [{"id": name, "label": name * 9, "type": kind, "order": n}
             for n, (name, kind) in enumerate((("a", "definition"), ("b", "theorem"), ("c", "example")), 1)]
    m = {"nodes": [{**nodes[0], "key": True}, *nodes[1:]],
         "edges": [{"from": "a", "to": "b", "verb": "x"}, {"from": "a", "to": "c", "verb": "y"}]}
    UnitPaths(unit).map.write_text(json.dumps(m), encoding="utf-8", newline="\n")
    gaps = {}
    for tag in ("en", "ar"):
        write_handout(unit, TURNED_MAP.format(tag).replace("Claim 1", name))
        gaps[tag] = [float(gap) for gap in probed(unit, theme, """
            const box = (selector) => document.querySelector(selector).getBoundingClientRect();
            const apart = (a, b) => Math.max(b.left - a.right, a.left - b.right);
            const rtl = getComputedStyle(document.querySelector(".node")).direction === "rtl";
            const inside = (a, node, start) => (start === rtl ? node.right - a.right : a.left - node.left);
            const [key, b, c] = ["a", "b", "c"].map((id) => `[data-id="${id}"]`);
            return [apart(box(`${b} .no`), box(`${b} .ty`)), apart(box(`${c} .ty`), box(`${c} .of`)),
                    inside(box(`${key} .no`), box(key), true), inside(box(`${key} .pg`), box(key), false)].join(" ");""")]
    assert min(gaps["en"]) > 3
    assert gaps["ar"] == pytest.approx(gaps["en"], abs=0.5)


@pytest.mark.parametrize("opening", ["definition خلية", "proof"])
def test_an_element_at_the_right_stands_there_in_arabic_too(unit, real_browser, opening):
    """The columns of the block keep their places, and the text in both of them turns."""
    table = "| ألف | باء |\n|:--|:--|\n| واحد | اثنان |\n{right}"
    write_handout(unit, ARABIC.replace("definition خلية", opening).replace("للجين.\n", f"للجين.\n{table}\n"))
    assert probed(unit, "ink", """const box = (selector) => document.querySelector(selector).getBoundingClientRect();
        return [box(".rt").left > box(".bl").right, box(".rt th").left > box(".rt th + th").left,
                getComputedStyle(document.querySelector(".bl p")).direction].join(" ");""") == ["true", "true", "rtl"]


def test_the_square_of_an_arabic_proof_keeps_its_gap(unit, real_browser):
    """The last word ends a little further left in each proof, so that it meets the square everywhere."""
    lasts = ["نص " * 57 + "كل", *("نص " * words + "ا" * letters for words in range(20, 34) for letters in range(1, 9))]
    write_handout(unit, ARABIC + "".join(f"::: proof\n{last}\n:::\n" for last in lasts))
    found = probed(unit, "ink", """return [...document.querySelectorAll(".qed")].map((square) => {
        const q = square.getBoundingClientRect(), r = document.createRange();
        r.selectNodeContents(square.previousElementSibling);
        const beside = [...r.getClientRects()].filter((box) => box.bottom > q.top && box.top < q.bottom);
        return Math.min(999, ...beside.map((box) => (box.left - q.right) * 25.4 / 96)); }).join(" ");""")
    gaps = [float(gap) for gap in found]
    assert len(gaps) == 113 and min(gaps) >= 0.99
    assert 999 in gaps and any(gap < 8 for gap in gaps)  # some squares moved below, some stand beside a word near them


def test_the_words_of_a_proof_and_of_a_correction_keep_their_gaps_in_arabic(unit, real_browser):
    """Also beside Latin letters, with which they would else be one run from left to right."""
    block = "::: proof\nDNA نص\n:::\n::: example القانون 1 | عنوان\nنص\n---\nDNA نص RNA ~~RNA~~{{DNA}}\n:::\n>> 8:12 نص\n"
    gaps = {}
    for tag in ("en", "ar"):
        write_handout(unit, ARABIC.replace("@lang ar", f"@lang {tag}") + block)
        gaps[tag] = [float(gap) for gap in probed(unit, "ink", """
            const apart = (a, b) => Math.max(b.left - a.right, a.left - b.right);
            const word = (kind) => { const r = document.createRange(), text = kind.nextSibling;   // the letters "DNA"
                r.setStart(text, 0); r.setEnd(text, 3); return apart(kind.getBoundingClientRect(), r.getBoundingClientRect()); };
            const [wrong, pen] = document.querySelector(".fix").children;
            return [word(document.querySelector(".proof .kind")), word(document.querySelector(".sol .kind")),
                    apart(wrong.getBoundingClientRect(), pen.getBoundingClientRect())].join(" ");""")]
    assert min(gaps["en"]) > 2.5
    assert gaps["ar"] == pytest.approx(gaps["en"], abs=0.5)


def test_a_formula_between_two_steps_does_not_start_the_count_again(unit, real_browser, capsys):
    import pypdfium2

    steps = "1. First.\n1. Second.\n$$x=y$$\n1. Third.\n  1. Fourth.\nSome words.\n1. Fifth.\n"
    block = "::: algorithm Count\n" + steps + ":::\n"
    write_handout(unit, CLEAN + block + block)  # a second block starts at 1
    assert render(unit) == 0
    with closing(pypdfium2.PdfDocument(unit / "handout.pdf")) as doc:
        text = doc[0].get_textpage().get_text_range()
    assert re.findall(r"(\d)\s+(First|Second|Third|Fourth|Fifth)", text) == [
        ("1", "First"), ("2", "Second"), ("3", "Third"), ("4", "Fourth"), ("5", "Fifth")] * 2


def test_the_source_line_message_names_its_line(unit, real_browser):
    source = f"({', '.join(f'slide {n}' for n in range(1, 100, 2))})"
    UnitPaths(unit).map.write_text(json.dumps(MAP), encoding="utf-8", newline="\n")
    text = MAPPED.replace("@map\n", "@map | The map\n")  # the map page's title is line 4, the source is on line 2
    for written, line in (("(slides 1-9)", 2), ("(slides 5-9)", 13)):
        write_handout(unit, text.replace(written, source))
        problems = measured(unit, "ink").problems
        assert (line, "the source line runs into the lecture label; shorten one of them") in problems
        assert {problem.line for problem in problems} == {line}  # it also runs off the page, which is said there too


# ---- a real browser with the pinned fonts, where this machine has them cached (B2) ------

def assets_for(unit, theme):
    """The pinned assets that the handout of ``unit`` needs in ``theme``."""
    paths = UnitPaths(unit)
    doc, problems = read_handout(paths.handout.read_text(encoding="utf-8"))
    assert problems == []
    pages = handout_page.build_pages(doc, load_map(paths.map) if paths.map.exists() else None, unit)
    names = handout_page.assets_of(handout_page.faces(theme, pages.html, doc.lang, pages.pen))
    return [asset for asset in render_assets.load_manifest() if asset.name in names]


@pytest.fixture
def pinned(monkeypatch, capsys):
    """Renders a unit in a theme with the pinned fonts of the configuration folder; returns what it printed.

    The folder is only read, and nothing is fetched."""
    def no_download(url):
        raise AssertionError(f"nothing is fetched here: {url}")

    monkeypatch.setattr(render_assets, "download", no_download)

    def rendered(unit, theme):
        needs_to_draw(assets_for(unit, theme))
        capsys.readouterr()
        started = time.monotonic()
        assert render(unit, "--theme", theme, "--force") == 0
        # it ends by itself, long before the tool stops a browser; GitHub's Windows has taken 31 s
        assert time.monotonic() - started < sheet.BROWSER_TIMEOUT_S
        captured = capsys.readouterr()
        return json.loads(captured.out), captured.err

    return rendered


@pytest.mark.parametrize("theme", ["ink", "pens"])
@pytest.mark.parametrize("sample", ["en", "zh"])
def test_the_samples_print_in_both_themes(tmp_path, pinned, sample, theme):
    unit = tmp_path / "课程 资料"
    assert run_selftest(unit, sample)["ok"]
    printed, err = pinned(unit, theme)
    assert err == ""
    assert printed == {"path": str(unit / "handout.pdf"), "pages": 4, "theme": theme, "warnings": 0}


WIDE = "+".join("abcdefghijklmnopqrstuvwxyz" * 3)


def test_a_formula_is_sent_to_its_own_line_only_from_a_text_of_a_block(unit, pinned, capsys):
    write_handout(unit, CLEAN)
    pinned(unit, "ink")  # skips without the fonts
    write_handout(unit, CLEAN + f"> ${WIDE}$\n\n::: definition Wide\n$${WIDE}$$\n${WIDE}$\n:::\n\n!! key ${WIDE}$\n")
    assert render(unit, "--force") == 1
    told = {line.split(":")[0].strip(): line.rpartition("; ")[2] for line in capsys.readouterr().err.splitlines()
            if "wider than the place" in line}
    first = CLEAN.count("\n") + 1
    assert told == {f"line {first}": "split it or shorten it", f"line {first + 3}": "split it or shorten it",
                    f"line {first + 4}": "split it, shorten it or set it on its own line ($$...$$)",
                    f"line {first + 7}": "split it or shorten it"}


@pytest.mark.parametrize("theme", ["ink", "pens"])
def test_a_symbol_is_corrected_in_a_formula(unit, pinned, theme):
    slips = r"$\fix{\sigma}{\mu}$, $a\fix{\le}{\ge}b$, $\fix{x_1}{x_2}$, $\fix{≤}{≥}$ and $\fix{3}{4}$"
    write_handout(unit, CLEAN + f"::: definition Slips\n{slips}\n$$a\\why{{by $\\fix{{a}}{{\\mu}}$}}{{=}}b$$\n:::\n>> 8:12 a slip\n")
    printed, err = pinned(unit, theme)  # nothing is refused, and no font of this computer prints a symbol
    assert err == "" and printed["warnings"] == 0


def test_a_message_names_a_fix_as_it_is_written(unit, pinned, capsys):
    write_handout(unit, CLEAN)
    pinned(unit, "ink")
    slips = [r"$\fix{\sigma}{\nosuch}$", r"$abc + \fix{\sigma}{\nosuch}$", r"$\fix{abcdefghij}{\nosuch}$",
             r"$\nosuch + abcdefghij\fix{a}{\mu}$", r"$\frac\fix{a}{\mu}$"]
    write_handout(unit, CLEAN + "::: definition Slip\n" + "\n".join(slips) + "\n:::\n>> 8:12 a slip\n")
    assert render(unit, "--force") == 1
    err = capsys.readouterr().err.replace("\u0332", "")  # KaTeX underlines the fault
    unknown = r"Undefined control sequence: \nosuch at position"
    for formula, message in zip(slips, [
            rf"{unknown} 14: \fix{{\sigma}}{{\nosuch}}", rf"{unknown} 20: …+ \fix{{\sigma}}{{\nosuch}}",
            rf"{unknown} 18: …ix{{abcdefghij}}{{\nosuch}}", rf"{unknown} 1: \nosuch + abcdefghij\fi…",
            r"Unexpected end of input in a macro argument, expected '}' at position 6: \frac\fix{a}{\mu}"]):
        assert f"formula {formula.strip('$')}: {message}\n" in err
    assert "@" not in err and "symbol{" not in err


LAST_LINES = ["The last line of this proof is made to run over the whole width of the column so that the square at",
              "It holds.\n```python\nx = 1\n```", "It holds.\n$$" + "abcdefghijklmnopqrstuvwxyz" * 3 + "abcdef$$"]


def test_the_square_of_a_proof_stands_clear_of_its_last_line(unit, pinned):
    """It moves below a last line that reaches it, and stands level with any other."""
    text = "".join(f"::: proof\n{last}\n:::\n" for last in [*LAST_LINES, "It holds."])
    write_handout(unit, CLEAN + text)
    pinned(unit, "ink")
    script = """<script>Promise.all([...document.fonts].map((face) => face.load())).then(() => {
        document.body.dataset.probe = JSON.stringify([...document.querySelectorAll(".qed")].map((square) => {
            const last = square.previousElementSibling, r = document.createRange(); r.selectNodeContents(last);
            return square.getBoundingClientRect().top - (last.matches("p") ? r : last).getBoundingClientRect().bottom; }));
    });</script></body>"""
    file = unit / "probe.html"
    file.write_text(headless.static_page(measured(unit, "ink").dom).replace("</body>", script), encoding="utf-8",
                    newline="\n")
    dom = headless.load_page(headless.find_browser(), file.as_uri(), ["--dump-dom"], 60)
    *full, short = json.loads(html.unescape(re.search(r'data-probe="([^"]*)"', dom)[1]))
    assert len(full) == 3 and all(gap >= 0 for gap in full) and short < 0


def fonts_in(path):
    """(Subtype, BaseFont) of every font object of a PDF."""
    from pdfminer.pdfdocument import PDFDocument
    from pdfminer.pdfparser import PDFParser
    from pdfminer.pdftypes import resolve1
    from pdfminer.psparser import literal_name

    with path.open("rb") as file:
        doc = PDFDocument(PDFParser(file))
        objects = [resolve1(doc.getobj(number)) for xref in doc.xrefs for number in xref.get_objids()]
        fonts = [entry for entry in objects if isinstance(entry, dict) and "Type" in entry
                 and literal_name(entry["Type"]) == "Font"]
        return [(literal_name(font["Subtype"]), literal_name(font["BaseFont"]) if "BaseFont" in font else "")
                for font in fonts]


@pytest.mark.parametrize("theme", ["ink", "pens"])
def test_no_font_in_the_pdf_is_type_3(tmp_path, pinned, theme):
    unit = tmp_path / "unit"
    assert run_selftest(unit)["ok"]
    printed, _ = pinned(unit, theme)
    fonts = fonts_in(Path(printed["path"]))
    assert len({name for _, name in fonts}) >= 6
    assert "Type3" not in {subtype for subtype, _ in fonts}
    for _, name in fonts:
        assert handout_render.foreign_characters([("a", name)], "", ()) is None, name


@pytest.mark.parametrize("theme", ["ink", "pens"])
def test_a_missing_character_is_one_warning(unit, pinned, theme):
    write_handout(unit, CLEAN + "!! note The rate λ and $\\text{☃}$\n")
    printed, err = pinned(unit, theme)
    assert printed["warnings"] == 2 and pdfs(unit) == ["handout.pdf"]
    [text] = [line for line in err.splitlines() if "U+03BB" in line]
    [formula] = [line for line in err.splitlines() if "U+2603" in line]
    assert text.startswith("  line 9: 'λ' ") and formula.endswith(" prints them: '☃' (U+2603, line 9)")
    assert [line for line in err.splitlines() if not line.startswith("  ")] == ["WARN characters", "WARN fonts"]


@pytest.mark.parametrize("theme", ["ink", "pens"])
def test_a_sign_inside_a_letter_of_a_figure_is_printed_by_katex(unit, pinned, theme):
    (unit / "f.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="20mm" height="9mm" viewBox="0 0 20 9" font-size="4">'
        '<text class="fm" x="1" y="5">x <tspan class="fn">≥</tspan> y</text></svg>', encoding="utf-8", newline="\n")
    write_handout(unit, CLEAN + "![](f.svg)\n")
    printed, err = pinned(unit, theme)
    assert (err, printed["warnings"]) == ("", 0)
    fonts = {char: font for char, font in handout_render._printed_characters(unit / "handout.pdf") if char in "≥"}
    assert list(fonts) == ["≥"] and "KaTeX_Main" in fonts["≥"]


@pytest.mark.parametrize("theme", ["ink", "pens"])
def test_accented_names_keep_their_font(unit, pinned, theme):
    write_handout(unit, CLEAN.replace("## Interest", "## Interest after Erdős") + "!! note *Erdős* said **Erdős**.\n")
    printed, err = pinned(unit, theme)
    assert err == "" and printed["warnings"] == 0
