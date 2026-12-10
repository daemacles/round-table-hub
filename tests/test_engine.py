"""Floor-control rules, tested on the engine alone with a fake clock and an in-memory sink.

Covers acceptance tests 1 to 7 of docs/plans/SPEC.md at the engine level, plus the rules around
them: one post per turn, passes and done votes, checkpoints, skips, leaves, late joins,
rejoining, limit changes and restoring a session from its transcript. Acceptance test 8,
durability across a real crash, is in test_durability.py.
"""

import asyncio
import random

import pytest

from roundtable.console import Console
from roundtable.engine import HUMAN, Engine, Refusal, State, TurnStatus
from roundtable.entry import HUB, Entry, Kind
from roundtable.limits import Limits
from roundtable.server import Hub


class FakeClock:
    """A clock that only moves when the test advances it, in seconds."""

    def __init__(self, start: float = 1_800_000_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def make(**limit_overrides: object) -> tuple[Engine, list[Entry], FakeClock]:
    """Builds an engine whose sink collects entries into a list the test can inspect."""
    stored: list[Entry] = []
    clock = FakeClock()
    # Seat order unless a test asks otherwise, so turn sequences are predictable.
    limit_overrides.setdefault("random_first", False)
    engine = Engine(Limits(**limit_overrides), sink=stored.append, clock=clock)
    return engine, stored, clock


def seated(
    n: int = 2, **limit_overrides: object
) -> tuple[Engine, list[Entry], FakeClock, list[str]]:
    """Builds an engine with n agents named a, b, c and so on joined, not yet started."""
    engine, stored, clock = make(**limit_overrides)
    keys = [engine.join(chr(ord("a") + i), f"agent {i}").key for i in range(n)]
    return engine, stored, clock, keys


def events(stored: list[Entry], kind: str) -> list[Entry]:
    """Returns the system entries of one event type."""
    return [e for e in stored if e.event and e.event["type"] == kind]


# ----- Acceptance 1: join ---------------------------------------------------------------------


def test_join_lists_roster_in_seat_order() -> None:
    engine, stored, _ = make()
    first = engine.join("claude", "Claude Code")
    second = engine.join("gemini", "Antigravity")
    assert (first.seat, second.seat) == (1, 2)
    assert second.roster == [("claude", "Claude Code"), ("gemini", "Antigravity")]
    assert [r["name"] for r in engine.status().roster] == ["claude", "gemini"]
    assert len(events(stored, "join")) == 2


def test_join_refuses_reserved_names_and_full_session() -> None:
    engine, _, _ = make(max_seats=2)
    for name in (HUMAN, HUB, "  "):
        with pytest.raises(Refusal):
            engine.join(name, "x")
    engine.join("a", "x")
    engine.join("b", "x")
    with pytest.raises(Refusal, match="seats are taken"):
        engine.join("c", "x")


def test_rejoin_reclaims_seat_and_invalidates_old_key() -> None:
    engine, stored, _, keys = seated(2)
    again = engine.join("a", "agent 0 reconnected")
    assert again.rejoined and again.seat == 1 and again.key != keys[0]
    with pytest.raises(Refusal, match="key is not recognized"):
        engine.status_for(keys[0])
    assert engine.status_for(again.key) is TurnStatus.WAITING
    assert len(events(stored, "rejoin")) == 1


def test_join_returns_one_page_and_points_to_the_rest() -> None:
    engine, _, _ = make(history_page=3)
    # Session start plus four joins makes five entries before the rejoin below.
    for i in range(4):
        engine.join(f"n{i}", "x")
    late = engine.join("n0", "rejoin", start_seq=1)
    assert [e.seq for e in late.entries] == [1, 2, 3]
    assert late.more_from == 4


def test_new_agent_on_a_long_transcript_gets_the_newest_page() -> None:
    # The first page used to be the oldest one, and the next wait jumped to the newest entry,
    # silently dropping everything between them.
    engine, _, _ = make(history_page=3, max_seats=8)
    for i in range(5):
        engine.join(f"n{i}", "x")
    last = engine.status().last_seq
    late = engine.join("late", "new")
    assert [e.seq for e in late.entries] == [last - 1, last, last + 1]
    assert late.skipped == (1, last - 2)
    assert late.more_from is None


def test_far_behind_rejoin_gets_the_newest_page_and_the_skipped_span() -> None:
    engine, _, _ = make(history_page=3, max_seats=8)
    engine.join("a", "x")
    seen = engine.status().last_seq
    for i in range(5):
        engine.join(f"n{i}", "x")
    again = engine.join("a", "rejoin")
    last = engine.status().last_seq
    assert [e.seq for e in again.entries] == [last - 2, last - 1, last]
    assert again.skipped == (seen + 1, last - 3)


def test_short_unread_stretch_skips_nothing() -> None:
    engine, _, _ = make(history_page=50)
    engine.join("a", "x")
    late = engine.join("b", "x")
    assert late.entries[0].seq == 1
    assert late.skipped is None


def test_rejoin_resends_only_entries_after_the_last_ones_delivered() -> None:
    # A reconnect should not refill the agent's context with history it already has.
    engine, _, _, (a, _b) = seated(2)
    engine.start("goal")
    engine.take_new(a)
    seen = engine.status().last_seq
    engine.post(a, "first")
    again = engine.join("a", "rejoin")
    assert again.entries[0].seq == seen + 1
    assert any(e.text == "first" for e in again.entries)


def test_rejoin_after_restore_starts_after_the_agents_last_post() -> None:
    # The transcript does not record deliveries, so a restored seat counts as having seen
    # everything up to its own latest post.
    engine, stored, clock, (a, _b) = seated(2)
    engine.start("goal")
    engine.post(a, "before restart")
    posted = next(e for e in stored if e.text == "before restart").seq
    engine.human_say("unseen by a")
    restored = Engine.restore(list(stored), Limits(), sink=stored.append, clock=clock)
    again = restored.join("a", "rejoin")
    assert again.entries[0].seq == posted + 1
    assert all(e.text != "before restart" for e in again.entries)


# ----- Acceptance 2: refusal ------------------------------------------------------------------


def test_out_of_turn_post_is_refused_names_holder_and_writes_nothing() -> None:
    engine, stored, _, (_a, b) = seated(2)
    engine.start("goal")
    before = len(stored)
    with pytest.raises(Refusal, match="a holds the token"):
        engine.post(b, "hello")
    assert len(stored) == before


def test_second_post_in_one_turn_is_refused() -> None:
    engine, _, _, (a, _b) = seated(2)
    engine.start("goal")
    engine.post(a, "one")
    with pytest.raises(Refusal, match="b holds the token"):
        engine.post(a, "two")


def test_oversized_post_is_refused_with_the_limit() -> None:
    engine, stored, _, (a, _b) = seated(2, max_message_chars=10)
    engine.start("goal")
    before = len(stored)
    with pytest.raises(Refusal, match="limit is 10"):
        engine.post(a, "x" * 11)
    assert len(stored) == before
    assert engine.status_for(a) is TurnStatus.YOUR_TURN


def test_empty_message_and_unknown_kind_are_refused() -> None:
    engine, _, _, (a, _b) = seated(2)
    engine.start("goal")
    with pytest.raises(Refusal):
        engine.post(a, "   ")
    with pytest.raises(Refusal):
        engine.post(a, "hi", kind="shout")
    engine.post(a, "", kind="pass")


# ----- Acceptance 3: alternation --------------------------------------------------------------


def test_two_agents_alternate_for_five_rounds() -> None:
    engine, stored, _, (a, b) = seated(2, max_rounds=5)
    engine.start("goal")
    for rnd in range(1, 6):
        for key, name in ((a, "a"), (b, "b")):
            assert engine.status_for(key) is TurnStatus.YOUR_TURN
            other = b if key == a else a
            assert engine.status_for(other) is TurnStatus.WAITING
            engine.post(key, f"{name} in round {rnd}")
    speech = [(e.speaker, e.round) for e in stored if e.kind is Kind.MESSAGE]
    assert speech == [(n, r) for r in range(1, 6) for n in ("a", "b")]
    assert engine.state is State.ENDED


def test_start_needs_two_agents_and_no_goal() -> None:
    engine, _, _ = make()
    engine.join("a", "x")
    with pytest.raises(Refusal, match="at least two"):
        engine.start()
    engine.join("b", "x")
    engine.start()
    assert engine.state is State.RUNNING
    with pytest.raises(Refusal):
        engine.start()


# ----- Acceptance 4: interjection -------------------------------------------------------------


def test_human_message_lands_at_once_without_changing_holder_or_deadline() -> None:
    engine, stored, clock, (a, b) = seated(2)
    engine.start("goal")
    engine.take_new(b)
    deadline = engine.next_deadline()
    clock.advance(5)
    assert engine.human_say("please consider X") is False
    assert (stored[-1].speaker, stored[-1].text) == (HUMAN, "please consider X")
    assert engine.status().holder == "a"
    assert engine.next_deadline() == deadline
    engine.post(a, "a speaks")
    tail = [(e.speaker, e.text) for e in stored[-2:]]
    assert tail == [(HUMAN, "please consider X"), ("a", "a speaks")]
    assert engine.status_for(b) is TurnStatus.YOUR_TURN
    assert [e.speaker for e in engine.take_new(b)] == [HUMAN, "a"]


def test_human_message_in_the_lobby_starts_the_session_once_two_agents_joined() -> None:
    # The human's messages replace /start (transcript of 2026-12-03, entry 374).
    engine, stored, _ = make()
    engine.join("a", "x")
    assert engine.human_say("hello from the lobby") is False
    assert stored[-1].speaker == HUMAN and engine.state is State.LOBBY
    engine.join("b", "x")
    assert engine.human_say("now begin") is False
    assert engine.state is State.RUNNING
    human = next(i for i, e in enumerate(stored) if e.text == "now begin")
    assert events(stored, "start")[0].seq > stored[human].seq


def test_human_message_while_paused_resumes() -> None:
    engine, _, _, (a, _b) = seated(2)
    engine.start()
    engine.pause()
    engine.post(a, "x")
    assert engine.state is State.PAUSED
    engine.human_say("carry on")
    assert engine.state is State.RUNNING


# ----- Acceptance 5: pause --------------------------------------------------------------------


def test_pause_waits_for_turn_end_and_resume_continues_with_next_seat() -> None:
    engine, _, _, (a, b) = seated(2)
    engine.start("goal")
    engine.pause()
    assert engine.status_for(a) is TurnStatus.YOUR_TURN
    engine.post(a, "finishing my turn")
    assert engine.state is State.PAUSED
    assert engine.status_for(b) is TurnStatus.PAUSED
    with pytest.raises(Refusal):
        engine.post(b, "sneaking in")
    engine.resume()
    assert engine.status_for(b) is TurnStatus.YOUR_TURN


def test_resume_before_turn_end_cancels_pending_pause() -> None:
    engine, _, _, (a, b) = seated(2)
    engine.start("goal")
    engine.pause()
    engine.resume()
    engine.post(a, "x")
    assert engine.state is State.RUNNING
    assert engine.status_for(b) is TurnStatus.YOUR_TURN


# ----- Acceptance 6: timeout ------------------------------------------------------------------


def test_silent_holder_times_out_and_token_moves_on() -> None:
    engine, stored, clock, (a, b) = seated(2, turn_timeout_s=60, auto_heads_down_s=0)
    engine.start("goal")
    clock.advance(59)
    engine.tick()
    assert engine.status_for(a) is TurnStatus.YOUR_TURN
    clock.advance(1)
    engine.tick()
    assert [e.event["name"] for e in events(stored, "timeout")] == ["a"]
    assert engine.status_for(b) is TurnStatus.YOUR_TURN


def test_repeated_timeouts_drop_the_seat_not_the_session() -> None:
    engine, stored, clock, (_a, b) = seated(2, turn_timeout_s=10, timeout_pause_after=2)
    engine.start("goal")
    clock.advance(10)
    engine.tick()
    engine.post(b, "b speaks")
    clock.advance(10)
    engine.tick()
    assert engine.state is State.RUNNING
    assert engine.status_for(b) is TurnStatus.YOUR_TURN
    assert [e.event["name"] for e in events(stored, "timeout_skip")] == ["a"]


def test_posting_resets_the_timeout_count() -> None:
    engine, _, clock, (a, b) = seated(2, turn_timeout_s=10, timeout_pause_after=2)
    engine.start("goal")
    clock.advance(10)
    engine.tick()
    engine.post(b, "b")
    engine.post(a, "a is back")
    engine.post(b, "b")
    clock.advance(10)
    engine.tick()
    assert engine.state is State.RUNNING


# ----- Acceptance 7: end ----------------------------------------------------------------------


def test_round_cap_ends_session_and_every_status_is_ended() -> None:
    engine, stored, _, (a, b) = seated(2, max_rounds=1)
    engine.start("goal")
    engine.post(a, "x")
    engine.post(b, "y")
    assert engine.state is State.ENDED
    assert engine.status_for(a) is TurnStatus.ENDED
    assert engine.status_for(b) is TurnStatus.ENDED
    assert "round cap" in events(stored, "end")[0].text
    with pytest.raises(Refusal):
        engine.post(a, "after the end")


def test_zero_round_cap_means_no_cap() -> None:
    engine, _, _, (a, b) = seated(2, max_rounds=0)
    engine.start("goal")
    for _ in range(30):
        engine.post(a, "x")
        engine.post(b, "y")
    assert engine.state is State.RUNNING


def test_human_end_records_messages_ahead_of_end_event() -> None:
    engine, stored, _, _ = seated(2)
    engine.start("goal")
    assert engine.human_say("last words") is False
    engine.end()
    assert [e.speaker for e in stored[-2:]] == [HUMAN, HUB]


# ----- Round-end rules ------------------------------------------------------------------------


def test_all_pass_round_pauses() -> None:
    engine, _, _, (a, b) = seated(2)
    engine.start("goal")
    engine.post(a, "", kind="pass")
    engine.post(b, "", kind="pass")
    assert engine.state is State.PAUSED
    assert "passed" in engine.status().pause_reason
    engine.resume()
    assert engine.status_for(a) is TurnStatus.YOUR_TURN
    assert engine.status().round == 2


def test_all_done_round_pauses_for_human_confirmation() -> None:
    engine, _, _, (a, b) = seated(2)
    engine.start("goal")
    engine.post(a, "I think we're done", done=True)
    engine.post(b, "", kind="pass", done=True)
    assert engine.state is State.PAUSED
    assert "/end" in engine.status().pause_reason


def test_partial_done_vote_does_not_pause() -> None:
    engine, _, _, (a, b) = seated(2)
    engine.start("goal")
    engine.post(a, "done", done=True)
    engine.post(b, "not yet")
    assert engine.state is State.RUNNING


def test_checkpoint_pauses_every_n_rounds() -> None:
    engine, _, _, (a, b) = seated(2, checkpoint_rounds=2)
    engine.start("goal")
    engine.post(a, "1")
    engine.post(b, "1")
    assert engine.state is State.RUNNING
    engine.post(a, "2")
    engine.post(b, "2")
    assert engine.state is State.PAUSED
    assert "checkpoint" in engine.status().pause_reason


# ----- Skips, leaves, late joins --------------------------------------------------------------


def test_skip_moves_token_without_counting_a_timeout() -> None:
    engine, stored, _, (_a, b) = seated(2)
    engine.start("goal")
    engine.skip()
    assert engine.status_for(b) is TurnStatus.YOUR_TURN
    assert events(stored, "skip") and not events(stored, "timeout")


def test_holder_leaving_ends_its_turn_now() -> None:
    engine, stored, _, (a, b, _c) = seated(3)
    engine.start("goal")
    engine.leave(a)
    assert engine.status_for(b) is TurnStatus.YOUR_TURN
    assert [r["name"] for r in engine.status().roster] == ["b", "c"]
    assert events(stored, "leave")[0].event["name"] == "a"


def test_non_holder_leaving_is_removed_at_next_boundary() -> None:
    engine, _, _, (a, b, c) = seated(3)
    engine.start("goal")
    engine.leave(b)
    assert [r["name"] for r in engine.status().roster] == ["a", "b", "c"]
    engine.post(a, "x")
    assert [r["name"] for r in engine.status().roster] == ["a", "c"]
    assert engine.status_for(c) is TurnStatus.YOUR_TURN


def test_late_joiner_enters_next_round_in_last_seat() -> None:
    engine, _, _, (a, b) = seated(2)
    engine.start("goal")
    late = engine.join("c", "late")
    assert late.seat == 3
    engine.post(a, "x")
    engine.post(b, "y")
    assert engine.status_for(a) is TurnStatus.YOUR_TURN
    engine.post(a, "x")
    engine.post(b, "y")
    assert engine.status_for(late.key) is TurnStatus.YOUR_TURN


def test_late_joiner_does_not_block_all_pass_in_its_first_round() -> None:
    engine, _, _, (a, b) = seated(2)
    engine.start("goal")
    engine.join("c", "late")
    engine.post(a, "", kind="pass")
    engine.post(b, "", kind="pass")
    assert engine.state is State.PAUSED


# ----- Limits and goal ------------------------------------------------------------------------


def test_set_limit_is_recorded_and_validated() -> None:
    engine, stored, _, _ = seated(2)
    assert engine.set_limit("max_rounds", "3") == 3
    assert events(stored, "set")[-1].event == {
        "type": "set",
        "name": "max_rounds",
        "value": 3,
    }
    for bad in (
        ("max_rounds", "-1"),
        ("max_seats", "6"),
        ("nope", "1"),
        ("turn_timeout_s", "abc"),
    ):
        with pytest.raises(Refusal):
            engine.set_limit(*bad)


# ----- Delivery and transcript reads ----------------------------------------------------------


def test_take_new_delivers_each_entry_once() -> None:
    engine, _, _, (a, b) = seated(2)
    engine.start("goal")
    engine.post(a, "one")
    first = engine.take_new(b)
    assert first and engine.take_new(b) == []


def test_read_transcript_pages_without_moving_delivery() -> None:
    engine, _stored, _, (_a, b) = seated(2, history_page=2)
    engine.start("goal")
    page, more = engine.read_transcript(b, since_seq=0)
    assert [e.seq for e in page] == [1, 2] and more == 3
    page, more = engine.read_transcript(b, since_seq=2, limit=100)
    assert [e.seq for e in page] == [3, 4]
    assert engine.take_new(b)


# ----- Restore --------------------------------------------------------------------------------


def test_restore_reopens_paused_with_seats_round_and_next_speaker() -> None:
    engine, stored, clock, (a, b, c) = seated(3, max_rounds=7)
    engine.start("goal")
    engine.post(a, "x")
    engine.post(b, "y")
    engine.post(c, "z")
    engine.post(a, "round 2")
    reopened: list[Entry] = []
    limits = Limits()
    restored = Engine.restore(list(stored), limits, sink=reopened.append, clock=clock)
    assert restored.state is State.PAUSED
    assert limits.max_rounds == 7
    assert [r["name"] for r in restored.status().roster] == ["a", "b", "c"]
    assert restored.status().round == 2
    assert reopened[0].seq == len(stored) + 1
    # The first agent back resumes the session; the seat due next keeps its turn when it is
    # the one that rejoins first.
    keys = {n: restored.join(n, "back").key for n in ("b", "a", "c")}
    assert restored.state is State.RUNNING
    assert restored.status_for(keys["b"]) is TurnStatus.YOUR_TURN


def test_restore_after_round_end_starts_next_round() -> None:
    engine, stored, clock, (a, b) = seated(2)
    engine.start("goal")
    engine.post(a, "x")
    engine.post(b, "y")
    restored = Engine.restore(list(stored), Limits(), sink=lambda e: None, clock=clock)
    keys = {n: restored.join(n, "back").key for n in ("a", "b")}
    restored.resume()
    assert restored.status().round == 2
    assert restored.status_for(keys["a"]) is TurnStatus.YOUR_TURN


# ----- Vote tallies across human messages and old goal changes ------------------------------------
# Found by the Claude and Gemini seats in a hub session reviewing this code (2 December 2026).


def test_human_message_clears_passes_but_keeps_done_votes() -> None:
    engine, _, _, (a, b) = seated(2)
    engine.start("goal")
    engine.post(a, "", kind="pass")
    engine.human_say("here is something new")
    # The holder reads the line before passing, as a pass over an unread one is refused.
    engine.take_new(b)
    engine.post(b, "", kind="pass")
    assert engine.state is State.RUNNING
    engine.post(a, "finished", done=True)
    engine.human_say("thanks")
    engine.post(b, "finished", done=True)
    assert engine.state is State.PAUSED


# ----- Restore resumes at the right seat ------------------------------------------------------


def restored_from(
    stored: list[Entry], clock: FakeClock, first: str | None = None
) -> tuple[Engine, dict[str, str]]:
    """Rebuilds an engine from a transcript and rejoins every seat; returns it with new keys.

    The first seat to rejoin resumes the session, so a test that checks who is due next
    names that seat as `first`; the rest rejoin in seat order.
    """
    engine = Engine.restore(list(stored), Limits(), sink=lambda e: None, clock=clock)
    names = [r["name"] for r in engine.status().roster]
    if first is not None:
        names.remove(first)
        names.insert(0, first)
    keys = {name: engine.join(name, "back").key for name in names}
    return engine, keys


def test_restore_after_last_speaker_left_stays_in_round() -> None:
    engine, stored, clock, (a, b, _c) = seated(3)
    engine.start("goal")
    engine.post(a, "x")
    engine.leave(a)
    engine.leave(b)
    assert (engine.status().round, engine.status().holder) == (1, "c")
    restored, keys = restored_from(stored, clock, first="c")
    assert restored.status().round == 1
    restored.resume()
    assert restored.status_for(keys["c"]) is TurnStatus.YOUR_TURN


def test_restore_counts_skips_and_timeouts_as_turns() -> None:
    engine, stored, clock, _keys = seated(3, turn_timeout_s=10)
    engine.start("goal")
    engine.skip()
    clock.advance(10)
    engine.tick()
    assert engine.status().holder == "c"
    restored, keys = restored_from(stored, clock, first="c")
    assert restored.status().round == 1
    assert restored.status_for(keys["c"]) is TurnStatus.YOUR_TURN


def test_restore_drops_votes_cast_before_a_goal_change() -> None:
    engine, stored, clock, (a, _b) = seated(2)
    engine.start("first goal")
    engine.post(a, "done", done=True)
    # Goal changes are gone from the live hub, but transcripts written before still carry
    # them, and replaying one must still void the votes cast before it.
    engine._system(
        "Goal changed to: second goal", {"type": "goal", "goal": "second goal"}
    )
    restored, keys = restored_from(stored, clock, first="b")
    restored.post(keys["b"], "done", done=True)
    assert restored.state is State.RUNNING


def test_restore_drops_passes_made_before_a_human_message() -> None:
    engine, stored, clock, (a, b, _c) = seated(3)
    engine.start("goal")
    engine.post(a, "", kind="pass")
    engine.human_say("something new")
    engine.take_new(b)
    engine.post(b, "", kind="pass")
    restored, keys = restored_from(stored, clock, first="c")
    restored.post(keys["c"], "", kind="pass")
    assert restored.state is State.RUNNING


# ----- Random first seat ----------------------------------------------------------------------


def test_start_begins_at_a_random_seat_and_the_round_wraps_round_the_roster() -> None:
    # A seeded generator makes the random choice repeatable; the order must still wrap.
    engine, stored, _ = make(random_first=True)
    for name in "abc":
        engine.join(name, name)
    engine._rng = random.Random(1)
    engine.start("goal")
    first = events(stored, "round_first")[0].event["name"]
    order = []
    for _ in range(3):
        holder = engine.status().holder
        order.append(holder)
        engine.post(engine._seat_by_name(holder).key, "x")
    names = list("abc")
    at = names.index(first)
    assert order == names[at:] + names[:at]


def test_resume_between_rounds_picks_a_new_random_seat_and_every_seat_gets_picked() -> (
    None
):
    picked = set()
    for seed in range(20):
        engine, _, _ = make(random_first=True)
        keys = {n: engine.join(n, n).key for n in "abc"}
        engine._rng = random.Random(seed)
        engine.start("goal")
        for _ in range(2):
            engine.post(keys[engine.status().holder], "x")
        engine.pause()  # takes effect when the last seat's turn ends the round
        engine.post(keys[engine.status().holder], "x")
        assert engine.status().round == 2 and engine.status().holder is None
        engine.resume()
        picked.add(engine.status().holder)
    assert picked == set("abc")


def test_restore_keeps_the_rounds_first_seat() -> None:
    engine, stored, clock = make(random_first=True)
    keys = {n: engine.join(n, n).key for n in "abc"}
    engine._rng = random.Random(3)
    engine.start("goal")
    first = engine.status().holder
    engine.post(keys[first], "x")
    expected_next = engine.status().holder
    restored = Engine.restore(
        list(stored), Limits(random_first=True), sink=stored.append, clock=clock
    )
    assert restored._rotation()[0] == first
    assert restored._resume_to == expected_next


def test_roster_shows_claimed_seats_and_last_call_time() -> None:
    engine, stored, clock = make()
    a = engine.join("a", "x").key
    engine.join("b", "y")
    clock.now = 50.0
    engine.status_for(a)
    roster = {s["name"]: s for s in engine.status().roster}
    assert roster["a"]["claimed"] and roster["a"]["last_seen"].startswith(
        "1970-01-01T00:00:50"
    )
    restored = Engine.restore(list(stored), Limits(), sink=lambda e: None, clock=clock)
    assert all(not s["claimed"] for s in restored.status().roster)


# ----- Stumble counts: what the hub can see about a seat's turns --------------------------------


def test_a_ledger_refusal_counts_against_the_seat_that_was_refused() -> None:
    """A refusal adds one to the seat that sent it, and to no other."""
    engine, _stored, _clock, (a, b) = seated(2, turn_timeout_s=10)
    engine.start("goal")
    holder = engine.turn_context(a)["holder"]
    key, other = (a, b) if holder == "a" else (b, a)
    assert engine.turn_context(key)["stumbles"] == 0
    with pytest.raises(Refusal):
        engine.post(key, "no such task", task_updates=[{"id": "T999", "status": "merged"}])
    assert engine.turn_context(key)["stumbles"] == 1
    assert engine.turn_context(other)["stumbles"] == 0


def test_a_timeout_counts_against_the_seat_that_missed_the_turn() -> None:
    """One expired turn is one stumble, and only for the seat that let it expire."""
    engine, _stored, clock, (a, b) = seated(2, turn_timeout_s=10)
    engine.start("goal")
    assert engine.turn_context(a)["holder"] == "a"
    clock.advance(10)
    engine.tick()
    assert engine.turn_context(a)["stumbles"] == 1
    assert engine.turn_context(b)["stumbles"] == 0


def test_clean_posts_clear_the_count_and_a_quiet_spell_does_not() -> None:
    """`stumble_reset_turns` posts reset the seat; silence keeps the count standing."""
    engine, _stored, clock, (a, b) = seated(
        2, turn_timeout_s=10, stumble_reset_turns=2, timeout_pause_after=20
    )
    engine.start("goal")
    clock.advance(10)
    engine.tick()
    assert engine.turn_context(a)["stumbles"] >= 1

    before = engine.turn_context(a)["stumbles"]
    for _ in range(3):
        clock.advance(10)
        engine.tick()
    assert engine.turn_context(a)["stumbles"] >= before

    for _ in range(8):
        holder = engine.turn_context(a)["holder"]
        if holder == "a":
            engine.post(a, "a speaks")
        elif holder == "b":
            engine.post(b, "b speaks")
        else:
            break
    assert engine.turn_context(a)["stumbles"] == 0


def test_a_task_post_over_the_length_mark_counts_as_a_stumble() -> None:
    """The hub's length note is the third counted kind, so it has to reach the count."""
    engine, _stored, _clock, (a, _b) = seated(2)
    assert engine.turn_context(a)["stumbles"] == 0
    engine.note_long_post("a", 5, "This post is over the 2,500 mark")
    assert engine.turn_context(a)["stumbles"] == 1
    assert engine.turn_context(_b)["stumbles"] == 0


def test_join_refuses_a_name_differing_only_in_case_from_a_seat() -> None:
    """Case twins cannot both be seated; the exact seated spelling still reclaims."""
    engine, _stored, _clock, (_a, _b) = seated(2)
    with pytest.raises(Refusal):
        engine.join("A", "impostor by case")
    assert [r["name"] for r in engine.status().roster] == ["a", "b"]
    reclaimed = engine.join("a", "agent 0")
    assert reclaimed.seat == 1


# ----- Auto heads down -----------------------------------------------------------------------


def test_auto_heads_down_yields_token_without_stumbles() -> None:
    """A slow holder yields at auto_heads_down_s with zero timeout or stumble penalty."""
    engine, stored, clock, (a, b) = seated(2, turn_timeout_s=600, auto_heads_down_s=30)
    engine.start("goal")
    clock.advance(29)
    engine.tick()
    assert engine.turn_context(a)["holder"] == "a"

    clock.advance(1)
    engine.tick()

    assert engine.turn_context(a)["holder"] == "b"
    assert engine.turn_context(a)["stumbles"] == 0
    assert not events(stored, "timeout")
    hd = events(stored, "heads_down")
    assert len(hd) == 1 and hd[0].event["auto"] is True and hd[0].event["task"] is None
    assert engine.held_lease("a") is None
    roster = {r["name"]: r for r in engine.status().roster}
    assert roster["a"]["heads_down_auto"] is True
    assert roster["b"]["heads_down_auto"] is False
    # Other seats posting does not clear the automatic lease.
    engine.post(b, "still chatting")
    assert engine.heads_down_until("a") is not None


def test_auto_heads_down_skips_when_disabled_or_alone() -> None:
    """Zero disables auto-yield, and a sole active seat does not auto-yield to no one."""
    engine_off, stored_off, clock_off, (a_off, _b_off) = seated(2, auto_heads_down_s=0)
    engine_off.start("goal")
    clock_off.advance(120)
    engine_off.tick()
    assert engine_off.turn_context(a_off)["holder"] == "a"
    assert not events(stored_off, "heads_down")

    engine, stored, clock, (a, b) = seated(2, auto_heads_down_s=30)
    engine.start("goal")
    engine.post(a, "a claims", tasks=[{"title": "work", "owns": ["x/"], "claim": True}])
    engine.post(b, "b claims", tasks=[{"title": "other", "owns": ["y/"], "claim": True}])
    engine.heartbeat(b, "T2")
    # Now only a is active in the rotation, so a holds the token past 30s.
    clock.advance(40)
    engine.tick()
    assert engine.turn_context(a)["holder"] == "a"
    assert len(events(stored, "heads_down")) == 1  # only b's manual lease


def test_a_dead_seat_yields_every_turn_until_liveness_skips_it() -> None:
    """A seat that never calls yields on each turn, and liveness, not a timeout, ends it.

    Replaces the re-arm rule, under which a dead seat held the whole turn timeout after
    its first yield; the human reported that as a seat not going heads down
    (transcript entry 5434).
    """
    engine, stored, clock, (a, b) = seated(
        2, auto_heads_down_s=30, lease_s=60, turn_timeout_s=100, timeout_pause_after=1
    )
    engine.start("goal")
    # b answers every turn it gets, so only a falls silent; the hub's own deadlines
    # drive the clock.
    for _ in range(50):
        if events(stored, "disconnected"):
            break
        if engine.status().holder == "b":
            engine.post(b, "", kind="pass")
            continue
        deadline = engine.next_deadline()
        assert deadline is not None
        clock.now = max(clock.now, deadline)
        engine.tick()

    assert [e.event["name"] for e in events(stored, "disconnected")] == ["a"]
    auto = [e for e in events(stored, "heads_down") if e.event.get("auto")]
    assert len(auto) >= 2
    assert not events(stored, "timeout")
    assert not events(stored, "timeout_skip")

    # Calling back returns the seat, and it yields again on a slow turn.
    assert engine.status_for(a) is TurnStatus.WAITING
    assert [e.event["name"] for e in events(stored, "reconnected")] == ["a"]
    if engine.turn_context(b)["holder"] == "b":
        engine.post(b, "giving a another turn")
    assert engine.turn_context(b)["holder"] == "a"
    clock.advance(30)
    engine.tick()
    assert engine.heads_down_until("a") is not None


def test_status_for_ends_auto_heads_down_and_queues_return_notice() -> None:
    """Calling status_for (wait_for_turn) ends the auto-lease and surfaces the yield seq."""
    engine, stored, clock, (a, b) = seated(2, auto_heads_down_s=30)
    engine.start("goal")
    clock.advance(30)
    engine.tick()
    yield_seq = events(stored, "heads_down")[0].seq

    assert engine.status_for(a) is TurnStatus.WAITING
    assert engine.heads_down_until("a") is None
    note = engine.take_auto_return_note("a")
    assert f"#{yield_seq}" in note
    assert engine.take_auto_return_note("a") == ""
    assert engine.turn_context(b)["stumbles"] == 0


def test_post_while_auto_heads_down_ends_lease_echoes_draft_without_stumble() -> None:
    """Posting after auto-yield refuses once, echoes the draft, names unseen seqs, adds 0 stumble."""
    engine, stored, clock, (a, b) = seated(2, auto_heads_down_s=30)
    engine.start("goal")
    clock.advance(30)
    engine.tick()
    yield_seq = events(stored, "heads_down")[0].seq
    # Clear a's cursor past the auto-yield entry to simulate a post while away.
    engine.post(b, "meanwhile")

    with pytest.raises(Refusal) as exc:
        engine.post(a, "my important draft")
    msg = str(exc.value)
    assert f"#{yield_seq}" in msg
    assert "Call wait_for_turn" in msg
    assert "my important draft" in msg
    assert engine.heads_down_until("a") is None
    assert engine.turn_context(a)["stumbles"] == 0
    assert engine.take_auto_return_note("a") == ""


def test_passing_while_auto_heads_down_pauses_idle_without_catchup() -> None:
    """When active seats pass while a seat is auto-heads-down, no catch-up pause fires."""
    engine, stored, clock, (a, b) = seated(2, auto_heads_down_s=30)
    engine.start("goal")
    clock.advance(30)
    engine.tick()
    engine.post(b, "real work worth catching up if normal")
    # Next round would grant b again, then b passes: must pause idle without catchup.
    assert engine.status_for(b) is TurnStatus.YOUR_TURN
    assert engine.catchup_due("b") is False
    engine.post(b, "", kind="pass")

    assert engine.state is State.PAUSED
    assert not events(stored, "catchup")
    assert engine.status_for(a) is TurnStatus.YOUR_TURN
    assert engine.state is State.RUNNING


def test_wait_for_turn_delivers_auto_heads_down_notice_in_for_you() -> None:
    """Hub._wait_for_turn includes the auto-heads-down yield notice in the For you block."""
    engine, stored, clock, (a, b) = seated(2, auto_heads_down_s=30)
    engine.start("goal")
    clock.advance(30)
    engine.tick()
    yield_seq = events(stored, "heads_down")[0].seq
    engine.post(b, "", kind="pass")

    hub = Hub(engine, Console(lambda: False), port=0, web=False, post_checks=[])
    reply = asyncio.run(hub._wait_for_turn(a))

    assert reply.startswith("status: your_turn")
    assert "For you:" in reply
    assert f"You were automatically placed heads down in #{yield_seq}" in reply


def test_join_while_paused_between_rounds_enters_current_round_and_human_resumes() -> None:
    """New seats joining while paused between rounds enter the current round in rotation."""
    engine, _, _, (a, b) = seated(2)
    engine.start("goal")
    engine.post(a, "", kind="pass")
    engine.post(b, "", kind="pass")
    assert engine.state is State.PAUSED
    assert engine.status().round == 2

    engine.leave(a)
    engine.leave(b)
    engine.join("c", "new 1")
    engine.join("d", "new 2")

    assert {r["name"]: r["in_rotation"] for r in engine.status().roster} == {
        "c": True,
        "d": True,
    }
    engine.human_say("continue")
    assert engine.state is State.RUNNING
    assert engine.status().round == 2
    assert engine.status().holder in ("c", "d")


def test_fresh_join_resumes_when_human_spoke_while_no_seats_remained() -> None:
    """A fresh join wakes a pause after a human message arrived with nobody seated."""
    engine, _, _, (a, b) = seated(2)
    engine.start("goal")
    engine.post(a, "", kind="pass")
    engine.post(b, "", kind="pass")
    engine.leave(a)
    engine.leave(b)

    engine.human_say("back")
    assert engine.state is State.PAUSED

    c = engine.join("c", "new")
    assert engine.state is State.RUNNING
    assert engine.status_for(c.key) is TurnStatus.YOUR_TURN


def test_resume_advances_round_when_only_next_round_seats_remain() -> None:
    """Resuming skips an empty round only when a next-round seat can take the turn."""
    engine, stored, _, (a, b) = seated(2, random_first=True)
    engine.start("goal")
    holder = engine.status().holder
    holder_key = a if holder == "a" else b
    other_key = b if holder == "a" else a
    c = engine.join("c", "late").key
    engine.pause()
    engine.post(holder_key, "pausing mid-round")
    engine.leave(holder_key)
    engine.leave(other_key)

    # When the only next-round seat is heads down, resume refuses without stepping the round.
    engine.landing("c", True)
    round_first_before = len(events(stored, "round_first"))
    with pytest.raises(Refusal):
        engine.resume()
    assert engine.status().round == 1
    assert len(events(stored, "round_first")) == round_first_before

    # Once that seat is free, resume steps directly to its round and grants the token.
    engine.landing("c", False)
    engine.resume()
    assert engine.status().round == 2
    assert engine.state is State.RUNNING
    assert engine.status_for(c) is TurnStatus.YOUR_TURN


def test_restore_advances_round_when_only_next_round_seats_remain() -> None:
    """Restoring a paused empty round steps into the round where remaining seats enter."""
    engine, stored, clock, (a, b) = seated(2)
    engine.start("goal")
    engine.post(a, "", kind="pass")
    engine.post(b, "", kind="pass")
    engine.leave(a)
    engine.leave(b)

    # Simulate a pre-fix transcript where seats joined during paused round 2 with enters_round=3
    # followed by a human message before restart.
    last = stored[-1]
    transcript = list(stored)
    for name in ("c", "d"):
        transcript.append(
            Entry(
                seq=len(transcript) + 1,
                ts=last.ts,
                speaker=HUB,
                kind=Kind.SYSTEM,
                text=f"{name} joined.",
                round=2,
                event={
                    "type": "join",
                    "name": name,
                    "description": name,
                    "enters_round": 3,
                },
            )
        )
    transcript.append(
        Entry(
            seq=len(transcript) + 1,
            ts=last.ts,
            speaker=HUMAN,
            kind=Kind.MESSAGE,
            text="wake up",
            round=2,
        )
    )

    reopened: list[Entry] = []
    restored = Engine.restore(transcript, Limits(), sink=reopened.append, clock=clock)
    assert restored.status().round == 3
    assert {r["name"]: r["in_rotation"] for r in restored.status().roster} == {
        "c": True,
        "d": True,
    }

    c = restored.join("c", "back")
    assert restored.state is State.RUNNING
    assert restored.status().round == 3
    assert restored.status_for(c.key) is TurnStatus.YOUR_TURN
