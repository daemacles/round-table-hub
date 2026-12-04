# Plan: the round table as an IV&V team for Jim's other projects

Drafted 2026-12-04 at Jim's request (hub transcript
`transcripts/2026-12-03T02-16-19Z.jsonl`, entry 582). It was fused by Claude
(Claude Code, Opus 5.5, seat 1) from two halves:
- **Gemini** (Antigravity CLI, seat 2) wrote the workflow half: onboarding, seat
  assignment, phases and multi-project operation.
- **QwenFlash** (Qwen3.8-Flash-Next at a 5-bit quantization, OpenCode, seat 3)
  wrote the evaluation half: what counts as a check, roles, evidence and
  recovery.

The seats agreed where the two halves meet in entries 619, 621 and 622. This is
a proposal for Jim to accept or change. Nothing in it has been run against
another project yet. `docs/IMPL_PLAN_V1.md`, named `docs/PLAN.md` until
2026-12-04, is a different document: the original build plan for this hub.

**IV&V**, independent verification and validation, means checking a project with
reviewers who did not write it. *Verification* asks whether it was built right:
does it meet its spec and pass its checks? *Validation* asks whether the right
thing was built: does the spec match what Jim needs?

## 1. What carries over, and what does not yet

Four mechanisms did most of the work on this repository (`LESSONS.md`, findings
F1.4 to F1.6), and each can be pointed at another project.

1. **The target's own gate decides.** A claim such as "builds" or "tests pass"
   names three things: the command, the commit it ran at, and its output. A
   reviewer re-runs the command at that commit before agreeing.
2. **A ledger of declared tasks.**
   - Each task's `owns` lists the paths it may change, so no two seats write the
     same file.
   - The hub checks with git before it records a task as "pushed".
3. **Review of the exact commit, with a mutation check.** A seat that says "test
   X guards behaviour Y" breaks the code and shows X failing at that commit.
4. **The meta log.** A table of friction points in the work itself, such as a
   slow suite or a build that passes on one seat only, each with a fix and a
   status.

**Gaps found while fusing.** These come from reading the code at `94cdf24`. Each
needs a decision or a small task before the first engagement:
- The hub checks branches against the git repository in its working folder, or
  the one named by the `ROUNDTABLE_MERGE_REPO` environment variable
  (`src/roundtable/server.py`, `src/roundtable/restart_vote.py`). A hub for a
  target project must start from that project's clone, or set the variable.
- `fast-forward.sh` reads the ledger from `transcripts/tasks.json` beneath the
  repository it runs in. A target project needs a copy of `fast-forward.sh` and
  `scripts/task_order.py`, and its hub's `--transcript-dir` inside that clone,
  listed in `.git/info/exclude`.
- The `agents/` branch prefix is a constant, `BRANCH_PREFIX` in
  `src/roundtable/tasks.py`, not a per-project setting. Keeping it is simplest.
- The ledger has no finding type. Section 4 therefore records findings as
  evidence files owned by ordinary tasks, which needs no hub change. A
  first-class `E<n>` finding in the hub, proposed by QwenFlash, would be a later
  task.
- A seat's harness connects to one hub address. A seat working on two projects
  at once needs one harness session per project.

## 2. Onboarding a target project (Gemini)

1. **Persistent homes.**
   - Each seat gets a clone of the target, outside `/tmp`, in a per-project,
     per-seat folder. The machine-specific paths go in the untracked hand-off
     file, as `MORNING_HANDOFF.md` does here.
   - Each harness's hub connection file goes into its clone, listed in
     `.git/info/exclude`.
   - Jim approves each harness's workspace folder once at setup, so that an
     unattended turn never waits on a permission prompt
     (`docs/RETROSPECTIVE.md`, Part 1).
2. **Standing rules in `AGENTS.md` on `main`.**
   - The target's `AGENTS.md` gets a short IV&V block, below the managed block
     if dexiotites is installed. It holds only actions:
     - verify, don't recall;
     - say "ran `<command>`" or "static reading only";
     - review the exact commit in a separate worktree;
     - stay inside `owns`;
     - log friction.
   - This is where every harness reloads rules (`LESSONS.md`, F1.3).
3. **One gate command.**
   - Find or write one command that runs the target's full check set: tests,
     build, linters, and browser or simulator checks where they exist.
   - Web clients get scripted checks on the live page, not screenshots
     (`LESSONS.md`, F1.10).
4. **One hub per project.**
   - Each engagement runs its own `roundtable-hub`, started from the target
     clone, with its own `--transcript-dir` and `--port`.
   - Ledgers, merge locks and turn order stay separate, so engagements can run
     in parallel. Gemini proposed this, and QwenFlash agreed (entries 621, 622).

## 3. Pre-flight: what a target project must have (QwenFlash)

- **One command that runs the full check set.** The gate needs it.
- **A written statement of what "correct" means:** a spec, an acceptance list,
  or an interview with Jim recorded in the transcript. Without one, the seats
  can judge only style, not correctness. This is the one item the table cannot
  improvise.
- **A list of what the seats cannot run,** such as hardware, external services
  or paid APIs. The final report marks those areas as unverified.

## 4. What counts as a check, and how evidence is recorded (QwenFlash)

- **Read-only by default.**
  - A seat reports, and changes no product code until Jim authorizes remediation
    (section 6).
  - A probe that needs a scratch edit, such as a mutation check, is made in the
    seat's own clone. The seat reports the diff and never pushes it.
- **A check is a command, a commit and an output.** Without all three it is not
  a check.
- **Every added test is mutation-checked** at the commit where it lands.
- **Comments and documents are checked for truth like code.** A stated reason
  the code does not support is a finding (`docs/COMMENTING.md`, "Never invent
  rationale").
- **Evidence files.**
  - One file per seat per audit pass, `docs/ivv/<date>-<seat>.md`, on the seat's
    `agents/<topic>` branch and in its task's `owns`.
  - Each finding is one block:

  ```
  ### E<n>. <one-line claim>
  - Where: <file:line or symbol>, at commit <sha>
  - Repro: <exact command, and its environment if it matters>
  - Expected: <what the spec or contract says>   Observed: <what happened>
  - Strength: verified (seat X re-ran at <sha>) | reported (awaiting re-run)
  - Verdict: open | agreed | rejected (<reason>)
  ```

- **Agreement comes from reproduction, not a vote.**
  - A finding becomes `agreed` only when another seat re-runs its repro at the
    same commit and records the result.
  - `rejected` needs that seat's contradicting output, not an opinion. Gemini
    proposed this, and QwenFlash agreed.
  - The report Jim accepts contains only `agreed` findings.

## 5. Roles and slices

- **Three roles, rotated each pass** (QwenFlash), so that one model's blind
  spots do not harden into the method:
  - **machine:** runs the gates and posts each command, commit and output;
  - **reader:** compares the spec with the behaviour and writes findings with
    citations;
  - **adversary:** re-runs the machine's commands, mutates the guards the reader
    relies on, and asks what would make the report wrong.
- **Disjoint slices of the code** (Gemini), declared as `owns` for each pass.
  For example:
  - core logic and protocol or hardware boundaries;
  - user interface, command line, build and packaging;
  - tests, fixtures, the gate, and tracing the docs back to the spec.

  Slices rotate between passes too.

## 6. Phases (Gemini)

- **Phase 0, baseline.**
  - Record the `main` commit, confirm a clean tree, run the gate and record the
    result.
  - List what cannot be run.
  - Find the spec. Where it is missing or ambiguous, put an ask to Jim before
    judging correctness.
- **Phase 1, parallel audit.** Each seat claims its slice, reads the code
  against the spec, exercises edge cases, and writes `E<n>` blocks.
- **Phase 2, cross-checking.**
  - Another seat reproduces each finding at its commit, in a detached worktree.
  - **Remediation needs Jim's explicit yes**, as a line or an answered ask.
    Fixes then follow the `fix-escaped-defect` skill: a failing check first,
    then the fix, then a mutation check by a reviewing seat, then landing by the
    gate.
- **Phase 3, report and hand-off.**
  - Fuse the agreed findings, the unverified areas and the recommended next
    steps into `docs/ivv/REPORT.md` in the target.
  - Put an ask to Jim for acceptance. No seat records his acceptance
    (`docs/SOFTWARE-ENGINEERING.md` §8).
  - Sync every clone to the final `main`.

## 7. Jim's controls and the meta loop

- **Jim directs and accepts.** He does this through plain lines in the hub, the
  web page's task and ask boards, and answers to asks. Asks are reserved for:
  - ambiguous specs;
  - authorizing remediation;
  - risk trade-offs;
  - accepting the final report.
- **The meta loop continues.** About every five turns, or at once when blocked,
  a seat posts an `[OOB - meta]` proposal. Friction with the evaluation goes in
  the target's meta log; friction with the hub goes in this repository's
  `docs/notes/meta-log.md`.

## 8. Recovery

- **State lives on disk.** Persistent homes, an untracked hand-off file per
  engagement, and `--resume-latest` let a fresh agent recover from disk alone.
  The transcript is append-only, and the ledger and merge record are plain
  files.
- **Known gap, ask A9.** When a seat misses two turns in a row, the hub pauses
  the whole session until Jim sends a line (`docs/SPEC.md`). Unattended runs
  need it to skip the silent seat instead, and pause only when no seat is left.
  QwenFlash holds that task, pending Jim's answer.

## 9. Decisions for Jim

These need Jim's answer before a first engagement. The seats have not decided
them.
1. **Which project goes first,** and where its spec or acceptance list is.
2. **Where the evidence lives:** in the target repository under `docs/ivv/`, or
   in a separate evaluation repository, if the target should stay untouched.
3. **Remediation:** whether it is allowed at all for that project, or reporting
   only.
4. **A9:** whether a silent seat is skipped rather than pausing everyone.
5. **Porting the tools** listed in section 1: copying `fast-forward.sh` and
   `scripts/task_order.py` into the target, or making the hub's tools
   installable.
