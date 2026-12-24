import dataclasses
import hashlib
import json
import shutil
from pathlib import Path

import pytest

from conftest import fx
from fixtures.make_pdf import make_pdf
from tutor_any_lecture import ffmpeg
from tutor_any_lecture.acquire.importer import import_transcript
from tutor_any_lecture.cli import main
from tutor_any_lecture.slides import extract_pdf
from tutor_any_lecture.source import SourceInfo, sha256_file
from tutor_any_lecture.transcript import AcquireError, Segment, Transcript, parse_vtt
from tutor_any_lecture.unit import UnitPaths


def slides_only_info():
    return SourceInfo(
        kind="slides-only", title="deck", url=None, platform=None, duration=None, lecture_language=None,
        acquisition="slides", health={}, tool_versions={}, inputs_sha256={},
    )


def no_times(name):
    return (
        f"{name} holds no times that can be read: export the transcript as VTT or SRT, or as text whose lines "
        "start with a time in brackets such as [1:05], or use the recording"
    )


def test_import_refuses_overwrite(tmp_path):
    unit = tmp_path / "课程 资料" / "第1周"
    import_transcript(fx("transcripts", "cues.vtt"), unit, None, False)
    with pytest.raises(FileExistsError):
        import_transcript(fx("transcripts", "cues.vtt"), unit, None, False)
    assert UnitPaths(unit).transcript.exists()


def test_import_writes_contract_files(tmp_path):
    src = fx("transcripts", "stamped.txt")
    h = import_transcript(src, tmp_path, None, False)
    u = UnitPaths(tmp_path)
    t = Transcript.from_json(u.transcript)
    s = json.loads(u.source.read_text(encoding="utf-8"))
    assert h.ok and not h.duration_known
    assert t.language is None and len(t.segments) == 4 and t.segments[-1].end == 3728.0
    assert s["kind"] == "transcript" and s["acquisition"] == "import" and s["title"] == "stamped"
    assert s["lecture_language"] is None and s["duration"] is None and s["url"] is None
    assert s["health"] == dataclasses.asdict(h)
    assert s["inputs_sha256"] == {"stamped.txt": sha256_file(src)}


def test_import_whisper_json_language_is_null(tmp_path):
    import_transcript(fx("transcripts", "whisper.json"), tmp_path, None, False)
    t = Transcript.from_json(UnitPaths(tmp_path).transcript)
    assert t.language is None and len(t.segments) == 2 and t.segments[0].words[0]["word"] == " Compound"


def test_import_replaces_slides_only_source(tmp_path):
    u = UnitPaths(tmp_path)
    slides_only_info().write(u.source)
    import_transcript(fx("transcripts", "cues.vtt"), tmp_path, None, False)
    assert SourceInfo.read(u.source).kind == "transcript"


def test_source_info_round_trip_and_value_sets(tmp_path):
    info = slides_only_info()
    p = tmp_path / "sources" / "source.json"
    info.write(p)
    assert SourceInfo.read(p) == info and SourceInfo.read(p).lecture_date is None
    with pytest.raises(ValueError):
        dataclasses.replace(info, acquisition="none")
    with pytest.raises(ValueError):
        dataclasses.replace(info, kind="slides")


def test_sha256_file_matches_hashlib(tmp_path):
    data = b"ab" * 600_000  # 1.2 MB, so more than one 1 MiB chunk
    p = tmp_path / "blob.bin"
    p.write_bytes(data)
    assert sha256_file(p) == hashlib.sha256(data).hexdigest()


def test_import_makes_no_slides_folder(tmp_path):
    unit = tmp_path / "unit"
    import_transcript(fx("transcripts", "cues.vtt"), unit, None, False)
    assert (unit / "sources").is_dir()
    assert not (unit / "sources" / "slides").exists()
    # The slides command makes the folder itself when it writes into it.
    extract_pdf(make_pdf(tmp_path, ["Compound interest\n1/1"]), unit)
    assert (unit / "sources" / "slides" / "pages.json").is_file()


def test_cli_import_spaced_cjk_path(tmp_path, capsys):
    folder = tmp_path / "课程 资料"
    folder.mkdir()
    f = folder / "cues.vtt"
    shutil.copyfile(fx("transcripts", "cues.vtt"), f)
    unit = folder / "第1周"
    assert main(["acquire", "import", "--file", str(f), "--unit", str(unit)]) == 0
    assert UnitPaths(unit).transcript.exists()
    out = capsys.readouterr().out
    obj = json.loads(out)
    assert len(out.splitlines()) == 1 and set(obj) == {"status", "health", "warning"}
    assert obj["status"] == "ok" and obj["health"]["ok"] is True and obj["health"]["duration_known"] is False


NO_LENGTH_WARNING = (
    "health partly checked: the lecture length is unknown, so coverage, spot checks and overrun were not measured"
)


def test_import_without_a_length_warns(tmp_path, capsys):
    argv = ["acquire", "import", "--file", str(fx("transcripts", "cues.vtt")), "--unit", str(tmp_path / "a")]
    assert main(argv) == 0
    obj = json.loads(capsys.readouterr().out)
    assert obj["status"] == "ok" and obj["health"]["length_basis"] == "none"
    assert obj["warning"] == NO_LENGTH_WARNING

    argv = ["acquire", "import", "--file", str(fx("transcripts", "cues.vtt")), "--unit", str(tmp_path / "b"),
            "--duration", "600"]
    assert main(argv) == 1
    obj = json.loads(capsys.readouterr().out)
    assert obj["status"] == "unhealthy" and obj["health"]["length_basis"] == "lecture"
    assert "warning" not in obj


def test_cli_import_unhealthy_exit_1(tmp_path, capsys):
    unit = tmp_path / "u"
    argv = ["acquire", "import", "--file", str(fx("transcripts", "cues.vtt")), "--unit", str(unit), "--duration", "600"]
    code = main(argv)
    obj = json.loads(capsys.readouterr().out)
    assert code == 1 and obj["status"] == "unhealthy"
    assert obj["health"]["coverage"] < 0.9 and obj["health"]["spots_ok"] is False
    assert UnitPaths(unit).transcript.exists() and UnitPaths(unit).source.exists()


def test_cli_import_empty_is_error(tmp_path, capsys):
    f = tmp_path / "plain.txt"
    f.write_text("no time stamps here\n", encoding="utf-8", newline="\n")
    unit = tmp_path / "u"
    code = main(["acquire", "import", "--file", str(f), "--unit", str(unit)])
    assert code == 1
    assert json.loads(capsys.readouterr().out) == {"status": "error", "message": no_times("plain.txt")}
    assert not UnitPaths(unit).transcript.exists() and not UnitPaths(unit).source.exists()


def test_cli_import_names_times_it_cannot_read(tmp_path, capsys):
    # The file has times, in a layout the parser does not read: the sentence is true of it too.
    code, out, unit = run_import_of_bad_file(
        tmp_path, capsys, "stamps.txt", b"0:00 welcome\n0:15 second line\n")
    assert code == 1
    assert json.loads(out) == {"status": "error", "message": no_times("stamps.txt")}
    assert not UnitPaths(unit).transcript.exists() and not UnitPaths(unit).source.exists()


def test_no_document_quotes_the_old_sentence():
    root = Path(__file__).resolve().parent.parent
    documents = sorted((root / "skills").rglob("*.md"))
    modules = sorted((root / "src").rglob("*.py"))
    assert documents and modules
    old = "no timed segments found"
    assert [p.name for p in documents if f"{old}`" in p.read_text(encoding="utf-8")] == []
    assert [p.name for p in modules if old in p.read_text(encoding="utf-8")] == []
    adapter = root / "skills" / "tutor-any-lecture" / "references" / "adapters" / "import.md"
    assert "holds no times that can be read" in adapter.read_text(encoding="utf-8")


def test_cli_import_refuses_then_force(tmp_path, capsys):
    unit = tmp_path / "u"
    argv = ["acquire", "import", "--file", str(fx("transcripts", "cues.vtt")), "--unit", str(unit)]
    assert main(argv) == 0
    capsys.readouterr()
    assert main(argv) == 3
    captured = capsys.readouterr()
    assert captured.out == "" and "--force" in captured.err
    assert main(argv + ["--force"]) == 0


def test_cli_bare_acquire_is_usage(capsys):
    assert main(["acquire"]) == 2
    assert capsys.readouterr().err.startswith("usage:")


def test_import_guard_fires_before_input_is_read(tmp_path):
    unit = tmp_path / "u"
    import_transcript(fx("transcripts", "cues.vtt"), unit, None, False)
    with pytest.raises(FileExistsError):
        import_transcript(tmp_path / "missing.srt", unit, None, False)


@pytest.mark.parametrize("value", ["0", "-5", "nan", "inf", "abc"])
def test_cli_duration_must_be_positive(tmp_path, value):
    folder = tmp_path / "课程 资料"
    folder.mkdir()
    f = folder / "cues.vtt"
    shutil.copyfile(fx("transcripts", "cues.vtt"), f)
    unit = folder / "第1周"
    with pytest.raises(SystemExit) as exc:
        main(["acquire", "import", "--file", str(f), "--unit", str(unit), "--duration", value])
    assert exc.value.code == 2
    assert not UnitPaths(unit).transcript.exists()


def assert_error_json(out):
    """Local helper: stdout is exactly one line, a JSON object with status error and a message."""
    lines = out.splitlines()
    assert len(lines) == 1
    obj = json.loads(lines[0])
    assert isinstance(obj, dict) and obj["status"] == "error"
    assert isinstance(obj["message"], str) and obj["message"].strip() != ""


def run_import_of_bad_file(tmp_path, capsys, name, data):
    """Local helper: import a bad file from a spaced CJK folder; returns (code, stdout, unit)."""
    folder = tmp_path / "课程 资料"
    folder.mkdir()
    f = folder / name
    f.write_bytes(data)
    unit = folder / "第1周"
    code = main(["acquire", "import", "--file", str(f), "--unit", str(unit)])
    return code, capsys.readouterr().out, unit


def test_cli_import_malformed_json_is_error_json(tmp_path, capsys):
    code, out, unit = run_import_of_bad_file(tmp_path, capsys, "bad.json", "{not json".encode("utf-8"))
    assert code == 1
    assert_error_json(out)
    assert not UnitPaths(unit).transcript.exists()


def test_cli_import_non_utf8_is_error_json(tmp_path, capsys):
    code, out, unit = run_import_of_bad_file(tmp_path, capsys, "bad.srt", b"\xff\xfe\x00\x01")
    assert code == 1
    assert_error_json(out)
    assert not UnitPaths(unit).transcript.exists()


def test_cli_import_json_without_end_is_error_json(tmp_path, capsys):
    data = json.dumps([{"start": 0, "text": "a"}]).encode("utf-8")
    code, out, unit = run_import_of_bad_file(tmp_path, capsys, "w.json", data)
    assert code == 1
    assert_error_json(out)
    assert not UnitPaths(unit).transcript.exists()


def test_cli_import_missing_file_is_error_json(tmp_path, capsys):
    unit = tmp_path / "u"
    code = main(["acquire", "import", "--file", str(tmp_path / "missing.srt"), "--unit", str(unit)])
    assert code == 1
    assert_error_json(capsys.readouterr().out)
    assert not UnitPaths(unit).transcript.exists()


def test_cli_import_directory_as_file_is_error_json(tmp_path, capsys):
    folder = tmp_path / "lecture.srt"
    folder.mkdir()
    unit = tmp_path / "u"
    code = main(["acquire", "import", "--file", str(folder), "--unit", str(unit)])
    assert code == 1
    assert_error_json(capsys.readouterr().out)
    assert not UnitPaths(unit).transcript.exists()


# ---- Task 25: slide digest, media duration -------------------------------------


def test_import_keeps_the_slide_digest(tmp_path):
    unit = tmp_path / "unit"
    pdf = make_pdf(tmp_path, ["Compound interest\n1/1"])
    extract_pdf(pdf, unit)
    src = fx("transcripts", "cues.vtt")
    import_transcript(src, unit, None, False)
    info = SourceInfo.read(UnitPaths(unit).source)
    assert info.kind == "transcript"
    assert info.inputs_sha256 == {"cues.vtt": sha256_file(src), "slides.pdf": sha256_file(pdf)}
    # A forced re-import replaces source.json again and still carries the deck's entry.
    import_transcript(src, unit, None, True)
    assert SourceInfo.read(UnitPaths(unit).source).inputs_sha256 == info.inputs_sha256


def fake_probe(monkeypatch, seconds):
    """Local helper: ffmpeg's duration probe returns ``seconds``; the probed paths are recorded."""
    probed = []

    def probe(path):
        probed.append(path)
        return seconds

    monkeypatch.setattr(ffmpeg, "media_duration", probe)
    return probed


def test_import_reads_duration_from_media(monkeypatch, tmp_path, capsys):
    probed = fake_probe(monkeypatch, 600.0)
    media = tmp_path / "课程 资料" / "lecture.mp4"
    media.parent.mkdir()
    media.write_bytes(b"")
    unit = tmp_path / "u"
    h = import_transcript(fx("transcripts", "cues.vtt"), unit, None, False, media=media)
    assert probed == [media]
    assert h.duration_known and not h.ok   # cues.vtt covers far less than 600 s
    assert SourceInfo.read(UnitPaths(unit).source).duration == 600.0

    argv = ["acquire", "import", "--file", str(fx("transcripts", "cues.vtt")), "--unit", str(unit),
            "--media", str(media), "--force"]
    assert main(argv) == 1
    obj = json.loads(capsys.readouterr().out)
    assert obj["status"] == "unhealthy" and obj["health"]["duration_known"] is True
    assert probed[-1] == media


def test_unreadable_media_is_acquire_error(monkeypatch, tmp_path, capsys):
    fake_probe(monkeypatch, None)
    media = tmp_path / "broken.mp4"
    media.write_bytes(b"not media")
    unit = tmp_path / "u"
    with pytest.raises(AcquireError):
        import_transcript(fx("transcripts", "cues.vtt"), unit, None, False, media=media)
    assert not UnitPaths(unit).transcript.exists()
    assert main(["acquire", "import", "--file", str(fx("transcripts", "cues.vtt")), "--unit", str(unit),
                 "--media", str(media)]) == 1
    assert_error_json(capsys.readouterr().out)


def test_cli_import_media_and_duration_conflict(monkeypatch, tmp_path):
    probed = fake_probe(monkeypatch, 600.0)
    media = tmp_path / "lecture.mp4"
    media.write_bytes(b"")
    unit = tmp_path / "u"
    with pytest.raises(SystemExit) as exc:
        main(["acquire", "import", "--file", str(fx("transcripts", "cues.vtt")), "--unit", str(unit),
              "--media", str(media), "--duration", "600"])
    assert exc.value.code == 2
    assert probed == [] and not unit.exists()


# ---- Task 10b: the files acquire import reads ------------------------------------

IMPORT_ACCEPTS = (
    "acquire import reads .srt, .vtt, .json (Whisper segments), .txt (lines stamped [m:ss], or a Zoom transcript) "
    "and .docx (a Teams transcript)"
)


@pytest.mark.parametrize("name", ["slides.pdf", "notes.md", "transcript", "talk.doc"])
def test_cli_import_names_what_it_reads(tmp_path, capsys, name):
    code, out, unit = run_import_of_bad_file(tmp_path, capsys, name, b"%PDF\x89\x00")
    assert code == 1
    assert out == json.dumps({"status": "error", "message": f"{name} is not a transcript file: {IMPORT_ACCEPTS}"}) + "\n"
    assert not UnitPaths(unit).transcript.exists()


def test_cli_import_non_utf8_names_the_fix(tmp_path, capsys):
    code, out, unit = run_import_of_bad_file(tmp_path, capsys, "bad.srt", b"\xff\xfe\x00\x01")
    assert code == 1
    assert json.loads(out) == {
        "status": "error", "message": f"bad.srt is not UTF-8 text: save it as UTF-8 ({IMPORT_ACCEPTS})",
    }
    assert not UnitPaths(unit).transcript.exists()


def test_cli_import_json_messages(tmp_path, capsys):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    code, out, unit = run_import_of_bad_file(tmp_path / "a", capsys, "bad.json", b"{not json")
    assert code == 1
    assert json.loads(out) == {"status": "error", "message": f"bad.json is not valid JSON: {IMPORT_ACCEPTS}"}
    assert not UnitPaths(unit).transcript.exists()

    code, out, unit = run_import_of_bad_file(tmp_path / "b", capsys, "extract.json", b'{"title": "x"}')
    assert code == 1
    assert json.loads(out) == {
        "status": "error", "message": f"extract.json holds no Whisper segments: {IMPORT_ACCEPTS}",
    }
    assert not UnitPaths(unit).transcript.exists()


# ---- Rolling captions ------------------------------------------------------------

# YouTube automatic-caption shape: a single-space payload line, <c> and
# timestamp tags, 10 ms filler cues, two-line rolling cues. Built from a list
# so the single-space lines survive editors.
YT_AUTO_VTT = "\n".join([
    "WEBVTT",
    "Kind: captions",
    "Language: en",
    "",
    "00:00:00.160 --> 00:00:02.389 align:start position:0%",
    " ",
    "hello<00:00:00.480><c> and</c><00:00:00.960><c> welcome</c><00:00:01.440><c> back</c>",
    "",
    "00:00:02.389 --> 00:00:02.399 align:start position:0%",
    "hello and welcome back",
    " ",
    "",
    "00:00:02.399 --> 00:00:04.710 align:start position:0%",
    "hello and welcome back",
    "today<00:00:02.880><c> we</c><00:00:03.360><c> study</c><00:00:03.840><c> graphs</c>",
    "",
    "00:00:04.710 --> 00:00:04.720 align:start position:0%",
    "today we study graphs",
    " ",
    "",
    "00:00:04.720 --> 00:00:07.000 align:start position:0%",
    "today we study graphs",
    "first<00:00:05.200><c> the</c><00:00:05.680><c> shortest</c><00:00:06.160><c> path</c>",
    "",
    "00:00:07.000 --> 00:00:07.010 align:start position:0%",
    "first the shortest path",
    " ",
    "",
])


def texts_of(tmp_path, name, content, **options):
    """Local helper: the texts of ``content``, imported as the file ``name``."""
    file = tmp_path / name
    file.write_text(content, encoding="utf-8", newline="\n")
    import_transcript(file, tmp_path / "unit", None, True, **options)
    return [s.text for s in Transcript.from_json(UnitPaths(tmp_path / "unit").transcript).segments]


def as_srt(segments):
    """Local helper: ``segments`` written as an SRT file."""
    def at(seconds):
        ms = round(seconds * 1000)
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"

    return "\n".join(f"{n}\n{at(s.start)} --> {at(s.end)}\n{s.text}\n" for n, s in enumerate(segments, 1))


@pytest.mark.parametrize("name, content", [
    ("captions.vtt", YT_AUTO_VTT),
    ("captions.srt", as_srt(parse_vtt(YT_AUTO_VTT))),
    ("vtt.txt", YT_AUTO_VTT),
    ("srt.txt", as_srt(parse_vtt(YT_AUTO_VTT))),
])
def test_rolling_captions_are_unrolled_on_import(tmp_path, name, content):
    assert texts_of(tmp_path, name, content) == [
        "hello and welcome back", "today we study graphs", "first the shortest path",
    ]


def srt_of(*texts):
    """Local helper: an SRT file with one cue of 3 s for each text."""
    return as_srt([Segment(3.0 * i, 3.0 * i + 3, text) for i, text in enumerate(texts)])


def test_a_plain_srt_keeps_its_repeats(tmp_path):
    texts = ["we go on", "we go on", "on the slide", "the end"]
    assert texts_of(tmp_path, "captions.srt", srt_of(*texts)) == texts


def test_a_loop_of_equal_cues_stays_and_is_unhealthy(tmp_path):
    texts = ["Thank you."] * 9
    assert texts_of(tmp_path, "captions.srt", srt_of(*texts)) == texts
    assert SourceInfo.read(UnitPaths(tmp_path / "unit").source).health["loop"] is True


def test_rolling_whisper_json_is_left_alone(tmp_path):
    segments = [{"start": s.start, "end": s.end, "text": s.text} for s in parse_vtt(YT_AUTO_VTT)]
    assert len(texts_of(tmp_path, "whisper.json", json.dumps(segments))) == 6
