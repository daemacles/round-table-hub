"""Tests for a heads-down lease that lapses while the session is paused.

A lapse returns a seat to the rotation just as finishing does, so it must wake
a pause that happened only because everyone else had nothing to add. Without
that, the table sat paused for about three hours (docs/notes/meta-log.md, row
31). A pause the human asked for must stay a pause.
"""

from test_tasks import claim_heads_down, started

from roundtable.engine import State


def test_a_lease_lapsing_during_an_idle_pause_resumes_the_session() -> None:
    # The others pass while one seat works, so the session pauses; when that
    # seat's lease runs out without a heartbeat, its agent is due a turn again.
    engine, _stored, clock, (a, b, c) = started(lease_s=60)
    claim_heads_down(engine, a)
    engine.post(b, "", kind="pass")
    engine.post(c, "", kind="pass")
    assert engine.state is State.PAUSED

    clock.advance(61)
    engine.tick()

    assert engine.heads_down_until("a") is None
    assert engine.state is State.RUNNING
    assert engine.status().holder is not None


def test_a_lease_lapsing_during_a_human_pause_leaves_it_paused() -> None:
    # The human's pause is a decision, not idleness; a lapse must not undo it.
    engine, _stored, clock, (a, b, _c) = started(lease_s=60)
    claim_heads_down(engine, a)
    engine.pause()
    engine.post(b, "b speaks; the pause takes effect")
    assert engine.state is State.PAUSED

    clock.advance(61)
    engine.tick()

    assert engine.heads_down_until("a") is None
    assert engine.state is State.PAUSED
