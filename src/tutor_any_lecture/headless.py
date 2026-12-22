"""The learner's own Chromium-family browser, run headless for one page at a time.

The browser is an ordinary child process: it loads a local page, does what its own flags
say (``--dump-dom`` prints the finished page) and exits. Nothing talks to it while it
runs, and its resolver rule keeps the page from reaching any host.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from . import doctor

_DOCTYPE_RE = re.compile(r"\s*<!doctype[^>]*>\s*", re.IGNORECASE)
_SCRIPT_RE = re.compile(r"<script\b.*?</script\s*>", re.DOTALL | re.IGNORECASE)
_PRE_RE = re.compile(r"<pre\b[^>]*>(?=\r?\n)")


class BrowserMissing(Exception):
    """No Chromium-family browser on this machine; the message says what to install or set."""

    def __init__(self) -> None:
        super().__init__("no Chromium-family browser found; install Chrome, Chromium or Edge, "
                         "or set CHROME_PATH to one")


class HeadlessFailed(Exception):
    """The browser did not start, did not finish in time, or exited with an error."""


def find_browser() -> str | None:
    """The browser ``doctor`` reports (CHROME_PATH first), or None."""
    found, detail = doctor.check_browser()
    return detail if found else None


def chrome_argv(browser: str, profile: Path | str, url: str, *extra: str) -> list[str]:
    """The command that opens ``url`` headless with its own ``profile`` folder; ``extra`` says what to output."""
    # The browser refuses to start as root with its sandbox on; a container's only user is often root.
    root = os.name == "posix" and os.geteuid() == 0
    return [
        browser,
        "--headless=new",
        *(["--no-sandbox"] if root else []),
        "--disable-gpu",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
        # The profile is empty and thrown away: no password is kept in it, so none needs the system's keychain.
        # Without a keychain in the home folder macOS would open a window and the browser would end with an error.
        "--use-mock-keychain",
        "--password-store=basic",
        # On macOS each start clones the browser's program folder, and one that ends meanwhile can delete the clone.
        # The browser obeys the last --disable-features alone: name another feature here, not in a second switch.
        *(["--disable-features=MacAppCodeSignClone"] if sys.platform == "darwin" else []),
        "--host-resolver-rules=MAP * ~NOTFOUND",
        f"--user-data-dir={profile}",
        "--virtual-time-budget=15000",
        *extra,
        url,
    ]


def _start(argv: list[str], timeout: float) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise HeadlessFailed(f"the browser did not finish within {timeout:g} s") from None
    except OSError as e:
        raise HeadlessFailed(f"the browser could not start: {' '.join(str(e).split())}") from None


def _died_at_its_start(proc: subprocess.CompletedProcess) -> bool:
    """Whether a signal, or on Windows an exception (0x80000000 up), ended it before it wrote anything."""
    return not proc.stdout and (proc.returncode < 0 or proc.returncode >= 0x80000000)


def run(argv: list[str], timeout: float = 60.0) -> str:
    """The command's stdout. Raises HeadlessFailed, with a one-line message, when it does not end well.

    A browser that dies at its start is started once more; ``timeout`` holds for each start.
    """
    proc = _start(argv, timeout)
    if _died_at_its_start(proc):
        proc = _start(argv, timeout)
    if proc.returncode != 0:
        lines = (line.strip() for line in proc.stderr.decode("utf-8", errors="replace").splitlines())
        first = next((line for line in lines if line), "")
        raise HeadlessFailed(f"the browser exited with {proc.returncode}" + (f": {first}" if first else ""))
    return proc.stdout.decode("utf-8", errors="replace")


@contextmanager
def temp_folder() -> Iterator[Path]:
    """A new folder, removed afterwards; what a browser helper still holds open (Windows) is left behind."""
    folder = Path(tempfile.mkdtemp(prefix="tutor-any-lecture-"))
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def load_page(browser: str, uri: str, extra: list[str], timeout: float) -> str:
    """One run of ``browser`` on the local page at ``uri``, with a profile of its own; the browser's stdout."""
    with temp_folder() as profile:
        # A page from a file may load the cached fonts, files outside its own folder, only with this flag.
        return run(chrome_argv(browser, profile, uri, "--allow-file-access-from-files", *extra), timeout=timeout)


def static_page(dom: str, drop: tuple[str, ...] = ()) -> str:
    """The finished page of a first pass as the second one prints it: standards mode, no script to run again.

    The elements whose id is in ``drop`` go out too; they hold text only."""
    page = _SCRIPT_RE.sub("", _DOCTYPE_RE.sub("", dom, count=1))
    for name in drop:
        page = re.sub(rf'<(\w+)\b[^>]*\sid="{re.escape(name)}"[^>]*>.*?</\1\s*>', "", page, flags=re.DOTALL)
    # A parser drops a line end that follows <pre>, and the browser wrote its page out without one to spare.
    return "<!DOCTYPE html>\n" + _PRE_RE.sub(r"\g<0>\n", page)


def replace_file(source: Path, target: Path) -> None:
    """Copy ``source`` onto ``target`` in one step, so that no failure (an OSError) leaves half a file there."""
    part = target.with_name(f"{target.name}.part")
    try:
        shutil.copyfile(source, part)
        os.replace(part, target)
    finally:
        part.unlink(missing_ok=True)
