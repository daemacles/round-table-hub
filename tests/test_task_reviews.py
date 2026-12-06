"""Reviews recorded on tasks, for the merge gate that lets agents land work on main.

Agents now merge without Jim (transcript of 2026-12-03, entry 369), behind a gate that needs
another agent's approval of the branch tip being merged (entries 362, 368 and 370). The
invariants: a review names its verdict and the commit it covers; the claimant cannot review
its own task; only claimed or pushed work is reviewed; repeating a review records nothing;
and reviews survive a restore and appear in the task's JSON for scripts/task_order.py.
"""

import pytest
from test_engine import seated

from roundtable.engine import Engine, Refusal
from roundtable.limits import Limits
from roundtable.messages import render_entry


def pushed_by_a() -> tuple[Engine, list, object, list[str]]:
    """Builds a session where agent a has claimed and pushed T1; b holds the token."""
    engine, stored, clock, keys = seated(2)
    engine.start("goal")
    a, b = keys
    engine.post(a, "work", tasks=[{"title": "one", "owns": ["one"], "claim": True}])
    engine.post(b, "", kind="pass")
    engine.post(
        a,
        "pushed",
        task_updates=[{"id": "T1", "status": "pushed", "branch": "agents/one"}],
    )
    return engine, stored, clock, keys


def reviews(engine: Engine) -> list[dict]:
    """Returns T1's recorded reviews."""
    return engine.task_json(engine.tasks(include_finished=True)[0])["reviews"]


def test_review_records_reviewer_verdict_and_tip() -> None:
    engine, stored, _clock, (_a, b) = pushed_by_a()
    engine.post(
        b, "lgtm", task_updates=[{"id": "T1", "review": "approve", "tip": "84CE91D"}]
    )
    (review,) = reviews(engine)
    assert (review["by"], review["verdict"], review["tip"]) == (
        "b",
        "approve",
        "84ce91d",
    )
    assert "[T1: review approve at 84ce91d]" in render_entry(stored[-1])


def test_claimant_cannot_review_its_own_work() -> None:
    engine, _stored, _clock, (a, b) = pushed_by_a()
    engine.post(b, "", kind="pass")
    with pytest.raises(Refusal, match="your own work"):
        engine.post(
            a,
            "mine",
            task_updates=[{"id": "T1", "review": "approve", "tip": "abc1234"}],
        )
    assert reviews(engine) == []


@pytest.mark.parametrize(
    ("update", "match"),
    [
        ({"id": "T1", "review": "approve"}, "needs tip"),
        ({"id": "T1", "review": "approve", "tip": "main"}, "needs tip"),
        ({"id": "T1", "review": "great", "tip": "abc1234"}, "must be one of"),
    ],
)
def test_malformed_reviews_are_refused(update: dict, match: str) -> None:
    engine, _stored, _clock, (_a, b) = pushed_by_a()
    with pytest.raises(Refusal, match=match):
        engine.post(b, "x", task_updates=[update])


def test_repeat_review_records_nothing_and_a_new_tip_needs_its_own() -> None:
    engine, _stored, _clock, (a, b) = pushed_by_a()
    review = {"id": "T1", "review": "approve", "tip": "abc1234"}
    engine.post(b, "ok", task_updates=[review])
    engine.post(a, "", kind="pass")
    engine.post(b, "still ok", task_updates=[review])
    assert len(reviews(engine)) == 1
    engine.post(a, "", kind="pass")
    engine.post(b, "new tip", task_updates=[{**review, "tip": "def5678"}])
    assert [r["tip"] for r in reviews(engine)] == ["abc1234", "def5678"]


def test_finished_work_is_not_reviewed_and_reviews_survive_restore() -> None:
    engine, stored, clock, (a, b) = pushed_by_a()
    engine.post(
        b, "see #1", task_updates=[{"id": "T1", "review": "changes", "tip": "abc1234"}]
    )
    engine.post(a, "landed", task_updates=[{"id": "T1", "status": "merged"}])
    with pytest.raises(Refusal, match="only work in progress"):
        engine.post(
            b,
            "late",
            task_updates=[{"id": "T1", "review": "approve", "tip": "abc1234"}],
        )
    restored = Engine.restore(list(stored), Limits(), sink=stored.append, clock=clock)
    assert [r["verdict"] for r in reviews(restored)] == ["changes"]
