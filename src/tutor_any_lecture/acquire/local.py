"""Local media (a video or audio file on disk) to a transcript: a subtitle track inside it, else ASR."""

from __future__ import annotations

import dataclasses
import importlib.metadata
import os
import re
import shutil
import stat
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from tutor_any_lecture import __version__, asr, slides

from ..ffmpeg import TEXT_SUBTITLE_CODECS, Stream, extract_audio, media_duration, media_streams, subtitle_vtt
from ..profile import Profile
from ..rolling import is_rolling, unroll
from ..source import SourceInfo, sha256_file, slide_digests
from ..transcript import (
    NO_SPEECH,
    AcquireError,
    EmptyTranscript,
    Health,
    Segment,
    Transcript,
    health,
    parse_vtt,
    primary_subtag,
)
from ..unit import UnitPaths, refuse_overwrite

# The tool's temporary folders sit under one parent in the system temp folder: on POSIX
# "tutor-any-lecture-<uid>", private to the user (mode 0700); on Windows, where the
# temp folder already belongs to one user, "tutor-any-lecture".
TEMP_PARENT = "tutor-any-lecture"
# A folder under the parent older than this was left by a run that was killed outright.
STALE_SECONDS = 24 * 3600


def _sweep_stale(parent: Path) -> None:
    """Remove the folders under ``parent`` older than ``STALE_SECONDS``. Errors are ignored."""
    try:
        entries = list(parent.iterdir())
    except OSError:
        return
    cutoff = time.time() - STALE_SECONDS
    for entry in entries:
        try:
            info = entry.lstat()
            if entry.is_symlink() or not entry.is_dir() or info.st_mtime >= cutoff:
                continue
            shutil.rmtree(entry, ignore_errors=True)
        except OSError:
            continue


def _is_private(path: Path) -> bool:
    """A real directory (not a symbolic link), owned by this user, writable by no one else."""
    try:
        info = os.lstat(path)
    except OSError:
        return False
    return (
        stat.S_ISDIR(info.st_mode)
        and info.st_uid == os.getuid()
        and not info.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
    )


def _shared_parent(base: Path) -> Path | None:
    """The tool's parent under ``base``, created when missing; None when it cannot be trusted.

    Someone else could have put a folder, a link or a file at the POSIX path first: such
    a path is never used, so it never holds this user's audio and is never swept.
    """
    if os.name == "nt":
        parent = base / TEMP_PARENT
        parent.mkdir(parents=True, exist_ok=True)
        return parent
    parent = base / f"{TEMP_PARENT}-{os.getuid()}"
    try:
        parent.mkdir(mode=0o700)
    except FileExistsError:
        pass  # checked below, never changed: it may not be ours
    else:
        os.chmod(parent, 0o700)  # mkdir's mode is narrowed by the umask; set it exactly
    return parent if _is_private(parent) else None


def _new_run_folder() -> tuple[Path, Path | None]:
    """A new folder for this run, and the fresh parent to remove with it (None if shared).

    The shared parent is swept of stale folders first. When it cannot be used, the run
    gets a fresh private parent of its own and sweeps nothing.
    """
    base = Path(tempfile.gettempdir())
    parent = None
    try:
        parent = _shared_parent(base)
        if parent is not None:
            _sweep_stale(parent)
            return Path(tempfile.mkdtemp(prefix="run-", dir=parent)), None
    except OSError:
        # Fall back to a fresh parent. A trusted parent holding nothing goes first, so a
        # failed run leaves no empty folder behind.
        if parent is not None:
            _remove_if_empty(parent)
    own = None
    try:
        own = Path(tempfile.mkdtemp(prefix=f"{TEMP_PARENT}-", dir=base))
        return Path(tempfile.mkdtemp(prefix="run-", dir=own)), own
    except OSError as e:
        if own is not None:
            _remove_if_empty(own)
        raise AcquireError(f"could not create a temporary folder in {base}: {e}") from e


def _remove_if_empty(folder: Path) -> None:
    """Remove ``folder`` if it is empty; otherwise, or on any error, leave it."""
    try:
        folder.rmdir()  # rmdir removes only an empty folder
    except OSError:
        pass


@contextmanager
def temp_dir():
    """A new folder under the tool's temp parent, removed when the block ends, however it ends.

    Outside the unit and the user's folders. ``main`` turns SIGTERM into ``SystemExit``,
    so a stopped command removes it too. Raises ``AcquireError`` when no temporary folder
    can be created.
    """
    tmp, own_parent = _new_run_folder()
    try:
        yield tmp
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        if tmp.exists():
            print(f"warning: could not delete the temporary folder {tmp}; delete it by hand", file=sys.stderr)
        elif own_parent is not None:
            shutil.rmtree(own_parent, ignore_errors=True)


def _require_file(path: Path) -> None:
    if not path.is_file():
        raise FileNotFoundError(f"{path} does not exist or is not a file")


def transcribe_audio(
    audio: Path,
    unit: Path,
    profile: Profile,
    force: bool,
    budget_minutes: float | None = None,
    backend: str | None = None,
    model: str | None = None,
) -> Health:
    """Transcribe ``audio`` as it is (no extraction) into the unit."""
    refuse_overwrite(unit, force)
    audio = Path(audio)
    _require_file(audio)
    return _transcribe_into_unit(audio, audio, media_duration(audio), unit, profile, budget_minutes, backend, model)


def acquire_local(
    file: Path,
    unit: Path,
    profile: Profile,
    force: bool,
    budget_minutes: float | None = None,
) -> Health:
    """Write ``file``'s first healthy text subtitle track into the unit as its transcript;
    tracks in the profile's lecture language are tried first.

    Without one, extract ``file``'s audio to a temp folder, transcribe it into the unit and
    delete the audio. ``budget_minutes`` matters only then. A file without sound raises
    ``AcquireError`` before a speech-recognition backend is looked for.
    """
    refuse_overwrite(unit, force)
    file = Path(file)
    _require_file(file)
    duration = media_duration(file)
    streams = media_streams(file)
    h = _embedded_track_into_unit(file, streams, duration, unit, profile.lecture_language)
    if h is not None:
        return h
    # Before the backend: installing speech recognition would not help a file without sound.
    if not any(s.kind == "audio" for s in streams):
        if _has_picture(streams):
            raise AcquireError(
                f"{file.name} has no sound: import a transcript (acquire import), or take key frames (keyframes)"
            )
        raise AcquireError(
            f"{file.name} cannot be read as a video or audio file: it is another kind of file, or damaged; "
            "a transcript or caption file goes to acquire import"
        )
    # Before the extraction, so a missing backend or model costs no audio work.
    backend, model = asr.resolve_backend()
    asr.fetch_model(backend, model)
    # Removed also when transcription fails or the command is stopped.
    with temp_dir() as tmp:
        wav = tmp / "audio.wav"
        extract_audio(file, wav)
        return _transcribe_into_unit(wav, file, duration, unit, profile, budget_minutes, backend, model)


def _has_picture(streams: list[Stream]) -> bool:
    """Whether a recording has a video stream; a cover picture is none."""
    return any(s.kind == "video" and not s.attached_pic for s in streams)


def _embedded_track_into_unit(
    file: Path, streams: list[Stream], duration: float | None, unit: Path, lecture_language: str
) -> Health | None:
    """Write the first healthy text subtitle track of ``file``; None when there is none.

    The tracks in ``lecture_language`` come first (none do when it is "auto"), then the
    others, each group in file order.

    Only a file with audio, or with a video stream that is not a cover picture, has its
    tracks read: a bare subtitle file is one ``subrip`` stream to ffmpeg. A track ffmpeg
    cannot convert, an empty one and an unhealthy one are skipped, and nothing is written
    for them.
    """
    if not any(s.kind == "audio" for s in streams) and not _has_picture(streams):
        return None
    tracks = [s for s in streams if s.kind == "subtitle" and s.codec in TEXT_SUBTITLE_CODECS]
    wanted = primary_subtag(_bcp47(lecture_language))
    if wanted is not None:
        # The sort is stable, so each group keeps the file's order.
        tracks.sort(key=lambda s: primary_subtag(_bcp47(s.language)) != wanted)
    for stream in tracks:
        text = subtitle_vtt(file, stream.index)
        if text is None:
            continue
        segments = parse_vtt(text)
        if stream.codec in ("ass", "ssa"):
            segments = _clean_ass(segments)
        if is_rolling(segments):
            segments = unroll(segments)
        if not segments:
            continue
        h = health(segments, duration)
        if not h.ok:
            continue
        paths = UnitPaths(unit).ensure()
        # Only source.json takes the track's language tag; the transcript states no language of its own.
        paths.transcript.write_text(Transcript(segments, None).to_json(), encoding="utf-8", newline="\n")
        SourceInfo(
            kind="local",
            title=file.stem,
            url=None,
            platform=None,
            duration=duration,
            lecture_language=_bcp47(stream.language),
            acquisition="embedded",
            health=dataclasses.asdict(h),
            tool_versions={"tutor-any-lecture": __version__},
            inputs_sha256={**slide_digests(paths.source), file.name: sha256_file(file)},
        ).write(paths.source)
        return h
    return None


# An ASS vector drawing ({\p1}m 0 0 l 100 0 …) as ffmpeg leaves it in a cue: a move, then at
# least one more command, each with pairs of numbers. A "c" closes a shape: it belongs to the
# drawing at the cue's end or right before the next command, and is a word anywhere else.
# A number must end where its digits end, so a text splits into numbers in one way only;
# without that, a failed match retries every split of every digit run (exponential time).
_ASS_NUMBER = r"\s*-?[0-9]+(?:\.[0-9]+)?(?!\.?[0-9])"
_ASS_PAIRS = rf"(?:{_ASS_NUMBER}{_ASS_NUMBER})+"
_ASS_MOVES = re.compile(rf"m{_ASS_PAIRS}")
_ASS_DRAWING = re.compile(rf"m{_ASS_PAIRS}(?:\s*(?:c\s*)?[mnlbsp]{_ASS_PAIRS})+(?:\s*c$)?")


def _clean_ass(segments: list[Segment]) -> list[Segment]:
    """An ASS/SSA track's cues as text: ``\\h`` (a hard space) becomes a space and a vector
    drawing is cut out, both of which ffmpeg keeps in its WebVTT output. A cue is dropped when
    nothing is left of it, or when it only moves the pen (``m 0 0``)."""
    cleaned = []
    for s in segments:
        text = " ".join(s.text.replace("\\h", " ").split())
        text = " ".join(_ASS_DRAWING.sub(" ", text).split())
        if text and not _ASS_MOVES.fullmatch(text):
            cleaned.append(dataclasses.replace(s, text=text))
    return cleaned


# The ISO 639-2 codes that have a two-letter form (ISO 639-1), the bibliographic ones too (ger, chi).
_TWO_LETTER_CODES = dict(pair.split(":") for pair in """
    aar:aa abk:ab afr:af aka:ak alb:sq amh:am ara:ar arg:an arm:hy asm:as ava:av ave:ae aym:ay aze:az bak:ba
    bam:bm baq:eu bel:be ben:bn bih:bh bis:bi bod:bo bos:bs bre:br bul:bg bur:my cat:ca ces:cs cha:ch che:ce
    chi:zh chu:cu chv:cv cor:kw cos:co cre:cr cym:cy cze:cs dan:da deu:de div:dv dut:nl dzo:dz ell:el eng:en
    epo:eo est:et eus:eu ewe:ee fao:fo fas:fa fij:fj fin:fi fra:fr fre:fr fry:fy ful:ff geo:ka ger:de gla:gd
    gle:ga glg:gl glv:gv gre:el grn:gn guj:gu hat:ht hau:ha heb:he her:hz hin:hi hmo:ho hrv:hr hun:hu hye:hy
    ibo:ig ice:is ido:io iii:ii iku:iu ile:ie ina:ia ind:id ipk:ik isl:is ita:it jav:jv jpn:ja kal:kl kan:kn
    kas:ks kat:ka kau:kr kaz:kk khm:km kik:ki kin:rw kir:ky kom:kv kon:kg kor:ko kua:kj kur:ku lao:lo lat:la
    lav:lv lim:li lin:ln lit:lt ltz:lb lub:lu lug:lg mac:mk mah:mh mal:ml mao:mi mar:mr may:ms mkd:mk mlg:mg
    mlt:mt mon:mn mri:mi msa:ms mya:my nau:na nav:nv nbl:nr nde:nd ndo:ng nep:ne nld:nl nno:nn nob:nb nor:no
    nya:ny oci:oc oji:oj ori:or orm:om oss:os pan:pa per:fa pli:pi pol:pl por:pt pus:ps que:qu roh:rm ron:ro
    rum:ro run:rn rus:ru sag:sg san:sa sin:si slk:sk slo:sk slv:sl sme:se smo:sm sna:sn snd:sd som:so sot:st
    spa:es sqi:sq srd:sc srp:sr ssw:ss sun:su swa:sw swe:sv tah:ty tam:ta tat:tt tel:te tgk:tg tgl:tl tha:th
    tib:bo tir:ti ton:to tsn:tn tso:ts tuk:tk tur:tr twi:tw uig:ug ukr:uk urd:ur uzb:uz ven:ve vie:vi vol:vo
    wel:cy wln:wa wol:wo xho:xh yid:yi yor:yo zha:za zho:zh zul:zu
""".split())


def _bcp47(tag: str | None) -> str | None:
    """A track's language tag as a BCP 47 code: ``eng`` becomes ``en``; None without a tag or with ``und``."""
    code = (tag or "und").lower()
    return None if code == "und" else _TWO_LETTER_CODES.get(code, tag)


def _transcribe_into_unit(
    audio: Path,
    origin: Path,
    duration: float | None,
    unit: Path,
    profile: Profile,
    budget_minutes: float | None,
    backend: str | None,
    model: str | None,
) -> Health:
    """Transcribe ``audio``; write transcript.json and source.json describing ``origin``, ``duration`` long."""
    language = None if profile.lecture_language == "auto" else profile.lecture_language
    prompt = slides.slide_terms(slides.load_pages(unit))
    budget = asr.default_budget_minutes(duration) if budget_minutes is None else budget_minutes
    name, model = asr.resolve_backend(backend, model)

    transcript = asr.transcribe(audio, language, prompt, budget, backend=name, model=model)
    if not transcript.segments:
        raise EmptyTranscript(NO_SPEECH)

    h = health(transcript.segments, duration)
    paths = UnitPaths(unit).ensure()
    paths.transcript.write_text(transcript.to_json(), encoding="utf-8", newline="\n")
    SourceInfo(
        kind="local",
        title=origin.stem,
        url=None,
        platform=None,
        duration=duration,
        lecture_language=transcript.language,
        acquisition="asr",
        health=dataclasses.asdict(h),
        tool_versions=_tool_versions(name, model, getattr(transcript, "device", None)),
        inputs_sha256={**slide_digests(paths.source), origin.name: sha256_file(origin)},
    ).write(paths.source)
    return h


def _tool_versions(name: str, model: str | None, device: str | None) -> dict:
    # device: what asr.transcribe reports (an AsrTranscript); None for any other transcript.
    versions = {"asr_backend": name, "asr_model": model, "asr_device": device}
    package = asr.BACKEND_PACKAGES.get(name)
    if package is not None:
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            pass
    return versions
