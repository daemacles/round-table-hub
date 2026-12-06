"""Remembers tasks the hub released from a silent seat, until the seat is told.

A seat that holds claimed work and stops calling the hub for `failover_grace_s` loses
the claims, so a dropped seat cannot stall the table or hold a restart vote (Jim,
transcript of 2026-12-06, entries 2756 and 2802; `docs/notes/grab-bag-plan.md`, item 3;
the grace default's argument is the commit message of `c29810e`). The release is visible
to everyone as a hub entry, but the silent seat by definition missed the moment; this
book carries the note to its next turn, so two seats never work one branch unaware of
each other.

Like the other books, it changes only by applying transcript entries, live and replayed,
so a restored hub still owes the note it owed before.
"""

from dataclasses import dataclass

from roundtable.entry import Entry, Kind

# The hub event type that records a release; the engine writes it, the book reads it.
EVENT = "tasks_released"


@dataclass
class Release:
    """One release of tasks from one seat, pending a note to that seat.

    Attributes:
        tasks: Task ids the hub returned to open, in ledger order.
        seq: Sequence number of the hub entry recording the release.
    """

    tasks: list[str]
    seq: int


class ReleaseBook:
    """The latest unreleased-note per seat, rebuilt from the entries it is fed.

    State: at most one pending release per seat name; a new release replaces the old.
    Lifecycle: fed every entry in order, live or replayed. A public post or pass by the
    seat clears its note, because that turn carried it; private lines do not, since they
    deliver no turn (the stated rule from entry 2819).
    Threading: none; the engine owns it and calls it under its own serialisation.
    """

    def __init__(self) -> None:
        """Starts with no release owed to any seat."""
        self._pending: dict[str, Release] = {}

    def apply(self, entry: Entry) -> None:
        """Updates the notes from one entry.

        Args:
            entry: The next entry, in transcript order.
        """
        if entry.kind in (Kind.MESSAGE, Kind.PASS) and not entry.to:
            self._pending.pop(entry.speaker, None)
            return
        event = entry.event or {}
        if entry.kind is Kind.SYSTEM and event.get("type") == EVENT:
            self._pending[str(event["name"])] = Release(
                tasks=[str(t) for t in event.get("tasks", ())], seq=entry.seq
            )

    def pending(self, name: str) -> Release | None:
        """Returns the release this seat has not yet been told about, or None."""
        return self._pending.get(name)
