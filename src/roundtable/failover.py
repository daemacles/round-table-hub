"""Remembers tasks the hub released from a silent seat, until the seat is told.

A seat that holds claimed work and stops calling the hub for `failover_grace_s` loses
the claims, so a dropped seat cannot stall the table or hold a restart vote (Jim,
transcript of 2026-12-06, entry 2756; `docs/notes/grab-bag-plan.md`, item 3;
the grace default's argument is the commit message of `c29810e`). The release is visible
to everyone as a hub entry, but the silent seat by definition missed the moment; this
book carries the note to its next turn, so two seats never work one branch unaware of
each other.

Like the other books, it changes only by applying transcript entries, live and replayed,
so a restored hub still owes the note it owed before.
"""

from dataclasses import dataclass

from roundtable.entry import Entry, Kind

# The hub event types that record a release or reassignment; the engine writes them,
# and the book tracks pending notices for the seat that lost ownership.
EVENT = "tasks_released"
EVENT_RELEASED = "task_released"
EVENT_ASSIGNED = "task_assigned"


@dataclass
class Release:
    """One loss of task ownership for one seat, pending a notice on its next turn.

    Attributes:
        tasks: Task ids lost or reassigned, in event order without duplicates.
        seq: Sequence number of the newest hub entry recording the change.
        reason: Trigger name, such as `silent`, `human`, or `vote`.
        new_owner: Seat that received the task on human reassignment, or `None` on release.
    """

    tasks: list[str]
    seq: int
    reason: str = "silent"
    new_owner: str | None = None


class ReleaseBook:
    """The latest pending notice per seat that lost ownership, rebuilt from entries.

    State: at most one pending release or reassignment record per seat name.
    Lifecycle: fed every entry in order, live or replayed. A public post or pass by the
    seat clears its note, because that turn carried it; private lines do not, since they
    deliver no turn (the stated rule from entry 2819).
    Threading: none; the engine owns it and calls it under its own serialisation.
    """

    def __init__(self) -> None:
        """Starts with no release owed to any seat."""
        self._pending: dict[str, Release] = {}

    def apply(self, entry: Entry) -> None:
        """Updates the pending notices from one entry.

        Args:
            entry: The next entry, in transcript order.
        """
        if entry.kind in (Kind.MESSAGE, Kind.PASS) and not entry.to:
            self._pending.pop(entry.speaker, None)
            return
        event = entry.event or {}
        if entry.kind is not Kind.SYSTEM:
            return
        kind = event.get("type")
        if kind == EVENT:
            self._pending[str(event["name"])] = Release(
                tasks=[str(t) for t in event.get("tasks", ())],
                seq=entry.seq,
                reason="silent",
                new_owner=None,
            )
            return
        if kind in (EVENT_RELEASED, EVENT_ASSIGNED):
            prev = event.get("from")
            task_id = event.get("id")
            if not isinstance(prev, str) or not prev or not task_id:
                return
            reason = str(event.get("by") or "human")
            new_owner = event.get("to")
            prior = self._pending.get(prev)
            merged_ids = list(prior.tasks) if prior is not None else []
            if str(task_id) not in merged_ids:
                merged_ids.append(str(task_id))
            self._pending[prev] = Release(
                tasks=merged_ids,
                seq=entry.seq,
                reason=reason,
                new_owner=str(new_owner) if isinstance(new_owner, str) else None,
            )

    def pending(self, name: str) -> Release | None:
        """Returns the release this seat has not yet been told about, or None."""
        return self._pending.get(name)
