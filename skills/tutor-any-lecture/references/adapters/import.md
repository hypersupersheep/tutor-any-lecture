Adapter: transcript import. A transcript or caption file the learner already has.

## Platform

Any source that exports timed text: caption files, a speech-to-text tool's output, and the transcript exports of meeting and lecture-capture platforms such as Zoom, Teams and Panopto. Command: `tutor-any-lecture acquire import --file F --unit DIR [--duration SEC | --media FILE] [--first-line-at M:SS] [--url U] [--force]`; `--media` reads the lecture's length from its video or audio file. `--url` names the video the transcript belongs to: source.json stores the address, nothing is fetched, and `cite link` then links the note's times to the video on a site with a time form (YouTube, Bilibili, Vimeo, a Panopto viewer).

## URL patterns

The transcript is a file path; paths with spaces or non-Latin characters work. `--url` takes the address of the video's page, http or https; without `https://` in front it is added, and a token in a lecture-capture address is not stored. Anything else is a usage error (exit 2).

## Where transcripts/captions live

In the file the learner gives you. The parser is chosen by the file's suffix:
- `.srt`: SubRip, with `,` or `.` before the milliseconds, which may be missing;
- `.vtt`: WebVTT, header and cue settings allowed;
- `.json`: Whisper-style segments, either `{"segments": [{"start", "end", "text"}, …]}` or a bare list of such objects (times in seconds);
- `.txt`: timestamped text, one line per segment starting with `[m:ss]` or `[h:mm:ss]`; a line without a stamp continues the previous segment. A `.txt` with no `[m:ss]` stamp is read as WebVTT when its first line is `WEBVTT`, as SubRip when its first timing line is SubRip's (`00:00:01,000 --> 00:00:02,000`, with `,` or `.` before the milliseconds, with or without the hours), and else in the layouts of the `.docx` bullet, which is how a Zoom transcript saved in the meeting reads (`[Alice Smith] 00:00:03`, then the text). Zoom can also write the time of day (`[Alice Smith] 14:02:33`): when the first line stands at 1:00:00 or later and the lecture's length is unknown or ends before the last line, the times of a `.txt` or `.docx` are counted from the first line, which becomes 0:00, and `warning` says so. A `.srt`, `.vtt` or `.json` that starts so late is not moved; `warning` names it;
- `.docx`: a Teams transcript saved as Word, read in three layouts: a range line such as `0:0:3.570 --> 0:0:7.110`, then the speaker and the text; the speaker and a start time on one line, such as `Alice Smith   0:03` or `[Alice Smith] 00:00:03`, then the text; `[m:ss]` stamped lines. Speaker names and the lines before the first time are left out.

In the plan of a folder (`acquire route`), a `.txt` or `.docx` whose times stand alone on a line, or after a name without brackets, and start at five minutes or later, is taken for a timetable and listed under `other`; when it is the transcript after all, `acquire import` still reads it.

Files may be UTF-8 with or without a byte-order mark, with Windows or Unix line endings. Any other file, such as `.doc`, `.rtf` or `.pdf`, ends in `error` with a message that lists the five kinds; ask the learner for one of them.

## Read-only steps

1. When the recording itself is at hand, pass it as `--media FILE`; otherwise, when the learner already gave the lecture's length, pass it in seconds as `--duration SEC` (not both). If they did not, do not ask for it on the first run. Without it the duration is unknown: the health check cannot measure coverage, and the gate reads the length off the end of the transcript.
2. If there are slides, run `tutor-any-lecture slides --pdf F --unit DIR` (or `--pptx F` for a PowerPoint deck), before or after the import; the source.json the import writes only gains the deck's digest in place of any earlier slides'.
3. Run `tutor-any-lecture acquire import --file F --unit DIR`, with the `--media FILE` or `--duration SEC` of step 1 when there is one, and with `--url U` when the transcript belongs to a video page whose address you have. A file name that looks like a video's id is not an address: mention it to the learner, and add the links once they give the address (the same command again, with `--url U --force` added).
4. Outcome, one JSON object on stdout:
   - `{"status": "ok", "health": {…}}`, exit 0: `sources/transcript.json` and `sources/source.json` (`"kind": "transcript"`, with `--url` `"kind": "url"` and the `url`; `"acquisition": "import"`) are written. A `warning` that begins with "the first line", here or in `unhealthy`, says that the times may not be the recording's: read the learner the first line, ask at which time of the recording it is said, and import again with that time, `--force --first-line-at M:SS`;
   - `{"status": "unhealthy", "health": {…}}`, exit 1: the files are written, but read `status`, show the health numbers (`coverage`, `repetition`, `spots_ok`, `overrun`, `loop`) and tell the learner before planning on that transcript. A transcript that covers only part of the lecture, or ends after the given duration, lands here;
   - `{"status": "error", "message": …}`, exit 1, nothing written: the file does not exist, is not one of these kinds, holds no times that can be read (the message says which exports have them), was not UTF-8, or could not be parsed. Show `message` to the learner and ask for another export;
   - exit 3, one line on stderr: the unit already has `sources/transcript.json`; rerun with `--force` to replace it.
5. Run `tutor-any-lecture slides suspects --unit DIR` when the unit has slides.

## Downloads offered?

Nothing is downloaded. Where the learner gets the file depends on their platform; if `downloads` is ask, ask before you fetch an export for them from a page.

## Known pitfalls

- A plain-text transcript with neither `[m:ss]` stamps nor a speaker-and-time line has no timed segments and fails with `error`; ask for the timed export.
- The last segment of a timestamped TXT has no end time; it is taken as 5 seconds, or up to the duration.
- Speaker names written into the cue text stay in it, so leave them out of quotes; VTT voice tags and the speaker lines of a DOCX export or a Zoom TXT are dropped.

## Verified by (name/date) or "experimental"

experimental
