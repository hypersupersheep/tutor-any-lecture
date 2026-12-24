import os
from pathlib import Path

import pytest

from tutor_any_lecture import headless, render_assets


def fx(*parts) -> Path:
    return Path(__file__).parent / "fixtures" / Path(*parts)


@pytest.fixture
def tmp_cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    return tmp_path


def needs_to_draw(assets=()) -> None:
    """Called by a test that draws in a real browser with these pinned files (none: a browser is enough).

    Where one is missing the test is skipped. With TUTOR_TESTS_NEED_FONTS set, as in CI, which
    fetches the files first, it fails: there a skip would hide that the test never ran.
    """
    if headless.find_browser() is None:
        missing = "no Chromium-family browser"
    else:
        names = [asset.name for asset in assets if not render_assets.is_cached(asset)]
        if not names:
            return
        more = f" and {len(names) - 3} more" if len(names) > 3 else ""
        missing = f"not cached in {render_assets.cache_dir()}: {', '.join(names[:3])}{more}"
    if os.environ.get("TUTOR_TESTS_NEED_FONTS"):
        pytest.fail(missing, pytrace=False)
    pytest.skip(missing)


def status_of(results, name) -> str:
    for r in results:
        if r.name == name:
            return r.status
    raise KeyError(name)


def names_by_status(results) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for r in results:
        out.setdefault(r.status, set()).add(r.name)
    return out
