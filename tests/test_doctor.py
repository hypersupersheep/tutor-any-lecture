import dataclasses
import hashlib
import importlib
import importlib.util
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import sysconfig
from pathlib import Path, PurePosixPath, PureWindowsPath

import pytest
from PIL import Image

from tutor_any_lecture import __version__, asr, doctor
from tutor_any_lecture.cli import main
from tutor_any_lecture.config import config_dir
from tutor_any_lecture.doctor import run_doctor

REQUIRED = ["python", "ffmpeg", "yt_dlp", "config_dir"]
OPTIONAL = ["js_runtime", "browser", "asr_backend", "asr_model", "command", "skill_version", "vision"]
ASR_FIX = ("Optional: needed only for audio or video without captions. "
           "Run the installer again with --with-asr (Windows: -WithAsr).")
MODEL_FIX = (
    "Optional: the model downloads once, on the first transcription, from https://huggingface.co. "
    "Where that server is out of reach, set HF_ENDPOINT to the https address of a mirror first."
)
COMMAND_FIX = "Optional: run the installer again; it records the command's full path in cli-path."
SKILL_FIX = ("Optional: the command and this skill differ; reinstall the command with the skill's "
             "installer and --cli-only (Windows: -CliOnly).")
VISION_FIX = ("Optional: this agent cannot read images, so photos of slides cannot be used; "
              "ask for the slides as a PDF.")
ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / "skills" / "tutor-any-lecture" / "assets" / "vision-probe.png"


def patch_checks(monkeypatch, required, optional=True):
    """Replace doctor.CHECKS: required checks return (required, "patched"), optional ones (optional, "patched")."""

    def fake(ok):
        return lambda: (ok, "patched")

    monkeypatch.setattr(
        doctor,
        "CHECKS",
        [dataclasses.replace(c, fn=fake(required if c.required else optional)) for c in doctor.CHECKS],
    )


# --- the three tests of the plan ---


def test_ready_when_required_ok(monkeypatch):
    patch_checks(monkeypatch, required=True, optional=False)
    assert run_doctor()["ready"] is True


def test_not_ready_exit_code(monkeypatch):
    patch_checks(monkeypatch, required=False)
    assert main(["doctor", "--json"]) == 3


def test_json_shape(monkeypatch, capsys):
    patch_checks(monkeypatch, required=True)
    main(["doctor", "--json"])
    d = json.loads(capsys.readouterr().out)
    assert {"ready", "checks", "version"} <= d.keys()


# --- the check list and the report ---


def test_check_names_and_required():
    assert [(c.name, c.required) for c in doctor.CHECKS] == (
        [(n, True) for n in REQUIRED] + [(n, False) for n in OPTIONAL]
    )
    assert all(c.fix for c in doctor.CHECKS)
    assert all(c.fix.startswith("Optional: ") == (not c.required) for c in doctor.CHECKS)


def test_report_entries(monkeypatch):
    patch_checks(monkeypatch, required=True, optional=False)
    d = run_doctor()
    assert list(d) == ["ready", "checks", "version"]
    assert d["version"] == __version__
    assert [c["name"] for c in d["checks"]] == REQUIRED + OPTIONAL
    assert all(set(c) == {"name", "ok", "detail", "fix"} for c in d["checks"])
    by_name = {c["name"]: c for c in d["checks"]}
    assert by_name["python"] == {"name": "python", "ok": True, "detail": "patched", "fix": ""}
    assert by_name["browser"]["ok"] is False
    assert by_name["browser"]["fix"].startswith("Optional: ")


def test_raising_check_is_not_ok(monkeypatch):
    def boom():
        raise RuntimeError("no backend")

    monkeypatch.setattr(doctor, "CHECKS", [doctor.Check("asr_backend", True, boom, "install one")])
    d = run_doctor()
    assert d["ready"] is False
    assert d["checks"] == [
        {"name": "asr_backend", "ok": False, "detail": "RuntimeError: no backend", "fix": "install one"}
    ]


# --- the CLI ---


def test_json_one_line_and_exit_0(monkeypatch, capsys):
    patch_checks(monkeypatch, required=True)
    assert main(["doctor", "--json"]) == 0
    out = capsys.readouterr().out
    assert out.endswith("\n") and out.count("\n") == 1
    assert json.loads(out)["ready"] is True


def test_text_output(monkeypatch, capsys):
    patch_checks(monkeypatch, required=True, optional=False)
    assert main(["doctor"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 20
    assert lines[0] == f"tutor-any-lecture {__version__}"
    assert "[ok] python: patched" in lines
    i = lines.index("[warn] browser: patched")
    assert lines[i + 1].startswith("  fix: Optional: ")
    assert not any(line.startswith("[FAIL]") for line in lines)
    assert lines[-1] == "ready"

    patch_checks(monkeypatch, required=False)
    assert main(["doctor"]) == 3
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 17
    j = lines.index("[FAIL] python: patched")
    assert lines[j + 1].startswith("  fix: ") and "Optional" not in lines[j + 1]
    assert "[ok] browser: patched" in lines
    assert lines[-1] == "not ready"


# --- the real checks ---


def test_version_of():
    assert doctor._version_of("deno 2.3.1 (stable, release, aarch64-apple-darwin)\nv8 13.5.212.10\n") == (2, 3)
    assert doctor._version_of("v22.11.0\n") == (22, 11)
    assert doctor._version_of("not a version") is None


def test_js_runtime_minimums(monkeypatch):
    def with_versions(found):
        monkeypatch.setattr(doctor, "_tool_version", lambda name: found.get(name))
        return doctor.check_js_runtime()

    assert with_versions({"deno": (2, 3)}) == (True, "deno 2.3")
    assert with_versions({"deno": (2, 2), "node": (22, 0)}) == (True, "node 22.0")
    assert with_versions({"node": (20, 18)}) == (False, "node 20.18 (need deno >= 2.3 or node >= 22)")
    assert with_versions({"deno": (2, 2), "node": (20, 18)}) == (
        False,
        "deno 2.2, node 20.18 (need deno >= 2.3 or node >= 22)",
    )
    assert with_versions({}) == (False, "deno and node not found")
    (fix,) = [c.fix for c in doctor.CHECKS if c.name == "js_runtime"]
    assert fix == (
        "Optional: YouTube hands out a video's sound more reliably with it. It comes with speech recognition (run the "
        "installer again with --with-asr, Windows -WithAsr); or install Deno 2.3+ or Node.js 22+."
    )


def test_config_dir_check(tmp_cfg):
    assert doctor.check_config_dir() == (True, str(config_dir()))
    assert config_dir() == tmp_cfg / "tutor-any-lecture"
    assert config_dir().is_dir()
    assert list(config_dir().iterdir()) == []


def test_config_dir_fix_begins_with_the_sandbox():
    (check,) = [c for c in doctor.CHECKS if c.name == "config_dir"]
    assert check.fix.startswith("In an agent's sandbox, ask the learner")


def test_browser_from_chrome_path(monkeypatch, tmp_path):
    exe = tmp_path / "课程 资料" / "chrome"
    exe.parent.mkdir()
    exe.write_bytes(b"")
    monkeypatch.setenv("CHROME_PATH", str(exe))
    assert doctor.check_browser() == (True, str(exe))

    monkeypatch.setenv("CHROME_PATH", str(tmp_path / "missing"))
    monkeypatch.setattr(doctor, "_browser_candidates", lambda: [])
    assert doctor.check_browser() == (False, "not found")


def test_asr_checks(monkeypatch):
    monkeypatch.setattr(asr, "select_backend", lambda: "faster")
    monkeypatch.setattr(asr, "select_model", lambda backend: "small")
    monkeypatch.setattr(doctor, "_model_cached", lambda backend, model: (backend, model) == ("faster", "small"))
    monkeypatch.setattr(asr, "_cuda_devices", lambda: 0)
    assert doctor.check_asr_backend() == (True, "faster (device: cpu)")
    monkeypatch.setattr(asr, "_cuda_devices", lambda: 1)
    assert doctor.check_asr_backend() == (True, "faster (device: cuda)")
    monkeypatch.setattr(asr, "select_backend", lambda: "mlx")
    assert doctor.check_asr_backend() == (True, "mlx (device: mlx)")
    monkeypatch.setattr(asr, "select_backend", lambda: "faster")
    assert doctor.check_asr_model() == (True, "small")

    monkeypatch.setattr(doctor, "_model_cached", lambda backend, model: False)
    assert doctor.check_asr_model() == (False, "small is not cached", MODEL_FIX)

    def missing():
        raise asr.BackendMissing("no ASR backend installed")

    monkeypatch.setattr(asr, "select_backend", missing)
    monkeypatch.setattr(doctor, "CHECKS", [c for c in doctor.CHECKS if c.name in ("asr_backend", "asr_model")])
    d = run_doctor()
    assert d["ready"] is True   # both checks are optional: speech recognition is an extra
    assert [(c["name"], c["ok"]) for c in d["checks"]] == [("asr_backend", False), ("asr_model", False)]
    assert d["checks"][0]["detail"] == "BackendMissing: no ASR backend installed"


def test_real_run_never_raises(tmp_cfg):
    d = run_doctor()
    by_name = {c["name"]: c for c in d["checks"]}
    assert list(by_name) == REQUIRED + OPTIONAL
    assert all(isinstance(c["ok"], bool) and isinstance(c["detail"], str) for c in d["checks"])
    for name in ("python", "ffmpeg", "yt_dlp", "config_dir"):
        assert by_name[name]["ok"] is True, by_name[name]
    assert d["ready"] == all(by_name[n]["ok"] for n in REQUIRED)


def test_broken_backend_import_is_reported_as_broken(monkeypatch):
    real_import = importlib.import_module

    def broken_import(name, *args, **kwargs):
        if name.split(".")[0] == "faster_whisper":
            raise OSError("missing DLL")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(asr, "select_backend", lambda: "faster")
    monkeypatch.setattr(asr, "select_model", lambda backend: "small")
    monkeypatch.setattr(importlib, "import_module", broken_import)
    # The package is installed: find_spec locates it, only importing it fails.
    monkeypatch.setattr(importlib.util, "find_spec", lambda name, *args, **kwargs: object())
    monkeypatch.setattr(doctor, "CHECKS", [c for c in doctor.CHECKS if c.name == "asr_model"])
    check = run_doctor()["checks"][0]
    assert check["ok"] is False
    assert "cannot be imported" in check["detail"] and "missing DLL" in check["detail"]
    assert "not cached" not in check["detail"]
    assert check["detail"] == "faster-whisper is installed but cannot be imported: OSError: missing DLL"
    assert check["fix"] == "Optional: reinstall faster-whisper"


def test_uninstalled_backend_package_keeps_not_cached_wording(monkeypatch):
    def not_installed(name, *args, **kwargs):
        raise ModuleNotFoundError(f"No module named {name!r}")

    monkeypatch.setattr(asr, "select_backend", lambda: "faster")
    monkeypatch.setattr(asr, "select_model", lambda backend: "small")
    monkeypatch.setattr(importlib, "import_module", not_installed)
    monkeypatch.setattr(importlib.util, "find_spec", lambda name, *args, **kwargs: None)
    assert doctor.check_asr_model() == (False, "small is not cached", MODEL_FIX)


@pytest.mark.parametrize("plat", ["darwin", "linux", "win32"])
def test_browser_candidates_per_platform(monkeypatch, plat):
    monkeypatch.setattr(sys, "platform", plat)
    for var in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        monkeypatch.setenv(var, rf"C:\Synthetic\{var}")
    candidates = doctor._browser_candidates()
    assert candidates

    def command_name(c):
        return "/" not in c and "\\" not in c

    for c in candidates:
        if plat == "darwin":
            assert ".app/" in PurePosixPath(c).as_posix() or command_name(c), c
        elif plat == "linux":
            assert command_name(c), c
        else:
            assert PureWindowsPath(c).suffix == ".exe" and not command_name(c), c


def test_tool_version_looks_beside_this_python_first(monkeypatch, tmp_path):
    # Deno comes with speech recognition into the folder of this Python's programs, where yt-dlp looks first too.
    name = "deno" + (sysconfig.get_config_var("EXE") or "")
    beside, on_path = tmp_path / "课程 资料" / name, tmp_path / "path" / name
    for program in (beside, on_path):
        program.parent.mkdir()
        program.write_bytes(b"")
        program.chmod(0o755)
    versions = {beside.parent: b"deno 2.9.0", on_path.parent: b"deno 1.0.0"}
    monkeypatch.setattr(doctor.sysconfig, "get_path", lambda scheme: str(beside.parent))
    monkeypatch.setattr(doctor.subprocess, "run",
                        lambda argv, **kwargs: subprocess.CompletedProcess(argv, 0, versions[Path(argv[0]).parent], b""))
    monkeypatch.setenv("PATH", "")
    assert doctor._tool_version("deno") == (2, 9)
    monkeypatch.setenv("PATH", str(on_path.parent))
    assert doctor._tool_version("deno") == (2, 9)
    beside.unlink()
    assert doctor._tool_version("deno") == (1, 0)


def test_tool_version_handles_missing_and_failing_tools(monkeypatch):
    monkeypatch.setattr(doctor.sysconfig, "get_path", lambda scheme: "/synthetic/scripts")
    monkeypatch.setattr(doctor.shutil, "which", lambda name: None)
    assert doctor._tool_version("deno") is None

    monkeypatch.setattr(doctor.shutil, "which", lambda name: f"/synthetic/bin/{name}")

    def timeout(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, kwargs.get("timeout", 10))

    monkeypatch.setattr(doctor.subprocess, "run", timeout)
    assert doctor._tool_version("deno") is None

    def os_error(argv, **kwargs):
        raise OSError("exec format error")

    monkeypatch.setattr(doctor.subprocess, "run", os_error)
    assert doctor._tool_version("deno") is None


def test_model_cached_unknown_backend():
    assert doctor._model_cached("no-such-backend", "small") is False


def test_browser_found_by_command_name(monkeypatch):
    monkeypatch.delenv("CHROME_PATH", raising=False)
    monkeypatch.setattr(doctor, "_browser_candidates", lambda: ["synthetic-browser"])
    monkeypatch.setattr(doctor.shutil, "which", lambda name: "/synthetic/bin/" + name if name == "synthetic-browser" else None)
    assert doctor.check_browser() == (True, "/synthetic/bin/synthetic-browser")


def test_ready_without_asr(monkeypatch, tmp_cfg):
    # No backend importable: find_spec finds neither mlx_whisper nor faster_whisper.
    monkeypatch.setattr(asr, "_installed", lambda module: False)
    d = run_doctor()
    by_name = {c["name"]: c for c in d["checks"]}
    assert d["ready"] is True
    assert main(["doctor", "--json"]) == 0
    for name in ("asr_backend", "asr_model"):
        assert by_name[name]["ok"] is False
        assert by_name[name]["fix"] == ASR_FIX
    assert "--with-asr" in by_name["asr_backend"]["detail"]


def test_model_fix_text_depends_on_the_backend(monkeypatch, tmp_cfg):
    monkeypatch.setattr(doctor, "CHECKS", [c for c in doctor.CHECKS if c.name in ("asr_backend", "asr_model")])
    # A backend is installed and only its model is missing: the model downloads on first use.
    monkeypatch.setattr(asr, "_installed", lambda module: module == "faster_whisper")
    monkeypatch.setattr(asr, "_cuda_devices", lambda: 0)
    monkeypatch.setattr(asr, "model_cached", lambda backend, model: False)
    by_name = {c["name"]: c for c in run_doctor()["checks"]}
    assert by_name["asr_backend"]["ok"] is True and by_name["asr_backend"]["fix"] == ""
    assert by_name["asr_model"] == {"name": "asr_model", "ok": False,
                                    "detail": "small is not cached", "fix": MODEL_FIX}
    # No backend at all: both entries point at the installer's --with-asr.
    monkeypatch.setattr(asr, "_installed", lambda module: False)
    by_name = {c["name"]: c for c in run_doctor()["checks"]}
    assert [by_name[n]["fix"] for n in ("asr_backend", "asr_model")] == [ASR_FIX, ASR_FIX]


# --- the command and the skill ---


def by_name(report):
    return {c["name"]: c for c in report["checks"]}


def test_command_reachable_on_path_or_through_cli_path(monkeypatch, tmp_cfg, tmp_path):
    stand_in = tmp_path / "课程 资料" / "tutor-any-lecture"
    stand_in.parent.mkdir()
    stand_in.write_bytes(b"")
    stand_in.chmod(0o755)
    real_which = shutil.which
    on_path = {"answer": str(stand_in)}

    def which(name, *args, **kwargs):
        if name == "tutor-any-lecture":
            return on_path["answer"]
        return real_which(name, *args, **kwargs)

    monkeypatch.setattr(doctor.shutil, "which", which)
    record = config_dir() / "cli-path"

    def command_entry():
        entry = by_name(run_doctor())["command"]
        return entry["ok"], entry["detail"], entry["fix"]

    assert command_entry() == (True, f"on PATH: {stand_in}", "")

    on_path["answer"] = None
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(f"{stand_in}\r\n", encoding="utf-8", newline="")
    assert command_entry() == (True, f"cli-path: {stand_in}", "")

    record.write_text("", encoding="utf-8", newline="\n")
    assert command_entry() == (False, "cli-path is empty", COMMAND_FIX)

    missing = tmp_path / "课程 资料" / "gone"
    record.write_text(f"{missing}\n", encoding="utf-8", newline="\n")
    assert command_entry() == (False, f"cli-path names {missing}, which does not exist", COMMAND_FIX)

    record.unlink()
    assert command_entry() == (False, f"not on PATH and no {config_dir() / 'cli-path'}", COMMAND_FIX)


def skill_folder(tmp_path, version):
    """A skill folder under a path with a space and CJK characters, with VERSION (or none)."""
    skill = tmp_path / "课程 资料" / "tutor-any-lecture"
    skill.mkdir(parents=True)
    if version is not None:
        (skill / "VERSION").write_text(version + "\n", encoding="utf-8", newline="\n")
    return skill


@pytest.mark.parametrize(
    "version, command, ok, detail",
    [
        ("2.0.0-dev.0", "2.0.0.dev0", True, "2.0.0-dev.0 (command 2.0.0.dev0)"),
        ("2.0.0-rc.1", "2.0.0rc1", True, "2.0.0-rc.1 (command 2.0.0rc1)"),
        ("2.0.0", "2.0.0", True, "2.0.0 (command 2.0.0)"),
        ("2.0.0.dev0", "2.0.0.dev0", True, "2.0.0.dev0 (command 2.0.0.dev0)"),
        ("2.0.0-rc.1", "2.0.0.dev0", False, "skill 2.0.0-rc.1, command 2.0.0.dev0"),
        ("banana", "2.0.0", False, "VERSION holds 'banana', which is not a release id"),
        (None, "2.0.0", False, "no VERSION file in {skill}"),
    ],
)
def test_skill_version_compares_both_spellings(monkeypatch, tmp_cfg, tmp_path, version, command, ok, detail):
    skill = skill_folder(tmp_path, version)
    monkeypatch.setattr(doctor, "__version__", command)
    monkeypatch.setattr(doctor, "CHECKS", [c for c in doctor.CHECKS if c.name == "skill_version"])
    entry = run_doctor(skill=skill)["checks"][0]
    assert (entry["name"], entry["ok"], entry["detail"]) == ("skill_version", ok, detail.format(skill=skill))
    assert entry["fix"] == ("" if ok else SKILL_FIX)


def test_skill_version_not_compared_without_a_skill(monkeypatch, tmp_cfg, tmp_path):
    skill = skill_folder(tmp_path, "banana")
    monkeypatch.setattr(doctor, "CHECKS", [c for c in doctor.CHECKS if c.name == "skill_version"])
    assert run_doctor(skill=skill)["checks"][0]["ok"] is False
    assert run_doctor()["checks"] == [
        {"name": "skill_version", "ok": True, "detail": "not compared (pass --skill <skill folder>)", "fix": ""}
    ]


def test_cli_doctor_takes_a_skill_folder(tmp_cfg, tmp_path, capsys):
    skill = skill_folder(tmp_path, "9.9.9")
    assert main(["doctor", "--json", "--skill", str(skill)]) == 0
    entry = by_name(json.loads(capsys.readouterr().out))["skill_version"]
    assert entry["ok"] is False
    assert entry["detail"] == f"skill 9.9.9, command {__version__}"


# --- the vision probe ---


def png_chunk_types(data: bytes) -> list[bytes]:
    """The chunk types of a PNG file, in order, read with struct."""
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    types, pos = [], 8
    while pos < len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        types.append(kind)
        pos += 12 + length  # length, type, data, CRC
    return types


def test_vision_probe_image_is_a_plain_png():
    data = PROBE.read_bytes()
    assert len(data) <= 16384
    types = png_chunk_types(data)
    assert set(types) == {b"IHDR", b"IDAT", b"IEND"} and types[0] == b"IHDR" and types[-1] == b"IEND"
    with Image.open(io.BytesIO(data)) as image:
        assert image.format == "PNG" and image.size == (800, 160) and image.mode == "L"
        dark = sum(image.histogram()[:128])
    assert 0.02 <= dark / (800 * 160) <= 0.30


# Runs of letters, as an agent reading a file would meet a word.
LETTER_RUN = re.compile(rb"[A-Za-z]+")


def test_vision_probe_word_is_in_no_file():
    # The rule beside this test: the word is in no commit message and in no report either.
    git = shutil.which("git")
    if git is None:
        pytest.skip("git is not installed")
    inside = subprocess.run([git, "-C", str(ROOT), "rev-parse", "--is-inside-work-tree"], capture_output=True)
    if inside.returncode != 0 or inside.stdout.strip() != b"true":
        pytest.skip("not inside a git work tree")
    # Every file an installed agent may read: the plugin installs the whole repository
    # (marketplace.json's "source": "./"), and route C clones it. No pathspec.
    listed = subprocess.run(
        [git, "-C", str(ROOT), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        capture_output=True, check=True,
    ).stdout
    offending = []
    for name in sorted({os.fsdecode(n) for n in listed.split(b"\0") if n}):
        path = ROOT / name
        if not path.is_file():  # listed by the index, deleted in the work tree
            continue
        runs = {m.group().lower() for m in LETTER_RUN.finditer(path.read_bytes())}
        if any(hashlib.sha256(run).hexdigest() == doctor.VISION_PROBE_SHA256 for run in runs):
            offending.append(name)
    assert offending == []


def test_vision_probe_digest_is_hex():
    assert re.fullmatch(r"[0-9a-f]{64}", doctor.VISION_PROBE_SHA256)


def test_vision_compares_the_word_without_case(monkeypatch):
    monkeypatch.setattr(doctor, "VISION_PROBE_SHA256", hashlib.sha256(b"secretword").hexdigest())
    monkeypatch.setattr(doctor, "CHECKS", [c for c in doctor.CHECKS if c.name == "vision"])
    for word in ("SecretWord", " SECRETWORD\n"):
        report = run_doctor(vision_word=word)
        assert report["ready"] is True
        assert report["checks"] == [
            {"name": "vision", "ok": True, "detail": "the word in the probe image was read", "fix": ""}
        ]
    for word, shown in (("secret", "secret"), ("", "")):
        report = run_doctor(vision_word=word)
        assert report["ready"] is True  # an optional check never blocks readiness
        assert report["checks"] == [
            {"name": "vision", "ok": False, "detail": f"'{shown}' is not the word in the probe image",
             "fix": VISION_FIX}
        ]
    assert run_doctor()["checks"] == [
        {"name": "vision", "ok": True, "detail": "not checked (pass --vision-word WORD)", "fix": ""}
    ]


def test_cli_doctor_takes_the_vision_word(monkeypatch, capsys):
    monkeypatch.setattr(doctor, "CHECKS", [c for c in doctor.CHECKS if c.name == "vision"])
    assert main(["doctor", "--json", "--vision-word", "none"]) == 0
    (entry,) = json.loads(capsys.readouterr().out)["checks"]
    assert entry["name"] == "vision" and entry["ok"] is False
    assert entry["detail"] == "'none' is not the word in the probe image"
