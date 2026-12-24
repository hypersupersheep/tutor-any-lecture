import itertools
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path, PureWindowsPath
from urllib.parse import quote

import pytest

from tutor_any_lecture.config import config_dir

ROOT = Path(__file__).resolve().parents[1]
CANON = Path("skills/tutor-any-lecture/scripts")
SH_FILES = [Path("install.sh"), CANON / "install.sh"]
PS1_FILES = [Path("install.ps1"), CANON / "install.ps1"]
GIT_SOURCE = "git+https://github.com/hypersupersheep/tutor-any-lecture"


def powershell(platform, which=shutil.which):
    """The PowerShell the tests of install.ps1 run in. A stock Windows has only Windows PowerShell 5.1,
    so there it goes first; PowerShell 7 runs the same tests on Linux and macOS."""
    names = ("powershell", "pwsh") if platform == "win32" else ("pwsh",)
    return next(filter(None, map(which, names)), None)


PS = powershell(sys.platform)

needs_bash = pytest.mark.skipif(sys.platform == "win32", reason="bash")
needs_ps = pytest.mark.skipif(PS is None, reason="needs PowerShell")


def home(tmp_path):
    """Environment for an installer subprocess: every home-like folder points into
    tmp_path, and the interpreter running pytest comes first on PATH."""
    env = dict(os.environ)
    for key in ("HOME", "USERPROFILE", "XDG_CONFIG_HOME"):
        env[key] = str(tmp_path)
    if sys.platform == "win32":
        for key, sub in (("APPDATA", "Roaming"), ("LOCALAPPDATA", "Local")):
            folder = tmp_path / "AppData" / sub
            folder.mkdir(parents=True, exist_ok=True)
            env[key] = str(folder)
        if PS is not None and Path(PS).stem.lower() == "powershell":
            # A step of CI runs in PowerShell 7, and Windows PowerShell would look for its own commands
            # in that one's modules, which it cannot load. It gets those that ship with it, and no others.
            # (dict(os.environ) has the names in capitals on Windows.)
            env["PSMODULEPATH"] = str(Path(PS).parent / "Modules")
    for key in ("UV_TOOL_DIR", "XDG_DATA_HOME"):  # where a real uv would look for its tools
        env.pop(key, None)
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    # PowerShell would otherwise write a telemetry id into the home folder it is given.
    env["POWERSHELL_TELEMETRY_OPTOUT"] = "1"
    return env


def run(argv, env):
    """Run an installer with no terminal attached; return its stdout as text."""
    proc = subprocess.run(
        argv,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


@pytest.mark.skipif(sys.platform == "win32", reason="bash")
def test_sh_dry_run_plans_without_changes(tmp_path):
    out = run(["bash", "install.sh", "--dry-run", "--agents", "claude"], env=home(tmp_path))
    assert "PLAN: uv tool install" in out or "PLAN: python -m venv" in out
    assert not (tmp_path / ".claude").exists()


@pytest.mark.parametrize("platform, installed, chosen", [
    ("win32", {"powershell", "pwsh"}, "powershell"),
    ("win32", {"pwsh"}, "pwsh"),
    ("linux", {"powershell", "pwsh"}, "pwsh"),
    ("darwin", {"pwsh"}, "pwsh"),
    ("darwin", set(), None),
])
def test_the_powershell_of_these_tests(platform, installed, chosen):
    assert powershell(platform, lambda name: name if name in installed else None) == chosen


@pytest.mark.parametrize("program, given", [("powershell.EXE", True), ("pwsh.EXE", False)])
def test_windows_powershell_gets_its_own_modules(tmp_path, monkeypatch, program, given):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setitem(globals(), "PS", str(tmp_path / "v1.0" / program))
    monkeypatch.setenv("PSMODULEPATH", "PowerShell 7's")
    own = str(tmp_path / "v1.0" / "Modules")
    assert home(tmp_path)["PSMODULEPATH"] == (own if given else "PowerShell 7's")


@needs_ps
def test_ps1_dry_run(tmp_path):
    out = run(ps("-DryRun"), env=home(tmp_path))
    assert "PLAN:" in out


def test_no_curl_pipe():
    for path in SH_FILES:
        assert "| sh" not in path.read_text(encoding="utf-8")
    for path in PS1_FILES:
        assert "iex" not in path.read_text(encoding="utf-8").lower()


@pytest.mark.skipif(sys.platform == "win32", reason="bash")
def test_wrapper_matches_canonical_dry_run(tmp_path):
    env = home(tmp_path)
    args = ["--dry-run", "--agents", "claude"]
    wrapper = run(["bash", "install.sh", *args], env=env)
    canonical = run(["bash", str(CANON / "install.sh"), *args], env=env)
    assert wrapper == canonical
    assert "PLAN:" in wrapper


@pytest.mark.skipif(sys.platform == "win32", reason="bash")
@pytest.mark.parametrize("xdg_set", [True, False], ids=["xdg-set", "xdg-unset"])
def test_sh_cli_path_matches_config_dir(tmp_path, monkeypatch, xdg_set):
    env = home(tmp_path)
    if not xdg_set:
        del env["XDG_CONFIG_HOME"]
    for key in ("HOME", "XDG_CONFIG_HOME"):
        if key in env:
            monkeypatch.setenv(key, env[key])
        else:
            monkeypatch.delenv(key, raising=False)
    out = run(["bash", "install.sh", "--dry-run", "--agents", "claude"], env=env)
    assert "PLAN: write " + str(config_dir() / "cli-path") in out


@needs_ps
def test_ps1_cli_path_matches_config_dir(tmp_path, monkeypatch):
    env = home(tmp_path)
    env["APPDATA"] = str(tmp_path / "AppData" / "Roaming")
    out = run(ps("-DryRun"), env=env)
    (written,) = [ln.removeprefix("PLAN: write ") for ln in out.splitlines() if ln.startswith("PLAN: write ")]
    # install.ps1 plans for Windows on every system: the folder it names is the one the command takes there.
    monkeypatch.setenv("APPDATA", env["APPDATA"])
    monkeypatch.setattr(sys, "platform", "win32")
    assert PureWindowsPath(written) == PureWindowsPath(config_dir() / "cli-path")


# ---- shared helpers for the flag and stop tests ------------------------------


def run_rc(argv, env, cwd=ROOT):
    """Run an installer with no terminal attached; return the CompletedProcess."""
    return subprocess.run(
        argv,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )


def sh(*args):
    return ["bash", str(ROOT / "install.sh"), *args]


def ps(*args, script=None):
    script = script or (ROOT / "install.ps1")
    policy = ["-ExecutionPolicy", "Bypass"] if sys.platform == "win32" else []
    return [PS, "-NoProfile", *policy, "-File", str(script), *args]


def snapshot(folder):
    return sorted(str(p) for p in folder.rglob("*"))


def is_shell_file(path, folder):
    """A path PowerShell writes for itself into the home folder it is given:
    .cache/powershell, .local/share/powershell, AppData/Local/Microsoft/PowerShell (Windows
    PowerShell: AppData/Local/Microsoft/Windows/PowerShell)."""
    parts = Path(path).relative_to(folder).parts
    return any("powershell" in part.lower() or part == "Microsoft" for part in parts)


def new_paths(folder, before):
    """Paths under ``folder`` that are not in the snapshot ``before``, leaving out the
    shell's own files and every new directory that exists only as their parent."""
    seen = set(before)
    new = [Path(p) for p in snapshot(folder) if p not in seen]
    shell = {p for p in new if is_shell_file(p, folder)}
    holders = {a for p in shell for a in p.parents if a in new}

    def holds_only_shell_files(d):
        return all(q in shell or q in holders for q in new if d in q.parents)

    left_out = shell | {d for d in holders if holds_only_shell_files(d)}
    return [str(p) for p in new if p not in left_out]


def tool_dir(tmp_path, *names):
    """A folder holding links to just the named tools, to stand in for PATH."""
    bin_dir = tmp_path / "tools"
    bin_dir.mkdir()
    for name in names:
        real = shutil.which(name)
        assert real, name
        (bin_dir / name).symlink_to(real)
    return bin_dir


def copied_skill(tmp_path):
    """A copy of the skill folder with no pyproject.toml above it."""
    dest = tmp_path / "copy" / "skills" / "tutor-any-lecture"
    shutil.copytree(ROOT / "skills" / "tutor-any-lecture", dest)
    return dest


def fake_tool(folder, name, sh_body, cmd_body):
    """A stand-in program: a #!/bin/sh script (mode 0o755), or a .cmd file on Windows."""
    folder.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        path = folder / f"{name}.cmd"
        path.write_text("@echo off\r\n" + cmd_body + "\r\n", encoding="utf-8", newline="")
    else:
        path = folder / name
        path.write_text("#!/bin/sh\n" + sh_body + "\n", encoding="utf-8", newline="\n")
        path.chmod(0o755)
    return path


def fake_git(folder, log, code):
    """A git that logs $GIT_TERMINAL_PROMPT $GCM_INTERACTIVE and its arguments, then exits ``code``."""
    return fake_tool(
        folder,
        "git",
        f"printf '%s\\n' \"$GIT_TERMINAL_PROMPT $GCM_INTERACTIVE $*\" >> '{log}'\nexit {code}",
        f'>>"{log}" echo %GIT_TERMINAL_PROMPT% %GCM_INTERACTIVE% %*\r\nexit /b {code}',
    )


def with_fakes(env, folder):
    """``env`` with ``folder`` first on PATH."""
    env = dict(env)
    env["PATH"] = str(folder) + os.pathsep + env["PATH"]
    return env


def write_version(skill, version):
    """Write VERSION into a skill copy, or remove it when ``version`` is None."""
    if version is None:
        (skill / "VERSION").unlink()
    else:
        (skill / "VERSION").write_text(version + "\n", encoding="utf-8", newline="\n")


# The skills the installers copy, in their order, and the plan lines of a lone main skill for the other two.
SKILLS = ["tutor-any-lecture", "handwritten-notes-pdf", "excalidraw-concept-map"]
SKIPPED = [f"PLAN: skip {name} (no copy from this project beside the skill folder)" for name in SKILLS[1:]]


def skill_lines(out):
    """The plan lines that copy or skip a skill."""
    return [ln for ln in out.splitlines() if ln.startswith(("PLAN: copy ", "PLAN: skip "))]


FOREIGN = b"---\nname: mine\n---\nSomebody else's skill.\r\n"
OURS = b"---\nname: old\n---\nAn older copy, for the tutor-any-lecture command.\n"


def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def content(folder):
    """Every file under ``folder``, by its relative path, with its bytes."""
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def one_foreign_skill(tmp_path):
    """A home with somebody else's handwritten-notes-pdf, an older copy of our
    excalidraw-concept-map and no tutor-any-lecture; return its skills folder."""
    skills = tmp_path / ".claude" / "skills"
    put(skills / SKILLS[1] / "SKILL.md", FOREIGN)
    put(skills / SKILLS[2] / "SKILL.md", OURS)
    return skills


def skill_with_a_foreign_companion(tmp_path):
    """An installed copy of the main skill with somebody else's handwritten-notes-pdf and our
    excalidraw-concept-map beside it; return the main skill's folder."""
    skill = copied_skill(tmp_path)
    put(skill.parent / SKILLS[1] / "SKILL.md", FOREIGN)
    shutil.copytree(ROOT / "skills" / SKILLS[2], skill.parent / SKILLS[2])
    return skill


def two_agents_with_skills(home_dir):
    """Something different at each of the six targets of claude and codex. Return the
    targets a real copy must fill and those it must leave alone."""
    claude, codex = (home_dir / f".{agent}" / "skills" for agent in ("claude", "codex"))
    put(claude / SKILLS[1] / "SKILL.md", FOREIGN)
    put(claude / SKILLS[1] / "mine.txt", b"keep")
    put(claude / SKILLS[2] / "SKILL.md", OURS)
    put(claude / SKILLS[2] / "old.txt", b"from the older copy")
    put(codex / SKILLS[0] / "draft.md", b"no SKILL.md; it names tutor-any-lecture")
    put(codex / SKILLS[1], b"a plain file that names tutor-any-lecture")
    (codex / SKILLS[2]).mkdir()
    return (
        [claude / SKILLS[0], claude / SKILLS[2], codex / SKILLS[2]],
        [claude / SKILLS[1], codex / SKILLS[0], codex / SKILLS[1]],
    )


def shell_functions(script, pattern, names):
    """The source of the named top-level functions of an installer, so that they can
    run without the steps that install the command."""
    text = (ROOT / CANON / script).read_text(encoding="utf-8")
    found = [re.search(pattern % re.escape(name), text, re.M | re.S) for name in names]
    assert all(found), names
    return "\n".join(m.group() for m in found) + "\n"


def left_alone(target):
    return f"skip {target.name} (another skill stands at {target}; rename or remove it, then run this again)"


# The first line of a real run that keeps the speech recognition of an earlier install.
ASR_STAYS = "Speech recognition is installed already, and stays."
# The last line of an install that failed when speech recognition was to be there.
SH_ASR_AGAIN = "run this installer again with --with-asr to get speech recognition back"
PS_ASR_AGAIN = "run this installer again with -WithAsr to get speech recognition back"

REPO_URL = "https://github.com/hypersupersheep/tutor-any-lecture"
# VERSION as written into a skill copy -> the release tag it installs from (None: the default branch).
VERSION_CASES = {
    "2.0.0": "2.0.0",
    "2.0.0-rc.1": "2.0.0-rc.1",
    "2.0.0-dev.0": None,
    "2.0.0.dev0": None,
    "02.0.0": None,
    "2.0.0-RC.1": None,
    None: None,
}
NO_RELEASE_ID = "PLAN: install from the default branch (the skill folder has no release id in VERSION)"


def ls_remote_log(tag):
    return f"0 never -c credential.helper= ls-remote --exit-code --tags {REPO_URL} refs/tags/v{tag}"


def assert_source_follows_version(proc, version, log):
    assert proc.returncode == 0, proc.stderr
    tag = VERSION_CASES[version]
    branch = [ln for ln in (proc.stdout + proc.stderr).splitlines() if "default branch" in ln]
    if tag is not None:
        assert f'"{GIT_SOURCE}@v{tag}"' in proc.stdout
        assert branch == []
        assert log.read_text(encoding="utf-8").splitlines() == [ls_remote_log(tag)]
        return
    assert f'"{GIT_SOURCE}"' in proc.stdout
    assert "@v" not in proc.stdout
    if version == "2.0.0-dev.0":
        expected = (
            "PLAN: install from the default branch "
            "(VERSION 2.0.0-dev.0 is a development version, which is never tagged)"
        )
    else:
        expected = NO_RELEASE_ID
    assert branch == [expected]
    assert not log.exists()


# pyproject.toml bytes beside a copied skills/ folder -> whether that folder is the checkout.
PYPROJECTS = [
    pytest.param(b'[project]\r\nname = "tutor-any-lecture"\r\n', True, id="this-project-crlf"),
    pytest.param(b'[project]\nname = "other-project"\n', False, id="other-project"),
    pytest.param(
        b'[tool.x]\nname = "tutor-any-lecture"\n[project]\nname = "other"\n', False, id="name-in-another-table"
    ),
]


def test_ps1_files_are_ascii_for_windows_powershell():
    # Windows PowerShell 5.1 reads a script without a BOM in the ANSI code page.
    for path in PS1_FILES:
        assert (ROOT / path).read_bytes().isascii(), path


# A ternary, `$a ? $b : $c`, outside string literals: a lone ? and later a lone :.
PS_TERNARY = re.compile(r"(?<=\s)\?(?=\s)[^\n]*?\s:(?=\s)")
PS_STRING = re.compile(r"'[^'\n]*'|\"[^\"\n]*\"")


def test_ps1_avoids_powershell_7_only_operators():
    # The ternary pattern finds what it is meant to find, and leaves strings alone.
    assert PS_TERNARY.search("$x = $ok ? 'yes' : 'no'")
    assert not PS_TERNARY.search(PS_STRING.sub("''", "Write-Host 'Proceed ? [y/N] : '"))
    for path in PS1_FILES:
        code = "\n".join(
            line.split("#", 1)[0] for line in (ROOT / path).read_text(encoding="utf-8").splitlines()
        )
        for token in ("??", "&&", "||", "?."):
            assert token not in code, (path, token)
        bare = PS_STRING.sub("''", code)
        assert not PS_TERNARY.search(bare), (path, "ternary")


def test_ps1_declares_the_new_flags():
    for path in PS1_FILES:
        text = (ROOT / path).read_text(encoding="utf-8")
        assert "[switch]$WithAsr" in text and "[switch]$CliOnly" in text, path
    canonical = (ROOT / CANON / "install.ps1").read_text(encoding="utf-8")
    assert "#   -WithAsr" in canonical and "#   -CliOnly" in canonical
    header = "\n".join(itertools.takewhile(lambda line: line.startswith("#"), canonical.splitlines()))
    assert "default branch" in header


def test_installers_carry_the_real_run_lines():
    for name in ("install.sh", "install.ps1"):
        text = (ROOT / CANON / name).read_text(encoding="utf-8")
        assert "Installing from the default branch: VERSION " in text, name
        assert "Installing from the default branch: the skill folder has no release id in VERSION." in text, name
        assert f"'{ASR_STAYS}'" in text or f'"{ASR_STAYS}"' in text, name
    for name, hint in (("install.sh", SH_ASR_AGAIN), ("install.ps1", PS_ASR_AGAIN)):
        assert hint in (ROOT / CANON / name).read_text(encoding="utf-8"), name


# ---- install.sh ---------------------------------------------------------------


@needs_bash
def test_sh_unknown_flag_exits_2(tmp_path):
    assert run_rc(sh("--bogus", "--dry-run"), home(tmp_path)).returncode == 2


@needs_bash
def test_sh_unknown_agent_exits_2(tmp_path):
    assert run_rc(sh("--agents", "robot", "--dry-run"), home(tmp_path)).returncode == 2


@needs_bash
def test_sh_cli_only_with_agents_exits_2(tmp_path):
    proc = run_rc(sh("--cli-only", "--agents", "claude", "--dry-run"), home(tmp_path))
    assert proc.returncode == 2
    assert "--cli-only" in proc.stderr


@needs_bash
def test_sh_agent_names_ignore_case(tmp_path):
    proc = run_rc(sh("--agents", "Claude", "--dry-run"), home(tmp_path))
    assert proc.returncode == 0, proc.stderr
    assert str(tmp_path / ".claude" / "skills" / "tutor-any-lecture") in proc.stdout


@needs_bash
def test_sh_dry_run_creates_nothing(tmp_path):
    env = home(tmp_path)
    before = snapshot(tmp_path)
    proc = run_rc(sh("--dry-run", "--with-asr", "--agents", "claude,codex,agents"), env)
    assert proc.returncode == 0, proc.stderr
    assert snapshot(tmp_path) == before == []


@needs_bash
def test_sh_help_names_the_new_flags(tmp_path):
    proc = run_rc(sh("--help"), home(tmp_path))
    assert proc.returncode == 0
    assert "--with-asr" in proc.stdout and "--cli-only" in proc.stdout
    assert "default branch" in proc.stdout


@needs_bash
def test_sh_with_asr_names_the_extra(tmp_path):
    proc = run_rc(sh("--dry-run", "--with-asr"), home(tmp_path))
    assert proc.returncode == 0, proc.stderr
    assert "tutor-any-lecture[asr] @ " in proc.stdout
    assert "tutor-any-lecture[asr] @ " + "file://" + quote(str(ROOT.resolve())) in proc.stdout
    assert "PLAN: --with-asr on" in proc.stdout


@needs_bash
def test_sh_without_asr_installs_the_plain_package(tmp_path):
    proc = run_rc(sh("--dry-run"), home(tmp_path))
    assert proc.returncode == 0, proc.stderr
    assert "[asr]" not in proc.stdout
    assert "PLAN: --with-asr off" in proc.stdout and "PLAN: --cli-only off" in proc.stdout


@needs_bash
def test_sh_with_asr_file_url_for_a_folder_with_space_and_cjk(tmp_path):
    source = tmp_path / "课程 资料" / "第1周"
    source.mkdir(parents=True)
    proc = run_rc(sh("--dry-run", "--with-asr", "--from", str(source)), home(tmp_path / "h"))
    assert proc.returncode == 0, proc.stderr
    url = "file://" + quote(str(source.resolve()))
    assert "%20" in url and "tutor-any-lecture[asr] @ " + url in proc.stdout


@needs_bash
def test_sh_cli_only_copies_no_skill(tmp_path):
    (tmp_path / ".claude").mkdir()
    proc = run_rc(sh("--dry-run", "--cli-only"), home(tmp_path))
    assert proc.returncode == 0, proc.stderr
    assert "PLAN: copy" not in proc.stdout
    assert str(tmp_path / ".claude") not in proc.stdout
    assert "PLAN: write " in proc.stdout
    assert "PLAN: --cli-only on" in proc.stdout


@needs_bash
def test_sh_plans_all_three_skills(tmp_path):
    proc = run_rc(sh("--dry-run", "--agents", "claude"), home(tmp_path))
    assert proc.returncode == 0, proc.stderr
    assert [ln for ln in proc.stdout.splitlines() if ln.startswith("PLAN: copy ")] == [
        f"PLAN: copy {(ROOT / 'skills' / name).resolve()} to {tmp_path / '.claude' / 'skills' / name}"
        for name in SKILLS
    ]


@needs_bash
def test_sh_skill_only_copy_skips_the_companions(tmp_path):
    skill = copied_skill(tmp_path)
    fake_git(tmp_path / "fakes", tmp_path / "git.log", 0)
    env = with_fakes(home(tmp_path / "h"), tmp_path / "fakes")
    script = str(skill / "scripts" / "install.sh")
    proc = run_rc(["bash", script, "--dry-run", "--agents", "claude"], env)
    assert proc.returncode == 0, proc.stderr
    target = tmp_path / "h" / ".claude" / "skills" / "tutor-any-lecture"
    assert skill_lines(proc.stdout) == [f"PLAN: copy {skill.resolve()} to {target}", *SKIPPED]
    # Once for each companion, however many agents there are.
    proc = run_rc(["bash", script, "--dry-run", "--agents", "claude,codex"], env)
    assert skill_lines(proc.stdout)[2:] == SKIPPED


@needs_bash
def test_sh_never_copies_another_skill_as_ours(tmp_path):
    skill = skill_with_a_foreign_companion(tmp_path)
    fake_git(tmp_path / "fakes", tmp_path / "git.log", 0)
    env = with_fakes(home(tmp_path / "h"), tmp_path / "fakes")
    proc = run_rc(["bash", str(skill / "scripts" / "install.sh"), "--dry-run", "--agents", "codex"], env)
    assert proc.returncode == 0, proc.stderr
    target = tmp_path / "h" / ".codex" / "skills"
    assert skill_lines(proc.stdout) == [
        f"PLAN: copy {skill.resolve()} to {target / SKILLS[0]}",
        SKIPPED[0],
        f"PLAN: copy {(skill.parent / SKILLS[2]).resolve()} to {target / SKILLS[2]}",
    ]


@needs_bash
def test_sh_skips_only_the_skill_that_is_its_own_source(tmp_path):
    skills = tmp_path / ".claude" / "skills"
    skills.mkdir(parents=True)
    linked, other = SKILLS[1], SKILLS[2]
    (skills / linked).symlink_to(ROOT / "skills" / linked)
    (skills / other).symlink_to(ROOT / "skills" / linked)
    proc = run_rc(sh("--dry-run", "--agents", "claude"), home(tmp_path))
    assert proc.returncode == 0, proc.stderr
    assert skill_lines(proc.stdout)[1:] == [
        f"PLAN: skip {skills / linked} (same folder as the skill source)",
        f"PLAN: copy {(ROOT / 'skills' / other).resolve()} to {skills / other}",
    ]


@needs_bash
def test_sh_never_replaces_another_skill(tmp_path):
    skills = one_foreign_skill(tmp_path)
    before = content(skills)
    proc = run_rc(sh("--dry-run", "--agents", "claude"), home(tmp_path))
    assert proc.returncode == 0, proc.stderr
    assert skill_lines(proc.stdout) == [
        f"PLAN: copy {(ROOT / 'skills' / SKILLS[0]).resolve()} to {skills / SKILLS[0]}",
        f"PLAN: skip {SKILLS[1]} (another skill stands at {skills / SKILLS[1]})",
        f"PLAN: copy {(ROOT / 'skills' / SKILLS[2]).resolve()} to {skills / SKILLS[2]}",
    ]
    assert content(skills) == before


SH_COPY_FUNCTIONS = ["skill_source", "same_folder", "may_replace", "copy_skill", "copy_skills"]


def run_sh_copy(home_dir, agents):
    """Run install.sh's real copy step alone: no uv, no pip, no network."""
    code = "set -u\n" + shell_functions("install.sh", r"^%s\(\) \{ [^\n]*\}$", ["say", "die"])
    code += shell_functions("install.sh", r"^%s\(\) \{\n.*?^\}$", SH_COPY_FUNCTIONS)
    code += "CLI_ONLY=0\nSKILL_SRC=$1\nAGENT_NAMES=$2\ncopy_skills run\n"
    source = str((ROOT / "skills" / SKILLS[0]).resolve())
    return run_rc(["bash", "-c", code, "copy", source, agents], home(home_dir))


@needs_bash
def test_sh_real_copy_replaces_only_our_own_skills(tmp_path):
    home_dir = tmp_path / "课程 资料"
    filled, kept = two_agents_with_skills(home_dir)
    before = [content(t) if t.is_dir() else t.read_bytes() for t in kept]
    proc = run_sh_copy(home_dir, "claude codex")
    assert proc.returncode == 0, proc.stderr
    assert sorted(proc.stdout.splitlines()) == sorted(
        [f"Copied {t.name} to {t}" for t in filled] + [left_alone(t) for t in kept]
    )
    assert [content(t) if t.is_dir() else t.read_bytes() for t in kept] == before
    for target in filled:
        assert content(target) == content(ROOT / "skills" / target.name)


@needs_bash
def test_sh_real_copy_looks_through_links(tmp_path):
    home_dir = tmp_path / "h"
    skills = home_dir / ".claude" / "skills"
    skills.mkdir(parents=True)
    put(tmp_path / "ours" / "SKILL.md", OURS)
    put(tmp_path / "foreign" / "SKILL.md", FOREIGN)
    for name, points_to in zip(SKILLS, ("ours", "foreign", "gone")):
        (skills / name).symlink_to(tmp_path / points_to)
    proc = run_sh_copy(home_dir, "claude")
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.splitlines() == [
        f"Copied {SKILLS[0]} to {skills / SKILLS[0]}", *(left_alone(skills / name) for name in SKILLS[1:])
    ]
    # The link to our older copy gave way to a real folder; what the links point to is untouched.
    assert [(skills / name).is_symlink() for name in SKILLS] == [False, True, True]
    assert content(tmp_path / "ours") == {"SKILL.md": OURS}
    assert content(tmp_path / "foreign") == {"SKILL.md": FOREIGN}


@needs_bash
def test_sh_refuses_git_bash(tmp_path):
    fake = tmp_path / "fake"
    fake.mkdir()
    uname = fake / "uname"
    uname.write_text("#!/bin/sh\necho MINGW64_NT-10.0\n", encoding="utf-8", newline="\n")
    uname.chmod(0o755)
    env = home(tmp_path)
    env["PATH"] = str(fake) + os.pathsep + env["PATH"]
    proc = run_rc(sh("--dry-run", "--with-asr", "--agents", "claude"), env)
    assert proc.returncode == 3
    lines = [ln for ln in proc.stderr.splitlines() if "powershell" in ln]
    assert any("powershell -NoProfile -ExecutionPolicy Bypass -File" in ln for ln in lines)
    command = next(ln for ln in lines if ln.startswith("powershell "))
    assert "install.ps1" in command
    assert "-DryRun" in command and "-WithAsr" in command and '-Agents "claude"' in command


@needs_bash
def test_sh_missing_git_for_git_source_exits_3(tmp_path):
    script = tmp_path / "install.sh"
    shutil.copy(ROOT / CANON / "install.sh", script)
    env = home(tmp_path)
    # only what the script runs before the git check; no git
    env["PATH"] = str(tool_dir(tmp_path, "uname", "dirname"))
    proc = run_rc([shutil.which("bash"), str(script), "--dry-run"], env)
    assert proc.returncode == 3
    assert "needs git" in proc.stderr and "--from" in proc.stderr
    assert len(proc.stderr.strip().splitlines()) == 1


@needs_bash
@pytest.mark.parametrize("version", list(VERSION_CASES), ids=lambda v: v or "no-VERSION")
def test_sh_skill_copy_source_follows_version(tmp_path, version):
    skill = copied_skill(tmp_path)
    write_version(skill, version)
    log = tmp_path / "git.log"
    fake_git(tmp_path / "fakes", log, 0)
    env = with_fakes(home(tmp_path / "h"), tmp_path / "fakes")
    proc = run_rc(["bash", str(skill / "scripts" / "install.sh"), "--dry-run"], env)
    assert_source_follows_version(proc, version, log)


@needs_bash
def test_sh_missing_tag_ends_in_one_line(tmp_path):
    skill = copied_skill(tmp_path)
    write_version(skill, "2.0.0-rc.1")
    fake_git(tmp_path / "fakes", tmp_path / "git.log", 2)
    env = with_fakes(home(tmp_path / "h"), tmp_path / "fakes")
    proc = run_rc(["bash", str(skill / "scripts" / "install.sh"), "--dry-run"], env)
    assert proc.returncode == 3
    lines = proc.stderr.strip().splitlines()
    assert len(lines) == 1
    assert "v2.0.0-rc.1" in lines[0] and "--from" in lines[0]
    assert "PLAN:" not in proc.stdout


@needs_bash
@pytest.mark.parametrize("pyproject, is_checkout", PYPROJECTS)
def test_sh_checkout_must_name_this_project(tmp_path, pyproject, is_checkout):
    skill = copied_skill(tmp_path)
    write_version(skill, "2.0.0-dev.0")
    checkout = skill.parents[1]
    (checkout / "pyproject.toml").write_bytes(pyproject)
    fake_git(tmp_path / "fakes", tmp_path / "git.log", 0)
    env = with_fakes(home(tmp_path / "h"), tmp_path / "fakes")
    proc = run_rc(["bash", str(skill / "scripts" / "install.sh"), "--dry-run"], env)
    assert proc.returncode == 0, proc.stderr
    if is_checkout:
        assert f'"{checkout.resolve()}"' in proc.stdout
        assert GIT_SOURCE not in proc.stdout
    else:
        assert f'"{GIT_SOURCE}"' in proc.stdout


def canonical_sh():
    """The repository's own install.sh, run by bash's full path: the checkout is the
    source, so no git is needed, and PATH may leave bash out."""
    return [shutil.which("bash"), str(ROOT / CANON / "install.sh"), "--dry-run"]


def exits(code):
    return f"exit {code}", f"exit /b {code}"


@needs_bash
@pytest.mark.parametrize("method", ["uv", "venv"])
def test_sh_reinstall_always_rebuilds(tmp_path, method):
    env = home(tmp_path / "h")
    fakes = tmp_path / "fakes"
    if method == "uv":
        fake_tool(fakes, "uv", *exits(0))
    else:
        fake_tool(fakes, "python3", *exits(0))
    env["PATH"] = str(fakes) + os.pathsep + str(tool_dir(tmp_path, "uname", "dirname"))
    proc = run_rc(canonical_sh(), env)
    assert proc.returncode == 0, proc.stderr
    if method == "uv":
        assert 'PLAN: uv tool install --force --reinstall "' in proc.stdout
    else:
        assert '-m pip install --upgrade --force-reinstall "' in proc.stdout


@needs_bash
def test_sh_python_without_venv_module_exits_3(tmp_path):
    env = home(tmp_path / "h")
    fakes = tmp_path / "fakes"
    fake_tool(fakes, "python3", 'case "$*" in *ensurepip*) exit 1 ;; esac\nexit 0', "exit /b 0")
    env["PATH"] = str(fakes) + os.pathsep + str(tool_dir(tmp_path, "uname", "dirname"))
    proc = run_rc(canonical_sh(), env)
    assert proc.returncode == 3
    lines = proc.stderr.strip().splitlines()
    assert len(lines) == 1
    assert "python3-venv" in lines[0] and "uv" in lines[0]


ODD_HOME = ("课程 资料", "it's")


@needs_bash
@pytest.mark.parametrize("method", ["venv", "uv"])
def test_sh_plan_ends_with_the_selftest_command(tmp_path, method):
    home_dir = tmp_path.joinpath(*ODD_HOME)
    home_dir.mkdir(parents=True)
    env = home(home_dir)
    fakes = tmp_path / "fakes"
    fake_tool(fakes, "python3" if method == "venv" else "uv", *exits(0))
    env["PATH"] = str(fakes) + os.pathsep + str(tool_dir(tmp_path, "uname", "dirname"))
    proc = run_rc(canonical_sh(), env)
    assert proc.returncode == 0, proc.stderr
    prefix = "PLAN: print the selftest command: "
    last = proc.stdout.splitlines()[-1]
    if method == "uv":
        assert last == prefix + "'<uv tool bin folder>/tutor-any-lecture' selftest"
        return
    cli = f"{home_dir}/.tutor-any-lecture/venv/bin/tutor-any-lecture"
    assert last == prefix + "'" + cli.replace("'", "'\\''") + "' selftest"
    assert shlex.split(last[len(prefix):]) == [cli, "selftest"]


@needs_bash
def test_sh_plan_asks_doctor_about_this_skill(tmp_path):
    proc = run_rc(sh("--dry-run"), home(tmp_path))
    assert proc.returncode == 0, proc.stderr
    skill = (ROOT / "skills" / "tutor-any-lecture").resolve()
    assert f'PLAN: run tutor-any-lecture doctor --json --skill "{skill}"' in proc.stdout.splitlines()


# ---- install.ps1 --------------------------------------------------------------


@needs_ps
def test_ps1_unknown_flag_exits_2(tmp_path):
    assert run_rc(ps("-Bogus", "-DryRun"), home(tmp_path)).returncode == 2


@needs_ps
def test_ps1_unknown_agent_exits_2(tmp_path):
    assert run_rc(ps("-Agents", "robot", "-DryRun"), home(tmp_path)).returncode == 2


@needs_ps
def test_ps1_cli_only_with_agents_exits_2(tmp_path):
    proc = run_rc(ps("-CliOnly", "-Agents", "claude", "-DryRun"), home(tmp_path))
    assert proc.returncode == 2


@needs_ps
def test_ps1_agent_names_ignore_case(tmp_path):
    proc = run_rc(ps("-Agents", "Claude", "-DryRun"), home(tmp_path))
    assert proc.returncode == 0, proc.stderr
    assert "PLAN: copy " in proc.stdout


@needs_ps
def test_ps1_dry_run_creates_nothing(tmp_path):
    env = home(tmp_path)
    before = snapshot(tmp_path)
    proc = run_rc(ps("-DryRun", "-WithAsr", "-Agents", "claude,codex,agents"), env)
    assert proc.returncode == 0, proc.stderr
    assert new_paths(tmp_path, before) == []


def test_new_paths_leaves_out_only_the_shell_files(tmp_path):
    """The dry-run check ignores PowerShell's start-up files and nothing else."""
    (tmp_path / "AppData" / "Local").mkdir(parents=True)
    before = snapshot(tmp_path)
    shell_files = [
        tmp_path / ".cache" / "powershell" / "StartupProfileData-NonInteractive",
        tmp_path / ".local" / "share" / "powershell" / "Modules",
        tmp_path / "AppData" / "Local" / "Microsoft" / "PowerShell" / "StartupProfileData-NonInteractive",
        tmp_path / "AppData" / "Local" / "Microsoft" / "Windows" / "PowerShell" / "ModuleAnalysisCache",
    ]
    for f in shell_files:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("", encoding="utf-8", newline="\n")
    assert new_paths(tmp_path, before) == []
    # A file of the installer's own is still caught, with the new folders that hold it,
    # even inside a folder the shell also wrote to.
    own = tmp_path / ".local" / "share" / "tutor-any-lecture" / "cli-path"
    own.parent.mkdir(parents=True)
    own.write_text("x", encoding="utf-8", newline="\n")
    empty = tmp_path / ".claude"
    empty.mkdir()
    assert new_paths(tmp_path, before) == [
        str(empty),
        str(tmp_path / ".local"),
        str(tmp_path / ".local" / "share"),
        str(own.parent),
        str(own),
    ]


@needs_ps
def test_ps1_with_asr_names_the_extra(tmp_path):
    proc = run_rc(ps("-DryRun", "-WithAsr"), home(tmp_path))
    assert proc.returncode == 0, proc.stderr
    assert "tutor-any-lecture[asr] @ file:///" in proc.stdout
    assert "PLAN: -WithAsr on" in proc.stdout


@needs_ps
def test_ps1_cli_only_copies_no_skill(tmp_path):
    (tmp_path / ".claude").mkdir()
    proc = run_rc(ps("-DryRun", "-CliOnly"), home(tmp_path))
    assert proc.returncode == 0, proc.stderr
    assert "PLAN: copy" not in proc.stdout
    assert "PLAN: write " in proc.stdout
    assert "PLAN: -CliOnly on" in proc.stdout


@needs_ps
def test_ps1_plans_all_three_skills(tmp_path):
    proc = run_rc(ps("-DryRun", "-Agents", "claude"), home(tmp_path))
    assert proc.returncode == 0, proc.stderr
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("PLAN: copy ")]
    assert len(lines) == len(SKILLS)
    assert all(line.endswith(name) for line, name in zip(lines, SKILLS)), lines


@needs_ps
def test_ps1_skill_only_copy_skips_the_companions(tmp_path):
    skill = copied_skill(tmp_path)
    fake_git(tmp_path / "fakes", tmp_path / "git.log", 0)
    env = with_fakes(home(tmp_path / "h"), tmp_path / "fakes")
    script = skill / "scripts" / "install.ps1"
    proc = run_rc(ps("-DryRun", "-Agents", "claude", script=script), env)
    assert proc.returncode == 0, proc.stderr
    lines = skill_lines(proc.stdout)
    assert len(lines) == 3 and lines[0].startswith("PLAN: copy ") and lines[0].endswith("tutor-any-lecture")
    assert lines[1:] == SKIPPED
    # Once for each companion, however many agents there are.
    proc = run_rc(ps("-DryRun", "-Agents", "claude,codex", script=script), env)
    assert skill_lines(proc.stdout)[2:] == SKIPPED


@needs_ps
def test_ps1_never_copies_another_skill_as_ours(tmp_path):
    skill = skill_with_a_foreign_companion(tmp_path)
    fake_git(tmp_path / "fakes", tmp_path / "git.log", 0)
    env = with_fakes(home(tmp_path / "h"), tmp_path / "fakes")
    proc = run_rc(ps("-DryRun", "-Agents", "codex", script=skill / "scripts" / "install.ps1"), env)
    assert proc.returncode == 0, proc.stderr
    lines = skill_lines(proc.stdout)
    assert len(lines) == 3
    assert lines[0].startswith("PLAN: copy ") and lines[0].endswith(SKILLS[0])
    assert lines[1] == SKIPPED[0]
    assert lines[2].startswith("PLAN: copy ") and lines[2].endswith(SKILLS[2])


@needs_ps
def test_ps_command_line_takes_doubled_curly_quotes(tmp_path):
    """The agent notes' form of a file name with a curly apostrophe, which PowerShell reads as a single quote."""
    command = (
        "[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false); "
        "[Console]::Out.WriteLine('Bayes’’ rule.pdf')"
    )
    proc = run_rc([PS, "-NoProfile", "-Command", command], home(tmp_path))
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.splitlines() == ["Bayes’ rule.pdf"]


@needs_ps
def test_ps1_never_replaces_another_skill(tmp_path):
    skills = one_foreign_skill(tmp_path)
    before = content(skills)
    proc = run_rc(ps("-DryRun", "-Agents", "claude"), home(tmp_path))
    assert proc.returncode == 0, proc.stderr
    lines = skill_lines(proc.stdout)
    assert len(lines) == 3
    assert lines[0].startswith("PLAN: copy ") and lines[0].endswith(SKILLS[0])
    assert lines[1].startswith(f"PLAN: skip {SKILLS[1]} (another skill stands at ")
    assert lines[1].endswith(SKILLS[1] + ")")
    assert lines[2].startswith("PLAN: copy ") and lines[2].endswith(SKILLS[2])
    assert content(skills) == before


PS_COPY_FUNCTIONS = [
    "Exit-Installer", "Say", "Fail", "Get-PhysicalPath", "Get-SkillSource", "Test-SameFolder", "Test-MayReplace",
    "Copy-Skill", "Copy-Skills",
]


@needs_ps
@pytest.mark.skipif(sys.platform != "win32", reason="the real copy uses Windows paths")
def test_ps1_real_copy_replaces_only_our_own_skills(tmp_path):
    home_dir = tmp_path / "课程 资料"
    filled, kept = two_agents_with_skills(home_dir)
    before = [content(t) if t.is_dir() else t.read_bytes() for t in kept]
    source, profile = (str(p).replace("'", "''") for p in (ROOT / "skills" / SKILLS[0], home_dir))
    driver = tmp_path / "driver.ps1"
    driver.write_text(
        "\ufeff"
        "$ErrorActionPreference = 'Stop'\n"
        "[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)\n"
        "$script:SavedOut = $null\n$script:SavedOutputEncoding = $null\n$CliOnly = $false\n"
        f"$SkillSrc = '{source}'\n$HomeDir = '{profile}'\n$AgentNames = @('claude', 'codex')\n"
        + shell_functions("install.ps1", r"^function %s\b.*?^\}$", PS_COPY_FUNCTIONS)
        + "Copy-Skills 'run'\n",
        encoding="utf-8",
        newline="\n",
    )
    proc = run_rc(ps(script=driver), home(home_dir))
    assert proc.returncode == 0, proc.stderr
    assert sorted(proc.stdout.splitlines()) == sorted(
        [f"Copied {t.name} to {t}" for t in filled] + [left_alone(t) for t in kept]
    )
    assert [content(t) if t.is_dir() else t.read_bytes() for t in kept] == before
    for target in filled:
        assert content(target) == content(ROOT / "skills" / target.name)


@needs_ps
def test_ps1_missing_git_for_git_source_exits_3(tmp_path):
    script = tmp_path / "install.ps1"
    shutil.copy(ROOT / CANON / "install.ps1", script)
    env = home(tmp_path)
    empty = tmp_path / "empty"
    empty.mkdir()
    env["PATH"] = str(empty)
    proc = run_rc(ps("-DryRun", script=script), env)
    assert proc.returncode == 3
    assert "needs git" in proc.stderr and "-From" in proc.stderr


@needs_ps
@pytest.mark.parametrize("version", list(VERSION_CASES), ids=lambda v: v or "no-VERSION")
def test_ps1_skill_copy_source_follows_version(tmp_path, version):
    skill = copied_skill(tmp_path)
    write_version(skill, version)
    log = tmp_path / "git.log"
    fake_git(tmp_path / "fakes", log, 0)
    env = with_fakes(home(tmp_path / "h"), tmp_path / "fakes")
    proc = run_rc(ps("-DryRun", script=skill / "scripts" / "install.ps1"), env)
    assert_source_follows_version(proc, version, log)


@needs_ps
def test_ps1_missing_tag_ends_in_one_line(tmp_path):
    skill = copied_skill(tmp_path)
    write_version(skill, "2.0.0-rc.1")
    fake_git(tmp_path / "fakes", tmp_path / "git.log", 2)
    env = with_fakes(home(tmp_path / "h"), tmp_path / "fakes")
    proc = run_rc(ps("-DryRun", script=skill / "scripts" / "install.ps1"), env)
    assert proc.returncode == 3
    lines = proc.stderr.strip().splitlines()
    assert len(lines) == 1
    assert "v2.0.0-rc.1" in lines[0] and "-From" in lines[0]
    assert "PLAN:" not in proc.stdout


@needs_ps
def test_ps1_puts_back_what_it_changed(tmp_path):
    skill = copied_skill(tmp_path)
    write_version(skill, "2.0.0")
    fake_git(tmp_path / "fakes", tmp_path / "git.log", 0)
    env = with_fakes(home(tmp_path / "h"), tmp_path / "fakes")
    script = str(skill / "scripts" / "install.ps1").replace("'", "''")
    driver = tmp_path / "driver.ps1"
    driver.write_text(
        "\ufeff"
        "$env:GIT_TERMINAL_PROMPT = '1'\n"
        "Remove-Item -LiteralPath Env:GCM_INTERACTIVE -ErrorAction SilentlyContinue\n"
        "$before = [Console]::OutputEncoding.CodePage\n"
        f"& '{script}' -DryRun\n"
        "$same = ($before -eq [Console]::OutputEncoding.CodePage)\n"
        "[Console]::Out.WriteLine('[' + $env:GIT_TERMINAL_PROMPT + '][' + $env:GCM_INTERACTIVE + '][' + $same + ']')\n",
        encoding="utf-8",
        newline="\n",
    )
    proc = run_rc(ps(script=driver), env)
    assert proc.stdout.splitlines()[-1] == "[1][][True]", proc.stderr


@needs_ps
@pytest.mark.parametrize("pyproject, is_checkout", PYPROJECTS)
def test_ps1_checkout_must_name_this_project(tmp_path, pyproject, is_checkout):
    skill = copied_skill(tmp_path)
    write_version(skill, "2.0.0-dev.0")
    checkout = skill.parents[1]
    (checkout / "pyproject.toml").write_bytes(pyproject)
    fake_git(tmp_path / "fakes", tmp_path / "git.log", 0)
    env = with_fakes(home(tmp_path / "h"), tmp_path / "fakes")
    proc = run_rc(ps("-DryRun", script=skill / "scripts" / "install.ps1"), env)
    assert proc.returncode == 0, proc.stderr
    if is_checkout:
        assert f'"{checkout}"' in proc.stdout
        assert GIT_SOURCE not in proc.stdout
    else:
        assert f'"{GIT_SOURCE}"' in proc.stdout


def canonical_ps(*args):
    """The repository's own install.ps1: the checkout is the source, so no git is needed."""
    return ps(*args, script=ROOT / CANON / "install.ps1")


@needs_ps
@pytest.mark.parametrize("method", ["uv", "venv"])
def test_ps1_reinstall_always_rebuilds(tmp_path, method):
    env = home(tmp_path / "h")
    fakes = tmp_path / "fakes"
    fake_tool(fakes, "uv" if method == "uv" else "python", *exits(0))
    env["PATH"] = str(fakes)
    proc = run_rc(canonical_ps("-DryRun"), env)
    assert proc.returncode == 0, proc.stderr
    if method == "uv":
        assert 'PLAN: uv tool install --force --reinstall "' in proc.stdout
    else:
        assert '-m pip install --upgrade --force-reinstall "' in proc.stdout


@needs_ps
def test_ps1_names_the_store_alias(tmp_path):
    env = home(tmp_path / "h")
    alias_dir = tmp_path / "Microsoft" / "WindowsApps"
    fake_tool(alias_dir, "python", *exits(9009))
    env["PATH"] = str(alias_dir)
    proc = run_rc(canonical_ps("-DryRun"), env)
    assert proc.returncode == 3
    last = proc.stderr.strip().splitlines()[-1]
    assert last.startswith("Note: the 'python' on PATH")
    assert "Microsoft Store alias" in last


@needs_ps
@pytest.mark.parametrize("method", ["venv", "uv"])
def test_ps1_plan_ends_with_the_selftest_command(tmp_path, method):
    home_dir = tmp_path.joinpath(*ODD_HOME)
    home_dir.mkdir(parents=True)
    env = home(home_dir)
    fakes = tmp_path / "fakes"
    fake_tool(fakes, "python" if method == "venv" else "uv", *exits(0))
    env["PATH"] = str(fakes)
    proc = run_rc(canonical_ps("-DryRun"), env)
    assert proc.returncode == 0, proc.stderr
    prefix = "PLAN: print the selftest command: "
    last = proc.stdout.splitlines()[-1]
    if method == "uv":
        assert last == prefix + "& '<uv tool bin folder>\\tutor-any-lecture.exe' selftest"
        return
    local = env.get("LOCALAPPDATA") or str(home_dir) + "\\AppData\\Local"
    cli = local + "\\tutor-any-lecture\\venv\\Scripts\\tutor-any-lecture.exe"
    assert last == prefix + "& '" + cli.replace("'", "''") + "' selftest"


@needs_ps
def test_ps1_plan_asks_doctor_about_this_skill(tmp_path):
    proc = run_rc(ps("-DryRun"), home(tmp_path))
    assert proc.returncode == 0, proc.stderr
    skill = ROOT / "skills" / "tutor-any-lecture"
    assert f'PLAN: run tutor-any-lecture doctor --json --skill "{skill}"' in proc.stdout.splitlines()


# ---- which Python ----------------------------------------------------------------

# What stands behind a fake Python: the real one, which says that it is another version. It writes
# down every call that is no `-c`, and `-m venv` leaves a Python of its own version in the folder.
# FAKE_FAILS names the module, venv or pip, that fails after that.
FAKE_PYTHON = r"""
import json, os, shlex, shutil, subprocess, sys

path, version, log, *argv = sys.argv[1:]
if argv[0] == "-c":
    sys.version_info = tuple(int(part) for part in version.split(".")) + (0, "final", 0)
    sys.executable = path
    exec(argv[1])
else:
    with open(log, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps([os.path.basename(path), *argv]) + "\n")
    if argv[:2] == ["-m", "venv"]:
        if "--clear" in argv:
            shutil.rmtree(argv[-1], ignore_errors=True)
        if sys.platform == "win32":
            # install.ps1 goes on with Scripts\python.exe: a real one, whose pip writes its call down.
            subprocess.run([sys.executable, "-m", "venv", "--without-pip", argv[-1]], check=True)
            pip = os.path.join(argv[-1], "Lib", "site-packages", "pip")
            os.makedirs(pip, exist_ok=True)
            open(os.path.join(pip, "__init__.py"), "w", encoding="utf-8").close()
            with open(os.path.join(pip, "__main__.py"), "w", encoding="utf-8", newline="\n") as f:
                f.write(
                    "import json, os, sys\n"
                    f"with open({log!r}, 'a', encoding='utf-8', newline='\\n') as f:\n"
                    "    f.write(json.dumps(['python.exe', '-m', 'pip', *sys.argv[1:]]) + '\\n')\n"
                    "sys.exit(os.environ.get('FAKE_FAILS') == 'pip')\n"
                )
            sys.exit(os.environ.get("FAKE_FAILS") == "venv")
        folder = os.path.join(argv[-1], "bin")
        os.makedirs(folder, exist_ok=True)
        for name in ("python", "tutor-any-lecture"):
            with open(path, encoding="utf-8") as f, open(os.path.join(folder, name), "w", encoding="utf-8") as g:
                g.write(f.read().replace(shlex.quote(path), shlex.quote(os.path.join(folder, name))))
            os.chmod(os.path.join(folder, name), 0o755)
    sys.exit(argv[1] == os.environ.get("FAKE_FAILS"))
"""


def fake_python(folder, name, version, log):
    """A Python of ``version`` (``3.13``) under ``name``, its calls written to ``log``."""
    helper = log.parent / "fake_python.py"
    helper.write_text(FAKE_PYTHON, encoding="utf-8", newline="\n")
    path = folder / (f"{name}.cmd" if sys.platform == "win32" else name)
    words = [str(w) for w in (sys.executable, helper, path, version, log)]
    return fake_tool(
        folder,
        name,
        "exec " + " ".join(map(shlex.quote, words)) + ' "$@"',
        " ".join(f'"{w}"' for w in words) + " %*",
    )


def calls(log):
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


def only_fakes(tmp_path, *tools, home_dir="h"):
    """An environment whose PATH holds tmp_path/fakes and the named real tools, and no Python and no uv."""
    env = home(tmp_path / home_dir)
    (tmp_path / home_dir).mkdir(exist_ok=True)
    env.pop("UV_PYTHON", None)
    env["PATH"] = str(tmp_path / "fakes") + os.pathsep + str(tool_dir(tmp_path, *tools))
    return env


def uv_asked(tmp_path):
    """The first three words of every call of the fake uv."""
    log = tmp_path / "uv-asked.log"
    return [line.strip() for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


def fake_uv(tmp_path, log, tools="h/uv tools", code=0):
    """A uv that writes the arguments of `tool install` down (one on a line; on Windows all on one,
    as cmd passes them on) and then exits ``code``. `tool dir` names the folder ``tools`` of the
    test, or fails when that is None, and `tool dir --bin` a folder with an empty command."""
    bin_dir, asked, answer = tmp_path / "uv bin", tmp_path / "uv-asked.log", tmp_path / "uv-tool-dir.txt"
    fake_tool(bin_dir, "tutor-any-lecture", *exits(0))
    if tools is None:
        sh_dir, cmd_dir = "echo 'error: no folder' >&2; exit 1", "echo error: no folder>&2\r\nexit /b 1"
    else:
        # From a file, so that cmd's code page has no say in the characters of the path.
        answer.write_text(f"{tmp_path / tools}\n", encoding="utf-8", newline="\n")
        sh_dir, cmd_dir = f"printf '%s\\n' {shlex.quote(str(tmp_path / tools))}", f'type "{answer}"\r\nexit /b 0'
    fake_tool(
        tmp_path / "fakes",
        "uv",
        f"echo \"$1 $2 $3\" >>'{asked}'\n"
        'case "$2 $3" in\n'
        f"'dir --bin') echo '{bin_dir}' ;;\n"
        f"'dir ') {sh_dir} ;;\n"
        f"*) printf '%s\\n' \"$@\" >'{log}'; exit {code} ;;\n"
        "esac",
        f'>>"{asked}" echo %1 %2 %3\r\n'
        'if not "%~2"=="dir" goto install\r\n'
        'if "%~3"=="--bin" goto bin\r\n'
        f"{cmd_dir}\r\n"
        f":bin\r\necho {bin_dir}\r\nexit /b 0\r\n"
        f':install\r\n>>"{log}" echo %*\r\nexit /b {code}',
    )


def fake_computer(tmp_path, system, machine="", macos=""):
    """uname and sw_vers of another computer; an empty answer is a command that fails."""
    folder = tmp_path / "fakes"
    answers = f"-s) answer='{system}' ;; -m) answer='{machine}' ;; *) answer='' ;;"
    fake_tool(folder, "uname", f'case "$1" in {answers} esac\n[ -n "$answer" ] && echo "$answer"', "exit /b 1")
    fake_tool(folder, "sw_vers", f"[ -n '{macos}' ] && echo '{macos}'", "exit /b 1")


def uv_plan(out):
    (line,) = [ln for ln in out.splitlines() if ln.startswith("PLAN: uv tool install ")]
    return line


COMPUTERS = {
    "linux": (("Linux", "x86_64"), ">=3.11, <3.15"),
    "apple-silicon-26": (("Darwin", "arm64", "26.1"), None),
    "apple-silicon-14": (("Darwin", "arm64", "14.0"), None),
    "apple-silicon-13": (("Darwin", "arm64", "13.7"), ">=3.11, <3.14"),
    "intel": (("Darwin", "x86_64", "26.1"), ">=3.11, <3.14"),
    "sw_vers-fails": (("Darwin", "arm64", ""), ">=3.11, <3.14"),
    "uname-m-fails": (("Darwin", "", "26.1"), ">=3.11, <3.14"),
    "uname-fails": (("",), ">=3.11, <3.14"),
}


def sh_uv_install(tmp_path, *args, **variables):
    """The plan line of a dry run and the arguments that uv gets in the real run, with a fake uv."""
    log = tmp_path / "uv.log"
    fake_uv(tmp_path, log)
    env = {**only_fakes(tmp_path, "dirname", "mkdir"), **variables}
    plan = run_rc([*canonical_sh(), *args], env)
    assert plan.returncode == 0, plan.stderr
    assert not log.exists() and snapshot(tmp_path / "h") == []
    real = run_rc([a for a in canonical_sh() if a != "--dry-run"] + ["--yes", "--cli-only", *args], env)
    assert real.returncode == 0, real.stderr
    return uv_plan(plan.stdout), log.read_text(encoding="utf-8").splitlines()


@needs_bash
@pytest.mark.parametrize("computer", COMPUTERS)
def test_sh_with_asr_chooses_a_python(tmp_path, computer):
    facts, range_ = COMPUTERS[computer]
    fake_computer(tmp_path, *facts)
    plan, args = sh_uv_install(tmp_path, "--with-asr")
    spec = "tutor-any-lecture[asr] @ file://" + quote(str(ROOT.resolve()))
    chosen = [] if range_ is None else ["--python", range_]
    assert args == ["tool", "install", "--force", "--reinstall", *chosen, spec]
    shown = "" if range_ is None else f'--python "{range_}" '
    assert plan == f'PLAN: uv tool install --force --reinstall {shown}"{spec}"'


@needs_bash
def test_sh_uv_python_wins(tmp_path):
    fake_computer(tmp_path, "Linux", "x86_64")
    plan, args = sh_uv_install(tmp_path, "--with-asr", UV_PYTHON="3.12")
    assert "[asr]" in plan and "--python" not in plan and "--python" not in args


@needs_bash
def test_sh_an_empty_uv_python_chooses_nothing(tmp_path):
    fake_computer(tmp_path, "Linux", "x86_64")
    plan, args = sh_uv_install(tmp_path, "--with-asr", UV_PYTHON="")
    assert '--python ">=3.11, <3.15"' in plan and args[4:6] == ["--python", ">=3.11, <3.15"]


@needs_bash
def test_sh_without_asr_uv_chooses(tmp_path):
    fake_computer(tmp_path, "Linux", "x86_64")
    plan, args = sh_uv_install(tmp_path)
    assert plan == f'PLAN: uv tool install --force --reinstall "{ROOT.resolve()}"'
    assert args == ["tool", "install", "--force", "--reinstall", str(ROOT.resolve())]


SH_ORDER = ["python3.13", "python3.12", "python3.14", "python3.11", "python3", "python"]


def sh_venv_install(tmp_path, env, *args):
    """The venv plan line of a dry run, and the calls of `-m venv` in the real run after it."""
    log = tmp_path / "python.log"
    before = content(tmp_path / "h")
    plan = run_rc([*canonical_sh(), *args], env)
    assert plan.returncode == 0, plan.stderr
    assert plan.stderr == "" and calls(log) == [] and content(tmp_path / "h") == before
    (line,) = [ln for ln in plan.stdout.splitlines() if ln.startswith("PLAN: python -m venv ")]
    real = run_rc([a for a in canonical_sh() if a != "--dry-run"] + ["--yes", "--cli-only", *args], env)
    assert real.returncode == 0, real.stderr
    return line, [c for c in calls(log) if c[1:3] == ["-m", "venv"]]


@needs_bash
@pytest.mark.parametrize("asr", [[], ["--with-asr"]], ids=["plain", "with-asr"])
def test_sh_order_of_pythons(tmp_path, asr):
    fakes, log = tmp_path / "fakes", tmp_path / "python.log"
    fake_computer(tmp_path, "Linux", "x86_64")
    env = only_fakes(tmp_path, "dirname", "mkdir")
    # Pythons that all are too old: each is asked, in this order.
    asked = tmp_path / "asked.log"
    for name in sorted(SH_ORDER):
        fake_tool(fakes, name, f"echo {name} >>'{asked}'\nexit 1", "exit /b 1")
    assert run_rc([*canonical_sh(), *asr], env).returncode == 3
    assert asked.read_text(encoding="utf-8").split() == SH_ORDER
    for name in SH_ORDER:
        (fakes / name).unlink()
    for name, version in {"python3": "3.15", "python3.12": "3.12", "python3.13": "3.13"}.items():
        fake_python(fakes, name, version, log)
    venv = tmp_path / "h" / ".tutor-any-lecture" / "venv"
    line, made = sh_venv_install(tmp_path, env, *asr)
    assert line == f"PLAN: python -m venv {venv}"
    assert made == [["python3.13", "-m", "venv", str(venv)]]


def asr_refusal(script, path):
    return (
        f"{script}: speech recognition has no packages for Python 3.15 on this computer yet, and {path} is the only "
        "Python found; install uv (https://docs.astral.sh/uv/getting-started/installation/), which brings a Python "
        "that fits, or install Python 3.13, then run this installer again"
    )


@needs_bash
def test_sh_asr_refuses_a_python_that_is_too_new(tmp_path):
    fake_computer(tmp_path, "Linux", "x86_64")
    env = only_fakes(tmp_path, "dirname", "mkdir")
    log = tmp_path / "python.log"
    newest = fake_python(tmp_path / "fakes", "python3", "3.15", log)
    fake_python(tmp_path / "fakes", "python", "3.15", log)
    for args in (canonical_sh(), [a for a in canonical_sh() if a != "--dry-run"] + ["--yes"]):
        proc = run_rc([*args, "--with-asr"], env)
        assert proc.returncode == 3
        assert proc.stderr.splitlines() == [asr_refusal("install.sh", newest)]
        assert proc.stdout == "" and calls(log) == [] and snapshot(tmp_path / "h") == []
    # Without speech recognition the same Python is taken.
    line, made = sh_venv_install(tmp_path, env)
    assert "--clear" not in line and [c[0] for c in made] == ["python3"]


@needs_bash
def test_sh_asr_passes_over_a_python_that_is_too_new(tmp_path):
    # An Intel Mac: 3.14 is too new there, and 3.11 behind it in the order is not.
    fake_computer(tmp_path, "Darwin", "x86_64", "26.1")
    env = only_fakes(tmp_path, "dirname", "mkdir")
    for minor in ("14", "11"):
        fake_python(tmp_path / "fakes", f"python3.{minor}", f"3.{minor}", tmp_path / "python.log")
    _, made = sh_venv_install(tmp_path, env, "--with-asr")
    assert [c[0] for c in made] == ["python3.11"]


@needs_bash
@pytest.mark.parametrize("old, clear", [("3.12", True), ("3.13", False), (None, True), ("gone", True)])
def test_sh_an_environment_on_another_python_is_made_anew(tmp_path, old, clear):
    fake_computer(tmp_path, "Linux", "x86_64")
    env = only_fakes(tmp_path, "dirname", "mkdir")
    log = tmp_path / "python.log"
    fake_python(tmp_path / "fakes", "python3.13", "3.13", log)
    venv = tmp_path / "h" / ".tutor-any-lecture" / "venv"
    if old is None:
        fake_tool(venv / "bin", "python", *exits(1))
    elif old == "gone":  # what Homebrew leaves behind: a link to a Python that it removed
        (venv / "bin").mkdir(parents=True)
        (venv / "bin" / "python").symlink_to(tmp_path / "no" / "python3.12")
    else:
        fake_python(venv / "bin", "python", old, log)
    line, made = sh_venv_install(tmp_path, env)
    flag = ["--clear"] if clear else []
    assert line == " ".join(["PLAN: python -m venv", *flag, str(venv)])
    assert made == [["python3.13", "-m", "venv", *flag, str(venv)]]


# ---- an update keeps speech recognition, install.sh ----------------------------------

# Where the earlier install is, and how the update installs.
UPDATES = [("uv", "uv"), ("own", "uv"), ("own", "python")]
UPDATE_IDS = ["uv-to-uv", "own-to-uv", "own-to-python"]
SH_ASR_KEPT = "PLAN: --with-asr on (speech recognition is installed already, and stays)"
SH_ASR_ON = "PLAN: --with-asr on (speech recognition is installed)"
SH_ASR_OFF = "PLAN: --with-asr off (no speech recognition; add it for audio or video without captions)"


def sh_earlier(tmp_path, where, *packages, home_dir="h"):
    """An earlier install with these packages, in the folder of the fake uv or in the tool's own
    environment. It holds no Python."""
    folder = tmp_path / home_dir / ("uv tools/tutor-any-lecture" if where == "uv" else ".tutor-any-lecture/venv")
    for package in ("tutor_any_lecture", *packages):
        put(folder / "lib" / "python3.12" / "site-packages" / package / "__init__.py", b"")
    return folder


def sh_update(tmp_path, now, *args, home_dir="h"):
    """The lines of a dry run and of the real run after it, and what the fake uv or pip gets there.
    On this computer 3.15 is too new for speech recognition, and `python3` is one."""
    fake_computer(tmp_path, "Linux", "x86_64")
    env = only_fakes(tmp_path, "dirname", "mkdir", home_dir=home_dir)
    uv_log, log = tmp_path / "uv.log", tmp_path / "python.log"
    if now == "uv":
        fake_uv(tmp_path, uv_log, tools=f"{home_dir}/uv tools")
    else:
        fake_python(tmp_path / "fakes", "python3", "3.15", log)
        fake_python(tmp_path / "fakes", "python", "3.13", log)
    before = snapshot(tmp_path / home_dir)
    plan = run_rc([*canonical_sh(), *args], env)
    assert plan.returncode == 0 and plan.stderr == "", plan.stderr
    # The dry run changes nothing, and asks uv for its folder at the most.
    assert snapshot(tmp_path / home_dir) == before and not uv_log.exists() and calls(log) == []
    assert set(uv_asked(tmp_path)) <= {"tool dir"}
    real = run_rc([a for a in canonical_sh() if a != "--dry-run"] + ["--yes", "--cli-only", *args], env)
    assert real.returncode == 0, real.stderr
    if now == "uv":
        got = uv_log.read_text(encoding="utf-8").splitlines()
    else:
        (made,) = [c for c in calls(log) if c[1:3] == ["-m", "venv"]]
        (pip,) = [c for c in calls(log) if c[1:3] == ["-m", "pip"]]
        got = [made[0], *pip[3:]]
    return plan.stdout.splitlines(), real.stdout.splitlines(), got


def sh_asr_spec():
    return "tutor-any-lecture[asr] @ file://" + quote(str(ROOT.resolve()))


def assert_sh_keeps_asr(plan, real, got, now, venv):
    spec = sh_asr_spec()
    assert plan[0] == SH_ASR_KEPT and real[0] == ASR_STAYS and real.count(ASR_STAYS) == 1
    assert not any(line.startswith("PLAN: ") for line in real)
    if now == "uv":
        assert f'PLAN: uv tool install --force --reinstall --python ">=3.11, <3.15" "{spec}"' in plan
        assert got == ["tool", "install", "--force", "--reinstall", "--python", ">=3.11, <3.15", spec]
    else:
        assert f"PLAN: python -m venv --clear {venv}" in plan
        assert f'PLAN: {venv}/bin/python -m pip install --upgrade --force-reinstall "{spec}"' in plan
        # Not python3, which comes first and is too new.
        assert got == ["python", "install", "--upgrade", "--force-reinstall", spec]


@needs_bash
@pytest.mark.parametrize("package", ["mlx_whisper", "faster_whisper"])
@pytest.mark.parametrize("where, now", UPDATES, ids=UPDATE_IDS)
def test_sh_an_update_keeps_speech_recognition(tmp_path, where, now, package):
    folder = sh_earlier(tmp_path, where, package)
    assert_sh_keeps_asr(*sh_update(tmp_path, now), now, folder)


@needs_bash
@pytest.mark.parametrize("where, now", UPDATES, ids=UPDATE_IDS)
def test_sh_an_update_adds_no_speech_recognition(tmp_path, where, now):
    folder = sh_earlier(tmp_path, where)
    plan, real, got = sh_update(tmp_path, now)
    assert plan[0] == SH_ASR_OFF and ASR_STAYS not in real
    if now == "uv":
        assert f'PLAN: uv tool install --force --reinstall "{ROOT.resolve()}"' in plan
        assert got == ["tool", "install", "--force", "--reinstall", str(ROOT.resolve())]
    else:
        assert f'PLAN: {folder}/bin/python -m pip install --upgrade --force-reinstall "{ROOT.resolve()}"' in plan
        assert got == ["python3", "install", "--upgrade", "--force-reinstall", str(ROOT.resolve())]


@needs_bash
def test_sh_an_environment_whose_python_is_gone_keeps_speech_recognition(tmp_path):
    venv = sh_earlier(tmp_path, "own", "faster_whisper")
    (venv / "bin").mkdir()
    (venv / "bin" / "python").symlink_to(tmp_path / "no" / "python3.12")
    assert_sh_keeps_asr(*sh_update(tmp_path, "python"), "python", venv)


@needs_bash
@pytest.mark.parametrize("where, now", UPDATES, ids=UPDATE_IDS)
def test_sh_an_update_in_a_home_with_brackets(tmp_path, where, now):
    folder = sh_earlier(tmp_path, where, "faster_whisper", home_dir="a [b] 学 习")
    assert_sh_keeps_asr(*sh_update(tmp_path, now, home_dir="a [b] 学 习"), now, folder)


@needs_bash
@pytest.mark.parametrize("tools", [None, "no such folder"], ids=["exits-1", "missing-folder"])
def test_sh_uv_that_names_no_folder(tmp_path, tools):
    fake_uv(tmp_path, tmp_path / "uv.log", tools=tools)
    proc = run_rc(canonical_sh(), only_fakes(tmp_path, "dirname", "uname"))
    assert proc.returncode == 0 and proc.stderr == "", proc.stderr
    assert proc.stdout.splitlines()[0] == SH_ASR_OFF
    assert uv_plan(proc.stdout) == f'PLAN: uv tool install --force --reinstall "{ROOT.resolve()}"'
    assert uv_asked(tmp_path) == ["tool dir"]


@needs_bash
@pytest.mark.parametrize("where, now", UPDATES, ids=UPDATE_IDS)
def test_sh_with_asr_says_nothing_new_in_an_update(tmp_path, where, now):
    sh_earlier(tmp_path, where, "faster_whisper")
    plan, real, got = sh_update(tmp_path, now, "--with-asr")
    assert [line for line in plan if "speech recognition" in line.lower()] == [SH_ASR_ON]
    assert ASR_STAYS not in real and got[-1] == sh_asr_spec()


@needs_bash
def test_sh_speech_recognition_stays_is_the_first_line(tmp_path):
    # Before the line about the default branch, which a skill copy of a development version prints.
    skill = copied_skill(tmp_path)
    write_version(skill, "2.0.0-dev.0")
    sh_earlier(tmp_path, "uv", "faster_whisper")
    fake_git(tmp_path / "fakes", tmp_path / "git.log", 0)
    fake_uv(tmp_path, tmp_path / "uv.log")
    script = str(skill / "scripts" / "install.sh")
    env = only_fakes(tmp_path, "dirname", "mkdir", "uname")
    proc = run_rc([shutil.which("bash"), script, "--yes", "--cli-only"], env)
    assert proc.returncode == 0, proc.stderr
    first, second = proc.stdout.splitlines()[:2]
    assert first == ASR_STAYS and second.startswith("Installing from the default branch: ")


@needs_bash
def test_sh_an_install_in_uvs_folder_is_not_seen_without_uv(tmp_path):
    # A decision: without uv on PATH nobody says where its folder is, so nothing is found.
    sh_earlier(tmp_path, "uv", "faster_whisper")
    plan, real, got = sh_update(tmp_path, "python")
    assert plan[0] == SH_ASR_OFF and ASR_STAYS not in real
    assert got == ["python3", "install", "--upgrade", "--force-reinstall", str(ROOT.resolve())]


@needs_bash
@pytest.mark.parametrize("fails", ["uv", "venv", "pip"])
@pytest.mark.parametrize(
    "earlier, args", [(True, []), (False, ["--with-asr"]), (False, [])], ids=["stays", "asked", "off"]
)
def test_sh_a_failed_install_names_the_option(tmp_path, fails, earlier, args):
    if earlier:
        sh_earlier(tmp_path, "own", "faster_whisper")
    fake_computer(tmp_path, "Linux", "x86_64")
    if fails == "uv":
        fake_uv(tmp_path, tmp_path / "uv.log", code=1)
    else:
        fake_python(tmp_path / "fakes", "python3.13", "3.13", tmp_path / "python.log")
    env = {**only_fakes(tmp_path, "dirname", "mkdir"), "FAKE_FAILS": fails}
    proc = run_rc([a for a in canonical_sh() if a != "--dry-run"] + ["--yes", "--cli-only", *args], env)
    assert proc.returncode == 1
    error, *rest = proc.stderr.splitlines()
    assert error.startswith("install.sh: ")
    assert rest == ([SH_ASR_AGAIN] if earlier or args else [])
    if fails == "pip":
        # Why the line is there: the environment was emptied, so the next run finds nothing.
        assert run_rc(canonical_sh(), env).stdout.splitlines()[0] == SH_ASR_OFF


# ---- which Python, install.ps1 -----------------------------------------------------

PS_UV_FUNCTIONS = [
    "Exit-Installer", "Say", "Fail", "Invoke-Native", "Get-UvFolder", "Get-AsrTooNew", "Get-UvRange", "Install-Cli",
]


def ps_install_step(tmp_path, with_asr, uv=""):
    """A script that runs install.ps1's own install step with uv; ``uv`` is source that defines one."""
    driver = tmp_path / "driver.ps1"
    driver.write_text(
        "\ufeff"
        "$ErrorActionPreference = 'Stop'\n"
        "$script:SavedOut = $null\n$script:SavedOutputEncoding = $null\n$script:Cli = ''\n"
        f"$Method = 'uv'\n$InstallSpec = 'a spec'\n$WithAsr = ${'true' if with_asr else 'false'}\n"
        + shell_functions("install.ps1", r"^function %s\b.*?^\}$", PS_UV_FUNCTIONS)
        + uv
        + "Install-Cli 'run'\n",
        encoding="utf-8",
        newline="\n",
    )
    return driver


def ps_uv_install(tmp_path, *args, **variables):
    """The plan line of a dry run with a fake uv on PATH, and the arguments that install.ps1's own
    install step gives uv: there uv is a function of the driver, so it works on every system."""
    fake_tool(tmp_path / "fakes", "uv", *exits(0))
    env = home(tmp_path / "h")
    env.pop("UV_PYTHON", None)
    env.update(variables)
    env["PATH"] = str(tmp_path / "fakes")
    plan = run_rc(canonical_ps("-DryRun", *args), env)
    assert plan.returncode == 0, plan.stderr
    driver = ps_install_step(
        tmp_path,
        "-WithAsr" in args,
        "function uv {\n"
        "    $global:LASTEXITCODE = 0\n"
        "    if ($args[1] -eq 'dir') { return 'bin' }\n"
        "    foreach ($a in $args) { [Console]::Out.WriteLine([string]$a) }\n"
        "}\n",
    )
    real = run_rc(ps(script=driver), env)
    assert real.returncode == 0, real.stderr
    return uv_plan(plan.stdout), real.stdout.splitlines()


@needs_ps
def test_ps1_with_asr_chooses_a_python(tmp_path):
    plan, args = ps_uv_install(tmp_path, "-WithAsr")
    start = 'PLAN: uv tool install --force --reinstall --python ">=3.11, <3.15" "tutor-any-lecture[asr] @ file:///'
    assert plan.startswith(start)
    assert args == ["tool", "install", "--force", "--reinstall", "--python", ">=3.11, <3.15", "a spec"]


@needs_ps
def test_ps1_uv_python_wins(tmp_path):
    plan, args = ps_uv_install(tmp_path, "-WithAsr", UV_PYTHON="3.12")
    assert "[asr]" in plan and "--python" not in plan
    assert args == ["tool", "install", "--force", "--reinstall", "a spec"]


@needs_ps
def test_ps1_without_asr_uv_chooses(tmp_path):
    plan, args = ps_uv_install(tmp_path)
    assert "--python" not in plan
    assert args == ["tool", "install", "--force", "--reinstall", "a spec"]


@needs_ps
@pytest.mark.skipif(sys.platform != "win32", reason="cmd reads < and > in the arguments of a .cmd file")
def test_ps1_the_range_reaches_a_uv_cmd(tmp_path):
    log, work = tmp_path / "uv.log", tmp_path / "work"
    fake_uv(tmp_path, log)
    work.mkdir()
    proc = run_rc(ps(script=ps_install_step(tmp_path, True)), ps_env(tmp_path), cwd=work)
    assert proc.returncode == 0, proc.stderr
    (line,) = log.read_text(encoding="utf-8").splitlines()
    assert '--python ">=3.11, <3.15"' in line
    assert snapshot(work) == []


@needs_ps
@pytest.mark.parametrize("said, answer", [("", "[]"), ("one\\n two ", "[two]")], ids=["nothing", "two lines"])
def test_ps1_reads_what_a_python_says(tmp_path, said, answer):
    driver = tmp_path / "driver.ps1"
    ask = f"'[' + (Get-PythonAnswer '{sys.executable}' @() 'import sys; sys.stdout.write(''{said}'')') + ']'\n"
    source = shell_functions("install.ps1", r"^function %s\b.*?^\}$", ["Get-PythonAnswer"])
    driver.write_text("\ufeff" + source + ask, encoding="utf-8", newline="\n")
    proc = run_rc(ps(script=driver), ps_env(tmp_path))
    assert (proc.returncode, proc.stdout.strip(), proc.stderr) == (0, answer, "")


@needs_ps
@pytest.mark.parametrize("code, last", [(1, "failed (exit code 1)."), (0, "named no folder.")], ids=["fails", "empty"])
def test_ps1_uv_says_itself_why_it_names_no_bin_folder(tmp_path, code, last):
    fake_tool(
        tmp_path / "fakes",
        "uv",
        f"[ \"$2\" = dir ] || exit 0\necho 'error: from uv' >&2\nexit {code}",
        f'if not "%~2"=="dir" exit /b 0\r\necho error: from uv>&2\r\nexit /b {code}',
    )
    proc = run_rc(ps(script=ps_install_step(tmp_path, False)), ps_env(tmp_path))
    assert proc.returncode == 1
    assert "error: from uv" in proc.stderr
    assert proc.stderr.splitlines()[-1] == f"install.ps1: 'uv tool dir --bin' {last}"


def fake_py(tmp_path, *versions):
    """Windows' launcher `py` with these Pythons, the newest behind `py -3`; every call is logged
    as its first argument and the variable that lets Python's new launcher fetch one."""
    folder, asked = tmp_path / "fakes", tmp_path / "asked.log"
    sh = [f"echo \"$1 $PYTHON_MANAGER_AUTOMATIC_INSTALL\" >>'{asked}'", 'which="$1"; shift', 'case "$which" in']
    cmd = [f'>>"{asked}" echo %1 %PYTHON_MANAGER_AUTOMATIC_INSTALL%']
    newest = max(versions, key=lambda v: int(v.split(".")[1]), default=None)
    for flag, version in [*((f"-{v}", v) for v in versions), *([("-3", newest)] if newest else [])]:
        real = fake_python(tmp_path / "pythons", f"python{version}", version, tmp_path / "python.log")
        sh.append(f"{flag}) exec '{real}' \"$@\" ;;")
        # %* would still hold the first argument: the probe is `-c "code"`, the second and the third.
        cmd.append(f'if "%~1"=="{flag}" goto v{flag[1:].replace(".", "_")}')
    sh += ["esac", "exit 103"]
    cmd.append("exit /b 103")
    for flag, version in [*((f"-{v}", v) for v in versions), *([("-3", newest)] if newest else [])]:
        cmd += [f":v{flag[1:].replace('.', '_')}", f'call "{tmp_path / "pythons" / f"python{version}.cmd"}" %2 %3', "exit /b %ERRORLEVEL%"]
    fake_tool(folder, "py", "\n".join(sh), "\r\n".join(cmd))
    return asked


def flags_asked(asked):
    """The launcher's flags in the order of the calls, a flag that is asked twice in a row once."""
    flags = [line.split()[0] for line in asked.read_text(encoding="utf-8").splitlines()]
    return [flag for flag, _ in itertools.groupby(flags)]


def ps_env(tmp_path, home_dir="h"):
    env = home(tmp_path / home_dir)
    env.pop("UV_PYTHON", None)
    env["PATH"] = str(tmp_path / "fakes")
    return env


@needs_ps
@pytest.mark.parametrize("asr", [[], ["-WithAsr"]], ids=["plain", "with-asr"])
def test_ps1_order_of_pythons(tmp_path, asr):
    asked = fake_py(tmp_path)
    fake_tool(tmp_path / "fakes", "python", f"echo python >>'{asked}'\nexit 1", f'>>"{asked}" echo python\r\nexit /b 1')
    assert run_rc(canonical_ps("-DryRun", *asr), ps_env(tmp_path)).returncode == 3
    assert flags_asked(asked) == ["-3.13", "-3.12", "-3.14", "-3.11", "-3", "python"]
    asked.unlink()
    fake_py(tmp_path, "3.15", "3.12", "3.13")
    proc = run_rc(canonical_ps("-DryRun", *asr), ps_env(tmp_path))
    assert proc.returncode == 0, proc.stderr
    assert "PLAN: python -m venv " in proc.stdout
    assert flags_asked(asked) == ["-3.13"]


@needs_ps
def test_ps1_asr_refuses_a_python_that_is_too_new(tmp_path):
    fake_py(tmp_path, "3.15")
    env = ps_env(tmp_path)
    before = snapshot(tmp_path / "h") if (tmp_path / "h").exists() else []
    proc = run_rc(canonical_ps("-DryRun", "-WithAsr"), env)
    assert proc.returncode == 3
    newest = tmp_path / "pythons" / ("python3.15.cmd" if sys.platform == "win32" else "python3.15")
    assert proc.stderr.splitlines() == [asr_refusal("install.ps1", newest)]
    assert proc.stdout == "" and calls(tmp_path / "python.log") == []
    assert new_paths(tmp_path / "h", before) == []
    proc = run_rc(canonical_ps("-DryRun"), env)
    assert proc.returncode == 0, proc.stderr
    assert "PLAN: python -m venv " in proc.stdout


@needs_ps
@pytest.mark.parametrize("old", ["true", None], ids=["set", "unset"])
def test_ps1_probes_fetch_no_python(tmp_path, old):
    asked = fake_py(tmp_path)
    script = str(ROOT / CANON / "install.ps1").replace("'", "''")
    driver = tmp_path / "driver.ps1"
    driver.write_text(
        "\ufeff"
        f"& '{script}' -DryRun\n"
        "[Console]::Out.WriteLine('[' + $env:PYTHON_MANAGER_AUTOMATIC_INSTALL + '][' + "
        "(Test-Path -LiteralPath Env:PYTHON_MANAGER_AUTOMATIC_INSTALL) + '][' + $env:PYLAUNCHER_ALLOW_INSTALL + ']')\n",
        encoding="utf-8",
        newline="\n",
    )
    env = ps_env(tmp_path)
    env.pop("PYTHON_MANAGER_AUTOMATIC_INSTALL", None)
    env["PYLAUNCHER_ALLOW_INSTALL"] = "1"
    if old is not None:
        env["PYTHON_MANAGER_AUTOMATIC_INSTALL"] = old
    proc = run_rc(ps(script=driver), env)
    lines = [line.split() for line in asked.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 5 and {tuple(line[1:]) for line in lines} == {("false",)}
    assert proc.stdout.splitlines()[-1] == ("[true][True][1]" if old else "[][False][1]"), proc.stderr


@needs_ps
@pytest.mark.skipif(sys.platform != "win32", reason="the environment's path is a Windows path")
@pytest.mark.parametrize("python", [b"not a program", None], ids=["does-not-start", "gone"])
def test_ps1_a_broken_environment_is_made_anew(tmp_path, python):
    fake_py(tmp_path, "3.13")
    env = ps_env(tmp_path)
    venv = Path(env["LOCALAPPDATA"]) / "tutor-any-lecture" / "venv"
    (venv / "Scripts").mkdir(parents=True)
    if python is not None:
        (venv / "Scripts" / "python.exe").write_bytes(python)
    proc = run_rc(canonical_ps("-DryRun"), env)
    assert proc.returncode == 0, proc.stderr
    assert f"PLAN: python -m venv --clear {venv}" in proc.stdout.splitlines()


@needs_ps
@pytest.mark.skipif(sys.platform != "win32", reason="the environment's path is a Windows path")
def test_ps1_a_sound_environment_is_not_cleared(tmp_path):
    fake_py(tmp_path, f"{sys.version_info[0]}.{sys.version_info[1]}")
    env = ps_env(tmp_path)
    venv = Path(env["LOCALAPPDATA"]) / "tutor-any-lecture" / "venv"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(venv)], check=True)
    proc = run_rc(canonical_ps("-DryRun"), env)
    assert proc.returncode == 0, proc.stderr
    assert f"PLAN: python -m venv {venv}" in proc.stdout.splitlines()


# ---- an update keeps speech recognition, install.ps1 ---------------------------------

PS_ASR_KEPT = "PLAN: -WithAsr on (speech recognition is installed already, and stays)"
PS_ASR_ON = "PLAN: -WithAsr on (speech recognition is installed)"
PS_ASR_OFF = "PLAN: -WithAsr off (no speech recognition; add it for audio or video without captions)"


def ps_earlier(tmp_path, where, *packages, home_dir="h"):
    """As sh_earlier, with the folders of an environment on Windows."""
    env = home(tmp_path / home_dir)
    local = Path(env.get("LOCALAPPDATA") or tmp_path / home_dir / "AppData" / "Local")
    uv_folder = tmp_path / home_dir / "uv tools" / "tutor-any-lecture"
    folder = uv_folder if where == "uv" else local / "tutor-any-lecture" / "venv"
    for package in ("tutor_any_lecture", *packages):
        put(folder / "Lib" / "site-packages" / package / "__init__.py", b"")


def ps_plan(tmp_path, now, *args, home_dir="h"):
    """The lines of a dry run. `py` knows Python 3.15 alone, which is too new for speech recognition;
    `python`, the last one that is tried, is 3.13. The fake uv fails after it has written its call down."""
    if now == "uv":
        fake_uv(tmp_path, tmp_path / "uv.log", tools=f"{home_dir}/uv tools", code=1)
    else:
        fake_py(tmp_path, "3.15")
        fake_python(tmp_path / "fakes", "python", "3.13", tmp_path / "python.log")
    env = ps_env(tmp_path, home_dir)
    (tmp_path / home_dir).mkdir(exist_ok=True)
    before = snapshot(tmp_path / home_dir)
    proc = run_rc(canonical_ps("-DryRun", *args), env)
    assert proc.returncode == 0, proc.stderr
    assert new_paths(tmp_path / home_dir, before) == []
    assert not (tmp_path / "uv.log").exists() and calls(tmp_path / "python.log") == []
    assert set(uv_asked(tmp_path)) <= {"tool dir"}
    return proc.stdout.splitlines()


def assert_ps_plans_asr(plan, now, first):
    assert [line for line in plan if "speech recognition" in line] == [first] == plan[:1]
    if now == "uv":
        start = 'PLAN: uv tool install --force --reinstall --python ">=3.11, <3.15" "tutor-any-lecture[asr] @ file:///'
        assert uv_plan("\n".join(plan)).startswith(start)
    else:
        assert any(line.startswith("PLAN: python -m venv --clear ") for line in plan)
        assert any('-m pip install --upgrade --force-reinstall "tutor-any-lecture[asr] @ file:///' in ln for ln in plan)


@needs_ps
@pytest.mark.parametrize("package", ["mlx_whisper", "faster_whisper"])
@pytest.mark.parametrize("where, now", UPDATES, ids=UPDATE_IDS)
def test_ps1_an_update_keeps_speech_recognition(tmp_path, where, now, package):
    ps_earlier(tmp_path, where, package)
    assert_ps_plans_asr(ps_plan(tmp_path, now), now, PS_ASR_KEPT)
    if now == "python" and sys.platform != "win32":
        return  # the environment's Python stands behind a Windows path
    # The real run ends in exit 1: the fake uv fails, and the fake pip installs no command.
    proc = run_rc(canonical_ps("-Yes", "-CliOnly"), ps_env(tmp_path))
    assert proc.returncode == 1
    assert proc.stdout.splitlines()[0] == ASR_STAYS and "PLAN: " not in proc.stdout
    if now == "uv":
        got = (tmp_path / "uv.log").read_text(encoding="utf-8")
        assert ">=3.11, <3.15" in got and "tutor-any-lecture[asr] @ file:///" in got
    else:
        made, pip = calls(tmp_path / "python.log")
        # Not py -3, which comes first and is too new.
        assert made[:4] == ["python.cmd", "-m", "venv", "--clear"]
        assert pip[:-1] == ["python.exe", "-m", "pip", "install", "--upgrade", "--force-reinstall"]
        assert pip[-1].startswith("tutor-any-lecture[asr] @ file:///")


@needs_ps
@pytest.mark.parametrize("where, now", UPDATES, ids=UPDATE_IDS)
def test_ps1_an_update_adds_no_speech_recognition(tmp_path, where, now):
    ps_earlier(tmp_path, where)
    plan = ps_plan(tmp_path, now)
    assert plan[0] == PS_ASR_OFF
    assert not any("[asr]" in line or "--python" in line for line in plan)


@needs_ps
def test_ps1_an_environment_whose_python_is_gone_keeps_speech_recognition(tmp_path):
    ps_earlier(tmp_path, "own", "faster_whisper")  # it holds no Scripts folder
    assert_ps_plans_asr(ps_plan(tmp_path, "python"), "python", PS_ASR_KEPT)


@needs_ps
@pytest.mark.parametrize("where, now", UPDATES, ids=UPDATE_IDS)
def test_ps1_an_update_in_a_home_with_brackets(tmp_path, where, now):
    ps_earlier(tmp_path, where, "faster_whisper", home_dir="a [b] 学 习")
    assert_ps_plans_asr(ps_plan(tmp_path, now, home_dir="a [b] 学 习"), now, PS_ASR_KEPT)


@needs_ps
@pytest.mark.parametrize("tools", [None, "no such folder"], ids=["exits-1", "missing-folder"])
def test_ps1_uv_that_names_no_folder(tmp_path, tools):
    fake_uv(tmp_path, tmp_path / "uv.log", tools=tools)
    proc = run_rc(canonical_ps("-DryRun"), ps_env(tmp_path))
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.splitlines()[0] == PS_ASR_OFF
    assert "[asr]" not in uv_plan(proc.stdout) and "--python" not in uv_plan(proc.stdout)
    assert uv_asked(tmp_path) == ["tool dir"]


@needs_ps
@pytest.mark.parametrize("where, now", UPDATES, ids=UPDATE_IDS)
def test_ps1_with_asr_says_nothing_new_in_an_update(tmp_path, where, now):
    ps_earlier(tmp_path, where, "faster_whisper")
    assert_ps_plans_asr(ps_plan(tmp_path, now, "-WithAsr"), now, PS_ASR_ON)


@needs_ps
def test_ps1_an_install_in_uvs_folder_is_not_seen_without_uv(tmp_path):
    # A decision: without uv on PATH nobody says where its folder is, so nothing is found.
    ps_earlier(tmp_path, "uv", "faster_whisper")
    plan = ps_plan(tmp_path, "python")
    assert plan[0] == PS_ASR_OFF
    assert not any("[asr]" in line for line in plan)


@needs_ps
@pytest.mark.parametrize("fails", ["uv", "venv", "pip"])
@pytest.mark.parametrize(
    "earlier, args", [(True, []), (False, ["-WithAsr"]), (False, [])], ids=["stays", "asked", "off"]
)
def test_ps1_a_failed_install_names_the_option(tmp_path, fails, earlier, args):
    if fails == "pip" and sys.platform != "win32":
        pytest.skip("the environment's Python stands behind a Windows path")
    if earlier:
        ps_earlier(tmp_path, "own", "faster_whisper")
    if fails == "uv":
        fake_uv(tmp_path, tmp_path / "uv.log", code=1)
    else:
        fake_python(tmp_path / "fakes", "python", "3.13", tmp_path / "python.log")
    env = {**ps_env(tmp_path), "FAKE_FAILS": fails}
    proc = run_rc(canonical_ps("-Yes", "-CliOnly", *args), env)
    assert proc.returncode == 1
    error, *rest = proc.stderr.splitlines()
    assert error.startswith("install.ps1: ") and error.endswith(" failed (exit code 1).")
    assert rest == ([PS_ASR_AGAIN] if earlier or args else [])
    if fails == "pip":
        # Why the line is there: the environment was emptied, so the next run finds nothing.
        assert run_rc(canonical_ps("-DryRun"), env).stdout.splitlines()[0] == PS_ASR_OFF


# ---- packaging ------------------------------------------------------------------


def test_sdist_includes_only_public_files():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    section = re.search(r"^\[tool\.hatch\.build\.targets\.sdist\]\n(.*?)(?=^\[|\Z)", text, re.M | re.S)
    assert section, "no sdist target"
    include = re.search(r"^include\s*=\s*\[(.*?)\]", section.group(1), re.M | re.S)
    assert include, "no include list"
    entries = re.findall(r'"([^"]*)"', include.group(1))
    # Each entry is anchored at the repository root, so none matches at any depth.
    assert entries == [
        "/src",
        "/README.md",
        "/README.zh-CN.md",
        "/LICENSE",
        "/THIRD_PARTY_NOTICES.md",
        "/pyproject.toml",
    ]


def test_the_asr_extra_brings_socks_support_on_every_system():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    extra = re.search(r"^asr\s*=\s*\[\n(.*?)^\]", text, re.M | re.S)
    assert extra, "no extra asr"
    entries = re.findall(r'^\s*"([^"]*)"', extra.group(1), re.M)
    # The whole entry: a marker after it would leave a system out.
    assert [e for e in entries if e.startswith("socksio")] == ["socksio>=1.0"]


def ci_steps():
    import yaml

    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    return [step for job in workflow["jobs"].values() for step in job["steps"]]


def test_ci_runs_the_installer_under_windows_powershell_5_1():
    runs = [s["run"] for s in ci_steps() if s.get("shell") == "powershell"]
    base = "powershell -NoProfile -ExecutionPolicy Bypass -File install.ps1"
    assert any(base + " -DryRun" in r for r in runs)
    assert any(base + " -Yes -From . -Agents claude" in r for r in runs)
    assert any("cli-path" in r and "selftest" in r for r in runs)
    # The 5.1 install must write cli-path itself: the earlier pwsh install's file is removed first.
    real = [r for r in runs if base + " -Yes -From . -Agents claude" in r]
    assert len(real) == 1
    removal = real[0].find("Remove-Item")
    assert removal != -1 and "cli-path" in real[0][removal:real[0].find(base)]
    assert removal < real[0].find(base)


def test_ci_installs_from_a_folder_with_space_and_cjk_on_every_os():
    runs = [s.get("run", "") for s in ci_steps()]
    odd = [r for r in runs if "课程 资料" in r and "selftest" in r]
    assert any("install.sh" in r for r in odd) and any("install.ps1" in r for r in odd)


def test_ci_never_installs_asr_and_doctor_must_be_ready():
    runs = [s.get("run", "") for s in ci_steps()]
    assert not any("asr" in r.lower() for r in runs)
    doctor = [r for r in runs if "doctor" in r]
    assert doctor
    assert not any("-eq 3" in r for r in doctor)
