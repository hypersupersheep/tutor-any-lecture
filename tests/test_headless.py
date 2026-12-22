"""How the browser is started: its switches, and a second start after a death at the first. No browser runs here.

The older tests of ``headless`` stand in test_render_assets.py.
"""
import os
import signal
import subprocess
import sys

import pytest

from tutor_any_lecture import headless

URL = "file:///page.html"
CLONE_SWITCH = "--disable-features=MacAppCodeSignClone"


def argv():
    return headless.chrome_argv("chrome", "/tmp/a profile", URL, "--dump-dom")


# ---- the switches (B1, B2) ----------------------------------------------------------------


@pytest.mark.parametrize("platform", ["darwin", "linux", "win32"])
def test_the_browser_never_asks_for_a_keychain(monkeypatch, platform):
    monkeypatch.setattr(sys, "platform", platform)
    before_the_address = argv()[:-1]
    assert argv()[-1] == URL
    assert before_the_address.count("--use-mock-keychain") == 1
    assert before_the_address.count("--password-store=basic") == 1


@pytest.mark.parametrize("platform, switches", [("darwin", [CLONE_SWITCH]), ("linux", []), ("win32", [])])
def test_the_clone_switch_is_for_macos_only(monkeypatch, platform, switches):
    monkeypatch.setattr(sys, "platform", platform)
    # the browser obeys the last --disable-features alone, so there is never a second one
    assert [arg for arg in argv()[:-1] if arg.startswith("--disable-features")] == switches


# ---- a second start (B2) --------------------------------------------------------------------


ABORTED = -6                # SIGABRT, as subprocess reports it on macOS and Linux
ACCESS_VIOLATION = 0xC0000005  # a crash on Windows
LIBRARY = b"\nLibrary not loaded: code_sign_clone (no such file)\n"


@pytest.fixture
def starts(monkeypatch):
    """Replaces ``subprocess.run``: each start takes the next (code, stdout, stderr); returns the starts so far."""
    def install(*endings):
        left, seen = list(endings), []

        def run(argv, **kwargs):
            seen.append((argv, kwargs["timeout"]))
            ending = left.pop(0)
            if isinstance(ending, Exception):
                raise ending
            return subprocess.CompletedProcess(argv, *ending)

        monkeypatch.setattr(headless.subprocess, "run", run)
        return seen

    return install


def failure(timeout=60.0):
    with pytest.raises(headless.HeadlessFailed) as caught:
        headless.run(["chrome", URL], timeout=timeout)
    return str(caught.value)


@pytest.mark.parametrize("code", [ABORTED, ACCESS_VIOLATION, 0x80000000])
def test_a_browser_that_dies_at_its_start_is_started_again(starts, code):
    seen = starts((code, b"", LIBRARY), (0, "图".encode("utf-8"), b""))
    assert headless.run(["chrome", URL], timeout=7) == "图"
    assert seen == [(["chrome", URL], 7)] * 2


@pytest.mark.skipif(os.name == "nt", reason="Windows has no signals")
def test_a_process_ended_by_a_signal_is_started_again(tmp_path):
    mark = tmp_path / "started"
    code = (f"import os, pathlib; mark = pathlib.Path({str(mark)!r})\n"
            f"if not mark.exists(): mark.touch(); os.kill(os.getpid(), {int(signal.SIGKILL)})\n"
            "print('page', end='')")
    assert headless.run([sys.executable, "-c", code]) == "page"


@pytest.mark.parametrize("code", [ABORTED, ACCESS_VIOLATION])
def test_a_second_death_is_reported(starts, code):
    seen = starts((code, b"", b"first"), (code, b"", LIBRARY))
    assert failure() == f"the browser exited with {code}: Library not loaded: code_sign_clone (no such file)"
    assert len(seen) == 2


@pytest.mark.parametrize("ending, message", [
    ((1, b"", b"bad flag"), "the browser exited with 1: bad flag"),
    ((0x7FFFFFFF, b"", b""), "the browser exited with 2147483647"),
    ((ABORTED, b"<html>", b"late"), "the browser exited with -6: late"),
    (subprocess.TimeoutExpired("chrome", 3), "the browser did not finish within 3 s"),
    (FileNotFoundError("no such file"), "the browser could not start: no such file"),
], ids=["error code", "largest error code", "died after it wrote", "timeout", "missing"])
def test_an_ordinary_failure_is_not_repeated(starts, ending, message):
    seen = starts(ending)
    assert failure(timeout=3) == message
    assert len(seen) == 1
