# Output target: Obsidian

`output_target: obsidian`. The unit is built and checked exactly as for [markdown](markdown.md); only the note's links and highlights differ, and at the end a copy of the note whose answers are folded callouts goes into the vault.

## Settings

- `obsidian_vault`: the vault folder. When it is empty, ask the learner for it once, after delivery, and suggest `tutor-any-lecture profile set obsidian_vault <folder>`; until then deliver as for markdown.
- `naming`: how files are named in the vault. Only `default` exists in this version: the note keeps its name, `explanation.md`, inside its unit folder.

## Note conventions

- **Table of contents.** `[[#Heading]]`, with the H2 text exactly as written, so Obsidian can jump to it. Keep `[ ] | #` out of H2 text.
- **Highlights.** `==text==`, at most 8 in the note, and only where the lecturer says something will or will not be examined, or an exercise uses the formula or convention directly. They do not render on GitHub, and neither do `[[#…]]` links: write for the markdown target when the note will be read there.
- **Callouts** are the same four GitHub alerts (`> [!NOTE]`, `> [!IMPORTANT]`, `> [!WARNING]`, `> [!CAUTION]`), which Obsidian renders as callouts. In the note itself, which the gate checks, answers stay in `<details>`; only the copy for the vault has them in callouts (below).

## Where verify runs and where the note goes

The unit folder in the workspace, `<workspace>/courses/<course>/<unit>/`, stays the place where every command and `tutor-any-lecture verify --unit DIR` run. After verify reports PASS and the pretest is done, copy the note into the vault under `<obsidian_vault>/<course>/<unit>/`:

1. Run `tutor-any-lecture note obsidian --unit DIR`. It writes `explanation.obsidian.md`, the same note with each `<details>` as a folded callout, `> [!question]- Answer`: Obsidian folds only its own callouts, and the answer in a `<details>` would stand open below its question. A line on stderr names a `<details>` that could not be turned into one: put it right in explanation.md, then verify and run the command again.
2. Copy `explanation.obsidian.md` into the vault under the name `explanation.md`.

Do both only after PASS, and again after every later fix and re-verify. Never edit `explanation.obsidian.md`: the next run writes it anew.

Every time the note is copied, copy `figures/` beside it, under the same name: it holds the pictures the note shows. `![text](figures/NAME.png)` and `![[figures/NAME.png|text]]` both show a picture; inside a table the bar is written `\|`.

Edits belong in the workspace copy. If the vault copy has changed since the last copy (the learner may have annotated it), ask before overwriting it.

`cards.tsv` is not for the vault: hand it over as [markdown](markdown.md), Delivering, says.

When a handout was made, copy `handout.pdf` beside the note in the vault after the pretest.

For the map drawings of an obsidian unit, run `tutor-any-lecture map render --unit DIR --obsidian` and copy each `.excalidraw.md` it writes, and its `.png` when one was written, beside the note in the vault; the Excalidraw plugin opens the `.excalidraw.md`.
