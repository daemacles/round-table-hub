"""A task built before it is opened can be opened already pushed, in one post.

Small tasks such as a slips row are often committed and pushed before their task exists,
and took two posts to reach review: open with a claim, then mark pushed on the next turn.
The second post was forgotten twice in one evening (transcript of 2026-12-05, entries
2205 and 2213), and costs a round each time (entries 2214 and 2215). These tests hold
the shortcut to the same checks a later `status=pushed` update meets.
"""

import pytest
from test_engine import seated

from roundtable.engine import Engine, Refusal
from roundtable.limits import Limits


def started() -> tuple[Engine, list, object, list[str]]:
    """Builds a running session of three agents a, b, c, with a holding the token."""
    engine, stored, clock, keys = seated(3)
    engine.start("goal")
    return engine, stored, clock, keys


def test_an_open_with_a_claim_and_a_branch_lands_pushed_and_survives_a_restore() -> None:
    engine, stored, clock, (a, _b, _c) = started()
    engine.branch_check = lambda name: None if name == "agents/row" else f"{name} missing"
    engine.scope_check = lambda _name, _owns: []
    engine.post(
        a,
        "row pushed",
        tasks=[
            {"title": "row", "owns": ["notes.md"], "claim": True, "branch": "agents/row"}
        ],
    )
    task = engine.tasks()[0]
    assert (task.status, task.claimed_by, task.branch) == ("pushed", "a", "agents/row")
    # The record holds a plain open and a plain update, so a replay needs no new rule.
    again = Engine.restore(list(stored), Limits(), sink=lambda _e: None, clock=clock)
    back = again.tasks()[0]
    assert (back.status, back.claimed_by, back.branch) == ("pushed", "a", "agents/row")


def test_an_open_whose_branch_is_not_pushed_refuses_the_whole_post() -> None:
    engine, stored, _clock, (a, _b, _c) = started()
    engine.branch_check = lambda name: f"{name} has no commits ahead of main"
    before = len(stored)
    with pytest.raises(Refusal, match="no commits ahead of main"):
        engine.post(
            a,
            "row pushed",
            tasks=[{"title": "row", "owns": ["n.md"], "claim": True, "branch": "agents/row"}],
        )
    assert len(stored) == before
    assert engine.tasks() == []


def test_an_open_whose_branch_strays_outside_its_paths_is_refused() -> None:
    engine, stored, _clock, (a, _b, _c) = started()
    engine.branch_check = lambda _name: None
    engine.scope_check = lambda _name, _owns: ["src/other.py"]
    before = len(stored)
    with pytest.raises(Refusal, match="outside"):
        engine.post(
            a,
            "row pushed",
            tasks=[{"title": "row", "owns": ["n.md"], "claim": True, "branch": "agents/row"}],
        )
    assert len(stored) == before


def test_a_branch_on_an_unclaimed_open_is_refused() -> None:
    # Only the claimant may mark a task pushed, so a branch without a claim has no owner.
    engine, stored, _clock, (a, _b, _c) = started()
    engine.branch_check = lambda _name: None
    before = len(stored)
    with pytest.raises(Refusal, match="only together with claim"):
        engine.post(
            a, "row", tasks=[{"title": "row", "owns": ["n.md"], "branch": "agents/row"}]
        )
    assert len(stored) == before


def test_a_branch_on_a_heads_down_open_is_refused() -> None:
    # A lease is for work still being done; a pushed task is waiting for review.
    engine, stored, _clock, (a, _b, _c) = started()
    engine.branch_check = lambda _name: None
    before = len(stored)
    with pytest.raises(Refusal, match="heads-down lease is for work still being done"):
        engine.post(
            a,
            "row",
            tasks=[
                {"title": "row", "owns": ["n.md"], "heads_down": True, "branch": "agents/row"}
            ],
        )
    assert len(stored) == before


def test_an_open_cannot_take_a_branch_another_unfinished_task_carries() -> None:
    engine, _stored, _clock, (a, b, c) = started()
    engine.branch_check = lambda _name: None
    engine.post(
        a, "one", tasks=[{"title": "one", "owns": ["x.md"], "claim": True, "branch": "agents/row"}]
    )
    engine.post(b, "", kind="pass")
    engine.post(c, "", kind="pass")
    with pytest.raises(Refusal, match="already carries"):
        engine.post(
            a,
            "two",
            tasks=[{"title": "two", "owns": ["y.md"], "claim": True, "branch": "agents/row"}],
        )
