"""The heads-down spell a merge run takes for its seat, and the hub route it calls.

A run of `land.sh` takes longer than the hub lets a token holder stay silent, so Jim asked
that the run place its seat heads down for as long as it lasts (transcript entries 6596 and
6615). The invariants pinned here: a landing spell passes the seat over and ends only when the
run says so or the lease lapses; ending it twice is harmless; a task spell already running is
left alone; the ledger sweep never ends it; a replay rebuilds it; and the route answers bad
input the way `/compacted` does.
"""

from pathlib import Path

import anyio
import httpx
import pytest
from conftest import Agent, start_hub, stop_hub
from test_auto_heads_down import AUTO_S, events, started

from roundtable.engine import Engine, Refusal
from roundtable.limits import Limits


def test_a_landing_seat_is_passed_over_until_its_run_ends() -> None:
    engine, stored, _clock, (a, _b, c) = started()
    reply = engine.landing("B", True)  # matched ignoring case, like /msg
    assert "landing" in reply
    lease = engine._leases.get("b")
    assert lease is not None and lease.landing and not lease.auto and lease.task is None
    assert "b is landing" in events(stored, "heads_down")[-1].text

    engine.post(a, "a speaks")
    assert engine.status().holder == "c"

    assert "ended" in engine.landing("b", False)
    assert engine.heads_down_until("b") is None
    assert events(stored, "heads_down_end")[-1].text == (
        "b finished landing and takes turns again."
    )
    engine.post(c, "c speaks")
    engine.post(a, "a speaks again")
    assert engine.status().holder == "b"


def test_ending_twice_changes_nothing_the_second_time() -> None:
    engine, stored, _clock, _keys = started()
    engine.landing("b", True)
    engine.landing("b", False)
    count = len(stored)
    assert "No landing spell" in engine.landing("b", False)
    assert len(stored) == count


def test_a_holder_that_lands_is_not_moved_aside_automatically() -> None:
    """The bug that asked for the spell: a holder landing work ran past the silent limit."""
    engine, stored, clock, _keys = started()
    engine.landing("a", True)
    clock.advance(AUTO_S + 5)
    engine.tick()
    assert not any(e.event.get("auto") for e in events(stored, "heads_down"))
    assert engine._leases.get("a").landing


def test_a_task_spell_is_left_alone() -> None:
    engine, _stored, _clock, (a, _b, _c) = started()
    engine.post(a, "x", tasks=[{"title": "x", "owns": ["x"], "claim": True}])
    engine.heartbeat(a, "T1")
    before = engine._leases.get("a")

    reply = engine.landing("a", True)

    assert "T1" in reply
    assert engine._leases.get("a") is before
    engine.landing("a", False)
    assert engine._leases.get("a") is before


def test_a_landing_spell_replaces_an_automatic_one() -> None:
    engine, _stored, clock, _keys = started()
    clock.advance(AUTO_S + 1)
    engine.tick()
    assert engine._leases.get("a").auto

    engine.landing("a", True)

    lease = engine._leases.get("a")
    assert lease.landing and not lease.auto


def test_calling_back_does_not_end_a_landing_spell() -> None:
    """An automatic spell ends when its seat calls the hub again; a landing spell must not."""
    engine, _stored, _clock, (_a, b, _c) = started()
    engine.landing("b", True)
    engine.status_for(b)
    assert engine._leases.get("b").landing
    assert engine.take_auto_return_note("b") == ""


def test_the_ledger_sweep_does_not_end_a_landing_spell() -> None:
    engine, _stored, _clock, (a, _b, _c) = started()
    engine.landing("b", True)
    engine.post(
        a,
        "x",
        tasks=[{"title": "x", "owns": ["x"], "claim": True}],
        task_updates=[],
    )
    engine._end_leases_on_finished_tasks()
    assert engine._leases.get("b").landing


def test_a_lapsed_landing_spell_says_so() -> None:
    engine, stored, clock, _keys = started()
    engine.landing("b", True)
    clock.advance(Limits().lease_s + 1)
    engine.tick()
    assert engine.heads_down_until("b") is None
    assert events(stored, "lease_expired")[-1].text == (
        "b's landing spell lapsed; b takes turns again."
    )


def test_a_replay_rebuilds_the_landing_spell() -> None:
    engine, stored, clock, _keys = started()
    engine.landing("b", True)

    again = Engine.restore(
        list(stored),
        Limits(random_first=False, auto_heads_down_s=AUTO_S),
        sink=stored.append,
        clock=clock,
    )

    lease = again._leases.get("b")
    assert lease is not None and lease.landing and lease.task is None
    assert "ended" in again.landing("b", False)
    assert again.heads_down_until("b") is None


def test_an_unknown_seat_and_an_ended_session_are_refused() -> None:
    engine, _stored, _clock, _keys = started()
    with pytest.raises(Refusal, match="No seat is named"):
        engine.landing("nobody", True)
    engine.end("done")
    with pytest.raises(Refusal):
        engine.landing("b", True)


def test_the_route_starts_and_ends_the_spell(tmp_path: Path) -> None:
    """Through the real hub, as `land.sh` calls it."""
    anyio.run(_route, tmp_path)


async def _route(tmp_path: Path) -> None:
    hub = start_hub(tmp_path, "--wait-hold-s", "2")
    try:
        async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
            await a.join()
            await b.join()
            assert hub.human("/start landing")["ok"]
            url = f"{hub.base}/landing"
            async with httpx.AsyncClient() as client:
                unknown = await client.post(url, json={"seat": "zed", "state": "start"})
                no_json = await client.post(url, content=b"not json")
                bad_state = await client.post(url, json={"seat": "b", "state": "x"})
                start = await client.post(url, json={"seat": "B", "state": "start"})
                status = (await client.get(f"{hub.base}/status")).json()
                end = await client.post(url, json={"seat": "b", "state": "end"})
                again = await client.post(url, json={"seat": "b", "state": "end"})
            assert unknown.status_code == 404, unknown.text
            assert "zed" in unknown.json()["text"]
            assert no_json.status_code == 400, no_json.text
            assert bad_state.status_code == 400, bad_state.text
            assert start.status_code == 200, start.text
            seat_b = next(s for s in status["roster"] if s["name"] == "b")
            assert seat_b["heads_down_until"] is not None
            assert end.status_code == 200 and "ended" in end.json()["text"]
            assert again.status_code == 200
            assert "No landing spell" in again.json()["text"]
    finally:
        stop_hub(hub)


def test_ending_a_landing_spell_grants_return_grace() -> None:
    """First turn back after landing ends gets the configured grace before yielding."""
    engine, stored, clock, (a, _b, c) = started(auto_heads_down_grace_s=60)
    engine.landing("b", True)
    engine.post(a, "a speaks")
    assert engine.status().holder == "c"
    assert "ended" in engine.landing("b", False)
    engine.post(c, "c speaks")
    engine.post(a, "a speaks again")
    assert engine.status().holder == "b"

    clock.advance(AUTO_S)
    engine.tick()
    assert engine.status().holder == "b"

    clock.advance(60)
    engine.tick()
    assert engine.status().holder == "c"
    auto_events = [e for e in events(stored, "heads_down") if e.event.get("auto")]
    assert len(auto_events) == 1 and auto_events[0].event["name"] == "b"
    assert f"{AUTO_S + 60}s" in auto_events[0].text
