# Writing contract for handout.md

You write `handout.md` in light markup; `tutor-any-lecture handout render` prints it as `handout.pdf`. Both stand in the unit folder. This file says what a good handout holds and how to write it, for any subject. DIR below is the unit folder.

## What it is, and when to make it

A4 pages in landscape: first a map of the lecture's ideas, then one idea a page. The left two thirds of a page hold the content. The right third is a grid of dots for the learner's own hand, and it carries your side notes. Make it when plan.outputs lists `handout`, or when the learner asks for a handout, typeset notes, revision slides, 讲义 or 精排. It is not part of the gate.

The handout is for reading and writing on: the whole lecture by topic, typeset. The review sheet is for recall: a page or two an hour, as handwriting. Pick the one that fits what the learner said, and make both only when both are asked for.

A handout needs map.json. When plan.outputs leaves out `map`, write map.json for the handout all the same ([teaching](teaching.md), Overview map) and run `tutor-any-lecture map validate --unit DIR`; leave out `map mermaid` and `map render`.

**Language.** Write in the lecture's language, unless the learner asks for another. For any language but English the file begins with `@lang TAG`, such as `@lang zh`. The words that the tool adds (Definition, Proof) are Chinese for a tag that begins with `zh` and English for every other language. A character that none of the handout's fonts holds is a warning, and a system font prints it: leave it when the language needs it.

**The map's language.** The map page prints the labels and verbs of map.json as they are. When plan.outputs lists `handout`, decide the handout's language before map.json is written, and write its labels and verbs in that language. When the learner asks for a handout later and map.json is in another language, write the handout in the language of map.json. If the learner wants the other language, rewrite the labels and verbs, then run `map validate`, `map mermaid` and `verify` again, and `map render --force` only when the learner has not edited the drawing.

## Order of work

1. The note passes the gate first.
2. Take the content from explanation.md and map.json. Check every formula and number again against the slides, and write terms and symbols as the note does; in a handout that is in another language than the note, use the lecturer's own terms.
3. Sort the content by topic and give each idea a page. Then write handout.md.
4. Run `handout validate` until nothing is left to correct, then `handout render`, then look at every page (the last section).
5. Deliver handout.pdf after the pretest, when the unit has one, because the handout shows the answers. When the note is corrected later, correct handout.md too and render it again. If the learner has the PDF already, ask first: `--force` replaces the one they may have written on, so they keep theirs under another name.

## The pages

- A two-hour lecture takes 6 to 10 pages, one hour 3 to 5, the map page counted. A handout holds at most 12 pages.
- One page holds one idea with its proof or evidence and its example. Its title says the idea in one line.
- The pages follow the topics, not the order of the talk. What the lecturer said about one idea at two places stands on one page. The source in the page title keeps the way back to the slides and the recording.
- A page holds at most 190 words outside formulas, side notes not counted; two Chinese characters count as one word.
- When a page is too tall, split it or cut text: the type never shrinks to fit. Do not fill a page for its own sake.

## The map page

Write one `@map` section, or one `@map VIEW` for each view when map.json has views. It holds a grid: a row of the grid is a line of node ids, with `.` for an empty cell.

- The limits are 5 columns, 6 rows and 12 nodes on one map page.
- Put the main line left to right, its first node in the top left corner. Put each other node next to the one it joins, so that every edge joins neighbours. An edge that would run through a node, or cross another edge, stops the render: the tool never moves a node, and its message names the ids to move.
- Below the grid a node takes at most two detail lines (`ID: TEXT`) and one small figure (`ID: ![](figures/x.svg)`). A detail is a few words or a short formula. A label or a detail takes at most two lines.
- Every node needs a block that carries its `{#id}`, and the map prints the page of that block. One block may carry several ids: `{#one #two}`.
- A pitfall has no block of its own: its id goes on the block or the example that shows the mistake.
- Put the id of a node of the type theorem on a `::: theorem` block, also when it is a claim (`::: theorem Claim 1 | TITLE`). The map then prints that name above the label. On any other block it prints the word Theorem. The key node shows neither its type nor a name above its label.

## What stands on a page

| Block | What it carries |
|---|---|
| definition | what a term means, in one or two sentences, the term in `*italics*`; often with its formula |
| theorem | a result with all its conditions. Its NAME is the word the lecture uses, with a number: Theorem 2, Lemma 4, Formula 1, Claim 1 |
| proof | why the theorem above it holds: the steps, or only the idea as `::: proof Idea`. No theorem stands without one |
| example | a question, then `---`, then the solution |
| algorithm | a procedure someone carries out, in numbered steps |
| `!! key` | the one sentence to keep from the page |
| `!! note` | a common mistake, or where a statement stops being true |
| `!! exam` | only what the lecturer said about the exam, with its time |
| table | cases, positions or values side by side |
| figure | a small drawing that the text speaks of |
| code | a few lines that were run as printed |

Not every page needs every block. A page may hold at most one highlight, on the words that matter most.

## Lectures without formulas

A lecture in history, biology, law or literature uses the same blocks. The word before the bar is yours, so no page says theorem.

- **A definition** carries a term, a structure, a period or a position: what it is and what sets it apart.
- **A claim, a finding or a thesis** stands in `::: theorem Claim 1 | TITLE`. The NAME is the word the lecture uses: Claim, Finding, Law. Never put the words theorem or lemma on a claim that the lecture did not prove.
- **What supports it** stands below in `::: proof Evidence` or `::: proof Argument`: the sources, the experiments or the reasons, and how each one leads to the claim.
- **A case**, a source read closely or an experiment is an example, and it names the claim it shows: `::: example Claim 1 | TITLE`. Ask a question first, then answer it below `---`.
- **A procedure** that someone carries out, for example a lab protocol, is an algorithm.
- **A process or a period** goes into a table, one row for each stage, because the algorithm block prints the word Algorithm.
- **Two positions** side by side go into a table too: what each says, and what each rests on.

## Examples, derivations and answers

- Every example names the principle it uses: `::: example PRINCIPLE | TITLE`. PRINCIPLE is the name of a theorem or a claim, or a defined term. The solution shows where the principle is used.
- No answer stands without the step that gives it.
- Every step of a derivation gives its reason above the relation sign: `\why{reason}{=}`. A reason is one to four words, or, in a `$$...$$` line, a short formula between dollar signs. A longer one, or one with a stacked fraction, goes into the sentence before.

## Side notes and corrections

**Side notes** (`> `) are for understanding: what a statement means, why a condition is there, a check, a contrast, or the lecturer's own words with their time. They repeat nothing from the block. A note is at most 34 words long. A block takes one to three, and together they are never taller than the block. The rest of the column stays free for the learner's hand.

**Corrections** are made in the open. The slips are those of the lecturer and the slides in the note's errata section; words that the transcript only misheard are not slips.
- Write `~~wrong~~{{right}}` in text, `\fix{wrong}{right}` in a formula, and a `>>` note that says where the slip stands, such as `>> 8:12 162.98 is a slip: 162.89`.
- Use these marks for nothing else. In the theme `ink` red appears only there. In `pens` it is also the colour of theorems and algorithms, and the handwriting marks a correction.

**Sources and quotations.** The page title carries the page's source. In the body a time stands only after a quotation, in an exam remark and in a `>>` note. A quotation is the lecture's own words, checked as in the note ([writing](writing.md), Faithful to the lecturer). In a unit made from slides alone every source is a slide.

## Figures and numbers

- A figure stays in only when the text needs it. It is a small SVG file in the unit's `figures/`. Its `<svg>` has a width and a height in mm and a viewBox. Draw plain shapes and text. Scripts, `<style>`, `<image>` and links out of the file are refused. `class="fm"` on a `<text>` or `<tspan>` sets a letter as a formula does, such as `σ`, and `class="fn"` a number or a sign, such as `≤`.
- Use the page's colours, so that one file fits both themes: `var(--ink)`, `var(--mute)` for labels and axes, and `var(--fig-a)`, `var(--fig-b)`, `var(--fig-c)` for the curves. Tell the curves apart by their stroke too, such as solid and dashed.
- At the right of a block a figure leaves at least 70 mm for the text, so keep it under 90 mm wide.
- Every computed number and every plotted point comes from code that ran. Printed code was run as printed.

## Markup

Every line stands for itself: one paragraph, one heading, one table row or one remark; do not break a paragraph over two lines. Before the first page:
- `@lang zh`: the language of the handout; without it, English. `@label TEXT`: small words above the title, such as `@label Lecture 6`.
- `# TITLE (SOURCE)`: the title of the handout, once, such as `# Resistance in bacteria (slides 1-9, 00:00-19:40)`.
- `@map [VIEW]`: the map section: the rows of the grid, then `ID: TEXT` and `ID: ![](figures/x.svg)`.

On the pages:
- `## PAGE TITLE (SOURCE)`: a new page. Its source is a citation as in the note: slides, times or both.
- `::: definition TITLE {#id}`: opens a block; a line `:::` closes it. `{#id}` is left out when no map node or link needs it.
- `::: theorem NAME | TITLE {#id}`: a theorem, or a claim.
- `::: example PRINCIPLE | TITLE {#id}`: an example. A line `---` in it starts the solution, once.
- `::: algorithm TITLE {#id}`: steps as `1. TEXT`, two spaces deeper for a step inside a step. The tool counts them.
- `::: proof` or `::: proof LABEL`: a proof, or with a word of its own such as Idea or Evidence. It takes no id.
- `$$...$$`: a formula on a line of its own, inside a block.
- `> side note`, and `>> red pen note` for a correction: after the `:::` of the block it belongs to, or after a remark, table, figure or code.
- `!! key TEXT`, `!! note TEXT`, `!! exam TEXT`: a remark, one line outside a block.
- `| a | b |`: a table row. The second line sets the columns: `|:--|:-:|--:|` is left, centred, right.
- `![caption](figures/x.svg)`: a figure.
- A code block opens with three backticks and the language, and closes with three backticks on a line of their own.
- `{right}` sets one table, figure or code block at the right of its block: on the line below the table, at the end of the figure's line, or after the language of the code.

Inside a line:
- `$...$`: a formula. Write Greek letters, and signs such as ≤, as formulas.
- `\why{reason}{=}`: in a formula, a relation sign with its reason above it.
- `\fix{wrong}{right}` in a formula, `~~wrong~~{{right}}` in text: a corrected slip. Each part is one word or one number.
- `*term*`: italics, for the term being defined. `**strong**`: bold. `==highlight==`: the marker, once a page. `\$`: a dollar sign.
- `(slide 8)`, `(slides 3-9)`, `(06:12)`, `(slide 8, 06:12-07:30)`: citations. `[text](#id)`: the text with the page of the block that carries the id.

Refused: `===` and `[[...]]`, which belong to the review sheet, and text outside a block.

## Example

A lecture without formulas, as a map and one page:

~~~text
@label Lecture 6
# Resistance in bacteria (slides 1-9, 00:00-19:40)

@map
resistance  before  fluct
.           adapt   .
resistance: the change is inherited
before: chance first, the virus after
fluct: do the counts vary little, or wildly?

## Where resistant bacteria come from (slides 3-6, 04:20-15:10)

::: definition Resistant mutant {#resistance}
A cell with a changed gene, so that a virus which kills its neighbours leaves it alive. Its offspring are *resistant* too.
:::
> A cell does not learn to resist. It is born with the change or without it.

::: theorem Claim 1 | The mutant is there before the virus {#before #adapt}
The change happens by chance while the culture grows. The virus does not cause it.
:::
> “The virus is the exam, not the teacher.” (08:05)

::: proof Evidence
If the virus caused the change, all cultures would give about the same number of survivors.
If chance causes it, a culture where it came early holds many survivors, and most hold few or none.
In 1943 Luria and Delbrück counted many separate cultures. The counts differed wildly, so the change came first.
:::
> Each idea predicts what the counts look like. That is why the test can decide.

::: example Claim 1 | The fluctuation test {#fluct}
Five cultures grown apart give 0, 1, 0, 3 and 107 survivors. Which idea do they fit?
| Idea | What the counts should do |
|:--|:--|
| the virus causes the change | vary little: variance close to the mean |
| chance causes it during growth | vary wildly: variance far above the mean |
---
The mean is 22.2, the variance 2249: about a hundred times more. They fit the second idea.
:::
> These five counts are made up. In the fifth culture the change came early.

!! note A common mistake: *the bacteria got used to it*. No cell changed; the others died.
~~~

Its map.json has four nodes. The pitfall `adapt` has its id on the claim, which says what is wrong with it:

```json
{"nodes": [{"id": "resistance", "type": "definition", "order": 1, "label": "Resistant mutant"},
           {"id": "before", "type": "theorem", "order": 2, "key": true, "label": "Mutants come first"},
           {"id": "fluct", "type": "example", "label": "The fluctuation test"}, {"id": "adapt", "type": "pitfall", "label": "Getting used to it"}],
 "edges": [{"from": "resistance", "to": "before", "verb": "arises as in"},
           {"from": "before", "to": "fluct", "verb": "tested by"}, {"from": "before", "to": "adapt", "verb": "rules out"}]}
```

A whole handout with formulas and figures is in the unit that `tutor-any-lecture selftest --keep DIR` leaves (with `--sample zh`, a Chinese one).

## Render and look

1. Run `tutor-any-lecture handout validate --unit DIR`. A FAIL names what to change, with its line. Too many words, highlights or pages are a WARN, which does not stop the render: correct them all the same before you render.
2. Run `tutor-any-lecture handout render --unit DIR`. The theme is the profile's `handout_theme`; `--theme ink|pens` chooses another for one render, as in `tutor-any-lecture handout render --unit DIR --theme pens`. It prints one JSON object with `path`, `pages`, `theme` and `warnings`, their number; the warnings themselves are on stderr.
   - On exit 1, stderr names the line to change, or says what went wrong in the browser. A page that is too tall, or a map edge that crosses a node, shows only here, and it can differ between the themes.
   - On exit 3, handout.pdf exists already, or there is no browser (Chrome, Chromium or Edge), or the fonts are neither on this computer nor reachable over the network. Tell the learner what is missing. The fonts are fetched once. `--force` replaces an existing PDF: never use it once the learner has written on the PDF.
3. Turn every page of the PDF into a picture with whatever tool there is, and look at it. If you cannot view images, ask the learner to look. Check that:
   - the map reads from its first node, and no word sits on a line;
   - the title of every page says its idea, nothing is cut off, and no page is nearly empty;
   - every formula is set and its reasons can be read, and a figure says what the text says;
   - the red handwriting stands only at corrections, and room is left for the learner's hand.
4. Correct handout.md and render again, now with `--force`, until nothing is left to correct. The text checks do not replace the look.
