Adapter: Moodle. Documentation only: slides and other files on a Moodle course page, read in the browser. It needs an agent with browser tools (see your agent's note in `references/agents/`; [generic](../agents/generic.md) when it has none). `<moodle_url>` is the institution's Moodle address (the profile's `platforms` key `moodle`, or ask the learner).

## Platform

Moodle, a learning platform where courses post slides, notes and exercise sheets, and link lecture recordings. This adapter only hands files to `tutor-any-lecture slides --pdf F --unit DIR`, or a `.pptx` deck to `tutor-any-lecture slides --pptx F --unit DIR` (when the course posts both, use the PDF), then `tutor-any-lecture slides suspects --unit DIR`. Recordings linked from Moodle go through the [panopto](panopto.md) adapter.

## URL patterns

- Course page: `<moodle_url>/course/view.php?id=<course_id>`.
- A file activity: `<moodle_url>/mod/resource/view.php?id=<cmid>`; a folder: `<moodle_url>/mod/folder/view.php?id=<cmid>`; an HTML page: `<moodle_url>/mod/page/view.php?id=<cmid>`.
- The files themselves: `<moodle_url>/pluginfile.php/…`.

## Where transcripts/captions live

Not on Moodle itself: recordings are External tool (LTI) activities that open Panopto or another capture platform; follow that platform's adapter. Moodle holds the slides, usually as file or folder activities in the week's section.

## Read-only steps

1. Use the browser's existing login. At a sign-in page, stop and ask the learner to sign in; never type credentials. Where the school or the platform allows it, suggest that the learner ticks the option to stay signed in when they sign in, so the agent stops at sign-in pages less often. If the agent is connected to a password manager that asks the learner to confirm each item it fills, the learner may let it fill the sign-in; the agent never sees, types or stores the password. If the page only asks which account to use, and just one is signed in, pick it; with several, ask the learner which. At a "Verify you are human" check, stop and hand it to the learner.
2. Open the course page and find the unit's week. Note each file's name and type; an HTML page may duplicate a PDF or hold content of its own, so compare before you skip it.
3. Download a file only as the profile's `downloads` allows: with ask (the default), ask the learner before each download; with allow, take only files Moodle itself offers for download. Save them where the learner keeps course files.
4. Run `tutor-any-lecture slides --pdf F --unit DIR` on the slide PDF, or `tutor-any-lecture slides --pptx F --unit DIR` on a `.pptx` deck; when the course posts both, use the PDF. It prints `{"status": "ok", "pages": N, "labelled": M, "path": …}` (M: pages with a slide number; with `--pdf` also `has_picture`, `words_in_picture`, `pictures` and, when pages have their words only in a picture, `warning`: read them before any transcription; with `--pptx` also `"notes": K`, the slides with speaker notes, `"hidden": […]`, the numbers of the hidden slides, not shown in the lecture, and `"unread": …`, what the text leaves out and on which pages: see [local](local.md), step 1) and exits 0. It writes `sources/slides/pages.json` and, when the unit has no `sources/source.json`, a `source.json` with `"kind": "slides-only"`; an existing source.json gains the deck's digest in place of any earlier slides', and a slides-only unit's title that was an earlier deck's file name follows the deck. The note of a slides-only unit cites slides only, never times.
5. After a transcript is in, run `tutor-any-lecture slides suspects --unit DIR`. On a run it printed `{"status": "ok", "suspects": N}`, exited 0 and wrote `sources/suspects.json`; without a transcript it prints the error object `{"status": "error", "message": "transcript not found: …; run an acquisition first"}` and exits 1.

Read-only throughout: no submissions, forum posts, quiz attempts, bookings or messages, ever.

## Downloads offered?

The files that Moodle shows as links (slides, notes, sheets), subject to the profile's `downloads` setting. Recordings are not Moodle downloads; see [panopto](panopto.md).

## Known pitfalls

- Activity names differ between courses; read the whole week's section rather than searching for one word.
- Blocks in the side column load after the page; a block in a collapsed drawer has empty `innerText` but readable `textContent`.
- A sign-in usually lasts about two days; when pages start redirecting to sign-in, stop and ask the learner.
- Slides are sometimes replaced during term; when two versions exist, ask which one the lecture used.
- `.ppt`, `.key` and `.odp` decks must be saved as PDF first: `slides` reads only `.pdf` and `.pptx` files.

## Verified by (name/date) or "experimental"

experimental
