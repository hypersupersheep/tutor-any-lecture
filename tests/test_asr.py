import functools
import importlib.util
import json
import os
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest

from tutor_any_lecture import asr, ffmpeg
from tutor_any_lecture.asr import (BackendMissing, BudgetExceeded, default_budget_minutes,
                                   select_model, transcribe)
from tutor_any_lecture.ffmpeg import extract_audio, ffmpeg_exe
from tutor_any_lecture.transcript import AcquireError, Segment, Transcript

PROMPT = "Black-Scholes, martingale"


# Local helpers. Module-level on purpose: the spawn child unpickles them by reference.
def _echo_backend(audio, model, **kwargs):
    return Transcript([Segment(0.0, 1.0, json.dumps(kwargs, default=str))], None)


def _slow_backend(audio, model, seconds=5, **kwargs):
    time.sleep(seconds)
    return Transcript([], None)


def _lang_backend(audio, model, **kwargs):
    return Transcript([Segment(0.0, 1.0, "x")], "zh-Hans")


def _boom_backend(audio, model, **kwargs):
    raise ValueError("boom")


def _dying_backend(audio, model, **kwargs):
    os._exit(7)


def _chatty_backend(audio, model, **kwargs):
    print("backend chatter")
    return Transcript([Segment(0.0, 1.0, "x")], None)


def _boom(audio, model, **kwargs):
    raise RuntimeError("boom")


def _long_boom(audio, model, **kwargs):
    raise RuntimeError("\n".join(f"detail {i}" for i in range(10)))


def _logging_backend(audio, model, log, fail_on=None, sleep_on=None, die_on=None, **kwargs):
    """Appends "device model compute_type" to ``log``; fails, sleeps or dies on the device named."""
    device = kwargs.get("device")
    with open(log, "a", encoding="utf-8", newline="\n") as f:
        f.write(f"{device} {model} {kwargs.get('compute_type')}\n")
    if die_on == "any":
        os._exit(7)   # no reply at all, as when a native library crashes the process
    if fail_on == "any" or (fail_on is not None and fail_on == device):
        raise RuntimeError(f"{device} failed\nsecond line")
    if sleep_on is not None and sleep_on == device:
        time.sleep(30)   # far past the 5 s the budget test allows, however slow the start-ups
    return Transcript([Segment(0.0, 1.0, f"from {device}")], None)


def _env_backend(audio, model, **kwargs):
    names = ("HF_HUB_OFFLINE", "HF_HUB_DISABLE_TELEMETRY")
    return Transcript([Segment(0.0, 1.0, json.dumps({n: os.environ.get(n) for n in names}))], None)


def _native_noise(audio, model, **kwargs):
    os.write(1, b"native noise\n")   # what native code does: bypasses sys.stdout
    return Transcript([Segment(0.0, 1.0, "x")], None)


def fake_failing_ffmpeg(monkeypatch):
    """Local helper: every ffmpeg run exits 1 with an error on stderr."""
    def run(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 1, b"", b"Invalid data found when processing input\n")

    monkeypatch.setattr(ffmpeg.subprocess, "run", run)


def no_child_process(monkeypatch):
    """Local helper: records any attempt to set up the ASR child process."""
    started = []
    monkeypatch.setattr(asr.multiprocessing, "get_context", lambda *a, **k: started.append(a) or pytest.fail("child started"))
    return started


def run_with_fake_backend(monkeypatch, name="fake"):
    monkeypatch.setitem(asr.BACKENDS, name, _echo_backend)
    # A real backend name is checked for its package; the fake stands in for it.
    monkeypatch.setattr(asr, "_installed", lambda module: True)
    monkeypatch.setattr(asr, "model_cached", lambda backend, model: False)
    monkeypatch.setattr(asr, "fetch_model", lambda backend, model: None)
    t = transcribe(Path("unused.wav"), None, PROMPT, budget_minutes=1, backend=name, model="x")
    return json.loads(t.segments[0].text)


def install_logging_backend(monkeypatch, tmp_path, name, cuda, **options):
    """Local helper: registers _logging_backend as ``name``; returns a reader of its calls."""
    log = tmp_path / "calls.txt"
    monkeypatch.setitem(asr.BACKENDS, name, functools.partial(_logging_backend, log=str(log), **options))
    monkeypatch.setattr(asr, "_installed", lambda module: True)
    monkeypatch.setattr(asr, "_cuda_devices", lambda: 1 if cuda else 0)
    monkeypatch.setattr(asr, "model_cached", lambda backend, model: False)
    monkeypatch.setattr(asr, "fetch_model", lambda backend, model: None)

    def calls():
        if not log.exists():
            return []
        return [tuple(line.split(" ")) for line in log.read_text(encoding="utf-8").splitlines()]

    return calls


def fake_slow_backend(monkeypatch, seconds=5):
    monkeypatch.setitem(asr.BACKENDS, "fake", functools.partial(_slow_backend, seconds=seconds))


def test_select_model_cpu(monkeypatch):
    monkeypatch.setattr(asr, "_cuda_devices", lambda: 0)
    assert select_model("faster") == "small"


def test_params_are_fixed(monkeypatch):
    # the echo fake reports its kwargs through its return value
    seen = run_with_fake_backend(monkeypatch)
    assert seen["condition_on_previous_text"] is False
    assert seen["word_timestamps"] is True
    assert seen["hallucination_silence_threshold"] == 2
    assert seen["initial_prompt"] == PROMPT
    assert seen["language"] is None
    assert "vad_filter" not in seen
    seen = run_with_fake_backend(monkeypatch, name="faster")
    assert seen["vad_filter"] is True


def test_budget_exceeded(monkeypatch, tmp_path):
    fake_slow_backend(monkeypatch, seconds=5)
    with pytest.raises(BudgetExceeded):
        transcribe(tmp_path / "a.wav", None, "", budget_minutes=0.01, backend="fake")


def test_transcribe_language_rule(monkeypatch):
    monkeypatch.setitem(asr.BACKENDS, "fake", _lang_backend)
    # no language given: the backend's "zh-Hans" -> primary subtag "zh"
    assert transcribe(Path("unused.wav"), None, "", budget_minutes=1, backend="fake").language == "zh"
    # language given: it wins over the backend's report; "en-GB" -> "en"
    assert transcribe(Path("unused.wav"), "en-GB", "", budget_minutes=1, backend="fake").language == "en"


def test_backend_error_is_reported(monkeypatch):
    monkeypatch.setitem(asr.BACKENDS, "fake", _boom_backend)
    with pytest.raises(RuntimeError, match="boom"):
        transcribe(Path("unused.wav"), None, "", budget_minutes=1, backend="fake")


def test_child_exit_without_reply_is_runtime_error(monkeypatch):
    monkeypatch.setitem(asr.BACKENDS, "fake", _dying_backend)
    with pytest.raises(RuntimeError, match="without a result"):
        transcribe(Path("unused.wav"), None, "", budget_minutes=1, backend="fake")


def test_backend_output_goes_to_stderr(monkeypatch, capfd):
    monkeypatch.setitem(asr.BACKENDS, "fake", _chatty_backend)
    transcribe(Path("unused.wav"), None, "", budget_minutes=1, backend="fake")
    captured = capfd.readouterr()
    assert "backend chatter" not in captured.out and "backend chatter" in captured.err


def test_unknown_backend_is_backend_missing():
    with pytest.raises(BackendMissing):
        transcribe(Path("unused.wav"), None, "", budget_minutes=1, backend="no-such-backend")


def test_default_budget_minutes():
    assert default_budget_minutes(None) == 30.0
    assert default_budget_minutes(600) == 30.0     # 2 * 600 / 60 = 20, below the floor of 30
    assert default_budget_minutes(3600) == 120.0   # 2 * 3600 / 60 = 120


def test_load_audio_array_float32_16k(tmp_path):
    np = pytest.importorskip("numpy")
    src = tmp_path / "第 1 周" / "tone.wav"
    src.parent.mkdir()
    subprocess.run([ffmpeg_exe(), "-f", "lavfi", "-i", "sine=frequency=440:duration=2", str(src)],
                   check=True, capture_output=True)
    arr = asr._load_audio_array(src)
    assert arr.dtype == np.float32 and arr.ndim == 1
    assert abs(arr.size - 32000) <= 800            # 2 s at 16 kHz = 32000 samples, within 0.05 s
    assert 0.0 < float(np.abs(arr).max()) <= 1.0


@pytest.mark.parametrize("backend", ["mlx", "faster"])
def test_a_backend_gives_its_library_samples_and_never_a_path(monkeypatch, backend):
    samples, decoded, handed = object(), [], []

    def load(path):
        decoded.append(path)
        return samples

    class WhisperModel:
        def __init__(self, model, **options):
            pass

        def transcribe(self, audio, **options):
            handed.append(audio)
            return iter([types.SimpleNamespace(start=0, end=1, text=" x ", words=None)]), types.SimpleNamespace(language="en")

    def mlx_transcribe(audio, **options):
        handed.append(audio)
        return {"segments": [{"start": 0, "end": 1, "text": " x "}], "language": "en"}

    monkeypatch.setattr(asr, "_load_audio_array", load)
    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=WhisperModel))
    monkeypatch.setitem(sys.modules, "mlx_whisper", types.SimpleNamespace(transcribe=mlx_transcribe))
    result = asr.BACKENDS[backend]("课程 资料/a.wav", "m", language=None, initial_prompt="")
    assert len(handed) == 1 and handed[0] is samples
    assert decoded == [Path("课程 资料/a.wav")]
    assert result == Transcript([Segment(0.0, 1.0, "x")], "en")


def test_extract_audio_failure_is_acquire_error(monkeypatch, tmp_path):
    fake_failing_ffmpeg(monkeypatch)
    with pytest.raises(AcquireError) as exc:
        extract_audio(tmp_path / "in.mp4", tmp_path / "out.wav")
    assert "could not extract audio" in str(exc.value) and "Invalid data found" in str(exc.value)


def test_audio_decode_failure_is_acquire_error(monkeypatch, tmp_path):
    pytest.importorskip("numpy")
    fake_failing_ffmpeg(monkeypatch)
    with pytest.raises(AcquireError, match="could not decode"):
        asr._load_audio_array(tmp_path / "in.wav")


def test_backend_failure_is_acquire_error(monkeypatch):
    monkeypatch.setitem(asr.BACKENDS, "fake", _boom)
    with pytest.raises(AcquireError) as exc:
        transcribe(Path("unused.wav"), None, "", budget_minutes=1, backend="fake")
    assert "boom" in str(exc.value)


def test_child_exit_without_reply_is_acquire_error(monkeypatch):
    monkeypatch.setitem(asr.BACKENDS, "fake", _dying_backend)
    with pytest.raises(AcquireError, match="without a result"):
        transcribe(Path("unused.wav"), None, "", budget_minutes=1, backend="fake")


def test_named_backend_without_any_backend_gives_installer_hint(monkeypatch):
    monkeypatch.setattr(importlib.util, "find_spec", lambda name, *args, **kwargs: None)
    started = no_child_process(monkeypatch)
    for name in ("faster", "mlx"):
        with pytest.raises(BackendMissing) as exc:
            asr.resolve_backend(name)
        assert str(exc.value) == asr.NO_BACKEND
    with pytest.raises(BackendMissing) as exc:
        transcribe(Path("unused.wav"), None, "", budget_minutes=1, backend="faster")
    assert str(exc.value) == asr.NO_BACKEND
    assert started == []


_REAL_FIND_SPEC = importlib.util.find_spec


def _only_installed(monkeypatch, module):
    """find_spec finds only ``module`` (any real spec stands in for it)."""
    monkeypatch.setattr(
        importlib.util, "find_spec",
        lambda name, *args, **kwargs: _REAL_FIND_SPEC("json") if name == module else None,
    )


def test_named_backend_not_installed_beside_the_other_is_pip_hint(monkeypatch):
    started = no_child_process(monkeypatch)
    _only_installed(monkeypatch, "mlx_whisper")
    with pytest.raises(BackendMissing) as exc:
        asr.resolve_backend("faster")
    assert str(exc.value) == "ASR backend 'faster' is not installed: pip install faster-whisper"
    with pytest.raises(BackendMissing, match="faster-whisper"):
        transcribe(Path("unused.wav"), None, "", budget_minutes=1, backend="faster")
    _only_installed(monkeypatch, "faster_whisper")
    with pytest.raises(BackendMissing) as exc:
        asr.resolve_backend("mlx")
    assert str(exc.value) == "ASR backend 'mlx' is not installed: pip install mlx-whisper"
    assert started == []


def test_child_error_carries_traceback_tail(monkeypatch):
    monkeypatch.setitem(asr.BACKENDS, "fake", _boom)
    with pytest.raises(AcquireError) as exc:
        transcribe(Path("unused.wav"), None, "", budget_minutes=1, backend="fake")
    message = str(exc.value)
    assert message.startswith("ASR backend 'fake' failed: RuntimeError: boom\n")
    assert "_boom" in message


def test_child_native_stdout_goes_to_stderr(monkeypatch, capfd):
    monkeypatch.setitem(asr.BACKENDS, "fake", _native_noise)
    t = transcribe(Path("unused.wav"), None, "", budget_minutes=1, backend="fake")
    assert [s.text for s in t.segments] == ["x"]
    captured = capfd.readouterr()
    assert "native noise" not in captured.out and "native noise" in captured.err


def test_media_duration_unknown_is_none(monkeypatch, tmp_path):
    def run(argv, **kwargs):
        stderr = b"Input #0, srt, from 'x.srt':\n  Duration: N/A, bitrate: N/A\n"
        return subprocess.CompletedProcess(argv, 1, b"", stderr)

    monkeypatch.setattr(ffmpeg.subprocess, "run", run)
    assert ffmpeg.media_duration(tmp_path / "x.srt") is None


NO_BACKEND = ("speech recognition is not installed: run the installer again with --with-asr "
              "(Windows: -WithAsr), then rerun this command")


def test_no_backend_installed_is_backend_missing(monkeypatch):
    monkeypatch.setattr(asr, "_installed", lambda module: False)
    with pytest.raises(BackendMissing, match="speech recognition is not installed"):
        asr.select_backend()


def test_no_backend_message_names_the_installer_flag(monkeypatch):
    monkeypatch.setattr(asr, "_installed", lambda module: False)
    with pytest.raises(BackendMissing) as exc:
        asr.resolve_backend()
    assert str(exc.value) == NO_BACKEND
    assert "--with-asr" in str(exc.value) and "-WithAsr" in str(exc.value)


def test_select_model_follows_the_ram_threshold(monkeypatch):
    monkeypatch.setattr(asr, "_ram_bytes", lambda: 16 * asr.GIB - 1)
    assert select_model("mlx") == "mlx-community/whisper-small-mlx"
    monkeypatch.setattr(asr, "_ram_bytes", lambda: 16 * asr.GIB)
    assert select_model("mlx") == "mlx-community/whisper-large-v3-turbo"


def test_missing_ffmpeg_is_acquire_error(monkeypatch):
    import imageio_ffmpeg

    def no_bundled_ffmpeg():
        raise RuntimeError("no ffmpeg exe could be found")

    monkeypatch.setattr(ffmpeg.shutil, "which", lambda name: None)
    monkeypatch.setattr(imageio_ffmpeg, "get_ffmpeg_exe", no_bundled_ffmpeg)
    with pytest.raises(AcquireError) as exc:
        ffmpeg_exe()
    assert str(exc.value).startswith("ffmpeg is not available")
    assert str(exc.value) == "ffmpeg is not available: install ffmpeg, or reinstall imageio-ffmpeg"


def test_child_error_line_appears_once(monkeypatch):
    monkeypatch.setitem(asr.BACKENDS, "fake", _boom)
    with pytest.raises(AcquireError) as exc:
        transcribe(Path("unused.wav"), None, "", budget_minutes=1, backend="fake")
    message = str(exc.value)
    assert message.startswith("ASR backend 'fake' failed: RuntimeError: boom\n")
    assert message.count("RuntimeError: boom") == 1
    assert "_boom" in message


def test_child_error_keeps_the_type_for_a_long_message(monkeypatch):
    monkeypatch.setitem(asr.BACKENDS, "fake", _long_boom)
    with pytest.raises(AcquireError) as exc:
        transcribe(Path("unused.wav"), None, "", budget_minutes=1, backend="fake")
    message = str(exc.value)
    # Only the first line of a ten-line message, after its type; then the frame lines.
    assert message.startswith("ASR backend 'fake' failed: RuntimeError: detail 0\n")
    assert message.count("RuntimeError: detail") == 1
    assert "detail 1" not in message and "detail 9" not in message
    assert "_long_boom" in message
    assert len(message.splitlines()) <= 6


def test_cuda_failure_retries_on_cpu(monkeypatch, tmp_path, capfd):
    calls = install_logging_backend(monkeypatch, tmp_path, "faster", cuda=True, fail_on="cuda")
    t = transcribe(Path("unused.wav"), None, "", budget_minutes=1, backend="faster")
    assert [s.text for s in t.segments] == ["from cpu"]
    assert t.device == "cpu"
    # The model is the one the CPU path chooses, with the CPU's compute type.
    assert calls() == [("cuda", "large-v3-turbo", "float16"), ("cpu", "small", "int8")]
    err = capfd.readouterr().err
    assert "warning: GPU transcription failed (RuntimeError: cuda failed); retrying on the CPU\n" in err
    assert err.count("retrying on the CPU") == 1


def test_cuda_retry_keeps_a_named_model(monkeypatch, tmp_path, capfd):
    calls = install_logging_backend(monkeypatch, tmp_path, "faster", cuda=True, fail_on="cuda")
    transcribe(Path("unused.wav"), None, "", budget_minutes=1, backend="faster", model="medium")
    assert calls() == [("cuda", "medium", "float16"), ("cpu", "medium", "int8")]


def test_cpu_failure_is_not_retried(monkeypatch, tmp_path, capfd):
    calls = install_logging_backend(monkeypatch, tmp_path, "faster", cuda=False, fail_on="cpu")
    with pytest.raises(AcquireError, match="RuntimeError: cpu failed"):
        transcribe(Path("unused.wav"), None, "", budget_minutes=1, backend="faster")
    assert calls() == [("cpu", "small", "int8")]
    assert "retrying" not in capfd.readouterr().err


def test_mlx_failure_is_not_retried(monkeypatch, tmp_path, capfd):
    calls = install_logging_backend(monkeypatch, tmp_path, "mlx", cuda=True, fail_on="any")
    with pytest.raises(AcquireError, match="RuntimeError: None failed"):
        transcribe(Path("unused.wav"), None, "", budget_minutes=1, backend="mlx", model="x")
    assert len(calls()) == 1
    assert "retrying" not in capfd.readouterr().err


def test_mlx_and_cpu_devices_are_reported(monkeypatch, tmp_path):
    install_logging_backend(monkeypatch, tmp_path, "mlx", cuda=False)
    assert transcribe(Path("unused.wav"), None, "", budget_minutes=1, backend="mlx", model="x").device == "mlx"
    install_logging_backend(monkeypatch, tmp_path, "faster", cuda=False)
    assert transcribe(Path("unused.wav"), None, "", budget_minutes=1, backend="faster").device == "cpu"


def test_cuda_dying_child_retries_on_cpu(monkeypatch, tmp_path, capfd):
    # install_logging_backend also fakes the cache lookup, so the machine's cache plays no part.
    calls = install_logging_backend(monkeypatch, tmp_path, "faster", cuda=True, die_on="any")
    with pytest.raises(AcquireError, match="without a result"):
        transcribe(Path("unused.wav"), None, "", budget_minutes=1, backend="faster")
    # The second attempt ran, with the CPU's device, model and compute type.
    assert calls() == [("cuda", "large-v3-turbo", "float16"), ("cpu", "small", "int8")]
    err = capfd.readouterr().err
    assert "warning: GPU transcription failed (the ASR process exited without a result (exit code 7)); " \
           "retrying on the CPU" in err


def test_budget_covers_both_attempts(monkeypatch, tmp_path):
    calls = install_logging_backend(monkeypatch, tmp_path, "faster", cuda=True, fail_on="cuda", sleep_on="cpu")

    def clock():
        # 59.5 s of the 60 s budget are gone once the CUDA attempt has run.
        return 59.5 if calls() else 0.0

    monkeypatch.setattr(asr, "time", types.SimpleNamespace(monotonic=clock))
    started = time.monotonic()
    with pytest.raises(BudgetExceeded, match="1 minutes"):
        transcribe(Path("unused.wav"), None, "", budget_minutes=1, backend="faster")
    assert time.monotonic() - started < 5      # the CPU attempt got the 0.5 s left, not a new minute


def test_cached_model_loads_offline(monkeypatch):
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    monkeypatch.setitem(asr.BACKENDS, "fake", _env_backend)
    lookups = []
    for cached, offline in ((True, "1"), (False, None)):
        monkeypatch.setattr(asr, "model_cached", lambda backend, model: lookups.append((backend, model)) or cached)
        t = transcribe(Path("unused.wav"), None, "", budget_minutes=1, backend="fake", model="m")
        assert json.loads(t.segments[0].text) == {"HF_HUB_OFFLINE": offline, "HF_HUB_DISABLE_TELEMETRY": "1"}
    assert lookups == [("fake", "m"), ("fake", "m")]
    assert "HF_HUB_OFFLINE" not in os.environ   # set in the child only


def test_cached_lookup_error_means_online(monkeypatch):
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    monkeypatch.setitem(asr.BACKENDS, "fake", _env_backend)

    def broken(backend, model):
        raise OSError("missing DLL")

    monkeypatch.setattr(asr, "model_cached", broken)
    t = transcribe(Path("unused.wav"), None, "", budget_minutes=1, backend="fake", model="m")
    assert json.loads(t.segments[0].text)["HF_HUB_OFFLINE"] is None


def test_model_cached_unknown_backend_is_false():
    assert asr.model_cached("no-such-backend", "small") is False


# ---- the speech model: cached, fetched, out of reach (Task 20j) ----------------------

WEIGHTS = ("weights.safetensors", "weights.npz", "model.safetensors", "model.bin")
TURBO = "mlx-community/whisper-large-v3-turbo"


class FakeHub:
    """Local helper: stands in for the library module that looks a model up and downloads it.

    ``cached``: whether a lookup finds the model; a download makes it so. ``error``: what a
    download raises. ``downloads`` lists the models asked for with a download.
    """

    def __init__(self, folder, cached=False, error=None, on_download=None):
        self.folder, self.cached, self.error, self.on_download = folder, cached, error, on_download
        self.downloads = []
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "config.json").write_text("{}", encoding="utf-8")

    def __call__(self, model, local_files_only=False):
        if local_files_only:
            if not self.cached:
                raise FileNotFoundError("not in the cache")
            return str(self.folder)
        self.downloads.append(model)
        print("library chatter")
        if self.on_download is not None:
            self.on_download()
        if self.error is not None:
            raise self.error
        self.cached = True
        (self.folder / "weights.safetensors").write_bytes(b"x")
        return str(self.folder)


def install_hub(monkeypatch, folder, **options):
    """Local helper: a FakeHub in the place of both libraries; no HF_ENDPOINT is set."""
    hub = FakeHub(folder, **options)
    monkeypatch.setitem(sys.modules, "huggingface_hub", types.SimpleNamespace(snapshot_download=hub))
    monkeypatch.setitem(sys.modules, "faster_whisper.utils", types.SimpleNamespace(download_model=hub))
    monkeypatch.delenv("HF_ENDPOINT", raising=False)
    return hub


def with_cause(error, cause):
    """Local helper: ``error`` as ``raise error from cause`` leaves it."""
    error.__cause__ = cause
    return error


@pytest.mark.parametrize("backend", ["mlx", "faster"])
def test_a_model_without_its_weights_is_not_cached(monkeypatch, tmp_path, backend):
    folder = tmp_path / "snapshot"
    install_hub(monkeypatch, folder, cached=True)
    assert asr.model_cached(backend, "m") is False      # config.json alone
    for name in WEIGHTS:
        (folder / name).write_bytes(b"x")
        assert asr.model_cached(backend, "m") is True, name
        (folder / name).unlink()
    assert asr.model_cached(backend, "m") is False


def test_fetch_model_says_what_it_fetches_and_from_where(monkeypatch, tmp_path, capsys):
    def fetched(backend, model, endpoint=None):
        hub = install_hub(monkeypatch, tmp_path / "snapshot")
        if endpoint is not None:
            monkeypatch.setenv("HF_ENDPOINT", endpoint)
        assert asr.fetch_model(backend, model) is None
        assert hub.downloads == [model]
        captured = capsys.readouterr()
        assert captured.out == "" and "library chatter" in captured.err
        for name in WEIGHTS:
            (tmp_path / "snapshot" / name).unlink(missing_ok=True)
        return captured.err.splitlines()[0]

    assert fetched("mlx", TURBO) == (
        "fetching the speech model mlx-community/whisper-large-v3-turbo (1.6 GB, once) from https://huggingface.co"
    )
    assert fetched("faster", "large-v3-turbo") == (
        "fetching the speech model large-v3-turbo (1.6 GB, once) from https://huggingface.co"
    )
    assert "whisper-small-mlx (0.5 GB, once) from" in fetched("mlx", "mlx-community/whisper-small-mlx")
    assert "model small (0.5 GB, once) from" in fetched("faster", "small")
    assert fetched("faster", "medium") == "fetching the speech model medium (once) from https://huggingface.co"
    assert fetched("mlx", TURBO, " https://mirror.example/ ").endswith("from https://mirror.example")
    # The library reads the variable as it stands, so what the line says is what it reads.
    assert os.environ["HF_ENDPOINT"] == "https://mirror.example"
    assert fetched("mlx", TURBO, " ").endswith("from https://huggingface.co")
    assert os.environ["HF_ENDPOINT"] == "https://huggingface.co"


def test_fetch_model_turns_telemetry_off_before_the_library(monkeypatch, tmp_path):
    install_hub(monkeypatch, tmp_path / "snapshot")
    monkeypatch.setenv("HF_HUB_DISABLE_TELEMETRY", "0")
    monkeypatch.delenv("HF_HUB_DISABLE_TELEMETRY")
    seen = []
    real = importlib.import_module

    def watched(name, *args):
        seen.append((name, os.environ.get("HF_HUB_DISABLE_TELEMETRY")))
        return real(name, *args)

    monkeypatch.setattr(asr.importlib, "import_module", watched)
    asr.fetch_model("mlx", TURBO)
    assert seen and all(call == ("huggingface_hub", "1") for call in seen)


# Stands in for ctranslate2, which loads huggingface_hub: that library reads both variables
# once, at its import, so what they are at this moment is what the download uses.
CTRANSLATE2 = """
import os

at_import = (os.environ.get("HF_HUB_DISABLE_TELEMETRY"), os.environ.get("HF_ENDPOINT"))


def get_cuda_device_count():
    return 0
"""


@pytest.mark.parametrize("endpoint, cleaned", [
    (" https://mirror.example/ ", "https://mirror.example"),
    (" ", "https://huggingface.co"),
    (None, None),
])
@pytest.mark.parametrize("through", ["resolve_backend", "transcribe"])
def test_the_library_is_set_up_before_the_device_is_asked_for(
    monkeypatch, tmp_path, capsys, through, endpoint, cleaned
):
    hub = install_hub(monkeypatch, tmp_path / "snapshot")
    (tmp_path / "ctranslate2.py").write_text(CTRANSLATE2, encoding="utf-8", newline="\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    # Set, then deleted: afterwards monkeypatch takes away what the code under test left.
    monkeypatch.setitem(sys.modules, "ctranslate2", None)
    monkeypatch.delitem(sys.modules, "ctranslate2")
    monkeypatch.setenv("HF_HUB_DISABLE_TELEMETRY", "0")
    monkeypatch.delenv("HF_HUB_DISABLE_TELEMETRY")
    if endpoint is not None:
        monkeypatch.setenv("HF_ENDPOINT", endpoint)
    monkeypatch.setattr(asr, "_installed", lambda module: True)
    if through == "resolve_backend":
        backend, model = asr.resolve_backend("faster")
        assert (backend, model) == ("faster", "small")
        asr.fetch_model(backend, model)
    else:
        reply = ("ok", Transcript([Segment(0.0, 1.0, "x")], "en"))
        monkeypatch.setattr(asr, "_run_child", lambda *args: reply)
        # A named model: the device is then asked for by transcribe itself.
        transcribe(Path("unused.wav"), None, "", budget_minutes=1, backend="faster", model="small")
    assert sys.modules["ctranslate2"].at_import == ("1", cleaned)
    assert hub.downloads == ["small"]
    # The line names the server that the library read.
    assert capsys.readouterr().err.splitlines()[0].endswith(f"from {cleaned or 'https://huggingface.co'}")


def test_the_device_alone_sets_the_library_up_too(monkeypatch, tmp_path):
    # doctor asks for the device before anything else.
    (tmp_path / "ctranslate2.py").write_text(CTRANSLATE2, encoding="utf-8", newline="\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setitem(sys.modules, "ctranslate2", None)
    monkeypatch.delitem(sys.modules, "ctranslate2")
    monkeypatch.setenv("HF_HUB_DISABLE_TELEMETRY", "0")
    monkeypatch.delenv("HF_HUB_DISABLE_TELEMETRY")
    monkeypatch.setenv("HF_ENDPOINT", " https://mirror.example/ ")
    assert asr.select_device("faster") == "cpu"
    assert sys.modules["ctranslate2"].at_import == ("1", "https://mirror.example")


# Stands in for huggingface_hub, with an empty cache.
HUB = """
import os

at_import = tuple(os.environ.get(n) for n in ("HF_HUB_VERBOSITY", "HF_HUB_DISABLE_TELEMETRY", "HF_ENDPOINT"))


def snapshot_download(model, local_files_only=False):
    raise FileNotFoundError("not in the cache")
"""


@pytest.mark.parametrize("given, seen", [(None, "error"), ("info", "info")])
def test_the_library_does_not_ask_for_a_token(monkeypatch, tmp_path, given, seen):
    # Its warning advises to set HF_TOKEN; this tool never asks for credentials.
    (tmp_path / "huggingface_hub.py").write_text(HUB, encoding="utf-8", newline="\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setitem(sys.modules, "huggingface_hub", None)
    monkeypatch.delitem(sys.modules, "huggingface_hub")
    for name in ("HF_HUB_VERBOSITY", "HF_HUB_DISABLE_TELEMETRY"):
        monkeypatch.setenv(name, "x")
        monkeypatch.delenv(name)
    if given is not None:
        monkeypatch.setenv("HF_HUB_VERBOSITY", given)
    monkeypatch.setenv("HF_ENDPOINT", " https://mirror.example/ ")
    # The lookup alone, as doctor makes it: the library is set up before it is imported there too.
    assert asr.model_cached("mlx", TURBO) is False
    assert sys.modules["huggingface_hub"].at_import == (seen, "1", "https://mirror.example")


PROXY_NAMES = ("ALL_PROXY", "all_proxy", "HTTPS_PROXY", "https_proxy")


@pytest.mark.parametrize("name", PROXY_NAMES)
def test_a_socks_proxy_as_gnome_writes_it(monkeypatch, name):
    # Set, then deleted: afterwards monkeypatch takes away what the code under test left.
    for other in PROXY_NAMES:
        monkeypatch.setenv(other, "x")
        monkeypatch.delenv(other)
    for given, used in [
        ("socks://127.0.0.1:7890/", "socks5://127.0.0.1:7890/"),
        ("socks5://127.0.0.1:7890", "socks5://127.0.0.1:7890"),
        ("http://127.0.0.1:7890", "http://127.0.0.1:7890"),
    ]:
        monkeypatch.setenv(name, given)
        asr._prepare_model_library()
        assert os.environ[name] == used
    # Windows does not tell upper from lower case in these names.
    others = [n for n in PROXY_NAMES if n != name and not (sys.platform == "win32" and n.upper() == name.upper())]
    assert others and not [n for n in others if n in os.environ]


def test_fetch_model_has_nothing_to_do(monkeypatch, tmp_path, capsys):
    hub = install_hub(monkeypatch, tmp_path / "snapshot")
    own = tmp_path / "课程 资料" / "own model"
    own.mkdir(parents=True)
    asr.fetch_model("fake", "m")             # no real backend
    asr.fetch_model("mlx", None)             # no model named
    asr.fetch_model("mlx", str(own))         # a folder on this computer
    asr.fetch_model("faster", str(own))
    hub.cached = True
    (hub.folder / "weights.npz").write_bytes(b"x")
    asr.fetch_model("mlx", TURBO)            # in the cache
    assert hub.downloads == []
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == ""


@pytest.mark.parametrize("cuda", [False, True])
def test_the_budget_does_not_count_the_fetch(monkeypatch, tmp_path, cuda):
    clock = types.SimpleNamespace(now=100.0)
    attempts = []

    def an_hour():
        clock.now += 3600
        hub.cached = False

    hub = install_hub(monkeypatch, tmp_path / "snapshot", on_download=an_hour)

    def run_child(fn, audio, model, kwargs, offline, deadline, budget_minutes):
        attempts.append((kwargs["device"], model, deadline - clock.now))
        hub.cached = False                   # the next model is another one
        return ("err", "no") if kwargs["device"] == "cuda" else ("ok", Transcript([Segment(0.0, 1.0, "x")], "en"))

    monkeypatch.setattr(asr, "_installed", lambda module: True)
    monkeypatch.setattr(asr, "_cuda_devices", lambda: int(cuda))
    monkeypatch.setattr(asr, "time", types.SimpleNamespace(monotonic=lambda: clock.now))
    monkeypatch.setattr(asr, "_run_child", run_child)
    transcribe(Path("unused.wav"), None, "", budget_minutes=1, backend="faster")
    if cuda:
        assert hub.downloads == ["large-v3-turbo", "small"]
        assert attempts == [("cuda", "large-v3-turbo", 60.0), ("cpu", "small", 60.0)]
    else:
        assert hub.downloads == ["small"]
        assert attempts == [("cpu", "small", 60.0)]


def test_the_time_of_a_failed_cuda_run_still_counts(monkeypatch, tmp_path):
    clock = types.SimpleNamespace(now=0.0)
    left = []

    def run_child(fn, audio, model, kwargs, offline, deadline, budget_minutes):
        left.append(deadline - clock.now)
        clock.now += 20
        return ("err", "no") if kwargs["device"] == "cuda" else ("ok", Transcript([Segment(0.0, 1.0, "x")], "en"))

    def fetch(backend, model):
        clock.now += 1000

    monkeypatch.setattr(asr, "_installed", lambda module: True)
    monkeypatch.setattr(asr, "_cuda_devices", lambda: 1)
    monkeypatch.setattr(asr, "model_cached", lambda backend, model: True)
    monkeypatch.setattr(asr, "fetch_model", fetch)
    monkeypatch.setattr(asr, "time", types.SimpleNamespace(monotonic=lambda: clock.now))
    monkeypatch.setattr(asr, "_run_child", run_child)
    transcribe(Path("unused.wav"), None, "", budget_minutes=1, backend="faster")
    assert left == [60.0, 40.0]


class ConnectTimeout(Exception):
    pass


UNAVAILABLE = (
    "the speech model {name} could not be fetched from {server} ({reason}): check the connection and run this "
    "command again. Where that server is out of reach, as in mainland China, first set the environment variable "
    "HF_ENDPOINT to the https address of a mirror of it; or name the folder of a model you have with "
    "transcribe --model."
)


def fetch_error(monkeypatch, tmp_path, error, model=TURBO, kind=None, backend="mlx"):
    """Local helper: the message of the exception that a fetch ends in when the library raises ``error``."""
    install_hub(monkeypatch, tmp_path / "snapshot", error=error)
    with pytest.raises(kind or asr.ModelUnavailable) as exc:
        asr.fetch_model(backend, model)
    return str(exc.value)


def test_a_model_that_cannot_be_fetched_says_what_to_do(monkeypatch, tmp_path):
    timeout = ConnectTimeout("[Errno 60] Operation timed out")
    error = with_cause(FileNotFoundError("Got: ConnectTimeout\nAn error happened while trying"), timeout)
    message = fetch_error(monkeypatch, tmp_path, error)
    for part in (TURBO, "1.6 GB", "https://huggingface.co", "ConnectTimeout: [Errno 60] Operation timed out",
                 "HF_ENDPOINT", "--model"):
        assert part in message, part
    assert len(message.splitlines()) == 1
    assert message == UNAVAILABLE.format(name=f"{TURBO} (1.6 GB)", server="https://huggingface.co",
                                         reason="ConnectTimeout: [Errno 60] Operation timed out")
    # Without a cause the error itself is the reason; without a known size there is none.
    message = fetch_error(monkeypatch, tmp_path, OSError("no   space\tleft\non the device"), model="other/model")
    assert message == UNAVAILABLE.format(name="other/model", server="https://huggingface.co",
                                         reason="OSError: no space left")
    assert "(ConnectTimeout): check" in fetch_error(monkeypatch, tmp_path, ConnectTimeout())
    # A long reason is cut.
    message = fetch_error(monkeypatch, tmp_path, OSError("y" * 500))
    reason = message.split("huggingface.co (", 1)[1].split("): check", 1)[0]
    assert reason.startswith("OSError: yyy") and len(reason) == 120


def test_a_library_that_cannot_be_imported_is_one_line_too(monkeypatch):
    # A ValueError here (two packages built for different versions) names no unknown model.
    for error in (ImportError("missing DLL"), ValueError("numpy.dtype size changed")):
        def broken(name, *args, error=error):
            raise error

        monkeypatch.setattr(asr.importlib, "import_module", broken)
        with pytest.raises(asr.ModelUnavailable) as exc:
            asr.fetch_model("mlx", TURBO)
        assert f"({type(error).__name__}: {error})" in str(exc.value)


def test_a_fetch_that_leaves_no_weights_is_no_success(monkeypatch, tmp_path):
    # A model made for another program; or an older library, which returns the folder of an
    # interrupted download when the server is out of reach.
    folder = tmp_path / "snapshot"
    install_hub(monkeypatch, folder)
    monkeypatch.setitem(sys.modules, "huggingface_hub", types.SimpleNamespace(
        snapshot_download=lambda model, local_files_only=False: str(folder)))
    monkeypatch.setenv("HF_ENDPOINT", "https://mirror.example")
    with pytest.raises(asr.ModelUnavailable) as exc:
        asr.fetch_model("mlx", "other/model")
    assert str(exc.value) == (
        "the speech model other/model came from https://mirror.example without a weights file that this computer can "
        "use: run this command again if the download was cut off; otherwise the model is made for another program: "
        "leave --model out, or name another one"
    )


class RepositoryNotFoundError(OSError):
    pass


class GatedRepo(RepositoryNotFoundError):
    pass


class NotFoundAndValue(FileNotFoundError, ValueError):
    pass


class LocalEntryNotFoundError(FileNotFoundError, ValueError):
    pass


# faster-whisper's own words for a size it does not know.
UNKNOWN_SIZE = "Invalid model size 'no/such', expected one of: tiny.en, tiny, base.en, base, small.en, small"


def test_an_unknown_model_is_no_connection_problem(monkeypatch, tmp_path):
    for error in (RepositoryNotFoundError("401 Client Error"), GatedRepo("401"), ValueError(UNKNOWN_SIZE)):
        message = fetch_error(monkeypatch, tmp_path, error, model="no/such", kind=AcquireError)
        assert message == "there is no speech model no/such on https://huggingface.co"
    for name in ("RevisionNotFoundError", "HFValidationError"):
        error = type(name, (ValueError,), {})("x")
        assert "there is no speech model" in fetch_error(monkeypatch, tmp_path, error, kind=AcquireError)
    # The library's connection error is a ValueError too in some versions.
    message = fetch_error(monkeypatch, tmp_path, NotFoundAndValue("offline"))
    assert "(NotFoundAndValue: offline)" in message and "HF_ENDPOINT" in message


@pytest.mark.parametrize("backend", ["mlx", "faster"])
def test_a_proxy_the_library_cannot_read_is_no_unknown_model(monkeypatch, tmp_path, backend):
    # ALL_PROXY=socks://…, as Linux desktops write it: the HTTP library raises a bare ValueError.
    reason = "Unknown scheme for proxy URL URL('socks://127.0.0.1:9')"
    message = fetch_error(monkeypatch, tmp_path, ValueError(reason), backend=backend)
    assert f"(ValueError: {reason})" in message and len(message.splitlines()) == 1


def test_an_unknown_repository_behind_a_cache_error(monkeypatch, tmp_path):
    # faster-whisper 1.1.0 to 1.2.0 looks in the cache after the server's answer; that error comes out.
    def fetched(first):
        def download_model(model, local_files_only=False):
            if local_files_only:
                raise LocalEntryNotFoundError("not in the cache")
            try:
                raise first
            except Exception:
                raise LocalEntryNotFoundError("no snapshot folder on the local disk")

        install_hub(monkeypatch, tmp_path / "snapshot")
        monkeypatch.setitem(sys.modules, "faster_whisper.utils", types.SimpleNamespace(download_model=download_model))
        asr.fetch_model("faster", "no/such")

    with pytest.raises(AcquireError) as exc:
        fetched(RepositoryNotFoundError("401 Client Error"))
    assert str(exc.value) == "there is no speech model no/such on https://huggingface.co"
    # One raised "from" another is found as well, and a server out of reach stays what it is.
    with pytest.raises(AcquireError):
        fetched(with_cause(OSError("x"), GatedRepo("401")))
    with pytest.raises(asr.ModelUnavailable):
        fetched(ConnectTimeout("timed out"))
    # The words of an unknown size count on the error itself only.
    with pytest.raises(asr.ModelUnavailable):
        fetched(ValueError(UNKNOWN_SIZE))


def test_a_ring_of_errors_ends(monkeypatch, tmp_path):
    first, second = OSError("one"), OSError("two")
    first.__cause__, second.__cause__ = second, first
    assert "(OSError: two)" in fetch_error(monkeypatch, tmp_path, first)


@pytest.mark.parametrize("name", ["RepositoryNotFoundError", "RevisionNotFoundError", "HFValidationError"])
def test_the_library_still_has_the_names_of_an_unknown_model(name):
    errors = pytest.importorskip("huggingface_hub.errors")
    assert isinstance(getattr(errors, name), type)
