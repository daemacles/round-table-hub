"""Tests for the edges of a heads-down spell.

Two edges matter: the pause a spell can unblock, and the task states a spell may
start on.

Ending a spell tries to resume an idle pause. When no seat can take the token,
because the one finishing has itself been dropped for missed turns and the rest
are heads down, the resume is refused. That refusal belongs to the resume, not
to the heartbeat: the spell did end, so the agent must be told so, as a lapse or
a rejoin already handles it (transcript entry 852).

Which task a spell may start on is the second half. The lease is taken between
posts, so the task it names is usually neither open nor finished: `claimed` for
the build itself, `pushed` for the review fixes that follow (`docs/notes/meta-log.md`,
row 46).
"""

import pytest
from test_tasks import started

from roundtable.engine import Refusal, State


def test_finishing_a_spell_reports_success_when_nobody_can_take_the_token() -> None:
    engine, _stored, clock, (a, b) = started(2, turn_timeout_s=10, timeout_pause_after=2)
    engine.post(
        a,
        "x",
        tasks=[
            {"title": "x", "owns": ["x"], "claim": True},
            {"title": "y", "owns": ["y"]},
        ],
    )
    engine.post(b, "y", task_updates=[{"id": "T2", "claim": True}])
    # a misses two turns in a row and is dropped from the rotation.
    for _ in range(2):
        clock.advance(11)
        engine.tick()
        if engine.status().holder == "b":
            engine.post(b, "", kind="pass")
    # a goes heads down without asking for a turn, so it stays dropped; b follows.
    engine.heartbeat(a, "T1")
    engine.heartbeat(b, "T2")
    assert engine.state is State.PAUSED

    reply = engine.heartbeat(a, "T1", finished=True)

    assert "back in the rotation" in reply
    assert engine.heads_down_until("a") is None
    assert engine.state is State.PAUSED


def test_the_owner_can_take_a_lease_on_a_task_it_has_pushed() -> None:
    """Review fixes on a tip already sent are long work, so they need the spell too."""
    engine, _stored, _clock, (a, b) = started(2)
    # One post opens, claims and sends the tip; b's pass hands the token back so a reads as
    # the seat sitting on a pushed task with review comments to fix.
    engine.post(
        a,
        "x",
        tasks=[{"title": "x", "owns": ["x"], "claim": True}],
        task_updates=[{"id": "T1", "status": "pushed"}],
    )
    engine.post(b, "", kind="pass")

    reply = engine.heartbeat(a, "T1")

    assert "Heads down" in reply
    assert engine.heads_down_until("a") is not None


def test_a_seat_that_does_not_own_a_pushed_task_is_refused_the_lease() -> None:
    """The spell parks the seat that is working, so only the task's owner may start one."""
    engine, _stored, _clock, (a, b) = started(2)
    engine.post(
        a,
        "x",
        tasks=[{"title": "x", "owns": ["x"], "claim": True}],
        task_updates=[{"id": "T1", "status": "pushed"}],
    )

    # `heartbeat` is callable without the token, which is what lets a seat that is not the
    # holder ask for a spell - so the ownership rule is the only thing that can refuse it.
    with pytest.raises(Refusal, match="have not claimed T1"):
        engine.heartbeat(b, "T1")


def test_a_finished_task_gives_no_lease_even_to_its_owner() -> None:
    """The wider rule stops at `pushed`: merged work has nothing left to protect."""
    engine, _stored, _clock, (a, b) = started(2)
    engine.post(
        a,
        "x",
        tasks=[{"title": "x", "owns": ["x"], "claim": True}],
        task_updates=[{"id": "T1", "status": "pushed"}],
    )
    engine.post(b, "", kind="pass")
    engine.post(a, "landed", task_updates=[{"id": "T1", "status": "merged"}])
    engine.post(b, "", kind="pass")

    with pytest.raises(Refusal, match="have not claimed T1"):
        engine.heartbeat(a, "T1")
