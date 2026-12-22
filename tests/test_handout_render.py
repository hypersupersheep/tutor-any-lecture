"""``handout render``: its order, what it refuses and the PDF it writes. No test here uses the network."""
import hashlib
import html
import json
import socket
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

from tutor_any_lecture import handout_render, headless, render_assets
from tutor_any_lecture.cli import main
from tutor_any_lecture.config import config_dir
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
    assert capsys.readouterr().err.startswith("handout render: fetching 1 files, about 1 MB, once; ")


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
