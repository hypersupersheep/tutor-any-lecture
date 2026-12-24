import dataclasses
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import fx, names_by_status, status_of

from tutor_any_lecture.cli import main
from tutor_any_lecture.config import config_dir, workspace
from tutor_any_lecture.profile import (ALLOWED_VALUES, OUTPUT_MEMBERS, PUBLIC_VIDEO_AUDIO_NOTICE, ConsentRequired,
                                       Profile, ProfileError, load_profile, save_profile, set_value)
from tutor_any_lecture.unit import UnitPaths

CONTRACT = {
    "transcript": "sources/transcript.json",
    "source": "sources/source.json",
    "chapters": "sources/chapters.json",
    "suspects": "sources/suspects.json",
    "pages": "sources/slides/pages.json",
    "plan": "plan.json",
    "explanation": "explanation.md",
    "items": "items.json",
    "assignment": "assignment.json",
    "cards_json": "cards.json",
    "cards_tsv": "cards.tsv",
    "map": "map.json",
    "mermaid": "overview.mmd",
    "handout": "handout.md",
    "verify": "verify.json",
}


def test_defaults_when_missing(tmp_path):
    p = load_profile(tmp_path / "none.yaml")
    assert p.goal == "deep" and p.public_video_audio == "off" and p.lecture_language == "auto" and p.note_language == "auto"


def test_unknown_key_rejected(tmp_path):
    (tmp_path / "p.yaml").write_text("colour: red\n", encoding="utf-8", newline="\n")
    with pytest.raises(ProfileError):
        load_profile(tmp_path / "p.yaml")


def test_public_video_audio_needs_consent(tmp_cfg):
    with pytest.raises(ConsentRequired) as e:
        set_value("public_video_audio", "on")
    assert "personal study only" in e.value.notice


def test_public_video_audio_with_consent(tmp_cfg):
    assert set_value("public_video_audio", "on", i_understand=True).public_video_audio == "on"


def test_config_dir_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", r"C:\Users\a\AppData\Roaming")
    assert config_dir() == Path(r"C:\Users\a\AppData\Roaming") / "tutor-any-lecture"


def test_config_dir_xdg(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    assert config_dir() == tmp_path / "xdg" / "tutor-any-lecture"


def test_config_dir_empty_xdg_is_unset(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", "")
    assert config_dir() == Path.home() / ".config" / "tutor-any-lecture"


def test_set_value_saves_to_profile_yaml(tmp_cfg):
    set_value("goal", "exam")
    set_value("public_video_audio", "on", i_understand=True)
    assert (config_dir() / "profile.yaml").exists()
    p = load_profile()
    assert p.goal == "exam" and p.public_video_audio == "on"


def test_set_value_rejects_bad_key_and_value(tmp_cfg):
    with pytest.raises(ProfileError):
        set_value("colour", "red")
    with pytest.raises(ProfileError):
        set_value("goal", "fast")
    with pytest.raises(ProfileError):
        set_value("outputs", "explanation")
    with pytest.raises(ConsentRequired):
        set_value("public_video_audio", "on")
    assert not (config_dir() / "profile.yaml").exists()


def test_set_value_parses_outputs_and_platforms(tmp_cfg):
    assert set_value("outputs", "[explanation, quiz]").outputs == ["explanation", "quiz"]
    assert set_value("platforms", "{moodle: https://example.org}").platforms == {"moodle": "https://example.org"}
    assert load_profile().outputs == ["explanation", "quiz"]


def test_load_maps_yaml_bool_to_on_off(tmp_path):
    (tmp_path / "p.yaml").write_text("public_video_audio: on\n", encoding="utf-8", newline="\n")
    assert load_profile(tmp_path / "p.yaml").public_video_audio == "on"


def test_load_rejects_non_string_in_string_field(tmp_path):
    for text, key in [("workspace:\n", "workspace"), ("lecture_language: no\n", "lecture_language")]:
        (tmp_path / "p.yaml").write_text(text, encoding="utf-8", newline="\n")
        with pytest.raises(ProfileError) as e:
            load_profile(tmp_path / "p.yaml")
        assert key in str(e.value)


def test_workspace_resolves_through_profile(tmp_cfg):
    assert workspace(Profile(workspace="~/X")) == Path.home() / "X"
    set_value("workspace", str(tmp_cfg / "ws"))
    assert workspace() == tmp_cfg / "ws"


@pytest.mark.parametrize("value", [
    "Documents/Lectures", "", ".",
    pytest.param("~nosuchuser/x", marks=pytest.mark.skipif(
        sys.platform == "win32", reason="on Windows Python guesses a home folder for any user name")),
])
def test_workspace_must_be_a_full_path(tmp_cfg, value):
    with pytest.raises(ProfileError, match="^workspace: "):
        set_value("workspace", value)
    file = config_dir() / "profile.yaml"
    assert not file.exists()
    # Written by hand, it stops what uses the workspace, and `profile set` can still repair it.
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(f'workspace: "{value}"\n', encoding="utf-8", newline="\n")
    with pytest.raises(ProfileError, match="^workspace: "):
        workspace()
    with pytest.raises(ProfileError, match="^workspace: "):
        set_value("goal", "exam")
    assert load_profile().goal == "deep"
    set_value("workspace", "~/X")
    assert workspace() == Path.home() / "X"


def test_unit_paths_contract(tmp_path):
    u = UnitPaths(tmp_path)
    for name, rel in CONTRACT.items():
        assert getattr(u, name) == tmp_path / rel
    assert not (tmp_path / "sources").exists()
    u.ensure()
    assert (tmp_path / "sources").is_dir()
    assert not (tmp_path / "sources" / "slides").exists()


def test_conftest_helpers():
    results = [
        SimpleNamespace(name="a", status="PASS", details=""),
        SimpleNamespace(name="b", status="FAIL", details="x"),
        SimpleNamespace(name="c", status="PASS", details=""),
    ]
    assert status_of(results, "b") == "FAIL"
    with pytest.raises(KeyError):
        status_of(results, "missing")
    by_status = names_by_status(results)
    assert type(by_status) is dict and by_status == {"PASS": {"a", "c"}, "FAIL": {"b"}}
    assert fx("transcripts", "cues.vtt") == Path(__file__).parent / "fixtures" / "transcripts" / "cues.vtt"


def write_profile(tmp_path, text):
    """Local helper: a profile file holding ``text``."""
    path = tmp_path / "p.yaml"
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def test_load_rejects_value_outside_its_set(tmp_path):
    with pytest.raises(ProfileError) as e:
        load_profile(write_profile(tmp_path, "goal: fast\n"))
    assert "goal" in str(e.value)


def test_load_rejects_non_mapping(tmp_path):
    with pytest.raises(ProfileError):
        load_profile(write_profile(tmp_path, "- goal\n- exam\n"))


def test_empty_file_gives_defaults(tmp_path):
    assert load_profile(write_profile(tmp_path, "")) == Profile()


@pytest.mark.parametrize("text, key", [
    ("outputs: explanation\n", "outputs"),
    ("outputs: {a: b}\n", "outputs"),
    ("platforms: [video]\n", "platforms"),
    ("platforms: video\n", "platforms"),
])
def test_load_rejects_wrong_type_for_outputs_and_platforms(tmp_path, text, key):
    with pytest.raises(ProfileError) as e:
        load_profile(write_profile(tmp_path, text))
    assert key in str(e.value)


def test_windows_config_dir_without_appdata(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.delenv("APPDATA", raising=False)
    assert config_dir() == Path.home() / "AppData" / "Roaming" / "tutor-any-lecture"


def test_set_value_on_broken_yaml_is_profile_error(tmp_cfg):
    path = config_dir() / "profile.yaml"
    path.parent.mkdir(parents=True)
    broken = "goal: [exam\n"
    path.write_text(broken, encoding="utf-8", newline="\n")
    with pytest.raises(ProfileError):
        set_value("goal", "quick")
    assert path.read_text(encoding="utf-8") == broken


def test_consent_required_message_is_the_notice():
    assert str(ConsentRequired(PUBLIC_VIDEO_AUDIO_NOTICE)) == PUBLIC_VIDEO_AUDIO_NOTICE


def test_bool_hint_names_no_invented_word(tmp_path):
    with pytest.raises(ProfileError) as e:
        load_profile(write_profile(tmp_path, "note_language: off\n"))
    message = str(e.value)
    assert "put the value in quotes" in message
    assert '"no"' not in message
    assert message == "note_language: put the value in quotes; YAML reads yes, no, on, off, true and false as booleans"


# ---- every documented value is checked (Task 23) ------------------------------


@pytest.mark.parametrize("key, value, text", [
    ("naming", "fancy", "naming: fancy\n"),
    ("outputs", "[explanation, slides]", "outputs: [explanation, slides]\n"),
    ("outputs", "[explanation, 3]", "outputs: [explanation, 3]\n"),
    ("platforms", "{videosite: https://example.org}", "platforms: {videosite: https://example.org}\n"),
    ("platforms", "{moodle: [a, b]}", "platforms: {moodle: [a, b]}\n"),
])
def test_profile_rejects_unknown_naming_and_members(tmp_cfg, tmp_path, key, value, text):
    with pytest.raises(ProfileError):
        set_value(key, value)
    assert not (config_dir() / "profile.yaml").exists()
    path = tmp_path / "p.yaml"
    path.write_text(text, encoding="utf-8", newline="\n")
    with pytest.raises(ProfileError):
        load_profile(path)


def test_profile_accepts_documented_members(tmp_cfg):
    assert set_value("naming", "default").naming == "default"
    assert set_value("outputs", "[explanation, pretest, quiz, cards, map]").outputs == [
        "explanation", "pretest", "quiz", "cards", "map"]
    assert set_value("platforms", "{moodle: https://m.example.org, panopto: https://p.example.org}").platforms == {
        "moodle": "https://m.example.org", "panopto": "https://p.example.org"}


# ---- the consent date (Task 25) -------------------------------------------------


def test_consent_date_is_written_and_removed(tmp_cfg):
    from datetime import date

    path = config_dir() / "profile.yaml"
    p = set_value("public_video_audio", "on", i_understand=True)
    today = date.today().isoformat()
    assert p.public_video_audio_consent == today
    assert f"public_video_audio_consent: '{today}'" in path.read_text(encoding="utf-8")
    assert load_profile().public_video_audio_consent == today
    p = set_value("public_video_audio", "off")
    assert p.public_video_audio_consent is None
    assert "public_video_audio_consent" not in path.read_text(encoding="utf-8")
    assert load_profile().public_video_audio_consent is None


def test_consent_date_is_not_set_directly(tmp_cfg):
    with pytest.raises(ProfileError) as e:
        set_value("public_video_audio_consent", "2026-01-01")
    assert "--i-understand" in str(e.value)
    assert not (config_dir() / "profile.yaml").exists()


def test_consent_date_written_by_hand_is_read(tmp_path):
    # Unquoted, YAML reads the date as a date; quoted, as text. Both give the same string.
    for text in ("public_video_audio: on\npublic_video_audio_consent: 2026-11-13\n",
                 "public_video_audio: on\npublic_video_audio_consent: '2026-11-13'\n"):
        assert load_profile(write_profile(tmp_path, text)).public_video_audio_consent == "2026-11-13"
    with pytest.raises(ProfileError) as e:
        load_profile(write_profile(tmp_path, "public_video_audio_consent: yesterday\n"))
    assert "public_video_audio_consent" in str(e.value)


def test_profile_show_prints_the_consent_key(tmp_cfg, capsys):
    import json
    from datetime import date

    from tutor_any_lecture.cli import main

    assert main(["profile", "show"]) == 0
    assert json.loads(capsys.readouterr().out)["public_video_audio_consent"] is None
    assert main(["profile", "set", "public_video_audio", "on", "--i-understand"]) == 0
    capsys.readouterr()
    assert main(["profile", "show"]) == 0
    assert json.loads(capsys.readouterr().out)["public_video_audio_consent"] == date.today().isoformat()


# ---- Task 28: explanation is always an output ---------------------------------


def test_outputs_must_include_explanation(tmp_cfg, tmp_path):
    with pytest.raises(ProfileError) as e:
        set_value("outputs", "[quiz, cards]")
    assert "explanation" in str(e.value)
    assert not (config_dir() / "profile.yaml").exists()
    with pytest.raises(ProfileError) as e:
        load_profile(write_profile(tmp_path, "outputs: [pretest, quiz]\n"))
    assert "outputs" in str(e.value) and "explanation" in str(e.value)
    with pytest.raises(ProfileError):
        load_profile(write_profile(tmp_path, "outputs: []\n"))
    assert load_profile(write_profile(tmp_path, "outputs: [explanation]\n")).outputs == ["explanation"]


# ---- how densely a note quotes (Task 29, L6) -----------------------------------


def test_quote_density_values(tmp_cfg, tmp_path):
    assert Profile().quote_density == "standard"
    assert load_profile().quote_density == "standard"
    for value in ("light", "standard", "dense"):
        assert set_value("quote_density", value).quote_density == value
    assert load_profile().quote_density == "dense"
    with pytest.raises(ProfileError) as e:
        set_value("quote_density", "heavy")
    assert "quote_density" in str(e.value)
    assert load_profile().quote_density == "dense"
    path = tmp_path / "p.yaml"
    path.write_text("quote_density: heavy\n", encoding="utf-8", newline="\n")
    with pytest.raises(ProfileError):
        load_profile(path)


# ---- the handout and the review sheet (Task 15cb) --------------------------------

REFERENCES = Path(__file__).resolve().parents[1] / "skills" / "tutor-any-lecture" / "references"


def test_handout_theme(tmp_cfg, tmp_path):
    assert Profile().handout_theme == "ink"
    assert load_profile().handout_theme == "ink"
    assert set_value("handout_theme", "pens").handout_theme == "pens"
    assert load_profile().handout_theme == "pens"
    path = config_dir() / "profile.yaml"
    before = path.read_bytes()
    with pytest.raises(ProfileError) as e:
        set_value("handout_theme", "blue")
    assert str(e.value) == "handout_theme: 'blue' is not allowed; allowed values: ink, pens"
    assert path.read_bytes() == before
    keys = re.findall(r"^(\w+):", before.decode("utf-8"), re.MULTILINE)
    assert keys[keys.index("output_target") + 1] == "handout_theme"
    # a file written before the key existed
    assert load_profile(write_profile(tmp_path, "goal: exam\n")).handout_theme == "ink"


def test_handout_language(tmp_cfg, tmp_path):
    assert load_profile() == Profile() and Profile().handout_language == "auto"
    for value in ("note", "lecture", "auto"):
        assert set_value("handout_language", value).handout_language == load_profile().handout_language == value
    path = config_dir() / "profile.yaml"
    before = path.read_bytes()
    with pytest.raises(ProfileError) as e:
        set_value("handout_language", "es")
    assert str(e.value) == "handout_language: 'es' is not allowed; allowed values: auto, note, lecture"
    assert path.read_bytes() == before
    keys = re.findall(r"^(\w+):", before.decode("utf-8"), re.MULTILINE)
    assert keys[keys.index("handout_theme") + 1] == "handout_language"
    # a file written before the key existed
    assert load_profile(write_profile(tmp_path, "goal: exam\n")).handout_language == "auto"


def test_outputs_take_the_handout_and_the_review_sheet(tmp_cfg):
    assert load_profile().outputs == ["explanation", "pretest", "quiz", "cards", "map"]
    set_value("outputs", "[explanation, handout, review_sheet]")
    assert load_profile().outputs == ["explanation", "handout", "review_sheet"]
    with pytest.raises(ProfileError) as e:
        set_value("outputs", "[explanation, audio]")
    assert str(e.value) == ("outputs: 'audio' is not allowed; allowed members: "
                            "explanation, pretest, quiz, cards, map, review_sheet, handout")


def test_documents_list_the_members_and_the_themes():
    profile_md = (REFERENCES / "profile.md").read_text(encoding="utf-8")
    teaching_md = (REFERENCES / "teaching.md").read_text(encoding="utf-8")
    for text, pattern in (
        (profile_md, r"^  - for `outputs`, .*a member other than (.+?), or a list without explanation;$"),
        (teaching_md, r"^- `outputs`: a list of strings from (.+?)\. "),
    ):
        found = re.findall(pattern, text, re.MULTILINE)
        assert [tuple(members.split(", ")) for members in found] == [OUTPUT_MEMBERS]
    fixed = re.findall(r"^  - for (.+), a value outside the set in the table below;$", profile_md, re.MULTILINE)
    assert len(fixed) == 1 and set(re.findall(r"`(\w+)`", fixed[0])) == set(ALLOWED_VALUES)
    for key, default in (("handout_theme", "`ink`"), ("handout_language", "`auto`")):
        (row,) = [[cell.strip() for cell in line.strip("|").split("|")]
                  for line in profile_md.split("\n") if line.startswith(f"| `{key}` |")]
        assert row[1] == default
        assert tuple(row[2].split(", ")) == ALLOWED_VALUES[key]


# ---- a new workspace does not lose the old one ----

@pytest.fixture(autouse=True)
def home(monkeypatch, tmp_path):
    """No test looks into the workspace that a developer has at the default place."""
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path / "home"))


def set_workspace(folder, capsys):
    """(exit code, stderr) of ``profile set workspace``; stdout must be the new profile."""
    code = main(["profile", "set", "workspace", str(folder)])
    captured = capsys.readouterr()
    assert json.loads(captured.out)["workspace"] == str(folder)
    return code, captured.err


def test_a_new_workspace_names_what_stays_in_the_old_one(tmp_cfg, tmp_path, capsys):
    old, new = tmp_path / "课程 资料" / "old", tmp_path / "new"
    assert set_workspace(old, capsys) == (0, "")
    (old / "courses" / "Finance").mkdir(parents=True)
    (old / "progress").mkdir()
    (old / "progress" / ".DS_Store").write_bytes(b"")
    line = "your units and progress are still in {}: move its {} to {}, or set workspace back to {}\n"
    assert set_workspace(new, capsys) == (0, line.format(old, "courses folder", new, old))
    assert workspace() == new and not new.exists()  # saved, and nothing moved
    assert set_workspace(new, capsys) == (0, "") and set_workspace(old, capsys) == (0, "")
    (old / "progress" / "Finance.jsonl").write_bytes(b"{}")
    assert set_workspace(old, capsys) == (0, "")  # the same folder again
    assert set_workspace(new, capsys) == (0, line.format(old, "courses and progress folders", new, old))
    assert (old / "courses" / "Finance").is_dir() and not new.exists()


def test_a_broken_old_workspace_can_still_be_replaced(tmp_cfg, tmp_path, capsys):
    save_profile(dataclasses.replace(load_profile(), workspace="Lectures"))  # as if written by hand
    assert set_workspace(tmp_path / "new", capsys) == (0, "")


def test_another_key_says_nothing_about_the_workspace(tmp_cfg, tmp_path, capsys):
    set_workspace(tmp_path / "old", capsys)
    (tmp_path / "old" / "courses" / "Finance").mkdir(parents=True)
    assert main(["profile", "set", "goal", "quick"]) == 0 and capsys.readouterr().err == ""


def test_the_workspace_row_offers_the_move():
    text = Path("skills/tutor-any-lecture/references/profile.md").read_text(encoding="utf-8")
    row = next(line for line in text.splitlines() if line.startswith("| `workspace` |"))
    assert "offer to move both" in row and "only after a yes" in row
