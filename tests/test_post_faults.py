"""Post fault collector: one refusal names every broken rule and valid schema examples.

Exercises gold-list task F1 synthesis across asks/closes, task opens, task updates, review
evidence, heads-down requests, and restart votes, including shape-plus-rule combinations
like Claude's `#4370` finding so no fault hides another until resubmit.
"""

import pytest
from test_tasks import started

from roundtable.engine import Refusal

_SLIPS = "docs/notes/context-slips.md"


def test_three_fault_post_reports_all_faults_records_nothing_and_shows_only_faulty_examples() -> None:
    """Bad asks, tasks, and task_updates produce one numbered refusal without mutating state."""
    engine, stored, _clock, (a, _b, _c) = started()
    before = len(stored)
    with pytest.raises(Refusal) as exc:
        engine.post(
            a,
            "broken multi",
            asks=[""],
            tasks=[{"title": "", "owns": ["/etc/passwd"]}],
            task_updates=[{"id": "nope", "status": "bogus"}],
        )
    msg = str(exc.value)
    assert "breaks 5 rules" in msg
    assert "Ask 1:" in msg
    assert "Task 1 of the ones this post opens:" in msg
    assert "Task update 1 for nope:" in msg
    assert "A valid asks:" in msg
    assert "A valid tasks:" in msg
    assert "A valid task_updates:" in msg
    assert "A valid closes:" not in msg
    assert len(stored) == before


def test_update_shape_fault_does_not_hide_claim_rule_fault_4370() -> None:
    """Claude's `#4370` case: bogus `status` shape fault does not mask a `claim` rule refusal."""
    engine, _stored, _clock, (a, b, _c) = started()
    engine.post(a, "claim work", tasks=[{"title": "work", "owns": ["w/"], "claim": True}])
    with pytest.raises(Refusal) as exc:
        engine.post(b, "bad update", task_updates=[{"id": "T1", "claim": True, "status": "bogus"}])
    msg = str(exc.value)
    assert "Status must be one of" in msg
    assert "T1 is claimed by a" in msg
    assert "A valid task_updates:" in msg


def _advance_to(engine, keys, target: str) -> None:
    """Posts passes until `target` holds the turn token."""
    for _ in range(len(keys)):
        holder = engine.status().holder
        if holder == target:
            return
        assert holder is not None
        engine.post(keys[holder], "", kind="pass")
    assert engine.status().holder == target


def test_task_open_shape_fault_does_not_hide_daily_cap_or_overlap_fault() -> None:
    """Shape errors on `tasks` still report F8 notes-cap and claim-overlap rule failures."""
    engine, _stored, _clock, (a, b, c) = started()
    keys = {"a": a, "b": b, "c": c}
    engine.post(a, "first", tasks=[{"title": "slips", "owns": [_SLIPS]}])
    _advance_to(engine, keys, "b")
    engine.post(b, "claim code", tasks=[{"title": "code", "owns": ["src/a.py"], "claim": True}])
    _advance_to(engine, keys, "a")
    with pytest.raises(Refusal) as exc:
        engine.post(
            a,
            "second notes with bogus field",
            tasks=[
                {"title": "second slips", "owns": [_SLIPS], "extra": True},
                {"title": "overlap", "owns": ["src/a.py"], "claim": True, "heads_down": True, "branch": "agents/x"},
            ],
        )
    msg = str(exc.value)
    assert "extra is not one of them" in msg
    assert "notes-only" in msg
    assert "head" in msg or "heads-down" in msg
    assert "overlaps src/a.py" in msg


def test_multiple_faults_within_single_task_and_update_are_all_reported() -> None:
    """Invalid paths, missing title, unknown fields, and bad review tips all surface together."""
    engine, _stored, _clock, (a, _b, _c) = started()
    with pytest.raises(Refusal) as exc:
        engine.post(
            a,
            "packed faults",
            tasks=[{"title": "", "owns": ["/abs.py", "../esc.py"], "needs": ["T99", "T98"], "bogus": 1}],
            task_updates=[{"id": "T1", "owns": ["a.py"], "review": "wrong", "tip": "z", "weird": 2}],
        )
    msg = str(exc.value)
    assert "bogus is not one of them" in msg
    assert "needs a title" in msg
    assert "'/abs.py' is not a repository-relative path" in msg
    assert "'../esc.py' leaves the repository" in msg
    assert "there is no T99" in msg
    assert "there is no T98" in msg
    assert "Task paths are append-only" in msg
    assert "weird is not one of them" in msg
    assert "A review must be one of" in msg
    assert "A review needs tip" in msg


def test_multiple_ask_and_close_faults_combine_with_valid_examples() -> None:
    """All invalid asks and unknown closes appear in one numbered refusal with examples."""
    engine, _stored, _clock, (a, _b, _c) = started()
    with pytest.raises(Refusal) as exc:
        engine.post(a, "bad asks", asks=["", "   "], closes=["A99", "bad"])
    msg = str(exc.value)
    assert "breaks 4 rules" in msg
    assert "A valid asks:" in msg
    assert "A valid closes:" in msg


def test_heads_down_requests_collect_multiple_and_skip_when_tasks_fail() -> None:
    """Bad heads-down updates collect together when tasks pass, and wait when tasks fail."""
    engine, _stored, _clock, (a, b, c) = started()
    keys = {"a": a, "b": b, "c": c}
    engine.post(
        a,
        "two tasks",
        tasks=[
            {"title": "t1", "owns": ["a.py"]},
            {"title": "t2", "owns": ["b.py"], "claim": True},
        ],
    )
    _advance_to(engine, keys, "b")
    with pytest.raises(Refusal) as exc_clean:
        engine.post(
            b,
            "two bad leases",
            task_updates=[
                {"id": "T1", "heads_down": True},
                {"id": "T2", "heads_down": True},
            ],
        )
    msg_clean = str(exc_clean.value)
    assert "breaks 2 rules" in msg_clean
    assert "T1" in msg_clean
    assert "T2" in msg_clean

    _advance_to(engine, keys, "b")
    with pytest.raises(Refusal) as exc_blocked:
        engine.post(
            b,
            "failing claim skips redundant heads_down check",
            task_updates=[{"id": "T2", "claim": True, "heads_down": True}],
        )
    assert "T2 is claimed by a" in str(exc_blocked.value)
    assert "breaks " not in str(exc_blocked.value)


def test_review_evidence_combines_with_restart_fault_and_lone_restart_keeps_format() -> None:
    """Missing review evidence combines with restart faults; lone restart error stays concise."""
    engine, _stored, _clock, (a, b, _c) = started()
    engine.post(a, "claim", tasks=[{"title": "x", "owns": ["x.py"], "claim": True}])
    with pytest.raises(Refusal) as exc_combo:
        engine.post(
            b,
            "changes without path",
            task_updates=[{"id": "T1", "review": "changes", "tip": "abc1234"}],
            restart="bogus",
        )
    msg_combo = str(exc_combo.value)
    assert "breaks 2 rules" in msg_combo
    assert "cite its evidence" in msg_combo

    with pytest.raises(Refusal) as exc_lone:
        engine.post(b, "bad vote", restart="bogus")
    assert "breaks " not in str(exc_lone.value)
    assert "<<<refused post>>>" not in str(exc_lone.value)
