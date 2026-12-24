# Asking, grading and reviews

How to quiz the learner in the chat: the pretest, the post quiz, the reviews and practice. A session that only quizzes needs the command's path (SKILL.md, Step 0), the workspace that `tutor-any-lecture profile show` prints, your agent note for quoting an argument, and this file. When it writes variants or cards it needs [teaching](teaching.md) too: the rules for plan.json, items.json and cards.json stand there.

## One question, from asking to logging

The steps are the same in every phase: pre, post, d1, d7, d21 and practice.

1. **Ask.** One item in a message: its prompt as the command printed it, after `2 of 5`. The learner answers in their own words, in any language.
2. **Ask how sure they are**, before you say anything about the answer: `How sure are you: 1 guessing, 2 unsure or 3 sure?` You need the number. For an answer in words, "a guess" is 1, "not very sure" and "half sure" are 2, "fairly sure" and "very sure" are 3. A learner who is surer of one part than of another gets the lower number. Do not ask again when the number came with the answer.
3. **Fetch the answer** with `tutor-any-lecture items get --unit DIR --id ID`, now and not earlier: its output holds the answer and the rubric, and the learner may be able to open it.
4. **Grade** 0, 0.5 or 1 against the rubric, and name the rubric line you applied.
   - Grade the idea, not the wording. Another notation or another correct way counts in full.
   - Grade the answer the learner settles on, not its best sentence.
   - In doubt between two scores, give the lower one and say what was missing.
   - When the source supports the learner against the item's answer, the learner is right. Say so, grade by the source, and correct the answer and the rubric in items.json, and in the note and the cards if they print them. Then run `tutor-any-lecture items validate --unit DIR`; when a card changed, `tutor-any-lecture cards export --unit DIR` again; when the note changed, `cite link` and `verify` as well, and a learner who already has the note gets the corrected one.
5. **Say what was right and what was not.** The verdict comes first, in plain words. For less than 1, say in one or two sentences where their reasoning left the path, starting from their own words; then give the item's answer with its citation. To a learner who was sure and wrong, say that as well, and what their rule would lead to: an error held with confidence stays until somebody names it. In the post quiz and the reviews, have them put the point right in a sentence of their own before the next question. That second answer is not graded.
6. **Log the first answer**: `tutor-any-lecture progress log --unit DIR --item ID --phase P --score S --confidence K --answer TEXT [--exposure E] [--date YYYY-MM-DD]`. TEXT is the learner's answer on one line, a long one cut to the words that decided the grade; quote it as your agent note says.

- **"I don't know"** is an answer: score 0, confidence 1.
- **Hints.** Give none in the pretest, the post quiz and the reviews; there the score says what the learner can do alone. In practice give the smallest hint that lets them go on, and log the answer they had before it.
- **Several answers in one message**, or a learner who wants to see all questions at once: grade in the printed order, in one reply with a verdict for each, and log each one.
- **Stopping.** Log what was answered. In the post quiz and the reviews the rest stays due, and the next session asks only that. The rest of a pretest is never listed: `progress due` names the unit's `post` instead. When a unit has `pre` lines for some of its concepts only and the learner has not had the note, ask the other `pre` items first and then give the note. A learner who wants the note at once gets it; the unit then shows no learning gain.

## What the log does

- `progress log` appends one line to `<workspace>/progress/<course>.jsonl`, with the item's prompt, the learner's answer (surrounding spaces dropped) and the concepts its phase holds, and prints that attempt with `path`, the log file. There is no `--course`: course and unit come from plan.json. An unknown item id, or a date not written YYYY-MM-DD, exits 2.
- `--date` is the day the answer was given, when that was not today: gain, retention and the reviews count days.
- **A wrong line is corrected by logging the item again** in the same phase for the same day: of one item's lines in one phase, the last one of its first day counts. A repeat on a later day is kept in the log and changes no score. For practice there is no such rule: practice lines enter no score, and each one that is confident and wrong stays on the page.
- **Each item in its own phase.** A practice item is logged only with `--phase practice`, a D variant only with d1, an E variant only with d21, and an A, B or C variant only in the phase of pre, post and d7 that assignment.json gives its letter. Any other `--phase` exits 1 with `item ID belongs to phase OWN, not GIVEN` and writes nothing. An A, B or C item needs assignment.json: a missing one exits 1 and names the file.
- `tutor-any-lecture items next --unit DIR --phase P` prints `{"phase", "items", "missing"}` for P in pre|post|d1|d7|d21|practice, and with items a last key `note`, which says how to fetch the answers; each entry holds `id`, `concept`, `kind`, `difficulty`, `variant` and `prompt`, and no answer, rubric or citation. `--phase practice` prints the questions of the `practice` list in the same way.
- A line of the log that cannot be read (not JSON, a missing key, a value outside its set) is skipped: every command that reads the log prints `warning: <log file>: line N skipped: <reason>` on stderr and carries on. Logs written by earlier versions load as they are.

## Pretest

Asked after the gate has passed and before the learner is given the note, whether or not they attended, when plan.outputs lists both "pretest" and "quiz". Without "quiz" there is no pretest and no post quiz, and nothing is logged for that unit: a logged pretest with no post quiz would leave a `post` entry due for ever.

Before the first question say that a low score is normal, because guessing first makes the lecture stick better, and ask once whether they attended the lecture or watched it. The answer goes into every line of this pretest: `--exposure none`, `attended` or `watched`; without an answer leave it out, and the log holds `unknown`. Then ask the `pre` items. Keep what you say after each answer short: the note explains the rest.

The score changes three things, and it never triggers a rewrite of the note:
- **Reading focus.** After the last item, say again that a low score is normal, and name the sections that plan.json's `sections` give for each concept scored below 1, in note order, as the ones to read closely. When every concept scored 1, say the note can be read at the usual pace.
- **Folded answers.** Where one of those sections has a folded why answer (see [writing](writing.md), Derivations), point to it.
- **The next unit's level.** With the profile's `level` at auto, a unit is written for a beginner when the pretest mean is below 0.4, for an intermediate learner from 0.4 to 0.8 inclusive, and for an advanced one above 0.8. The pretest mean is the mean, over concepts, of each concept's `pre` score in the newest earlier unit of the same course in `<workspace>/progress/<course>.jsonl` (the unit whose `pre` lines come last in that log), on the 0 to 1 scale of the logged scores; the progress page shows the same mean times 100. With no such unit, the conversation alone decides, and a level set in the profile always wins. The level changes how much background a note explains, never its citations, faithfulness or length window.

Then deliver the note, and ask the learner to read it and to say when they have.

## Post quiz

When the learner says they have read the note:
1. Ask them to answer with the note closed. Ask and log the items of `items next --unit DIR --phase post`.
2. With "cards" in plan.outputs, run `tutor-any-lecture cards add-misses --unit DIR`, rewrite each new card ([teaching](teaching.md), Cards) and run `cards export` again. When it added cards, ask the learner to import cards.tsv into Anki again: the new cards come in, and the old ones keep their history. A learner who has changed cards in Anki chooses in the import window to leave existing notes as they are.
3. Run `tutor-any-lecture progress render --course C`. Tell the learner the score beside the pretest's, which ideas now hold and which do not yet, with the section to read again for each of those, and the days of the reviews: 1, 7 and 21 days from today. The one after 7 days is the one that counts; the other two are optional.
4. If they want the review tomorrow, write its D variants now ([teaching](teaching.md), Tracked concepts and variants), so that they need not wait then.

The reviews are counted from the day the post quiz is complete: the latest of the days on which each of its concepts got its first post attempt. Until then nothing but that post quiz is due, and no learning gain can be measured.

## Reviews and "quiz me"

**Which course.** The course the learner names. When they name none, the courses are the log files under `<workspace>/progress/`: each `<course>.jsonl` is one course.

**What is due.** `tutor-any-lecture progress due --course C [--date YYYY-MM-DD]` prints a list of `{"unit", "phase", "due", "optional", "answered", "remaining"}` entries, oldest first, for today or the given day. For an entry, DIR is `<workspace>/courses/<course>/<unit>`. A phase is complete when each concept it holds has an attempt; one stopped part-way has `"answered"` (how many concepts have an attempt) and `"remaining"` (the sorted ids of the rest): ask only the items of those concepts. A phase not started has `"answered": 0` and `"remaining": null`.
- `post`: the unit's post quiz is not complete; it is due on the unit's first pretest day (its first post day when there was no pretest). Run it as above.
- `d1`, `d7`, `d21`: 1, 7 and 21 days after the post quiz is complete, listed until each is complete. d1 and d21 are optional: d1 lapses once d7 is due or started, and d21 lapses 14 days after it is due. d7 never lapses. Get the items with `items next --unit DIR --phase P` and ask them with the note closed. For d1 and d21, `missing` names the concepts without a variant for that day: write their D (d1) or E (d21) variants into items.json ([teaching](teaching.md), Tracked concepts and variants), run `tutor-any-lecture items validate --unit DIR`, and ask them only when it exits 0; or skip the optional review. Afterwards go on as in steps 2 and 3 of the post quiz, with the score beside the post quiz's; the days of the other reviews stay as they are.

**Practice.** Anything the learner wants beyond what is due is practice: the items of `items next --unit DIR --phase practice`, asked like any other and logged with `--phase practice`. Practice misses make no cards. How many items a session has, and which come first, follows plan.json's `goal` ([profile](profile.md), Goal). A prompt that needs a picture or a table of the note is asked with the note open. From a course's third unit on, a quiz may add up to two practice items from earlier units of the same course whose plan.json lists "quiz", never a tracked variant, each logged against its own unit (`--unit` that unit's folder).

## The progress page

`tutor-any-lecture progress render --course C [--date YYYY-MM-DD] [--lang CODE]` writes the progress page `<workspace>/progress/<course>.md` and, beside it, the chart `<workspace>/progress/<course>.svg` that the page embeds, and prints `{"paths": [page, chart], "lang"}`. The page opens with one sentence built from its numbers (normalized gain, retention, or a phase's average), then has:
- a table of units: pre → post, gain, post → day 7, retention;
- a table per unit of each concept's pre, post and day-7 scores, concepts by their plan.json names;
- what is due on the given day (default today);
- the answers that were confident and wrong, that is, score 0 with confidence 3 (a half score is not listed), with the start of the item's prompt and of the learner's answer.

Every score is on one 0 to 100 scale; gain and retention are percentages. The chart shows each unit's and each concept's scores as dots on that scale (○ pretest, ● post quiz, ◆ day-7 review; marks of equal scores stand side by side). A partial phase shows as "k of n" in its cell (k of its n concepts have an attempt), stays out of every mean, gain and retention until it is complete, and its due line ends `, k of n answered`. The page's language is `--lang` when given, else the note language of the course's newest unit whose plan.json is found, else English. English and Chinese have page text; any other language gives the English page and one line on stderr that says so.
