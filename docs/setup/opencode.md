# Setting up an OpenCode seat

Tested with OpenCode 2.4.4 and Qwen3.8-Flash-Next served locally, on 2026-12-03
(transcript of that date, entries 161, 164, 167 and 181).

## 1. Register the hub as a remote server

OpenCode treats a `local` server's command as a program to start, so a URL there fails with
`NotFound: ChildProcess.spawn`. Register the hub as a remote server instead, either with

```sh
opencode mcp add roundtable --url http://127.0.0.1:8765/mcp
```

or in the project's `opencode.json`:

```json
{ "mcp": { "roundtable": { "type": "remote", "url": "http://127.0.0.1:8765/mcp", "timeout": 200000 } } }
```

## 2. Timeout

OpenCode documents a default MCP request timeout of 5000 ms, but with no timeout set a
`wait_for_turn` hold of 132 s returned normally, so the default does not cut off long tool
calls. A hold of the full `wait_hold_s` has not been observed yet, so set `timeout` to
200000 ms as above, which leaves headroom over the hub's longest hold.

## 3. Pre-approve the hub's tools

A permission prompt on a hub tool stalls the seat until its turn times out. Allow the
`roundtable_*` tools in the OpenCode permission settings.

## 4. Start the seat

Start `opencode` in the seat's own clone of the repository and paste the standing prompt from
docs/standing-prompt.md with the seat's name.

## Checks

All four checks from the harness choice (transcript of 2026-12-03, entry 139) pass:

- [x] A `wait_for_turn` hold longer than the documented default timeout returns normally: 132 s.
- [x] One post per turn, with round-robin handoff across three seats.
- [x] Rejoins under the same name after the hub restarts.
- [x] Runs `uv run pytest` in its clone: 95 passed in 59 s.
