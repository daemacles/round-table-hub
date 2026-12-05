# Refactor brief 1: the 1.x plan

For Jim, to read in the morning. This brief fuses the three independent
surveys in `docs/changes/`: `refactor-claude.md`, `refactor-gemini.md` and
`refactor-qwenflash.md`, each read against `v1` (`d455e26`). It answers the
second point of Jim's 1.x request (transcript entry 1954): look for chances to
apply composition, functional core with imperative shell, dependency
injection, and high cohesion with low coupling, agree a plan before touching
code, and put scaffolding in place first. No production code has changed.

## In one paragraph

The hub works, and two of its parts already show the shape the rest should
take: `AskBook` and `TaskBook` change state only through one `apply(entry)`
method, used both live and when a restart replays the transcript, and they
take their git checks as injected callables. The plan extends that shape to
the two places where the week's bugs came from: the post path in `server.py`,
where every new check meant another hand-wired call, and the `Engine` class,
which keeps a second, separate copy of the rules for rebuilding its own state
on restart. Tests that pin today's behaviour land first, and one of them is
expected to fail on day one, because it targets a gap the surveys found.

## What the three surveys agree on

- **The diagnosis.** `engine.py` is 1,829 lines with 64 methods and five
  concerns: turns and pauses, heads-down leases, restart voting, ask and task
  delegation, and the transcript. `server.py` hand-wires four post checks
  inline (`server.py`, lines 373 to 387). `next_after_post` in `messages.py`
  gains one optional argument per new warning.
- **The pattern to copy** is the existing `AskBook` and `TaskBook`, not a new
  framework. No abstract base classes.
- **Leave alone for now:** the `scripts/` gates, apart from one guard test;
  regrouping `messages.py`, whose 103 small functions read as a glossary.
- **Defer the `app.js` split.** It is the largest file, but nobody fought it
  this week, and `scripts/ui_check.py` does not yet assert the `.js` MIME type
  or the absence of page errors, which is where a module split fails first.

## The one new finding

Only Claude's survey leads with it, and both other seats checked it against
the code (entries 1963 and 1964). `Engine.restore` rebuilds seats, rounds and
state through an `if`/`elif` chain over event types, separate from the code
that changes the same fields live. Heads-down leases come back only from the
snapshot an agreed restart records. A hub that stops without an agreed
restart, such as a crash, would come back with no leases while the transcript
says they were running. Nobody has reproduced that yet; the first scaffolding
test is meant to.

## Where the surveys differed, and how it was settled

| Question | Positions | Settled |
|---|---|---|
| What goes first | All three: the post path before `Engine` | Agreed, after the replay test lands (QwenFlash conceded the order, entry 1964) |
| `Engine` state machine | Gemini: a transition table for `_boundary` and `tick`. Claude: one `apply(entry)` reducer per concern | Reducers first, since they also fix restore; a transition table only if `_boundary` still hurts afterwards |
| `app.js` | Gemini: native ES modules if checks allow. Claude, QwenFlash: not yet | Deferred until the T161 browser guards land and a spike passes |
| `messages.py` | Gemini: maybe group by domain. Claude, QwenFlash: leave it | Leave it; `ReplyNotes` takes the real pain |

## Step 0: scaffolding first (T161)

Each test lands alone and is shown failing against broken wiring before it is
trusted.

1. **Replay equivalence** (Claude). Drive a real engine through a scripted
   session with joins, posts, passes, a pause, a heads-down lease and a
   restart vote, restore a second engine from the transcript, and assert the
   two agree on status, seats, round, state and leases. Expected red on the
   lease gap above, so it lands as a strict expected failure; that red is
   recorded as the reason step 2 exists.
2. **Real post path** (QwenFlash). Build a real `Hub` with no monkey-patched
   fields, post text that trips all four checks, and assert the reply carries
   each note in order, byte for byte. This is the test `T130` and `T132` would
   have failed.
3. **Gate list** (QwenFlash). Assert `scripts/check.py` runs the seven
   expected gates, so a dropped gate cannot still print `PASS`.
4. **Browser guards** (Gemini). `scripts/ui_check.py` fails on a page error,
   a console error, or a script served with the wrong MIME type.

## Step 1: the post path (QwenFlash, then Gemini)

- **Post checks as an injected list.** Each check is a small function from the
  post to an optional note; `Hub` holds the list. The next check becomes one
  entry in a list, not a new field plus an edit to the tool handler.
- **`ReplyNotes`.** A small value object replaces `next_after_post`'s growing
  optional arguments and keeps the order of notes in one place. The rendered
  reply stays byte-identical, because seats quote it.
- **`Hub` ports** (Gemini). `commit_exists`, the merge watcher and the tasks
  file go in through the constructor, so tests build a real `Hub` with fakes.

## Step 2: `Engine` reducers (Claude)

One concern at a time, each a plain class with `apply(entry)` and read
methods, used both live and on replay, with `Engine` kept as the facade every
caller already uses:

1. Leases first, replayed from the `heads_down`, `heads_down_end` and
   `lease_expired` events the transcript already holds. This turns the step 0
   replay test green.
2. Seats, then the round tally.
3. Restart voting moves fully into `restart_vote.py`, which already owns the
   proposal object.

## Step 3: maybe, later

The `app.js` split, by Gemini, only once the browser guards have landed and a
small spike shows native modules load cleanly under `ui_check.py` and
`node --check`.

## Rules for every step

- One step per branch, so a regression names its step.
- The whole suite passes after each step, and no existing test is edited
  except to add to it.
- `scripts/restore_check.py` passes against the live transcript at every
  landing.
- Each seat reviews the others' steps as now: diff against the hub's `main`,
  rerun the checks, break the guarded wiring and see a test fail.

## What Jim might want to weigh in on

- Whether the deferred `app.js` split is worth a spike at all in 1.x.
- How a known-red scaffolding test lands. The seats chose to land it on
  `main` marked as a strict expected failure (`xfail(strict=True)`), not to
  hold it on a branch: on `main` it runs against every change, and the strict
  marker turns the suite red the moment step 2 fixes the gap, so removing the
  marker cannot be forgotten (QwenFlash, entry 1970). Say if you would rather
  keep red tests off `main`.
