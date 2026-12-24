Adapter: video links. One video page, captions first; audio only when the learner has switched it on.

## Platform

Video sites that yt-dlp supports: YouTube, Bilibili and many others. Command: `tutor-any-lecture acquire url --url U --unit DIR [--force] [--budget-minutes N]`. It reads the video page without cookies or credentials of any kind. `--budget-minutes` bounds speech recognition when it runs (default `max(30, 2 × the video length in minutes)`).

Lecture-capture and meeting platforms (Panopto, Kaltura, Mediasite, Echo360, YuJa, Opencast, Zoom), recognised by yt-dlp's extractor or by the address, are treated like any other site, with one difference: a token in their address is removed before it is stored. The tool never uses the learner's login, so a recording behind a sign-in is not reachable this way: there the learner uses the platform's captions (for Panopto, [panopto](panopto.md); for Echo360, Kaltura, YuJa and Zoom, their experimental adapters) or a file they downloaded themselves ([local](local.md)).

## URL patterns

The address of one video, for example `https://www.youtube.com/watch?v=<id>`, `https://youtu.be/<id>` or `https://www.bilibili.com/video/<id>`. A playlist or channel address is refused: one video per unit, so ask the learner which video and create one unit for each.

A lecture page of MIT OpenCourseWare (`https://ocw.mit.edu/courses/<course>/resources/<lecture>/`, or its address on the old site) works as it is. The title and the captions come from the page itself, also where YouTube cannot be reached (then the length stays unknown), and the times link to the same video on YouTube. A page that lists lectures, or holds several videos, is refused with the addresses it links to: pick the lecture the learner named, or ask which one, and run the command again with its address.

## Where transcripts/captions live

In the site's caption tracks: manual ones uploaded by the owner, and automatic ones made by the site. The order of fallback starts with the caption file of an OpenCourseWare lecture page, when it has exactly one; then, and for every other address:
1. a manual track in the lecture language (the profile's `lecture_language`; when auto, the video's declared language); when the page names no language and has manual tracks in several languages, the owner's English one is taken and a line on stderr says so: ask the learner which language is spoken when that is in doubt;
2. the original-language automatic track, never a machine-translated one, also when the manual track turns out unusable;
3. only when the profile has `public_video_audio: on` with a recorded consent (`public_video_audio_consent`, see [profile](../profile.md)), whatever the address: the audio stream alone is downloaded to a temporary folder, transcribed locally (as in [local](local.md)) and deleted;
4. otherwise (the switch off), when a caption track was found but none was healthy, the best one (by coverage) is kept and reported as `unhealthy`; with no readable track the command stops with `needs_user_file` (below). With the switch on and no recorded consent, the command exits 3 with the notice instead, even when unhealthy caption tracks were read. One exception, whatever the switch says: when the caption file of an OpenCourseWare page is unhealthy and YouTube cannot be read, that file is kept and reported as `unhealthy`, and a line on stderr gives the reason.

A healthy track is used at once. Rolling repeats in automatic captions are removed on import.

## Read-only steps

1. When the learner gave only the link, run `tutor-any-lecture acquire url --url U --info` to name the unit: it writes nothing and prints `{"status": "ok", "title", "duration", "uploader", "manual_captions", "automatic_captions", "captions_need_sign_in"}` (`manual_captions` lists language codes; the last two are true or false, and `captions_need_sign_in` is true when the site shows the video's captions only to viewers who are signed in). Name the unit folder after `title`, made safe for a folder name (see SKILL.md, Acquire).
2. If the learner has the slides, run `tutor-any-lecture slides --pdf F --unit DIR` (or `--pptx F` for a PowerPoint deck) first: the ASR prompt, if ASR runs, uses its terms.
3. Run `tutor-any-lecture acquire url --url U --unit DIR`.
4. Outcome, one JSON object on stdout:
   - `{"status": "ok", "health": {…}, "title": …, "acquisition": …}`, exit 0: `sources/transcript.json` and `sources/source.json` are written, with `"kind": "url"`, the `url`, and `"acquisition"` "cc" (manual captions), "auto" (automatic captions) or "asr";
   - `{"status": "unhealthy", "health": {…}, "title": …, "acquisition": …}`, exit 1: the kept caption track, or the ASR transcript, is unhealthy; the files are written. Show the health numbers (`coverage`, `repetition`, `spots_ok`, `overrun`, `loop`) and tell the learner before planning on that transcript;
   - `{"status": "error", "message": …}`, exit 1, nothing written: the video page could not be read (private, removed, region- or login-locked, out of reach), the URL is a playlist, an OpenCourseWare page holds no video or several, the audio could not be decoded, or the ASR backend failed. Show `message` to the learner;
   - `{"status": "needs_user_file", "message": …}`, exit 3: no caption track could be read, and audio may not or cannot be downloaded (the switch is off, the audio download failed, for example behind a login, or the video has no sound track of its own); the message may say that the site shows the captions only to viewers who are signed in;
   - other exit-3 cases, one line on stderr and no JSON: the transcript already exists (rerun with `--force` to replace it); speech recognition is needed and not installed (with the learner's agreement, run the installer again with `--with-asr`, Windows `-WithAsr`; see SKILL.md, Step 0); the speech model could not be fetched, before any sound was ([local](local.md), step 4, says what to do); it ran out of time budget (rerun with a larger `--budget-minutes`); or `public_video_audio` is on without a recorded consent (the notice is printed on stderr; see below).
5. On `needs_user_file`, offer the learner the ways forward the message names (the third only when the switch is off). When the page does not say which language is spoken, the message may name the languages of the captions and `tutor-any-lecture profile set lecture_language CODE` first: ask the learner which one is spoken, set it and rerun; afterwards set it back to `auto`, unless all their lectures are in that language. When it says that the captions are shown only to viewers who are signed in, tell the learner so, and never offer to sign in for them. The other ways:
   - provide the video or audio file: use [local](local.md);
   - provide a transcript or caption file: import it with `--url U`, so that the times still open the video (see [import](import.md));
   - enable `public_video_audio` in the profile: show the consent notice through `tutor-any-lecture profile set public_video_audio on` (see [profile](../profile.md)); only after the learner agrees, rerun it with `--i-understand`, then rerun `acquire url`. Never turn it on for them.
6. With a transcript, run `tutor-any-lecture slides suspects --unit DIR`.

source.json keeps `"kind": "url"` and the `url` (the watch page's, when the link given has no time form, such as `youtube.com/live/…`). Write plain `(mm:ss)` citations, then always run `tutor-any-lecture cite link --unit DIR`, again after every edit: on an address with a time form (YouTube, Bilibili, Vimeo, a Panopto viewer) it links every time to that second of the video; on any other address it changes nothing and says why (see [gate](../gate.md), Time links).

## Downloads offered?

`tutor-any-lecture profile set public_video_audio on` prints this notice and exits 3 without changing anything:

> Turning this on lets tutor-any-lecture download the audio track of a video (YouTube, Bilibili and other sites yt-dlp supports) when no usable captions exist, transcribe it locally, then delete it. The choice and the responsibility are yours for every address you give, a school's or a meeting platform's recordings included: check that you are allowed to download it, and follow its site's terms and copyright; use it for personal study only. The tool uses no cookies and no login, so a recording behind a sign-in is out of reach, and DRM is never circumvented.

Only after the learner agrees, run `tutor-any-lecture profile set public_video_audio on --i-understand`: it records the day in profile.yaml as `public_video_audio_consent`. Downloading audio is off until the learner switches it on. From then on it is their decision and their responsibility for every address they give: the tool does not check a platform's terms. Audio is downloaded only while the switch is on and that consent is recorded; a switch turned on by hand in profile.yaml without it makes `acquire url` print the notice and exit 3 without downloading anything.

Caption files are always fetched; they are text. Audio is downloaded only then, audio only (never video), into a temporary folder that is deleted after transcription. Cookies, passwords and the learner's login are never used, so a recording behind a sign-in is out of reach by design; DRM is never circumvented.

## Known pitfalls

- An automatic track in another language may be a machine translation; it is never picked when an original exists. When the only tracks are translations, the run behaves as if there were no captions.
- Automatic captions have no punctuation and mis-hear names: slides and `slides suspects` matter more here.
- A video that needs a login, age check or membership cannot be read. Do not offer cookies or a login; use the platform's captions, or ask the learner for a file they downloaded themselves. On Coursera, edX and the Chinese course platforms, follow their experimental adapters.
- Bilibili shows many captions only to signed-in viewers. Expect needs_user_file: with the learner's agreement the sound is transcribed here (the audio switch), or they save the captions themselves and you import the file with --url. Never ask for cookies or a login.
- Time links follow the platform's own time form (the table in [gate](../gate.md), Time links), and only `cite link` writes them: always run `tutor-any-lecture cite link --unit DIR`. On a site with no time form the times stay plain, and its output says so in `reason`.
- `cannot be reached from this network` means that the network does not let the site through, as with YouTube in mainland China. Offer the same lecture from another address (its OpenCourseWare page, a copy on Bilibili) or a transcript file. Never advise ways around the network.
- Some sites (archive.org, Panopto) have no sound track of their own, only the whole video, and the tool never downloads a video. Where the site offers the file, the learner downloads it and you use [local](local.md).
- When a site that worked stops working, yt-dlp may be too old: run the installer again, it brings the newest.

## Verified by (name/date) or "experimental"

The maintainer, 2026-12-24: the sound of a Bilibili lecture (39 minutes) and of a YouTube lecture, fetched and transcribed.

MIT OpenCourseWare: 28 lecture pages of ten courses looked at.
