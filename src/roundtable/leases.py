"""Heads-down leases, rebuilt from the transcript the same way they change live.

A lease is a seat's leave from the rotation while it works on a claimed task, while
it reviews a pushed task, while it reads up to answer a question, while the hub moves
it aside on a slow turn, or while its merge run lands work. The engine records each start, end and lapse as a system entry,
and the book changes only by applying those entries, both as they are written and when
a restart replays the transcript. Before this module the engine changed leases directly
and restored them only from the snapshot an agreed restart records, so a hub
that stopped without a vote came back with none (docs/changes/refactor-brief-1.md,
"The one new finding"; `tests/test_replay_equivalence.py`).

One change is not recorded: a renewal by `heartbeat` moves a lease's end without
writing an entry, so as not to add a line to every seat's delivery on each
renewal. A replay therefore restores a renewed lease to the end its last start
recorded, which can be earlier than the live one; an agreed restart's snapshot
still carries the renewed end exactly.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime

from roundtable.entry import Entry, Kind

# Event types that start a lease, and that end one.
EV_START = "heads_down"
EV_ENDS = frozenset({"heads_down_end", "lease_expired", "tasks_released", "leave"})


@dataclass
class Lease:
    """A heads-down seat's leave from the rotation.

    Attributes:
        task: The task being worked on, or `None` for a question, an automatic or a
            landing lease.
        started: When the lease began, in Unix-epoch seconds; renewals cannot extend it past
            this plus the `lease_max_s` limit.
        until: When the lease lapses unless ended earlier, in Unix-epoch seconds.
        auto: True when the hub started this lease automatically on a slow turn.
        landing: True when a merge run started this lease for the length of the run;
            see `Engine.landing`.
        review: True when a non-owner seat took this lease to review a pushed task.
        seq: Transcript sequence number of the entry that started this lease.
        reason: What a lease that names no task is for, such as answering a question,
            as the seat wrote it; `None` for every other lease.
    """

    task: str | None
    started: float
    until: float
    auto: bool = False
    seq: int = 0
    landing: bool = False
    review: bool = False
    reason: str | None = None


class LeaseBook:
    """The running leases, by seat name.

    State changes through `apply`, which the engine calls for every entry it writes and
    every entry a restore replays, plus two direct changes that write no entry: `renew`
    and `load`. Not thread-safe; the engine serializes access.
    """

    def __init__(self) -> None:
        """Starts an empty book; a restore fills it by replaying the transcript."""
        self._by_name: dict[str, Lease] = {}
        # Seats that just returned cleanly from a non-automatic heads-down spell or landing
        # and qualify for return grace on their next turn until they post, time out, or
        # start another spell.
        self._return_grace: set[str] = set()

    def apply(self, entry: Entry, lease_s: float) -> None:
        """Updates the book from one transcript entry, written live or replayed.

        Args:
            entry: Any entry. A post or pass ends its speaker's lease; lease start, end
                and lapse events change the book; every other entry is ignored.
            lease_s: The lease length in seconds, used only for a start event written
                before events carried their end time.
        """
        if entry.kind in (Kind.MESSAGE, Kind.PASS):
            # Speaking ends a seat's heads-down spell and consumes any return grace; a spell
            # the same post asks for starts in a later entry.
            self._by_name.pop(entry.speaker, None)
            self._return_grace.discard(entry.speaker)
            return
        event = entry.event or {}
        kind = event.get("type")
        if kind == EV_START:
            name = event["name"]
            self._return_grace.discard(name)
            started = datetime.fromisoformat(entry.ts).timestamp()
            until = event.get("until", started + lease_s)
            self._by_name[name] = Lease(
                event.get("task"),
                started,
                until,
                auto=bool(event.get("auto", False)),
                seq=entry.seq,
                landing=bool(event.get("landing", False)),
                review=bool(event.get("review", False)),
                reason=event.get("reason"),
            )
        elif kind in EV_ENDS:
            name = event["name"]
            prev = self._by_name.pop(name, None)
            if kind == "heads_down_end" and prev is not None and not prev.auto:
                self._return_grace.add(name)
            else:
                self._return_grace.discard(name)
        elif kind == "timeout":
            self._return_grace.discard(event["name"])
        elif kind in ("task_released", "task_assigned"):
            prev = event.get("from")
            task_id = event.get("id")
            if isinstance(prev, str) and task_id:
                lease = self._by_name.get(prev)
                if lease is not None and lease.task == task_id:
                    self._by_name.pop(prev, None)

    def renew(self, name: str, until: float) -> None:
        """Moves a running lease's end, without a transcript entry; see the module notes.

        Args:
            name: A seat holding a lease.
            until: The new end, in Unix-epoch seconds.

        Raises:
            KeyError: The seat holds no lease.
        """
        self._by_name[name].until = until

    def load(self, name: str, lease: Lease) -> None:
        """Sets a lease from an agreed restart's snapshot, which carries renewals exactly."""
        self._return_grace.discard(name)
        self._by_name[name] = lease

    def has_return_grace(self, name: str) -> bool:
        """Reports whether the named seat holds return grace for its next turn.

        Args:
            name: Seat name to check.
        """
        return name in self._return_grace

    def get(self, name: str) -> Lease | None:
        """Returns a seat's running lease, or `None`."""
        return self._by_name.get(name)

    def items(self) -> list[tuple[str, Lease]]:
        """Returns every running lease with its seat name, as a list safe to change during."""
        return list(self._by_name.items())

    def __contains__(self, name: object) -> bool:
        """Says whether a seat holds a running lease."""
        return name in self._by_name

    def __iter__(self) -> Iterator[str]:
        """Iterates the names of seats holding a lease, over a copy safe to change during."""
        return iter(list(self._by_name))

    def __len__(self) -> int:
        """Returns how many seats hold a running lease."""
        return len(self._by_name)
