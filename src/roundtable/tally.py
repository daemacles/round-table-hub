"""What each seat did in the current round, rebuilt from the transcript as it changes live.

The round-end rules read this tally: a round where every seat passed pauses the session,
and one where every seat voted done pauses it as finished. The engine used to keep the
tally by hand in each live path and re-implement the same rules in `Engine.restore`,
whose comment promised they matched (docs/changes/refactor-brief-1.md, step 2). Now
both feed the entries through `RoundTally.apply`.
"""

from dataclasses import dataclass, field

from roundtable.entry import HUB, Entry, Kind

# Hub events that use up the named seat's turn without a post.
_TURN_EVENTS = frozenset({"timeout", "skip"})

# A hub event older transcripts carry: a change of goal, which started the votes afresh.
_GOAL_EVENT = "goal"


@dataclass
class RoundTally:
    """The seats that took their turn, passed, and voted done in one round.

    Attributes:
        human: The human's speaker name, whose messages cancel passes.
        round: The round tallied; an entry from a later round starts a new tally.
        passed: Seats that passed this round, since the last human message.
        done: Seats that voted the work finished this round.
        took_turn: Seats whose turn this round is used up, by a post, a pass, a skip or a
            timeout.

    Not thread-safe; the engine serializes access.
    """

    human: str
    round: int = 0
    passed: set[str] = field(default_factory=set)
    done: set[str] = field(default_factory=set)
    took_turn: set[str] = field(default_factory=set)

    def begin(self, round_: int) -> None:
        """Starts the tally for a round that has no entries yet; repeating it changes nothing.

        The engine moves to the next round before writing any entry in it, and reads the
        tally in between, so the change of round cannot wait for an entry.

        Args:
            round_: The round now under way.
        """
        if round_ != self.round:
            self.round = round_
            self.passed.clear()
            self.done.clear()
            self.took_turn.clear()

    def apply(self, entry: Entry) -> None:
        """Updates the tally from one transcript entry, written live or replayed.

        Args:
            entry: Any entry. One from a later round first starts a new tally. A seat's
                post or pass uses its turn, a pass also counts as passing, and a done
                vote counts as done; a skip or timeout uses the named seat's turn; a
                human message cancels the passes before it; an old goal change cancels
                passes and done votes. Every other entry is ignored.
        """
        if entry.round > self.round:
            self.begin(entry.round)
        event = entry.event or {}
        kind = event.get("type")
        if entry.kind is Kind.SYSTEM:
            if kind in _TURN_EVENTS:
                self.took_turn.add(event["name"])
            elif kind == _GOAL_EVENT:
                self.passed.clear()
                self.done.clear()
        elif entry.speaker == self.human:
            self.passed.clear()
        elif entry.speaker != HUB:
            self.took_turn.add(entry.speaker)
            if entry.kind is Kind.PASS:
                self.passed.add(entry.speaker)
            if entry.done:
                self.done.add(entry.speaker)
