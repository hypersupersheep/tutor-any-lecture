import json
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import fx
from fixtures.make_office import make_docx
from tutor_any_lecture.acquire.router import route
from tutor_any_lecture.cli import main
from tutor_any_lecture.unit import UnitPaths


def touch(folder, *names):
    # local helper: create empty files
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / name).write_bytes(b"")


def boom(*args, **kwargs):
    # local helper: any call is a test failure
    raise AssertionError("route() must not start a process")


def kinds(steps):
    # local helper: the two tokens after "tutor-any-lecture" in each step
    return [s["argv"][1:3] for s in steps]


def test_pdf_beats_photos(tmp_path):
    touch(tmp_path, "a.pdf", "1.jpg", "2.jpg", "3.jpg", "v.mp4")
    assert route(tmp_path)["slide_source"] == "pdf"


def test_transcript_skips_asr(tmp_path):
    touch(tmp_path, "v.mp4", "v.srt")
    steps = route(tmp_path)["steps"]
    assert (
        steps[0]["argv"][1:3] == ["acquire", "import"]
        and not any("transcribe" in s["argv"] for s in steps)
        and not any(s["argv"][1:3] == ["acquire", "local"] for s in steps)
    )


def test_two_videos_asks(tmp_path):
    touch(tmp_path, "a.mp4", "b.mp4")
    assert route(tmp_path)["questions"]


def test_never_executes(tmp_path, monkeypatch):
    touch(tmp_path, "v.mp4", "a.pdf")
    monkeypatch.setattr(subprocess, "run", boom)
    monkeypatch.setattr(subprocess, "Popen", boom)
    steps = route(tmp_path)["steps"]
    assert any(s["argv"][1:3] == ["acquire", "local"] for s in steps)


def test_video_alone_uses_acquire_local(tmp_path):
    touch(tmp_path, "v.mp4")
    plan = route(tmp_path)
    video = str(tmp_path.resolve() / "v.mp4")
    asr = [s for s in plan["steps"] if s["argv"][1:3] == ["acquire", "local"]]
    assert len(asr) == 1
    assert asr[0]["argv"] == ["tutor-any-lecture", "acquire", "local", "--file", video, "--unit", "<unit>"]
    assert asr[0]["gpu"] is True and asr[0]["network"] is True and asr[0]["runnable"] is True
    assert asr[0]["reads"] == [video]
    assert plan["files"]["video"] == [video]
    assert plan["questions"] == []


def test_slides_step_precedes_asr(tmp_path):
    touch(tmp_path / "a", "v.mp4", "a.pdf")
    assert kinds(route(tmp_path / "a")["steps"]) == [["slides", "--pdf"], ["acquire", "local"]]
    touch(tmp_path / "b", "v.srt", "a.pdf")
    assert kinds(route(tmp_path / "b")["steps"]) == [["acquire", "import"], ["slides", "--pdf"]]


def test_slide_source_precedence(tmp_path):
    touch(tmp_path / "a", "a.pptx", "1.jpg", "2.jpg", "3.jpg", "v.mp4")
    touch(tmp_path / "b", "1.jpg", "2.JPG", "3.png", "v.mp4")
    touch(tmp_path / "c", "1.jpg", "2.jpg", "v.mp4")
    touch(tmp_path / "d", "a.mp3")
    assert route(tmp_path / "a")["slide_source"] == "pptx"
    assert route(tmp_path / "b")["slide_source"] == "photos"
    assert route(tmp_path / "c")["slide_source"] == "keyframes"
    assert route(tmp_path / "d")["slide_source"] == "none"


def test_three_photos_plan_a_photo_step(tmp_path):
    folder = tmp_path / "课程 资料"
    touch(folder, "IMG_10.jpg", "img_2.JPG", "IMG_1.png", "v.mp4")
    root = folder.resolve()
    ordered = [str(root / n) for n in ("IMG_1.png", "img_2.JPG", "IMG_10.jpg")]

    def photo_step(plan):
        (step,) = [s for s in plan["steps"] if s["argv"][1:3] == ["slides", "--photos"]]
        return step

    plan = route(folder)
    assert plan["slide_source"] == "photos"
    assert kinds(plan["steps"]) == [["slides", "--photos"], ["acquire", "local"]]
    step = photo_step(plan)
    assert step == {
        "argv": ["tutor-any-lecture", "slides", "--photos", *ordered, "--unit", "<unit>"],
        "network": False, "gpu": False, "reads": ordered,
        "writes": ["<unit>/sources/slides/pages.json", "<unit>/sources/source.json"], "runnable": True,
    }

    touch(folder, "x.heic")
    plan = route(folder)
    assert plan["slide_source"] == "photos"
    again = photo_step(plan)
    assert again["argv"] == step["argv"] and again["reads"] == ordered
    assert str(root / "x.heic") not in again["reads"]
    assert str(root / "x.heic") in plan["files"]["images"]
    assert all(s["runnable"] for s in plan["steps"])


def test_deferred_step_not_runnable(tmp_path):
    # HEIC photos: a later task plans JPEG or PNG photos as a runnable step, never HEIC.
    touch(tmp_path, "1.heic", "2.heic", "3.heic", "v.srt")
    plan = route(tmp_path)
    deferred = [s for s in plan["steps"] if not s["runnable"]]
    assert plan["slide_source"] == "photos-deferred"
    assert len(deferred) == 1 and plan["steps"][-1] is deferred[0]
    assert deferred[0]["argv"] == ["tutor-any-lecture"]
    assert deferred[0]["reads"] == [str(tmp_path.resolve() / n) for n in ("1.heic", "2.heic", "3.heic")]
    assert deferred[0]["writes"] == []


def test_pptx_deck_is_planned(tmp_path):
    touch(tmp_path / "a", "v.srt", "deck.pptx")
    unit = tmp_path / "unit"
    plan = route(tmp_path / "a", unit)
    deck = str((tmp_path / "a").resolve() / "deck.pptx")
    paths = UnitPaths(unit.resolve())
    assert plan["slide_source"] == "pptx"
    assert kinds(plan["steps"]) == [["acquire", "import"], ["slides", "--pptx"]]
    slides = plan["steps"][1]
    assert slides["argv"] == ["tutor-any-lecture", "slides", "--pptx", deck, "--unit", str(unit.resolve())]
    assert slides["reads"] == [deck]
    assert slides["writes"] == [str(paths.pages), str(paths.source)]
    assert all(s["runnable"] for s in plan["steps"])
    assert plan["questions"] == []
    touch(tmp_path / "b", "v.mp4", "deck.pptx")
    assert kinds(route(tmp_path / "b")["steps"]) == [["slides", "--pptx"], ["acquire", "local"]]


def test_pdf_beats_pptx(tmp_path):
    touch(tmp_path, "a.pdf", "deck.pptx", "other.pptx", "v.srt")
    plan = route(tmp_path)
    root = tmp_path.resolve()
    assert plan["slide_source"] == "pdf"
    assert plan["files"]["slides"] == [str(root / n) for n in ("a.pdf", "deck.pptx", "other.pptx")]
    assert kinds(plan["steps"]) == [["acquire", "import"], ["slides", "--pdf"]]
    assert not any("--pptx" in s["argv"] for s in plan["steps"])
    assert plan["questions"] == []


def test_two_pptx_decks_ask(tmp_path):
    touch(tmp_path, "a.pptx", "b.pptx", "v.srt")
    plan = route(tmp_path)
    root = tmp_path.resolve()
    decks = [str(root / "a.pptx"), str(root / "b.pptx")]
    assert plan["slide_source"] == "pptx"
    assert [q["about"] for q in plan["questions"]] == ["pptx"]
    q = plan["questions"][0]
    assert q["text"] == ("More than one PowerPoint deck. Which one holds the lecture slides? When the slides are split "
                         "over several, save each as PDF and give them all to one slides --pdf, in their order.")
    assert q["candidates"] == decks
    assert q["argv"] == [["tutor-any-lecture", "slides", "--pptx", d, "--unit", "<unit>"] for d in decks]
    assert not any(s["argv"][1:2] == ["slides"] for s in plan["steps"])


def test_panopto_extract_routes_to_panopto(tmp_path):
    touch(tmp_path, "v.mp4")
    (tmp_path / "extract.json").write_bytes(fx("panopto", "plain.json").read_bytes())
    steps = route(tmp_path)["steps"]
    assert steps[0]["argv"][1:4] == ["acquire", "panopto", "--extract"]
    assert steps[0]["argv"][4] == str(tmp_path.resolve() / "extract.json")
    assert not any("transcribe" in s["argv"] for s in steps)
    assert not any(s["argv"][1:3] == ["acquire", "local"] for s in steps)


def test_tool_results_wrapper_routes_to_panopto(tmp_path):
    inner = fx("panopto", "plain.json").read_text(encoding="utf-8")
    wrapper = json.dumps([{"type": "text", "text": inner}], ensure_ascii=False)
    (tmp_path / "saved.json").write_text(wrapper, encoding="utf-8", newline="\n")
    assert kinds(route(tmp_path)["steps"]) == [["acquire", "panopto"]]


def test_whisper_json_is_imported(tmp_path):
    seg = {"start": 0.0, "end": 2.0, "text": "hello"}
    touch(tmp_path / "a")
    (tmp_path / "a" / "w.json").write_text(json.dumps({"segments": [seg]}), encoding="utf-8", newline="\n")
    touch(tmp_path / "b")
    (tmp_path / "b" / "w.json").write_text(json.dumps([seg]), encoding="utf-8", newline="\n")
    assert kinds(route(tmp_path / "a")["steps"]) == [["acquire", "import"]]
    assert kinds(route(tmp_path / "b")["steps"]) == [["acquire", "import"]]

    # a dict that has both a segments list and a transcript string is imported, not sent to panopto
    touch(tmp_path / "c")
    (tmp_path / "c" / "w.json").write_text(json.dumps({"segments": [seg], "transcript": "x"}), encoding="utf-8", newline="\n")
    assert kinds(route(tmp_path / "c")["steps"]) == [["acquire", "import"]]


def test_other_json_is_not_a_transcript(tmp_path):
    touch(tmp_path, "v.mp4", "empty.json")
    (tmp_path / "plan.json").write_text('{"course": "C", "unit": "U1"}\n', encoding="utf-8", newline="\n")
    (tmp_path / "list.json").write_text("[]\n", encoding="utf-8", newline="\n")
    plan = route(tmp_path)
    root = tmp_path.resolve()
    assert plan["files"]["transcript"] == []
    assert plan["files"]["other"] == [str(root / "empty.json"), str(root / "list.json"), str(root / "plan.json")]
    assert plan["questions"] == []
    assert any(s["argv"][1:3] == ["acquire", "local"] for s in plan["steps"])


def test_ambiguous_class_gets_question_not_step(tmp_path):
    touch(tmp_path / "a", "a.mp4", "b.mp3")
    plan = route(tmp_path / "a")
    root = (tmp_path / "a").resolve()
    assert [q["about"] for q in plan["questions"]] == ["media"]
    assert plan["questions"][0]["candidates"] == [str(root / "a.mp4"), str(root / "b.mp3")]
    assert not any(s["argv"][1:3] == ["acquire", "local"] for s in plan["steps"])
    assert plan["questions"][0]["argv"] == [
        ["tutor-any-lecture", "acquire", "local", "--file", str(root / "a.mp4"), "--unit", "<unit>"],
        ["tutor-any-lecture", "acquire", "local", "--file", str(root / "b.mp3"), "--unit", "<unit>"],
    ]

    touch(tmp_path / "b", "v.mp4", "x.srt", "y.vtt", "s1.pdf", "s2.pdf")
    plan = route(tmp_path / "b")
    root = (tmp_path / "b").resolve()
    assert [q["about"] for q in plan["questions"]] == ["transcript", "pdf"]
    assert plan["slide_source"] == "pdf"
    assert plan["steps"] == []
    # Task 25: the one recording in the folder gives each candidate import its duration.
    v = str(root / "v.mp4")
    assert plan["questions"][0]["argv"] == [
        ["tutor-any-lecture", "acquire", "import", "--file", str(root / "x.srt"), "--media", v, "--unit", "<unit>"],
        ["tutor-any-lecture", "acquire", "import", "--file", str(root / "y.vtt"), "--media", v, "--unit", "<unit>"],
    ]
    assert plan["questions"][1]["argv"] == [
        ["tutor-any-lecture", "slides", "--pdf", str(root / "s1.pdf"), "--unit", "<unit>"],
        ["tutor-any-lecture", "slides", "--pdf", str(root / "s2.pdf"), "--unit", "<unit>"],
    ]

    # a Panopto extract among the candidates keeps its own command in the parallel argv list
    touch(tmp_path / "c", "x.srt")
    (tmp_path / "c" / "extract.json").write_bytes(fx("panopto", "plain.json").read_bytes())
    plan = route(tmp_path / "c")
    root = (tmp_path / "c").resolve()
    assert plan["questions"][0]["candidates"] == [str(root / "extract.json"), str(root / "x.srt")]
    assert [a[1:3] for a in plan["questions"][0]["argv"]] == [["acquire", "panopto"], ["acquire", "import"]]
    assert plan["questions"][0]["argv"][0][4] == str(root / "extract.json")
    assert plan["steps"] == []


def test_unit_in_argv_and_writes(tmp_path):
    folder = tmp_path / "materials"
    touch(folder, "v.srt", "a.pdf")
    unit = tmp_path / "courses" / "C" / "U1"

    steps = route(folder)["steps"]
    assert all(s["argv"][s["argv"].index("--unit") + 1] == "<unit>" for s in steps)
    assert steps[0]["writes"] == ["<unit>/sources/transcript.json", "<unit>/sources/source.json"]
    assert steps[1]["writes"] == ["<unit>/sources/slides/pages.json", "<unit>/sources/source.json"]

    steps = route(folder, unit)["steps"]
    u = unit.resolve()
    assert all(s["argv"][s["argv"].index("--unit") + 1] == str(u) for s in steps)
    assert steps[0]["writes"] == [str(u / "sources" / "transcript.json"), str(u / "sources" / "source.json")]
    assert steps[1]["writes"] == [str(u / "sources" / "slides" / "pages.json"), str(u / "sources" / "source.json")]
    assert not unit.exists()


def test_slides_step_always_writes_source(tmp_path):
    # Task 25: slides --pdf records its digest in source.json, existing or not.
    touch(tmp_path, "v.srt", "a.pdf")
    steps = route(tmp_path)["steps"]
    assert steps[1]["writes"] == ["<unit>/sources/slides/pages.json", "<unit>/sources/source.json"]


def test_slides_first_may_write_source(tmp_path):
    touch(tmp_path, "a.pdf")
    plan = route(tmp_path)
    assert kinds(plan["steps"]) == [["slides", "--pdf"]]
    assert plan["steps"][0]["writes"] == ["<unit>/sources/slides/pages.json", "<unit>/sources/source.json"]


def test_missing_folder_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        route(tmp_path / "nope")
    assert main(["acquire", "route", "--folder", str(tmp_path / "nope"), "--unit", str(tmp_path / "unit")]) == 1


def test_cli_route_prints_plan(tmp_path, capsys):
    folder = tmp_path / "课程 资料" / "第1周"
    touch(folder, "v.mp4", "a.pdf")
    unit = tmp_path / "unit"
    assert main(["acquire", "route", "--folder", str(folder), "--unit", str(unit)]) == 0
    out = capsys.readouterr().out
    assert len(out.strip().splitlines()) == 1
    plan = json.loads(out)
    assert set(plan) == {"files", "folders", "slide_source", "steps", "questions"}
    assert plan["steps"][0]["argv"][:3] == ["tutor-any-lecture", "slides", "--pdf"]
    assert plan["steps"][0]["argv"][3] == str(folder.resolve() / "a.pdf")
    assert plan["steps"][0]["argv"][-1] == str(unit.resolve())
    assert not unit.exists()


def test_cli_route_requires_unit(tmp_path):
    with pytest.raises(SystemExit) as e:
        main(["acquire", "route", "--folder", str(tmp_path)])
    assert e.value.code == 2


def test_dot_files_and_subfolders_are_skipped(tmp_path):
    touch(tmp_path, ".hidden.srt", ".DS_Store", "a.pdf")
    touch(tmp_path / "sub", "v.mp4")
    (tmp_path / "x.srt").mkdir()   # a folder with a transcript suffix is still a folder
    plan = route(tmp_path)
    root = tmp_path.resolve()
    listed = [f for fs in plan["files"].values() for f in fs]
    assert listed == [str(root / "a.pdf")]
    assert plan["folders"] == [str(root / "sub"), str(root / "x.srt")]
    assert kinds(plan["steps"]) == [["slides", "--pdf"]]
    assert plan["questions"] == []


def test_panopto_step_writes_include_chapters(tmp_path):
    (tmp_path / "extract.json").write_bytes(fx("panopto", "plain.json").read_bytes())
    steps = route(tmp_path)["steps"]
    assert kinds(steps) == [["acquire", "panopto"]]
    assert steps[0]["writes"] == [
        "<unit>/sources/transcript.json", "<unit>/sources/chapters.json", "<unit>/sources/source.json",
    ]


def test_deferred_steps_read_their_files(tmp_path):
    touch(tmp_path / "photos", "1.jpg", "2.png", "3.heic", "v.mp4")
    touch(tmp_path / "frames", "a.mp4", "b.mkv", "c.mp3", "x.srt")
    photos = route(tmp_path / "photos")
    frames = route(tmp_path / "frames")
    p_root, f_root = (tmp_path / "photos").resolve(), (tmp_path / "frames").resolve()
    assert photos["slide_source"] == "photos-deferred" and frames["slide_source"] == "keyframes"
    p_deferred = [s for s in photos["steps"] if not s["runnable"]]
    assert len(p_deferred) == 1
    assert p_deferred[0]["reads"] == [str(p_root / n) for n in ("1.jpg", "2.png", "3.heic")]
    # Key frames come from video files only, never from audio: two videos ask which one.
    assert [q["about"] for q in frames["questions"]] == ["video"]
    assert frames["questions"][0]["candidates"] == [str(f_root / "a.mp4"), str(f_root / "b.mkv")]
    assert all(s["runnable"] for s in frames["steps"])


def test_no_media_question_when_transcript_exists(tmp_path):
    touch(tmp_path, "a.mp4", "b.mp4", "c.mp3", "x.srt")
    plan = route(tmp_path)
    root = tmp_path.resolve()
    assert [q["about"] for q in plan["questions"]] == ["video"]
    assert plan["questions"][0]["candidates"] == [str(root / "a.mp4"), str(root / "b.mp4")]
    assert kinds(plan["steps"])[0] == ["acquire", "import"]
    assert not any(s["argv"][1:3] == ["acquire", "local"] for s in plan["steps"])


# ---- Task 25: media for the import, unsafe names ---------------------------------


def test_import_step_carries_the_media_file(tmp_path):
    touch(tmp_path, "v.mp4", "v.srt")
    root = tmp_path.resolve()
    step = route(tmp_path)["steps"][0]
    assert step["argv"] == [
        "tutor-any-lecture", "acquire", "import", "--file", str(root / "v.srt"),
        "--media", str(root / "v.mp4"), "--unit", "<unit>",
    ]
    assert step["reads"] == [str(root / "v.srt"), str(root / "v.mp4")]

    # Two recordings: which one is unknown, so no --media.
    touch(tmp_path / "two", "a.mp4", "b.m4a", "x.srt")
    assert "--media" not in route(tmp_path / "two")["steps"][0]["argv"]
    # A Panopto extract takes no --media.
    touch(tmp_path / "pan", "v.mp4")
    (tmp_path / "pan" / "extract.json").write_bytes(fx("panopto", "plain.json").read_bytes())
    assert "--media" not in route(tmp_path / "pan")["steps"][0]["argv"]


@pytest.mark.skipif(sys.platform == "win32", reason="these characters are not allowed in Windows file names")
def test_unsafe_file_names_are_not_planned(tmp_path):
    touch(tmp_path, "$(touch x).mp4", "ok.vtt")
    plan = route(tmp_path)
    root = tmp_path.resolve()
    odd = str(root / "$(touch x).mp4")
    assert [s["argv"][1:5] for s in plan["steps"]] == [["acquire", "import", "--file", str(root / "ok.vtt")]]
    assert not any(odd in s["argv"] or odd in s["reads"] for s in plan["steps"])
    assert plan["files"]["other"] == [odd] and plan["files"]["video"] == []
    assert [q["about"] for q in plan["questions"]] == ["unsafe-name"]
    q = plan["questions"][0]
    assert q["candidates"] == [odd]
    assert q["text"] == ("These file names contain characters that are unsafe on a command line; "
                         "rename them, then run the route again.")


@pytest.mark.skipif(sys.platform == "win32", reason="these characters are not allowed in Windows file names")
@pytest.mark.parametrize("name", ["a`b`.srt", 'q"x.pdf', "back\\slash.mp3", "semi;colon.vtt", "pipe|x.mp4",
                                  "amp&x.mp4", "lt<x.mp4", "gt>x.mp4", "tab\tx.srt"])
def test_each_unsafe_character_is_caught(tmp_path, name):
    touch(tmp_path, name)
    plan = route(tmp_path)
    assert plan["steps"] == [] and plan["files"]["other"] == [str(tmp_path.resolve() / name)]
    assert [q["about"] for q in plan["questions"]] == ["unsafe-name"]


# ---- Task 10b: a .txt or .docx is a transcript only with time stamps --------------

TEAMS_HEADER_LINES = [
    "Lecture 3 - Discounting",
    "November 3, 2026, 2:00PM",
    "Alice Smith started transcription",
    "Alice Smith\t0:03",
    "Welcome to the course.",
    "Alice Smith   1:02",
    "Today we cover discounting",
    "and why it matters.",
    "Speaker 2   1:02:03",
    "What rate do we use?",
    "Alice Smith stopped transcription",
]


def import_steps(plan):
    # local helper: the planned acquire import steps
    return [s for s in plan["steps"] if s["argv"][1:3] == ["acquire", "import"]]


def test_unstamped_txt_is_not_a_transcript(tmp_path):
    touch(tmp_path / "a", "lecture.srt")
    (tmp_path / "a" / "notes.txt").write_text("Reading list\nChapter 2\n", encoding="utf-8", newline="\n")
    plan = route(tmp_path / "a")
    root = (tmp_path / "a").resolve()
    assert plan["files"]["transcript"] == [str(root / "lecture.srt")]
    assert plan["files"]["other"] == [str(root / "notes.txt")]
    assert plan["questions"] == []
    steps = import_steps(plan)
    assert len(steps) == 1 and steps[0]["argv"][4] == str(root / "lecture.srt")

    touch(tmp_path / "b")
    (tmp_path / "b" / "notes.txt").write_text("Reading list\nChapter 2\n", encoding="utf-8", newline="\n")
    plan = route(tmp_path / "b")
    assert plan["steps"] == [] and plan["slide_source"] == "none"

    # A note that names a clock time: the recording is still the lecture.
    touch(tmp_path / "c", "lecture.mp4")
    (tmp_path / "c" / "notes.txt").write_text(
        "Week 3\nClass starts at 10:30\nRead chapter 2\n", encoding="utf-8", newline="\n")
    plan = route(tmp_path / "c")
    root = (tmp_path / "c").resolve()
    assert plan["files"]["transcript"] == []
    assert plan["files"]["other"] == [str(root / "notes.txt")]
    assert ["acquire", "local"] in kinds(plan["steps"])


def test_stamped_txt_is_a_transcript(tmp_path):
    touch(tmp_path / "a")
    (tmp_path / "a" / "stamped.txt").write_bytes(fx("transcripts", "stamped.txt").read_bytes())
    touch(tmp_path / "b")
    (tmp_path / "b" / "bom.txt").write_bytes(b"\xef\xbb\xbf[0:00] a\r\n")
    for folder, name in (("a", "stamped.txt"), ("b", "bom.txt")):
        plan = route(tmp_path / folder)
        assert plan["files"]["transcript"] == [str((tmp_path / folder).resolve() / name)]
        assert kinds(plan["steps"]) == [["acquire", "import"]]


def test_zoom_txt_is_a_transcript(tmp_path):
    (tmp_path / "zoom.txt").write_text(
        "[Alice Smith] 00:00:03\nWelcome to the course.\n", encoding="utf-8", newline="\n"
    )
    plan = route(tmp_path)
    zoom = str(tmp_path.resolve() / "zoom.txt")
    assert plan["files"]["transcript"] == [zoom]
    assert [s["argv"] for s in plan["steps"]] == [
        ["tutor-any-lecture", "acquire", "import", "--file", zoom, "--unit", "<unit>"],
    ]
    assert plan["questions"] == []


@pytest.mark.parametrize("text", [
    "1\n00:00:01,000 --> 00:00:02,000\nHello\n",
    "WEBVTT\n\n00:01.000 --> 00:02.000\nHello\n",
], ids=["srt", "vtt"])
def test_captions_saved_as_txt_are_transcripts(tmp_path, text):
    (tmp_path / "captions.txt").write_text(text, encoding="utf-8", newline="\n")
    plan = route(tmp_path)
    captions = str(tmp_path.resolve() / "captions.txt")
    assert plan["files"]["transcript"] == [captions]
    assert [s["argv"] for s in plan["steps"]] == [
        ["tutor-any-lecture", "acquire", "import", "--file", captions, "--unit", "<unit>"],
    ]


def test_docx_is_a_transcript_only_with_time_stamps(tmp_path):
    make_docx(tmp_path, TEAMS_HEADER_LINES, name="Lecture 3.docx")
    make_docx(tmp_path, ["Week 3 reading list"], name="handout.docx")
    (tmp_path / "empty.docx").write_bytes(b"")
    plan = route(tmp_path)
    root = tmp_path.resolve()
    lecture = str(root / "Lecture 3.docx")
    assert plan["files"]["transcript"] == [lecture]
    assert plan["files"]["other"] == [str(root / "empty.docx"), str(root / "handout.docx")]
    assert [s["argv"] for s in plan["steps"]] == [
        ["tutor-any-lecture", "acquire", "import", "--file", lecture, "--unit", "<unit>"],
    ]
    assert plan["questions"] == []


TIMETABLE = ["Monday", "09:00", "Lecture, Room 1", "11:00", "Seminar, Room 2"]


@pytest.mark.parametrize("lines", [
    TIMETABLE,
    ["Alice Smith 09:00", "Lecture", "[Bob Jones] 11:00", "Seminar", "Room change: 1 --> 2"],
], ids=["alone", "after a name"])
@pytest.mark.parametrize("name", ["timetable.docx", "timetable.txt"])
def test_a_timetable_is_not_a_transcript(tmp_path, name, lines):
    touch(tmp_path, "lecture.mp4")
    if name.endswith(".docx"):
        make_docx(tmp_path, lines, name=name)
    else:
        (tmp_path / name).write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    plan = route(tmp_path)
    assert plan["files"]["transcript"] == []
    assert plan["files"]["other"] == [str(tmp_path.resolve() / name)]
    assert ["acquire", "local"] in kinds(plan["steps"])
    assert import_steps(plan) == []


@pytest.mark.parametrize("lines", [
    ["0:00", "welcome", "0:04", "to the course"],
    ["4:59", "we start late"],
    ["[09:00] welcome back", "[11:00] to the course"],
    ["0:9:0.000 --> 0:9:4.000", "Alice Smith", "welcome back"],
    ["00:09:00,000 --> 00:09:04,000", "welcome back"],
], ids=["times alone", "just under five minutes", "stamps", "ranges", "captions"])
@pytest.mark.parametrize("suffix", [".docx", ".txt"])
def test_a_transcript_stays_one(tmp_path, lines, suffix):
    if suffix == ".docx":
        make_docx(tmp_path, lines, name="t.docx")
    else:
        (tmp_path / "t.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    plan = route(tmp_path)
    assert plan["files"]["transcript"] == [str(tmp_path.resolve() / f"t{suffix}")]
    assert kinds(plan["steps"]) == [["acquire", "import"]]


@pytest.mark.parametrize("suffix", [".docx", ".txt"])
def test_a_zoom_file_with_times_of_day_is_a_transcript(tmp_path, suffix):
    lines = ["[Alice Smith] 14:02:33", "Welcome to the lecture.", "[iPhone] 14:02:40", "Can you hear me?"]
    if suffix == ".docx":
        make_docx(tmp_path, lines, name="zoom.docx")
    else:
        (tmp_path / "zoom.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    plan = route(tmp_path)
    assert plan["files"]["transcript"] == [str(tmp_path.resolve() / f"zoom{suffix}")]
    assert plan["files"]["other"] == []
    assert kinds(plan["steps"]) == [["acquire", "import"]]


# ---- Task 13: key frames for a video without slides -------------------------------


def test_video_without_slides_plans_keyframes(tmp_path):
    touch(tmp_path / "a", "v.mp4")
    plan = route(tmp_path / "a")
    video = str((tmp_path / "a").resolve() / "v.mp4")
    assert plan["slide_source"] == "keyframes"
    assert kinds(plan["steps"]) == [["keyframes", "--video"], ["acquire", "local"]]
    assert plan["steps"][0] == {
        "argv": ["tutor-any-lecture", "keyframes", "--video", video, "--unit", "<unit>"],
        "network": False, "gpu": False, "reads": [video],
        "writes": ["<unit>/sources/slides/pages.json", "<unit>/sources/keyframes"], "runnable": True,
    }
    assert plan["questions"] == []

    unit = tmp_path / "unit"
    step = route(tmp_path / "a", unit)["steps"][0]
    paths = UnitPaths(unit.resolve())
    assert step["argv"][-1] == str(unit.resolve())
    assert step["writes"] == [str(paths.pages), str(paths.keyframes)]
    assert not unit.exists()

    touch(tmp_path / "b", "v.mp4", "v.srt")
    assert kinds(route(tmp_path / "b")["steps"]) == [["acquire", "import"], ["keyframes", "--video"]]
    touch(tmp_path / "c", "v.mp4", "a.pdf")
    plan = route(tmp_path / "c")
    assert plan["slide_source"] == "pdf"
    assert not any(s["argv"][1:2] == ["keyframes"] for s in plan["steps"])


def test_several_videos_ask_which_shows_the_slides(tmp_path):
    touch(tmp_path, "a.mp4", "b.mkv", "c.mp3", "x.srt")
    plan = route(tmp_path)
    root = tmp_path.resolve()
    videos = [str(root / "a.mp4"), str(root / "b.mkv")]
    assert plan["slide_source"] == "keyframes"
    assert [q["about"] for q in plan["questions"]] == ["video"]
    q = plan["questions"][0]
    assert q["text"] == ("More than one video file. Which one shows the lecture's slides or board? "
                         "When the lecture is split over several, make one unit for each.")
    assert q["candidates"] == videos
    assert q["argv"] == [["tutor-any-lecture", "keyframes", "--video", v, "--unit", "<unit>"] for v in videos]
    assert not any(s["argv"][1:2] == ["keyframes"] for s in plan["steps"])
    assert all(s["runnable"] for s in plan["steps"])

    # No transcript: the media question comes first, then the video question.
    touch(tmp_path / "no-transcript", "a.mp4", "b.mkv")
    plan = route(tmp_path / "no-transcript")
    assert [q["about"] for q in plan["questions"]] == ["media", "video"]


# ---- Task 20n: what the route passes over is named --------------------------------

def test_visible_subfolders_are_named_and_not_opened(tmp_path):
    folder = tmp_path / "课程 资料" / "第1周"
    touch(folder, "a.pdf")
    assert route(folder)["folders"] == []
    for name in ("slides", "Old 旧", ".git"):
        touch(folder / name, "deck.ppt", "b.pdf")
    plan = route(folder)
    assert plan["folders"] == [str(folder.resolve() / name) for name in ("Old 旧", "slides")]
    assert plan["questions"] == [] and kinds(plan["steps"]) == [["slides", "--pdf"]]


OLD_DECKS = ["a.PPT", "b.pps", "c.key", "d.Odp", "e.pptm", "f.ppsx"]
OLD_DECK_TEXT = "These decks cannot be read as they are. Save each as PDF, then run the route again."


@pytest.mark.parametrize("readable, step", [
    ([], []), (["w.pdf"], [["slides", "--pdf"]]), (["w.pptx"], [["slides", "--pptx"]])])
def test_decks_that_cannot_be_read_are_asked_about(tmp_path, readable, step):
    touch(tmp_path, *OLD_DECKS, "notes.md", *readable)
    plan = route(tmp_path)
    root = tmp_path.resolve()
    decks = [str(root / name) for name in OLD_DECKS]
    assert plan["questions"] == [{"about": "old-deck", "candidates": decks, "argv": [], "text": OLD_DECK_TEXT}]
    assert plan["files"]["other"] == [*decks, str(root / "notes.md")]
    assert kinds(plan["steps"]) == step


def test_a_keynote_deck_saved_as_a_package_is_a_deck(tmp_path):
    touch(tmp_path / "talk.key", "index.xml")
    plan = route(tmp_path)
    deck = str(tmp_path.resolve() / "talk.key")
    assert [q["candidates"] for q in plan["questions"]] == [[deck]]
    assert plan["files"]["other"] == [deck] and plan["folders"] == []


def test_questions_about_several_files_say_what_to_do_with_all(tmp_path):
    each = "When the lecture is split over several, make one unit for each."
    texts = {
        ("a.pdf", "b.pdf"): {"pdf": "More than one PDF. Which one holds the lecture slides? When the slides are split "
                                    "over several, give them all to one --pdf, in their order."},
        ("a.srt", "b.vtt"): {"transcript": f"More than one transcript file. Which one belongs to this lecture? {each}"},
        ("a.mp4", "b.mov"): {
            "media": f"More than one video or audio file. Which one is the lecture recording? {each}",
            "video": f"More than one video file. Which one shows the lecture's slides or board? {each}"},
    }
    for k, (names, expected) in enumerate(texts.items()):
        touch(tmp_path / str(k), *names)
        assert {q["about"]: q["text"] for q in route(tmp_path / str(k))["questions"]} == expected
