# Output target: Markdown

The default target (`output_target: markdown`). Plain Markdown with GitHub alerts, readable in most editors and importable into Notion. GitHub gets a copy of its own (see Delivering).

## Unit folder

Every unit lives at `<workspace>/courses/<course>/<unit>/` with fixed file names (the workspace is the profile's `workspace`, `~/TutorAnyLecture` by default):

| file | written by | what it is |
|---|---|---|
| `sources/transcript.json` | `acquire …`, `transcribe` | the timed transcript; never edited |
| `sources/source.json` | `acquire …`, `transcribe`, `slides --pdf`, `slides --pptx`, `slides --photos` | where the material came from: kind, URL, duration, language, health |
| `sources/chapters.json` | `acquire panopto` | the platform's chapter titles and times |
| `sources/slides/pages.json` | `slides --pdf`, `slides --pptx`, `slides --photos` or `keyframes` | slide text by page, with the numbers printed on the slides; equations as LaTeX (`$…$`) and speaker notes for a .pptx, and, per page, `unread`, the number of pictures, charts and objects the text leaves out, and `hidden` on a slide that the slide show leaves out, which was not shown in the lecture (`slides --pptx` prints the numbers of these slides as `hidden`); for a PDF, `has_picture` on a page that holds a picture and `words_in_picture` on one whose words stand only in a picture and are not read yet; or one page per key frame, with its time |
| `sources/slides/page-NNN.png` | `slides --pdf` | a picture of every page of the slide PDF, `page-001.png` onward |
| `sources/keyframes/` | `keyframes` | the key frames of a video without slides, `frame-001.jpg` onward, and overview sheets, `sheet-1.jpg` onward |
| `figures/` | `slides figure`; you | the pictures the note shows, and the SVG figures of the handout |
| `sources/suspects.json` | `slides suspects` | words that may be mis-heard, one entry per pair with the nearest slide term, a count and the first times |
| `plan.json` | you | what the unit teaches (see [teaching](../teaching.md)) |
| `explanation.md` | you | the note (see [writing](../writing.md)) |
| `explanation.github.md` | `note github` | a copy of the note for GitHub, when it is read or shared there |
| `explanation.obsidian.md` | `note obsidian` | a copy of the note for the vault, its answers in callouts that fold (see [obsidian](obsidian.md)) |
| `items.json` | you | the item bank |
| `assignment.json` | `items assign` | which variant is asked in which phase |
| `cards.json` | you; `cards add-misses` appends | the Anki cards |
| `cards.tsv` | `cards export`, `cards add-misses` | the Anki import file |
| `map.json` | you | the concept map |
| `overview-<view>.mmd` | `map mermaid` | one Mermaid flowchart per view of the map, when map.json has views |
| `overview.mmd` | `map mermaid` | the whole map as a Mermaid flowchart, when map.json has no views (or the one view asked for with `--view`) |
| `map-<view>.excalidraw` | `map render` | one editable Excalidraw drawing per view of the map, when map.json has views |
| `map-<view>.png` | `map render` | a picture of each view's drawing, when map.json has views (none with `--no-png`) |
| `map.excalidraw` | `map render` | the whole map as an editable Excalidraw drawing, when map.json has no views (or the one view asked for with `--view`) |
| `map.png` | `map render` | a picture of `map.excalidraw` (none with `--no-png`) |
| `review-sheet.md` | you | the review sheet in light markup, when the learner asks for one |
| `review-sheet.pdf` | `sheet render` | the review sheet as a PDF on squared paper |
| `review-sheet-cloze.pdf` | `sheet render --cloze` | the same sheet with numbered blanks, the answers on the last page |
| `handout.md` | you | the handout in light markup, when plan.outputs lists it or the learner asks for one (see [handout](../handout.md)) |
| `handout.pdf` | `handout render` | the handout as a PDF: a map of the ideas, then one idea a page |
| `verify.json` | `verify` | the gate's result |

Progress is per course, outside the unit folders:
- `<workspace>/progress/<course>.jsonl`: one line per logged attempt (`progress log`);
- `<workspace>/progress/<course>.md`: the progress page (`progress render`);
- `<workspace>/progress/<course>.svg`: the chart the page embeds (`progress render`), a # or % of the course's name as ＃ or ％.

## Markdown conventions

- **Table of contents.** `[text](#slug)`, where the slug is the H2 text in lowercase, with punctuation, superscripts, subscripts and circled numbers dropped (letters with their vowel signs, digits, underscores and hyphens stay, also those in backticks) and each space turned into `-`: `## Bias and variance: a trade-off` becomes `#bias-and-variance-a-trade-off`, and `## What R² measures` becomes `#what-r-measures`. A repeated heading gets `-1`, `-2`, … in document order, counting every heading level.
- **No `==highlights==`**: Markdown does not render them, and the gate warns on any.
- **Callouts** are GitHub alerts, `> [!NOTE]`, `> [!IMPORTANT]`, `> [!WARNING]`, `> [!CAUTION]`; answers are `<details><summary>Answer</summary>…</details>`.
- **Pictures** are `![what it shows](figures/NAME.png)`, the whole picture on one line: the gate fails a description that runs over several lines.
- **Equations** are `$…$` and `$$…$$`, which most editors render. GitHub changes many of them (see Delivering).

## Delivering

After verify passes and the pretest is done (see SKILL.md), tell the learner where the unit folder is and what to open: `explanation.md` to read, `cards.tsv` to import into Anki (File, Import), and the map in any Mermaid viewer: each `overview-<view>.mmd` when the map has views, otherwise `overview.mmd`. `figures/` goes with the note: keep it beside `explanation.md` when the note is moved or sent, or its pictures do not show. A note that will be shared leaves out every picture whose licence does not allow it. The drawings open in Excalidraw (excalidraw.com or the desktop app), where the learner can move and edit them: each `map-<view>.excalidraw` when the map has views, otherwise `map.excalidraw`. The PNG of the same name, `map-<view>.png` or `map.png`, shows the drawing in any image viewer. When a handout or a review sheet was made, name `handout.pdf` or `review-sheet.pdf` too, to print or to write on.

A unit with a quiz is imported into Anki at the end of its post quiz, when the cards on what was missed are in `cards.tsv` too. Before the learner imports, tell them two things about Anki's import window:
- The note type is the one with exactly the two fields for front and back (Front and Back, in Chinese 正面 and 背面). Its names in Anki: Basic (English), 问答题 (simplified Chinese), 基本型 (traditional Chinese), 基本 (Japanese), Einfach (German), Básico (Spanish and Portuguese), Basique (French), Basilare (Italian). The file asks for it by its English name, so an Anki in any other language may not find it; it then takes the type used last without a word, and the cards can come out broken.
- A second import keeps due dates and review history but replaces the text and tags of these cards, so the learner's own wording and tags on them are lost. To keep them, choose to leave existing notes as they are; new cards come in all the same.

**GitHub** (`output_target: github`, or a note that will be read or shared there): plan.json says markdown, and the files are the same. GitHub reads the text as Markdown before it looks for formulas: `12\%` loses its percent sign and `\{` its brace, the rows of a matrix written on one line run together, a subscript such as the one of `\hat{\beta}_1` can turn half a line into raw text, a formula beside a Chinese character stays raw, and Chrome shows a numbered equation letter under letter. So run `tutor-any-lecture note github --unit DIR` after verify passes, and again after every later edit of the note. It writes `explanation.github.md`, the same note with its formulas in GitHub's own notation. Give the learner that file for GitHub and explanation.md for everything else: other viewers do not know that notation. Never edit the copy.

**Notion** (`output_target: notion`): plan.json says markdown, and the files are the same. The learner imports `explanation.md` with Notion's Markdown import; alerts arrive as quotes and `<details>` blocks may need re-folding by hand. Look at the pictures after the import, and add a missing one by hand from `figures/`.
