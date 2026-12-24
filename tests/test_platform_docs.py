# tests/test_platform_docs.py
"""The platform adapters keep the template, name their profile key, and never ask for a password or cookie."""
import re
from pathlib import Path

import pytest

from tutor_any_lecture.profile import PLATFORM_KEYS

ROOT = Path(__file__).resolve().parents[1]
ADAPTERS = ROOT / "skills" / "tutor-any-lecture" / "references" / "adapters"
TEMPLATE = ADAPTERS / "TEMPLATE.md"
PROFILE_DOC = ROOT / "skills" / "tutor-any-lecture" / "references" / "profile.md"
GENERAL = {"TEMPLATE", "import", "local", "url", "photos"}

STAY = (
    "Where the school or the platform allows it, suggest that the learner ticks the option to stay signed in "
    "when they sign in, so the agent stops at sign-in pages less often."
)
PWM = (
    "If the agent is connected to a password manager that asks the learner to confirm each item it fills, "
    "the learner may let it fill the sign-in; the agent never sees, types or stores the password."
)


# ---- local helpers ----

def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def all_adapters() -> list[Path]:
    return sorted(ADAPTERS.glob("*.md"))


def platform_adapters() -> list[Path]:
    return [p for p in all_adapters() if p.stem not in GENERAL]


def new_adapters() -> list[Path]:
    return [p for p in platform_adapters() if p.stem not in {"moodle", "panopto"}]


def h2_lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("## ")]


def before_first_h2(text: str) -> str:
    lines = text.splitlines()
    end = next(i for i, line in enumerate(lines) if line.startswith("## "))
    return "\n".join(lines[:end])


def h2_section(text: str, heading: str) -> str:
    """The lines after ``## <heading>`` up to the next ``## `` line, heading left out."""
    lines = text.splitlines()
    start = lines.index(f"## {heading}")
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return "\n".join(lines[start + 1:end])


def after_last_h2(text: str) -> str:
    lines = text.splitlines()
    last = max(i for i, line in enumerate(lines) if line.startswith("## "))
    return "\n".join(lines[last + 1:])


SENSITIVE = re.compile(r"password|cookie|credential|passcode", re.IGNORECASE)
NEGATION = re.compile(r"\b(never|not|no|without)\b|n't", re.IGNORECASE)


def sentences(text: str) -> list[str]:
    """Pieces of each line, split at whitespace that follows ., ! or ?."""
    return [s for line in text.splitlines() for s in re.split(r"(?<=[.!?])\s+", line) if s]


def password_or_cookie_instructions(text: str) -> list[str]:
    """Sentences that name a password, cookie, credential or passcode without a negation."""
    return [s for s in sentences(text) if SENSITIVE.search(s) and not NEGATION.search(s)]


def verified_section(text: str) -> list[str]:
    """The lines of the last section that are not blank."""
    return [line for line in h2_section(text, 'Verified by (name/date) or "experimental"').splitlines() if line.strip()]


def names_a_real_run(lines: list[str]) -> bool:
    """Whether the section begins with who ran the steps on a real lecture and then in which month (YYYY-MM).

    A line that begins by saying that nobody has, or that the steps were written from public pages, does not count,
    though it may hold a month too."""
    first = lines[0] if lines else ""
    return bool(re.search(r"[^\W\d_].*\b[0-9]{4}-(0[1-9]|1[0-2])\b", first)) and not first.casefold().startswith(
        ("experimental", "not ", "written "))


# ---- A1. the template's headings, and whether it was verified ----

@pytest.mark.parametrize("path", [p for p in all_adapters() if p != TEMPLATE], ids=lambda p: p.name)
def test_every_adapter_keeps_the_template_headings(path):
    template = h2_lines(read(TEMPLATE))
    assert len(template) == 7
    assert h2_lines(read(path)) == template


@pytest.mark.parametrize("path", [p for p in all_adapters() if p != TEMPLATE], ids=lambda p: p.name)
def test_every_adapter_says_whether_it_was_verified(path):
    text = read(path)
    assert names_a_real_run(verified_section(text)) or "experimental" in after_last_h2(text).casefold()


def test_the_verified_section_takes_two_forms():
    heading = '## Verified by (name/date) or "experimental"\n'
    assert names_a_real_run(verified_section(heading + "\na contributor, 2026-11\n"))
    for other in ("", "\na contributor\n", "\nexperimental\n",
                  "\nWritten from public documentation read on 2026-11-26; not yet run on a real lecture:\n"):
        assert not names_a_real_run(verified_section(heading + other)), other
    assert "Written from public documentation read on YYYY-MM-DD" in after_last_h2(read(TEMPLATE))


def test_what_counts_as_a_real_run():
    for first in ("Experimental, 2026-11", "Not run yet; pages read 2026-11", "experimental"):
        assert not names_a_real_run([first]), first
    extraction = verified_section(read(ADAPTERS / "panopto.md"))[0]
    assert extraction.startswith("The v1 extraction path ")
    assert "was used on real lecture recordings at one institution from 2026-10" in extraction
    for first in ("a contributor, 2026-11", extraction):
        assert names_a_real_run([first]), first
    assert not names_a_real_run(["2026-11"]) and not names_a_real_run(["2026-11, a contributor"])


# ---- A2. a platform's name is its file name and its profile key ----

def test_platform_keys_are_the_platform_adapters():
    stems = [p.stem for p in platform_adapters()]
    assert set(PLATFORM_KEYS) == set(stems)
    assert list(PLATFORM_KEYS) == sorted(PLATFORM_KEYS)
    for path in platform_adapters():
        assert re.fullmatch(r"[a-z][a-z0-9]*", path.stem), path.name
        first = read(path).splitlines()[0]
        assert "`platforms`" in first and f"`{path.stem}`" in first, path.name
    bullet = next(line for line in read(PROFILE_DOC).splitlines() if line.startswith("  - for `platforms`"))
    for key in PLATFORM_KEYS:
        assert f"`{key}`" in bullet, key


def test_template_says_how_a_platform_is_named():
    head = before_first_h2(read(TEMPLATE))
    for s in ("**Naming.**", "PLATFORM_KEYS", "tests/test_platform_docs.py", "<canvas_url>", "adds no new command"):
        assert s in head, s


# ---- A4. what a helper script may do ----

def test_template_says_what_a_helper_script_may_do():
    head = before_first_h2(read(TEMPLATE))
    for s in ("**Helper scripts.**", "scripts/<platform>_extract.js", "fetch", "document.cookie", '{"segments"',
              "`.json`", "acquire import --file F --unit DIR", "Without such a script"):
        assert s in head, s


# ---- A5. sign-in advice in every browser adapter ----

def test_browser_adapters_hold_the_sign_in_advice():
    for path in [TEMPLATE, ADAPTERS / "moodle.md", ADAPTERS / "panopto.md"] + new_adapters():
        text = read(path)
        assert STAY in text and PWM in text, path.name
    for path in new_adapters():
        steps = h2_section(read(path), "Read-only steps")
        assert STAY in steps and PWM in steps, path.name
    for path in [TEMPLATE, ADAPTERS / "moodle.md", ADAPTERS / "panopto.md"] + new_adapters():
        assert "Verify you are human" in h2_section(read(path), "Read-only steps"), path.name


# ---- A6. no adapter asks for a password or a cookie ----

@pytest.mark.parametrize("path", all_adapters(), ids=lambda p: p.name)
def test_no_adapter_asks_for_a_password_or_cookie(path):
    assert password_or_cookie_instructions(read(path)) == []


def test_the_password_check_catches_instructions():
    for bad in ("Ask the learner for their password.", "Paste the session cookie into the command.",
                "Type the Zoom passcode for them."):
        assert password_or_cookie_instructions(bad) == [bad]
    for good in ("Never type a password.", "The tool uses no cookies.", PWM):
        assert password_or_cookie_instructions(good) == []


# ---- A3. the profile accepts every platform key ----

def test_profile_accepts_every_platform_key(tmp_cfg):
    from tutor_any_lecture.profile import set_value

    assert {
        "blackboard", "brightspace", "canvas", "chaoxing", "coursera", "echo360", "edx", "icourse163", "kaltura",
        "moodle", "panopto", "teams", "xuetangx", "yuja", "yuketang", "zoom"
    } <= set(PLATFORM_KEYS)
    profile = set_value("platforms", "{" + ", ".join(f"{k}: https://{k}.example.org" for k in PLATFORM_KEYS) + "}")
    assert profile.platforms == {k: f"https://{k}.example.org" for k in PLATFORM_KEYS}


def test_an_unknown_platform_names_the_allowed_keys(tmp_cfg):
    from tutor_any_lecture.profile import ProfileError, set_value

    with pytest.raises(ProfileError) as caught:
        set_value("platforms", "{videosite: https://example.org}")
    assert str(caught.value) == "platforms: 'videosite' is not allowed; allowed keys: " + ", ".join(PLATFORM_KEYS)


# ---- A7. each new adapter fills the template the same way ----

LMS = {"canvas", "blackboard", "brightspace"}
COURSE_SITES = ("coursera", "edx", "icourse163", "xuetangx", "yuketang", "chaoxing")
VIDEO = {"echo360", "kaltura", "yuja", "zoom"} | set(COURSE_SITES)
MEETING = {"zoom", "teams"}
DOES_NOT_DOWNLOAD = (
    "This adapter does not download the recording; it reads a caption or transcript file the platform lets the "
    "learner save."
)
AGENT_SPECIFIC = ["javascript_tool", "Claude in Chrome", "mcp__"]
FENCE_LINE = re.compile(r"^\s*(`{3}|~{3})")


def adapter(stem: str) -> str:
    return read(ADAPTERS / f"{stem}.md")


@pytest.mark.parametrize("path", new_adapters(), ids=lambda p: p.name)
def test_new_adapters_fill_the_template(path):
    text = read(path)
    lines = text.splitlines()
    assert lines[0].startswith("Adapter: ") and "../agents/" in lines[0]
    assert re.search(r"`tutor-any-lecture [^`]+`", h2_section(text, "Platform"))
    where = h2_section(text, "Where transcripts/captions live")
    assert any(line.startswith("When there is none:") for line in where.splitlines())
    assert "[import](import.md)" in where and "acquire import --file F --unit DIR" in where
    steps = h2_section(text, "Read-only steps")
    assert any(line.startswith("1. ") for line in steps.splitlines())
    assert "stop and ask the learner to sign in" in steps
    downloads = h2_section(text, 'Downloads offered?')
    for s in ("`downloads`", "DRM", DOES_NOT_DOWNLOAD):
        assert s in downloads, s
    if path.stem not in LMS:
        assert "public_video_audio" in downloads and "url.md" in downloads
    pitfalls = h2_section(text, "Known pitfalls")
    assert len([line for line in pitfalls.splitlines() if line.startswith("- ")]) >= 2
    assert len(lines) <= 60
    assert "![" not in text
    assert not any(FENCE_LINE.match(line) for line in lines)
    for word in AGENT_SPECIFIC + ["downloads are disabled"]:
        assert word not in text, word


# ---- A8. experimental, and the pages it was written from ----

CITATION = re.compile(r"^- \[[^\]]+\]\((https://[^)\s]+)\)$")
INSTITUTION_ENDINGS = (".edu", ".ac.uk", ".edu.cn", ".edu.au", ".ac.jp", ".edu.hk", ".ac.nz", ".edu.sg")


@pytest.mark.parametrize("path", new_adapters(), ids=lambda p: p.name)
def test_new_adapters_are_experimental_and_cite_their_sources(path):
    lines = verified_section(read(path))
    if names_a_real_run(lines):
        return
    assert lines[0] == "experimental"
    assert re.fullmatch(
        r"Written from public documentation read on [0-9]{4}-[0-9]{2}-[0-9]{2}; not yet run on a real lecture:", lines[1]
    )
    assert [line for line in lines[2:] if CITATION.match(line)]


@pytest.mark.parametrize("path", new_adapters(), ids=lambda p: p.name)
def test_cited_pages_are_not_institution_pages(path):
    lines = verified_section(read(path))
    hosts = [re.match(r"https://([^/?#]+)", m.group(1)).group(1).lower() for m in map(CITATION.match, lines) if m]
    assert hosts or names_a_real_run(lines)
    assert [h for h in hosts if h.endswith(INSTITUTION_ENDINGS)] == []


EXTRACTS = "These pages could be read only through search-engine extracts, because they could not be opened directly: "
# adapter -> the host whose cited pages were read only through search-engine extracts
EXTRACT_HOSTS = {
    "xuetangx": "www.xuetangx.com",
}


def test_pages_read_through_search_extracts_are_named():
    for stem, host in EXTRACT_HOSTS.items():
        lines = verified_section(adapter(stem))
        cited = [m.group(1) for m in map(CITATION.match, lines) if m]
        sentence = next(line for line in lines if line.startswith(EXTRACTS))
        assert sentence.endswith("."), stem
        named = sentence[len(EXTRACTS):-1].split(", ")
        # every cited page of that host is named, and only pages the adapter cites
        assert named == [u for u in cited if u.startswith(f"https://{host}/")], stem
    assert {p.stem for p in all_adapters() if "search-engine extract" in read(p)} == set(EXTRACT_HOSTS)


def test_no_address_has_its_language_twice():
    assert [p.name for p in sorted((ROOT / "skills").rglob("*.md")) if "/en/en/" in read(p)] == []


# what each corrected adapter must cite or say, and what it must no longer
CORRECTED = {
    "canvas": (["https://community.instructure.com/en/kb/articles/662841-how-do-i-view-course-files", "Download"],
               ["662843"]),
    "chaoxing": (["超星教师发展", "has nothing to do with"], []),
    "edx": (["https://docs.openedx.org/en/latest/learners/index.html"], ["front_matter/index.html"]),
    "coursera": (["https://www.coursera.support/s/article/learner-000001245"],
                 ["209818643", "learner-000002049", "only once most"]),
    "zoom": (["Since 2026-05-18, closed captions can no longer be saved or downloaded"], ["no longer offered"]),
    "teams": (["Can't download, which prevents the download of the transcript"], ["which hides"]),
}


@pytest.mark.parametrize("stem", CORRECTED)
def test_adapters_say_what_the_cited_pages_say(stem):
    said, gone = CORRECTED[stem]
    text = adapter(stem)
    for s in said:
        assert s in text, s
    for s in gone:
        assert s not in text, s


# ---- A10. a public link is tried with acquire url --info first ----

def test_video_adapters_try_the_link_first():
    for stem in sorted(VIDEO):
        text = adapter(stem)
        assert "acquire url --url U --info" in text and "(url.md)" in text, stem


# ---- A11. where each kind of platform hands over ----

def test_meeting_players_hand_over_transcript_files():
    for stem in sorted(MEETING):
        text = adapter(stem)
        assert "acquire import --file F --unit DIR" in text and "(import.md)" in text, stem


def test_learning_platforms_hand_over_slides_and_recordings():
    for stem in sorted(LMS):
        text = adapter(stem)
        assert "slides --pdf F --unit DIR" in text, stem
        for link in ("panopto.md", "echo360.md", "kaltura.md", "yuja.md", "zoom.md"):
            assert f"({link})" in text, (stem, link)


# ---- B2. the course sites ----

CHINESE_FIRST = {
    "icourse163": "Adapter: 中国大学MOOC (icourse163).",
    "xuetangx": "Adapter: 学堂在线 (xuetangx).",
    "yuketang": "Adapter: 雨课堂 (yuketang).",
    "chaoxing": "Adapter: 学习通 (chaoxing).",
}
FIXED_ADDRESS = (
    "A site whose address is the same for everyone writes it in full; its `platforms` value is optional and, "
    "when set, replaces that address."
)


def test_course_sites_have_adapters():
    for stem in COURSE_SITES:
        assert (ADAPTERS / f"{stem}.md").is_file(), stem
        assert stem in PLATFORM_KEYS, stem


def test_chinese_platform_adapters_name_both_names():
    for stem, expected in CHINESE_FIRST.items():
        first = adapter(stem).splitlines()[0]
        # up to and including the first full stop that is followed by a space
        assert first[: first.index(". ") + 1] == expected, stem


@pytest.mark.parametrize("path", new_adapters(), ids=lambda p: p.name)
def test_url_patterns_name_a_placeholder_or_the_vendor_site(path):
    patterns = h2_section(read(path), "URL patterns")
    assert f"<{path.stem}_url>" in patterns or "`https://" in patterns  # a full address in backticks
    assert "<course_id>" not in patterns


def test_template_says_a_fixed_address_is_written_in_full():
    assert FIXED_ADDRESS in before_first_h2(read(TEMPLATE))
    (row,) = [line for line in read(PROFILE_DOC).splitlines() if line.startswith("| `platforms` |")]
    assert "a value replaces that address" in row


# ---- A12. the documents point to the new adapters ----

def faq_answer(text: str, question: str) -> str:
    lines = text.splitlines()
    start = lines.index(f"### {question}")
    end = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("#"))
    return "\n".join(lines[start + 1:end])


def test_documents_point_to_the_new_adapters():
    skill = read(ROOT / "skills" / "tutor-any-lecture" / "SKILL.md")
    assert "`references/adapters/<platform>.md`" in skill
    assert (
        "a page on Canvas, Blackboard, Brightspace, Echo360, Kaltura, YuJa, Zoom, Teams, Coursera, edX or a Chinese "
        "course platform (icourse163, xuetangx, yuketang, chaoxing): its experimental adapter"
    ) in skill
    assert "Pages read in a browser (Panopto, Moodle and the platforms above)" in skill
    readme, readme_zh = read(ROOT / "README.md"), read(ROOT / "README.zh-CN.md")
    assert (
        "Experimental adapters, written from public documentation and not yet run on a real lecture, describe "
        "Canvas, Blackboard, Brightspace, Echo360, Kaltura, YuJa, Zoom, Teams/Stream, Coursera, edX, 中国大学MOOC, "
        "学堂在线, 雨课堂 and 学习通."
    ) in faq_answer(readme, "Which sources can it read?")
    assert (
        "实验性的 adapter 按公开文档写成,还没在真实的课上跑过,覆盖 Canvas、Blackboard、Brightspace、Echo360、Kaltura、"
        "YuJa、Zoom、Teams/Stream、Coursera、edX、中国大学MOOC、学堂在线、雨课堂和学习通。"
    ) in faq_answer(readme_zh, "能读哪些材料?")
    agents = faq_answer(readme, "Which agents does it work with?")
    assert (
        "Browser tools are needed only for pages read in a browser: Panopto, Moodle and the platforms of the "
        "experimental adapters."
    ) in agents
    assert "only for Panopto and Moodle pages" not in agents
    agents_zh = faq_answer(readme_zh, "支持哪些 agent?")
    assert "只有在浏览器里读的页面需要浏览器工具:Panopto、Moodle,以及实验性 adapter 里的平台。" in agents_zh
    assert "只有 Panopto 和 Moodle 页面" not in agents_zh
    changelog = read(ROOT / "CHANGELOG.md").split("\n## ")[1]
    bullet = next(line for line in changelog.splitlines() if line.startswith("- Start from what you have:"))
    assert bullet.endswith(
        "Experimental adapters, written from public documentation, describe Canvas, Blackboard, Brightspace, "
        "Echo360, Kaltura, YuJa, Zoom, Teams/Stream, Coursera, edX, 中国大学MOOC, 学堂在线, 雨课堂 and 学习通."
    )
    url_doc = read(ADAPTERS / "url.md")
    assert "their experimental adapters" in url_doc
    pitfall = next(line for line in url_doc.splitlines() if line.startswith("- A video that needs a login"))
    assert pitfall.endswith("On Coursera, edX and the Chinese course platforms, follow their experimental adapters.")
    contributing = read(ROOT / "CONTRIBUTING.md")
    for s in ("PLATFORM_KEYS", "tests/test_platform_docs.py", "helper script"):
        assert s in contributing, s


# ---- which account to use ----

WHICH_ACCOUNT = ("If the page only asks which account to use, and just one is signed in, pick it; with several, ask the "
                 "learner which.")
FILE_ADAPTERS = {"import.md", "local.md", "photos.md", "url.md"}  # they open no page behind a sign-in


def test_every_place_on_signing_in_says_which_account():
    folder = ROOT / "skills" / "tutor-any-lecture" / "references"
    pages = [p for p in sorted((folder / "adapters").glob("*.md")) if p.name not in FILE_ADAPTERS]
    assert len(pages) == 17  # sixteen platforms and the template
    pages.append(folder / "agents" / "generic.md")
    assert [p.name for p in pages if read(p).count(WHICH_ACCOUNT) != 1] == []
    after = f"the agent never sees, types or stores the password. {WHICH_ACCOUNT}"
    assert [p.name for p in pages if after not in read(p)] == []
    assert [p.name for p in pages if "already signed in, pick it" in read(p)] == []


# ---- the agent notes (M2a Task 16c) ----

AGENTS = ROOT / "skills" / "tutor-any-lecture" / "references" / "agents"
# note -> the agent's name, as its third line writes it; its title too, with the old name of one behind it
NEW_AGENTS = {
    "grok-build": "Grok Build",
    "gemini-cli": "Gemini CLI",
    "opencode": "OpenCode",
    "copilot-cli": "GitHub Copilot CLI",
}
FORMERLY = {"grok-build": " (formerly Cursor)"}
OLD_AGENTS = {"claude-code", "codex", "generic"}
AGENT_HEADINGS = ["## Install", "## Running the command", "## Second reading", "## Browser tools", "## Sources"]
NEVER_ASK = "Never ask for a password or a cookie to make up for a missing browser."
LEARNER_APPROVES = (
    "The learner answers the agent's approval prompts; never change the agent's permission settings to skip them."
)
CODE_SPAN = re.compile(r"`([^`\n]+)`")
AGENTS_VALUE = re.compile(r"(?<!\S)(?:--agents|-Agents)\s+(\S+)")


def agent_note(stem: str) -> str:
    return read(AGENTS / f"{stem}.md")


def agent_notes() -> list[Path]:
    return sorted(AGENTS.glob("*.md"))


def code_spans(text: str) -> list[str]:
    return CODE_SPAN.findall(text)


def agents_and_cli_only(span: str) -> bool:
    """The span gives an installer both flags, a pair it refuses with exit 2."""
    return ("--agents" in span and "--cli-only" in span) or ("-Agents" in span and "-CliOnly" in span)


def offered_agents(text: str) -> list[str]:
    """Every value the code spans pass to ``--agents`` or ``-Agents``, lower-cased."""
    return [name.lower() for span in code_spans(text) for value in AGENTS_VALUE.findall(span)
            for name in value.split(",")]


def test_the_agent_notes_are_the_seven():
    assert {p.stem for p in agent_notes()} == set(NEW_AGENTS) | OLD_AGENTS


# B3
@pytest.mark.parametrize("stem", NEW_AGENTS)
def test_new_agent_notes_have_one_shape(stem):
    text = agent_note(stem)
    lines = text.splitlines()
    assert lines[0] == f"# {NEW_AGENTS[stem]}{FORMERLY.get(stem, '')}"
    assert lines[2] == f"The workflow is SKILL.md's; this page only maps it onto {NEW_AGENTS[stem]}."
    assert h2_lines(text) == AGENT_HEADINGS
    assert len(lines) <= 50


@pytest.mark.parametrize("path", agent_notes(), ids=lambda p: p.name)
def test_every_agent_note_says_who_reads_a_second_time(path):
    headings = h2_lines(read(path))
    assert headings.count("## Second reading") == 1
    assert headings[headings.index("## Second reading") - 1] in ("## Running the command", "## Calling the command")
    part = h2_section(read(path), "Second reading")
    reader = {
        "claude-code.md": "Never use `fork`", "codex.md": "`fork_turns`, set it to `none`", "gemini-cli.md": "`generalist`",
        "opencode.md": "`general`", "copilot-cli.md": "`general-purpose`", "grok-build.md": "`general-purpose`",
        "generic.md": "otherwise do it yourself",
    }
    assert reader[path.name] in part


# B4
@pytest.mark.parametrize("stem", NEW_AGENTS)
def test_new_agent_notes_say_where_skills_load_from(stem):
    install = h2_section(agent_note(stem), "Install")
    assert (any(re.search(r"skills?/", span) for span in code_spans(install))
            or "Its documentation names no skills folder" in install)
    for s in ("--cli-only", "-CliOnly", "powershell -NoProfile -ExecutionPolicy Bypass -File",
              "`npx skills add hypersupersheep/tutor-any-lecture -g`"):
        assert s in install, s


@pytest.mark.parametrize("path", agent_notes(), ids=lambda p: p.name)
def test_no_agent_note_pairs_agents_with_cli_only(path):
    assert [span for span in code_spans(read(path)) if agents_and_cli_only(span)] == []


# B5
@pytest.mark.parametrize("stem", NEW_AGENTS)
def test_new_agent_notes_say_how_the_command_runs(stem):
    running = h2_section(agent_note(stem), "Running the command")
    for s in (r"`'\''`", "In PowerShell", "`''`", "cli-path", "acquire local", LEARNER_APPROVES):
        assert s in running, s


@pytest.mark.parametrize("path", agent_notes(), ids=lambda p: p.name)
def test_every_agent_note_names_the_long_commands(path):
    (sentence,) = [s for s in sentences(read(path)) if "can run for many minutes" in s]
    assert "`keyframes`" in sentence


# B6
@pytest.mark.parametrize("path", agent_notes(), ids=lambda p: p.name)
def test_agent_notes_offer_only_the_installers_agents(path):
    assert set(offered_agents(read(path))) <= {"claude", "codex", "agents"}


def test_the_installer_flag_checks_catch_a_wrong_command():
    assert agents_and_cli_only("bash install.sh --agents agents --cli-only")
    assert agents_and_cli_only("install.ps1 -CliOnly -Agents agents")
    assert not agents_and_cli_only("bash install.sh --yes --cli-only")
    assert offered_agents("`--agents claude,Cursor` or `install.ps1 -Agents gemini -Yes`") == [
        "claude", "cursor", "gemini"]
    assert offered_agents("--agents cursor, outside a code span") == []


# B7
@pytest.mark.parametrize("stem", NEW_AGENTS)
def test_new_agent_notes_say_whether_there_is_a_browser(stem):
    browser = h2_section(agent_note(stem), "Browser tools")
    for s in ("](../adapters/panopto.md)", "](../adapters/moodle.md)", "](generic.md#no-browser-tools)", NEVER_ASK):
        assert s in browser, s


@pytest.mark.parametrize("path", agent_notes(), ids=lambda p: p.name)
def test_no_agent_note_asks_for_a_password_or_cookie(path):
    assert password_or_cookie_instructions(read(path)) == []


# B9
@pytest.mark.parametrize("stem", NEW_AGENTS)
def test_new_agent_notes_cite_their_sources(stem):
    lines = [line for line in h2_section(agent_note(stem), "Sources").splitlines() if line.strip()]
    assert re.fullmatch(
        r"Written from public documentation read on [0-9]{4}-[0-9]{2}-[0-9]{2}; not yet run end to end:", lines[0]
    )
    cited = [m.group(1) for m in map(CITATION.match, lines[1:]) if m]
    # one bullet per page, and nothing else
    assert cited and len(cited) == len(lines) - 1
    hosts = [re.match(r"https://([^/?#]+)", url).group(1).lower() for url in cited]
    assert [h for h in hosts if h.endswith(INSTITUTION_ENDINGS)] == []


# B7, over the older notes too
@pytest.mark.parametrize("path", agent_notes(), ids=lambda p: p.name)
def test_agent_notes_hold_the_sign_in_advice(path):
    text = read(path)
    # where each note gives it: codex.md in its last paragraph, the others in their browser section
    if path.stem == "codex":
        advice = text.rstrip().split("\n\n")[-1]
    elif path.stem == "generic":
        advice = h2_section(text, "No browser tools").strip().split("\n\n")[-1]
        assert advice.startswith("With browser tools, use the browser's existing login and stop at a sign-in page.")
    else:
        advice = h2_section(text, "Browser tools")
    assert STAY in advice and PWM in advice
    assert "Panopto and Moodle pages" not in text
    if path.stem in OLD_AGENTS:
        assert "Panopto, Moodle and the platform adapters' pages" in text


# B8
def test_claude_code_note_describes_the_plugin_route():
    install = h2_section(agent_note("claude-code"), "Install")
    (plugin,) = [p for p in install.split("\n\n") if p.strip().startswith("**Plugin route.**")]
    add, get = "/plugin marketplace add hypersupersheep/tutor-any-lecture", "/plugin install tutor-any-lecture@tutor-any-lecture"
    assert plugin.index(add) < plugin.index(get)
    for s in ("pyproject.toml", "without git or a release tag", "skill_version", "--cli-only"):
        assert s in plugin, s
    assert plugin.count("](https://") == 1
    assert plugin.strip().endswith("This route has not yet been run end to end.")


def test_codex_note_says_the_installer_needs_network():
    (paragraph,) = [p for p in agent_note("codex").split("\n\n") if p.startswith("A sandbox")]
    needs = [paragraph.index(s) for s in ("installer", "acquire url", "first local transcription", "map render",
                                          "sheet render", "handout render")]
    assert needs == sorted(needs)
    for s in ("PyPI", "GitHub", "--no-png", "every other command works offline"):
        assert s in paragraph, s


def test_codex_note_says_what_the_sandbox_does_not_write():
    note = agent_note("codex")
    for s in ("writes outside the open folder", "config_dir", "~/TutorAnyLecture", "Do not point XDG_CONFIG_HOME"):
        assert s in note, s
    # The learner's permission, to the end of its sentence.
    assert "ask the learner to allow that command outside the sandbox, and run it again only when they do. " in note


def test_powershell_quoting_in_every_note():
    notes = {path.stem: read(path) for path in agent_notes() if "In PowerShell" in read(path)}
    assert set(notes) == set(NEW_AGENTS) | {"codex", "generic"}
    for stem, note in notes.items():
        for s in ("‘", "’", "‚", "‛", "`'Bayes’’ rule.pdf'`", "--answer", "with `&` in front of it"):
            assert s in note, (stem, s)


def test_cowork_sets_the_workspace():
    cowork = agent_note("generic").split("\n## Cowork", 1)[1]
    for s in ("profile set workspace", "in every session"):
        assert s in cowork, s


# B11
READS_AGENTS = "The agents whose documentation says they read `~/.agents/skills`:"
NONE_READS_AGENTS = "None of the agents with a note documents `~/.agents/skills`."


def linked_notes(text: str) -> set[str]:
    """The new agent notes that ``text`` links, from the agents folder itself."""
    return set(re.findall(r"\]\(([a-z-]+)\.md\)", text)) & set(NEW_AGENTS)


def test_documents_point_to_the_agent_notes():
    generic = agent_note("generic")
    skill = read(ROOT / "skills" / "tutor-any-lecture" / "SKILL.md")
    for stem in NEW_AGENTS:
        assert f"[{stem}]({stem}.md)" in generic, stem
        assert f"[{stem}](references/agents/{stem}.md)" in skill, stem
    assert "agents without a note of their own" in generic.splitlines()[2]

    install = h2_section(generic, "Install")
    offered = {stem for stem in NEW_AGENTS if "--agents agents" in h2_section(agent_note(stem), "Install")}
    named = [line for line in install.splitlines() if READS_AGENTS in line]
    assert (READS_AGENTS in install) != (NONE_READS_AGENTS in install)
    if named:
        sentence = named[0][named[0].index(READS_AGENTS) + len(READS_AGENTS):].split(". ")[0]
        assert linked_notes(sentence) == offered
    else:
        assert offered == set()

    for name, question in (("README.md", "Which agents does it work with?"), ("README.zh-CN.md", "支持哪些 agent?")):
        answer = faq_answer(read(ROOT / name), question)
        for agent in NEW_AGENTS.values():
            assert agent in answer, (name, agent)
    assert "[grok-build](references/agents/grok-build.md) (formerly Cursor)" in skill
    assert "Grok Build (formerly Cursor)" in read(ROOT / "README.md")
    assert "Grok Build(原 Cursor)" in read(ROOT / "README.zh-CN.md")
    changelog = read(ROOT / "CHANGELOG.md").split("\n## ")[1]
    (bullet,) = [line for line in changelog.splitlines() if line.startswith("- Install it on")]
    assert bullet.endswith(
        "Notes for Grok Build (formerly Cursor), Gemini CLI, OpenCode and GitHub Copilot CLI say where each one loads "
        "skills from.")


def test_no_document_uses_the_old_name_alone():
    documents = [*(ROOT / "skills").rglob("*.md"), *ROOT.glob("*.md")]
    alone = [(path.name, line) for path in documents for line in read(path).splitlines()
             if "Cursor" in line and "grok build" not in line.lower().replace("-", " ")]
    assert alone == []


def test_no_adapter_lists_the_agent_notes():
    for path in all_adapters():
        text = read(path)
        assert "claude-code.md" not in text and "codex.md" not in text, path.name
        if "It needs an agent with browser tools" in text:
            assert ("(see your agent's note in `references/agents/`; [generic](../agents/generic.md) when it has none)"
                    in text.splitlines()[0]), path.name
    needing = {p.stem for p in all_adapters() if "It needs an agent with browser tools" in read(p)}
    assert needing == {p.stem for p in platform_adapters()}


# ---- lecture pages of MIT OpenCourseWare, and what sites hand out (M2a Task 20l) ----

def test_the_url_adapter_covers_opencourseware():
    text = read(ADAPTERS / "url.md")
    (paragraph,) = [line for line in h2_section(text, "URL patterns").splitlines() if "OpenCourseWare" in line]
    for said in ("works as it is", "come from the page itself", "where YouTube cannot be reached",
                 "the same video on YouTube", "refused with the addresses it links to",
                 "pick the lecture the learner named, or ask which one"):
        assert said in paragraph, said
    order = h2_section(text, "Where transcripts/captions live")
    assert order.index("starts with the caption file of an OpenCourseWare lecture page") < order.index("1. a manual track")
    verified = verified_section(text)
    assert names_a_real_run(verified) and "Bilibili lecture (39 minutes)" in verified[0]
    assert "28 lecture pages of ten courses looked at" in " ".join(verified)


def test_the_url_adapter_says_what_to_do_when_a_site_gives_nothing():
    pitfalls = h2_section(read(ADAPTERS / "url.md"), "Known pitfalls").splitlines()
    (network,) = [line for line in pitfalls if "`cannot be reached from this network`" in line]
    assert "mainland China" in network and "its OpenCourseWare page, a copy on Bilibili" in network
    assert "Never advise ways around the network." in network
    (whole,) = [line for line in pitfalls if "archive.org" in line]
    assert "Panopto" in whole and "[local](local.md)" in whole
    (old,) = [line for line in pitfalls if "yt-dlp may be too old" in line]
    assert "run the installer again" in old


def test_the_other_documents_name_opencourseware_and_a_missing_sound_track():
    skill = ROOT / "skills" / "tutor-any-lecture"
    text = read(skill / "SKILL.md")
    assert "Works with local files, YouTube/Bilibili/MIT OpenCourseWare links," in text
    assert "a public video link, or a lecture page of MIT OpenCourseWare: [url](references/adapters/url.md)" in text
    (needs,) = [line for line in read(skill / "references" / "commands.md").splitlines()
                if line.startswith('- `acquire url` only: `{"status": "needs_user_file"')]
    assert "or the video has no sound track of its own" in needs
    changelog = read(ROOT / "CHANGELOG.md").split("\n## ")[1]
    assert "a YouTube, Bilibili or MIT OpenCourseWare link" in changelog
