import argparse
import errno
import json
import os
import re
import shutil
import signal
import sys
import tempfile
import threading
from pathlib import Path

import pytest
from PIL import Image

from tutor_any_lecture import __version__, cli, doctor
from tutor_any_lecture.cli import main


def top_level_commands():
    for action in cli.build_parser()._actions:
        if isinstance(action, argparse._SubParsersAction):
            return set(action.choices)
    return set()


def test_cli_help_lists_groups(capsys):
    with pytest.raises(SystemExit):
        main(["--help"])
    out = capsys.readouterr().out
    assert all(g in out for g in ["doctor", "acquire", "verify", "progress", "cards", "items", "map", "selftest", "cite"])


def test_version_option(tmp_cfg, monkeypatch, capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    captured = capsys.readouterr()
    assert captured.out == f"tutor-any-lecture {__version__}\n"
    assert captured.err == ""
    assert list(tmp_cfg.iterdir()) == []  # the configuration folder is left alone
    monkeypatch.setattr(doctor, "run_doctor", lambda **_: {"ready": True, "checks": [], "version": __version__})
    main(["doctor"])
    assert capsys.readouterr().out.startswith(captured.out)  # doctor prints the same line first


def test_map_render_help_names_both_files(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["map", "render", "--help"])
    assert exc.value.code == 0
    out = " ".join(capsys.readouterr().out.split())
    assert "draw one view, to map.excalidraw and map.png" in out
    assert "replace a drawing or PNG that already exists, with any changes made to it" in out
    assert "write the Obsidian form, .excalidraw.md, in place of .excalidraw" in out


def walk_parsers(parser):
    """Every command below ``parser``: its parser, and the line its parent lists for it."""
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            listed = {choice.dest: choice.help for choice in action._choices_actions}
            for name, command in action.choices.items():
                yield command, listed.get(name)
                yield from walk_parsers(command)


def one_line(text):
    """``text`` with its whitespace collapsed: argparse breaks a long help text over lines."""
    return " ".join(text.split())


def test_every_command_and_flag_says_what_it_does(monkeypatch):
    monkeypatch.setenv("COLUMNS", "1000")  # wide enough that no text is broken at a hyphen
    commands = list(walk_parsers(cli.build_parser()))
    assert len(commands) > 30
    printed = {}
    for command, listed in commands:
        assert listed, command.prog
        printed[command.prog.removeprefix("tutor-any-lecture ")] = page = one_line(command.format_help())
        assert page.startswith(f"{one_line(command.format_usage())} {one_line(listed)} "), command.prog
        for action in command._actions:
            if isinstance(action, argparse._SubParsersAction):
                continue  # its commands are listed, each with its own line
            name = re.findall(r"[a-z0-9]+", action.dest.lower())
            said = re.findall(r"[a-z0-9]+", (action.help or "").lower())
            assert set(said) - {"the", "a", "an", *name}, (command.prog, action.dest)
    for command, text in (
        ("profile set", "KEY the key to change, as profile show prints it"),
        ("profile set", "VALUE its new value; outputs and platforms take YAML, such as '[explanation, quiz]'"),
        ("items next", "pre (before the note), post (after it), or the review 1, 7 or 21 days later"),
        ("progress log", "the phase the item was asked in; practice for a practice item"),
        ("progress log", "the grade against the item's rubric"),
        ("progress log", "how sure the learner was, asked before the grading: 1 guessing, 2 unsure, 3 sure"),
        ("progress due", "print the post quizzes and reviews due as JSON"),
    ):
        assert text in printed[command], (command, text)


def test_acquire_url_help_does_not_say_public(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["acquire", "--help"])
    assert exc.value.code == 0
    out = " ".join(capsys.readouterr().out.split())
    assert "get a video link's captions, or (with the audio switch on) its audio" in out
    assert "public video" not in out


def test_parser_registers_the_command_groups():
    assert top_level_commands() == {
        "profile", "doctor", "acquire", "transcribe", "slides", "keyframes", "items",
        "cards", "cite", "note", "progress", "map", "sheet", "handout", "verify", "selftest",
    }


def test_exit_table():
    assert (cli.EXIT_OK, cli.EXIT_FAIL, cli.EXIT_USAGE, cli.EXIT_ACTION) == (0, 1, 2, 3)
    assert cli.EXIT_BY_ERROR == {
        "ConsentRequired": 3,
        "NeedsUserFile": 3,
        "BudgetExceeded": 3,
        "BackendMissing": 3,
        "ModelUnavailable": 3,
        "FileExistsError": 3,
        "ProfileError": 1,
        "PlanError": 1,
        "FileNotFoundError": 1,
        "AcquireError": 1,
        "ValueError": 1,
        "OSError": 1,
    }


def test_acquire_error_is_in_the_exit_table():
    assert cli.EXIT_BY_ERROR["AcquireError"] == cli.EXIT_FAIL


def test_value_error_is_in_the_exit_table():
    assert cli.EXIT_BY_ERROR["ValueError"] == cli.EXIT_FAIL


@pytest.mark.parametrize("command", [["map", "render", "--no-png"], ["map", "validate"]], ids=" ".join)
def test_a_file_given_as_the_unit_is_one_line(tmp_path, capsys, command):
    unit = tmp_path / "课程 资料.txt"
    unit.write_text("a file, not a folder\n", encoding="utf-8", newline="\n")
    assert main([*command, "--unit", str(unit)]) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and len(captured.err.splitlines()) == 1
    assert unit.name in captured.err


@pytest.mark.parametrize("command", ["import", "photos"])
def test_a_file_given_as_the_unit_is_error_json_on_windows_too(tmp_path, monkeypatch, capsys, command):
    # Windows reports a folder made inside a file as "not found", so Path.mkdir(parents=True)
    # goes on to make the file itself a folder and ends in the system's FileExistsError.
    # That one is no "rerun with --force" of the tool. (Python 3.10's pathlib does not see
    # the patch; there the system's own error is what this test reads.)
    real_mkdir = os.mkdir

    def windows_mkdir(path, *args, **kwargs):
        if Path(path).parent.is_file():
            raise FileNotFoundError(errno.ENOENT, "The system cannot find the path specified", str(path))
        return real_mkdir(path, *args, **kwargs)

    unit = tmp_path / "课程 资料.txt"
    unit.write_text("a file, not a folder\n", encoding="utf-8", newline="\n")
    if command == "import":
        captions = tmp_path / "lecture.srt"
        captions.write_text("1\n00:00:01,000 --> 00:00:04,000\nWelcome back.\n", encoding="utf-8", newline="\n")
        argv = ["acquire", "import", "--file", str(captions)]
    else:
        photos = [tmp_path / f"slide-{k}.png" for k in (1, 2, 3)]
        for photo in photos:
            Image.new("RGB", (40, 30)).save(photo)
        argv = ["slides", "--photos", *map(str, photos)]
    monkeypatch.setattr(os, "mkdir", windows_mkdir)
    assert main([*argv, "--unit", str(unit)]) == 1
    captured = capsys.readouterr()
    assert captured.err == "" and len(captured.out.splitlines()) == 1
    out = json.loads(captured.out)
    assert out["status"] == "error" and unit.name in out["message"]
    assert unit.read_text(encoding="utf-8") == "a file, not a folder\n"


def test_main_prints_a_mapped_error_on_one_line(monkeypatch, capsys):
    def boom(args):
        raise ValueError("items.json: first line\n   second\tline")

    monkeypatch.setattr(cli, "_cmd_profile_show", boom)
    assert main(["profile", "show"]) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == "items.json: first line second line\n"


def test_not_implemented_returns_usage(capsys):
    assert cli._not_implemented(argparse.Namespace()) == 2
    captured = capsys.readouterr()
    assert captured.out == "" and "not implemented" in captured.err


def test_stub_accepts_any_arguments(capsys):
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers()
    cli._stub(sub, "later")
    args = parser.parse_args(["later", "--json", "--unit", "课程 资料/第1周", "-x", "--help"])
    assert args.func(args) == 2
    assert "not implemented" in capsys.readouterr().err


def test_main_maps_errors_by_class_name(monkeypatch, capsys):
    class Clash(FileExistsError):
        pass

    def boom(args):
        raise Clash("transcript.json exists; rerun with --force")

    monkeypatch.setattr(cli, "_cmd_profile_show", boom)
    assert main(["profile", "show"]) == 3
    assert "--force" in capsys.readouterr().err


@pytest.mark.parametrize("error, code", [
    (FileExistsError(17, "File exists", "x"), 1),
    (FileExistsError("x already exists; rerun with --force to replace it"), 3),
], ids=["the system's", "the tool's"])
def test_main_tells_the_two_file_exists_errors_apart(monkeypatch, capsys, error, code):
    def boom(args):
        raise error

    monkeypatch.setattr(cli, "_cmd_profile_show", boom)
    assert main(["profile", "show"]) == code
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == f"{error}\n"


def test_main_lets_unlisted_errors_propagate(monkeypatch):
    def boom(args):
        raise ZeroDivisionError("unlisted")

    monkeypatch.setattr(cli, "_cmd_profile_show", boom)
    with pytest.raises(ZeroDivisionError):
        main(["profile", "show"])


def test_profile_set_needs_consent_returns_3(tmp_cfg, capsys):
    assert main(["profile", "set", "public_video_audio", "on"]) == 3
    captured = capsys.readouterr()
    assert "personal study only" in captured.out
    assert "--i-understand" in captured.err


def test_profile_set_with_flag_then_show(tmp_cfg, capsys):
    assert main(["profile", "set", "public_video_audio", "on", "--i-understand"]) == 0
    capsys.readouterr()
    assert main(["profile", "show"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["public_video_audio"] == "on" and shown["goal"] == "deep"


def test_profile_set_bad_value_returns_1(tmp_cfg, capsys):
    assert main(["profile", "set", "goal", "fast"]) == 1
    assert "goal" in capsys.readouterr().err


def toml_list(text, key):
    """Local helper: the quoted strings of the list ``key = [...]`` that starts a line of ``text``."""
    m = re.search(rf"^{re.escape(key)}\s*=\s*\[(.*?)\]", text, re.M | re.S)
    assert m is not None, key
    return re.findall(r'"([^"]*)"', m.group(1))


def toml_section(text, header):
    """Local helper: the lines of ``text`` under ``[header]``, up to the next table header."""
    start = text.index(f"[{header}]\n") + len(header) + 3
    end = text.find("\n[", start)
    return text[start:] if end == -1 else text[start:end]


def test_asr_is_an_extra():
    text = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    backends = ("mlx-whisper", "faster-whisper")
    deps = toml_list(toml_section(text, "project"), "dependencies")
    assert deps and not any(b in d for d in deps for b in backends)
    extra = toml_list(toml_section(text, "project.optional-dependencies"), "asr")
    assert all(any(d.startswith(b) for d in extra) for b in backends)
    assert "mlx-whisper>=0.4; sys_platform == 'darwin' and platform_machine == 'arm64'" in extra
    assert "faster-whisper>=1.1; sys_platform != 'darwin' or platform_machine != 'arm64'" in extra


def test_keyboard_interrupt_is_exit_130(monkeypatch, tmp_path, capsys):
    from tutor_any_lecture.acquire import local

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    folders = []

    def interrupted(args):
        with local.temp_dir() as tmp:
            folders.append(tmp)
            raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_cmd_profile_show", interrupted)
    assert main(["profile", "show"]) == 130
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == "interrupted\n"
    assert folders and not folders[0].exists()


def test_sigterm_handler_is_exit_143(monkeypatch):
    before = signal.getsignal(signal.SIGTERM)

    def stopped(args):
        handler = signal.getsignal(signal.SIGTERM)
        assert handler is not before
        handler(signal.SIGTERM, None)

    monkeypatch.setattr(cli, "_cmd_profile_show", stopped)
    with pytest.raises(SystemExit) as exc:
        main(["profile", "show"])
    assert exc.value.code == 143
    assert signal.getsignal(signal.SIGTERM) is before   # main puts the old handler back


def test_one_stop_signal_ignores_every_stop_signal(monkeypatch):
    names = [n for n in ("SIGTERM", "SIGHUP", "SIGBREAK") if hasattr(signal, n)]
    before = {n: signal.getsignal(getattr(signal, n)) for n in names}
    during = {}

    def stopped(args):
        try:
            signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)
        finally:
            # Where the cleanup runs: a second signal of any of these kinds is ignored.
            during.update({n: signal.getsignal(getattr(signal, n)) for n in names})

    monkeypatch.setattr(cli, "_cmd_profile_show", stopped)
    with pytest.raises(SystemExit) as exc:
        main(["profile", "show"])
    assert exc.value.code == 143
    assert len(names) >= 2 and during == {n: signal.SIG_IGN for n in names}
    assert {n: signal.getsignal(getattr(signal, n)) for n in names} == before   # put back afterwards


def test_handlers_only_in_the_main_thread(monkeypatch):
    before = signal.getsignal(signal.SIGTERM)
    seen, codes = [], []

    def record(args):
        seen.append(signal.getsignal(signal.SIGTERM))
        return 0

    monkeypatch.setattr(cli, "_cmd_profile_show", record)
    worker = threading.Thread(target=lambda: codes.append(main(["profile", "show"])))
    worker.start()
    worker.join()
    assert codes == [0] and seen == [before]


# ---- paths and stdout JSON (Task 25) ------------------------------------------


def point_home_at(monkeypatch, home):
    """Local helper: ``~`` expands to ``home`` on POSIX (HOME) and on Windows (USERPROFILE)."""
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))


def test_tilde_in_unit_is_expanded(tmp_cfg, tmp_path, monkeypatch, capsys):
    from conftest import fx
    from tutor_any_lecture.unit import UnitPaths

    point_home_at(monkeypatch, tmp_path)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    argv = ["acquire", "import", "--file", str(fx("transcripts", "cues.vtt")), "--unit", "~/x/u"]
    assert main(argv) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "ok"
    assert UnitPaths(tmp_path / "x" / "u").transcript.exists()
    assert not (cwd / "~").exists()


def test_path_arguments_are_absolute(tmp_path, monkeypatch):
    point_home_at(monkeypatch, tmp_path)
    monkeypatch.chdir(tmp_path)
    args = cli.build_parser().parse_args(["acquire", "route", "--folder", "rel/f", "--unit", "~/u"])
    assert Path(args.folder) == tmp_path / "rel" / "f" and Path(args.folder).is_absolute()
    assert Path(args.unit) == tmp_path / "u"


ZOOM_TIMES_OF_DAY = "[Alice Smith] 14:02:33\nWelcome to the lecture.\n\n[iPhone] 14:02:40\nCan you hear me?\n"


def import_argv(tmp_path):
    """Local helper: the command line that imports a Zoom transcript with times of day."""
    file = tmp_path / "zoom.txt"
    file.write_text(ZOOM_TIMES_OF_DAY, encoding="utf-8", newline="\n")
    return ["acquire", "import", "--file", str(file), "--unit", str(tmp_path / "unit")]


@pytest.mark.parametrize("value", ["x", "12", "1:2", "0:75", "1:60:00", "-0:05", "1:2:3:4", "1:05.5", ""])
def test_first_line_at_takes_a_clock_time_only(tmp_path, capsys, value):
    with pytest.raises(SystemExit) as e:
        main([*import_argv(tmp_path), "--first-line-at", value])
    assert e.value.code == 2
    assert "--first-line-at" in capsys.readouterr().err
    assert not (tmp_path / "unit").exists()


@pytest.mark.parametrize("value, start", [("0:00", 0), ("0:12", 12), ("75:00", 4500), ("1:02:03", 3723)])
def test_first_line_at_moves_the_transcript(tmp_path, capsys, value, start):
    from tutor_any_lecture.transcript import Transcript
    from tutor_any_lecture.unit import UnitPaths

    assert main([*import_argv(tmp_path), "--first-line-at", value]) == 0
    assert json.loads(capsys.readouterr().out)["warning"].startswith("health partly checked")
    segments = Transcript.from_json(UnitPaths(tmp_path / "unit").transcript).segments
    assert [s.start for s in segments] == [start, start + 7]


@pytest.mark.parametrize("value", ["file:///x", "ftp://x.example/a", "https://", " ", "", "http://[x", "C:\\a.srt",
                                   "https://my video/1", "https:///v/1"])
def test_import_refuses_what_is_no_web_address(tmp_path, capsys, value):
    with pytest.raises(SystemExit) as e:
        main([*import_argv(tmp_path), "--url", value])
    assert e.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err.endswith(f"not a web address: {value}\n")
    assert not (tmp_path / "unit").exists()


def test_import_warns_of_times_of_day(tmp_path, capsys):
    assert main(import_argv(tmp_path)) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["warning"].startswith("the first line says 14:02:33, a time of day")
    assert printed["warning"].count("health partly checked") == 1
    # With the length given, nothing else is said.
    assert main([*import_argv(tmp_path), "--force", "--duration", "12"]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["warning"].endswith("import again with --force --first-line-at M:SS")


def test_profile_show_prints_an_absolute_workspace(tmp_cfg, tmp_path, monkeypatch, capsys):
    from tutor_any_lecture.config import config_dir

    point_home_at(monkeypatch, tmp_path)
    assert main(["profile", "set", "workspace", "~/ws"]) == 0
    capsys.readouterr()
    assert main(["profile", "show"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["workspace"] == str(tmp_path / "ws") and Path(shown["workspace"]).is_absolute()
    assert "workspace: ~/ws" in (config_dir() / "profile.yaml").read_text(encoding="utf-8")


@pytest.mark.parametrize("platform, escaped", [("win32", True), ("linux", False), ("darwin", False)])
def test_stdout_json_is_ascii_only_on_windows(tmp_path, monkeypatch, capsys, platform, escaped):
    folder = tmp_path / "课程 资料"
    folder.mkdir()
    (folder / "a.pdf").write_bytes(b"")
    monkeypatch.setattr(sys, "platform", platform)
    assert main(["acquire", "route", "--folder", str(folder), "--unit", str(tmp_path / "unit")]) == 0
    out = capsys.readouterr().out
    assert out.isascii() is escaped and len(out.splitlines()) == 1
    assert ("课程 资料" in out) is not escaped
    plan = json.loads(out)
    assert "课程 资料" in plan["steps"][0]["argv"][3]
    assert plan["files"]["slides"] == [str(folder.resolve() / "a.pdf")]


def test_stdout_json_keeps_line_separators_escaped(monkeypatch, capsys):
    monkeypatch.setattr(sys, "platform", "linux")
    cli._print_json({"text": "a\u2028b\u2029c\x85d 第"})
    out = capsys.readouterr().out
    assert out.count("\n") == 1 and len(out.splitlines()) == 1 and "第" in out
    assert json.loads(out) == {"text": "a\u2028b\u2029c\x85d 第"}


# ---- one way to report a written file (Task 29, L12) --------------------------


def ok_unit(tmp_path):
    """Local helper: a copy of the ok fixture unit."""
    from conftest import fx

    unit = tmp_path / "课程 资料" / "第1周"
    shutil.copytree(fx("units", "ok"), unit)
    return unit


def setup_cards_export(tmp_path):
    return ["cards", "export", "--unit", str(ok_unit(tmp_path))]


def setup_cards_add_misses(tmp_path):
    return ["cards", "add-misses", "--unit", str(ok_unit(tmp_path)), "--workspace", str(tmp_path / "ws")]


def setup_map_mermaid(tmp_path):
    return ["map", "mermaid", "--unit", str(ok_unit(tmp_path))]


def setup_map_render(tmp_path):
    return ["map", "render", "--unit", str(ok_unit(tmp_path)), "--no-png"]


def setup_items_assign(tmp_path):
    return ["items", "assign", "--unit", str(ok_unit(tmp_path)), "--force"]


def setup_slides_pdf(tmp_path):
    from fixtures.make_pdf import make_pdf

    pdf = make_pdf(tmp_path, ["Compound interest\n1/2", "Discounting\n2/2"])
    return ["slides", "--pdf", str(pdf), "--unit", str(tmp_path / "unit")]


def setup_slides_pptx(tmp_path):
    from fixtures.make_office import make_pptx

    deck = make_pptx(tmp_path, ["Compound interest", "Discounting", "Summary"])
    return ["slides", "--pptx", str(deck), "--unit", str(tmp_path / "unit")]


def setup_slides_photos(tmp_path):
    from PIL import Image

    photos = []
    for name in ("1.jpg", "2.jpg", "3.png"):
        photos.append(tmp_path / name)
        Image.new("RGB", (40, 30), (200, 40, 40)).save(photos[-1])
    return ["slides", "--photos", *map(str, photos), "--unit", str(tmp_path / "unit")]


def setup_slides_text(tmp_path):
    from tutor_any_lecture.cli import main as run_main

    unit = tmp_path / "unit"
    assert run_main(setup_slides_photos(tmp_path)) == 0
    page_text = tmp_path / "page-1.txt"
    page_text.write_text("Compound interest\n", encoding="utf-8", newline="\n")
    return ["slides", "text", "--unit", str(unit), "--page", "1", "--file", str(page_text)]


def setup_slides_suspects(tmp_path):
    return ["slides", "suspects", "--unit", str(ok_unit(tmp_path))]


def setup_slides_figure(tmp_path):
    from PIL import Image

    slides = tmp_path / "unit" / "sources" / "slides"
    slides.mkdir(parents=True)
    page = Image.new("RGB", (400, 300), (255, 255, 255))
    page.paste((30, 30, 60), (100, 100, 300, 200))
    page.save(slides / "page-001.png")
    entry = {"n": 1, "label": None, "text": "", "image": "page-001.png"}
    (slides / "pages.json").write_text(json.dumps([entry]) + "\n", encoding="utf-8", newline="\n")
    return ["slides", "figure", "--unit", str(tmp_path / "unit"), "--page", "1", "--name", "chart"]


def setup_progress_render(tmp_path):
    from tutor_any_lecture.progress import Attempt, log_attempt

    ws = tmp_path / "ws"
    log_attempt(Attempt(ts="2026-11-20T10:00:00+00:00", course="C", unit="u1", item_id="c1-A", variant="A",
                        concept="c1", phase="pre", score=0, confidence=2, citation="(0:30)", exposure="none"), ws)
    return ["progress", "render", "--course", "C", "--workspace", str(ws)]


def setup_cite_link(tmp_path):
    return ["cite", "link", "--unit", str(ok_unit(tmp_path))]


WRITERS = {
    "cards-export": setup_cards_export,
    "cite-link": setup_cite_link,
    "cards-add-misses": setup_cards_add_misses,
    "map-mermaid": setup_map_mermaid,
    "map-render": setup_map_render,
    "items-assign": setup_items_assign,
    "slides-pdf": setup_slides_pdf,
    "slides-pptx": setup_slides_pptx,
    "slides-photos": setup_slides_photos,
    "slides-text": setup_slides_text,
    "slides-suspects": setup_slides_suspects,
    "slides-figure": setup_slides_figure,
    "progress-render": setup_progress_render,
}


@pytest.mark.parametrize("name", sorted(WRITERS))
def test_commands_that_write_report_json_paths(tmp_path, capsys, name):
    argv = WRITERS[name](tmp_path)
    capsys.readouterr()
    assert main(argv) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    out = json.loads(lines[0])
    assert isinstance(out, dict) and ("path" in out) != ("paths" in out)
    paths = [out["path"]] if "path" in out else out["paths"]
    assert paths and all(Path(p).is_absolute() and Path(p).is_file() for p in paths)


@pytest.mark.parametrize("command", [
    ["acquire", "url", "--url", "https://video.example.com/v/1"],
    ["acquire", "local", "--file", "lecture.mp4"],
    ["transcribe", "--audio", "lecture.wav"],
], ids=["url", "local", "transcribe"])
def test_acquire_with_malformed_profile_is_error_json(tmp_cfg, tmp_path, monkeypatch, capsys, command):
    import yt_dlp

    from tutor_any_lecture.config import config_dir

    def no_network(*args, **kwargs):
        raise AssertionError("the profile is read before yt-dlp is touched")

    monkeypatch.setattr(yt_dlp, "YoutubeDL", no_network)
    path = config_dir() / "profile.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("- not\n- a mapping\n", encoding="utf-8", newline="\n")
    (tmp_path / "lecture.mp4").write_bytes(b"")
    (tmp_path / "lecture.wav").write_bytes(b"")
    monkeypatch.chdir(tmp_path)
    assert main([*command, "--unit", str(tmp_path / "unit")]) == 1
    captured = capsys.readouterr()
    lines = captured.out.splitlines()
    assert len(lines) == 1
    out = json.loads(lines[0])
    assert out["status"] == "error" and "profile.yaml" in out["message"]
    assert captured.err == ""
    assert not (tmp_path / "unit").exists()


# ---- the tool writes the time links (Task 29, L10) -----------------------------


YT = "https://www.youtube.com/watch?v=x"


def set_source_url(unit, url):
    """Local helper: give the unit's source.json kind "url" and this address."""
    from tutor_any_lecture.unit import UnitPaths

    paths = UnitPaths(unit)
    source = json.loads(paths.source.read_text(encoding="utf-8"))
    source.update(kind="url", url=url)
    paths.source.write_text(json.dumps(source) + "\n", encoding="utf-8", newline="\n")


def test_cli_cite_link(tmp_path, capsys):
    from tutor_any_lecture.unit import UnitPaths

    unit = ok_unit(tmp_path)
    paths = UnitPaths(unit)
    set_source_url(unit, YT)
    assert main(["cite", "link", "--unit", str(unit)]) == 0
    assert json.loads(capsys.readouterr().out) == {"path": str(paths.explanation), "linked": 4}
    note = paths.explanation.read_text(encoding="utf-8")
    assert f"(slide 1, [0:42]({YT}&t=42s))" in note
    assert f"(slide 2, [2:40]({YT}&t=160s))" in note
    assert main(["cite", "link", "--unit", str(unit)]) == 0
    assert json.loads(capsys.readouterr().out)["linked"] == 0
    assert main(["verify", "--unit", str(unit)]) == 0
    # an address with no time form: nothing is linked, and the output says why
    other = ok_unit(tmp_path / "other")
    set_source_url(other, "https://video.example.com/watch?v=x")
    capsys.readouterr()
    assert main(["cite", "link", "--unit", str(other)]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "path": str(UnitPaths(other).explanation),
        "linked": 0,
        "reason": "no time links for video.example.com: the times stay plain",
    }
    # a unit without explanation.md is a missing file: exit 1, one line on stderr
    paths.explanation.unlink()
    capsys.readouterr()
    assert main(["cite", "link", "--unit", str(unit)]) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err.count("\n") == 1


def test_cite_link_help_names_the_platforms(capsys):
    with pytest.raises(SystemExit):
        main(["cite", "--help"])
    out = " ".join(capsys.readouterr().out.split())
    assert "YouTube, Bilibili, Vimeo and Panopto" in out


def test_cli_standard_imports_are_sorted():
    import ast

    tree = ast.parse(Path(cli.__file__).read_text(encoding="utf-8"))
    names = [alias.name for node in tree.body if isinstance(node, ast.Import) for alias in node.names]
    assert names and names == sorted(names)
