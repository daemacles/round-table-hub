"""Heads-down spells that name no task, taken to answer a question.

A seat that cannot answer inside its turn used to post a holding line and promise the
answer "on my next turn", which tells the table nothing if the seat then hangs on a
harness prompt. Jim asked that such a seat go heads down instead, so a stuck seat shows
as a lapsed lease (entries #7793 and #7834). These tests pin the spell's three doors -
`post(heads_down=...)`, `heartbeat(reason=...)` and `heartbeat(finished=True)` - its
lapse text, its refusals, and that a replay or an agreed restart rebuilds it.
"""

import pytest
from test_engine import events
from test_replay_equivalence import durable, restored
from test_restart_window import fire_at_window
from test_tasks import started

from roundtable import leases as leases_mod
from roundtable.engine import QUESTION_REASON_MAX, Engine, Refusal, State, TurnStatus
from roundtable.limits import Limits


def roster_reason(engine: Engine, name: str) -> str | None:
    """Returns the heads-down reason the status roster shows for one seat."""
    seat = next(s for s in engine.status().roster if s["name"] == name)
    return seat["heads_down_reason"]


def test_a_post_with_a_reason_takes_the_seat_out_of_the_rotation() -> None:
    """The holding post records first, then a spell naming the reason starts."""
    engine, stored, clock, (a, b, c) = started(3, lease_s=120)
    engine.post(a, "On #7769: reading the renderers now.", heads_down="answer #7769")

    start = events(stored, leases_mod.EV_START)[-1]
    assert start.event["task"] is None
    assert start.event["reason"] == "answer #7769"
    assert '"answer #7769"' in start.text
    assert engine.heads_down_until("a") == clock.now + 120
    assert roster_reason(engine, "a") == "answer #7769"

    # The seat is passed over while the others keep taking turns.
    engine.post(b, "", kind="pass")
    assert engine.status_for(c) is TurnStatus.YOUR_TURN
    engine.post(c, "still here")
    assert engine.status_for(b) is TurnStatus.YOUR_TURN


def test_the_answer_post_ends_the_spell() -> None:
    """Posting the answer is the ordinary way out, as for every other spell."""
    engine, _stored, _clock, (a, b) = started(2, lease_s=120)
    engine.post(a, "reading", heads_down="answer #7769")
    engine.post(b, "", kind="pass")
    assert engine.state is State.PAUSED
    engine.heartbeat(a, finished=True)
    assert engine.status_for(a) is TurnStatus.YOUR_TURN
    engine.post(a, "the answer")
    assert engine.heads_down_until("a") is None
    assert roster_reason(engine, "a") is None


def test_heartbeat_with_a_reason_starts_renews_and_caps_the_spell() -> None:
    """Off-turn, a reason alone starts a spell; renewing keeps the first reason."""
    engine, stored, clock, (_a, b) = started(2, lease_s=60, lease_max_s=150)
    reply = engine.heartbeat(b, reason="answer #7793")
    assert 'Heads down on "answer #7793"' in reply
    assert engine.heads_down_until("b") == clock.now + 60

    clock.advance(50)
    engine.heartbeat(b, reason="still answering")
    assert engine.heads_down_until("b") == clock.now + 60
    assert roster_reason(engine, "b") == "answer #7793"
    assert len(events(stored, leases_mod.EV_START)) == 1

    clock.advance(100)
    with pytest.raises(Refusal, match="renewal cap"):
        engine.heartbeat(b, reason="answer #7793")


def test_finishing_with_no_task_ends_the_spell_and_resumes_an_idle_pause() -> None:
    """`finished=True` alone ends the spell and wakes a table that paused for it."""
    engine, stored, _clock, (a, b) = started(2, lease_s=120)
    engine.post(a, "reading", heads_down="answer #7769")
    engine.post(b, "", kind="pass")
    assert engine.state is State.PAUSED

    assert "back in the rotation" in engine.heartbeat(a, finished=True)
    assert engine.state is State.RUNNING
    assert engine.heads_down_until("a") is None
    assert 'finished heads-down on "answer #7769"' in events(stored, "heads_down_end")[-1].text
    assert "not heads down" in engine.heartbeat(a, finished=True)


def test_a_lapsed_spell_says_the_answer_may_be_stuck() -> None:
    """The lapse is the signal Jim asked for, so its entry names the reason and the risk."""
    engine, stored, clock, (a, b) = started(2, lease_s=60)
    engine.post(a, "reading", heads_down="answer #7769")
    engine.post(b, "", kind="pass")
    clock.advance(61)
    engine.tick()

    lapse = events(stored, "lease_expired")[-1]
    assert lapse.event["reason"] == "answer #7769"
    assert '"answer #7769" lapsed' in lapse.text
    assert "may be stuck" in lapse.text
    assert engine.state is State.RUNNING


@pytest.mark.parametrize(
    "reason", ["", "   ", "x" * (QUESTION_REASON_MAX + 1), "two\nlines"]
)
def test_a_blank_long_or_multiline_reason_is_refused_and_nothing_is_posted(
    reason: str,
) -> None:
    engine, stored, _clock, (a, _b) = started(2)
    before = len(stored)
    with pytest.raises(Refusal, match="one line"):
        engine.post(a, "reading", heads_down=reason)
    assert len(stored) == before
    if reason.strip():
        with pytest.raises(Refusal, match="one line"):
            engine.heartbeat(a, reason=reason)


def test_a_post_cannot_ask_for_a_task_spell_and_a_reason_spell_at_once() -> None:
    engine, stored, _clock, (a, _b) = started(2)
    before = len(stored)
    with pytest.raises(Refusal, match="Choose one heads-down spell"):
        engine.post(
            a,
            "both",
            tasks=[{"title": "w", "owns": ["w/"], "heads_down": True}],
            heads_down="answer #1",
        )
    assert len(stored) == before


def test_heartbeat_with_neither_task_nor_reason_is_refused() -> None:
    engine, _stored, _clock, (_a, b) = started(2)
    with pytest.raises(Refusal, match="Name a task you hold"):
        engine.heartbeat(b)


def test_finishing_with_no_task_leaves_a_task_spell_alone() -> None:
    """A task spell is ended by naming its task, so a bare finish cannot drop it by mistake."""
    engine, _stored, _clock, (a, _b) = started(2, lease_s=120)
    engine.post(a, "on it", tasks=[{"title": "w", "owns": ["w/"], "heads_down": True}])
    with pytest.raises(Refusal, match="task='T1' and finished=true"):
        engine.heartbeat(a, finished=True)
    assert engine.heads_down_until("a") is not None


def test_a_reason_spell_survives_crash_replay_and_an_agreed_restart() -> None:
    """Replay rebuilds the spell with its reason; an agreed restart keeps the renewed end."""
    engine, stored, clock, (a, b) = started(2, lease_s=300, lease_max_s=900)
    # 200 s before the next whole hour, so the renewed spell outlives the restart.
    clock.now = 1_800_003_400.0
    engine.post(a, "starting")
    engine.post(b, "reading up on #7769")
    assert engine.status_for(a) is TurnStatus.YOUR_TURN
    engine.heartbeat(b, reason="answer #7769")
    assert durable(restored(stored, clock), ("a", "b")) == durable(engine, ("a", "b"))
    assert roster_reason(restored(stored, clock), "b") == "answer #7769"

    clock.advance(100)
    engine.heartbeat(b, reason="answer #7769")
    renewed = engine.heads_down_until("b")
    engine.post(a, "landed", restart="propose")
    fire_at_window(engine, clock, [a])
    assert engine.restart_agreed
    reopened = Engine.restore(list(stored), Limits(), sink=lambda _e: None, clock=clock)
    assert reopened.heads_down_until("b") == renewed
    assert roster_reason(reopened, "b") == "answer #7769"
