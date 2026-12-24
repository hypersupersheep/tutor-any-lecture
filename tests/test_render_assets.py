"""The pinned files the render page needs, and the headless browser that loads it. No test here uses the network."""
import hashlib
import http.client
import json
import os
import re
import ssl
import sys
import types
import urllib.request
from pathlib import Path

import pytest

from tutor_any_lecture import config, doctor, headless, render_assets
from tutor_any_lecture.handout_page import HANDOUT_FONTS
from tutor_any_lecture.render_assets import Asset, AssetUnavailable, cache_dir, ensure, load_manifest
from tutor_any_lecture.sheet import SHEET_ASSETS

ROOT = Path(__file__).resolve().parents[1]
CDN = "https://cdn.jsdelivr.net/npm/"
PINNED = [
    ("react", "react-18.3.1.production.min.js", CDN + "react@18.3.1/umd/react.production.min.js",
     "d949f1c3687aedadcedac85261865f29b17cd273997e7f6b2bfc53b2f9d4c4dd"),
    ("react-dom", "react-dom-18.3.1.production.min.js", CDN + "react-dom@18.3.1/umd/react-dom.production.min.js",
     "35f4f974f4b2bcd44da73963347f8952e341f83909e4498227d4e26b98f66f0d"),
    ("excalidraw", "excalidraw-0.17.6.production.min.js",
     CDN + "@excalidraw/excalidraw@0.17.6/dist/excalidraw.production.min.js",
     "27b133f845543f091aa518924b5b2fdd7eb52a9e490de100b9bc3bfd2ae2f314"),
]
BODIES = {
    "https://files.example.com/one@1.0.0/one.js": b"// one\n",
    "https://files.example.com/two@2.0.0/two.js": "// 二\n".encode(),
}


# ---- the manifest (A1) ----------------------------------------------------------------


def test_repository_manifest_pins_every_asset():
    assets = load_manifest()
    assert [a.name for a in assets] == ["react", "react-dom", "excalidraw", *SHEET_ASSETS, *HANDOUT_FONTS]
    first = assets[:3]
    assert [(a.name, a.file, a.url, a.sha256) for a in first] == PINNED
    assert [a.project for a in first] == ["React", "React DOM", "Excalidraw"]
    assert {a.licence for a in first} == {"MIT"}


def entry(**changes):
    row = {"name": "one", "file": "one-1.0.0.js", "url": "https://files.example.com/one@1.0.0/one.js",
           "sha256": "0" * 64, "licence": "MIT", "project": "One"}
    row.update(changes)
    return {key: value for key, value in row.items() if value is not None}


@pytest.mark.parametrize("text, message", [
    ("{", "not valid JSON"),
    ("[]", "the top level must be an object with a list under assets"),
    ([entry(), entry(name="two", licence=None)], "entry 2: missing licence"),
    ([entry(url="https://files.example.com/one@latest/one.js")], "entry 1: url does not pin a version"),
    ([entry(url="http://files.example.com/one@1.0.0/one.js")], "entry 1: url does not pin a version"),
    ([entry(url="https://github.com/o/r/releases/download/latest/f.ttf")], "entry 1: url does not pin a version"),
    ([entry(url="http://github.com/o/r/releases/download/v1.520/f.ttf")], "entry 1: url does not pin a version"),
    ([entry(url="https://files.example.com/o/r/releases/download/v1.520/f.ttf")], "entry 1: url does not pin a version"),
    ([entry(sha256="0" * 63)], "entry 1: sha256 is not 64 lowercase hex characters"),
    ([entry(sha256="A" * 64)], "entry 1: sha256 is not 64 lowercase hex characters"),
    ([entry(), entry()], "entry 2: name one repeats"),
], ids=["json", "shape", "missing", "latest", "http", "release-latest", "release-http", "release-elsewhere", "short-hash", "upper-hash", "repeat"])
def test_manifest_problems_are_named(tmp_path, text, message):
    path = tmp_path / "manifest.json"
    if not isinstance(text, str):
        text = json.dumps({"assets": text})
    path.write_text(text, encoding="utf-8", newline="\n")
    with pytest.raises(ValueError) as caught:
        load_manifest(path)
    assert str(caught.value) == f"render_assets.json: {message}"


@pytest.mark.parametrize("version", ["v1.520", "v1.2.3"])
def test_a_github_release_address_pins_a_version(tmp_path, version):
    url = f"https://github.com/o/r/releases/download/{version}/f.ttf"
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({"assets": [entry(url=url)]}), encoding="utf-8", newline="\n")
    assert [a.url for a in load_manifest(path)] == [url]


# ---- the cache (A2) ---------------------------------------------------------------------


@pytest.fixture
def cjk_cfg(tmp_path, monkeypatch):
    """A configuration folder whose path holds a space and CJK characters."""
    base = tmp_path / "课程 资料"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(base))
    monkeypatch.setenv("APPDATA", str(base))
    return base


def two_assets():
    return [
        Asset(name=name, file=f"{name}.js", url=url, sha256=hashlib.sha256(body).hexdigest(),
              licence="MIT", project=name.title())
        for name, (url, body) in zip(["one", "two"], BODIES.items())
    ]


class Download:
    """A stand-in for ``render_assets.download`` that records the addresses asked for."""

    def __init__(self, bodies=None, error=None):
        self.bodies, self.error, self.urls = bodies, error, []

    def __call__(self, url):
        self.urls.append(url)
        if self.error:
            raise self.error
        return self.bodies[url]


def use(monkeypatch, download):
    monkeypatch.setattr(render_assets, "download", download)
    return download


def cached_names():
    return sorted(p.name for p in cache_dir().iterdir()) if cache_dir().is_dir() else []


def test_assets_are_fetched_once_then_used_offline(cjk_cfg, monkeypatch):
    manifest = two_assets()
    first = use(monkeypatch, Download(BODIES))
    paths = ensure(["two", "one"], manifest)
    assert paths == [cache_dir() / "two.js", cache_dir() / "one.js"]
    assert cjk_cfg in paths[0].parents
    assert len(first.urls) == 2
    assert [p.read_bytes() for p in paths] == list(BODIES.values())[::-1]
    assert cached_names() == ["one.js", "two.js"]
    second = use(monkeypatch, Download(error=OSError("offline")))
    assert ensure(["two", "one"], manifest) == paths
    assert second.urls == []


def test_assets_in_subfolders_are_cached(cjk_cfg, monkeypatch):
    url, body = "https://files.example.com/one@1.0.0/b/c.css", b"/* c */"
    asset = Asset(name="a/b/c.css", file="a/b/c.css", url=url, sha256=hashlib.sha256(body).hexdigest(),
                  licence="MIT", project="One")
    use(monkeypatch, Download({url: body}))
    assert ensure(["a/b/c.css"], [asset]) == [cache_dir() / "a" / "b" / "c.css"]
    assert (cache_dir() / "a" / "b" / "c.css").read_bytes() == body
    assert [p for p in cache_dir().rglob("*") if p.is_file()] == [cache_dir() / "a" / "b" / "c.css"]


def test_a_damaged_cached_file_is_fetched_again(cjk_cfg, monkeypatch):
    manifest = two_assets()
    download = use(monkeypatch, Download(BODIES))
    one, _ = ensure(["one", "two"], manifest)
    one.write_bytes(b"x")
    ensure(["one", "two"], manifest)
    assert download.urls == [*BODIES, manifest[0].url]
    assert one.read_bytes() == BODIES[manifest[0].url]


def unavailable(asset, reason):
    return (f"{asset.file} is not cached and could not be downloaded from {asset.url} ({reason}); "
            f"save it as {cache_dir() / asset.file}")


def test_missing_asset_offline_names_the_file(cjk_cfg, monkeypatch):
    manifest = two_assets()
    use(monkeypatch, Download(error=OSError("no network")))
    with pytest.raises(AssetUnavailable) as caught:
        ensure(["one", "two"], manifest)
    assert str(caught.value) == unavailable(manifest[0], "no network")
    assert cached_names() == []


def test_a_download_with_the_wrong_hash_is_not_kept(cjk_cfg, monkeypatch):
    manifest = two_assets()
    use(monkeypatch, Download({url: b"other" for url in BODIES}))
    with pytest.raises(AssetUnavailable) as caught:
        ensure(["one"], manifest)
    assert str(caught.value) == unavailable(manifest[0], "SHA-256 mismatch")
    assert not (cache_dir() / "one.js").exists()
    assert not (cache_dir() / "one.js.partial").exists()


def test_the_reason_is_one_line(cjk_cfg, monkeypatch):
    manifest = two_assets()
    use(monkeypatch, Download(error=ValueError("bad\n  address")))
    with pytest.raises(AssetUnavailable) as caught:
        ensure(["one"], manifest)
    assert str(caught.value) == unavailable(manifest[0], "bad address")


def test_a_cut_off_response_is_an_os_error(monkeypatch):
    class CutOff:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            raise http.client.IncompleteRead(b"half", 10)

    monkeypatch.setattr(urllib.request, "urlopen", lambda url, timeout: CutOff())
    with pytest.raises(OSError, match="IncompleteRead"):
        render_assets.download("https://files.example.com/one@1.0.0/one.js")


# ---- the licences (A3) --------------------------------------------------------------------


def test_notices_name_every_render_asset():
    text = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    lines = text.splitlines()
    for asset in load_manifest():
        assert f"## {asset.project}" in lines
        assert asset.url in text
    assert text.count("MIT License") >= 4


# ---- the headless browser (P3) ----------------------------------------------------------------


def test_the_browser_is_the_one_doctor_finds(monkeypatch):
    monkeypatch.setattr(doctor, "check_browser", lambda: (True, "/opt/a browser/chrome"))
    assert headless.find_browser() == "/opt/a browser/chrome"
    monkeypatch.setattr(doctor, "check_browser", lambda: (False, "not found"))
    assert headless.find_browser() is None


def test_chrome_argv():
    assert headless.chrome_argv("chrome", "/tmp/a profile", "file:///page.html", "--dump-dom") == [
        "chrome", "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
        "--disable-extensions", "--use-mock-keychain", "--password-store=basic",
        *(["--disable-features=MacAppCodeSignClone"] if sys.platform == "darwin" else []),
        "--host-resolver-rules=MAP * ~NOTFOUND", "--user-data-dir=/tmp/a profile",
        "--virtual-time-budget=15000", "--dump-dom", "file:///page.html",
    ]


@pytest.mark.skipif(os.name == "nt", reason="there is no root user on Windows")
def test_chrome_argv_adds_no_sandbox_only_for_root(monkeypatch):
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    argv = headless.chrome_argv("chrome", "/tmp/profile", "file:///page.html", "--dump-dom")
    assert argv.count("--no-sandbox") == 1
    assert argv[argv.index("--headless=new") + 1] == "--no-sandbox"
    monkeypatch.setattr(os, "geteuid", lambda: 1000)
    other = headless.chrome_argv("chrome", "/tmp/profile", "file:///page.html", "--dump-dom")
    assert other == [arg for arg in argv if arg != "--no-sandbox"]


def child(code):
    return [sys.executable, "-c", code]


def test_run_returns_stdout_as_utf8():
    code = "import sys; sys.stdout.buffer.write('图'.encode('utf-8') + b'\\xff' + sys.stdin.buffer.read())"
    assert headless.run(child(code)) == "图\ufffd"


def test_run_reports_a_timeout_and_an_exit(tmp_path):
    def message(argv, **kwargs):
        with pytest.raises(headless.HeadlessFailed) as caught:
            headless.run(argv, **kwargs)
        return str(caught.value)

    assert message(child("import time; time.sleep(5)"), timeout=0.5) == "the browser did not finish within 0.5 s"
    code = "import sys; sys.stderr.write('\\n  bad\\nworse\\n'); sys.exit(4)"
    assert message(child(code)) == "the browser exited with 4: bad"
    assert message(child("import sys; sys.exit(4)")) == "the browser exited with 4"
    assert message([str(tmp_path / "missing")]).startswith("the browser could not start: ")


def test_no_websocket_and_no_devtools_protocol():
    package = ROOT / "src" / "tutor_any_lecture"
    sources = {p: p.read_text(encoding="utf-8")
               for pattern in ("*.py", "*.html", "*.json", "*.js", "*.css") for p in package.rglob(pattern)}
    assert len(sources) > 20
    assert {p.suffix for p in sources} == {".py", ".html", ".json", ".js", ".css"}
    imports = re.compile(r"^\s*(?:import|from)\s+websocket", re.MULTILINE)
    assert [p.name for p, text in sources.items()
            if imports.search(text) or "remote-debugging" in text or "webSocketDebuggerUrl" in text] == []
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    dependencies = pyproject.split("\ndependencies = [", 1)[1].split("\n]", 1)[0]
    assert "pyyaml" in dependencies and "websocket" not in dependencies


# ---- certificates ---------------------------------------------------------------------


def use_store(monkeypatch, platform, held, own, pem, folder=None):
    """A Python on ``platform`` whose default store holds ``held`` CA certificates; ``own`` is SSL_CERT_FILE
    and ``folder`` SSL_CERT_DIR."""
    monkeypatch.setattr(config.sys, "platform", platform)
    monkeypatch.setattr(config, "MACOS_CERTIFICATES", pem)
    store = types.SimpleNamespace(cert_store_stats=lambda: {"x509": held, "crl": 0, "x509_ca": held})
    monkeypatch.setattr(ssl, "create_default_context", lambda: store)
    # Set before it is deleted, so that a value the call sets is undone after the test too.
    monkeypatch.setenv("SSL_CERT_FILE", own or "x")
    if own is None:
        monkeypatch.delenv("SSL_CERT_FILE")
    monkeypatch.setenv("SSL_CERT_DIR", folder or "x")
    if folder is None:
        monkeypatch.delenv("SSL_CERT_DIR")


@pytest.mark.parametrize("platform, held, own, folder, expected", [
    ("darwin", 0, None, None, "cert.pem"),
    ("darwin", 5, None, None, None),
    ("darwin", 0, "/mine.pem", None, "/mine.pem"),
    # Python counts the certificates of a folder as none.
    ("darwin", 0, None, "/my certificates", None),
    ("linux", 0, None, None, None),
], ids=["no-ca", "five-cas", "own-file", "own-folder", "linux"])
def test_a_python_without_certificates_gets_those_of_macos(
    tmp_path, monkeypatch, platform, held, own, folder, expected
):
    pem = tmp_path / "cert.pem"
    pem.write_text("x", encoding="utf-8", newline="\n")
    use_store(monkeypatch, platform, held, own, pem, folder)
    config.use_system_certificates()
    assert os.environ.get("SSL_CERT_FILE") == (str(pem) if expected == "cert.pem" else expected)
    assert os.environ.get("SSL_CERT_DIR") == folder


def test_no_certificate_file_of_macos_sets_nothing(tmp_path, monkeypatch):
    use_store(monkeypatch, "darwin", 0, None, tmp_path / "missing.pem")
    config.use_system_certificates()
    assert "SSL_CERT_FILE" not in os.environ


def test_a_download_looks_for_certificates_first(monkeypatch):
    calls = []

    def urlopen(url, timeout):
        calls.append("request")
        raise OSError("offline")

    monkeypatch.setattr(render_assets, "use_system_certificates", lambda: calls.append("certificates"))
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    with pytest.raises(OSError, match="offline"):
        render_assets.download("https://files.example.com/one@1.0.0/one.js")
    assert calls == ["certificates", "request"]
