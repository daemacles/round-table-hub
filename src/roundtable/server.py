"""The hub's network shell: MCP tools for agents and plain HTTP routes for the human client.

This module is the imperative shell around the engine. It turns each tool call or human request
into one engine call, wakes every waiting caller after any change, runs the turn-deadline timer,
and on shutdown answers every open wait before the process exits. All engine calls happen on
one event loop, so the engine needs no locking.

Agents reach the hub over MCP's streamable HTTP transport at `/mcp`. The human client uses
`/status`, `/human/events` and `/human/line`, which carry JSON. Everything listens on
127.0.0.1 only (docs/SPEC.md, Security and boundaries).

Waiting is long polling: `wait_for_turn` holds the call until the agent's turn comes, the
session ends, or the hold limit passes, whichever is first. The hold limit must stay below the
shortest tool-call limit of any harness in use; the measured limits are in
docs/notes/harness-limits.md. A paused session is held like a normal wait, not answered at
once, so paused agents do not spin.
"""

import asyncio
import datetime
import json
import os
import time
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any, Literal

import uvicorn
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.subscriptions import ListenHandler
from starlette.requests import Request
from starlette.responses import JSONResponse

from roundtable import hash_check as hc
from roundtable import length_check as lc
from roundtable import messages, reconcile
from roundtable import post_checks as pc
from roundtable import restart_vote as rv
from roundtable import tasks as tasks_mod
from roundtable.console import Console
from roundtable.engine import Engine, Refusal, TurnStatus
from roundtable.entry import format_ts
from roundtable.human_commands import handle_line
from roundtable.reconcile import pushed_branch_checker, pushed_scope_checker
from roundtable.web import add_web_client

# Longest hold of one human-client events request, in seconds. The human client is ours, so
# no harness limit applies; this only bounds how long a dropped client's request lingers.
HUMAN_HOLD_S = 25.0

# Seconds between progress notifications while a waiting call is held. Claude Code aborts a
# call after a stretch with no response or progress (docs/notes/harness-limits.md), so this
# must stay well below that stretch.
PROGRESS_INTERVAL_S = 30.0

# Longest time a stop waits for released wait_for_turn calls to send their answers before it
# ends the agents' MCP sessions, in seconds. Kept well inside the web server's own
# graceful-shutdown limit, which this wait runs ahead of.
STOP_REPLY_GRACE_S = 2.0

TOOL_JOIN = (
    "Join the round-table discussion. Call this once, first. Give a short unique name, such as "
    "your model or harness name, and a one-line description of yourself. Returns your key, "
    "which you must pass to every other roundtable tool, plus the roster, rules and recent "
    "transcript. If you lose your key or the hub restarts, call join again with the same name: "
    "you keep your seat, and you are sent only the entries after the last ones you saw."
)
TOOL_WAIT = (
    "Wait for your turn. Call this after joining and after every post, and call it again "
    "whenever it returns without saying it is your turn. It may hold for a while before "
    "returning; that is normal. Returns the status (your_turn, waiting, paused or ended), every "
    "entry you have not yet seen, and what to do next."
)
TOOL_POST = (
    "Post your contribution. Only allowed when wait_for_turn has said it is your turn, and only "
    "once per turn; posting ends your turn. Use kind 'pass' with empty text if you have nothing "
    "to add. Set done=true if you believe the work is finished. Write only your own words, never "
    "lines for other participants. Put anything the human must do in asks, one short "
    "imperative each, unless it is already in the open asks list; they stay on the human's "
    "to-do list until struck. Strike asks the human has done with closes, such as ['A3']. "
    "Split work into tasks with tasks=[{title, owns: [repository paths, folders ending in /], "
    "needs: [task names], claim, heads_down}]; claim takes the task at once, heads_down claims "
    "it and starts the lease, and any other field on an open is refused rather than dropped. A "
    "task opened by this post has no id until the post is accepted, so claim it here and change "
    "it in a later post. Change tasks the ledger already held with task_updates=[{id, claim, "
    "release, "
    "heads_down, add_owns: [extra paths], status: pushed|merged|cancelled, branch, "
    "review: approve|changes, tip}]; branch names must start with agents/, status=pushed "
    "verifies the branch exists with commits ahead of main, owns is append-only via add_owns, "
    "and review names the commit tip you reviewed. A claim "
    "is refused while a needed task is unmerged or another active task owns an overlapping "
    "path. To restart the hub after landing work on main, post restart='propose' saying why; "
    "the other seats answer on their turns with restart='accept' or restart='object' and a "
    "reason, and the hub restarts once all of them accept."
)
TOOL_READ = (
    "Reread the transcript, for example to catch up after joining or after your context was "
    "compacted. Returns entries after since_seq, in order, a page at a time. Callable at any "
    "time; it does not affect your turn."
)
TOOL_HEARTBEAT = (
    "Go heads down on a task you own that is claimed or pushed, renew that, or end it. While "
    "heads down you are passed over in the turn order, so long work does not time out your "
    "turns. Callable at any time. A pushed task counts so review fixes on a tip you have sent "
    "can go heads down too. Call it again before the time it gives you to renew, and with "
    "finished=true when you are done; then call wait_for_turn."
)
TOOL_LEAVE = (
    "Leave the discussion for good. Your seat is removed at the next turn boundary."
)


class Hub:
    """Serves one session's engine over MCP and HTTP.

    Owns the engine for the life of the process and the wake-up signal shared by all waiting
    calls. Create it, then call `serve` once; `serve` returns after an interrupt has been
    handled and the server has stopped.

    Usage:
        hub = Hub(engine, console, port=8765)
        await hub.serve()
    """

    def __init__(
        self,
        engine: Engine,
        console: Console,
        port: int,
        web: bool = True,
        tasks_file: Path | None = None,
        post_checks: Sequence[pc.PostCheck] | None = None,
    ) -> None:
        """Builds the MCP server and HTTP routes around an engine.

        Args:
            engine: The session to serve. The hub becomes its only caller.
            console: Where status lines go.
            port: TCP port to listen on, on 127.0.0.1.
            web: Whether to serve the browser client at /ui as well.
            tasks_file: Where to keep a copy of the task list for tools that run while the
                hub is stopped, such as land.sh; `None` keeps none.
            post_checks: What to check each post against, in the order the reply reads.
                `None` uses `post_checks.default_checks`, which is what every real hub
                runs; a test passes its own list to see the reply without a repository.
        """
        self.web = web
        self.restart_requested = False
        # Agent wait_for_turn calls still running; stopping lets them answer before closing.
        self._open_waits = 0
        self._server: uvicorn.Server | None = None
        self.engine = engine
        self.console = console
        # Says whether a quoted hash names a commit; None, outside a git repository, skips
        # the check (docs/notes/meta-log.md, row 33).
        self.commit_exists: hc.CommitExists | None = None
        # What every post is checked against, in reply order. The git question is read
        # when a post arrives rather than captured here, because the runner chooses the
        # repository after building the hub.
        self.post_checks: tuple[pc.PostCheck, ...] = tuple(
            post_checks if post_checks is not None else pc.default_checks(self._read_commits)
        )
        # Set by `_watch_merges`; without one there is no store to read a merge record from.
        self.repo: Path | None = None
        self.port = port
        self._changed = asyncio.Event()
        self._stopping = False
        self.tasks_file = tasks_file
        self._record: tuple[tuple[int, int], dict[str, str | None]] | None = None
        self._verified: dict[str, str] = {}
        # The task-list version last written to the tasks file; -1 forces the first write.
        self._tasks_written = -1
        self.mcp = MCPServer(name="roundtable", instructions=messages.RULES)
        self._watch_merges()
        self._write_tasks_file()
        self._register_tools()
        self._register_routes()

    def _watch_merges(self) -> None:
        """Connects restart proposals to land.sh's merge lock, and posts to its repository.

        The same repository answers the pushed-branch check and the quoted-hash check; see
        `restart_vote` and `hash_check`.

        The lock is looked for in the folder the hub runs from, or in the repository the
        environment variable named by `rv.REPO_ENV` gives, as the tests do so a merge running
        them is not seen. An override that is not a git repository fails closed: every
        proposal is refused, and a warning says why at startup (transcript of 2026-12-03,
        entries 382 and 384).
        """
        override = os.environ.get(rv.REPO_ENV)
        repo = Path(override) if override else Path.cwd()
        lock = rv.merge_lock_path(repo)
        if override and lock is None:
            why = (
                f"{rv.REPO_ENV} is set to {override}, which is not a git repository, so the "
                "hub cannot tell whether a merge is running. Restart proposals are refused "
                "until it names the repository or is unset and the hub is restarted by hand."
            )
            self.console.warn(f"warning: {why}")

            def refuse() -> bool:
                raise Refusal(f"{why} Nothing was posted.")

            self.engine.merge_running = refuse
            self.engine.branch_check = lambda _branch: why
            return
        self.engine.merge_running = lambda: rv.merge_running(lock)
        if lock is not None:
            self.engine.branch_check = pushed_branch_checker(repo)
            self.engine.scope_check = pushed_scope_checker(
                repo, warn=lambda line: self.console.warn(f"warning: {line}")
            )
            self.commit_exists = hc.commit_checker(repo)
            self.repo = repo

    def _landed_commits(self, ids: Iterable[str]) -> dict[str, str]:
        """Returns the commit each asked-for landed task names, verified once and remembered.

        Two caches, because the two things change at different rates: the record file is
        re-read only when its stamp changes, and a commit is verified by git once and kept -
        a landed commit never moves. Asked for a task already verified, no git runs at all;
        asked for one git could not place on `main`, the question is asked again next turn,
        because a transient git failure should not be remembered as a fact. Only the tasks
        the tail is about to print are ever asked about, so a turn's git work is bounded by
        the tail's length rather than by how many landings the store remembers.

        Args:
            ids: The task names the tail is about to print.

        Returns:
            Among those names, the ones whose recorded commit git confirms is on `main`.
            Outside a git repository, or before the first recorded merge: nothing.
        """
        if self.tasks_file is None or self.repo is None:
            return {}
        record = self.tasks_file.parent / "merged.json"
        try:
            stamp = record.stat()
        except OSError:
            return {}
        key = (stamp.st_mtime_ns, stamp.st_size)
        if self._record is None or self._record[0] != key:
            recorded, warnings = reconcile.read_merge_record(record)
            for line in warnings:
                self.console.warn(f"warning: {line}")
            self._record = (key, recorded)
            self._verified = {}
        recorded = self._record[1]
        run = reconcile.git_runner(self.repo)
        result: dict[str, str] = {}
        for task in ids:
            sha = recorded.get(task)
            if sha and task not in self._verified and reconcile.commit_landed(run, sha):
                self._verified[task] = sha
            if task in self._verified:
                result[task] = self._verified[task]
        return result

    # ----- Change notification ---------------------------------------------------------------

    def notify(self) -> None:
        """Wakes every waiting call so it rechecks the session. Call after any engine change.

        Side effects:
            Rewrites the tasks file if the task list changed. Starts the restart the agents
            agreed to, once, after this call's waiters have been woken.
        """
        self._write_tasks_file()
        self._changed.set()
        self._changed = asyncio.Event()
        if self.engine.restart_agreed and not self._stopping:
            try:
                asyncio.get_running_loop().call_soon(self._restart_by_agreement)
            except RuntimeError:
                self._restart_by_agreement()

    def _restart_by_agreement(self) -> None:
        """Restarts the hub because the agents agreed; see `restart_vote`."""
        if self._stopping:
            return
        self.console.info("restart agreed by the agents")
        self.request_restart()

    def _write_tasks_file(self) -> None:
        """Replaces the tasks file with the current task list, if it has changed.

        Written to a temporary file and renamed, so a reader never sees half a file. A failure
        to write is reported on the console and does not stop the hub.
        """
        if self.tasks_file is None or self.engine.tasks_version == self._tasks_written:
            return
        data = {
            "tasks": [
                self.engine.task_json(t)
                for t in self.engine.tasks(include_finished=True)
            ]
        }
        temp = self.tasks_file.with_name(self.tasks_file.name + ".tmp")
        try:
            temp.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
            os.replace(temp, self.tasks_file)
        except OSError as exc:
            self.console.warn(f"warning: could not write {self.tasks_file}: {exc}")
            return
        self._tasks_written = self.engine.tasks_version

    async def _wait_change(self, timeout_s: float) -> None:
        """Waits until the next change notification or until the timeout, whichever is first."""
        event = self._changed
        try:
            await asyncio.wait_for(event.wait(), timeout=max(0.0, timeout_s))
        except TimeoutError:
            pass

    def _read_commits(self) -> hc.CommitExists | None:
        """Returns the git question for this hub's repository, or `None` outside one.

        Read at post time so a runner that sets `commit_exists` after building the hub
        is still answered; a hub with no repository gets no hash check rather than a
        phantom one.
        """
        return self.commit_exists

    def _call(self, fn: Any, *args: Any, **kwargs: Any) -> Any:
        """Runs one engine method for an agent and wakes waiters afterwards.

        Raises:
            ToolError: The engine refused; the message reaches the model as an error result.
        """
        try:
            return fn(*args, **kwargs)
        except Refusal as exc:
            # The console keeps the first line, the rule that failed. A refused post returns
            # its text after that line for the seat alone (messages.refuse_ledger).
            rule = str(exc).partition("\n")[0]
            self.console.info(f"refused: {rule}")
            raise ToolError(str(exc)) from None
        finally:
            self.notify()

    # ----- Agent tools -----------------------------------------------------------------------

    def _register_tools(self) -> None:
        """Registers the five agent tools on the MCP server."""
        mcp = self.mcp

        @mcp.tool(description=TOOL_JOIN)
        async def join(
            name: str, description: str, start_seq: int | None = None
        ) -> str:
            result = self._call(self.engine.join, name, description, start_seq)
            self.console.info(
                f"join: {name} seat={result.seat} rejoined={result.rejoined}"
            )
            return self._render_join(result)

        @mcp.tool(description=TOOL_WAIT)
        async def wait_for_turn(key: str, ctx: Context) -> str:
            self._open_waits += 1
            try:
                return await self._wait_for_turn(key, ctx)
            finally:
                self._open_waits -= 1

        @mcp.tool(description=TOOL_POST)
        async def post(
            key: str,
            text: str,
            kind: Literal["message", "pass"] = "message",
            done: bool = False,
            asks: list[str] | None = None,
            closes: list[str] | None = None,
            tasks: list[dict[str, Any]] | None = None,
            task_updates: list[dict[str, Any]] | None = None,
            restart: Literal["propose", "accept", "object"] | None = None,
        ) -> str:
            seq = self._call(
                self.engine.post,
                key,
                text,
                kind,
                done,
                asks,
                closes,
                tasks,
                task_updates,
                restart,
            )
            task_post = bool(tasks or task_updates)
            # The post has been accepted, so the key is known and names its seat.
            name = self.engine.turn_context(key)["name"]
            note = lc.long_post_note(name, seq, text, task_post)
            if note:
                self._call(self.engine.note_long_post, name, seq, note)
            # That note goes to every seat through the transcript rather than into this
            # reply, so it is deliberately not one of the reply checks below.
            facts = pc.PostFacts(seq=seq, text=text, task_post=task_post)
            notes = messages.ReplyNotes(
                warnings=pc.collect(self.post_checks, facts), chars=len(text)
            )
            return messages.next_after_post(seq, notes)

        @mcp.tool(description=TOOL_READ)
        async def read_transcript(key: str, since_seq: int = 0, limit: int = 50) -> str:
            entries, more_from = self._call(
                self.engine.read_transcript, key, since_seq, limit
            )
            more = (
                f"\n\nMore entries follow; call read_transcript with since_seq={more_from - 1}."
                if more_from
                else "\n\nThat is the end of the transcript."
            )
            return (
                f"{messages.entries_header(entries, 'Entries')}\n\n"
                f"{messages.render_entries(entries)}{more}"
            )

        @mcp.tool(description=TOOL_HEARTBEAT)
        async def heartbeat(key: str, task: str, finished: bool = False) -> str:
            return self._call(self.engine.heartbeat, key, task, finished)

        @mcp.tool(description=TOOL_LEAVE)
        async def leave(key: str) -> str:
            self._call(self.engine.leave, key)
            return "You have left the session. Make no further roundtable calls."

    async def _wait_for_turn(self, key: str, ctx: Context | None = None) -> str:
        """Holds a waiting call until the caller's turn, the end, a stop, or the hold limit.

        Args:
            key: The agent's key from joining.
            ctx: The tool call's context, used to send progress while holding; `None` sends
                none.

        Returns:
            The status, the entries the caller has not seen, and the next step, as text.

        Raises:
            ToolError: The key is unknown.
        """
        started = time.monotonic()
        hold = float(self.engine.limits.wait_hold_s)
        try:
            before = self.engine.version
            status = self.engine.status_for(key)
        except Refusal as exc:
            raise ToolError(str(exc)) from None
        # `status_for` can rejoin a seat skipped for timeouts and resume the session, so
        # it may write; waiters and the deadline loop must learn about it right away.
        if self.engine.version != before:
            self.notify()
        self.console.detail(f"wait start key={key.split('-')[0]} status={status}")
        while (
            status not in (TurnStatus.YOUR_TURN, TurnStatus.ENDED)
            and not self._stopping
        ):
            elapsed = time.monotonic() - started
            remaining = hold - elapsed
            if remaining <= 0:
                break
            await self._wait_change(min(remaining, PROGRESS_INTERVAL_S))
            await self._progress(ctx, time.monotonic() - started, hold)
            try:
                before = self.engine.version
                status = self.engine.status_for(key)
            except Refusal as exc:
                # The seat was reclaimed by a rejoin or removed while this call waited.
                raise ToolError(str(exc)) from None
            if self.engine.version != before:
                self.notify()
        entries = self.engine.take_new(key)
        ctx = self.engine.turn_context(key)
        self.console.detail(
            f"wait end {ctx['name']} status={status} entries={len(entries)}"
        )
        return self._render_wait(status, entries, ctx)

    async def _progress(
        self, ctx: Context | None, elapsed_s: float, hold_s: float
    ) -> None:
        """Sends one progress notification for a held call, ignoring clients that cannot take it."""
        if ctx is None:
            return
        try:
            await ctx.report_progress(round(elapsed_s), hold_s, "waiting for your turn")
        except Exception as exc:  # noqa: BLE001 - progress is best effort; the wait must go on.
            self.console.detail(f"progress not sent: {type(exc).__name__}")

    # ----- Rendering -------------------------------------------------------------------------

    def _render_join(self, result: Any) -> str:
        """Formats a join result for the model."""
        status = self.engine.status()
        name = result.roster[result.seat - 1][0]
        roster = "\n".join(
            f"  {n}. {seat_name}: {desc}"
            for n, (seat_name, desc) in enumerate(result.roster, start=1)
        )
        return (
            f"You are '{name}', seat {result.seat}.\n"
            f"Your key is {result.key}\nPass it as the key argument to every other roundtable tool.\n\n"
            f"Session state: {status.state}, round {status.round}.\n\nRoster in seat order:\n{roster}\n\n"
            f"{messages.RULES}\n\nTranscript from entry {result.entries[0].seq if result.entries else '-'}:\n\n"
            f"{messages.render_entries(result.entries)}\n\n{messages.render_open_asks(self.engine.asks())}"
            f"{self._lease_note(name)}"
            f"Next: {messages.next_after_join(result.more_from, result.skipped)}"
        )

    def _lease_note(self, name: str) -> str:
        """Returns the paragraph telling a seat it holds a heads-down lease, or empty text."""
        held = self.engine.held_lease(name)
        return messages.held_lease_note(held[0], format_ts(held[1])) if held else ""

    def _render_wait(
        self, status: TurnStatus, entries: list[Any], ctx: dict[str, Any]
    ) -> str:
        """Formats a wait result: status line, new entries, then the next step."""
        if self._stopping and status not in (TurnStatus.ENDED,):
            head, nxt = "status: paused (hub stopping)", messages.next_hub_stopping()
        elif status is TurnStatus.ENDED:
            head, nxt = "status: ended", messages.next_ended()
        elif status is TurnStatus.YOUR_TURN:
            deadline = _deadline_text(ctx["deadline"])
            head, nxt = (
                f"status: your_turn | round {ctx['round']} | turn ends {deadline}",
                messages.next_your_turn(deadline),
            )
        elif status is TurnStatus.PAUSED:
            head, nxt = (
                f"status: paused | round {ctx['round']}",
                messages.next_paused(ctx["pause_reason"]),
            )
        else:
            head = f"status: waiting | round {ctx['round']} | token: {ctx['holder'] or 'no one'}"
            nxt = (
                messages.next_waiting(ctx["holder"])
                if ctx["in_rotation"]
                else messages.next_not_in_rotation()
            )
        hint = messages.mentioned_hint(entries, ctx["name"])
        # A leased seat never gets a turn, so these replies are the only place it can learn
        # why; its own turn carries the lease in the tasks block instead.
        if status in (TurnStatus.WAITING, TurnStatus.PAUSED) and not self._stopping:
            hint = self._lease_note(ctx["name"]) + hint
        proposal = self.engine.restart_proposal()
        if (
            status is TurnStatus.YOUR_TURN
            and proposal
            and ctx["name"] in proposal["waiting"]
        ):
            hint += messages.render_restart_proposal(
                proposal["by"], proposal["seq"], proposal["reason"]
            )
        # Only the token holder can strike or add asks and tasks, so only its turn carries
        # the lists.
        # Both blocks are empty text when there is nothing to list, so the header names
        # only what actually follows the entries.
        asks_block, tasks_block, merged_block = "", "", ""
        if status is TurnStatus.YOUR_TURN:
            asks_block = messages.render_open_asks(self.engine.asks())
            tasks_block = messages.render_tasks(
                [self.engine.task_json(t) for t in self.engine.tasks()]
            )
            # A fixed tail rather than what changed since the seat's last turn: a seat whose
            # context was summarized has lost the earlier deliveries, so only a block that is
            # always present puts finished work back in front of it (entries 1459 to 1462).
            landed = [
                self.engine.task_json(t)
                for t in self.engine.tasks(include_finished=True)
                if t.status == tasks_mod.MERGED
            ]
            merged_block = messages.render_recently_merged(
                landed,
                self._landed_commits(t["id"] for t in messages.recent_merged(landed)),
            )
        named = [
            word
            for word, block in (
                ("asks", asks_block),
                ("tasks", tasks_block),
                ("recent merges", merged_block),
            )
            if block
        ]
        follows = (
            " and ".join(named)
            if len(named) < 3
            else f"{', '.join(named[:-1])} and {named[-1]}"
        )
        return (
            f"{head}\n\n{messages.entries_header(entries, follows=follows)}\n\n"
            f"{messages.render_entries(entries)}\n\n"
            f"{hint}{asks_block}{tasks_block}{merged_block}Next: {nxt}"
        )

    # ----- Human routes ----------------------------------------------------------------------

    def _register_routes(self) -> None:
        """Registers the human client's HTTP routes."""
        mcp = self.mcp

        @mcp.custom_route("/status", methods=["GET"])
        async def status(_request: Request) -> JSONResponse:
            return JSONResponse(self.status_json())

        @mcp.custom_route("/human/events", methods=["GET"])
        async def events(request: Request) -> JSONResponse:
            # Long poll: hold until an entry newer than since_seq exists, or the hold ends.
            since = int(request.query_params.get("since_seq", "0"))
            started = time.monotonic()
            while self.engine.status().last_seq <= since and not self._stopping:
                remaining = HUMAN_HOLD_S - (time.monotonic() - started)
                if remaining <= 0:
                    break
                await self._wait_change(remaining)
            entries, _ = self.engine.read_transcript(None, since)
            return JSONResponse(
                {
                    "entries": [e.to_json() for e in entries],
                    "status": self.status_json(),
                }
            )

        @mcp.custom_route("/human/asks", methods=["GET"])
        async def human_asks(request: Request) -> JSONResponse:
            # Read-only, so it needs no turn and records nothing; ?all=1 adds struck asks.
            include_closed = request.query_params.get("all", "") not in ("", "0")
            return JSONResponse(
                {"asks": [a.to_json() for a in self.engine.asks(include_closed)]}
            )

        @mcp.custom_route("/human/tasks", methods=["GET"])
        async def human_tasks(request: Request) -> JSONResponse:
            # Read-only; ?all=1 adds merged and cancelled tasks.
            include_finished = request.query_params.get("all", "") not in ("", "0")
            return JSONResponse(
                {
                    "tasks": [
                        self.engine.task_json(t)
                        for t in self.engine.tasks(include_finished)
                    ]
                }
            )

        @mcp.custom_route("/human/line", methods=["POST"])
        async def line(request: Request) -> JSONResponse:
            body = await request.json()
            reply = handle_line(self.engine, str(body.get("line", "")))
            if reply.restart:
                self.request_restart()
            self.notify()
            self.console.info(
                f"human: {'ok' if reply.ok else 'refused'}: {str(body.get('line', ''))[:60]!r}"
            )
            return JSONResponse(
                {"ok": reply.ok, "text": reply.text, "queued": reply.queued}
            )

    def status_json(self) -> dict[str, Any]:
        """Returns the session snapshot as JSON-ready data for the human client.

        `session` names the session for the life of its transcript: the time of its first
        entry, which a restart that reopens the session keeps. The web page keys what it saves
        in the browser by it (transcript of 2026-12-03, entries 297 to 301).
        """
        s = self.engine.status()
        entries = self.engine.entries
        return {
            "session": entries[0].ts if entries else None,
            "state": str(s.state),
            "round": s.round,
            "holder": s.holder,
            "deadline": _deadline_text(s.deadline) if s.deadline else None,
            "pause_reason": s.pause_reason,
            "pause_pending": s.pause_pending,
            "roster": s.roster,
            "last_seq": s.last_seq,
            "queued": s.queued,
            "limits": s.limits,
            "asks": s.asks,
            "tasks": s.tasks,
            "restart": s.restart,
        }

    # ----- Lifecycle -------------------------------------------------------------------------

    async def _deadline_loop(self) -> None:
        """Applies turn timeouts as their deadlines pass, for as long as the hub runs."""
        while True:
            deadline = self.engine.next_deadline()
            if deadline is None:
                await self._wait_change(3600.0)
                continue
            delay = deadline - time.time()
            if delay > 0:
                await self._wait_change(delay)
                continue
            before = self.engine.version
            self.engine.tick()
            if self.engine.version != before:
                self.notify()

    def stop(self) -> None:
        """Records the stop and releases every waiting call. Call once, on an interrupt."""
        if self._stopping:
            return
        self._stopping = True
        self.engine.record_stop()
        self.console.info("interrupt: answering open waits and stopping")
        self.notify()
        self._closing = asyncio.get_event_loop().create_task(self._close_mcp_streams())

    def request_restart(self) -> None:
        """Stops the hub so that its caller starts it again; see `restart_requested`.

        Side effects:
            Everything `stop` does, then the web server shuts down as on an interrupt.
        """
        self.restart_requested = True
        self.console.info("restart requested")
        self.stop()
        if self._server is not None:
            self._server.should_exit = True

    async def _close_mcp_streams(self) -> None:
        """Ends every open MCP session so the web server's graceful shutdown has nothing to wait on.

        Agents' harnesses keep a stream open for server messages: a session stream on older
        protocol versions, a listen request on newer ones. The MCP library closes those
        only after the web server has finished waiting for open connections, so without this the
        wait times out and the streams are cancelled with tracebacks.
        """
        # Let the waits just released send their "hub stopping" answers first; ending a
        # session cuts off any reply still on its way, and the library logs the cut.
        deadline = time.monotonic() + STOP_REPLY_GRACE_S
        while self._open_waits and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.2)
        # Clients on the newer protocol hold a listen request open instead of a session
        # stream; closing the library's listen handler ends each one with a final answer.
        handlers = getattr(self.mcp._lowlevel_server, "_request_handlers", {})
        listen = getattr(handlers.get("subscriptions/listen"), "handler", None)
        if isinstance(listen, ListenHandler):
            listen.close()
        manager = self.mcp.session_manager
        # The library offers no public way to end its sessions early; this is its own table.
        for transport in list(getattr(manager, "_server_instances", {}).values()):
            try:
                await transport.terminate()
            except Exception as exc:  # noqa: BLE001 - one stream's failure must not stop the rest.
                self.console.detail(f"stream not closed: {type(exc).__name__}")

    async def serve(self) -> None:
        """Runs the HTTP server and the deadline timer until an interrupt stops them.

        Raises:
            OSError: The port could not be bound.
        """
        app = self.mcp.streamable_http_app(host="127.0.0.1")
        if self.web:
            add_web_client(app, self.engine)
        config = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=self.port,
            log_level="warning",
            timeout_graceful_shutdown=5,
        )
        server = _HubServer(config, self)
        self._server = server
        timer = asyncio.create_task(self._deadline_loop())
        try:
            await server.serve()
        finally:
            timer.cancel()
        if not server.started:
            raise OSError(f"could not listen on 127.0.0.1:{self.port}")


class _HubServer(uvicorn.Server):
    """The web server, changed so an interrupt first releases the hub's held calls.

    Without this, the server's graceful shutdown would wait on calls the hub is holding open.
    """

    def __init__(self, config: uvicorn.Config, hub: Hub) -> None:
        """Creates the server.

        Args:
            config: Web server settings.
            hub: The hub to stop when an interrupt arrives.
        """
        super().__init__(config)
        self._hub = hub

    def handle_exit(self, sig: int, frame: Any) -> None:
        """Stops the hub, then lets the web server shut down as usual."""
        # Signal handlers run on the main thread; hand the stop to the event loop.
        asyncio.get_event_loop().call_soon_threadsafe(self._hub.stop)
        super().handle_exit(sig, frame)


def _deadline_text(epoch_s: float | None) -> str:
    """Formats a turn deadline as UTC time with the seconds remaining."""
    if epoch_s is None:
        return "no deadline"
    remaining = max(0, round(epoch_s - time.time()))
    moment = datetime.datetime.fromtimestamp(epoch_s, datetime.UTC).strftime(
        "%H:%M:%SZ"
    )
    return f"{moment} (in {remaining} s)"
