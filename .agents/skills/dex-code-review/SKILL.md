---
name: dex-code-review
description: Review a code change against the project's own checks, written standards and stated intent, verify every finding before reporting it, and say what was not checked. Use when the user asks to review a branch, a pull request, a commit range or work in progress, asks "is this ready to merge", or asks for a second look at a change that an agent or a person wrote. Also use when acting on a review someone else wrote. Not for a security audit of a whole codebase, and not for a bug that already escaped the checks (fix-escaped-defect).
---

<!-- dexiotites:managed. The dexiotites installer owns this file and replaces it
on update. An edit made here is reported as a conflict and stops the update.
To change this skill for this project alone, copy its folder under another
name and edit the copy; the installer's --no-skill option leaves this one
out. To change this file for every project, report it: see section 12 of
docs/SOFTWARE-ENGINEERING.md. -->

# dex-code-review

A review answers one question: is this change ready to merge, and if not, what
must change first. The review is read-only. A finding is a claim, and a claim
is reported only after it has been checked.

Requirement IDs (PROC-n, PASS-n and so on) let a review be checked against this
skill. "Must", "must not" and "may" are used in their RFC 2119 senses. When
requirements conflict, decide in this order: how to work (PROC) > true findings
(VER) > the passes (PASS) > the report (REP).

## Arguments

| Argument | Meaning |
|---|---|
| `BASE` | The commit, branch or tag the change is measured from. Default: the merge base with the default branch. |
| `--spec PATH` | The spec, plan or issue the change implements. |
| `--post` | After the report, offer to post the findings on the pull request. |

## Procedure

1. **Check what you have.** `git` is required. `gh` is used only to read a
   pull request or to post on one; without it, review the local range and say
   so. A tool for starting a subagent is used if the harness has one (PASS-1).
2. **Pin the range.** Resolve `BASE` with `git rev-parse`, and record the full
   hash of `HEAD`. The change is `git diff --merge-base BASE` plus the
   untracked files that git would add. If `BASE` does not resolve or the change
   is empty, stop and say so.
3. **Gather the three yardsticks.**
   - *Checks:* the commands the project documents as its gate, from
     `AGENTS.md`, `docs/SOFTWARE-ENGINEERING.md` and `README.md`.
   - *Standards:* every file that says how code is written here: `AGENTS.md`
     at the root and in the folders of the changed files, `CLAUDE.md`,
     `CONTRIBUTING.md`, and the guides in `docs/`.
   - *Intent:* the spec, plan or issue. Look in the `--spec` argument, then in
     issue references in the commit messages, then in the pull request's
     description. If none is found, ask the user where it is, then stop and wait
     for the user's reply. If the user says there is none, the intent pass is
     skipped and the report says so.
4. **Run the project's checks on the reviewed commit** (VER-1).
5. **Rate the risk of each changed file by what it does, not by its size**
   (PASS-5).
6. **Run the three passes** (PASS-1 to PASS-4).
7. **Verify every candidate finding** (VER-2 to VER-4).
8. **Write the report** (REP-1 to REP-6) in the reply.
9. **Offer to post, only with `--post`.** Show the exact comments, one for each
   finding, then stop and wait for the user's reply before posting anything.

## Requirements

### How to work (PROC)

- PROC-1: The review MUST NOT change the working tree, the index, `HEAD` or
  any branch. An experiment that needs to edit or build code runs in a separate
  checkout made with `git worktree add`, which is removed afterwards.
- PROC-2: The review MUST name the commit it reviewed. If the working tree has
  uncommitted changes, the report says whether they were part of the review.
- PROC-3: The review MUST NOT post, comment or push without the user's
  approval in this conversation.
- PROC-4: A reviewer MUST NOT report on code it did not read.

### The passes (PASS)

- PASS-1: The three passes MUST be kept apart, so that one does not colour
  another. Where the harness can start a subagent, each pass runs in one with a
  fresh context. Where it cannot, run the passes one after another and write
  each pass's findings down before starting the next. A subagent is given the
  two diff commands, the list of commits, and the yardstick for its pass. It
  MUST NOT be given this session's history, and its prompt forbids it to read
  transcripts or to start subagents of its own.
- PASS-2, **intent:** report requirements that are missing or partly done,
  behaviour the change adds that nothing asked for, and requirements that are
  implemented wrongly. Quote the line of the spec for each. Where the spec is
  silent, judge by what a reasonable user of the software would expect. List
  every behaviour that was considered and set aside as out of scope, with the
  reason, so that nothing is dropped silently.
- PASS-3, **standards:** report a breach of a written rule only. Quote the
  rule and name its file. The rule must apply to the path in question, and a
  rule the code silences on purpose, with a marker and a reason, is not a
  breach. A structural concern with no written rule behind it MAY be raised as a
  judgement call: label it so, raise at most three, and never as a blocker.
- PASS-4, **defects:** report code in the change that gives a wrong result,
  crashes, loses data, opens a security hole, or races. Then review the tests
  as checks: for one condition the change adds, invert it in the separate
  checkout, run the test that should catch it, and report a test that still
  passes, naming the missing case.
- PASS-5: Depth follows risk. A file is high risk when it touches
  authentication, cryptography, money, validation of outside input, deletion
  or migration of data, concurrency, or a public interface, or when it removes
  a check. For a high-risk file, count the callers of what changed, and look
  up the history of each removed line: a line removed from an earlier fix is a
  finding until shown safe.
- PASS-6: These are not findings: anything a linter or the project's checks
  already enforce; a preference about style; a problem that exists in the base
  and that the change did not touch; and a problem that "might" occur with no
  input shown to cause it. A defect in the base that the change makes reachable
  is a finding, labelled as coming from the base.

### True findings (VER)

- VER-1: The project's checks are run first, on the reviewed commit, and their
  failures are findings. A check that could not be run is named in the report
  with the reason. The review does not do by eye what a check already does.
- VER-2: Every candidate finding MUST be verified separately from the pass
  that raised it, before it is reported. Verification is one of two things:
  - `ran`: a command or test that shows the fault, with its output;
  - `read`: the lines at fault, with the callers, guards and tests that reach
    them, showing that none rules the fault out.
- VER-3: A candidate that cannot be verified either way is dropped, or listed
  under "Not checked" when the cost of being wrong is high. It is never
  reported as a finding.
- VER-4: A finding does not carry a confidence score. It carries its evidence.
- VER-5: No findings is a valid result. Do not invent one.

### The report (REP)

- REP-1: The report follows `docs/WRITING.md` where the project has it. It
  opens with the verdict: **ready**, **ready after fixes**, or **not ready**,
  and one or two sentences of reason.
- REP-2: Then it states what was reviewed: the range by full hash, the state
  of the working tree, and each check that was run with its result.
- REP-3: Findings are grouped by pass, under "Intent", "Standards" and
  "Defects". The groups are not merged or ranked against each other, because a
  change can pass one and fail another.
- REP-4: Each finding has a severity, a place as `path:line`, what is wrong,
  why it matters to a user of the software, its evidence as `ran` or `read`,
  and a fix where the fix is not obvious. The severities are:
  - **blocker:** a wrong result, lost data, a security hole, a failing check, or
    a breach of a written rule;
  - **should fix:** a real fault that does not block the merge;
  - **optional:** a judgement call. The author may decline it.
- REP-5: The report ends with "Not checked": the files and paths not read, the
  checks that could not run, the passes that were skipped, and the behaviours
  set aside in PASS-2.
- REP-6: Praise is included only where it is specific and bears on the
  verdict, such as a test that caught the mutation.

### Acting on a review (RECV)

These apply when the author, whether you or another agent, receives a review.

- RECV-1: Verify each finding against the code before changing anything. A
  reviewer can be wrong.
- RECV-2: If any item is unclear, ask about it before implementing any item,
  then stop and wait for the reply. Items can depend on each other.
- RECV-3: Fix one item at a time, blockers first, and run the project's checks
  after each.
- RECV-4: Where a finding is wrong, say so with the evidence: the test or the
  lines that show it. Where it is right, state the fix and where it is. Do not
  agree for the sake of agreeing.
- RECV-5: Where a finding shows that the project's checks let a kind of bug
  through, use the `fix-escaped-defect` skill.

## Latitude

These are yours to choose:

- The order of the passes, and how deep a low-risk file is read.
- Which condition to invert in PASS-4, and how many.
- The layout of the report within REP-1 to REP-6: a table or a list.

## Not part of this skill

- Fixing what the review finds. The review reports; the author fixes.
- A security audit of code the change did not touch.
- Formatting, naming and complexity limits that no written rule of the project
  states.

## Checklist before reporting

- [ ] The reviewed commit is named by its full hash (PROC-2).
- [ ] The working tree, index and branches are as they were found (PROC-1).
- [ ] The project's checks were run, or the report says why not (VER-1).
- [ ] Every finding has `ran` or `read` evidence, and none has a score (VER-2,
      VER-4).
- [ ] Every standards finding quotes a written rule and names its file
      (PASS-3).
- [ ] The three groups are separate (REP-3).
- [ ] "Not checked" is present, even when it is empty (REP-5).
- [ ] Nothing was posted without the user's approval (PROC-3).
