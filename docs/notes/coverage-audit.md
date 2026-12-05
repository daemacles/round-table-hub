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
