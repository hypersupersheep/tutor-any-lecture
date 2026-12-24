---
name: handwritten-notes-pdf
description: Use when the learner wants a handwritten-style review sheet as a PDF on squared paper, with an optional fill-in-the-blank version, made from a tutor-any-lecture unit's explanation note (e.g. "make me a review sheet", "手写版", "复习版").
---

# Handwritten review sheet

You write `review-sheet.md` in light markup from a unit's note; the `tutor-any-lecture` command checks it and prints it as a PDF. DIR below is the unit folder, the one that holds explanation.md.

## What it makes

- `review-sheet.pdf`, in the unit folder: pen ink on squared paper, red only for the tutor's corrections, at most one highlight per section, and a margin kept free for the learner's notes. It is for reading or writing on in any PDF app.
- `review-sheet-cloze.pdf`, when the learner wants to test themselves: the same sheet with numbered blanks, and the answers on the last page.

It is a review sheet, not a handwritten copy of the note.

## Write review-sheet.md

Save it in the unit folder.

- Take the content from the unit's explanation.md only, and recheck every number and formula against it.
- Aim for 2 to 4 pages for a two-hour lecture, and fewer for a shorter one. A page holds about 26 lines of about 70 characters; a formula in a box counts as two lines.
- For each topic give a point with its number in the heading (`## 1. …`), the key formula, the example's result and the pitfall. A topic without a formula has none: do not invent one.
- Mark key terms and pieces of formulas as `[[ANSWER]]`, not numbers copied from examples. `--cloze` needs at least one.
- Keep every answer off the rest of the sheet: with the blank in place, nobody can read it in the title, in a neighbouring line or in a formula.
- Keep the note's citations as they are, such as `(12:05)`, `(slide 3)` and the linked times that `cite link` wrote: they print in the source blue.

## Markup

Each line of the file is one block. The last five rows of the table go inside a line of text.

| Markup | What it prints |
|---|---|
| `@tag TEXT` | small pencil text at the top right of page 1 |
| `# TITLE` | the title, once |
| `## HEADING` | a heading, which starts a section |
| `- TEXT` | a list item |
| `> TEXT` | a line in pencil, for an aside or a question |
| `>> TEXT` | a line in red pen, only for the tutor's corrections: of a slip in the lecture, or of a common mistake |
| `!! TEXT` | a boxed line, for a pitfall |
| `$$TEX$$ << NOTE` | a formula in a box with a short pencil note beside it; `<< NOTE` may be left out |
| `::: TITLE` | the start of a dashed box, for a worked example; a line `:::` closes it |
| `★` | at the start of a line, a star in the left column, for what matters most |
| `===` | a new page |
| `$TEX$` | a formula inside a line, in a heading and after `<<` too, with no space just inside the signs; a percent sign in any formula is `\%` |
| `==TEXT==` | the highlighter, at most once per section |
| `**TEXT**` | an underline in pen |
| `[[ANSWER]]` | an answer, in text or in a formula: a blank with `--cloze`, as written without it |
| `\$` | a dollar sign, also of a price: `\$5` |

Any other line prints as plain text, and an empty line leaves an empty row. A whole sheet, made from the bundled sample's note: [examples/review-sheet.md](examples/review-sheet.md).

## Render

1. Run `tutor-any-lecture sheet validate --unit DIR` and fix the lines it names until both checks are PASS.
2. Run `tutor-any-lecture sheet render --unit DIR`, and for the version with blanks `tutor-any-lecture sheet render --unit DIR --cloze`.
3. Each render prints one JSON line with `path` (the PDF to deliver), `pages` and `overflow`. An `overflow` above 0 counts the formulas that are too wide, those inside a line too: split each, or give it `$$` lines of its own, and render again, with `--force`, before you deliver.
4. Look at every page as a picture before you deliver: convert the PDF with what you have, or ask the learner to look. The version with blanks has the plain sheet's pages and one more for the answers; if it has more, shorten the lines that grew.

An existing PDF is kept (exit 3) unless you add `--force`, which you never do once the learner may have written on it. On exit 1, stderr names the line to fix, or says what went wrong in the browser. Otherwise exit 3 means that there is no browser (Chrome, Chromium or Edge, or the one `CHROME_PATH` names), or that the render could not fetch KaTeX or a font that the sheet's characters need, each of which it fetches once and then uses offline: tell the learner what is missing.

## Common mistakes

- Copying the whole note: choose what is worth reviewing.
- A `$$` formula over two lines: it opens and closes on one line.
- A second highlight in a section: keep the one that matters most.
