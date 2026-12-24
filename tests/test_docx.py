import json
from pathlib import Path

import pytest

from fixtures.make_office import make_docx, office_zip
from tutor_any_lecture.cli import main
from tutor_any_lecture.office import docx_lines
from tutor_any_lecture.source import sha256_file
from tutor_any_lecture.transcript import AcquireError, Segment, Transcript, parse_meeting_export, parse_stamped_txt
from tutor_any_lecture.unit import UnitPaths

ROOT = Path(__file__).resolve().parents[1]
COMPOUND_FILE = bytes.fromhex("D0CF11E0A1B11AE1") + bytes(504)

DOCX_PARAGRAPHS = [
    "Alice Smith\t0:03",
    "Welcome to\nthe course.",
    "  ",
    "<w:p><w:r><w:t>Kept</w:t></w:r><w:del><w:r><w:delText>Gone</w:delText></w:r></w:del></w:p>",
    "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>In a table</w:t></w:r></w:p></w:tc></w:tr></w:tbl>",
    "<w:p><w:r><w:t>A</w:t><w:cr/><w:t>B</w:t></w:r></w:p>",
    '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText>PAGE</w:instrText></w:r>'
    '<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>7</w:t></w:r>'
    '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>',
    "<w:p><w:r><w:t>Outer</w:t></w:r><w:r><w:txbxContent><w:p><w:r><w:t>Inner</w:t></w:r></w:p>"
    "</w:txbxContent></w:r></w:p>",
]

# A Teams transcript saved as Word, in the layout with the speaker and a time on one line.
HEADER_LINES = [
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
HEADER_SEGMENTS = [
    Segment(3.0, 62.0, "Welcome to the course."),
    Segment(62.0, 3723.0, "Today we cover discounting and why it matters."),
    Segment(3723.0, 3728.0, "What rate do we use?"),
]


# ---- D1: a .docx becomes lines -------------------------------------------------


@pytest.mark.parametrize("strict", [False, True], ids=["transitional", "strict"])
def test_docx_paragraphs_become_lines(tmp_path, strict):
    path = make_docx(tmp_path, DOCX_PARAGRAPHS, strict=strict)
    assert docx_lines(path) == [
        "Alice Smith\t0:03", "Welcome to", "the course.", "Kept", "In a table", "A", "B", "7", "Outer", "Inner",
    ]


def test_docx_without_its_document_part(tmp_path):
    path = office_zip(tmp_path, "notes.docx", {"[Content_Types].xml": "<Types/>"})
    with pytest.raises(AcquireError) as caught:
        docx_lines(path)
    assert str(caught.value) == "notes.docx is not a readable .docx file: it has no word/document.xml"


# ---- D2: three layouts of a meeting export -------------------------------------


def test_teams_range_layout():
    lines = [
        "0:0:0.0 --> 0:0:4.990", "Alice Smith", "Welcome to the course.",
        "0:0:4.990 --> 0:0:9.120", "Alice Smith", "Today we cover discounting", "and why it matters.",
        "0:0:9.120 --> 0:0:12.0", "What rate do we use?",
    ]
    assert parse_meeting_export(lines, None) == [
        Segment(0.0, 4.99, "Welcome to the course."),
        Segment(4.99, 9.12, "Today we cover discounting and why it matters."),
        Segment(9.12, 12.0, "What rate do we use?"),
    ]
    assert parse_meeting_export(["00:00:03,570 --> 00:00:07,110", "Bob Jones", "Yes."], None) == [
        Segment(3.57, 7.11, "Yes."),
    ]
    assert parse_meeting_export(["0:0:1.2345678 --> 0:0:2.5", "Done."], None) == [Segment(1.234, 2.5, "Done.")]


def test_teams_header_layout():
    assert parse_meeting_export(HEADER_LINES, None) == HEADER_SEGMENTS
    assert parse_meeting_export(HEADER_LINES, 3725.0)[-1].end == 3725.0


def test_zoom_header_layout():
    lines = ["[Alice Smith] 00:00:03", "Welcome to the course.", "[Bob Jones] 00:01:02", "What rate do we use?"]
    assert parse_meeting_export(lines, None) == [
        Segment(3.0, 62.0, "Welcome to the course."),
        Segment(62.0, 67.0, "What rate do we use?"),
    ]


def test_stamped_layout():
    lines = ["[0:00] Welcome back to the course", "[0:07] Today we cover discounting", "and why it matters"]
    segments = parse_meeting_export(lines, None)
    assert segments == parse_stamped_txt("\n".join(lines), None)
    assert len(segments) == 2


def test_lines_that_are_not_headers():
    lines = ["Alice Smith 0:03", "Welcome.", "the meeting ends at 5:30", "03/11/2026 14:00", "Week 12 starts 9:00"]
    assert parse_meeting_export(lines, None) == [
        Segment(3.0, 8.0, "Welcome. the meeting ends at 5:30 03/11/2026 14:00 Week 12 starts 9:00"),
    ]
    # A sentence that ends in a clock time stands in capitals like a name.
    lines = [
        "Alice Smith   40:03", "Any questions?",
        "Bob Jones   40:10", "See you Thursday at 2:00",
        "Alice Smith   40:15", "Yes, bring the sheet.",
    ]
    assert parse_meeting_export(lines, None) == [
        Segment(2403.0, 2410.0, "Any questions?"),
        Segment(2410.0, 2415.0, "See you Thursday at 2:00"),
        Segment(2415.0, 2420.0, "Yes, bring the sheet."),
    ]
    # Lines that a wide gap or brackets do not turn into headers. Known limit: with one space
    # before the time, a name in lower case such as "van den Berg 0:09" stays text.
    lines = [
        "the meeting ends at  5:30", "03/11/2026  14:00", "Week 12 starts\t9:00", "(see slide 3) 10:30",
        "[12345] 0:07", "van den Berg 0:09",
    ]
    for line in lines:
        assert parse_meeting_export(["Alice Smith 0:03", "Welcome.", line], None) == [
            Segment(3.0, 8.0, "Welcome. " + " ".join(line.split())),
        ]
    # Letter case counts: a surname is no preposition.
    assert parse_meeting_export(["Johnny To 0:05", "Hello."], None) == [Segment(5.0, 10.0, "Hello.")]


def starts_and_texts(lines):
    """Local helper: (start, text) of each segment of a meeting export."""
    return [(s.start, s.text) for s in parse_meeting_export(lines, None)]


def test_zoom_names_of_any_shape():
    assert starts_and_texts([
        "[Alice Smith] 00:00:03", "Welcome to the lecture.",
        "[iPhone] 00:00:40", "Can you hear me?",
        "[Alice Smith] 00:00:45", "Yes.",
        "[van den Berg] 00:01:10", "Is it five percent?",
        "[Alice Smith] 00:01:20", "It is not.",
    ]) == [
        (3.0, "Welcome to the lecture."), (40.0, "Can you hear me?"), (45.0, "Yes."),
        (70.0, "Is it five percent?"), (80.0, "It is not."),
    ]
    assert starts_and_texts(["[jan de vries] 00:00:03", "Hello."]) == [(3.0, "Hello.")]
    assert starts_and_texts(["[李明2023] 00:00:09", "Hello.", "[Room 305 Laptop] 00:01:00", "Yes."]) == [
        (9.0, "Hello."), (60.0, "Yes."),
    ]
    assert starts_and_texts(["[" + "a" * 60 + "] 0:09", "Hello.", "[" + "a" * 61 + "] 0:12"]) == [
        (9.0, "Hello. [" + "a" * 61 + "] 0:12"),
    ]
    # Two pairs of brackets in a sentence are not one name.
    assert starts_and_texts(["[jan] 0:09", "Hello.", "[page 4 and 5] or [page 6] 10:30"]) == [
        (9.0, "Hello. [page 4 and 5] or [page 6] 10:30"),
    ]


def test_teams_names_of_any_shape():
    assert starts_and_texts([
        "iPad (2)   0:07", "Hello.", "van den Berg, Jan   0:09", "Yes.", "Room 305 Laptop   1:00", "Thank you.",
    ]) == [(7.0, "Hello."), (9.0, "Yes."), (60.0, "Thank you.")]


def test_no_time_stamps_no_segments():
    assert parse_meeting_export(["Week 3 reading list", "Chapter 2"], None) == []


def test_range_layout_drops_cue_numbers():
    # A digit-only line right before a range is a cue number; every text line is kept,
    # also a number that does not stand before a range.
    lines = [
        "1", "0:0:1.0 --> 0:0:2.0", "Hello",
        "2", "0:0:3.0 --> 0:0:4.0", "Alice Smith", "The answer is", "42",
        "3", "0:0:5.0 --> 0:0:6.0", "World",
    ]
    assert parse_meeting_export(lines, None) == [
        Segment(1.0, 2.0, "Hello"),
        Segment(3.0, 4.0, "The answer is 42"),
        Segment(5.0, 6.0, "World"),
    ]


# ---- A transcript kept in a Word table -------------------------------------------


def table(*rows):
    """Local helper: a ``w:tbl`` with one paragraph for each line of a cell."""
    def cell(text):
        return "<w:tc>" + "".join(f"<w:p><w:r><w:t>{line}</w:t></w:r></w:p>" for line in text.split("\n")) + "</w:tc>"

    return "<w:tbl>" + "".join(f"<w:tr>{''.join(map(cell, row))}</w:tr>" for row in rows) + "</w:tbl>"


SPOKEN = [
    ("Alice Smith", "0:03", "Welcome to the lecture"),
    ("Bob Jones", "0:09", "Is it five percent?"),
    ("Alice Smith", "0:12", "It is not five percent"),
]
SPOKEN_SEGMENTS = [
    (3.0, "Welcome to the lecture"), (9.0, "Is it five percent?"), (12.0, "It is not five percent"),
]


@pytest.mark.parametrize("rows", [
    SPOKEN,
    [(time, name, text) for name, time, text in SPOKEN],
    [(text, time) for _, time, text in SPOKEN],
    [(time, text) for _, time, text in SPOKEN],
    [("Speaker", "Time", "Text"), *SPOKEN],
    [(name, f"[{time}]", text) for name, time, text in SPOKEN],
    [(name, f"00:0{time}", text) for name, time, text in SPOKEN],
], ids=["speaker-time-text", "time-speaker-text", "text-time", "time-text", "header-row", "brackets", "hours"])
def test_a_transcript_in_a_table(tmp_path, rows):
    assert starts_and_texts(docx_lines(make_docx(tmp_path, [table(*rows)]))) == SPOKEN_SEGMENTS


def test_the_text_column_is_the_same_in_every_row(tmp_path):
    path = make_docx(tmp_path, [table(*SPOKEN, ("Alice Smith", "0:15", "Yes."))])
    assert starts_and_texts(docx_lines(path)) == [*SPOKEN_SEGMENTS, (15.0, "Yes.")]


@pytest.mark.parametrize("rows, segments", [
    (
        [("Alice", "0:03", "When do we meet?"), ("Bob", "0:09", "10:30"), ("Alice", "0:12", "Good.")],
        [(3.0, "When do we meet?"), (9.0, "10:30."), (12.0, "Good.")],
    ),
    ([("0:03", "0:09", "Hello"), ("0:09", "0:12", "10:30")], [(3.0, "Hello"), (9.0, "10:30.")]),
    (
        [SPOKEN[0], ("Bob Jones", "0:09", "Room 5\nWeek 12 starts 9:00")],
        [SPOKEN_SEGMENTS[0], (9.0, "Room 5 Week 12 starts 9:00.")],
    ),
    # A row without a time goes on with the text, and a closing bracket hides no clock time.
    (
        [SPOKEN[0], ("", "", "Lunch 12:30"), ("Bob Jones", "0:09", "[10:30]")],
        [(3.0, "Welcome to the lecture Lunch 12:30."), (9.0, "[10:30].")],
    ),
], ids=["speaker-time-text", "start-end-text", "last-line-of-a-cell", "row-without-a-time"])
def test_a_clock_time_in_the_text_column_is_text(tmp_path, rows, segments):
    assert starts_and_texts(docx_lines(make_docx(tmp_path, [table(*rows)]))) == segments


def test_a_table_row_without_a_time_goes_on_with_the_text(tmp_path):
    rows = [SPOKEN[0], ("", "", "on compound\ninterest"), *SPOKEN[1:]]
    path = make_docx(tmp_path, ["Lecture 3", table(*rows), "The end."])
    assert docx_lines(path) == [
        "Lecture 3", "0:03", "Welcome to the lecture", "on compound", "interest",
        "0:09", "Is it five percent?", "0:12", "It is not five percent", "The end.",
    ]


def test_a_table_without_times_keeps_its_cells_as_lines(tmp_path):
    rows = [("Week", "Topic"), ("1", "Discounting\nand rates"), ("2", "Bonds")]
    assert docx_lines(make_docx(tmp_path, [table(*rows)])) == [
        "Week", "Topic", "1", "Discounting", "and rates", "2", "Bonds",
    ]
    # Times in half of the rows only, and a table whose every column holds a time.
    rows = [("Alice Smith", "0:03"), ("Bob Jones", "later")]
    assert docx_lines(make_docx(tmp_path, [table(*rows)])) == ["Alice Smith", "0:03", "Bob Jones", "later"]
    assert docx_lines(make_docx(tmp_path, [table(("0:03", "0:09"))])) == ["0:03", "0:09"]


def test_a_transcript_table_inside_a_layout_table(tmp_path):
    outer = f"<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Lecture 3</w:t></w:r></w:p>{table(*SPOKEN)}</w:tc></w:tr></w:tbl>"
    lines = docx_lines(make_docx(tmp_path, [outer]))
    assert lines[0] == "Lecture 3" and starts_and_texts(lines) == SPOKEN_SEGMENTS


# ---- D3: acquire import reads a .docx, and Zoom's .txt ---------------------------


def test_cli_imports_a_teams_docx(tmp_path, capsys):
    folder = tmp_path / "课程 资料"
    path = make_docx(folder, HEADER_LINES, name="Lecture 3.docx")
    unit = folder / "第1周"
    assert main(["acquire", "import", "--file", str(path), "--unit", str(unit)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "ok"
    paths = UnitPaths(unit)
    assert Transcript.from_json(paths.transcript).segments == HEADER_SEGMENTS
    source = json.loads(paths.source.read_text(encoding="utf-8"))
    assert source["title"] == "Lecture 3"
    assert source["kind"] == "transcript" and source["acquisition"] == "import"
    assert source["inputs_sha256"] == {"Lecture 3.docx": sha256_file(path)}


def _zip_without_document(folder: Path, name: str) -> Path:
    return office_zip(folder, name, {"[Content_Types].xml": "<Types/>"})


def _raw(data: bytes):
    def build(folder: Path, name: str) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)
        return folder / name
    return build


@pytest.mark.parametrize("name, build, message", [
    ("notes.docx", _raw(b"PK not really"), "notes.docx is not a readable .docx file: it is not a zip archive"),
    ("notes.docx", _raw(COMPOUND_FILE),
     "notes.docx is password-protected or an old .doc file: save it as a .docx file without a password, "
     "then try again"),
    ("notes.docx", _zip_without_document, "notes.docx is not a readable .docx file: it has no word/document.xml"),
    ("handout.docx", lambda folder, name: make_docx(folder, ["Week 3 reading list"], name=name),
     "handout.docx holds no times that can be read: export the transcript as VTT or SRT, or as text whose lines "
     "start with a time in brackets such as [1:05], or use the recording"),
], ids=["not-a-zip", "compound-file", "no-document-part", "no-time-stamps"])
def test_cli_docx_errors_are_the_error_object(tmp_path, capsys, name, build, message):
    path = build(tmp_path / "课程 资料", name)
    unit = tmp_path / "课程 资料" / "第1周"
    assert main(["acquire", "import", "--file", str(path), "--unit", str(unit)]) == 1
    assert capsys.readouterr().out == json.dumps({"status": "error", "message": message}) + "\n"
    assert not UnitPaths(unit).transcript.exists()


def test_cli_imports_a_zoom_txt(tmp_path, capsys):
    path = tmp_path / "zoom.txt"
    path.write_text("[Alice Smith] 00:00:03\nWelcome to the course.\n", encoding="utf-8", newline="\n")
    unit = tmp_path / "u"
    assert main(["acquire", "import", "--file", str(path), "--unit", str(unit)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "ok"
    assert Transcript.from_json(UnitPaths(unit).transcript).segments == [Segment(3.0, 8.0, "Welcome to the course.")]


def _import_segments(path: Path, unit: Path, capsys) -> list[Segment]:
    assert main(["acquire", "import", "--file", str(path), "--unit", str(unit)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "ok"
    return Transcript.from_json(UnitPaths(unit).transcript).segments


def two_line_cues(one, four, seven):
    # local helper: a caption file of two cues with two text lines each
    return (
        f"1\n{one} --> {four}\nWelcome back to the course,\ntoday we cover discounting.\n\n"
        f"2\n{four} --> {seven}\nThe rate is ten per cent\nand it does not change.\n"
    )


TWO_LINE_SEGMENTS = [
    Segment(1.0, 4.0, "Welcome back to the course, today we cover discounting."),
    Segment(4.0, 7.0, "The rate is ten per cent and it does not change."),
]


@pytest.mark.parametrize("text, segments", [
    ("1\n00:00:01,000 --> 00:00:02,000\nHello\n\n2\n00:00:03,000 --> 00:00:04,000\nWorld\n",
     [Segment(1.0, 2.0, "Hello"), Segment(3.0, 4.0, "World")]),
    (two_line_cues("00:00:01,000", "00:00:04,000", "00:00:07,000"), TWO_LINE_SEGMENTS),
    (two_line_cues("00:00:01.000", "00:00:04.000", "00:00:07.000"), TWO_LINE_SEGMENTS),
    (two_line_cues("00:01.000", "00:04.000", "00:07.000"), TWO_LINE_SEGMENTS),
    # One-digit parts are Teams's: the first line of the text is the speaker.
    ("0:0:3.570 --> 0:0:7.110\nBob Jones\nYes.\n", [Segment(3.57, 7.11, "Yes.")]),
], ids=["one-line-cues", "comma", "dot", "no-hours", "teams-range"])
def test_cli_imports_an_srt_saved_as_txt(tmp_path, capsys, text, segments):
    path = tmp_path / "captions.txt"
    path.write_text(text, encoding="utf-8", newline="\n")
    assert _import_segments(path, tmp_path / "u", capsys) == segments


def test_cli_imports_a_vtt_saved_as_txt(tmp_path, capsys):
    data = (
        "\ufeff\nWEBVTT\n\n00:00:01.000 --> 00:00:02.000\n<v Alice Smith>Hello</v>\n\n"
        "2\n00:00:03.000 --> 00:00:04.500\nWorld\n"
    ).encode("utf-8")
    (tmp_path / "captions.txt").write_bytes(data)
    (tmp_path / "captions.vtt").write_bytes(data)
    from_txt = _import_segments(tmp_path / "captions.txt", tmp_path / "a", capsys)
    from_vtt = _import_segments(tmp_path / "captions.vtt", tmp_path / "b", capsys)
    assert from_txt == from_vtt == [Segment(1.0, 2.0, "Hello"), Segment(3.0, 4.5, "World")]


def test_cli_imports_a_teams_range_docx(tmp_path, capsys):
    # A .docx is read in the meeting layouts only: SRT-shaped times still drop the speaker.
    lines = [
        "0:0:0.0 --> 0:0:4.990", "Alice Smith", "Welcome to the course.",
        "00:00:04,990 --> 00:00:09,120", "Bob Jones", "Yes.",
    ]
    path = make_docx(tmp_path, lines, name="Lecture 3.docx")
    assert _import_segments(path, tmp_path / "u", capsys) == [
        Segment(0.0, 4.99, "Welcome to the course."), Segment(4.99, 9.12, "Yes."),
    ]


# ---- W1: documents name DOCX transcripts -----------------------------------------


def _read(*parts: str) -> str:
    return ROOT.joinpath(*parts).read_text(encoding="utf-8")


def test_documents_name_docx_transcripts(monkeypatch, capsys):
    adapter = _read("skills", "tutor-any-lecture", "references", "adapters", "import.md")
    assert "`.docx`" in adapter and "Teams" in adapter and "Zoom" in adapter
    assert "DOCX is not read" not in adapter and "and any other suffix" not in adapter
    assert "kind of file it does not read" in _read("skills", "tutor-any-lecture", "references", "commands.md")
    readme = _read("README.md")
    assert "a Teams DOCX export" in readme and "a Zoom transcript TXT" in readme and "Zoom DOCX" not in readme
    readme_zh = _read("README.zh-CN.md")
    assert "Teams 导出的 DOCX" in readme_zh and "Zoom 的 TXT 转写" in readme_zh
    changelog = _read("CHANGELOG.md").split("\n## ")[1]  # the newest entry
    assert "DOCX" in changelog and "Zoom transcript TXT" in changelog

    monkeypatch.setenv("COLUMNS", "80")
    with pytest.raises(SystemExit) as exc:
        main(["acquire", "--help"])
    assert exc.value.code == 0
    assert "(.srt, .vtt, .json, .txt, .docx)" in " ".join(capsys.readouterr().out.split())


def test_meeting_export_lines_join_without_a_space_between_cjk():
    assert parse_meeting_export(["0:0:0.0 --> 0:0:4.0", "讲师", "布朗运动是一个", "随机过程"], None) == [
        Segment(0.0, 4.0, "布朗运动是一个随机过程"),
    ]
    assert parse_meeting_export(["[讲师] 00:00:03", "布朗运动是一个", "随机过程"], None) == [
        Segment(3.0, 8.0, "布朗运动是一个随机过程"),
    ]
