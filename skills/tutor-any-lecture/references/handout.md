# Writing contract for handout.md

You write `handout.md` in light markup; `tutor-any-lecture handout render` prints it as `handout.pdf`. Both stand in the unit folder. This file says what a good handout holds and how to write it, for any subject. DIR below is the unit folder.

## What it is, and when to make it

A4 pages in landscape: first a map of the lecture's ideas, then one idea a page. The left two thirds of a page hold the content. The right third is a grid of dots for the learner's own hand, and it carries your side notes. Make it when plan.outputs lists `handout`, or when the learner asks for a handout, typeset notes, revision slides, 讲义 or 精排. It is not part of the gate.

The handout is for reading and writing on: the whole lecture by topic, typeset. The review sheet is for recall: a page or two an hour, as handwriting. Pick the one that fits what the learner said, and make both only when both are asked for.

**Language.** Write in the language that the profile's `handout_language` gives: at `auto` the lecture's language for the goal `exam`, because the exam is in it, and else plan.note_language; what the learner asks for goes before both. For any language but English the file begins with `@lang TAG`, such as `@lang es`. The words that the tool adds (Definition, Proof) are in that language for English, Chinese, Spanish, French, German, Portuguese and Italian, and else in English: then say so when you deliver. A character that none of the handout's fonts holds is a warning, and a system font prints it: leave it when the language needs it.

**The map.** A handout needs map.json: when plan.outputs leaves out `map`, write it for the handout all the same ([teaching](teaching.md), Overview map), run `tutor-any-lecture map validate --unit DIR`, and leave out `map mermaid` and `map render`, here and below. The map page prints its labels and verbs as they are. When plan.outputs lists `handout`, decide the handout's language, as above, before map.json is written, and write its labels and verbs in that language. When the learner asks for a handout later, decide its language in the same way; if map.json is in another language, rewrite its labels and verbs first, then run `map validate`, `map mermaid` and `verify` again, and `map render --force` only when the learner has not edited the drawing.

## Order of work

1. The note passes the gate first.
2. Take the content from explanation.md and map.json. Check every formula and number again against the slides, and write terms and symbols as the note does; in a handout that is in another language than the note, use the lecturer's own terms.
3. Sort the content by topic and give each idea a page. Then write handout.md. At the end go through the headings and practice questions of explanation.md: the handout covers each heading and answers each question on its own, or you left it out on purpose. A statement that gets shorter keeps its conditions and doubts (*on average*, *for every ε*, *seems*): read each one beside the sentence of the note it comes from.
4. Run `handout validate` until nothing is left to correct. Then come the [second reading](second-reading.md), which reads handout.md too, and its corrections; only then run `handout render` and look at every page (the last section). The map is drawn after the handout, whose layout may still change map.json.
5. Deliver handout.pdf after the pretest, when the unit has one, because the handout shows the answers. When the note is corrected later, correct handout.md too and render it again. If the learner has the PDF already, ask first: `--force` replaces the one they may have written on, so they keep theirs under another name.

## The pages

- An hour of lecture takes 3 to 5 idea pages, two hours 5 to 9; a lecture of proofs or derivations takes up to 8 an hour, because a proof with its example fills one. The map pages come on top. A handout holds at most 12 pages.
- One page holds one idea with its proof or evidence and its example. Its title says the idea in one line. A title that makes two statements holds two ideas: make two pages.
- The pages follow the topics, not the order of the talk. What the lecturer said about one idea at two places stands on one page, and the source in its title names both, each range with its word `slides`: `(slides 22-26, slides 31-32, 49:07-54:58)`. When the sources of your pages run on without a gap, look again for a finding or a question that two parts of the talk share.
- A page holds about 190 words outside formulas, side notes not counted; two Chinese characters count as one word. `handout validate` warns above 200, and prints the count of every page once no limit is passed.
- When a page is too tall or holds too many words, look first whether it holds two ideas, and split it. Cut words only after that, and read each sentence again that you cut: it must still say who, and under which condition. The type never shrinks to fit. Do not fill a page for its own sake.

## The map page

Write one `@map` section, or one `@map VIEW | TITLE` for each view when map.json has views; TITLE says what that part shows. It holds a grid: a row of the grid is a line of node ids, with `.` for an empty cell.

- The limits are 5 columns, 6 rows and 12 nodes on one map page.
- Put the main line left to right, its first node in the top left corner. At the end of a row it turns down and runs on, in either direction; three columns fit labels of 45 characters, four fit 40. Put each other node next to the one it joins, so that every edge joins neighbours. An edge that would run through a node, or cross another edge, stops the render: the tool never moves a node, and its message names the ids to move.
- Below the grid a node takes at most two detail lines (`ID: TEXT`) and one small figure (`ID: ![](figures/x.svg)`). A detail is a few words or a short formula, without symbols of your own. A label, a verb or a detail takes at most two lines: shorten a longer label or verb in map.json, as under **The map**, in the first section.
- Every node needs a block that carries its `{#id}`, and the map prints the page of that block. One block may carry several ids: `{#one #two}`.
- A pitfall has no block of its own: its id goes on the block or the example that shows the mistake. The id of an experiment that stands in the evidence goes on its claim.
- The id of a theorem, a claim or a finding goes on its `::: theorem` block, that of the lecture's question on its `::: question` block. Above a label the map prints the number of the main line and what the reader finds on that page: Claim 1, Definition, Example of Claim 1; for a method, a pitfall or a question that word. The key node shows its number alone.

## What stands on a page

| Block | What it carries |
|---|---|
| definition | what a term means, in one or two sentences, the term in `*italics*`; often with its formula |
| question | what the lecture asks, and what hangs on it. The answer is a theorem or a claim of its own |
| theorem | a result with all its conditions. Its NAME is the word the lecture uses, with a number: Theorem 2, Lemma 4, Formula 1, Claim 1 |
| proof | why the theorem above it holds: the steps, or only the idea as `::: proof Idea`. No theorem stands without one |
| example | a question, then `---`, then the solution |
| algorithm | a procedure someone carries out, in numbered steps |
| `!! key` | the one sentence to keep from the page, never its title or its claim again |
| `!! note` | a common mistake, or where a statement stops being true |
| `!! exam` | only what the lecturer said about the exam, with its time |
| table | cases, positions or values side by side; every row, read aloud with the column heads, is one true sentence |
| figure | a small drawing that the text speaks of |
| code | a few lines that were run as printed |

Not every page needs every block. A page may hold at most one highlight, on the words that matter most. Every symbol is put into words where it first stands after the map.

## Lectures without formulas

A lecture in history, biology, law or literature uses the same blocks. The word before the bar is yours, so no page says theorem.

- **A definition** carries a term, a structure, a period or a position: what it is and what sets it apart.
- **A claim, a finding or a thesis** stands in `::: theorem Claim 1 | TITLE`. The NAME is the word the lecture uses: Claim, Finding, Law. It keeps the lecturer's caution (*seems*, *if anything*) and says for whom it was shown. The answer that the lecture gives to its own question is such a claim, with its reason below it, never only a key remark. Never put the words theorem or lemma on a claim that the lecture did not prove.
- **What supports it** stands below in `::: proof Evidence` or `::: proof Argument`: the sources, the experiments or the reasons, and how each one leads to the claim. Of a study it says who ran it, where, on whom, what was drawn by lot and for whom, and the number that gives its results a scale, such as the full price, with the names the lecture gives.
- **A case** or a source read closely is an example, and it names the claim it shows: `::: example Claim 1 | TITLE`. Ask a question first, then answer it below `---`. What an experiment found is a claim of its own, and every experiment that shows it stands in its evidence. An experiment is an example only when it illustrates a claim that stands without it.
- **A procedure** that someone carries out, for example a lab protocol, is an algorithm. **A process or a period** goes into a table, one row for each stage, because the algorithm block prints the word Algorithm.
- **Two positions** side by side go into a table too: what each says, and what each rests on. The page with the evidence says what it did to each of them.

## Examples, derivations and answers

- Every example names the principle it uses: `::: example PRINCIPLE | TITLE`. PRINCIPLE is the name of a theorem or a claim, or a defined term. The solution shows where the principle is used.
- The question holds every number that its answer needs, and says what to find. No answer stands without the step that gives it. A figure or a table beside the question shows what is given, never the result; `{right}` sets it there also when it is written below `---`.
- Give the pen something to do: on a page with numbers or steps, one side note asks for something that is printed nowhere on it (`> Try it: …`). The last remark or remarks of the handout (`!! note Answer: …`) give the answers, each with a link to its page.
- Every step of a derivation gives its reason above the relation sign: `\why{reason}{=}`. A reason is one to four words, or, in a `$$...$$` line, a short formula between dollar signs. A longer one, or one with a stacked fraction, goes into the sentence before.

## Side notes and corrections

**Side notes** (`> `) are for understanding: what a statement means, why a condition is there, a check, a contrast, or the lecturer's own words with their time. They repeat nothing from the block, and each is understood with its block alone: a quotation comes with what it answers. A term, a position or an objection that the lecture explains goes into a block. What is yours and not the lecture's, such as a formula, a made-up number or your reading of a chart, ends with `(tutor)`, in Chinese `（助教）`, as in the note. A note is at most 34 words long. A block takes at most three, many need none, and together they are never taller than the block. The rest of the column stays free for the learner's hand.

**Corrections** are made in the open. The slips are those of the lecturer and the slides. The note lists them in its errata section, and puts one that changes a conclusion in a CAUTION box at its place: look in both. Words that the transcript only misheard are not slips. Correct here a slip that changes what the learner would write down, and leave out one that the lecturer put right at once. A slip that you find while you check the numbers goes into the note first, where [writing](writing.md), Not covered and errata, puts it; then run `verify` again.
- Write `~~wrong~~{{right}}` in text, `\fix{wrong}{right}` in a formula, and a `>>` note that says where the slip stands, such as `>> 8:12 162.98 is a slip: 162.89`.
- Use these marks for nothing else. In the theme `ink` red appears only there. In `pens` it is also the colour of theorems and algorithms, and the handwriting marks a correction.

**Sources and quotations.** The page title carries the page's source. In the body a time stands only after a quotation, in an exam remark and in a `>>` note. A quotation is the lecture's own words, checked as in the note ([writing](writing.md), Quotations: few and whole). In a unit made from slides alone every source is a slide.

## Figures and numbers

- A figure stays in only when the text needs it. It is a small SVG file in the unit's `figures/`. Its `<svg>` has a width and a height in mm and a viewBox. Draw plain shapes and text. Scripts, `<style>`, `<image>` and links out of the file are refused. `class="fm"` on a `<text>` or `<tspan>` sets a letter as a formula does, such as `σ`, and `class="fn"` a number or a sign, such as `≤`. A fraction is written `1/2`: the English fonts have no `½`. A figure of the note is drawn again for the handout: the note wants plain colour values, the handout its variables and larger letters.
- Use the page's colours, so that one file fits both themes and the dark key node of the map: `var(--ink)`, `var(--mute)` for labels and axes, and `var(--fig-a)`, `var(--fig-b)`, `var(--fig-c)` for the curves. Tell the curves apart by their stroke too, such as solid and dashed.
- At the right of a block a figure leaves at least 70 mm for the text, so keep it under 90 mm wide.
- Every computed number and every plotted point comes from code that ran. Printed code was run as printed.

## Markup

Every line stands for itself: one paragraph, one heading, one table row or one remark; do not break a paragraph over two lines. Before the first page:
- `@lang zh`: the language of the handout; without it, English. `@label TEXT`: small words above the title, such as `@label Lecture 6`.
- `# TITLE (SOURCE)`: the title of the handout, once, such as `# Resistance in bacteria (slides 1-9, 00:00-19:40)`.
- `@map [VIEW] [| TITLE]`: the map section: the rows of the grid, then `ID: TEXT` and `ID: ![](figures/x.svg)`. Without a TITLE the page has the title of the handout.

On the pages:
- `## PAGE TITLE (SOURCE)`: a new page. Its source is a citation as in the note: slides, times or both.
- `::: definition TITLE {#id}`: opens a block; a line `:::` closes it. `{#id}` is left out when no map node or link needs it.
- `::: question TITLE {#id}`: what the lecture asks. It takes no `---`.
- `::: theorem NAME | TITLE {#id}`: a theorem, or a claim.
- `::: example PRINCIPLE | TITLE {#id}`: an example. A line `---` in it starts the solution, once.
- `::: algorithm TITLE {#id}`: steps as `1. TEXT`, two spaces deeper for a step inside a step. The tool counts them all in one row of numbers, the steps inside a step too: look at the page before you write "step 3".
- `::: proof` or `::: proof LABEL`: a proof, or with a word of its own such as Idea or Evidence. It takes no id.
- `$$...$$`: a formula on a line of its own, inside a block.
- `> side note`, and `>> red pen note` for a correction: after the `:::` of the block it belongs to, or after a remark, table, figure or code.
- `!! key TEXT`, `!! note TEXT`, `!! exam TEXT`: a remark, one line outside a block.
- `| a | b |`: a table row. The second line sets the columns: `|:--|:-:|--:|` is left, centred, right. A cell does not wrap: the cells of a row together hold about 90 characters.
- `![caption](figures/x.svg)`: a figure.
- A code block opens with three backticks and the language, and closes with three backticks on a line of their own.
- `{right}` sets one table, figure or code block at the right of its block: on the line below the table, at the end of the figure's line, or after the language of the code.

Inside a line:
- `$...$`: a formula, with no space just inside the signs. Write Greek letters, and signs such as ≤, as formulas, and a percent sign in a formula as `\%`.
- `\why{reason}{=}`: in a formula, a relation sign with its reason above it.
- `\fix{wrong}{right}` in a formula, `~~wrong~~{{right}}` in text: a corrected slip. Each part is one word or one number, and in a formula also one symbol, such as `\fix{\sigma}{\mu}` or `\fix{x_1}{x_2}`.
- `*term*`: italics, for the term being defined. `**strong**`: bold. `==highlight==`: the marker, once a page. `\$`: a dollar sign, also of a price: `\$5`.
- `(slide 8)`, `(slides 3-9)`, `(06:12)`, `(slide 8, 06:12-07:30)`: citations. `[text](#id)`: the text with the page of the block that carries the id.

Refused: `===` and `[[...]]`, which belong to the review sheet, and text outside a block. Any other mark is printed as typed: `- ` for a list, backticks inside a line, `<br>`, a TeX command or `\%` outside `$...$`.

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

## Resistance comes by chance, not from the virus (slides 3-6, 04:20-15:10)

::: definition Resistant mutant {#resistance}
A cell with a changed gene: the virus that kills its neighbours leaves it alive. Its offspring are *resistant*.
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

::: example Claim 1 | The fluctuation test {#fluct}
Five cultures grown apart give 0, 1, 0, 3 and 107 survivors. Which idea do they fit?
| Idea | What the counts should do |
|:--|:--|
| the virus causes the change | vary little: variance close to the mean |
| chance causes it during growth | vary wildly: variance far above the mean |
---
The mean is 22.2, the variance 2249: about a hundred times more. They fit the second idea.
:::
> All counts here are made up. In the fifth culture the change came early (tutor).
> Try it: which idea would 17, 28, 20, 26 and 20 survivors fit?

!! note A common mistake: *the bacteria got used to it*. No cell changed; the others died.
!! note Answer: [the other five](#fluct) fit the first idea: mean 22.2, variance 21.2.
~~~

Its map.json has four nodes. The pitfall `adapt` has its id on the claim, which says what is wrong with it:

```json
{"nodes": [{"id": "resistance", "type": "definition", "order": 1, "label": "Resistant mutant"},
           {"id": "before", "type": "theorem", "order": 2, "key": true, "label": "Mutants come first"},
           {"id": "fluct", "type": "example", "label": "The fluctuation test"}, {"id": "adapt", "type": "pitfall", "label": "Getting used to it"}],
 "edges": [{"from": "resistance", "to": "before", "verb": "is explained by"},
           {"from": "before", "to": "fluct", "verb": "is shown by"}, {"from": "before", "to": "adapt", "verb": "rules out"}]}
```

A whole handout with formulas and figures is in the unit that `tutor-any-lecture selftest --keep DIR` leaves (with `--sample zh`, a Chinese one).

## Render and look

1. Run `tutor-any-lecture handout validate --unit DIR`. A FAIL names what to change, with its line. A WARN does not stop the render: too many words, highlights or pages, a claim without its proof or evidence, an example without its solution, a correction without its red note, a mark that is printed as typed. Correct these all the same before you render.
2. Run `tutor-any-lecture handout render --unit DIR`. The theme is the profile's `handout_theme`; `--theme ink|pens` chooses another for one render, as in `tutor-any-lecture handout render --unit DIR --theme pens`. It prints one JSON object with `path`, `pages`, `theme` and `warnings`, their number; the warnings themselves are on stderr.
   - On exit 1, stderr names the line to change, or says what went wrong in the browser. A page that is too tall, or a map edge that crosses a node, shows only here, and it can differ between the themes.
   - On exit 3, handout.pdf exists already, or there is no browser (Chrome, Chromium or Edge), or the fonts are neither on this computer nor reachable over the network. Tell the learner what is missing. The fonts are fetched once. `--force` replaces an existing PDF: never use it once the learner has written on the PDF.
3. Turn every page of the PDF into a picture with whatever tool there is, and look at it. If you cannot view images, ask the learner to look. Check that:
   - the map reads from its first node, says the lecture's question and its answer, and no word sits on a line;
   - the title of every page says its idea, nothing is cut off, and no page is nearly empty;
   - every formula is set and its reasons can be read, and a figure says what the text says;
   - the red handwriting stands only at corrections, and room is left for the learner's hand.
4. Correct handout.md and render again, now with `--force`, until nothing is left to correct. The text checks do not replace the look.
