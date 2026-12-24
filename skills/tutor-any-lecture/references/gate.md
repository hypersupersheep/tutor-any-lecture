# The delivery gate

`tutor-any-lecture verify --unit DIR` checks one unit folder and writes verify.json there. Add `--json` to print the result as one JSON line instead of a table. Nothing is delivered until overall is PASS.

## Statuses

Each check is PASS, WARN or FAIL. **Overall is PASS iff no check is FAIL**; warnings do not block delivery, but read them and fix what is real. verify.json holds `checks` (each `{"name", "status", "details"}`), `overall`, `warnings` (the number of WARN checks), `measures` and `report`, which is exactly one of:
- `Automated checks passed; not visually reviewed.`
- `Automated checks failed.`

Exit 0 on PASS, 1 on FAIL. The exit codes of every command, and what each prints, are in [commands](commands.md).

**After a visual check.** After a visual check (below), and only then, say in chat `Automated checks passed; reviewed once visually.` in place of the printed PASS line. Say it only when you rendered the note and walked the eight points yourself in this session. verify still prints and records its own line; never edit verify.json.

**What was measured.** `measures` records, whether the checks passed or not: `minutes`; `minutes_basis`, where they come from: `"lecture"` (a length from outside the transcript), `"transcript"` (the end of the transcript stood in for an unknown duration, or the duration in source.json is itself the transcript's own last time stamp, as for a Panopto unit) or null when `minutes` is null; `length` (`unit`, `total`, `per_min` and its `window`); `time_citations` and `quotes` (`per_min`); `quote_share` or `quote_ratio` (`value` and `max`; the other is null); `h2` (the topics: `count` and `max`); `read_off_pictures`, the numbers of the note that only a cited picture may show. Per-minute values and limits are null when the duration is unknown. `length`'s `total`, `per_min` and `window` are null when the length rules are not applied for the note's language. After its table, verify prints them on one line before the report line, for example `measures: length 48.33 words/min (26-133.3); time citations 1.33/min; quotes 0.33/min; quote share 0.13 (<= 0.25); H2 1 (<= 16)`. With the basis `"transcript"` the line goes on with `; lecture 58.2 min, read off the transcript`, and with numbers read off a picture it ends in `; read off a picture, compare with it: 64%`: the gate cannot read a chart, so compare each of them with the picture yourself before you deliver. Read it on PASS too.

**Languages.** English and Chinese are first-class. Other languages written with spaces between words are checked like English. Where most letters of the note are in a script the checks cannot split into words (Thai, Lao, Khmer, Burmese, Devanagari and other Indic scripts), `length`, `thin_section` and `long_paragraph` (under `structure`) and `terms` report `not applied for this language` as a WARN, never a FAIL, and so does the lookup of each cited quote written in such a script (`quote '…': not applied for this language`, under `citations`). `terms` is also not applied to German (or Luxembourgish), which capitalises every noun. That WARN cannot be fixed: mention it at delivery. `banned_phrases` has lists for English and Chinese only; for a note in any other language it is a PASS with the detail `not applied for this language: <language>`, not a WARN.

## The nine checks, in order

| check | what it catches | worst status |
|---|---|---|
| `citations` | a slide number above the last slide; a time more than 2 s past the duration; a time citation in a slides-only unit; a unit with no `sources/transcript.json` that is not slides-only (FAIL); `quote_source`: a cited quotation that is not where it is cited, see Quotations, below (FAIL or WARN); `time_links`, see Time links, below (WARN); `errata_time` (WARN): in a row of the errata table whose first cell holds a time, the words of the second cell, up to the first `…` or `[ ]` after them, begin in the transcript line that starts there, 2 seconds aside: `errata 3:33: 'the loaning effect' stands at 3:30`, or `… is not in the transcript: copy the words as it has them`. A row about a slide is not read | FAIL |
| `coverage` | a slide that is neither cited anywhere in the note nor listed (`slide N` or `slides N–M`) in the `tal:not-covered` section (FAIL); a slide cited only before the first H2 or on a line of nothing but citations, `slide 3 is named only in In short or on a line of its own` (WARN); a page whose words no one has read yet, `slide N is not yet transcribed` (WARN, one line for a run of neighbours): a photo (`slides --photos`) whose text is still blank, or a page of a slide PDF with `words_in_picture` in pages.json, whose words stand only in a picture, whether or not it is listed as not covered. Read its photo or picture, then run `slides text`, see [photos](adapters/photos.md); an H2 section that rests on slides with a picture and shows no picture, `section '…' rests on slides 17–19, which hold a picture, and shows none` (WARN). It names a slide that the section cites outside the marker sections when its page has `has_picture` and a picture file (`image`) in pages.json, does not wait for `slides text`, has fewer than 200 letters and digits of text, and is not listed as not covered. Cut the picture with `slides figure`; a range over five minutes in the text, `ranges over five minutes reach nothing: 3:00–8:01; cite the places the text uses` (WARN); a stretch of the recording, 45 seconds or longer, that the note leaves out, `the recording at 8:20–10:21, 31:21–33:09 is neither cited nor listed in the not-covered section` (WARN, one line; it names the eight longest and counts the rest). A range reaches from its first time to its second, a single time to the end of its transcript segment. What stands before the first H2, In short included, reaches nothing, and nor does a line of nothing but citations, which names a whole section; right after a formula, blockquote, list, table or code fence such a line is that block's citation and counts. The times in the `pretest`, `check` and `errata` sections do not count; silence at either end of a stretch is not measured. Cite the stretch where the note speaks of it, or list it in the not-covered section as a range (two times joined by a hyphen or a dash) with a reason, there of any length: `- 8:20–10:21: questions about the room` | FAIL |
| `terms` | capitalised multi-word terms and words with an inner capital, in the lecture prose, that appear in neither the transcript nor the slides; callout type names are skipped | WARN |
| `numbers` | numbers with a unit or a currency sign (£, $, €, ¥) that are in the sources but not in the lecture prose, or the other way round. Both sides are read after NFKC, so `３％` is `3%`; a number is compared by its unit, so `5 years` meets `5年`, and shown as written. A number is read whole and compared by its value: `£1,250` is one amount, `1,000 years` is a thousand years, `£1.10` meets `£1.1`. After a currency sign a scale word counts: thousand, million, billion, trillion; k, m, mn, b, bn, t, tn right after the digits; 万, 百万, 千万, 亿, 百亿, 千亿, 万亿, also with 萬 and 億. So `$2.5bn` meets `$2,500 million` and `$25亿`. A decimal comma (`3,5%`, `€3,5`), a fraction (`2½ hours`) and a power (`10² years`) are not read. A number that stands only on pages with `has_picture` in pages.json is not asked for, because there it is mostly a mark on the axis of a chart. That key stays on a page whose text came from `slides text`: walk through the numbers of a deck of such pages yourself. A number of the note that no source holds goes to `measures.read_off_pictures` instead when everywhere it stands its own citation (found as for a quotation, below) names a slide with `has_picture`: it may be read off a chart. The units: `%` (percent, and 百分之 before the number), bp (bps, 基点), years (年, 년), months (个月, 個月, ヶ月, か月, カ月, 개월), weeks (周, 週, 星期, 个星期, 個星期, 週間), days (天, 日間), hours (小时, 小時, 个小时, 個小時, 時間, 시간), minutes (分钟, 分鐘, 分間). Calendar years (`2008年`), ordinals (`第3周`), a month's name (`3月`) and number words ("five percent", 五年) are not read | WARN |
| `structure` | FAIL: `markers` (an unknown name, one that is never closed or not before the next one, a close without an open, a second pretest, not-covered or errata section), H4, headings with an outline prefix (`1.`, `1.2`), callout types, contents links, the `<details>` of the questions, `details_shape` (anywhere in the note outside code, Exercises too: a `<details>` that is never closed, a `</details>` that closes nothing, a block whose first text is not `<summary>…</summary>` on one line), more than three quotations in a paragraph, quotations and blockquotes without a citation, `picture_file` (a picture whose description runs over several lines, without a path, with a web address, with a path that leaves the unit folder or has a space in it, or whose file is not there under exactly that name, letter case included). WARN: length, topics, thin sections, long paragraphs, more than one quotation in a paragraph, `uncited_paragraphs`, bold, highlights, bullets, `math_form` (`\(…\)` or `\[…\]`, which GitHub does not render, and a `$` outside math, which is written `\$`), `bold_form` (bold text such as `**注意：**先看`, whose asterisks most viewers show: a closing `**` behind punctuation counts only before a space or more punctuation, an opening one before punctuation only behind a space, punctuation or the line's beginning), `equation_number` (`equation (3)`, `eq. (3)`, `formula (3)`, `公式 (3)`, `式（3）` and the like, outside quotations, without a `\tag{3}` in the note), quote share or quote ratio, `picture_text` (a picture without a description in its brackets, or without a caption: the picture stands alone on its line, and the next line that is not empty is in italics from end to end, ends with a citation or the mark and holds more). The pictures it reads are `![text](path)`, an `<img …>` on one line with `src` and `alt` in quotation marks and, in an obsidian note, `![[path]]` and `![[path\|text]]` of a picture file. `![text][ref]` and an `<img …>` over several lines are not read, so do not write them | FAIL |
| `items` | items.json against plan.json and the note: `variants` (also two variants of one concept whose prompts overlap), `apply_share`, `citation`, `prompt_overlap`, `tracked_leak`, `tracked_vs_practice` (FAIL); `pretest_complete` (WARN); a missing items.json or assignment.json (FAIL) | FAIL |
| `cards` | `count` over the cap (core cards, or more than 10 miss cards), `duplicates`, an empty `citation`, a `concept` that is not a concept id of plan.json (FAIL); `back_length` over 350 characters, `miss_rewritten` (a miss card whose front is still its item's whole prompt) (WARN) | FAIL |
| `map` | map.json schema (also a `key` that is not true or false, an `order` used twice, or two views with one id, letter case aside), node types, edges without a verb or with an unknown end, views over 12 nodes, nodes in no view | FAIL |
| `banned_phrases` | stock phrases from the list of plan.json's `note_language` (`data/banned_phrases/en.txt`, `data/banned_phrases/zh.txt`), such as "delve", "it's worth noting", "in summary", 综上所述, matched as whole words (so "tapestries" is not "tapestry") and across line breaks, in the note's own words: quoted spans, blockquotes that are not callouts, code, HTML comments, link addresses and URLs are not read; callouts, marker sections, headings and `<details>` answers are | WARN |

**Skipped checks.** `items` is skipped when neither "quiz" nor "pretest" is in plan.outputs, `cards` when "cards" is not, and `map` when "map" is not. A skipped check is PASS with the detail `skipped: not in plan.outputs`. A listed output whose file is missing is FAIL.

**The handout** is not one of the nine checks, and verify never reads it. `tutor-any-lecture handout validate --unit DIR` checks handout.md, its citations and quotations included (see [handout](handout.md)).

**Pages you cannot read.** An agent that cannot view images (Step 0's `vision` check is not ok) leaves the `not yet transcribed` WARN standing. It tells the learner which pages it could not read, lists them in the not-covered section with that reason (`- slides 3–55: their words stand only in a picture, and this agent cannot view images`), names the WARN at delivery, and never invents what the pages say. It may ask the learner for a PDF with real text.

**Lecture prose.** `terms` and `numbers` read the note without its marker sections (pretest, checks, not covered, errata), NOTE callouts, code, math, and the pictures that stand alone on their line with their captions. Of what stands before the first H2 they read only In short, the paragraphs there that cite something. A number that appears only in a pretest answer does not count as in the note. The citations in a caption are citations like any other, and its quotations are looked up; nothing in a picture's own brackets, title or attributes is read as a quotation.

**Equations on slides.** In a PowerPoint deck an equation stands in the slide text as LaTeX between `$` signs. `terms`, `numbers` and `slides suspects` leave it out. `quote_source` accepts a quote copied with its equations; when an equation is written another way, the words around it decide: each run of three or more words between equations must be on the slide.

**Unknown duration.** When neither plan.json nor source.json gives a duration, the end of the transcript's last segment stands in for it. The per-minute checks run, a time more than 2 s past that end is a FAIL, and `structure` reports the WARN `duration: the lecture's length was read off the end of the transcript (58:12); the per-minute values are close, not exact`. When the learner names the real length, put it in plan.json as `duration_s`, in seconds, before the next run. Only without a transcript, or with one that holds no time, is the length unknown: then the per-minute checks are skipped (`duration unknown: per-minute checks skipped`, under `structure`) and times are not range-checked (`duration unknown: time citations not range-checked`, under `citations`), both WARN. Unknown duration is never a FAIL on its own.

**Slides-only units.** Without `sources/transcript.json` a unit passes only when source.json's `kind` is "slides-only" (what `tutor-any-lecture slides` with `--pdf`, `--pptx` or `--photos` writes into a unit that has no source.json), and then any time citation is a FAIL. Such a note cites slides only. Speaker notes (`notes` in pages.json, from `slides --pptx`) are context, not slide text: never put them in quotation marks.

## Length and structure

**What counts.** The H1, In short, headings, paragraphs, lists, tables, blockquotes, boxes, and `<details>` outside the marker sections. Nothing else counts: not the how-to-read lines, the contents, marker sections, code, formulas, citations, the mark `(tutor)`, HTML tags, `[!TYPE]` or a picture with its caption; a link counts its text only. A word is a run of letters or digits joined by inner apostrophes or hyphens. A Chinese, Japanese or Korean note counts Han characters, kana and Hangul syllables only: Latin letters and digits add nothing.

**The window** (`length`). The length for each minute lies in the range that [writing](writing.md) gives for the goal; its top is `max(table, 400 / minutes)` words or `max(table, 800 / minutes)` CJK characters. The CJK windows were set on Chinese notes; for Japanese and Korean notes they are estimates, and every length rule is a WARN.

**Topics.** A topic is an H2 section. No topics are the sections with a fixed name (`About the course`, `Exercises`, `Formula table`, `Pretest`, `Not covered and errata`, `课程与考试`, `习题`, `公式表`, `课前测`, `未讲到的内容和勘误`), a section that holds only a table or only marker sections and, in a note that is neither English nor Chinese, every section after the last one with questions (`tal:check`). `h2_count` allows `max(16, minutes / 5)` topics, rounded up. `thin_section` names a topic of fewer than 90 words or 150 CJK characters, `long_paragraph` a paragraph of more than 180 words or 300 CJK characters.

**Bold, highlights, bullets.** At most 15 bold spans from the first H2 on; at most 8 `==highlights==` in an obsidian note, and none in a markdown note, where one is a WARN; bullets on at most 10% of the lines, table rows and contents lines aside.

**Contents links.** Each points at an H2: `[text](#slug)` for markdown, `[[#Heading]]` for obsidian. The obsidian target's `[[#…]]` links and `==highlights==` do not render on GitHub: write for the markdown target when the note will be read there. On the markdown target never write `[[#…]]` links: the gate does not check them there, and GitHub shows them as text.

**Questions.** Each printed question needs its `<details>` before the next number.

## Citations and the mark

**What is a citation.** A parenthesis of these parts, separated by commas: `slide N`, `slides N–M` (plural, with a range), a time, a range of times, `~` directly before a time. Full-width parentheses `（…）` are read too. Anything else inside makes it none: `(slide 14-16)`, `(slides 4)`, `(see slide 4)` and `(slide 1, tutor)` are not citations.

**What is a mark.** `(tutor)`, `(助教)` or `（助教）`. In its paragraph, box, `<details>`, list or table it covers everything back to the citation or the mark before it, or to the start. A formula, blockquote, list, table or code fence goes with the text that introduces it, so a mark after the block covers the block too, but not one that follows directly on a citation (`Take these rates (slide 1):`). `terms`, and `numbers` in the direction `in the note, not in the sources`, do not read what a mark covers.

**`uncited_paragraphs`** (WARN). From the first H2 on, 15 words (25 CJK characters) of a paragraph after its last citation or mark are named, `paragraph '…' has neither a citation nor (tutor)` or `paragraph '…' goes on for 15 words after its last citation`. A paragraph runs on over the blocks it introduces and the text right after them, so one citation covers them all. Formulas and questions are not counted, marker sections and `<details>` not read. A NOTE box needs the mark, `NOTE box '…' has no (tutor)`, any other box a citation or the mark.

## Quotations

**What is a quotation.** Every span inside marks of one of these pairs: `"…"`, `“…”`, `„…“`, `„…”`, `«…»`, `»…«`, `‘…’`, `‚…‘`, `‹…›`, `「…」`, `『…』`, `＂…＂`, from 15 characters on, or from 6 when it holds a CJK character. Marks pair left to right on one line, never nested; an `’` followed by a letter or digit is an apostrophe. A blockquote that is no callout is one quotation.

**It needs a citation** (`uncited_quote`, `uncited_blockquote`, FAIL): in its paragraph, box, caption, list item or table row, or in the paragraph that this belongs to (a caption belongs to none).

**It is held against its own citation** (`quote_source`): the first one after it in the same place, else the last one before it; for a place without one, the last before it and the first after it in the same paragraph with its blocks. When none of these names a slide, the page that the section named last is looked at too: on a handout a section names its page once and then cites times alone. A cited time reaches 60 seconds to either side.

**What is compared.** The quotation is cut at `…` (or `...`) and `[ ]`, and each run of three words or six CJK characters must be at the cited place; an insertion inside a word (`[T]he`) is read with the word. Letter case and punctuation do not matter, words do. Copy a slide's equation with its `$` signs; pages.json doubles each backslash of its LaTeX, so write one. What each line asks for:

- `… cited (0:42) is not in the transcript or the slides` (FAIL): copy the words again, or paraphrase and drop the quotation marks.
- `… is not at (0:42); found at 2:30` (WARN): correct the citation next to the quotation.
- `… has no part of three words or six CJK characters to check` (WARN): quote a whole clause, or paraphrase.
- `… is LECTURER's words at 1:45` (WARN, from the transcript's speaker labels, in an English or Chinese note): give them to the speaker the label names.

**How much is quoted** (WARN). A paragraph holds at most one quotation, or three when plan.json's `quote_density` is `dense`; more than three FAIL at any density. All quotations together have a top, and no lower limit:

| `quote_density` | light | standard | dense |
|---|---|---|---|
| `quote_share` | 0.10 | 0.25 | 0.40 |
| `quote_ratio` | 0.2 | 0.6 | 1.2 |

Above the line stand the characters inside the quotations, without spaces, marks and citations; below it, of what counts in the length, all characters but spaces, formulas included (`quote_share`), or the CJK characters (`quote_ratio`). `quote_ratio` applies only to a Chinese, Japanese or Korean note of a lecture in another script; every other pair uses `quote_share`, including an English note of a Chinese lecture and a Japanese note of a Chinese lecture.

## Time links

`tutor-any-lecture cite link --unit DIR` turns every plain time citation outside code into a link to that second of the video, when source.json's `kind` is "url" or "platform" and its `url` has a time form. Never write such a link by hand.

| platform | address | time form |
|---|---|---|
| YouTube | `youtube.com/watch?v=…` (or `www.`, `m.`), `youtu.be/…` | `t=<seconds>s` |
| Bilibili | `bilibili.com/video/…` (or `www.`, `m.`) | `t=<seconds>` |
| Vimeo | `vimeo.com/<digits>` (or `www.`) | `#t=<seconds>s` |
| Panopto | any host, `…/Pages/Viewer.aspx?id=…` | `start=<seconds>` |

A range links its start only: on YouTube `([13:42](<url>&t=822s)–14:05)`. Linked times are left alone. When it cannot link, the note is unchanged and `reason` says why:

- `no source.json in the unit: no video to link to`
- `the source is not an online video`
- `source.json has no video address`
- `no time links for <host>: the times stay plain`

`time_links` (WARN, under `citations`) names, in a unit whose address has a time form, the time citations not yet linked (run `cite link`), and in any unit a time link whose address points at another time than its text or holds no time. The times in items.json, cards.json and map.json stay plain.

## The loop

1. Always run `tutor-any-lecture cite link --unit DIR` (see Time links, above). Run `tutor-any-lecture cards export --unit DIR` when "cards" is in plan.outputs and `tutor-any-lecture map mermaid --unit DIR` when "map" is.
2. Run `tutor-any-lecture verify --unit DIR`.
3. For each FAIL, read its details, fix the file they name (usually explanation.md, items.json, cards.json or map.json) and rerun. After any change to explanation.md, run `tutor-any-lecture cite link --unit DIR` again before verify. After an items.json change, keep assignment.json unless a tracked concept changed; then rerun `tutor-any-lecture items assign --unit DIR --force` and rewrite the pretest section.
4. If three verify runs in a row end in FAIL with the same check and the same details, stop fixing. Tell the learner in plain words which check failed and what its details say, and that the note did not pass. Leave the files in the unit folder and never present them as passed.
5. Stop at PASS. Fix WARNs that point at a real problem; leave the rest and explain them at delivery.

**Honest reporting.** At delivery, give the `report` line exactly as printed (or the visual line above, after a visual check), then one plain sentence per WARN left, in the note language, saying what it means for the learner. For `numbers: in the sources, not in the note: 20 years`, an English note says "The recording mentions 20 years, which the note does not."; a Chinese note says "录音里提到了 20 年，笔记里没有写。". For a stretch of the recording that is left out, an English note says "The note leaves out what was said from 8:20 to 10:21.". Never say the note was reviewed visually, read by a person or checked against the recording when it was not.

## The visual check

### When

Only for a showcase unit (one made to be shown to others), or when a check or the learner reported a problem that only rendering can confirm. Never otherwise.

One look is separate from this check: every page of a handout or review sheet is looked at before delivery, for every learner. That look is not the note's visual review, so the report line stays the printed one.

### How to render

- A markdown note: a Markdown preview that shows GitHub alerts, `<details>` and `$` math. For a showcase unit that is GitHub's own file view; for a learner's unit it is a local preview, and the unit is never uploaded to a site to be rendered.
- An obsidian note: Obsidian's reading view of the vault copy.
- Each map file (`overview.mmd`, or `overview-<view>.mmd` for each view): inside a `mermaid` code fence of a scratch note, shown the same way; the scratch note is not delivered.

An agent that cannot see the rendered page does not do the check, and its report line stays the printed one.

### The eight points

1. Callouts render as boxes of their type; no `[!NOTE]` or stray `>` shows as text.
2. Every `<details>` shows only its summary until opened, opens to its answer, and the text after it is visible.
3. Every formula renders, numbered equations show their numbers, no raw `\tag` or lone `$` shows, and a `\$` shows as a currency sign.
4. Every table of contents entry jumps to its section.
5. Citations read as plain parentheses and, where `cite link` linked the times, one time link per section opens the video at the cited second.
6. The errata table and any formula table show as tables with a header row, and every picture shows, sharp enough to read, with its caption below.
7. The prose reads as paragraphs, not walls of bullets or bold; headings are in sentence case; no template traces show (headings in capitals, middle-dot separators, an arrow after a link).
8. Each map view renders as a diagram, every label reads whole, and no view shows more than 12 nodes.

### One round

Render once, walk the eight points, and fix what they show in one round. Then run `tutor-any-lecture cite link --unit DIR` (when explanation.md changed) and `tutor-any-lecture verify --unit DIR` again, and stop: there is no second visual round.
