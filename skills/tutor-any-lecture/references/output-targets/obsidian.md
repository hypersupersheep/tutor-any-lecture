# Output target: Obsidian

`output_target: obsidian`. The unit is built and checked exactly as for [markdown](markdown.md); only the note's links and highlights differ, and the note is copied into the vault at the end.

## Settings

- `obsidian_vault`: the vault folder. When it is empty, ask the learner for it once, after delivery, and suggest `tutor-any-lecture profile set obsidian_vault <folder>`; until then deliver as for markdown.
- `naming`: how files are named in the vault. Only `default` exists in this version: the note keeps its name, `explanation.md`, inside its unit folder.

## Note conventions

- **Table of contents.** `[[#Heading]]`, with the H2 text exactly as written, so Obsidian can jump to it. Keep `[ ] | #` out of H2 text.
- **Highlights.** `==text==`, at most 8 in the note, and only where the lecturer says something will or will not be examined, or an exercise uses the formula or convention directly. They do not render on GitHub, and neither do `[[#…]]` links: write for the markdown target when the note will be read there.
- **Callouts** are the same four GitHub alerts (`> [!NOTE]`, `> [!IMPORTANT]`, `> [!WARNING]`, `> [!CAUTION]`), which Obsidian renders as callouts; answers stay in `<details>`.

## Where verify runs and where the note goes

The unit folder in the workspace, `<workspace>/courses/<course>/<unit>/`, stays the place where every command and `tutor-any-lecture verify --unit DIR` run. After verify reports PASS and the pretest is done, copy the note into the vault under `<obsidian_vault>/<course>/<unit>/`. Copy only after PASS, and copy again after every later fix and re-verify.

Every time the note is copied, copy `figures/` beside it, under the same name: it holds the pictures the note shows. `![text](figures/NAME.png)` and `![[figures/NAME.png|text]]` both show a picture; inside a table the bar is written `\|`.

Edits belong in the workspace copy. If the vault copy has changed since the last copy (the learner may have annotated it), ask before overwriting it.

`cards.tsv` is not for the vault: hand it over with the sentences of [markdown](markdown.md), Delivering, about Anki's import.

When a handout was made, copy `handout.pdf` beside the note in the vault after the pretest.

For the map drawings of an obsidian unit, run `tutor-any-lecture map render --unit DIR --obsidian` and copy each `.excalidraw.md` it writes, and its `.png` when one was written, beside the note in the vault; the Excalidraw plugin opens the `.excalidraw.md`.
