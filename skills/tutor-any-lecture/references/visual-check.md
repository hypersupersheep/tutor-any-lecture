# The visual check

One look at a note as its reader sees it. When it is done, and what is said afterwards, stands in [gate](gate.md), Statuses. An agent that cannot see the rendered page does not do it, and its report line stays the printed one.

## How to render

- A markdown note: a Markdown preview that shows GitHub alerts, `<details>` and `$` math. For a showcase unit that is GitHub's own file view; for a learner's unit it is a local preview, and the unit is never uploaded to a site to be rendered.
- An obsidian note: Obsidian's reading view of the vault copy.
- Each map file (`overview.mmd`, or `overview-<view>.mmd` for each view): inside a `mermaid` code fence of a scratch note, shown the same way; the scratch note is not delivered.

## The eight points

1. Callouts render as boxes of their type; no `[!NOTE]` or stray `>` shows as text.
2. Every `<details>` shows only its summary until opened, opens to its answer, and the text after it is visible; in the vault copy of an obsidian note every answer is instead a callout that is folded until its title is clicked.
3. Every formula renders, numbered equations show their numbers, no raw `\tag` or lone `$` shows, and a `\$` shows as a currency sign.
4. Every table of contents entry jumps to its section.
5. Citations read as plain parentheses and, where `cite link` linked the times, one time link per section opens the video at the cited second.
6. The errata table and any formula table show as tables with a header row, and every picture shows, sharp enough to read, with its caption below.
7. The prose reads as paragraphs, not walls of bullets or bold; headings are in sentence case; no template traces show (headings in capitals, middle-dot separators, an arrow after a link).
8. Each map view renders as a diagram, every label reads whole, and no view shows more than 12 nodes.

## One round

Render once, walk the eight points, and fix what they show in one round. Then run `tutor-any-lecture cite link --unit DIR` (when explanation.md changed) and `tutor-any-lecture verify --unit DIR` again, and stop: there is no second visual round.
