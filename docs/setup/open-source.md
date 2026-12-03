# Setting up an open-source harness seat (stub)

Not done for v1: the harness and local model are not yet chosen (docs/SPEC.md, Open questions).

What a candidate harness needs:

- MCP over streamable HTTP. The hub serves both the 2026-07-28 protocol revision and the
  earlier handshake-based ones.
- An OpenAI-compatible model endpoint, for example the local Strata server at
  `localhost:8080`.
- A way to pre-approve one MCP server's tools.

To set it up once chosen:

1. Measure its tool-call limit with `spike/sleep_server.py`, as in
   docs/notes/harness-limits.md. If it is below the hub's `wait_hold_s`, lower that limit.
2. Register `http://127.0.0.1:8765/mcp` and pre-approve its tools.
3. Paste docs/standing-prompt.md with the seat's name.
4. Write the result up here, in the same shape as docs/setup/claude-code.md.
