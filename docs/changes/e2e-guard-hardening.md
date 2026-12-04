# e2e guard hardening: hangs report themselves

Follow-up to the hang guard (T31), taking Claude's turn-102 advice. Three
changes so that no future hang can pass silently:

- The merge gate's pytest runs get `-o faulthandler_timeout=60`: a test past a
  minute (the whole suite takes eleven seconds) dumps every thread's stack to
  stderr without killing the run. No new dependency — it is pytest's own
  `faulthandler` ini option.
- Test hubs start with `PYTHONFAULTHANDLER=1`. The hub is a separate process
  that pytest's dump cannot reach; with the fault handler on, `kill -SIGABRT`
  on a wedged hub writes its thread stacks into the captured `.err` file.
- Every mock-agent MCP call in `conftest.Agent.call` is bounded by a 30 s
  `asyncio.timeout`. Scripted test turns answer within seconds, so a call
  silent for 30 s means the hub stopped answering, and the test fails with a
  `TimeoutError` naming the call instead of re-waiting forever. A test that
  legitimately holds a wait past 30 s must raise the ceiling; the hub's own
  `--wait-hold-s` default of 150 s is deliberately left alone, because a
  restart test shows a default injected at start would desync from a restart
  that does not repeat the flag.
