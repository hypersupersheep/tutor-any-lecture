"""The learner's own Chromium-family browser, run headless for one page at a time.

The browser is an ordinary child process: it loads a local page, does what its own flags
say (``--dump-dom`` prints the finished page) and exits. Nothing talks to it while it
runs, and its resolver rule keeps the page from reaching any host.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from . import doctor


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
        "--host-resolver-rules=MAP * ~NOTFOUND",
        f"--user-data-dir={profile}",
        "--virtual-time-budget=15000",
        *extra,
        url,
    ]


def run(argv: list[str], timeout: float = 60.0) -> str:
    """The command's stdout. Raises HeadlessFailed, with a one-line message, when it does not end well."""
    try:
        proc = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise HeadlessFailed(f"the browser did not finish within {timeout:g} s") from None
    except OSError as e:
        raise HeadlessFailed(f"the browser could not start: {' '.join(str(e).split())}") from None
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
