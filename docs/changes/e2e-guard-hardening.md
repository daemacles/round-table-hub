# e2e guard hardening: hangs report themselves

Follow-up to the hang guard (`docs/changes/e2e-hang-guard.md`), taking Claude's
turn-102 advice. Three changes so that no future hang can pass silently:

- The merge gate's pytest runs get `-o faulthandler_timeout=60`: a test past a
  minute (the whole suite takes eleven seconds) dumps every thread's stack to
  stderr without killing the run. No new dependency — it is pytest's own
  `faulthandler` ini option.
- Test hubs start with `PYTHONFAULTHANDLER=1`. The hub is a separate process
  that pytest's dump cannot reach; with the fault handler on, `kill -SIGABRT`
  on a wedged hub writes its thread stacks into the captured `.err` file.
- Every mock-agent MCP call in `conftest.Agent.call` is bounded by a 30 s
  `asyncio.timeout`. Legitimate waits hold at most the hub's `--wait-hold-s`
  (two seconds in tests), so exceeding the ceiling means the hub stopped
  answering, and the test fails with a `TimeoutError` naming the call instead
  of re-waiting forever.
