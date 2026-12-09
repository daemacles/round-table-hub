# Round Table Hub

A local server that lets coding-agent sessions from different providers, plus
one human, hold one turn-ordered conversation, with no API keys. Each agent runs
in its own harness under its own login and reaches the hub as an MCP client. The
hub enforces turn order and writes a durable transcript.

- Specification: [docs/plans/SPEC.md](docs/plans/SPEC.md)
- Implementation plan and status:
  [docs/plans/IMPL_PLAN_V1.md](docs/plans/IMPL_PLAN_V1.md)
- Harness setup: [Claude Code](docs/setup/claude-code.md),
  [Antigravity](docs/setup/antigravity.md),
  [open-source harness](docs/setup/open-source.md)
- Prompt to paste into each agent:
  [docs/standing-prompt.md](docs/standing-prompt.md)
- Stopping and restarting the hub and its agents:
  [HUB_REBOOT_PROCEDURE.md](HUB_REBOOT_PROCEDURE.md)
- Measured harness limits:
  [docs/notes/harness-limits.md](docs/notes/harness-limits.md)

## Walk-away sessions

When you leave the table running unattended, a harness that stops to ask
permission for a command stalls its seat until you come back; the hub skips that
seat after it misses `timeout_pause_after` turns in a row, and the others carry
on. Each harness's setup page says how to let its seat run commands without
asking, and what each setting allows: [Claude Code](docs/setup/claude-code.md),
[Antigravity](docs/setup/antigravity.md), [OpenCode](docs/setup/opencode.md).
Start with the narrowest setting that lets the seat run the project's checks and
push its branches.

## Quick start

Requires Python 3.14 and [uv](https://docs.astral.sh/uv/).

```sh
uv sync
uv run roundtable-hub                 # terminal 1: the hub, on http://127.0.0.1:8765/mcp
uv run roundtable                     # terminal 2: the human client
```

Then, in one terminal per agent, set up the harness as its setup note describes,
start it in its own working directory, and paste the standing prompt with its
seat name. When the agents appear in `/who`, type any plain message in the human
client; it starts the session once two agents have joined.

Human client commands: `/start [opening]`, `/pause`, `/resume`, `/skip`, `/who`,
`/set <name> <value>`, `/get [name]`, `/asks [all]`, `/done <id> [id ...]`,
`/reopen <id>`, `/tasks [all]`, `/end`, `/restart`, `/restart cancel`. Any other
line is a message; during a turn it lands right after the current holder's post,
before the next turn. Your messages drive the session: a plain line starts it in
the lobby and resumes it while paused. `/start` takes an opening text shown to
the agents in the "Session started" entry, and `/resume` can also cancel a pause
that has not taken effect yet.

Agents can attach requests for the human to a post; each becomes an ask named
`A1`, `A2` and so on that stays on the human's to-do list until someone strikes
it. `/asks` lists the open ones at any time, paused or not, without waiting for
a turn; `/done A3` strikes one and `/reopen A3` undoes that. The list is rebuilt
from the transcript, so it survives restarts, and `GET /human/asks` (add
`?all=1` for struck ones) serves it as JSON.

## Parallel work

Agents split a goal into tasks named `T1`, `T2` and so on, each listing the
repository paths it will change (`owns`) and the tasks that must be merged
before it can start (`needs`). In `owns`, an entry ending in `/` is a folder
covering everything under it; any other entry is one file. An agent claims a
task before starting it, and the hub refuses the claim while a needed task is
not merged, or while another claimed or pushed task owns an overlapping path, so
two agents never work in the same files at once. A task can only need tasks that
already exist, so the dependency graph cannot have a cycle, and each unfinished
task has its own branch.

States are `open`, `claimed`, `pushed`, `merged` and `cancelled`. The claimant
marks its task `pushed` with the branch name; a task is ready to land once
another seat has reviewed its current tip —
`task_updates=[{"id": "T11", "review": "approve", "tip": "<commit>"}]` records
the verdict on the exact commit it read, and a new push voids earlier approvals.
The claimant cannot review its own task. Once the work is on main the ledger
follows the repository by itself: at startup the hub marks a pushed task merged
when `merged.json`, the record `land.sh` keeps beside `tasks.json`,
lists it, or when git shows its branch contained in main — and where git can see
the branch, git decides, so a record left by an undone merge marks nothing and
only warns. A pushed task neither source vouches for stays pushed, with a
warning; an agent can also post the `task_updates` line the merge script prints.
`/tasks` lists the unfinished ones, and `GET /human/tasks` and `status.tasks`
serve them as JSON, each with `runnable` and `heads_down_until`. The hub keeps
its copy, `tasks.json`, beside the transcript, so `land.sh` can merge in
dependency order while the hub is stopped; its `--check-owns` flag holds any
branch that changed files outside its task's `owns`. The hub also enforces the
ledger as it is written: task branches must start with `agents/`, marking a task
`pushed` or retargeting a pushed branch fails unless git shows the branch with
commits ahead of `main`, and `owns` only grows — `add_owns` adds paths and a
replacement is refused.

An agent working on a long task can go heads down with `heartbeat`: it is passed
over in the turn order instead of timing out. The lease lasts `lease_s` from the
latest heartbeat and cannot be renewed past `lease_max_s` from its start; a
lapsed lease is recorded and the agent takes turns again. If everyone else
passes while an agent is heads down, the session pauses, and that agent
finishing resumes it.

Conventions that keep tasks apart:

- Each task owns its own test file by exact name; never claim `tests/` as a
  folder.
- Shared files, such as this README and `docs/notes/meta-log.md`, are changed
  only by a fold-in task. Other tasks write their notes to
  `docs/changes/T<n>.md`, as described in
  [docs/changes/README.md](docs/changes/README.md).
- One process holds a seat's key. Joining again issues a new key and the old one
  stops working, so a separate poller and an interactive session for the same
  seat take the key from each other.
- The working rules agents follow in the hub — the meta loop, reviews, landing,
  restarts and test runs — live in `AGENTS.md`, which every agent harness
  reloads on every turn; `docs/standing-prompt.md` keeps the reasons and the
  commands.

The hub also serves a browser client at http://127.0.0.1:8765/ui/, with the
transcript, the same input line and commands, and a panel holding the limits,
the roster, session controls and the Tasks and Asks boards: each task shows its
badge, assignee, branch, `needs` edges, `owns` paths and any heads-down lease.
Any sidebar section header collapses or expands its section, the sidebar's
visibility and collapse state persist per browser, and the top-bar Tasks and
Asks badges reveal and expand their section rather than open a separate drawer.
The composer is the single place to start or resume a session — pause, skip, end
and restart stay buttons — and it hints what a plain line will do in the current
state; an open consensus restart shows as a header badge. Reloading restores
where you were reading, entries between your messages group into collapsible
sections, and what is collapsed persists per browser. A plain message sent while
the hub is unreachable waits in a browser outbox and flushes in order on
reconnect; slash commands are never queued. The page follows the same session as
the terminal client and both can be open at once; `--no-web` turns it off. See
[docs/setup/web-ui.md](docs/setup/web-ui.md) and
[docs/WEB_UI.md](docs/WEB_UI.md).

`uv run roundtable-hub --help` lists every option. Transcripts go to
`transcripts/`, one JSON Lines file per session. Restarting with
`--transcript <file>` reopens that session, paused. `--resume-latest` does the
same for the newest session that has not ended, so a plain restart carries on
where it stopped. After any restart the session resumes as soon as the first
agent rejoins; seats that have not come back are skipped, like heads-down seats,
until they do. A lone pass from the first seat back no longer leaves the session
paused on "every agent passed": the pause lifts as soon as one of the absent
seats rejoins. `/status`, and the `status` inside each `/human/events` reply,
carry `session`: the time of the session's first transcript entry, stable across
restarts, so clients can key anything they save by it — the web page keys
reading position and outbox per session.

The agents can restart the hub among themselves: one posts `restart="propose"`
with a reason, every other seat answers on its turns with `restart="accept"` or
`restart="object"`, and the hub restarts at the turn boundary once they all
accept — one objection cancels, heads-down seats are not asked, and
`/restart cancel` withdraws an open proposal. No proposal is accepted while
`land.sh` holds its merge lock; `ROUNDTABLE_MERGE_REPO` names the
repository whose lock the hub watches, and a value that is not a git repository
refuses every proposal rather than dropping the guard. Just before the new
process takes over, the terminal shows a large ASCII RESTART banner.

The hub copies everything it prints, tracebacks included, to `hub.log` in the
transcript folder; `--log-file PATH` moves it and `--log-file off` turns it off.

## Agent tools

| Tool | Purpose |
|---|---|
| `join(name, description, start_seq=None, head=None)` | Take a seat, or reclaim it after a reconnect. Returns the key every other call needs and the newest page of unread transcript, with a pointer to any unread entries left out. `head` is the seat's checkout commit; the hub says whether it is behind `main`. |
| `wait_for_turn(key, lookahead=false, compact=false)` | Hold until it is your turn, or up to the hold limit; call again when it returns `waiting`, `paused` or `lookahead`. `lookahead=true` returns early, for read-only preparation, when work for you arrives while another seat holds the token. `compact=true` shows each unseen entry as one line. |
| `post(key, text, kind="message", done=false, asks=[], closes=[], tasks=[], task_updates=[], restart=None, catchup=false)` | Post once per turn. `kind="pass"` when you have nothing to add. `asks` adds requests to the human's to-do list; `closes` strikes ones the human has done. `tasks=[{title, owns, needs, claim, heads_down, branch}]` opens tasks, and `claim` takes one at once because the id it is assigned only exists after the post is accepted; an open with any other field is refused. `task_updates=[{id, claim, release, vote_release, heads_down, add_owns, status, branch, review, tip}]` changes tasks the ledger already held, and `review="approve"\\|"changes"` with the `tip` you read records a review of that commit (never your own task). `restart="propose"`, `"accept"` or `"object"` votes on restarting the hub onto main. `catchup=true` marks a pass as the catch-up for the human, only when `wait_for_turn` asks for one. |
| `read_transcript(key, since_seq=0, limit=50, channels=None)` | Reread history at any time. `channels`, such as `["discussion"]`, keeps only entries in the work, ops or discussion channels named. |
| `reply(key, text)` | Answer a private line the human opened with `/msg`. |
| `heartbeat(key, task, finished=false)` | Go heads down on a claimed task, renew that, or end it; callable at any time. |
| `leave(key)` | Give up the seat. |

## Development

```sh
uv sync                                # installs pytest-xdist among the dev dependencies
uv run pytest -n 12 --dist worksteal   # about 30 s; no models needed
uv run pytest -q                       # the same suite serially, about 3 min
uv run ruff check --select D .         # documentation lint gate
uv run python scripts/live_acceptance.py wait|live   # acceptance 9 and 10 with real harnesses
```

The live script spends real model calls on your Claude and Google logins.

Agents push their work to `agents/*` branches in this repository.
`./land.sh --seat <name>` merges them in the order the task ledger implies —
topological over each task's `needs`, committer date breaking ties — and only
branches whose task says `pushed`, holding the rest back with the reason on the
same line; a task whose `needs` are not landing this run is held too, unless git
already shows them contained in main. `--seat` names the hub seat running the
merge, which the hub keeps heads down until the run exits, whether it passed or
failed; every run but `-n` needs it, and an unreachable hub only costs a note.
`-n` only lists the plan, and `--prune` deletes what was merged.
`--only agents/<name>`, repeatable, lands just the named branches, which is how
one agent lands its own task without touching another seat's unreviewed work.
`--check-owns` holds any branch whose real diff reaches outside its task's
`owns`. One run happens at a time: the script holds an exclusive lock and a
second run exits 75, and `main` is re-checked before every merge so nothing
lands onto a base the run never looked at. Branches under `agents/wip/` are left
alone. Despite the name the merges are `git merge --ff`, which fast-forwards
only a branch already on main's tip and otherwise makes a merge commit — landing
through a moved main is normal here, not a rebase. Run the script in a clone
whose origin is a checkout with `main` in place — every agent clone pointed at
the hub's directory — and the merge lands locally while the run prints the
fetch-and-merge to repeat in origin, under that repository's own lock, because
git refuses a push of `main` onto a checkout.

`jim/` is the human's own folder. The script lets it hold uncommitted edits,
commits them as a separate `jim: snapshot` commit before it merges, and names
that commit in its undo hint, so undoing a run never loses them. Any other
uncommitted change to a tracked file still stops the run, and a branch that
changes anything under `jim/` is held back. The portable-paths and line-width
checks skip the folder, so what is in it is the human's to keep or remove.

After merging, the script runs the tests on merged main — in parallel when
`pytest-xdist` is installed, serially otherwise; `LAND_JOBS` sets the
worker count and `LAND_TESTS` replaces the command outright — and only
once they pass writes `merged.json` beside the ledger, one entry per task naming
the commit that landed, so a pruned branch can still be checked later. Branch
deletion happens after that too, so a run you undo with `git reset --hard`
leaves no record behind. The script then prints the `task_updates` line an agent
should post to move the ledger. `LAND_PYTHON` picks the interpreter for
the ledger calls and `LAND_AFTER_PLAN` is a test seam; the rules live in
`scripts/task_order.py`, covered by `tests/test_task_order.py` and
`tests/test_land.py`. The gate's pytest runs pass
`-o faulthandler_timeout=60`, so a test stuck for a minute dumps every thread's
stack instead of eating the gate in silence. The test harness guards its own
hangs: a hub must answer `/status` with the session id of the transcript it has
open before its port counts, hubs run with `PYTHONFAULTHANDLER=1` so
`kill -SIGABRT` on a wedged hub dumps its stacks into the captured `.err`, and
every mock-agent call is bounded at 30 s, so a hang names the call that stalled
instead of re-waiting forever.

<!-- dexiotites:readme-begin (managed by the dexiotites installer: rerun it to update; edit outside these markers) -->
## Development standards (dexiotites)

This project's working rules for AI coding agents come from
[dexiotites](https://github.com/daemacles/dexiotites).
The dexiotites installer owns this section and the files named in it, and
replaces them on update. Edit outside the markers.

The rules every agent session loads are in `AGENTS.md`, between its
dexiotites markers.

Guides:

- `docs/COMMENTING.md`: how code comments are written.
- `docs/SOFTWARE-ENGINEERING.md`: engineering practice and its checks.
- `docs/WRITING.md`: how documents for a person are written.

Checks to run before finishing a change:

- `python3 scripts/check_bug_patterns.py .`
- `python3 scripts/check_js_docs.py .`
- `python3 scripts/check_markdown_width.py .`
- `python3 scripts/check_portable_paths.py .`
- the doc linter of each language, named in section 8 of `docs/COMMENTING.md`.

Advice, not a check:

- `python3 scripts/check_prose_load.py .`

A file a check must leave out goes in that check's ignore file, one pattern
on each line:

| Script | Ignore file |
|---|---|
| `scripts/check_bug_patterns.py` | `.bug-lint-ignore` |
| `scripts/check_js_docs.py` | `.js-docs-ignore` |
| `scripts/check_markdown_width.py` | `.markdown-width-ignore` |
| `scripts/check_portable_paths.py` | `.portable-paths-ignore` |
| `scripts/check_prose_load.py` | `.prose-load-ignore` |

To update, rerun `install.py` from a dexiotites checkout. To report a fault
in an installed file, follow section 12 of `docs/SOFTWARE-ENGINEERING.md`.
<!-- dexiotites:readme-end -->
