# tests/test_public_docs.py
"""The public documents say what this version does, in both languages, and name only real paths."""
import re
from pathlib import Path

import pytest
import yaml

from tutor_any_lecture.config import config_dir

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
README_ZH = ROOT / "README.zh-CN.md"
READMES = [README, README_ZH]
CONTRIBUTING = ROOT / "CONTRIBUTING.md"
SECURITY = ROOT / "SECURITY.md"
BUG_TEMPLATE = ROOT / ".github" / "ISSUE_TEMPLATE" / "bug_report.md"
ADAPTER_TEMPLATE = ROOT / ".github" / "ISSUE_TEMPLATE" / "platform_adapter.md"
PR_TEMPLATE = ROOT / ".github" / "pull_request_template.md"
GOVERNANCE = [CONTRIBUTING, SECURITY, BUG_TEMPLATE, ADAPTER_TEMPLATE, PR_TEMPLATE]
PUBLIC_DOCS = READMES + GOVERNANCE
ADAPTER_TEMPLATE_DOC = "skills/tutor-any-lecture/references/adapters/TEMPLATE.md"
SAMPLE_NOTE = ROOT / "src" / "tutor_any_lecture" / "data" / "sample" / "explanation.md"

POSITION = {
    README: "A tutor built from your own lectures: it tests you, cites the lecturer, schedules your review.",
    README_ZH: "用你自己的课做成的家教:它考你,引用老师的原话,替你安排复习。",
}
SUBTITLE = {
    README: (
        "It quizzes you first, explains the lecture step by step, cites the minute and the slide, "
        "quizzes you again, and sends your misses to Anki."
    ),
    README_ZH: "先考你,再把课一步步讲清楚,标到分钟和课件页,讲完再考,错题进 Anki。",
}
OTHER_LANGUAGE_LINK = {README: "[简体中文](README.zh-CN.md)", README_ZH: "[English](README.md)"}

H2_EN = [
    "What one lecture becomes",
    "A look at the bundled sample",
    "How it works",
    "Install",
    "Quick start",
    "What to ask",
    "Optional extras",
    "Safety and privacy",
    "FAQ",
    "Upgrading and removing",
    "Contributing",
    "Acknowledgements",
    "License",
]
H2_ZH = [
    "一节课会变成什么",
    "内置样例节选",
    "工作流程",
    "安装",
    "快速开始",
    "怎么提要求",
    "可选的附加产出",
    "安全和隐私",
    "常见问题",
    "升级和卸载",
    "参与贡献",
    "致谢",
    "许可",
]
H2 = {README: H2_EN, README_ZH: H2_ZH}

INSTALL_ROUTES = {
    README: [
        "A. npx skills add (recommended)",
        "B. Claude Code plugin",
        "C. Ask your agent to install it",
        "D. Claude.ai upload",
    ],
    README_ZH: [
        "方式一:npx skills add(推荐)",
        "方式二:Claude Code 插件",
        "方式三:让 agent 替你安装",
        "方式四:Claude 网页版上传",
    ],
}
FAQ = {
    README: [
        "Which agents does it work with?",
        "Which sources can it read?",
        "Does anything leave my computer?",
        "Can the notes be in English, or another language?",
        "Do I need a Mac?",
        "How do I get the cards into Anki?",
        "When are reviews due?",
        "Can I turn the quiz off?",
        "What does Windows need?",
    ],
    README_ZH: [
        "支持哪些 agent?",
        "能读哪些材料?",
        "有什么会离开我的电脑?",
        "笔记能用英文或别的语言写吗?",
        "一定要 Mac 吗?",
        "卡片怎么导入 Anki?",
        "复习什么时候到期?",
        "能关掉测验吗?",
        "Windows 需要什么?",
    ],
}
COMMAND_PREFIXES = ("tutor-any-lecture", "npx", "/plugin", "bash", "powershell", "git", "uv")
PATH_PREFIXES = ("skills/", "src/", "tests/", "tools/", ".github/", ".claude-plugin/")
ROOT_FILES = {
    "install.sh", "install.ps1", "pyproject.toml", "LICENSE", "CHANGELOG.md", "CONTRIBUTING.md",
    "SECURITY.md", "THIRD_PARTY_NOTICES.md", "README.md", "README.zh-CN.md",
}
V1_LEFTOVERS = [
    "note_stats", "writing-rules.md", "quotes.md", "lecture-tutor", "lecture_wN", "Dublin cobbler",
    "Claude Code skills", "any recording, every time", "come out in Chinese", "笔记用中文写",
]
TEMPLATE_TRACES = ["·", "→", "shields.io", "<img", "<picture", "!["]


# ---- local helpers ----

def read(path: Path) -> str:
    return Path(path).read_text(encoding="utf-8")


def h2_of(path: Path, name: str) -> str:
    """The H2 of `path` for the English section name `name` (its Chinese twin in README.zh-CN.md)."""
    return H2[path][H2_EN.index(name)] if path == README_ZH else name


def section(path: Path, name: str) -> str:
    """The section of a README under the H2 `name` (given in English), up to the next H2."""
    lines = read(path).splitlines()
    heading = "## " + h2_of(path, name)
    start = lines.index(heading)
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return "\n".join(lines[start + 1:end])


def h3s(text: str) -> list[str]:
    return [line[4:].strip() for line in text.splitlines() if line.startswith("### ")]


LINK = re.compile(r"!?\[[^\]\n]*\]\(([^)\s]+)\)")
SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def relative_links(text: str) -> list[str]:
    """Targets of Markdown links [text](target) that are not URLs, anchors or absolute paths; #fragments dropped."""
    out = []
    for target in LINK.findall(text):
        target = target.split("#", 1)[0]
        if not target or SCHEME.match(target) or target.startswith(("/", "\\", "~")):
            continue
        out.append(target)
    return out


CODE_SPAN = re.compile(r"`([^`\n]+)`")
FENCE = re.compile(r"^\s*(`{3}|~{3})")  # a line opening or closing a fenced block


def code_texts(text: str) -> list[str]:
    """Inline code spans outside fences, every line inside fenced blocks, and the code spans on those lines."""
    out, in_fence = [], False
    for line in text.splitlines():
        if FENCE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            out.append(line)
        out.extend(CODE_SPAN.findall(line))
    return out


def code_spans(text: str) -> list[str]:
    """Every inline code span, on fenced lines too (fence markers themselves skipped)."""
    return [s for line in text.splitlines() if not FENCE.match(line) for s in CODE_SPAN.findall(line)]


def commands(text: str) -> set[str]:
    """Fenced lines and code spans, stripped, that start with a command name."""
    return {t.strip() for t in code_texts(text) if t.strip().startswith(COMMAND_PREFIXES)}


def named_paths(text: str) -> list[str]:
    """Code spans that name a repository path: a known top folder, or a root file name."""
    return [s for s in code_spans(text) if s.startswith(PATH_PREFIXES) or s in ROOT_FILES]


def path_exists(name: str) -> bool:
    target = ROOT / name
    return target.is_dir() if name.endswith("/") else target.exists()


def blockquote_lines(text: str) -> list[str]:
    out = []
    for line in text.splitlines():
        if line.startswith(">"):
            body = line[1:]
            body = body[1:] if body.startswith(" ") else body
            if body.strip():
                out.append(body)
    return out


def table_rows(text: str) -> list[str]:
    """Table lines of a section, less its header and separator."""
    rows = [line for line in text.splitlines() if line.startswith("|")]
    return rows[2:]


def all_caps_heading(line: str) -> bool:
    """A heading of two or more words in which every word that holds a letter is in capitals."""
    words = [w for w in line.lstrip("#").split() if any(c.lower() != c.upper() for c in w)]
    return len(words) >= 2 and all(w == w.upper() for w in words)


def front_matter(path: Path) -> dict:
    """The YAML between the opening and closing --- lines."""
    lines = read(path).splitlines()
    assert lines[0] == "---", path
    end = lines.index("---", 1)
    return yaml.safe_load("\n".join(lines[1:end])) or {}


def denylist_terms() -> list[str]:
    denylist = config_dir() / "denylist.txt"
    if not denylist.exists():
        pytest.skip(f"no denylist at {denylist}")
    terms = [s.strip() for s in read(denylist).splitlines()]
    terms = [t for t in terms if t and not t.startswith("#")]
    return [t[:-1] if t.endswith("*") else t for t in terms]


# ---- R1. sections and the first screen ----

@pytest.mark.parametrize("path", READMES, ids=lambda p: p.name)
def test_readme_sections_in_order(path):
    assert [line[3:] for line in read(path).splitlines() if line.startswith("## ")] == H2[path]


@pytest.mark.parametrize("path", READMES, ids=lambda p: p.name)
def test_readme_first_screen(path):
    lines = read(path).splitlines()
    assert lines[0] == "# Tutor Any Lecture"
    assert f"**{POSITION[path]}**" in lines[:8]
    assert SUBTITLE[path] in lines[:8]
    assert any(OTHER_LANGUAGE_LINK[path] in line for line in lines[:8])


def test_readmes_have_the_same_subsections():
    counts = {name: [len(h3s(section(p, name))) for p in READMES] for name in H2_EN}
    assert all(en == zh for en, zh in counts.values()), counts
    assert counts["Install"] == [4, 4]
    assert counts["FAQ"] == [9, 9]
    assert counts["Upgrading and removing"] == [2, 2]


# ---- R2. what one lecture becomes, and the sample ----

@pytest.mark.parametrize("path", READMES, ids=lambda p: p.name)
def test_readme_outputs_name_the_unit_files(path):
    text = section(path, "What one lecture becomes")
    for s in ("explanation.md", "items.json", "assignment.json", "cards.tsv", "map.json", "overview.mmd",
              "verify.json", "<course>.jsonl", "note_language"):
        assert s in text, s


def test_readme_excerpt_comes_from_the_bundled_sample():
    sample_lines = set(read(SAMPLE_NOTE).splitlines())
    excerpts = []
    for path, word in ((README, "synthetic"), (README_ZH, "合成")):
        text = section(path, "A look at the bundled sample")
        quoted = blockquote_lines(text)
        assert len(quoted) >= 2
        assert [line for line in quoted if line not in sample_lines] == []
        assert word in text
        excerpts.append(quoted)
    assert excerpts[0] == excerpts[1]


# ---- R3. how it works, and what to ask ----

@pytest.mark.parametrize("path", READMES, ids=lambda p: p.name)
def test_readme_how_it_works_names_the_gate(path):
    text = section(path, "How it works")
    assert len([line for line in text.splitlines() if re.match(r"^\d+\. ", line)]) == 8
    assert "tutor-any-lecture verify --unit DIR" in text
    assert "skills/tutor-any-lecture/references/gate.md" in relative_links(text)


@pytest.mark.parametrize("path, word", [(README, "experimental"), (README_ZH, "实验性")], ids=["en", "zh"])
def test_readme_requests_table_has_nine_rows(path, word):
    text = section(path, "What to ask")
    rows = table_rows(text)
    assert len(rows) == 9
    assert [r for r in rows if "experimental" in r or "实验性" in r] == []
    assert word in text


# ---- R4. install and quick start ----

@pytest.mark.parametrize("path", READMES, ids=lambda p: p.name)
def test_install_routes_in_spec_order(path):
    assert h3s(section(path, "Install")) == INSTALL_ROUTES[path]


ASR_PYTHONS = {
    README: (
        "With uv the installer picks a Python that fits it; "
        "without uv, use Python 3.11, 3.12 or 3.13, which fit on every computer."
    ),
    README_ZH: (
        "有 uv 时,安装程序会挑一个合适的 Python;没有 uv 时,请用 Python 3.11、3.12 或 3.13,在哪种电脑上都合适。"
    ),
}
ASR_ADD_ON = {README: "Speech recognition is an add-on", README_ZH: "语音识别是附加组件"}


def test_readmes_say_which_python_speech_recognition_needs():
    scripts = ROOT / "skills" / "tutor-any-lecture" / "scripts"
    too_new = []
    for name, pattern in [
        ("install.sh", r"^asr_too_new\(\) \{\n.*?^\}$"),
        ("install.ps1", r"^function Get-AsrTooNew \{\n.*?^\}$"),
    ]:
        function = re.search(pattern, read(scripts / name), re.M | re.S)
        assert function, name
        found = re.findall(r"[\"']3\.(\d+)[\"']", function.group())
        assert found, name
        too_new += map(int, found)
    for path in READMES:
        (paragraph,) = [ln for ln in read(path).splitlines() if ln.startswith(ASR_ADD_ON[path])]
        assert ASR_PYTHONS[path] in paragraph
        named = [int(minor) for minor in re.findall(r"3\.(\d+)", ASR_PYTHONS[path])]
        assert named == [11, 12, 13]
        assert max(named) < min(too_new)


@pytest.mark.parametrize("path", READMES, ids=lambda p: p.name)
def test_readme_quick_start_runs_selftest(path):
    assert "tutor-any-lecture selftest" in section(path, "Quick start")


def test_readmes_route_a_names_the_choice():
    for path, choice, old in (
        (README, "which of the three skills", "This copies the skill into your agent's skills folder."),
        (README_ZH, "三个 skill", "这条命令把 skill 复制到 agent 的 skills 文件夹。"),
    ):
        text = read(path)
        route = text.split("### " + INSTALL_ROUTES[path][0], 1)[1].split("\n### ", 1)[0]
        assert choice in route and "Global" in route, path.name
        assert old not in text, path.name


# ---- R5. optional extras ----

@pytest.mark.parametrize("path", READMES, ids=lambda p: p.name)
def test_readme_extras_say_what_they_need(path):
    text = section(path, "Optional extras")
    for s in ("skills/tutor-any-lecture/scripts/tts_synthesize.py", "mlx-audio", "skills/handwritten-notes-pdf/",
              "skills/excalidraw-concept-map/", "tutor-any-lecture sheet render --unit DIR", "--cloze",
              "review-sheet.md", "tutor-any-lecture map render --unit DIR", "npx skills add", "CHROME_PATH",
              "SHA-256", "THIRD_PARTY_NOTICES.md"):
        assert s in text, s
    for s in ("websocket-client", "does not copy", "不会复制", "Mermaid file", "Mermaid 文件"):
        assert s not in text, s


def test_readme_extras_match_in_both_languages():
    en, zh = (code_spans(section(path, "Optional extras")) for path in READMES)
    assert en == zh
    assert len(en) >= 12


@pytest.mark.parametrize("path, offline", [(README, "offline"), (README_ZH, "离线")], ids=["en", "zh"])
def test_readme_extras_describe_map_render(path, offline):
    text = section(path, "Optional extras")
    for s in ("tutor-any-lecture map render --unit DIR", "--no-png", "--obsidian", "map-<view>.png", "SHA-256",
              "CHROME_PATH", offline):
        assert s in text, s


@pytest.mark.parametrize("path", READMES, ids=lambda p: p.name)
def test_readmes_describe_renders_and_copies(path):
    for name in ("Install", "Upgrading and removing"):
        text = section(path, name)
        for s in ("handwritten-notes-pdf", "excalidraw-concept-map"):
            assert s in text, (name, s)
    thanks = section(path, "Acknowledgements")
    for s in ("React", "KaTeX", "LXGW WenKai", "Patrick Hand", "Nanum Pen Script"):
        assert s in thanks, s
    assert "THIRD_PARTY_NOTICES.md" in relative_links(section(path, "License"))
    text = read(path)
    for s in ("Xiaolai", "小赖", "Excalifont", "mermaid-to-excalidraw", "companion pages", "配套页面",
              "when they render", "渲染时还要加载", "first render", "第一次渲染"):
        assert s not in text, s


# ---- R6. safety and privacy ----

@pytest.mark.parametrize("path, word", [(README, "telemetry"), (README_ZH, "遥测")], ids=["en", "zh"])
def test_readme_safety_states_the_settings(path, word):
    text = section(path, "Safety and privacy")
    for s in ("`downloads`", "`ask`", "`allow`", "`public_video_audio`", word, "agent"):
        assert s in text, s


# ---- R7. FAQ ----

@pytest.mark.parametrize("path", READMES, ids=lambda p: p.name)
def test_faq_questions(path):
    assert h3s(section(path, "FAQ")) == FAQ[path]


# ---- R8. upgrading and removing ----

@pytest.mark.parametrize("path", READMES, ids=lambda p: p.name)
def test_readme_upgrading_and_removing(path):
    text = section(path, "Upgrading and removing")
    for s in ("git pull", "--cli-only", "uv tool uninstall tutor-any-lecture", "~/.tutor-any-lecture", "cli-path",
              "~/.claude/skills/tutor-any-lecture", "~/TutorAnyLecture"):
        assert s in text, s


ANOTHER_SKILL_SENTENCE = {
    README: "A skill of the same name that is not from this project is left alone, and the output names it.",
    README_ZH: "同名但不是本项目的 skill 会原样保留,并在输出里点名。",
}
REMOVE_ONLY_OURS = {README: "only if they came from this project", README_ZH: "只删来自本项目的"}
COPIES_THREE_AGAIN = {README: "copies the three skills again", README_ZH: "重新复制三个 skill"}


@pytest.mark.parametrize("path", READMES, ids=lambda p: p.name)
def test_readmes_say_another_skill_is_left_alone(path):
    assert ANOTHER_SKILL_SENTENCE[path] in section(path, "Install")
    (copies,) = [line for line in section(path, "Upgrading and removing").splitlines()
                 if line.startswith("- ") and "`handwritten-notes-pdf`" in line]
    assert REMOVE_ONLY_OURS[path] in copies


@pytest.mark.parametrize("path", READMES, ids=lambda p: p.name)
def test_readme_upgrade_copies_all_three_skills(path):
    text = section(path, "Upgrading and removing")
    assert COPIES_THREE_AGAIN[path] in text
    assert "copies the skill again" not in text and "重新复制 skill" not in text


# ---- T1. the same commands in both READMEs ----

def test_readmes_show_the_same_commands():
    en, zh = commands(read(README)), commands(read(README_ZH))
    assert en == zh, (sorted(en - zh), sorted(zh - en))
    assert len(en) >= 10


# ---- T2. every path a public doc names exists ----

def test_public_docs_name_only_existing_paths():
    missing = []
    for doc in PUBLIC_DOCS:
        text = read(doc)
        missing += [(doc.name, t) for t in relative_links(text) if not (doc.parent / t).exists()]
        missing += [(doc.name, p) for p in named_paths(text) if not path_exists(p)]
    assert missing == []
    checked = relative_links(read(README)) + named_paths(read(README))
    assert len(checked) >= 8
    github_docs = [d for d in PUBLIC_DOCS if d.parent.name == ".github" or d.parent.parent.name == ".github"]
    assert [(d.name, relative_links(read(d))) for d in github_docs if relative_links(read(d))] == []


def test_v1_showcase_is_gone():
    left = [p for d in ("assets", "examples") for p in (ROOT / d).rglob("*")
            if p.is_file() and p.name != ".DS_Store"]
    assert left == []


# ---- T3. no v1 leftover, no template trace, no private term ----

def test_public_docs_hold_no_v1_leftovers():
    found = [(d.name, s) for d in PUBLIC_DOCS for s in V1_LEFTOVERS if s in read(d)]
    assert found == []


def test_public_docs_avoid_template_traces():
    found = []
    for doc in PUBLIC_DOCS:
        text = read(doc)
        found += [(doc.name, s) for s in TEMPLATE_TRACES if s in text]
        if "d97757" in text.lower():
            found.append((doc.name, "D97757"))
        found += [(doc.name, line) for line in text.splitlines() if line.startswith("#") and all_caps_heading(line)]
    assert found == []


def test_public_docs_hold_no_private_terms():
    terms = [t.casefold() for t in denylist_terms()]
    docs = list(PUBLIC_DOCS) + [ROOT / "CHANGELOG.md"]
    hits = [(d.name, i) for d in docs for i, t in enumerate(terms) if t and t in read(d).casefold()]
    # Report the term's position in the list only, never the term itself.
    assert hits == []


def test_template_trace_helpers_catch_what_they_must():
    assert all_caps_heading("## WHAT IT DOES")
    assert not all_caps_heading("## FAQ")
    assert not all_caps_heading("### A. npx skills add (recommended)")
    assert not all_caps_heading("## 一节课会变成什么")
    assert blockquote_lines("> one\n>\n> two\ntext") == ["one", "two"]
    assert commands("```text\nrun `bash install.sh --yes` now\n```") == {"bash install.sh --yes"}


# ---- G1. governance files ----

def test_governance_files_say_what_they_must():
    assert [p.name for p in GOVERNANCE if not p.is_file()] == []
    contributing = read(CONTRIBUTING)
    assert ADAPTER_TEMPLATE_DOC in relative_links(contributing)
    assert "pytest" in contributing
    security = read(SECURITY)
    assert "Report a vulnerability" in security and "public issue" in security
    in_scope = security.split("\n## In scope\n", 1)[1].split("\n## ", 1)[0]
    assert "Text in lecture material" in in_scope
    for template in (BUG_TEMPLATE, ADAPTER_TEMPLATE):
        meta = front_matter(template)
        assert meta.get("name") and meta.get("about"), template.name
    assert "doctor --json" in read(BUG_TEMPLATE)
    assert "- Version (`tutor-any-lecture --version`):" in read(BUG_TEMPLATE).splitlines()
    adapter = read(ADAPTER_TEMPLATE)
    headings = [line for line in read(ROOT / ADAPTER_TEMPLATE_DOC).splitlines() if line.startswith("## ")]
    assert len(headings) == 7
    assert [h for h in headings if h not in adapter.splitlines()] == []
    assert f"`{ADAPTER_TEMPLATE_DOC}`" in adapter
    assert len([line for line in read(PR_TEMPLATE).splitlines() if line.startswith("- [ ]")]) >= 4
    for readme in READMES:
        links = relative_links(section(readme, "Contributing"))
        assert "CONTRIBUTING.md" in links and "SECURITY.md" in links, readme.name


@pytest.mark.parametrize("path, question, said", [
    (README, "How do I get the cards into Anki?",
     ["keeps the cards' due dates and review history", "replaces their text and tags", "leave existing notes as they are",
      "note type", "Front and Back", "问答题", "正面", "背面",
      "by its English name, Basic, so an Anki in any other language, Chinese included, may not find it"]),
    (README_ZH, "卡片怎么导入 Anki?",
     ["到期日和复习记录", "文字和标签会被替换", "保留已有笔记不变", "笔记模板", "正面", "背面", "问答题",
      "英文名 Basic,所以非英文版的 Anki(包括中文版)可能找不到它"]),
], ids=["en", "zh"])
def test_anki_answer_says_what_an_import_replaces(path, question, said):
    text = read(path)
    answer = text.split(f"### {question}\n", 1)[1].split("\n### ", 1)[0]
    assert [s for s in said if s not in answer] == []


# ---- W1. no milestone names; W3. the companion skills name the current skill ----

MILESTONE = re.compile(r"(?<![A-Za-z0-9])M[12](?![A-Za-z0-9])")
COMPANIONS = [ROOT / "skills" / "excalidraw-concept-map" / "SKILL.md", ROOT / "skills" / "handwritten-notes-pdf" / "SKILL.md"]


def test_documents_never_name_a_milestone():
    docs = list(PUBLIC_DOCS) + [ROOT / "CHANGELOG.md"] + sorted((ROOT / "skills").rglob("*.md"))
    assert len(docs) > len(PUBLIC_DOCS) + 10
    found = [(str(d.relative_to(ROOT)), m.group()) for d in docs for m in MILESTONE.finditer(read(d))]
    assert found == []


def test_companion_skills_name_the_current_skill():
    for path in COMPANIONS:
        text = read(path)
        assert "lecture-tutor" not in text and "第 8 步" not in text, path
        meta = front_matter(path)
        assert "tutor-any-lecture" in meta["description"], path


# ---- photos of slides ----

PHOTOS_SENTENCE = {
    README: "Photos of slides (JPEG or PNG) work when your agent can read images; "
            "the skill checks this first.",
    README_ZH: "课件照片(JPEG 或 PNG)在 agent 能看图时也能用;skill 会先检查这一点。",
}
SENTENCE_END = {README: re.compile(r"(?<=[.!?])\s+"), README_ZH: re.compile(r"(?<=[。!?])")}
PHOTO_AND_EXPORT = {README: ("photo", "export"), README_ZH: ("照片", "导出")}


def faq_answer(path: Path, question: str) -> str:
    """The text under one FAQ question, up to the next question."""
    lines = section(path, "FAQ").splitlines()
    start = lines.index("### " + question)
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("### ")), len(lines))
    return "\n".join(lines[start + 1:end]).strip()


@pytest.mark.parametrize("path", READMES, ids=lambda p: p.name)
def test_faq_says_photos_of_slides_work(path):
    answer = faq_answer(path, FAQ[path][1])
    assert PHOTOS_SENTENCE[path] in answer
    photo, export = PHOTO_AND_EXPORT[path]
    sentences = [s for s in SENTENCE_END[path].split(answer) if s.strip()]
    assert len(sentences) >= 2
    assert [s for s in sentences if photo in s.casefold() and export in s.casefold()] == []
    assert "photos of slides" in read(ROOT / "CHANGELOG.md")
