"""Command-line entry point: the argparse tree, the exit-code table and the handlers.

Handler convention: a handler is a module-level function ``_cmd_<path>(args) -> int``,
registered with ``set_defaults(func=...)`` inside ``build_parser()``. It imports its
module inside the function body, so ``--help`` works even when an optional dependency
is missing. It raises, or returns one of the four exit constants; it never calls
``sys.exit`` or ``parser.error``.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import math
import re
import signal
import sys
import threading
from datetime import date
from pathlib import Path

from . import __version__

EXIT_OK = 0       # PASS or WARN, healthy transcript, doctor ready
EXIT_FAIL = 1     # a check failed
EXIT_USAGE = 2    # usage error, "not implemented" stub
EXIT_ACTION = 3   # needs user action
EXIT_INTERRUPTED = 130  # Ctrl+C (KeyboardInterrupt)
EXIT_STOPPED = 143      # SIGTERM, SIGHUP or SIGBREAK: an agent's shell timeout, a closed terminal

# Keyed by exception class name, so this module imports none of the modules defining them.
EXIT_BY_ERROR: dict[str, int] = {
    "ConsentRequired": EXIT_ACTION,
    "NeedsUserFile": EXIT_ACTION,
    "BudgetExceeded": EXIT_ACTION,
    "BackendMissing": EXIT_ACTION,
    "ModelUnavailable": EXIT_ACTION,
    "FileExistsError": EXIT_ACTION,
    "ProfileError": EXIT_FAIL,
    "PlanError": EXIT_FAIL,
    "FileNotFoundError": EXIT_FAIL,
    "AcquireError": EXIT_FAIL,
    "ValueError": EXIT_FAIL,
    # A file or folder that cannot be read or written. main() looks up the most special class
    # first, so FileExistsError and FileNotFoundError keep their own rows.
    "OSError": EXIT_FAIL,
}


def _one_line(e: Exception) -> str:
    """``str(e)`` with every run of whitespace collapsed to one space."""
    return " ".join(str(e).split())


def _not_implemented(args) -> int:
    print("not implemented", file=sys.stderr)
    return EXIT_USAGE


def _stub(sub, name) -> None:
    """Register ``name`` as a placeholder that accepts any arguments."""
    # With a NUL prefix character no argument is read as an option, so
    # "--json", "-x" and even "--help" all land in ``rest``.
    p = sub.add_parser(name, help="not implemented yet", add_help=False, prefix_chars="\x00")
    p.add_argument("rest", nargs="*")
    p.set_defaults(func=_not_implemented)


# Characters that str.splitlines() treats as line ends and json.dumps(ensure_ascii=False)
# leaves raw; escaped, so the printed object stays on one line.
_LINE_SEPARATORS = {"\x85": "\\u0085", "\u2028": "\\u2028", "\u2029": "\\u2029"}


def _print_json(obj) -> None:
    """Print ``obj`` as one JSON line on stdout.

    On Windows every non-ASCII character becomes a ``\\u`` escape, so a console with any
    code page shows the line unharmed. Elsewhere the console is UTF-8 (``main`` sets
    stdout to it) and text is printed as it is, so an agent can copy a quiz prompt word
    for word. Either way ``json.loads`` gives the original text back.
    """
    text = json.dumps(obj, ensure_ascii=sys.platform == "win32")
    for char, escape in _LINE_SEPARATORS.items():
        text = text.replace(char, escape)
    print(text)


def _path(value: str) -> Path:
    """argparse type for every path argument: ``~`` expanded, made absolute.

    Without it, ``--unit ~/x`` (quoted, or passed by an agent without a shell) would
    create a literal ``./~/x`` folder while the workspace went to the real home folder.
    """
    return Path(value).expanduser().absolute()


def _print_profile(profile) -> None:
    from .config import workspace

    shown = dataclasses.asdict(profile)
    # Printed as it resolves; profile.yaml keeps what the user wrote.
    shown["workspace"] = str(workspace(profile).absolute())
    _print_json(shown)


def _cmd_profile_show(args) -> int:
    from .profile import load_profile

    _print_profile(load_profile())
    return EXIT_OK


def _cmd_profile_set(args) -> int:
    from .config import left_behind, workspace
    from .profile import ConsentRequired, ProfileError, set_value

    try:
        old = workspace() if args.key == "workspace" else None
    except ProfileError:  # one written by hand that is no full path; set_value says what else is wrong
        old = None
    try:
        profile = set_value(args.key, args.value, i_understand=args.i_understand)
    except ConsentRequired as e:
        print(e.notice)
        print(
            f"Profile not changed. If you agree, rerun with --i-understand: "
            f"tutor-any-lecture profile set {args.key} {args.value} --i-understand",
            file=sys.stderr,
        )
        return EXIT_BY_ERROR["ConsentRequired"]
    if old is not None and (line := left_behind(old.absolute(), workspace(profile).absolute())):
        _say(line)
    _print_profile(profile)
    return EXIT_OK


def _cmd_doctor(args) -> int:
    from . import doctor

    report = doctor.run_doctor(skill=args.skill, vision_word=args.vision_word)
    if args.json:
        _print_json(report)
    else:
        print(f"tutor-any-lecture {report['version']}")
        for check in report["checks"]:
            if check["ok"]:
                print(f"[ok] {check['name']}: {check['detail']}")
                continue
            tag = "[warn]" if check["fix"].startswith("Optional: ") else "[FAIL]"
            print(f"{tag} {check['name']}: {check['detail']}")
            print(f"  fix: {check['fix']}")
        print("ready" if report["ready"] else "not ready")
    return EXIT_OK if report["ready"] else EXIT_ACTION


# The sentence an ``ok`` or ``unhealthy`` object carries as ``warning`` when its health
# was not measured against a length from outside the transcript; keyed by ``length_basis``.
_PARTLY_CHECKED = {
    "none": "health partly checked: the lecture length is unknown, "
    "so coverage, spot checks and overrun were not measured",
    "transcript": "health partly checked: the lecture length is the transcript's last time stamp, "
    "so coverage and overrun were not measured against the recording",
}


def _is_force_guard(e: Exception) -> bool:
    """Whether ``e`` is the tool's own "already exists; rerun with --force".

    The operating system raises ``FileExistsError`` too, with an ``errno``: on Windows a file
    given as ``--unit`` ends that way. ``--force`` does not help there.
    """
    return isinstance(e, FileExistsError) and e.errno is None


def _run_acquire(call, extra=None, notes=()) -> int:
    """Run one acquisition and print its one-line JSON result.

    ``call`` takes no arguments and returns a ``Health``; a command that needs the profile
    loads it inside ``call``. ``extra``, when given, takes no arguments and returns more
    keys for the ``ok`` or ``unhealthy`` object, which also carries ``warning`` when its
    health was only partly checked (``_PARTLY_CHECKED``). ``notes`` are sentences that stand
    before that one in ``warning``; ``call`` may add to them. A ``ValueError`` (an empty transcript, malformed or non-UTF-8
    input), an ``AcquireError`` (a failed tool or ASR backend), a ``ProfileError`` (a
    malformed profile.yaml) or an ``OSError`` (a missing or unreadable input, a folder
    given as a file, a file given as the unit) becomes ``{"status": "error", ...}`` with
    exit 1. The tool's own ``FileExistsError`` (rerun with ``--force``) and the other
    requests for action propagate to the caller and then to ``main``, which maps them
    through ``EXIT_BY_ERROR``.
    """
    from .profile import ProfileError
    from .transcript import AcquireError

    try:
        h = call()
    except (ValueError, AcquireError, ProfileError, OSError) as e:
        if _is_force_guard(e):
            raise
        _print_json({"status": "error", "message": str(e)})
        return EXIT_FAIL
    status = "ok" if h.ok else "unhealthy"
    partly_checked = _PARTLY_CHECKED.get(h.length_basis)
    warning = ". ".join([*notes, *([partly_checked] if partly_checked else [])])
    _print_json({
        "status": status,
        "health": dataclasses.asdict(h),
        **({"warning": warning} if warning else {}),
        **(extra() if extra else {}),
    })
    return EXIT_OK if h.ok else EXIT_FAIL


def _cmd_acquire_import(args) -> int:
    from .acquire.importer import import_transcript

    notes: list[str] = []
    return _run_acquire(
        lambda: import_transcript(
            Path(args.file), Path(args.unit), args.duration, args.force, media=args.media,
            first_line=args.first_line_at, say=notes.append, url=args.url,
        ),
        notes=notes,
    )


def _cmd_acquire_panopto(args) -> int:
    from .acquire.panopto import import_panopto

    return _run_acquire(lambda: import_panopto(Path(args.extract), Path(args.unit), args.force))


def _cmd_acquire_local(args) -> int:
    from .acquire.local import acquire_local
    from .profile import load_profile
    from .source import SourceInfo
    from .unit import UnitPaths

    def rung():
        # The rung that made the transcript: "embedded" (a subtitle track in the file) or "asr".
        return {"acquisition": SourceInfo.read(UnitPaths(args.unit).source).acquisition}

    return _run_acquire(
        lambda: acquire_local(
            Path(args.file), Path(args.unit), load_profile(), args.force, budget_minutes=args.budget_minutes
        ),
        rung,
    )


def _cmd_acquire_url(args) -> int:
    from .acquire.url import NeedsUserFile, acquire_url, url_info
    from .profile import ConsentRequired, load_profile
    from .source import SourceInfo
    from .transcript import AcquireError
    from .unit import UnitPaths

    if args.info:
        # Only the page's metadata: no profile, no unit, nothing written. The flags that
        # matter only for an acquisition are ignored, and one stderr line says which.
        ignored = [
            flag
            for flag, given in (
                ("--unit", args.unit is not None),
                ("--force", args.force),
                ("--budget-minutes", args.budget_minutes is not None),
            )
            if given
        ]
        if ignored:
            print(f"acquire url --info reads only the video page; ignored: {', '.join(ignored)}", file=sys.stderr)
        try:
            meta = url_info(args.url)
        except (AcquireError, OSError) as e:
            _print_json({"status": "error", "message": str(e)})
            return EXIT_FAIL
        _print_json({"status": "ok", **meta})
        return EXIT_OK
    if args.unit is None:
        print("acquire url: --unit is required (or pass --info to read only the title)", file=sys.stderr)
        return EXIT_USAGE

    def named():
        source = SourceInfo.read(UnitPaths(args.unit).source)
        return {"title": source.title, "acquisition": source.acquisition}

    try:
        return _run_acquire(
            lambda: acquire_url(
                args.url, Path(args.unit), load_profile(), args.force, budget_minutes=args.budget_minutes
            ),
            named,
        )
    except NeedsUserFile as e:
        _print_json({"status": "needs_user_file", "message": str(e)})
        return EXIT_BY_ERROR["NeedsUserFile"]
    except ConsentRequired as e:
        # public_video_audio was switched on in profile.yaml without accepting the notice.
        print(e.notice, file=sys.stderr)
        print(
            "No audio was downloaded. If you agree, run: "
            "tutor-any-lecture profile set public_video_audio on --i-understand",
            file=sys.stderr,
        )
        return EXIT_BY_ERROR["ConsentRequired"]


def _cmd_acquire_route(args) -> int:
    from .acquire.router import route

    plan = route(Path(args.folder), Path(args.unit))
    _print_json(plan)
    return EXIT_OK


def _cmd_transcribe(args) -> int:
    from .acquire.local import transcribe_audio
    from .profile import load_profile

    return _run_acquire(
        lambda: transcribe_audio(
            Path(args.audio), Path(args.unit), load_profile(), args.force,
            budget_minutes=args.budget_minutes, backend=args.backend, model=args.model,
        )
    )


_SLIDES_USAGE = (
    "usage: tutor-any-lecture slides --pdf F [F ...] --unit DIR [--force]"
    " | tutor-any-lecture slides --pptx F --unit DIR"
    " | tutor-any-lecture slides --photos <photo files> --unit DIR [--force]"
    " | tutor-any-lecture slides text --unit DIR --page N[-M] --file F [--time S] [--force]"
    " | tutor-any-lecture slides figure --unit DIR --page N [--box LEFT,TOP,RIGHT,BOTTOM] --name NAME [--force]"
    " | tutor-any-lecture slides sheet --unit DIR --pages N[,N ...]"
    " | tutor-any-lecture slides suspects --unit DIR"
)
# The suffix each deck flag reads.
_SLIDE_FLAGS = {"--pdf": ".pdf", "--pptx": ".pptx"}


def _input_error(call, needs_force=False):
    """Run ``call``; an input error becomes the error object of ``_run_acquire``.

    Returns ``(result, None)``, or ``(None, EXIT_FAIL)`` after printing
    ``{"status": "error", "message": ...}`` for a ``ValueError`` (a malformed pages.json,
    transcript.json or source.json), an ``AcquireError`` (an unreadable PDF, PPTX or photo)
    or an ``OSError`` (a missing deck, photo or transcript). With ``needs_force``, the tool's
    own ``FileExistsError`` (rerun with ``--force``) propagates to ``main``, as in ``_run_acquire``.
    """
    from .transcript import AcquireError

    try:
        return call(), None
    except (ValueError, AcquireError, OSError) as e:
        if needs_force and _is_force_guard(e):
            raise
        _print_json({"status": "error", "message": str(e)})
        return None, EXIT_FAIL


def _not_drawn_line(numbers: list[int], name: str) -> str:
    """The stderr line for the pages of the PDF ``name`` that have no picture."""
    from .slides import page_ranges

    if len(numbers) == 1:
        return f"page {numbers[0]} of {name} could not be drawn: its text is kept, its picture is missing"
    return (f"pages {page_ranges(numbers)} of {name} could not be drawn: "
            "their text is kept, their pictures are missing")


def _words_in_picture_warning(count: int, total: int) -> str:
    """What to do about ``count`` pages whose words the PDF does not give: for the agent, not the learner.

    They stand only in a picture, or their font does not say which letters it prints.
    """
    has, its = ("has", "its") if count == 1 else ("have", "their")
    return (
        f"{count} of {total} pages {has} {its} words only inside a picture, or in a font that does not say "
        f"which letters it prints, so {its} text is missing here: "
        "look at page-NNN.png of each page in words_in_picture and give it the text you read with slides text, "
        "or, if you cannot view images, tell the learner which pages you could not read"
    )


def _say(line: str) -> None:
    """Print ``line`` on stderr."""
    print(line, file=sys.stderr)


def _cmd_slides(args) -> int:
    if args.photos is not None:
        # Photos and a unit; no deck.
        if args.unit is None or args.pdf is not None or args.pptx is not None:
            print(_SLIDES_USAGE, file=sys.stderr)
            return EXIT_USAGE
        return _slides_photos(args)
    # A deck (--pdf, in one file or several, or --pptx) and a unit; a .pptx takes no --force.
    if args.unit is None or (args.pdf is None) == (args.pptx is None) or (args.force and args.pdf is None):
        print(_SLIDES_USAGE, file=sys.stderr)
        return EXIT_USAGE
    flag, decks = ("--pdf", args.pdf) if args.pdf is not None else ("--pptx", [args.pptx])
    deck = next((deck for deck in decks if deck.suffix.lower() != _SLIDE_FLAGS[flag]), None)
    if deck is not None:
        # Before anything is read: a deck given to the other flag, or a format slides does not read.
        _print_json({"status": "error", "message": (
            f"{deck.name} cannot be read with {flag}: slides reads a .pdf file with --pdf, a .pptx file "
            "with --pptx and .jpg, .jpeg or .png photos with --photos "
            "(save .ppt, .key and .odp decks as PDF first)"
        )})
        return EXIT_FAIL

    from .slides import extract_joined_pdfs, extract_pdf, extract_pptx, page_ranges
    from .unit import UnitPaths

    path = str(UnitPaths(args.unit).pages)
    if flag == "--pptx":
        pages, failed = _input_error(lambda: extract_pptx(decks[0], Path(args.unit), say=_say))
        if failed is not None:
            return failed
        from .slides import unread_totals

        notes = sum(1 for p in pages if p.notes)
        _print_json({
            "status": "ok", "pages": len(pages), "labelled": 0, "notes": notes,
            "hidden": [p.n for p in pages if p.hidden], "unread": unread_totals(pages), "path": path,
        })
        return EXIT_OK
    # Text that the PDF cannot give back (FileExistsError) propagates to main: exit 3, one stderr line.
    def extract():
        if len(decks) == 1:
            return extract_pdf(decks[0], args.unit, args.force, say=_say), []
        return extract_joined_pdfs(decks, args.unit, args.force, say=_say)

    result, failed = _input_error(extract, needs_force=True)
    if failed is not None:
        return failed
    pages, parts = result
    pdf = UnitPaths(args.unit).slides_joined if parts else decks[0]
    not_drawn = [p.n for p in pages if p.image is None]
    if not_drawn:
        print(_not_drawn_line(not_drawn, pdf.name), file=sys.stderr)
    wordless = [p.n for p in pages if p.words_in_picture]
    printed = {
        "status": "ok",
        "pages": len(pages),
        "labelled": sum(1 for p in pages if p.label is not None),
        "has_picture": [p.n for p in pages if p.has_picture],
        "words_in_picture": wordless,
        "pictures": str(UnitPaths(args.unit).pages.parent),
        "path": path,
    }
    if parts:
        printed["pdf"] = str(pdf)
        printed["joined"] = [{"file": p.name, "pages": page_ranges(range(p.first, p.last + 1))} for p in parts]
    if wordless:
        printed["warning"] = _words_in_picture_warning(len(wordless), len(pages))
    _print_json(printed)
    return EXIT_OK


def _slides_photos(args) -> int:
    from .slides import extract_photos
    from .unit import UnitPaths

    # Page text already given (FileExistsError) propagates to main: exit 3, one stderr line.
    pages, failed = _input_error(
        lambda: extract_photos(args.photos, Path(args.unit), args.force, say=_say), needs_force=True
    )
    if failed is not None:
        return failed
    _print_json({"status": "ok", "pages": len(pages), "path": str(UnitPaths(args.unit).pages)})
    return EXIT_OK


def _cmd_slides_text(args) -> int:
    if args.pdf is not None or args.pptx is not None or args.photos is not None:
        # "slides --photos ... text": two commands in one; run neither.
        print(_SLIDES_USAGE, file=sys.stderr)
        return EXIT_USAGE

    first, last = args.page
    if args.time is not None and first != last:
        print("slides text --time takes one page, not a run of pages", file=sys.stderr)
        return EXIT_USAGE

    from .slides import remaining_pages, set_page_text
    from .unit import UnitPaths

    # A page that already has text (FileExistsError) propagates to main: exit 3, one stderr line.
    pages, failed = _input_error(
        lambda: set_page_text(Path(args.unit), args.page, Path(args.file), args.time, args.force), needs_force=True
    )
    if failed is not None:
        return failed
    given = {"page": first} if first == last else {"pages": list(range(first, last + 1))}
    _print_json({
        "status": "ok", **given, "remaining": remaining_pages(pages), "path": str(UnitPaths(args.unit).pages),
    })
    return EXIT_OK


def _cmd_slides_figure(args) -> int:
    if args.pdf is not None or args.pptx is not None or args.photos is not None:
        # "slides --pdf F figure": two commands in one; run neither.
        print(_SLIDES_USAGE, file=sys.stderr)
        return EXIT_USAGE

    from .cutout import WHOLE_PICTURE, cut_picture

    box = args.box if args.box is not None else WHOLE_PICTURE
    # An existing picture (FileExistsError) propagates to main: exit 3, one stderr line.
    cut, failed = _input_error(
        lambda: cut_picture(Path(args.unit), args.page, args.name, box, args.force), needs_force=True
    )
    if failed is not None:
        return failed
    _print_json({"status": "ok", **cut})
    return EXIT_OK


def _cmd_slides_sheet(args) -> int:
    if args.pdf is not None or args.pptx is not None or args.photos is not None:
        # "slides --pdf F sheet": two commands in one; run neither.
        print(_SLIDES_USAGE, file=sys.stderr)
        return EXIT_USAGE

    from .keyframes import read_sheet

    path, failed = _input_error(lambda: read_sheet(args.unit, args.pages))
    if failed is not None:
        return failed
    _print_json({"path": str(path)})
    return EXIT_OK


def _cmd_slides_suspects(args) -> int:
    if args.pdf is not None or args.pptx is not None or args.photos is not None:
        # "slides --pdf F suspects" or "slides --pptx F suspects": two commands in one; run neither.
        print(_SLIDES_USAGE, file=sys.stderr)
        return EXIT_USAGE

    from .suspects import write_suspects
    from .unit import UnitPaths

    found, failed = _input_error(lambda: write_suspects(Path(args.unit)))
    if failed is not None:
        return failed
    _print_json({"status": "ok", "suspects": len(found), "path": str(UnitPaths(args.unit).suspects)})
    return EXIT_OK


# A value that starts like a link (https://, HTTP://, ftp://): keyframes reads local files only.
_LINK_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]+://")


def _cmd_keyframes(args) -> int:
    if _LINK_RE.match(args.video):
        # Before the value is made a path or anything is read: no video is fetched from a site.
        _print_json({"status": "error", "message": (
            "keyframes reads a video file on this computer, not a link: "
            "from a video site the tool takes captions or audio only"
        )})
        return EXIT_FAIL

    from .keyframes import extract_keyframes, sheet_paths
    from .unit import UnitPaths

    # An existing pages.json (FileExistsError) propagates to main: exit 3, one stderr line.
    result, failed = _input_error(
        lambda: extract_keyframes(_path(args.video), Path(args.unit), args.force), needs_force=True
    )
    if failed is not None:
        return failed
    pages, candidates, filled = result
    paths = UnitPaths(args.unit)
    _print_json({
        "status": "ok", "frames": len(pages), "candidates": candidates,
        "held": len(pages) - len(filled), "filled": filled,
        "sheets": [str(sheet) for sheet in sheet_paths(paths.keyframes, len(pages))], "path": str(paths.pages),
    })
    return EXIT_OK


def _cmd_items_validate(args) -> int:
    from .items import validate_unit

    try:
        results = validate_unit(Path(args.unit))
    except ValueError as e:
        print(_one_line(e), file=sys.stderr)
        return EXIT_FAIL
    statuses = {r.status for r in results}
    status = "FAIL" if "FAIL" in statuses else "WARN" if "WARN" in statuses else "PASS"
    _print_json({"status": status, "results": [dataclasses.asdict(r) for r in results]})
    return EXIT_FAIL if status == "FAIL" else EXIT_OK


def _cmd_items_assign(args) -> int:
    from .items import assign_unit
    from .unit import UnitPaths

    try:
        assignment = assign_unit(Path(args.unit), args.force)
    except ValueError as e:
        print(_one_line(e), file=sys.stderr)
        return EXIT_FAIL
    _print_json({**assignment, "path": str(UnitPaths(args.unit).assignment)})
    return EXIT_OK


def _cmd_items_next(args) -> int:
    from .items import next_for_unit

    try:
        out = next_for_unit(Path(args.unit), args.phase)
    except ValueError as e:
        print(_one_line(e), file=sys.stderr)
        return EXIT_FAIL
    _print_json(out)
    return EXIT_OK


def _cmd_items_get(args) -> int:
    from .items import get_from_unit

    try:
        item = get_from_unit(Path(args.unit), args.id)
    except KeyError:
        print(f"unknown item id: {args.id}", file=sys.stderr)
        return EXIT_USAGE
    except ValueError as e:
        print(_one_line(e), file=sys.stderr)
        return EXIT_FAIL
    _print_json(dataclasses.asdict(item))
    return EXIT_OK


def _cmd_cards_export(args) -> int:
    from . import cards

    try:
        path = cards.export_tsv(Path(args.unit))
    except ValueError as e:
        print(_one_line(e), file=sys.stderr)
        return EXIT_FAIL
    _print_json({"path": str(path)})
    return EXIT_OK


def _cmd_cards_add_misses(args) -> int:
    from . import cards, config
    from .plan import load_plan
    from .unit import UnitPaths

    unit = Path(args.unit)
    course = load_plan(UnitPaths(unit).plan).course
    ws = Path(args.workspace) if args.workspace is not None else config.workspace()
    try:
        added = cards.add_misses(unit, course, ws)
    except ValueError as e:
        print(_one_line(e), file=sys.stderr)
        return EXIT_FAIL
    _print_json({"added": added, "path": str(UnitPaths(unit).cards_tsv)})
    return EXIT_OK


def _cmd_progress_log(args) -> int:
    from . import config, progress

    ws = Path(args.workspace) if args.workspace is not None else config.workspace()
    try:
        a = progress.log_from_unit(
            Path(args.unit), args.item, args.phase, args.score, args.confidence, args.exposure, ws,
            day=args.date, answer=args.answer,
        )
    except KeyError:
        print(f"unknown item id: {args.item}", file=sys.stderr)
        return EXIT_USAGE
    _print_json({**dataclasses.asdict(a), "path": str(progress.log_path(a.course, ws))})
    return EXIT_OK


def _cmd_progress_due(args) -> int:
    from . import config, progress

    ws = Path(args.workspace) if args.workspace is not None else config.workspace()
    day = args.date if args.date is not None else date.today()
    progress.require_log(args.course, ws)
    _print_json(progress.due(progress.load_attempts(args.course, ws), day))
    return EXIT_OK


def _cmd_progress_render(args) -> int:
    from . import config, progress

    ws = Path(args.workspace) if args.workspace is not None else config.workspace()
    day = args.date if args.date is not None else date.today()
    notices: list[str] = []
    page, chart, lang, coming = progress.write_progress(args.course, ws, day, lang=args.lang, notices=notices)
    for notice in notices:
        print(notice, file=sys.stderr)
    _print_json({"paths": [str(page), str(chart)], "lang": lang, "next": coming})
    return EXIT_OK


def _print_checks(results) -> int:
    """Print the ``results`` of a validate command, a line for each check and each detail; its exit code."""
    from .conceptmap import format_results

    print(format_results(results))
    return EXIT_FAIL if any(r.status == "FAIL" for r in results) else EXIT_OK


def _cmd_map_validate(args) -> int:
    from . import conceptmap

    # An unreadable map.json, or one of the wrong structure, raises ValueError, which main maps to EXIT_FAIL.
    return _print_checks(conceptmap.validate_unit(Path(args.unit)))


def _cmd_map_mermaid(args) -> int:
    from . import conceptmap

    # An unreadable map.json, or one of the wrong structure, raises ValueError, which main maps to EXIT_FAIL.
    try:
        path = conceptmap.export_mermaid(Path(args.unit), args.view)
    except conceptmap.MapInvalid as e:
        print(conceptmap.format_results(e.results), file=sys.stderr)
        return EXIT_FAIL
    except conceptmap.UnknownView as e:
        print(_one_line(e), file=sys.stderr)
        return EXIT_USAGE
    if isinstance(path, list):
        _print_json({"paths": [str(p) for p in path]})
    else:
        _print_json({"path": str(path)})
    return EXIT_OK


def _cmd_map_render(args) -> int:
    from . import conceptmap, drawing, headless, render_assets

    # The same check as map mermaid: a broken map.json raises ValueError (EXIT_FAIL) and an
    # existing drawing or PNG FileExistsError (EXIT_ACTION). Every error handled here comes
    # before anything is written; one of the writing itself (OSError) goes to main: EXIT_FAIL.
    try:
        path = drawing.render_map(Path(args.unit), args.view, obsidian=args.obsidian, force=args.force,
                                  png=not args.no_png)
    except (headless.BrowserMissing, render_assets.AssetUnavailable) as e:
        print(f"map render: {e}, or rerun with --no-png for the editable file alone", file=sys.stderr)
        return EXIT_ACTION
    except drawing.RenderFailed as e:
        print(f"map render: {e}; rerun with --no-png for the editable file alone", file=sys.stderr)
        return EXIT_FAIL
    except conceptmap.MapInvalid as e:
        print(conceptmap.format_results(e.results), file=sys.stderr)
        return EXIT_FAIL
    except conceptmap.UnknownView as e:
        print(_one_line(e), file=sys.stderr)
        return EXIT_USAGE
    if isinstance(path, list):
        _print_json({"paths": [str(p) for p in path]})
    else:
        _print_json({"path": str(path)})
    return EXIT_OK


def _cmd_sheet_validate(args) -> int:
    from . import sheet

    # A missing review-sheet.md (FileNotFoundError) or one that is not UTF-8 (ValueError) goes to main: EXIT_FAIL.
    return _print_checks(sheet.validate_unit(Path(args.unit)))


def _cmd_sheet_render(args) -> int:
    from . import conceptmap, headless, render_assets, sheet

    # An existing PDF (FileExistsError: EXIT_ACTION) and a SheetError (a ValueError: EXIT_FAIL) go to main.
    try:
        done = sheet.render_sheet(Path(args.unit), cloze=args.cloze, force=args.force)
    except headless.BrowserMissing:
        print("sheet render: no Chromium-family browser found; install Chrome, Chromium or Edge, "
              "or set CHROME_PATH to the browser executable", file=sys.stderr)
        return EXIT_ACTION
    except render_assets.AssetUnavailable as e:
        print(f"sheet render: {e}", file=sys.stderr)
        return EXIT_ACTION
    except sheet.SheetInvalid as e:
        print(conceptmap.format_results(e.results), file=sys.stderr)
        return EXIT_FAIL
    if done.overflow:
        print(f"review-sheet.md: {done.overflow} formula(s) wider than the line; split a $$ line in two, "
              "and give a formula inside a text line a $$ line of its own", file=sys.stderr)
    _print_json({"path": str(done.path), "pages": done.pages, "overflow": done.overflow})
    return EXIT_OK


def _cmd_handout_validate(args) -> int:
    from .handout_checks import validate_unit

    # A missing handout.md, and a file of the unit that cannot be read (a ValueError), go to main: EXIT_FAIL.
    return _print_checks(validate_unit(Path(args.unit)))


def _cmd_handout_render(args) -> int:
    from . import conceptmap, handout_render, headless, render_assets

    # An existing PDF (FileExistsError: EXIT_ACTION), a missing handout.md and a RenderFailed (a ValueError),
    # both EXIT_FAIL, go to main, whose line then stands below the entries.
    results = []
    try:
        try:
            done = handout_render.render_handout(Path(args.unit), args.theme, args.force, results)
        finally:
            shown = [r for status in ("FAIL", "WARN") for r in results if r.status == status]
            if shown:
                print(conceptmap.format_results(shown), file=sys.stderr)
    except headless.BrowserMissing:
        print("handout render: no Chromium-family browser found; install Chrome, Chromium or Edge, "
              "or set CHROME_PATH to the browser executable", file=sys.stderr)
        return EXIT_ACTION
    except render_assets.AssetUnavailable as e:
        print(f"handout render: {e}", file=sys.stderr)
        return EXIT_ACTION
    if done is None:
        return EXIT_FAIL
    _print_json({"path": str(done.path), "pages": done.pages, "theme": done.theme,
                 "warnings": sum(len(r.details) for r in shown)})
    return EXIT_OK


def _cmd_cite_link(args) -> int:
    from .citations import link_unit

    _print_json(link_unit(Path(args.unit)))
    return EXIT_OK


def _cmd_note_github(args) -> int:
    from .notegithub import write_copy

    _print_json(write_copy(Path(args.unit)))
    return EXIT_OK


def _cmd_note_obsidian(args) -> int:
    from .noteobsidian import write_copy

    _print_json(write_copy(Path(args.unit)))
    return EXIT_OK


def _cmd_verify(args) -> int:
    from .verify import format_measures, run_verify

    result = run_verify(Path(args.unit))
    if args.json:
        _print_json(result)
    else:
        for check in result["checks"]:
            print(f"{check['status']:<4}  {check['name']}")
            if check["status"] != "PASS":
                for detail in check["details"]:
                    print(f"      {detail}")
        print(format_measures(result["measures"]))
        print(result["report"])
    return EXIT_OK if result["overall"] == "PASS" else EXIT_FAIL


def _cmd_selftest(args) -> int:
    from . import doctor
    from .selftest import run_selftest

    # A non-empty --keep folder raises FileExistsError, which main maps to EXIT_ACTION.
    keep = Path(args.keep) if args.keep is not None else None
    result = run_selftest(keep, sample=args.sample)
    for step in result["steps"]:
        print(f"{'ok' if step['ok'] else 'FAIL':<4}  {step['name']}: {step['detail']}")
    # doctor's view in one line, the failing checks split by kind; the exit code
    # still comes from the steps alone.
    report = doctor.run_doctor()
    failing = [c for c in report["checks"] if not c["ok"]]
    required = [c["name"] for c in failing if not c["fix"].startswith("Optional: ")]
    optional = [c["name"] for c in failing if c["fix"].startswith("Optional: ")]
    line = "doctor: " + ("ready" if report["ready"] else "not ready")
    if required:
        line += "; required not ok: " + ", ".join(required)
    if optional:
        line += "; optional not ok: " + ", ".join(optional)
    print(line)
    if args.keep is not None:
        print(f"unit folder: {Path(args.keep)}")
    return EXIT_OK if result["ok"] else EXIT_FAIL


_DAY_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _day(value: str) -> date:
    """argparse type for --date: a calendar day written YYYY-MM-DD."""
    try:
        if not _DAY_RE.fullmatch(value):
            raise ValueError
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a date in the form YYYY-MM-DD: {value!r}") from None


def _positive_number(value: str) -> float:
    """argparse type for --duration and --budget-minutes: a positive, finite number."""
    try:
        number = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {value!r}") from None
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError(f"must be a positive, finite number: {value!r}")
    return number


_CLOCK_RE = re.compile(r"(?:[0-9]{1,3}|[0-9]{1,2}:[0-5][0-9]):[0-5][0-9]")


def _clock_time(value: str) -> float:
    """argparse type for --first-line-at: a time of the recording, M:SS or H:MM:SS, in seconds."""
    from .transcript import clock_seconds

    if not _CLOCK_RE.fullmatch(value):
        raise argparse.ArgumentTypeError(f"not a time in the form M:SS or H:MM:SS: {value!r}")
    return clock_seconds(value)


def _web_address(value: str) -> str:
    """argparse type for acquire import --url: the address as source.json stores it."""
    from .acquire.importer import video_address

    try:
        return video_address(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from None


def _seconds(value: str) -> float:
    """argparse type for --time: a finite number of seconds from 0."""
    try:
        number = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {value!r}") from None
    if not math.isfinite(number) or number < 0:
        raise argparse.ArgumentTypeError(f"must be a finite number of seconds from 0: {value!r}")
    return number


_PAGE_RUN_RE = re.compile(r"([0-9]+)(?:-([0-9]+))?")
_PAGE_LIST_RE = re.compile(r"[0-9]+(?:,[0-9]+){0,3}")


def _page_run(value: str) -> tuple[int, int]:
    """argparse type for slides text --page: a page N, or a run of pages N-M, as (first, last)."""
    match = _PAGE_RUN_RE.fullmatch(value)
    try:
        if match is None:
            raise ValueError
        first = int(match[1])  # Python refuses thousands of digits with a ValueError
        last = int(match[2] or first)
        if not 1 <= first <= last:
            raise ValueError
    except ValueError:
        raise argparse.ArgumentTypeError(f"{value!r} is not a page N or a run of pages N-M") from None
    return first, last


def _pages(value: str) -> list[int]:
    """argparse type for slides sheet --pages: one to four page numbers, none of them twice."""
    try:
        if not _PAGE_LIST_RE.fullmatch(value):
            raise ValueError
        numbers = [int(n) for n in value.split(",")]  # Python refuses thousands of digits with a ValueError
        if len(numbers) != len(set(numbers)):
            raise ValueError
    except ValueError:
        raise argparse.ArgumentTypeError(
            "--pages takes one to four page numbers with commas between them, such as 30,34,38,42") from None
    return numbers


def _box(value: str) -> tuple[float, float, float, float]:
    """argparse type for slides figure --box: LEFT,TOP,RIGHT,BOTTOM in percent of the picture."""
    try:
        left, top, right, bottom = (float(part) for part in value.split(","))
        if not (0 <= left < right <= 100 and 0 <= top < bottom <= 100):  # also false for nan
            raise ValueError
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"not such a box: {value!r}; --box is LEFT,TOP,RIGHT,BOTTOM in percent of the picture, such as 10,20,90,80"
        ) from None
    return left, top, right, bottom


_PICTURE_NAME_RE = re.compile(r"[a-z0-9][a-z0-9-]*")


def _picture_name(value: str) -> str:
    """argparse type for slides figure --name: a file name without its suffix, safe on every system."""
    from .plan import WINDOWS_DEVICE_NAMES

    if not _PICTURE_NAME_RE.fullmatch(value) or value in WINDOWS_DEVICE_NAMES:
        raise argparse.ArgumentTypeError(
            f"not such a name: {value!r}; --name takes lower-case letters, digits and hyphens, such as demand-curve"
        )
    return value


def _describe_commands(parser: argparse.ArgumentParser) -> None:
    """Begin the ``--help`` of every command below ``parser`` with the line that its parent lists for it."""
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for listed in action._choices_actions:
                command = action.choices[listed.dest]
                command.description = listed.help
                _describe_commands(command)


def build_parser() -> argparse.ArgumentParser:
    """The only place subcommands are registered. Builds a fresh parser on every call."""
    parser = argparse.ArgumentParser(
        prog="tutor-any-lecture",
        description="Turn any lecture video, recording or slide deck into a tutor.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}",
                        help="print the version and exit")
    sub = parser.add_subparsers(dest="command", required=True)

    profile = sub.add_parser("profile", help="show or change your profile")
    profile_sub = profile.add_subparsers(dest="profile_command", required=True)
    show = profile_sub.add_parser("show", help="print the effective profile as JSON")
    show.set_defaults(func=_cmd_profile_show)
    set_ = profile_sub.add_parser("set", help="change one profile key")
    set_.add_argument("key", metavar="KEY", help="the key to change, as profile show prints it")
    set_.add_argument("value", metavar="VALUE",
                      help="its new value; outputs and platforms take YAML, such as '[explanation, quiz]'")
    set_.add_argument(
        "--i-understand",
        action="store_true",
        help="consent to the notice shown when turning public_video_audio on",
    )
    set_.set_defaults(func=_cmd_profile_set)

    doc = sub.add_parser("doctor", help="check that this machine is ready to run the tool")
    doc.add_argument("--json", action="store_true", help="print the report as one JSON line")
    doc.add_argument("--skill", type=_path, default=None, metavar="DIR",
                     help="the skill folder whose VERSION this command's version is compared with")
    doc.add_argument("--vision-word", default=None, metavar="WORD",
                     help="the word the agent read in the skill's assets/vision-probe.png (none when it cannot see images)")
    doc.set_defaults(func=_cmd_doctor)
    acquire = sub.add_parser("acquire", help="get a lecture's transcript into a unit folder")
    acquire_sub = acquire.add_subparsers(dest="acquire_command")

    def _acquire_usage(args) -> int:
        # A bare "acquire" names no source: show the group's usage, exit as a usage error.
        acquire.print_usage(sys.stderr)
        return EXIT_USAGE

    acquire.set_defaults(func=_acquire_usage)
    imp = acquire_sub.add_parser("import", help="import a transcript file (.srt, .vtt, .json, .txt, .docx)")
    imp.add_argument("--file", type=_path, required=True, help="the transcript file")
    imp.add_argument("--unit", type=_path, required=True, help="the unit folder")
    length = imp.add_mutually_exclusive_group()
    length.add_argument("--duration", type=_positive_number, default=None,
                        help="the lecture length in seconds, if known")
    length.add_argument("--media", type=_path, default=None,
                        help="the lecture's video or audio file; its length is read from it")
    imp.add_argument("--first-line-at", type=_clock_time, default=None, metavar="M:SS",
                     help="where the transcript's first line stands in the recording, as M:SS; every time moves with it")
    imp.add_argument("--url", type=_web_address, default=None, metavar="U",
                     help="the video this transcript belongs to: the note's times then link to it")
    imp.add_argument("--force", action="store_true", help="replace an existing transcript")
    imp.set_defaults(func=_cmd_acquire_import)
    pan = acquire_sub.add_parser("panopto", help="import the JSON that panopto_extract.js returns")
    pan.add_argument("--extract", type=_path, required=True, help="the extract JSON file")
    pan.add_argument("--unit", type=_path, required=True, help="the unit folder")
    pan.add_argument("--force", action="store_true", help="replace an existing transcript")
    pan.set_defaults(func=_cmd_acquire_panopto)
    loc = acquire_sub.add_parser("local", help="transcribe a local video or audio file: a subtitle track inside it, else ASR")
    loc.add_argument("--file", type=_path, required=True, help="the video or audio file")
    loc.add_argument("--unit", type=_path, required=True, help="the unit folder")
    loc.add_argument("--force", action="store_true", help="replace an existing transcript")
    loc.add_argument("--budget-minutes", type=_positive_number, default=None,
                     help="stop ASR after this many minutes (default: max(30, 2 x the media length))")
    loc.set_defaults(func=_cmd_acquire_local)
    url = acquire_sub.add_parser("url", help="get a video link's captions, or (with the audio switch on) its audio")
    url.add_argument("--url", required=True, help="the video URL")
    url.add_argument("--unit", type=_path, default=None, help="the unit folder (required unless --info)")
    url.add_argument("--info", action="store_true",
                     help="print the title, length and caption tracks as JSON; write nothing")
    url.add_argument("--force", action="store_true", help="replace an existing transcript")
    url.add_argument("--budget-minutes", type=_positive_number, default=None,
                     help="stop ASR after this many minutes (default: max(30, 2 x the video length))")
    url.set_defaults(func=_cmd_acquire_url)
    rte = acquire_sub.add_parser("route", help="plan the acquisition commands for a materials folder (runs nothing)")
    rte.add_argument("--folder", type=_path, required=True, help="the materials folder")
    rte.add_argument("--unit", type=_path, required=True, help="the unit folder")
    rte.set_defaults(func=_cmd_acquire_route)
    tr = sub.add_parser("transcribe", help="transcribe an audio file as it is, with ASR")
    tr.add_argument("--audio", type=_path, required=True, help="the audio file")
    tr.add_argument("--unit", type=_path, required=True, help="the unit folder")
    tr.add_argument("--backend", default=None, help="the ASR backend (mlx or faster; default: chosen for this machine)")
    tr.add_argument("--model", default=None, help="the ASR model (default: chosen for the backend and machine)")
    tr.add_argument("--budget-minutes", type=_positive_number, default=None,
                    help="stop ASR after this many minutes (default: max(30, 2 x the media length))")
    tr.add_argument("--force", action="store_true", help="replace an existing transcript")
    tr.set_defaults(func=_cmd_transcribe)
    slides = sub.add_parser(
        "slides",
        help="read a slide PDF (--pdf), a PowerPoint deck (--pptx) or photos of slides (--photos) "
        "into the unit, or flag ASR suspects",
    )
    slides.add_argument("--pdf", type=_path, nargs="+", action="extend", default=None, metavar="F",
                        help="the slide PDF: saves its text and a picture of every page, and names the pages "
                        "that hold a picture or have their words only in one; several PDFs, in the order of the "
                        "lecture, become one deck")
    slides.add_argument("--pptx", type=_path, default=None,
                        help="the slide deck as a .pptx file: text and speaker notes, no images")
    slides.add_argument("--photos", type=_path, nargs="+", default=None, metavar="PHOTO",
                        help="photos of slides (.jpg, .jpeg, .png), one page each in file-name order")
    slides.add_argument("--unit", type=_path, default=None, help="the unit folder")
    slides.add_argument("--force", action="store_true",
                        help="with --pdf or --photos: replace pages even when text given to them is lost")
    slides.set_defaults(func=_cmd_slides)
    slides_sub = slides.add_subparsers(dest="slides_command")
    text = slides_sub.add_parser("text",
                                 help="give a page, or a run of pages, the text read from its picture or photo "
                                 "(or replace a page's text)")
    text.add_argument("--unit", type=_path, required=True, help="the unit folder")
    text.add_argument("--page", type=_page_run, required=True, metavar="N[-M]",
                      help="the page's number n in pages.json, or a run of pages that all get the text, such as 12-17")
    text.add_argument("--file", type=_path, required=True, metavar="F", help="a UTF-8 text file with the page's text")
    text.add_argument("--time", type=_seconds, default=None, metavar="S",
                      help="the second of the recording at which the page is shown, when known (one page only)")
    text.add_argument("--force", action="store_true", help="replace text the page already has")
    text.set_defaults(func=_cmd_slides_text)
    figure = slides_sub.add_parser("figure", help="cut a picture out of a page into figures/, for the note to show")
    figure.add_argument("--unit", type=_path, required=True, help="the unit folder")
    figure.add_argument("--page", type=int, required=True, metavar="N", help="the page's number n in pages.json")
    figure.add_argument("--box", type=_box, default=None, metavar="LEFT,TOP,RIGHT,BOTTOM",
                        help="what to cut, in percent of the page's width and height, such as 10,20,90,80 "
                        "(default: the whole page); edges of one colour go by themselves")
    figure.add_argument("--name", type=_picture_name, required=True, metavar="NAME",
                        help="the file's name in figures/ without its suffix, such as demand-curve")
    figure.add_argument("--force", action="store_true", help="replace an existing picture of that name")
    figure.set_defaults(func=_cmd_slides_figure)
    sheet_of_pages = slides_sub.add_parser(
        "sheet", help="put the pictures of one to four pages on one sheet, large enough to read a board from")
    sheet_of_pages.add_argument("--unit", type=_path, required=True, help="the unit folder")
    sheet_of_pages.add_argument("--pages", type=_pages, required=True, metavar="N[,N ...]",
                                help="one to four numbers n of pages.json, such as 30,34,38,42")
    sheet_of_pages.set_defaults(func=_cmd_slides_sheet)
    suspects = slides_sub.add_parser("suspects", help="flag transcript words that look like misheard slide terms")
    suspects.add_argument("--unit", type=_path, required=True, help="the unit folder")
    suspects.set_defaults(func=_cmd_slides_suspects)
    kf = sub.add_parser("keyframes", help="take key frames from a local video that has no slides, as slide pages")
    # Read as text: a link is refused before the value is made a path.
    kf.add_argument("--video", required=True, metavar="F", help="the video file on this computer (not a link)")
    kf.add_argument("--unit", type=_path, required=True, metavar="DIR", help="the unit folder")
    kf.add_argument("--force", action="store_true", help="replace the unit's slide pages and key frames")
    kf.set_defaults(func=_cmd_keyframes)
    items = sub.add_parser("items", help="check the item bank, assign variants, pick items to ask")
    items_sub = items.add_subparsers(dest="items_command", required=True)
    iv = items_sub.add_parser("validate", help="check items.json against plan.json and explanation.md")
    iv.add_argument("--unit", type=_path, required=True, help="the unit folder")
    iv.set_defaults(func=_cmd_items_validate)
    ia = items_sub.add_parser("assign", help="draw at random which form (A, B or C) of each question is asked before the "
                                              "note, after it and a week later; run it once, after items validate")
    ia.add_argument("--unit", type=_path, required=True, help="the unit folder")
    ia.add_argument("--force", action="store_true", help="replace an existing assignment.json")
    ia.set_defaults(func=_cmd_items_assign)
    inx = items_sub.add_parser("next", help="print the questions to ask in one phase, without their answers")
    inx.add_argument("--unit", type=_path, required=True, help="the unit folder")
    inx.add_argument("--phase", required=True, choices=["pre", "post", "d1", "d7", "d21", "practice"],
                     help="pre (before the note), post (after it), or the review 1, 7 or 21 days later, "
                          "or practice (the practice list)")
    inx.set_defaults(func=_cmd_items_next)
    ig = items_sub.add_parser("get", help="print one item by id, with its answer and rubric")
    ig.add_argument("--unit", type=_path, required=True, help="the unit folder")
    ig.add_argument("--id", required=True, help="the item id")
    ig.set_defaults(func=_cmd_items_get)
    cite = sub.add_parser("cite", help="turn the note's time citations into links to the video")
    cite_sub = cite.add_subparsers(dest="cite_command", required=True)
    cl = cite_sub.add_parser(
        "link",
        help="link every plain time citation in explanation.md to that second of the video "
        "(YouTube, Bilibili, Vimeo and Panopto addresses)",
    )
    cl.add_argument("--unit", type=_path, required=True, help="the unit folder")
    cl.set_defaults(func=_cmd_cite_link)
    note = sub.add_parser("note", help="write a copy of the note for GitHub or Obsidian")
    note_sub = note.add_subparsers(dest="note_command", required=True)
    ng = note_sub.add_parser(
        "github", help="write explanation.github.md, the note with its formulas in GitHub's own notation"
    )
    ng.add_argument("--unit", type=_path, required=True, help="the unit folder")
    ng.set_defaults(func=_cmd_note_github)
    no = note_sub.add_parser(
        "obsidian", help="write explanation.obsidian.md, the note with its answers in callouts that Obsidian folds"
    )
    no.add_argument("--unit", type=_path, required=True, help="the unit folder")
    no.set_defaults(func=_cmd_note_obsidian)
    cards = sub.add_parser("cards", help="export Anki cards, add cards for missed quiz items")
    cards_sub = cards.add_subparsers(dest="cards_command", required=True)
    ce = cards_sub.add_parser("export", help="write cards.tsv (Anki import) from cards.json")
    ce.add_argument("--unit", type=_path, required=True, help="the unit folder")
    ce.set_defaults(func=_cmd_cards_export)
    cm = cards_sub.add_parser(
        "add-misses", help="add a card for each item missed after the lecture; course comes from plan.json"
    )
    cm.add_argument("--unit", type=_path, required=True, help="the unit folder")
    cm.add_argument("--workspace", type=_path, default=None, help="the workspace folder (default: the profile's)")
    cm.set_defaults(func=_cmd_cards_add_misses)
    progress = sub.add_parser("progress", help="log quiz attempts, list due reviews, render the progress page")
    progress_sub = progress.add_subparsers(dest="progress_command", required=True)
    pl = progress_sub.add_parser("log", help="log one attempt at an item; course and unit come from plan.json")
    pl.add_argument("--unit", type=_path, required=True, help="the unit folder")
    pl.add_argument("--item", required=True, help="the item id")
    pl.add_argument("--phase", required=True, choices=["pre", "post", "d1", "d7", "d21", "practice"],
                    help="the phase the item was asked in; practice for a practice item")
    pl.add_argument("--score", required=True, type=float, choices=[0.0, 0.5, 1.0],
                    help="the grade against the item's rubric")
    pl.add_argument("--confidence", required=True, type=int, choices=[1, 2, 3],
                    help="how sure the learner was, asked before the grading: 1 guessing, 2 unsure, 3 sure")
    pl.add_argument("--exposure", default="unknown", choices=["none", "attended", "watched", "unknown"],
                    help="how the lecture was seen (default: unknown)")
    pl.add_argument("--date", type=_day, default=None,
                    help="the day the answer was given, YYYY-MM-DD (default: today)")
    pl.add_argument("--answer", default=None, metavar="TEXT",
                    help="the learner's answer, shown beside a confident wrong answer on the page")
    pl.add_argument("--workspace", type=_path, default=None, help="the workspace folder (default: the profile's)")
    pl.set_defaults(func=_cmd_progress_log)
    pd = progress_sub.add_parser("due", help="print the post quizzes and reviews due as JSON")
    pd.add_argument("--course", required=True, help="the course name, as in plan.json")
    pd.add_argument("--date", type=_day, default=None, help="the day, YYYY-MM-DD (default: today)")
    pd.add_argument("--workspace", type=_path, default=None, help="the workspace folder (default: the profile's)")
    pd.set_defaults(func=_cmd_progress_due)
    pr = progress_sub.add_parser("render", help="write the course's progress page")
    pr.add_argument("--course", required=True, help="the course name, as in plan.json")
    pr.add_argument("--date", type=_day, default=None, help="the day for \"Due today\", YYYY-MM-DD (default: today)")
    pr.add_argument("--lang", default=None, metavar="CODE",
                    help="the page's language, such as en or zh (default: the newest unit's note language)")
    pr.add_argument("--workspace", type=_path, default=None, help="the workspace folder (default: the profile's)")
    pr.set_defaults(func=_cmd_progress_render)
    map_ = sub.add_parser("map", help="check the concept map, export it as Mermaid, draw it in Excalidraw")
    map_sub = map_.add_subparsers(dest="map_command", required=True)
    mv = map_sub.add_parser("validate", help="check map.json")
    mv.add_argument("--unit", type=_path, required=True, help="the unit folder")
    mv.set_defaults(func=_cmd_map_validate)
    mm = map_sub.add_parser(
        "mermaid", help="write the map as Mermaid: one overview-<view>.mmd per view, or overview.mmd"
    )
    mm.add_argument("--unit", type=_path, required=True, help="the unit folder")
    mm.add_argument("--view", default=None,
                    help="write only this view, to overview.mmd (default: every view, or the whole map without views)")
    mm.set_defaults(func=_cmd_map_mermaid)
    mr = map_sub.add_parser("render", help="draw the map: an editable Excalidraw file and a PNG per view")
    mr.add_argument("--unit", type=_path, required=True, help="the unit folder")
    mr.add_argument("--view", default=None, help="draw one view, to map.excalidraw and map.png")
    mr.add_argument("--obsidian", action="store_true",
                    help="write the Obsidian form, .excalidraw.md, in place of .excalidraw")
    mr.add_argument("--force", action="store_true",
                    help="replace a drawing or PNG that already exists, with any changes made to it")
    mr.add_argument("--no-png", action="store_true",
                    help="write the editable file only; needs no browser and no download")
    mr.set_defaults(func=_cmd_map_render)
    sheet = sub.add_parser("sheet", help="check the review sheet, print it as a PDF")
    sheet_sub = sheet.add_subparsers(dest="sheet_command", required=True)
    shv = sheet_sub.add_parser("validate", help="check the markup of review-sheet.md and its one highlight per section")
    shv.add_argument("--unit", type=_path, required=True, help="the unit folder")
    shv.set_defaults(func=_cmd_sheet_validate)
    shr = sheet_sub.add_parser(
        "render", help="write review-sheet.pdf: the sheet as handwriting on squared paper, with a margin for notes"
    )
    shr.add_argument("--unit", type=_path, required=True, help="the unit folder")
    shr.add_argument("--cloze", action="store_true",
                     help="write review-sheet-cloze.pdf: a numbered blank for each [[answer]], the answers on the last page")
    shr.add_argument("--force", action="store_true", help="replace a PDF that already exists, with any notes on it")
    shr.set_defaults(func=_cmd_sheet_render)
    handout = sub.add_parser("handout", help="check the typeset handout of the whole lecture, print it as a PDF")
    handout_sub = handout.add_subparsers(dest="handout_command", required=True)
    hv = handout_sub.add_parser(
        "validate", help="check handout.md: its markup, map, citations, quotations, figures, characters and limits"
    )
    hv.add_argument("--unit", type=_path, required=True, help="the unit folder")
    hv.set_defaults(func=_cmd_handout_validate)
    hr = handout_sub.add_parser(
        "render", help="write handout.pdf: A4 landscape, a map of the lecture first, then one idea a page"
    )
    hr.add_argument("--unit", type=_path, required=True, help="the unit folder")
    hr.add_argument("--theme", choices=("ink", "pens"), default=None,
                    help="the fonts and colours (default: handout_theme of the profile)")
    hr.add_argument("--force", action="store_true", help="replace a PDF that already exists, with any notes on it")
    hr.set_defaults(func=_cmd_handout_render)
    ver = sub.add_parser("verify", help="run the delivery gate on a unit and write verify.json")
    ver.add_argument("--unit", type=_path, required=True, help="the unit folder")
    ver.add_argument("--json", action="store_true", help="print the result as one JSON line instead of a table")
    ver.set_defaults(func=_cmd_verify)
    st = sub.add_parser("selftest", help="run the bundled sample unit through the offline pipeline")
    st.add_argument("--keep", type=_path, default=None, metavar="DIR",
                    help="generate the unit in this new or empty folder and keep it")
    st.add_argument("--sample", choices=("en", "zh"), default="en",
                    help="which bundled sample: en, an English note (the default), or zh, a Chinese note of the same lecture")
    st.set_defaults(func=_cmd_selftest)
    _describe_commands(parser)
    return parser


# The signals that stop a command; SIGHUP exists on POSIX, SIGBREAK on Windows.
_STOP_SIGNALS = ("SIGTERM", "SIGHUP", "SIGBREAK")


def _stop(signum, frame) -> None:
    """Signal handler: end the command through ``SystemExit``, so every ``finally`` runs."""
    # Every stop signal this handler serves is ignored from here on, not only this one: a
    # second signal of any kind must not cut the cleanup short. ``main`` puts the old
    # handlers back once the cleanup is done.
    for name in _STOP_SIGNALS:
        other = getattr(signal, name, None)
        if other is None:
            continue
        try:
            if signal.getsignal(other) is _stop:
                signal.signal(other, signal.SIG_IGN)
        except (OSError, ValueError):
            pass
    raise SystemExit(EXIT_STOPPED)


def _install_stop_handlers() -> dict:
    """Route the stop signals to ``_stop``; returns the handlers they replaced.

    Only in the main thread, the one place Python allows it.
    """
    replaced: dict = {}
    if threading.current_thread() is not threading.main_thread():
        return replaced
    for name in _STOP_SIGNALS:
        signum = getattr(signal, name, None)
        if signum is None:
            continue
        try:
            replaced[signum] = signal.signal(signum, _stop)
        except (OSError, ValueError):
            continue
    return replaced


def _restore_handlers(replaced: dict) -> None:
    for signum, handler in replaced.items():
        if handler is None:  # installed outside Python; it cannot be put back
            continue
        try:
            signal.signal(signum, handler)
        except (OSError, ValueError):
            pass


# The long options of `progress log`: after --answer they are no answer (its text was left out).
LOG_OPTIONS = frozenset({"--unit", "--item", "--phase", "--score", "--confidence", "--exposure", "--date", "--answer",
                         "--workspace", "--help"})


def _with_answer_joined(argv: list[str]) -> list[str]:
    """``--answer -θ`` as ``--answer=-θ``: argparse takes a value that starts with a minus sign for an option.

    One of the command's own long options (``--date``, ``--date=…``) is left alone, so that argparse
    reports the missing text; ``--i`` is an answer, not short for ``--item``.
    """
    out: list[str] = []
    for arg in argv:
        if out and out[-1] == "--answer" and arg.startswith("-") and arg.split("=", 1)[0] not in LOG_OPTIONS:
            out[-1] = f"--answer={arg}"
        else:
            out.append(arg)
    return out


# The commands below ``slides``: behind --pdf F they are no file.
SLIDES_COMMANDS = frozenset({"text", "figure", "sheet", "suspects"})


def _with_pdfs_joined(argv: list[str]) -> list[str]:
    """``slides --pdf A B`` as ``slides --pdf=A --pdf=B``, so that a command behind the files is not read as one more.

    ``slides --pdf A figure …`` then reaches the handler of ``slides figure``, which prints the usage.
    """
    if argv[:1] != ["slides"]:
        return argv
    out: list[str] = []
    reads_files = False
    for arg in argv:
        if reads_files and not arg.startswith("-") and arg not in SLIDES_COMMANDS:
            if out[-1] == "--pdf":
                out.pop()
            out.append(f"--pdf={arg}")
        else:
            reads_files = arg == "--pdf"
            out.append(arg)
    return out


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    args = build_parser().parse_args(_with_pdfs_joined(_with_answer_joined(sys.argv[1:] if argv is None else argv)))
    # A stopped command (SIGTERM from an agent's shell timeout) still removes its temp
    # folder and ends a running ASR child: the handler raises SystemExit(143).
    replaced = _install_stop_handlers()
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return EXIT_INTERRUPTED
    except Exception as e:
        for cls in type(e).__mro__:
            if cls is FileExistsError and not _is_force_guard(e):
                continue  # the system's own: an OSError like any other
            code = EXIT_BY_ERROR.get(cls.__name__)
            if code is not None:
                print(_one_line(e), file=sys.stderr)
                return code
        raise
    finally:
        _restore_handlers(replaced)
