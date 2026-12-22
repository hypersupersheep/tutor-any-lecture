"""The ffmpeg binary: find it, read a media file's duration and streams, convert a text
subtitle track to WebVTT, extract 16 kHz mono audio, sample small gray frames of a video and
save one full-size frame."""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .transcript import AcquireError

_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d{2}):(\d{2}(?:\.\d+)?)")
# One stream of input 0: "Stream #0:3[0x4](fre): Subtitle: hdmv_pgs_subtitle (pgssub), ..."
_STREAM_RE = re.compile(r"^\s*Stream #0:(\d+)(?:\[0x[0-9A-Fa-f]+\])?(?:\(([^)]*)\))?: (\w+): ([^\s,]+)")
# Subtitle codecs that hold text, which ffmpeg converts to WebVTT. Picture subtitles (PGS,
# DVD, DVB) are left out: they would need character recognition.
TEXT_SUBTITLE_CODECS = ("subrip", "srt", "ass", "ssa", "webvtt", "mov_text", "text")


@dataclass(frozen=True)
class Stream:
    """One stream of a media file, as ``ffmpeg -i`` lists it."""

    index: int
    kind: str  # video, audio, subtitle, data or attachment
    codec: str
    language: str | None  # the tag in brackets; None when missing or "und"
    attached_pic: bool  # a cover picture, not the recording's picture


def ffmpeg_exe() -> str:
    """ffmpeg on PATH, otherwise the binary bundled with imageio-ffmpeg.

    Raises ``AcquireError`` when neither exists (imageio-ffmpeg missing, or its binary gone).
    """
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg

        # Raises RuntimeError when the bundled binary is missing for this platform.
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError, OSError) as e:
        raise AcquireError("ffmpeg is not available: install ffmpeg, or reinstall imageio-ffmpeg") from e


def stderr_tail(raw: bytes, lines: int = 10) -> str:
    """The last ``lines`` lines of ffmpeg's stderr, decoded as UTF-8 with replacement."""
    text = raw.decode("utf-8", errors="replace").strip()
    return "\n".join(text.splitlines()[-lines:])


def media_duration(path: Path) -> float | None:
    """Seconds from ffmpeg's ``Duration:`` line, or None when it has none (e.g. ``N/A``)."""
    # "ffmpeg -i" with no output file exits non-zero by design, so no check=True here.
    proc = subprocess.run(
        [ffmpeg_exe(), "-hide_banner", "-nostdin", "-i", str(path)],
        capture_output=True,
    )
    m = _DURATION_RE.search(proc.stderr.decode("utf-8", errors="replace"))
    if m is None:
        return None
    h, mins, secs = m.groups()
    return int(h) * 3600 + int(mins) * 60 + float(secs)


def parse_streams(text: str) -> list[Stream]:
    """The streams of input 0 in ``ffmpeg -i`` output; lines from the first ``Output #`` on are not read."""
    streams: list[Stream] = []
    for line in text.splitlines():
        if line.startswith("Output #"):
            break
        m = _STREAM_RE.match(line)
        if m is None:
            continue
        index, language, kind, codec = m.groups()
        streams.append(Stream(
            int(index), kind.lower(), codec, None if language in (None, "und") else language,
            "(attached pic)" in line,
        ))
    return streams


def media_streams(path: Path) -> list[Stream]:
    """The streams of ``path``; a file ffmpeg cannot read gives ``[]``."""
    # As in media_duration, "ffmpeg -i" with no output file exits non-zero by design.
    proc = subprocess.run(
        [ffmpeg_exe(), "-hide_banner", "-nostdin", "-i", str(path)],
        capture_output=True,
    )
    return parse_streams(proc.stderr.decode("utf-8", errors="replace"))


def subtitle_vtt(path: Path, index: int) -> str | None:
    """Stream ``index`` of ``path`` converted to WebVTT text; None when ffmpeg cannot convert it.

    WebVTT rather than SRT, so that ``parse_vtt`` removes the ``<i>``, ``<b>`` and similar
    tags ffmpeg writes for styled cues and decodes entities such as ``&amp;``.
    """
    proc = subprocess.run(
        [ffmpeg_exe(), "-hide_banner", "-nostdin", "-i", str(path), "-map", f"0:{index}",
         "-c:s", "webvtt", "-f", "webvtt", "pipe:1"],
        capture_output=True,
    )
    if proc.returncode != 0:
        return None
    return proc.stdout.decode("utf-8", errors="replace")


def extract_audio(src: Path, dst_wav: Path) -> None:
    """Write ``src``'s audio to ``dst_wav`` as 16 kHz mono 16-bit PCM."""
    proc = subprocess.run(
        [ffmpeg_exe(), "-nostdin", "-y", "-i", str(src),
         "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(dst_wav)],
        capture_output=True,
    )
    if proc.returncode != 0:
        raise AcquireError(f"ffmpeg could not extract audio from {src}:\n{stderr_tail(proc.stderr)}")


def sample_gray_frames(path: Path, index: int, every_s: float, size: int = 64) -> list[bytes]:
    """One ``size`` x ``size`` gray frame of stream ``index`` every ``every_s`` seconds, as raw bytes.

    The frames come in time order. Frame k is the picture on screen at ``k * every_s`` seconds
    of the file's timeline: the last one whose time is not after it, or the first picture when
    the video track has not started yet. ``save_frame`` saves the same picture for that second.
    A shorter tail is dropped.
    """
    # start_time=0 pins the fps filter's first output to 0 s, so frame k is at k * every_s
    # whatever the first video timestamp; the frames before it repeat the first picture.
    # round=up moves a picture's time up to the next sample, never back to one before it (the
    # filter's default, near, does that), so a sample never shows a picture that comes later.
    proc = subprocess.run(
        [ffmpeg_exe(), "-hide_banner", "-nostdin", "-i", str(path), "-map", f"0:{index}",
         "-vf", f"fps=1/{every_s:g}:start_time=0:round=up,scale={size}:{size}:flags=area,format=gray",
         "-f", "rawvideo", "pipe:1"],
        capture_output=True,
    )
    if proc.returncode != 0:
        raise AcquireError(f"ffmpeg could not read frames from {path.name}:\n{stderr_tail(proc.stderr)}")
    step = size * size
    data = proc.stdout
    return [data[i:i + step] for i in range(0, len(data) - step + 1, step)]


def save_frame(path: Path, index: int, seconds: float, dst: Path) -> None:
    """Save the picture of stream ``index`` on screen at ``seconds`` to ``dst`` as a full-size JPEG.

    It is the picture ``sample_gray_frames`` reads for that second: the last one whose time is
    not after ``seconds``, or the first picture when the video track has not started yet.
    """
    # An accurate seek would drop every picture before ``seconds``, and so save the next one.
    # -noaccurate_seek keeps the pictures from the key picture before ``seconds`` on, with times
    # below 0; the fps filter's first output, at 0, is then the last picture not after ``seconds``.
    # tpad repeats the last picture of the file for as long as fps asks: when no picture is stored
    # after ``seconds`` (the end of a sparse .avi), all times are below 0 and fps would put out nothing.
    proc = subprocess.run(
        [ffmpeg_exe(), "-hide_banner", "-nostdin", "-y", "-noaccurate_seek", "-ss", f"{seconds:.3f}",
         "-i", str(path), "-map", f"0:{index}",
         "-vf", "tpad=stop=-1:stop_mode=clone,fps=1:start_time=0:round=up",
         "-frames:v", "1", "-update", "1", "-q:v", "3", str(dst)],
        capture_output=True,
    )
    if proc.returncode != 0 or not Path(dst).is_file():
        raise AcquireError(
            f"ffmpeg could not save the frame at {seconds:g} s of {path.name}:\n{stderr_tail(proc.stderr)}"
        )
