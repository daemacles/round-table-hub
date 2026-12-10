"""Sorts each transcript entry into one of three channels, so a reader can filter them.

Jim asked for task and work coordination to be kept apart from design and reporting
(transcript of 2026-12-07, entry 5684, item 4). The seats agreed that the hub should
derive the channel from fields every entry already records, rather than have seats tag
their posts, and Jim approved that design (entries 5694 and 5750). Because the channel
is computed and never stored, transcripts written before this module classify the same
way on restore as new ones, and nothing needs migrating.

The three channels:

- work: the task ledger and the human's asks - posts that open or change tasks or asks,
  and the hub events that release, assign, cancel, merge or lease tasks, or close and
  reopen asks.
- ops: running the hub itself - restarts, pauses, turn timeouts, joins, compaction
  notices, catch-ups, the compaction self-reviews and peer reviews seats post when the
  hub asks for them (Jim, entry 6058), and every other hub event.
- discussion: everything the seats and the human say that changes no ledger, which is
  most design, analysis and reporting.

A post that both changes a task and argues a design goes to work, so a reader who
watches only work never misses a change to the ledger (entry 5694, rule 1).
"""

from enum import StrEnum

from roundtable import asks, compaction, failover, leases, restart_vote
from roundtable.entry import Entry, Kind


class Channel(StrEnum):
    """The three channels an entry can belong to, by the name readers filter on."""

    WORK = "work"
    OPS = "ops"
    DISCUSSION = "discussion"


# Hub event types that record a change to the task ledger, a heads-down lease on a task,
# or a change to the human's asks. Every other hub event belongs to ops.
WORK_EVENTS = frozenset(
    {
        failover.EVENT,
        failover.EVENT_RELEASED,
        failover.EVENT_ASSIGNED,
        "task_cancelled",
        "tasks_merged",
        leases.EV_START,
        "heads_down_end",
        "lease_expired",
        asks.EV_CLOSED,
        asks.EV_REOPENED,
    }
)

# Hub event types named here only so a test can show each is meant to be ops rather than
# an oversight; `classify` sends any hub event outside the work set to ops regardless.
OPS_EVENTS = frozenset(
    {
        "session_start",
        "start",
        "goal",
        "focus",
        "end",
        "join",
        "leave",
        "rejoin",
        "reconnected",
        "disconnected",
        "key_kept",
        "set",
        "pause",
        "resume",
        "round_first",
        "skip",
        "timeout",
        "timeout_skip",
        "timeout_rejoin",
        "stop",
        "long_post",
        "catchup",
        "wait_for_message",
        compaction.EVENT,
        restart_vote.EV_PROPOSED,
        restart_vote.EV_ACCEPTED,
        restart_vote.EV_CANCELLED,
        restart_vote.EV_SCHEDULED,
        restart_vote.EV_AGREED,
        restart_vote.EV_REOPEN,
        restart_vote.EV_ALLOWED,
    }
)


def classify(entry: Entry) -> Channel:
    """Says which channel a transcript entry belongs to.

    The answer depends only on the entry itself, so the same entry gets the same channel
    live, on restore and in any reader.

    Args:
        entry: Any transcript entry, including a private line.

    Returns:
        Work for a post or human line that opens or changes tasks or asks, and for a
        hub event in `WORK_EVENTS`. Ops for a catch-up pass, for a post made on a turn
        the hub asked to carry a compaction review, and for every other hub event,
        including event types added after this module, which default to ops.
        Discussion for every other message or pass.
    """
    if entry.kind is Kind.SYSTEM:
        kind = (entry.event or {}).get("type")
        return Channel.WORK if kind in WORK_EVENTS else Channel.OPS
    if entry.tasks or entry.task_updates or entry.asks or entry.closes:
        return Channel.WORK
    if entry.catchup or entry.review:
        return Channel.OPS
    return Channel.DISCUSSION


def parse(names: list[str] | None) -> frozenset[Channel] | None:
    """Reads a reader's channel filter from its names.

    Args:
        names: Channel names as a reader typed them, in any letter case. `None` or an
            empty list means no filter.

    Returns:
        The set of channels to keep, or `None` to keep every entry.

    Raises:
        ValueError: A name is not one of the three channels; the message lists the valid
            names.
    """
    if not names:
        return None
    chosen = set()
    for name in names:
        try:
            chosen.add(Channel(name.strip().lower()))
        except ValueError:
            valid = ", ".join(c.value for c in Channel)
            raise ValueError(f"unknown channel {name!r}; use one of {valid}") from None
    return frozenset(chosen)
