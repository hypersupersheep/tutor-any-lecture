import json

import pytest

from conftest import fx
from tutor_any_lecture.acquire.panopto import import_panopto, load_extract
from tutor_any_lecture.cli import main
from tutor_any_lecture.source import SourceInfo
from tutor_any_lecture.transcript import EmptyTranscript, Transcript
from tutor_any_lecture.unit import UnitPaths


def write_extract(tmp_path, name, obj):
    p = tmp_path / name
    p.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8", newline="\n")
    return p


def test_tool_results_wrapper_with_tail():
    d = load_extract(fx("panopto", "tool_results.json"))
    assert d["n"] == 3


def test_import_writes_three_files(tmp_path):
    h = import_panopto(fx("panopto", "plain.json"), tmp_path, False)
    u = UnitPaths(tmp_path)
    assert u.transcript.exists()
    assert u.chapters.exists()
    assert json.loads(u.source.read_text(encoding="utf-8"))["platform"] == "panopto"
    assert h.ok


def test_lecture_date_parsed(tmp_path):
    import_panopto(fx("panopto", "plain.json"), tmp_path, False)
    src = json.loads(UnitPaths(tmp_path).source.read_text(encoding="utf-8"))
    assert src["lecture_date"] == "2026-10-06 16:00"


def test_duration_is_last_stamp(tmp_path):
    h = import_panopto(fx("panopto", "plain.json"), tmp_path, False)
    u = UnitPaths(tmp_path)
    src = json.loads(u.source.read_text(encoding="utf-8"))
    t = Transcript.from_json(u.transcript)
    assert src["duration"] == 80
    assert h.duration_known
    assert not h.overrun
    assert h.coverage == 1.0
    assert len(t.segments) == 6
    assert t.segments[-1].start == 80
    assert t.segments[-1].end == 80
    assert t.language is None
    assert src["lecture_language"] is None
    assert src["kind"] == "platform"
    assert src["acquisition"] == "panopto"
    assert src["health"]["ok"] is True


def test_single_stamp_at_zero_has_unknown_duration(tmp_path):
    extract = write_extract(tmp_path, "one.json", {"transcript": "[0:00] only line"})
    unit = tmp_path / "u"
    h = import_panopto(extract, unit, False)
    src = json.loads(UnitPaths(unit).source.read_text(encoding="utf-8"))
    assert src["duration"] is None
    assert not h.duration_known
    assert h.ok
    assert src["title"] == ""
    assert src["url"] is None
    assert src["lecture_date"] is None
    assert Transcript.from_json(UnitPaths(unit).transcript).segments[0].end == 5


TRANSCRIPT_LENGTH_WARNING = (
    "health partly checked: the lecture length is the transcript's last time stamp, "
    "so coverage and overrun were not measured against the recording"
)


def test_panopto_health_is_measured_against_itself(tmp_path, capsys):
    h = import_panopto(fx("panopto", "plain.json"), tmp_path / "a", False)
    assert h.length_basis == "transcript" and h.duration_known

    argv = ["acquire", "panopto", "--extract", str(fx("panopto", "plain.json")), "--unit", str(tmp_path / "b")]
    assert main(argv) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "ok" and out["health"]["length_basis"] == "transcript"
    assert out["warning"] == TRANSCRIPT_LENGTH_WARNING

    # A single stamp at 0:00 gives no length at all.
    extract = write_extract(tmp_path, "one.json", {"transcript": "[0:00] only line"})
    assert import_panopto(extract, tmp_path / "c", False).length_basis == "none"


def test_chapters_title_and_start(tmp_path):
    import_panopto(fx("panopto", "plain.json"), tmp_path, False)
    chapters = json.loads(UnitPaths(tmp_path).chapters.read_text(encoding="utf-8"))
    assert chapters == [
        {"title": "Welcome", "start": 0.0},
        {"title": "Limpets and anemones", "start": 31.0},
        {"title": "Closing Remarks", "start": 3723.0},
        {"title": "Untimed note", "start": None},
    ]


def test_panopto_refuses_overwrite(tmp_path):
    unit = tmp_path / "课程 资料" / "第1周"
    import_panopto(fx("panopto", "plain.json"), unit, False)
    before = UnitPaths(unit).transcript.read_bytes()
    with pytest.raises(FileExistsError):
        import_panopto(fx("panopto", "plain.json"), unit, False)
    # A missing extract still gives FileExistsError: the guard runs before the extract is read.
    with pytest.raises(FileExistsError):
        import_panopto(tmp_path / "missing.json", unit, False)
    assert UnitPaths(unit).transcript.read_bytes() == before
    import_panopto(fx("panopto", "tool_results.json"), unit, True)
    assert len(Transcript.from_json(UnitPaths(unit).transcript).segments) == 3


def test_empty_transcript_writes_nothing(tmp_path):
    extract = write_extract(tmp_path, "empty.json", {"title": "T", "transcript": "", "contents": []})
    unit = tmp_path / "u"
    with pytest.raises(EmptyTranscript) as caught:
        import_panopto(extract, unit, False)
    assert str(caught.value) == (
        "empty.json holds no times that can be read: export the transcript as VTT or SRT, or as text whose lines "
        "start with a time in brackets such as [1:05], or use the recording"
    )
    u = UnitPaths(unit)
    assert not u.transcript.exists()
    assert not u.chapters.exists()
    assert not u.source.exists()


def test_cli_acquire_panopto(tmp_path, capsys):
    argv = ["acquire", "panopto", "--extract", str(fx("panopto", "plain.json")), "--unit", str(tmp_path / "u")]
    assert main(argv) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "ok"
    assert out["health"]["ok"] is True
    assert main(argv) == 3
    assert "--force" in capsys.readouterr().err
    assert main(argv + ["--force"]) == 0


def plain_extract():
    """Local helper: the plain fixture as a dict."""
    return json.loads(fx("panopto", "plain.json").read_text(encoding="utf-8"))


def test_malformed_contents_are_ignored(tmp_path):
    unit = tmp_path / "a"
    import_panopto(write_extract(tmp_path, "a.json", {**plain_extract(), "contents": "abc"}), unit, False)
    assert json.loads(UnitPaths(unit).chapters.read_text(encoding="utf-8")) == []

    unit = tmp_path / "b"
    contents = [None, {"x": 1}, "Limpets and anemones 0:31"]
    import_panopto(write_extract(tmp_path, "b.json", {**plain_extract(), "contents": contents}), unit, False)
    chapters = json.loads(UnitPaths(unit).chapters.read_text(encoding="utf-8"))
    assert chapters == [{"title": "Limpets and anemones", "start": 31.0}]


def test_non_string_details_has_no_lecture_date(tmp_path):
    for i, details in enumerate([["2026-10-06 16:00"], {"x": 1}, 5]):
        unit = tmp_path / f"u{i}"
        extract = write_extract(tmp_path, f"d{i}.json", {**plain_extract(), "details": details})
        assert import_panopto(extract, unit, False).ok
        assert json.loads(UnitPaths(unit).source.read_text(encoding="utf-8"))["lecture_date"] is None


def test_load_extract_rejects_non_object(tmp_path):
    p = tmp_path / "list.json"
    p.write_text("[1, 2]", encoding="utf-8", newline="\n")
    with pytest.raises(ValueError):
        load_extract(p)


def test_bom_extract_is_read(tmp_path):
    p = tmp_path / "bom.json"
    p.write_bytes(b"\xef\xbb\xbf" + fx("panopto", "plain.json").read_bytes())
    assert load_extract(p) == load_extract(fx("panopto", "plain.json"))


def test_import_into_slides_only_unit(tmp_path):
    u = UnitPaths(tmp_path / "u")
    SourceInfo(kind="slides-only", title="deck", url=None, platform=None, duration=None, lecture_language=None,
               acquisition="slides", health={}, tool_versions={}, inputs_sha256={}).write(u.source)
    assert not u.transcript.exists()
    assert import_panopto(fx("panopto", "plain.json"), tmp_path / "u", False).ok
    assert SourceInfo.read(u.source).kind == "platform" and u.transcript.exists()


def test_cli_panopto_non_object_is_error_json(tmp_path, capsys):
    p = tmp_path / "list.json"
    p.write_text("[1, 2]", encoding="utf-8", newline="\n")
    unit = tmp_path / "u"
    assert main(["acquire", "panopto", "--extract", str(p), "--unit", str(unit)]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["status"] == "error"
    assert not UnitPaths(unit).transcript.exists()


def test_viewer_url_is_stored_without_tokens(tmp_path):
    url = "https://x.example/Panopto/Pages/Embed.aspx?id=abc&token=SECRET#t=5"
    unit = tmp_path / "u"
    import_panopto(write_extract(tmp_path, "e.json", {**plain_extract(), "url": url}), unit, False)
    src = json.loads(UnitPaths(unit).source.read_text(encoding="utf-8"))
    assert src["url"] == "https://x.example/Panopto/Pages/Embed.aspx?id=abc"
    assert "SECRET" not in UnitPaths(unit).source.read_text(encoding="utf-8")


def test_viewer_url_without_id_drops_its_query(tmp_path):
    url = "https://x.example/Panopto/Pages/Viewer.aspx?tid=1&auth=SECRET#start=3"
    unit = tmp_path / "u"
    import_panopto(write_extract(tmp_path, "e.json", {**plain_extract(), "url": url}), unit, False)
    src = json.loads(UnitPaths(unit).source.read_text(encoding="utf-8"))
    assert src["url"] == "https://x.example/Panopto/Pages/Viewer.aspx"
