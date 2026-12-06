"""Reviews owed after a seat's context is compacted, and the hub route a harness hook reports to.

Jim asked for a deterministic trigger after compaction, a self-review after a few held turns,
and a peer review of the same posts (transcript of 2026-12-06, entries 2756 and 2790; plan
item 6 in `docs/notes/grab-bag-plan.md`). These tests pin when each prompt reaches which seat,
that a rejoin without a hub restart counts as a report, and that a restore keeps what is owed.
"""

from pathlib import Path

import anyio
import httpx
import pytest
from conftest import Agent, start_hub, stop_hub
from test_engine import seated

from roundtable.engine import Engine, Refusal
from roundtable.entry import Entry
from roundtable.limits import Limits


def running(after: int = 1) -> tuple[Engine, list[Entry], object, dict[str, str]]:
    """Builds a started session of seats a, b and c that reviews `after` turns after a report."""
    engine, stored, clock, keys = seated(3, review_after_turns=after)
    engine.start("goal")
    return engine, stored, clock, dict(zip(("a", "b", "c"), keys, strict=True))


def turn(engine: Engine, keys: dict[str, str]) -> tuple[str, str]:
    """Has the holder post once; returns its name and the review its turn carried."""
    holder = engine.status().holder or ""
    prompt = engine.review_prompt(holder)
    engine.post(keys[holder], f"{holder} posts")
    return holder, prompt


def test_the_seat_reviews_itself_after_its_turns_then_the_next_seat_reviews_it() -> (
    None
):
    engine, _stored, _clock, keys = running(after=1)
    report = engine.report_compaction("B")  # case-insensitive, like /msg

    seen = [turn(engine, keys) for _ in range(6)]

    assert seen[0] == ("a", "")
    assert seen[1] == ("b", "")  # b's first turn back is one of its `after` turns
    assert seen[2] == ("c", "")
    assert seen[3][0] == "a" and seen[3][1] == ""
    holder, prompt = seen[4]
    assert holder == "b" and f"compacted at #{report.seq}" in prompt
    assert "AGENTS.md" in prompt
    holder, prompt = seen[5]
    assert holder == "c" and prompt.startswith(
        f"b's context was compacted at #{report.seq}"
    )
    assert engine.review_prompt(engine.status().holder or "") == ""


def test_with_no_turns_to_wait_the_seat_reviews_on_its_first_turn_back() -> None:
    engine, _stored, _clock, keys = running(after=0)
    engine.report_compaction("a")
    holder, prompt = turn(engine, keys)
    assert holder == "a" and "Your context was compacted" in prompt
    holder, prompt = turn(engine, keys)
    assert holder == "b" and prompt.startswith("a's context")


def test_a_second_report_restarts_the_count() -> None:
    engine, _stored, _clock, keys = running(after=0)
    engine.report_compaction("b")
    turn(engine, keys)  # a
    second = engine.report_compaction("b")
    holder, prompt = turn(engine, keys)
    assert holder == "b" and f"#{second.seq}" in prompt


def test_an_unknown_seat_is_refused() -> None:
    engine, _stored, _clock, _keys = running()
    with pytest.raises(Refusal, match="No seat is named"):
        engine.report_compaction("nobody")


def test_a_rejoin_without_a_hub_restart_counts_as_a_compaction() -> None:
    # A seat whose agent lost the connection on its own side, as at entry 2558.
    engine, stored, _clock, _keys = running()
    engine.join("b", "back after losing its context")
    assert any((e.event or {}).get("source") == "rejoin" for e in stored)


def test_a_rejoin_after_a_hub_restart_does_not() -> None:
    _engine, stored, clock, _keys = running()
    again = Engine.restore(list(stored), Limits(), sink=stored.append, clock=clock)
    again.join("b", "back after the restart")
    assert not any((e.event or {}).get("type") == "compacted" for e in stored)


def test_a_restore_keeps_the_review_owed() -> None:
    engine, stored, clock, _keys = running(after=0)
    report = engine.report_compaction("a")

    again = Engine.restore(
        list(stored), Limits(review_after_turns=0), sink=lambda _e: None, clock=clock
    )

    assert f"#{report.seq}" in again.review_prompt("a")


def test_the_route_records_a_report_and_the_seat_is_told_on_its_turn(
    tmp_path: Path,
) -> None:
    """Through the real hub, as a harness hook would call it."""
    anyio.run(_route, tmp_path)


async def _route(tmp_path: Path) -> None:
    hub = start_hub(tmp_path, "--wait-hold-s", "2", "--review-after-turns", "0")
    try:
        async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
            await a.join()
            await b.join()
            assert hub.human("/start compaction")["ok"]
            async with httpx.AsyncClient() as client:
                bad = await client.post(f"{hub.base}/compacted", json={"seat": "zed"})
                ok = await client.post(f"{hub.base}/compacted", json={"seat": "A"})
            assert bad.status_code == 404, bad.text
            assert ok.status_code == 200, ok.text
            reply = await a.wait_until("your_turn")
            assert "Your context was compacted" in reply
    finally:
        stop_hub(hub)


def test_a_repeated_report_before_the_seat_posts_records_nothing_new() -> None:
    # Two hooks in one harness can fire for one compaction (#2815).
    engine, stored, _clock, _keys = running()
    first = engine.report_compaction("b")
    again = engine.report_compaction("b")
    assert again.seq == first.seq
    assert len([e for e in stored if (e.event or {}).get("type") == "compacted"]) == 1


# ----- Reviews triggered by stumbles, and turns owing more than one (entries 2802, 2818) -----


def test_stumbles_reaching_the_warning_mark_trigger_a_review_at_once() -> None:
    engine, stored, clock, keys = seated(
        3, turn_timeout_s=10, stumble_warn=2, timeout_pause_after=20
    )
    engine.start("goal")
    keys = dict(zip(("a", "b", "c"), keys, strict=True))
    engine.post(keys["a"], "a's earlier post")
    for _ in range(2):  # b times out twice, with c and a posting between
        clock.advance(10)
        engine.tick()
        turn(engine, keys)
        turn(engine, keys)

    [slip] = [e for e in stored if (e.event or {}).get("source") == "slip"]
    assert slip.event["name"] == "b"
    holder, prompt = turn(engine, keys)
    assert holder == "b" and prompt.startswith("Your stumbles reached the warning mark")
    assert "Near compaction set to no" in prompt
    holder, prompt = turn(engine, keys)
    assert holder == "c" and prompt.startswith("b's stumbles reached the warning mark")


def test_a_turn_owing_its_own_review_and_a_peer_review_carries_both() -> None:
    engine, _stored, _clock, keys = running(after=0)
    engine.report_compaction("a")
    engine.report_compaction("b")
    holder, prompt = turn(engine, keys)
    assert holder == "a" and "Your context was compacted" in prompt
    holder, prompt = turn(engine, keys)
    assert holder == "b"
    assert "Your context was compacted" in prompt
    assert "a's context was compacted" in prompt


def test_private_lines_are_not_turns() -> None:
    # A seat answering the human privately neither advances nor clears its review (#2819).
    engine, _stored, _clock, keys = running(after=0)
    engine.report_compaction("a")
    engine.human_msg("a", "a private question")
    engine.reply(keys["a"], "a private answer")
    holder, prompt = turn(engine, keys)
    assert holder == "a" and "Your context was compacted" in prompt


def test_a_refused_post_that_reaches_the_mark_still_writes_nothing() -> None:
    # A ledger refusal is a stumble, and a refused post must leave no trace; the slip
    # review waits for the next entry written.
    engine, stored, _clock, keys = seated(3, stumble_warn=1)
    engine.start("goal")
    keys = dict(zip(("a", "b", "c"), keys, strict=True))
    before = len(stored)
    with pytest.raises(Refusal):
        engine.post(keys["a"], "claim", task_updates=[{"id": "T99", "claim": True}])
    assert len(stored) == before

    engine.post(keys["a"], "a posts properly")
    assert stored[-1].event and stored[-1].event["source"] == "slip"
    assert stored[-2].text == "a posts properly"
