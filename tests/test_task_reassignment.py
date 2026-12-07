"""Human task assignment, human release, two-seat release votes, and `/who` disconnected marks.

Covers Jim's `#5430` item 2 and Claude's `#5454` note:

- `/assign <task> <seat>` moves any unfinished task to a seat immediately, clearing pending
  release votes, ending a heads-down lease only on that task, waking an idle pause, and
  telling the former owner on its next public turn;
- `/release <task>` returns a claimed or pushed task to open immediately, keeping its
  branch and reviews intact while ending a heads-down lease on that task;
- `vote_release: true` lets non-owner seats vote to release a claimed or pushed task once
  two seats agree (`RELEASE_VOTE_QUORUM`), ending the holder's task lease and queuing the
  release notice;
- replay via `Engine.restore` reproduces every state transition and pending owner notice;
- `/who` surfaces the `disconnected` mark added in `T337`.
"""

from test_engine import FakeClock, events, seated
from test_replay_equivalence import durable, restored

from roundtable import messages
from roundtable.engine import Refusal, State, TurnStatus
from roundtable.human_commands import COMMANDS, handle_line
from roundtable.tasks import RELEASE_VOTE_QUORUM


def _started(n: int = 3, **limits: object):
    """Starts a session with n joined seats and deterministic turn order."""
    limits.setdefault("random_first", False)
    limits.setdefault("max_rounds", 0)
    limits.setdefault("liveness_s", 0)
    engine, stored, clock, keys = seated(n, **limits)
    engine.start("goal")
    return engine, stored, clock, keys


# ----- Human /assign and /release ----------------------------------------------------------


def test_human_assign_moves_open_and_claimed_tasks_and_keeps_branch() -> None:
    engine, stored, _clock, (a, b, c) = _started()
    engine.post(
        a,
        "opening two tasks",
        tasks=[
            {"title": "first", "owns": ["src/a.py"], "claim": True, "branch": "agents/a"},
            {"title": "second", "owns": ["src/b.py"]},
        ],
    )
    # T1 was claimed+branch so it opened as pushed; assign it to b (case-insensitively).
    r1 = handle_line(engine, "/assign t1 B")
    assert r1.ok and "assigned T1 from a to b" in r1.text
    t1 = engine.task_json(engine._tasks.get("T1"))
    assert (t1["status"], t1["claimed_by"], t1["branch"]) == ("claimed", "b", "agents/a")

    # T2 is open; assign it directly to c.
    r2 = handle_line(engine, "/assign T2 c")
    assert r2.ok and "assigned T2 to c" in r2.text
    t2 = engine.task_json(engine._tasks.get("T2"))
    assert (t2["status"], t2["claimed_by"]) == ("claimed", "c")

    # Former owner `a` sees the reassignment notice on its delivery until its next public turn.
    assert "assigned your task T1 to b" in engine.failover_note("a")
    engine.post(b, "taking T1")
    engine.post(c, "taking T2")
    engine.post(a, "acknowledged")
    assert engine.failover_note("a") == ""
    assert [e.event["type"] for e in events(stored, "task_assigned")] == [
        "task_assigned",
        "task_assigned",
    ]


def test_human_assign_and_release_end_only_target_task_lease_and_wake_pause() -> None:
    engine, _stored, _clock, (a, b, c) = _started()
    engine.post(
        a,
        "claiming two tasks",
        tasks=[
            {"title": "one", "owns": ["a.py"], "claim": True, "heads_down": True},
            {"title": "two", "owns": ["b.py"], "claim": True},
        ],
    )
    assert engine.heads_down_until("a") is not None
    # Releasing T2 leaves a's lease on T1 untouched.
    assert handle_line(engine, "/release T2").ok
    assert engine.heads_down_until("a") is not None
    assert engine._tasks.get("T2").status == "open"

    # Let b and c pass so the table pauses waiting for a's T1 lease; /assign wakes it.
    engine.post(b, "", kind="pass")
    engine.post(c, "", kind="pass")
    assert engine.state is State.PAUSED
    assert handle_line(engine, "/assign T1 b").ok
    assert engine.heads_down_until("a") is None
    assert engine.state is State.RUNNING
    assert engine.failover_note("a") != ""


def test_human_assign_and_release_refuse_invalid_targets_and_state() -> None:
    engine, _stored, _clock, (a, b, c) = _started()
    engine.post(
        a,
        "tasks",
        tasks=[
            {"title": "done", "owns": ["d.py"], "claim": True},
            {"title": "blocked", "owns": ["x.py"], "needs": ["T1"]},
            {"title": "overlap", "owns": ["d.py"]},
            {"title": "open_one", "owns": ["o.py"]},
        ],
    )
    # Overlap against claimed T1 blocks /assign T3 -> b, and unmerged need blocks /assign T2 -> b.
    r_overlap = handle_line(engine, "/assign T3 b")
    assert not r_overlap.ok and "overlaps" in r_overlap.text
    r_need = handle_line(engine, "/assign T2 b")
    assert not r_need.ok and "merged first" in r_need.text
    # Self-assign and open /release are refused.
    assert not handle_line(engine, "/assign T1 a").ok
    assert not handle_line(engine, "/release T4").ok
    # Unknown task/seat and usage errors.
    assert not handle_line(engine, "/assign T1").ok
    assert not handle_line(engine, "/release").ok
    assert not handle_line(engine, "/assign T99 b").ok
    assert not handle_line(engine, "/assign T4 ghost").ok
    # Leaving seat cannot be assigned.
    engine.leave(c)
    assert not handle_line(engine, "/assign T4 c").ok
    # Merged/cancelled tasks cannot be assigned or released.
    engine.post(b, "", kind="pass")
    engine.post(a, "done", task_updates=[{"id": "T1", "status": "merged"}])
    assert not handle_line(engine, "/assign T1 b").ok
    assert not handle_line(engine, "/release T1").ok
    # Commands list advertises both commands.
    names = {cmd.name for cmd in COMMANDS}
    assert {"/assign", "/release"} <= names


def test_human_release_keeps_branch_and_reviews_on_pushed_task() -> None:
    engine, stored, _clock, (a, b, _c) = _started()
    engine.post(
        a,
        "pushed work",
        tasks=[{"title": "work", "owns": ["w.py"], "claim": True, "branch": "agents/w"}],
    )
    engine.post(
        b,
        "reviewed w.py: looks good",
        task_updates=[{"id": "T1", "review": "approve", "tip": "1234567"}],
    )
    reply = handle_line(engine, "/release T1")
    assert reply.ok and "released T1 from a to open" in reply.text
    t1 = engine._tasks.get("T1")
    assert (t1.status, t1.claimed_by, t1.branch) == ("open", None, "agents/w")
    assert len(t1.reviews) == 1
    assert "human released your task T1 to open" in engine.failover_note("a")
    assert len(events(stored, "task_released")) == 1


# ----- Two-seat vote_release ---------------------------------------------------------------


def test_two_seat_vote_release_reopens_task_ends_lease_and_clears_votes() -> None:
    engine, stored, _clock, (a, b, c) = _started()
    engine.post(
        a,
        "slow work",
        tasks=[{"title": "work", "owns": ["w.py"], "claim": True, "heads_down": True}],
    )
    assert engine.heads_down_until("a") is not None

    # Owner cannot vote to release their own task; b's first vote leaves T1 claimed (1/2).
    engine.post(b, "vote 1", task_updates=[{"id": "T1", "vote_release": True}])
    t1 = engine._tasks.get("T1")
    assert t1.status == "claimed"
    assert t1.release_votes == ("b",)
    assert f"release votes: 1/{RELEASE_VOTE_QUORUM} (b)" in messages.render_tasks(
        [engine.task_json(t1)]
    )

    # Second vote from c reaches quorum (2/2), releases T1, ends a's lease, and sets notice.
    engine.post(c, "vote 2", task_updates=[{"id": "T1", "vote_release": True}])
    t1 = engine._tasks.get("T1")
    assert (t1.status, t1.claimed_by, t1.release_votes) == ("open", None, ())
    assert engine.heads_down_until("a") is None
    assert "table voted to release your task T1 to open" in engine.failover_note("a")
    (ev,) = events(stored, "task_released")
    assert ev.event == {
        "type": "task_released",
        "id": "T1",
        "from": "a",
        "by": "vote",
        "voters": ["b", "c"],
    }
    # Now open, a or b can immediately claim it again on the next turn.
    engine.post(a, "reclaiming", task_updates=[{"id": "T1", "claim": True}])
    assert engine._tasks.get("T1").claimed_by == "a"
    assert engine.failover_note("a") == ""


def test_vote_release_refuses_owner_duplicate_open_and_finished() -> None:
    engine, _stored, _clock, (a, b, c) = _started()
    engine.post(
        a,
        "open and claimed",
        tasks=[
            {"title": "claimed", "owns": ["a.py"], "claim": True},
            {"title": "opened", "owns": ["b.py"]},
            {"title": "pushed", "owns": ["c.py"], "claim": True, "branch": "agents/c"},
        ],
    )
    # b votes on T1, then c passes, leaving a with the token.
    engine.post(b, "first vote", task_updates=[{"id": "T1", "vote_release": True}])
    engine.post(c, "", kind="pass")
    # Owner a cannot vote to release its own task T1.
    try:
        engine.post(a, "self vote", task_updates=[{"id": "T1", "vote_release": True}])
    except Refusal as exc:
        assert "use release: true" in str(exc)
    else:
        raise AssertionError("owner self-vote must be refused")
    # Duplicate vote by b is refused cleanly without mutating release_votes.
    engine.post(a, "keep working")
    try:
        engine.post(b, "dup", task_updates=[{"id": "T1", "vote_release": True}])
    except Refusal as exc:
        assert "already voted to release T1" in str(exc)
    else:
        raise AssertionError("duplicate release vote must be refused")
    # Open task T2 refuses vote_release.
    try:
        engine.post(b, "open", task_updates=[{"id": "T2", "vote_release": True}])
    except Refusal as exc:
        assert "already open" in str(exc)
    else:
        raise AssertionError("open task vote_release must be refused")
    # Also works on pushed task T3.
    engine.post(b, "vote pushed 1", task_updates=[{"id": "T3", "vote_release": True}])
    engine.post(c, "vote pushed 2", task_updates=[{"id": "T3", "vote_release": True}])
    t3 = engine._tasks.get("T3")
    assert (t3.status, t3.claimed_by, t3.branch) == ("open", None, "agents/c")
    # Voting on a cancelled task is refused.
    engine.post(a, "cancel T2", task_updates=[{"id": "T2", "status": "cancelled"}])
    try:
        engine.post(b, "cancelled", task_updates=[{"id": "T2", "vote_release": True}])
    except Refusal as exc:
        assert "already cancelled" in str(exc)
    else:
        raise AssertionError("cancelled task vote_release must be refused")


# ----- Replay equivalence ------------------------------------------------------------------


def test_reassignment_and_release_votes_survive_restore() -> None:
    engine, stored, clock, (a, b, c) = _started()
    names = ("a", "b", "c")

    def check(label: str) -> None:
        again = restored(stored, clock)
        assert durable(again, names) == durable(engine, names), label
        assert again.failover_note("a") == engine.failover_note("a"), label

    engine.post(
        a,
        "work",
        tasks=[{"title": "t1", "owns": ["t1.py"], "claim": True, "heads_down": True}],
    )
    check("claimed heads down")
    engine.post(b, "vote 1", task_updates=[{"id": "T1", "vote_release": True}])
    check("after first release vote")
    engine.post(c, "vote 2", task_updates=[{"id": "T1", "vote_release": True}])
    check("after quorum vote release")
    assert handle_line(engine, "/assign T1 a").ok
    check("after human /assign from open")
    assert handle_line(engine, "/assign T1 b").ok
    check("after human /assign from claimed")
    assert handle_line(engine, "/release T1").ok
    check("after human /release")


# ----- /who disconnected indicator (#5454) -------------------------------------------------


def test_who_displays_disconnected_seat() -> None:
    engine, stored, clock, (a, b, _c) = _started(
        auto_heads_down_s=30, lease_s=60, turn_timeout_s=100, wait_hold_s=50
    )
    # Drive until seat c passes liveness_threshold without calling.
    live = {"a": a, "b": b}
    for _ in range(100):
        if events(stored, "disconnected"):
            break
        clock.advance(10)
        engine.tick()
        holder = engine.status().holder
        if holder in live:
            engine.post(live[holder], "here")
    assert [e.event["name"] for e in events(stored, "disconnected")] == ["c"]
    who = handle_line(engine, "/who").text
    assert "3. c: agent 2 (" in who and "disconnected, last seen" in who
    assert isinstance(clock, FakeClock)
    assert engine.status_for(a) in (TurnStatus.YOUR_TURN, TurnStatus.WAITING)
