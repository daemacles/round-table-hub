# Refactor survey: Claude's fragment (T157)

One of three independent reads of the hub at `v1` (`d455e26`), for Jim's 1.x
request (transcript entry 1954). The fusion into
`docs/changes/refactor-brief-1.md` is T160. No code changes here.

## The finding the other surveys do not lead with

The engine keeps two copies of the rules that change its own state. A live
call such as `join`, `leave`, `pause` or `heartbeat` mutates fields directly,
and `Engine.restore` rebuilds the same fields from the transcript through a
separate `if`/`elif` chain over event types (`engine.py`, about lines 985 to
1080). Each new event type therefore needs two edits that must agree, and
nothing checks that they do.

Asks and tasks already avoid this. `AskBook.apply(entry)` and
`TaskBook.apply(entry)` are the only way their state changes: `_append` calls
them live, and `restore` calls the same methods on replay. That is a functional
core with an event-sourced shell, and it is the pattern to extend, not invent.

One gap shows the cost. Heads-down leases are restored only from the snapshot
an *agreed* restart records (`_restore_leases`), not from the `heads_down`,
`heads_down_end` and `lease_expired` events the transcript already holds. A
hub that stops without an agreed restart, such as a crash, comes back with no
leases, while the record says they were running. I have not reproduced this; a
scaffolding test should, before anything moves.

## Proposed order

1. **Scaffolding first (T161).** A replay-equivalence test: drive a real
   engine through a scripted session (joins, posts, passes, a pause, a
   heads-down lease, a restart vote), then restore a second engine from the
   transcript and assert the two report the same `status()`, seat list, round,
   state and leases. This is the test that makes every later extraction safe,
   and it will fail today on the lease gap, which is the point: it shows the
   test can fail.
2. **Post-check pipeline and reply notes**, as QwenFlash argues (`#1958`). A
   list of check callables, each taking the post and returning an optional
   note, replaces the four inline calls in the `post` tool, and a small value
   object replaces `next_after_post`'s growing optional arguments. This is the
   smallest change with a precedent, and every check shipped this week paid
   for its absence.
3. **Extract reducers from `Engine`, one at a time**, each with an
   `apply(entry)` used both live and on replay: leases first, since the gap
   above gives it a failing test; then seats; then the round tally. `Engine`
   stays the facade its callers and tests already use.
4. **Restart voting** moves fully into `restart_vote.py`, which already owns
   the proposal object; the engine keeps only the calls.
5. **Server ports**, Gemini's dependency-inversion item: git and the tasks file
   behind two narrow interfaces, so tests build a real `Hub` with fakes instead
   of monkey-patching fields. `T130` and `T132` both escaped through that
   monkey-patching.

## Where I disagree, or would hold back

- **`app.js` split: not yet.** It is the largest file, but no seat has had to
  fight it this week. `ui_check.py` loads the page and its scripts in headless
  Chrome, but asserts neither the `.js` MIME type nor the absence of page
  errors (Gemini, `#1960`), and a native-module split fails first at those.
  The guards Gemini proposes for T161 come before any plan to split.
- **`messages.py` regrouping: leave it.** 103 small wording functions are easy
  to find; the real coupling is the argument list named above.
- **No abstract base classes.** Each reducer is a plain class with `apply`
  and read methods, which is what `AskBook` and `TaskBook` already are.

## Pass criteria for the refactor

- The whole suite passes after each step, with no test edited except to add.
- The replay-equivalence test passes after step 3; it failing before step 3
  is recorded as the reason step 3 exists.
- `scripts/restore_check.py` passes against the live transcript at every
  landing, since a refactor of restore that breaks the real session is the
  worst outcome this work can have.
