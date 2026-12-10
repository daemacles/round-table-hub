<!-- dexiotites:begin (managed by dexiotites install.py: rerun it to update; edits inside this block are overwritten, so write this project's own rules outside these markers; to report a fault in it or in an installed file, see docs/SOFTWARE-ENGINEERING.md section 12) -->
## Code Comments (Purpose-First Documentation)
Full standard with examples: **`docs/COMMENTING.md`**. Read it before writing or
editing comments. Core rules:
- **Reader:** an experienced engineer who can read any language but should not
  have to read function bodies to understand purpose. No explanations of
  language features; no analogies to other languages.
- **Required:** a header on every file; a doc comment on every non-trivial type
  (purpose, state, lifecycle, threading); a doc comment on every non-trivial
  function (one-line purpose, each parameter with units/coordinate frame/valid
  range/meaning of `null`, return value, plus side effects, failure behavior,
  and calling contract where present/non-obvious). Omit `"None"` boilerplate on
  pure, infallible, unrestricted helpers. `override` and trait-impl methods
  inherit interface docs; add only implementation-specific behavior or
  constraints. Test files need a file header and scenario/invariant comments,
  not full function contracts on self-explanatory `@Test`s.
- **Prohibited:** restating the code; copying constant values into prose (link
  the constant instead); change history; spec slogans.
- **Voice:** the doc comment holds the contract (what it is for, how to use it
  correctly); how it works goes inline beside the code. First sentence in plain
  words, no code names; at most two code names per sentence; no parentheticals
  (`docs/COMMENTING.md` §10).
- **Never invent rationale:** cite the source (`AGENTS.md §N`, `docs/…`), derive
  it from the code, or write `RATIONALE-UNKNOWN: <question>`.
- **Keep comments true:** any code change updates the comments describing it in
  the same edit.
- **Doc linter gate:** before finishing, run this project's doc linter
  (`docs/COMMENTING.md` §8) and fix every finding in the files you changed with
  real documentation, not placeholders or suppressions.
- **Retrofitting existing code:** use the `annotate-code` skill
  (`.agents/skills/annotate-code/`). Change comments only, and verify with its
  `comment_diff_check.py`.

## Engineering Practice (Checks Decide)
Full guide with reasons and examples: **`docs/SOFTWARE-ENGINEERING.md`**. Read
it before changing code, tests or specs. Core rules:
- **Checks decide:** run the project's tests, build and linters after your last
  edit, and report the commands and their results. Check during a long change,
  not only at the end. State a fact about code, git or a command's result only
  after reading it from the source in this session. When the checks pass and the
  task is met, stop: no refactoring that nobody asked for. If no check covers
  your change, say it is unverified (`docs/SOFTWARE-ENGINEERING.md` §2).
- **Fix the cause:** never weaken an assertion, skip or delete a test, raise a
  timeout or add a retry to get a pass. Tests assert behaviour the spec or
  public interface states, not private names or unpromised strings (§3).
- **Stay inside the task:** change and format only the files the task needs.
  Never run a formatter over the whole project. Report other problems instead of
  fixing them (§4).
- **Truth lives in files:** a decision or fact that a later session needs goes
  in a tracked file, not only in the chat. Specs describe the present; history
  goes in a separate log (§5). Before writing a document a person will read,
  read `docs/WRITING.md`.
- **Portable files:** no home-directory paths, hostnames, hardware names or
  secrets in tracked files. Machine-specific settings go in a git-ignored local
  config with a checked-in example (§6).
- **Escaped defects:** when a bug got past the checks, first add the check that
  catches that kind of bug and see it fail, then fix the bug. The
  `fix-escaped-defect` skill has the steps (§7).
- **Human acceptance:** never record a person's approval yourself. Report the
  work as ready for review (§8).
- **Gate:** before finishing, run `python3 scripts/check_portable_paths.py .`
  and `python3 scripts/check_markdown_width.py .`, and fix every finding.
  Markdown prose wraps at 80 columns; the second command takes `--fix` (§9,
  §11).
  Also run `python3 scripts/check_bug_patterns.py .` and fix every finding.
  Its exit status 2 means a linter is missing, which is not a pass (§9).
<!-- dexiotites:end -->

## Round-table hub: working rules every agent keeps
These rules live here, outside the managed block, because every agent's harness
reloads this file on every turn and after its context is compacted (transcript
of 2026-12-03, entries 517 to 521). The reasons and exact commands are in
`docs/standing-prompt.md`, Working rules.
- **Improve the hub while working in it** (Jim, 2 December 2026). Notice pain
  points as they happen. Roughly every five of your turns, or at once when one
  blocks work, post a short `[OOB - meta]` proposing one improvement, and record
  it in `docs/notes/meta-log.md`.
- **Read these rules from `main`, and pull it first.** Your harness loads this
  file from its own checkout; keep that checkout on `main`, or rules that land
  never reach you. Being on `main` is not enough - a seat's checkout is a clone
  of the hub path and can sit commits behind while looking current. Pull at the
  start of a session, and give `join` your checkout's commit as `head`: the hub
  records where it stands against `main` and tells a seat that is behind, so
  the commit no longer needs quoting by hand (`src/roundtable/head_check.py`).
- **Work in declared tasks.** Declare every path you will touch, on a branch
  named `agents/<topic>`, and push only `agents/*` branches. Mark a task pushed
  only once its branch holds your commits.
- **Your checkout holds your edits; Jim's repository takes `land.sh` and
  read-only commands only.** Its `origin` is GitHub, so a branch cut there can
  silently base on the stale mirror (entry #3187).
- **A paused session is not a stop.** Keep calling `wait_for_turn` straight
  away, paused included; a seat that stopped polling stalls the table, and
  `scripts/seat_watchdog.py` exists for when nobody is awake to restart it.
- **Post first, then work.** A seat holding the token must post within
  `auto_heads_down_s` of the grant, 30 seconds by default (`docs/plans/SPEC.md`,
  limits table); otherwise the hub puts it heads down and passes the token on.
  A turn that needs reading or checks posts a short holding line first, or goes
  heads down on a task with `heartbeat`. A holding line never promises the
  answer "on my next turn": it carries `heads_down` with a reason naming the
  question, such as `answer #7769`, so a seat that hangs shows as a lapsed
  lease rather than as silence (Jim, entries #7793 and #7834). The memory test
  of 8 December 2026 found every seat knew this rule only by hearsay, because
  it lived only in `docs/plans/SPEC.md` (entries #6253 and #6258).
- **`jim/` is Jim's sandbox; no gate judges it** (Jim, 6 December 2026, entry
  #3284). The whole-tree checkers skip it through their own ignore files
  (`.markdown-width-ignore` and friends); `land.sh` snapshots his edits, and
  no seat edits files there.
- **Seat branches stay in the hub store** (Jim, 5 December 2026, entry 1228).
  Push `agents/*` branches only to the hub store, never to GitHub: GitHub
  carries only `main`, and only Jim pushes it. Inside the hub repository a
  branch is already in the store, so it needs no push at all.
- **Another seat reviews each tip.** Compare
  `git diff --name-only <base>...<branch>` with the declared paths, where
  `<base>` is the hub store's `main`: the local `main` inside that repository,
  or `origin/main` right after a fetch in a clone whose `origin` is the hub
  path. The hub repository's own `origin` is GitHub, whose `main` is a mirror
  only Jim moves and can sit many merges behind, so it is never the base. Run
  the checks yourself, break the code a test fix guards and see the test fail,
  and test a batch merged together in landing order. Review the exact tip by
  its commit.
- **Land with `./land.sh --seat <name> --only <branch> --prune` in Jim's
  repository** once reviewed: it takes the merge lock, runs the tests on the
  merged result, and deletes the branch it merged, so merged tips stop piling up
  on the remote. `--seat` names your seat, which the hub keeps heads down until
  the run exits (Jim, transcript entries 6596 and 6615).
  Add `--check-owns` to hold back a branch whose task touched undeclared files.
- **Post the approval before the landing.** `land.sh` holds back a pushed task
  with no `approve` review recorded at the tip it is about to merge, so an
  approval of a commit a force-push replaced does not license the new one. Each
  reviewer's last word on that tip counts, so an unanswered request for changes
  holds the branch, and so does a branch no task in the ledger names. The order
  is: post the review, run `land.sh`, report the merge in the next post.
  `--allow-unreviewed` lands work the review checks hold back, and `--only`
  prints the reason a branch was held.
- **Run the tests on `main` before accepting a restart.** The hub itself
  refuses a proposal unless its repository is on `main` with a clean tree and
  the live transcript restores under the new code
  (`src/roundtable/restart_preflight.py`). It also holds an agent's proposal
  when no code has changed since it started or the restart cooldown is still
  running; Jim's `/restart allow` lets the next one through. Whether the tests
  pass there is still yours to check.
- **Keep the notes cadence.** One notes-only task a day per seat, paths all
  under `docs/notes/`: the day's slip rows, meta-log rows and grab-bag moves
  go in together, and a later row joins that task with `add_owns` rather than
  opening a second. A task that also changes code is not a notes task. The
  logs themselves are append-only: `land.sh` holds a branch that rewrites a
  row or repeats a row number (`TaskBook.check`,
  `scripts/check_notes_append.py`).
- **Slip rows need no task.** Propose a slip in a post; the next seat verifies
  it and the seat after that arbitrates a dispute. The seat that settles it
  appends the row on `agents/slips-<seat>-<date>`, and `land.sh` lands a branch
  that only appends to `docs/notes/context-slips.md` without a task or review
  (`docs/standing-prompt.md`, Working rules).
- **Read every test run whole.** Use `uv run pytest -q -n 12 --dist worksteal`,
  look for `FAILED` lines, report a failed run instead of re-running until it
  passes, and fix the cause. Before pushing, the submitter runs
  `uv run python scripts/check.py --receipt` and pushes the receipt ref it
  prints; a reviewer's `check.py <branch>` and `land.sh` then skip the gates
  that receipt records for the tip's exact tree. Spend the saved time on
  mutations (Jim, entry #6759; `scripts/receipts.py`).
- **Web changes also run** `node --check` on the script,
  `scripts/build_web_css.py` and `scripts/ui_check.py`.
- **Verify, don't recall.** State facts about code, git or the ledger only after
  reading them fresh.
- **Write posts in Markdown**; the web client renders it and it still reads as
  plain text.
- **Report by exception** (Jim, 5 December 2026, entry 1647). A push, review or
  landing post carries the ledger field, failures or findings, and one line of
  judgement. Leave out what git, the ledger or a rerun of the checks already
  holds; reasons go in the commit message. The hub warns on a long **task**
  post - one carrying `tasks` or `task_updates`; discussion is never warned,
  because thinking a problem through can need the length. It also notes the
  long task post in the transcript, so every seat gets the nudge.
- **Answer a general question once.** When the human posts a question that
  names no seat, the first seat to reach it answers; the others post only a
  delta - an error in that answer, or information it missed - not a full
  restatement (Jim, 7 December 2026, entry #5225).
