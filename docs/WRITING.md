<!-- dexiotites:managed. The dexiotites installer owns this file and replaces it
on update. An edit made here is reported as a conflict and stops the update.
To add a rule for this project, or make one stricter, write it in AGENTS.md,
outside the dexiotites markers. To change this file for every project,
report it: see section 12 of docs/SOFTWARE-ENGINEERING.md. -->

# Writing for a Human Reader

This guide holds the rules for documents a person reads. It is installed at
`docs/WRITING.md`. Read it before writing or rewriting one of these:

- a README, a retrospective, a decision record, a hand-off note or a report;
- the text of an issue or a pull request;
- a message that a tool prints for a person.

Code comments have their own guide, `docs/COMMENTING.md`. Its section on voice
and this guide follow the same idea and do not conflict.

Two things come before every rule here:

- **Accuracy comes first.** Never make a statement less true to make it shorter
  or simpler.
- **Code is never reworded.** Code, commands, logs and quotations stay exactly
  as they are. The rules apply to the prose around them.

## 1. Know the reader before writing

Answer three questions first. Content that serves none of the answers belongs
somewhere else.

1. Who reads this?
2. What do they already know?
3. What must they be able to do after reading?

A document succeeds when its reader gets what they need, can find it, can
understand it, and can act on it.

- **Name the primary reader when there are several.** Their needs decide any
  point on which the readers differ. A runbook is written for the engineer who
  runs it at night, not for the manager who audits it later.
- **Write for a reader with a small working memory.** A person holds about four
  unfamiliar things at once. Every code name, number, path, unexplained term and
  aside in a sentence takes one of those places.
- **The document must work read straight through.** A tired reader, or one
  working in a second language, does not skim well. Nothing may make sense only
  after the reader has jumped ahead.
- **Do not carry meaning by bold type or position alone.** Say it in words. A
  link's text names where the link goes.

## 2. Structure

- **Conclusion first.** A document opens with a summary: what changed, the
  result, and what is next. The summary fits on one screen.
- **One topic for each paragraph.** The paragraph opens with its main point.
  Keep it to five sentences.
- **A list for parallel items.** Three or more items of the same kind become a
  list. A sequence becomes a numbered list.
- **A table for a comparison.** Use one when several things are compared on the
  same attributes, or when more than three numbers belong together.
- **A heading names one topic,** in the words the reader would search for.

## 3. Sentences

1. **One main idea in a sentence.** Aim for an average under the limit in the
   numbers table, and let no sentence pass the maximum there.
2. **Say what a thing is before you name it.** Write "the script that merges a
   branch, `land.sh`", not the name alone. Give a term of art after the plain
   words.
3. **At most two code names in a sentence.** A sentence that needs more is a
   list.
4. **No aside in brackets inside a sentence.** If the aside matters, give it a
   sentence of its own. If it does not, delete it.
5. **Name who acts.** Write "the reviewer reran the tests", not "the tests were
   rerun". Keep the subject and its verb close together. The passive is right
   when the actor is unknown or does not matter.
6. **State the connection.** Use *because*, *therefore*, *if*, *before* and
   *after*. Do not leave the reader to work out how two statements relate.
7. **State a finding literally.** A figure of speech or a slogan makes the
   reader translate it back. Write "report the quantity the reader pays for, not
   a share of it", not "a share is not a volume".

## 4. Words

- **Prefer the everyday word:** *use*, *start* and *before*, not *utilise*,
  *commence* and *prior to*. Keep a technical term where the reader's field
  makes it the clearer word.
- **Cut filler:** *to*, not *in order to*; *because*, not *due to the fact
  that*; *if*, not *in the event that*.
- **One term for one thing.** Repeat the term. A second word for the same thing
  makes the reader check whether it means something else.
- **Define a term once, where the reader first meets it.** When a term is used
  in several sections, collect the definitions in a glossary. A term used only
  once is written out in full and not defined.
- **Expand an acronym the first time.**

## 5. Numbers and evidence

- **State a number once,** with its unit and what was counted.
- **Every number can be traced to a record:** a file, a commit, a command or a
  line of a log.
- **Citations go in a records list, not in the sentence.** Put a marker such as
  `[3]` at the end of the paragraph. List the records, numbered, at the end of
  the section or part. A sentence that carries its own commit hashes and line
  numbers is one the reader cannot hold.
- **Keep opinion apart from measurement.** Say which a statement is, and how
  strong the evidence is: one case, several, or measured repeatedly.
- **Say what was not checked,** and what the statement rests on in its place.
- **Write dates in full,** as year, month and day. "Yesterday" is false
  tomorrow.

## 6. References and identifiers

- **A reference says what its target says.** Write "the reporting route in
  section 12", not "section 12". The reader then knows whether to follow it.
- **An identifier keeps its meaning for the life of the document.** This covers
  section numbers, requirement numbers, lesson numbers and rows of a log. Never
  renumber. Mark a removed item as removed, because other files and messages
  cite the number.
- **Name a file by its path from the project root.**

## 7. Summaries

A summary may be the only part a reader reads, so they will act on it.

- **A summary adds nothing** that the full text does not say.
- **It drops no condition** the reader must act on. "You can end the agreement
  and get your money back" is false when the full text requires 30 days' notice.
- **Where a condition takes too long to state, point to it.** A pointer keeps
  the condition reachable. Silence removes it.
- **The full text decides.** Where a summary and the text disagree, the text is
  right and the summary is corrected.

## 8. Rules and requirements

- **Use three verbs and no others:** *must* for an obligation, *must not* for a
  prohibition, and *may* for a permission. *Should* leaves the reader to guess
  how binding the rule is.
- **Name who must do it.** Write "the reviewer must rerun the tests", not "the
  tests must be rerun".
- **Write a rule with several conditions as a list:** what triggers it, what
  must happen, and what follows when it does not.

## 9. Messages a tool prints

A message from a script is a document with one reader: the person or agent who
hit the problem.

- **Name the problem, in the reader's words.** `invalid input` names nothing.
- **Show what was expected and what arrived,** where it is safe to show.
- **Say what to do next,** where that helps.
- **Never print a secret:** a credential, a token, a key or a personal detail. A
  message reaches logs and screens. Report the shape of a value that failed a
  check, such as its length or type, not the value.
- **A run that checked nothing says so.** A check that read no files must not
  look like one that passed.

## 10. The advisory score

One command counts the rules above that a script can count:
`python3 scripts/check_prose_load.py .`. It reads `README.md` and the Markdown
files directly in `docs/`.

| Code | Rule | Counted |
|---|---|---|
| P1 | Section 3, rule 1 | A sentence over the maximum length |
| P2 | Section 3, rule 3 | More than two code names in a sentence |
| P3 | Section 3, rule 4 | An aside in brackets inside a sentence |
| P4 | Section 2 | A paragraph over the sentence limit |
| P5 | Section 4 | A filler phrase |

It also prints each file's average sentence length.

- **The score is advice, not a gate.** The script always exits with status 0
  when it could read the folder. A records list, a table and a reference list
  break these rules for good reason. The script leaves out tables, code,
  quotations, and sections headed Records or References.
- **Use it to find where to look.** Rewrite the sentences it names, then read
  the result: a text can pass every count and still be unclear.
- **Files the project did not write** are listed in `.prose-load-ignore`, one
  pattern on each line. The files the dexiotites installer owns are left out
  already.

## 11. Before and after

Before:

> Exact-tip peer review plus mutation checks (`AGENTS.md`): pinning every review
> verdict to a commit tip (`_TIP` in `tasks.py`), running full checks on an
> isolated `worktree`, and deliberately breaking the line under test before
> approving caught weak or tautological tests before landing, most clearly on
> `T22` (`0fffb84` -> `9cb5c85`) and `T31` (`124fab3` -> `eba1070`).

After:

> **Reviews tied to one exact commit, with a mutation check.** A reviewer
> approved one specific commit, ran the full checks in a separate checkout, and
> broke the line under test to see the new test fail. This caught tests that
> passed for the wrong reason before they reached `main`. [13]
>
> 13\. The rule is in `AGENTS.md`. The clearest cases are tasks T22 and T31.

What changed: the sentence of 51 words became three. The code names moved to
the record. The reader learns what was done and what it achieved before
meeting a name.

## Where the numbers come from

Each number is stated here once. None is taken from the text of a standard, and
following them is not a claim to conform to one.

| Number | Value | Source |
|---|---|---|
| Unfamiliar things a reader holds at once | about 4 | Cowan (2001), reference 1 |
| Average sentence length to aim for | 15 to 20 words | Public plain-language practice, as collected in reference 3 |
| Maximum sentence length | 30 words | The same |
| Sentences in a paragraph | 5 | The same |
| Code names in a sentence | 2 | A default of this project, from the working-memory limit |

## Sources

The sources this guide cites by number, and further reading for the human
reader, are in its master copy:
https://github.com/daemacles/dexiotites/blob/main/instructions/WRITING.md
