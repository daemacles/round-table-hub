"""The hub's network shell: MCP tools for agents and plain HTTP routes for the human client.

This module is the imperative shell around the engine. It turns each tool call or human request
into one engine call, wakes every waiting caller after any change, runs the turn-deadline timer,
and on shutdown answers every open wait before the process exits. All engine calls happen on
one event loop, so the engine needs no locking.

Agents reach the hub over MCP's streamable HTTP transport at `/mcp`. The human client uses
`/status`, `/human/events` and `/human/line`, which carry JSON. Everything listens on
127.0.0.1 only (docs/plans/SPEC.md, Security and boundaries).

Waiting is long polling: `wait_for_turn` holds the call until the agent's turn comes, the
session ends, or the hold limit passes, whichever is first. The hold limit must stay below the
shortest tool-call limit of any harness in use; the measured limits are in
docs/notes/harness-limits.md. A paused session is held like a normal wait, not answered at
once, so paused agents do not spin.
"""

import asyncio
import datetime
import time
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any, Literal

import uvicorn
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.subscriptions import ListenHandler
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from roundtable import channels as channels_mod
from roundtable import hash_check as hc
from roundtable import hub_ports, media, messages, notify, reconcile
from roundtable import length_check as lc
from roundtable import post_checks as pc
from roundtable import repo_check as rc
from roundtable import requests as requests_mod
from roundtable import tasks as tasks_mod
from roundtable.console import Console
from roundtable.engine import HUMAN, Engine, Refusal, TurnStatus
from roundtable.entry import format_ts
from roundtable.human_commands import handle_line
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
    "you keep your seat, and you are sent only the entries after the last ones you saw. "
    "Pass head, the output of `git rev-parse HEAD` in your checkout, so the hub records "
    "whether you stand on the current main."
)
TOOL_WAIT = (
    "Wait for your turn. Call this after joining and after every post, and call it again "
    "whenever it returns without saying it is your turn. It may hold for a while before "
    "returning; that is normal. Pass lookahead=true to return early with status 'lookahead' "
    "for read-only preparation when a pushed task, mention, or human line arrives while "
    "another seat holds the token. Pass compact=true only if an older caller already passes "
    "it; compact is a no-op and unseen entries always render in full so long lines, including "
    "human instructions, are not cut off. Returns the status, any notices for you, unseen "
    "entries, and what to do next."
)
TOOL_POST = (
    "Post your contribution. Only allowed when wait_for_turn has said it is your turn, and only "
    "once per turn; posting ends your turn. Use kind 'pass' with empty text if you have nothing "
    "to add. Set done=true if you believe the work is finished. Write only your own words, never "
    "lines for other participants. Put anything the human must do in asks, one short "
    "imperative each, unless it is already in the open asks list; they stay on the human's "
    "to-do list until struck. Strike asks the human has done with closes, such as ['A3']. "
    "Split work into tasks with tasks=[{title, owns: [repository paths, folders ending in /], "
    "needs: [task names], claim, heads_down, branch}]; claim takes the task at once, heads_down "
    "claims it and starts the lease, branch with claim opens work already pushed to that branch "
    "as pushed, checked as status=pushed is, and any other field on an open is refused rather "
    "than dropped. A task opened by this post has no id until the post is accepted, so claim it "
    "here and change it in a later post. Change tasks the ledger already held with task_updates=[{id, claim, "
    "release, vote_release, "
    "heads_down, add_owns: [extra paths], status: pushed|merged|cancelled, branch, "
    "review: approve|changes, tip}]; branch names must start with agents/, status=pushed "
    "verifies the branch exists with commits ahead of main, owns is append-only via add_owns, "
    "and review names the commit tip you reviewed. A claim "
    "is refused while a needed task is unmerged or another active task owns an overlapping "
    "path. To restart the hub after landing work on main, post restart='propose' saying why; "
    "the other seats answer on their turns with restart='accept' or restart='object' and a "
    "reason; once all of them accept, the hub restarts at the first round boundary after the "
    "next whole hour in UTC. When wait_for_turn asks you to "
    "write the catch-up, pass with catchup=true and the catch-up as text. To answer something "
    "that needs reading or checks and names no task, post a short holding line with "
    "heads_down set to a reason naming it, such as 'answer #7769', instead of promising the "
    "answer on a later turn: you are passed over until you post again, renew it with "
    "heartbeat(reason=...), or end it with heartbeat(finished=true), and a lapse shows. "
    "When you have nothing to add until someone else speaks, pass with until='message': "
    "you are passed over until another seat or the human posts a message."
)
TOOL_READ = (
    "Reread the transcript, for example to catch up after joining or after your context was "
    "compacted. Returns entries after since_seq, in order, a page at a time. Pass channels, "
    "such as ['discussion'] or ['work', 'ops'], to keep only entries the hub sorts into those "
    "channels: work is the task ledger and asks, ops is running the hub, discussion is the "
    "rest. Pass session='prev' to read the session this one follows, the one its first entry "
    "names, whose entries are cited as prev#N; channels do not apply there. Callable at any "
    "time; it does not affect your turn."
)
TOOL_HEARTBEAT = (
    "Go heads down on a task you own that is claimed or pushed, or on a pushed task you are "
    "reviewing, renew that spell, or end it. While heads down you are passed over in the turn "
    "order, so long work or review checks do not time out your turns. Callable at any time. A "
    "review lease is scoped to your seat so the author can still push updates, and ends on "
    "finished=true, your next post/review, or when the task leaves pushed. With no task, pass "
    "reason, such as 'answer #7769', to go heads down on work that names no task, and "
    "finished=true alone to end that spell. Call it again before "
    "the time it gives you to renew, and with finished=true when you are done; then call "
    "wait_for_turn."
)
TOOL_REPLY = (
    "Answer the human's private line to you. Only the human sees the answer. Callable "
    "whether or not it is your turn; it neither uses nor passes the token, and each private "
    "line takes one answer. Then call wait_for_turn."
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
        *,
        commit_exists: hc.CommitExists | None = None,
        path_exists: rc.PathExists | None = None,
        commit_credits: rc.CommitCredits | None = None,
        merge_watcher: hub_ports.MergeWatcher | None = None,
        task_sink: Callable[[dict[str, Any]], bool] | None = None,
        media_dir: Path | None = None,
        notify_file: Path | None = None,
        requests_dir: Path | None = None,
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
            commit_exists: Optional predicate answering whether a quoted hash is a commit
                in this repository. Overrides the predicate returned by `merge_watcher`.
            path_exists: Optional predicate answering whether a cited repository path is
                tracked on `main`. Overrides the default git lookup on `self.repo`.
            commit_credits: Optional lookup returning participant names credited in commit
                trailers. Overrides the default git lookup on `self.repo`.
            merge_watcher: Repository port handling merge-lock watching and landed commit
                lookup. Defaults to `GitMergeWatcher`.
            task_sink: Optional sink receiving serialized task snapshots whenever the task
                version changes. Defaults to `FileTaskSink` when `tasks_file` is given.
            media_dir: Where uploaded images are kept and served from at /media/; `None`
                turns the media routes off, so they answer 404.
            notify_file: Where the phone-ping settings are kept, read and written at
                /notify; `None` turns the routes off, so they answer 404, and the hub
                never pings.
            requests_dir: Folder holding Markdown request templates for `/request` and
                `GET /human/requests`; `None` uses the repository's `requests/` folder.
        """
        self.web = web
        self.restart_requested = False
        # Agent wait_for_turn calls still running; stopping lets them answer before closing.
        self._open_waits = 0
        self._server: uvicorn.Server | None = None
        self.engine = engine
        self.console = console
        self._merge_watcher = (
            merge_watcher if merge_watcher is not None else hub_ports.GitMergeWatcher()
        )
        repo, watched_commits = self._merge_watcher.attach(self.engine, self.console)
        # Says whether a quoted hash names a commit; None skips the hash check outside git.
        self.commit_exists: hc.CommitExists | None = (
            commit_exists if commit_exists is not None else watched_commits
        )
        self.path_exists: rc.PathExists | None = path_exists
        self.commit_credits: rc.CommitCredits | None = commit_credits
        # What every post is checked against, in reply order. Read at post time so injected
        # or watcher-supplied predicates apply uniformly without capturing None too early.
        self.post_checks: tuple[pc.PostCheck, ...] = tuple(
            post_checks
            if post_checks is not None
            else pc.default_checks(
                self._read_commits,
                self._read_paths,
                self._read_credits,
            )
        )
        # Repository resolved by `merge_watcher`, or assigned directly by a caller.
        self.repo: Path | None = repo
        self.requests_dir: Path | None = requests_dir
        self.port = port
        self._changed = asyncio.Event()
        self._stopping = False
        self.tasks_file = tasks_file
        self.media_dir = media_dir
        self.notify_file = notify_file
        if notify_file is not None:
            self.engine.on_idle_pause = notify.pinger(notify_file, self.console.warn)
        self._task_sink: Callable[[dict[str, Any]], bool] | None = (
            task_sink
            if task_sink is not None
            else (
                hub_ports.FileTaskSink(tasks_file, self.console.warn)
                if tasks_file is not None
                else None
            )
        )
        # The task-list version last written to the tasks sink; -1 forces the first write.
        self._tasks_written = -1
        self.mcp = MCPServer(name="roundtable", instructions=messages.RULES)
        self._write_tasks_file()
        self._register_tools()
        self._register_routes()

    def _requests_dir(self) -> Path:
        """Resolves the active requests folder from constructor override, repo, or cwd."""
        if self.requests_dir is not None:
            return self.requests_dir
        if self.repo is not None:
            candidate = self.repo / requests_mod.DEFAULT_DIR_NAME
            if candidate.is_dir():
                return candidate
        return requests_mod.default_requests_dir()

    def _landed_commits(self, ids: Iterable[str]) -> dict[str, str]:
        """Returns the commit each asked-for landed task names, verified via the merge port."""
        return self._merge_watcher.landed_commits(
            ids,
            tasks_file=self.tasks_file,
            console=self.console,
            repo=self.repo,
            git_runner=reconcile.git_runner,
        )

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
        """Publishes the current task list through `_task_sink` when its version changes."""
        if self._task_sink is None or self.engine.tasks_version == self._tasks_written:
            return
        data = {
            "tasks": [
                self.engine.task_json(t)
                for t in self.engine.tasks(include_finished=True)
            ]
        }
        if self._task_sink(data):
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

    def _read_paths(self) -> rc.PathExists | None:
        """Returns the repository path predicate for this hub, or empty outside git."""
        if self.path_exists is not None:
            return self.path_exists
        return rc.path_checker(self.repo) if self.repo is not None else None

    def _read_credits(self) -> rc.CommitCredits | None:
        """Returns the repository trailer-credit lookup for this hub, or empty outside git."""
        if self.commit_credits is not None:
            return self.commit_credits
        if self.repo is None:
            return None
        return rc.credit_checker(self.repo, self.engine.participant_names())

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
        """Registers the agent tools on the MCP server."""
        mcp = self.mcp

        @mcp.tool(description=TOOL_JOIN)
        async def join(
            name: str,
            description: str,
            start_seq: int | None = None,
            head: str | None = None,
        ) -> str:
            result = self._call(self.engine.join, name, description, start_seq, head)
            self.console.info(
                f"join: {name} seat={result.seat} rejoined={result.rejoined}"
            )
            return self._render_join(result)

        @mcp.tool(description=TOOL_WAIT)
        async def wait_for_turn(
            key: str, ctx: Context, lookahead: bool = False, compact: bool = False
        ) -> str:
            self._open_waits += 1
            try:
                return await self._wait_for_turn(
                    key, ctx, lookahead=lookahead, compact=compact
                )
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
            catchup: bool = False,
            heads_down: str | None = None,
            until: Literal["message"] | None = None,
        ) -> str:
            # Read before the post is applied: the post that completes a vote closes it.
            vote_open = self.engine.restart_proposal() is not None
            unseen_entries = self.engine.unseen_before_post(key)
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
                catchup,
                heads_down,
                until,
            )
            task_post = bool(tasks or task_updates)
            # The post has been accepted, so the key is known and names its seat.
            name = self.engine.turn_context(key)["name"]
            note = lc.long_post_note(name, seq, text, task_post)
            if note:
                self._call(self.engine.note_long_post, name, seq, note)
            # That note goes to every seat through the transcript rather than into this
            # reply, so it is deliberately not one of the reply checks below.
            statuses, merged = self.engine.task_facts()
            facts = pc.PostFacts(
                seq=seq,
                text=text,
                task_post=task_post,
                restart=restart,
                vote_open=vote_open,
                has_asks=bool(asks),
                seconded=self.engine.seconded_reviews(seq),
                unnamed_reviews=self.engine.unnamed_claimants(seq),
                human=HUMAN,
                speaker=name,
                last_pause_seq=self.engine.last_pause_seq(seq),
                merged_tasks=merged,
                latest_return=self.engine.latest_return(name, seq),
                stretch_returns=self.engine.stretch_returns(name, seq),
                task_statuses=statuses,
                active_owns=self.engine.active_owns(),
                participants=self.engine.participant_names(),
                previous_last_seq=(
                    int(self.engine.previous["last_seq"])
                    if self.engine.previous
                    else None
                ),
                unseen_entries=unseen_entries,
            )
            notes = messages.ReplyNotes(
                warnings=pc.collect(self.post_checks, facts),
                chars=len(text),
                opened=self.engine.opened_tasks(seq),
            )
            return messages.next_after_post(seq, notes)

        @mcp.tool(description=TOOL_READ)
        async def read_transcript(
            key: str,
            since_seq: int = 0,
            limit: int = 50,
            channels: list[str] | None = None,
            session: str | None = None,
        ) -> str:
            if session not in (None, "", "current", "prev"):
                raise ToolError("session must be 'prev', or left out for this session.")
            if session == "prev":
                if channels:
                    raise ToolError("channels do not apply to session='prev'; leave them out.")
                entries, more_from = self._call(
                    self.engine.read_previous, key, since_seq, limit
                )
                which = ", session='prev'"
            else:
                try:
                    wanted = channels_mod.parse(channels)
                except ValueError as exc:
                    raise ToolError(str(exc)) from None
                entries, more_from = self._call(
                    self.engine.read_transcript, key, since_seq, limit, wanted
                )
                which = ""
            more = (
                f"\n\nMore entries follow; call read_transcript with since_seq={more_from - 1}"
                f"{which}."
                if more_from
                else "\n\nThat is the end of the transcript."
            )
            return (
                f"{messages.entries_header(entries, 'Entries')}\n\n"
                f"{messages.render_entries(entries)}{more}"
            )

        @mcp.tool(description=TOOL_HEARTBEAT)
        async def heartbeat(
            key: str, task: str = "", finished: bool = False, reason: str = ""
        ) -> str:
            return self._call(self.engine.heartbeat, key, task, finished, reason)

        @mcp.tool(description=TOOL_REPLY)
        async def reply(key: str, text: str) -> str:
            entry = self._call(self.engine.reply, key, text)
            return messages.replied(entry.seq)

        @mcp.tool(description=TOOL_LEAVE)
        async def leave(key: str) -> str:
            self._call(self.engine.leave, key)
            return "You have left the session. Make no further roundtable calls."

    async def _wait_for_turn(
        self,
        key: str,
        ctx: Context | None = None,
        *,
        lookahead: bool = False,
        compact: bool = False,
    ) -> str:
        """Holds a waiting call until the caller's turn, lookahead wake, end, stop, or hold limit.

        Args:
            key: The agent's key from joining.
            ctx: The tool call's context, used to send progress while holding; `None` sends
                none.
            lookahead: When True, return early with `TurnStatus.LOOKAHEAD` if a pushed task,
                mention, or human line arrives while waiting on another seat.
            compact: Retained as a backwards-compatible no-op; unseen entries always
                render in full so long lines, including human instructions, are not
                cut off.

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
        # A private line from the human returns the call at once, whatever the turn (A27).
        while (
            status not in (TurnStatus.YOUR_TURN, TurnStatus.ENDED)
            and not self._stopping
            and not self.engine.has_private_waiting(key)
            and not (
                lookahead
                and status is TurnStatus.WAITING
                and self.engine.has_lookahead_waiting(key)
            )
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
        if (
            lookahead
            and status is TurnStatus.WAITING
            and not self._stopping
            and not self.engine.has_private_waiting(key)
            and self.engine.has_lookahead_waiting(key)
        ):
            status = TurnStatus.LOOKAHEAD
            entries = self.engine.take_lookahead(key)
        else:
            entries = self.engine.take_new(key)
        ctx = self.engine.turn_context(key)
        self.console.detail(
            f"wait end {ctx['name']} status={status} entries={len(entries)}"
        )
        return self._render_wait(status, entries, ctx, compact=compact)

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
        lost = dict(self.engine.disconnected_seats())
        roster = "\n".join(
            f"  {n}. {seat_name}: {desc}"
            + (
                f" [{messages.roster_disconnected(lost[seat_name])}]"
                if seat_name in lost
                else ""
            )
            for n, (seat_name, desc) in enumerate(result.roster, start=1)
        )
        warn = f"{result.rejoin_warning}\n" if result.rejoin_warning else ""
        if result.head_note:
            warn += f"{result.head_note}\n"
        prev_note = "" if result.rejoined else self._previous_catchup_note(name)
        return (
            f"You are '{name}', seat {result.seat}.\n"
            f"Your key is {result.key}\nPass it as the key argument to every other roundtable tool.\n"
            f"{warn}\n"
            f"Session state: {status.state}, round {status.round}.\n\nRoster in seat order:\n{roster}\n\n"
            f"{messages.RULES}\n\nTranscript from entry {result.entries[0].seq if result.entries else '-'}:\n\n"
            f"{messages.render_entries(result.entries)}\n\n{messages.render_open_asks(self.engine.asks())}"
            f"{self._lease_note(name)}"
            f"{prev_note}"
            f"{messages.env_setup_reminder()}"
            f"Next: {messages.next_after_join(result.more_from, result.skipped)}"
        )

    def _previous_catchup_note(self, name: str) -> str:
        """Formats the linked earlier session's last catch-up for a fresh join, or empty text."""
        prev = self.engine.previous_catchup(name)
        return messages.previous_catchup_note(*prev) if prev else ""

    def _lease_note(self, name: str) -> str:
        """Returns the paragraph telling a seat it holds a heads-down lease, or empty text."""
        held = self.engine.held_lease(name)
        return messages.held_lease_note(held[0], format_ts(held[1]), held[2]) if held else ""

    def _render_wait(
        self,
        status: TurnStatus,
        entries: list[Any],
        ctx: dict[str, Any],
        *,
        compact: bool = False,
    ) -> str:
        """Formats a wait result: status line, any notices for this seat, entries, then next."""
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
        elif status is TurnStatus.LOOKAHEAD:
            head = f"status: lookahead | round {ctx['round']} | token: {ctx['holder'] or 'no one'}"
            nxt = messages.next_lookahead(ctx["holder"])
        else:
            head = f"status: waiting | round {ctx['round']} | token: {ctx['holder'] or 'no one'}"
            nxt = (
                messages.next_waiting(ctx["holder"])
                if ctx["in_rotation"]
                else messages.next_not_in_rotation()
            )
        hint = messages.private_hint(entries, ctx["name"])
        if status is TurnStatus.YOUR_TURN and self.engine.catchup_due(ctx["name"]):
            self.engine.note_catchup_prompted(ctx["name"])
            hint += messages.catchup_writer(
                self.engine.catchup(ctx["name"]) or "",
                earlier=self.engine.earlier_catchup(ctx["name"]),
            )
        hint += messages.mentioned_hint(entries, ctx["name"])
        hint += self.engine.verdict_note(ctx["name"], entries)
        if status is TurnStatus.YOUR_TURN:
            hint += self.engine.review_prompt(ctx["name"])
        # The release note rides every status, not only a turn: a seat that is simply
        # polling is still the seat that lost tasks, and it must not re-claim blind.
        hint += self.engine.failover_note(ctx["name"])
        hint += self.engine.take_auto_return_note(ctx["name"])
        # Waiting seats see who the rotation is passing over for silence, so a seat
        # wondering why a peer never speaks is told rather than left to guess.
        hint += messages.disconnected_note(self.engine.disconnected_seats())
        # A leased seat never gets a turn, so these replies are the only place it can learn
        # why; its own turn carries the lease in the tasks block instead.
        if (
            status in (TurnStatus.WAITING, TurnStatus.LOOKAHEAD, TurnStatus.PAUSED)
            and not self._stopping
        ):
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
        # Every reply carries the schedule, so no seat is surprised by the restart.
        scheduled_at = self.engine.restart_scheduled_at()
        if scheduled_at is not None:
            hint += messages.restart_scheduled_note(scheduled_at)
        # The count rides every reply, not only a turn: a seat being passed over in the
        # rotation is the one that most needs to see it (A24, design #2441).
        stumble_block = messages.stumble_note(
            ctx["stumbles"],
            self.engine.limits.stumble_warn,
            self.engine.limits.stumble_remind,
            self.engine.limits.stumble_reset_turns,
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
        notices = f"{hint}{stumble_block}".strip()
        notice_block = f"For you:\n{notices}\n\n" if notices else ""
        focus_block = (
            messages.render_focus(self.engine.focus)
            if status is TurnStatus.YOUR_TURN
            else ""
        )
        del compact
        body = messages.render_entries(entries)
        return (
            f"{head}\n\n{focus_block}{notice_block}{messages.entries_header(entries, follows=follows)}\n\n"
            f"{body}\n\n"
            f"{asks_block}{tasks_block}{merged_block}Next: {nxt}"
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
            # Each entry carries the channel the hub sorts it into, for the page's filters;
            # it is derived on every read and never stored in the transcript file.
            return JSONResponse(
                {
                    "entries": [
                        {**e.to_json(), "channel": channels_mod.classify(e).value}
                        for e in entries
                    ],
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

        @mcp.custom_route("/human/requests", methods=["GET"])
        async def human_requests(_request: Request) -> JSONResponse:
            # Read-only list of request templates from disk for the web drawer.
            templates, errors = requests_mod.list_templates(self._requests_dir())
            return JSONResponse(
                {
                    "requests": [t.to_json() for t in templates],
                    "errors": errors,
                }
            )

        @mcp.custom_route("/compacted", methods=["POST"])
        async def compacted(request: Request) -> JSONResponse:
            # A harness hook's report that its seat's context was compacted. Keyed by seat
            # name, since a hook cannot know the key, which changes on every restart.
            try:
                body = await request.json()
                entry = self.engine.report_compaction(str(body.get("seat", "")))
            except Refusal as refusal:
                return JSONResponse(
                    {"ok": False, "text": str(refusal)}, status_code=404
                )
            except ValueError, AttributeError:
                return JSONResponse(
                    {"ok": False, "text": 'Send JSON: {"seat": "<name>"}.'},
                    status_code=400,
                )
            self.notify()
            self.console.info(f"compaction reported: {entry.text[:60]!r}")
            return JSONResponse({"ok": True, "seq": entry.seq})

        @mcp.custom_route("/landing", methods=["POST"])
        async def landing(request: Request) -> JSONResponse:
            # A merge run's report that its seat started or finished landing work, so the
            # seat is heads down for the run (transcript entries 6596 and 6615). Keyed by
            # seat name like /compacted: land.sh holds no key.
            try:
                body = await request.json()
                state = body.get("state")
                if state not in ("start", "end"):
                    raise ValueError(state)
                text = self.engine.landing(str(body.get("seat", "")), state == "start")
            except Refusal as refusal:
                return JSONResponse(
                    {"ok": False, "text": str(refusal)}, status_code=404
                )
            except ValueError, AttributeError:
                return JSONResponse(
                    {
                        "ok": False,
                        "text": 'Send JSON: {"seat": "<name>", "state": "start" or "end"}.',
                    },
                    status_code=400,
                )
            self.notify()
            self.console.info(f"landing {state}: {text[:60]!r}")
            return JSONResponse({"ok": True, "text": text})

        @mcp.custom_route("/notify", methods=["GET", "PUT"])
        async def notify_settings(request: Request) -> JSONResponse:
            # No key, like the other human routes: the hub listens on 127.0.0.1 only.
            if self.notify_file is None:
                return JSONResponse(
                    {"ok": False, "text": "This hub keeps no notify settings."},
                    status_code=404,
                )
            if request.method == "GET":
                return JSONResponse(notify.load(self.notify_file).to_json())
            try:
                settings = notify.parse(await request.json())
                notify.save(self.notify_file, settings)
            except (ValueError, TypeError) as exc:
                return JSONResponse({"ok": False, "text": str(exc)}, status_code=400)
            except OSError as exc:
                return JSONResponse({"ok": False, "text": str(exc)}, status_code=500)
            self.console.info(
                f"notify: {'on' if settings.enabled else 'off'}"
                f"{', device set' if settings.device else ''}"
            )
            return JSONResponse(settings.to_json())

        @mcp.custom_route("/notify/test", methods=["POST"])
        async def notify_test(_request: Request) -> JSONResponse:
            # Sends one ping now and waits for it, so the human sees whether the phone is
            # reachable without waiting for an idle pause (transcript entry 4285). It runs
            # off the event loop, since kdeconnect-cli can take seconds.
            if self.notify_file is None:
                return JSONResponse(
                    {"ok": False, "text": "This hub keeps no notify settings."},
                    status_code=404,
                )
            result = await asyncio.to_thread(notify.send_test, self.notify_file)
            self.console.info(
                f"notify: test ping {'sent' if result.ok else 'failed: ' + result.detail}"
            )
            return JSONResponse(result.to_json(), status_code=200 if result.ok else 502)

        @mcp.custom_route("/media/{name}", methods=["PUT"])
        async def media_upload(request: Request) -> JSONResponse:
            # No key, like the other human routes: the hub listens on 127.0.0.1 only.
            name = request.path_params["name"]
            try:
                if self.media_dir is None:
                    raise media.MediaError(404, "This hub keeps no media folder.")
                declared = request.headers.get("content-length", "")
                if declared.isdigit() and int(declared) > media.MAX_BYTES:
                    # Refused before the body is read, so an oversized upload costs nothing.
                    raise media.MediaError(
                        413, f"The most accepted is {media.MAX_BYTES} bytes."
                    )
                media.store(self.media_dir, name, await request.body())
            except media.MediaError as refusal:
                return JSONResponse(
                    {"ok": False, "text": str(refusal)}, status_code=refusal.status
                )
            self.console.info(f"media: stored {name!r}")
            return JSONResponse(
                {
                    "ok": True,
                    "url": f"/media/{name}",
                    "markdown": f"![{name}](/media/{name})",
                },
                status_code=201,
            )

        @mcp.custom_route("/media/{name}", methods=["GET"])
        async def media_get(request: Request) -> Response:
            name = request.path_params["name"]
            try:
                if self.media_dir is None:
                    raise media.MediaError(404, "This hub keeps no media folder.")
                data, kind = media.load(self.media_dir, name)
            except media.MediaError as refusal:
                return JSONResponse(
                    {"ok": False, "text": str(refusal)}, status_code=refusal.status
                )
            return Response(
                data,
                media_type=kind,
                headers={
                    # The bytes are served only as the image their signature showed at upload.
                    "X-Content-Type-Options": "nosniff",
                    "Content-Security-Policy": "default-src 'none'",
                    # A stored name is never replaced, so a cached copy never goes stale.
                    "Cache-Control": "public, max-age=31536000, immutable",
                },
            )

        @mcp.custom_route("/human/line", methods=["POST"])
        async def line(request: Request) -> JSONResponse:
            body = await request.json()
            reply = handle_line(
                self.engine,
                str(body.get("line", "")),
                requests_dir=self._requests_dir(),
            )
            if reply.restart:
                self.request_restart()
            self.notify()
            self.console.info(
                f"human: {'ok' if reply.ok else 'refused'}: {str(body.get('line', ''))[:60]!r}"
            )
            return JSONResponse(
                {"ok": reply.ok, "text": reply.text, "queued": reply.queued}
            )

        @mcp.custom_route("/human/focus", methods=["PUT"])
        async def human_focus(request: Request) -> JSONResponse:
            try:
                body = await request.json()
                if not isinstance(body, dict):
                    raise TypeError("Focus payload must be a JSON object.")
                raw_focus = body.get("focus", "")
                if raw_focus is None:
                    raw_focus = ""
                if not isinstance(raw_focus, str):
                    raise TypeError("Focus field must be a string.")
                focus, changed = self.engine.set_focus(raw_focus)
            except Refusal as refusal:
                return JSONResponse(
                    {"ok": False, "text": str(refusal)}, status_code=400
                )
            except (ValueError, TypeError) as exc:
                return JSONResponse(
                    {"ok": False, "text": str(exc)}, status_code=400
                )
            if changed:
                self.notify()
                self.console.info(
                    f"focus: {focus[:60]!r}" if focus else "focus cleared"
                )
            return JSONResponse({"ok": True, "focus": focus, "changed": changed})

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
            "pause_for_work": s.pause_for_work,
            "pause_pending": s.pause_pending,
            "roster": s.roster,
            "last_seq": s.last_seq,
            "queued": s.queued,
            "limits": s.limits,
            "asks": s.asks,
            "tasks": s.tasks,
            "restart": s.restart,
            "focus": s.focus,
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
        # A stop that `request_restart` began is planned, so the seats keep their keys.
        self.engine.record_stop(planned=self.restart_requested)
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
