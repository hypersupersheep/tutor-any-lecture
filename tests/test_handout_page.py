"""The typeset handout's pages: their fonts, their HTML and what the browser says of them. No test here uses the network."""
from pathlib import Path

import pytest

from tutor_any_lecture import handout_page, render_assets, sheet

ROOT = Path(__file__).resolve().parents[1]

# ---- the fonts (A1, A2) -----------------------------------------------------------------

SOURCES = {
    "Literata": "literata", "Instrument Sans": "instrumentsans", "Libertinus Serif": "libertinusserif",
    "Fira Sans": "firasans", "Fira Mono": "firamono", "Noto Serif SC": "notoserifsc", "Noto Sans SC": "notosanssc",
}
KATEX = [name for name in sheet.SHEET_ASSETS if name.startswith("katex-")]
INK = [f"fonts/{name}-latin.woff2" for name in (
    "Literata-Regular", "Literata-Italic", "Literata-SemiBold", "InstrumentSans-Regular", "InstrumentSans-SemiBold",
    "FiraMono-Regular")]
PENS = [f"fonts/{name}-latin.woff2" for name in (
    "LibertinusSerif-Regular", "LibertinusSerif-Italic", "LibertinusSerif-SemiBold", "FiraSans-Regular",
    "FiraSans-SemiBold", "FiraMono-Regular")]
NOTO = [f"fonts/{name}-chinese-simplified.woff2" for name in (
    "NotoSerifSC-Regular", "NotoSerifSC-SemiBold", "NotoSansSC-Regular", "NotoSansSC-SemiBold")]
NANUM = "fonts/NanumPenScript-Regular-latin.woff2"
LATIN = {"ink": INK, "pens": PENS}


def extended(names):
    return [name.replace("-latin.woff2", "-latin-ext.woff2") for name in names]


def test_handout_fonts_are_pinned_and_licensed():
    names = list(handout_page.HANDOUT_FONTS)
    assert len(names) == len(set(names)) == 26
    assert all(name.startswith("fonts/") and name.endswith(".woff2") for name in names)
    assert set(names) == {*INK, *PENS, *extended(INK), *extended(PENS), *NOTO}
    assets = [asset for asset in render_assets.load_manifest() if asset.name in names]
    assert [asset.name for asset in assets] == [asset.file for asset in assets] == names
    assert {asset.licence for asset in assets} == {"OFL-1.1"}
    assert {asset.project for asset in assets} == set(SOURCES)
    assert all(asset.name.startswith(f"fonts/{asset.project.replace(' ', '')}-") for asset in assets)
    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    for project, folder in SOURCES.items():
        lines = notices.split(f"\n## {project}\n", 1)[1].split("\n## ", 1)[0].splitlines()
        assert f"- Source: https://github.com/google/fonts/tree/main/ofl/{folder}" in lines
        assert "- License: SIL Open Font License 1.1" in lines
        assert [line for line in lines if line.startswith("  - ")] == [
            f"  - {asset.url}" for asset in assets if asset.project == project]


def test_a_latin_handout_asks_for_no_chinese_font():
    faces = handout_page.faces("ink", "<p>Growth over “n” years – café, $x^2$ …</p>", "en", False)
    assert [(face.family, face.weight, face.style) for face in faces] == [
        ("Literata", 400, "normal"), ("Literata", 400, "italic"), ("Literata", 600, "normal"),
        ("Instrument Sans", 400, "normal"), ("Instrument Sans", 600, "normal"), ("Fira Mono", 400, "normal")]
    assert {face.sample for face in faces} == {"Aa1"}
    names = handout_page.assets_of(faces)
    assert len(names) == len(set(names)) == 28
    assert names == [*KATEX, *INK]
    assert not any(part in name for name in names for part in ("SC", "Nanum", "latin-ext"))


@pytest.mark.parametrize("theme", ["ink", "pens"])
@pytest.mark.parametrize("text, lang, pen, more", [
    ("Erdős", "en", False, "ext"),
    ("ˇ", "en", False, "ext"),
    ("†", "en", False, "ext"),
    ("é", "en", False, None),
    ("λ", "en", False, None),
    ("\u3400", "en", False, None),  # a Chinese character that the fonts do not hold
    ("每", "en", False, "zh"),
    ("カ", "en", False, "zh"),
    ("a", "zh", False, "zh"),
    ("a", "zh-CN", False, "zh"),
    ("a", "ZH", False, "zh"),
    ("a", "en", True, "pen"),
])
def test_faces_follow_the_text(theme, text, lang, pen, more):
    faces = handout_page.faces(theme, text, lang, pen)
    latin = LATIN[theme]
    added = {"ext": extended(latin), "zh": NOTO, "pen": [NANUM], None: []}[more]
    assert [face.file for face in faces] == [*latin, *added]
    sample = {"ext": "ő", "zh": "复利", "pen": "Aa1", None: None}[more]
    assert [face.sample for face in faces[len(latin):]] == [sample] * len(added)
    assert [face.family for face in faces if face.file in extended(latin)] == [
        face.family for face in faces[:6] if more == "ext"]
    assert all(name in {asset.name for asset in render_assets.load_manifest()} for name in handout_page.assets_of(faces))
