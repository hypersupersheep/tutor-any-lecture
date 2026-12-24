import copy
import io
import json
import shutil
import sys
import types
import wave
from pathlib import Path

import pytest
import yt_dlp
from yt_dlp.networking.common import Response
from yt_dlp.networking.exceptions import CertificateVerifyError, HTTPError, RequestError, TransportError

from tutor_any_lecture import asr
from tutor_any_lecture.acquire import local as local_module
from tutor_any_lecture.acquire import url as url_module
from tutor_any_lecture.acquire.url import NeedsUserFile, acquire_url, pick_caption
from tutor_any_lecture.cli import main
from tutor_any_lecture.profile import PUBLIC_VIDEO_AUDIO_NOTICE, ConsentRequired, Profile
from tutor_any_lecture.source import url_without_tokens
from tutor_any_lecture.transcript import AcquireError, EmptyTranscript, Segment, Transcript
from tutor_any_lecture.unit import UnitPaths

BANNED = {"cookiefile", "cookiesfrombrowser", "username", "allow_unplayable_formats"}


# ---- local helpers ---------------------------------------------------------

def orig():
    """One original-language track entry (no tlang)."""
    return {"ext": "vtt", "url": "https://y/api/timedtext?v=x&fmt=vtt"}


def tl(lang):
    """One auto-translated track entry: its URL carries tlang."""
    return {"ext": "vtt", "url": f"https://y/api/timedtext?v=x&fmt=vtt&tlang={lang}"}


def info(subs=None, auto=None, lang=None, duration=600.0):
    return {
        "id": "vid",
        "title": "Synthetic lecture",
        "extractor_key": "Youtube",
        "duration": duration,
        "language": lang,
        "subtitles": subs or {},
        "automatic_captions": auto or {},
    }


def _ts(sec):
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}.000"


def make_vtt(n, step=10, length=9):
    """n cues; cue i runs from i*step to i*step+length seconds with the text 'line i'."""
    out = ["WEBVTT", ""]
    for i in range(n):
        out += [f"{_ts(i * step)} --> {_ts(i * step + length)}", f"line {i}", ""]
    return "\n".join(out)


GOOD_VTT = make_vtt(60)   # healthy for a 600 s video
SHORT_VTT = make_vtt(6)   # ends at 59 s of 600 s: fails health

# YouTube automatic-caption shape: a single-space payload line, <c> and
# timestamp tags, 10 ms filler cues, two-line rolling cues. Built from a list
# so the single-space lines survive editors.
YT_AUTO_VTT = "\n".join([
    "WEBVTT",
    "Kind: captions",
    "Language: en",
    "",
    "00:00:00.160 --> 00:00:02.389 align:start position:0%",
    " ",
    "hello<00:00:00.480><c> and</c><00:00:00.960><c> welcome</c><00:00:01.440><c> back</c>",
    "",
    "00:00:02.389 --> 00:00:02.399 align:start position:0%",
    "hello and welcome back",
    " ",
    "",
    "00:00:02.399 --> 00:00:04.710 align:start position:0%",
    "hello and welcome back",
    "today<00:00:02.880><c> we</c><00:00:03.360><c> study</c><00:00:03.840><c> graphs</c>",
    "",
    "00:00:04.710 --> 00:00:04.720 align:start position:0%",
    "today we study graphs",
    " ",
    "",
    "00:00:04.720 --> 00:00:07.000 align:start position:0%",
    "today we study graphs",
    "first<00:00:05.200><c> the</c><00:00:05.680><c> shortest</c><00:00:06.160><c> path</c>",
    "",
    "00:00:07.000 --> 00:00:07.010 align:start position:0%",
    "first the shortest path",
    " ",
    "",
])


class _FakeYDL:
    """Stands in for yt_dlp.YoutubeDL. State lives on the class; _install makes a fresh subclass per test."""

    info = {}
    info_error = None      # an exception the metadata call raises, or None
    warnings = ()          # what the metadata call warns of: to the logger alone, "no_warnings" swallows the rest
    captions = {}          # {(kind, key): vtt text}; kind is "cc" or "auto"
    caption_errors = set() # (kind, key) whose download raises DownloadError
    caption_ext = {}       # {(kind, key): "srt"}: the file extension written, "vtt" when absent
    audio_error = False    # True, the words of the error that the audio download ends in, or the error itself
    refusals = ()          # the errors of the first audio downloads, one each
    sounds_asked = 0       # how many audio downloads were asked for
    all_opts = []          # the options dict of every instance, in creation order
    last_opts = None       # == all_opts[-1]
    downloads = []         # paths of audio files written
    caption_requests = []  # (kind, key) of every caption download
    asked = []             # the address of every call, in order
    folders = []           # every folder a download was asked to write into
    pages = {}             # {address: text, (address after redirects, text) or an exception}, for urlopen
    opened = []            # the address of every urlopen, in order

    def __init__(self, params=None, *args, **kwargs):
        self.params = dict(params or {})
        type(self).all_opts.append(self.params)
        type(self).last_opts = self.params

    def _fail(self, message):
        """What the real one does: tell the logger, or stderr when there is none, and raise."""
        if self.params.get("logger") is not None:
            self.params["logger"].error(message)
        else:
            print(message, file=sys.stderr)
        raise yt_dlp.utils.DownloadError(message)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def extract_info(self, url, download=True, **kwargs):
        assert download is False, "the metadata call must pass download=False"
        type(self).asked.append(url)
        for warning in type(self).warnings:
            if self.params.get("logger") is not None:
                self.params["logger"].warning(warning)
        if type(self).info_error is not None:
            raise type(self).info_error
        return copy.deepcopy(type(self).info)

    def urlopen(self, address):
        type(self).opened.append(address)
        found = type(self).pages.get(address, answer(404))
        if isinstance(found, Exception):
            raise found
        final, text = found if isinstance(found, tuple) else (address, found)
        return Response(io.BytesIO(text.encode("utf-8")), final, {})

    def download(self, url_list):
        cls = type(self)
        cls.asked.extend(url_list)
        out = self.params["outtmpl"]
        folder = Path(out["default"] if isinstance(out, dict) else out).parent
        cls.folders.append(folder)
        folder.mkdir(parents=True, exist_ok=True)
        if self.params.get("skip_download"):
            want_cc = bool(self.params.get("writesubtitles"))
            want_auto = bool(self.params.get("writeautomaticsub"))
            assert want_cc != want_auto, "set exactly one of writesubtitles / writeautomaticsub"
            assert self.params.get("subtitlesformat") == "vtt"
            kind = "cc" if want_cc else "auto"
            for key in self.params["subtitleslangs"]:
                cls.caption_requests.append((kind, key))
                if (kind, key) in cls.caption_errors:
                    self._fail(f"ERROR: Unable to download video subtitles for {key!r}")
                text = cls.captions.get((kind, key))
                if text is not None:
                    ext = cls.caption_ext.get((kind, key), "vtt")
                    (folder / f"vid.{key}.{ext}").write_text(text, encoding="utf-8", newline="\n")
            return 0
        cls.sounds_asked += 1
        if cls.sounds_asked <= len(cls.refusals):
            raise cls.refusals[cls.sounds_asked - 1]
        if isinstance(cls.audio_error, Exception):
            raise cls.audio_error
        if cls.audio_error:
            self._fail("Requested format is not available" if cls.audio_error is True else cls.audio_error)
        path = folder / "vid.wav"
        with wave.open(str(path), "wb") as w:  # a real WAV, so the real extract_audio can read it
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(b"\x00\x00" * 3200)  # 0.2 s of silence
        cls.downloads.append(str(path))
        return 0


def _install(monkeypatch, info_dict, captions=None, audio_error=False, info_error=None, caption_errors=(),
             caption_ext=None, warnings=(), refusals=(), pages=None):
    class Fake(_FakeYDL):
        pass

    Fake.info = info_dict
    Fake.caption_ext = dict(caption_ext or {})
    Fake.info_error = info_error
    Fake.warnings = tuple(warnings)
    Fake.captions = dict(captions or {})
    Fake.caption_errors = set(caption_errors)
    Fake.audio_error = audio_error
    Fake.refusals, Fake.sounds_asked = tuple(refusals), 0
    Fake.pages, Fake.opened = dict(pages or {}), []
    Fake.all_opts, Fake.downloads, Fake.caption_requests, Fake.folders = [], [], [], []
    Fake.last_opts, Fake.asked = None, []
    monkeypatch.setattr(yt_dlp, "YoutubeDL", Fake)
    return Fake


@pytest.fixture
def fake_ydl(monkeypatch):
    """A 600 s video with one healthy manual English track."""
    return _install(monkeypatch, info(subs={"en": [orig()]}, lang="en"), {("cc", "en"): GOOD_VTT})


@pytest.fixture
def fake_ydl_no_caps(monkeypatch):
    """A 2400 s video with no caption tracks."""
    return _install(monkeypatch, info(lang="en", duration=2400.0))


@pytest.fixture
def fake_asr(monkeypatch):
    """Replaces asr.transcribe in-process: no child process, no model."""
    calls = []

    def fake(audio, language, initial_prompt, budget_minutes, backend=None, model=None):
        calls.append({
            "audio": str(audio),
            "audio_existed": Path(audio).exists(),
            "language": language,
            "initial_prompt": initial_prompt,
            "budget_minutes": budget_minutes,
        })
        return asr.AsrTranscript([Segment(i * 40.0, i * 40.0 + 39.0, f"line {i}") for i in range(60)], "en", device="mlx")

    fake.calls = calls
    monkeypatch.setattr(asr, "transcribe", fake)
    # acquire_url resolves the backend before any audio download; no real backend is needed here.
    monkeypatch.setattr(asr, "resolve_backend", lambda backend=None, model=None: ("fake", None))
    return fake


@pytest.fixture
def profile_on():
    # The switch is on and the consent date is recorded, as "profile set ... --i-understand" leaves it.
    return Profile(public_video_audio="on", public_video_audio_consent="2026-11-13")


@pytest.fixture
def profile_off():
    return Profile()


def read_source(unit):
    return json.loads(UnitPaths(unit).source.read_text(encoding="utf-8"))


# ---- pick_caption ----------------------------------------------------------

def test_prefers_manual_cc():
    assert pick_caption(info(subs={"en": [orig()]}, auto={"en-orig": [orig()]}), "auto")[0] == "cc"


def test_never_picks_translated():
    i = info(lang="zh", auto={"en": [tl("en")], "zh-orig": [orig()]})
    assert pick_caption(i, "auto")[1] == "zh-orig"


def test_only_translated_means_none():
    assert pick_caption(info(lang="zh", auto={"en": [tl("en")]}), "auto") is None


def test_manual_other_language_means_none():
    # The video declares its language, so a lone track in another language is not used.
    assert pick_caption(info(subs={"fr": [orig()]}, lang="en"), "en") is None


def test_manual_regional_variant_matches():
    assert pick_caption(info(subs={"en-GB": [orig()]}), "en")[:2] == ("cc", "en-GB")


def test_auto_target_inferred_from_single_orig():
    i = info(auto={"ja-orig": [orig()], "en": [tl("en")]})
    assert pick_caption(i, "auto")[:2] == ("auto", "ja-orig")


def test_original_auto_track_wins_over_lecture_language():
    i = info(lang="zh", auto={"zh-orig": [orig()], "en": [tl("en")]})
    assert pick_caption(i, "en")[:2] == ("auto", "zh-orig")


# ---- acquire_url -----------------------------------------------------------

def test_no_cookies_ever(fake_ydl, tmp_path, profile_on):
    acquire_url("https://y/x", tmp_path, profile_on, False)
    assert not (BANNED & set(fake_ydl.last_opts))
    assert fake_ydl.all_opts and all(not (BANNED & set(o)) for o in fake_ydl.all_opts)


def test_switch_off_needs_user_file(fake_ydl_no_caps, tmp_path, profile_off):
    with pytest.raises(NeedsUserFile):
        acquire_url("https://y/x", tmp_path, profile_off, False)
    assert fake_ydl_no_caps.downloads == []
    assert not UnitPaths(tmp_path).transcript.exists()


def test_switch_on_downloads_audio_then_deletes(fake_ydl_no_caps, fake_asr, tmp_path, profile_on):
    acquire_url("https://y/x", tmp_path, profile_on, False)
    assert fake_ydl_no_caps.downloads and all(not Path(p).exists() for p in fake_ydl_no_caps.downloads)
    assert all(not f.exists() for f in fake_ydl_no_caps.folders)
    assert all(not (BANNED & set(o)) for o in fake_ydl_no_caps.all_opts)
    call = fake_asr.calls[0]
    assert call["audio_existed"] and not Path(call["audio"]).exists()
    assert call["language"] is None and call["initial_prompt"] == "" and call["budget_minutes"] == 80.0


def test_audio_without_speech_says_so(monkeypatch, fake_ydl_no_caps, fake_asr, tmp_path, profile_on):
    monkeypatch.setattr(asr, "transcribe", lambda *args, **kwargs: asr.AsrTranscript([], "en", device="mlx"))
    with pytest.raises(EmptyTranscript) as caught:
        acquire_url("https://y/x", tmp_path, profile_on, False)
    assert str(caught.value) == (
        "speech recognition found no speech: check that this is the right recording and that it has sound"
    )
    assert fake_ydl_no_caps.downloads
    assert not UnitPaths(tmp_path).transcript.exists()


def test_audio_format_is_bestaudio_only(fake_ydl_no_caps, fake_asr, tmp_path, profile_on):
    h = acquire_url("https://y/x", tmp_path, profile_on, False)
    assert fake_ydl_no_caps.last_opts["format"] == "bestaudio"
    assert all(o["format"] == "bestaudio" for o in fake_ydl_no_caps.all_opts if "format" in o)
    src = read_source(tmp_path)
    assert h.ok and (src["kind"], src["acquisition"], src["lecture_language"]) == ("url", "asr", "en")
    assert src["tool_versions"]["asr_device"] == "mlx"


def test_no_audio_only_format_needs_user_file(monkeypatch, fake_asr, tmp_path, profile_on):
    fake = _install(monkeypatch, info(lang="en"), audio_error=True)
    with pytest.raises(NeedsUserFile):
        acquire_url("https://y/x", tmp_path, profile_on, False)
    assert fake.downloads == [] and fake_asr.calls == []
    assert fake.folders and all(not f.exists() for f in fake.folders)
    assert not UnitPaths(tmp_path).transcript.exists()


FAILED_AUDIO_TEXT = (
    "This address has no sound track of its own, only the whole video, which tutor-any-lecture never downloads. "
    "Ways forward: provide the video or audio file, or provide a transcript file."
)


def test_failed_audio_download_names_the_failure(tmp_cfg, monkeypatch, fake_asr, tmp_path, profile_on, capsys):
    _install(monkeypatch, info(lang="en"), audio_error=True)
    with pytest.raises(NeedsUserFile) as exc:
        acquire_url("https://y/x", tmp_path / "direct", profile_on, False)
    assert str(exc.value) == FAILED_AUDIO_TEXT
    assert "public_video_audio" not in str(exc.value)

    # Through the command, with the consent given the way the learner gives it.
    assert main(["profile", "set", "public_video_audio", "on", "--i-understand"]) == 0
    capsys.readouterr()
    assert main(["acquire", "url", "--url", "https://y/x", "--unit", str(tmp_path / "unit")]) == 3
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0]) == {"status": "needs_user_file", "message": FAILED_AUDIO_TEXT}


def test_empty_audio_download_names_the_failure(monkeypatch, fake_asr, tmp_path, profile_on):
    fake = _install(monkeypatch, info(lang="en"))

    class NoFile(fake):
        """The audio download ends without error and without a file."""

        def download(self, url_list):
            if self.params.get("skip_download"):
                return super().download(url_list)
            return 0

    monkeypatch.setattr(yt_dlp, "YoutubeDL", NoFile)
    with pytest.raises(NeedsUserFile) as exc:
        acquire_url("https://y/x", tmp_path, profile_on, False)
    assert str(exc.value) == (
        "The audio download left no file. Ways forward: provide the video or audio file, or provide a transcript file."
    )
    assert fake_asr.calls == []
    assert not UnitPaths(tmp_path).transcript.exists()


def test_broken_cc_falls_back_to_auto(monkeypatch, tmp_path, profile_off):
    fake = _install(
        monkeypatch,
        info(subs={"en": [orig()]}, auto={"en-orig": [orig()], "fr": [tl("fr")]}, lang="en"),
        {("cc", "en"): SHORT_VTT, ("auto", "en-orig"): GOOD_VTT},
    )
    h = acquire_url("https://y/x", tmp_path, profile_off, False)
    src = read_source(tmp_path)
    assert h.ok and src["acquisition"] == "auto" and src["lecture_language"] == "en"
    assert fake.caption_requests == [("cc", "en"), ("auto", "en-orig")]
    assert fake.downloads == []
    assert all(not f.exists() for f in fake.folders)
    t = Transcript.from_json(UnitPaths(tmp_path).transcript)
    assert t.language == "en" and len(t.segments) == 60


def test_url_refuses_overwrite(fake_ydl, tmp_path, profile_off):
    unit = tmp_path / "课程 资料" / "第1周"
    acquire_url("https://y/x", unit, profile_off, False)
    before = UnitPaths(unit).transcript.read_bytes()
    n = len(fake_ydl.all_opts)
    with pytest.raises(FileExistsError):
        acquire_url("https://y/x", unit, profile_off, False)
    assert len(fake_ydl.all_opts) == n  # yt-dlp was not touched the second time
    assert UnitPaths(unit).transcript.read_bytes() == before
    assert acquire_url("https://y/x", unit, profile_off, True).ok  # force overwrites


# ---- CLI -------------------------------------------------------------------

def test_cli_url_ok(tmp_cfg, fake_ydl, tmp_path, capsys):
    unit = tmp_path / "unit"
    assert main(["acquire", "url", "--url", "https://y/x", "--unit", str(unit)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "ok" and out["health"]["ok"] is True
    src = read_source(unit)
    assert (src["kind"], src["acquisition"], src["lecture_language"], src["url"]) == ("url", "cc", "en", "https://y/x")
    assert all(o.get("quiet") for o in fake_ydl.all_opts)


def test_cli_url_needs_user_file(tmp_cfg, fake_ydl_no_caps, tmp_path, capsys):
    assert main(["acquire", "url", "--url", "https://y/x", "--unit", str(tmp_path / "unit")]) == 3
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "needs_user_file"
    assert all(w in out["message"] for w in ("file", "transcript", "public_video_audio"))
    assert fake_ydl_no_caps.downloads == []


# ---- hardening -------------------------------------------------------------

def test_metadata_failure_is_acquire_error(monkeypatch, fake_asr, tmp_path, profile_on):
    error = yt_dlp.utils.DownloadError("ERROR: [youtube] abc: Video unavailable")
    fake = _install(monkeypatch, info(), info_error=error)
    with pytest.raises(AcquireError) as exc:
        acquire_url("https://y/x", tmp_path, profile_on, False)
    message = str(exc.value)
    assert len(message.splitlines()) == 1
    assert "Video unavailable" in message and "ERROR:" not in message
    assert message == "could not read the video page: [youtube] abc: Video unavailable"
    assert fake.folders == [] and not UnitPaths(tmp_path).transcript.exists()


def test_metadata_failure_reason_is_one_line(monkeypatch, fake_asr, tmp_path, profile_on):
    error = yt_dlp.utils.DownloadError("\x1b[0;31mERROR:\x1b[0m [youtube] abc:   Private video.\n  Sign in   if granted access")
    _install(monkeypatch, info(), info_error=error)
    with pytest.raises(AcquireError) as exc:
        acquire_url("https://y/x", tmp_path, profile_on, False)
    assert str(exc.value) == "could not read the video page: [youtube] abc: Private video. Sign in if granted access"


def test_cli_url_metadata_failure_is_error_json(tmp_cfg, monkeypatch, tmp_path, capsys):
    error = yt_dlp.utils.DownloadError("ERROR: [youtube] abc: Video unavailable")
    _install(monkeypatch, info(), info_error=error)
    unit = tmp_path / "unit"
    assert main(["acquire", "url", "--url", "https://y/x", "--unit", str(unit)]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    obj = json.loads(lines[0])
    assert obj["status"] == "error" and "Video unavailable" in obj["message"]
    assert not UnitPaths(unit).transcript.exists()


def test_playlist_url_is_refused(monkeypatch, fake_asr, tmp_path, profile_on):
    fake = _install(monkeypatch, {"_type": "playlist", "entries": [{"id": "a"}, {"id": "b"}]})
    with pytest.raises(AcquireError) as exc:
        acquire_url("https://y/playlist?list=x", tmp_path, profile_on, False)
    assert str(exc.value) == "this URL is a playlist; pass the URL of one video"
    assert fake.caption_requests == [] and fake.downloads == [] and fake.folders == []
    assert fake_asr.calls == []
    assert not UnitPaths(tmp_path).transcript.exists()


def test_entries_without_type_is_a_playlist(monkeypatch, fake_asr, tmp_path, profile_on):
    fake = _install(monkeypatch, {**info(subs={"en": [orig()]}, lang="en"), "entries": []})
    with pytest.raises(AcquireError, match="playlist"):
        acquire_url("https://y/x", tmp_path, profile_on, False)
    assert fake.folders == []


def test_auto_captions_are_unrolled_through_acquire_url(monkeypatch, tmp_path, profile_off):
    # YT_AUTO_VTT runs to 7 s, so a 7 s video keeps it healthy.
    _install(monkeypatch, info(auto={"en-orig": [orig()]}, lang="en", duration=7.0), {("auto", "en-orig"): YT_AUTO_VTT})
    assert acquire_url("https://y/x", tmp_path, profile_off, False).ok
    texts = [s.text for s in Transcript.from_json(UnitPaths(tmp_path).transcript).segments]
    assert texts == ["hello and welcome back", "today we study graphs", "first the shortest path"]
    assert all(a != b for a, b in zip(texts, texts[1:]))
    assert read_source(tmp_path)["acquisition"] == "auto"


def test_caption_download_error_falls_back_to_auto(monkeypatch, tmp_path, profile_off):
    fake = _install(
        monkeypatch,
        info(subs={"en": [orig()]}, auto={"en-orig": [orig()]}, lang="en"),
        {("cc", "en"): GOOD_VTT, ("auto", "en-orig"): GOOD_VTT},
        caption_errors={("cc", "en")},
    )
    assert acquire_url("https://y/x", tmp_path, profile_off, False).ok
    assert fake.caption_requests == [("cc", "en"), ("auto", "en-orig")]
    assert read_source(tmp_path)["acquisition"] == "auto"
    assert all(not f.exists() for f in fake.folders)


def test_missing_vtt_file_falls_back_to_auto(monkeypatch, tmp_path, profile_off):
    # No text for ("cc", "en"): the manual download writes no .vtt file.
    fake = _install(
        monkeypatch,
        info(subs={"en": [orig()]}, auto={"en-orig": [orig()]}, lang="en"),
        {("auto", "en-orig"): GOOD_VTT},
    )
    assert acquire_url("https://y/x", tmp_path, profile_off, False).ok
    assert fake.caption_requests == [("cc", "en"), ("auto", "en-orig")]
    assert read_source(tmp_path)["acquisition"] == "auto"


def test_undeletable_temp_warns_on_stderr(monkeypatch, fake_ydl, tmp_path, profile_off, capsys):
    # rmtree does nothing, but only where the shared temp-folder helper (acquire/local.py) calls it.
    monkeypatch.setattr(local_module, "shutil", types.SimpleNamespace(rmtree=lambda *a, **k: None))
    try:
        assert acquire_url("https://y/x", tmp_path / "unit", profile_off, False).ok
        captured = capsys.readouterr()
        folder = fake_ydl.folders[0]
        assert folder.exists()
        lines = captured.err.splitlines()
        assert len(lines) == 1
        assert lines[0].startswith("warning: could not delete the temporary folder") and str(folder) in lines[0]
        assert captured.out == ""
    finally:
        for f in fake_ydl.folders:
            shutil.rmtree(f, ignore_errors=True)


def test_metadata_looks_for_certificates_before_ytdlp_starts(fake_ydl, monkeypatch):
    started = []
    monkeypatch.setattr(url_module, "use_system_certificates", lambda: started.append(len(fake_ydl.all_opts)))
    url_module._metadata("https://y/x")
    assert started == [0]
    assert len(fake_ydl.all_opts) == 1


def test_metadata_call_does_not_resolve_playlist_entries(fake_ydl, tmp_path, profile_off):
    acquire_url("https://y/x", tmp_path, profile_off, False)
    metadata_opts, caption_opts = fake_ydl.all_opts[0], fake_ydl.all_opts[1]
    assert metadata_opts.get("extract_flat") == "in_playlist"
    assert caption_opts.get("skip_download") is True
    assert "extract_flat" not in caption_opts



def test_audio_download_resolves_no_playlist(fake_ydl_no_caps, fake_asr, tmp_path, profile_on):
    acquire_url("https://y/x", tmp_path, profile_on, False)
    audio_opts = [o for o in fake_ydl_no_caps.all_opts if "format" in o]
    assert len(audio_opts) == 1
    assert audio_opts[0]["format"] == "bestaudio"
    assert audio_opts[0].get("noplaylist") is True
    assert "extract_flat" not in audio_opts[0]

def test_no_backend_means_no_audio_download(monkeypatch, fake_ydl_no_caps, fake_asr, tmp_path, profile_on):
    def missing(backend=None, model=None):
        raise asr.BackendMissing("no ASR backend is installed")

    monkeypatch.setattr(asr, "resolve_backend", missing)
    with pytest.raises(asr.BackendMissing):
        acquire_url("https://y/x", tmp_path, profile_on, False)
    assert fake_ydl_no_caps.downloads == [] and fake_ydl_no_caps.folders == []
    assert fake_asr.calls == []
    assert not UnitPaths(tmp_path).transcript.exists()


def test_url_fetches_the_model_before_the_sound(tmp_cfg, monkeypatch, fake_ydl_no_caps, fake_asr, tmp_path, capsys):
    assert main(["profile", "set", "public_video_audio", "on", "--i-understand"]) == 0
    capsys.readouterr()
    monkeypatch.setattr(asr, "resolve_backend", lambda backend=None, model=None: ("mlx", "m"))
    fetched = []

    def out_of_reach(backend, model):
        fetched.append((backend, model))
        raise asr.ModelUnavailable("the speech model m could not be fetched")

    monkeypatch.setattr(asr, "fetch_model", out_of_reach)
    unit = tmp_path / "课程 资料" / "第1周"
    assert main(["acquire", "url", "--url", "https://y/x", "--unit", str(unit)]) == 3
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == "the speech model m could not be fetched\n"
    assert fetched == [("mlx", "m")]
    assert fake_ydl_no_caps.downloads == [] and fake_ydl_no_caps.folders == []
    assert fake_ydl_no_caps.asked == ["https://y/x"]      # the page only
    assert fake_asr.calls == [] and not unit.exists()


def test_a_caption_track_needs_no_model(monkeypatch, fake_ydl, tmp_path, profile_on):
    monkeypatch.setattr(asr, "fetch_model", lambda backend, model: pytest.fail("the model was fetched"))
    assert acquire_url("https://y/x", tmp_path, profile_on, False).ok


def test_cli_url_budget_minutes_reaches_transcribe(tmp_cfg, fake_ydl_no_caps, fake_asr, tmp_path, capsys):
    assert main(["profile", "set", "public_video_audio", "on", "--i-understand"]) == 0
    capsys.readouterr()
    unit = tmp_path / "课程 资料" / "第1周"
    assert main(["acquire", "url", "--url", "https://y/x", "--unit", str(unit), "--budget-minutes", "7"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "ok"
    assert fake_asr.calls[0]["budget_minutes"] == 7.0
    # Without the flag the default stays: max(30, 2 x 2400 s / 60) = 80.
    assert main(["acquire", "url", "--url", "https://y/x", "--unit", str(unit), "--force"]) == 0
    assert fake_asr.calls[1]["budget_minutes"] == 80.0


@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf"])
def test_cli_url_budget_minutes_must_be_positive(tmp_cfg, fake_ydl_no_caps, fake_asr, tmp_path, value):
    unit = tmp_path / "unit"
    with pytest.raises(SystemExit) as exc:
        main(["acquire", "url", "--url", "https://y/x", "--unit", str(unit), "--budget-minutes", value])
    assert exc.value.code == 2
    assert fake_ydl_no_caps.all_opts == [] and fake_asr.calls == []
    assert not UnitPaths(unit).transcript.exists()


# ---- Task 25: js runtimes, caption choice, capture platforms, consent ---------


def make_srt(n, step=10, length=9):
    """The SRT twin of make_vtt: n cues, cue i from i*step to i*step+length seconds."""
    def ts(sec):
        return _ts(sec).replace(".", ",")
    out = []
    for i in range(n):
        out += [str(i + 1), f"{ts(i * step)} --> {ts(i * step + length)}", f"line {i}", ""]
    return "\n".join(out)


@pytest.mark.parametrize("captions", [False, True], ids=["audio", "one-caption-track"])
def test_ydl_options_name_both_js_runtimes(monkeypatch, fake_asr, tmp_path, profile_on, captions):
    if captions:
        fake = _install(monkeypatch, info(subs={"en": [orig()]}, lang="en"), {("cc", "en"): GOOD_VTT})
    else:
        fake = _install(monkeypatch, info(lang="en", duration=2400.0))
    assert acquire_url("https://y/x", tmp_path, profile_on, False).ok
    # metadata, then the caption track or the audio: every call names both runtimes.
    assert len(fake.all_opts) == 2
    assert ("format" in fake.all_opts[1]) is not captions
    assert all(o["js_runtimes"] == {"deno": {}, "node": {}} for o in fake.all_opts)
    # Each call gets its own dict, since yt-dlp may edit it in place.
    assert len({id(o["js_runtimes"]) for o in fake.all_opts}) == len(fake.all_opts)


def test_a_rolling_manual_track_is_unrolled(monkeypatch, tmp_path, profile_off):
    _install(monkeypatch, info(subs={"en": [orig()]}, lang="en", duration=7.0), {("cc", "en"): YT_AUTO_VTT})
    acquire_url("https://y/x", tmp_path, profile_off, False)
    assert read_source(tmp_path)["acquisition"] == "cc"
    segments = Transcript.from_json(UnitPaths(tmp_path).transcript).segments
    assert [s.text for s in segments] == ["hello and welcome back", "today we study graphs", "first the shortest path"]


def test_lone_manual_track_is_used_without_a_language(monkeypatch, tmp_path, profile_off):
    assert pick_caption(info(subs={"fr": [orig()]}), "auto")[:2] == ("cc", "fr")
    # Also against a stated lecture language; not when the video declares its language, nor among two tracks.
    assert pick_caption(info(subs={"fr": [orig()]}), "en")[:2] == ("cc", "fr")
    assert pick_caption(info(subs={"fr": [orig()]}, lang="en"), "auto") is None
    assert pick_caption(info(subs={"fr": [orig()], "de": [orig()]}), "auto") is None
    assert pick_caption(info(subs={"fr": [orig()], "de": [orig()]}), "en") is None
    fake = _install(monkeypatch, info(subs={"fr": [orig()]}), {("cc", "fr"): GOOD_VTT})
    assert acquire_url("https://y/x", tmp_path, profile_off, False).ok
    src = read_source(tmp_path)
    assert (src["acquisition"], src["lecture_language"]) == ("cc", "fr")
    assert fake.caption_requests == [("cc", "fr")]


def test_srt_captions_are_parsed(monkeypatch, tmp_path, profile_off):
    _install(
        monkeypatch, info(subs={"en": [orig()]}, lang="en"),
        {("cc", "en"): make_srt(60)}, caption_ext={("cc", "en"): "srt"},
    )
    assert acquire_url("https://y/x", tmp_path, profile_off, False).ok
    t = Transcript.from_json(UnitPaths(tmp_path).transcript)
    assert len(t.segments) == 60 and t.segments[-1].text == "line 59" and t.segments[-1].end == 599.0
    assert read_source(tmp_path)["acquisition"] == "cc"


def test_unhealthy_captions_are_kept_and_reported(tmp_cfg, monkeypatch, tmp_path, capsys):
    # Both tracks fail the health check; the automatic one covers more of the 600 s video.
    fake = _install(
        monkeypatch,
        info(subs={"en": [orig()]}, auto={"en-orig": [orig()]}, lang="en"),
        {("cc", "en"): SHORT_VTT, ("auto", "en-orig"): make_vtt(30)},
    )
    unit = tmp_path / "unit"
    assert main(["acquire", "url", "--url", "https://y/x", "--unit", str(unit)]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    out = json.loads(lines[0])
    assert out["status"] == "unhealthy" and out["health"]["ok"] is False
    assert out["health"]["coverage"] == pytest.approx(299 / 600)
    src = read_source(unit)
    assert src["acquisition"] == "auto" and src["health"] == out["health"]
    assert len(Transcript.from_json(UnitPaths(unit).transcript).segments) == 30
    assert fake.caption_requests == [("cc", "en"), ("auto", "en-orig")] and fake.downloads == []


@pytest.mark.parametrize("url, extractor", [
    ("https://www.example.com/watch?v=1", "Youtube"),
    ("https://video.example.edu/Panopto/Pages/Viewer.aspx?id=1", "Panopto"),
    ("https://example.zoom.us/rec/play/1", "Zoom"),
], ids=["public-video", "panopto", "zoom"])
def test_audio_rung_runs_for_any_address_when_switched_on(monkeypatch, fake_asr, tmp_path, profile_on, url, extractor):
    # The switch and the recorded consent are the only gate: no platform is refused.
    assert profile_on.public_video_audio == "on" and profile_on.public_video_audio_consent
    fake = _install(monkeypatch, {**info(lang="en", duration=2400.0), "extractor_key": extractor})
    h = acquire_url(url, tmp_path, profile_on, False)
    assert h.ok and len(fake.downloads) == 1 and len(fake_asr.calls) == 1
    assert UnitPaths(tmp_path).transcript.exists()
    assert read_source(tmp_path)["acquisition"] == "asr"


def test_public_video_site_still_uses_the_audio_rung(fake_ydl_no_caps, fake_asr, tmp_path, profile_on):
    h = acquire_url("https://y/x", tmp_path, profile_on, False)
    assert h.ok and len(fake_ydl_no_caps.downloads) == 1 and len(fake_asr.calls) == 1
    assert read_source(tmp_path)["acquisition"] == "asr"


def test_switch_without_consent_date_raises_consent_required(fake_ydl_no_caps, fake_asr, tmp_path):
    hand_edited = Profile(public_video_audio="on")   # profile.yaml says on; no consent date
    with pytest.raises(ConsentRequired) as exc:
        acquire_url("https://y/x", tmp_path, hand_edited, False)
    assert exc.value.notice == PUBLIC_VIDEO_AUDIO_NOTICE
    assert fake_ydl_no_caps.downloads == [] and fake_asr.calls == []
    assert not any("format" in o for o in fake_ydl_no_caps.all_opts)
    assert not UnitPaths(tmp_path).transcript.exists()
    # A value that is not a date counts as no consent.
    with pytest.raises(ConsentRequired):
        acquire_url("https://y/x", tmp_path, Profile(public_video_audio="on", public_video_audio_consent="yes"), False)


def test_cli_url_without_consent_exits_3(tmp_cfg, fake_ydl_no_caps, fake_asr, tmp_path, capsys):
    from tutor_any_lecture.config import config_dir

    path = config_dir() / "profile.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("public_video_audio: on\n", encoding="utf-8", newline="\n")
    assert main(["acquire", "url", "--url", "https://y/x", "--unit", str(tmp_path / "unit")]) == 3
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "personal study only" in captured.err and "--i-understand" in captured.err
    assert fake_ydl_no_caps.downloads == []


# ---- Task 25 amendment: capture platforms by address, cleaned addresses ----------


@pytest.mark.parametrize("url, extra", [
    ("https://video.example.edu/Panopto/Pages/Viewer.aspx?id=1", {}),
    ("https://echo360.example.org/media/1", {}),
    ("https://example.yuja.com/V/Video?v=1", {}),
    ("https://example.zoom.us/rec/play/1", {}),
    ("https://video.example.com/v/1", {"webpage_url": "https://media.example.edu/Mediasite/Play/1"}),
    ("https://video.example.com/v/2", {"original_url": "https://cdn.example.org/kaltura/p/1"}),
], ids=["panopto-path", "echo360-host", "yuja-host", "zoom-host", "mediasite-webpage-url", "kaltura-original-url"])
def test_capture_platform_is_recognised_by_address(url, extra):
    # Recognition now serves one purpose: the address is stored without its tokens.
    assert url_module.is_capture_platform(url, {**info(), "extractor_key": "Generic", **extra})


@pytest.mark.parametrize("url", ["https://zoomtube.example.com/v/1", "https://www.example.com/watch?v=1"])
def test_similar_names_are_not_capture_platforms(monkeypatch, fake_asr, tmp_path, profile_on, url):
    fake = _install(monkeypatch, {**info(lang="en", duration=2400.0), "extractor_key": "Generic"})
    assert not url_module.is_capture_platform(url, {**info(), "extractor_key": "Generic"})
    h = acquire_url(url, tmp_path, profile_on, False)
    assert h.ok and len(fake.downloads) == 1 and len(fake_asr.calls) == 1
    assert read_source(tmp_path)["acquisition"] == "asr"


def test_zoom_hosts_match_exactly_or_as_a_subdomain():
    for url in ["https://zoom.us/rec/1", "https://ZOOM.com/rec/1", "https://x.zoomgov.com/rec/1"]:
        assert url_module.is_capture_platform(url, info() | {"extractor_key": "Generic"}), url
    for url in ["https://notzoom.us/rec/1", "https://zoom.us.example.com/rec/1", "https://x.example/zoom/1"]:
        assert not url_module.is_capture_platform(url, info() | {"extractor_key": "Generic"}), url


def test_capture_platform_url_is_stored_without_tokens(monkeypatch, tmp_path, profile_off):
    url = "https://user@x.example/Panopto/Pages/Viewer.aspx?id=abc&token=SECRET#t=5"
    _install(monkeypatch, {**info(subs={"en": [orig()]}, lang="en"), "extractor_key": "Generic", "title": None},
             {("cc", "en"): GOOD_VTT})
    assert acquire_url(url, tmp_path, profile_off, False).ok
    src = read_source(tmp_path)
    assert src["url"] == "https://x.example/Panopto/Pages/Viewer.aspx?id=abc"
    # The title falls back to the address: the cleaned one.
    assert src["title"] == src["url"]
    assert "SECRET" not in UnitPaths(tmp_path).source.read_text(encoding="utf-8")

    # Any other address is stored as given.
    public = "https://www.example.com/watch?v=1&t=5#frag"
    other = tmp_path / "public"
    _install(monkeypatch, info(subs={"en": [orig()]}, lang="en"), {("cc", "en"): GOOD_VTT})
    assert acquire_url(public, other, profile_off, False).ok
    assert read_source(other)["url"] == public


# ---- Task 28: recording ids kept in cleaned addresses ----------------------------


def test_cleaner_keeps_the_recording_id_parameters():
    assert url_without_tokens("https://example.yuja.com/V/Video?v=1&token=S#x") == "https://example.yuja.com/V/Video?v=1"
    kept = url_without_tokens("https://x.example/p?token=S&entry_id=0_ab&vid=7&mid=9&entryid=e&id=3&sig=Q")
    assert kept == "https://x.example/p?entry_id=0_ab&vid=7&mid=9&entryid=e&id=3"
    assert url_without_tokens("https://u:pw@x.example/p?auth=S#t=5") == "https://x.example/p"


def test_cleaner_keeps_recording_ids_in_any_letter_case():
    assert url_without_tokens("https://x.example/p?entryId=0_ab&ks=S&ID=4") == "https://x.example/p?entryId=0_ab&ID=4"
    assert url_without_tokens("https://x.example/p?entryId=a&entryid=b") == "https://x.example/p?entryId=a"


# ---- naming a unit before acquiring it (Task 29, L2) -------------------------


def tree(folder):
    """Local helper: every path under ``folder``, relative, sorted."""
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*"))


def test_cli_url_info_prints_title_and_writes_nothing(tmp_cfg, monkeypatch, tmp_path, capsys):
    meta = info(subs={"fr": [orig()], "en": [orig()]}, auto={"en-orig": [orig()], "de": [tl("de")]}, lang="en")
    meta["uploader"] = "Synthetic Channel"
    fake = _install(monkeypatch, meta, {("cc", "en"): GOOD_VTT})
    monkeypatch.chdir(tmp_path)
    before = tree(tmp_path)
    assert main(["acquire", "url", "--url", "https://y/x", "--info"]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    lines = captured.out.splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0]) == {
        "status": "ok",
        "title": "Synthetic lecture",
        "duration": 600.0,
        "uploader": "Synthetic Channel",
        "manual_captions": ["en", "fr"],
        "automatic_captions": True,
        "captions_need_sign_in": False,
    }
    assert tree(tmp_path) == before
    assert fake.caption_requests == [] and fake.downloads == [] and fake.folders == []
    assert all(not (BANNED & set(o)) for o in fake.all_opts)


def test_cli_url_info_names_the_ignored_flags(tmp_cfg, monkeypatch, tmp_path, capsys):
    fake = _install(monkeypatch, info(subs={"en": [orig()]}, lang="en"), {("cc", "en"): GOOD_VTT})
    monkeypatch.chdir(tmp_path)
    assert main(["acquire", "url", "--url", "https://y/x", "--info", "--unit", "X", "--budget-minutes", "5"]) == 0
    captured = capsys.readouterr()
    assert captured.err == "acquire url --info reads only the video page; ignored: --unit, --budget-minutes\n"
    lines = captured.out.splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["status"] == "ok"
    assert not (tmp_path / "X").exists()
    assert fake.caption_requests == [] and fake.downloads == []


def test_cli_url_info_without_captions_or_metadata(tmp_cfg, monkeypatch, capsys):
    _install(monkeypatch, {"id": "vid", "extractor_key": "Youtube"})
    assert main(["acquire", "url", "--url", "https://y/x", "--info"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "status": "ok", "title": None, "duration": None, "uploader": None,
        "manual_captions": [], "automatic_captions": False, "captions_need_sign_in": False,
    }


def test_cli_url_info_failures_are_error_json(tmp_cfg, monkeypatch, capsys):
    _install(monkeypatch, info(), info_error=yt_dlp.utils.DownloadError("ERROR: Video unavailable"))
    assert main(["acquire", "url", "--url", "https://y/x", "--info"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out == {"status": "error", "message": "could not read the video page: Video unavailable"}
    _install(monkeypatch, {"_type": "playlist", "entries": []})
    assert main(["acquire", "url", "--url", "https://y/x", "--info"]) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "error"


def test_cli_url_needs_unit_or_info(tmp_cfg, fake_ydl, capsys):
    assert main(["acquire", "url", "--url", "https://y/x"]) == 2
    captured = capsys.readouterr()
    assert captured.out == "" and "--unit" in captured.err
    assert fake_ydl.all_opts == []


def test_cli_url_result_carries_title_and_acquisition(tmp_cfg, monkeypatch, tmp_path, capsys):
    unit = tmp_path / "课程 资料" / "第1周"
    _install(monkeypatch, info(subs={"en": [orig()]}, lang="en"), {("cc", "en"): GOOD_VTT})
    assert main(["acquire", "url", "--url", "https://y/x", "--unit", str(unit)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert (out["status"], out["title"], out["acquisition"]) == ("ok", "Synthetic lecture", "cc")
    assert out["health"]["ok"] is True
    # An unhealthy automatic track is reported with its title and kind as well.
    _install(monkeypatch, info(auto={"en-orig": [orig()]}, lang="en"), {("auto", "en-orig"): SHORT_VTT})
    assert main(["acquire", "url", "--url", "https://y/x", "--unit", str(unit), "--force"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert (out["status"], out["title"], out["acquisition"]) == ("unhealthy", "Synthetic lecture", "auto")


# ---- the owner's captions, and a video that names no language (Task 20b) ----------


def test_metadata_call_asks_for_the_manual_tracks(fake_ydl, tmp_path, profile_off):
    # Many extractors list the owner's tracks only when they are asked to.
    acquire_url("https://y/x", tmp_path, profile_off, False)
    metadata_opts = fake_ydl.all_opts[0]
    assert metadata_opts["writesubtitles"] is True
    assert "writeautomaticsub" not in metadata_opts and "listsubtitles" not in metadata_opts


def test_the_bilibili_extractor_lists_its_captions_under_these_options(monkeypatch):
    # The real extractor class; only its page download is replaced, so nothing is contacted.
    from yt_dlp.extractor.bilibili import BiliBiliIE

    real_ydl = yt_dlp.YoutubeDL
    fake = _install(monkeypatch, info())
    url_module.url_info("https://y/x")

    def page(self, url, *args, **kwargs):
        if url == "https://sub.example/zh":
            return {"body": [{"from": 0.0, "to": 2.0, "content": "synthetic line"}]}
        return {"data": {"subtitle": {"subtitles": [{"lan": "zh-CN", "subtitle_url": "https://sub.example/zh"}]}}}

    monkeypatch.setattr(BiliBiliIE, "_download_json", page)
    with real_ydl(fake.all_opts[0]) as ydl:
        tracks = BiliBiliIE(ydl).extract_subtitles("BV1", 1)
    assert sorted(tracks) == ["danmaku", "zh-CN"]
    assert pick_caption(info(subs=tracks), "auto")[:2] == ("cc", "zh-CN")


@pytest.mark.parametrize("name", ["danmaku", "live_chat", "comments"])
def test_viewer_comments_are_no_captions(tmp_cfg, monkeypatch, tmp_path, profile_off, capsys, name):
    fake = _install(monkeypatch, info(subs={name: [orig()]}), {("cc", name): GOOD_VTT})
    assert main(["acquire", "url", "--url", "https://y/x", "--info"]) == 0
    assert json.loads(capsys.readouterr().out)["manual_captions"] == []
    with pytest.raises(NeedsUserFile):
        acquire_url("https://y/x", tmp_path, profile_off, False)
    assert fake.caption_requests == []
    # Beside one caption track, that track is still the only one.
    assert pick_caption(info(subs={name: [orig()], "zh-CN": [orig()]}), "auto")[:2] == ("cc", "zh-CN")


UNDECLARED_LINE = (
    "the video does not say its language: took the en captions of de, en; if another language is spoken, "
    "run tutor-any-lecture profile set lecture_language CODE, then this command again with --force\n"
)


def test_an_undeclared_language_is_said(tmp_cfg, monkeypatch, tmp_path, capsys):
    captions = {("cc", "de"): GOOD_VTT, ("cc", "en"): GOOD_VTT}
    both = {"de": [orig()], "en": [orig()]}

    def acquire(unit, meta):
        _install(monkeypatch, meta, captions)
        code = main(["acquire", "url", "--url", "https://y/x", "--unit", str(tmp_path / unit)])
        return code, read_source(tmp_path / unit)["lecture_language"], capsys.readouterr().err

    code, language, err = acquire("both", info(subs=both))
    assert (code, language) == (0, "en")
    assert "de, en" in err and "lecture_language" in err
    assert err == UNDECLARED_LINE
    # No choice that could be wrong: one track, a language the video declares, or an original
    # automatic track that tells which one is spoken.
    assert acquire("alone", info(subs={"en": [orig()]})) == (0, "en", "")
    assert acquire("declared", info(subs=both, lang="de")) == (0, "de", "")
    assert acquire("original", info(subs=both, auto={"de-orig": [orig()]})) == (0, "de", "")
    # Nor when the learner named the language.
    assert main(["profile", "set", "lecture_language", "en"]) == 0
    capsys.readouterr()
    assert acquire("named", info(subs=both)) == (0, "en", "")


@pytest.mark.parametrize("subs, taken, language", [
    (("zh-Hant", "zh-Hans"), "zh-Hans", "zh"),
    (("en-GB", "en"), "en", "en"),
    (("ai-zh", "zh-Hant", "danmaku"), "zh-Hant", "zh"),     # the site's own last, viewers' comments apart
])
def test_variants_of_one_language_are_one_language(tmp_cfg, monkeypatch, tmp_path, capsys, subs, taken, language):
    fake = _install(monkeypatch, info(subs={k: [orig()] for k in subs}), {("cc", k): GOOD_VTT for k in subs})
    assert main(["acquire", "url", "--url", "https://y/x", "--unit", str(tmp_path / "unit")]) == 0
    assert capsys.readouterr().err == ""
    assert fake.caption_requests == [("cc", taken)]
    assert Transcript.from_json(UnitPaths(tmp_path / "unit").transcript).language == language
    assert read_source(tmp_path / "unit")["lecture_language"] == language


@pytest.mark.parametrize("other", ["zh-Hans", "default", "und"])
def test_another_language_or_none_beside_english_stays_a_guess(tmp_cfg, monkeypatch, tmp_path, capsys, other):
    subs = {other: [orig()], "en": [orig()]}
    fake = _install(monkeypatch, info(subs=subs), {("cc", k): GOOD_VTT for k in subs})
    assert main(["acquire", "url", "--url", "https://y/x", "--unit", str(tmp_path / "unit")]) == 0
    assert f"took the en captions of {', '.join(sorted(subs))};" in capsys.readouterr().err
    assert fake.caption_requests == [("cc", "en")]


def test_a_track_without_a_language_leaves_the_others_open(monkeypatch, tmp_path, profile_off):
    _install(monkeypatch, info(subs={"default": [orig()], "zh-Hans": [orig()]}))
    with pytest.raises(NeedsUserFile, match="captions in several: default, zh-Hans"):
        acquire_url("https://y/x", tmp_path, profile_off, False)


def test_the_language_of_a_broken_manual_track_still_counts(monkeypatch, tmp_path, profile_off):
    # Two automatic tracks call themselves original: the manual ones say which language is spoken.
    fake = _install(
        monkeypatch,
        info(subs={"zh-Hans": [orig()], "zh-Hant": [orig()]}, auto={"en-orig": [orig()], "zh-orig": [orig()]}),
        {("cc", "zh-Hans"): SHORT_VTT, ("auto", "en-orig"): GOOD_VTT, ("auto", "zh-orig"): GOOD_VTT},
    )
    assert acquire_url("https://y/x", tmp_path, profile_off, False).ok
    assert fake.caption_requests == [("cc", "zh-Hans"), ("auto", "zh-orig")]


def test_the_undeclared_line_is_for_a_track_that_was_taken(monkeypatch, tmp_path, profile_off, capsys):
    meta = info(subs={"de": [orig()], "en": [orig()]})
    _install(monkeypatch, meta, {("cc", "en"): GOOD_VTT}, caption_errors={("cc", "en")})
    with pytest.raises(NeedsUserFile) as exc:
        acquire_url("https://y/x", tmp_path, profile_off, False)
    assert str(exc.value) == str(NeedsUserFile())   # a track did fit; it could not be read
    assert capsys.readouterr().err == ""
    # An unhealthy track that is kept was taken as well.
    _install(monkeypatch, meta, {("cc", "en"): SHORT_VTT})
    assert not acquire_url("https://y/x", tmp_path, profile_off, False).ok
    assert capsys.readouterr().err == UNDECLARED_LINE


SEVERAL_TRACKS_TEXT = (
    "This video does not say its language, and it has captions in several: de, fr. Ways forward: name the "
    "language that is spoken with tutor-any-lecture profile set lecture_language CODE and rerun; or provide "
    "the video or audio file, or a transcript file."
)


def test_several_tracks_and_no_language_names_them(tmp_cfg, monkeypatch, tmp_path, capsys):
    subs = {"fr": [orig()], "de": [orig()]}
    command = ["acquire", "url", "--url", "https://y/x", "--unit", str(tmp_path / "unit")]
    fake = _install(monkeypatch, info(subs=subs))
    assert main(command) == 3
    captured = capsys.readouterr()
    message = json.loads(captured.out)["message"]
    assert "de, fr" in message and "profile set lecture_language" in message
    assert message == SEVERAL_TRACKS_TEXT and captured.err == ""
    assert fake.caption_requests == []
    # With a declared language the other tracks are translations: the message stays as it was.
    _install(monkeypatch, info(subs=subs, lang="it"))
    assert main(command) == 3
    assert json.loads(capsys.readouterr().out)["message"] == str(NeedsUserFile())
    # The command that the message names leads out of it.
    assert main(["profile", "set", "lecture_language", "de"]) == 0
    capsys.readouterr()
    fake = _install(monkeypatch, info(subs=subs), {("cc", "de"): GOOD_VTT})
    assert main(command) == 0
    assert fake.caption_requests == [("cc", "de")]


@pytest.mark.parametrize("other", ["zh-CN", "ai-zh"])
def test_a_machine_made_english_track_is_no_guess(tmp_cfg, monkeypatch, tmp_path, capsys, other):
    # Nothing names the language: "ai-en" may be a machine translation, so it is not taken for it.
    subs = {other: [orig()], "ai-en": [orig()]}
    captions = {("cc", other): GOOD_VTT, ("cc", "ai-en"): GOOD_VTT}
    command = ["acquire", "url", "--url", "https://y/x", "--unit", str(tmp_path / "unit")]
    fake = _install(monkeypatch, info(subs=subs), captions)
    assert main(command) == 3
    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert result["status"] == "needs_user_file"
    assert f"captions in several: ai-en, {other}." in result["message"] and captured.err == ""
    assert fake.caption_requests == [] and not (tmp_path / "unit" / "sources" / "transcript.json").exists()
    # The command that the message names leads to the track in the spoken language.
    assert main(["profile", "set", "lecture_language", "zh"]) == 0
    capsys.readouterr()
    fake = _install(monkeypatch, info(subs=subs), captions)
    assert main(command) == 0
    assert fake.caption_requests == [("cc", other)]


def test_a_machine_made_english_track_is_taken_when_english_is_named_or_it_is_alone():
    both = {"zh-CN": [orig()], "ai-en": [orig()]}
    assert pick_caption(info(subs=both), "en")[:2] == ("cc", "ai-en")
    assert pick_caption(info(subs=both, lang="en"), "auto")[:2] == ("cc", "ai-en")
    assert pick_caption(info(subs={"ai-en": [orig()]}), "auto")[:2] == ("cc", "ai-en")
    # The owner's English track is still the guess, whatever stands beside it.
    assert pick_caption(info(subs={**both, "en-GB": [orig()]}), "auto")[:2] == ("cc", "en-GB")


def test_a_machine_made_track_comes_after_the_owners():
    subs = {"ai-zh": [orig()], "zh-CN": [orig()]}
    assert pick_caption(info(subs=subs), "zh")[:2] == ("cc", "zh-CN")
    assert pick_caption(info(subs={"ai-zh": [orig()], "en": [orig()]}), "zh")[:2] == ("cc", "ai-zh")


PAGE = "https://www.youtube.com/watch?v=abc"


@pytest.mark.parametrize("given, page, stored", [
    ("https://www.youtube.com/live/abc?si=x", PAGE, PAGE),
    ("www.youtube.com/watch?v=abc", PAGE, PAGE),
    ("https://b23.tv/x", "https://www.bilibili.com/video/BV1?p=2", "https://www.bilibili.com/video/BV1?p=2"),
    ("https://youtu.be/abc?si=x", PAGE, "https://youtu.be/abc?si=x"),
    ("https://www.example.com/v/1", "https://www.example.com/v/one", "https://www.example.com/v/1"),
    ("https://www.example.com/v/1", None, "https://www.example.com/v/1"),
    ("https://x.example/Panopto/Pages/Embed.aspx?id=a&token=S", "https://x.example/Panopto/Pages/Viewer.aspx?id=a&token=S",
     "https://x.example/Panopto/Pages/Embed.aspx?id=a"),
], ids=["youtube-live", "no-scheme", "short-bilibili", "youtu.be", "no-time-form", "no-page-address", "panopto"])
def test_stored_address_is_the_watch_page_when_the_given_one_has_no_time_form(
    monkeypatch, tmp_path, profile_off, given, page, stored
):
    fake = _install(monkeypatch, {**info(subs={"en": [orig()]}, lang="en"), "webpage_url": page},
                    {("cc", "en"): GOOD_VTT})
    assert acquire_url(given, tmp_path, profile_off, False).ok
    assert read_source(tmp_path)["url"] == stored
    # What yt-dlp is given stays the learner's address.
    assert fake.asked == [given, given]


@pytest.mark.parametrize("url", ["file:///x.mp4", "  FILE:///x.mp4", "file://[x.mp4"])
def test_file_link_is_an_error_object(tmp_cfg, fake_ydl, tmp_path, capsys, url):
    for flags in (["--info"], ["--unit", str(tmp_path / "unit")]):
        assert main(["acquire", "url", "--url", url, *flags]) == 1
        captured = capsys.readouterr()
        (line,) = captured.out.splitlines()
        assert json.loads(line) == {
            "status": "error",
            "message": "this is a file on this computer, not a video page: use acquire local --file with its path",
        }
        assert captured.err == ""
    assert fake_ydl.all_opts == []   # yt-dlp was never called
    assert not (tmp_path / "unit").exists()


@pytest.mark.parametrize("error, reason", [
    (RequestError("no handler"), "no handler"),
    (ValueError("Invalid IPv6 URL"), "Invalid IPv6 URL"),   # an address yt-dlp cannot split
], ids=["request-error", "malformed-address"])
def test_any_ytdlp_error_is_an_error_object(tmp_cfg, monkeypatch, tmp_path, capsys, error, reason):
    _install(monkeypatch, info(), info_error=error)
    for flags in (["--info"], ["--unit", str(tmp_path / "unit")]):
        assert main(["acquire", "url", "--url", "foo://x.example/v", *flags]) == 1
        captured = capsys.readouterr()
        (line,) = captured.out.splitlines()
        assert json.loads(line) == {"status": "error", "message": f"could not read the video page: {reason}"}
        assert captured.err == ""


def test_no_call_lets_ytdlp_open_file_addresses(fake_ydl_no_caps, fake_asr, tmp_path, profile_on):
    acquire_url("https://y/x", tmp_path, profile_on, False)
    assert fake_ydl_no_caps.all_opts and all("enable_file_urls" not in o for o in fake_ydl_no_caps.all_opts)


def test_cleaner_drops_a_kaltura_session_in_the_path():
    base = "https://cdnapisec.kaltura.com/p/811/sp/81100/playManifest/entryId/0_abc/format/url"
    assert url_without_tokens(f"{base}/ks/djJ8SECRET/a.mp4") == f"{base}/a.mp4"
    assert url_without_tokens(f"{base}/KS/djJ8SECRET") == base
    # Only a path part that is exactly "ks" names a session.
    assert url_without_tokens("https://x.example/kaltura/works/ksa/1") == "https://x.example/kaltura/works/ksa/1"


def test_url_documents_say_what_is_stored_and_what_stays():
    references = Path(__file__).resolve().parents[1] / "skills" / "tutor-any-lecture" / "references"
    adapter = (references / "adapters" / "url.md").read_text(encoding="utf-8")
    assert (
        'source.json keeps `"kind": "url"` and the `url` (the watch page\'s, when the link given has no time form, '
        "such as `youtube.com/live/…`)."
    ) in adapter
    commands = (references / "commands.md").read_text(encoding="utf-8")
    assert (
        "An existing `sources/transcript.json` without `--force` stops the command before any work (exit 3, one line "
        "on stderr). With it, `sources/chapters.json` stays: when the new transcript is of another recording than the "
        "Panopto one before, do not use it."
    ) in commands


def test_url_adapter_says_what_happens_without_a_language():
    adapters = Path(__file__).resolve().parents[1] / "skills" / "tutor-any-lecture" / "references" / "adapters"
    doc = (adapters / "url.md").read_text(encoding="utf-8")
    first = next(line for line in doc.splitlines() if line.startswith("1. a manual track"))
    assert (
        "when the page names no language and has manual tracks in several languages, the owner's English one is taken "
        "and a line on stderr says so: ask the learner which language is spoken when that is in doubt"
    ) in first
    step = next(line for line in doc.splitlines() if line.startswith("5. On `needs_user_file`"))
    assert "languages of the captions" in step and "`tutor-any-lecture profile set lecture_language CODE`" in step
    # The setting holds for every later lecture, and goes before the language a video declares.
    assert "set it and rerun; afterwards set it back to `auto`, unless all their lectures are in that language." in step


# ---- Bilibili's address, captions behind a sign-in, a track without a language (Task 20j) ----


def test_a_language_in_a_bilibili_address_is_dropped(tmp_cfg, monkeypatch, tmp_path, capsys):
    given = "https://www.bilibili.com/zh-Hans/video/BV1?p=3&spm_id_from=333.788"
    plain = "https://www.bilibili.com/video/BV1?p=3&spm_id_from=333.788"
    fake = _install(monkeypatch, info(subs={"zh": [orig()]}, lang="zh"), {("cc", "zh"): GOOD_VTT})
    assert main(["acquire", "url", "--url", given, "--info"]) == 0
    assert fake.asked == [plain]
    unit = tmp_path / "课程 资料" / "第1周"
    assert main(["acquire", "url", "--url", given, "--unit", str(unit)]) == 0
    assert fake.asked == [plain] * 3        # --info, then the page and the caption track
    assert read_source(unit)["url"] == plain


SIGN_IN_WARNING = (
    "[BiliBili] Subtitles are only available when logged in. Use --cookies-from-browser or --cookies for the "
    "authentication. See  https://github.com/yt-dlp/yt-dlp/wiki/FAQ#how-do-i-pass-cookies-to-yt-dlp  for how to "
    "manually pass cookies"
)
SIGN_IN_TEXT = (
    "This site shows this video's captions only to viewers who are signed in, and tutor-any-lecture never signs in. "
    "Ways forward: provide a transcript file, provide the video or audio file, or enable public_video_audio in the "
    "profile."
)


def needs_sign_in(capsys):
    """Local helper: the value of the key that ``acquire url --info`` prints."""
    assert main(["acquire", "url", "--url", "https://y/x", "--info"]) == 0
    captured = capsys.readouterr()
    assert captured.err == "" and "cookies" not in captured.out
    return json.loads(captured.out)["captions_need_sign_in"]


def test_captions_behind_a_sign_in_are_said(tmp_cfg, monkeypatch, fake_asr, tmp_path, capsys):
    # Viewers' comments are listed all the same; they are no captions.
    page = info(subs={"danmaku": [orig()]}, duration=2400.0)
    fake = _install(monkeypatch, page, warnings=["[BiliBili] another warning", SIGN_IN_WARNING])
    assert needs_sign_in(capsys) is True
    command = ["acquire", "url", "--url", "https://y/x", "--unit", str(tmp_path / "unit")]
    assert main(command) == 3
    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert result == {"status": "needs_user_file", "message": SIGN_IN_TEXT}
    assert "signed in" in result["message"]
    assert "cookies" not in captured.out and "cookies" not in captured.err
    assert fake.downloads == [] and not (tmp_path / "unit").exists()
    # With the switch on the sound is used, as for any video without captions.
    assert main(["profile", "set", "public_video_audio", "on", "--i-understand"]) == 0
    capsys.readouterr()
    assert main(command) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out)["acquisition"] == "asr"
    assert "cookies" not in captured.out and "cookies" not in captured.err
    assert len(fake.downloads) == 1 and len(fake_asr.calls) == 1
    # No call gets anything of a sign-in.
    assert sum("format" in o for o in fake.all_opts) == 1
    assert all(not (BANNED & set(o)) for o in fake.all_opts)


def test_a_sign_in_warning_beside_a_track_is_no_matter(tmp_cfg, monkeypatch, tmp_path, profile_off, capsys):
    fake = _install(monkeypatch, info(subs={"en": [orig()]}, lang="en"), {("cc", "en"): GOOD_VTT},
                    warnings=[SIGN_IN_WARNING])
    assert needs_sign_in(capsys) is False
    assert acquire_url("https://y/x", tmp_path / "manual", profile_off, False).ok
    assert fake.caption_requests == [("cc", "en")]
    _install(monkeypatch, info(auto={"en-orig": [orig()]}), {}, warnings=[SIGN_IN_WARNING])
    assert needs_sign_in(capsys) is False
    # No track and no such warning: the message of every video without captions.
    for warnings in (
        [],
        ["[BiliBili] Format(s) 1080P are missing; you have to login or become a premium member to download them"],
        ["[youtube] vid: There are missing subtitles languages because a PO token was not provided"],
        ["Subtitles are missing", "you are not logged in"],      # two warnings, neither says it
    ):
        _install(monkeypatch, info(), warnings=warnings)
        assert needs_sign_in(capsys) is False, warnings
        with pytest.raises(NeedsUserFile) as exc:
            acquire_url("https://y/x", tmp_path / "none", profile_off, False)
        assert str(exc.value) == str(NeedsUserFile())


@pytest.mark.parametrize("warning", ["CAPTIONS: please Log In first", "Login needed for the subtitle tracks"])
def test_a_sign_in_warning_in_other_words(tmp_cfg, monkeypatch, capsys, warning):
    _install(monkeypatch, info(), warnings=[warning])
    assert needs_sign_in(capsys) is True


def test_the_real_bilibili_warning_reaches_the_logger(monkeypatch, capsys):
    # The real library and extractor; only the page download is replaced, so nothing is contacted.
    from yt_dlp.extractor.bilibili import BiliBiliIE

    real_ydl = yt_dlp.YoutubeDL
    fake = _install(monkeypatch, info())
    url_module.url_info("https://y/x")
    monkeypatch.setattr(BiliBiliIE, "_download_json", lambda self, *a, **k: {"data": {"need_login_subtitle": True}})
    with real_ydl(fake.all_opts[0]) as ydl:
        tracks = BiliBiliIE(ydl).extract_subtitles("BV1", 1)
    assert url_module._captions_need_sign_in({"subtitles": tracks}, fake.all_opts[0]["logger"].warnings) is True
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == ""


COOKIE_ADVICE = (
    "[youtube] abc: Sign in to confirm you’re not a bot. Use --cookies-from-browser or --cookies for the "
    "authentication. See  https://github.com/yt-dlp/yt-dlp/wiki/FAQ#how-do-i-pass-cookies-to-yt-dlp  for how to "
    "manually pass cookies"
)
PASSWORD_ADVICE = (
    "This video is only available for registered users. Use --username and --password, --netrc-cmd, or --netrc (x) "
    "to provide account credentials"
)

PASSCODE_REASON = (
    "it asks for a passcode, and tutor-any-lecture never takes one: open it in the browser and provide the file, "
    "or a transcript file"
)


@pytest.mark.parametrize("error, kept", [
    (COOKIE_ADVICE, "[youtube] abc: Sign in to confirm you’re not a bot."),
    (PASSWORD_ADVICE, "This video is only available for registered users."),
    ("Fresh cookies are needed", "DownloadError"),
    ("[zoom] abc: This video is protected by a passcode, use the --video-password option", PASSCODE_REASON),
], ids=["cookies", "password", "nothing-else", "passcode"])
def test_no_error_text_advises_cookies(tmp_cfg, monkeypatch, fake_asr, tmp_path, capsys, error, kept):
    def said(code, *flags):
        assert main(["acquire", "url", "--url", "https://y/x", *flags]) == code
        captured = capsys.readouterr()
        assert captured.err == ""
        for word in ("cookies", "--username", "--password", "--netrc", "--video-password"):
            assert word not in captured.out, word
        return json.loads(captured.out)["message"]

    _install(monkeypatch, info(), info_error=yt_dlp.utils.DownloadError(f"ERROR: {error}"))
    assert said(1, "--info") == f"could not read the video page: {kept}"
    assert main(["profile", "set", "public_video_audio", "on", "--i-understand"]) == 0
    capsys.readouterr()
    _install(monkeypatch, info(lang="en"), audio_error=f"ERROR: {error}")
    assert said(3, "--unit", str(tmp_path / "unit")) == (
        f"The audio download failed ({kept}). Ways forward: provide the video or audio file, or provide a transcript file."
    )


def test_ytdlp_prints_no_error_itself(monkeypatch, fake_asr, tmp_path, profile_on, capsys):
    # The real library with the options of all three calls; an error is reported, nothing is contacted.
    real_ydl = yt_dlp.YoutubeDL
    fake = _install(monkeypatch, info(subs={"en": [orig()]}, lang="en"), caption_errors={("cc", "en")})
    acquire_url("https://y/x", tmp_path, profile_on, False)
    assert ["skip_download" in o for o in fake.all_opts] == [False, True, False] and "format" in fake.all_opts[2]
    for opts in fake.all_opts:
        with real_ydl(opts) as ydl:
            with pytest.raises(yt_dlp.utils.DownloadError):
                ydl.report_error(COOKIE_ADVICE)
            ydl.report_warning(COOKIE_ADVICE)
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == ""


def test_a_track_without_a_language_claims_none(monkeypatch, tmp_path, profile_off):
    fake = _install(monkeypatch, info(subs={"default": [orig()]}), {("cc", "default"): GOOD_VTT})
    assert acquire_url("https://y/x", tmp_path, profile_off, False).ok
    assert fake.caption_requests == [("cc", "default")]
    assert Transcript.from_json(UnitPaths(tmp_path).transcript).language is None
    assert read_source(tmp_path)["lecture_language"] is None


def test_url_documents_tell_of_captions_behind_a_sign_in():
    references = Path(__file__).resolve().parents[1] / "skills" / "tutor-any-lecture" / "references"
    adapter = (references / "adapters" / "url.md").read_text(encoding="utf-8")
    lines = adapter.splitlines()
    assert '"automatic_captions", "captions_need_sign_in"}`' in next(x for x in lines if x.startswith("1. When the"))
    outcome = next(x for x in lines if x.startswith('   - `{"status": "needs_user_file"'))
    assert "only to viewers who are signed in" in outcome
    assert "only to viewers who are signed in" in next(x for x in lines if x.startswith("5. On `needs_user_file`"))
    assert "the speech model could not be fetched" in next(x for x in lines if x.startswith("   - other exit-3 cases"))
    commands = (references / "commands.md").read_text(encoding="utf-8")
    assert '"automatic_captions": true|false, "captions_need_sign_in": true|false}`' in commands


# ---- the sound is asked for again, and words a learner can use (Task 20l) ----


def answer(status):
    """An HTTPError as yt-dlp raises it when a server answers with ``status``."""
    return HTTPError(Response(io.BytesIO(b""), "https://sound.example/a", {}, status=status))


def refused(status):
    """The DownloadError of a sound whose server answers with ``status``."""
    error = answer(status)
    return yt_dlp.utils.DownloadError(f"ERROR: unable to download video data: {error}", (type(error), error, None))


def three_calls(monkeypatch, unit, profile):
    """The options of a run that asks for the page, a caption track and the sound."""
    fake = _install(monkeypatch, info(subs={"en": [orig()]}, lang="en"), caption_errors={("cc", "en")})
    acquire_url("https://y/x", unit, profile, False)
    assert len(fake.all_opts) == 3 and "format" in fake.all_opts[2]
    return fake.all_opts


def test_every_call_trusts_the_systems_certificates(monkeypatch, fake_asr, tmp_path, profile_on):
    # The extra "default" brings certifi, which would take the place of the system's certificates.
    assert all("no-certifi" in o["compat_opts"] for o in three_calls(monkeypatch, tmp_path, profile_on))


def test_every_call_tries_again(monkeypatch, fake_asr, tmp_path, profile_on):
    for opts in three_calls(monkeypatch, tmp_path, profile_on):
        assert (opts["retries"], opts["fragment_retries"]) == (10, 10)
        assert (opts["socket_timeout"], opts["extractor_retries"]) == (15, 1)


def test_a_refused_sound_is_asked_for_again(monkeypatch, fake_asr, tmp_path, profile_on):
    fake = _install(monkeypatch, info(lang="en", duration=2400.0), refusals=[refused(403), refused(403)])
    assert acquire_url("https://y/x", tmp_path, profile_on, False).ok
    assert fake.sounds_asked == 3 and len(fake.downloads) == 1 and len(fake_asr.calls) == 1
    # Each time from the page on, and into a folder of its own: nothing of a cut-off file is used.
    assert fake.asked == ["https://y/x"] * 4
    assert len(set(fake.folders)) == 3 and not any(f.exists() for f in fake.folders)
    assert read_source(tmp_path)["acquisition"] == "asr"


def test_three_refusals_end_in_the_ways_forward(monkeypatch, fake_asr, tmp_path, profile_on):
    fake = _install(monkeypatch, info(lang="en"), audio_error=refused(403))
    with pytest.raises(NeedsUserFile) as exc:
        acquire_url("https://y/x", tmp_path, profile_on, False)
    assert str(exc.value) == (
        "The audio download failed (unable to download video data: HTTP Error 403: Forbidden). "
        "Ways forward: provide the video or audio file, or provide a transcript file."
    )
    assert fake.sounds_asked == 3 and fake_asr.calls == []
    assert not UnitPaths(tmp_path).transcript.exists()


@pytest.mark.parametrize("error", [
    refused(404),
    yt_dlp.utils.DownloadError("ERROR: unable to download video data: HTTP Error 403: Forbidden"),
    yt_dlp.utils.DownloadError("ERROR: [x] 1: Requested format is not available"),
    yt_dlp.utils.DownloadError("ERROR: [youtube] 1: Sign in to confirm you're not a bot"),
], ids=["not-found", "no-exc-info", "no-format", "sign-in"])
def test_other_failures_are_not_tried_again(monkeypatch, fake_asr, tmp_path, profile_on, error):
    fake = _install(monkeypatch, info(lang="en"), audio_error=error)
    with pytest.raises(NeedsUserFile):
        acquire_url("https://y/x", tmp_path, profile_on, False)
    assert fake.sounds_asked == 1


@pytest.mark.parametrize("said, kept", [
    ("[x] 1: Requested format is not available. Use --list-formats for a list of available formats",
     "[x] 1: Requested format is not available."),
    ("[BiliBili] 1: This video may be deleted or geo-restricted. You might want to try a VPN or a proxy server "
     "(with --proxy)", "[BiliBili] 1: This video may be deleted or geo-restricted."),
    ("[ocw.mit.edu] Unable to find embedded YouTube video.; please report this issue on "
     "https://github.com/yt-dlp/yt-dlp/issues?q= , filling out the appropriate issue template. Confirm you are on the "
     "latest version using yt-dlp -U", "[ocw.mit.edu] Unable to find embedded YouTube video."),
    ("[x] 1: Part 2 -- the proof is gone. Ask the owner", "[x] 1: Part 2 -- the proof is gone. Ask the owner"),
    ("[x] 1: Too old. Update with yt-dlp -U", "[x] 1: Too old."),
    ("[youtube] abc: Video unavailable", "[youtube] abc: Video unavailable"),
    # The reason and the advice in one sentence: the reason stays.
    ('[generic] Got HTTP Error 403 caused by Cloudflare anti-bot challenge; try again with  --extractor-args '
     '"generic:impersonate"', "[generic] Got HTTP Error 403 caused by Cloudflare anti-bot challenge"),
    ("[generic] Got HTTP Error 403 caused by Cloudflare anti-bot challenge; see  "
     "https://github.com/yt-dlp/yt-dlp#impersonation  for how to install the required impersonation dependency, and "
     'try again with  --extractor-args "generic:impersonate"',
     "[generic] Got HTTP Error 403 caused by Cloudflare anti-bot challenge"),
    ("UNSAFE_LEGACY_RENEGOTIATION_DISABLED: Try using --legacy-server-connect", "UNSAFE_LEGACY_RENEGOTIATION_DISABLED"),
    ("[x] 1: Cannot refresh access token, login with yt-dlp or refresh cookies in browser",
     "[x] 1: Cannot refresh access token"),
    ("Session cookies are required for this URL and can be passed with the --cookies option. The "
     "--cookies-from-browser option will not work", "DownloadError"),
    # Nothing but yt-dlp's own tag is left.
    ("[TikTok] 1: Log in for access. Use --cookies-from-browser or --cookies for the authentication", "[TikTok] 1: Log in for access."),
    ("[TikTok] 1: Use --cookies-from-browser or --cookies for the authentication", "DownloadError"),
    ("[youtube:tab] PLab_c-d: Use --cookies for the authentication", "DownloadError"),
    ("[youtube] dQw4w9WgXcQ: Use --cookies for the authentication", "DownloadError"),
    ("[youtube] dQw4w9WgXcQ:", "DownloadError"),
    ("[TikTok]", "DownloadError"),
    ("[TikTok]: Use --cookies for the authentication", "DownloadError"),
    # A word without a colon behind it is no video but the reason.
    ("[generic] Unavailable", "[generic] Unavailable"),
    ("[generic] Unavailable; try again with --cookies", "[generic] Unavailable"),
    ("[generic] Unavailable, use --cookies", "[generic] Unavailable"),
], ids=["list-formats", "proxy", "issue", "a-dash-of-its-own", "update", "clean", "challenge", "challenge-and-install",
        "old-server", "token", "cookies-only", "tag-and-reason", "tag", "tag-of-a-list", "tag-of-a-video",
        "tag-and-colon", "site-alone", "site-and-advice", "one-word", "one-word-and-advice", "one-word-and-a-comma"])
def test_no_reason_advises_an_option_of_ytdlp(said, kept):
    assert url_module._reason(yt_dlp.utils.DownloadError(f"ERROR: {said}")) == kept


def behind(cause):
    """A page error with ``cause`` two steps down, as yt-dlp nests them."""
    inner = RequestError("unable to handle the request", cause=cause)
    outer = yt_dlp.utils.ExtractorError(f"Unable to download webpage: {cause}", cause=inner, expected=True)
    return yt_dlp.utils.DownloadError(f"ERROR: [x] {outer}", (type(outer), outer, None))


def test_a_site_out_of_reach_is_named(tmp_cfg, monkeypatch, capsys):
    def said(error, url="https://www.Video.example:443/watch?v=1"):
        _install(monkeypatch, info(), info_error=error)
        assert main(["acquire", "url", "--url", url, "--info"]) == 1
        return json.loads(capsys.readouterr().out)["message"]

    lost = "HTTPSConnection(host='www.video.example', port=443): Failed to establish a new connection"
    named = "could not read the video page: www.video.example cannot be reached from this network"
    assert said(behind(TransportError(lost))) == named
    assert said(behind(TransportError(lost)), "www.video.example/watch?v=1") == named
    # The one before is known by its "__cause__" alone.
    chained = yt_dlp.utils.DownloadError("ERROR: gone")
    chained.__cause__ = TransportError(lost)
    assert said(chained) == named
    # A certificate, though a kind of TransportError, keeps its words; so does every other failure.
    certificate = said(behind(CertificateVerifyError("certificate verify failed")))
    assert "certificate verify failed" in certificate and "cannot be reached" not in certificate
    assert "HTTP Error 404: Not Found" in said(behind(answer(404)))
    # A chain that leads back to itself comes to an end.
    circle = RequestError("round and round")
    circle.cause = circle
    assert "round and round" in said(behind(circle))


def test_a_video_without_its_own_sound(monkeypatch, fake_asr, tmp_path, profile_on):
    said = "ERROR: [x] 1: Requested format is not available. Use --list-formats for a list of available formats"
    _install(monkeypatch, info(lang="en"), audio_error=said)
    with pytest.raises(NeedsUserFile) as exc:
        acquire_url("https://y/x", tmp_path, profile_on, False)
    assert str(exc.value) == FAILED_AUDIO_TEXT


# ---- a lecture page of MIT OpenCourseWare (Task 20l) ----

COURSE = "https://ocw.mit.edu/courses/knots-and-maps-fall-2030"
LECTURE = f"{COURSE}/resources/lecture-3/"
TRACK = f"{COURSE}/0a1b.vtt"
WATCH = "https://www.youtube.com/watch?v=abc_DEF-123"
UNREACHABLE = yt_dlp.utils.DownloadError("ERROR: [youtube] abc_DEF-123: no answer")


def course_page(videos=("abc_DEF-123",), tracks=("en",), body=""):
    """A synthetic page of the site: its players, one track per language, and ``body``."""
    lines = "".join(f'<track kind="captions" src="{TRACK}" srclang="{language}">' for language in tracks)
    players = "".join(
        f"""<video data-setup='{{"src": "https://www.youtube.com/embed/{video}"}}'>{lines}</video>""" for video in videos
    )
    title = "Lecture 3: Tying a Knot | Knots and Maps | Topology | MIT OpenCourseWare"
    return f"<html><head><title>{title}</title></head><body>{players}{body}</body></html>"


def youtube(**kwargs):
    """What YouTube says of the video: another title than the page's."""
    return {**info(**kwargs), "title": "3. Tying a Knot", "uploader": "Synthetic Channel", "webpage_url": WATCH}


def test_course_page_captions_without_youtube(tmp_cfg, monkeypatch, tmp_path, capsys):
    unit = tmp_path / "课程 资料" / "第1周"
    fake = _install(monkeypatch, info(), info_error=UNREACHABLE, pages={LECTURE: course_page(), TRACK: GOOD_VTT})
    assert main(["acquire", "url", "--url", LECTURE, "--unit", str(unit)]) == 0
    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert (result["title"], result["acquisition"]) == ("Lecture 3: Tying a Knot", "cc")
    assert result["health"]["duration_known"] is False and result["health"]["ok"] is True
    assert captured.err == ""
    src = read_source(unit)
    assert (src["url"], src["platform"], src["duration"]) == (WATCH, "youtube", None)
    assert (src["title"], src["lecture_language"], src["acquisition"]) == ("Lecture 3: Tying a Knot", "en", "cc")
    assert len(Transcript.from_json(UnitPaths(unit).transcript).segments) == 60
    assert fake.opened == [LECTURE, TRACK]
    # YouTube was asked for the length once, in a hurry, and for nothing else.
    assert fake.asked == [WATCH] and fake.caption_requests == [] and fake.downloads == []
    assert (fake.last_opts["socket_timeout"], fake.last_opts["extractor_retries"]) == (5, 0)
    assert all(not (BANNED & set(o)) and "no-certifi" in o["compat_opts"] for o in fake.all_opts)


def test_course_page_goes_on_without_a_length_whatever_happens(monkeypatch, tmp_path, profile_off):
    _install(monkeypatch, info(), info_error=RuntimeError("a fault of yt-dlp's own"),
             pages={LECTURE: course_page(), TRACK: GOOD_VTT})
    assert acquire_url(LECTURE, tmp_path, profile_off, False).ok


def test_course_page_takes_the_length_from_youtube(monkeypatch, tmp_path, profile_off, capsys):
    # Several tracks there and no language named: no choice was made among them, so no line says so.
    fake = _install(monkeypatch, youtube(subs={"de": [orig()], "en": [orig()]}), {("cc", "en"): GOOD_VTT},
                    pages={LECTURE: course_page(), TRACK: GOOD_VTT})
    h = acquire_url(LECTURE, tmp_path, profile_off, False)
    assert h.ok and h.duration_known and h.length_basis == "lecture"
    src = read_source(tmp_path)
    assert (src["duration"], src["title"], src["url"]) == (600.0, "Lecture 3: Tying a Knot", WATCH)
    assert fake.asked == [WATCH] and fake.caption_requests == []
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("pages, opened", [
    ({LECTURE: course_page(tracks=())}, [LECTURE]),
    ({LECTURE: course_page(tracks=("en", "de")), TRACK: GOOD_VTT}, [LECTURE]),      # which one is spoken?
    ({LECTURE: course_page()}, [LECTURE, TRACK]),                                   # it answers 404
    ({LECTURE: course_page(), TRACK: "WEBVTT\n\n"}, [LECTURE, TRACK]),
], ids=["no-track", "two-tracks", "not-found", "no-cues"])
def test_course_page_goes_on_to_youtubes_captions(monkeypatch, tmp_path, profile_off, pages, opened):
    fake = _install(monkeypatch, youtube(subs={"en": [orig()]}, lang="en"), {("cc", "en"): GOOD_VTT}, pages=pages)
    assert acquire_url(LECTURE, tmp_path, profile_off, False).ok
    assert fake.opened == opened
    assert fake.asked == [WATCH, WATCH] and fake.caption_requests == [("cc", "en")]
    # Now YouTube is needed: it is asked with the patience of every other call.
    assert {o["socket_timeout"] for o in fake.all_opts} == {15}
    src = read_source(tmp_path)
    assert (src["title"], src["url"], src["acquisition"]) == ("Lecture 3: Tying a Knot", WATCH, "cc")


def test_course_page_with_a_broken_track_goes_on(monkeypatch, tmp_path, profile_off, capsys):
    pages = {LECTURE: course_page(), TRACK: SHORT_VTT}
    fake = _install(monkeypatch, youtube(auto={"en-orig": [orig()]}, lang="en"), {("auto", "en-orig"): GOOD_VTT},
                    pages=pages)
    assert acquire_url(LECTURE, tmp_path / "auto", profile_off, False).ok
    assert read_source(tmp_path / "auto")["acquisition"] == "auto"
    assert fake.asked == [WATCH, WATCH]     # the page once, the track once
    # Nothing better there: the page's own track is kept, unhealthy, and is no choice among YouTube's.
    _install(monkeypatch, youtube(subs={"de": [orig()], "en": [orig()]}), caption_errors={("cc", "en")}, pages=pages)
    assert not acquire_url(LECTURE, tmp_path / "kept", profile_off, False).ok
    src = read_source(tmp_path / "kept")
    assert (src["acquisition"], src["lecture_language"], src["health"]["duration_known"]) == ("cc", "en", True)
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("switch", ["off", "on"])
@pytest.mark.parametrize("error, reason", [
    (UNREACHABLE, "could not read the video page: [youtube] abc_DEF-123: no answer"),
    (RuntimeError("a fault of yt-dlp's own"), "a fault of yt-dlp's own"),
], ids=["unreachable", "fault"])
def test_course_page_with_a_looping_track_is_kept_without_youtube(
    tmp_cfg, monkeypatch, fake_asr, tmp_path, capsys, switch, error, reason
):
    if switch == "on":
        assert main(["profile", "set", "public_video_audio", "on", "--i-understand"]) == 0
        capsys.readouterr()
    # Unhealthy without any length: YouTube is asked again, now with patience.
    pages = {LECTURE: course_page(), TRACK: "WEBVTT\n\n" + "\n".join(
        f"{_ts(i * 10)} --> {_ts(i * 10 + 9)}\nthe same words\n" for i in range(60))}
    fake = _install(monkeypatch, info(), info_error=error, pages=pages)
    assert main(["acquire", "url", "--url", LECTURE, "--unit", str(tmp_path)]) == 1
    assert [o["socket_timeout"] for o in fake.all_opts if "extract_flat" in o] == [5, 15]
    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert (result["status"], result["acquisition"], result["title"]) == ("unhealthy", "cc", "Lecture 3: Tying a Knot")
    assert result["health"]["ok"] is False and result["health"]["duration_known"] is False
    assert captured.err == (
        f"the page's own captions are not healthy, and YouTube could not be asked for better ones ({reason})\n"
    )
    src = read_source(tmp_path)
    assert (src["url"], src["platform"], src["duration"]) == (WATCH, "youtube", None)
    assert src["health"] == result["health"]
    assert len(Transcript.from_json(UnitPaths(tmp_path).transcript).segments) == 60
    # The sound lies on YouTube too: with the switch on it is not asked for.
    assert fake.sounds_asked == 0 and fake.caption_requests == [] and fake_asr.calls == []


def test_course_page_sound(monkeypatch, fake_asr, tmp_path, profile_on):
    fake = _install(monkeypatch, youtube(lang="en", duration=2400.0), pages={LECTURE: course_page(tracks=())})
    assert acquire_url(LECTURE, tmp_path, profile_on, False).ok
    assert fake.asked == [WATCH, WATCH] and fake.sounds_asked == 1
    src = read_source(tmp_path)
    assert (src["title"], src["url"], src["acquisition"]) == ("Lecture 3: Tying a Knot", WATCH, "asr")


def refusal(capsys, address, unit):
    """What both forms of the command say of a page that they refuse."""
    said = []
    for flags in (["--info"], ["--unit", str(unit)]):
        assert main(["acquire", "url", "--url", address, *flags]) == 1
        captured = capsys.readouterr()
        (line,) = captured.out.splitlines()
        result = json.loads(line)
        assert result["status"] == "error" and captured.err == ""
        said.append(result["message"])
    assert not unit.exists() and said[0] == said[1]
    return said[0]


def link(n):
    return f'<a href="/courses/knots-and-maps-fall-2030/resources/lecture-{n}/"><h5>Lecture {n}: Knots</h5></a>'


def test_course_page_without_a_video(tmp_cfg, monkeypatch, tmp_path, capsys):
    none = "this OpenCourseWare page holds no video; pass the address of a lecture's own page"
    listing = f"{COURSE}/video_galleries/video-lectures/"

    def said(body):
        fake = _install(monkeypatch, info(), pages={listing: course_page(videos=(), body=body)})
        message = refusal(capsys, listing, tmp_path / "unit")
        assert fake.asked == []     # yt-dlp's own reader of the site is not tried
        return message

    assert said("") == none
    assert said(link(1) + link(2)) == (
        f"{none}. It links to:\n"
        f"- Lecture 1: Knots {COURSE}/resources/lecture-1/\n"
        f"- Lecture 2: Knots {COURSE}/resources/lecture-2/"
    )
    lines = said("".join(link(n) for n in range(1, 56))).splitlines()
    assert len(lines) == 52
    assert lines[50] == f"- Lecture 50: Knots {COURSE}/resources/lecture-50/" and lines[51] == "- and 5 more"
    lines = said("".join(link(n) for n in range(1, 51))).splitlines()
    assert len(lines) == 51 and lines[50].startswith("- Lecture 50")


def test_course_page_with_several_videos(tmp_cfg, monkeypatch, tmp_path, capsys):
    several = "this OpenCourseWare page holds 2 videos; pass the address of one video's own page"
    videos = ("abc_DEF-123", "bcd_DEF-123")
    _install(monkeypatch, info(), pages={LECTURE: course_page(videos=videos)})
    assert refusal(capsys, LECTURE, tmp_path / "unit") == several
    _install(monkeypatch, info(), pages={LECTURE: course_page(videos=videos, body=link(7))})
    assert refusal(capsys, LECTURE, tmp_path / "unit") == (
        f"{several}. It links to:\n- Lecture 7: Knots {COURSE}/resources/lecture-7/")


def test_course_page_reached_by_a_redirect(tmp_cfg, monkeypatch, tmp_path, profile_off, capsys):
    old = "https://ocw.mit.edu/courses/topology/knots/video-lectures/lecture-3/index.htm"
    page = course_page().replace(TRACK, "../../0a1b.vtt")
    fake = _install(monkeypatch, info(), info_error=UNREACHABLE, pages={old: (LECTURE, page), TRACK: GOOD_VTT})
    assert acquire_url(old, tmp_path / "a", profile_off, False).ok
    assert fake.opened == [old, TRACK]
    page = course_page(videos=(), body='<a href="../lecture-4/">Lecture 4</a>')
    _install(monkeypatch, info(), pages={old: (LECTURE, page)})
    assert refusal(capsys, old, tmp_path / "b").endswith(f"- Lecture 4 {COURSE}/resources/lecture-4/")


@pytest.mark.parametrize("error, reason", [
    (TransportError("HTTPSConnection(host='ocw.mit.edu', port=443): no route"),
     "ocw.mit.edu cannot be reached from this network"),
    (CertificateVerifyError("certificate verify failed"), "certificate verify failed"),
    (answer(404), "HTTP Error 404: Not Found"),
], ids=["out-of-reach", "certificate", "not-found"])
def test_course_page_that_cannot_be_read(tmp_cfg, monkeypatch, tmp_path, capsys, error, reason):
    _install(monkeypatch, info(), pages={LECTURE: error})
    assert refusal(capsys, LECTURE, tmp_path / "unit") == f"could not read the video page: {reason}"


def test_course_page_info(tmp_cfg, monkeypatch, tmp_path, capsys):
    def told(**kwargs):
        fake = _install(monkeypatch, pages={LECTURE: course_page()}, **kwargs)
        assert main(["acquire", "url", "--url", LECTURE, "--info"]) == 0
        assert fake.opened == [LECTURE] and fake.asked == [WATCH] and fake.folders == []
        return json.loads(capsys.readouterr().out)

    assert told(info_dict=youtube(subs={"de": [orig()], "en": [orig()]}, auto={"en-orig": [orig()]})) == {
        "status": "ok", "title": "Lecture 3: Tying a Knot", "duration": 600.0, "uploader": "Synthetic Channel",
        "manual_captions": ["de", "en"], "automatic_captions": True, "captions_need_sign_in": False,
    }
    assert told(info_dict=info(), info_error=UNREACHABLE) == {
        "status": "ok", "title": "Lecture 3: Tying a Knot", "duration": None, "uploader": None,
        "manual_captions": ["en"], "automatic_captions": False, "captions_need_sign_in": False,
    }


@pytest.mark.parametrize("given", [
    LECTURE.removeprefix("https://"), LECTURE.removeprefix("https:"), f" {LECTURE} ",
], ids=["no-scheme", "two-slashes", "spaces"])
def test_course_page_address_as_a_learner_writes_it(monkeypatch, tmp_path, profile_off, given):
    fake = _install(monkeypatch, info(), info_error=UNREACHABLE, pages={LECTURE: course_page(), TRACK: GOOD_VTT})
    assert acquire_url(given, tmp_path, profile_off, False).ok
    assert fake.opened == [LECTURE, TRACK] and read_source(tmp_path)["url"] == WATCH


def test_a_file_of_the_course_site_is_ytdlps_matter(monkeypatch, tmp_path, profile_off):
    film = f"{COURSE}/lecture-3.mp4"
    fake = _install(monkeypatch, info(subs={"en": [orig()]}, lang="en"), {("cc", "en"): GOOD_VTT})
    assert acquire_url(film, tmp_path, profile_off, False).ok
    assert fake.opened == [] and fake.asked == [film, film]


def test_course_page_refuses_to_overwrite_first(monkeypatch, tmp_path, profile_off):
    fake = _install(monkeypatch, info(), info_error=UNREACHABLE, pages={LECTURE: course_page(), TRACK: GOOD_VTT})
    acquire_url(LECTURE, tmp_path, profile_off, False)
    fake.opened.clear()
    with pytest.raises(FileExistsError):
        acquire_url(LECTURE, tmp_path, profile_off, False)
    assert fake.opened == []
