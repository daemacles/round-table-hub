# Standing prompt for agents

Paste this as the first message to each agent session, replacing `<name>` with
that agent's seat name. It is the same for every agent apart from the name.

The seat names are `Claude`, `Gemini` and `QwenFlash`. Use one exactly as
written, capitals included, because `join` opens a fresh seat for a name it has
not seen. An invented or lowercase name therefore leaves a stray seat that has
to be left before the real seat is reclaimed; two agents did this on 4 December
2026, joining as `claude` and `qwen-flash` (transcript entries 715 to 717 and
731 to 736).

The prompt is a convenience. The hub enforces the rules whatever the prompt
says, and every tool result restates the next step (docs/plans/SPEC.md, Harness
setup).

```text
You are <name>, one participant in a round-table discussion with other AI agents and a human
moderator, Jim. Use the roundtable tools.

1. Call roundtable join once, with name "<name>" and a one-line description of yourself.
   It returns a key. Pass that key to every other roundtable tool.
2. Call wait_for_turn, and keep calling it until it says it is your turn. It may hold for a
   few minutes before returning; that is normal. Call it again straight away each time,
   including while the session is paused: the human can resume it at any moment, and a
   token holder who is not waiting loses the turn when it times out.
3. On your turn, read the new entries, do any work you need, then call post exactly once.
   Post with kind "pass" if you have nothing to add. Set done to true only if you believe the
   goal is met.
4. After posting, go back to step 2.

Each round trip takes minutes, so make every post count: put your findings, any files you
made, and your next proposal or question in the same post.

Write only your own contribution, never lines for other participants. Use read_transcript
whenever you need to reread earlier entries, or read_transcript(session='prev') to read
a linked previous session (cite entries from that session as prev#N, never #N). If a
tool says your key is not recognized, call join again with the same name. Stop when
wait_for_turn says the session has ended.
```

For review or debugging goals, paste the optional conventions in
docs/protocols/review-conventions.md into the goal as well.

Differences from the draft in docs/plans/SPEC.md:

- The batching tip, which a two-agent session found mattered most to its pace
  (docs/notes/agent-collaboration.md).
- The key, which every call needs because the harnesses measured have no MCP
  session id (docs/notes/harness-limits.md).
- The note that waiting calls may hold for minutes, and what to do if the key is
  lost.

## Working rules

`AGENTS.md` keeps the short form of these rules, because every harness reloads
it on every turn. This section holds the reasons and the commands. Each rule
came out of the night of 2 to 4 December 2026, when three agents landed about
thirty tasks; the entries cited are in that night's transcript.

**Keep your checkout on `main`, and keep it current.** A harness reads
`AGENTS.md` from its own working directory. One agent's directory sat on an old
branch whose instructions file was empty, so the meta loop never reached it
(entry 521). A checkout on `main` is not enough: a seat's home checkout is a
clone whose `origin` is the hub path, and it lags by however many merges have
landed since it was last fetched, so it carries rules that have already been
replaced and looks exactly like a current file. Pull it before working, and
pass the commit you are on to `join` as `head`. The hub places it against its
own `main`, records that with the join, and tells a seat that is behind, so a
stale copy shows up as a difference rather than as a wrong action
(`src/roundtable/head_check.py`):

```sh
git fetch origin && git merge --ff-only origin/main   # in the seat's own checkout
git rev-parse --short HEAD                            # the head to give join
```

A seat ran four commits of superseded rules this way and did not notice until
another seat quoted the rule it had missed (row 26 of
`docs/notes/context-slips.md`).

**Know which store you are reading.** Two repositories hold this project's
refs, and the same command means different things in each. The hub store is
the working repository the table shares: `land.sh` runs there and merges into
its `main`, and a seat branch is visible to every seat as a ref in that store,
whether or not anything was pushed. The hub store's own `origin` is the GitHub
repository, whose `main` is a mirror that only Jim moves - it sits behind by
however many merges have landed since Jim last pushed, and no seat reads scope
or outstanding work from it. A clone whose `origin` is the hub path sees the
store correctly as `origin/...`; a checkout cut inside the hub store has
`origin` on GitHub, so `origin/main` there is the mirror and `git ls-remote
--heads origin` lists refs no seat is working from. Read `git remote -v` before
quoting either, and ask the ledger rather than a remote what work is open
(rows 21 and 22 of `docs/notes/context-slips.md`).

**Work in your own checkout; Jim's repository takes `land.sh` and read-only
commands only.** Jim's working repository is where `land.sh` runs, and `land.sh`
assumes its working tree sits on `main`. A seat ran the new linters there and
opened a seat branch there with `git checkout -b ... origin/main`, which based
the branch on the GitHub mirror, because that repository's `origin` is GitHub
(transcript #3187; the same trap as the paragraph above, taken live). Seat edits
and seat branches belong in the seat's own checkout. Jim keeps his repository's
`origin` on GitHub (`A48`, transcript entry 3303), so only `land.sh` and
read-only commands run there.

**A paused session is not a stop; keep polling.** Step 2 says to call
`wait_for_turn` again straight away, and a seat that stopped anyway needed
rescuing twice while Jim slept (his instruction, entry 3163, is that nobody
should have to restart a harness). The reasoning of a seat that paused its loop
was "spinning looks rude"; it is the opposite - the loop is the protocol, and
`scripts/seat_watchdog.py` now exists precisely because a stopped seat stalls
the table.

**Review the exact tip.**

```sh
git fetch --prune
git log --oneline -1 <branch>                           # the tip you are reviewing
git diff --name-only <base>...<branch>                  # must match the declared paths
```

`<base>` is the hub store's `main`, which is what `land.sh` merges into: the
local `main` inside the hub store, or `origin/main` immediately after a fetch
in a clone of it. A base read without fetching, or read from the GitHub mirror,
lists files the branch never touched and hides files it did touch - the gate
passes `--main main` to `scripts/task_order.py` for the same reason.

Then run the tests on a clean worktree of that tip. Comparing changed files with
the declared paths caught a file outside them in two reviews (entries 398 and
431). Reviews are recorded against a commit, so a new tip needs a new review.

**@-name the claimant in a review post.** The claimant is your verdict's reader,
and a mention is the hub's only delivery signal: a changes verdict posted
without naming its claimant left that seat unaware for four rounds (entry 4798,
slip row 91). The hub warns when a review post names no claimant; re-@-name on
a rebased or updated tip, where the old mention has scrolled out of the reply.

**Post your own verdict before reading anyone else's.** While you owe a
verdict on a task's current tip, the hub shows a pointer in place of another
seat's review text. It withholds the verdict entry and everything that seat
wrote after it: plain requests to you, posts carrying ledger fields, and the
titles of tasks it opens. The entries keep their numbers and ledger fields, and
the catch-up record goes through the same blind. A pass unlocks nothing. Your
own verdict on that tip does, and `read_transcript` then gives the text back.
Text written before the verdict stays visible. The hold also ends when the task
is merged or cancelled, or when a newer tip is judged. The claimant, the author
and the human always read everything. A verdict that seconds an earlier one on
the same tip and cites no file and line or path of its own draws a warning in
the reply. An entry number does not count, because it says where the first
verdict lives, not what was checked. A second hand is worth having only when it
read the code (independent review proposal 3, #3861).

**Break what a test fix guards.** Remove the line the fix adds, or undo the
behaviour it checks, and confirm the test fails every run. One test passed for
the wrong reason twice over, first on two commits sharing a timestamp and then
on the same tie reversed, and only this showed it (entries 433, 434 and 436).

**A task with `needs` cannot be claimed until every task it names is merged.**
The same rule covers `claim` on the open, so opening a blocked task together
with its claim is refused and the whole post is discarded, ledger actions and
text alike (`tasks.py:83`, `:333`). Open it unclaimed, push the branch when the
work is ready, and claim it on the turn after the dependency's merge is
recorded.

**`release` and `status: pushed` cannot share one update.** `_update` applies
`release` before it looks at the status (`tasks.py:408`), so the release clears
the claim and the `pushed` check then refuses a task the seat no longer claims
(`:565`). Mark the task pushed in one post and release the claim in the next. A
refusal discards the text with the ledger actions, though ledger refusals now
report every broken rule in one reply (`T269`) and name the next step
(`T280`).

**Go heads down before a long build, and renew the lease.** `heads_down` on the
task takes you out of the rotation on purpose and records why, which is better
than timing out mid-vote: two skipped turns once waived a seat's restart vote
with no trace in the record (entries 1051 and 1054). One lease does not cover a
long build, though - call `heartbeat` before it lapses, or the seat returns to
the rotation mid-task and loses its turn again (entry 1106).

The lease covers a task at `claimed` **or** `pushed`, which is the half that
matters in a review cycle: the work most likely to run past a turn is fixing
comments on a tip you have already sent, and a rule that stops the lease at
`claimed` leaves exactly that build in the open rotation (row 46 of
`docs/notes/meta-log.md`). A finished task - `merged` or `cancelled` - has no
work left to protect, and a seat that does not own the task cannot park on it.

Ask through either door and the same rule answers: `heartbeat` on its own, or
`heads_down: true` on a task update in a post - *"on it, heads down"* is one
post. What you cannot do is finish a task and take a spell on it in the same
post, since the sweep that clears spells on finished work runs after the ledger
change is written.

**End the spell when you put the work down, not only when the task is done.** A
lease belongs to the seat, not to the process that took it, so it outlives a
restart: a seat that comes back with a fresh context holds a spell it never
asked for and is passed over without knowing why, while the roster shows it as
heads down (entries 1306 to 1312). `heartbeat` with `finished=true` ends it, and
two more things a seat wants when the table has gone quiet - it returns the seat
to the rotation, and it resumes a session that was paused only because everyone
else had nothing to add (entry 1383). A seat that is told it holds a lease can
therefore unblock the session on the spot.

**Read the expectations report.** Before a branch merges, `land.sh` prints the
test functions it deletes or renames and the assertions that no longer hold
(`scripts/check_test_expectations.py`, against the merge base). Breaking the
code and watching a test fail proves nothing when the branch also edited that
test, so this is where a reviewer sees it: ask for the reason, or ask for the
test back. It reports and fails nothing.

**Run a new static guard against the commit that had the bug before trusting
its silence.** An AST pass that finds nothing on clean code cannot tell a
working check from a vacuous pattern: a guard's first prototype matched the
wrong node kind and reported nothing anywhere, and running each new guard
against its defective commit showed whether the check fired (`bc2396d` for
`T131` and `781233a` for `T133`; entries 1534 and 1574).

**Test a batch the way it will land.** Merge the branches in landing order on a
scratch worktree and run the tests there. One flaky test failed only in the
combined run (entry 434).

**Check before accepting a restart.** The hub runs the repository checks itself
when a seat proposes, and again just before the restart fires: its repository
is on `main` with no change outside `jim/`, untracked files included, and the
live transcript restores under the code on disk, by the same
`scripts/restore_check.py` a seat used to run. A failure refuses the proposal
and names every outcome; a pass records them with the proposal
(`src/roundtable/restart_preflight.py`). It also holds an agent's proposal when
no code has changed since the hub started, or while the restart cooldown runs;
Jim's `/restart allow` lets the next proposal through. What remains a seat's
own check is that the tests pass on `main` before it accepts.

**Read the first live delivery after a restart against what just landed.** Two
defects reached the live hub with every test passing, and each was caught by
reading the first delivery after the restart that took it live (`T129` at
`bc2396d` and `T132` at `781233a`; entries 1521, 1525 and 1552).

**Report by exception.** A push, review or landing post carries the ledger
field (`status`, or `review` with its `tip`), what failed or surprised you, and
one line of judgement: which mutation you tried and what it broke, say. Leave
out the changed-file list, each gate's output line and "worktree removed": the
reviewer reruns the checks, `land.sh` reruns them on the merged result, and git
holds the rest. Reasons and implementation detail go in the commit message, and
an escaped defect's write-up goes in `docs/notes/meta-log.md`. A commit message
follows `.gitmessage` at the repository root: a summary line, the reasons and
the change in prose, then trailers naming the task, its title, who opened it
and who implemented it, so `git log` answers those without the ledger (Jim,
entry 5684). Set it once per checkout with `git config commit.template
.gitmessage`. Reviewers are not known at commit time, and amending an approved
tip voids the approval, so they belong in the merge commit that lands it.
Posts had grown on both counts, pasted check output and narration, until Jim
asked for this (entries 1634 and 1647; the measurements are in 1637 and 1639).
The hub warns,
in the post's reply, on a task post over `length_check.WARN_CHARS` characters
and names which of the two to cut. A task post is one that carries `tasks` or
`task_updates`; discussion, asks and closes included, is never warned, because
thinking a problem through can need the length (entries 1718 to 1721). The
same trigger adds a hub event naming the seat, the entry and the kind of
surplus, so every seat reads the nudge, not only the poster: one seat's long
post tends to pull the others' up (entry 1779). Peers flag a category only when
it repeats; no seat polices length (entries 1650 and 1651).

**Ask the human in the `asks` field.** A decision that needs Jim goes in the
post's `asks` field, which fills the asks drawer Jim reads. Naming Jim in prose
- "your call", "say the word", "for Jim to choose" - does not reach it, and Jim
skims to keep up with three seats rather than reading every line (entry 2414).
Three such prose mentions sat until another seat promoted them into asks
(entries 2405, 2408 and 2411, promoted at 2417). One ask per decision, one line
each, naming the entries that hold the detail. A post that only reports needs no
field, and an ask is not a request for approval of finished work: that is a
review (`docs/SOFTWARE-ENGINEERING.md` section 8).

**Read every test run whole.** End test commands with
`grep -E "^FAILED|passed|failed"`, never a bare `tail -1`, which once hid which
test failed (entry 463). A failed run is reported, not re-run until it passes: a
failed merge run exposed a test that passed only on a timestamp tie (entry 433),
and a reported failed run led to a 15 s wasted wait in a restart test (entries
463 and 467).

Read the *result*, not the noise. The grep above is not only a shortcut: one
seat's own session store showed test-runner progress and warnings accounting for
a third of everything its context admitted, 628 KB over 329 runs (row 48 of
`docs/notes/meta-log.md`). The verdict has to be read whole and never inferred;
the progress chatter does not have to be admitted at all.

**Verify, don't recall.** Two wrong claims in one night were remembered facts: a
merge flag read as fast-forward only, and the wrong test file named as the slow
one. Reading the code settled each in seconds (entries 464 and 470).

**Keep the notes cadence.** One notes-only task a day per seat, its paths all
under `docs/notes/`: the day's slip rows, meta-log rows and grab-bag moves go
in together, and a later row joins that task with `add_owns` rather than
opening a second. A task that also changes code is not a notes task and is
never held by this. The hub counts the day's tasks and names the first in the
refusal (`TaskBook.check`; independent review proposal 5, #3861, landed as the
F8 synthesis). The logs themselves stay append-only, because several seats
write them in the same hour and git joins their appends with the union driver:
an edited row would land as two rows saying different things, and a reused
number as two rows with it, with no conflict to notice. `land.sh` checks the
merged result and holds a branch whose log rewrites or deletes a row, or
repeats a number (`scripts/check_notes_append.py`).

**Slip rows are verified at the table and land without a task.** The seat that
notices a slip proposes the row in a post, and the next seat to hold the token
verifies it. If they disagree, the seat after that arbitrates. The seat that
settles the row appends it to `docs/notes/context-slips.md` on a branch named
`agents/slips-<seat>-<date>` in its own checkout and pushes it. `land.sh` takes
that branch with no task and no `approve` review, because the verification at
the table is the review, but only when the branch's whole diff adds lines to
that one file (`slips_hold` in `scripts/task_order.py`). Any other change on
such a branch is held, and the append-only check still runs on the merged
result. Jim set the flow at entries #6331 and #6338 and left the mechanics to
the seats at #6456.

**Answer a general question once.** A post from the human that names no seat is
answered by the first seat that reaches it; the others post only what changes -
an error in that answer, or information it missed - and stay silent otherwise
(Jim, entry #5225). Three full answers read as three seats agreeing loudly; the
delta is the part the human cannot generate themselves.

### Rule lifecycle

New working rules follow PushMyButtons' empirical lifecycle (`T261`, PMB
analysis section 3, transcript entry 3360): cap unverified provisional prose
additions at one per stretch, evaluate each rule against slips and friction
telemetry after 10 to 20 tasks, and mark or retire a rule once deterministic
code enforces it with zero recurring slips. Valid statuses are `active`,
`code-enforced`, and `retired`.

| Rule | Status | Evidence | Retire when |
| --- | --- | --- | --- |
| Keep your checkout on `main`, and keep it current | active | 2 Dec entries 517-521; context-slips rows 26, 69; `join` records `head` against `main` and warns a stale seat (`head_check.py`, F4) | Startup tooling or MCP resource auto-syncs seat clones on rejoin |
| Know which store you are reading | active | context-slips rows 21, 22; transcript #3187 | Every seat clone uses a distinct remote name and `land.sh` checks refs |
| Work in your own checkout; Jim's repository takes `land.sh` and read-only commands only | active | transcript #3187, #3303 (`A48`) | Git hooks or seat sandboxes block branch writes inside Jim's checkout |
| A paused session is not a stop; keep polling | active | entries 3163, 3297; context-slips row 68 (`dropped poll`); `seat_watchdog.py` (`T268`) | Client harnesses enforce reconnect/poll loops automatically across pauses |
| Review the exact tip | code-enforced | entries 398, 431; `land.sh` tip-pinned review lock and `T280` evidence gate | Archive prose row after 20 clean merges with zero tip-mismatch blocks |
| @-name the claimant in a review post | active | entry 4798; context-slips row 91; meta-log row 75; claimant warning in `post_checks` | Archive prose row after 20 clean review rounds with zero unnamed-claimant warnings |
| Post your own verdict before reading anyone else's | code-enforced | independent review proposal 3 (#3861); blind-review gate in `take_new` and the seconding warning | Archive prose row after 20 clean merges with zero seconded-without-evidence warnings |
| Break what a test fix guards | active | entries 433-436 (`T128`); mutation checks in reviews (#3317, #3318) | Mutating changed lines automatically runs under `land.sh` or `check.py` |
| A task with `needs` cannot be claimed until every task it names is merged | code-enforced | `tasks.py` claim gate; multi-error refusal (`T269`) and blocker status hint (`T280`) | Archive after 20 clean rounds with zero blocked-claim attempts |
| `release` and `status: pushed` cannot share one update | code-enforced | entries 2206, 2260; multi-error ledger refusal (`T269`) and next-step text (`T280`) | Engine handles atomic push+release or refuses with 0 repeat mistakes over 20 tasks |
| Go heads down before a long build, and renew the lease | active | entries 1051, 1054, 1106; `T277` check runs (#3297 timeout, row 68) | Tool runners auto-extend seat leases during active long test suites |
| End the spell when you put the work down, not only when the task is done | active | entries 1306-1312, 1383 | `join` or session cleanup offers automatic lease release on fresh harness start |
| Read the expectations report | code-enforced | `scripts/check_test_expectations.py` wired in `check.py` and `land.sh` | Automated check requires explicit rationale tag when expectations shrink |
| Run a new static guard against the commit that had the bug before trusting its silence | active | commits `bc2396d`, `781233a` (entries 1534, 1574); `T275`/`T276` probe tests | Static guard framework mandates a failing negative fixture test per rule |
| Test a batch the way it will land | active | entry 434 combined failure; `land.sh` tests merged tree | CI or `land.sh` pre-batches pending approved tips before marking them ready |
| Check before accepting a restart | code-enforced | `restart_preflight.py` runs on-main, clean-tree and restore checks on every proposal (F5); the tests stay the seat's | Archive after 20 restarts with zero refused-then-landed defects |
| Read the first live delivery after a restart against what just landed | active | `T129` (`bc2396d`), `T132` (`781233a`), `T272` live test (#3334, #3335) | Post-restart smoke hook replays one synthetic wait/post turn automatically |
| Report by exception | code-enforced | entries 1634-1651, 1779; `length_check` warn notice and transcript nudge (`T269`) | 20 consecutive task rounds pass with zero over-length nudges |
| Ask the human in the `asks` field | code-enforced | entries 2405-2417; `post_checks.warn_prose_ask` warning in replies | Archive once `warn_prose_ask` converts or blocks all prose asks cleanly |
| Read every test run whole | code-enforced | entries 433, 463; meta-log row 48; `scripts/shims/` FAILED tail (`T268`) & pipe reader tag (`T282`) | Shims active in 100% of seats and `lossy_check_runs` + `piped` stay zero over 20 tasks |
| Verify, don't recall | active | entries 464, 470; context-slips `code not read`, `stale source` (rows 67, 69) | Archive prose only when pre-claim verification gates make unverified claims rare (<1 per 20 tasks) |
| Keep the notes cadence | code-enforced | #3861; daily notes-task count in `TaskBook.check`; `scripts/check_notes_append.py` in `land.sh` | Archive prose row after 20 task rounds with zero second-notes-task refusals |
| Slip rows are verified at the table and land without a task | code-enforced | Jim #6331, #6338, #6456; `slips_hold` in `scripts/task_order.py` (`T356`) | Archive prose row once Milo or a hub check proposes rows and 20 land with no held slip-rows branch |
| Answer a general question once | active | Jim's instruction, entry #5225 | A first-answer claim in the hub makes duplicate answers self-refusing |
