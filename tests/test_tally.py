"""The round tally: which transcript entries use a seat's turn, count a pass, or count done.

The engine and a restore both feed the tally through `RoundTally.apply`, so these tests
pin the shared rules, which `tests/test_replay_equivalence.py` cannot see: a mistake in
them makes the live engine and the restore wrong in the same way (#1982).
"""

from typing import Any

from roundtable.entry import HUB, Entry, Kind
from roundtable.tally import RoundTally

# The human's speaker name as the tests give it to the tally.
HUMAN = "jim"


def entry(
    speaker: str, kind: Kind, round_: int = 1, done: bool = False, event: Any = None
) -> Entry:
    """Builds a transcript entry with only the fields the tally reads."""
    text = "" if kind is Kind.PASS else "x"
    return Entry(1, "2026-12-05T00:00:00Z", speaker, kind, text, round_, done, event)


def tallied(*entries: Entry) -> RoundTally:
    """Returns a fresh tally after applying the entries in order."""
    tally = RoundTally(HUMAN)
    for e in entries:
        tally.apply(e)
    return tally


def test_a_post_uses_the_turn_and_a_pass_and_a_done_vote_count_as_well() -> None:
    tally = tallied(
        entry("a", Kind.MESSAGE),
        entry("b", Kind.PASS),
        entry("c", Kind.PASS, done=True),
    )
    assert tally.took_turn == {"a", "b", "c"}
    assert tally.passed == {"b", "c"}
    assert tally.done == {"c"}


def test_a_skip_or_timeout_uses_the_named_seats_turn_only() -> None:
    tally = tallied(
        entry(HUB, Kind.SYSTEM, event={"type": "timeout", "name": "a"}),
        entry(HUB, Kind.SYSTEM, event={"type": "skip", "name": "b"}),
        entry(HUB, Kind.SYSTEM, event={"type": "heads_down", "name": "c", "task": "T1"}),
    )
    assert tally.took_turn == {"a", "b"}
    assert tally.passed == set() and tally.done == set()


def test_a_human_message_cancels_earlier_passes_but_not_done_votes() -> None:
    tally = tallied(
        entry("a", Kind.PASS, done=True),
        entry("b", Kind.PASS),
        entry(HUMAN, Kind.MESSAGE),
    )
    assert tally.passed == set()
    assert tally.done == {"a"}
    assert tally.took_turn == {"a", "b"}


def test_an_old_goal_change_cancels_passes_and_done_votes() -> None:
    tally = tallied(
        entry("a", Kind.PASS, done=True),
        entry(HUB, Kind.SYSTEM, event={"type": "goal", "goal": "new"}),
    )
    assert tally.passed == set() and tally.done == set()
    assert tally.took_turn == {"a"}


def test_a_later_round_starts_a_fresh_tally() -> None:
    tally = tallied(entry("a", Kind.PASS, done=True), entry("b", Kind.MESSAGE, round_=2))
    assert (tally.round, tally.took_turn, tally.passed, tally.done) == (2, {"b"}, set(), set())


def test_begin_clears_a_new_round_and_leaves_the_current_one_alone() -> None:
    tally = tallied(entry("a", Kind.PASS))
    tally.begin(1)
    assert tally.passed == {"a"}
    tally.begin(2)
    assert (tally.round, tally.took_turn, tally.passed) == (2, set(), set())
