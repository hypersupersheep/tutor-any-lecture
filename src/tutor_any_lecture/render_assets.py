"""The pinned files a render page loads: fetched once, checked by SHA-256, then used offline.

``data/render_assets.json`` names each file, its address at one version and its SHA-256.
``ensure`` returns the cached copies, in the configuration folder's ``render-assets``, and
fetches a file only when no copy with the recorded SHA-256 is there. ``download`` is the
one function that opens a connection.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import urllib.request
from dataclasses import dataclass, fields
from importlib import resources
from pathlib import Path

from .config import config_dir, use_system_certificates

# An npm address names the version after "@", a GitHub release address in its tag. All applied with fullmatch.
_PINNED_URL_RE = re.compile(
    r"https://.*@[0-9]+\.[0-9]+\.[0-9]+/.+"
    r"|https://github\.com/[^/]+/[^/]+/releases/download/v[0-9]+\.[0-9]+(?:\.[0-9]+)?/.+"
)
_SHA256_RE = re.compile(r"[0-9a-f]{64}")


class AssetUnavailable(Exception):
    """A pinned file is not cached and could not be fetched; the message says where to save it by hand."""


@dataclass(frozen=True)
class Asset:
    name: str
    file: str     # its path in the cache, with "/" between folders
    url: str
    sha256: str
    licence: str
    project: str  # its heading in THIRD_PARTY_NOTICES.md


def load_manifest(path: Path | None = None) -> list[Asset]:
    """The assets in file order: from ``path``, or from the packaged ``data/render_assets.json``.

    Any problem raises ValueError naming the entry, counted from 1.
    """
    if path is None:
        source = resources.files("tutor_any_lecture").joinpath("data", "render_assets.json")
    else:
        source = Path(path)
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except ValueError:
        raise ValueError("render_assets.json: not valid JSON") from None
    rows = data.get("assets") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise ValueError("render_assets.json: the top level must be an object with a list under assets")
    assets: list[Asset] = []
    for n, row in enumerate(rows, 1):
        where = f"render_assets.json: entry {n}"
        values = {}
        for field in fields(Asset):
            value = row.get(field.name) if isinstance(row, dict) else None
            if not (isinstance(value, str) and value):
                raise ValueError(f"{where}: missing {field.name}")
            values[field.name] = value
        asset = Asset(**values)
        if not _PINNED_URL_RE.fullmatch(asset.url):
            raise ValueError(f"{where}: url does not pin a version")
        if not _SHA256_RE.fullmatch(asset.sha256):
            raise ValueError(f"{where}: sha256 is not 64 lowercase hex characters")
        if any(asset.name == other.name for other in assets):
            raise ValueError(f"{where}: name {asset.name} repeats")
        assets.append(asset)
    return assets


def cache_dir() -> Path:
    """Where the fetched files are kept. Computed on every call; created by the first download."""
    return config_dir() / "render-assets"


def is_cached(asset: Asset) -> bool:
    """Whether the cache holds this file with its recorded SHA-256."""
    try:
        data = (cache_dir() / asset.file).read_bytes()
    except OSError:
        return False
    return hashlib.sha256(data).hexdigest() == asset.sha256


def download(url: str) -> bytes:
    """The whole body at ``url``; a response cut off midway is an OSError like any other failure."""
    use_system_certificates()
    try:
        with urllib.request.urlopen(url, timeout=60) as response:
            return response.read()
    except http.client.HTTPException as e:
        raise OSError(f"{type(e).__name__}: {e}") from None


def _fetch(asset: Asset, path: Path) -> None:
    """Download into ``path`` by way of ``<file>.partial``; on any failure neither is left behind by it."""
    body = download(asset.url)
    if hashlib.sha256(body).hexdigest() != asset.sha256:
        raise ValueError("SHA-256 mismatch")
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f"{path.name}.partial")
    try:
        partial.write_bytes(body)
        os.replace(partial, path)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise


def ensure(names: list[str], manifest: list[Asset] | None = None) -> list[Path]:
    """The cached paths of the named assets, in the order of ``names``, fetching those not cached.

    Raises AssetUnavailable for the first one that cannot be had.
    """
    by_name = {asset.name: asset for asset in (load_manifest() if manifest is None else manifest)}
    paths = []
    for name in names:
        asset = by_name[name]
        path = cache_dir() / asset.file
        if not is_cached(asset):
            try:
                _fetch(asset, path)
            except (OSError, ValueError) as e:
                reason = " ".join(str(e).split()) or type(e).__name__
                raise AssetUnavailable(
                    f"{asset.file} is not cached and could not be downloaded from {asset.url} ({reason}); "
                    f"save it as {path}"
                ) from None
        paths.append(path)
    return paths
