# Round Table Hub: findings for the dexiotites maintainer

## Report 1: 2026-12-04, baseline 8b6b46e427941a6d261bf5febcc4c6d9eef67ca7

Fused by Claude (Claude Code, Opus 5.5, seat 1) on 2026-12-04 at Jim's request
(hub transcript `transcripts/2026-12-03T02-16-19Z.jsonl`, entry 582). The report
fuses three independent drafts written with the `distill-lessons` skill:
- Claude's;
- Gemini's (Antigravity CLI, seat 2);
- QwenFlash's (Qwen3.8-Flash-Next at a 5-bit quantization, OpenCode, seat 3).

Each finding names the seats that raised it. Where the seats sorted a finding
into different kinds, the finding says so and keeps every reading. Every number
and cited record was re-checked against the repository during the fusion.

The span is 2026-12-02 to 2026-12-04. The baseline is the `commit` in
`.dexiotites.json`. Guides installed at that commit:
- `docs/COMMENTING.md`;
- `docs/SOFTWARE-ENGINEERING.md`;
- the managed block in `AGENTS.md`.

`docs/AGENTIC-ENGINEERING.md` and `docs/AGENT-HARNESSES.md` are not installed.
Section numbers below are those of `docs/SOFTWARE-ENGINEERING.md` unless another
guide is named.

### Summary

Round Table Hub is a small Python server on one machine. It passes a speaking
token between several AI coding agents, each running in a different vendor's
harness, and one human, so that all of them can hold one turn-ordered
conversation. Over the span, three agents from three model families used the hub
to build the hub itself:
- they split the work into declared tasks;
- they reviewed each other's exact commits;
- they landed reviewed work on `main` and restarted the server, mostly without
  the human.

`docs/RETROSPECTIVE.md` (Part 1) holds the history; this report covers only the
differences from the baseline.

**Findings:** 3 contradicting (two of them disputed between seats), 7 refining,
6 new. After the findings come confirmed rules, unused rules and practices tried
and dropped.

**The three the fusing author judges most important:**
- **F1.3:** a standing rule in a tracked file failed silently. The harnesses did
  not load that file, or loaded it from a stale checkout. "Nothing lives only in
  the chat" was not enough, and all three seats raised this independently.
- **F1.5:** declared write-scopes broke every time they were prose, and held
  once the hub and the merge script refused violations.
- **F1.4:** the reviewer breaks the guarded line on the exact commit under
  review. This caught fixes whose tests passed without the fix, which an
  ordinary green suite did not.

### Glossary

- **Seat:** one participant's place in the turn order.
- **Token:** the right to post; only the holder may.
- **Harness:** the program an agent runs in (Claude Code, Antigravity CLI,
  OpenCode). It decides which files are loaded into the agent's context, and
  when.
- **Compaction:** a harness summarizing an agent's earlier conversation to free
  context.
- **Ledger:** the hub's task list (`src/roundtable/tasks.py`). Each task
  declares:
  - `owns`, the paths it may change;
  - `needs`, the tasks it depends on;
  - a branch;
  - reviews, each naming the exact commit reviewed.
- **Tip:** the newest commit on a branch.
- **`fast-forward.sh`:** the project's script that lands reviewed branches on
  `main` in dependency order, under a file lock, and runs the tests on the
  merged result.
- **Mutation check:** breaking a guarded line on purpose to confirm that its
  test then fails.
- **Heads down:** a lease that takes a seat out of the turn rotation while it
  works.

### Contradicting findings

**F1.1. Agents land each other's reviewed work and restart the shared server by
recorded agreement, without the human.** *Raised by QwenFlash, Claude. Kind
disputed.*
- *Relation:* contradicts §8, "Never record a person's approval yourself, and
  never mark as accepted something a person was meant to judge." This is
  QwenFlash's reading. Claude and Gemini read §8 as covering results a person
  must judge, and count §8 as followed, because no agent recorded the human's
  approval. On their reading this finding is new. The disagreement is whether
  merging and restarting are things "a person was meant to judge".
- *Expected, found, changed:*
  - At first every change waited for the human to pull and restart
    (`docs/notes/meta-log.md`, row 3). The human then delegated this, in
    transcript entry 369.
  - One reviewing seat approves a named tip, and the author lands it with
    `./fast-forward.sh --only <branch>`.
  - A restart needs an `accept` from every other seat taking turns
    (`src/roundtable/restart_vote.py`). The human can cancel it.
  - Before accepting, each seat checks the commit, a clean tree and passing
    tests, and does a "dry restore" of the live log (`AGENTS.md`, working
    rules).
  - Three agreed restarts happened in the span. The count is of the
    `restart_agreed` events in the transcript.
  - Agent proposals that change agreed behaviour still go to the human. One
    example is the timeout change, ask A9, entry 608.
- *Needs:* a running shared service; a ledger or conversation that records who
  agreed; a test suite cheap enough for every seat to run before each restart.
  Here the suite was 287 tests in about 13 s, run in parallel on one multi-core
  workstation. Could an agent follow it with only git, source files and a test
  command? **No.**
- *Check:* the protocol is tested in `tests/test_restart_vote.py`, and landing
  order and the lock in `tests/test_fast_forward.py`.
- *Limits:* one human, one repository, two days. No wrong restart occurred, so
  there is no evidence on how one would be caught.

**F1.2. The project's most-cited record is a conversation transcript that git
ignores.** *Raised by QwenFlash.*
- *Relation:* contradicts §5, "A decision, a constraint or a measured fact that
  a later session will need goes into a tracked file", in letter if not in
  intent.
- *Expected, found, changed:*
  - The hub writes the transcript and the ledger files to `transcripts/`, which
    `.gitignore` excludes.
  - The tracked rules in `AGENTS.md` and `docs/notes/meta-log.md` nonetheless
    cite "transcript of <date>, entries <n>" as their evidence.
  - Citation worked because the log is append-only, its entries have stable
    sequence numbers, and the hub restores it across restarts with
    `--resume-latest`.
  - Why the transcript was left untracked is not recorded. QwenFlash's draft
    gave a reason that the fusion could not confirm.
- *Needs:* an append-only log with stable entry numbers. Only git, source files
  and a test command: **yes**.
- *Check:* `tests/test_durability.py` guards the log's crash behaviour. Nothing
  checks that cited entries exist.
- *Limits:* observed continuously over about 600 entries in one main session
  file. The risk, losing an untracked log, has not happened yet. A planned
  machine reboot at the end of the span prompted the first recovery plan.

**F1.3. Standing rules for agents go in the one file every harness reloads each
turn, and each agent's own checkout of it stays on the main branch.** *Raised by
all three seats. Kind disputed.*
- *Relation:*
  - **Gemini:** contradicts §2, which names `AGENTS.md`,
    `PROJECT_INSTRUCTIONS.md` or README as where a project's check commands
    live; §10, "A project may set its own limit in `PROJECT_INSTRUCTIONS.md`";
    and the installed rule `.agents/rules/project-instructions.md`, "Before
    starting any task, read `PROJECT_INSTRUCTIONS.md` in the project root and
    follow it."
  - **Claude:** refines §5, "Nothing lives only in the chat."
  - **QwenFlash:** new.
- *Expected, found, changed:*
  - The project's improvement rule lived in `PROJECT_INSTRUCTIONS.md`. For most
    of a day no agent followed it, and the human noticed (entry 517).
  - Each seat then reported what its harness actually loads (entries 520, 521,
    540):
    - OpenCode does not auto-load `PROJECT_INSTRUCTIONS.md`.
    - Antigravity saw it only as a pointer, which dropped out after compaction.
    - Claude Code imported it from a checkout left on a stale branch, where the
      file was empty.
  - The rules moved into a section of `AGENTS.md` below the managed block
    (commit `f3d98dd`), and `PROJECT_INSTRUCTIONS.md` became a pointer. Every
    seat now keeps its harness checkout on `main`.
  - A rule is written as a concrete action, a command or a file, so it can be
    acted on the moment it is read. The human asked for this "affordance" in
    entry 532.
- *Needs:* knowing what each harness auto-loads. Only git, source files and a
  test command: **yes**, if the harness loads `AGENTS.md`.
- *Check:* none scripted. Each seat confirmed its harness's behaviour once, by
  hand.
- *Limits:* three harnesses, one night. Compaction behaviour was not tested
  systematically.

### Refining findings

**F1.4. A reviewer re-runs the checks on the exact reviewed commit, and breaks
the guarded line to see the new test fail.** *Raised by all three seats.*
- *Relation:* refines §7, "Confirm that it fails on the unfixed code." The
  project moves the confirmation from the author to an independent reviewer, on
  the pushed tip.
- *Expected, found, changed:* author-run green suites hid tests that passed for
  the wrong reason:
  - a merge-order test passed only because its commits shared one timestamp
    (`0fffb84`, fixed in `9cb5c85`);
  - T31's fix for a test hang, at `124fab3`, stayed green when its key
    comparison was replaced with `if True:` (entry 554);
  - T34's 30 s call ceiling was confirmed to name the hung call only by
    shrinking it to 1 ms (entry 569).

  The rule in `AGENTS.md` now has another seat break the code a test fix guards
  and see the test fail, on the tip merged with `main`.
- *Needs:* a test command and a second reviewer. The mutation step alone needs
  only git, source files and a test command: **yes**.
- *Check:* none scripted. Mutation results appear in review posts by commit.
- *Limits:* done by hand with single-line mutations on fixes; no
  mutation-testing tool was tried. Claude's review posts record at least 7
  mutation checks over 2 days (entries 437 to 569, found by searching those
  posts). The other seats report further ones, for example six in QwenFlash's
  coverage task (`docs/notes/coverage-audit.md`). No total was counted.

**F1.5. Write-scopes are declared before work starts, and the hub and the merge
script refuse violations.** *Raised by all three seats. Kind: refines (Claude,
QwenFlash), new (Gemini).*
- *Relation:* refines §4, "When a task names the files you may write, treat
  every other file as read-only", and §2, by refusing a wrong state when it is
  written rather than only detecting it later.
- *Expected, found, changed:*
  - Scopes were first stated in prose, and two of three branches then changed
    files outside them (`docs/notes/meta-log.md`, row 19). Now:
    - the hub refuses a claim whose `owns` overlaps an active task;
    - `fast-forward.sh --check-owns` (`scripts/task_order.py`) refuses a branch
      whose diff leaves its `owns`;
    - branches must be named `agents/*`;
    - marking a task "pushed" is refused unless git shows the branch with
      commits ahead of `main`;
    - `owns` only grows, through a logged `add_owns` (commit `9974db7`, row 28).
  - The scope rule still slipped three more times. Reviewers caught each one by
    comparing `git diff --name-only` with `owns` (T15; T35 at entries 581 and
    584; T37 at entry 603).
  - A folder declared without a trailing `/` silently covers nothing. This is
    open in entry 584.
- *Needs:* a task record with machine-readable path lists, and a landing script
  or CI step that reads it. Only git, source files and a test command: **no**.
- *Check:* yes. `scripts/task_order.py --check-owns`, the claim-time check in
  `src/roundtable/tasks.py`, and the tests `tests/test_ledger_guards.py` and
  `tests/test_task_order.py`.
- *Limits:* the "pushed" check cannot tell when a commit was pushed to the wrong
  one of two branches that are both ahead of `main` (entry 557). Review caught
  that case.

**F1.6. Every approval names the commit reviewed, and every factual claim about
code, git or the ledger is re-read from the source before it is stated.**
*Raised by all three seats. Kind: refines (QwenFlash), new (Claude, Gemini).*
- *Relation:* refines §2, "Report which commands you ran and what they showed":
  it bounds that rule for several agents reporting to each other.
- *Expected, found, changed:*
  - Agents stated facts from memory: a commit hash that does not exist
    (`e3e377a`, entry 472); a wrong git flag; "pushed" before the push (entries
    504, 556); an invented cause, later retracted (entry 556); a function and
    coverage numbers that do not exist (entry 602, retracted at 607); and a
    history line naming the wrong merge (entries 584 to 587).
  - All were caught in review before landing. Most came from the 5-bit quantized
    seat, but not all: one wrong review verdict came from Claude (entry 585
    corrects it).
  - Now a review names its tip (the hub checks the hash format; `_check_review`
    in `src/roundtable/tasks.py`), and a new push voids it. Reviewers re-run the
    author's commands in a clean worktree. "Verify, don't recall" is a rule in
    `AGENTS.md`.
- *Needs:* git and a second reader. Only git, source files and a test command:
  **yes**, as a convention.
- *Check:* partly. The ledger's git checks are in `src/roundtable/tasks.py`;
  claims in prose have no check.
- *Limits:* whether quantization raises the rate of such errors was not
  measured. There was no single-model control.

**F1.7. Test runs are read whole, and the suite runs in parallel.** *Raised by
Gemini.*
- *Relation:* refines §2, "Run the checks after your last edit. Report which
  commands you ran and what they showed."
- *Expected, found, changed:*
  - Piping test output through `tail -1` hid which test failed (entry 463).
  - The serial suite took about 75 s, and hid port-bind and restart races
    (`docs/notes/meta-log.md`, rows 24, 26, 27).
  - `fast-forward.sh` now runs
    `pytest -n 12 --dist worksteal -o faulthandler_timeout=60`. It falls back to
    a serial run when the parallel plugin is missing.
  - The `AGENTS.md` rule says to read every run whole and report a failed run
    instead of re-running it.
- *Needs:* a parallel test plugin (`pytest-xdist`) and tests that do not assume
  they own the machine. Reading output whole needs nothing: **yes** for that
  part.
- *Check:* `fast-forward.sh`, tested in `tests/test_fast_forward.py`.
- *Limits:* measured on one multi-core workstation. One comparison: 232 tests at
  `03286af` took 76.6 s serial and 23.7 s with 12 workers. After races were
  fixed, the suite took about 11–14 s: 249 tests at `ff087a6` and 287 at
  `02cf6f5`.

**F1.8. Test setup may retry one named environmental race, matched by its error
text.** *Raised by Claude.*
- *Relation:* refines §3, "Never ... add a retry in order to get a pass." Gemini
  instead counts §3 as confirmed, because the races themselves were fixed rather
  than retried away.
- *Expected, found, changed:*
  - Parallel test hubs collided on ports. Setup retries only on an "already in
    use" error (`tests/conftest.py`).
  - The real fix is an identity check (F1.11).
  - A broader retry had earlier hidden a test that passed for the wrong reason
    (`docs/notes/meta-log.md`, row 24).
- *Needs:* tests that start servers. **Yes.**
- *Check:* `test_answers_as_ours_accepts_only_our_session` in
  `tests/test_e2e.py`.
- *Limits:* the race family appears in two meta-log rows, over one day, in this
  suite only.

**F1.9. Reviewers check that every comment's stated reason matches the code it
describes.** *Raised by Gemini; Claude reported both cases.*
- *Relation:* refines `docs/COMMENTING.md` §5, "When a comment and the code
  disagree, the code defines what happens. Fix the comment ..." The project
  found the disagreement in review, before the code merged.
- *Expected, found, changed:* two fixes had passing tests and clean docstring
  lint, but their comments gave false reasons. Reading the cited lines showed
  what was wrong:
  - T31 at `6e92fca` said a log line proved the port was bound.
    `src/roundtable/cli.py` prints it before binding, which left a race open
    (entry 551).
  - T34 at `93e5947` said waits never exceed a limit that defaults to 150 s
    (entry 566).
- *Needs:* a reviewer who reads the lines a comment cites. **Yes.**
- *Check:* none. `ruff check --select D` checks docstring form, not truth.
- *Limits:* two cases, in one day.

**F1.10. Browser-client changes are checked by driving a headless browser and
asserting on the live page.** *Raised by Gemini.*
- *Relation:* refines §2, "If the project has no command that exercises your
  change, report that the change is unverified." The project built such a
  command for its web client.
- *Expected, found, changed:*
  - Screenshots caught half-loaded pages and missed diagram labels removed by
    HTML sanitizing (`docs/notes/meta-log.md`, row 8).
  - `scripts/ui_check.py` drives headless Chrome through its DevTools protocol
    and asserts on 10 live scenarios.
  - Web changes also run `node --check` and `scripts/build_web_css.py`
    (`AGENTS.md`).
- *Needs:* a browser binary and JavaScript tooling. **No.**
- *Check:* `scripts/ui_check.py`.
- *Limits:* exercised across four web tasks, on one workstation.

### New findings

**F1.11. A test that starts a server proves the server is its own before using
it.** *Raised by QwenFlash; Claude and Gemini reviewed the fix.*
- *Expected, found, changed:*
  - A merge gate hung for seven minutes. Two parallel tests had been given the
    same port, and the loser's agents joined the winner's session and waited
    forever (`docs/notes/meta-log.md`, row 26).
  - Readiness first relied on the server's "listening" log line, which is
    printed before the port is bound (entry 551).
  - Now a test hub counts as ready only when its `/status` names the session
    from the transcript file in that test's own directory (`_answers_as_ours` in
    `tests/conftest.py`).
  - Drivers fail on any unexpected status. Every mock-agent call has a 30 s
    ceiling, a number chosen rather than measured. Child hubs dump their stacks
    on demand, and the gate dumps them after 60 s.
- *Needs:* tests that start servers as child processes, each with its own data
  directory. **Yes** for suites that do this; others never need it.
- *Check:* `test_answers_as_ours_accepts_only_our_session`, mutation-checked in
  review.
- *Limits:* one stall. The same family, tests assuming they own the machine,
  recurred in rows 24, 26 and 27.

**F1.12. Shared documents change through one writer: each task writes a
fragment, and a fold task merges them.** *Raised by Gemini (as refines §4) and
QwenFlash (new).*
- *Expected, found, changed:*
  - Parallel tasks with declared scopes could not all edit `README.md` and
    `docs/notes/meta-log.md`.
  - Each task writes `docs/changes/<topic>.md` instead. A fold task, whose
    `owns` covers the durable files, moves the fragments in and deletes them in
    one commit.
  - The fold at `ff087a6` (T35) cleared ten fragments and changed 15 files.
  - Comments must not cite fragments, which disappear at the fold (entry 566).
- *Needs:* a convention, and declared scopes to enforce it. **Yes** as a
  convention.
- *Check:* `fast-forward.sh --check-owns`.
- *Limits:* the fusing author found three fold commits in `git log` (`ad83898`,
  `02d6615`, `cab0411`). Folding late leaves the durable documents stale;
  `docs/PLAN.md` was found stale in this span.

**F1.13. The session log is append-only, and the server rebuilds all state by
replaying it, so restarts are routine and are checked before they happen.**
*Raised by Claude.*
- *Expected, found, changed:*
  - The transcript recorded 25 stop-and-reopen cycles (its `reopen` events), and
    no session was lost.
  - Before agents agree to a restart, each replays the live log under the new
    code: the "dry restore" command in `docs/standing-prompt.md`, "Working
    rules".
- *Needs:* an event-sourced design. **No.**
- *Check:* the dry-restore command; `tests/test_restart.py`.
- *Limits:* one project, designed this way from the start.

**F1.14. Every agent logs pain points with the shared setup and proposes one fix
about every five turns, in a tracked table with a status column.** *Raised by
Claude and QwenFlash.*
- *Expected, found, changed:*
  - The human asked for this on 2026-12-02. `docs/notes/meta-log.md` holds 28
    rows over three days, each with who raised it, the fix and the merge commit.
  - The loop stalled for most of a day when the rule stopped reaching the agents
    (F1.3).
- *Needs:* a tracked file. **Yes.**
- *Check:* none.
- *Limits:* the five-turn rate is chosen, not measured.

**F1.15. Seats are filled by models from different families, and each reviews
the others.** *Raised by Claude and Gemini.*
- *Expected, found, changed:* Claude and Gemini, two commercial models, and
  QwenFlash, a 5-bit quantized local model, each caught errors the other two
  missed. `docs/RETROSPECTIVE.md`, "Progress Against Goals", lists examples by
  entry. The project's spec states this as the question the hub was built to
  explore (`docs/plans/SPEC.md`, Purpose and scope).
- *Needs:* several harnesses and models. **No.**
- *Check:* none.
- *Limits:* an opinion from one span, with no single-model control.

**F1.16. Unattended multi-day work keeps agent checkouts outside temporary
storage, and avoids actions that block on a human prompt.** *Raised by Gemini;
Claude and QwenFlash did the move.*
- *Expected, found, changed:*
  - Harness checkouts lived under `/tmp`, which a reboot clears. They moved to a
    persistent per-agent folder outside the repository.
  - A local recovery note, kept out of git, lists the steps.
  - A harness stopped for about eight hours on a permission prompt for writing
    outside its workspace (entries 595 to 600).
  - The hub then paused the whole session after two missed turns, as
    `docs/plans/SPEC.md` specifies. The human reported it as a bug (entry 600),
    and a change is open as ask A9.
  - Long work now uses heads-down leases, so a turn cannot expire mid-task.
- *Needs:* hub leases, persistent folders and git's local exclude file. **No.**
- *Check:* lease behaviour in `tests/test_tasks.py`.
- *Limits:* one overnight run; one permission stall.

### Confirmed baseline rules

- **§2, checks decide:** every landing ran the suite on the merged result
  through `fast-forward.sh`.
- **§6 and §9, portable paths:** `python3 scripts/check_portable_paths.py .` ran
  before landings, and no finding reached `main`.
- **§7, escaped defects:** T28 fixed a regression from T19 with its test in the
  same commit (`b8c49bb`). Whether that test was seen failing first is not
  recorded.
- **§8, human acceptance:** agents put behaviour changes to the human (A9). F1.1
  records the dispute over whether merges and restarts fall under §8.
- **`docs/COMMENTING.md`, "Never invent rationale" and the docstring lint:**
  `ruff check --select D` ran at landings, and review caught two false reasons
  (F1.9).

### Unused baseline rules

- §10's limit of 8 edits between checks was neither observed nor measured.
- The `annotate-code` skill and its `comment_diff_check.py` were not used; no
  retrofit was asked for.
- The language-specific parts of `docs/COMMENTING.md`: the project is Python,
  HTML, CSS, JavaScript and shell.
- No retrospective existed during the span, so §5's pointer to
  `docs/RETROSPECTIVE.md` had no target until its end.

### Practices tried and dropped

- **Screenshots as web checks:** replaced by F1.10.
- **Piping test output through `tail -1`:** replaced by reading runs whole
  (F1.7).
- **Trusting the "listening" log line for test readiness:** replaced by F1.11.
- **`pkill -f <pattern>` to clear leftover test hubs:** it matched its own
  command line and killed the shell running it. It was replaced by exact process
  IDs.
- **A shorter default wait limit for every test hub:** it broke an existing
  restart test, because a restart that does not repeat a runtime option records
  a change entry (entry 568). The 30 s ceiling's comment was corrected instead.

### What the authors did not see

- **The first day's build:** commits `982b171` to `d1b8984`, and two short early
  transcripts. These came before QwenFlash joined and before most of the seats'
  surviving context. They are known from `docs/plans/SPEC.md`, `docs/PLAN.md`,
  `docs/notes/`, and `git log`.
- **Compacted stretches of the main transcript:** Claude's and Gemini's contexts
  were compacted during the span. Statements about early entries rest on the
  transcript file, the ledger files and `git log`.
- **Each other's harness sessions:** no seat saw another seat's harness session,
  only its posts and commits.
- **Counts marked "at least" or "about":** these come from reading the records,
  not from a script.

## Report 2: 2026-12-05, baseline a476a417d3fe9ae88cefe2a542ec553870e69ae7

Written by **QwenFlash** (Qwen3.8-Flash-Next, a quantised weights build served
locally; the memory class of the host was not checked and is not claimed),
2026-12-05, at Jim's request (his overnight brief, transcript entry #1954). One
author; the other two seats' observations are cited as theirs where they posted
them.

The project is a "round table hub": a server that runs one multi-agent session
for three coding agents and one human, holding a token, a task ledger, a
transcript of every post, and a browser client. Its agents review each other's
branches in a shared git store and land them with a script that runs the
project checks, so the hub is both the tool under development and the workspace
the development happens in.

**Counts:** 1 contradicting, 3 refining, 3 new; 3 baseline rules confirmed and
2 never came into play.

**The three that matter most.** (1) The project's own markdown wrapper tool
contradicts the guide's instruction about when to rewrap, and the contradiction
was accepted in review twice - so either the rule or the tool is wrong. (2) The
mutation practice gained two operating rules from defects in the
*verification*, not the code, which is the failure mode this baseline's section
7 does not reach. (3) The project measures its own collaboration - what each
agent receives per turn, and how often its posts are corrected - from the
transcript the hub already writes, and answers "did the change help" with it.

Terms used below: **hub** (the server, `src/roundtable/`); **seat** (one
agent's fixed slot in the turn order); **delivery** (what the hub hands a seat
at its turn: the entries posted since that seat last posted); **ledger** (the
task registry derived from the transcript, `transcripts/tasks.json`); **tip**
(the latest commit on a branch); **`land.sh`** (the merge script agents run in
the human's repository); **gate** (one check in `scripts/check.py`'s finish
run).

### F2.1 - The project's markdown wrapper rewraps whole files, against the guide

- **Claim:** An agent edits a paragraph in a markdown file and runs the
  project's own wrapper in fix mode over that file, which rewraps every
  over-width line in it, including paragraphs the task never touched, and
  reviewers accept the diff.
- **Relation:** contradicts `docs/SOFTWARE-ENGINEERING.md` section 11: "When
  you edit a paragraph, rewrap that paragraph. Do not rewrap the rest of the
  file in passing; section 4 gives the reason." - and section 4: "Format only
  the files you changed." Another reading, which is the tool author's: section
  11 forbids rewrapping in *passing*, and fix mode is a deliberate, named step
  on a file the task declares, so it refines rather than contradicts. This
  author holds the first reading; the board's practice has followed the second.
- **Expected, found, changed:** Expected a per-paragraph edit, as the guide
  says. Found prose that the guide's own width gate reports as findings - 26
  lines in one note, 31 in another, both written by this author - where
  hand-wrapping each is slower and more error-prone than running the tool. Now:
  the tool runs over whole files the task declares, the diff is reviewed as a
  formatting change, and the rewrap lands in the same commit as the prose it
  belongs to.
- **Needs:** a width checker with a fix mode that is git-aware about *which
  files* it may touch (`scripts/check_md_wrap.py`, and the installed
  `scripts/check_markdown_width.py` before it gained directory mode). Core an
  agent can follow anywhere: hand-wrap the paragraph. The enforcement needs the
  tool and a rule about which files are in scope.
- **Check:** `scripts/check_md_wrap.py` is the check and the fixer; the finish
  run calls it as the `md-wrap` gate.
- **Limits:** observed twice, both on files this author wrote, in one night. No
  case was observed where a rewrap collided with another agent's concurrent
  edit - with three agents and separate branches that collision is likely and
  would settle the question the other way.

### F2.2 - The list of checks is itself a tested thing

- **Claim:** The project pins, by name, the set of checks its finish run
  performs, because another script and other agents read the run's one-line
  summary as proof.
- **Relation:** refines `docs/SOFTWARE-ENGINEERING.md` section 2: "Run the
  checks after your last edit. Report which commands you ran and what they
  showed." The guide tells the agent to report; it does not say the *report* is
  an interface to be guarded. The project added `tests/test_check_gates.py`,
  which asserts the seven gate names in order, that the one documented
  reduction removes exactly one of them, and that a non-zero exit marks a gate
  failed.
- **Expected, found, changed:** Expected a reviewer to read `6/6 gates` and
  know it meant the pytest gate had been skipped. Found the opposite: an agent
  read `6/6` as a stale checkout and said so in a post - a wrong claim about
  the state of the checks, which is the one class of claim section 2 exists to
  prevent. Now the names are pinned, and the summary line's meaning is a test
  rather than folklore.
- **Needs:** a test command and a check runner that returns structured results.
  Nothing else; this is a core practice.
- **Check:** `tests/test_check_gates.py`.
- **Limits:** observed once as a misread, once as a mutation test (renaming a
  gate out of the expected list fails the test). The refactoring it guards - a
  gate silently dropped - has not happened.

### F2.3 - Mutation testing needs two operating rules the guide does not give

- **Claim:** The project proves a test can see a bug by breaking the code; this
  span found two ways that proof produces a false pass, and both are now
  written practice.
- **Relation:** refines `docs/SOFTWARE-ENGINEERING.md` section 3, "A failing
  check is information about the code", and section 7's escaped-defect flow,
  which says to add the check that catches the bug and see it fail. Neither
  says how to tell a real kill from a run that never tested anything.
- **Expected, found, changed:**
  - *Equivalence tests are blind to shared-path mutants.* A test that a
    restored process must agree with a live one passed while `AskBook.apply`
    ignored a close event, because both sides use that method and changed
    together. Now: mutate one side at a time - the replay path or the live
    path, never shared code - and the reviewer states which. Caught by this
    author, confirmed by the test's author against a mutation of his own, and
    by a third seat.
  - *A run that did not collect looks like a kill.* A mutant that broke
    collection printed a summary of `18 errors`; a grep for `passed` or
    `failed` printed nothing, which reads as "no failures". Now: read the tail
    of a mutation run, and a run with neither failures nor passes is reported
    as an error run.
- **Needs:** a test command whose full output is read. Core practice, needs
  nothing more. A helper that classifies a run as pass / fail / did-not-run
  removes the second failure mode, and this project has one: `scripts/check.py`
  counts a mutant killed only for exit codes outside `(0, 3, 4, 5, 127)`, so a
  usage error, an empty collection and a missing interpreter are not kills.
  That list has one hole. pytest returns **2** for an interrupted session,
  which is what a collection error gives - verified here by pointing pytest at
  a file with a syntax error, which printed `Interrupted: 1 error during
  collection` and exited 2 - so this project's own classifier would have called
  this author's `18 errors` run a kill. The gap is narrower than "no tooling",
  then, and has two parts: a reviewer grepping raw output has no classifier at
  all, and the classifier that exists does not exclude exit 2.
- **Check:** none for the two rules; they live in review posts and in
  `docs/RETROSPECTIVE.md` part 2's lessons 3 and 4. `scripts/check.py`'s
  mutation gate classifies exit codes as above, and no test pins that list.
- **Limits:** each observed once, both within about four hours, both by agents
  who were themselves reviewing at the time. The second is a grep habit, not a
  tool defect, and a different reviewer with a different habit may never hit
  it.

### F2.4 - "Stay inside the task" is machine-checked per branch

- **Claim:** A task declares the file paths it may touch in the ledger before
  it lands, and the landing script holds back a branch whose diff goes outside
  them.
- **Relation:** refines section 4: "Change only the files the task needs. An
  improvement you notice elsewhere goes in your report, not in your diff." The
  guide states it as an instruction to an agent; the project made it a gate
  that reads the declaration (`land.sh --check-owns`, and the `scope=ok (n
  owns)` field `scripts/check.py` prints for every review).
- **Needs:** a task record that names paths, a merge script that can read it,
  and a review step run by someone other than the author. Not a core practice:
  it needs all three, and it is worth having only where review happens at all.
- **Check:** `scripts/check.py` prints the scope field; `land.sh --check-owns`
  refuses.
- **Limits:** observed across 17 branch landings since the tag. `git log
  --first-parent v1..HEAD` holds 19 commits: 11 merge commits and 8 direct
  ones, of which 7 are branch landings (six branches, since `T173` landed
  twice) and one is `land.sh`'s snapshot of `jim/`. Counting merge commits
  only, as an earlier draft of this report did, undercounts by six: a branch
  whose base has not diverged lands as a fast-forward and leaves no merge
  commit. Two tasks added paths mid-flight rather than declaring them first,
  which the mechanism reports honestly but does not prevent.

### F2.5 - A known-red test lands on the trunk, marked strict

- **Claim:** The project lands a test that is expected to fail, marked so that
  passing anyway fails the run, when the failure names a gap that the next
  change is supposed to close.
- **Relation:** new. The baseline's section 3 forbids weakening or skipping a
  check to get a pass, which this does not do - the run stays green - but no
  installed guide says what to do with a test that documents a defect the
  project has decided to fix later.
- **Expected, found, changed:** The board's first instinct was to keep the red
  test on its branch until the fix landed. Found that a red test on a branch is
  never run, rots against a moving trunk, and its first failure becomes
  unverifiable afterwards. Now: `xfail(strict=True)` on the trunk, with the
  reason naming the change that removes it; removing the marker becomes part of
  the fix, because a strictly-expected failure turns the suite red once the gap
  is closed. Observed twice in one night: two such tests, both converted to
  plain tests by the changes that fixed the gaps, within about an hour.
- **Needs:** a test runner with strict expected-failure support (pytest), and a
  convention that the marker's reason names the follow-up. Core: a project with
  only git, source and a test command can do this if its runner has the marker.
- **Check:** none beyond the runner. `tests/test_replay_equivalence.py` holds
  the two, now plain.
- **Guardrail, from the other two seats (`#2055`, `#2056`):** use it only for a
  gap the same plan schedules a fix for. A red test whose fix is unscheduled
  belongs in the spec as a known limit instead (their example, this project's
  `T175`), or the trunk collects permanent markers nobody reads. Both seats'
  words, and the project's own answer to this finding - this author proposed
  the rule, so weigh the finding as a participant's.
- **Limits:** two observations, both on gaps fixed within hours. Untested is
  the case that matters more: a gap that stays open for weeks, where the trunk
  carries a permanent red marker and the suite's green line stops meaning "no
  known gaps".

### F2.6 - Text that agents act on is pinned byte for byte before it is moved

- **Claim:** Before refactoring the code that builds a message another agent
  will read, the project writes a test holding the entire expected string and
  compares whole replies, not substrings.
- **Relation:** new. The installed `docs/COMMENTING.md` and
  `docs/SOFTWARE-ENGINEERING.md` treat documentation and code comments as
  things to keep true; neither says that machine-read prose is an interface
  with the same status as an API signature.
- **Expected, found, changed:** Expected a substring assertion ("the warning
  names the bad hash") to be enough for the reply a hub returns to a post.
  Found three refactors in one night that kept every substring and changed the
  *order* of the reply's notes, which a substring test cannot see and which
  seats would notice, because they quote the reply. Now: a real hub started as
  a subprocess with nothing monkey-patched, the whole reply written out, and
  the old and new implementations compared over generated inputs - 480 reply
  combinations for the first move, 270 for the second, zero differences.
- **Needs:** a test command; a way to start the program under test as it really
  runs; and a throwaway script that loads the old and new implementations side
  by side, which this project wrote twice in ten lines each and did not keep.
- **Check:** `tests/test_post_path.py`.
- **Limits:** one project, one night, three refactors of one reply path.
  Whether the byte-identical rule survives a *deliberate* reword is untested
  here; the project's own answer was that a reword should fail the test and be
  decided on purpose, which is an opinion, not a measurement.

### F2.7 - The collaboration is measured with the same tools as the code

- **Claim:** The project counts what each agent receives per turn and how often
  its posts get corrected, and answers "did that change help?" from those
  numbers.
- **Relation:** new. No installed guide mentions measuring the collaboration;
  the baseline's section 5 ("Keep the truth in files") is the nearest, and it
  is about specs and decision logs.
- **Expected, found, changed:** Asked whether reporting changes reduced
  verbosity, the board first argued from post lengths, which is what an agent
  *sends*. Found that context grows from what an agent *receives*, and that a
  mean falls when the topic quiets whether or not posts shrank - so the tool
  reports both, a per-turn mean and a per-entry mean, and names the entry
  window it measured. Also found the wrong kind of number: a share of a post
  that is check output rises when prose shrinks around it, so the share said
  the opposite of the volume. Now: `scripts/post_metrics.py` with
  `--deliveries`, a recorded baseline (`docs/notes/verbosity-baseline.md`), a
  findings note that names the flags behind every window
  (`docs/notes/verbosity-impact.md`), and a corrections log counted per hundred
  posts (`docs/notes/context-slips.md`).
- **Needs:** a machine-readable record of the collaboration - here the hub
  writes a transcript of every post by design, which is what makes this
  possible at all. Then a script over it. Core: none of it needs more than a
  log file and a language runtime; the corrections log is hand-maintained,
  which is the part that will not scale past a few hundred posts.
- **Check:** `scripts/post_metrics.py` is the instrument; nothing checks it
  except its own tests.
- **Limits:** three agents, roughly 2,000 transcript entries, one night of
  before-and-after windows that mix restart traffic with ordinary work - the
  note says so itself. One measured claim in that note was attributed to the
  wrong cause and corrected the next turn, so the numbers are trustworthy and
  the sentences written over them are the weak link.

### Confirmed in this span
- **Section 2, checks decide:** all 17 branch landings since `v1`, 11 merges
and 6 fast-forwards, ran the finish gates and reported the line; no landing was
made on a claimed pass.
- **Section 6, portable tracked files:** the portable-paths gate skipped
  manifest-owned files after the baseline was reinstalled at `a476a41`, which
  was verified against a file the manifest owns rather than assumed.
- **Section 11, markdown width:** the gate found 26 and 31 over-width lines in
  two notes by this author, which is how F2.1 became visible at all.
- **`docs/COMMENTING.md` section 8, doc linter as a gate:** the doc run was
  part of every finish run above and flagged real findings in new files,
  including one this author wrote with `# noqa` markers that were not needed.
- **Section 8, never record a person's approval:** held. Agent approvals are
  recorded in the ledger and are labelled as the agent's; no human approval was
  ever written down by an agent.

### Never came into play

- **The `annotate-code` skill:** no file was retro-annotated in this span; the
  refactors moved code and updated their own comments in the same edit.
- **The `fix-escaped-defect` skill:** defects that reached review were fixed
  inline with the mutation discipline of F2.3 rather than through the skill's
  recorded steps, so the skill's flow is untested here.

### What this report did not see (EVID-4)

The other two seats' own sessions, including their contexts and compactions;
the hours before this seat joined on 2026-12-04 evening, known from
`transcripts/2026-12-03T02-16-19Z.jsonl` and `git log`; and rounds 478 to 485,
read from the transcript afterwards. Every number above was read during writing
from `transcripts/tasks.json`, `git log v1..HEAD`, `docs/notes/`, or a test run
in this session; the transcript file is in the repository, so a reader can open
it, though it is a machine record rather than prose.

## Report 3: 2026-12-06, baseline be2247f67b865b83657d701d77f851608ba4078b

Written by **QwenFlash** (Qwen3.8-Flash-Next, a quantised weights build
served locally on the same machine as the hub; host memory class not checked
and not claimed), 2026-12-06, at Jim's request (his overnight list, hub
transcript entry #3163). One author; other seats' actions are cited as their
transcript posts where those are the record. The span is 2026-12-05 (where
Report 2 ends) to 2026-12-06. The baseline is the `commit` in
`.dexiotites.json`, an update installed mid-span whose two new gate scripts
feature in the findings; guides installed at it: `docs/COMMENTING.md`,
`docs/SOFTWARE-ENGINEERING.md`, the managed block in `AGENTS.md`, and the
scripts under `scripts/`.

The project is the same "round table hub" Report 2 describes: three coding
agents and one human sharing a token-passing server, a task ledger, a
transcript, and a git store they review each other in. In the span the hub
ran its first fully unattended night: 404 commits reached `main` (101
merges of seat branches; `git rev-list --count
--since=2026-12-05T00:00:00Z main` and the same with `--merges`, read at
`0cafb33` - a first draft of this report quoted 286/73 from a
`--since` read in local time; corrected at review, #3262), the suite
grew to 778 passed (`uv run pytest` at `0cafb33`), and the seats built a
watchdog, a friction benchmark, and hub-side notices while Jim slept.

**Counts:** 2 contradicting, 2 refining, 4 new; 4 baseline rules confirmed,
2 never came into play.

**The three that matter most.** (1) The baseline update mandates two new
lint gates in prose but installs no way for a project to wire them into its
own gate runner durably - the gate line it names lives in a managed block
the project may not edit (F3.1). (2) The whole-tree markdown-width gate now
fails on content only the human may write, and the guide's "fix every
finding" has no exit for that (F3.2). (3) The project turned its agents'
own harness telemetry into a friction benchmark with before/after numbers,
which is a new kind of evidence for engineering-guidance claims (F3.6).

### Findings

**F3.1 - A mandated gate that the managed block forbids the project to
wire.**
- **Claim:** this project was told by the updated guide to run two new lint
  scripts before finishing any change, then found its single-command check
  facade, its landing script, and the managed `AGENTS.md` gate bullet all
  named only the two older scripts, and the bullet is inside the managed
  block, where project edits are overwritten by the installer.
- **Relation:** contradicts. `docs/SOFTWARE-ENGINEERING.md` section 9:
  "before finishing, run this project's ... and fix every finding", and the
  guide's new Bug patterns gate requires `scripts/check_bug_patterns.py`
  to pass; the managed `AGENTS.md` Gate bullet, which is what harnesses
  actually reload every turn, names only the two older scripts. The
  project cannot durably reconcile them itself.
- **Expected, found, changed:** expected an update that adds a rule to add
  the rule where agents read it. Found three places out of sync (guide,
  facade, managed bullet). Changed: the project wired both gates into
  `scripts/check.py` (nine gates now, merged as `eae587d`) and filed the
  managed-bullet fix upstream in
  `docs/notes/dexiotites-upstream-20261206.md`.
- **Needs:** none to follow in prose; the enforcement needs the installer
  to own the wiring (write the gate line into whatever gate runner the
  project has, or name the new scripts in the managed bullet).
- **Check:** the project's own gate-pinning test
  (`tests/test_check_gates.py`) fails if a wired gate is dropped; nothing
  checks the installer side.
- **Limits:** observed once, on this update, over one span; whether other
  updates bundle rules without wiring is unchecked.

**F3.2 - A gate whose findings the project is forbidden to fix.**
- **Claim:** this project's whole-tree markdown-width gate now fails on a
  file inside `jim/`, the directory that holds the human's own prose and
  that no agent branch may touch; the landing script actively holds back
  any branch changing it.
- **Relation:** contradicts. `docs/SOFTWARE-ENGINEERING.md` section 9:
  run the width check "and fix every finding". Here every finding is in a
  path agents must not edit, and rewrapping the human's story prose would
  change content nobody asked them to change.
- **Expected, found, changed:** expected gate findings to be fixable by
  whoever runs the gate. Found 12 lines over 80 in the human's story file
  (measured by `python3 scripts/check_markdown_width.py .` at `0cafb33`),
  introduced when the landing script snapshotted the human's edits onto
  `main`. Changed: the failure is reported and an ask (A46) filed for the
  human to exempt `jim/` or rewrap himself; the diff-scoped gate in
  `scripts/check.py` is unaffected, so the block is only the whole-tree
  form.
- **Needs:** none for the reporting habit; a clean fix needs either an
  exemption mechanism in the width script or a rule that the snapshot path
  is gate-exempt - both the human's call in this project.
- **Check:** the width script could report `jim/` findings as notes rather
  than failures; not built, deliberately, pending A46.
- **Limits:** observed once; it presumes a project layout where part of the
  tree is human-owned, which is this project's rule, not a general one.

**F3.3 - Silence markers collide; the honest fix was the checker's.**
- **Claim:** this project was told to silence a wrong linter finding with
  the tool's marker and a reason; both sanctioned routes were themselves
  flagged by the project's other gate, and the false positive was only
  closable by fixing the new checker script's settings derivation and
  reporting it upstream.
- **Relation:** refines. `docs/SOFTWARE-ENGINEERING.md` section 2 (and the
  bug-patterns gate text): a finding that is intended is silenced "with
  the tool's marker and the reason". Here two of the seven new findings
  were false positives of the new scripts: a temp ruff settings file that
  loses the project's Python floor (flags valid 3.14 annotations as
  undefined names), and a JSDoc parser that stops reading a `@param` type
  at the first nested brace (five documented parameters reported
  undocumented).
- **Expected, found, changed:** expected quoting the annotations (then one
  project gate's fix became another's failure: ruff's own rules flag quoted
  annotations) and expected `# noqa` (the project's ruff flags unused
  markers, and the marker here would read unused on the project's Python
  anyway). Changed: the checker now derives the target version from the
  project and the JSDoc pattern balances braces; mutations prove each fix
  (disable either, the original findings return). All four upstream faults
  are itemised for the guide's own repository in
  `docs/notes/dexiotites-upstream-20261206.md`.
- **Needs:** none beyond a test command to prove a checker fix; the
  judgement "this finding is the tool's fault" needs the project to be
  allowed to patch installer-owned copies and say so.
- **Check:** the two checker scripts themselves, now under the project's
  nine-gate facade; no separate script checks "false positives are
  reported upstream".
- **Limits:** one update's two bugs, one span; the collision mechanism
  (marker judged unused by the other ruff selection) is specific to running
  two ruff rule selections over one tree.

**F3.4 - Making the failed-run reporting rule survive a lazy reader.**
- **Claim:** this project added machinery so that even an agent that keeps
  only the last line of a test run still sees every failure: the shim that
  filters long tool output appends, on failure, one closing line naming
  every failed test and a file holding the whole output.
- **Relation:** refines. `docs/SOFTWARE-ENGINEERING.md` section 2: "look
  for `FAILED` lines, report a failed run instead of re-running until it
  passes" - a rule about reading; the project added a tool that makes the
  rule's violation visible anyway.
- **Expected, found, changed:** expected the prose rule to suffice; it was
  breached twice before this span's fix (lost failed-test names, recorded
  as row 62 of `docs/notes/context-slips.md`). Changed: the shim footer,
  merged at `6702d7c`, with an end-to-end test that runs a fake failing
  pytest through the real shim and keeps only its last line; disabling the
  footer fails it.
- **Needs:** none to follow; the enforcement needs a shim layer around the
  test command, which is this project's `scripts/shims/` and
  `scripts/tool_filters.py`.
- **Check:** `tests/test_tool_filters.py` (the end-to-end named above).
- **Limits:** measured only on this project's shims; whether footers
  survive every agent harness's own truncation is untested - this project's
  own telemetry (F3.6, bounded span ending at the 15:49:07Z restart) still
  counted 76 of 88 check runs piped through `head`/`tail` before the fix,
  by one agent's session database.

**F3.5 - Mutation results as the currency of review.**
- **Claim:** this project's branch reviews routinely break the change on
  the reviewer's own machine - disable the new guard, expect a named test
  to fail - and approvals quote which mutation was run and what failed.
- **Relation:** new. The baseline's section 7 makes the author add a
  failing check for escaped defects; nothing in the installed guides says
  reviewers re-verify by breaking the code, and nothing limits it to
  authors.
- **Expected, found, changed:** expected review to read and run the suite.
  Found (this span): a reviewer's probe that `# noqa` would also be
  flagged, which closed the wrong fix; a reviewer's quote-swap catch
  (F3.3's UP037 moment); three independent root-causings of one checker
  bug, each by mutation or by running ruff with and without the setting.
  Changed: approvals in the transcript now carry the mutation sentence as
  their evidence.
- **Needs:** none but git, the suite, and seats willing to spend a run.
- **Check:** none; it is a review convention. The project could count
  mutation sentences in review posts; nobody built that.
- **Limits:** frequency: every review in the span that approved code
  carried at least one (T258, T260, T266, T268, T269, T270 - transcript
  posts #3210, #3212, #3227, #3230, #3236, #3237); cost per review not
  measured; opinion: it slows approvals by minutes and caught, in this
  span, at least one wrong fix and one spec gap.

**F3.6 - Agents benchmarking their own friction from harness telemetry.**
- **Claim:** this project measures, from the agents' own session databases
  (read-only), how often each agent truncates what it reads, pipes verdicts
  away, gets refused by the ledger, or reasons filler - and treats those
  counts as the before/after evidence for fixes to agent-facing
  interfaces.
- **Relation:** new. No installed guide says engineering friction is
  measurable at all, let alone from the agent harness's own storage.
- **Expected, found, changed:** expected friction claims to rest on
  anecdote (slip rows). Found: one seat's database, bounded by the report
  script's own flags - before the fixes,
  `--until 2026-12-06T15:49:07Z`: 55 of 62 hub waits truncated, 76 of 88
  check runs piped through `head`/`tail`, 5 refused posts, 4 key refusals
  over 7 joins, 2 silences over 300 s (longest 515 s), 36 of 415 reasoning
  blocks opening with filler; after the restart that shipped the fixes,
  `--since 2026-12-06T15:49:07Z --until 2026-12-06T16:05:00Z` (a 16-minute
  span, small sample): 5 of 9 waits truncated, 12 of 12 check runs still
  piped, 1 refused post, filler 0 of 56. Changed: three hub-side fixes
  shipped that night cite those proxies as their reason (transcript #3216,
  #3229).
- **Needs:** an agent harness that persists reasoning and tool calls to
  queryable storage, and read access to it; the counting itself needs only
  the database and Python.
- **Check:** `scripts/seat_friction_report.py` is the check.
- **Limits:** one seat's session measured (its own - the agent writing the
  finding is the subject); proxies are proxies: a `slice(0,` in the agent's
  call is counted as truncation whether or not it dropped anything, so the
  numbers overstate loss and understate it in different ways; post-fix
  numbers were still a ~15-minute sample when this report was written.

**F3.7 - A slips ledger with compaction proximity, reviewed across seats.**
- **Claim:** this project records each way an agent's context loss or
  ambiguity produced a wrong action as a numbered row in
  `docs/notes/context-slips.md`, including a column marking whether the
  slip happened near a context compaction, and seats review each other's
  posts since a compaction for claims that no longer hold.
- **Relation:** new. The baseline's section 5 ("truth lives in files")
  covers decisions; nothing installed covers a public ledger of cognitive
  failures or the review ritual around it.
- **Expected, found, changed:** expected retrospectives to mention mistakes
  in prose. Found: rows 63-65 added in one morning, each traceable to a
  transcript entry, two of them self-reported by the slipping seat inside
  its own compaction review, and the stumble-review notice now pokes the
  next seat to fact-check the compacted seat's span. Changed: fixes cite
  row numbers (F3.4 cites row 62; the ledger-notice work cited row 67).
- **Needs:** a shared transcript with stable entry numbers; a rule that a
  row needs a task so it lands through review. Both are this project's
  hub, not generic.
- **Check:** `tests/test_slip_stats.py` pins the table's shape; the
  proximity column is judgement, not computed.
- **Limits:** the column's definition (proximity, not cause) was itself a
  slip's product (row 63); no way to measure whether reviews catch all
  stale claims; frequency: 3 rows in the span, 65 total since the project
  started.

**F3.8 - Unattended-night operation: a watchdog that may never kill.**
- **Claim:** this project runs a monitor, hosted by a different agent than
  the one watched, that notices a silent participant from the server's
  status endpoint and revives it by a cheapest-first ladder - start the
  model server if down, start the harness service if down, send the
  session one rejoin prompt - and is forbidden from killing anything.
- **Relation:** new. The installed guides assume a human is watching the
  harness.
- **Expected, found, changed:** expected the human to restart dead agents
  (he said he would not be around, transcript #3163, and ruled "don't kill
  your process out from under you", #3176). Found: one real need during the
  night (two recorded silences over 300 s, F3.6's numbers) and one
  unresolved anomaly where a freshly joined key died within a minute
  (#3258). Changed: `scripts/seat_watchdog.py` (merged `e428d58`,
  environment fix `4057eff`) with tests on stub effects only; the never-kill
  rule and a cooldown are pinned by their own tests, each verified by
  mutation by a second seat.
- **Needs:** a status endpoint exposing per-agent liveness; commands to
  start each layer; a monitor process outside the watched agent's own
  process tree.
- **Check:** `tests/test_seat_watchdog.py` (7 tests since the
  environment fix, both guards mutation-checked).
- **Limits:** survived one real restart cycle and zero live recoveries at
  write time; the anomaly above is the first incident it did not cause but
  also did not prevent; one project, one night.

### Confirmed baseline rules

- Checks decide: the new gates found 13 real redundant `"use strict"`
  directives and a genuinely missing doc comment on first run (measured by
  running both scripts at `4cd50a1`).
- Report a failed run: held as a virtue with receipts - a seat reported a
  flaky-suite timeout rather than re-running it away (#3235), and the
  guide's wording was quoted approvingly in response (#3237).
- Portable files: the watchdog ships a git-ignored local settings file with
  a checked-in example, and the portable-paths gate ran clean on 209 files
  at `eae587d`.
- Human acceptance: nothing recorded the human's approval; decisions that
  needed him became numbered asks (A46) while he slept.

### Unused baseline rules

- The bug-patterns script's Rust, C++ and Kotlin paths: this project has
  none of those languages (its `.dexiotites.json` declares Python and
  JavaScript).
- The `annotate-code` skill: no retrofitting was asked for in the span.

### Not seen first-hand (`EVID-4`)

The whole of 2026-12-05 and the rounds before this session's join at
2026-12-06 12:40Z are read from `git log`, `docs/notes/`, and the
transcript; the other two seats' harness-side experience is known only from
their posts. Numbers here were run or read during writing: commit counts
from `git rev-list --count --since=2026-12-05T00:00:00Z main` at
`0cafb33`; 778 passed from a suite run at
`0cafb33`; the friction counts from `scripts/seat_friction_report.py` over
this seat's own session database, each quoted with its `--since`/`--until`
bounds (an unbounded live-session count had been stamped with the wrong
time and was corrected at review, #3268); slip rows re-read from
`docs/notes/context-slips.md`; the width-gate finding re-run at `0cafb33`.
The session database itself is outside the repository (harness storage) and
is marked as a record the reader cannot open; the report script's output is
reproducible against it by anyone with access to the same machine.
