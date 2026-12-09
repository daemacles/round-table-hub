"""A request for changes must cite evidence the claimant can check.

From the PMB analysis, section 3 (transcript entries 3360 and 3363): a review that asks for
changes names a file and line, a repository path or a transcript entry in its post text, or
the hub refuses it and records nothing. Approvals need no citation. The rule runs on live
posts only, so a restored transcript still replays older uncited requests for changes.
"""

import dataclasses

import pytest
from test_task_reviews import pushed_by_a, reviews

from roundtable.engine import Engine, Refusal
from roundtable.limits import Limits

CHANGES = [{"id": "T1", "review": "changes", "tip": "abc1234"}]


@pytest.mark.parametrize(
    "text",
    [
        "the guard at src/roundtable/engine.py:612 never fires",
        "AGENTS.md:40 says otherwise",
        "docs/plans/SPEC.md contradicts the new refusal",
        "#3301 asked for the opposite",
    ],
)
def test_a_request_for_changes_with_evidence_is_recorded(text: str) -> None:
    engine, _stored, _clock, (_a, b) = pushed_by_a()
    engine.post(b, text, task_updates=CHANGES)
    assert [r["verdict"] for r in reviews(engine)] == ["changes"]


@pytest.mark.parametrize(
    "text", ["needs work", "see the evidence above", "e.g. the agents/one branch"]
)
def test_a_request_for_changes_without_evidence_is_refused(text: str) -> None:
    engine, stored, _clock, (_a, b) = pushed_by_a()
    before = len(stored)
    with pytest.raises(Refusal) as refused:
        engine.post(b, text, task_updates=CHANGES)
    message = str(refused.value)
    assert "must cite its evidence" in message
    assert "Nothing was posted" in message and text in message
    assert len(stored) == before
    assert reviews(engine) == []


def test_an_approval_needs_no_citation() -> None:
    engine, _stored, _clock, (_a, b) = pushed_by_a()
    engine.post(
        b, "lgtm", task_updates=[{"id": "T1", "review": "approve", "tip": "abc1234"}]
    )
    assert [r["verdict"] for r in reviews(engine)] == ["approve"]


def test_a_restore_replays_an_older_uncited_request_for_changes() -> None:
    """Entries recorded before the rule still restore: the check guards live posts only."""
    engine, stored, clock, (_a, b) = pushed_by_a()
    engine.post(b, "see #1", task_updates=CHANGES)
    # Stand in for an entry written before the rule existed.
    (at,) = [i for i, e in enumerate(stored) if e.task_updates and e.text == "see #1"]
    stored[at] = dataclasses.replace(stored[at], text="needs work")
    restored = Engine.restore(list(stored), Limits(), sink=stored.append, clock=clock)
    assert [r["verdict"] for r in reviews(restored)] == ["changes"]
