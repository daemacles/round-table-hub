"""Tracks which seats owe a review of their own recent posts, and which seat reviews them next.

A harness that summarises a seat's context can drop rules the seat was following. Jim asked
for a deterministic trigger: once a seat reports a compaction, it reviews its own posts after
holding the token a few more times, and the next seat reviews the same posts, since a seat
audits itself from the very context that lost the rule (transcript of 2026-12-06, entries
2756 and 2790; `docs/notes/grab-bag-plan.md`, item 6). A seat whose stumbles reach the
warning mark owes the same reviews at once, compaction or not (entry 2802).

Only public posts and passes count as the seat's turns: a private line to or from the human
is not a turn, so a seat answering `/msg` lines neither advances nor clears what it owes
(entry 2819). The book is derived from the transcript alone, like the asks and the ledger, so
a restored hub owes exactly the reviews the old one did.
"""

from dataclasses import dataclass, field

from roundtable.entry import Entry, Kind

# The event type of the system entry that records a reported compaction or a slip review.
EVENT = "compacted"


@dataclass
class _Report:
    """One seat's latest review trigger and the turns it has taken since.

    Attributes:
        since: Sequence number of the system entry recording the trigger; the seat's turns
            are counted after it.
        review_from: The review covers the seat's posts after this sequence number: `since`
            for a compaction, earlier for a slip, whose cause lies in posts already made.
        after: Turns the seat takes before its self-review; None means the session's
            `review_after_turns` limit.
        source: What triggered it: `hook` or `rejoin` for a compaction, `slip` for stumbles.
        posts: Sequence numbers of the seat's own posts and passes after `since`, oldest first.
        after_peer_turn: Whether any other seat has posted since the seat's post that made the
            peer review due, which means that seat's turn has come and gone.
    """

    since: int
    review_from: int
    after: int | None
    source: str
    posts: list[int] = field(default_factory=list)
    after_peer_turn: bool = False

    def wait(self, review_after_turns: int) -> int:
        """Returns the turns this report waits before the self-review."""
        return review_after_turns if self.after is None else self.after


class CompactionBook:
    """Each seat's latest review trigger, rebuilt from the entries it is fed.

    State: one report per seat name; a new trigger for the same seat replaces the old one.
    Lifecycle: fed every table-wide entry in order, live or replayed.
    Threading: none; the engine owns it and calls it under its own serialisation.
    """

    def __init__(self) -> None:
        """Starts with no seat owing a review."""
        self._reports: dict[str, _Report] = {}

    def apply(self, entry: Entry, review_after_turns: int) -> None:
        """Updates the reports from one entry.

        Args:
            entry: The next entry, in transcript order.
            review_after_turns: Turns a seat holds after a compaction before its review is
                due; the peer review falls due on the post after that.
        """
        event = entry.event or {}
        if entry.kind is Kind.SYSTEM and event.get("type") == EVENT:
            after = event.get("after")
            self._reports[str(event["name"])] = _Report(
                since=entry.seq,
                review_from=int(event.get("review_from", entry.seq)),
                after=None if after is None else int(after),
                source=str(event.get("source", "hook")),
            )
            return
        if entry.kind not in (Kind.MESSAGE, Kind.PASS) or entry.to:
            return
        for name, report in self._reports.items():
            if entry.speaker == name:
                report.posts.append(entry.seq)
            elif len(report.posts) > report.wait(review_after_turns):
                report.after_peer_turn = True

    def unchanged_since(self, name: str) -> int | None:
        """Returns the seat's latest trigger when it has not posted since, else None.

        A second report before the seat has posted again is the same compaction seen twice,
        such as two hooks in one harness firing for it.

        Args:
            name: The seat.
        """
        report = self._reports.get(name)
        return report.since if report is not None and not report.posts else None

    def self_review_due(
        self, name: str, review_after_turns: int
    ) -> tuple[int, str] | None:
        """Says whether this seat's current turn is the one that carries its self-review.

        Args:
            name: The seat whose turn it is.
            review_after_turns: As for `apply`.

        Returns:
            The sequence number the review starts after and what triggered it, or None when
            no review is due.
        """
        report = self._reports.get(name)
        if report is None or len(report.posts) != report.wait(review_after_turns):
            return None
        return report.review_from, report.source

    def peer_reviews_due(
        self, name: str, review_after_turns: int
    ) -> list[tuple[str, int, str]]:
        """Lists the other seats whose posts this seat's current turn should review.

        The first other seat to hold the token after a seat has taken its self-review turn
        is that seat's reviewer.

        Args:
            name: The seat whose turn it is.
            review_after_turns: As for `apply`.

        Returns:
            Each reviewed seat's name, the sequence number its review starts after and what
            triggered it, in the order the seats were reported; empty when this seat owes no
            peer review.
        """
        return [
            (other, report.review_from, report.source)
            for other, report in self._reports.items()
            if other != name
            and len(report.posts) > report.wait(review_after_turns)
            and not report.after_peer_turn
        ]
