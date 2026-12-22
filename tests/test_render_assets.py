"""The pinned files the render page needs, and the headless browser that loads it. No test here uses the network."""
import hashlib
import http.client
import json
import urllib.request
from pathlib import Path

import pytest

from tutor_any_lecture import render_assets
from tutor_any_lecture.render_assets import Asset, AssetUnavailable, cache_dir, ensure, load_manifest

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
    assert [a.name for a in assets] == ["react", "react-dom", "excalidraw"]
    assert [(a.name, a.file, a.url, a.sha256) for a in assets] == PINNED
    assert [a.project for a in assets] == ["React", "React DOM", "Excalidraw"]
    assert {a.licence for a in assets} == {"MIT"}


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
    ([entry(sha256="0" * 63)], "entry 1: sha256 is not 64 lowercase hex characters"),
    ([entry(sha256="A" * 64)], "entry 1: sha256 is not 64 lowercase hex characters"),
    ([entry(), entry()], "entry 2: name one repeats"),
], ids=["json", "shape", "missing", "latest", "http", "short-hash", "upper-hash", "repeat"])
def test_manifest_problems_are_named(tmp_path, text, message):
    path = tmp_path / "manifest.json"
    if not isinstance(text, str):
        text = json.dumps({"assets": text})
    path.write_text(text, encoding="utf-8", newline="\n")
    with pytest.raises(ValueError) as caught:
        load_manifest(path)
    assert str(caught.value) == f"render_assets.json: {message}"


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
