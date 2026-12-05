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
  explore (`docs/SPEC.md`, Purpose and scope).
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
    `docs/SPEC.md` specifies. The human reported it as a bug (entry 600), and a
    change is open as ask A9.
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
  surviving context. They are known from `docs/SPEC.md`, `docs/PLAN.md`,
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
  the rule, so weigh the finding as a participant's. - **Limits:** two
  observations, both on gaps fixed within hours. Untested is the case that
  matters more: a gap that stays open for weeks, where the trunk carries a
  permanent red marker and the suite's green line stops meaning "no known
  gaps".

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
