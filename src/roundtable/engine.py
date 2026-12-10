"""Floor control: the rules for who may speak, when rounds end, and when the session stops.

This is the hub's functional core. It holds the whole session state in memory and changes it
only through the methods below. It does no networking, no waiting and no file handling of its
own. The server wraps it: it turns tool calls and human commands into method calls, wakes
waiting agents after each change, and calls `tick` when a turn deadline passes. Tests drive it
directly with a fake clock.

Terms, from docs/plans/SPEC.md: a *seat* is an agent's place in the turn order; the *token* is the
right to post, held by one seat at a time; a *turn* ends when the holder posts, times out, is
skipped or leaves; a *round* is one pass of the token through every seat; the *turn boundary*
is the moment between one turn's end and the next grant.

Every change that the transcript must record becomes an entry passed to the sink before the
method returns, so a caller that acknowledges after the method returns never acknowledges an
unsaved entry. Status changes that are not transcript entries, such as token grants, go to the
optional log callback for the console.

Seat identity uses a key returned by `join`, not the transport's session id. Both harnesses
measured so far speak an MCP protocol revision with no sessions (docs/notes/harness-limits.md).
"""

import math
import random
import re
import secrets
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Any, Protocol

from roundtable import asks as asks_mod
from roundtable import catchup as catchup_mod
from roundtable import compaction as compaction_mod
from roundtable import failover as failover_mod
from roundtable import head_check as hc
from roundtable import leases as leases_mod
from roundtable import mentions, messages
from roundtable import post_checks as pc
from roundtable import restart_vote as rv
from roundtable import tally as tally_mod
from roundtable import tasks as tasks_mod
from roundtable.channels import Channel, classify
from roundtable.entry import HUB, Entry, Kind, format_ts
from roundtable.limits import LimitError, Limits
from roundtable.policy import next_seat
from roundtable.restart_preflight import Preflight, PreflightCheck

# A HEAD a seat reports at join: a commit hash, so a branch name cannot stand in for one.
_HEAD = re.compile(r"[0-9a-fA-F]{7,40}")

# Evidence a request for changes can cite, so the claimant can check it (PMB analysis
# section 3, transcript entry 3360): a file and line, a repository path with a file
# extension, or a transcript entry. A bare word such as "evidence" is none of these.
_REVIEW_EVIDENCE = re.compile(
    r"[\w./-]+\.\w+:\d+"  # file:line, such as engine.py:612
    r"|\b[\w.-]+(?:/[\w.-]+)+\.\w+\b"  # a path with a folder, such as docs/plans/SPEC.md
    r"|#\d+"  # a transcript entry, such as #3301
)

# The longest reason a heads-down spell that names no task accepts, in characters: one
# line naming the work, such as "answer #7769", not the answer itself.
QUESTION_REASON_MAX = 200


def heads_down_requested(
    task_updates: list[dict[str, Any]] | None, tasks: list[dict[str, Any]] | None
) -> bool:
    """Says whether a post's task fields ask for a heads-down spell on a task.

    Args:
        task_updates: The post's raw task updates, or `None`.
        tasks: The post's raw new tasks, or `None`.
    """
    return any(
        isinstance(raw, dict) and raw.get("heads_down")
        for raw in [*(task_updates or []), *(tasks or [])]
    )

# What proves a seconding verdict read the code rather than the first verdict. Narrower
# than `_REVIEW_EVIDENCE`: naming the entry where the first verdict lives says where the
# seat looked, not what it checked.
_SECONDING_EVIDENCE = re.compile(
    r"[\w./-]+\.\w+:\d+"  # file:line, such as engine.py:612
    r"|\b[\w.-]+(?:/[\w.-]+)+\.\w+\b"  # a path with a folder, such as docs/plans/SPEC.md
)

def _same_tip(left: str, right: str) -> bool:
    """Tells whether two commit names written by reviewers mean the same commit.

    Reviewers abbreviate to different lengths, so one name counting as a prefix of the
    other is the test, with git's own minimum abbreviation as the floor so two short
    prefixes of different commits never read as equal.
    """
    left, right = left.strip().lower(), right.strip().lower()
    if not left or not right:
        return False
    short, long_ = sorted((left, right), key=len)
    return len(short) >= 7 and long_.startswith(short)


def _review_verdicts(entry: Entry) -> list[dict[str, Any]]:
    """Returns the review verdicts one post's task updates carry, oldest first."""
    return [u for u in entry.task_updates if u.get("review")]


# The human's fixed participant name (docs/plans/SPEC.md, Participants and identity).
HUMAN = "jim"
# The event a pass with `until="message"` records; the seat waits until the next message.
# Written as a literal where it is recorded, so the channel test finds it.
EV_WAIT_FOR_MESSAGE = "wait_for_message"
# Window after a seat's last authenticated call within which another join warns of two clients.
RECENT_KEY_WARN_S = 120

# How long a scheduled restart that found land.sh merging waits before the tick tries it
# again, in seconds; a round boundary tries it whenever one comes.
MERGE_RETRY_S = 30
# Maximum length accepted for the human's focus note in characters.
MAX_FOCUS_CHARS = 1000


class State(StrEnum):
    """The session's lifecycle state (docs/plans/SPEC.md, Session lifecycle)."""

    LOBBY = "lobby"
    RUNNING = "running"
    PAUSED = "paused"
    ENDED = "ended"


class TurnStatus(StrEnum):
    """What a waiting agent should do next."""

    YOUR_TURN = "your_turn"
    LOOKAHEAD = "lookahead"
    WAITING = "waiting"
    PAUSED = "paused"
    ENDED = "ended"


class Refusal(Exception):
    """Raised when a request breaks a rule. Nothing has changed and nothing was recorded.

    The message states the rule broken and what to do instead, in words fit to show a model.
    """


@dataclass
class Seat:
    """One agent's membership in the session.

    Attributes:
        name: Unique participant name.
        description: One-line self-description given at join.
        key: The secret the agent passes on each call to prove it holds this seat. Replaced on
            rejoin, which invalidates the old one.
        enters_round: First round in which this seat takes turns. A seat that joins a running
            session waits for the next round.
        leaving: True once the agent asked to leave; the seat is removed at the next boundary.
        cursor: Highest sequence number already delivered to this agent.
        lookahead_cursor: Highest sequence number previewed during lookahead while another
            seat held the token. Reset to `cursor` on rejoin so a reconnecting agent does
            not miss entries it only previewed.
        read_cursor: Highest sequence number reached by contiguous unfiltered transcript
            reads, so stale-context checks treat that span as seen without suppressing
            turn delivery. Reset to `cursor` on rejoin.
        timeouts: Consecutive turn timeouts; reset when the agent posts.
        stumbles: Stumbles counted against this seat since its last reset - turn timeouts,
            ledger refusals, and task posts over the length mark. These are the only stumbles
            the hub can see; an unverified sentence in a post is not one. Drives the note that
            `messages.stumble_note` writes. In memory only: a restart clears the count, and a
            restore cannot rebuild it, because a refused post is never written to the
            transcript.
        clean_posts: Posts since the last stumble; `stumble_reset_turns` of them clear
            `stumbles`. A quiet spell does not, because a seat that stopped talking is the
            case the count exists for.
        slip_review_owed: True from the stumble that reached `stumble_warn` until the hub
            records the slip review it triggers, which waits for the next entry written so a
            refused post still writes nothing.
        timed_out: True once the seat has timed out `timeout_pause_after` times in a row
            and is skipped in the rotation until it calls `status_for` again.
        last_seen: When the agent last made a call with its key, in Unix-epoch seconds; `None`
            since a restart until it calls again. A seat holding a key with no `last_seen`
            kept that key through a planned restart and has not used it yet; the liveness
            check counts its silence from the hub's start.
        auto_return_seq: Sequence number of an unacknowledged automatic heads-down event,
            cleared once delivered or once `post` refuses with that entry number.
        refused_once: What `post` refused this seat in its current turn under the rules
            it refuses only once: each the rule, the number of the grant of the token, and
            the text or newest human line refused, so the same post sent again in that turn
            is accepted. Empty before any such refusal. In memory only, like the refusal.
    """

    name: str
    description: str
    key: str
    enters_round: int
    leaving: bool = False
    cursor: int = 0
    lookahead_cursor: int = 0
    read_cursor: int = 0
    timeouts: int = 0
    stumbles: int = 0
    clean_posts: int = 0
    slip_review_owed: bool = False
    timed_out: bool = False
    last_seen: float | None = None
    auto_return_seq: int | None = None
    refused_once: set[tuple[str, int, str]] = field(default_factory=set)


@dataclass(frozen=True)
class JoinResult:
    """What a joining agent receives.

    Attributes:
        key: The secret to pass on every later call.
        seat: The agent's position in seat order, counting from 1.
        roster: Every seat in order, as name and description pairs.
        goal: The label recorded at the start, normally empty; kept for clients written
            before the human's messages replaced the goal.
        entries: One page of the transcript, starting at the requested sequence number.
        more_from: First sequence number not included in `entries`, or `None` when the page
            reached the end of the transcript.
        rejoined: True when this join reclaimed an existing seat.
        skipped: First and last sequence numbers of unread entries left out before the page,
            or `None` when nothing unread was left out.
        rejoin_warning: Warning shown when the previous key was used recently, or empty text.
        head_note: Where the agent's checkout stands against `main`, or empty text when the
            hub has no repository to compare with.
    """

    key: str
    seat: int
    roster: list[tuple[str, str]]
    goal: str
    entries: list[Entry]
    more_from: int | None
    rejoined: bool
    skipped: tuple[int, int] | None = None
    rejoin_warning: str = ""
    head_note: str = ""


@dataclass(frozen=True)
class Status:
    """A read-only snapshot of the session for the human client and the console.

    Attributes:
        state: Lifecycle state.
        round: Current round; zero before the session starts.
        holder: Name of the seat holding the token, or `None`.
        deadline: When the holder's turn times out, in Unix-epoch seconds, or `None`.
        pause_reason: Why the session is paused, or empty text.
        pause_pending: True when a pause will take effect at the end of the current turn.
        goal: The label recorded at the start, normally empty; kept for clients written
            before the human's messages replaced the goal.
        roster: Seats in order, each with name, description and whether it is in the rotation.
        last_seq: Sequence number of the newest entry.
        queued: Human messages waiting for the next turn boundary.
        limits: Every limit's current value.
        asks: The human's open requests, oldest first, as JSON-ready mappings.
        tasks: Units of work not yet merged or cancelled, oldest first, as JSON-ready
            mappings; each also carries `heads_down_until`, when its claimant's heads-down
            lease lapses, as timestamp text or `None`.
        restart: The open restart proposal, with who made it, in which entry, why, who has
            accepted and who has still to answer; `None` when there is none.
        focus: High-level focus note set by the human for injection into each agent turn.
        pause_for_work: Whether the pause only waits on heads-down work, which resumes the
            session by itself, so the human client raises no alert for it.
    """

    state: State
    round: int
    holder: str | None
    deadline: float | None
    pause_reason: str
    pause_pending: bool
    goal: str
    roster: list[dict[str, Any]]
    last_seq: int
    queued: int
    limits: dict[str, Any]
    asks: list[dict[str, Any]] = field(default_factory=list)
    tasks: list[dict[str, Any]] = field(default_factory=list)
    restart: dict[str, Any] | None = None
    focus: str = ""
    pause_for_work: bool = False


@dataclass
class QueuedMessage:
    """One human message waiting for the turn boundary, and where it was recorded.

    Attributes:
        text: The message as typed.
        seq: The entry number the message took in the transcript once recorded, or `None`
            while it has only been waited on. The number is stamped just before the messages
            are recorded, which is what lets a restore tell a message that reached the
            transcript from one that never did: the transcript holds its number or it does not.
    """

    text: str
    seq: int | None = None


class HumanQueue(Protocol):
    """The store a waiting human message lives in, so a stop by crash or by hand cannot lose it.

    Jim's decision, transcript entry 2109. The engine holds the list and calls `save` whenever
    it changes; `restore` loads it once, records what never reached the transcript, and clears
    it. Implementations: `hub_ports.MemoryHumanQueue` for a session whose queue may be lost,
    `hub_ports.FileHumanQueue` for one where it may not.
    """

    def load(self) -> tuple[dict[str, Any], ...]:
        """Returns the waiting messages, oldest first, each with `text` and `seq`."""
        ...

    def save(self, items: Sequence[dict[str, Any]]) -> None:
        """Replaces the stored list with `items`, in the order typed."""
        ...


class Engine:
    """One session's floor-control state machine.

    Created once per session, either fresh or rebuilt from a transcript with `restore`. Every
    method runs to completion without waiting, and none is safe to call concurrently: the
    server calls them from one event loop. Methods that break a rule raise `Refusal` and
    change nothing.

    Usage:
        engine = Engine(Limits(), sink=writer.append)
        key = engine.join("claude", "Claude Code").key
        engine.start("Design a parser")   # human command; grants the first turn
        engine.status_for(key)            # YOUR_TURN, WAITING, PAUSED or ENDED
        engine.take_new(key)              # entries this agent has not yet seen
        engine.post(key, "My proposal ...")
        engine.tick()                     # call at or after next_deadline()
    """

    def __init__(
        self,
        limits: Limits,
        sink: Callable[[Entry], None],
        clock: Callable[[], float],
        log: Callable[[str], None] | None = None,
        *,
        rng: random.Random | None = None,
        queue: HumanQueue | None = None,
        previous: dict[str, Any] | None = None,
        _restoring: bool = False,
    ) -> None:
        """Creates the object; see the class description for its lifecycle.

        Args:
            limits: Starting limits. The engine keeps and mutates this object.
            sink: Receives every new transcript entry, in order, before the creating method
                returns. It must store the entry durably or raise.
            clock: Returns the current time in Unix-epoch seconds.
            log: Receives one line of text per console-worthy status change; `None` discards them.
            rng: Chooses which seat starts a round after a start or resume; a
                seeded one makes the order repeatable in tests. `None` uses a fresh one.
            queue: Where a message typed during a turn waits, so it survives a stop. `None`
                keeps the list in this process only, which is what a session with nowhere to
                write gets; a message then still lands at the boundary, and is lost by a crash.
            previous: The session this one follows, as `file`, the transcript's file name, and
                `last_seq`, its last entry's number; `None` for the first session in its
                directory. Recorded in the first entry, so a reopen knows it too.
        """
        self.limits = limits
        self._rng = rng or random.Random()
        # The seat each round starts from; rounds go round the roster from here. None means
        # the first seat. Changed only at the start of a round, so a round never skips a seat.
        self._first: str | None = None
        # Set by a goal change or resume; the next round to start picks a random first seat.
        self._reshuffle = False
        self._sink = sink
        self._clock = clock
        self._log = log or (lambda _line: None)
        self._entries: list[Entry] = []
        self._seats: list[Seat] = []
        self._state = State.LOBBY
        self._round = 0
        self._goal = ""
        self._focus = ""
        self._holder: str | None = None
        self._turn_started: float | None = None
        # The last entry number when the token was granted: a human line after it arrived
        # during the holder's turn, after the wait that handed over the token returned.
        self._turn_seq = 0
        # Counts every grant of the token, so a refusal can be tied to the turn it was in.
        self._grants = 0
        # Grant number on which the holder was asked for a catch-up, or zero; lets a late
        # catch-up pass stand if another seat joined or returned before post arrived.
        self._catchup_asked_grant = 0
        self._deadline: float | None = None
        self._pause_pending = False
        # Why a pending pause was requested, when the hub rather than the human requested it.
        self._pending_reason: str | None = None
        self._pause_reason = ""
        # Whether the current pause only waits on heads-down work; see `Status`.
        self._pause_for_work = False
        # The seat that will get the token when a pause ends; None means the first seat.
        self._resume_to: str | None = None
        self._tally = tally_mod.RoundTally(HUMAN)
        self._queue_store = queue
        self._human_queue: list[QueuedMessage] = []
        # Requests to the human, derived from every entry recorded or replayed.
        self._asks = asks_mod.AskBook()
        # Units of work and their claims, derived like the asks.
        self._tasks = tasks_mod.TaskBook()
        # Heads-down agents by seat name, derived like the asks: a restore replays each
        # lease's start and end, so a running lease survives any restart.
        self._leases = leases_mod.LeaseBook()
        # Each seat's latest reported context compaction, derived like the asks, so a
        # restored hub still owes the reviews the old one did.
        self._compactions = compaction_mod.CompactionBook()
        # Tasks released from silent seats that have not yet been told, derived the same
        # way, so a restored hub still owes the note it owed (grab-bag plan item 3).
        self._releases = failover_mod.ReleaseBook()
        # Seats the hub marked disconnected and that have not called since, derived from
        # the disconnect and return events like the asks, so a restore keeps the marks.
        self._disconnected: set[str] = set()
        # Seats that passed until the next message: passed over in the rotation, like a
        # heads-down seat, until another seat or the human posts one. Rebuilt on restore
        # from the events that record it.
        self._waiting: set[str] = set()
        # True while paused because everyone still taking turns passed, or no one was left
        # to take one, while some agent was heads down or had not yet rejoined after a
        # restart; that agent finishing or rejoining resumes the session, since the seats
        # that passed had not heard from it.
        self._idle_pause = False
        # The open proposal to restart the hub, if any; see restart_vote.
        self._vote = rv.VoteBook()
        # Set when the seats agreed to restart; the server then stops and re-executes the hub.
        self.restart_agreed = False
        # Earliest moment the tick may retry a scheduled restart that found a merge running,
        # in Unix-epoch seconds; in memory only, since a restore cancels the schedule.
        self._restart_retry_at = 0.0
        # Reports whether land.sh is merging; the server supplies the real probe.
        self.merge_running: Callable[[], bool] = lambda: False
        # Checks whether a pushed branch exists and leads main; the server wires git when available.
        self.branch_check: tasks_mod.BranchCheck | None = None
        # Set by the server with the branch check; refuses a push whose branch changes files
        # outside the task's paths (transcript entries 1037 and 1117).
        self.scope_check: tasks_mod.ScopeCheck | None = None
        # Places a joining seat's HEAD against main; `None` records joins without it.
        self.head_check: hc.HeadCheck | None = None
        # Runs the hub's restart checks on a proposal and again before the restart fires;
        # `None` restarts without them, as a hub with no repository must. `cli` wires it.
        self.restart_preflight: Preflight | None = None
        # Outcomes of the checks a proposal just passed, for its event to record.
        self._preflight: list[PreflightCheck] = []
        # The code check of the agents' restart guard, built when the hub starts so it
        # compares against the code this process loaded. `None` turns the whole guard off,
        # cooldown included, as a hub outside git or started with `--no-restart-guard`
        # must. `cli` wires it.
        self.restart_code_check: Callable[[], PreflightCheck] | None = None
        # When this process started, by the engine's clock; the guard's cooldown runs from
        # here. A restart, agreed or by hand, starts a new process and so a new cooldown.
        self._started_at = clock()
        # True after a restore of a session that had started: the first agent to rejoin
        # resumes it, and seats not yet rejoined are skipped until they do (transcript of
        # 2026-12-03, entry 374).
        self._resume_on_rejoin = False
        # Called when every seat passed a round and no seat holds a heads-down lease, so the
        # table sits idle until the human looks; the server wires the phone ping
        # (`roundtable.notify`, transcript entry 4152). `None` does nothing.
        self.on_idle_pause: Callable[[], None] | None = None
        # Previous keys replaced by a subsequent join in this process: key -> (seat name, ts).
        self._replaced_keys: dict[str, tuple[str, float]] = {}
        # Receives every seated agent's key, by seat name, whenever the set of working keys
        # changes, so a planned restart can give them back (`roundtable.key_store`). The
        # command line wires it beside the transcript; `None` keeps keys in this process.
        self.key_sink: Callable[[dict[str, str]], None] | None = None
        # Unix-epoch timestamp when `restore` reopened this session, or `None` if fresh.
        self._reopened_at: float | None = None
        # Incremented on every change, so the server can tell waiters something happened.
        self.version = 0
        # The session this one follows, from the first entry, or `None` (see `previous`).
        self.previous: dict[str, Any] | None = previous
        # Loads the earlier session's entries for `read_previous`. The command line wires it
        # from `previous`; `None` means there is nothing to read.
        self.previous_loader: Callable[[], list[Entry]] | None = None
        self._previous_cache: list[Entry] | None = None
        if not _restoring:
            start_event: dict[str, Any] = {"type": "session_start", "limits": limits.as_dict()}
            if previous is not None:
                start_event["previous"] = dict(previous)
            self._system(
                messages.ev_session_started(
                    previous["file"] if previous else None,
                    int(previous["last_seq"]) if previous else 0,
                ),
                start_event,
            )

    # ----- Agent operations -------------------------------------------------------------------

    def join(
        self,
        name: str,
        description: str,
        start_seq: int | None = None,
        head: str | None = None,
    ) -> JoinResult:
        """Adds an agent to the session, or gives an existing seat back to its reconnected agent.

        Joining under a name already seated reclaims that seat and issues a new key; the old
        key stops working. A new agent joining a running session takes the last seat and
        starts taking turns in the next round. One joining while paused enters the current
        round when no turn has been taken in it or no current-round seat remains, and
        resumes a pause waiting for a seat to return.

        Args:
            name: Unique participant name, such as `claude`. Not the human's or the hub's name.
            description: One line saying who the agent is, shown to the others.
            start_seq: First sequence number of the transcript page to return; at least 1.
                `None` means the unread entries: all of them for a new agent, and for a
                returning one those after the last entry it was given, so a reconnect does
                not resend history. When they fill more than a page, the newest page is
                returned and the rest is reported as skipped.
            head: The commit the agent's checkout stands on, written as 7 to 40 hex digits,
                or `None` when it did not say. When the hub has a `head_check`, the join
                entry and its event record where that commit stands against `main`, or
                that the HEAD was not reported, and the reply says the same.

        Returns:
            The new key, the seat number, the roster, the goal, one page of transcript and
            the note on the agent's HEAD.

        Raises:
            Refusal: The name is reserved or empty, differs from a seated name only in
                case, the head is not written as a commit hash, the session has ended,
                every seat is taken, or the hub is about to restart because the agents
                agreed.
        """
        name = name.strip()
        if not name or name.lower() in (HUMAN, HUB):
            raise Refusal(messages.refuse_bad_name(name))
        head = (head or "").strip() or None
        # Refused even on a hub with no repository, so a seat learns the right form before
        # it meets a hub that checks.
        if head is not None and not _HEAD.fullmatch(head):
            raise Refusal(messages.refuse_bad_head(head))
        if self._state is State.ENDED:
            raise Refusal(messages.refuse_ended())
        # A join here, after the agreement and before the stop, would be lost with this
        # process, and the restarted hub would wait for a seat that believes it is back.
        if self.restart_agreed:
            raise Refusal(messages.refuse_restarting())
        key = f"{name}-{secrets.token_hex(3)}"
        seat = self._seat_by_name(name)
        if seat is None:
            fold = name.casefold()
            twins = [s.name for s in self._seats if s.name.casefold() == fold]
            if twins:
                raise Refusal(messages.refuse_name_case_clash(name, twins[0]))
        rejoined = seat is not None
        # A seat that still held a working key never left through a hub restart, so its
        # agent lost the connection on its own side; the hub treats that as a context
        # compaction when no harness hook reported one (docs/notes/grab-bag-plan.md, item 6).
        # A key kept through a planned restart and not used since says nothing was lost.
        lost_context = (
            seat is not None and bool(seat.key) and seat.last_seen is not None
        )
        rejoin_warning = ""
        now = self._clock()
        if seat is not None:
            if seat.key:
                self._replaced_keys[seat.key] = (seat.name, now)
                if seat.last_seen is not None:
                    age_s = max(0, int(now - seat.last_seen))
                    if age_s <= RECENT_KEY_WARN_S:
                        rejoin_warning = messages.rejoin_recent_warning(seat.name, age_s)
            seat.key = key
            seat.last_seen = now
            seat.description = description or seat.description
            seat.leaving = False
            seat.timed_out = False
            report, place = self._place_head(name, head)
            self._system(
                f"{messages.ev_rejoined(name)}{place}",
                {"type": "rejoin", "name": name, **self._head_fields(head, report)},
            )
            if lost_context:
                self._record_compaction(name, "rejoin")
            # The first agent back after a restart resumes the session, as does any agent
            # returning to a session paused because no one was left to take a turn.
            if self._state is State.PAUSED and (
                self._resume_on_rejoin or self._idle_pause
            ):
                self._resume_on_rejoin = False
                try:
                    self.resume()
                except Refusal:
                    # Every seat that has rejoined is heads down; the next rejoin tries again.
                    self._resume_on_rejoin = True
        else:
            if len(self._seats) >= self.limits.max_seats:
                raise Refusal(messages.refuse_full(self.limits.max_seats))
            if self._state is State.LOBBY:
                enters = 1
            elif self._state is State.PAUSED and (
                not self._tally.took_turn or not self._rotation()
            ):
                enters = max(self._round, 1)
            else:
                enters = self._round + 1
            seat = Seat(name, description, key, enters, last_seen=self._clock())
            self._seats.append(seat)
            report, place = self._place_head(name, head)
            self._system(
                messages.ev_joined(
                    name,
                    len(self._seats),
                    description,
                    enters if self._state is not State.LOBBY else None,
                )
                + place,
                {
                    "type": "join",
                    "name": name,
                    "description": description,
                    "enters_round": enters,
                    **self._head_fields(head, report),
                },
            )
            self._resume_if_idle_paused()
        skipped = None
        if start_seq is None:
            start_seq = seat.cursor + 1 if rejoined else 1
            # Later waits deliver only entries after this join, so a page taken from the
            # start of a long unread stretch would hide everything between it and now. The
            # newest page keeps the agent current; the skipped span stays readable through
            # read_transcript (transcript of 2026-12-03, entry 161).
            newest_page = self._last_seq() - self.limits.history_page + 1
            if newest_page > start_seq:
                skipped = (start_seq, newest_page - 1)
                start_seq = newest_page
        page, more_from = self._page(max(1, start_seq), self.limits.history_page)
        page = self._blind_page(
            [e for e in page if e.visible_to(seat.name)], seat.name
        )
        # The agent catches up on anything skipped through read_transcript, so later waits
        # deliver only what happens after this join.
        seat.cursor = self._last_seq()
        seat.lookahead_cursor = seat.cursor
        seat.read_cursor = seat.cursor
        self._store_keys()
        return JoinResult(
            key=key,
            seat=self._seats.index(seat) + 1,
            roster=[(s.name, s.description) for s in self._seats],
            goal=self._goal,
            entries=page,
            more_from=more_from,
            rejoined=rejoined,
            skipped=skipped,
            rejoin_warning=rejoin_warning,
            head_note=(
                messages.head_note("Your", report) if self.head_check is not None else ""
            ),
        )

    def _place_head(
        self, name: str, head: str | None
    ) -> tuple[hc.HeadReport | None, str]:
        """Returns where a joining seat's HEAD stands, and the sentence its join entry adds.

        Args:
            name: The joining agent.
            head: The commit it reported, already checked to be written as a hash, or
                `None` when it gave none.

        Returns:
            The report, or `None` when no HEAD was given or the hub has no `head_check`;
            and a sentence starting with a space for the join entry. The sentence is empty
            when the hub has no `head_check`, so a hub without a repository records joins
            as it always did.
        """
        if self.head_check is None:
            return None, ""
        report = self.head_check(head) if head is not None else None
        return report, " " + messages.head_note(f"{name}'s", report)

    def _head_fields(
        self, head: str | None, report: hc.HeadReport | None
    ) -> dict[str, Any]:
        """Returns the fields a join or rejoin event records about the seat's HEAD.

        The record then holds the comparison itself, not only the sentence in the entry.
        Empty when the hub has no `head_check`. A seat that gave no HEAD is recorded as
        unreported, as plainly as one that was behind.

        Args:
            head: The commit the seat reported, or `None`.
            report: Where it stands, or `None` when the seat gave no HEAD.

        Returns:
            `head` and `head_status`, plus `head_main`, `head_behind` and `head_ahead`
            when a HEAD was reported.
        """
        if self.head_check is None:
            return {}
        if report is None:
            return {"head": None, "head_status": hc.UNREPORTED}
        return {
            "head": head,
            "head_status": report.status,
            "head_main": report.main,
            "head_behind": report.behind,
            "head_ahead": report.ahead,
        }

    def status_for(self, key: str) -> TurnStatus:
        """Tells an agent whether it holds the token, and returns it to the rotation.

        Asking is presence: a seat that was skipped for repeated timeouts rejoins when it
        next asks, and its return resumes a session paused because no seat was left.

        Args:
            key: The agent's key from `join`.

        Raises:
            Refusal: The key is unknown.
        """
        seat = self._seat_by_key(key)
        if seat.timed_out and not seat.leaving:
            seat.timed_out = False
            seat.timeouts = 0
            self._system(
                messages.ev_timeout_rejoin(seat.name),
                {"type": "timeout_rejoin", "name": seat.name},
            )
            self._resume_if_idle_paused()
        lease = self._leases.get(seat.name)
        if (
            lease is not None
            and lease.auto
            and not seat.leaving
            and self._state is not State.ENDED
        ):
            seat.auto_return_seq = lease.seq
            self._end_lease(seat.name)
            self._resume_if_idle_paused()
        if self._state is State.ENDED:
            return TurnStatus.ENDED
        if self._holder == seat.name:
            return TurnStatus.YOUR_TURN
        if self._state is State.PAUSED:
            return TurnStatus.PAUSED
        return TurnStatus.WAITING

    def _unseen_entries(
        self,
        seat: Seat,
        *,
        since_grant: bool = False,
        human_only: bool = False,
    ) -> list[Entry]:
        """Returns transcript entries published after the seat last read.

        Args:
            seat: Participant whose read and lookahead cursors bound the scan.
            since_grant: When true, ignore entries recorded before the current turn grant.
            human_only: When true, keep only human messages instead of all unread
                participant messages and passes.

        Returns:
            Visible unread entries in transcript order, excluding the seat itself.
        """
        start = max(seat.cursor, seat.lookahead_cursor, seat.read_cursor)
        if since_grant:
            start = max(start, self._turn_seq)
        kinds = (Kind.MESSAGE,) if human_only else (Kind.MESSAGE, Kind.PASS)
        return [
            e
            for e in self._entries[start:]
            if e.kind in kinds
            and (e.speaker == HUMAN if human_only else e.speaker != seat.name)
            and e.visible_to(seat.name)
        ]

    def unseen_before_post(self, key: str) -> tuple[int, ...]:
        """Returns sequence numbers of entries a seat has not read yet.

        Args:
            key: Seat session key, inspected without updating seat timestamps.

        Returns:
            Visible unread message and pass sequence numbers in transcript order, or empty
            when no seat holds the key.
        """
        seat = next(
            (s for s in self._seats if s.key and secrets.compare_digest(s.key, key)),
            None,
        )
        if seat is None:
            return ()
        return tuple(e.seq for e in self._unseen_entries(seat))

    def _refuse_once(
        self, seat: Seat, kind: str, text: str, has_asks: bool
    ) -> str | None:
        """Returns a refusal for a post that is likely a mistake, the first time it is sent.

        Two posts are held back: a message that asks the human to decide in prose while
        carrying no asks, and a pass over a human line that arrived during the seat's turn
        and that the seat has not been sent. The same post sent again in the same turn is
        accepted, because the seat has then read the reason and may know better. A pass
        sent again after a newer human line arrived is refused again, quoting that line.

        Args:
            seat: The token holder, whose post passed every other check.
            kind: The post's kind, `message` or `pass`.
            text: The post's text, returned inside the refusal so nothing is lost.
            has_asks: Whether the post carries any asks.

        Returns:
            The refusal text, or `None` to accept the post.

        Side effects:
            Records on the seat what was refused in this turn, so the resend is known.
        """
        # A warning after the post was recorded stopped neither mistake: seats asked in
        # prose three times in one day after being warned, as docs/notes/meta-log.md row
        # 79 records, and a seat passed over a human question that arrived after its wait
        # returned, at transcript entries #7918 to #7921.
        marker: tuple[str, int, str] | None = None
        refusal = ""
        if kind == Kind.PASS:
            # Lines from before the grant came with the wait that handed over the token.
            unseen = self._unseen_entries(seat, since_grant=True, human_only=True)
            if unseen:
                # Keyed on the newest line, so a line arriving after the refusal is quoted.
                marker = ("pass_over_human", self._grants, str(unseen[-1].seq))
                refusal = messages.refuse_pass_over_human(
                    [messages.quote_human_line(e.seq, HUMAN, e.text) for e in unseen],
                    text,
                )
        elif not has_asks and pc.prose_ask_is_decision(text, HUMAN):
            # Keyed on the text, so only the same request sent again is accepted.
            marker = ("prose_ask", self._grants, text)
            refusal = messages.refuse_prose_ask(HUMAN, text)
        if marker is None:
            return None
        if marker in seat.refused_once:
            return None
        # Markers from earlier turns can never match again, so only this turn's are kept.
        seat.refused_once = {m for m in seat.refused_once if m[1] == self._grants}
        seat.refused_once.add(marker)
        return refusal

    def take_new(self, key: str) -> list[Entry]:
        """Returns the entries an agent has not yet received and marks them delivered.

        Merges `cursor` and `lookahead_cursor` so a seat does not reread entries it
        already previewed during lookahead, while a rejoin still restores `cursor`.

        Args:
            key: The agent's key from `join`.

        Raises:
            Refusal: The key is unknown.
        """
        seat = self._seat_by_key(key)
        start = max(seat.cursor, seat.lookahead_cursor)
        new = self._blind_page(
            [e for e in self._entries[start:] if e.visible_to(seat.name)], seat.name
        )
        last = self._last_seq()
        seat.cursor = last
        seat.lookahead_cursor = last
        return new

    def has_lookahead_waiting(self, key: str) -> bool:
        """Reports whether an unpreviewed entry worth preparing for arrived.

        Only a newly pushed task, a mention naming this seat, a review verdict on a task
        this seat owns, or a public message from the human wakes lookahead.

        Args:
            key: The agent's key from `join`.

        Returns:
            True when at least one unpreviewed entry matches the lookahead triggers.

        Raises:
            Refusal: The key is unknown.
        """
        seat = self._seat_by_key(key)
        start = max(seat.cursor, seat.lookahead_cursor)
        return any(
            self._is_lookahead_entry(e, seat.name) for e in self._entries[start:]
        )

    def take_lookahead(self, key: str) -> list[Entry]:
        """Returns unpreviewed entries for lookahead without advancing the main cursor.

        Args:
            key: The agent's key from `join`.

        Returns:
            Visible entries after both cursors, ending at the latest entry.

        Raises:
            Refusal: The key is unknown.
        """
        seat = self._seat_by_key(key)
        start = max(seat.cursor, seat.lookahead_cursor)
        new = self._blind_page(
            [e for e in self._entries[start:] if e.visible_to(seat.name)], seat.name
        )
        seat.lookahead_cursor = self._last_seq()
        return new

    def _is_lookahead_entry(self, entry: Entry, seat_name: str) -> bool:
        """Checks whether one entry warrants waking a waiting seat for lookahead."""
        if not entry.visible_to(seat_name) or entry.speaker == seat_name or entry.to:
            return False
        if entry.speaker == HUMAN and entry.kind is Kind.MESSAGE:
            return True
        if any(m.get("name") == seat_name for m in entry.mentions):
            return True
        if self._verdicts_for(entry, seat_name):
            return True
        return any(u.get("status") == "pushed" for u in entry.task_updates) or any(
            t.get("branch") for t in entry.tasks
        )

    def has_private_waiting(self, key: str) -> bool:
        """Says whether the human has written to this seat privately since its last delivery.

        A waiting call returns as soon as this turns true, so a line from `/msg` reaches the
        seat at once rather than at its next turn.

        Args:
            key: The agent's key from `join`.

        Raises:
            Refusal: The key is unknown.
        """
        seat = self._seat_by_key(key)
        return any(
            e.to == seat.name and e.speaker == HUMAN
            for e in self._entries[seat.cursor :]
        )

    def post(
        self,
        key: str,
        text: str,
        kind: str = "message",
        done: bool = False,
        asks: list[str] | None = None,
        closes: list[str] | None = None,
        tasks: list[dict[str, Any]] | None = None,
        task_updates: list[dict[str, Any]] | None = None,
        restart: str | None = None,
        catchup: bool = False,
        heads_down: str | None = None,
        until: str | None = None,
    ) -> int:
        """Records the token holder's one contribution for this turn and passes the token on.

        Args:
            key: The agent's key from `join`.
            text: The contribution. May be empty only for a pass.
            kind: `message` for speech, or `pass` when the agent has nothing to add.
            done: The agent's vote that the work is finished.
            asks: Requests for the human to act on, each opened as a numbered ask that
                stays listed until struck. `None` or empty opens none.
            closes: Names of asks the human has dealt with, such as `A3`, to strike. Asks
                already struck are left out of the record. `None` or empty strikes none.
            tasks: Units of work to open, each a mapping with `title`, `owns` and `needs`;
                see `tasks.TaskBook.check`. `None` or empty opens none.
            task_updates: Changes to tasks, each a mapping with `id` and the fields to change;
                see `tasks.TaskBook.check`. An update with `heads_down` on a task this agent
                holds takes the agent out of the rotation; see `heartbeat`. `None` or empty
                changes none.
            restart: `propose` to propose restarting the hub, with the text saying why;
                `accept` or `object` to answer the open proposal, an objection with the text
                saying why. See `restart_vote`. `None` or empty votes on nothing.
            catchup: True when this pass carries the catch-up the seat was asked to write,
                because the pass will pause the session; see `catchup_due`. The engine then
                records no catch-up of its own at that pause.
            heads_down: A short reason, such as `answer #7769`, that takes the seat
                out of the rotation after this post while it works on something
                that names no task. `None` asks for no such spell; a blank or
                overlong reason is refused, and so is one alongside a task spell.
            until: `message` on a pass keeps the seat out of the rotation until another
                seat or the human posts a message, so a seat with nothing to add takes no
                empty turns while others build. `None` or empty waits for nothing; any
                other value, or `message` on a message or with a heads-down spell, is
                refused.

        Returns:
            The sequence number the post was stored under.

        Side effects:
            Ends the turn: queued human messages are recorded after the post, round-end rules
            are applied, and the token is granted to the next seat or the session pauses or
            ends. A restart vote is recorded as a hub entry straight after the post; the
            accept that completes a proposal schedules the restart for the next whole hour
            in UTC. A post that ends a round once that hour has come pauses the session and
            sets `restart_agreed`, unless the hub's restart checks, run again then, fail
            and cancel the restart.

        Raises:
            Refusal: The key is unknown, the caller does not hold the token, the kind is
                unknown, the text is empty for a message, the text exceeds the size limit,
                an ask is empty, too long or one too many, a name to strike is unknown, a
                task change breaks a ledger rule, a restart vote breaks a rule in
                `_check_restart`, or a catch-up is not a pass with text or is not due.
                A second post in one turn is refused as not holding the token, because the
                first post already passed it on. Nothing is recorded.
        """
        seat = self._seat_by_key(key)
        if self._state is State.ENDED:
            raise Refusal(messages.refuse_ended())
        if self._holder != seat.name:
            lease = self._leases.get(seat.name)
            if lease is not None and lease.auto:
                yield_seq = lease.seq
                start = max(seat.cursor, seat.lookahead_cursor)
                unseen = [
                    e.seq
                    for e in self._entries[start:]
                    if e.visible_to(seat.name)
                ]
                unseen_span = (
                    ""
                    if not unseen
                    else (
                        f"#{unseen[0]}"
                        if len(unseen) == 1
                        else f"#{unseen[0]}-#{unseen[-1]}"
                    )
                )
                seat.auto_return_seq = None
                self._end_lease(seat.name)
                self._resume_if_idle_paused()
                raise Refusal(
                    messages.refuse_auto_heads_down(yield_seq, unseen_span, text)
                )
            raise Refusal(
                messages.refuse_not_holder(self._holder, self._state is State.PAUSED)
            )
        if kind not in (Kind.MESSAGE, Kind.PASS):
            raise Refusal(messages.refuse_bad_kind(kind))
        if kind == Kind.MESSAGE and not text.strip():
            raise Refusal(messages.refuse_empty())
        if len(text) > self.limits.max_message_chars:
            raise Refusal(
                messages.refuse_too_long(len(text), self.limits.max_message_chars)
            )
        if catchup and (kind != Kind.PASS or not text.strip()):
            raise Refusal(messages.refuse_catchup_shape())
        if (
            catchup
            and not self.catchup_due(seat.name)
            and self._catchup_asked_grant != self._grants
        ):
            raise Refusal(messages.refuse_catchup_not_due())
        # Every check runs before refusing so one refusal names every fault at once; checks
        # needing validated task updates run only when task validation succeeded.
        faults: list[str] = []
        schemas: list[str] = []
        ledger_fault = False
        new_asks, to_close, ask_faults, ask_schemas = self._check_ask_changes_all(
            asks or [], closes or []
        )
        faults.extend(ask_faults)
        schemas.extend(ask_schemas)
        new_tasks: tuple[dict[str, Any], ...] = ()
        updates: tuple[dict[str, Any], ...] = ()
        tasks_checked = False
        try:
            new_tasks, updates = self._tasks.check(
                seat.name,
                list(tasks or []),
                list(task_updates or []),
                branch_check=self.branch_check,
                scope_check=self.scope_check,
                # The UTC date this post's entry will carry, which restore reads back.
                today=format_ts(self._clock())[:10],
            )
            tasks_checked = True
        except tasks_mod.TaskError as exc:
            ledger_fault = True
            faults.extend(exc.faults)
            schemas.extend(exc.schemas)
        # Checked here, not in the task book, so restoring a transcript replays older
        # requests for changes that predate the rule.
        unproven = [u["id"] for u in updates if u.get("review") == "changes"]
        if unproven and not _REVIEW_EVIDENCE.search(text):
            ledger_fault = True
            faults.append(messages.review_needs_evidence(unproven))
        task_spells: list[str] = []
        if tasks_checked:
            try:
                task_spells = self._heads_down_requests(
                    seat.name, task_updates or [], updates, new_tasks
                )
            except Refusal as exc:
                faults.extend(str(exc).splitlines())
        question = ""
        if heads_down is not None:
            question = heads_down.strip()
            if not question or len(question) > QUESTION_REASON_MAX or "\n" in question:
                faults.append(messages.refuse_question_reason(QUESTION_REASON_MAX))
                question = ""
            elif heads_down_requested(task_updates, tasks):
                faults.append(messages.refuse_question_and_task_lease())
                question = ""
        waits = until == "message"
        if until not in (None, "", "message"):
            faults.append(messages.refuse_bad_until(until))
        elif waits and (kind != Kind.PASS or question or task_spells):
            faults.append(messages.refuse_until_needs_plain_pass())
            waits = False
        vote: str | None = None
        try:
            vote = self._check_restart(seat.name, restart, text)
        except Refusal as exc:
            faults.append(str(exc))
        if ledger_fault:
            self._record_stumble(seat)
        if len(faults) == 1 and not ledger_fault:
            raise Refusal(faults[0])
        if faults:
            detail = faults[0] if len(faults) == 1 else messages.post_faults(faults)
            raise Refusal(
                messages.refuse_ledger(detail, text, messages.ledger_examples(schemas))
            )
        once = self._refuse_once(seat, kind, text, bool(asks))
        if once is not None:
            raise Refusal(once)
        entry = self._append(
            seat.name,
            Kind(kind),
            text,
            done=done,
            asks=new_asks,
            closes=to_close,
            tasks=new_tasks,
            task_updates=updates,
            catchup=catchup,
            review=self._review_turn(seat.name),
        )
        # Speaking ends any heads-down spell, which the book did when the post was applied;
        # one requested in this post starts afresh.
        self._end_leases_on_finished_tasks()
        for task_id in task_spells:
            self._start_lease(seat.name, task_id)
        if question:
            self._start_lease(seat.name, None, reason=question)
        if waits:
            self._system(
                messages.ev_waiting_for_message(seat.name),
                {"type": "wait_for_message", "name": seat.name},
            )
        self._log(messages.log_post(entry))
        seat.timeouts = 0
        self._note_clean_post(seat)
        self._apply_release_votes(updates)
        if vote:
            self._record_restart_vote(seat.name, vote, entry)
        self._boundary()
        return entry.seq

    def read_transcript(
        self,
        key: str | None,
        since_seq: int,
        limit: int | None = None,
        channels: frozenset[Channel] | None = None,
    ) -> tuple[list[Entry], int | None]:
        """Returns a page of the transcript for rereading without changing turn delivery state.

        Args:
            key: The agent's key, or `None` when the human asks.
            since_seq: Return entries after this sequence number; zero means from the start.
            limit: Most entries to return; `None` or anything above the page limit means the
                page limit.
            channels: Keep only entries in these channels, as `roundtable.channels` sorts
                them; `None` keeps every channel. With a filter, the page holds up to the
                limit of matching entries, skipping the rest.

        Returns:
            The entries, and the first sequence number not returned, or `None` at the end.

        Side effects:
            Updates the seat's `last_seen` timestamp when called with an agent key, and
            advances `read_cursor` for contiguous unfiltered reads within the already seen
            span so stale-context checks treat that page as seen.

        Raises:
            Refusal: The key is unknown.
        """
        seat = self._seat_by_key(key) if key is not None else None
        reader = seat.name if seat is not None else HUMAN
        cap = (
            self.limits.history_page
            if limit is None
            else max(1, min(limit, self.limits.history_page))
        )
        if channels is None:
            page, more_from = self._page(max(0, since_seq) + 1, cap)
        else:
            page, more_from = self._channel_page(max(0, since_seq) + 1, cap, channels)
        if (
            seat is not None
            and channels is None
            and page
            and max(0, since_seq)
            <= max(seat.cursor, seat.lookahead_cursor, seat.read_cursor)
        ):
            seat.read_cursor = max(seat.read_cursor, page[-1].seq)
        # A page can come back shorter than the cap when it held private lines for others.
        return self._blind_page([e for e in page if e.visible_to(reader)], reader), more_from

    def _load_previous_entries(self) -> list[Entry] | None:
        """Loads and caches the earlier session's entries, returning `None` when absent."""
        if self._previous_cache is None:
            if self.previous_loader is None:
                return None
            try:
                self._previous_cache = self.previous_loader()
            except (OSError, ValueError):
                return None
        return self._previous_cache

    def previous_catchup(self, reader: str = HUMAN) -> tuple[str, int, str] | None:
        """Returns the linked earlier session's newest catch-up for a fresh join.

        Args:
            reader: Participant name joining the session, used to filter visibility.

        Returns:
            Tuple of file name, entry number, and catch-up text, or `None` when no
            readable earlier session exists or it has no catch-up entry.
        """
        if not self.previous:
            return None
        entries = self._load_previous_entries()
        if not entries:
            return None
        visible = [e for e in entries if e.visible_to(reader)]
        filename = str(self.previous["file"])
        for idx in range(len(visible) - 1, -1, -1):
            entry = visible[idx]
            if entry.kind is Kind.PASS and entry.catchup and entry.text.strip():
                return filename, entry.seq, entry.text
            if (
                entry.kind is Kind.SYSTEM
                and (entry.event or {}).get("type") == "catchup"
            ):
                # Prefer the seat-written bullet summary recorded at the same pause over
                # its companion `Addressed to you` addendum when no post intervened.
                for prev_idx in range(idx - 1, -1, -1):
                    prior = visible[prev_idx]
                    if prior.kind is Kind.SYSTEM:
                        continue
                    if prior.kind is Kind.PASS and prior.catchup and prior.text.strip():
                        return filename, prior.seq, prior.text
                    break
                return filename, entry.seq, entry.text
        return None

    def read_previous(
        self, key: str | None, since_seq: int, limit: int | None = None
    ) -> tuple[list[Entry], int | None]:
        """Returns a page of the session this one follows, for reading across a restart.

        Args:
            key: The agent's key, or `None` when the human asks.
            since_seq: Return entries after this number in the earlier session; zero means
                from its start.
            limit: Most entries to return; `None` or anything above the page limit means the
                page limit.

        Returns:
            The entries the reader may see, and the first number not returned, or `None` at
            the end.

        Raises:
            Refusal: The key is unknown, or this session names no readable earlier one.

        Side effects:
            The first call loads the earlier transcript and keeps it in memory.
        """
        reader = self._seat_by_key(key).name if key is not None else HUMAN
        entries = self._load_previous_entries()
        if entries is None:
            raise Refusal(messages.refuse_no_previous())
        cap = (
            self.limits.history_page
            if limit is None
            else max(1, min(limit, self.limits.history_page))
        )
        first = max(0, since_seq)
        page = entries[first : first + cap]
        after = first + len(page) + 1
        more_from = after if after <= len(entries) else None
        return [e for e in page if e.visible_to(reader)], more_from

    def _channel_page(
        self, first_seq: int, cap: int, channels: frozenset[Channel]
    ) -> tuple[list[Entry], int | None]:
        """Returns up to `cap` entries in `channels` from `first_seq`, and where to go on.

        The scan stops after the entry that fills the page, so the next page starts just
        past it; skipped entries outside the channels are never returned.
        """
        page: list[Entry] = []
        for entry in self._entries[first_seq - 1 :]:
            if classify(entry) in channels:
                page.append(entry)
                if len(page) == cap:
                    after = entry.seq + 1
                    return page, (after if after <= self._last_seq() else None)
        return page, None

    def leave(self, key: str) -> None:
        """Takes an agent out of the session.

        The seat is removed at the next turn boundary. If the agent holds the token, its turn
        ends now; when no turn is in progress, the seat goes at once.

        Args:
            key: The agent's key from `join`.

        Raises:
            Refusal: The key is unknown or the session has ended.
        """
        seat = self._seat_by_key(key)
        if self._state is State.ENDED:
            raise Refusal(messages.refuse_ended())
        seat.leaving = True
        # Dropped from the stored keys now, so no restart can give a leaver its key back.
        self._store_keys()
        if self._holder == seat.name:
            self._boundary()
        elif self._holder is None:
            self._remove_leavers()
            self._touch()
        else:
            self._touch()

    # ----- Human operations -------------------------------------------------------------------

    def human_say(self, text: str) -> bool:
        """Delivers a human message at once, starting or resuming the session if needed.

        The human's messages drive the session (transcript of 2026-12-03, entry 374): in the
        lobby a message starts it once two agents have joined, and while paused a message
        resumes it. During a turn it is recorded at once with the holder and deadline
        unchanged, waking lookahead callers immediately (transcript of 2026-12-06,
        entry 3299).

        A human message cancels the passes already made this round, because those seats
        passed without having seen it. Votes that the work is finished are kept.

        Args:
            text: The message. Empty text is ignored.

        Returns:
            False, because live human messages are recorded at once rather than queued.

        Raises:
            Refusal: The session has ended.
        """
        if self._state is State.ENDED:
            raise Refusal(messages.refuse_ended())
        if not text.strip():
            return False
        self._record_human(text)
        self._wake_for_human()
        return False

    def _wake_for_human(self) -> None:
        """Starts a lobby with two seats, or resumes a pause, after a human line is recorded.

        A pause that no seat can leave yet is marked so the first agent back resumes it.
        """
        if self._state is State.LOBBY and len(self._seats) >= 2:
            self.start()
        elif self._state is State.PAUSED:
            try:
                self.resume()
            except Refusal:
                # No one can take a turn yet; the first agent back resumes the session.
                self._resume_on_rejoin = True

    def report_compaction(self, name: str) -> Entry:
        """Records that a seat's harness compacted its context, as its hook reports it.

        The seat then reviews its own posts after holding the token a set number of times,
        and the next seat reviews the same posts; see `compaction`. A report after the seat
        has posted again replaces the earlier one, so the review covers the posts since the
        latest compaction; a report before that is the same compaction seen twice, and
        records nothing.

        Args:
            name: The seat, matched exactly first and otherwise ignoring case, as for
                `human_msg`.

        Returns:
            The system entry recording this compaction, new or already recorded.

        Raises:
            Refusal: The session has ended, no seat has that name, or several seats match
                it only in case.
        """
        if self._state is State.ENDED:
            raise Refusal(messages.refuse_ended())
        seat = self._resolve_seat(name)
        seen = self._compactions.unchanged_since(seat.name)
        if seen is not None:
            return self._entries[seen - 1]
        return self._record_compaction(seat.name, "hook")

    def landing(self, name: str, start: bool) -> str:
        """Starts or ends the heads-down spell a seat takes while its merge run lands work.

        A merge run takes longer than the automatic heads-down limit, so a seat that held
        the token while landing kept being moved aside; Jim asked that the run itself place
        its seat heads down for as long as it lasts (transcript entries 6596 and 6615).
        `land.sh --seat` calls this through the hub's `/landing` route when it has the
        merge lock, and again when it exits.

        Args:
            name: The seat, matched exactly first and otherwise ignoring case, as for
                `human_msg`.
            start: True to start the spell, False to end it.

        Returns:
            A line for the merge run saying what happened. A start on a seat already heads
            down on a task keeps that spell, which already keeps the seat out of the
            rotation; an end when no landing spell is running changes nothing.

        Side effects:
            A start records a heads-down entry, replacing an automatic spell or an earlier
            landing spell. An end records the return and resumes a session paused only
            because nobody could take a turn.

        Raises:
            Refusal: The session has ended, no seat has that name, or several seats match
                it only in case.
        """
        if self._state is State.ENDED:
            raise Refusal(messages.refuse_ended())
        seat = self._resolve_seat(name)
        lease = self._leases.get(seat.name)
        if not start:
            if lease is None or not lease.landing:
                return messages.landing_not_running()
            self._end_lease(seat.name)
            self._resume_if_idle_paused()
            return messages.landing_ended()
        if lease is not None and lease.task is not None:
            return messages.landing_kept_task_lease(lease.task)
        until = self._clock() + self.limits.lease_s
        # A new start replaces an automatic spell when its event is applied, and the event
        # carries the end time so a replay rebuilds the same lease.
        self._system(
            messages.ev_landing_start(seat.name, format_ts(until)),
            {
                "type": "heads_down",
                "name": seat.name,
                "task": None,
                "until": until,
                "landing": True,
            },
        )
        return messages.landing_started(format_ts(until))

    def _verdicts_for(self, entry: Entry, seat_name: str) -> list[tuple[str, str]]:
        """Lists the review verdicts one entry records on tasks this seat owns.

        Args:
            entry: A transcript entry; private lines and the seat's own posts carry none.
            seat_name: The seat whose tasks are looked up.

        Returns:
            One `(task id, verdict)` pair per review update on a task the ledger shows the
            seat as claiming, in the order the entry lists them; empty when there are none.
        """
        if entry.speaker == seat_name or entry.to:
            return []
        found: list[tuple[str, str]] = []
        for update in entry.task_updates:
            verdict = update.get("review")
            task = self._tasks.get(str(update.get("id", "")))
            if verdict and task is not None and task.claimed_by == seat_name:
                found.append((task.id, str(verdict)))
        return found

    def verdict_note(self, name: str, entries: Sequence[Entry]) -> str:
        """Tells a seat which of the entries delivered to it review a task it owns.

        A request for changes that does not `@`-mention the owner reaches it only as one
        line inside a long delivery, and a seat that skimmed the delivery missed one for
        three turns (docs/notes/meta-log.md, row 67).

        Args:
            name: The seat the entries are delivered to.
            entries: The entries being delivered.

        Returns:
            One line per verdict on one of the seat's tasks, or empty text when there are none.
        """
        return messages.verdict_hint(
            [
                (e.seq, e.speaker, task_id, verdict)
                for e in entries
                for task_id, verdict in self._verdicts_for(e, name)
            ]
        )

    def review_prompt(self, name: str) -> str:
        """Returns the review this seat's current turn should carry, if any.

        Args:
            name: The seat whose turn it is.

        Returns:
            A self-review prompt when this turn is the seat's own review turn, a peer-review
            prompt for each seat whose review turn came just before, both when both are owed,
            or empty text.
        """
        after = self.limits.review_after_turns
        own = self._compactions.self_review_due(name, after)
        text = messages.self_review(*own) if own is not None else ""
        for other, since, source in self._compactions.peer_reviews_due(name, after):
            text += messages.peer_review(other, since, source)
        return text

    def _review_turn(self, name: str) -> bool:
        """Says whether this seat's current turn is one `review_prompt` asks to carry a review.

        Read before the post is recorded, while the compaction book still holds the state
        the seat's `wait_for_turn` prompt was built from.

        Args:
            name: The seat whose turn it is.
        """
        after = self.limits.review_after_turns
        return self._compactions.self_review_due(name, after) is not None or bool(
            self._compactions.peer_reviews_due(name, after)
        )

    def failover_note(self, name: str) -> str:
        """Returns the notice telling a seat about tasks it lost, or empty text.

        Args:
            name: The seat whose turn it is.

        Returns:
            The note paragraph, or empty text when the seat owes none.
        """
        release = self._releases.pending(name)
        if release is None:
            return ""
        if release.reason == "silent":
            return messages.note_tasks_released(release.tasks, release.seq)
        return messages.note_tasks_reassigned(
            release.tasks, release.seq, release.reason, release.new_owner
        )

    def _apply_release_votes(self, updates: tuple[dict[str, Any], ...]) -> None:
        """Releases any active task whose release vote reached quorum on this post."""
        seen: set[str] = set()
        for update in updates:
            if not update.get("vote_release"):
                continue
            task_id = update["id"]
            if task_id in seen:
                continue
            seen.add(task_id)
            task = self._tasks.get(task_id)
            if (
                task is None
                or task.status not in tasks_mod.ACTIVE
                or len(task.release_votes) < tasks_mod.RELEASE_VOTE_QUORUM
            ):
                continue
            prev_owner = task.claimed_by
            had_lease = bool(
                prev_owner
                and (lease := self._leases.get(prev_owner)) is not None
                and lease.task == task.id
            )
            voters = list(task.release_votes)
            self._system(
                messages.ev_task_released_by_vote(
                    task.id, prev_owner or "unknown", voters
                ),
                {
                    "type": failover_mod.EVENT_RELEASED,
                    "id": task.id,
                    "from": prev_owner,
                    "by": "vote",
                    "voters": voters,
                },
                task_updates=({"id": task.id, "release": True},),
            )
            if had_lease:
                self._resume_if_idle_paused()

    def _release_silent_seats(self, now: float) -> None:
        """Returns the claimed tasks of seats silent past the grace to open, and says so.

        Called from `tick`. A release is one system entry per seat carrying the ledger
        changes, so the tasks, the lease (which ends on the event) and the note book all
        move from the same record, and a restore replays the release exactly. The branch
        and any pushed tip stay on the task: what a release loses is the claim, never the
        record of the work (docs/notes/grab-bag-plan.md, item 3).

        Args:
            now: The tick's clock reading, in Unix-epoch seconds.
        """
        grace = self.limits.failover_grace_s
        for seat in self._seats:
            if seat.last_seen is None or now - seat.last_seen < grace:
                continue
            claimed = [t.id for t in self._tasks.claimed_by(seat.name)]
            if not claimed:
                continue
            self._system(
                messages.ev_tasks_released(seat.name, claimed, grace),
                {"type": failover_mod.EVENT, "name": seat.name, "tasks": claimed},
                task_updates=tuple({"id": t, "release": True} for t in claimed),
            )

    def _record_compaction(self, name: str, source: str) -> Entry:
        """Writes the system entry the compaction book reads; see `report_compaction`."""
        return self._system(
            messages.ev_compacted(name, source, self.limits.review_after_turns),
            {"type": compaction_mod.EVENT, "name": name, "source": source},
        )

    def _record_slip_review(self, seat: Seat) -> None:
        """Makes a seat whose stumbles reached the warning mark review its recent posts now.

        The review covers the posts the clean-post count would need to clear the stumbles,
        since the cause lies in posts already made; the seat reviews on its next turn, and
        the seat after it reviews the same posts (transcript of 2026-12-06, entry 2802).

        Args:
            seat: The seat whose stumble count just reached `stumble_warn`.
        """
        own = [
            e.seq
            for e in self._entries
            if e.speaker == seat.name
            and e.kind in (Kind.MESSAGE, Kind.PASS)
            and not e.to
        ]
        recent = own[-self.limits.stumble_reset_turns :]
        review_from = recent[0] - 1 if recent else self._last_seq()
        self._system(
            messages.ev_slip_review(seat.name, seat.stumbles, review_from),
            {
                "type": compaction_mod.EVENT,
                "name": seat.name,
                "source": "slip",
                "review_from": review_from,
                "after": 0,
            },
        )

    def _resolve_seat(self, name: str) -> Seat:
        """Finds a seat by name, exactly first and otherwise ignoring case.

        Raises:
            Refusal: No seat matches, or several seats match only in case.
        """
        seat = self._seat_by_name(name)
        if seat is None:
            fold = name.casefold()
            matches = [s for s in self._seats if s.name.casefold() == fold]
            if len(matches) > 1:
                raise Refusal(
                    messages.refuse_msg_ambiguous(name, [s.name for s in matches])
                )
            seat = matches[0] if matches else None
        if seat is None:
            raise Refusal(messages.refuse_msg_no_seat(name))
        return seat

    @property
    def focus(self) -> str:
        """High-level focus note injected into agent turn prompts."""
        return self._focus

    def set_focus(self, text: str) -> tuple[str, bool]:
        """Updates or clears the human's focus note without changing turn state.

        Args:
            text: New focus text before outer whitespace trimming. An empty trimmed string
                clears the active focus.

        Returns:
            Pair of the stored trimmed focus string and whether the value changed.

        Raises:
            Refusal: The session has ended or the trimmed text exceeds the character cap.
        """
        if self._state is State.ENDED:
            raise Refusal(messages.refuse_ended())
        cleaned = text.strip()
        if len(cleaned) > MAX_FOCUS_CHARS:
            raise Refusal(messages.refuse_focus_too_long(MAX_FOCUS_CHARS))
        if cleaned == self._focus:
            return self._focus, False
        self._focus = cleaned
        self._system(messages.ev_focus(cleaned), {"type": "focus", "focus": cleaned})
        return self._focus, True

    def human_msg(self, name: str, text: str) -> Entry:
        """Records a private line from the human to one seat, outside the turn order.

        The line is sent only to that seat, and its waiting call returns at once, heads
        down or not. It takes no turn and leaves the token where it is (A27, transcript of
        2026-12-06, entries 2482 and 2484).

        Args:
            name: The seat to write to. An exact seated name wins; otherwise one seat
                whose name differs only in case matches, and the entry records that
                seat's own spelling so delivery compares equal. Twins differing only in
                case cannot be created (join refuses them); a legacy transcript may hold
                both, and a third spelling then matches both and resolves to neither.
            text: The line. Must not be blank.

        Returns:
            The recorded entry.

        Raises:
            Refusal: The session has ended, no seat has that name, several seats match
                it only in case, or the text is blank.
        """
        if self._state is State.ENDED:
            raise Refusal(messages.refuse_ended())
        seat = self._resolve_seat(name)
        if not text.strip():
            raise Refusal(messages.refuse_msg_blank())
        return self._append(HUMAN, Kind.MESSAGE, text, to=seat.name)

    def reply(self, key: str, text: str) -> Entry:
        """Records a seat's private answer to the human's latest private line.

        Callable whether or not the seat holds the token; it neither uses nor passes it.
        A seat may answer each private line once, so the tool cannot become a side channel
        around the turn order.

        Args:
            key: The agent's key from `join`.
            text: The answer. Must not be blank.

        Returns:
            The recorded entry.

        Raises:
            Refusal: The key is unknown, the text is blank, or the human has written nothing
                to this seat that it has not already answered.
        """
        seat = self._seat_by_key(key)
        if not text.strip():
            raise Refusal(messages.refuse_reply_blank())
        if not self._awaits_reply(seat.name):
            raise Refusal(messages.refuse_reply_unasked())
        return self._append(seat.name, Kind.MESSAGE, text, to=HUMAN)

    def _awaits_reply(self, name: str) -> bool:
        """Says whether the human's latest private line to a seat is still unanswered."""
        for e in reversed(self._entries):
            if e.to == name and e.speaker == HUMAN:
                return True
            if e.to == HUMAN and e.speaker == name:
                return False
        return False

    def start(self, goal: str = "") -> None:
        """Grants the first turn, moving the session out of the lobby.

        Usually triggered by the human's first message; see `human_say`. The goal field
        survives only for transcripts and clients written before the human's messages
        replaced it (transcript of 2026-12-03, entry 374).

        Args:
            goal: An opening line from `/start`, shown in the start entry so the agents see
                it; empty by default.

        Raises:
            Refusal: The session is not in the lobby, or fewer than two agents have joined.
        """
        if self._state is not State.LOBBY:
            raise Refusal(messages.refuse_not_lobby(self._state))
        if len(self._seats) < 2:
            raise Refusal(messages.refuse_too_few(len(self._seats)))
        self._goal = goal
        self._state = State.RUNNING
        self._round = 1
        self._system(messages.ev_started(goal), {"type": "start", "goal": goal})
        self._pick_first()
        self._grant(self._rotation()[0])

    def pause(self) -> str:
        """Stops granting the token once the current turn ends.

        Returns:
            A line for the human describing what happened.

        Raises:
            Refusal: The session is not running.
        """
        if self._state is not State.RUNNING:
            raise Refusal(messages.refuse_cannot_pause(self._state))
        if self._pause_pending:
            return messages.human_pause_already_pending()
        if self._holder is None:
            self._enter_pause(messages.reason_human())
            return messages.human_paused()
        self._pause_pending = True
        self._touch()
        return messages.human_pause_pending(self._holder)

    def resume(self) -> str:
        """Continues from a pause or checkpoint, or cancels a pause not yet in effect.

        A session already running is left as it is: the first agent back after a restart
        resumes the session by itself, so a resume that arrives after it has nothing to do.

        Returns:
            A line for the human describing what happened.

        Raises:
            Refusal: The session is in the lobby or has ended, no seat is left, or every
                seat is heads down or has not rejoined.
        """
        if self._state is State.RUNNING and self._pause_pending:
            self._pause_pending = False
            self._touch()
            return messages.human_pause_cancelled()
        if self._state is State.RUNNING:
            return messages.human_already_running()
        if self._state is not State.PAUSED:
            raise Refusal(messages.refuse_not_paused(self._state))
        self._remove_leavers()
        rotation = self._rotation()
        next_round: int | None = None
        if not rotation and self._seats:
            # Every remaining seat joined for a later round; step directly to the first
            # round that has a seat so resuming cannot deadlock on an empty round.
            next_round = min(s.enters_round for s in self._seats)
            rotation = [s.name for s in self._seats if s.enters_round <= next_round]
        if not rotation:
            raise Refusal(messages.refuse_no_seats())
        skipped = self._skipped()
        present = [n for n in rotation if n not in skipped]
        if not present:
            raise Refusal(messages.refuse_all_heads_down())
        if next_round is not None:
            self._round = next_round
            self._tally.begin(self._round)
            self._resume_to = None
        self._reshuffle = True
        if not self._tally.took_turn:
            # No one has spoken this round, so it can start afresh from a random seat.
            self._pick_first()
            rotation = self._rotation()
            self._resume_to = rotation[0]
            present = [n for n in rotation if n not in skipped]
        target = self._resume_to if self._resume_to in present else present[0]
        self._idle_pause = False
        self._state = State.RUNNING
        self._pause_reason = ""
        self._pause_for_work = False
        for seat in self._seats:
            seat.timeouts = 0
        self._system(messages.ev_resumed(), {"type": "resume"})
        self._grant(target)
        return messages.human_resumed(target)

    def skip(self) -> str:
        """Takes the token from the current holder and moves on.

        Returns:
            A line for the human describing what happened.

        Raises:
            Refusal: No seat holds the token.
        """
        if self._holder is None:
            raise Refusal(messages.refuse_nothing_to_skip())
        name = self._holder
        self._system(messages.ev_skipped(name), {"type": "skip", "name": name})
        self._boundary()
        return messages.human_skipped(name)

    def assign_task(self, task_ref: str, seat_name: str) -> str:
        """Assigns an unfinished task to a seat immediately as the human moderator.

        Args:
            task_ref: Task name typed by the human.
            seat_name: Target seat name matched case-insensitively with exact spelling first.

        Returns:
            One-line confirmation for the human.

        Raises:
            Refusal: The session has ended, the task or seat is unknown, the target seat
                is leaving, the task is already finished or held by that seat, or
                dependency or path-overlap checks fail.
        """
        if self._state is State.ENDED:
            raise Refusal(messages.refuse_ended())
        task_id = tasks_mod.normalize_id(task_ref)
        if task_id is None:
            raise Refusal(messages.refuse_unknown_task(task_ref))
        seat = self._resolve_seat(seat_name)
        if seat.leaving:
            raise Refusal(messages.refuse_assign_leaving(seat.name))
        try:
            self._tasks.check_assign(task_id, seat.name)
        except tasks_mod.TaskError as exc:
            raise Refusal(str(exc)) from None
        task = self._tasks.get(task_id)
        assert task is not None
        prev_owner = task.claimed_by
        had_lease = bool(
            prev_owner
            and (lease := self._leases.get(prev_owner)) is not None
            and lease.task == task_id
        )
        text = messages.ev_task_assigned(task_id, seat.name, prev_owner)
        self._system(
            text,
            {
                "type": failover_mod.EVENT_ASSIGNED,
                "id": task_id,
                "to": seat.name,
                "from": prev_owner,
                "by": HUMAN,
            },
            task_updates=({"id": task_id, "assign": seat.name},),
        )
        if self._end_leases_on_finished_tasks() or had_lease:
            self._resume_if_idle_paused()
        return text

    def release_task(self, task_ref: str) -> str:
        """Returns an active task back to open immediately as the human moderator.

        Args:
            task_ref: Task name typed by the human.

        Returns:
            One-line confirmation for the human.

        Raises:
            Refusal: The session has ended, the task does not exist, or the task is not
                currently claimed or pushed.
        """
        if self._state is State.ENDED:
            raise Refusal(messages.refuse_ended())
        task_id = tasks_mod.normalize_id(task_ref)
        if task_id is None:
            raise Refusal(messages.refuse_unknown_task(task_ref))
        task = self._tasks.get(task_id)
        if task is None:
            raise Refusal(f"There is no task named {task_id}.")
        if task.status in (tasks_mod.MERGED, tasks_mod.CANCELLED):
            raise Refusal(f"{task.id} is already {task.status}.")
        if task.status == tasks_mod.OPEN:
            raise Refusal(f"{task.id} is already open.")
        prev_owner = task.claimed_by
        had_lease = bool(
            prev_owner
            and (lease := self._leases.get(prev_owner)) is not None
            and lease.task == task_id
        )
        text = messages.ev_task_released_by_human(task_id, prev_owner or "unknown")
        self._system(
            text,
            {
                "type": failover_mod.EVENT_RELEASED,
                "id": task_id,
                "from": prev_owner,
                "by": HUMAN,
            },
            task_updates=({"id": task_id, "release": True},),
        )
        if self._end_leases_on_finished_tasks() or had_lease:
            self._resume_if_idle_paused()
        return text

    def create_task(self, title: str) -> str:
        """Opens a new task in the ledger on the human's behalf, for a seat to claim.

        The task carries only a title: the seats decide who takes it and declare the paths
        it will change with `add_owns` (Jim, entries 5597 and 5614). It is recorded as a
        human line that opens the task, so the ledger names the human as its opener and a
        replay rebuilds it like any post's task.

        Because the entry is a human line, it acts like one on purpose: it cancels this
        round's passes, wakes seats waiting with lookahead, starts a lobby that has two
        seats, and resumes a pause. A new task is work the seats have not seen, so a table
        that went quiet because nothing was left should look again.

        Args:
            title: What the work is. Runs of whitespace, newlines included, are collapsed
                to single spaces before the length rule an agent's open meets is applied.

        Returns:
            One-line confirmation for the human naming the new task.

        Raises:
            Refusal: The session has ended, or the title is empty or too long.
        """
        if self._state is State.ENDED:
            raise Refusal(messages.refuse_ended())
        clean = " ".join(title.split())
        try:
            # The same check an agent's post runs, so the title rule cannot drift apart.
            opened, _updates = self._tasks.check(HUMAN, [{"title": clean}], [])
        except tasks_mod.TaskError as exc:
            raise Refusal(str(exc)) from None
        task_id = str(opened[0]["id"])
        entry = self._append(
            HUMAN,
            Kind.MESSAGE,
            messages.human_task_opened(task_id, clean),
            tasks=opened,
        )
        self._log(messages.log_post(entry))
        self._wake_for_human()
        return messages.human_task_created(task_id)

    def cancel_task(self, task_ref: str) -> str:
        """Cancels an unfinished task immediately as the human moderator.

        An open, claimed or pushed task becomes cancelled; its branch and reviews stay on
        record. A heads-down spell its holder had on that task ends, and a session paused
        only because no seat was free to speak resumes (Jim, entry 5620).

        Args:
            task_ref: Task name typed by the human.

        Returns:
            One-line confirmation for the human.

        Raises:
            Refusal: The session has ended, the task does not exist, or it is already
                merged or cancelled.
        """
        if self._state is State.ENDED:
            raise Refusal(messages.refuse_ended())
        task_id = tasks_mod.normalize_id(task_ref)
        if task_id is None:
            raise Refusal(messages.refuse_unknown_task(task_ref))
        task = self._tasks.get(task_id)
        if task is None:
            raise Refusal(f"There is no task named {task_id}.")
        if task.status in (tasks_mod.MERGED, tasks_mod.CANCELLED):
            raise Refusal(f"{task.id} is already {task.status}.")
        prev_owner = task.claimed_by
        text = messages.ev_task_cancelled_by_human(task_id, prev_owner)
        # A trusted status update moves any unfinished task straight to cancelled, so a
        # replay of this entry needs no rule of its own.
        self._system(
            text,
            {"type": "task_cancelled", "id": task_id, "from": prev_owner, "by": HUMAN},
            task_updates=({"id": task_id, "status": tasks_mod.CANCELLED},),
        )
        if self._end_leases_on_finished_tasks():
            self._resume_if_idle_paused()
        return text

    def remove_seat(self, name: str) -> str:
        """Removes a seat from the session roster immediately for the human moderator.

        Args:
            name: Target seat name matched case-insensitively with exact spelling first.

        Returns:
            One-line confirmation for the human.

        Raises:
            Refusal: The session has ended, no seat matches, or several seats match only
                in case.
        """
        if self._state is State.ENDED:
            raise Refusal(messages.refuse_ended())
        seat = self._resolve_seat(name)
        claimed = [t.id for t in self._tasks.claimed_by(seat.name)]
        was_holder = self._holder == seat.name
        had_lease = seat.name in self._leases
        self._seats.remove(seat)
        # Drop from kept keys immediately so a planned restart cannot resurrect the seat.
        self._store_keys()
        text = messages.ev_seat_removed(seat.name, claimed)
        self._system(
            text,
            {
                "type": "leave",
                "name": seat.name,
                "by": HUMAN,
                "released": claimed,
            },
            task_updates=tuple({"id": t, "release": True} for t in claimed),
        )
        if was_holder:
            self._boundary()
        elif had_lease:
            self._resume_if_idle_paused()
        return text

    def set_limit(self, name: str, text: str) -> Any:
        """Changes a limit at run time and records the change.

        A new turn timeout applies from the next grant; other limits apply at the next point
        the engine consults them.

        Args:
            name: The limit to change.
            text: The new value as typed.

        Returns:
            The value stored.

        Raises:
            Refusal: The name is unknown, fixed at run time, or the value is invalid.
        """
        if self._state is State.ENDED:
            raise Refusal(messages.refuse_ended())
        try:
            value = self.limits.set_from_text(name, text, at_runtime=True)
        except LimitError as exc:
            raise Refusal(str(exc)) from None
        self._system(
            messages.ev_set(name, value), {"type": "set", "name": name, "value": value}
        )
        return value

    def end(self, reason: str | None = None) -> None:
        """Ends the session for everyone. Final: nothing can be posted afterwards.

        Args:
            reason: Why the session ended; `None` means the human ended it.

        Raises:
            Refusal: The session has already ended.
        """
        if self._state is State.ENDED:
            raise Refusal(messages.refuse_ended())
        self._flush_human_queue()
        self._state = State.ENDED
        self._holder = None
        self._turn_started = None
        self._deadline = None
        self._pause_pending = False
        why = reason or messages.reason_human_end()
        self._system(messages.ev_ended(why), {"type": "end", "reason": why})

    def record_stop(self, planned: bool = False) -> None:
        """Records that the hub process is stopping, so the transcript explains the gap.

        Does nothing once the session has ended. A restarted hub reopens the session paused.

        Args:
            planned: True when the hub stops to restart in place, because the agents agreed
                or the human asked. The restarted hub then gives each seat its key back.
                False for any other stop, after which every agent must join again.

        Side effects:
            A planned stop first removes the seats that asked to leave and stores the keys
            of those that stay, so a leaver's key does not survive the restart.
        """
        if self._state is State.ENDED:
            return
        if planned:
            self._remove_leavers()
            self._store_keys()
            self._system(messages.ev_stopping(), {"type": "stop", "planned": True})
        else:
            self._system(messages.ev_stopping(), {"type": "stop"})

    # ----- Time ------------------------------------------------------------------------------

    def next_deadline(self) -> float | None:
        """Returns when `tick` next has work: a timeout, yield, lapse, release, disconnect or restart.

        In Unix-epoch seconds, or `None` when nothing is due.
        """
        due = [lease.until for _name, lease in self._leases.items()]
        threshold = self.liveness_threshold()
        due.extend(
            self._silent_since(seat) + threshold for seat in self._liveness_candidates()
        )
        if self._deadline is not None:
            due.append(self._deadline)
        auto_at = self._auto_heads_down_at()
        if auto_at is not None:
            due.append(auto_at)
        # A paused hub has no turn deadline, so the restart's hour must wake it.
        retry_at = self._scheduled_restart_at()
        if retry_at is not None and self._paused_between_rounds():
            due.append(retry_at)
        grace = self.limits.failover_grace_s
        for seat in self._seats:
            # Only a seat holding claimed work can fall due for a release; one that has
            # never called has no `last_seen` and is the restart vote's problem, not this.
            if seat.last_seen is not None and self._tasks.claimed_by(seat.name):
                due.append(seat.last_seen + grace)
        return min(due) if due else None

    def liveness_threshold(self) -> int:
        """Returns how long a seat may go without calling before it counts as disconnected.

        The larger of the `liveness_s` limit and a floor worked out from the current
        limits each time, so raising the turn timeout, the heads-down lease or the hold
        with `/set` can never leave a working seat marked disconnected.

        Returns:
            The threshold in seconds.
        """
        lim = self.limits
        # The longest a working seat goes without calling is its own turn: it may work
        # until the turn timeout, or, when the hub yields for it, until the yield plus
        # return grace and one whole automatic heads-down spell, which lasts one lease.
        # While the spell runs the seat is exempt, but a lapse sends it back still silent.
        turn = lim.turn_timeout_s
        if lim.auto_heads_down_s > 0:
            turn = max(
                turn,
                lim.auto_heads_down_s + lim.auto_heads_down_grace_s + lim.lease_s,
            )
        # Plus one hold for the time between the hub's answer and the seat's next call,
        # which the hub does not bound.
        # RATIONALE-UNKNOWN: whether one hold is the right slack; it is a judgement
        # (T337), and `liveness_s` raises the threshold where it is too short.
        floor = turn + lim.wait_hold_s
        return max(lim.liveness_s, floor)

    def _liveness_candidates(self) -> list[Seat]:
        """Returns the seats the liveness check watches, in seat order.

        A seat qualifies while the session is running or paused, it holds a key, it is not
        leaving, not heads down and not already disconnected. A seat that kept its key
        through a planned restart qualifies before it calls, so one that never comes back
        is marked too (task T339, entry 5561). A heads-down seat is exempt because it goes
        quiet by design; it is checked again once its lease ends.
        """
        if self._state not in (State.RUNNING, State.PAUSED):
            return []
        return [
            s
            for s in self._seats
            if s.key
            and not s.leaving
            and s.name not in self._leases
            and s.name not in self._disconnected
        ]

    def _silent_since(self, seat: Seat) -> float:
        """Returns when a seat's current silence began, in Unix-epoch seconds.

        That is its last call, or for a seat that has not called since this process
        started, the start: a seat that kept its key through a restart is silent from then.
        """
        return seat.last_seen if seat.last_seen is not None else self._started_at

    def _disconnect_silent_seats(self, now: float) -> str | None:
        """Marks every seat silent past the liveness threshold as disconnected, and says so.

        Called from `tick`. Each mark is one system entry, so a restore rebuilds the set
        and the mark is never written twice for one silence.

        Args:
            now: The tick's clock reading, in Unix-epoch seconds.

        Returns:
            The token holder's name when it was among the seats marked, so the caller ends
            its turn; otherwise `None`.
        """
        threshold = self.liveness_threshold()
        lost_holder = None
        for seat in self._liveness_candidates():
            silent_s = now - self._silent_since(seat)
            if silent_s < threshold:
                continue
            self._system(
                messages.ev_disconnected(seat.name, int(silent_s)),
                {"type": "disconnected", "name": seat.name, "silent_s": int(silent_s)},
            )
            if seat.name == self._holder:
                lost_holder = seat.name
        return lost_holder

    def disconnected_seats(self) -> list[tuple[str, str | None]]:
        """Returns each disconnected seat and when it last called, in seat order.

        Returns:
            Pairs of seat name and last-call transcript timestamp; the timestamp is `None`
            for a seat the hub has not seen since it restarted.
        """
        return [
            (s.name, format_ts(s.last_seen) if s.last_seen else None)
            for s in self._seats
            if s.name in self._disconnected
        ]

    def _skipped(self) -> set[str]:
        """Returns the seats the rotation passes over without removing them.

        They are heads-down seats, seats not back since a restart or disconnected, seats
        dropped for repeated timeouts, and seats waiting for the next message. Every place
        that picks the next speaker, resumes, or decides a round is over uses this one set,
        so a new reason to pass a seat over cannot be missed at one of them.
        """
        return set(self._leases) | self._absent() | self._timed_out() | self._waiting

    def _active_other_seats(self, name: str) -> list[str]:
        """Returns active seats in the current rotation besides the named seat."""
        rotation = self._rotation()
        leaving = {s.name for s in self._seats if s.leaving}
        away = leaving | self._skipped()
        return [n for n in rotation if n != name and n not in away]

    def _auto_heads_down_window(self, name: str) -> int:
        """Returns the automatic heads-down threshold in seconds for a seat's current turn.

        Args:
            name: Seat name holding the token.
        """
        base = self.limits.auto_heads_down_s
        if base <= 0:
            return 0
        if self._leases.has_return_grace(name):
            return base + self.limits.auto_heads_down_grace_s
        return base

    def _auto_heads_down_at(self) -> float | None:
        """Returns when the token holder yields automatically, or `None` when it will not.

        A holder yields whether or not it has called the hub since its turn began: a seat
        whose agent went offline must not hold the token for the whole turn timeout
        (transcript entry 5434). A seat that never calls again is ended by the liveness
        check instead; see `liveness_threshold`.
        """
        if (
            self._state is not State.RUNNING
            or self._holder is None
            or self._turn_started is None
            or self._holder in self._leases
        ):
            return None
        if self._seat_by_name(self._holder) is None:
            return None
        if not self._active_other_seats(self._holder):
            return None
        window = self._auto_heads_down_window(self._holder)
        if window <= 0:
            return None
        return self._turn_started + window

    def _resume_if_idle_paused(self) -> None:
        """Resumes a session paused only because returning or absent seats left no speaker."""
        if self._state is not State.PAUSED:
            return
        if not (self._idle_pause or self._resume_on_rejoin):
            return
        rejoin_pending = self._resume_on_rejoin
        self._resume_on_rejoin = False
        try:
            self.resume()
        except Refusal:
            # Every returned seat is still heads down or leaving; a later return tries again.
            self._resume_on_rejoin = rejoin_pending

    def tick(self) -> None:
        """Applies turn timeouts, automatic heads-down yields, lease lapses, releases and disconnects.

        Side effects:
            Fires a scheduled restart whose hour has come when the session is paused
            between rounds, after the hub's restart checks; see `_try_scheduled_restart`.
            On a hard timeout, records the event, counts a stumble and moves the token on.
            When the holder passes `auto_heads_down_s` while another seat is active, moves
            the token on without counting a timeout or stumble. Records lapsed leases
            and returns those seats to rotation, resuming an idle pause when ready.
            Records each seat silent past `liveness_threshold` as disconnected, and ends
            the turn of a holder so marked.
        """
        now = self._clock()
        # A session paused between rounds is at a round boundary, so a scheduled restart
        # whose hour has come fires here (design #6829).
        retry_at = self._scheduled_restart_at()
        if (
            retry_at is not None
            and now >= retry_at
            and self._paused_between_rounds()
            and self._try_scheduled_restart()
        ):
            return
        lapsed = False
        for name, lease in self._leases.items():
            if lease.until <= now:
                # Recording the lapse ends the lease, through the book's `apply`.
                lapsed = True
                self._system(
                    messages.ev_lease_expired(
                        name, lease.task, lease.landing, lease.review, lease.reason
                    ),
                    {
                        "type": "lease_expired",
                        "name": name,
                        "task": lease.task,
                        "reason": lease.reason,
                    },
                )
        # Marked before an idle pause can resume, so a seat whose lease lapsed with no
        # call for too long is not handed the token on the way back.
        lost_holder = self._disconnect_silent_seats(now)
        # A lapse returns a seat just as finishing does, so it wakes an idle pause the same
        # way; otherwise the table sits paused with nobody due to speak (meta-log row 31).
        if lapsed:
            self._resume_if_idle_paused()
        self._release_silent_seats(now)
        if lost_holder is not None and self._holder == lost_holder:
            # A disconnected seat never keeps the token; its turn ends with no timeout.
            self._boundary()
            return
        now = self._clock()
        if (
            self._deadline is not None
            and now >= self._deadline
            and self._holder is not None
        ):
            name = self._holder
            seat = self._seat_by_name(name)
            assert seat is not None
            seat.timeouts += 1
            self._record_stumble(seat)
            self._system(
                messages.ev_timeout(name, seat.timeouts),
                {"type": "timeout", "name": name},
            )
            if seat.timeouts >= self.limits.timeout_pause_after and not seat.timed_out:
                seat.timed_out = True
                self._system(
                    messages.ev_timeout_skip(name, seat.timeouts),
                    {"type": "timeout_skip", "name": name},
                )
            self._boundary()
            return
        auto_at = self._auto_heads_down_at()
        if auto_at is not None and now >= auto_at and self._holder is not None:
            window = self._auto_heads_down_window(self._holder)
            self._start_auto_lease(self._holder, window)
            self._boundary()

    # ----- Read-only views -------------------------------------------------------------------

    @property
    def state(self) -> State:
        """The session's lifecycle state."""
        return self._state

    @property
    def entries(self) -> list[Entry]:
        """Every entry so far, oldest first. Callers must not modify the list."""
        return self._entries

    def _passed_seats(self) -> set[str]:
        """Returns the seats currently holding a pass in the active or just-paused round.

        A round-end pause advances the round counter and clears the live tally before
        recording the pause, so paused sessions fall back to scanning the previous
        round only when the pause in the current round was triggered by all active seats
        passing (never for a session reopened by restore after a normal round end).
        """
        if self._tally.passed:
            return set(self._tally.passed)
        if (
            self._state is not State.PAUSED
            or self._tally.took_turn
            or self._round <= 1
        ):
            return set()
        pass_pause_reasons = (
            messages.reason_all_passed(),
            messages.reason_waiting_for_auto_heads_down(),
            messages.reason_waiting_for_heads_down(),
        )
        paused_on_pass = False
        for entry in reversed(self._entries):
            if entry.round < self._round:
                break
            if entry.speaker == HUMAN or (
                entry.kind is Kind.SYSTEM
                and (entry.event or {}).get("type") in ("resume", "goal")
            ):
                return set()
            if (
                entry.kind is Kind.SYSTEM
                and (entry.event or {}).get("type") == "pause"
                and (entry.event or {}).get("reason") in pass_pause_reasons
            ):
                paused_on_pass = True
                break
        if not paused_on_pass:
            return set()
        target = self._round - 1
        passed: set[str] = set()
        for entry in reversed(self._entries):
            if entry.round < target:
                break
            if entry.round == target and (
                entry.speaker == HUMAN
                or (
                    entry.kind is Kind.SYSTEM
                    and (entry.event or {}).get("type") == "goal"
                )
            ):
                break
            if entry.round == target and entry.kind is Kind.PASS:
                passed.add(entry.speaker)
        return passed

    def status(self) -> Status:
        """Returns a snapshot of the session for display."""
        rotation = set(self._rotation())
        passed = self._passed_seats()
        return Status(
            state=self._state,
            round=self._round,
            holder=self._holder,
            deadline=self._deadline,
            pause_reason=self._pause_reason,
            pause_for_work=self._pause_for_work,
            pause_pending=self._pause_pending,
            goal=self._goal,
            roster=[
                {
                    "name": s.name,
                    "description": s.description,
                    "in_rotation": s.name in rotation,
                    "leaving": s.leaving,
                    # A restored seat has no key until its agent joins again.
                    "claimed": bool(s.key),
                    "last_seen": format_ts(s.last_seen) if s.last_seen else None,
                    # A dropped seat is passed over until it asks again, which a client cannot tell
                    # from one whose agent has simply stopped calling, so the page says which.
                    "timed_out": s.timed_out,
                    # Skipped until its next call because it stopped calling the hub.
                    "disconnected": s.name in self._disconnected,
                    "passed": s.name in passed,
                    "heads_down_until": (
                        format_ts(lease.until)
                        if (lease := self._leases.get(s.name)) is not None
                        else None
                    ),
                    "heads_down_auto": bool(
                        lease is not None and lease.auto
                    ),
                    # What a spell that names no task is for; the page shows it.
                    "heads_down_reason": lease.reason if lease is not None else None,
                    # Passed until the next message, so skipped until someone posts one.
                    "waiting_for_message": s.name in self._waiting,
                }
                for s in self._seats
            ],
            last_seq=self._last_seq(),
            queued=len(self._human_queue),
            limits=self.limits.as_dict(),
            asks=[a.to_json() for a in self._asks.listing()],
            tasks=[self.task_json(t) for t in self._tasks.listing()],
            restart=self.restart_proposal(),
            focus=self._focus,
        )

    def task_json(self, task: tasks_mod.Task) -> dict[str, Any]:
        """Returns a task as JSON-ready data, with its heads-down lease and whether it can start."""
        lease = self._leases.get(task.claimed_by or "")
        out = task.to_json()
        out["runnable"] = self._tasks.runnable(task)
        out["heads_down_until"] = (
            format_ts(lease.until) if lease and lease.task == task.id else None
        )
        return out

    def turn_context(self, key: str) -> dict[str, Any]:
        """Returns what a waiting agent needs alongside its status: round, holder and deadline.

        Args:
            key: The agent's key from `join`.

        Raises:
            Refusal: The key is unknown.
        """
        seat = self._seat_by_key(key)
        return {
            "name": seat.name,
            "round": self._round,
            "holder": self._holder,
            "deadline": self._deadline,
            "pause_reason": self._pause_reason,
            "stumbles": seat.stumbles,
            "in_rotation": seat.name in self._rotation(),
        }

    # ----- Restore ---------------------------------------------------------------------------

    @classmethod
    def restore(
        cls,
        entries: list[Entry],
        limits: Limits,
        sink: Callable[[Entry], None],
        clock: Callable[[], float],
        log: Callable[[str], None] | None = None,
        queue: HumanQueue | None = None,
        keys: dict[str, str] | None = None,
    ) -> Engine:
        """Rebuilds a session from its transcript after a restart, in the paused state.

        Seats keep their names, order and rounds. After a planned restart, each seat named
        in the stored keys keeps its key, and its agent's first call with it brings the
        seat back without a join. After any other stop every agent must join again under
        its old name. The first seat back resumes the session, or the human does.

        Args:
            entries: The session's transcript, as read from its file.
            limits: Limits object to fill from the transcript's recorded values.
            sink: As for the constructor; receives the reopening event.
            clock: As for the constructor.
            log: As for the constructor.
            queue: As for the constructor, and read once here: a message typed during the last
                turn is recorded now, before any seat or the human writes again, so it keeps its
                place ahead of anything written after the restart. `None` restores the behaviour
                of a session whose queue lived only in memory: nothing to adopt, nothing lost.
                Whether the session reopens running, paused, in the lobby or ended, the store is
                wired and read, because a path that skipped it would lose a message in silence.
            keys: Seat keys stored before the stop, by seat name, as `roundtable.key_store`
                reads them. Used only when the transcript records that the hub stopped for a
                restart the agents agreed to or the human asked for, and only for seats
                still seated. `None` means none were stored.

        Raises:
            ValueError: The transcript is empty or does not start with a session-start event.
        """
        if not entries or (entries[0].event or {}).get("type") != "session_start":
            raise ValueError("transcript does not begin with a session start event")
        # Where the stopped process left the transcript. Read here, before the reopening entries
        # below take their own numbers, because it is compared against the entry numbers the
        # waiting human messages were stamped with.
        stopped_at = max((entry.seq for entry in entries), default=0)
        engine = cls(limits, sink, clock, log, queue=queue, _restoring=True)
        engine._entries = list(entries)
        ended = False
        # The agreement behind the restart this restore follows, if the agents agreed to it.
        agreed: dict[str, Any] | None = None
        # Whether the last stop before this restore was a restart in place; see `record_stop`.
        planned = False
        for entry in entries:
            if entry.to is None:
                engine._apply(entry)
            engine._round = max(engine._round, entry.round)
            ev = entry.event or {}
            kind = ev.get("type")
            if kind == "session_start":
                engine.previous = ev.get("previous")
                for name, value in ev.get("limits", {}).items():
                    if hasattr(limits, name):
                        setattr(limits, name, value)
            elif kind == "set":
                setattr(limits, ev["name"], ev["value"])
            elif kind == "join":
                engine._seats.append(
                    Seat(
                        ev["name"],
                        ev.get("description", ""),
                        "",
                        int(ev["enters_round"]),
                    )
                )
            elif kind == "leave":
                engine._seats = [s for s in engine._seats if s.name != ev["name"]]
            elif kind in ("start", "goal"):
                engine._goal = ev["goal"]
                if kind == "start":
                    engine._state = State.RUNNING
            elif kind == "focus":
                engine._focus = str(ev.get("focus", ""))
            elif kind == "round_first":
                engine._first = ev["name"]
            elif kind == "end":
                ended = True
            elif kind == rv.EV_AGREED:
                agreed = ev
            elif kind == "stop":
                planned = bool(ev.get("planned"))
            elif kind == "reopen":
                agreed = None
                planned = False
        # The transcript does not record what each agent was sent, so assume an agent had seen
        # everything up to its own latest post or join; a rejoin then resends only what follows.
        for entry in entries:
            ev = entry.event or {}
            seat = engine._seat_by_name(
                ev.get("name")
                if ev.get("type") in ("join", "rejoin")
                else entry.speaker
            )
            if seat is not None and (
                entry.kind in (Kind.MESSAGE, Kind.PASS)
                or ev.get("type") in ("join", "rejoin")
            ):
                seat.cursor = entry.seq
        # Adopted before any early return, so no path can leave a waiting message unread: a
        # session restored in the lobby or already ended would otherwise carry no store and
        # quietly keep the next message in memory alone.
        if queue is not None:
            engine._adopt_queued(queue, stopped_at)
        if ended:
            engine._state = State.ENDED
            return engine
        engine._reopened_at = clock()
        # Only a planned restart hands keys back; gold-list task F9 requires a crash or any
        # other stop to void them. A kept key stays unused, so its seat is away until called.
        kept = 0
        if agreed is not None or planned:
            for seat in engine._seats:
                stored_key = (keys or {}).get(seat.name)
                if stored_key:
                    seat.key = stored_key
                    kept += 1
        if engine._state is State.LOBBY:
            engine._system(messages.ev_reopened(kept > 0), {"type": "reopen"})
            return engine
        # Resume at the first seat still to take its turn this round. Seats that left are
        # already gone from the rotation, so a departed last speaker cannot end the round early.
        rotation = engine._rotation()
        took_turn = engine._tally.took_turn
        waiting = [name for name in rotation if name not in took_turn]
        if not waiting and took_turn:
            # Every seat has had its turn: the round ended just before the restart.
            engine._round += 1
            engine._tally.begin(engine._round)
            waiting = engine._rotation()
        elif not rotation and engine._seats:
            # Every remaining seat joined for a later round; step directly to the first
            # round that has a seat so the restored session is not stuck in an empty round.
            engine._round = min(s.enters_round for s in engine._seats)
            engine._tally.begin(engine._round)
            waiting = engine._rotation()
        engine._resume_to = waiting[0] if waiting else None
        engine._state = State.PAUSED
        engine._pause_reason = messages.reason_reopened()
        if engine._vote.proposal is not None:
            # A stop nobody agreed to has usually loaded new code already, so the vote is
            # stale; cancel it where every seat will read it rather than drop it silently.
            why = messages.restart_cancelled_by_reopen()
            engine._system(
                messages.ev_restart_cancelled(HUB, why),
                {"type": rv.EV_CANCELLED, "by": HUB, "reason": why},
            )
        if engine._vote.scheduled is not None:
            # Any restart has loaded the code on disk already, so a restart scheduled and
            # not yet fired is cancelled on the record (entries 6836 and 6846).
            why = messages.restart_schedule_overtaken()
            engine._system(
                messages.ev_restart_cancelled(HUB, why),
                {"type": rv.EV_CANCELLED, "by": HUB, "reason": why},
            )
        engine._system(messages.ev_reopened(kept > 0), {"type": rv.EV_REOPEN})
        if agreed is not None:
            engine._restore_leases(agreed)
        engine._resume_on_rejoin = True
        return engine

    # ----- Tasks and heads-down work ---------------------------------------------------------

    def tasks(self, include_finished: bool = False) -> list[tasks_mod.Task]:
        """Returns the units of work, in the order opened; merged and cancelled ones if asked."""
        return self._tasks.listing(include_finished)

    @property
    def tasks_version(self) -> int:
        """A number that changes whenever any task changes, for rewriting snapshots."""
        return self._tasks.version

    def heads_down_until(self, name: str) -> float | None:
        """Returns when an agent's heads-down lease lapses, in Unix-epoch seconds, or `None`."""
        lease = self._leases.get(name)
        return lease.until if lease else None

    def held_lease(self, name: str) -> tuple[str, float, str | None] | None:
        """Returns the task an agent is heads down on and when that lapses, or `None`.

        A lease belongs to the seat, not to the process that took it, so a client that
        restarts and rejoins can hold one it never asked for and be passed over without
        knowing why (transcript of 2026-12-05, entries 1306 to 1312). Replies to that seat
        use this to say so.

        Args:
            name: The agent's seat name.

        Returns:
            The task name, the lapse time in Unix-epoch seconds and the reason of a spell
            that names no task, or `None` when the agent holds no task or reason spell.
            A spell on a reason carries an empty task name.
        """
        lease = self._leases.get(name)
        if lease is None or (lease.task is None and lease.reason is None):
            return None
        return (lease.task or "", lease.until, lease.reason)

    def take_auto_return_note(self, name: str) -> str:
        """Consumes and formats the pending return notice after an automatic heads-down spell.

        Args:
            name: The seat whose waiting delivery is being built.

        Returns:
            A notice paragraph naming the auto-yield entry, or empty text when none is pending.
        """
        seat = self._seat_by_name(name)
        if seat is None or seat.auto_return_seq is None:
            return ""
        seq = seat.auto_return_seq
        seat.auto_return_seq = None
        return messages.auto_heads_down_return_note(seq)

    def _lease_refusal(
        self,
        name: str,
        typed: str,
        task_id: str | None,
        task: tasks_mod.Task | None,
        *,
        allow_review: bool = False,
    ) -> str:
        """Returns why this seat may not take a heads-down spell on a task, or empty text.

        Both doors ask the same question - `heartbeat` on its own, and the `heads_down` a post
        carries - so both answer with the same words. Each case says what it is rather than
        offering advice that fits only one of them: telling the owner of a pushed task it has
        not claimed it, or telling a seat whose task merged to claim it again, sends the seat
        to change the ledger for nothing.

        Args:
            name: The seat asking for the spell.
            typed: What the caller wrote for the task, kept so a name that is not a task id
                is quoted back rather than reported as a missing task.
            task_id: The normalized task id, or `None` when the caller wrote something that
                is not one.
            task: That task's ledger entry, or `None` when the id names nothing.
            allow_review: True for `heartbeat`, allowing any seat to review a `pushed` task.

        Returns:
            The refusal text, or empty text when the spell is allowed: the seat holds the
            task and it is `claimed` or `pushed`, or the task is `pushed` and `allow_review`
            is enabled.
        """
        if task is None:
            return messages.refuse_lease_no_task(typed)
        # Finished first: a task that was opened, never claimed and then cancelled has no
        # claimant, and the advice for an unclaimed task is to claim it - which is the advice
        # this task exists to stop giving for work that is over.
        if task.status in (tasks_mod.MERGED, tasks_mod.CANCELLED):
            return messages.refuse_lease_finished(task.id, task.status)
        if task.claimed_by is None or task.status == tasks_mod.OPEN:
            return messages.refuse_lease_open(task.id)
        if task.claimed_by != name and not (
            allow_review and task.status == tasks_mod.PUSHED
        ):
            return messages.refuse_lease_not_yours(task.id, task.claimed_by)
        return ""

    def heartbeat(
        self, key: str, raw_task: str = "", finished: bool = False, reason: str = ""
    ) -> str:
        """Starts, renews or ends a seat's heads-down spell on a task or on a stated reason.

        While heads down, the agent is passed over in the rotation, so long work or review
        checks do not time out its turns. Allowed at any time, with or without the token.

        The owner may lease a `claimed` or `pushed` task. Any other seat may also call
        `heartbeat` on a `pushed` task to take a review lease scoped to its own seat, which
        ends on its next post or review verdict, on `finished=True`, or when the task leaves
        `pushed` (entries #6753 and #6894). A finished task - `merged` or `cancelled` - has
        no work left to protect, so it still refuses.

        With no task named, the spell is on `reason` instead: work such as answering a
        question that a seat cannot finish inside its turn. Going heads down rather than
        promising an answer on a later turn means a seat that hangs shows as a lapsed
        lease instead of silence (Jim, entries #7793 and #7834).

        Args:
            key: The agent's key from `join`.
            raw_task: The task's name as typed, such as `T3`; empty for a spell on a reason.
            finished: End the spell now; the agent takes turns again from the next one.
                With no task named it ends a spell on a reason or an automatic one.
            reason: With no task named, what the spell is for, such as `answer #7769`;
                a renewal keeps the reason the spell started with.

        Returns:
            A line for the agent saying what happened and when the lease lapses.

        Side effects:
            Starting or ending a spell records an entry; renewing records nothing. Ending one
            while the session is paused only because everyone else had nothing to add, or
            everyone was heads down, resumes it.

        Raises:
            Refusal: The key is unknown, the session has ended, the task gives no grounds
                for a spell (`_lease_refusal` names which), neither a task nor a usable
                reason is given, finishing with no task names a task or landing spell, or
                the lease has reached its renewal cap.
        """
        seat = self._seat_by_key(key)
        if self._state is State.ENDED:
            raise Refusal(messages.refuse_ended())
        if not raw_task.strip():
            return self._question_heartbeat(seat.name, reason.strip(), finished)
        task_id = tasks_mod.normalize_id(raw_task)
        task = self._tasks.get(task_id) if task_id else None
        refusal = self._lease_refusal(
            seat.name, raw_task.strip(), task_id, task, allow_review=True
        )
        if refusal:
            raise Refusal(refusal)
        # A refusal names every way a task can fail to qualify, so reaching here means the
        # task exists and either this seat owns it or it is pushed for review.
        lease = self._leases.get(seat.name)
        if finished:
            if lease is None:
                return messages.heartbeat_not_heads_down()
            self._finish_spell(seat.name)
            return messages.heartbeat_finished()
        review = task.claimed_by != seat.name
        now = self._clock()
        if lease is None or lease.task != task.id or lease.review != review:
            # A new start replaces the running lease when its event is applied.
            self._start_lease(seat.name, task.id, review=review)
        else:
            cap = lease.started + self.limits.lease_max_s
            if now >= cap:
                raise Refusal(messages.refuse_lease_cap())
            self._leases.renew(seat.name, min(now + self.limits.lease_s, cap))
            self._touch()
        return messages.heartbeat_ok(
            task.id, format_ts(self._leases.get(seat.name).until), review=review
        )

    def _finish_spell(self, name: str) -> None:
        """Ends a seat's running spell and resumes a session paused only for want of seats."""
        self._end_lease(name)
        if self._state is State.PAUSED and self._idle_pause:
            try:
                self.resume()
            except Refusal:
                # The spell did end; only the resume failed, because no seat can take
                # the token yet. The next finish, lapse or rejoin tries again.
                pass

    def _question_heartbeat(self, name: str, reason: str, finished: bool) -> str:
        """Starts, renews or ends a spell that names no task, for `heartbeat`.

        Args:
            name: The seat asking.
            reason: The stripped reason; empty is allowed only with `finished`.
            finished: End the seat's spell on a reason, or its automatic one.

        Returns:
            The reply line for the seat.

        Raises:
            Refusal: No usable reason, finishing a task or landing spell this way, or a
                renewal past the cap.
        """
        lease = self._leases.get(name)
        if finished:
            if lease is None:
                return messages.heartbeat_not_heads_down()
            if lease.reason is None and not lease.auto:
                raise Refusal(messages.refuse_finish_other_lease(lease.task))
            self._finish_spell(name)
            return messages.heartbeat_finished()
        if not reason:
            raise Refusal(messages.refuse_heartbeat_no_task_or_reason())
        if len(reason) > QUESTION_REASON_MAX or "\n" in reason:
            raise Refusal(messages.refuse_question_reason(QUESTION_REASON_MAX))
        now = self._clock()
        if lease is None or lease.reason is None:
            # A new start replaces an automatic spell when its event is applied. A task,
            # review or landing spell is replaced too: the seat has said what it is doing.
            self._start_lease(name, None, reason=reason)
        else:
            cap = lease.started + self.limits.lease_max_s
            if now >= cap:
                raise Refusal(messages.refuse_lease_cap())
            self._leases.renew(name, min(now + self.limits.lease_s, cap))
            self._touch()
        held = self._leases.get(name)
        return messages.heartbeat_question_ok(
            held.reason or reason, format_ts(held.until)
        )

    def mark_merged_by_hub(self, task_ids: list[str]) -> list[str]:
        """Records pushed tasks as merged on the hub's own authority, from evidence in git.

        For the hub's startup check that compares pushed branches with main; agents mark
        merges with `post` instead.

        Args:
            task_ids: Canonical task names whose branches git shows on main.

        Returns:
            The names actually changed; tasks no longer pushed are left out.

        Side effects:
            Records one hub entry carrying the updates when any task changes; none otherwise.
        """
        updates = [
            {"id": t, "status": tasks_mod.MERGED}
            for t in task_ids
            if (task := self._tasks.get(t)) is not None
            and task.status == tasks_mod.PUSHED
        ]
        if not updates:
            return []
        changed = [u["id"] for u in updates]
        self._append(
            HUB,
            Kind.SYSTEM,
            messages.ev_merged_from_git(changed),
            event={"type": "tasks_merged", "ids": changed},
            task_updates=tuple(updates),
        )
        self._log(f"event: {messages.ev_merged_from_git(changed)}")
        self._end_leases_on_finished_tasks()
        return changed

    def _heads_down_requests(
        self,
        name: str,
        raw_updates: list[dict[str, Any]],
        checked: tuple[dict[str, Any], ...],
        opened: tuple[dict[str, Any], ...],
    ) -> list[str]:
        """Picks out the tasks a post asks to go heads down on, before the post is recorded.

        A task at `claimed` or `pushed` may be asked for; a post that finishes its own task
        in the same breath cannot also take a spell on it, because the sweep that would end
        such a spell runs after the ledger change is recorded, so the request has to be
        refused here rather than cleaned up later.

        Raises:
            Refusal: A heads-down request names a task the agent neither holds nor claims in
                the same post, or finishes the task it asks about.
        """
        wanted = []
        errs: list[str] = []
        claiming = {u["id"] for u in checked if u.get("claim")} | {
            s["id"] for s in opened if s.get("claim")
        }
        closing = {
            tasks_mod.normalize_id(str(u.get("id", "")))
            for u in checked
            if u.get("status") in (tasks_mod.MERGED, tasks_mod.CANCELLED)
        }
        for raw in raw_updates:
            if not (isinstance(raw, dict) and raw.get("heads_down")):
                continue
            task_id = tasks_mod.normalize_id(raw.get("id", ""))
            task = self._tasks.get(task_id) if task_id else None
            holds = (
                task is not None
                and task.claimed_by == name
                and task.status in tasks_mod.ACTIVE
            )
            if task_id in closing:
                errs.append(messages.refuse_lease_closing(task_id))
            elif not (holds or task_id in claiming):
                errs.append(
                    self._lease_refusal(
                        name, str(raw.get("id", "")).strip(), task_id, task
                    )
                )
            else:
                wanted.append(task_id)
        if errs:
            raise Refusal("\n".join(errs))
        wanted += [s["id"] for s in opened if s.get("heads_down")]
        return wanted[-1:]

    def _start_lease(
        self,
        name: str,
        task_id: str | None,
        *,
        review: bool = False,
        reason: str | None = None,
    ) -> None:
        """Takes an agent out of the rotation while it works or reviews, and records it.

        Args:
            name: The seat going heads down.
            task_id: The task the spell is on, or `None` for a spell on `reason`.
            review: True for a reviewer's spell on a pushed task.
            reason: What a spell that names no task is for; `None` with a task.
        """
        until = self._clock() + self.limits.lease_s
        event: dict[str, Any] = {
            "type": "heads_down",
            "name": name,
            "task": task_id,
            "until": until,
        }
        if review:
            event["review"] = True
        if reason is not None:
            event["reason"] = reason
            text = messages.ev_question_heads_down(name, reason, format_ts(until))
        else:
            assert task_id is not None
            text = messages.ev_heads_down(name, task_id, format_ts(until), review=review)
        # The event carries the end time, so a replay rebuilds the same lease.
        self._system(text, event)

    def _start_auto_lease(self, name: str, after_s: int | None = None) -> None:
        """Places a slow token holder heads down automatically and records the entry.

        Args:
            name: Seat going heads down automatically.
            after_s: Effective threshold in seconds shown in the transcript entry, or
                `None` to fall back to `auto_heads_down_s`.
        """
        threshold = self.limits.auto_heads_down_s if after_s is None else after_s
        until = self._clock() + self.limits.lease_s
        self._system(
            messages.ev_auto_heads_down(name, threshold, format_ts(until)),
            {
                "type": "heads_down",
                "name": name,
                "task": None,
                "until": until,
                "auto": True,
            },
        )

    def _end_lease(self, name: str) -> None:
        """Returns an agent to the rotation and records it; the record ends the lease."""
        lease = self._leases.get(name)
        if lease is not None:
            self._system(
                messages.ev_back_from_heads_down(
                    name, lease.task, lease.landing, lease.review, lease.reason
                ),
                {"type": "heads_down_end", "name": name, "task": lease.task},
            )
            # A holder who took a non-automatic lease during its own turn (such as a
            # review or landing lease) starts its return grace from when the lease ends.
            if self._holder == name and not lease.auto and self._state is State.RUNNING:
                now = self._clock()
                self._turn_started = now
                self._deadline = now + self.limits.turn_timeout_s

    def _end_leases_on_finished_tasks(self) -> bool:
        """Ends spells on work that finished, moved out of pushed, or changed owner.

        A task at `claimed` or `pushed` still has work worth protecting for its owner,
        while a review spell lasts only while the task remains `pushed`. `tasks_mod.ACTIVE`
        keeps this sweep, `heartbeat` and `_heads_down_requests` aligned. Automatic and
        landing leases hold no task and end on call back, finish, or lapse.

        Returns:
            True when at least one running lease was ended.
        """
        ended = False
        for name, lease in self._leases.items():
            if lease.auto or lease.task is None:
                continue
            task = self._tasks.get(lease.task)
            if lease.review:
                invalid = task is None or task.status != tasks_mod.PUSHED
            else:
                invalid = (
                    task is None
                    or task.status not in tasks_mod.ACTIVE
                    or task.claimed_by != name
                )
            if invalid:
                self._end_lease(name)
                ended = True
        return ended

    # ----- Requests to the human ------------------------------------------------------------

    # ----- Restart by agreement ---------------------------------------------------------------

    def restart_proposal(self) -> dict[str, Any] | None:
        """Returns the open restart proposal as JSON-ready data, or `None` if there is none."""
        if self._vote.proposal is None:
            return None
        return {
            "by": self._vote.proposal.by,
            "seq": self._vote.proposal.seq,
            "reason": self._vote.proposal.reason,
            "accepted": sorted(self._vote.proposal.accepted),
            "waiting": self._restart_waiting(),
        }

    def restart_scheduled_at(self) -> int | None:
        """Returns when the agreed restart may fire, in Unix-epoch seconds, or `None`.

        `None` when no restart is scheduled; see `restart_vote`.
        """
        scheduled = self._vote.scheduled
        return None if scheduled is None else scheduled.at

    def cancel_restart(self, by: str) -> None:
        """Withdraws the open restart proposal or the scheduled restart, at the human's request.

        Args:
            by: Who cancelled it, named in the record.

        Raises:
            Refusal: No restart is proposed or scheduled.
        """
        if self._vote.proposal is None and self._vote.scheduled is None:
            raise Refusal(messages.refuse_no_restart_open())
        why = "the human cancelled it"
        self._system(
            messages.ev_restart_cancelled(by, why),
            {"type": rv.EV_CANCELLED, "by": by, "reason": why},
        )

    def restart_now(self, by: str) -> None:
        """Fires the scheduled restart at once, at the human's word, after the restart checks.

        Ends any turn under way, as the human's own `/restart` would. A failing check
        cancels the restart on the record, as at a round boundary.

        Args:
            by: Who fired it, named in the log.

        Raises:
            Refusal: The session has ended, no restart is scheduled, or a merge is running.

        Side effects:
            Runs the hub's restart checks, which run git and a transcript replay. On
            success pauses the session, records the agreement and sets `restart_agreed`.
        """
        if self._state is State.ENDED:
            raise Refusal(messages.refuse_ended())
        if self._vote.scheduled is None:
            raise Refusal(messages.refuse_no_restart_scheduled())
        if self.merge_running():
            raise Refusal(messages.refuse_restart_now_merging())
        self._log(f"{by} fires the scheduled restart now")
        if self._restart_still_ready():
            self._fire_restart()

    def allow_restart(self, by: str) -> None:
        """Lets the next agent restart proposal skip the restart guard, at the human's word.

        The permission is a transcript entry, so it survives a stop and restore. The next
        proposal recorded uses it up, whether or not the guard would have held it. The
        hub's other restart checks still run on that proposal.

        Args:
            by: Who gave the permission, named in the record.

        Raises:
            Refusal: The session has ended.
        """
        if self._state is State.ENDED:
            raise Refusal(messages.refuse_ended())
        self._system(
            messages.ev_restart_allowed(by), {"type": rv.EV_ALLOWED, "by": by}
        )

    def _restart_guard(self) -> list[PreflightCheck]:
        """Runs the agents' restart guard: the cooldown, then the code check.

        Returns:
            Both checks' outcomes, or none when the guard is off or the human's permission
            is pending.

        Side effects:
            The code check runs git.
        """
        if self.restart_code_check is None or self._vote.allowed:
            return []
        age_s = self._clock() - self._started_at
        wait_s = self.limits.restart_cooldown_s - age_s
        started = f"the hub started {int(age_s)} s ago"
        cooldown = PreflightCheck(
            "cooldown",
            wait_s <= 0,
            started if wait_s <= 0 else f"{started}; agents may propose in "
            f"{math.ceil(wait_s)} s",
        )
        return [cooldown, self.restart_code_check()]

    def _check_restart(self, name: str, raw: str | None, text: str) -> str | None:
        """Validates a post's restart vote before anything is recorded.

        Returns:
            The vote to record, or `None` when the post carries none.

        Raises:
            Refusal: The value is unknown; any vote is given while a restart is scheduled;
                a proposal is made while one is open or a merge is running, the restart guard holds it, or one of the hub's restart checks
                fails; an answer is given with no proposal open or by the proposer; or a
                proposal or objection has no text saying why.

        Side effects:
            A proposal that reaches the restart checks runs them: git and a transcript
            replay, which take seconds. Their outcomes, the guard's included, are kept for
            the proposal's record.
        """
        if not raw:
            return None
        vote = str(raw).strip().lower()
        if vote not in rv.CHOICES:
            raise Refusal(messages.refuse_bad_restart(str(raw)))
        if self._vote.scheduled is not None:
            # The scheduled restart loads whatever is on main at its hour (design #6829).
            raise Refusal(messages.refuse_restart_scheduled(self._vote.scheduled.at))
        if vote in (rv.PROPOSE, rv.OBJECT) and not text.strip():
            raise Refusal(messages.refuse_restart_reason())
        if vote == rv.PROPOSE:
            if self._vote.proposal is not None:
                raise Refusal(
                    messages.refuse_restart_open(
                        self._vote.proposal.by, self._vote.proposal.seq
                    )
                )
            if self.merge_running():
                raise Refusal(messages.refuse_restart_merging())
            # The guard runs before the restart checks, so a proposal it holds costs no
            # transcript replay.
            guard = self._restart_guard()
            if not all(check.ok for check in guard):
                raise Refusal(
                    messages.refuse_restart_guard(
                        [messages.restart_check_line(c) for c in guard]
                    )
                )
            # Run last, so a proposal refused for another reason costs no git or replay.
            self._preflight = guard + (
                self.restart_preflight() if self.restart_preflight is not None else []
            )
            if not all(check.ok for check in self._preflight):
                raise Refusal(
                    messages.refuse_restart_checks(
                        [messages.restart_check_line(c) for c in self._preflight]
                    )
                )
            return vote
        if self._vote.proposal is None:
            raise Refusal(messages.refuse_no_restart_open())
        if self._vote.proposal.by == name:
            raise Refusal(messages.refuse_restart_own())
        return vote

    def _record_restart_vote(self, name: str, vote: str, post: Entry) -> None:
        """Applies a checked restart vote and records it as a hub entry after its post."""
        # Each event changes the vote when it is applied, so the text is worked out first.
        if vote == rv.PROPOSE:
            waiting = self._waiting_for(name, set())
            checked = (
                " " + messages.restart_checks_passed(self._preflight)
                if self._preflight
                else ""
            )
            # Read before the event is applied, since recording the proposal uses it up.
            skipped = self._vote.allowed
            if skipped:
                checked += " " + messages.restart_guard_skipped()
            self._system(
                messages.ev_restart_proposed(name, waiting) + checked,
                {
                    "type": rv.EV_PROPOSED,
                    "by": name,
                    "seq": post.seq,
                    "reason": post.text.strip(),
                    "voters": waiting,
                    **(
                        {"preflight": [c.to_json() for c in self._preflight]}
                        if self._preflight
                        else {}
                    ),
                    **({"guard_skipped": True} if skipped else {}),
                },
            )
        elif vote == rv.OBJECT:
            self._system(
                messages.ev_restart_cancelled(name, post.text.strip()),
                {"type": rv.EV_CANCELLED, "by": name, "reason": post.text.strip()},
            )
        elif (
            proposal := self._vote.proposal
        ) is not None and name not in proposal.accepted:
            self._system(
                messages.ev_restart_accepted(
                    name,
                    self._waiting_for(
                        proposal.by, proposal.accepted | {name}, voters=proposal.voters
                    ),
                ),
                {"type": rv.EV_ACCEPTED, "by": name},
            )

    def _restart_waiting(self) -> list[str]:
        """Returns the seats whose accept the open proposal still needs, in turn order.

        Recomputed on every call, so a seat that leaves or takes a manual heads-down lease
        stops being waited for (transcript of 2026-12-03, entry 366). An automatic
        heads-down spell still votes once it returns. A seat dropped for repeated
        timeouts is waited for only if it was taking turns when the proposal opened or still
        holds a claimed task without a manual heads-down lease (A23, transcript entry 2555).
        """
        proposal = self._vote.proposal
        if proposal is None:
            return []
        return self._waiting_for(proposal.by, proposal.accepted, voters=proposal.voters)

    def _manual_leases(self) -> set[str]:
        """Returns the seats holding a deliberate lease: a task lease or a landing lease."""
        return {n for n, lease in self._leases.items() if not lease.auto}

    def _waiting_for(
        self, by: str, accepted: set[str], voters: frozenset[str] = frozenset()
    ) -> list[str]:
        """Returns the seats a proposal by `by` would still need, given who has accepted.

        Args:
            by: The proposing seat, which does not vote.
            accepted: Seats that have accepted.
            voters: Active seats recorded when the proposal opened, kept even if they
                later time out mid-vote.
        """
        leaving = {s.name for s in self._seats if s.leaving} | self._absent()
        dropped = self._timed_out()
        manual_leases = self._manual_leases()
        # Hold the vote for any seat holding claimed unleased work or voting when opened.
        claimed_no_lease = {
            t.claimed_by
            for t in self._tasks.listing(include_finished=False)
            if t.status == tasks_mod.CLAIMED
            and t.claimed_by
            and t.claimed_by not in manual_leases
        }
        return [
            n
            for n in self._rotation()
            if n not in manual_leases
            and n not in leaving
            and n != by
            and n not in accepted
            and (n not in dropped or n in voters or n in claimed_no_lease)
        ]

    def _restart_still_ready(self) -> bool:
        """Reruns the hub's restart checks just before an agreed restart fires.

        The tree or the transcript can change between the proposal and the restart's hour,
        so the checks that passed on the proposal are run again here.

        Returns:
            True when the restart may fire: every check passed, or the hub has none.

        Side effects:
            Runs git and a transcript replay. When a check fails, records the restart's
            cancellation with every check's outcome, so the session carries on instead.
        """
        if self.restart_preflight is None:
            return True
        checks = self.restart_preflight()
        if all(check.ok for check in checks):
            return True
        why = messages.restart_cancelled_by_checks(
            [messages.restart_check_line(c) for c in checks]
        )
        self._system(
            messages.ev_restart_cancelled(HUB, why),
            {
                "type": rv.EV_CANCELLED,
                "by": HUB,
                "reason": why,
                "preflight": [c.to_json() for c in checks],
            },
        )
        return False

    def _schedule_restart(self) -> None:
        """Sets the agreed restart for the next whole hour in UTC and records it.

        Agent-agreed restarts wait for a maintenance window rather than firing at once
        (#6759, design #6829).

        Side effects:
            Records the schedule as a hub entry, which closes the vote.
        """
        proposal = self._vote.proposal
        assert proposal is not None
        at = rv.next_whole_hour(self._clock())
        self._system(
            messages.ev_restart_scheduled(proposal.by, at),
            {
                "type": rv.EV_SCHEDULED,
                "at": at,
                "proposal": proposal.seq,
                "by": proposal.by,
            },
        )

    def _scheduled_restart_at(self) -> float | None:
        """Returns when the tick may next try a scheduled restart, or `None` with none scheduled.

        In Unix-epoch seconds: the restart's hour, or later while it waits out a merge.
        """
        scheduled = self._vote.scheduled
        if scheduled is None or self.restart_agreed:
            return None
        return max(scheduled.at, self._restart_retry_at)

    def _paused_between_rounds(self) -> bool:
        """True when the session is paused with no turn yet taken in the current round.

        Such a pause is a round boundary for a scheduled restart (design #6829).
        """
        return (
            self._state is State.PAUSED
            and self._holder is None
            and not self._tally.took_turn
        )

    def _try_scheduled_restart(self) -> bool:
        """Fires a scheduled restart whose hour has come, unless a merge or a check stops it.

        Call only at a round boundary. A running merge defers the restart to a later
        boundary rather than cancelling it (entries 6836 and 6846); the tick waits
        `MERGE_RETRY_S` before trying again.

        Returns:
            True when the restart fired.

        Side effects:
            Runs the hub's restart checks, which run git and a transcript replay. A failing
            check cancels the restart on the record; success pauses the session, records
            the agreement and sets `restart_agreed`.
        """
        if self.merge_running():
            self._restart_retry_at = self._clock() + MERGE_RETRY_S
            self._log("scheduled restart deferred: a merge is running")
            return False
        if not self._restart_still_ready():
            return False
        self._fire_restart()
        return True

    def _fire_restart(self) -> None:
        """Pauses the session for an agreed restart and records what the restarted hub needs.

        The record names the seats that were taking turns and the heads-down leases to carry
        over; see `_restore_leases`. Sets `restart_agreed` for the server to act on.
        """
        scheduled = self._vote.scheduled
        assert scheduled is not None
        self._holder = None
        self._turn_started = None
        self._deadline = None
        self._remove_leavers()
        expect = [n for n in self._rotation() if n not in self._manual_leases()]
        leases = {
            n: {
                "task": lease.task,
                "started": lease.started,
                "until": lease.until,
                "auto": lease.auto,
                "seq": lease.seq,
                "landing": lease.landing,
                "review": lease.review,
                "reason": lease.reason,
            }
            for n, lease in self._leases.items()
        }
        self._enter_pause(messages.reason_restart_agreed())
        self._system(
            messages.ev_restart_agreed(expect),
            {
                "type": rv.EV_AGREED,
                "proposal": scheduled.proposal,
                "expect": expect,
                "leases": leases,
            },
        )
        self.restart_agreed = True

    def _restore_leases(self, agreed: dict[str, Any]) -> None:
        """Sets each running lease to the end an agreed restart recorded for it.

        Replay already rebuilds every running lease, but only to the end its start
        recorded; renewals write no entry (`roundtable.leases`). The snapshot carries the
        renewed ends, so agents working in the background keep their full leave across
        the restart (transcript of 2026-12-03, entry 365).
        """
        now = self._clock()
        for name, lease in (agreed.get("leases") or {}).items():
            if self._seat_by_name(name) is not None and lease["until"] > now:
                self._leases.load(
                    name,
                    leases_mod.Lease(
                        lease["task"],
                        lease["started"],
                        lease["until"],
                        auto=bool(lease.get("auto", False)),
                        seq=int(lease.get("seq", 0)),
                        landing=bool(lease.get("landing", False)),
                        review=bool(lease.get("review", False)),
                        reason=lease.get("reason"),
                    ),
                )

    def catchup_due(self, name: str) -> bool:
        """Says whether a seat's pass now would pause the session over a stretch worth a catch-up.

        That seat is the one asked to write the catch-up: every other seat taking turns has
        passed this round, it is the last of them in the round, no seat is heads down, and
        the stretch since the last pause holds speech or a ledger change (transcript of
        2026-12-06, entries 2550 and 2554).

        Args:
            name: The seat to ask about; only the token holder can be due.
        """
        if self._state is not State.RUNNING or self._holder != name:
            return False
        # A seat still working heads down means the table is not idle, and only an idle
        # table earns the human a catch-up (transcript of 2026-12-07, entries 4726 and 4831).
        if self._leases:
            return False
        rotation = self._rotation()
        leaving = {s.name for s in self._seats if s.leaving}
        away = leaving | self._skipped()
        if next_seat(rotation, name, skip=away) is not None:
            return False
        others = set(rotation) - away - {name}
        return others <= self._tally.passed and self.catchup() is not None

    def catchup(self, reader: str = HUMAN) -> str | None:
        """Lists what the transcript holds since the session last paused, from the record alone.

        Args:
            reader: The seat the record is rendered for. A catch-up quotes the posts
                that call on the human, review prose included, and names the tasks
                opened in its stretch, so both go through the same blind as a delivery:
                a seat that owes a verdict must not get it quoted here. The human reads
                everything.

        Returns:
            The list as text, or `None` when that stretch holds no speech and no ledger or
            ask change.
        """
        text = catchup_mod.render(
            self._public_span(),
            self.tasks(include_finished=True),
            self.asks(include_closed=True),
            HUMAN,
        )
        return None if text is None else self._blind_catchup(text, reader)

    def note_catchup_prompted(self, name: str) -> None:
        """Marks the current turn as having prompted this seat to write a catch-up.

        Args:
            name: Seat name shown a catch-up prompt during its active turn.

        Side effects:
            Stores the current grant number in `_catchup_asked_grant` when the session is
            running and the named seat still holds the token.
        """
        if self._state is State.RUNNING and self._holder == name:
            self._catchup_asked_grant = self._grants

    def earlier_catchup(self, reader: str = HUMAN) -> tuple[int, str, str] | None:
        """Returns the newest catch-up written earlier in the open stretch, if any.

        Args:
            reader: Participant reading the catch-up, used for blind-review redaction.

        Returns:
            Entry sequence number, author name, and redacted text, or `None` when none
            was posted in the open stretch.
        """
        for entry in reversed(self._public_span()):
            if entry.kind is Kind.PASS and entry.catchup and entry.text.strip():
                return (
                    entry.seq,
                    entry.speaker,
                    self._blind_catchup(entry.text, reader),
                )
        return None

    def _public_span(self) -> list[Entry]:
        """Returns the entries since the last pause that the whole table can see."""
        # Private lines are for one reader; the catch-up is posted to the whole table.
        return list(catchup_mod.span([e for e in self._entries if e.to is None]))

    def asks(self, include_closed: bool = False) -> list[asks_mod.Ask]:
        """Returns the requests agents have made of the human, in the order they were opened.

        Args:
            include_closed: Also return the ones already struck.
        """
        return self._asks.listing(include_closed)

    def close_ask(self, raw_id: str) -> bool:
        """Strikes a request the human has dealt with.

        Args:
            raw_id: The ask's name as typed, such as `A3`, `a3` or `3`.

        Returns:
            True if it was open and is now struck; false if it was already struck, in which
            case nothing is recorded, so a repeated click or command changes nothing.

        Raises:
            Refusal: No ask has this name.
        """
        ask = self._find_ask(raw_id)
        if not ask.is_open:
            return False
        self._system(
            messages.ev_ask_closed(ask.id, ask.text),
            {"type": asks_mod.EV_CLOSED, "id": ask.id, "by": HUMAN},
        )
        return True

    def reopen_ask(self, raw_id: str) -> bool:
        """Puts a struck request back on the human's open list, for a mistaken close.

        Args:
            raw_id: The ask's name as typed, such as `A3`, `a3` or `3`.

        Returns:
            True if it was struck and is now open again; false if it was already open, in
            which case nothing is recorded.

        Raises:
            Refusal: No ask has this name.
        """
        ask = self._find_ask(raw_id)
        if ask.is_open:
            return False
        self._system(
            messages.ev_ask_reopened(ask.id, ask.text),
            {"type": asks_mod.EV_REOPENED, "id": ask.id},
        )
        return True

    def _find_ask(self, raw_id: str) -> asks_mod.Ask:
        """Looks up an ask by its typed name.

        Raises:
            Refusal: The name is malformed or no ask has it.
        """
        ask_id = asks_mod.normalize_id(raw_id)
        ask = self._asks.get(ask_id) if ask_id else None
        if ask is None:
            raise Refusal(messages.refuse_unknown_ask(raw_id))
        return ask

    def _check_ask_changes_all(
        self, asks: list[str], closes: list[str]
    ) -> tuple[tuple[str, ...], tuple[str, ...], list[str], list[str]]:
        """Collects validated asks/closes plus any ask or close faults without stopping early.

        Args:
            asks: Raw request strings to open.
            closes: Raw ask IDs to strike.

        Returns:
            Tuple of validated open texts, canonical close IDs, collected fault messages,
            and schema names among `asks` and `closes` that held faults.
        """
        texts = tuple(a.strip() for a in asks)
        errs: list[str] = []
        schemas: list[str] = []
        if len(texts) > asks_mod.MAX_PER_POST:
            errs.append(messages.refuse_too_many_asks(asks_mod.MAX_PER_POST))
            schemas.append("asks")
        for index, ask_text in enumerate(texts):
            if not ask_text or len(ask_text) > asks_mod.MAX_TEXT_CHARS:
                errs.append(
                    f"Ask {index + 1}: {messages.refuse_bad_ask(asks_mod.MAX_TEXT_CHARS)}"
                )
                if "asks" not in schemas:
                    schemas.append("asks")
        to_close: list[str] = []
        for raw in closes:
            try:
                ask = self._find_ask(raw)
            except Refusal as exc:
                errs.append(str(exc))
                if "closes" not in schemas:
                    schemas.append("closes")
                continue
            if ask.is_open and ask.id not in to_close:
                to_close.append(ask.id)
        return texts, tuple(to_close), errs, schemas

    def _check_ask_changes(
        self, asks: list[str], closes: list[str]
    ) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Validates the asks a post opens and strikes, before anything is recorded.

        Returns:
            The trimmed texts to open, and the canonical names of the open asks to strike,
            without duplicates. Names already struck are dropped, so the record holds only
            real changes.

        Raises:
            Refusal: An ask is empty or too long, there are too many, or a name to strike is
                malformed or unknown.
        """
        texts = tuple(a.strip() for a in asks)
        if len(texts) > asks_mod.MAX_PER_POST:
            raise Refusal(messages.refuse_too_many_asks(asks_mod.MAX_PER_POST))
        for text in texts:
            if not text or len(text) > asks_mod.MAX_TEXT_CHARS:
                raise Refusal(messages.refuse_bad_ask(asks_mod.MAX_TEXT_CHARS))
        to_close: list[str] = []
        for raw in closes:
            ask = self._find_ask(raw)
            if ask.is_open and ask.id not in to_close:
                to_close.append(ask.id)
        return texts, tuple(to_close)

    # ----- Internals -------------------------------------------------------------------------

    def _boundary(self) -> None:
        """Ends the current turn and either grants the next one, pauses, or ends the session."""
        ended_turn = self._holder
        # 1. Human messages typed during the turn land after it, before the next speaker.
        self._flush_human_queue()
        # A proposal no seat is still needed for is agreed. It is scheduled for the next
        # whole hour rather than fired, so restarts fall in a maintenance window (#6759,
        # design #6829), and the turn passes as usual.
        if self._vote.proposal is not None and not self._restart_waiting():
            self._schedule_restart()
        # 2. Choose the next speaker in this round, passing over seats that are leaving.
        rotation = self._rotation()
        leaving = {s.name for s in self._seats if s.leaving}
        # Heads-down agents, seats not yet rejoined after a restart, and seats skipped for
        # repeated timeouts keep their seats but are passed over, and do not count towards
        # the round-end votes, until they are back.
        away = leaving | self._skipped()
        nxt = (
            next_seat(rotation, ended_turn, skip=away)
            if ended_turn in rotation
            else None
        )
        self._holder = None
        self._turn_started = None
        self._deadline = None
        self._remove_leavers()
        # 3. At the end of a round, apply the round-end rules in order.
        pause_reason: str | None = None
        idle = False
        waiting_pause = False
        if nxt is None:
            # A scheduled restart whose hour has come fires here, at the round boundary,
            # with no seat part way through a turn. The checks run again first; a failure
            # cancels it on the record and the session carries on.
            scheduled = self._vote.scheduled
            if (
                scheduled is not None
                and self._clock() >= scheduled.at
                and self._try_scheduled_restart()
            ):
                return
            finished = set(rotation) - away
            completed = self._round
            if self.limits.max_rounds and completed >= self.limits.max_rounds:
                self.end(messages.reason_round_cap(completed))
                return
            if finished and finished <= self._tally.done:
                pause_reason = messages.reason_all_done()
            elif finished and finished <= self._tally.passed:
                if any(lease.auto for _, lease in self._leases.items()):
                    pause_reason = messages.reason_waiting_for_auto_heads_down()
                    idle = True
                elif self._leases:
                    # Heads-down work still running is not an idle table, so this pause
                    # carries no catch-up (transcript of 2026-12-07, entries 4726 and 4831).
                    pause_reason = messages.reason_waiting_for_heads_down()
                    idle = True
                else:
                    pause_reason = messages.reason_all_passed()
                    # A seat not yet back after a restart and a seat skipped for repeated
                    # timeouts have had no say, so either one returning resumes the session
                    # (transcript of 2026-12-03, entries 486 to 489).
                    idle = bool(self._absent() - leaving) or bool(self._timed_out())
            elif (
                self.limits.checkpoint_rounds
                and completed % self.limits.checkpoint_rounds == 0
            ):
                pause_reason = messages.reason_checkpoint(completed)
            self._round += 1
            self._tally.begin(self._round)
            if self._reshuffle:
                self._pick_first()
            rotation = self._rotation()
            dropped = self._timed_out()
            skipped = self._skipped()
            present = [n for n in rotation if n not in skipped]
            nxt = present[0] if present else None
            if nxt is None and rotation:
                lost = [
                    n for n in rotation if n in self._disconnected and n not in leaving
                ]
                if dropped and dropped >= set(rotation) - leaving:
                    pause_reason = pause_reason or messages.reason_all_timed_out()
                elif self._waiting and not self._leases and not lost:
                    # Every seat left is waiting for a message, which only the human can
                    # now write, so the pause is not idle: only the human's line resumes it.
                    pause_reason = pause_reason or messages.reason_all_waiting()
                    waiting_pause = True
                elif lost:
                    pause_reason = pause_reason or messages.reason_disconnected(lost)
                else:
                    pause_reason = pause_reason or messages.reason_all_heads_down()
                idle = not waiting_pause
            elif nxt is None:
                pause_reason = pause_reason or messages.reason_no_seats()
        # 4. A pending pause, from the human, takes effect now.
        if self._pause_pending and pause_reason is None:
            pause_reason = self._pending_reason or messages.reason_human()
        if pause_reason is not None:
            self._resume_to = nxt
            self._enter_pause(pause_reason)
            self._idle_pause = idle
            # A pause because every seat passed is where the human catches up (transcript of
            # 2026-12-06, entry 2438). The last pass carries a seat's catch-up when it wrote
            # one; otherwise the hub records the list, so silence always means nothing
            # happened, never that the writer vanished (entry 2554).
            if waiting_pause and self.on_idle_pause is not None:
                # The seats are waiting on the human, so the human is called as for an
                # idle table; the stretch's catch-up comes at the next all-passed pause.
                self.on_idle_pause()
            if pause_reason == messages.reason_all_passed():
                # Under a seat's catch-up the hub still lists the posts that called on the
                # human, so a request made in prose cannot be left out (entry 2657).
                if self._wrote_catchup():
                    summary = catchup_mod.addressed(self._public_span(), HUMAN)
                else:
                    record = self.catchup()
                    earlier = self.earlier_catchup()
                    if earlier is not None:
                        prefix = messages.late_catchup_prefix(*earlier)
                        summary = (
                            f"{prefix}{record}"
                            if record is not None
                            else prefix.rstrip()
                        )
                    else:
                        summary = record
                if summary is not None:
                    self._system(summary, {"type": "catchup"})
                # Heads-down work still running will bring the table back by itself, so
                # only a pause with none left is worth pulling the human back for.
                if not self._leases and self.on_idle_pause is not None:
                    self.on_idle_pause()
            return
        assert nxt is not None
        self._grant(nxt)

    def _wrote_catchup(self) -> bool:
        """Says whether the last seat entry is a pass carrying a catch-up."""
        last = next(
            (
                e
                for e in reversed(self._entries)
                if e.kind is not Kind.SYSTEM and e.to is None
            ),
            None,
        )
        return last is not None and last.catchup

    def _grant(self, name: str) -> None:
        """Gives the token to a seat and starts its turn clock."""
        self._holder = name
        self._turn_started = self._clock()
        self._turn_seq = self._last_seq()
        self._grants += 1
        self._catchup_asked_grant = self._grants if self.catchup_due(name) else 0
        self._deadline = self._turn_started + self.limits.turn_timeout_s
        self._log(messages.log_grant(name, self._round))
        self._touch()

    def _enter_pause(self, reason: str) -> None:
        """Moves to the paused state and records why."""
        self._idle_pause = False
        self._state = State.PAUSED
        self._pause_pending = False
        self._pending_reason = None
        self._pause_reason = reason
        # Heads-down work brings the table back by itself, so the human is not called
        # for a pause that only waits on it (Jim, transcript entry 7604).
        self._pause_for_work = reason in (
            messages.reason_waiting_for_auto_heads_down(),
            messages.reason_waiting_for_heads_down(),
            messages.reason_all_heads_down(),
        )
        self._holder = None
        self._turn_started = None
        self._deadline = None
        self._system(messages.ev_paused(reason), {"type": "pause", "reason": reason})

    def _flush_human_queue(self) -> None:
        """Records every queued human message, in the order typed, and empties the store.

        The order of the three writes is the whole design. Each message is first stamped with
        the entry number it is about to take, the stamped list is stored, then the messages are
        recorded, then the store is cleared. A stop at any point leaves either a message in the
        store whose number the transcript does not hold - and a restore records it - or a message
        whose number the transcript does hold, which a restore leaves alone. The other order,
        clearing before recording, would lose a message typed during a turn, which is the loss
        this exists to prevent.
        """
        if not self._human_queue:
            return
        first = self._last_seq() + 1
        for offset, message in enumerate(self._human_queue):
            message.seq = first + offset
        self._save_queue()
        queued, self._human_queue = self._human_queue, []
        for message in queued:
            self._record_human(message.text)
        self._save_queue()

    def _save_queue(self) -> None:
        """Writes the waiting list to the store, if this session has one."""
        if self._queue_store is None:
            return
        self._queue_store.save(
            [
                {"text": message.text, "seq": message.seq}
                for message in self._human_queue
            ]
        )

    def _adopt_queued(self, queue: HumanQueue, stopped_at: int) -> None:
        """Records the messages a stop left waiting, in the order they were typed.

        Args:
            queue: The store the previous process wrote.
            stopped_at: The newest entry number in the transcript as the stopped process left
                it, read before this restore wrote anything of its own. A waiting message stamped
                with a number at or below it is already recorded, because the flush stamps a
                message immediately before writing it and writes nothing in between; a higher
                number means the process died before that message reached the transcript.

        The store is cleared afterwards whether or not anything was waiting, so a message is
        never recorded twice across two restores.
        """
        waiting: list[QueuedMessage] = []
        for item in queue.load():
            text = str(item.get("text") or "")
            seq = item.get("seq")
            if text.strip():
                waiting.append(
                    QueuedMessage(text, seq if isinstance(seq, int) else None)
                )
        self._queue_store = queue
        self._human_queue = [
            message
            for message in waiting
            if message.seq is None or message.seq > stopped_at
        ]
        for message in self._human_queue:
            self._record_human(message.text)
        self._human_queue = []
        self._save_queue()

    def _record_human(self, text: str) -> None:
        """Records one human message, cancelling this round's passes and logging arrival."""
        entry = self._append(HUMAN, Kind.MESSAGE, text)
        self._log(messages.log_post(entry))

    def _remove_leavers(self) -> None:
        """Removes every seat marked as leaving and records each removal."""
        for seat in [s for s in self._seats if s.leaving]:
            self._seats.remove(seat)
            self._system(
                messages.ev_left(seat.name), {"type": "leave", "name": seat.name}
            )

    def _absent(self) -> set[str]:
        """Returns the seats whose agents are not there to take a turn.

        A restored seat has no key until its agent joins again, and one whose key was kept
        through a planned restart is away until its agent first uses it. A seat marked
        disconnected is away until its next call. None of them can take a turn before then.
        """
        return {
            s.name
            for s in self._seats
            if not s.key or s.last_seen is None or s.name in self._disconnected
        }

    def _store_keys(self) -> None:
        """Hands every staying seat's key to the key sink, when the command line set one.

        A seat marked as leaving is left out. A failed write is logged and otherwise
        ignored: the keys only spare the seats a rejoin, so losing them must not stop a
        join, a leave or a stop.
        """
        if self.key_sink is None:
            return
        try:
            self.key_sink(
                {s.name: s.key for s in self._seats if s.key and not s.leaving}
            )
        except OSError as exc:
            self._log(f"cannot store seat keys: {exc}")

    def _timed_out(self) -> set[str]:
        """Returns the seats skipped for repeated timeouts, until each asks for its turn.

        A skipped seat keeps its seat but is passed over the way a heads-down seat is.
        """
        return {s.name for s in self._seats if s.timed_out}

    def _rotation(self) -> list[str]:
        """Returns the seats taking turns in the current round, in turn order.

        Turn order is seat order, started at this round's first seat and wrapping round.
        """
        current = max(self._round, 1)
        names = [s.name for s in self._seats if s.enters_round <= current]
        if self._first in names:
            at = names.index(self._first)
            names = names[at:] + names[:at]
        return names

    def _pick_first(self) -> None:
        """Chooses at random the seat that starts the current round, and records the choice.

        Recorded so a restarted hub rebuilds the same turn order; see `restore`.
        """
        self._reshuffle = False
        self._first = None
        names = self._rotation()
        if not names or not self.limits.random_first:
            return
        self._first = self._rng.choice(names)
        self._system(
            messages.ev_round_first(self._round, self._first),
            {"type": "round_first", "round": self._round, "name": self._first},
        )

    def _record_stumble(self, seat: Seat) -> None:
        """Counts one stumble against a seat and restarts its clean-post run.

        Args:
            seat: The seat that timed out, was refused by the ledger, or posted over the
                length mark.

        Side effects:
            Mutates the seat's counters. Nothing is appended here: the event that caused the
            stumble is already recorded, or was refused and must leave no trace. Reaching
            `stumble_warn` marks the slip review owed, and the next entry written records it.
        """
        seat.stumbles += 1
        seat.clean_posts = 0
        if seat.stumbles == self.limits.stumble_warn:
            seat.slip_review_owed = True

    def _note_clean_post(self, seat: Seat) -> None:
        """Counts a post toward clearing a seat's stumbles, and clears them at the mark.

        Args:
            seat: The seat that just posted. A pass counts, because the turn was taken
                properly either way.
        """
        if seat.stumbles == 0:
            return
        seat.clean_posts += 1
        if seat.clean_posts >= self.limits.stumble_reset_turns:
            seat.stumbles = 0
            seat.clean_posts = 0

    def note_long_post(self, name: str, seq: int, text: str) -> None:
        """Records the hub's note to every seat that a task post ran over the length mark.

        Args:
            name: The seat that posted.
            seq: The entry number the post was given.
            text: The note, as `length_check.long_post_note` words it.

        Side effects:
            Appends a system entry, which every seat's next delivery carries. Restore
            replays it as an ordinary entry; it changes no session state.
        """
        self._system(text, {"type": "long_post", "name": name, "seq": seq})
        seat = self._seat_by_name(name)
        if seat is not None:
            self._record_stumble(seat)

    def _system(
        self,
        text: str,
        event: dict[str, Any],
        task_updates: tuple[dict[str, Any], ...] = (),
    ) -> Entry:
        """Records a hub event as a system entry and logs it to the console.

        Args:
            text: The transcript line.
            event: The event payload.
            task_updates: Ledger changes the event carries, applied as if recorded, for
                hub-initiated changes no seat posted, such as releasing a silent seat's
                tasks.
        """
        entry = self._append(
            HUB, Kind.SYSTEM, text, event=event, task_updates=task_updates
        )
        self._log(f"event: {text}")
        return entry

    def _review_view(
        self, reader: str
    ) -> tuple[list[tuple[str, str]], list[tuple[str, str, str]]]:
        """Returns the (task, tip) pairs `reader` has judged, and every seat's judged pairs.

        Both sides of the blind-review rule come from the transcript itself, so a restore
        rebuilds them without extra state: a verdict the reader posted releases the prose
        it was held behind, and each seat's own verdicts say whose follow-up prose about
        a task the reader still owes must step aside too.
        """
        judged: list[tuple[str, str]] = []
        verdicts: list[tuple[str, str, str, int]] = []
        for entry in self._entries:
            for update in entry.task_updates:
                if not update.get("review"):
                    continue
                pair = (str(update.get("id", "")), str(update.get("tip", "")))
                verdicts.append((*pair, str(entry.speaker), entry.seq))
                if entry.speaker == reader:
                    judged.append(pair)
        return judged, [v for v in verdicts if self._judges_current_tip(v[0], v[1])]

    def _judges_current_tip(self, task_id: str, tip: str) -> bool:
        """Says whether a verdict's tip is the tip the task is judged at now.

        The current tip is the one the task's newest recorded verdict names; before any
        verdict is on record, the verdict being recorded is itself current. After a
        re-push a verdict on the old tip judges nothing anyone still owes, so it neither
        blinds a reader nor hides a follow-up.
        """
        task = self._tasks.get(task_id)
        if task is None or not task.reviews:
            return True
        return _same_tip(tip, str(task.reviews[-1].get("tip", "")))

    def _blinds_review(
        self,
        entry: Entry,
        reader: str,
        judged: list[tuple[str, str]],
        verdicts: list[tuple[str, str, str]],
    ) -> bool:
        """Tells whether a delivery to `reader` must hold this entry's text back.

        A review entry is held while any verdict it carries is one the reader could
        still be asked for: the task still wants a review, the reader is neither its
        claimant nor its author, and the reader has not judged that tip at the tip the
        task is judged at now. Any entry, a review entry included, is also held whenever
        its author judged a task the reader still owes and the entry came after that
        verdict - whatever it names and whether it carries ledger fields. Any other
        entry - the reader's own, the human's, one written before the verdict, a verdict
        on a superseded tip or a task already merged - travels as written.
        """
        if reader == HUMAN or entry.speaker == reader:
            return False
        if self._owed_own_verdicts(entry, reader, judged):
            return True
        # A verdict the reader may read can still carry the judge's prose on a task the
        # reader owes, so the author rule applies to review entries as well.
        return bool(self._held_followup_tasks(entry, reader, judged, verdicts))

    def _owed_own_verdicts(
        self, entry: Entry, reader: str, judged: list[tuple[str, str]]
    ) -> list[dict[str, Any]]:
        """Returns the verdicts an entry carries that `reader` still owes on the current tip.

        Args:
            entry: Any transcript entry; one carrying no verdict yields an empty list.
            reader: The seat the entry is delivered to.
            judged: The (task, tip) pairs `reader` has judged, from `_review_view`.
        """
        return [
            update
            for update in _review_verdicts(entry)
            if self._owes_verdict(reader, update, judged)
            and self._judges_current_tip(
                str(update.get("id", "")), str(update.get("tip", ""))
            )
        ]

    def _owes_verdict(
        self, reader: str, update: dict[str, Any], judged: list[tuple[str, str]]
    ) -> bool:
        """Says whether the verdict on the update's task and tip is outstanding for `reader`."""
        task_id = str(update.get("id", ""))
        task = self._tasks.get(task_id)
        if task is None or task.status not in tasks_mod.ACTIVE or reader in (
            task.by,
            task.claimed_by or "",
        ):
            return False
        tip = str(update.get("tip", ""))
        return not any(
            judged_id == task_id and _same_tip(judged_tip, tip)
            for judged_id, judged_tip in judged
        )

    def _held_followup_tasks(
        self,
        entry: Entry,
        reader: str,
        judged: list[tuple[str, str]],
        verdicts: list[tuple[str, str, str, int]],
    ) -> list[str]:
        """Names the owed tasks whose withheld verdicts also hide this entry's text.

        An entry from a seat that judged a task the reader still owes is that reviewer's
        reasoning arriving through the back door, whatever it names and whether or not
        it carries ledger fields: lower case, a bare tip, a task title or a catch-up
        quotation all carry it, so no text match is required and no ledger field
        exempts the text. The hold is bounded by the verdict it protects: an entry
        written before the verdict predates it, and only verdicts on the task's current
        tip reach here at all, so a re-push releases what the old tip was held behind.
        """
        if not entry.text or reader == HUMAN or entry.speaker == reader:
            return []
        return sorted(
            {
                task_id
                for task_id, tip, seat, verdict_seq in verdicts
                if seat == entry.speaker
                and entry.seq > verdict_seq
                and self._owes_verdict(reader, {"id": task_id, "tip": tip}, judged)
            }
        )

    def _blind_page(self, entries: list[Entry], reader: str) -> list[Entry]:
        """Replaces withheld review prose with a pointer naming what waits behind it.

        The entry keeps its number, speaker and place in the page, so the reader's sense
        of the conversation does not break. Only the withheld text, the titles of tasks
        the entry opens, and the task-update detail of a verdict the reader owes step
        aside until the reader has posted a verdict of its own on that tip. A catch-up
        record has its quotations and titles replaced the same way. `read_transcript`
        then gives the prose back, because the reader's verdict sits on the record and
        released it.
        """
        if reader == HUMAN:
            return entries
        judged, verdicts = self._review_view(reader)
        return [self._blind_entry(e, reader, judged, verdicts) for e in entries]

    def _blind_entry(
        self,
        entry: Entry,
        reader: str,
        judged: list[tuple[str, str]],
        verdicts: list[tuple[str, str, str, int]],
    ) -> Entry:
        """Returns one entry as `reader` may see it, given the blind's view of the record.

        Args:
            entry: The entry as recorded.
            reader: A seat other than the human.
            judged: The (task, tip) pairs `reader` has judged, from `_review_view`.
            verdicts: Every verdict on a task's current tip, from `_review_view`.

        Returns:
            The entry itself when nothing in it is withheld; otherwise a copy whose text,
            and the titles of any tasks it opens, are stand-ins. A verdict the reader
            owes takes its task-update detail with it; other ledger fields stay.
        """
        if entry.kind is Kind.SYSTEM and (entry.event or {}).get("type") == "catchup":
            return replace(entry, text=self._blind_catchup(entry.text, reader))
        if not self._blinds_review(entry, reader, judged, verdicts):
            return entry
        owed = self._owed_own_verdicts(entry, reader, judged)
        if owed:
            text = messages.review_withheld(entry.speaker, _review_verdicts(entry))
            task_updates: tuple[dict[str, Any], ...] = ()
            held_tasks = sorted({str(u.get("id", "")) for u in owed})
        else:
            held_tasks = self._held_followup_tasks(entry, reader, judged, verdicts)
            text = messages.followup_withheld(entry.speaker, held_tasks)
            task_updates = entry.task_updates
        title = messages.task_title_withheld(entry.speaker, held_tasks)
        return replace(
            entry,
            text=text,
            task_updates=task_updates,
            tasks=tuple({**t, "title": title} for t in entry.tasks),
        )

    def _blind_catchup(self, text: str, reader: str) -> str:
        """Rewrites a catch-up record for a seat that may owe verdicts it quotes.

        A catch-up is written for the human: it quotes the posts that call on the human
        and names the tasks opened in its stretch. Each quoted post and each opening
        entry passes the same blind as a delivery, so a pending reviewer meets the
        pointer and the withheld title where the human reads the prose.

        Args:
            text: The record as rendered for the human.
            reader: The seat it is delivered to; the human gets `text` unchanged.

        Returns:
            The record with withheld quotations and titles replaced.
        """
        if reader == HUMAN:
            return text
        tasks = self.tasks(include_finished=True)
        # Only the entries the record can quote or name are worth judging: the posts
        # its address lines number and the posts that opened a task it names.
        seqs = catchup_mod.quoted_seqs(text) | {t.seq for t in tasks if t.title in text}
        judged, verdicts = self._review_view(reader)
        shown = {
            seq: self._blind_entry(self._entries[seq - 1], reader, judged, verdicts)
            for seq in seqs
            if 1 <= seq <= len(self._entries)
            and self._entries[seq - 1].kind is not Kind.SYSTEM
        }
        pointers = {
            seq: e.text
            for seq, e in shown.items()
            if e.text != self._entries[seq - 1].text
        }
        titles = [
            (t, str(opened.get("title", "")))
            for t in tasks
            if t.seq in shown
            for opened in shown[t.seq].tasks
            if opened.get("id") == t.id and opened.get("title") != t.title
        ]
        return catchup_mod.withhold(text, pointers, titles)

    def seconded_reviews(self, seq: int) -> tuple[str, ...]:
        """Returns the tasks on which the post at `seq` seconds an earlier verdict weakly.

        A verdict seconds when another seat already judged the same task on the same tip
        and the text cites no evidence of its own: a file and line or a repository path.
        Naming an entry number is not evidence here - it says where the first verdict
        lives, not what this seat checked. A first verdict on a tip has nothing to
        second, and a verdict that names what it read is not second-hand.
        """
        if not 1 <= seq <= len(self._entries):
            return ()
        entry = self._entries[seq - 1]
        if _SECONDING_EVIDENCE.search(entry.text):
            return ()
        seconded: list[str] = []
        for update in _review_verdicts(entry):
            task_id = str(update.get("id", ""))
            if task_id in seconded:
                continue
            prior = [
                e
                for e in self._entries[: seq - 1]
                if e.speaker != entry.speaker
                and any(
                    v.get("review")
                    and str(v.get("id", "")) == task_id
                    and _same_tip(str(v.get("tip", "")), str(update.get("tip", "")))
                    for v in e.task_updates
                )
            ]
            if prior:
                seconded.append(task_id)
        return tuple(seconded)

    def unnamed_claimants(self, seq: int) -> tuple[tuple[str, str], ...]:
        """Returns the (task, claimant) pairs the post at `seq` reviewed without naming.

        A verdict that does not @-name the claimant reaches that seat as nothing: a
        mention is the hub's only delivery signal, and a name written in prose is not
        one (docs/notes/meta-log.md, row 75). A post with no verdicts, a task with no
        claimant, the claimant's own verdict, and a claimant already mentioned are all
        silent.

        Args:
            seq: Entry number of an accepted post.

        Returns:
            One pair per distinct unmentioned claimant, in the order the post's
            verdicts name their tasks.
        """
        if not 1 <= seq <= len(self._entries):
            return ()
        entry = self._entries[seq - 1]
        named = {str(m.get("name", "")) for m in entry.mentions}
        pairs: list[tuple[str, str]] = []
        for update in _review_verdicts(entry):
            task = self._tasks.get(str(update.get("id", "")))
            if task is None or not task.claimed_by or task.claimed_by == entry.speaker:
                continue
            if task.claimed_by in named:
                continue
            pair = (task.id, task.claimed_by)
            if pair not in pairs:
                pairs.append(pair)
        return tuple(pairs)

    def _append(
        self,
        speaker: str,
        kind: Kind,
        text: str,
        *,
        done: bool = False,
        event: dict[str, Any] | None = None,
        asks: tuple[str, ...] = (),
        closes: tuple[str, ...] = (),
        tasks: tuple[dict[str, Any], ...] = (),
        task_updates: tuple[dict[str, Any], ...] = (),
        to: str | None = None,
        catchup: bool = False,
        review: bool = False,
    ) -> Entry:
        """Creates the next entry, hands it to the sink, then adds it to memory.

        A private line, one with `to` set, changes no session state: it is not a turn, a
        pass, a vote or a ledger change, so it cannot move the token.

        Raises:
            Exception: Whatever the sink raises; the entry is then not added.
        """
        found = (
            mentions.resolve(text, [s.name for s in self._seats], HUMAN)
            if kind is not Kind.SYSTEM
            else []
        )
        entry = Entry(
            seq=self._last_seq() + 1,
            ts=format_ts(self._clock()),
            speaker=speaker,
            kind=kind,
            text=text,
            round=self._round,
            done=done,
            event=event,
            mentions=tuple(found),
            asks=asks,
            closes=closes,
            tasks=tasks,
            task_updates=task_updates,
            to=to,
            catchup=catchup,
            review=review,
        )
        self._sink(entry)
        self._entries.append(entry)
        if to is None:
            self._apply(entry)
        self._touch()
        if to is None:
            for seat in [s for s in self._seats if s.slip_review_owed]:
                seat.slip_review_owed = False
                self._record_slip_review(seat)
        return entry

    def _apply(self, entry: Entry) -> None:
        """Feeds one table-wide entry to the asks, ledger, lease, vote, turn and compaction trackers."""
        self._asks.apply(entry)
        self._compactions.apply(entry, self.limits.review_after_turns)
        self._releases.apply(entry)
        self._tasks.apply(entry)
        self._leases.apply(entry, self.limits.lease_s)
        self._vote.apply(entry)
        self._tally.apply(entry)
        self._apply_liveness(entry)
        self._apply_waiting(entry)

    def _apply_waiting(self, entry: Entry) -> None:
        """Updates the seats waiting for a message from one table-wide entry.

        A seat starts waiting on the event its pass records, and stops when anyone posts a
        message, which is speech and not a pass, or when it leaves.
        """
        ev = entry.event or {}
        if ev.get("type") == EV_WAIT_FOR_MESSAGE:
            self._waiting.add(ev["name"])
        elif entry.kind is Kind.MESSAGE:
            self._waiting.clear()
        elif ev.get("type") == "leave":
            self._waiting.discard(ev.get("name", ""))

    def _apply_liveness(self, entry: Entry) -> None:
        """Updates the set of disconnected seats from one table-wide entry.

        A seat joins the set on its disconnect event and leaves it on any event that shows
        it present again: a return after silence, a rejoin, a first call with a kept key,
        or leaving the session.
        """
        ev = entry.event or {}
        name = ev.get("name")
        if not isinstance(name, str):
            return
        if ev.get("type") == "disconnected":
            self._disconnected.add(name)
        elif ev.get("type") in ("reconnected", "rejoin", "key_kept", "join", "leave"):
            self._disconnected.discard(name)

    def _touch(self) -> None:
        """Marks that state changed, so the server wakes waiting callers."""
        self.version += 1

    def _page(self, first_seq: int, cap: int) -> tuple[list[Entry], int | None]:
        """Returns up to `cap` entries from `first_seq`, and where the next page starts."""
        page = self._entries[first_seq - 1 : first_seq - 1 + cap]
        after = first_seq + len(page)
        return page, (after if after <= self._last_seq() else None)

    def _last_seq(self) -> int:
        """Returns the sequence number of the newest entry, or zero when there is none."""
        return len(self._entries)

    def opened_tasks(self, seq: int) -> tuple[str, ...]:
        """Returns the task IDs opened in entry `seq`, in order, or empty when none."""
        if 1 <= seq <= len(self._entries):
            return tuple(t["id"] for t in self._entries[seq - 1].tasks if "id" in t)
        return ()

    def last_pause_seq(self, before_seq: int) -> int:
        """Returns the latest settled pause sequence number before a given entry.

        Args:
            before_seq: Exclusive upper bound on transcript entry numbers.

        Returns:
            The matching pause sequence number, or zero when none precedes the bound.
        """
        return catchup_mod.last_pause_seq(self._entries, before_seq=before_seq)

    def latest_return(self, name: str, before_seq: int) -> tuple[str, int] | None:
        """Returns the newest rejoin or kept-key event recorded for a participant.

        Args:
            name: Exact seat speaker name to look up.
            before_seq: Exclusive upper bound on transcript entry numbers.

        Returns:
            A pair of event type and sequence number, or empty when none exists.
        """
        for entry in reversed(self._entries):
            if entry.seq >= before_seq:
                continue
            event = entry.event or {}
            event_type = event.get("type")
            if (
                entry.kind is Kind.SYSTEM
                and event_type in ("rejoin", "key_kept")
                and event.get("name") == name
            ):
                return (str(event_type), entry.seq)
        return None

    def stretch_returns(self, name: str, before_seq: int) -> tuple[str, ...]:
        """Returns distinct seat return event types recorded since the latest settled pause.

        Planned restart pauses stop the hub only to reload code, so stretch recaps and
        work carry across them back to the latest non-restart pause.

        Args:
            name: Exact seat speaker name to inspect.
            before_seq: Exclusive upper bound on transcript entry numbers.

        Returns:
            Distinct return event types for the speaker after the latest pause and before the bound.
        """
        ignored = (*catchup_mod._TRANSIENT_PAUSES, messages.reason_restart_agreed())
        seen: dict[str, None] = {}
        for entry in reversed(self._entries):
            if entry.seq >= before_seq:
                continue
            event = entry.event or {}
            event_type = event.get("type")
            if (
                entry.kind is Kind.SYSTEM
                and event_type == "pause"
                and event.get("reason") not in ignored
            ):
                break
            if (
                entry.kind is Kind.SYSTEM
                and event_type in ("rejoin", "key_kept")
                and event.get("name") == name
            ):
                seen.setdefault(str(event_type), None)
        return tuple(seen)

    def task_facts(self) -> tuple[tuple[tuple[str, str], ...], tuple[tuple[str, int], ...]]:
        """Returns current task statuses and merge entry numbers from the ledger.

        Returns:
            A tuple containing all task-to-status pairs and all merged task-to-sequence
            pairs in ledger order.
        """
        tasks = self._tasks.listing(include_finished=True)
        statuses = tuple((t.id, t.status) for t in tasks)
        merged = tuple((t.id, t.updated_seq) for t in tasks if t.status == tasks_mod.MERGED)
        return statuses, merged

    def active_owns(self) -> tuple[str, ...]:
        """Returns every path currently declared on open, claimed, or pushed tasks."""
        return tuple(
            path
            for task in self._tasks.listing(include_finished=False)
            for path in task.owns
        )

    def participant_names(self) -> tuple[str, ...]:
        """Returns all active seat speaker names followed by the human moderator name."""
        return tuple(seat.name for seat in self._seats) + (HUMAN,)

    def _seat_by_name(self, name: str | None) -> Seat | None:
        """Finds a seat by participant name."""
        return next((s for s in self._seats if s.name == name), None)

    def _seat_by_key(self, key: str) -> Seat:
        """Finds the seat a key belongs to.

        Side effects:
            Records the time as the seat's `last_seen`, since every agent call passes here.
            The first call with a key kept through a planned restart, or the first call of a
            seat marked disconnected, records the seat as back and resumes a session paused
            for want of a speaker.

        Raises:
            Refusal: No seat has this key; names a replacing join timestamp from this
                process or the hub restart timestamp when applicable.
        """
        for seat in self._seats:
            if seat.key and secrets.compare_digest(seat.key, key):
                returning = seat.last_seen is None
                previous = seat.last_seen
                seat.last_seen = self._clock()
                if not returning and seat.name in self._disconnected:
                    # The seat's next call after it was marked disconnected; the event
                    # takes it out of the set, and its return may be the speaker a
                    # pause was waiting for.
                    assert previous is not None
                    self._system(
                        messages.ev_reconnected(
                            seat.name, max(0, int(seat.last_seen - previous))
                        ),
                        {"type": "reconnected", "name": seat.name},
                    )
                    self._resume_if_idle_paused()
                if returning:
                    # The first call with a key kept through a planned restart: the seat is
                    # back without joining, so record that and resume as a rejoin would.
                    self._system(
                        messages.ev_key_kept(seat.name),
                        {"type": "key_kept", "name": seat.name},
                    )
                    self._resume_if_idle_paused()
                return seat
        replaced = self._replaced_keys.get(key)
        if replaced is not None:
            name, ts = replaced
            raise Refusal(messages.refuse_replaced_key(name, format_ts(ts)))
        reopened = format_ts(self._reopened_at) if self._reopened_at is not None else None
        raise Refusal(messages.refuse_bad_key(reopened))
