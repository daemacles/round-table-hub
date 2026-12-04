# e2e hang guard: a hub must prove it is the one we started

## What was wrong

A merge gate on 2026-12-04 hung for seven minutes on
`test_3_two_agents_alternate_five_rounds`. The deadlocked hub's own log told the
story: seats `claude` and `gemini` from another test's session had joined it,
timed out twice, and paused it — while test_3's own agents `a` and `b` sat in
seat 3 and 4 of a session that would never hand them the token, and their
`while True` loop re-waited on a paused session forever.

Two independent defects composed into the hang:

1. `tests/conftest.py::_start_hub_once` treated *any* HTTP answer on the chosen
   port as "our hub is up." Two parallel workers that pick the same port in the
   bind race (the classic `free_port` gap) let the loser accept the winner's
   hub, because the loser's process takes ~0.5 s to fail its bind while the
   winner answers `/status` instantly.
2. `test_3`'s driver loop only ended on `your_turn` or `ended` and silently
   re-waited on anything else — including `paused`, the state a hijacked or
   otherwise derailed session lands in.

## What changed

- `_start_hub_once` now matches `/status`'s `session` id — the first entry's timestamp
  of the transcript the hub has open — against our own transcript file in our own
  per-test directory, so only our process can prove the port. The console's
  `listening:` line cannot: `cli.py` prints it before `hub.serve()` binds, a fact
  both reviewers verified when reviewing the first attempt at this fix.
- `test_3`'s driver asserts on any status other than `your_turn`, `ended`, or
  `waiting`, naming the status it got, so a derailed session fails in seconds
  instead of eating a merge gate.
- New regression test `test_start_hub_refuses_a_foreign_hub_on_the_port`: a stub
  hub answering `/status` with its own session on the port must make `start_hub`
  raise, not return. It fails with "DID NOT RAISE" against the old readiness loop
  and passes against the new one.

## Not taken

A per-test `timeout` marker was considered and skipped: the hang was not an
unbounded wait inside the hub but a mis-identified hub, and the two guards
above turn this failure family into instant, explained failures. If a future
hang survives both, the wall-clock guard is the next step, not the first.
