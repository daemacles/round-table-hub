"""Timeout-skip rules of docs/plans/SPEC.md's failure table, tested on the engine alone.

A seat that misses `timeout_pause_after` turns in a row is passed over the way a
heads-down seat is, rejoins when it next asks for its turn, and can be dropped again.
The session pauses only when every seat taking turns has been dropped, and a dropped
seat's next ask resumes it. Jim's ruling, transcript entry 643.
"""

import pytest
from test_engine import events, seated

from roundtable.engine import Refusal, State, TurnStatus


def dropped_a_and_running_b():
    """Seats a and b; a has just timed out twice and been skipped, b holds the token."""
    engine, stored, clock, (a, b) = seated(2, turn_timeout_s=10, timeout_pause_after=2)
    engine.start("goal")
    clock.advance(10)
    engine.tick()  # a times out (1); b takes the turn
    engine.post(b, "b speaks")
    clock.advance(10)
    engine.tick()  # a times out (2) and is dropped; b keeps the token
    return engine, stored, clock, (a, b)


def test_a_seat_dropped_for_timeouts_is_passed_over() -> None:
    engine, stored, _clock, (a, b) = dropped_a_and_running_b()
    assert engine.state is State.RUNNING
    assert [e.event["name"] for e in events(stored, "timeout_skip")] == ["a"]
    engine.post(b, "b again")  # a's turn would come next; the rotation passes it over
    assert engine.status_for(b) is TurnStatus.YOUR_TURN
    with pytest.raises(Refusal):
        engine.post(a, "a tries to speak while dropped")


def test_a_dropped_seat_rejoins_the_rotation_when_it_asks() -> None:
    engine, stored, _clock, (a, b) = dropped_a_and_running_b()
    engine.status_for(a)  # asking is presence: a is back in the rotation
    assert [e.event["name"] for e in events(stored, "timeout_rejoin")] == ["a"]
    engine.post(b, "b again")  # the token now comes to a again, not past a
    assert engine.status_for(a) is TurnStatus.YOUR_TURN


def test_a_rejoined_seat_that_goes_silent_is_dropped_again() -> None:
    engine, stored, clock, (a, b) = dropped_a_and_running_b()
    engine.status_for(a)  # a rejoins with a fresh timeout count
    engine.post(b, "b again")  # token to a
    clock.advance(10)
    engine.tick()  # a times out (1 since rejoining); token to b
    assert engine.status_for(b) is TurnStatus.YOUR_TURN
    engine.post(b, "b again")  # token to a again
    clock.advance(10)
    engine.tick()  # a times out (2 since rejoining) and is dropped again
    assert [e.event["name"] for e in events(stored, "timeout_skip")] == ["a", "a"]
    assert engine.status_for(b) is TurnStatus.YOUR_TURN


def test_the_session_pauses_only_when_every_seat_goes_silent() -> None:
    engine, stored, clock, (_a, _b) = dropped_a_and_running_b()
    clock.advance(10)
    engine.tick()  # b times out (1); the round ends with only b present, so b keeps it
    assert engine.state is State.RUNNING
    clock.advance(10)
    engine.tick()  # b times out (2) and is dropped; no seat is left taking turns
    assert engine.state is State.PAUSED
    assert "timed out repeatedly" in engine.status().pause_reason
    assert [e.event["name"] for e in events(stored, "timeout_skip")] == ["a", "b"]


def test_asking_resumes_a_session_paused_on_timeouts() -> None:
    engine, _stored, clock, (a, _b) = dropped_a_and_running_b()
    clock.advance(10)
    engine.tick()
    clock.advance(10)
    engine.tick()  # b is dropped too; the session pauses waiting for any seat
    assert engine.state is State.PAUSED
    assert engine.status_for(a) is TurnStatus.YOUR_TURN  # a asks; the session resumes to a
    assert engine.state is State.RUNNING


def test_a_dropped_seat_does_not_hold_up_a_restart_proposal() -> None:
    engine, _stored, _clock, (_a, b) = dropped_a_and_running_b()
    engine.post(b, "land the change", restart="propose")
    # a cannot take a turn to vote, so it is not waited for; b is the proposer. The
    # completed vote schedules the restart (`test_restart_window.py`).
    assert engine.restart_scheduled_at() is not None


def test_a_seat_dropped_mid_vote_still_holds_an_open_restart_proposal() -> None:
    engine, _stored, clock, (a, b, c) = seated(
        3, turn_timeout_s=10, timeout_pause_after=2
    )
    engine.start("goal")
    engine.post(a, "ready")
    engine.post(b, "restart now", restart="propose")
    engine.post(c, "accepting", restart="accept")
    # c has accepted, and a is next; if a times out twice mid-vote, a keeps its say.
    clock.advance(10)
    engine.tick()  # a times out (1); token to b
    engine.post(b, "still open")
    engine.post(c, "waiting")
    clock.advance(10)
    engine.tick()  # a times out (2) and is dropped, but was in the proposal's voter set
    assert engine.restart_scheduled_at() is None
    proposal = engine.restart_proposal()
    assert proposal is not None and proposal["waiting"] == ["a"]

    engine.status_for(a)
    engine.post(b, "your turn to vote")
    engine.post(c, "go ahead")
    engine.post(a, "accept now", restart="accept")
    assert engine.restart_scheduled_at() is not None


def test_a_dropped_seat_holding_a_claimed_task_without_lease_holds_a_restart_proposal() -> None:
    engine, _stored, clock, (a, b) = seated(2, turn_timeout_s=10, timeout_pause_after=2)
    engine.start("goal")
    engine.post(
        a,
        "claiming without lease",
        tasks=[{"title": "work", "owns": ["src/work.py"], "claim": True}],
    )
    engine.post(b, "passing once")
    clock.advance(10)
    engine.tick()  # a times out (1); token to b
    engine.post(b, "passing twice")
    clock.advance(10)
    engine.tick()  # a times out (2) and is dropped while still holding claimed T1

    engine.post(b, "restart now", restart="propose")
    assert engine.restart_scheduled_at() is None
    proposal = engine.restart_proposal()
    assert proposal is not None and proposal["waiting"] == ["a"]

    # Taking a heads-down lease clears the hold so background work carries across the restart.
    engine.heartbeat(a, "T1")
    engine.post(b, "ready when a goes heads down")
    assert engine.restart_scheduled_at() is not None
