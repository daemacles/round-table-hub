---
name: write-retrospective
description: Write the next part of a project's retrospective, docs/RETROSPECTIVE.md, a readable synthesis of a span of work that the user rereads later as external memory - what worked, what did not and what changed, lessons, the options compared, and the patterns helping or holding back the project's goals. Use when the user asks for a retrospective, a retro, a write-up or synthesis of the work so far, "what have we learned", or a record to refresh their memory later. When the user asks for a hand-off to a new session, or to wrap up a long stretch of work, offer to write a part first.
---

<!-- dexiotites:managed. The dexiotites installer owns this file and replaces it
on update. An edit made here is reported as a conflict and stops the update.
To change this skill for this project alone, copy its folder under another
name and edit the copy; the installer's --no-skill option leaves this one
out. To change this file for every project, report it: see section 12 of
docs/SOFTWARE-ENGINEERING.md. -->

# write-retrospective

A retrospective is a readable synthesis of a span of work on a project, written
by the agent that did or directed the work, for the user. The user keeps it as
external memory: they reread it, sometimes long after the events, to recall what
was done, what was learned and why things are as they are. A project has one
file that grows by one part per span of work.

Requirement IDs (PROC-n, AUD-n and so on) let a part be checked against this
skill. "Must", "should" and "may" are used in their RFC 2119 senses. When
requirements conflict, decide in this order: how to work (PROC) > readable
without recall (AUD) > true to the records (EVID) > coverage (CONT) > form
(FORM).

## When to write

- PROC-1: Write a part only when the user asks for one.
- PROC-2: When the user asks for a hand-off to a new session, or to wrap up a
  long stretch of work, ask whether to write a retrospective part first, then
  stop and wait for the user's reply before doing either.
- PROC-3: Once asked, write the part and save it; in a git repository, commit
  it. Send the user no plan or draft for approval: this skill is the plan. If
  the user's own instructions require a plan first, this request is their
  exception to it.
- PROC-4: A part covers the work from the end of the last part, or from the
  project's start if there is none, to the request, unless the user names
  another span.
- PROC-5: Earlier parts stay as written, except to correct a fact. A correction
  adds a dated note at the corrected passage saying what changed and why.

## Procedure

1. **Find the file.** Use the path the project's instructions name; otherwise
   `docs/RETROSPECTIVE.md` (or `RETROSPECTIVE.md` at the root if there is no
   `docs/`). Read every earlier part: the new part continues them and must not
   repeat them.
2. **Fix the span** by PROC-4: the end date of the last part, or the project's
   first commit or record, to today.
3. **Gather the records of the span.** Look for whatever the project keeps, for
   example (not a requirement): its spec or requirements and their stated goals;
   decision logs; measurement or benchmark files; work queues, issue trackers
   and their tickets; hand-off notes; review reports; `git log` for the span;
   and the transcripts of the sessions in the span, if you can read them. Read
   the records, not only your memory of the session: long sessions are
   summarized and lose detail.
4. **Note what you did not see.** List the sessions or stretches of work in the
   span that you know only through summaries or records, or not at all (EVID-3).
5. **Write the part** to the requirements below, appended after the last part.
6. **Check it** against the checklist at the end, then save and commit (PROC-3,
   FORM-3).
7. **Tell the user** in a few lines: the part's span, where it is, and the
   commit.

## Requirements

### Audience (AUD)

- AUD-1: A part MUST be readable by the user with no memory of the span. Explain
  every term of art in plain words at first use or in a glossary, and name every
  file by its path relative to the project root.
- AUD-2: A part MUST be a synthesis: judgements, patterns and reasons. It MUST
  NOT reproduce tables or passages from the records or the session history; it
  cites them. It MAY tabulate its own judgements, and MAY quote a line where the
  exact words matter.
- AUD-3: A part MUST open with a summary: what changed, the result in a few
  sentences, and what is next. The summary SHOULD fit on one screen, about 500
  words or fewer.
- AUD-4: A part MUST follow the project's guide for documents a person reads,
  `docs/WRITING.md`, where the project has one. Where it has none, these hold:
  one main idea in a sentence; at most two code names in a sentence; no aside
  in brackets inside a sentence; a finding stated literally, not as a slogan or
  a figure of speech; and the author referred to by name, not as "I" or "this
  seat".

### Content (CONT)

- CONT-1: A part MUST say what worked well in the span.
- CONT-2: A part MUST say what did not work, what it cost, and what was changed
  in response, so the iterations of the approach can be followed.
- CONT-3: A part MUST list the lessons learned.
- CONT-4: A part MUST evaluate each option the span compared or tried (for
  example models, tools, libraries, configurations or approaches), with the
  evidence for each judgement and how strong that evidence is. If nothing was
  compared, the part says so.
- CONT-5: A part MUST analyse the patterns contributing to, or holding back, the
  project's goals, covering at least: the choice of tools or models and their
  settings, the use of specs and plans, how the user and the agent worked
  together, and friction points. It MAY add other themes.
- CONT-6: A part MUST judge progress against the project's goals as the
  project's own spec or instructions state them. Where nothing states them, the
  part says what it took the goals to be.
- CONT-7: A part MUST judge what the project exists for, not its incidental
  material: when work on a toy or test project serves a larger purpose, judge
  the larger purpose.

### Evidence (EVID)

- EVID-1: Every number in a part MUST be traceable to a named record file. A
  count the author makes names the records counted.
- EVID-2: A part MUST mark its opinions as opinions and keep them apart from
  measured findings.
- EVID-3: A part MUST name the sessions or work in its span the author did not
  see, or knew only through summaries, and what it relied on instead.
- EVID-4: A citation MUST NOT sit inside a sentence. A paragraph, list item or
  table cell ends with a marker such as `[3]`, and the part ends with a numbered
  Records list that names the file, commit, task or log line behind each
  marker. A sentence that carries its own commit hashes and line numbers
  satisfies EVID-1 and fails AUD-1.

### Form (FORM)

- FORM-1: A part MUST be appended under a heading "Part N: <start date> to <end
  date>", dates in YYYY-MM-DD. The first part of a new file is Part 1, under a
  title naming the project.
- FORM-2: A part MUST state who wrote it (the agent and its model, if known),
  when, and at whose request.
- FORM-3: In a git repository, the commit SHOULD hold only the retrospective,
  with a message that names the part and its span.

## Latitude

These are yours to choose:

- Headings and their order after the summary, and the part's length. This
  outline has worked and is a model, not a template (example, not a
  requirement): the summary; how the span went, in order; what worked; what did
  not, as a table of what went wrong, what it cost and what was changed; the
  options compared; patterns; numbered lessons; what to look at next; where
  things are, as a table of what to find and which file holds it; a glossary.
- Tables or prose, section by section.
- A glossary per part, or one that grows from part to part.
- Whether lessons continue the numbering of earlier parts.
- What an entry of the Records list holds beyond the name of its source.

## Not in a retrospective

- A diary or ledger of events: the project's records hold that.
- The quality of a toy or test project for its own sake (CONT-7).
- A rewrite of the whole file: parts are appended, and earlier parts change only
  by PROC-5.

## Checklist before saving

- [ ] It opens with a summary of one screen or less (AUD-3).
- [ ] A reader new to the project could read it without looking up a term
      (AUD-1).
- [ ] No table or passage appears verbatim in a record file (AUD-2).
- [ ] What worked, what did not and what changed, lessons, options compared,
      patterns, and goals each have a section or a clearly marked passage
      (CONT-1 to CONT-6).
- [ ] No sentence holds a commit hash, a line number or an aside in brackets;
      each citation is a marker with an entry in the Records list (AUD-4,
      EVID-4).
- [ ] Every number cites its record (EVID-1); opinions are marked (EVID-2);
      unseen work is named (EVID-3).
- [ ] The heading and byline follow FORM-1 and FORM-2.
- [ ] The diff shows the new part appended, and in earlier parts only dated
      corrections (PROC-5).
