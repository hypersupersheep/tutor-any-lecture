# Writing contract for explanation.md, the learner's note

`tutor-any-lecture verify --unit DIR` checks what can be counted; [gate](gate.md) says how it counts.

## Whom you write for

Write for a reader who was not at the lecture and has only the note: enough to follow every step and to explain the main result to a friend.

- **Keep the lecture's topics and their order.** Inside a topic, use the order that is easiest to understand.
- **Write about the idea, not about the lecturer.** "The lecturer says" stands only where it matters whose view it is. The lecturer and the institution are named once, in How to read this note, when the source gives them; no student is named.
- **Give room to what is hard, not to what took long.** An aside that carries no argument gets half a sentence or none; what the lecturer calls important is never an aside. An example that shows the central idea from another side is told in full.
- **Write every step as a full sentence.**
- **Show it before you discuss it.** A scene, an experiment, a picture or a text is described first: who or what is there, what happens, what one sees.
- **Explain what the lecture takes for granted**: an idea from an earlier session, a technical word, a sign such as `∪` or `∑`. The profile's `level` says how much more background to give ([profile](profile.md)).
- **When the learner has to speak or write about the lecture**, one NOTE names the claim most open to dispute and what speaks against it.

## The shape of the note

Copy this skeleton; keep its `tal:` comments exactly, each on a line of its own.

```markdown
# <Unit title>

**In short.** <Two to four sentences: the question the lecture asks, what it finds, what follows> (slide 24, 1:10–2:05, 54:28–54:54).

How to read this note: <the text below>

- [<Topic 1>](#<slug>)
- [<Topic 2>](#<slug>)
- [Pretest](#pretest)
- [Not covered and errata](#not-covered-and-errata)

## <Topic 1>

<paragraphs and pictures>

<!-- tal:check -->
1. <practice prompt, word for word from items.json>
   <details><summary>Answer</summary>

   <cited answer>

   </details>
<!-- /tal:check -->

## <Topic 2>
...

## Pretest

<!-- tal:pretest -->
1. <pre-variant prompt, word for word from items.json, its answer in the same form>
<!-- /tal:pretest -->

## Not covered and errata

<!-- tal:not-covered -->
- slide 9: <why the lecture did not cover it>
- 8:20–10:21: <what was said, and why the note leaves it out>
<!-- /tal:not-covered -->

<!-- tal:errata -->
<details><summary>Transcript and slide errata</summary>

| Place | As given | Should be |
|---|---|---|
| 5:22 | hard immunity | herd immunity |
| slide 15 | 2^26 = 67,108,865 | 67,108,864 |

</details>
<!-- /tal:errata -->
```

- **In short** has the numbers that matter, words a newcomer knows and no formulas. Cite the places of the question and of the finding. Write no other summary.
- **How to read this note** is the text below. Its first sentence goes when the source names neither title nor lecturer. Without slides the brackets give the time in the recording; on slides alone the number of the slide, and `(tutor)` marks what is not on the slides (`课件上没有`); on a handout with several slides on a page, the number is the page's.
- **Contents**: one item for each H2, `[text](#slug)` for [markdown](output-targets/markdown.md), `[[#Heading]]` for [obsidian](output-targets/obsidian.md).
- **Topics**: one H2 where the lecturer changes the topic, usually one for every five to nine minutes (fewer at `quick`). Look for the lecturer's transitions and the slides' sections; sources/chapters.json is only a hint. A topic shorter than 90 words (150 CJK characters) joins its neighbour.
- **Headings** are short and in sentence case, without `1.` or `1.2` in front and without `[ ] | #`. In Chinese, Japanese and Korean join their parts with that language's punctuation, not with spaces.
- **H3** is only for `Derivation: …`, `Worked example: …` and `Class discussion: …`, at the end of a section, before its questions. In the middle of a section such a part has no heading. There is no H4.
- **After the topics** stand, in this order and only when there is something to put in them: about the course (the exam, the readings, what comes next, gathered from the whole session); exercises; a formula table; the pretest; not covered and errata.

```markdown
How to read this note: it follows <title of the lecture, lecturer, institution>. The brackets at the end of a paragraph say where it stands in the lecture: the number of the slide and the time in the recording. What ends with (tutor) is not from the lecture, and neither are the questions.

阅读说明：这份笔记讲的是<讲座的题目、讲者、学校>。段末括号里是这一段在课上的出处：slide 后面是课件页码，其余是录像时间。以（助教）结尾的内容课上没有讲，题目也是助教出的。
```

## How a section explains

1. **Open with its question**, as the reader would ask it after the section before (`Why does a net protect people who do not own one?`), never the heading with a question mark. One sentence of the section answers it.
2. **Where a topic weighs reasons, give the main one first and say so.** Then the others, each with how it works and what follows. Where the lecture leaves the matter open, set the positions side by side and choose none.
3. **A case before the rule, numbers before symbols.** Take the lecture's example with its numbers and work it through; only then write the general statement or the formula. If it has none and the rule is a calculation, take small round numbers and say that they are invented. A theorem, a mechanism or a thesis gets a concrete instance, never made-up data. One example keeps one set of numbers, and neither a letter nor an invented number comes back in another role. The lecture's main result stands in the text once, with its numbers and the calculation that leads to it.
4. **Close what you open.** A question you raise or an idea you announce for later is taken up again, or said to be open. A turn that the lecturer announces (`I will break this rule in a minute`) is taken up where it comes true. When a result arrives, say what it means for each idea that predicted something: confirmed, contradicted, undecided.
5. **Compare in full.** Name both sides, the size of the difference, and what each percentage is a share of. For a study say how the groups came about, how many were in them, and why the comparison tests the idea, or that the lecture does not say. "Not significant" is not "no effect": say what the data allow.
6. **Say how firm a statement is**: assumed, proved, measured, only stated, or just an example. A condition stays with its statement (*at least two*, *on average*, *for every ε*), the lecturer's own doubt with its figure.
7. **Meet a doubt where it arises**, in one sentence: two numbers for the same thing, two terms with nearly the same name, one word or letter with two meanings, a case on the border of a definition, a second calculation or a rule known from school that seems to disagree.
8. **Explain a term where it first stands**, before the first sentence that needs it, at `quick` too.

A paragraph completes one step of the reasoning, usually in 40 to 150 words (60 to 250 CJK characters) and never in more than 180 (300). A section has one to six. Lists are for parallel items only, on at most a tenth of the lines: reasons and causes go into sentences. A table of data keeps the rows and columns that the text uses, with their units. Bold marks a term where it is explained and at most one conclusion in a section, at most 15 times in the note. With more terms, bold those that plan.concepts names and set the others in italics.

A paragraph written this way, for a made-up lecture on interest:

```markdown
Why does an account that pays 10% on its balance grow by more than the same £10 every year? Put in £100. After one year it holds £110. The second year pays 10% on all of that, so it holds £121: the extra pound is interest on last year's interest. Every year multiplies the balance by 1.10, so after $n$ years it is $100\times1.10^n$. In general, a deposit $P$ at the yearly rate $r$ becomes $P(1+r)^n$ (slide 15, 44:38–45:19). After 30 years that is £1,745, against £400 if only the deposit earned interest (tutor).
```

## Citations: one for a paragraph

- **A paragraph ends with one citation**, which covers everything in it that comes from the lecture, `(slides 17–18, 30:42–33:09)`, or with the mark `(tutor)` when it is yours. Both stand before the full stop. Keep the span short, two minutes as a rule and five at most; name each place when the paragraph gathers several.
- **A second citation** stands only after a quotation, and after a number or a claim from another place than the rest. It is exact: where the words begin. A quotation ends its sentence; when it also ends the paragraph, the paragraph's citation is enough.
- **A paragraph runs on over what it introduces**: a display formula, a blockquote, a list, a table, code. One citation, before it or after it, covers all. When a remark of your own follows, put the citation below the block, so that `(tutor)` covers the remark alone.
- **Cite the slide for what it shows, the time for what was said**, both when both apply. Take definitions, theorems, names, numbers and formulas from the slides or the board, not from the transcript. With neither, compare every place where the thing is said; what stays doubtful goes into a CAUTION box.

**Forms.** `(slide 14)`, `(slides 14–16)`, `(13:42)`, `(13:42–14:05)`, `(slide 15, 13:42)`, past an hour `(1:02:03)`, an estimated time `(~13:40)`; the same in every language, in half-width parentheses. Nothing else stands inside, and no line break. The number is the one printed on the slide, `label` in pages.json, or the page's `n` where `label` is null. On a handout with several slides on a page it is the page's, never the footer of one slide on it: name the page once in a section, and then cite the time alone.

**Links.** Write plain times, then always run `tutor-any-lecture cite link --unit DIR`, again after every edit ([gate](gate.md), Time links).

## Your own words

Use the lecturer's own reason and image first. Add yours only where the reader would still stop: a skipped step, background, a contrast, an example. Add no date, number, name, study or session number from memory. One exception: where the lecture states a plain fact that is wrong or disputed, a CAUTION box says what the lecture says, what is generally held, and that this is general knowledge, with `(tutor)`.

- **In the text**: one or two sentences after the paragraph's citation, or a paragraph of their own. Either ends with `(tutor)`. What the argument needs stands here, also a case of your own before the lecture's rule.
- **In a box**, `> [!NOTE]`: what the argument can do without, in at most 90 words (150 CJK characters). It ends with what the reader can take from it.
- **The mark is needed** for whatever the lecture does not state, and only for that: a number you worked out, a reason, background, a limit of the evidence, a conclusion, a summary that joins what the lecture leaves apart. An opening question, a sentence that only leads to the next thought, the meaning of a word or a sign, arithmetic that leads to a number the lecture gives, and the lecture's content in other words need none.
- **Never give the lecturer what they did not say.** When they name one side of a contrast, the other side is yours. When a shortcut of theirs would lead to a wrong conclusion or calculation, give their claim first, and the exact statement in a NOTE after it.

## Quotations: few and whole

Quote where the wording is worth keeping: a definition, a result, a sentence to remember. Quote a whole clause or sentence, at most one in a paragraph and at most a quarter of the note in all. `quote_density` in plan.json moves this: `light` quotes definitions and results only, up to a tenth; `dense` also the lecturer's key explanations, up to three in a paragraph and 40 percent.

- **Quotation marks mean a quotation.** What stands in them, of any kind, is a speaker's or the slide's own words, with a citation beside it ([gate](gate.md), Quotations). Put none round a title, a term, a paraphrase or a stressed phrase; write a title in italics.
- **Word for word, in the lecture's language**, copied from the transcript or from pages.json, an equation with its `$` signs. `…` marks a cut, also of a filler word. `[ ]` marks an insertion: a name for a pronoun, the slide's word for one the transcript misheard, a changed letter (`[the rate]`, `[T]he`).
- **In a blockquote** stands a definition or theorem in words, of a sentence or more, and a passage that the lecture interprets, with the citation on the last line. A definition that is a formula stands as display math.
- **Give a quotation, and a point in your own words, to whoever made it**: `a student objects that …`, or the author of a text read aloud. `Class discussion: …` holds the question, each position with its reason, and what stayed open.

## Pictures

Show a chart, a diagram, a map, a photograph or a board drawing at the sentence that sends the reader to something in it: a shape, a position, a trend. Leave out decoration, a chart whose whole message is two numbers, a third example of one thing. Take no picture from the web.

- **Cut it from its page**: `tutor-any-lecture slides figure --unit DIR --page N [--box LEFT,TOP,RIGHT,BOTTOM] --name NAME`. N is the page's `n`, not the number on the slide. The box is in percent of the page and need not be exact; leave out the slide's title. Paste the printed `markdown` on a line of its own.
- **Draw your own** when the cut is blurred or narrower than 500 pixels or carries labels the text does not use, when the lecturer completes the slide while talking, and when the text describes a curve in words or the slide proves its point with a table of numbers. Write an SVG file in `figures/` with a white background, `sans-serif` labels in the note's language and plain colour values (`#1f77b4`), never `var(--…)`. Compute every point you plot. Tell marks apart by shape or label, not by colour alone.
- **Look at every picture** you cut or drew: every label can be read, nothing is covered.
- **Teach the reader to read it**: what the axes or parts are, what each kind of mark stands for, where to look, what to conclude. Report a zigzag, not only the two ends of a line. A value read off a chart is "about 40".
- **In the brackets** describe it in one sentence with the main numbers or the main contrast. **Below it**, after an empty line, put the caption: one line in italics that says what to see and ends with a citation or `(tutor)`. No asterisk stands inside it; a title stands there plain. For a redrawn figure it says so and names all that you added or left out, and what the lecture's own leaves blank: `redrawn, with the products added (slide 16, 24:10)`.
- **Without slides**, key frames show the board and the screen: cite what stands there by its time, and list none as not covered. Photos of a board are pages. Where there is no picture, or you cannot see it, draw only what the words fix, with `(tutor)`. Never describe what you have not seen: list it as not covered.

~~~markdown
![Line chart: take-up falls from 90% at a price of 0 to 20% at the highest price](figures/take-up.png)

*Take-up falls most between free and the first small price (slide 17, 24:10).*
~~~

## Derivations, formulas, code, exercises

**A derivation or proof** opens with its idea in one sentence and names the rule or hypothesis that each step uses. After at most 15 steps a sentence says what has been shown. A step the lecturer skipped uses the lecturer's method and stands in a paragraph of its own, as yours. End with one question about a step whose reason the lecturer gave, `*Why <the step>?*` on a line of its own, its cited answer in `<details>` below; without such a step, ask none.

**Formulas.** Write math as `$…$` and `$$…$$` only, never `\(…\)` or `\[…\]`. Number a formula that the text comes back to, `\tag{2}` inside its `$$…$$`, and write `equation (2)` only where that tag exists. Write a currency sign as `\$`. Keep the lecturer's notation.

**Code** stands in a fence with the language's name, in the lecture's last version, cut to the lines the text speaks about and the loop or function round them. Show a failed version first when the lecture learns from it, and the version that runs when slide and program file differ. Say what a name means that the excerpt uses and does not define. A cut is a comment line, `# …`; a line you add or change ends with `# (tutor)`. Follow one call or one pass of a loop with concrete values; explain syntax only where it is the topic. Run the code for its output, or show only what the slides or the recording show.

**Exercises**, only when the source has them; a question that the lecturer sets for the next class is one, and its answer is folded and marked `(tutor)`. For each: which formula or idea applies, what to watch for, and in `<details>` the answer, its numbers computed with code. When the wording allows two readings, give both answers and say which one the slides' closest example supports.

**A formula table**, only from five formulas on: number, formula, the condition under which it holds, where it is used.

## Questions in the note

Print about one question for every eight minutes of lecture, two at least and ten at most, the pretest and the questions of derivations not counted. They stand in `tal:check` sections at the end of the topics whose idea carries the argument, one section in a topic, with one or two questions. With more candidates than places, take first one for each tracked concept, then one faded example, then the rest.

- Ask where a reader is likely to nod without having understood. No question repeats the paragraph above it, and no two are solved by the same steps with other numbers. Where the lecture argues with charts or intervals, one question has the reader read one, the way the lecture reads them.
- After a worked example ask a faded example: a parallel case with new numbers, the first steps done, at least two left.
- Solve each question from its own text before you write its answer, and hold the answer against the whole section, its boxes included. When a careful reader could defend another answer, change the question. A parallel case keeps what the conclusion rests on, such as the random draw.
- The section teaches all that its questions need, and on the lecture's example all that the pretest's question on its concept needs, without that question's numbers; also the negation of a definition when a question turns it round. A question may use the picture or the numbers of its section, and then names them. The answer shows its calculation.
- The answer under a pretest question has at most two sentences: the result, the idea it rests on, its citation, no worked steps.
- The body, its opening questions included, never repeats the wording of a question.
- Keep the empty lines inside `<details>`: without them no formula shows in the answer.

## Boxes

Use four types of box and no other: `> [!NOTE]` for what is yours, `> [!IMPORTANT]` for a key result, `> [!WARNING]` for a common mistake, `> [!CAUTION]` for a doubt about the source. End every box with a citation or with `(tutor)`, a NOTE always with the mark. Put a box right after what it speaks about, before anything that builds on it, at most two in a section.

## Not covered and errata

While you read, write down every slip of the lecturer and the slides with its place, and search the whole transcript for each wrong wording: a slip often comes twice. Each one goes into the errata or a CAUTION box; the note neither passes it on nor mends it in silence, and no sentence contradicts the errata.

- `tal:not-covered` names every slide, key frames aside, that no citation reaches, as `slide N` or `slides N–M`, and every stretch of 45 seconds or longer that none reaches, as `8:20–10:21`; In short does not count. Give each a short reason. At the goals `exam` and `quick` one line may stand for a longer part left out on purpose. A student's question that adds content or tests the evidence gets a sentence in the note instead. Name also what the note leaves out inside a cited stretch: an argument, an example, a question that a listener would look for. At `quick` the readings and what comes next may stand there too.
- `tal:errata` lists these slips, and of the words that the transcript misheard those that would mislead: a wrong number, a wrong name, a word that turns the meaning. `Place` is the start of the transcript line that holds the words, or the slide's number. `As given` holds the words copied, not described. A slip on the board of a recording has the place `board 12:40`, and `As given` then holds what the board shows. `Should be` says whose slip it was only when that is certain. sources/suspects.json holds leads, not findings ([teaching](teaching.md), Suspects). A slip that changes a conclusion gets a CAUTION box at its place instead. The summary line is `Transcript errata` without slides and `Slide errata` on slides alone (`转写稿勘误`, `课件勘误`). Without slips, leave the part out.

## Slides alone

Cite the page in every paragraph that is not yours, and name the slide's title once in a section. A blank that the class fills in is worked out in the text and marked `(tutor)`, and so is each assumption that a slide needs and does not state. A step whose reason is not printed gets no why question. Never say what was or was not said in class. Type style is not notation: a bold P may be a plain P, everywhere alike.

As a guide, not a check: 60 to 170 words (100 to 300 CJK characters) for each slide that carries content, and one question for each topic that carries the argument (two to ten in all).

## Language and terms

- The note is in `plan.note_language`. `terms` in the profile says how a technical term appears: `bilingual`, in the note's language with the lecturer's word in parentheses at the first use (`二元关系 (binary relation)`); `note`, in the note's language only; `original`, the lecturer's word only. Use one spelling of each term across the note, items.json, cards.json and map.json.
- Write no greeting, no announcement of what comes next, no stock phrases (the gate has a list).
- Use these strings as they stand. In another language translate them, but keep `(tutor)`.

| English | Chinese |
|---|---|
| `**In short.**`, `How to read this note:` | `**本讲概要。**`, `阅读说明：` |
| `Derivation:`, `Worked example:`, `Class discussion:` | `推导：`, `例题：`, `课堂讨论：` |
| `*Why <the step>?*`, `equation (2)`, `redrawn` | `*为什么<那一步>？*`, `公式 (2)`, `重画` |
| `## About the course`, `## Exercises`, `## Formula table` | `## 课程与考试`, `## 习题`, `## 公式表` |
| `## Pretest`, `## Not covered and errata` | `## 课前测`, `## 未讲到的内容和勘误` |
| `Answer`, `Transcript and slide errata` | `答案`, `转写稿和课件勘误` |
| `Place`, `As given`, `Should be` | `位置`, `原文`, `应为` |
| `(tutor)` | `（助教）` |

## Length

Words or CJK characters of prose for each minute of the lecture; code, formulas, citations, pictures, contents, the how-to-read text and marker sections count nothing:

| | deep | exam | quick |
|---|---|---|---|
| words | 26–53 | 18–42 | 8–20 |
| CJK characters | 44–89 | 30–70 | 13–33 |

Slides alone have no window. Above the top, leave out whole points, the least important first, and list them as not covered. Never shorten by dropping a condition, a doubt, a definition or the step between two others. Below the bottom, look for what was skipped. Never add a sentence or a quotation to reach a number.

`exam` gives its words to what will be examined, `quick` to the main line: four to six topics an hour, one example to a topic, three questions at most.

## Order of work

1. Read everything first: the transcript, every page, every picture. Note in a scratch file the lecture's question and its answer, the topics with their spans, the pictures to show, the slips, the turns the lecturer announces, and the few sentences worth quoting, copied with their times. At `quick` plan.json can take its place.
2. Write items.json, assign it, then the note ([teaching](teaching.md), Order of work).
3. Hold the note against the source yourself, sentence by sentence, by the points of the reader's text in [second-reading](second-reading.md). What does not hold is corrected, moved behind `(tutor)`, or deleted.
4. Run `cite link`, then the gate.
5. Last, the second reading.

Run `tutor-any-lecture selftest --keep DIR` for a complete example, in Chinese with `--sample zh`.
