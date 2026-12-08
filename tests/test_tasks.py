"""The task ledger: opening work, claiming it without collisions, ordering by needs, and leases.

Jim asked for parallel work streams that do not conflict, with a dependency graph deciding who
may work on what when (transcript of 2026-12-03, entry 235; design in entries 238 to 243 and
256). The invariants: a claim is refused while a needed task is unmerged or another active
task owns an overlapping path; a task can only need tasks that exist, so the graph has no
cycles; a refused post records nothing; the ledger survives a restore exactly; and a
heads-down agent is passed over in the rotation until its lease ends, lapses or reaches its cap.
"""

import json

import pytest
from conftest import Agent, HubProcess
from test_engine import seated

from roundtable.engine import Engine, Refusal, State
from roundtable.entry import Entry, Kind
from roundtable.human_commands import handle_line
from roundtable.limits import Limits
from roundtable.messages import render_entry
from roundtable.tasks import normalize_path, paths_overlap


def statuses(engine: Engine) -> dict[str, str]:
    """Returns each task's state by name, finished ones included."""
    return {t.id: t.status for t in engine.tasks(include_finished=True)}


def started(n: int = 3, **limits: object) -> tuple[Engine, list, object, list[str]]:
    """Builds a running session of n agents a, b, c..., with a holding the token."""
    engine, stored, clock, keys = seated(n, **limits)
    engine.start("goal")
    return engine, stored, clock, keys


# ----- Paths ----------------------------------------------------------------------------------


def test_paths_are_files_or_folders_and_overlap_by_prefix() -> None:
    assert normalize_path("./src//pkg/") == "src/pkg/"
    assert paths_overlap("src/pkg/", "src/pkg/a.py")
    assert paths_overlap("src/a.py", "src/a.py")
    assert not paths_overlap("src/pkg/", "src/pkg_extra/a.py")
    assert not paths_overlap("src/a.py", "src/a.py.bak")
    for bad in ("", "/etc/passwd", "../x", "a/../../b"):
        with pytest.raises(ValueError):
            normalize_path(bad)


# ----- Opening and claiming -------------------------------------------------------------------


def test_claim_on_the_open_takes_the_task_at_once() -> None:
    engine, stored, _clock, (a, _b, _c) = started()
    engine.post(
        a,
        "plan",
        tasks=[{"title": "backend", "owns": ["src/x.py"], "claim": True}],
    )
    (task,) = engine.tasks()
    assert (task.id, task.status, task.claimed_by) == ("T1", "claimed", "a")
    assert stored[-1].tasks[0]["owns"] == ["src/x.py"]
    # The transcript names the id the post was assigned, so a reader can cite it.
    assert "[opens T1: backend (owns src/x.py; claimed)]" in render_entry(stored[-1])


def test_an_update_may_name_a_task_the_same_post_opens() -> None:
    # The long way to take a task opened in the same post, kept working: the ledger
    # assigns the id while it validates the post, so it resolves the name it is given.
    engine, stored, _clock, (a, _b, _c) = started()
    engine.post(
        a,
        "plan",
        tasks=[{"title": "backend", "owns": ["src/x.py"]}],
        task_updates=[{"id": "T1", "claim": True}],
    )
    (task,) = engine.tasks()
    assert (task.id, task.status, task.claimed_by) == ("T1", "claimed", "a")
    assert stored[-1].task_updates == ({"id": "T1", "claim": True},)


def test_a_claim_on_the_open_follows_the_rules_of_a_later_claim() -> None:
    # Taking a task with the open is not a way around an unmerged need.
    engine, stored, _clock, (a, b, _c) = started()
    engine.post(a, "work", tasks=[{"title": "api", "owns": ["src/api.py"]}])
    before = len(stored)
    with pytest.raises(Refusal, match="needs T1 merged first"):
        engine.post(
            b,
            "plan",
            tasks=[
                {"title": "ui", "owns": ["web/"], "needs": ["T1"], "claim": True}
            ],
        )
    assert len(stored) == before


def test_an_open_with_a_field_the_ledger_does_not_read_is_refused() -> None:
    # A dropped field is a field believed wrongly: `claim` once was silently ignored,
    # so a poster said "claimed" while the ledger held the task open (row 17).
    engine, stored, _clock, (a, _b, _c) = started()
    before = len(stored)
    with pytest.raises(Refusal, match="is not one of them"):
        engine.post(
            a,
            "plan",
            tasks=[
                {
                    "title": "backend",
                    "owns": ["src/x.py"],
                    "status": "pushed",
                    "branch": "agents/x",
                }
            ],
        )
    assert len(stored) == before


def test_overlapping_claim_is_refused_and_records_nothing() -> None:
    engine, stored, _clock, (a, b, _c) = started()
    engine.post(
        a,
        "plan",
        tasks=[
            {"title": "one", "owns": ["src/"], "claim": True},
            {"title": "two", "owns": ["src/engine.py"]},
        ],
    )
    before = len(stored)
    with pytest.raises(Refusal, match="overlaps src/ in T1"):
        engine.post(b, "mine", task_updates=[{"id": "T2", "claim": True}])
    assert len(stored) == before
    assert statuses(engine) == {"T1": "claimed", "T2": "open"}


def test_disjoint_claims_run_in_parallel() -> None:
    engine, _stored, _clock, (a, b, c) = started()
    engine.post(
        a,
        "plan",
        tasks=[
            {"title": "x", "owns": ["src/x.py"], "claim": True},
            {"title": "y", "owns": ["web/"]},
            {"title": "z", "owns": ["tests/z.py"]},
        ],
    )
    engine.post(b, "y", task_updates=[{"id": "T2", "claim": True}])
    engine.post(c, "z", task_updates=[{"id": "T3", "claim": True}])
    assert set(statuses(engine).values()) == {"claimed"}


def test_needs_block_a_claim_until_merged() -> None:
    engine, _stored, _clock, (a, b, c) = started()
    engine.post(
        a,
        "plan",
        tasks=[
            {"title": "api", "owns": ["src/api.py"], "claim": True},
            {"title": "ui", "owns": ["web/"], "needs": ["T1"]},
        ],
    )
    with pytest.raises(Refusal, match="needs T1 merged first"):
        engine.post(b, "ui", task_updates=[{"id": "T2", "claim": True}])
    engine.post(b, "", kind="pass")
    engine.post(c, "", kind="pass")
    engine.post(
        a,
        "pushed",
        task_updates=[{"id": "T1", "status": "pushed", "branch": "agents/api"}],
    )
    engine.post(b, "still blocked", kind="pass")
    engine.post(c, "merged it", task_updates=[{"id": "T1", "status": "merged"}])
    engine.post(a, "", kind="pass")
    engine.post(b, "ui now", task_updates=[{"id": "T2", "claim": True}])
    assert statuses(engine) == {"T1": "merged", "T2": "claimed"}


def test_a_task_can_only_need_tasks_that_exist() -> None:
    # Needs are fixed when a task opens and can only name existing tasks, which is what
    # keeps the graph free of cycles.
    engine, _stored, _clock, (a, _b, _c) = started()
    with pytest.raises(Refusal, match="no T9"):
        engine.post(a, "x", tasks=[{"title": "x", "needs": ["T9"]}])
    with pytest.raises(Refusal, match="no T1"):
        engine.post(a, "x", tasks=[{"title": "self", "needs": ["T1"]}])
    engine.post(a, "x", tasks=[{"title": "a"}, {"title": "b", "needs": ["T1"]}])
    assert [t.needs for t in engine.tasks()] == [(), ("T1",)]


def test_only_the_claimant_pushes_and_finished_tasks_are_final() -> None:
    engine, _stored, _clock, (a, b, c) = started()
    engine.post(
        a,
        "x",
        tasks=[{"title": "x", "owns": ["x"], "claim": True}],
    )
    with pytest.raises(Refusal, match="Only the agent that claimed T1"):
        engine.post(b, "x", task_updates=[{"id": "T1", "status": "pushed"}])
    engine.post(b, "", kind="pass")
    with pytest.raises(Refusal, match="Only whoever opened or claimed"):
        engine.post(c, "x", task_updates=[{"id": "T1", "status": "cancelled"}])
    engine.post(c, "", kind="pass")
    engine.post(a, "x", task_updates=[{"id": "T1", "status": "cancelled"}])
    with pytest.raises(Refusal, match="already cancelled"):
        engine.post(b, "x", task_updates=[{"id": "T1", "status": "merged"}])


def test_release_reopens_and_repeated_updates_record_nothing() -> None:
    engine, stored, _clock, (a, b, c) = started()
    engine.post(
        a,
        "x",
        tasks=[{"title": "x", "owns": ["x"], "claim": True}],
    )
    engine.post(b, "", kind="pass")
    engine.post(c, "", kind="pass")
    # Claiming a task one already holds changes nothing, so the post records no update.
    engine.post(a, "again", task_updates=[{"id": "T1", "claim": True}])
    assert [e.task_updates for e in stored if e.task_updates] == []
    engine.post(b, "", kind="pass")
    engine.post(c, "", kind="pass")
    engine.post(a, "let go", task_updates=[{"id": "T1", "release": True}])
    (task,) = engine.tasks()
    assert (task.status, task.claimed_by) == ("open", None)


def test_ledger_survives_restore() -> None:
    engine, stored, clock, (a, b, _c) = started()
    engine.post(
        a,
        "x",
        tasks=[
            {"title": "x", "owns": ["x/"], "claim": True},
            {"title": "y", "needs": ["T1"]},
        ],
    )
    engine.post(b, "x", tasks=[{"title": "z", "owns": ["x/inner.py"]}])
    restored = Engine.restore(list(stored), Limits(), sink=stored.append, clock=clock)
    assert statuses(restored) == {"T1": "claimed", "T2": "open", "T3": "open"}
    keys = {n: restored.join(n, "back").key for n in ("a", "b", "c")}
    restored.resume()
    holder = restored.status().holder
    # The overlap rule still holds after a restart, and numbering carries on.
    with pytest.raises(Refusal, match="overlaps"):
        restored.post(keys[holder], "z", task_updates=[{"id": "T3", "claim": True}])
    restored.post(keys[holder], "w", tasks=[{"title": "w"}])
    assert [t.id for t in restored.tasks()] == ["T1", "T2", "T3", "T4"]


def test_status_and_commands_list_tasks() -> None:
    engine, _stored, _clock, (a, _b, _c) = started()
    engine.post(
        a,
        "x",
        tasks=[
            {"title": "api", "owns": ["src/"], "claim": True},
            {"title": "ui", "needs": ["T1"]},
        ],
    )
    first, second = engine.status().tasks
    assert first["claimed_by"] == "a" and first["runnable"] is True
    assert second["runnable"] is False and first["heads_down_until"] is None
    listing = handle_line(engine, "/tasks").text
    assert "T1 [claimed by a] api (owns src/)" in listing
    assert "T2 [open, blocked] ui (owns nothing; needs T1)" in listing


# ----- Heads-down leases ----------------------------------------------------------------------


def claim_heads_down(engine: Engine, key: str) -> None:
    """Has the holder open a task and go heads down on it in one post."""
    engine.post(
        key,
        "going heads down",
        tasks=[{"title": "work", "owns": ["w/"], "heads_down": True}],
    )


def test_heads_down_seat_is_passed_over_until_it_finishes() -> None:
    engine, _stored, _clock, (a, b, c) = started()
    claim_heads_down(engine, a)
    assert engine.heads_down_until("a") is not None
    engine.post(b, "b speaks")
    engine.post(c, "c speaks")
    # The next round starts at b, not a, and goes b, c, b...
    assert engine.status().holder == "b"
    engine.post(b, "b again")
    assert engine.status().holder == "c"
    engine.heartbeat(a, "T1", finished=True)
    engine.post(c, "c again")
    assert engine.status().holder == "a"


def test_heartbeat_renews_up_to_the_cap_then_the_lease_lapses() -> None:
    engine, stored, clock, (a, _b, _c) = started(lease_s=60, lease_max_s=100)
    claim_heads_down(engine, a)
    clock.advance(50)
    assert "until" in engine.heartbeat(a, "T1")
    clock.advance(50)
    with pytest.raises(Refusal, match="renewal cap"):
        engine.heartbeat(a, "T1")
    clock.advance(11)
    engine.tick()
    assert engine.heads_down_until("a") is None
    assert any(e.event and e.event["type"] == "lease_expired" for e in stored)


def test_heartbeat_needs_a_claimed_task() -> None:
    engine, _stored, _clock, (a, b, _c) = started()
    engine.post(a, "x", tasks=[{"title": "x"}])
    with pytest.raises(Refusal, match="T1 is not claimed yet"):
        engine.heartbeat(b, "T1")
    with pytest.raises(Refusal, match="not claimed"):
        engine.post(b, "x", task_updates=[{"id": "T1", "heads_down": True}])


def test_pushing_ends_the_lease() -> None:
    # An agent can go heads down by heartbeat while it still holds the token; marking the
    # task pushed in that turn's post ends the lease, since the work is no longer claimed.
    engine, _stored, _clock, (a, b, c) = started()
    engine.post(
        a,
        "x",
        tasks=[{"title": "x", "owns": ["x"], "claim": True}],
    )
    engine.post(b, "b")
    engine.post(c, "c")
    engine.heartbeat(a, "T1")
    assert engine.heads_down_until("a") is not None
    engine.post(a, "done", task_updates=[{"id": "T1", "status": "pushed"}])
    assert engine.heads_down_until("a") is None
    assert statuses(engine) == {"T1": "pushed"}


def test_others_passing_while_one_works_pauses_until_it_finishes() -> None:
    engine, _stored, _clock, (a, b, c) = started()
    claim_heads_down(engine, a)
    engine.post(b, "", kind="pass")
    engine.post(c, "", kind="pass")
    assert engine.state is State.PAUSED
    reply = engine.heartbeat(a, "T1", finished=True)
    assert "back in the rotation" in reply
    assert engine.state is State.RUNNING


def test_resume_while_everyone_is_heads_down_is_refused() -> None:
    engine, _stored, _clock, (a, b) = started(2)
    engine.post(
        a,
        "x",
        tasks=[
            {"title": "x", "owns": ["x"], "heads_down": True},
            {"title": "y", "owns": ["y"]},
        ],
    )
    engine.post(b, "y", task_updates=[{"id": "T2", "claim": True, "heads_down": True}])
    assert engine.state is State.PAUSED
    assert not handle_line(engine, "/resume").ok
    engine.heartbeat(b, "T2", finished=True)
    assert engine.status().holder == "b"


def test_finishing_a_lease_that_never_started_says_so_and_records_nothing() -> None:
    engine, stored, _clock, (a, _b, _c) = started()
    engine.post(
        a,
        "x",
        tasks=[{"title": "x", "owns": ["x"], "claim": True}],
    )
    reply = engine.heartbeat(a, "T1", finished=True)
    assert reply == "You were not heads down. Call wait_for_turn now."
    assert not any("takes turns again" in e.text for e in stored)


def test_heartbeat_after_the_session_ends_is_refused() -> None:
    engine, _stored, _clock, (a, _b, _c) = started()
    claim_heads_down(engine, a)
    engine.end()
    with pytest.raises(Refusal, match="ended"):
        engine.heartbeat(a, "T1")


# ----- Through the hub -------------------------------------------------------------------------


@pytest.mark.anyio
async def test_tasks_reach_agents_routes_and_the_snapshot(hub: HubProcess) -> None:
    async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
        await a.join()
        await b.join()
        assert hub.human("/start tasks")["ok"]
        await a.wait_until("your_turn")
        ok, reply = await a.call(
            "post",
            key=a.key,
            text="plan",
            tasks=[{"title": "api", "owns": ["src/"], "claim": True}],
        )
        assert ok, reply
        turn = await b.wait_until("your_turn")
        assert "T1 [claimed by a] api (owns src/)" in turn
        ok, beat = await a.call("heartbeat", key=a.key, task="T1")
        assert ok and "Heads down on T1" in beat, beat
        assert hub.status()["tasks"][0]["heads_down_until"]
        snapshot = json.loads((hub.transcript_dir / "tasks.json").read_text())
        assert snapshot["tasks"][0]["id"] == "T1"
        assert snapshot["tasks"][0]["status"] == "claimed"


def test_one_unfinished_task_per_branch() -> None:
    # land.sh judges a branch by one task's paths and state, so two unfinished tasks
    # may not share a branch; a finished task's branch is free again.
    engine, _stored, _clock, (a, b, c) = started()
    engine.post(
        a,
        "x",
        tasks=[
            {"title": "x", "owns": ["x"], "claim": True},
            {"title": "y", "owns": ["y"]},
        ],
    )
    engine.post(b, "", kind="pass")
    engine.post(c, "", kind="pass")
    engine.post(a, "branch", task_updates=[{"id": "T1", "branch": "agents/x"}])
    with pytest.raises(Refusal, match="already carries T1"):
        engine.post(
            b, "y", task_updates=[{"id": "T2", "claim": True, "branch": "agents/x"}]
        )
    engine.post(b, "", kind="pass")
    engine.post(c, "", kind="pass")
    engine.post(a, "drop", task_updates=[{"id": "T1", "status": "cancelled"}])
    engine.post(
        b, "y", task_updates=[{"id": "T2", "claim": True, "branch": "agents/x"}]
    )
    assert engine.tasks()[0].branch == "agents/x"


def test_finished_tasks_refuse_branch_and_add_owns_updates() -> None:
    # Escaped defect (#6182/#6183): updating a finalized task with `branch` or repeating an
    # already-owned path in `add_owns` must be refused, while transcript restore replays
    # historical recorded updates via trusted=True without failing.
    engine, stored, clock, (a, b, c) = started()
    engine.post(
        a,
        "open two",
        tasks=[
            {"title": "done", "owns": ["a.py"], "claim": True, "branch": "agents/done"},
            {"title": "drop", "owns": ["b.py"], "claim": True, "branch": "agents/drop"},
        ],
    )
    engine.post(b, "", kind="pass")
    engine.post(c, "", kind="pass")
    engine.post(
        a,
        "finish both",
        task_updates=[
            {"id": "T1", "status": "merged"},
            {"id": "T2", "status": "cancelled"},
        ],
    )
    by_id = {t.id: t for t in engine.tasks(include_finished=True)}
    orig_seqs = {tid: t.updated_seq for tid, t in by_id.items()}

    cases = [
        ("T1", "merged", {"id": "T1", "branch": "agents/new-branch"}, "agents/done", ("a.py",)),
        ("T1", "merged", {"id": "T1", "branch": "agents/done"}, "agents/done", ("a.py",)),
        ("T1", "merged", {"id": "T1", "add_owns": ["extra.py"]}, "agents/done", ("a.py",)),
        ("T1", "merged", {"id": "T1", "add_owns": ["a.py"]}, "agents/done", ("a.py",)),
        ("T2", "cancelled", {"id": "T2", "branch": "agents/new-branch"}, "agents/drop", ("b.py",)),
        ("T2", "cancelled", {"id": "T2", "branch": "agents/drop"}, "agents/drop", ("b.py",)),
        ("T2", "cancelled", {"id": "T2", "add_owns": ["extra.py"]}, "agents/drop", ("b.py",)),
        ("T2", "cancelled", {"id": "T2", "add_owns": ["b.py"]}, "agents/drop", ("b.py",)),
    ]
    for tid, state_word, update, exp_branch, exp_owns in cases:
        with pytest.raises(Refusal) as exc_info:
            engine.post(b, "late update", task_updates=[update])
        msg = str(exc_info.value)
        assert tid in msg and f"already {state_word}" in msg, msg
        cur = next(t for t in engine.tasks(include_finished=True) if t.id == tid)
        assert (cur.branch, cur.owns, cur.updated_seq) == (
            exp_branch,
            exp_owns,
            orig_seqs[tid],
        )

    # A historical entry recorded before this guard (such as #6182) still restores cleanly.
    history = list(stored)
    history.append(
        Entry(
            seq=history[-1].seq + 1,
            ts=history[-1].ts,
            speaker="a",
            kind=Kind.MESSAGE,
            text="historical post-merge branch update",
            round=history[-1].round,
            task_updates=({"id": "T1", "branch": "agents/legacy-after-merge"},),
        )
    )
    rebuilt = Engine.restore(history, Limits(), sink=lambda _e: None, clock=clock)
    assert next(t for t in rebuilt.tasks(include_finished=True) if t.id == "T1").branch == (
        "agents/legacy-after-merge"
    )

