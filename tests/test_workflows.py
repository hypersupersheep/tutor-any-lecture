import ast
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
SYSTEMS = {"ubuntu-latest", "macos-latest", "windows-latest"}
POSIX_INSTALL = "bash install.sh --yes --from . --agents claude"
WINDOWS_INSTALL = "powershell -NoProfile -ExecutionPolicy Bypass -File install.ps1 -Yes -From . -Agents claude"


def workflow(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def job(name: str, job_name: str) -> dict:
    jobs = workflow(name)["jobs"]
    assert job_name in jobs, f"{name} has no job {job_name}"
    return jobs[job_name]


def runs(job_: dict) -> list[str]:
    return [step.get("run", "") for step in job_["steps"]]


def uses(job_: dict) -> list[str]:
    return [step.get("uses", "") for step in job_["steps"]]


def assert_three_systems(job_: dict) -> None:
    strategy = job_["strategy"]
    assert set(strategy["matrix"]["os"]) == SYSTEMS
    assert strategy["fail-fast"] is False


def assert_python_3_12(job_: dict) -> None:
    setup = [s for s in job_["steps"] if s.get("uses") == "actions/setup-python@v5"]
    assert len(setup) == 1 and str(setup[0]["with"]["python-version"]) == "3.12"


def module_imports(tree: ast.Module) -> list[str]:
    """Modules imported at module level, inside module-level if and try blocks too."""
    names = []

    def visit(statements) -> None:
        for node in statements:
            if isinstance(node, ast.Import):
                names.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names.append(node.module)
            elif isinstance(node, ast.If):
                visit(node.body)
                visit(node.orelse)
            elif isinstance(node, ast.Try):
                visit(node.body)
                for handler in node.handlers:
                    visit(handler.body)
                visit(node.orelse)
                visit(node.finalbody)

    visit(tree.body)
    return names


@pytest.mark.parametrize("script", ["tools/doc_commands.py", "tools/synthetic_lecture.py"])
def test_tools_run_on_a_bare_python(script):
    tree = ast.parse((ROOT / script).read_text(encoding="utf-8"))
    imported = module_imports(tree)
    assert imported
    outside = [name for name in imported if name.split(".")[0] not in sys.stdlib_module_names]
    assert outside == []


def test_every_workflow_starts_read_only():
    names = sorted(path.name for path in WORKFLOWS.iterdir())
    assert {"ci.yml", "gitleaks.yml", "release.yml", "weekly.yml"} <= set(names)
    assert {name: workflow(name).get("permissions") for name in names} == dict.fromkeys(names, {"contents": "read"})
    # A job's own block may be a word such as "write-all" as well as a mapping.
    writing = [
        (name, job_name)
        for name in names
        for job_name, job_ in workflow(name)["jobs"].items()
        if "write" in str(job_.get("permissions", ""))
    ]
    assert writing == [("release.yml", "publish")]


def test_ci_tries_the_lowest_and_the_newest_python():
    test = job("ci.yml", "test")
    assert_three_systems(test)
    # Strings: 3.20 without quotation marks would be read as 3.2.
    assert test["strategy"]["matrix"]["python"] == ["3.11", "3.15"]
    (setup,) = [s for s in test["steps"] if s.get("uses") == "actions/setup-python@v5"]
    assert setup["with"]["python-version"] == "${{ matrix.python }}"
    # The other jobs stay on one Python.
    others = [j for name, j in workflow("ci.yml")["jobs"].items() if name != "test"]
    versions = [s["with"]["python-version"] for j in others for s in j["steps"] if "python-version" in s.get("with", {})]
    assert versions and set(versions) == {"3.12"}


def test_ci_installs_without_uv_on_every_system():
    no_uv = job("ci.yml", "install-no-uv")
    assert_three_systems(no_uv)
    assert_python_3_12(no_uv)
    assert not any(u.startswith("astral-sh/setup-uv") for u in uses(no_uv))
    texts = runs(no_uv)
    # The first step that runs anything fails when uv is on PATH.
    first = next(r for r in texts if r)
    assert "uv" in first and "exit 1" in first
    assert len([r for r in texts if "PLAN: python -m venv" in r]) >= 2
    assert any(POSIX_INSTALL in r for r in texts)
    assert any(WINDOWS_INSTALL in s.get("run", "") and s.get("shell") == "pwsh" for s in no_uv["steps"])
    assert len([r for r in texts if "cli-path" in r and "venv" in r and "selftest" in r]) >= 2


def test_ci_log_says_what_was_skipped_and_why():
    (command,) = [run for run in runs(job("ci.yml", "test")) if "-m pytest" in run]
    assert "-rs" in command.split()
    assert command == 'python -m pytest -q -rs --durations=10 -m "not slow"'


def test_ci_runs_the_readme_install_command():
    readme = job("ci.yml", "readme-install")
    assert_three_systems(readme)
    assert_python_3_12(readme)
    assert any(u.startswith("astral-sh/setup-uv") for u in uses(readme))
    text = "\n".join(runs(readme))
    for needed in [
        "install-command --system posix",
        "install-command --system windows",
        'eval "$cmd"',
        "Invoke-Expression $cmd",
        "git clone",
        "SKILL.md",
        "selftest",
        "cli-path",
    ]:
        assert needed in text, needed


@pytest.mark.parametrize("name", ["ci.yml", "weekly.yml"])
def test_windows_steps_end_with_their_exit_code(name):
    steps = [s for j in workflow(name)["jobs"].values() for s in j["steps"]]
    windows = [s for s in steps if s.get("shell") in ("pwsh", "powershell")]
    assert windows
    endings = {s.get("name", ""): s["run"].rstrip().splitlines()[-1].strip() for s in windows}
    assert {n: e for n, e in endings.items() if e != "exit $LASTEXITCODE"} == {}


# ---- weekly.yml ----

ASR_POSIX = "bash install.sh --yes --with-asr --from . --cli-only"
ASR_WINDOWS = "powershell -NoProfile -ExecutionPolicy Bypass -File install.ps1 -Yes -WithAsr -From . -CliOnly"


def first_index(texts: list[str], needle: str) -> int:
    found = [i for i, t in enumerate(texts) if needle in t]
    assert found, needle
    return found[0]


def test_weekly_runs_on_a_schedule_and_by_hand():
    weekly = workflow("weekly.yml")
    assert weekly["name"] == "weekly"
    on = weekly[True]  # PyYAML reads the key on: as True
    assert on["schedule"] == [{"cron": "0 6 * * 1"}]
    assert "workflow_dispatch" in on


def test_weekly_runs_when_speech_recognition_changes():
    push = workflow("weekly.yml")[True]["push"]
    assert set(push) == {"branches", "paths"}
    assert push["branches"] == ["main", "v2"]
    assert push["paths"] == [
        ".github/workflows/weekly.yml",
        "tools/synthetic_lecture.py",
        "install.sh",
        "install.ps1",
        "skills/tutor-any-lecture/scripts/**",
        "pyproject.toml",
        "src/tutor_any_lecture/asr.py",
        "src/tutor_any_lecture/ffmpeg.py",
    ]
    # A path that a rename left behind would never match again.
    for path in push["paths"]:
        folder = path.removesuffix("/**")
        assert (ROOT / folder).is_dir() if folder != path else (ROOT / path).is_file(), path


def test_weekly_asr_matrix_lets_only_macos_fail():
    asr = job("weekly.yml", "asr")
    assert_three_systems(asr)
    assert asr["continue-on-error"] == "${{ matrix.os == 'macos-latest' }}"
    assert asr["timeout-minutes"] == 60
    assert_python_3_12(asr)
    assert any(u.startswith("astral-sh/setup-uv") for u in uses(asr))
    assert uses(asr)[0] == "actions/checkout@v4"
    # No other job may fail quietly.
    others = {name: j for name, j in workflow("weekly.yml")["jobs"].items() if name != "asr"}
    assert others and not any("continue-on-error" in j for j in others.values())


def test_weekly_installs_espeak_ng_on_linux_only():
    steps = job("weekly.yml", "asr")["steps"]
    espeak = [s for s in steps if "espeak-ng" in s.get("run", "")]
    assert espeak and all(s.get("if") == "runner.os == 'Linux'" for s in espeak)
    text = "\n".join(s["run"] for s in espeak)
    assert "sudo apt-get update" in text and "sudo apt-get install -y espeak-ng" in text


def test_weekly_builds_installs_transcribes_and_checks():
    asr = job("weekly.yml", "asr")
    texts = runs(asr)
    ffmpeg = first_index(texts, 'python -m pip install "imageio-ffmpeg>=0.5"')
    build = first_index(texts, "python tools/synthetic_lecture.py build --out")
    posix = first_index(texts, ASR_POSIX)
    windows = first_index(texts, ASR_WINDOWS)
    language = first_index(texts, "profile set lecture_language en")
    acquire = first_index(texts, "acquire local --file")
    check = first_index(texts, "python tools/synthetic_lecture.py check --unit")
    assert ffmpeg < build < min(posix, windows) and max(posix, windows) < language <= acquire < check
    assert asr["steps"][windows].get("shell") == "pwsh"
    assert "synthetic" in texts[build] and "cli-path" in texts[acquire] and "unit" in texts[acquire]
    assert asr["steps"][check].get("if") == "${{ !cancelled() }}"


def test_weekly_asr_installs_as_on_a_computer_without_python():
    steps = job("weekly.yml", "asr")["steps"]
    # The runner's own Pythons, 3.12 among them, are out of sight for uv in the installs, and only there.
    managed = [s["run"] for s in steps if s.get("env") == {"UV_PYTHON_PREFERENCE": "only-managed"}]
    assert len(managed) == 2 and ASR_POSIX in managed[0] and ASR_WINDOWS in managed[1]
    assert not [s for s in steps if "env" in s and s["run"] not in managed]


def test_weekly_installs_from_a_skill_folder_alone():
    # On a push the lone folder would install GitHub's default branch, not the pushed commit.
    jobs = workflow("weekly.yml")["jobs"]
    assert {name: j.get("if") for name, j in jobs.items()} == {
        "asr": None,
        "skill-only-install": "github.event_name != 'push'",
    }
    skill_only = job("weekly.yml", "skill-only-install")
    assert_three_systems(skill_only)
    assert uses(skill_only)[:2] == ["actions/checkout@v4", "actions/setup-python@v5"]
    assert_python_3_12(skill_only)
    assert not any(u.startswith("astral-sh/setup-uv") for u in uses(skill_only))
    texts = runs(skill_only)
    first = next(r for r in texts if r)
    assert "uv" in first and "exit 1" in first
    text = "\n".join(texts)
    assert "skill copy/tutor-any-lecture" in text or "skill copy\\tutor-any-lecture" in text
    for needed in ["--yes --cli-only", "-Yes -CliOnly", "selftest", "cli-path"]:
        assert needed in text, needed
    assert not [r for r in texts if "-from" in r.lower()]
