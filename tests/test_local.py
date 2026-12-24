import json
import os
import random
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path

import pytest

from tutor_any_lecture import __version__, asr, slides
from tutor_any_lecture.acquire import local
from tutor_any_lecture.acquire.local import acquire_local, transcribe_audio
from tutor_any_lecture.cli import main
from tutor_any_lecture.ffmpeg import Stream, ffmpeg_exe
from tutor_any_lecture.profile import Profile
from tutor_any_lecture.source import ACQUISITIONS, SourceInfo, sha256_file
from tutor_any_lecture.transcript import AcquireError, EmptyTranscript, Segment, Transcript
from tutor_any_lecture.unit import UnitPaths


def _boom(audio, model, **kwargs):
    # Module-level, so the spawn child can unpickle it.
    raise RuntimeError("boom")


def temp_parent(base):
    """Local helper: the tool's temp parent under ``base``, as this OS names it."""
    if sys.platform == "win32":
        return Path(base) / "tutor-any-lecture"
    return Path(base) / f"tutor-any-lecture-{os.getuid()}"


def make_tone(folder):
    """Local helper: a 2 s tone in ``folder``."""
    folder.mkdir(parents=True, exist_ok=True)
    src = folder / "tone.wav"
    subprocess.run([ffmpeg_exe(), "-f", "lavfi", "-i", "sine=frequency=440:duration=2", str(src)],
                   check=True, capture_output=True)
    return src


class FakeASR:
    """Local helper: in-process stand-in for asr.transcribe."""

    def __init__(self, segments=None, error=None):
        self.segments = [Segment(0.0, 2.0, "hello world")] if segments is None else segments
        self.error = error
        self.calls = []

    def __call__(self, audio, language, initial_prompt, budget_minutes, backend=None, model=None):
        audio = Path(audio)
        self.calls.append({"audio": audio, "existed": audio.exists(), "language": language,
                           "initial_prompt": initial_prompt, "budget_minutes": budget_minutes,
                           "backend": backend, "model": model})
        if self.error is not None:
            raise self.error
        return asr.AsrTranscript(list(self.segments), "en", device="cpu")


def install_fake_asr(monkeypatch, **kwargs):
    """Local helper: replaces asr.transcribe and asr.resolve_backend in-process."""
    fake = FakeASR(**kwargs)
    monkeypatch.setattr(asr, "transcribe", fake)
    monkeypatch.setattr(asr, "resolve_backend", lambda backend=None, model=None: (backend or "fake", model))
    return fake


def run_acquire_local_with_fake_asr(monkeypatch, tmp_path):
    """Local helper: returns the temp dirs the audio lived in."""
    src = make_tone(tmp_path / "课程 资料")
    unit = tmp_path / "课程 资料" / "第1周"
    fake = install_fake_asr(monkeypatch)
    acquire_local(src, unit, Profile(), False)
    assert [c["existed"] for c in fake.calls] == [True]   # the temp audio existed while ASR ran
    dirs = [c["audio"].parent for c in fake.calls]
    assert all(d != src.parent and unit not in (d, *d.parents) for d in dirs)
    return dirs


def test_local_deletes_temp_audio(monkeypatch, tmp_path):
    tmp_dirs = run_acquire_local_with_fake_asr(monkeypatch, tmp_path)
    assert tmp_dirs
    assert all(not d.exists() for d in tmp_dirs)


def test_local_writes_source_and_language(monkeypatch, tmp_path):
    src = make_tone(tmp_path / "课程 资料")
    unit = tmp_path / "课程 资料" / "第1周"
    paths = UnitPaths(unit)
    paths.ensure()
    SourceInfo(kind="slides-only", title="deck", url=None, platform=None, duration=None,
               lecture_language=None, acquisition="slides", health={}, tool_versions={},
               inputs_sha256={}).write(paths.source)
    fake = install_fake_asr(monkeypatch)
    h = acquire_local(src, unit, Profile(), False)   # a slides-only source.json needs no --force
    assert h.ok
    call = fake.calls[0]
    assert call["language"] is None                  # profile "auto" -> None
    assert call["initial_prompt"] == ""              # no pages.json -> slide_terms([]) == ""
    assert call["budget_minutes"] == 30.0            # max(30.0, 2 * 2.0 / 60)
    assert call["backend"] == "fake" and call["model"] is None
    assert paths.transcript.exists()
    source = json.loads(paths.source.read_text(encoding="utf-8"))
    assert source["kind"] == "local" and source["acquisition"] == "asr"
    assert source["lecture_language"] == "en"
    assert abs(source["duration"] - 2.0) < 0.1
    assert source["inputs_sha256"] == {"tone.wav": sha256_file(src)}
    assert source["health"]["ok"] is True
    assert source["tool_versions"]["asr_backend"] == "fake"
    assert source["tool_versions"]["asr_device"] == "cpu"


def test_local_passes_slide_terms_as_prompt(monkeypatch, tmp_path):
    src = make_tone(tmp_path / "课程 资料")
    unit = tmp_path / "课程 资料" / "第1周"
    pages = [slides.Page(1, None, "Black-Scholes martingale")]
    monkeypatch.setattr(slides, "load_pages", lambda unit: pages)
    fake = install_fake_asr(monkeypatch)
    acquire_local(src, unit, Profile(), False)
    prompt = fake.calls[0]["initial_prompt"]
    assert prompt == slides.slide_terms(pages) and "martingale" in prompt


def test_local_refuses_overwrite(monkeypatch, tmp_path):
    src = make_tone(tmp_path / "课程 资料")
    unit = tmp_path / "课程 资料" / "第1周"
    fake = install_fake_asr(monkeypatch)
    acquire_local(src, unit, Profile(), False)
    before = UnitPaths(unit).transcript.read_bytes()
    with pytest.raises(FileExistsError):
        acquire_local(src, unit, Profile(), False)
    with pytest.raises(FileExistsError):
        transcribe_audio(src, unit, Profile(), False)
    assert len(fake.calls) == 1                       # the fake ASR was not invoked again
    assert UnitPaths(unit).transcript.read_bytes() == before
    acquire_local(src, unit, Profile(), True)         # force overwrites
    assert len(fake.calls) == 2


def test_local_empty_transcript_writes_nothing(monkeypatch, tmp_path, tmp_cfg, capsys):
    src = make_tone(tmp_path / "课程 资料")
    unit = tmp_path / "课程 资料" / "第1周"
    install_fake_asr(monkeypatch, segments=[])
    with pytest.raises(EmptyTranscript):
        acquire_local(src, unit, Profile(), False)
    assert not UnitPaths(unit).transcript.exists() and not UnitPaths(unit).source.exists()
    code = main(["acquire", "local", "--file", str(src), "--unit", str(unit)])
    assert code == 1
    assert json.loads(capsys.readouterr().out) == {
        "status": "error",
        "message": "speech recognition found no speech: check that this is the right recording and that it has sound",
    }


def test_cli_acquire_local_ok(monkeypatch, tmp_path, tmp_cfg, capsys):
    src = make_tone(tmp_path / "课程 资料")
    unit = tmp_path / "课程 资料" / "第1周"
    fake = install_fake_asr(monkeypatch)
    code = main(["acquire", "local", "--file", str(src), "--unit", str(unit), "--budget-minutes", "7"])
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["status"] == "ok" and out["health"]["ok"] is True
    assert fake.calls[0]["budget_minutes"] == 7.0
    assert main(["acquire", "local", "--file", str(src), "--unit", str(unit)]) == 3   # exists, no --force
    assert main(["acquire", "local", "--file", str(src), "--unit", str(unit), "--force"]) == 0


def test_cli_transcribe_ok(monkeypatch, tmp_path, tmp_cfg, capsys):
    src = make_tone(tmp_path / "课程 资料")
    unit = tmp_path / "课程 资料" / "第1周"
    fake = install_fake_asr(monkeypatch)
    code = main(["transcribe", "--audio", str(src), "--unit", str(unit),
                 "--backend", "fake", "--model", "m1", "--budget-minutes", "7"])
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["status"] == "ok"
    call = fake.calls[0]
    assert call["audio"] == src                       # no extraction step
    assert call["backend"] == "fake" and call["model"] == "m1" and call["budget_minutes"] == 7.0
    source = json.loads(UnitPaths(unit).source.read_text(encoding="utf-8"))
    assert source["kind"] == "local" and source["acquisition"] == "asr"
    assert source["inputs_sha256"] == {"tone.wav": sha256_file(src)}
    assert source["tool_versions"]["asr_model"] == "m1"
    assert main(["transcribe", "--audio", str(src), "--unit", str(unit)]) == 3        # exists, no --force
    assert len(fake.calls) == 1


def test_cli_missing_file_exits_1(monkeypatch, tmp_path, tmp_cfg):
    unit = tmp_path / "课程 资料" / "第1周"
    fake = install_fake_asr(monkeypatch)
    missing = tmp_path / "课程 资料" / "nope.wav"
    assert main(["acquire", "local", "--file", str(missing), "--unit", str(unit)]) == 1
    assert main(["transcribe", "--audio", str(missing), "--unit", str(unit)]) == 1
    assert not fake.calls and not UnitPaths(unit).transcript.exists()


def test_cli_budget_exceeded_exits_3(monkeypatch, tmp_path, tmp_cfg):
    src = make_tone(tmp_path / "课程 资料")
    unit = tmp_path / "课程 资料" / "第1周"
    fake = install_fake_asr(monkeypatch, error=asr.BudgetExceeded("over budget"))
    assert main(["acquire", "local", "--file", str(src), "--unit", str(unit)]) == 3
    assert not UnitPaths(unit).transcript.exists()
    assert fake.calls and not fake.calls[0]["audio"].parent.exists()   # temp audio removed on failure too


def test_cli_local_backend_failure_is_error_json(monkeypatch, tmp_path, tmp_cfg, capsys):
    src = make_tone(tmp_path / "课程 资料")
    unit = tmp_path / "课程 资料" / "第1周"
    # The real asr.transcribe and its child process, with a backend that raises.
    monkeypatch.setitem(asr.BACKENDS, "fake", _boom)
    monkeypatch.setattr(asr, "resolve_backend", lambda backend=None, model=None: ("fake", "x"))
    code = main(["acquire", "local", "--file", str(src), "--unit", str(unit)])
    out = capsys.readouterr().out
    assert code == 1
    lines = out.splitlines()
    assert len(lines) == 1
    obj = json.loads(lines[0])
    assert obj["status"] == "error" and "boom" in obj["message"]
    assert not UnitPaths(unit).transcript.exists()


@pytest.mark.parametrize("command", ["transcribe", "acquire local"])
@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf"])
def test_cli_budget_minutes_must_be_positive(monkeypatch, tmp_path, tmp_cfg, command, value):
    src = make_tone(tmp_path / "课程 资料")
    unit = tmp_path / "课程 资料" / "第1周"
    fake = install_fake_asr(monkeypatch)
    flag = "--audio" if command == "transcribe" else "--file"
    with pytest.raises(SystemExit) as exc:
        main([*command.split(), flag, str(src), "--unit", str(unit), "--budget-minutes", value])
    assert exc.value.code == 2
    assert not fake.calls and not UnitPaths(unit).transcript.exists()


def test_local_backend_missing_before_extraction(monkeypatch, tmp_path):
    src = make_tone(tmp_path / "课程 资料")
    unit = tmp_path / "课程 资料" / "第1周"
    extracted = []
    monkeypatch.setattr(local, "extract_audio", lambda src, dst: extracted.append(dst))

    def missing(backend=None, model=None):
        raise asr.BackendMissing("no ASR backend is installed")

    monkeypatch.setattr(asr, "resolve_backend", missing)
    with pytest.raises(asr.BackendMissing):
        acquire_local(src, unit, Profile(), False)
    assert extracted == [] and not unit.exists()


def test_local_fetches_the_model_before_the_sound(monkeypatch, tmp_path, tmp_cfg, capsys):
    src = make_tone(tmp_path / "课程 资料")
    unit = tmp_path / "课程 资料" / "第1周"
    fake = install_fake_asr(monkeypatch)
    monkeypatch.setattr(asr, "resolve_backend", lambda backend=None, model=None: ("mlx", "m"))
    extracted, fetched = [], []
    monkeypatch.setattr(local, "extract_audio", lambda src, dst: extracted.append(dst))

    def out_of_reach(backend, model):
        fetched.append((backend, model))
        raise asr.ModelUnavailable("the speech model m could not be fetched")

    monkeypatch.setattr(asr, "fetch_model", out_of_reach)
    assert main(["acquire", "local", "--file", str(src), "--unit", str(unit)]) == 3
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == "the speech model m could not be fetched\n"
    assert fetched == [("mlx", "m")]
    assert extracted == [] and fake.calls == [] and not unit.exists()


def test_a_subtitle_track_needs_no_model(monkeypatch, tmp_path):
    src = make_subtitled(tmp_path, "lecture.mkv", "aac", "srt", healthy_cues())
    monkeypatch.setattr(asr, "fetch_model", refuse("fetch_model"))
    assert acquire_local(src, tmp_path / "unit", Profile(), False).ok


def test_local_undeletable_temp_warns_on_stderr(monkeypatch, tmp_path, capsys):
    src = make_tone(tmp_path / "课程 资料")
    unit = tmp_path / "课程 资料" / "第1周"
    fake = install_fake_asr(monkeypatch)
    # rmtree does nothing, but only where local.py calls it.
    monkeypatch.setattr(local, "shutil", types.SimpleNamespace(rmtree=lambda *a, **k: None))
    acquire_local(src, unit, Profile(), False)
    folder = fake.calls[0]["audio"].parent
    try:
        assert folder.exists()
        captured = capsys.readouterr()
        lines = captured.err.splitlines()
        assert len(lines) == 1
        assert lines[0].startswith("warning: could not delete the temporary folder") and str(folder) in lines[0]
        assert captured.out == ""
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def test_local_guard_fires_before_missing_input(monkeypatch, tmp_path):
    src = make_tone(tmp_path / "课程 资料")
    unit = tmp_path / "课程 资料" / "第1周"
    install_fake_asr(monkeypatch)
    acquire_local(src, unit, Profile(), False)
    missing = tmp_path / "课程 资料" / "nope.wav"
    with pytest.raises(FileExistsError):
        acquire_local(missing, unit, Profile(), False)
    with pytest.raises(FileExistsError):
        transcribe_audio(missing, unit, Profile(), False)


# A child process: enters the temporary-folder helper under main's signal handling, then waits.
SIGTERM_CHILD = """
import sys, time
from tutor_any_lecture import cli
from tutor_any_lecture.acquire import local

def hold(args):
    with local.temp_dir() as tmp:
        (tmp / "audio.wav").write_bytes(b"audio")
        print(tmp, flush=True)
        time.sleep(60)
    return 0

cli._cmd_profile_show = hold
sys.exit(cli.main(["profile", "show"]))
"""


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
def test_sigterm_runs_cleanup(tmp_path):
    env = {**os.environ, "TMPDIR": str(tmp_path)}
    proc = subprocess.Popen([sys.executable, "-c", SIGTERM_CHILD], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        line = proc.stdout.readline().decode("utf-8", errors="replace").strip()
        assert line, proc.stderr.read().decode("utf-8", errors="replace")
        folder = Path(line)
        assert folder.parent == temp_parent(tmp_path) and (folder / "audio.wav").exists()
        proc.send_signal(signal.SIGTERM)
        out, err = proc.communicate(timeout=30)
        assert proc.returncode == 143, err.decode("utf-8", errors="replace")
        assert not folder.exists()
        assert folder.parent.is_dir()   # only the run's own folder goes
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.communicate()


def test_stale_temp_folders_are_swept(monkeypatch, tmp_path):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    parent = temp_parent(tmp_path)
    old, recent = parent / "old-run", parent / "recent-run"
    now = time.time()
    for folder, age in ((old, 2 * 86400), (recent, 3600)):
        folder.mkdir(parents=True)
        (folder / "audio.wav").write_bytes(b"audio")
        os.utime(folder, (now - age, now - age))
    with local.temp_dir() as tmp:
        assert tmp.parent == parent
        assert not old.exists() and recent.exists()
    assert not tmp.exists() and recent.exists()

    # acquire_local makes its folder under the same parent, after the same sweep.
    os.utime(recent, (now - 2 * 86400, now - 2 * 86400))
    src = make_tone(tmp_path / "课程 资料")
    fake = install_fake_asr(monkeypatch)
    acquire_local(src, tmp_path / "课程 资料" / "第1周", Profile(), False)
    assert fake.calls[0]["audio"].parent.parent == parent
    assert not recent.exists()


def test_sweep_errors_are_ignored(monkeypatch, tmp_path):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    old = temp_parent(tmp_path) / "old-run"
    old.mkdir(parents=True)
    os.utime(old, (time.time() - 2 * 86400,) * 2)

    real_rmtree = shutil.rmtree

    def refuse_old(path, *args, **kwargs):
        if Path(path).name == "old-run":
            raise PermissionError("in use")
        real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(local, "shutil", types.SimpleNamespace(rmtree=refuse_old))
    with local.temp_dir() as tmp:
        assert tmp.is_dir()
    assert old.exists() and not tmp.exists()


def tree(path):
    """Local helper: every path under ``path`` (links not followed), with its kind."""
    found = []
    for root, dirs, files in os.walk(path):
        found += [(os.path.relpath(os.path.join(root, n), path), "dir") for n in dirs]
        found += [(os.path.relpath(os.path.join(root, n), path), "file") for n in files]
    return sorted(found)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX ownership and modes")
def test_temp_parent_is_private_to_the_user(monkeypatch, tmp_path):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    # A umask that would leave the folder unwritable to its owner: the mode is set exactly.
    old_umask = os.umask(0o277)
    try:
        with local.temp_dir() as tmp:
            parent = tmp.parent
            assert tmp.is_dir()
    finally:
        os.umask(old_umask)
    assert parent == tmp_path / f"tutor-any-lecture-{os.getuid()}"
    assert parent.name.endswith(str(os.getuid()))
    assert stat.S_IMODE(os.lstat(parent).st_mode) == 0o700
    assert not tmp.exists() and parent.is_dir()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX ownership and modes")
@pytest.mark.parametrize("kind", ["symlink", "mode-0777", "file"])
def test_untrusted_temp_parent_is_not_used(monkeypatch, tmp_path, kind):
    base = tmp_path / "tmp"
    base.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(base))
    expected = temp_parent(base)
    stale_age = time.time() - 2 * 86400
    # What the untrusted path leads to holds a stale run folder that a sweep would remove.
    if kind == "symlink":
        watched = tmp_path / "elsewhere"
        watched.mkdir()
        expected.symlink_to(watched, target_is_directory=True)
    elif kind == "mode-0777":
        watched = expected
        watched.mkdir()
        os.chmod(watched, 0o777)
    else:
        watched = None
        expected.write_bytes(b"not a folder")
    if watched is not None:
        (watched / "old-run").mkdir()
        (watched / "old-run" / "audio.wav").write_bytes(b"audio")
        os.utime(watched / "old-run", (stale_age, stale_age))
        before = tree(watched)
    lstat_before = os.lstat(expected)

    src = make_tone(tmp_path / "课程 资料")
    fake = install_fake_asr(monkeypatch)
    h = acquire_local(src, tmp_path / "课程 资料" / "第1周", Profile(), False)
    assert h.ok
    run_folder = fake.calls[0]["audio"].parent
    assert fake.calls[0]["existed"]
    # The run's folder was somewhere else: a fresh private parent in the same temp folder.
    assert run_folder.parent.parent == base and run_folder.parent != expected
    if watched is not None:
        assert tree(watched) == before          # nothing created, nothing swept
    lstat_after = os.lstat(expected)
    assert (lstat_after.st_mode, lstat_after.st_ino) == (lstat_before.st_mode, lstat_before.st_ino)
    if kind == "file":
        assert expected.read_bytes() == b"not a folder"
    # The fresh parent went with the run's folder: only the untrusted path is left.
    assert [p.name for p in base.iterdir()] == [expected.name]


def test_no_temp_folder_is_a_clean_error(monkeypatch, tmp_path):
    src = make_tone(tmp_path / "课程 资料")
    unit = tmp_path / "课程 资料" / "第1周"
    # The system temp folder is a file: no folder can be created in it, on any system,
    # whichever call a Python version makes first.
    base = tmp_path / "tmp"
    base.write_bytes(b"not a folder")
    monkeypatch.setattr(tempfile, "tempdir", str(base))
    fake = install_fake_asr(monkeypatch)
    with pytest.raises(AcquireError) as exc:
        acquire_local(src, unit, Profile(), False)
    assert str(exc.value).startswith("could not create a temporary folder")
    assert str(exc.value).startswith(f"could not create a temporary folder in {base}: ")
    assert not fake.calls and not unit.exists()
    assert base.read_bytes() == b"not a folder"


@pytest.mark.parametrize("fresh_parent", [False, True], ids=["shared-parent", "fresh-parent"])
def test_no_run_folder_leaves_no_parent(monkeypatch, tmp_path, fresh_parent):
    """A parent folder can be made but no run folder inside it: the parent goes too.

    The shared parent is always made; with ``fresh_parent`` the fallback's own parent is too.
    """
    src = make_tone(tmp_path / "课程 资料")
    unit = tmp_path / "课程 资料" / "第1周"
    base = tmp_path / "tmp"
    base.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(base))
    fake = install_fake_asr(monkeypatch)
    real_mkdtemp = tempfile.mkdtemp
    made: list[Path] = []

    def mkdtemp(*args, **kwargs):
        if fresh_parent and kwargs.get("prefix") != "run-":
            made.append(Path(real_mkdtemp(*args, **kwargs)))
            return str(made[-1])
        raise PermissionError(13, "Permission denied")

    with monkeypatch.context() as m:
        m.setattr(tempfile, "mkdtemp", mkdtemp)
        with pytest.raises(AcquireError) as exc:
            acquire_local(src, unit, Profile(), False)
    assert str(exc.value).startswith(f"could not create a temporary folder in {base}: ")
    assert len(made) == (1 if fresh_parent else 0)
    assert not fake.calls and list(base.iterdir()) == []


# A child process: runs the ASR child-process helper with a slow fake backend under
# main's signal handling. The backend writes its own process id to the "audio" path.
ASR_CHILD_SCRIPT = """
import os, sys, time
from pathlib import Path
from tutor_any_lecture import asr, cli
from tutor_any_lecture.transcript import Segment, Transcript


def slow(audio, model, **kwargs):
    Path(audio).write_text(str(os.getpid()), encoding="utf-8")
    time.sleep(120)
    return Transcript([Segment(0.0, 1.0, "late")], None)


def run(args):
    asr.BACKENDS["slow"] = slow
    asr.transcribe(Path(sys.argv[1]), None, "", budget_minutes=5, backend="slow")
    return 0


if __name__ == "__main__":   # the spawn child imports this file too; only the parent runs main
    cli._cmd_profile_show = run
    sys.exit(cli.main(["profile", "show"]))
"""


def alive(pid):
    """Local helper: whether a process with this id still exists."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
def test_sigterm_ends_a_running_asr_child(tmp_path):
    script = tmp_path / "run_slow_asr.py"
    script.write_text(ASR_CHILD_SCRIPT, encoding="utf-8")
    pid_file = tmp_path / "child.pid"
    proc = subprocess.Popen([sys.executable, str(script), str(pid_file)], cwd=tmp_path,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    child = None
    try:
        deadline = time.monotonic() + 60
        while not (pid_file.exists() and pid_file.read_text(encoding="utf-8").strip()):
            assert proc.poll() is None, proc.stderr.read().decode("utf-8", errors="replace")
            assert time.monotonic() < deadline, "the ASR child never started"
            time.sleep(0.05)
        child = int(pid_file.read_text(encoding="utf-8"))
        assert child != proc.pid and alive(child)
        # Every child of the process at this moment: the ASR child, and any helper it runs.
        children = {child}
        if shutil.which("pgrep"):
            listed = subprocess.run(["pgrep", "-P", str(proc.pid)], capture_output=True, text=True)
            children |= {int(p) for p in listed.stdout.split()}
        proc.send_signal(signal.SIGTERM)
        out, err = proc.communicate(timeout=30)
        assert proc.returncode == 143, err.decode("utf-8", errors="replace")
        # An ended child is reaped by its parent, or by init once the parent is gone.
        deadline = time.monotonic() + 10
        while any(alive(pid) for pid in children) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert [pid for pid in children if alive(pid)] == []
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.communicate()
        if child is not None and alive(child):
            os.kill(child, signal.SIGKILL)


def test_embedded_is_an_acquisition(tmp_path):
    assert ACQUISITIONS[:7] == ("cc", "auto", "ocr", "asr", "import", "panopto", "slides")
    assert ACQUISITIONS[7] == "embedded"
    info = SourceInfo(kind="local", title="lecture", url=None, platform=None, duration=30.0,
                      lecture_language=None, acquisition="embedded", health={}, tool_versions={},
                      inputs_sha256={})
    path = tmp_path / "source.json"
    info.write(path)
    assert SourceInfo.read(path) == info


def srt_time(seconds):
    """Local helper: seconds as an SRT clock, HH:MM:SS,mmm."""
    ms = round(seconds * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def healthy_cues():
    """Local helper: ten cues of 3 s each over a 30 s tone; cue 1 is styled."""
    cues = [(3 * i, 3 * i + 3, f"Sentence number {i + 1} about the lecture.") for i in range(10)]
    cues[0] = (0, 3, "<i>Sentence number 1</i> about the lecture.")
    return cues


def make_subtitled(folder, name, audio_codec, subtitle_codec, cues, stored_length=True):
    """Local helper: a 30 s tone with one subtitle track written from ``cues`` (start, end, text).

    Without ``stored_length`` it is written as Matroska to a pipe, so the file does not say how long it is.
    """
    folder.mkdir(parents=True, exist_ok=True)
    srt = folder / "subs.srt"
    srt.write_text(
        "".join(f"{n}\n{srt_time(a)} --> {srt_time(b)}\n{text}\n\n" for n, (a, b, text) in enumerate(cues, 1)),
        encoding="utf-8", newline="\n",
    )
    target = [str(folder / name)] if stored_length else ["-f", "matroska", "pipe:1"]
    proc = subprocess.run(
        [ffmpeg_exe(), "-hide_banner", "-nostdin", "-f", "lavfi", "-i", "sine=frequency=440:duration=30",
         "-i", str(srt), "-map", "0:a", "-map", "1:s", "-c:a", audio_codec, "-c:s", subtitle_codec, *target],
        check=True, capture_output=True,
    )
    if not stored_length:
        (folder / name).write_bytes(proc.stdout)
    return folder / name


def refuse(name):
    """Local helper: a stand-in that fails the test when called."""
    def call(*args, **kwargs):
        raise AssertionError(f"{name} was called")
    return call


def record_vtt(monkeypatch, texts):
    """Local helper: replaces local.subtitle_vtt; returns the stream indexes it was asked for."""
    calls = []

    def fake(path, index):
        calls.append(index)
        return texts.get(index)

    monkeypatch.setattr(local, "subtitle_vtt", fake)
    return calls


@pytest.mark.parametrize("name, audio_codec, subtitle_codec",
                         [("lecture.mkv", "flac", "srt"), ("lecture.mp4", "aac", "mov_text")])
def test_local_uses_a_healthy_subtitle_track_without_asr(monkeypatch, tmp_path, name, audio_codec, subtitle_codec):
    video = make_subtitled(tmp_path / "课程 资料", name, audio_codec, subtitle_codec, healthy_cues())
    unit = tmp_path / "课程 资料" / "第1周"

    def missing(backend=None, model=None):
        raise asr.BackendMissing("no ASR backend is installed")

    monkeypatch.setattr(asr, "resolve_backend", missing)
    monkeypatch.setattr(asr, "transcribe", refuse("asr.transcribe"))
    monkeypatch.setattr(local, "temp_dir", refuse("temp_dir"))
    extracted = []
    monkeypatch.setattr(local, "extract_audio", lambda src, dst: extracted.append(dst))
    h = acquire_local(video, unit, Profile(), False)
    assert h.ok
    paths = UnitPaths(unit)
    data = json.loads(paths.transcript.read_text(encoding="utf-8"))
    segments = data["segments"]
    assert len(segments) == 10
    for seg, (start, end, text) in ((segments[0], (0.0, 3.0, "Sentence number 1 about the lecture.")),
                                    (segments[-1], (27.0, 30.0, "Sentence number 10 about the lecture."))):
        assert abs(seg["start"] - start) < 0.01 and abs(seg["end"] - end) < 0.01
        assert seg["text"] == text
    assert data["language"] is None
    source = json.loads(paths.source.read_text(encoding="utf-8"))
    assert source["kind"] == "local" and source["acquisition"] == "embedded"
    assert source["lecture_language"] is None
    assert abs(source["duration"] - 30) < 0.2
    assert source["inputs_sha256"] == {name: sha256_file(video)}
    assert source["tool_versions"] == {"tutor-any-lecture": __version__}
    assert extracted == []


def test_local_falls_back_to_asr_after_an_unhealthy_track(monkeypatch, tmp_path):
    video = make_subtitled(tmp_path / "课程 资料", "lecture.mkv", "flac", "srt", [(0, 2, "hello")])
    unit = tmp_path / "课程 资料" / "第1周"
    fake = install_fake_asr(monkeypatch)
    acquire_local(video, unit, Profile(), False)
    assert len(fake.calls) == 1
    paths = UnitPaths(unit)
    assert json.loads(paths.source.read_text(encoding="utf-8"))["acquisition"] == "asr"
    segments = json.loads(paths.transcript.read_text(encoding="utf-8"))["segments"]
    assert [s["text"] for s in segments] == ["hello world"]


@pytest.mark.parametrize("stored_length", [True, False], ids=["stored-length", "no-stored-length"])
def test_an_unhealthy_track_is_never_written(monkeypatch, tmp_path, stored_length):
    # FLAC, because ffmpeg estimates a length for PCM that is not stored.
    video = make_subtitled(tmp_path / "课程 资料", "lecture.mkv", "flac", "srt", [(0, 2, "hello")], stored_length)
    unit = tmp_path / "课程 资料" / "第1周"

    def missing(backend=None, model=None):
        raise asr.BackendMissing("no ASR backend is installed")

    monkeypatch.setattr(asr, "resolve_backend", missing)
    with pytest.raises(asr.BackendMissing):  # the track is refused, so speech recognition is asked for
        acquire_local(video, unit, Profile(), False)
    assert not unit.exists()


def test_local_never_reads_picture_subtitles(monkeypatch, tmp_path):
    src = make_tone(tmp_path / "课程 资料")
    unit = tmp_path / "课程 资料" / "第1周"
    monkeypatch.setattr(local, "media_streams", lambda path: [
        Stream(0, "audio", "pcm_s16le", None, False),
        Stream(1, "subtitle", "hdmv_pgs_subtitle", "eng", False),
        Stream(2, "subtitle", "dvd_subtitle", None, False),
    ])
    calls = record_vtt(monkeypatch, {})
    fake = install_fake_asr(monkeypatch)
    acquire_local(src, unit, Profile(), False)
    assert calls == []
    assert len(fake.calls) == 1


def test_local_skips_a_track_ffmpeg_cannot_convert(monkeypatch, tmp_path):
    src = make_tone(tmp_path / "课程 资料")
    unit = tmp_path / "课程 资料" / "第1周"
    monkeypatch.setattr(local, "media_streams", lambda path: [
        Stream(0, "audio", "pcm_s16le", None, False),
        Stream(1, "subtitle", "subrip", None, False),
        Stream(2, "subtitle", "ass", None, False),
    ])
    calls = record_vtt(monkeypatch, {1: None, 2: "WEBVTT\n\n00:00:00.000 --> 00:00:02.000\nhello there\n"})
    fake = install_fake_asr(monkeypatch)
    h = acquire_local(src, unit, Profile(), False)
    assert h.ok
    assert calls == [1, 2]
    assert fake.calls == []
    assert json.loads(UnitPaths(unit).source.read_text(encoding="utf-8"))["acquisition"] == "embedded"


def test_local_reads_an_ass_track_without_hard_spaces_or_drawings(monkeypatch, tmp_path):
    src = make_tone(tmp_path / "课程 资料")
    unit = tmp_path / "课程 资料" / "第1周"
    monkeypatch.setattr(local, "media_streams", lambda path: [
        Stream(0, "audio", "pcm_s16le", None, False),
        Stream(1, "subtitle", "ass", None, False),
        Stream(2, "subtitle", "ssa", None, False),
    ])
    calls = record_vtt(monkeypatch, {
        # Drawings only: nothing is left, so the track is skipped.
        1: "WEBVTT\n\n00:00:00.000 --> 00:00:02.000\nm 0 0 l 100 0 100 100 0 100\n",
        2: "WEBVTT\n\n"
           "00:00:00.000 --> 00:00:00.900\nm 0 0 l 100 0 100 100 b 10.5 -3 20 0 30 0 c\n\n"
           "00:00:00.000 --> 00:00:01.000\nHello\\hthere\n\n"
           "00:00:01.000 --> 00:00:02.000\ngood\\h\\hmorning\\h\n",
    })
    fake = install_fake_asr(monkeypatch)
    h = acquire_local(src, unit, Profile(), False)
    assert h.ok
    assert calls == [1, 2]
    assert fake.calls == []
    data = json.loads(UnitPaths(unit).transcript.read_text(encoding="utf-8"))
    assert [(s["start"], s["end"], s["text"]) for s in data["segments"]] == [
        (0.0, 1.0, "Hello there"),
        (1.0, 2.0, "good morning"),
    ]
    assert json.loads(UnitPaths(unit).source.read_text(encoding="utf-8"))["acquisition"] == "embedded"


def test_local_unrolls_a_rolling_track(monkeypatch, tmp_path):
    src = make_tone(tmp_path / "课程 资料")
    unit = tmp_path / "课程 资料" / "第1周"
    monkeypatch.setattr(local, "media_streams", lambda path: [
        Stream(0, "audio", "pcm_s16le", None, False),
        Stream(1, "subtitle", "webvtt", None, False),
    ])
    record_vtt(monkeypatch, {
        1: "WEBVTT\n\n"
           "00:00:00.000 --> 00:00:00.800\nhello and welcome\n\n"
           "00:00:00.800 --> 00:00:01.400\nhello and welcome\ntoday we study graphs\n\n"
           "00:00:01.400 --> 00:00:02.000\ntoday we study graphs\nfirst the shortest path\n",
    })
    fake = install_fake_asr(monkeypatch)
    assert acquire_local(src, unit, Profile(), False).ok
    assert fake.calls == []
    segments = Transcript.from_json(UnitPaths(unit).transcript).segments
    assert [s.text for s in segments] == ["hello and welcome", "today we study graphs", "first the shortest path"]


_ASS_CHECK = """
from tutor_any_lecture.acquire.local import _clean_ass
from tutor_any_lecture.transcript import Segment
texts = [
    "m 0 0 l " + " ".join(["100"] * 40) + " Hello",
    "m 0 0 l " + "100" * 40 + " Hello",
    " ".join(["1234"] * 40) + " apples",
    "m 0 0 l 100 0 100 100 b 10.5 -3 20 0 30 0 c",
    "m0 0l100 0 100 100",
]
kept = [s.text for s in _clean_ass([Segment(0.0, 1.0, t) for t in texts])]
assert kept == ["Hello", *texts[1:3]], kept
"""


def test_clean_ass_is_fast_on_long_number_runs():
    # A cue mixing a drawing with text must not make the drawing check backtrack
    # exponentially. Run in a child so a regression fails on the timeout, not by hanging.
    subprocess.run([sys.executable, "-c", _ASS_CHECK], check=True, timeout=20)


DRAWING = "m 0 0 l 100 0 100 100 0 100"


def cleaned(text):
    """Local helper: what ``_clean_ass`` leaves of one cue; None when the cue is dropped."""
    kept = local._clean_ass([Segment(0.0, 1.0, text)])
    return kept[0].text if kept else None


@pytest.mark.parametrize("text", [
    "m 0 0", DRAWING, "m0 0l100 0 100 100", "m 0 0 s 100 0 100 100 0 100 c m 20 20 l 30 20 30 30",
    f"{DRAWING} c", "m 0 0 l 100 0 100 100 b 10.5 -3 20 0 30 0 c", "m 0 0 5 5 l 100 0",
])
def test_clean_ass_drops_a_cue_that_is_only_a_drawing(text):
    assert cleaned(text) is None


@pytest.mark.parametrize("text", [
    "42", "2024", "3.14", "1 000 000", "-5", "p 5", "s 1", "m 5", "m 3 5 apples",
])
def test_clean_ass_keeps_numbers_and_single_letters(text):
    assert cleaned(text) == text


@pytest.mark.parametrize("text, left", [
    (f"{DRAWING}Welcome to the lecture.", "Welcome to the lecture."),
    (f"{DRAWING} the next word", "the next word"),
    (f"Words first{DRAWING}", "Words first"),
    (f"Words first {DRAWING}", "Words first"),
    (f"{DRAWING} 2 apples", "2 apples"),
    (f"{DRAWING} c is the constant", "c is the constant"),
    (f"{DRAWING}. Welcome", ". Welcome"),
    (f"One{DRAWING}two {DRAWING} c m 5 5 l 6 6 three", "One two three"),
])
def test_clean_ass_cuts_a_drawing_out_of_a_cue(text, left):
    assert cleaned(text) == left


def test_a_real_ass_track_loses_its_drawings_and_keeps_its_numbers(tmp_path):
    ass = tmp_path / "subs.ass"
    ass.write_text(
        "[Script Info]\nScriptType: v4.00+\n\n[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        "Dialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,{\\p1}" + DRAWING + "{\\p0}Welcome.\n"
        "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,42\n",
        encoding="utf-8", newline="\n",
    )
    segments = local._clean_ass(local.parse_vtt(local.subtitle_vtt(ass, 0)))
    assert [s.text for s in segments] == ["Welcome.", "42"]


@pytest.mark.parametrize("tag, language", [
    ("eng", "en"), ("ENG", "en"), ("chi", "zh"), ("zho", "zh"), ("yue", "yue"), ("en-GB", "en-GB"),
    ("und", None), (None, None),
])
def test_source_takes_the_language_tag_of_the_track(monkeypatch, tmp_path, tag, language):
    src = make_tone(tmp_path / "课程 资料")
    unit = tmp_path / "课程 资料" / "第1周"
    monkeypatch.setattr(local, "media_streams", lambda path: [
        Stream(0, "audio", "pcm_s16le", "fre", False),
        Stream(1, "subtitle", "subrip", tag, False),
    ])
    record_vtt(monkeypatch, {1: "WEBVTT\n\n00:00:00.000 --> 00:00:02.000\nhello there\n"})
    assert acquire_local(src, unit, Profile(), False).ok
    assert json.loads(UnitPaths(unit).source.read_text(encoding="utf-8"))["lecture_language"] == language


def test_language_codes_are_the_two_letter_forms_of_iso_639_2():
    codes = local._TWO_LETTER_CODES
    assert len(codes) == 204  # 184 languages, 20 of them with a second, bibliographic code
    assert len(set(codes.values())) == 184
    assert all(len(three) == 3 and len(two) == 2 for three, two in codes.items())
    assert [codes[c] for c in ("deu", "ger", "fas", "per", "spa", "jpn")] == ["de", "de", "fa", "fa", "es", "ja"]


def test_local_reads_no_track_from_a_file_without_audio_or_video(monkeypatch, tmp_path):
    src = make_tone(tmp_path / "课程 资料")
    unit = tmp_path / "课程 资料" / "第1周"
    monkeypatch.setattr(local, "media_streams", lambda path: [Stream(0, "subtitle", "subrip", None, False)])
    calls = record_vtt(monkeypatch, {0: "WEBVTT\n\n00:00:00.000 --> 00:00:02.000\nhello there\n"})
    monkeypatch.setattr(asr, "resolve_backend", refuse("asr.resolve_backend"))
    with pytest.raises(AcquireError) as exc:
        acquire_local(src, unit, Profile(), False)
    assert str(exc.value) == NO_RECORDING.format(name="tone.wav")
    assert calls == [] and not unit.exists()


def make_silent_video(folder):
    """Local helper: a 2 s test picture without sound in ``folder``."""
    folder.mkdir(parents=True, exist_ok=True)
    video = folder / "screen.mp4"
    subprocess.run([ffmpeg_exe(), "-f", "lavfi", "-i", "testsrc=duration=2:size=160x120:rate=10",
                    "-c:v", "mpeg4", str(video)], check=True, capture_output=True)
    return video


def acquire_local_error(monkeypatch, capsys, file, unit):
    """Local helper: ``acquire local`` ends in one error object; its message. No backend is looked for."""
    monkeypatch.setattr(asr, "resolve_backend", refuse("asr.resolve_backend"))
    assert main(["acquire", "local", "--file", str(file), "--unit", str(unit)]) == 1
    captured = capsys.readouterr()
    (line,) = captured.out.splitlines()
    result = json.loads(line)
    assert set(result) == {"status", "message"} and result["status"] == "error"
    assert captured.err == "" and not unit.exists()
    return result["message"]


NO_SOUND = "{name} has no sound: import a transcript (acquire import), or take key frames (keyframes)"
NO_RECORDING = (
    "{name} cannot be read as a video or audio file: it is another kind of file, or damaged; "
    "a transcript or caption file goes to acquire import"
)


def test_a_silent_video_says_it_has_no_sound(monkeypatch, tmp_path, tmp_cfg, capsys):
    video = make_silent_video(tmp_path / "课程 资料")
    message = acquire_local_error(monkeypatch, capsys, video, tmp_path / "课程 资料" / "第1周")
    assert message == NO_SOUND.format(name="screen.mp4")


def test_a_file_that_is_no_recording_says_so(monkeypatch, tmp_path, tmp_cfg, capsys):
    unit = tmp_path / "课程 资料" / "第1周"
    captions, noise = tmp_path / "lecture.srt", tmp_path / "noise.mp4"
    captions.write_text("1\n00:00:00,000 --> 00:00:02,000\nhello there\n", encoding="utf-8", newline="\n")
    noise.write_bytes(random.Random(1).randbytes(1000))
    for file in (captions, noise):
        message = acquire_local_error(monkeypatch, capsys, file, unit)
        assert "acquire import" in message
        assert message == NO_RECORDING.format(name=file.name)


def test_a_cover_picture_is_no_video(monkeypatch, tmp_path, tmp_cfg, capsys):
    # As for the subtitle tracks and the key frames: a cover alone gives nothing to look at.
    file = tmp_path / "cover.m4a"
    file.write_bytes(b"synthetic")
    monkeypatch.setattr(local, "media_duration", lambda path: None)
    monkeypatch.setattr(local, "media_streams", lambda path: [Stream(0, "video", "mjpeg", None, True)])
    message = acquire_local_error(monkeypatch, capsys, file, tmp_path / "unit")
    assert message == NO_RECORDING.format(name="cover.m4a")


FRENCH, ENGLISH = "bonjour tout le monde", "hello there"


def two_tracks(monkeypatch, texts, tags=("fre", "eng")):
    """Local helper: a recording whose streams 1 and 2 are subtitle tracks with these tags."""
    monkeypatch.setattr(local, "media_streams", lambda path: [
        Stream(0, "audio", "pcm_s16le", None, False),
        *(Stream(n, "subtitle", "subrip", tag, False) for n, tag in enumerate(tags, 1)),
    ])
    return record_vtt(monkeypatch, {
        n: f"WEBVTT\n\n00:00:00.000 --> 00:00:0{end}.000\n{text}\n" for n, (text, end) in enumerate(texts, 1)
    })


@pytest.mark.parametrize("wanted, text, language", [
    ("auto", FRENCH, "fr"), ("en", ENGLISH, "en"), ("en-GB", ENGLISH, "en"), ("fr", FRENCH, "fr"), ("de", FRENCH, "fr"),
])
def test_local_prefers_the_track_in_the_lecture_language(monkeypatch, tmp_path, wanted, text, language):
    src = make_tone(tmp_path / "课程 资料")
    unit = tmp_path / "课程 资料" / "第1周"
    two_tracks(monkeypatch, [(FRENCH, 2), (ENGLISH, 2)])
    assert acquire_local(src, unit, Profile(lecture_language=wanted), False).ok
    assert [s.text for s in Transcript.from_json(UnitPaths(unit).transcript).segments] == [text]
    assert json.loads(UnitPaths(unit).source.read_text(encoding="utf-8"))["lecture_language"] == language


def test_local_uses_another_language_when_the_wanted_track_is_unhealthy(monkeypatch, tmp_path):
    src = make_tone(tmp_path / "课程 资料")
    unit = tmp_path / "课程 资料" / "第1周"
    # A 2 s recording: the English track ends 7 s after it, so it belongs to another one.
    calls = two_tracks(monkeypatch, [(FRENCH, 2), (ENGLISH, 9)])
    assert acquire_local(src, unit, Profile(lecture_language="en"), False).ok
    assert calls == [2, 1]
    assert [s.text for s in Transcript.from_json(UnitPaths(unit).transcript).segments] == [FRENCH]


def test_local_guard_fires_before_any_probe(monkeypatch, tmp_path):
    src = make_tone(tmp_path / "课程 资料")
    unit = tmp_path / "课程 资料" / "第1周"
    paths = UnitPaths(unit).ensure()
    paths.transcript.write_text(Transcript([Segment(0.0, 2.0, "kept")], None).to_json(),
                                encoding="utf-8", newline="\n")
    for name in ("media_streams", "media_duration", "subtitle_vtt"):
        monkeypatch.setattr(local, name, refuse(name))
    with pytest.raises(FileExistsError):
        acquire_local(src, unit, Profile(), False)


def test_cli_acquire_local_names_the_rung(monkeypatch, tmp_path, tmp_cfg, capsys):
    video = make_subtitled(tmp_path / "课程 资料", "lecture.mkv", "flac", "srt", healthy_cues())
    code = main(["acquire", "local", "--file", str(video), "--unit", str(tmp_path / "课程 资料" / "第1周")])
    out = json.loads(capsys.readouterr().out)
    assert code == 0
    assert set(out) == {"status", "health", "acquisition"}
    assert out["acquisition"] == "embedded"

    src = make_tone(tmp_path / "课程 资料")
    install_fake_asr(monkeypatch)
    code = main(["acquire", "local", "--file", str(src), "--unit", str(tmp_path / "课程 资料" / "第2周")])
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["acquisition"] == "asr"


def test_documents_name_the_subtitle_rung():
    root = Path(__file__).resolve().parents[1]
    refs = root / "skills" / "tutor-any-lecture" / "references"
    adapter = (refs / "adapters" / "local.md").read_text(encoding="utf-8")
    assert '"acquisition": "embedded"' in adapter and "PGS" in adapter
    assert "(SubRip, ASS, WebVTT, mov_text; those in the profile's `lecture_language` first, then in file order)" in adapter
    error = next(line for line in adapter.splitlines() if line.startswith('   - `{"status": "error"'))
    assert "the file has no sound or is no recording" in error
    assert '"embedded"' in (refs / "commands.md").read_text(encoding="utf-8")
    changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    entry = changelog.split("\n## ", 2)[1]   # the newest version's entry
    assert "subtitle track inside a video file" in entry
    assert "a video link's audio too, once you also allow its download" in entry


def test_documents_say_where_the_speech_model_comes_from():
    root = Path(__file__).resolve().parents[1]
    references = root / "skills" / "tutor-any-lecture" / "references"
    local_doc = (references / "adapters" / "local.md").read_text(encoding="utf-8")
    step = local_doc.split("4. **Transcribe.**", 1)[1].split("5. **Outcome.**", 1)[0]
    for part in (
        "before it touches the recording: 1.6 GB (Apple Silicon with 16 GB of memory or more; an NVIDIA card) or "
        "0.5 GB (other computers)",
        "The time budget does not count it",
        "\n\n   The model comes from https://huggingface.co, which cannot be reached from mainland China.",
        "use it, or another, only when they agree",
        '`export HF_ENDPOINT=https://hf-mirror.com`, in PowerShell `$env:HF_ENDPOINT = "https://hf-mirror.com"`.',
        "a proxy set in the terminal (`https_proxy`, `all_proxy`, SOCKS5 too) is used as well",
    ):
        assert part in step, part
    exit_3 = next(line for line in local_doc.splitlines() if line.startswith("   - exit 3, one line on stderr"))
    assert "the speech model could not be fetched" in exit_3
    assert "from https://huggingface.co or the address in `HF_ENDPOINT`" in local_doc.split("## Downloads offered?", 1)[1]
    row = next(line for line in (references / "commands.md").read_text(encoding="utf-8").splitlines()
               if line.startswith("| 3 |"))
    assert "the speech model could not be fetched ([local](adapters/local.md), step 4, says what to do)" in row
    # The mirror is an example that needs the learner's yes, so one document alone names it.
    named = [p.name for folder in ("skills", "src") for p in (root / folder).rglob("*")
             if p.suffix in (".md", ".py") and "hf-mirror" in p.read_text(encoding="utf-8")]
    assert named == ["local.md"]
    assert not any("hf-mirror" in p.read_text(encoding="utf-8") for p in root.glob("*.md"))
