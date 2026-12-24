"""A video URL to a transcript: captions first, then (only with consent) audio and ASR.

yt-dlp is used without cookies or credentials of any kind, so only what is reachable
without signing in is reached. Only audio is ever downloaded, into a temp folder that is
removed when the run ends. Whether to download it is the learner's decision: the
public_video_audio switch and its recorded consent are the only gate, for every address.

A lecture page of MIT OpenCourseWare (``ocw.py`` reads it) stands for the one video it holds:
its own caption file comes first, and the rest is as for that video's address on YouTube.
"""

from __future__ import annotations

import dataclasses
import itertools
import re
import sys
from pathlib import Path
from typing import Iterator
from urllib.parse import parse_qs, urlsplit

import yt_dlp
from yt_dlp.networking.exceptions import HTTPError, TransportError

from tutor_any_lecture import asr, ffmpeg

from ..citations import plain_address, time_link_platform
from ..config import use_system_certificates
from ..profile import PUBLIC_VIDEO_AUDIO_NOTICE, ConsentRequired, Profile, has_audio_consent
from ..rolling import is_rolling, unroll
from ..slides import load_pages, slide_terms
from ..source import SourceInfo, slide_digests, url_without_tokens
from ..transcript import (
    NO_SPEECH,
    AcquireError,
    EmptyTranscript,
    Health,
    Segment,
    Transcript,
    health,
    parse_srt,
    parse_vtt,
    primary_subtag,
)
from ..unit import UnitPaths, refuse_overwrite
from .local import temp_dir
from .ocw import CoursePage, is_course_page, read_course_page

# Every options dict starts from these (through _opts), so yt-dlp writes nothing on stdout
# (the CLI prints exactly one JSON object there) and never expands a playlist.
_BASE_OPTS = {
    "quiet": True,
    "no_warnings": True,
    "noprogress": True,
    "logtostderr": True,
    "noplaylist": True,
    # yt-dlp's command line tries again as often; used as a library it would not try again at all.
    "retries": 10,
    "fragment_retries": 10,
    # With yt-dlp's own numbers a site out of reach holds the command for longer than many agents wait.
    "socket_timeout": 15,
    "extractor_retries": 1,
    # certifi comes along with yt-dlp; without this it would replace the system's certificates and SSL_CERT_FILE.
    "compat_opts": {"no-certifi"},
}
# The JavaScript runtimes yt-dlp may use for sites that need one; doctor accepts either.
# yt-dlp's own default enables deno only.
_JS_RUNTIMES = ("deno", "node")
# For what is only nice to have: ten seconds at the most for a YouTube that cannot be reached.
_HURRY = {"socket_timeout": 5, "extractor_retries": 0}

_YOUTUBE_ADDRESS = "https://www.youtube.com/watch?v={}"
# How many of a course page's links a message names.
_LINKS_NAMED = 50

# Extractor keys (compared without letter case, by prefix) of lecture-capture and meeting
# platforms. They are recognised for one purpose only: such an address may carry an access
# token, so it is stored in source.json without one. The audio rung treats them like any site.
CAPTURE_PLATFORMS = ("panopto", "kaltura", "mediasite", "echo360", "yuja", "opencast", "zoom")
# The same platforms recognised by address, for the ones yt-dlp has no extractor for and
# for self-hosted sites that resolve to the generic extractor: a host or path containing
# one of these words, or a Zoom host (the bare word "zoom" would also match unrelated sites).
CAPTURE_ADDRESS_WORDS = ("panopto", "kaltura", "mediasite", "echo360", "yuja", "opencast")
ZOOM_HOSTS = ("zoom.us", "zoom.com", "zoomgov.com")


class _Warnings:
    """A logger for yt-dlp that keeps its warnings, which ``no_warnings`` would swallow, and prints nothing."""

    def __init__(self) -> None:
        self.warnings: list[str] = []

    def warning(self, message: str) -> None:
        self.warnings.append(message)

    def debug(self, message: str) -> None:
        pass

    def error(self, message: str) -> None:
        pass  # raised as well


def _opts(**extra) -> dict:
    """A fresh options dict for one yt-dlp call (yt-dlp may edit the runtimes dict in place).

    Every call has a logger, so yt-dlp never prints its errors itself: they may advise cookies.
    """
    return {**_BASE_OPTS, "js_runtimes": {name: {} for name in _JS_RUNTIMES}, "logger": _Warnings(), **extra}


def _is_capture_address(address) -> bool:
    """True when ``address`` points at a lecture-capture or meeting platform."""
    if not isinstance(address, str) or not address.strip():
        return False
    try:
        parts = urlsplit(address.strip())
        host, path = (parts.hostname or "").lower(), parts.path.lower()
    except ValueError:
        # An address urlsplit cannot read: search all of it rather than let it through.
        host = path = address.lower()
    if any(word in host or word in path for word in CAPTURE_ADDRESS_WORDS):
        return True
    return any(host == zoom or host.endswith("." + zoom) for zoom in ZOOM_HOSTS)


def is_capture_platform(url: str, info: dict) -> bool:
    """True when the run reaches a lecture-capture or meeting platform.

    Decided by the extractor yt-dlp chose, or by an address: the URL the learner gave and
    the metadata's ``webpage_url`` and ``original_url``.
    """
    key = (info.get("extractor_key") or info.get("extractor") or "").lower()
    if key.startswith(CAPTURE_PLATFORMS):
        return True
    return any(_is_capture_address(a) for a in (url, info.get("webpage_url"), info.get("original_url")))


_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://")
# Colour codes yt-dlp may put around "ERROR:" when stderr is a terminal.
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
# yt-dlp's advice to use an option of its command line, which a learner does not have, or to hand
# over cookies, which this tool never takes.
_ADVICE = re.compile(r"(?<![\w-])--[A-Za-z]|\byt-dlp -U\b|\bcookies\b", re.IGNORECASE)
# What stands in front of yt-dlp's messages: the site and often the video, "[TikTok] 1:". A word without
# the colon is the reason itself: "[generic] Unavailable".
_ONLY_TAG = re.compile(r"\[[^\]]+\](?: \S+:)?")
# What yt-dlp puts behind an error that it did not expect; advice for its developers follows.
_BUG_REPORT = "; please report this issue on"
# yt-dlp names this option when a video asks for a passcode or a password of its own.
_PASSCODE_OPTION = "--video-password"
_PASSCODE_REASON = (
    "it asks for a passcode, and tutor-any-lecture never takes one: open it in the browser and provide the file, "
    "or a transcript file"
)


class NeedsUserFile(Exception):
    """No usable captions, and no audio may or can be downloaded."""

    def __init__(self, message: str | None = None) -> None:
        super().__init__(
            message
            or "No usable captions for this video. Ways forward: provide the video or audio file, "
            "provide a transcript file, or enable public_video_audio in the profile."
        )


# When there are manual tracks in several languages and nothing says which one is spoken: the
# line for a track that was taken all the same, and the message when none was.
_TOOK_A_GUESS = (
    "the video does not say its language: took the {taken} captions of {tracks}; if another language is spoken, "
    "run tutor-any-lecture profile set lecture_language CODE, then this command again with --force"
)
_NAME_THE_LANGUAGE = (
    "This video does not say its language, and it has captions in several: {tracks}. Ways forward: name the "
    "language that is spoken with tutor-any-lecture profile set lecture_language CODE and rerun; or provide "
    "the video or audio file, or a transcript file."
)

# yt-dlp's own sentence is never shown: it advises to hand over cookies.
_SIGN_IN_CAPTIONS = (
    "This site shows this video's captions only to viewers who are signed in, and tutor-any-lecture never signs in. "
    "Ways forward: provide a transcript file, provide the video or audio file, or enable public_video_audio in the "
    "profile."
)

# The ways forward when the audio download itself failed: the switch is already on.
_FILE_WAYS = "Ways forward: provide the video or audio file, or provide a transcript file."
# How yt-dlp says that a site offers no sound without the picture.
_NO_SUCH_FORMAT = "Requested format is not available"
_NO_SOUND_TRACK = (
    "This address has no sound track of its own, only the whole video, which tutor-any-lecture never downloads. "
    + _FILE_WAYS
)
# When a course page's own captions are not healthy and there is nothing to compare them with.
_YOUTUBE_NOT_ASKED = (
    "the page's own captions are not healthy, and YouTube could not be asked for better ones ({reason})"
)
# How often the sound is asked for, in all, when its server answers 403: YouTube now and then refuses
# an address that its page has just handed out.
_SOUND_GOES = 3


# --- caption choice ----------------------------------------------------------


def _is_site_made(key: str) -> bool:
    """True for a track the site made itself although yt-dlp lists it as manual (Bilibili's "ai-zh")."""
    return key.lower().startswith("ai-")


def _match(wanted: str, keys) -> str | None:
    """The key equal to ``wanted``, else the first key (sorted) with the same primary subtag.

    A track the site made itself comes after the others.
    """
    keys = list(keys)
    if wanted in keys:
        return wanted
    tag = primary_subtag(wanted)
    if tag is None:
        return None
    for key in sorted(keys, key=lambda k: (_is_site_made(k), k)):
        if primary_subtag(key) == tag:
            return key
    return None


def _is_translation(entries) -> bool:
    # YouTube serves machine translations of the original track with a tlang parameter.
    return any("tlang" in parse_qs(urlsplit(e.get("url") or "").query) for e in entries or [])


def _track_url(entries) -> str:
    entries = entries or []
    for e in entries:
        if e.get("ext") == "vtt":
            return e.get("url") or ""
    return (entries[0].get("url") or "") if entries else ""


# What yt-dlp lists among a video's subtitles although viewers wrote it.
_VIEWER_COMMENTS = ("danmaku", "live_chat", "comments")


def _manual_tracks(info: dict) -> dict:
    """The owner's caption tracks: ``subtitles`` without viewers' comments."""
    return {k: v for k, v in (info.get("subtitles") or {}).items() if k not in _VIEWER_COMMENTS}


def _named_language(info: dict, lecture_language: str) -> str | None:
    """The language the profile names, else the video, else its only original automatic track,
    else the one language that all its manual tracks are variants of (zh-Hans, zh-Hant); or None.
    """
    if lecture_language != "auto":
        return lecture_language
    if info.get("language"):
        return info["language"]
    origs = [k for k in info.get("automatic_captions") or {} if k.endswith("-orig")]
    if len(origs) == 1:
        return origs[0][: -len("-orig")]
    # A track without a language counts as None, which leaves the question open.
    tags = {primary_subtag(k) for k in _manual_tracks(info)}
    return tags.pop() if len(tags) == 1 else None


def pick_caption(info: dict, lecture_language: str) -> tuple[str, str, str] | None:
    """Choose a caption track as ``(kind, lang, url)``; ``None`` when nothing fits.

    A manual track ("cc") must match the target language. When nothing names one (see
    ``_named_language``) that is English, a guess, and a track the site made itself does
    not count for it: it may be a machine translation. When none matches, the video
    declares no language and there is exactly one manual track, that track is used
    whatever its language. An automatic track ("auto") must not be
    a translation; the original-language track wins even when it differs from
    ``lecture_language``.
    """
    subs = _manual_tracks(info)
    auto = info.get("automatic_captions") or {}
    info_lang = info.get("language")
    named = _named_language(info, lecture_language)
    target = named or "en"

    key = _match(target, subs if named else [k for k in subs if not _is_site_made(k)])
    if key is None and not info_lang and len(subs) == 1:
        key = next(iter(subs))
    if key is not None:
        return ("cc", key, _track_url(subs[key]))

    originals = {k: v for k, v in auto.items() if not _is_translation(v)}
    key = f"{target}-orig"
    if key not in originals:
        key = _match(info_lang, originals.keys()) if info_lang else None
    if key is not None:
        return ("auto", key, _track_url(originals[key]))
    return None


# --- yt-dlp calls ------------------------------------------------------------


def _reason(error: Exception) -> str:
    """yt-dlp's message on one line, without colour codes or a leading "ERROR: ".

    It ends before the first sentence that advises cookies or an option of yt-dlp's command
    line. When that is the very first one, the part of it before the advice is kept: up to the
    last "; " there, else up to the last ", " or ": ". The error's class name when nothing is
    left, or only yt-dlp's own tag ("[TikTok] 1:"). A video with a passcode gets a sentence of
    our own: yt-dlp's advises, in the same sentence, to hand the passcode over.
    """
    text = " ".join(_ANSI.sub("", str(error)).split()).removeprefix("ERROR: ")
    if _PASSCODE_OPTION in text:
        return _PASSCODE_REASON
    text = text.partition(_BUG_REPORT)[0]
    kept = " ".join(itertools.takewhile(lambda s: not _ADVICE.search(s), re.split(r"(?<=\.) ", text)))
    cut = ""  # the mark that stood between the reason and the advice
    if not kept and (advice := _ADVICE.search(text)):
        before = text[: advice.start()]
        # "; " first: what follows it may be advice with a comma of its own ("; see …, and try --x").
        reason = re.match(r"(.*)(;) ", before) or re.match(r"(.*)([,:]) ", before)
        kept, cut = reason.groups() if reason else ("", "")
    if not kept or _ONLY_TAG.fullmatch(kept) or _ONLY_TAG.fullmatch(kept + cut):
        return type(error).__name__
    return kept


def _reported(error: BaseException) -> BaseException | None:
    """The exception that a DownloadError reports, or None."""
    exc_info = getattr(error, "exc_info", None)
    return exc_info[1] if exc_info else None


def _chain(error: BaseException) -> Iterator[BaseException]:
    """``error``, the exception it reports, and the causes behind that one, each once."""
    seen: list[BaseException] = []
    step = error
    while isinstance(step, BaseException) and not any(step is s for s in seen):
        yield step
        seen.append(step)
        # yt-dlp's exceptions keep their cause, which may be a text, in an attribute of their own.
        cause = getattr(step, "cause", None)
        behind = cause if isinstance(cause, BaseException) else step.__cause__
        step = (_reported(error) or behind) if step is error else behind


def _with_scheme(url: str) -> str:
    """``url`` with https:// in front when it was given without a scheme."""
    url = url.strip()
    return url if _SCHEME.match(url) else "https://" + url.removeprefix("//")


def _host(url: str) -> str:
    """The host of ``url``, or ``url`` itself when it has none that can be read."""
    try:
        return urlsplit(_with_scheme(url)).hostname or url
    except ValueError:
        return url


def _unreadable(url: str, error: Exception) -> AcquireError:
    """What to say of a page that could not be read."""
    # The type itself: a certificate, a proxy or an answer cut short says more in its own words.
    if any(type(e) is TransportError for e in _chain(error)):
        return AcquireError(f"could not read the video page: {_host(url)} cannot be reached from this network")
    return AcquireError(f"could not read the video page: {_reason(error)}")


def _try_caption(url: str, kind: str, lang: str, duration: float | None) -> tuple[list[Segment], Health] | None:
    """Download one caption track; return its segments and health (healthy or not).

    ``None`` when nothing usable came back: a download error, no caption file, no cues.
    """
    with temp_dir() as tmp:
        opts = _opts(
            skip_download=True,
            subtitleslangs=[lang],
            subtitlesformat="vtt",
            outtmpl=str(tmp / "%(id)s.%(ext)s"),
            # Exactly one of the two: with both, yt-dlp prefers the manual track,
            # and the fallback to the automatic one would fetch the broken track again.
            **{("writesubtitles" if kind == "cc" else "writeautomaticsub"): True},
        )
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([url])
        except yt_dlp.utils.DownloadError:
            return None
        # VTT is asked for; a track that has no VTT form may still come back as SRT.
        vtt, srt = sorted(tmp.glob("*.vtt")), sorted(tmp.glob("*.srt"))
        if vtt:
            segments = parse_vtt(vtt[0].read_bytes().decode("utf-8-sig"))
        elif srt:
            segments = parse_srt(srt[0].read_bytes().decode("utf-8-sig"))
        else:
            return None
    if kind == "auto" or is_rolling(segments):
        segments = unroll(segments)
    if not segments:
        return None
    return segments, health(segments, duration)


# --- a page of MIT OpenCourseWare ---------------------------------------------


def _fetch(address: str) -> tuple[bytes, str]:
    """What ``address`` answers, and the address it came from in the end.

    Through yt-dlp's connection, so that proxies and certificates work as for every other page.
    """
    use_system_certificates()
    with yt_dlp.YoutubeDL(_opts()) as ydl, ydl.urlopen(address) as answer:
        return answer.read(), answer.url


def _course_page(address: str) -> CoursePage:
    """The course page at ``address``; one that does not hold exactly one video is refused."""
    try:
        content, final = _fetch(address)
    except (yt_dlp.utils.YoutubeDLError, ValueError) as e:
        raise _unreadable(address, e) from e
    page = read_course_page(content.decode("utf-8", errors="replace"), final)
    if len(page.videos) == 1:
        return page
    if page.videos:
        said = f"holds {len(page.videos)} videos; pass the address of one video's own page"
    else:
        said = "holds no video; pass the address of a lecture's own page"
    lines = [" ".join(filter(None, ("-", text, to))) for text, to in page.links[:_LINKS_NAMED]]
    if len(page.links) > _LINKS_NAMED:
        lines.append(f"- and {len(page.links) - _LINKS_NAMED} more")
    raise AcquireError("\n".join([f"this OpenCourseWare page {said}{'. It links to:' if lines else ''}", *lines]))


def _own_captions(page: CoursePage) -> tuple[str | None, list[Segment]] | None:
    """The page's caption file as ``(language, segments)``.

    None when the page has no track or several, and when the file cannot be fetched or holds no cues.
    """
    if len(page.captions) != 1:
        return None
    ((language, address),) = page.captions
    try:
        segments = parse_vtt(_fetch(address)[0].decode("utf-8-sig"))
    except (yt_dlp.utils.YoutubeDLError, ValueError):
        return None
    if is_rolling(segments):
        segments = unroll(segments)
    return (language, segments) if segments else None


def _is_refusal(error: yt_dlp.utils.DownloadError) -> bool:
    """Whether the server answered 403 (Forbidden)."""
    answer = _reported(error)
    return isinstance(answer, HTTPError) and answer.status == 403


def _download_sound(url: str, folder: Path) -> Path:
    """The audio stream of ``url``, downloaded into a folder of its own under ``folder``.

    When its server refuses it, it is asked for again from the page on, which gives it a new
    address: ``_SOUND_GOES`` times in all.
    """
    for go in itertools.count(1):
        dl = folder / f"dl{go}"  # a new one each time, so that yt-dlp does not go on with a cut-off file
        # Audio only: no "/best" fallback that could select a stream with video.
        opts = _opts(format="bestaudio", outtmpl=str(dl / "%(id)s.%(ext)s"))
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([url])
        except yt_dlp.utils.DownloadError as e:
            if go < _SOUND_GOES and _is_refusal(e):
                continue
            reason = _reason(e)
            # The switch is on here, so the ways forward offered are the two files only.
            if _NO_SUCH_FORMAT in reason:
                raise NeedsUserFile(_NO_SOUND_TRACK) from None
            raise NeedsUserFile(f"The audio download failed ({reason}). {_FILE_WAYS}") from None
        files = sorted(p for p in dl.iterdir() if p.is_file()) if dl.is_dir() else []
        if not files:
            raise NeedsUserFile(f"The audio download left no file. {_FILE_WAYS}")
        return files[0]


def _asr_from_audio(
    url: str, unit: Path, profile: Profile, duration: float | None, budget_minutes: float | None
) -> Transcript:
    """Download the audio stream only, transcribe it, and delete it."""
    # Before the download: with no usable backend or no model, the sound is not asked for.
    backend, model = asr.resolve_backend()
    asr.fetch_model(backend, model)
    with temp_dir() as tmp:
        sound = _download_sound(url, tmp)
        # Outside the download's folder, so it cannot collide with a download that is itself a .wav.
        wav = tmp / "audio.wav"
        ffmpeg.extract_audio(sound, wav)
        language = None if profile.lecture_language == "auto" else profile.lecture_language
        return asr.transcribe(
            wav,
            language,
            slide_terms(load_pages(unit)),
            asr.default_budget_minutes(duration) if budget_minutes is None else budget_minutes,
            backend=backend,
            model=model,
        )


# --- the adapter -------------------------------------------------------------


def _metadata(url: str, **options) -> tuple[dict, list[str]]:
    """The video page's metadata, read without downloading anything, and yt-dlp's warnings.

    A playlist and a file are refused. ``options`` go to yt-dlp.
    """
    use_system_certificates()
    # yt-dlp refuses a file address too, with advice that this command cannot follow.
    if url.strip().lower().startswith("file:"):
        raise AcquireError("this is a file on this computer, not a video page: use acquire local --file with its path")
    logger = _Warnings()
    try:
        # "in_playlist": a playlist page comes back with its entries unresolved, so the
        # refusal below costs one request. Only this call; the downloads never list entries.
        # "writesubtitles": many extractors (Bilibili, Panopto, PeerTube) list the owner's
        # caption tracks only when asked to; with download=False nothing is written.
        with yt_dlp.YoutubeDL(_opts(extract_flat="in_playlist", writesubtitles=True, logger=logger, **options)) as ydl:
            info = ydl.extract_info(url, download=False)
    except (yt_dlp.utils.YoutubeDLError, ValueError) as e:
        # Wider than DownloadError: yt-dlp passes on, as they are, an address it has no handler
        # for (a RequestError) and one that cannot be split (a ValueError).
        raise _unreadable(url, e) from e
    # Before any caption or audio download: one unit holds one video.
    if info.get("_type") == "playlist" or "entries" in info:
        raise AcquireError("this URL is a playlist; pass the URL of one video")
    return info, logger.warnings


def _metadata_in_a_hurry(url: str) -> tuple[dict, list[str]] | None:
    """``_metadata`` for a run that can do without it; None when it cannot be read soon."""
    try:
        return _metadata(url, **_HURRY)
    except Exception:  # whatever it is, a fault inside yt-dlp included, the run goes on
        return None


def _captions_need_sign_in(info: dict, warnings: list[str]) -> bool:
    """Whether the page lists no captions and one of ``warnings`` says that they need a sign-in."""
    if _manual_tracks(info) or info.get("automatic_captions"):
        return False
    return any(
        any(word in text for word in ("subtitle", "caption"))
        and any(word in text for word in ("logged in", "log in", "login"))
        for text in (warning.lower() for warning in warnings)
    )


def url_info(url: str) -> dict:
    """What ``acquire url --info`` prints: the video's title and caption tracks. Writes nothing.

    ``manual_captions`` lists the language codes of the owner's tracks (sorted);
    ``automatic_captions`` says whether the site made any automatic track, and
    ``captions_need_sign_in`` whether it shows its captions to signed-in viewers only.
    For a course page the title is the page's and its captions count as the owner's; what only
    YouTube knows is None when YouTube cannot be read.
    """
    url = plain_address(url)
    if is_course_page(_with_scheme(url)):
        page = _course_page(_with_scheme(url))
        info, warnings = _metadata_in_a_hurry(_YOUTUBE_ADDRESS.format(page.videos[0])) or ({}, [])
        own = {language: [] for language, _ in page.captions if language}
        info = {**info, "title": page.title or info.get("title"), "subtitles": {**own, **(info.get("subtitles") or {})}}
    else:
        info, warnings = _metadata(url)
    return {
        "title": info.get("title"),
        "duration": info.get("duration"),
        "uploader": info.get("uploader"),
        "manual_captions": sorted(_manual_tracks(info)),
        "automatic_captions": bool(info.get("automatic_captions")),
        "captions_need_sign_in": _captions_need_sign_in(info, warnings),
    }


def _stored_url(url: str, info: dict) -> str | None:
    """The address for source.json: the learner's, or the watch page's when only that one takes a time.

    A capture platform's address may carry an access token: it is stored cleaned.
    """
    if is_capture_platform(url, info):
        return url_without_tokens(url)
    page = info.get("webpage_url")
    if page and time_link_platform(url) is None and time_link_platform(page) is not None:
        return page
    return url


def acquire_url(
    url: str, unit: Path, profile: Profile, force: bool, budget_minutes: float | None = None
) -> Health:
    url = plain_address(url)
    paths = UnitPaths(unit)
    # The guard comes first, before yt-dlp is touched; it keys on transcript.json only.
    refuse_overwrite(unit, force)

    page = own = read = None
    only_the_page = False  # whether the page's own captions are all there is: YouTube cannot be read
    if is_course_page(_with_scheme(url)):
        page = _course_page(_with_scheme(url))
        url = _YOUTUBE_ADDRESS.format(page.videos[0])
        own = _own_captions(page)
        if own is not None:
            # YouTube is needed for the length only; without one the captions are taken all the same.
            read = _metadata_in_a_hurry(url)
            if read is None and not health(own[1], None).ok:
                try:
                    read = _metadata(url)  # with patience: now its captions or its sound are wanted
                except Exception as e:  # as in _metadata_in_a_hurry, the run goes on
                    only_the_page = True
                    print(_YOUTUBE_NOT_ASKED.format(reason=_reason(e)), file=sys.stderr)
            if read is None:
                read = {"extractor_key": "Youtube"}, []
    info, warnings = read or _metadata(url)
    if page is not None and page.title:
        info["title"] = page.title
    duration = info.get("duration")
    stored_url = _stored_url(url, info)

    # Caption rungs: a course page's own file, the picked track, then (after a broken manual
    # track) the original-language automatic track. Each tried track is (kind, lang, segments, health).
    tried: list[tuple[str, str | None, list[Segment], Health]] = []
    if own is not None:
        tried.append(("cc", *own, health(own[1], duration)))
    own_is_healthy = bool(tried) and tried[0][3].ok
    pick = None if own_is_healthy else pick_caption(info, profile.lecture_language)
    # Manual tracks in several languages, and nothing says which one is spoken: the learner is told.
    manual = sorted(_manual_tracks(info))
    named = _named_language(info, profile.lecture_language)
    guessing = len(manual) > 1 and named is None
    tracks = ", ".join(manual)
    no_captions = NeedsUserFile()
    if guessing and pick is None:
        no_captions = NeedsUserFile(_NAME_THE_LANGUAGE.format(tracks=tracks))
    elif _captions_need_sign_in(info, warnings):
        no_captions = NeedsUserFile(_SIGN_IN_CAPTIONS)
    if pick is not None:
        result = _try_caption(url, pick[0], pick[1], duration)
        if result is not None:
            tried.append((pick[0], pick[1], *result))
        if pick[0] == "cc" and not (tried and tried[-1][3].ok):
            # The language goes along: it may be known from the manual tracks alone.
            pick = pick_caption({**info, "subtitles": {}}, named or profile.lecture_language)
            result = _try_caption(url, pick[0], pick[1], duration) if pick is not None else None
            if result is not None:
                tried.append((pick[0], pick[1], *result))

    def keep(track: tuple[str, str | None, list[Segment], Health]) -> Health:
        kind, lang, segments, h = track
        _write(paths, info, stored_url, duration, Transcript(segments, primary_subtag(lang)), kind, h)
        # A course page's own file was not chosen among the video's tracks.
        if guessing and kind == "cc" and not (own is not None and segments is own[1]):
            print(_TOOK_A_GUESS.format(taken=lang, tracks=tracks), file=sys.stderr)
        return h

    healthy = [t for t in tried if t[3].ok]
    if healthy:
        return keep(healthy[0])

    # The audio rung, when the learner switched it on; no platform is refused. Otherwise, and
    # when the site that holds the sound cannot be read, the best unhealthy track is kept and
    # reported (the command exits 1); with no track at all the learner must bring a file.
    if profile.public_video_audio != "on" or only_the_page:
        if tried:
            return keep(max(tried, key=lambda t: t[3].coverage))
        raise no_captions
    if not has_audio_consent(profile):
        # Switched on by hand in profile.yaml, without the notice: show it now.
        raise ConsentRequired(PUBLIC_VIDEO_AUDIO_NOTICE)
    transcript = _asr_from_audio(url, unit, profile, duration, budget_minutes)
    if not transcript.segments:
        raise EmptyTranscript(NO_SPEECH)
    h = health(transcript.segments, duration)
    _write(paths, info, stored_url, duration, transcript, "asr", h)
    return h


def _write(
    paths: UnitPaths,
    info: dict,
    url: str | None,
    duration: float | None,
    transcript: Transcript,
    acquisition: str,
    h: Health,
) -> None:
    paths.ensure()
    paths.transcript.write_text(transcript.to_json(), encoding="utf-8", newline="\n")
    versions = {"yt-dlp": yt_dlp.version.__version__}
    if acquisition == "asr":
        # The device asr.transcribe reports: "cuda", "cpu" or "mlx".
        versions["asr_device"] = getattr(transcript, "device", None)
    SourceInfo(
        kind="url",
        title=info.get("title") or url or "",
        url=url,
        platform=(info.get("extractor_key") or "").lower() or None,
        duration=duration,
        lecture_language=transcript.language,
        acquisition=acquisition,
        health=dataclasses.asdict(h),
        tool_versions=versions,
        inputs_sha256=slide_digests(paths.source),
    ).write(paths.source)
