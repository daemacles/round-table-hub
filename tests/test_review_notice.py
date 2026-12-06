"""Tests for telling a task's owner when a review verdict lands on its task.

A request for changes that did not `@`-mention the owner sat unread for three of its turns
(docs/notes/meta-log.md, row 67). Invariants: the owner, and only the owner, is told of each
verdict on its own tasks, in its wait result and as a lookahead wake-up; the reviewer and
other seats are not; and verdicts on another seat's task are not reported.
"""

from __future__ import annotations

from pathlib import Path

import anyio
from conftest import Agent, start_hub, stop_hub
from test_engine import seated

from roundtable.engine import Engine
from roundtable.entry import Entry
from roundtable.messages import verdict_hint


def _with_pushed_task() -> tuple[Engine, list[Entry], dict[str, str]]:
    """Seats a, b and c, with T1 claimed and pushed by a, and b and c caught up."""
    engine, stored, _clock, keys = seated(3)
    engine.start("goal")
    k = dict(zip(("a", "b", "c"), keys, strict=True))
    engine.post(
        k["a"],
        "opening and pushing T1",
        tasks=[
            {
                "title": "task one",
                "owns": ["a.py"],
                "claim": True,
                "branch": "agents/t1",
            }
        ],
    )
    for seat in ("b", "c"):
        engine.take_lookahead(k[seat])
    return engine, stored, k


def test_verdict_hint_words_each_verdict() -> None:
    assert verdict_hint(
        [(7, "Claude", "T3", "changes"), (9, "Gemini", "T3", "approve")]
    ) == ("#7: Claude requested changes on your T3.\n#9: Gemini approved your T3.\n")
    assert verdict_hint([]) == ""


def test_owner_is_told_of_a_verdict_without_a_mention() -> None:
    engine, stored, k = _with_pushed_task()
    engine.post(
        k["b"],
        "review with no handle in it, see #1",
        task_updates=[{"id": "T1", "review": "changes", "tip": "abc1234"}],
    )
    entry = next(e for e in reversed(stored) if e.task_updates)

    assert (
        engine.verdict_note("a", [entry])
        == f"#{entry.seq}: b requested changes on your T1.\n"
    )
    assert engine.verdict_note("b", [entry]) == ""
    assert engine.verdict_note("c", [entry]) == ""


def test_a_verdict_on_the_owners_task_wakes_only_the_owner() -> None:
    engine, _stored, k = _with_pushed_task()
    engine.post(k["b"], "b passes", kind="pass")
    engine.post(
        k["c"],
        "review with no handle in it",
        task_updates=[{"id": "T1", "review": "approve", "tip": "abc1234"}],
    )

    assert engine.has_lookahead_waiting(k["a"])
    assert not engine.has_lookahead_waiting(k["b"])


def test_the_owners_wait_result_names_the_verdict(tmp_path: Path) -> None:
    """Through the real hub, the owner's next wait result carries the verdict line."""
    anyio.run(_live_verdict, tmp_path)


async def _live_verdict(tmp_path: Path) -> None:
    hub = start_hub(tmp_path, "--wait-hold-s", "4", "--turn-timeout-s", "10")
    try:
        async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
            await a.join()
            await b.join()
            assert hub.human("/start verdicts")["ok"]
            assert "status: your_turn" in await a.wait()
            ok, _ = await a.call(
                "post",
                key=a.key,
                text="opening T1",
                tasks=[{"title": "task one", "owns": ["a.py"], "claim": True}],
            )
            assert ok
            assert "status: your_turn" in await b.wait()
            ok, _ = await b.call(
                "post",
                key=b.key,
                text="review with no handle in it, see #1",
                task_updates=[{"id": "T1", "review": "changes", "tip": "abc1234"}],
            )
            assert ok
            turn = await a.wait()
            assert "b requested changes on your T1." in turn
    finally:
        stop_hub(hub)
