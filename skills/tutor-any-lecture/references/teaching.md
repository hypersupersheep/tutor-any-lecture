# Teaching data: plan, items, cards, map

You write four JSON files by hand, and this page holds the rules for each: plan.json, items.json, cards.json and map.json. Its last section is on the suspects, words of the transcript that look like a misheard slide term. How to ask, grade and log the items stands in [quizzing](quizzing.md). The command checks the files, assigns variants, picks the items to ask, logs answers and renders the rest. Every file below lives in the unit folder `<workspace>/courses/<course>/<unit>/`.

A command that reads plan.json, items.json, assignment.json, cards.json or map.json and finds it malformed exits 1 with one line on stderr that starts with the file's name. Fix the named file, then rerun the command.

## plan.json

One JSON object holding the twelve keys `course`, `unit`, `goal`, `content_type`, `note_language`, `lecture_language`, `duration_s`, `outputs`, `sections`, `concepts`, `tracked`, `output_target`, and optionally `quote_density`. A missing plan.json is a `FileNotFoundError`: exit 1, one stderr line that starts with `plan.json:`. Every command that reads plan.json rejects an existing one (a `PlanError`: exit 1, one stderr line that starts with `plan.json:`) when, and only when:
- its bytes are not UTF-8 or not valid JSON (a leading byte-order mark is accepted), or its top level is not an object;
- one of the twelve keys is missing (extra keys are ignored);
- `course` or `unit` cannot be a folder name (the rule below);
- `note_language` or `lecture_language` is not a string, is "auto" in any letter case, or is not two or three lowercase letters;
- `goal` is not deep, exam or quick; `output_target` is not markdown or obsidian; `quote_density`, when present, is not light, standard or dense;
- `duration_s` is neither a number nor null (true and false are not numbers);
- `outputs` is not a list of strings, or does not hold explanation;
- `concepts` is not a list, or one of its entries is not an object with a string `id`;
- `tracked` is not a list, names an id that no concept has, names one twice, or does not hold exactly `min(5, len(concepts))` ids.

Nothing else is checked. `content_type`, `sections`, each concept's `name`, `type` and `citations`, and the other members of `outputs` are yours to get right, as the list further below says.

**Course and unit names.** Each is a non-empty string with no leading or trailing whitespace, none of `/ \ : * ? " < > |`, no control character, not `.` or `..`, no trailing dot, and not a Windows device name (CON, PRN, AUX, NUL, COM1 to COM9, LPT1 to LPT9, in any letter case, also before an extension, as in `con.txt`). `progress due` and `progress render` apply the same rule to their `--course`. Write `CS 101 - Intro`, not `CS 101: Intro`.

The log, the reviews and the Anki cards go by the `course` and `unit` in plan.json. When the learner wants a unit or a course renamed, rename the folder only and leave plan.json as it is; the plan.json of a later unit takes the course's old name too. The reviews and the progress page still find the unit; they and the Anki deck go on showing the old name, so say so. With a new name in plan.json the reviews under the old one stay due, and an import adds every card a second time.

- `goal`: deep, exam or quick. `output_target`: markdown or obsidian (a notion or github profile is written as markdown).
- `quote_density`: light, standard or dense, from the profile; left out, it is standard. It says how much the note may quote (see [writing](writing.md), Quotations: few and whole); the limits are in [gate](gate.md).
- `content_type`: formula, code, concept or mixed; it steers the item kinds below.
- `note_language`, `lecture_language`: lowercase primary subtags such as "en", "zh", "ja"; never "auto".
- `duration_s`: the lecture length in seconds, a number, or null when unknown.
- `outputs`: a list of strings from explanation, pretest, quiz, cards, map, review_sheet, handout. It always holds explanation: the gate reads explanation.md, so `profile set outputs`, the profile loader and every command that reads plan.json reject a list without it.
- `concepts`: a list of `{"id", "name", "type", "citations"}`. `type` is one of `definition`, `theorem`, `method`, `example`, `pitfall` (the map node types without `question`: a concept is an answer, never a question; a finding is a `theorem`); `citations` are plain strings such as `"(slide 1)"` or `"(13:42)"`. Give every concept its own id, in the map's id style (letters, digits and underscores, starting with a letter), so a concept can also be a map node.
- `tracked`: `min(5, len(concepts))` distinct concept ids.
- `sections`: a list of objects, one per planned H2 section of the note: `{"title": "…", "concepts": [ids], "citations": ["(slide 1)", …]}`. List a concept in a section only when that section teaches it: the pretest sends the learner there, by this title, so it is the H2 as the note prints it.

```json
{
  "course": "Intro Statistics",
  "unit": "Week 04 - Estimators",
  "goal": "deep",
  "content_type": "formula",
  "note_language": "en",
  "lecture_language": "en",
  "duration_s": 2950.0,
  "outputs": ["explanation", "pretest", "quiz", "cards", "map"],
  "sections": [
    {"title": "Why estimators can be biased", "concepts": ["bias"], "citations": ["(slides 2–4)", "(1:10–6:40)"]}
  ],
  "concepts": [
    {"id": "bias", "name": "Bias of an estimator", "type": "definition", "citations": ["(slide 3)", "(4:12)"]}
  ],
  "tracked": ["bias"],
  "output_target": "markdown"
}
```

## items.json

One JSON object with exactly two keys:
- `"tracked"`: an object keyed by concept id, whose value is an object keyed by variant letter (`"A"`, `"B"`, `"C"`, optionally `"D"`, `"E"`);
- `"practice"`: a list.

Every item, tracked or practice, is an object with exactly the nine keys `id`, `concept`, `kind`, `prompt`, `answer`, `rubric`, `citation`, `difficulty`, `variant`. `id`, `concept`, `prompt`, `answer`, `rubric` and `citation` are strings; `difficulty` is a small integer (1 easy to 3 hard). A tracked item's `variant` equals its letter key and its `concept` equals its concept key; a practice item has `"variant": null`. Ids are unique across the whole file. `kind` is one of `recall`, `apply`, `transfer`, `predict_output`, `complete_code`, `which_method`, `contrast`. `citation` is a plain citation string.

Label each item by what it really asks. An item that asks the learner to state a definition or a formula, or to repeat the lecture's own worked example, is `recall`; an `apply` item gives new numbers or a new case.

- **The prompt** asks for all that the full score needs, at the level where it is needed (the genes, not only the traits), says whether equality counts, and uses no term that the note has not explained. It gives nothing away: not that something is wrong (`What is wrong with …`), nor how large the result is or in which direction it surprises.
- **The rubric** says what a full answer must contain and what earns half. It has a line for each answer that a learner is likely to give, among them the usual mistake and a right answer by another way. When it asks for a reason, it says which reasons count, and whether naming the flaw of the wrong way is enough. The variants of one concept share one rubric: write it once for A and, for B, C, D and E, change only the specifics (the numbers, the case, which side comes out ahead).
- **The answer** of every A, B and C can become the one that the note's pretest section prints, so each is written for it, in at most two sentences: the result and the idea it rests on. It shows no worked steps (no `=`, no intermediate result), so that no other variant can be answered by copying it. The calculation goes into the rubric, and the worked steps into the section's prose, on the lecturer's own example (see [writing](writing.md), Questions in the note).
- **The citation** covers each reason in the text. What is yours in an answer ends with `(tutor)`; an item that is wholly yours has `(tutor)` as its citation.
- **One sitting.** The questions of a phase are asked one after the other with the verdicts between them, so no two tracked concepts use the same case. Read each prompt beside every other answer, the exercises and the handout's `Try it` notes: none gives another away. Take no puzzle that is printed everywhere with its solution: the learner may know it.

`tracked` holds the plan's tracked concepts only, each with A, B and C, so the bank is at least 3 × the tracked count plus the practice items. A short synthetic example (variants B and C of `bias` have the same shape as A, with their own ids and prompts, `"variant": "B"` and `"variant": "C"`):

```json
{
  "tracked": {
    "bias": {
      "A": {"id": "bias-A", "concept": "bias", "kind": "apply",
            "prompt": "An estimator averages to 2θ over many samples. What is its bias?",
            "answer": "θ: bias is the expected estimate minus the true value (slide 3).",
            "rubric": "1: says θ and uses expectation minus truth; 0.5: right idea, wrong sign; 0: says 2θ, the average itself.",
            "citation": "(slide 3, 4:12)", "difficulty": 1, "variant": "A"}
    }
  },
  "practice": [
    {"id": "p1", "concept": "bias", "kind": "contrast",
     "prompt": "How can an estimator be unbiased and still be a poor choice?",
     "answer": "Unbiased only fixes the average; a large variance still spreads estimates widely (5:30).",
     "rubric": "1: names variance or spread; 0.5: says 'can still be wrong' with no reason.",
     "citation": "(5:30)", "difficulty": 2, "variant": null}
  ]
}
```

`tutor-any-lecture items validate --unit DIR` runs the item checks on their own: `variants`, `apply_share`, `citation`, `prompt_overlap`, `tracked_leak`, `tracked_vs_practice`, `pretest_complete`. The gate runs the same checks.

## Tracked concepts and variants

5 tracked concepts per unit (all when fewer): for a learner who knows part of the topic those that are new to them, and at least one that asks for a step of an argument. Each has parallel variants A, B and C: the same concept, equally hard (as many steps, as much given), a different surface (other numbers, another case). Make the usual mistake on purpose in each variant before you write its answer: what it gives must differ from the right answer and have its line in the rubric; a variant that the mistake passes is changed. One of them may come out the other way round, so that no rule of thumb answers them all; its rubric names that result. All variants of one concept share one `kind` and ask in the same form, so that if one asks for a number, every one does; a concept whose variants differ in kind fails `variants`. `tutor-any-lecture items assign --unit DIR` assigns them at random to pre, post and d7 and records the result in assignment.json; it reuses an existing assignment.json unless `--force` is given. When a tracked concept was added or replaced, give it and write the pretest section again; once the pretest has been asked, leave the tracked concepts as they are. D and E, for d1 and d21, are optional, and are written when their review is wanted: the D variants after the post quiz, once the learner has said that they want the review. They get every item check that A, B and C get. Parallel variants of one concept must differ enough that no variant's prompt reaches 0.6 containment in another variant's prompt, in either direction: the `variants` check fails each pair that does, as `<concept>: variants A and D overlap at 0.75`.

## Practice items

In-note checks (`tal:check`), extra practice and interleaved items use practice items only. A practice prompt must not overlap a tracked prompt: containment ≥ 0.6 either way fails `tracked_vs_practice`. A practice prompt that needs the picture or the table of its section is asked with the note open. Give a practice item another form than the variants of its concept where you can: where they ask for a number, let it ask for a reason, a contrast or the step that fails. Otherwise the later scores show a practised routine.

## Order of work

1. Write items.json.
2. Run `tutor-any-lecture items assign --unit DIR`.
3. Write the pretest section of explanation.md: the prompts from `tutor-any-lecture items next --unit DIR --phase pre` (its `items`, in the printed order), the answers from items.json.
4. Write the rest of the note with plain time citations, then always run `tutor-any-lecture cite link --unit DIR`, again after every edit (it links them where the video's address allows); then cards.json and map.json for the listed outputs.

## Item kinds by content_type

At least 50% of all items, tracked and practice together, are apply/transfer kinds (every kind except recall). Prompts are paraphrased, never copied from the note: containment of a prompt in any sentence of the lecture prose stays below 0.6 (character 3-grams for CJK, word 2-grams otherwise). A prompt may hold `$…$`, but prefer words and plain numbers: the chat may show it as it is written.

| content_type | lean on |
|---|---|
| formula | derivation and "why" items, apply |
| code | `predict_output`, `complete_code` |
| concept | `contrast`, `which_method`, cases |
| mixed | a combination of the above |

Goal quick: a quiz session asks 5–8 items. items.json still carries A, B and C for every tracked concept and at least 50% apply/transfer items; the `variants` and `apply_share` checks do not relax for quick.

**Examples and why questions.** After a worked example the section's `tal:check` prints a faded example (a parallel case with new numbers, the first steps done in the prompt, at least two left). Write a setup-only item beside it (the parallel case alone): it stays in items.json for practice and is printed only when the lecture is about that calculation. Both are practice items of kind `apply`. A derivation ends with one question about a step whose reason the lecturer gave, its answer folded and cited; without such a step it has none. Their forms are in [writing](writing.md), Derivations, formulas, code, exercises.

## Cards

Core cards at most 25 per unit (10 for goal quick). Miss cards come from `tutor-any-lecture cards add-misses --unit DIR`, which adds one card for each item scored below 1 in a post, d1, d7 or d21 attempt of the unit (of an item logged again, the line that counts: [quizzing](quizzing.md), What the log does), at most 10 per unit over all its reviews (once a unit has 10, later misses add none; the gate fails more than 10), not counted against the core cap. It copies the item's whole prompt and answer, so after each run rewrite every new miss card in cards.json to the rules below (one point, a clear cue on the front, a short back), keeping its `id`, `kind` and `citation`, then run `cards export` again. Where another card already asks for the point, write this one on the exact step that failed; do not delete it, because the next run adds it again. The gate warns (`miss_rewritten`) while a miss card's front is still its item's whole prompt. The rules, for core and miss cards alike:
- one point per card, answered by recall;
- a clear cue on the front that does not leak the answer;
- difficulty around 90% success with some effort;
- only what will be examined;
- true by itself: with its condition, and with its letters explained;
- the citation covers each reason on the card; what is yours ends with `(tutor)`, and a card that is wholly yours has `(tutor)` as its citation;
- backs over 350 characters draw a WARN;
- fronts whose character 3-gram Jaccard is ≥ 0.8 are duplicates (FAIL).

Card-writing rules adapted from anki-card-forge (https://github.com/FrostySL/anki-card-forge), MIT License, Copyright (c) 2026 Lukas Sinning.

The full notice is in THIRD_PARTY_NOTICES.md.

**Card text.** Write fronts and backs as plain text. `cards export` converts three things for Anki: `$…$` and `$$…$$` math (into MathJax delimiters; write `\$` for a literal dollar sign), backticked code, and fenced code blocks; line breaks become line breaks. Write no HTML: `<`, `>` and `&` are escaped, so a tag shows as text. Put the source in `citation`, not in the back: the export appends the citation under the back, unless the back already ends with it (trailing punctuation and spaces aside, full-width parentheses counting as ordinary ones).

GUIDs are stable (derived from course, unit and card id), so a second import finds the same cards: it keeps their review history and replaces their text and tags ([markdown](output-targets/markdown.md), Delivering). Ids are unique across cards.json (an id used twice makes the file malformed: in Anki the second card would replace the first), and never renumbered. cards.json is a top-level list of `{"id", "concept", "front", "back", "citation", "kind"?}`; `kind` is "core" (the default) or "miss", and every value is a string. A card's `concept` must be a concept id of plan.json, or the `concept` check of `cards` fails. `tutor-any-lecture cards export --unit DIR` writes cards.tsv for Anki's import.

```json
[
  {"id": "c01", "concept": "bias", "front": "Bias of an estimator: definition?",
   "back": "$E[\\hat\\theta] - \\theta$: the expected value of the estimator minus the true parameter.", "citation": "(slide 3)"}
]
```

## Overview map

map.json is `{"nodes": [{"id", "label", "type", "order"?, "key"?, "citation"?}], "edges": [{"from", "to", "verb"}], "views": [{"id", "nodes"}]?}`.
- Node types: definition, theorem, method, example, pitfall, question. `theorem` is for a theorem, a law, or a claim or finding that the lecture argues for, also in a lecture that proves nothing; the drawing calls it "theorem or result". The one case or experiment that shows it is an example. `question` is for what the lecture asks.
- A node id uses letters, digits and underscores, starts with a letter, and is not `end`.
- Every edge names existing nodes and has a verb. Node, verb, node reads as one true sentence. Two reasons for the same thing each get an edge to it, and only one of the two has an `order`.
- `order` numbers the main line in lecture order, each value used once. Neighbours on it need no edge: leave the gap rather than invent a verb. `key: true` marks the idea the rest of the view depends on, at most one per view: the arrows into it, read aloud, say the lecture's thesis. When the lecture asks a question and answers it, both are nodes of the main line: the question, of type `question`, near its start, and the answer, a theorem, where the lecture gives it, at or near the end.
- Node labels and edge verbs are written in plan.note_language: in English, verbs such as "defines", "is used in", "fails when"; in Chinese, "定义", "用于", "不适用于". They are plain words: a formula or any other mark in them is printed as typed. A handout prints these words as they are, so when plan.outputs lists handout they are written in the handout's language instead; when a handout is asked for later and map.json is in another language, they are rewritten first (see [handout](handout.md), What it is, and when to make it). Keep a Chinese label to 8 characters: with its order number it then stays on one line of the drawing. A longer one is broken by width and can be cut inside a word. When a handout is made, keep an English label to 45 characters, that of the key node to 28 and a verb to 22: the handout gives each two lines.
- A handout needs map.json also when plan.outputs leaves out map.
- At most 12 nodes per view. A map of more than 12 nodes needs views, and then every node belongs to at least one view. An edge is drawn only in a view that holds both its nodes: where two views meet, put the node that joins them into both.

`tutor-any-lecture map validate --unit DIR` checks it. `tutor-any-lecture map mermaid --unit DIR` writes one Mermaid file per view, `overview-<view>.mmd` (a view id must be usable in a file name, and two view ids must differ in more than letter case), and prints `{"paths": […]}`; a map without views goes whole into `overview.mmd` and prints `{"path"}`. `--view ID` writes only that view, to `overview.mmd`; an unknown view exits 2. Deliver the per-view files of a map with views, never a whole map of more than 12 nodes.

`tutor-any-lecture map render --unit DIR` draws the map as an editable Excalidraw file and a PNG: `map-<view>.excalidraw` and `map-<view>.png` for each view, or `map.excalidraw` and `map.png` for a map without views or with `--view ID`. `--obsidian` writes `.excalidraw.md` files in place of the `.excalidraw` ones, for the Obsidian Excalidraw plugin. An existing drawing or PNG is kept: the command exits 3 and writes nothing unless you add `--force`, which you never do once the learner may have edited it. To add the PNG to a drawing written with `--no-png`, ask the learner first: one they have not changed is written again with its PNG by `--force`; for one they have changed, the PNG comes from Excalidraw's own image export, because the command draws map.json and not their changes. The main line runs down one column in order; what joins a node stands beside it, in the next column; shape and stroke tell the kinds apart; a key node is highlighted; the legend names the kinds that occur, in plan.note_language when the tool has its words (English, Chinese, Spanish, French, German, Portuguese, Italian), otherwise in English.

The PNG is drawn by a browser on the learner's computer, found as `tutor-any-lecture doctor` finds it (`CHROME_PATH` first), with the Excalidraw library. The library is downloaded once from pinned addresses, checked by SHA-256 and kept in the configuration folder's `render-assets`, so later renders work offline. Without a browser, or without the library when it cannot be downloaded, the command exits 3, names what is missing and writes nothing; `--no-png` writes the editable file alone and needs neither. A browser that fails to draw ends the command with exit 1, and again nothing is written.

## Suspects and the errata section

`tutor-any-lecture slides suspects --unit DIR` writes `sources/suspects.json`: transcript words that look like a slide term. Each entry is one pair: `heard` (the word in the transcript), `nearest` (the slide term), `ratio` (how alike the two are; 1.0 would be the same), `count` (how many transcript segments have the word) and `times` (when the first five of them start, in seconds). The list is short and may be empty. A suspect is a lead, not a finding: read the transcript around each time beside the slides, and ask whether the sentence needs the slide's word. When `count` is above 5, look the word up in `sources/transcript.json` for the other places. Spell a name that is on a slide as the slide has it; inside a quote from the transcript, put the slide's word in `[ ]` (see [writing](writing.md), Quotations: few and whole). A slide term that the transcript also has raises no suspect, so a term misheard in some places only is yours to notice as you read. List in the errata section only what would mislead a reader who listens or reads along (see [writing](writing.md), Not covered and errata). `times` are seconds; the section writes m:ss. A suspect that the lecturer really said is not listed, whether it is another form of the slide's word or a word of its own. In a Chinese, Japanese or Korean deck, the slide terms are the runs of 2 to 10 characters of one script (Han, katakana or Hangul) between spaces, punctuation and changes of script, hiragana runs left out; a suspect is a stretch of the transcript as long as a slide term of 4 to 10 characters that differs from it in one character and is not on the slides, such as 弃权定价 heard for 期权定价. There a pair is listed even when the transcript also has the term.

The gate checks that the `tal:errata` markers pair up, that there is at most one errata section, and that the copied words begin at the time of their row (`errata_time`); it does not compare the section with suspects.json, and the section's text counts as neither prose nor quotes. A unit with no such errors leaves the section out.
