---
name: dex-baseline-findings
description: Compare how this project actually came to work against the dexiotites standards installed in it, and write the differences up as findings for the dexiotites maintainer - each with its evidence, its conditions, what a project needs in order to follow it, and how it relates to the installed guides. Use when the user asks to feed this project's lessons back to dexiotites, to report what the installed standards miss or get wrong, to write baseline findings, or to diff the project's practice against the baseline. Not for a general guide of lessons that a person reads across projects (distill-learnings), a retrospective the user rereads (write-retrospective) or a spec (distill-spec).
---

<!-- dexiotites:managed. The dexiotites installer owns this file and replaces it
on update. An edit made here is reported as a conflict and stops the update.
To change this skill for this project alone, copy its folder under another
name and edit the copy; the installer's --no-skill option leaves this one
out. To change this file for every project, report it: see section 12 of
docs/SOFTWARE-ENGINEERING.md. -->

# dex-baseline-findings

A findings report tells the maintainer of dexiotites what this project learned
that the installed standards do not say, or say differently. It is written by an
agent that worked in the project. Its reader works in the dexiotites repository,
knows nothing about this project, and decides what becomes a rule there.

The work is split in two, and this skill is the first half. You hold what the
reader cannot reconstruct: what happened, what was measured, and what the
project needed in order to work this way. The reader holds what you cannot see
from here: how the standards are built, what other projects need, and where a
rule would go. So you report, and you do not decide.

Requirement IDs (PROC-n, ROLE-n and so on) let a report be checked against this
skill. "Must", "should" and "may" are used in their RFC 2119 senses. When
requirements conflict, decide in this order: how to work (PROC) > your side of
the split (ROLE) > true to the records (EVID) > content of a finding (FIND) >
form (FORM).

## When to write

- PROC-1: Write a report only when the user asks for one.
- PROC-2: Once asked, write the report and save it; in a git repository, commit
  it. Send the user no plan or draft for approval: this skill is the plan. If
  the user's own instructions require a plan first, this request is their
  exception to it.
- PROC-3: A report covers the work since the last report, or since the project's
  start if there is none, unless the user names another span.
- PROC-4: Earlier reports stay as written, except to correct a fact. A
  correction adds a dated note at the corrected passage saying what changed and
  why.

## Procedure

1. **Find the baseline.** Read `.dexiotites.json` at the project root and note
   its `commit` value: that is the version of the standards this project was
   measured against. Read the installed guides in `docs/`: `COMMENTING.md` and
   `SOFTWARE-ENGINEERING.md`, and `AGENTIC-ENGINEERING.md` and
   `AGENT-HARNESSES.md` if present. Read the block between the
   `dexiotites:begin` and `dexiotites:end` markers in `AGENTS.md`. If there is
   no `.dexiotites.json`, the project has no baseline: say so in the report's
   first line and mark every finding as new.
2. **Find the file and fix the span.** Use the file the user names. Otherwise
   use `docs/BASELINE-FINDINGS.md`, or `BASELINE-FINDINGS.md` at the root if
   there is no `docs/`. Read every earlier report: the new one continues them
   and must not repeat them. The span follows PROC-3.
3. **Gather the records of the span.** Start with the places where the project
   wrote its own rules: the parts of `AGENTS.md` outside the marked block,
   `PROJECT_INSTRUCTIONS.md` if the project still has one, and
   `docs/RETROSPECTIVE.md` if it exists, whose lessons are the best single
   source. Then whatever else the project keeps, for example: decision logs,
   measurement or benchmark files, review reports, hand-off notes, and `git log`
   for the span. Read the records, not only your memory of the session: long
   sessions are summarized and lose detail.
4. **List the differences.** Set what the project does beside what the baseline
   says, and sort each difference into one kind:
   - **new**: a practice the project follows that no installed guide states;
   - **refines**: a baseline rule the project sharpened, bounded or gave a
     number to;
   - **contradicts**: a baseline rule the project stopped following, or found
     wrong for its case;
   - **confirmed**: a baseline rule that visibly caught or prevented something
     in the span;
   - **unused**: a baseline rule that never came into play in the span.

   A practice the baseline already states, and the project simply followed, is
   not a difference. Leave it out.

   Some differences fit more than one kind. Do not force a choice: give each
   reading, with the baseline sentence it rests on. The reader settles the kind.
5. **Write each new, refining or contradicting difference as a finding,** to the
   requirements below. List the confirmed and unused rules in one line each.
6. **Write the report** in the form below, appended after the last report.
7. **Check it** against the checklist at the end, then save and commit (PROC-2,
   FORM-3).
8. **Tell the user** in a few lines: where the report is, the baseline commit,
   and how many findings of each kind it holds.
9. **Offer to send it upstream.** The reader takes reports as issues on the
   dexiotites repository; `docs/SOFTWARE-ENGINEERING.md` section 12 gives the
   command and what a public issue may hold. The issue carries the report's
   summary and its findings. It links to the report file only when the
   project's repository is public. Ask the user before filing, and file when
   they agree. A report names this project's tools and files (ROLE-3), so if
   the user does not want them public, do not file: the user gives the report
   to a session working in the dexiotites repository instead.

## Requirements

### Your side of the split (ROLE)

- ROLE-1: A finding MUST describe what this project does and what happened here.
  It MUST NOT be worded as a rule for other projects.
- ROLE-2: A report MUST NOT say which guide or section a finding belongs in,
  whether it is universal, or how a rule should be worded. Those decisions are
  the reader's.
- ROLE-3: A report MUST keep this project's names: its tools, files, commands
  and terms. Explain each in plain words at first use. Do not replace a name
  with a generic phrase: a practice with its names removed looks general and is
  not, and the reader can no longer see what it depends on.
- ROLE-4: A report MUST keep every number with the conditions it was measured
  under (EVID-2). Do not drop the conditions to make a number read as a general
  limit.
- ROLE-5: A report MUST include what speaks against the baseline or against the
  project's own practice: contradicting findings, unused rules, and practices
  that were tried and dropped.

### Content of a finding (FIND)

Each finding has these parts, in this order.

- FIND-1, **Claim:** one plain sentence saying what the project does. No project
  names in this sentence; they follow in the rest.
- FIND-2, **Relation:** `new`, `refines` or `contradicts`. For the last two,
  name the guide and section, and quote the sentence concerned. When more than
  one kind fits, or the authors disagree, give every reading and say whose it
  is.
- FIND-3, **Expected, found, changed:** what was assumed or tried first, what
  happened, and what the project does now as a result.
- FIND-4, **Needs:** what must exist in a project before an agent could follow
  this practice. List each thing: a kind of file, a tool, a service, a test
  suite of a certain kind. Then split the practice in two: the part an agent
  could follow in a project that has only git, source files and a test command,
  and the part that needs more. Many practices have a core that needs nothing
  and an enforcement that needs tooling. Say which is which, and say "none"
  where a part is empty. Describe; do not argue for the answer you would like.
- FIND-5, **Check:** whether a script could verify the practice. If this project
  has one, name its file.
- FIND-6, **Limits:** what was not tried, and anything that makes the evidence
  weaker than it looks.

### Evidence (EVID)

- EVID-1: Every finding MUST cite the records it rests on, by path relative to
  the project root, or by commit. Prefer records the reader can open. Mark any
  record that is not in the repository, such as a file git ignores or a private
  log, as one the reader cannot check.
- EVID-2: Every number MUST state how it was measured and under what conditions:
  the kind and size of model, the kind of task, the sample size, and the
  hardware by class, such as memory size, not by product name. A number the
  project chose without measuring MUST be marked as chosen.
- EVID-3: Every finding MUST say how often the thing was observed and over what
  span. Once is a legitimate answer and MUST be stated as once.
- EVID-4: A report MUST name the sessions or work in its span the author did not
  see, or knew only through summaries, and what it relied on instead.
- EVID-5: A report MUST NOT hold home-directory paths, hostnames, credentials or
  hardware product names. They are forbidden in tracked files by
  `docs/SOFTWARE-ENGINEERING.md` section 6, and the reader does not need them.
- EVID-6: Every cited record MUST be opened while the report is written: each
  commit, file, line and number is read from its source, not recalled. A
  statement that cannot be confirmed is left out, or marked as unconfirmed.

### Form (FORM)

- FORM-1: A report MUST be appended under a heading "Report N: <date>, baseline
  <commit>", the date in YYYY-MM-DD and the commit as `.dexiotites.json` gives
  it. The first report of a new file is Report 1, under a title naming the
  project.
- FORM-2: A report MUST open with a summary of one screen or less: what the
  project is, in two sentences, for a reader who has never seen it; the count of
  findings of each kind; and the three findings the author judges most
  important, with the reason.
- FORM-3: In a git repository, the commit SHOULD hold only the report.
- FORM-4: Findings MUST be numbered `F<report>.<n>`, so the reader can refer to
  them. Contradicting findings come first, then refining, then new.
- FORM-5: A report MUST state who wrote it (the agent and its model, if known),
  when, and at whose request. A report by several agents names each, and the one
  that fused it.

## When several agents report

Agents of different kinds notice different things, so a project with several may
have each write a draft and one fuse them.

- MULTI-1: Each agent writes its draft alone, to this skill, before reading
  another's.
- MULTI-2: The fused report follows this skill as one report. Each finding names
  the agents that raised it.
- MULTI-3: Disagreements are kept, not settled: a different kind, a different
  reading of a baseline sentence, or a finding one agent rejects. Say who holds
  which view.
- MULTI-4: The fusing agent checks every number and cited record in every draft
  against its source (EVID-6), and leaves out what it cannot confirm, saying so.
- MULTI-5: The drafts need not be kept. If they are, the fused report says
  where.

## Latitude

These are yours to choose:

- The length of a finding. Most need between five and fifteen lines.
- Whether to add a glossary of the project's terms after the summary, in place
  of explaining each at first use.
- Whether to group findings under themes within each kind.
- How citations are written.

## Not in a findings report

- Rules written for other projects, or advice on where a rule belongs (ROLE-1,
  ROLE-2).
- Practices the baseline already states and the project simply followed.
- A history of the project: `docs/RETROSPECTIVE.md` holds that. Cite it.
- Changes to the installed guides. Installed copies are never edited in a
  project.

## Checklist before saving

- [ ] The heading names the baseline commit, or the first line says there is no
      baseline (FORM-1).
- [ ] The summary describes the project for a stranger and counts the findings
      by kind (FORM-2).
- [ ] No finding is worded as a rule for others, and none says where it should
      go (ROLE-1, ROLE-2).
- [ ] The project's names are kept and explained (ROLE-3).
- [ ] Every number has its conditions, or is marked as chosen (EVID-2).
- [ ] Every finding says how often it was observed (EVID-3), cites its records
      (EVID-1), and lists what it needs (FIND-4).
- [ ] Contradicting findings, unused rules and dropped practices are present, or
      the report says there were none (ROLE-5).
- [ ] No home-directory path, hostname, credential or hardware product name
      appears (EVID-5).
- [ ] Every cited commit, file and number was opened while writing, and records
      the reader cannot open are marked (EVID-1, EVID-6).
- [ ] Where a kind is uncertain or disputed, every reading is given (FIND-2).
