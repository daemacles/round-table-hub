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


def test_a_seat_that_does_not_own_a_claimed_task_is_refused_the_lease() -> None:
    """Only the claimant may lease unpushed work; pushed tasks allow review leases too."""
    engine, _stored, _clock, (a, b) = started(2)
    engine.post(
        a,
        "x",
        tasks=[{"title": "x", "owns": ["x"], "claim": True}],
    )

    # `heartbeat` is callable without the token, which is what lets a seat that is not the
    # holder ask for a spell - so the ownership rule refuses a non-owner while `claimed`
    # (pushed review leases are covered in `tests/test_review_lease.py`).
    with pytest.raises(Refusal, match="T1 is claimed by a, not you"):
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

    with pytest.raises(Refusal, match="T1 is merged"):
        engine.heartbeat(a, "T1")


def test_a_pushed_task_lease_survives_another_seats_post() -> None:
    """The sweep runs on every post, so it must leave a lease on live work alone.

    The bug this pins: the sweep ended any lease whose task was not `claimed`, so a spell
    taken on a pushed task died at the next word spoken by anyone else, which is the case
    T111 exists to serve (`docs/notes/meta-log.md`, row 46). `@Claude` reproduced it at
    `3fb2656`; this is that scenario.
    """
    engine, _stored, _clock, (a, b) = started(2)
    engine.post(
        a,
        "x",
        tasks=[{"title": "x", "owns": ["x"], "claim": True}],
        task_updates=[{"id": "T1", "status": "pushed"}],
    )
    engine.heartbeat(a, "T1")
    assert engine.heads_down_until("a") is not None

    engine.post(b, "a word from the token holder")

    assert engine.heads_down_until("a") is not None


def test_a_post_may_ask_for_a_spell_on_a_task_it_has_pushed() -> None:
    """The other door: *fixing the comments, heads down* in one post, on a pushed task."""
    engine, _stored, _clock, (a, b) = started(2)
    engine.post(
        a,
        "x",
        tasks=[{"title": "x", "owns": ["x"], "claim": True}],
        task_updates=[{"id": "T1", "status": "pushed"}],
    )
    engine.post(b, "", kind="pass")

    engine.post(a, "on it", task_updates=[{"id": "T1", "heads_down": True}])

    assert engine.heads_down_until("a") is not None


def test_merging_a_task_ends_the_spell_on_it() -> None:
    """The wider rule stops at live work: finished work has nothing left to protect."""
    engine, _stored, _clock, (a, b) = started(2)
    engine.post(
        a,
        "x",
        tasks=[{"title": "x", "owns": ["x"], "claim": True}],
        task_updates=[{"id": "T1", "status": "pushed"}],
    )
    engine.heartbeat(a, "T1")
    assert engine.heads_down_until("a") is not None

    engine.post(b, "landed", task_updates=[{"id": "T1", "status": "merged"}])

    assert engine.heads_down_until("a") is None


def test_a_cancelled_task_gives_no_lease_even_to_its_owner() -> None:
    """`cancelled` refuses as `merged` does, which is what row 46 claims of both."""
    engine, _stored, _clock, (a, b) = started(2)
    engine.post(a, "x", tasks=[{"title": "x", "owns": ["x"], "claim": True}])
    engine.post(b, "", kind="pass")
    engine.post(a, "dropped", task_updates=[{"id": "T1", "status": "cancelled"}])

    with pytest.raises(Refusal, match="T1 is cancelled"):
        engine.heartbeat(a, "T1")


def test_a_post_that_finishes_its_task_cannot_also_take_a_spell_on_it() -> None:
    """The sweep that would end such a spell runs after the ledger change, so refuse here.

    A post that merges its own task and asks to go heads down in the same breath would
    otherwise start the spell after the sweep had already looked, leaving a seat parked on
    finished work until its lease lapsed.
    """
    engine, _stored, _clock, (a, b) = started(2)
    engine.post(a, "x", tasks=[{"title": "x", "owns": ["x"], "claim": True}])
    engine.post(b, "", kind="pass")

    with pytest.raises(Refusal, match="This post sets T1 finished"):
        engine.post(
            a,
            "landed and resting",
            task_updates=[
                {"id": "T1", "status": "merged"},
                {"id": "T1", "heads_down": True},
            ],
        )

    assert engine.heads_down_until("a") is None
    assert engine.tasks()[0].status == "claimed"


def test_a_refusal_names_the_case_and_advises_only_where_it_fits() -> None:
    """Each refusal says which case it is; only the open one says *claim it first*.

    The one string this replaces told the owner of a pushed task it had not claimed the task
    it owns, and told a seat whose task merged to claim it again - advice that sends a fresh
    session off to change the ledger for nothing (`#1332`, `#1337`).
    """
    engine, _stored, _clock, (a, b) = started(2)
    engine.post(a, "x", tasks=[{"title": "x", "owns": ["x"]}])

    # Open: claiming is the step that unlocks the spell, so the advice belongs here.
    with pytest.raises(Refusal, match="T1 is not claimed yet") as open_case:
        engine.heartbeat(b, "T1")
    assert "task_updates=" in str(open_case.value)

    engine.post(b, "", kind="pass")
    engine.post(a, "mine", task_updates=[{"id": "T1", "claim": True}])
    engine.post(b, "y")

    # Someone else's: names who holds it, and does not tell the asker to claim anything.
    with pytest.raises(Refusal, match="T1 is claimed by a, not you") as other_case:
        engine.heartbeat(b, "T1")
    assert "task_updates=" not in str(other_case.value)

    # A name that matches no task says so, rather than reaching for claim advice.
    with pytest.raises(Refusal, match="There is no T77 in the ledger"):
        engine.heartbeat(a, "T77")

    # And it quotes back what was typed, so `heartbeat(task="soon")` is not reported as a
    # missing task number.
    with pytest.raises(Refusal, match="There is no soon in the ledger"):
        engine.heartbeat(a, "soon")

    # Opened, never claimed, then cancelled: finished work, not work waiting to be claimed.
    # The case order this pins - finished before no-claimant - was `@Claude`'s find at
    # `a9b362e`, where it answered with the claim advice.
    engine.post(a, "z", tasks=[{"title": "z", "owns": ["z"]}])
    engine.post(b, "", kind="pass")
    engine.post(a, "drop it", task_updates=[{"id": "T2", "status": "cancelled"}])

    with pytest.raises(Refusal, match="T2 is cancelled") as dead_case:
        engine.heartbeat(a, "T2")
    assert "task_updates=" not in str(dead_case.value)
