"""The tool that reads which characters the handout's fonts hold. No font file is read here."""
import json

from tools import font_characters
from tutor_any_lecture.markup import code_points


def test_ranges_round_trip():
    assert font_characters.to_ranges({0x41, 0x42, 0x43, 0x131}) == "0041-0043 0131"
    assert code_points("0041-0043 0131") == {0x41, 0x42, 0x43, 0x131}
    assert font_characters.to_ranges(set()) == ""


def test_a_set_holds_what_every_face_holds(tmp_path, monkeypatch, capsys):
    """The two files of a Latin face add up; a character that one face lacks is in no set."""
    def fake(path):
        if path.name.endswith("-latin-ext.woff2"):
            return {0x131}
        if path.name.endswith("-latin.woff2"):
            return {0x41, 0x42} if path.name.startswith("Literata-Italic") else {0x41, 0x42, 0x43}
        if path.name.startswith("KaTeX_"):
            assert path.parent == katex
            return {"KaTeX_Math-Italic.woff2": {0x3C3}, "KaTeX_Main-Regular.woff2": {0x35, 0x2264}}[path.name]
        return {0x590D, 0x42} if "Sans" in path.name else {0x590D}

    katex = tmp_path / "katex"
    monkeypatch.setattr(font_characters, "font_characters", fake)
    out = tmp_path / "课程 资料" / "characters.json"
    out.parent.mkdir()
    assert font_characters.main(["--fonts", str(tmp_path), "--katex", str(katex), "--out", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8")) == {
        "latin": "0041-0042 0131", "mono": "0041-0043 0131", "zh": "590D", "fm": "03C3", "fn": "0035 2264"}
    assert json.loads(capsys.readouterr().out) == {"path": str(out), "latin": 3, "mono": 4, "zh": 1, "fm": 1, "fn": 2}
