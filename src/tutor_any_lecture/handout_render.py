"""The browser passes of the typeset handout.

``measure`` is the first: the page of ``handout_page.build_html`` sets its formulas, places its map and its
side notes, and reports every place where something does not fit, with its line of handout.md.
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass
from pathlib import Path

from . import headless
from .handout import Problem

_STATUS_RE = re.compile(r'<div id="status">(.*?)</div>', re.DOTALL)
_DONE_RE = re.compile(r"done pages=[0-9]+ problems=[0-9]+")  # applied with fullmatch
_REPORT_RE = re.compile(r'<pre id="report">(.*?)</pre>', re.DOTALL)


class RenderFailed(ValueError):
    """The handout could not be rendered; the message is one line that says why."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"handout render: {reason}")


@dataclass(frozen=True)
class Measured:
    """The finished page and what its script reports of it; all lengths are in mm."""

    dom: str
    problems: list[Problem]
    warnings: list[Problem]
    pages: list[dict]  # {page, title}, and for a content page {used_mm, room_mm, notes_end_mm}
    maps: list[dict]   # {id, nodes, edges, curves} and the sizes of its columns, rows and gaps


def _read_report(dom: str) -> Measured:
    found = _REPORT_RE.search(dom)
    try:
        report = json.loads(html.unescape(found[1]) if found else "")
        problems, warnings = ([Problem(entry["line"], entry["text"]) for entry in report[name]]
                              for name in ("problems", "warnings"))
        return Measured(dom, problems, warnings, report["pages"], report["maps"])
    except (ValueError, KeyError, TypeError):
        raise RenderFailed("the page's report cannot be read") from None


def measure(browser: str, page: str, folder: Path, timeout: float) -> Measured:
    """Load ``page``, written to ``folder/page.html``, and read what does not fit.

    Problems are not an error here: the caller reads them. RenderFailed when the page or the browser fails."""
    file = Path(folder).absolute() / "page.html"
    file.write_text(page, encoding="utf-8", newline="\n")
    try:
        dom = headless.load_page(browser, file.as_uri(), ["--dump-dom"], timeout)
    except headless.HeadlessFailed as e:
        raise RenderFailed(str(e)) from None
    found = _STATUS_RE.search(dom)
    status = html.unescape(found[1]) if found else ""
    if status.startswith("error: "):
        raise RenderFailed(f"the page reported an error: {status.removeprefix('error: ')}")
    if not _DONE_RE.fullmatch(status):
        raise RenderFailed(f"the page did not finish rendering (status '{status}')")
    return _read_report(dom)
