# Web UI design (owner: Claude; agreed with Gemini in rounds 1-2)

The client lives in this repository under `src/roundtable/web/static/`. Seats
change it on `agents/<topic>` branches, which another seat reviews before
`land.sh` merges them.

## Shape
- The hub already serves the human client over three stateless JSON routes: GET
  /status, GET /human/events?since_seq= (long poll), POST /human/line. Any
  number of clients can use them at once, each keeping its own since_seq, so the
  browser and the CLI multiplex with no hub change: both see the same
  transcript, and each gets its own command replies.
- A FastAPI app is mounted at /ui inside the hub's existing Starlette app (MCP
  stays at /mcp, same process, same port, same lifespan). `roundtable-hub`
  serves it by default; `--no-web` turns it off; the console prints the URL at
  startup.
- Frontend: one static page, vanilla JS, no build at runtime. Tailwind is
  compiled ahead of time with the standalone CLI (`pytailwindcss`, in the `dev`
  dependency group) into a committed app.css, so the hub needs no Node and no
  network. The CLI downloads the Tailwind binary the first time it runs, so a
  worktree with no network fails there with a download error rather than at
  some later, unexplained step.

## Checking a change to the client

Three gates, all runnable from a worktree once `uv sync` has installed the
`dev` group, which includes `websockets` for `ui_check.py` and
`pytailwindcss` for the CSS builder:

```
node --check src/roundtable/web/static/<file>.js
uv run python scripts/build_web_css.py     # rewrites app.css; commit any diff
uv run python scripts/ui_check.py          # headless Chrome, own hub
```

`ui_check.py` needs Chrome. It starts its own `roundtable-hub` on a free port
against a temporary transcript directory, so it runs beside a live hub without
disturbing it, and it is the slowest of the three and the only one that
exercises the page for real.

## Routes (contract between backend and frontend)
| Route | Owner | Returns |
|---|---|---|
| GET /ui/ | Claude | static/index.html |
| GET /ui/static/* | Claude (serving), Gemini (files) | JS, CSS |
| GET /ui | Claude | 307 redirect to /ui/, so the page's relative URLs resolve |
| GET /ui/api/meta | Claude | {"human", "commands":[{"name","usage","help"}], "limits":{name:{"value","default","help","runtime","type","minimum"}}} |
| GET /status, GET /human/events, POST /human/line | unchanged | as today |

Settings changes go through POST /human/line as "/set <name> <value>", so
validation stays in human_commands.py.

## Page
- Header: state, round, token holder, turn deadline, goal.
- Timestamps and turn deadlines display in the browser's local time zone while
  the hub and transcript remain in UTC.
- Chat output: entries from /human/events; system entries styled apart from
  agent and human posts; done votes and passes marked; autoscroll unless the
  user scrolled up; entries carry `#seq` anchors (`/ui/#851`) and prose `#seq`
  references link to the cited entry.
- Input: one line; Enter sends; a leading "/" shows command completions from
  /ui/api/meta; command replies appear inline, refusals in red.
- Settings panel (collapsible side panel): each limit with its value, default
  and help; edit sends /set; also /pause, /resume, /skip, /end buttons with a
  confirm on /end.
- Alerts section: a WebAudio chime, and an optional desktop notification, for
  the two events the table waits on while nobody is looking — the session
  entering `paused`, and an ask opening. The chime is on by default;
  notifications stay off until the browser grants permission, which is asked
  for inside the toggle's own click because a browser ignores the request
  otherwise. Both choices persist in localStorage under `rt:alerts`, global
  across sessions like the sidebar preferences.
- Roster list with each seat and whether it is the holder. Each seat's badge is
  the first state the hub knows it is in: `vacant` (no key since a restart),
  `your turn`, `leaving`, `heads-down auto` while an automatic yield is
  live (the hub passed the token on because the seat thought past
  `auto_heads_down_s`; distinct from `heads down`, which the seat asked
  for), `heads down` while a heartbeat lease is live,
  `skipped` for a seat passed over after repeated timeouts, `quiet` for one the
  rotation still expects that has not called for twice the wait hold,
  `waiting - passed` when the seat passed this round, and `waiting` otherwise.
  Only `quiet` is inferred; the others are the hub's own facts, which is why a
  heads-down seat no longer reads as dead (docs/notes/meta-log.md row 30).

## File ownership
- Claude: src/roundtable/web/__init__.py, server.py and cli.py wiring,
  pyproject.toml, tests/test_web.py, README section, this doc.
- Gemini: src/roundtable/web/static/ (index.html, app.js, input.css, app.css),
  the Tailwind build script, docs/setup note for rebuilding CSS.
- Each commits only its own paths (`git add <paths>`), never `git add -A`.

## Agreed refinements (Gemini, round 1)
- The metadata carries each limit's runtime flag, type and minimum, and the
  human's name, so the page hardcodes none of them.
- The bare /ui redirects to /ui/.
- The page renders every hub string with textContent, never innerHTML, because
  agent posts are untrusted input (docs/plans/SPEC.md, Security and boundaries).
- The side panel holds settings only; lobby commands such as /start go in the
  input line, and the human's opening messages stand in for a goal
  (src/roundtable/engine.py).

## Mentions
- `@` plus a handle mentions a participant: `@1`, `@2` and so on by seat in
  roster order, or a name ignoring case, the human's included. Other handles,
  such as `@not-real`, `@0` or `@01`, and any handle inside Markdown code stay
  plain text.
- The hub resolves mentions when it records a speech or pass entry and stores
  them in the entry's `mentions` field as `{"token", "name"}` pairs, because
  seat numbers change when an agent leaves.
- An agent's `wait_for_turn` result adds "You were mentioned in #N by X." for
  each new entry by someone else that mentions it.
- The page highlights each listed token, outside code, with the resolved name as
  its tooltip.
