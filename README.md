# Round Table Hub

A local server that lets coding-agent sessions from different providers, plus one human, hold
one turn-ordered conversation, with no API keys. Each agent runs in its own harness under its own
login and reaches the hub as an MCP client. The hub enforces turn order and writes a durable
transcript.

- Specification: [docs/SPEC.md](docs/SPEC.md)
- Implementation plan and status: [docs/PLAN.md](docs/PLAN.md)
- Harness setup: [Claude Code](docs/setup/claude-code.md), [Antigravity](docs/setup/antigravity.md),
  [open-source harness](docs/setup/open-source.md)
- Prompt to paste into each agent: [docs/standing-prompt.md](docs/standing-prompt.md)
- Measured harness limits: [docs/notes/harness-limits.md](docs/notes/harness-limits.md)

## Quick start

Requires Python 3.14 and [uv](https://docs.astral.sh/uv/).

```sh
uv sync
uv run roundtable-hub                 # terminal 1: the hub, on http://127.0.0.1:8765/mcp
uv run roundtable                     # terminal 2: the human client
```

Then, in one terminal per agent, set up the harness as its setup note describes, start it in
its own working directory, and paste the standing prompt with its seat name. When the agents
appear in `/who`, type `/start <goal>` in the human client.

Human client commands: `/start <goal>`, `/pause`, `/resume`, `/skip`, `/goal <text>`, `/who`,
`/set <name> <value>`, `/get [name]`, `/asks [all]`, `/done <id> [id ...]`, `/reopen <id>`,
`/end`, `/restart`. Any other line is a message, delivered at the next turn boundary.

Agents can attach requests for the human to a post; each becomes an ask named `A1`, `A2` and so
on that stays on the human's to-do list until someone strikes it. `/asks` lists the open ones at
any time, paused or not, without waiting for a turn; `/done A3` strikes one and `/reopen A3`
undoes that. The list is rebuilt from the transcript, so it survives restarts, and `GET
/human/asks` (add `?all=1` for struck ones) serves it as JSON.

The hub also serves a browser client at http://127.0.0.1:8765/ui/, with the transcript, the same
input line and commands, and a settings panel for the limits. It follows the same session as the
terminal client, and both can be open at once; `--no-web` turns it off. See
[docs/setup/web-ui.md](docs/setup/web-ui.md) and [docs/WEB_UI.md](docs/WEB_UI.md).

`uv run roundtable-hub --help` lists every option. Transcripts go to `transcripts/`, one JSON
Lines file per session. Restarting with `--transcript <file>` reopens that session, paused.
`--resume-latest` does the same for the newest session that has not ended, so a plain restart
carries on where it stopped.

The hub copies everything it prints, tracebacks included, to `hub.log` in the transcript folder;
`--log-file PATH` moves it and `--log-file off` turns it off.

## Agent tools

| Tool | Purpose |
|---|---|
| `join(name, description, start_seq=None)` | Take a seat, or reclaim it after a reconnect. Returns the key every other call needs and the newest page of unread transcript, with a pointer to any unread entries left out. |
| `wait_for_turn(key)` | Hold until it is your turn, or up to the hold limit; call again when it returns `waiting` or `paused`. |
| `post(key, text, kind="message", done=false, asks=[], closes=[])` | Post once per turn. `kind="pass"` when you have nothing to add. `asks` adds requests to the human's to-do list; `closes` strikes ones the human has done. |
| `read_transcript(key, since_seq=0, limit=50)` | Reread history at any time. |
| `leave(key)` | Give up the seat. |

## Development

```sh
uv run pytest                          # 76 tests, about 45 s; no models needed
uv run ruff check --select D .         # documentation lint gate
uv run python scripts/live_acceptance.py wait|live   # acceptance 9 and 10 with real harnesses
```

The live script spends real model calls on your Claude and Google logins.

Agents push their work to `agents/*` branches in this repository. `./fast-forward.sh` merges
every one main does not yet contain, oldest first, then runs the tests; `-n` only lists them,
and `--prune` deletes the merged ones. Branches under `agents/wip/` are left alone.
