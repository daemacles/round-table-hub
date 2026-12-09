---
name: fix-escaped-defect
description: Handle a bug that got past the project's checks - find the gap it came through, add the check that catches that kind of bug and see it fail, then fix the bug and record what was found. Use when a review, a user or a running system finds a bug that the tests, build and linters passed; when the user asks why the tests missed something, asks for a root-cause analysis or post-mortem of a defect, or says a fix keeps coming back. Not for a test that fails during ordinary development - that check already works.
---

<!-- dexiotites:managed. The dexiotites installer owns this file and replaces it
on update. An edit made here is reported as a conflict and stops the update.
To change this skill for this project alone, copy its folder under another
name and edit the copy; the installer's --no-skill option leaves this one
out. To change this file for every project, report it: see section 12 of
docs/SOFTWARE-ENGINEERING.md. -->

# fix-escaped-defect

A defect has escaped when a person or a running system finds a bug that the
project's checks passed. The bug came through a gap. Fixing only the bug leaves
the gap open, and the next bug of the same kind comes through it. This skill
closes the gap first and fixes the bug second.

It carries out the rule in `docs/SOFTWARE-ENGINEERING.md` section 7. A project
that also has `docs/AGENTIC-ENGINEERING.md` follows that guide's section 5 as
well, where this skill says so.

Requirement IDs (PROC-n, GAP-n and so on) let the work be checked against this
skill. "Must", "should" and "may" are used in their RFC 2119 senses. When
requirements conflict, decide in this order: how to work (PROC) > the gap
(GAP) > the fix (FIX) > the record (REC).

## Procedure

1. **Reproduce the defect.** Make the wrong behaviour happen, by the smallest
   route you can find. If you cannot reproduce it, say so and stop: a gap cannot
   be closed around a bug nobody can show.
2. **Confirm that it escaped.** Run the project's checks on the code as it
   stands. If a check already fails because of this defect, it did not escape:
   fix it in the ordinary way and do not continue with this skill.
3. **Classify the defect twice** (GAP-1, GAP-2): where it entered, and which
   check should have caught it.
4. **Name the class.** State, one level more generally than the bug itself, what
   kind of mistake this is, so that the same sentence would cover the next one.
   "The parser drops the last record when the file has no final newline" becomes
   "input without a trailing delimiter".
5. **Look for siblings.** Search the code for other places with the same kind of
   mistake. List what you find. Do not fix them yet.
6. **Correct the spec first, if the spec was the cause.** When the defect
   entered through an unclear or missing requirement, update the requirement
   before any code. In a project with `docs/AGENTIC-ENGINEERING.md`, also follow
   its section 5, step 3.
7. **Write the check for the class** (GAP-3): a test, a lint rule or an
   assertion.
8. **See it fail** (GAP-4). Run the new check against the unfixed code. It must
   fail, and for the right reason.
9. **Decide about siblings.** If the new check also fails on siblings from step
   5, or you found siblings it does not cover, tell the user what you found and
   ask whether to fix them in this piece of work. Then stop and wait for the
   user's reply.
10. **Fix the defect** (FIX-1 to FIX-3), and any siblings the user agreed to.
11. **Run every check after the last edit.** The new check passes, and so does
    everything that passed before.
12. **Record and report** (REC-1 to REC-3).

## Requirements

### How to work (PROC)

- PROC-1: The steps MUST run in the order given. In particular, the check is
  written and seen to fail before the fix is made.
- PROC-2: The work MUST stay on the defect the user named and its class. Other
  problems noticed on the way are reported, not fixed.
- PROC-3: When a step cannot be done, say which and why, and ask the user how to
  go on. Then stop and wait for the user's reply. Do not skip the step silently.

### The gap (GAP)

- GAP-1: State where the defect entered, as one of: an unclear or missing
  requirement; a design decision; a slip in writing the code; a mismatch at a
  boundary between modules, languages or systems; the environment or
  configuration; a test that was itself wrong.
- GAP-2: State which check should have caught it, and why it did not, as one of:
  no check covered the case; a check covered it but asserted too little; a check
  was tied to internals and passed for the wrong reason; a check existed but was
  skipped or not run; only a person could have seen it.
- GAP-3: The new check MUST catch the class named in step 4, not only the
  instance. A test that repeats the bug report's exact input and nothing else
  does not meet this.
- GAP-4: The new check MUST be seen to fail on the unfixed code. If it cannot be
  made to fail, it does not catch the defect: revise it.
- GAP-5: When no mechanical check can catch the class, say so plainly. Add the
  case to whatever a person reviews, such as a review checklist or an acceptance
  step in the spec. Do not write a check that only appears to cover it.

### The fix (FIX)

- FIX-1: The fix MUST address the cause found in GAP-1, not the symptom.
- FIX-2: The fix MUST NOT weaken, skip or delete any existing check, raise a
  timeout or add a retry in order to pass.
- FIX-3: The fix MUST NOT change behaviour outside the defect and the agreed
  siblings.

### The record (REC)

- REC-1: The commit message MUST state, in a few lines: where the defect
  entered, which check missed it and why, the class, and the name of the new
  check. It MUST say that the new check was seen to fail before the fix.
- REC-2: The report to the user MUST give the same four facts, the results of
  the checks run after the last edit, the siblings found and what was done about
  each, and anything left unverified.
- REC-3: When the project keeps a retrospective or a defect log, the report
  SHOULD say that this defect is worth an entry there. Do not write the entry
  unless asked.

## Latitude

These are yours to choose:

- The kind of check: a unit test, a property-based test, a lint rule, a type, a
  runtime assertion. Prefer the one that fails earliest and reads most plainly.
- One commit or two. One commit holding the check and the fix keeps every commit
  passing. Two commits show the failing check in history. Follow the project's
  custom if it has one.
- How far to search for siblings. A search of the files that share the faulty
  pattern is enough; a full audit is a separate task.

## Not part of this skill

- A test that fails during ordinary development. That check works; fix the code.
- A hunt for unrelated bugs (PROC-2).
- Blame. The record says where the defect entered and what missed it, not who.
- A refactoring of the area around the defect.

## Checklist before reporting

- [ ] The defect was reproduced, and the project's checks were seen to pass on
      the defective code (steps 1 and 2).
- [ ] The entry point and the missed check are each named from the lists (GAP-1,
      GAP-2).
- [ ] The new check covers the class, and was seen to fail on the unfixed code
      (GAP-3, GAP-4).
- [ ] No existing check was weakened (FIX-2).
- [ ] Every check was run after the last edit, and the results are in the report
      (step 11, REC-2).
- [ ] The commit message holds the four facts (REC-1).
- [ ] Siblings are listed, with what was done about each (REC-2).
