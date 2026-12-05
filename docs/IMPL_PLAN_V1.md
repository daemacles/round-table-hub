# Round Table Hub v1: implementation plan

## Context

`SPEC.md` (root, untracked; second draft, 2 Dec 2026) specifies a localhost
MCP-over-HTTP hub that lets Claude Code, Antigravity and (later) an open-source
harness hold one turn-ordered conversation with Jim, with no API keys. The repo
has only scaffolding (AGENTS.md, docs/COMMENTING.md, skills). Jim accepted all
defaults from the question round:

- This machine (`spiel`) is the T7920; build and test here.
- Timeout-measurement **spike** first, before the real build.
- Seat identity = MCP session id (`Mcp-Session-Id`), with a `join`-returned key
  as fallback. **Superseded by the spike:** both harnesses speak MCP 2026-07-28,
  which has no session id, so the key is the mechanism. See "Changes during the
  build" below.
- v1 is done without the open-source harness; its setup note is a stub.
- Move the spec to `docs/SPEC.md` and commit it before any code.
- This plan is also saved as `docs/PLAN.md` for review.
- Resolved gaps: the Options table wins over the shorter `/set` list; JSON
  Schema written from the field table (diagrams lost in export); a `pass` with
  `done: true` counts as a done vote; a late joiner enters the rotation from the
  next round; hub and human client are two programs talking plain HTTP; tooling
  is `uv`, pytest, `ruff check --select D`.

Current state: phases 0 to 4 done on branch `plan/v1`; phase 5 harness setup
notes written and acceptance 9 and 10 run headless (results in
`docs/notes/acceptance.md`); the live run with Jim and the pull request remain.

## Changes during the build

| Planned | Built | Why |
|---|---|---|
| Identity by `Mcp-Session-Id` | A key returned by `join`, passed to every other tool | Both harnesses negotiate MCP 2026-07-28, where requests carry no session id (docs/notes/harness-limits.md) |
| `wait_for_turn` takes no arguments (spec) | `wait_for_turn(key)`; likewise `post`, `read_transcript`, `leave` | Follows from the key |
| Entry has the spec's seven fields | System entries add an optional `event` object | Lets a restarted hub rebuild seats, round and limits without parsing prose |
| Hold time from measurements | `wait_hold_s` 150 s by default, progress notification every 30 s | Antigravity cuts calls at 180 s; Claude Code after 300 s idle, reset by progress |
| `human/client.py`, `roundtable-human` | `human_client.py`, `roundtable`; command parsing in `human_commands.py` on the hub | One flat package; the hub owns parsing so every client behaves the same |
| Acceptance 9 and 10 run with Jim | Run headless by `scripts/live_acceptance.py`; the interactive run with Jim still to do | Both harnesses have a headless print mode |
| — | A paused session holds `wait_for_turn` like a normal wait | Returning `paused` at once would make paused agents spin, spending a model call per call |
| All-pass: every seat passes in one round (spec) | A human message, or a goal change, cancels the round's passes; a goal change also cancels done votes | Seats that passed had not seen the new input; found by the Claude and Gemini seats (docs/notes/agent-collaboration.md); kept by Jim, 2 Dec 2026 |

## Architecture in one paragraph

**Functional core, imperative shell.** All floor-control rules live in a pure,
synchronous engine that takes the current time as an argument and returns
events; it has no I/O, no asyncio and no MCP. A thin async shell wraps it: the
MCP server (agent tools), HTTP routes (human client), a deadline timer, the
JSONL writer and console logging. Tests 1–8 drive the engine directly with a
fake clock, then again end to end through real HTTP with scripted mock clients.

## Package layout (`src/roundtable/`)

| Module | Responsibility |
|---|---|
| `entry.py` | `Entry` dataclass (7 fields), `Kind` enum, to/from JSON |
| `schema/entry.schema.json` | Shipped JSON Schema for one transcript line |
| `transcript.py` | Append (write, flush, fsync) before ack; load/replay; drop a torn final line with a warning |
| `policy.py` | `next_seat(seats, current)`: round-robin, the single function v2 replaces |
| `engine.py` | Session state machine (Lobby/Running/Paused/Ended), seats, token, round, per-participant delivery cursor, human queue, timeout counters, limits, all-pass / all-done / round-cap / checkpoint rules |
| `limits.py` | Option defaults, types, which are `/set`-able, validation |
| `server.py` | FastMCP app: 5 tools, session-id binding, long-poll waiters, deadline timer, custom HTTP routes for the human |
| `messages.py` | Every next-step sentence and refusal text in one place, so tool results stay consistent |
| `console.py` | Timestamped stdout events, stderr warnings, verbose per-call detail |
| `cli.py` | `roundtable-hub` entry point: options, port-in-use exit, reopen-paused, SIGINT shutdown |
| `human_commands.py` | Parses the human's input line into engine calls; used by the hub's HTTP route |
| `human_client.py` | `roundtable` terminal client (prompt_toolkit): live transcript, status line, input |

Tests in `tests/`: `test_engine_*.py` (pure), `test_transcript.py`,
`test_e2e_*.py` (real hub on an ephemeral port, mock clients via the MCP SDK's
streamable-HTTP client), `test_durability.py` (subprocess kill -9 and restart).

## Key design decisions

- **Engine API shape:** commands (`join`, `post`, `leave`, `human_say`,
  `human_command`, `tick(now)`) return a list of new entries plus state changes;
  the shell persists entries first, then wakes waiters. `next_deadline()` tells
  the shell when to call `tick`.
- **Long polling:** each `wait_for_turn` awaits an `asyncio.Event` for that
  participant, capped at `wait_hold_s`; returns
  `your_turn | waiting | paused | ended`, new entries since that participant's
  cursor, round, and the turn deadline. The spike decides whether progress
  notifications during the hold keep a harness's call alive.
- **Identity:** `join` returns a key; every other tool takes it. Rejoin by name
  issues a new key and invalidates the old one (system event). An unknown key is
  refused with "call join".
- **Turn boundary:** on a post, timeout, skip or holder leave → append post,
  flush queued human messages, apply pending leaves/late joins, evaluate
  round-end rules, grant next.
- **Round-end rules, in order:** round cap → Ended; all done → Paused, awaiting
  human confirm (`/end` or `/resume`); all pass → Paused; checkpoint → Paused.
- **Timeouts:** per-seat consecutive counter, reset on a post; at
  `timeout_pause_after` the hub pauses and tells the human.
- **Edge choices (proposed):** `/start` needs at least 2 seats; a holder that
  leaves ends its turn immediately; human messages carry the current round;
  human name is fixed, `jim`.
- **Persistence:** first entry is a `system` "session started" event with the
  starting limits; every `/set`, goal, join, leave, rebind, pause, resume, skip,
  timeout and end is an entry, so replay reconstructs the full state. File name
  `transcripts/<UTC start>.jsonl`. Reopening replays it and forces Paused.
- **Human endpoints** (FastMCP custom routes, same port): `POST /human/say`,
  `POST /human/command`, `GET /human/events?since_seq=` (long poll),
  `GET /status`.

## Phases

Each phase ends with its gate: tests green, `ruff check --select D` clean,
commit.

0. **Housekeeping.** Move `SPEC.md` → `docs/SPEC.md`, save this plan as
   `docs/PLAN.md`, commit. `uv init` package layout, pin current `mcp` SDK,
   prompt_toolkit, httpx; dev: pytest, anyio, jsonschema, ruff. Fetch
   `ruff-docstrings.toml` from dexiotites `instructions/lint/` and wire it into
   `pyproject.toml`. Confirm the SDK runs on Python 3.14 (fall back to a
   uv-managed 3.13 if not).
1. **Spike: harness limits.** `spike/sleep_server.py`: one MCP HTTP server with
   `sleep(seconds, progress: bool)` and `whoami()` (echoes the session id).
   Measure:
   - Claude Code: I run `claude -p` headless with `--mcp-config` and
     `--allowedTools` at 30/55/65/120/300/610 s, with and without progress, and
     with `.mcp.json` `timeout`.
   - Antigravity: Jim runs the same ladder; I give exact steps and a fill-in
     reply.
   - Session-id stability across calls and after a reconnect, in both harnesses.
   Output: `docs/notes/harness-limits.md` and the chosen default `wait_hold_s`.
   Spike code stays in `spike/`, not the package.
2. **Core engine + transcript.** `entry`, schema, `transcript`, `policy`,
   `limits`, `engine`. Engine-level tests for acceptance 1–7, plus all-pass,
   all-done, checkpoint, skip, leave, late join, rejoin, `/set` and `/get`.
   Transcript tests: fsync ordering, schema conformance of every line, torn-line
   recovery, replay equals live state.
3. **MCP server + hub CLI.** `server`, `messages`, `console`, `cli`. Tool
   descriptions written to stand alone with no prompt. E2E tests rerun 1–7 over
   HTTP with mock clients; `test_durability.py` covers 8 (kill -9, restart, no
   gaps or duplicates, reopens Paused). Also test port-in-use exit status and
   the SIGINT shutdown that answers open waits.
4. **Human client.** `human_client.py` with all nine commands, queued-message
   indicator, distinct system-event styling, status line. E2E test drives the
   HTTP routes; manual run for the terminal UI.
5. **Real harnesses.** `docs/setup/claude-code.md`, `docs/setup/antigravity.md`,
   `docs/setup/open-source.md` (stub), and `docs/standing-prompt.md`. Each
   covers registration, timeout setting and pre-approving the tools. Run
   acceptance 9 (10-minute wait in each) and 10 (Claude Code + Antigravity, 3
   rounds, one interjection) with Jim. Record results in
   `docs/notes/acceptance.md`.
6. **Wrap-up.** README with quick start, final lint gate, open the PR, offer a
   retrospective part (`write-retrospective` skill).

## Acceptance test map

| # | Check | Phase | How |
|---|---|---|---|
| 1 | Join | 2 | engine + e2e |
| 2 | Refusal | 2, 3 | engine + e2e |
| 3 | Alternation | 2, 3 | engine + e2e |
| 4 | Interjection | 2, 3 | engine + e2e |
| 5 | Pause | 2, 3 | engine + e2e |
| 6 | Timeout | 2, 3 | fake clock; e2e with a 1 s timeout |
| 7 | End | 2, 3 | engine + e2e |
| 8 | Durability | 3 | subprocess kill -9 |
| 9 | Long wait | 5 | Jim + me, real harnesses |
| 10 | Live session | 5 | Jim + me, real harnesses |

## Risks

- **Claude Code HTTP ~60 s first-byte limit (Issue 52441).** If confirmed and
  progress doesn't help, `wait_hold_s` drops to ~50 s; that costs a model call
  per hold while waiting. The spike quantifies this before anything depends on
  it.
- **Session id not stable in a harness.** Fall back to a `join` key echoed on
  each call.
- **Python 3.14 vs SDK.** Checked in phase 0.
- **Antigravity's tool approval UX.** Unknown until phase 5; it would show up as
  timeouts.

## Verification

- `uv run pytest` passes (acceptance 1–8 at engine and e2e level).
- `uv run ruff check --select D .` passes.
- Manual: start `roundtable-hub`, two mock agents plus `roundtable-human`; run
  `/start`, interject, `/pause`, `/resume`, `/skip`, `/set`, `/get`, `/end`;
  validate the JSONL against the schema.
- Real: acceptance 9 and 10 with Claude Code and Antigravity, logged in
  `docs/notes/acceptance.md`.
