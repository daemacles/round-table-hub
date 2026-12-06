"""Tracks which seats compacted their context and when each owes a review of its posts since.

A harness that summarises a seat's context can drop rules the seat was following. Jim asked
for a deterministic trigger: once a seat reports a compaction, it reviews its own posts after
holding the token a few more times, and the next seat reviews the same posts, since a seat
audits itself from the very context that lost the rule (transcript of 2026-12-06, entries
2756 and 2790; `docs/notes/grab-bag-plan.md`, item 6).

The book is derived from the transcript alone, like the asks and the ledger, so a restored
hub owes exactly the reviews the old one did.
"""

from dataclasses import dataclass, field

from roundtable.entry import Entry, Kind

# The event type of the system entry that records a reported compaction.
EVENT = "compacted"


@dataclass
class _Report:
    """One seat's latest reported compaction and the turns it has taken since.

    Attributes:
        since: Sequence number of the system entry recording the report; the review covers
            the seat's posts after it.
        posts: Sequence numbers of the seat's own posts and passes after `since`, oldest first.
        after_peer_turn: Whether any other seat has posted since the seat's post that made the
            peer review due, which means that seat's turn has come and gone.
    """

    since: int
    posts: list[int] = field(default_factory=list)
    after_peer_turn: bool = False


class CompactionBook:
    """Each seat's latest reported compaction, rebuilt from the entries it is fed.

    State: one report per seat name; a new report for the same seat replaces the old one.
    Lifecycle: fed every table-wide entry in order, live or replayed.
    Threading: none; the engine owns it and calls it under its own serialisation.
    """

    def __init__(self) -> None:
        """Starts with no seat having reported a compaction."""
        self._reports: dict[str, _Report] = {}

    def apply(self, entry: Entry, review_after_turns: int) -> None:
        """Updates the reports from one entry.

        Args:
            entry: The next entry, in transcript order.
            review_after_turns: Turns a seat holds after its report before its review is
                due; the peer review falls due on the post after that.
        """
        event = entry.event or {}
        if entry.kind is Kind.SYSTEM and event.get("type") == EVENT:
            self._reports[str(event["name"])] = _Report(since=entry.seq)
            return
        if entry.kind not in (Kind.MESSAGE, Kind.PASS) or entry.to:
            return
        for name, report in self._reports.items():
            if entry.speaker == name:
                report.posts.append(entry.seq)
            elif len(report.posts) > review_after_turns:
                report.after_peer_turn = True

    def unchanged_since(self, name: str) -> int | None:
        """Returns the seat's latest report when it has not posted since, else None.

        A second report before the seat has posted again is the same compaction seen twice,
        such as two hooks in one harness firing for it.

        Args:
            name: The seat.
        """
        report = self._reports.get(name)
        return report.since if report is not None and not report.posts else None

    def self_review_due(self, name: str, review_after_turns: int) -> int | None:
        """Says whether this seat's current turn is the one that carries its self-review.

        Args:
            name: The seat whose turn it is.
            review_after_turns: As for `apply`.

        Returns:
            The sequence number the review starts after, or None when no review is due.
        """
        report = self._reports.get(name)
        if report is None or len(report.posts) != review_after_turns:
            return None
        return report.since

    def peer_review_due(
        self, name: str, review_after_turns: int
    ) -> tuple[str, int] | None:
        """Says whether this seat's current turn carries a peer review of another seat.

        The first other seat to hold the token after the compacted seat has taken its
        self-review turn is the reviewer.

        Args:
            name: The seat whose turn it is.
            review_after_turns: As for `apply`.

        Returns:
            The compacted seat's name and the sequence number its review starts after, or
            None when this seat owes no peer review.
        """
        for other, report in self._reports.items():
            if (
                other != name
                and len(report.posts) > review_after_turns
                and not report.after_peer_turn
            ):
                return other, report.since
        return None
