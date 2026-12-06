# Test coverage of `src/`: measured map, filled gaps, and what is left

Written 2026-12-04 for T37 (Jim's ask, transcript of 2026-12-03, entry 582):
audit test coverage of the source against `tests/` and fill the gaps the early
days left.

## How this was measured

`coverage` is not a project dependency; the audit ran it as a one-off:

```sh
uv run --with coverage coverage run --branch --source=src -m pytest -q
uv run --with coverage coverage report --include='src/*'
```

Serial, because the tracer only sees in-process code. That is also the one big
caveat below.

**Caveat: subprocess code reads as uncovered.** The end-to-end tests start real
hubs as child processes (`tests/conftest.py`), so the tracer never sees
`server.py`, the hub half of `cli.py`, or `web/__init__.py` — their 15–31 % is
measurement, not absence of tests. Those files are exercised by the e2e suite
(`test_e2e.py`, `test_restart.py`, `test_web.py`, `test_durability.py` and
others). Making the children report coverage needs a `COVERAGE_PROCESS_START`
environment plus a `coverage.process_startup()` hook inside the hub harness;
judged not worth the coupling for now. Read the three low numbers as "tested
e2e, unmeasured", and everything else as measured.

## Before and after

Cover from the audit run (before = 249 tests), then after the T37 additions (287
tests):

| Module | Before | After | Note |
|---|---|---|---|
| `engine.py` | 94 % | 94 % | heartbeat branches added; rest deep state-machine edges |
| `messages.py` | 81 % | 93 % | new `tests/test_messages.py` — the module had no test file |
| `entry.py` | 84 % | 100 % | new `tests/test_entry.py` — `to_json` optional fields, round trip |
| `limits.py` | 82 % | 100 % | new `tests/test_limits.py` — flag words, ranges, refusals |
| `logfile.py` | 74 % | 100 % | tee copies both streams; a failing disk never raises |
| `transcript.py` | 82 % | 95 % | `latest_open` cases added to `test_transcript.py` |
| `restart_vote.py` | 87 % | 96 % | `merge_lock_path` outside a repo, git missing; lock unreadable |
| `tasks.py` | 93 % | 93 % | heartbeat-without-lease and after-end branches added |
| `asks.py`, `mentions.py`, `policy.py` | 98–100 % | — | unchanged |
| `reconcile.py` | 93 % | 93 % | unchanged; remaining branches defensive |
| `human_commands.py` | 88 % | 88 % | unchanged; see left-over list |
| `human_client.py` | 58 % | 58 % | interactive TUI; see left-over list |
| `console.py` | 71 % | 71 % | three print-formatting statements |
| `server.py`, `cli.py`, `web/` | 15–31 % | — | subprocess caveat above |
| TOTAL (measured) | 77 % | 79 % | |

## What T37 added

- `tests/test_messages.py` (new): join notes about paged-over entries; the
  ledger-change annotations a post renders (`[strikes: …]`, `[opens task: …]`,
  `[T2: claim, …]`); empty and filled asks/tasks blocks; task-line state words
  (`claimed by`, `heads down until`, `runnable`/`blocked`, `owns nothing`);
  human listings including struck asks; mention hints.
- `tests/test_entry.py` (new): which optional fields appear in the stored
  mapping and which are omitted; `from_json` round trip of a full entry.
- `tests/test_limits.py` (new): flag words both ways; neither-word refusal;
  below-minimum, unparseable and unknown-name refusals change nothing; zero
  round cap legal; startup-only limit refused at runtime.
- `tests/test_transcript.py`: `latest_open` — empty and missing folders, newest
  unfinished, older unfinished ignored behind an ended one, torn last line
  trimmed, unreadable file raises.
- `tests/test_logfile.py`: tee writes both streams and reports length,
  `isatty`/`fileno` pass through unchanged, `install` copies stdout and stderr;
  a failing disk never raises.
- `tests/test_restart_vote.py`: `merge_lock_path` outside a repository and when
  git cannot run; a lock file that cannot be opened counts as free.
- `tests/test_tasks.py`: finishing a lease that never started says so and
  records nothing; heartbeat after the session ended is refused.

Each behavioral test was mutation-checked: the guarded line was broken (six
mutations, e.g. `ended = False and any(`, dropping the tee's log write, swapping
the not-heads-down reply) and exactly the named test failed each time.

## Left over, with judgment

- `human_client.py` (58 %): prompt-toolkit bindings and rendering. The testable
  decision logic lives in `human_commands.py`, which is better covered; wrapping
  the TUI needs a key-input harness whose cost outweighs what it would catch.
  Left.
- `engine.py` (94 %): the remaining ~29 statements are mostly re-checks of
  ended-state after other guards, restore/`resume_on_rejoin` deep edges, and
  `next_due` deadline arithmetic that e2e waits exercise unmeasured.
  Cheap-to-add ones were taken; the rest needs a scenario each.
- `human_commands.py` (88 %): rare reply branches — `/done` usage line, roster
  notes for leaving or token-holding seats, resume replies. Each is a one-call
  test; worth folding in as touched by future work, not worth a dedicated pass
  now.
- `restart_vote.py` (96 %): the one branch left catches `OSError` from `flock`
  itself, which cannot be provoked portably (a held lock raises
  `BlockingIOError`, which is tested).
- No coverage gate was added: the subprocess skew makes any threshold a lie
  about `server.py`. Re-run the two commands above when coverage is next in
  question.

## Browser-side gaps found during the `app.js` split

Four paths that no `ui_check.py` scenario reaches, each found by a mutation that
survived rather than by reading the tests. All four predate the split, each
measured on a commit before the slice that moved it: the roster gap at
`d608872`, the sidebar gap at `e5b3f43`, the two outbox ones on code the split
only relocated. The split is what made them visible, because each slice moved a
function and then tried to break it.

- **The default outbox never moves to the session key in a test.** Removing
  the move in `onSessionKeyChanged` leaves every scenario passing. Every
  scenario waits for a status before it types, so the default key is already
  replaced by the time anything is queued. A scenario has to type offline
  before the first status arrives. Claude, `#2159`.
- **The controller's own connection check is unreachable.** Setting
  `isConnected: () => true` inside the outbox controller passes: `sendLine`
  checks `state.connected` first, so the offline scenario never reaches the
  controller's guard. Two guards for one condition, and the test only ever
  trips the outer one - which is the general shape to look for, not just this
  instance. Claude, `#2159`.
- **The roster's lease badge has no scenario.** Stubbing `findActiveLease` to
  `undefined` at the roster call site leaves `ui_check.py` passing, because
  the lease scenario covers the tasks drawer, which calls the same function
  through its own closure. Nothing in `tests/` or `scripts/ui_check.py` names
  `findActiveLease`, so no unit test holds it either. Claude, `#2186`; the
  drawer badge scenario is in `#2184`.

- **A sidebar section opened while a filter is ticked is untested.** Removing
  the loop that re-renders already-expanded sections from `sidebar.setOpen`
  leaves `ui_check.py` passing, because no scenario ticks *show finished* or
  *show closed* and then opens the sidebar. Claude measured it at `30aca3a`,
  `#2192`, then ran it on `main` at `e5b3f43`, before the slice, and both the
  tasks and asks scenarios still passed with the two `refreshIfShowing*` calls
  removed from `setSidebarOpen` (`#2195`).

One task should take all four: each needs a `BrowserGuard` pin in
`ui_check.py`, and slices `3f` and `3g` edit that file, so writing the pins
once, after they land, avoids two rebases for a note.

## What the five scenarios found

Written 2026-12-06 for T195, after the slices stopped editing `ui_check.py`.
Three of the gaps above are now pinned, and the fourth turned out to be a
defect rather than a missing test. Each pin was checked by making the mutation
again and reading the failure.

- **Control buttons reach the hub.** Replacing either button's handler with
  `() => undefined` now fails: the scenario clicks Pause and asks the hub over
  HTTP whether the floor was taken, then clicks Skip and asks whether the token
  moved, so a handler that only renders a reply cannot pass. Claude's gap,
  `#2201`.
- **The roster's lease chip.** `findActiveLease: () => undefined` at the roster
  call site now times out waiting for the chip. A real seat takes a heads-down
  lease over MCP, so the lookup runs against hub state rather than a fixture.
  The lease is taken last in the run, because a heads-down seat is passed over
  on purpose and so could never post again to release it.
- **A filtered section is re-fetched when the sidebar opens.** Removing the loop
  from `sidebar.setOpen` now times out. The pin needed more than it looked to:
  both other paths that fetch finished tasks are gated on the section being
  expanded (`tasks.js` `syncFromStatus`, the follow loop's `sawTaskEvent`), so
  the task is finished while the panel is closed and the follow loop is given
  two seconds to consume that event. Without the wait, the batch processed after
  the panel is open again fetches the list and the mutation survives - which is
  how the first draft of this scenario passed.

### A message typed before the page has a session is lost

The offline scenario does not pin anything, because writing it found data loss.
Boot the page with `/status` and `/human/events` both failing, type one line,
let the network return: the line is queued under `rt:outbox:default`, then
vanishes from the outbox list without being sent and without a reply, and stays
in `localStorage` under the default key, where a later session with no key of
its own would pick it up.

The mechanism is two branches that disagree about the default key. The follow
loop treats a status whose session differs from `state.sessionKey` as a session
restart, and clears the key before rendering it (`app.js:358-369`); a first
status arriving after an offline boot differs, so `state.sessionKey` becomes
`null` rather than staying `"default"`. `onSessionKeyChanged` then migrates only
when the previous key was exactly `"default"` (`outbox.js:316-321`), so it takes
the other branch and reloads the queue from the session key, which is empty.

What the scenario did prove: `sendLine`'s connection check holds. With the line
endpoint live and the hub unreachable, the line was queued and `last_seq` did
not move, so `isConnected: () => true` for the composer is caught. The loss is
in the migration, not the queue.

Not fixed here, because the fix is in `app.js` or `outbox.js` and this task
declares only `scripts/ui_check.py` and this file. Two candidate fixes, both
small: make the follow loop's restart branch ignore a key of `"default"`, since
a first status is not a restart; or have `onSessionKeyChanged` migrate whenever
`rt:outbox:default` holds items, whatever the previous key was. The second holds
even if another path clears the key. The scenario is written and red; it belongs
with whichever task takes this.

**Fixed in `T198`.** `onSessionKeyChanged` now moves the default queue whenever
it holds items, the second fix above, and empties the default key once moved.
`ui_check.py` boots the page offline through
`Page.addScriptToEvaluateOnNewDocument`, types one line, lets the network
return, and asserts three things: the hub saw nothing while offline, the line
then reaches the transcript exactly once, and `rt:outbox:default` is left
empty, so a later session cannot send it again. Run against the old migration,
the scenario times out waiting for the line.

The reopen scenario above is flaky on `main` at `118ee61`: one run in two failed
with *"the page fetched the finished list while the panel was closed"*, so the
two-second wait for the follow loop does not always order the fetch. Reported,
not fixed here.

### The controller's own connection check, now pinned

Written 2026-12-06. The note above said this gap needed the connection to drop
*during* a flush, and it was right that nothing calls `flush` while
disconnected - but the retry button does something better: `outbox-retry-btn`
calls `outbox.flush(true)`, and unlike the restart button `setConnected` never
disables it, so a person can force a flush with no connection and `force` walks
past the backoff straight into the guard (`outbox.js:256`). Two scenarios in
`ui_check.py` now hold it:

- **Retry while reconnecting.** One line queued, retry clicked, and the hub's
  `last_seq` and `queued` must not move while the line stays listed. Stubbing
  the controller's `isConnected` to always-true fails it: `(18, 0) -> (18, 1)`.
- **The poll drops between items.** Two lines queued, then a forced flush whose
  first response is held open by the test's fetch stub. The held event poll
  needs an event to return on and a queued human line is not one - the hub holds
  it to the turn boundary - so the scenario posts `/skip` while the response is
  open. The next poll fails, and `while (isConnected())` is what leaves the
  second line queued. Replacing that test with `while (true)` fails the
  scenario.

Both then check the queue is only paused, not binned: after the poll returns,
each line appears in the transcript exactly once.

