"""What a page of MIT OpenCourseWare holds: its title, its videos, their captions and its links.

The videos lie on YouTube; the caption files lie on ocw.mit.edu itself, which also answers where
YouTube does not. yt-dlp's own reader of the site does not know the pages it has now. Nothing is
asked for here: ``url.py`` fetches the page.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urldefrag, urljoin, urlsplit

HOST = "ocw.mit.edu"

# ".mp4", ".pdf" at the end of a path; the dot of "session-2.5" begins no suffix.
_SUFFIX = re.compile(r"\.([0-9]?[A-Za-z][A-Za-z0-9]{0,4})$")
_PAGE_SUFFIXES = ("htm", "html")
# A YouTube video's address in its forms. "videoseries" (a playlist) and "live_stream" (a channel)
# are as long as an id and are none.
_YOUTUBE = re.compile(
    r"(?<![\w-])(?:youtube(?:-nocookie)?\.com/(?:embed/|watch\?v=)|youtu\.be/)"
    r"(?!videoseries|live_stream)([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])"
)
# The page of one resource: a video, a paper, a program.
_RESOURCE_PATH = re.compile(r"/resources/[^/]")
# How the text of a link to a paper ends: "PDF", "Notes (PDF)", "Notes (PDF - 1.1MB)".
_FILE_TYPES = "PDF|ZIP|DOC|XLS|PPT|PY|TXT|CSV"
_FILE_LINK = re.compile(rf"(?:{_FILE_TYPES})|.*\((?:{_FILE_TYPES})(?: - [^()]*)?\)", re.IGNORECASE)
# Every title ends in the course, its department and the site.
_TITLE_TAIL = 3


@dataclass(frozen=True)
class CoursePage:
    title: str | None
    videos: tuple[str, ...]                        # YouTube ids, each once
    captions: tuple[tuple[str | None, str], ...]   # (language, address) of each track
    links: tuple[tuple[str, str], ...]             # (text, address) of each page under /resources/, each once


def is_course_page(address: str) -> bool:
    """Whether ``address`` is a page of the site, and not a file such as a video or a paper."""
    try:
        parts = urlsplit(address.strip())
        host = parts.hostname
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or host != HOST:  # urlsplit gives both in lower case
        return False
    suffix = _SUFFIX.search(parts.path.rstrip("/"))
    return suffix is None or suffix[1].lower() in _PAGE_SUFFIXES


def read_course_page(html: str, address: str) -> CoursePage:
    """Read the page ``html``, which came from ``address`` in the end, after all redirects."""
    reader = _Reader(address)
    reader.feed(html)
    reader.close()
    reader.end_link()
    return CoursePage(
        title=_lecture_title(reader.title),
        videos=tuple(reader.videos),
        captions=tuple(reader.captions),
        links=tuple((text, to) for to, text in reader.links.items()),
    )


def _one_line(pieces: list[str]) -> str:
    return " ".join("".join(pieces).split())


def _lecture_title(pieces: list[str]) -> str | None:
    """The title without the course, its department and the site."""
    parts = _one_line(pieces).split(" | ")
    return " | ".join(parts[:-_TITLE_TAIL] or parts[:1]) or None


class _Reader(HTMLParser):
    """Collects the parts of a page as its tags go by."""

    def __init__(self, address: str) -> None:
        super().__init__()
        self.address = address
        self.title: list[str] = []
        self.videos: dict[str, None] = {}   # an ordered set of ids
        self.captions: list[tuple[str | None, str]] = []
        self.links: dict[str, str] = {}     # address -> text
        self._open: set[str] = set()        # which of the elements below are open
        self._video_known = False           # whether the open <video> has given its id
        self._link: str | None = None       # the address of the open link
        self._link_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        given = {name: value or "" for name, value in attrs}
        if tag in ("title", "svg", "script", "style", "video"):
            self._open.add(tag)
        if tag == "video":
            self._video_known = self._add_video(given.get("data-setup", ""))
        elif tag == "iframe" and not ("video" in self._open and self._video_known):
            # Outside a <video>, or for a player that names no video itself.
            self._video_known = self._add_video(given.get("src", ""))
        elif tag == "track" and given.get("kind", "subtitles").lower() in ("captions", "subtitles"):
            if file := self._resolve(given.get("src")):
                self.captions.append((given.get("srclang") or None, file))
        elif tag == "a":
            self.end_link()
            to = self._resolve(given.get("href"))
            if to and is_course_page(to) and _RESOURCE_PATH.search(urlsplit(to).path):
                self._link = to

    def handle_endtag(self, tag: str) -> None:
        self._open.discard(tag)
        if tag == "a":
            self.end_link()

    def handle_data(self, data: str) -> None:
        if "title" in self._open:
            if "svg" not in self._open:  # a drawing has a title of its own
                self.title.append(data)
        elif self._link is not None and not self._open & {"script", "style"}:
            self._link_text.append(data)

    def end_link(self) -> None:
        """Keep the open link, unless it is one to a paper; the first text of an address counts."""
        if self._link is not None:
            text = _one_line(self._link_text)
            if not _FILE_LINK.fullmatch(text) and not self.links.get(self._link):
                self.links[self._link] = text
        self._link, self._link_text = None, []

    def _add_video(self, text: str) -> bool:
        """Add the YouTube video that ``text`` names; whether it names one."""
        found = _YOUTUBE.search(text.replace("\\/", "/"))  # JSON may write a slash as \/
        if found:
            self.videos[found[1]] = None
        return found is not None

    def _resolve(self, address: str | None) -> str | None:
        """The full form of an address on the page, without its fragment."""
        if not address:
            return None
        try:
            return urldefrag(urljoin(self.address, address.strip())).url
        except ValueError:  # an address that cannot be split
            return None
