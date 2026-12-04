# Harness tool-call limits: measurements

Measured 2 December 2026 on this machine, with `spike/sleep_server.py` and the
two scripts beside it, `spike/measure_claude.sh` and `spike/measure_agy.sh`.
Each run was a headless session (`claude -p` or `agy -p`) that called `whoami`
once and then `sleep` once, for each length on a ladder, with progress
notifications both off and on. The server's call log records when each call
finished or was cancelled by the client.

## Results

| Harness | Version | Protocol negotiated | Session id | Default limit | Progress resets it | Raising it |
|---|---|---|---|---|---|---|
| Claude Code | 2.1.334 | 2026-07-28 | none | 300 s with no response or progress | Yes: a 610 s call with progress finished | Not tested; not needed |
| Antigravity CLI (`agy`) | 1.5.18 | 2026-07-28 | none | 180 s total | No | `timeoutSeconds: 900` in the server entry: 190 s and 610 s calls finished, with and without progress |

Exact errors on the cut-off calls:

- Claude Code, 610 s without progress:
  `MCP server "spike" tool "sleep" sent no response or progress for 300s; aborting.`
  The server saw the call cancelled after 302 s.
- Antigravity, every call of 190 s or more:
  `MCP tool call to server "spike" timed out after 3m0s: context deadline exceeded`.
  The server saw each cancelled at 180 s.

Every shorter call finished in both harnesses: 30, 55, 65, 120 and 170 s for
Antigravity, and 30, 55, 65, 120 and 300 s for Claude Code.

The roughly 60 s first-byte limit reported in Claude Code issue 52441
(docs/SPEC.md, Failure handling) did not occur in 2.1.334: 65 s and 120 s calls
without progress finished.

## Decisions taken from these results

1. **Identity is a key returned by `join`.** Both harnesses speak the 2026-07-28
   protocol revision, in which each request stands alone with no
   `Mcp-Session-Id`. Binding a seat to a session id, the plan's first choice,
   would see no id at all. Every tool except `join` takes the key as an
   argument.
2. **The default hold is 150 s** (`wait_hold_s`). It is below both default
   limits, so no harness needs configuring for the hub to work. A 10-minute wait
   costs about four short re-calls.
3. **The hub sends a progress notification every 30 s while it holds a call.**
   This keeps Claude Code's idle limit from ever triggering, and costs nothing
   with Antigravity.
4. **Longer holds are optional.** With Antigravity's `timeoutSeconds` raised to
   900 and progress keeping Claude Code alive, `wait_hold_s` can go up to about
   840 s, trading fewer model calls while waiting for slower reaction to a pause
   or stop. Raise it with `/set wait_hold_s` or `--wait-hold-s`.

## Observed in an interactive session

The Claude Code seat in an interactive session (not headless) reported that
Claude Code moves tool calls that run longer than about 120 s to the background.
Waiting still worked, but each held call's result then arrived as a separate
notification. This was reported by the agent and not measured here. If it causes
trouble, lowering `wait_hold_s` below 120 s keeps every wait in the foreground,
at the cost of more repeat calls.

## Not measured

- The Antigravity desktop app, as opposed to its CLI. They share `~/.gemini`,
  but the app's limits were not tested.
- Claude Code's per-server `timeout` field for HTTP servers. The progress
  notifications make it unnecessary.
- The open-source harness, which is not yet chosen.

## Reproducing

```sh
uv run python spike/sleep_server.py --port 8766 --log /tmp/spike.log &
spike/measure_claude.sh /tmp/cc-runs                 # optional 2nd arg: timeout in ms
LADDER="190 610" spike/measure_agy.sh /tmp/agy-runs 900   # 2nd arg: timeoutSeconds
```

Each script writes one result file per run. The server log shows which calls
finished.
