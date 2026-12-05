"""Tests for ending a heads-down spell when the idle pause cannot resume.

Ending a spell tries to resume an idle pause. When no seat can take the token,
because the one finishing has itself been dropped for missed turns and the rest
are heads down, the resume is refused. That refusal belongs to the resume, not
to the heartbeat: the spell did end, so the agent must be told so, as a lapse or
a rejoin already handles it (transcript entry 852).
"""

from test_tasks import started

from roundtable.engine import State


def test_finishing_a_spell_reports_success_when_nobody_can_take_the_token() -> None:
    engine, _stored, clock, (a, b) = started(2, turn_timeout_s=10, timeout_pause_after=2)
    engine.post(
        a,
        "x",
        tasks=[{"title": "x", "owns": ["x"]}, {"title": "y", "owns": ["y"]}],
        task_updates=[{"id": "T1", "claim": True}],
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
