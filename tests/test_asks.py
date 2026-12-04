"""The human's to-do list of agent requests: opening, striking, reopening and surviving restarts.

Jim asked for outstanding asks to be tracked so none are lost (transcript of 2026-12-03,
entry 173). The invariants: asks are opened only by an accepted post and numbered `A1`, `A2`
and so on for the whole session, never reused; striking or reopening twice changes nothing
the second time and records nothing; an unknown name is refused with nothing recorded; and a
restored session lists exactly what was open before. The first six tests were drafted by
QwenFlash against the contract in transcript entry 182, with the open questions ruled on in
entry 185.
"""

import httpx
import pytest
from conftest import Agent, HubProcess
from test_engine import seated

from roundtable.engine import Engine, Refusal
from roundtable.human_commands import handle_line
from roundtable.limits import Limits
from roundtable.messages import render_entry


def open_asks(engine: Engine) -> list[str]:
    """Returns the names `/asks` lists, such as ["A1", "A3"]."""
    reply = handle_line(engine, "/asks")
    assert reply.ok
    return [
        line.split()[2].rstrip(":")
        for line in reply.text.splitlines()
        if line.startswith("[")
    ]


def listed(hub: HubProcess, include_closed: bool = False) -> list[dict]:
    """Returns the asks the hub's read-only route lists."""
    query = "?all=1" if include_closed else ""
    return httpx.get(f"{hub.base}/human/asks{query}", timeout=10).json()["asks"]


def ask_events(stored: list, kind: str) -> int:
    """Counts the hub events of one ask event type."""
    return sum(1 for e in stored if e.event and e.event["type"] == kind)


def test_post_asks_open_numbered_ids_and_appear_in_asks() -> None:
    engine, _stored, _clock, (a, _b) = seated(2)
    engine.start("goal")
    engine.post(a, "need a merge", asks=["merge agents/x", "restart hub"])
    assert open_asks(engine) == ["A1", "A2"]


def test_closes_on_post_strikes_an_ask() -> None:
    engine, _stored, _clock, (a, b) = seated(2)
    engine.start("goal")
    engine.post(a, "please merge", asks=["merge agents/x"])
    engine.post(b, "merged now", closes=["A1"])
    assert open_asks(engine) == []
    assert handle_line(engine, "/done A1").ok


def test_done_unknown_id_is_refused_without_side_effects() -> None:
    engine, stored, _clock, (a, _b) = seated(2)
    engine.start("goal")
    engine.post(a, "x", asks=["real ask"])
    before = len(stored)
    reply = handle_line(engine, "/done A99")
    assert not reply.ok and "A99" in reply.text
    assert open_asks(engine) == ["A1"]
    assert len(stored) == before


def test_double_close_is_idempotent() -> None:
    engine, stored, _clock, (a, _b) = seated(2)
    engine.start("goal")
    engine.post(a, "x", asks=["merge agents/x"])
    assert handle_line(engine, "/done A1").ok
    again = handle_line(engine, "/done a1")
    assert again.ok and "already struck" in again.text
    listing = handle_line(engine, "/asks all")
    assert listing.ok and listing.text.count("A1") == 1
    assert "[x] A1" in listing.text
    assert ask_events(stored, "ask_closed") == 1


def test_asks_survive_restore_and_ids_are_not_reused() -> None:
    engine, stored, clock, (a, _b) = seated(2)
    engine.start("goal")
    engine.post(a, "x", asks=["merge agents/x", "restart hub"])
    assert handle_line(engine, "/done A1").ok
    restored = Engine.restore(list(stored), Limits(), sink=stored.append, clock=clock)
    keys = {n: restored.join(n, "rejoin").key for n in ("a", "b")}
    assert open_asks(restored) == ["A2"]
    # A restored session reopens paused; resume it so the token holder can post.
    restored.resume()
    restored.post(keys[restored.status().holder], "y", asks=["third thing"])
    assert open_asks(restored) == ["A2", "A3"]


def test_asks_list_on_a_pass_is_accepted() -> None:
    # A pass declines to speak, not to update the list; striking a finished ask is a common
    # reason to pass.
    engine, _stored, _clock, (a, _b) = seated(2)
    engine.start("goal")
    engine.post(a, "", kind="pass", asks=["quiet but urgent"])
    assert open_asks(engine) == ["A1"]


def test_post_with_an_unknown_close_is_refused_whole() -> None:
    # The post and its list changes land together or not at all.
    engine, stored, _clock, (a, _b) = seated(2)
    engine.start("goal")
    before = len(stored)
    with pytest.raises(Refusal, match="A7"):
        engine.post(a, "hello", asks=["new"], closes=["A7"])
    assert len(stored) == before
    assert engine.status().holder == "a"
    assert open_asks(engine) == []


def test_post_records_only_real_closes() -> None:
    # Striking an ask already struck, or naming one twice, leaves no trace in the record.
    engine, stored, _clock, (a, b) = seated(2)
    engine.start("goal")
    engine.post(a, "x", asks=["one", "two"])
    assert handle_line(engine, "/done A1").ok
    engine.post(b, "y", closes=["A1", "A2", "a2"])
    assert [e.closes for e in stored if e.closes] == [("A2",)]


def test_bad_ask_texts_are_refused() -> None:
    engine, _stored, _clock, (a, _b) = seated(2)
    engine.start("goal")
    with pytest.raises(Refusal):
        engine.post(a, "x", asks=["   "])
    with pytest.raises(Refusal):
        engine.post(a, "x", asks=["y"] * 11)
    with pytest.raises(Refusal):
        engine.post(a, "x", asks=["z" * 501])


def test_done_with_a_typo_strikes_none() -> None:
    engine, _stored, _clock, (a, _b) = seated(2)
    engine.start("goal")
    engine.post(a, "x", asks=["one", "two"])
    assert not handle_line(engine, "/done A1 A9").ok
    assert open_asks(engine) == ["A1", "A2"]
    reply = handle_line(engine, "/done 1, A2")
    assert reply.ok and reply.text == "Struck A1. Struck A2."


def test_reopen_puts_an_ask_back_once() -> None:
    engine, stored, _clock, (a, _b) = seated(2)
    engine.start("goal")
    engine.post(a, "x", asks=["one"])
    handle_line(engine, "/done A1")
    assert handle_line(engine, "/reopen A1").text == "Reopened A1."
    assert handle_line(engine, "/reopen A1").text == "A1 is already open."
    assert ask_events(stored, "ask_reopened") == 1
    assert open_asks(engine) == ["A1"]


def test_status_and_rendering_carry_the_asks() -> None:
    engine, stored, _clock, (a, b) = seated(2)
    engine.start("goal")
    engine.post(a, "x", asks=["merge it"])
    (item,) = engine.status().asks
    assert item["id"] == "A1" and item["by"] == "a" and item["status"] == "open"
    assert set(item) == {
        "id",
        "text",
        "by",
        "seq",
        "created_at",
        "status",
        "closed_by",
        "closed_at",
    }
    opened = next(e for e in stored if e.asks)
    assert "[asks the human: merge it]" in render_entry(opened)
    engine.post(b, "y", closes=["A1"])
    struck = next(e for e in stored if e.closes)
    assert "[strikes: A1]" in render_entry(struck)


@pytest.mark.anyio
async def test_asks_reach_agents_and_the_human_routes(hub: HubProcess) -> None:
    async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
        await a.join()
        await b.join()
        assert hub.human("/start asks")["ok"]
        await a.wait_until("your_turn")
        ok, reply = await a.call(
            "post", key=a.key, text="please merge", asks=["merge agents/x"]
        )
        assert ok, reply
        turn = await b.wait_until("your_turn")
        assert "A1: merge agents/x (a, #" in turn
        assert hub.status()["asks"][0]["id"] == "A1"
        assert [x["id"] for x in listed(hub)] == ["A1"]
        assert hub.human("/done A1")["ok"]
        assert listed(hub) == []
        assert listed(hub, include_closed=True)[0]["closed_by"] == "jim"
