"""Review heads-down leases on pushed tasks via `heartbeat`.

A reviewer running checks and mutations on a pushed branch can cross the 30 s
automatic heads-down limit on its turn (`#6753`, `#6894`). Any seat may take a
review lease on a `pushed` task via `heartbeat`, scoped to its own seat so the
author can still push updates, and ended on `finished=True`, the reviewer's next
post or review verdict, or the task leaving `pushed`.
"""

import pytest
from test_engine import events
from test_replay_equivalence import durable, restored
from test_restart_window import fire_at_window
from test_tasks import started

from roundtable import leases as leases_mod
from roundtable.engine import Engine, Refusal, State, TurnStatus
from roundtable.limits import Limits


def push_task(engine: Engine, author_key: str) -> None:
    """Opens, claims, and pushes `T1` on `author_key`'s turn."""
    engine.post(
        author_key,
        "ready for review",
        tasks=[{"title": "work", "owns": ["w/"], "claim": True}],
        task_updates=[{"id": "T1", "status": "pushed"}],
    )


def test_reviewer_takes_renews_and_finishes_review_lease_on_pushed_task() -> None:
    """A non-owner can lease, renew up to `lease_max_s`, and finish a pushed task review."""
    engine, stored, clock, (a, b) = started(2, lease_s=60, lease_max_s=150)
    push_task(engine, a)

    reply = engine.heartbeat(b, "T1")
    assert "Reviewing T1 heads down" in reply
    assert engine.heads_down_until("b") == clock.now + 60
    assert events(stored, leases_mod.EV_START)[-1].event["review"] is True

    # Renewing stays valid up to lease_max_s from start, then refuses at the cap.
    clock.advance(50)
    renewed = engine.heartbeat(b, "T1")
    assert "Reviewing T1 heads down" in renewed
    assert engine.heads_down_until("b") == clock.now + 60

    clock.advance(100)
    with pytest.raises(Refusal, match="renewal cap"):
        engine.heartbeat(b, "T1")

    end_reply = engine.heartbeat(b, "T1", finished=True)
    assert "back in the rotation" in end_reply
    assert engine.heads_down_until("b") is None
    assert "finished reviewing T1" in events(stored, "heads_down_end")[-1].text

    # Open, merged, and cancelled tasks remain refused.
    engine.post(b, "open another", tasks=[{"title": "open", "owns": ["z/"]}])
    with pytest.raises(Refusal, match="T2 is not claimed yet"):
        engine.heartbeat(a, "T2")
    engine.post(a, "landed", task_updates=[{"id": "T1", "status": "merged"}])
    with pytest.raises(Refusal, match="T1 is merged"):
        engine.heartbeat(b, "T1")


def test_review_lease_blocks_auto_heads_down_and_ends_on_review_verdict() -> None:
    """Holding a review lease skips auto-yield; posting approve or changes ends it."""
    engine, stored, clock, (a, b) = started(2, auto_heads_down_s=30, lease_s=120)
    push_task(engine, a)
    assert engine.status_for(b) is TurnStatus.YOUR_TURN

    engine.heartbeat(b, "T1")
    clock.advance(45)
    engine.tick()
    assert not events(stored, "heads_down")[-1].event.get("auto")
    assert engine.status_for(b) is TurnStatus.YOUR_TURN

    engine.post(
        b,
        "bug at src/roundtable/engine.py:1",
        task_updates=[{"id": "T1", "review": "changes", "tip": "abc1234"}],
    )
    assert engine.heads_down_until("b") is None

    # After a updates T1 and b gets its turn again, a second review lease ends on approve.
    engine.post(a, "fixed")
    assert engine.status_for(b) is TurnStatus.YOUR_TURN
    engine.heartbeat(b, "T1")
    assert engine.heads_down_until("b") is not None
    engine.post(
        b,
        "verified",
        task_updates=[{"id": "T1", "review": "approve", "tip": "def5678"}],
    )
    assert engine.heads_down_until("b") is None


def test_review_lease_is_scoped_to_reviewer_while_author_keeps_working() -> None:
    """Multiple reviewers can lease a pushed task without blocking the author or each other."""
    engine, _stored, _clock, (a, b, c) = started(3, lease_s=120)
    push_task(engine, a)

    # b and c pass the opening round so a holds the token while b and c review off-turn.
    engine.post(b, "starting review")
    engine.post(c, "starting review too")
    assert engine.status_for(a) is TurnStatus.YOUR_TURN

    engine.heartbeat(b, "T1")
    engine.heartbeat(c, "T1")
    assert engine.heads_down_until("b") is not None
    assert engine.heads_down_until("c") is not None
    assert engine.heads_down_until("a") is None

    # Author pushes a fix and takes its own lease without disturbing either reviewer's lease.
    engine.post(a, "updated tip", task_updates=[{"id": "T1", "status": "pushed"}])
    engine.heartbeat(a, "T1")
    assert engine.heads_down_until("a") is not None
    assert engine.heads_down_until("b") is not None
    assert engine.heads_down_until("c") is not None


@pytest.mark.parametrize(
    "transition",
    ["merge_post", "cancel_post", "cancel_human", "release_human", "assign_human", "hub_merge"],
)
def test_review_lease_ends_when_task_leaves_pushed(transition: str) -> None:
    """Any transition away from `pushed` ends every active review lease on that task."""
    engine, _stored, _clock, (a, b, c) = started(3, lease_s=120)
    push_task(engine, a)
    engine.post(b, "taking a look")
    engine.post(c, "me too")
    assert engine.status_for(a) is TurnStatus.YOUR_TURN

    engine.heartbeat(b, "T1")
    assert engine.heads_down_until("b") is not None

    if transition == "merge_post":
        engine.post(a, "merged", task_updates=[{"id": "T1", "status": "merged"}])
    elif transition == "cancel_post":
        engine.post(a, "dropped", task_updates=[{"id": "T1", "status": "cancelled"}])
    elif transition == "cancel_human":
        engine.cancel_task("T1")
    elif transition == "release_human":
        engine.release_task("T1")
    elif transition == "assign_human":
        engine.assign_task("T1", "c")
    elif transition == "hub_merge":
        engine.mark_merged_by_hub(["T1"])

    assert engine.heads_down_until("b") is None


def test_ending_or_expiring_review_lease_resumes_idle_pause() -> None:
    """When the author passes while a reviewer is heads down, finish or lapse wakes the table."""
    engine, stored, clock, (a, b) = started(2, lease_s=60)
    push_task(engine, a)
    engine.post(b, "starting review")
    assert engine.status_for(a) is TurnStatus.YOUR_TURN

    engine.heartbeat(b, "T1")
    engine.post(a, "", kind="pass")
    assert engine.state is State.PAUSED

    engine.heartbeat(b, "T1", finished=True)
    assert engine.state is State.RUNNING
    assert engine.status().holder == "a"

    # Lapse path via tick(): a holds the token, put b heads down, pass a into idle pause.
    engine.heartbeat(b, "T1")
    engine.post(a, "", kind="pass")
    assert engine.state is State.PAUSED
    clock.advance(61)
    engine.tick()
    assert engine.state is State.RUNNING
    assert "review lease on T1 lapsed" in events(stored, "lease_expired")[-1].text


def test_review_lease_survives_crash_and_agreed_restart() -> None:
    """Both crash replay and an agreed restart preserve an active review lease."""
    engine, stored, clock, (a, b) = started(2, lease_s=300, lease_max_s=900)
    # Place the clock 200 s before the next whole hour so the renewed lease survives until HH:00.
    clock.now = 1_800_003_400.0
    push_task(engine, a)
    engine.post(b, "starting review")
    assert engine.status_for(a) is TurnStatus.YOUR_TURN

    engine.heartbeat(b, "T1")
    start_until = engine.heads_down_until("b")
    assert start_until == clock.now + 300
    assert durable(restored(stored, clock), ("a", "b")) == durable(engine, ("a", "b"))

    # Renewals write no transcript entry: crash restore falls back to start_until,
    # whereas agreed restarts carry the renewed end forward in the agreement event.
    clock.advance(100)
    engine.heartbeat(b, "T1")
    expected_until = engine.heads_down_until("b")
    assert expected_until == clock.now + 300
    crashed = restored(stored, clock)
    assert crashed.heads_down_until("b") == start_until

    engine.post(a, "landed", restart="propose")
    fire_at_window(engine, clock, [a])
    assert engine.restart_agreed
    reopened = Engine.restore(list(stored), Limits(), sink=lambda _e: None, clock=clock)
    assert reopened.heads_down_until("b") == expected_until
    # Reopened review lease still ends cleanly if the task merges after restart.
    reopened.mark_merged_by_hub(["T1"])
    assert reopened.heads_down_until("b") is None
