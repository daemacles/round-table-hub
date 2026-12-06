"""The lease book: which transcript entries start, end and keep a heads-down lease.

The engine and a restore both feed the book through `LeaseBook.apply`, so these
tests pin what each kind of entry does to it. `tests/test_replay_equivalence.py`
checks that a live engine and a restored one agree; these check the shared
rules themselves, which an equivalence test cannot see (#1982).
"""

from typing import Any

from roundtable.entry import HUB, Entry, Kind, format_ts
from roundtable.leases import LeaseBook

# A fixed instant for entry timestamps, in Unix-epoch seconds.
T0 = 1_800_000_000.0


def entry(
    kind: Kind, speaker: str = HUB, event: dict[str, Any] | None = None, at: float = T0
) -> Entry:
    """Builds a transcript entry with only the fields the book reads."""
    return Entry(1, format_ts(at), speaker, kind, "x", 1, event=event)


def start(name: str, task: str | None, **extra: Any) -> Entry:
    """Builds the system entry that records a seat going heads down."""
    return entry(Kind.SYSTEM, event={"type": "heads_down", "name": name, "task": task, **extra})


def test_a_start_records_its_end_time_and_its_entry_time() -> None:
    book = LeaseBook()
    book.apply(start("a", "T1", until=T0 + 600), lease_s=60)
    lease = book.get("a")
    assert lease is not None
    assert (lease.task, lease.started, lease.until) == ("T1", T0, T0 + 600)


def test_a_start_from_before_events_carried_an_end_falls_back_to_the_lease_length() -> None:
    # Transcripts written before the end time was recorded must still restore.
    book = LeaseBook()
    book.apply(start("a", "T1"), lease_s=60)
    lease = book.get("a")
    assert lease is not None and lease.until == T0 + 60


def test_end_and_lapse_events_end_the_lease() -> None:
    for kind in ("heads_down_end", "lease_expired"):
        book = LeaseBook()
        book.apply(start("a", "T1", until=T0 + 600), lease_s=60)
        book.apply(entry(Kind.SYSTEM, event={"type": kind, "name": "a", "task": "T1"}), 60)
        assert "a" not in book, kind


def test_speaking_ends_only_the_speakers_own_lease() -> None:
    for kind in (Kind.MESSAGE, Kind.PASS):
        book = LeaseBook()
        book.apply(start("a", "T1", until=T0 + 600), lease_s=60)
        book.apply(start("b", "T2", until=T0 + 600), lease_s=60)
        book.apply(entry(kind, speaker="a"), lease_s=60)
        assert "a" not in book, kind
        assert "b" in book, kind


def test_a_second_start_replaces_the_seats_lease() -> None:
    book = LeaseBook()
    book.apply(start("a", "T1", until=T0 + 600), lease_s=60)
    book.apply(start("a", "T2", until=T0 + 900), lease_s=60)
    lease = book.get("a")
    assert lease is not None and (lease.task, lease.until) == ("T2", T0 + 900)
    assert len(book) == 1


def test_other_system_events_leave_the_book_alone() -> None:
    book = LeaseBook()
    book.apply(start("a", "T1", until=T0 + 600), lease_s=60)
    book.apply(entry(Kind.SYSTEM, event={"type": "reopen"}), lease_s=60)
    book.apply(entry(Kind.SYSTEM), lease_s=60)
    assert list(book) == ["a"]


def test_auto_heads_down_lease_tracks_auto_flag_none_task_and_seq() -> None:
    book = LeaseBook()
    ev = Entry(
        7,
        format_ts(T0),
        HUB,
        Kind.SYSTEM,
        "a auto heads down",
        1,
        event={"type": "heads_down", "name": "a", "task": None, "until": T0 + 600, "auto": True},
    )
    book.apply(ev, lease_s=60)
    lease = book.get("a")
    assert lease is not None
    assert (lease.task, lease.auto, lease.seq, lease.until) == (None, True, 7, T0 + 600)
    book.apply(
        entry(Kind.SYSTEM, event={"type": "heads_down_end", "name": "a", "task": None}),
        lease_s=60,
    )
    assert "a" not in book
