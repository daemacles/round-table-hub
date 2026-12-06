"""Tests for opt-in wait_for_turn lookahead and the separate lookahead cursor.

Covers engine trigger filtering, cursor isolation across lookahead and rejoin,
duplicate-free merging into real turns, and live MCP Hub wakeups while another
seat still holds the token (plan item 1, transcript entry 2756).
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import anyio
from conftest import Agent, start_hub, stop_hub
from test_engine import seated

from roundtable.engine import Engine


def _start_three() -> tuple[Engine, list[object], dict[str, str]]:
    engine, stored, _clock, keys = seated(3)
    engine.start("goal")
    return engine, stored, dict(zip(("a", "b", "c"), keys, strict=True))


# Engine trigger and cursor isolation tests


def test_ordinary_posts_do_not_trigger_lookahead() -> None:
    engine, _stored, keys = _start_three()
    engine.post(keys["a"], "ordinary progress update")

    assert not engine.has_lookahead_waiting(keys["b"])
    assert not engine.has_lookahead_waiting(keys["c"])


def test_mention_triggers_only_mentioned_seat_and_human_line_triggers_all() -> None:
    engine, _stored, keys = _start_three()
    engine.post(keys["a"], "question for @c only")

    assert not engine.has_lookahead_waiting(keys["b"])
    assert engine.has_lookahead_waiting(keys["c"])

    previewed = engine.take_lookahead(keys["c"])
    assert any("question for @c only" in e.text for e in previewed)
    assert not engine.has_lookahead_waiting(keys["c"])

    # A public human line arrives immediately and wakes waiting seats while b holds the token.
    assert engine.human_say("human guidance") is False

    assert engine.status().holder == "b"
    assert engine.has_lookahead_waiting(keys["a"])
    assert engine.has_lookahead_waiting(keys["c"])
    assert any("human guidance" in e.text for e in engine.take_new(keys["b"]))
    engine.post(keys["b"], "b replies")


def test_pushed_task_triggers_lookahead_for_others_not_pusher() -> None:
    engine, _stored, keys = _start_three()
    engine.post(
        keys["a"],
        "opening task",
        tasks=[{"title": "task one", "owns": ["a.py"], "claim": True}],
    )
    assert not engine.has_lookahead_waiting(keys["b"])

    engine.post(
        keys["b"],
        "a passes then b pushes",
        tasks=[
            {
                "title": "already pushed",
                "owns": ["b.py"],
                "claim": True,
                "branch": "agents/b-work",
            }
        ],
    )
    assert engine.has_lookahead_waiting(keys["a"])
    assert engine.has_lookahead_waiting(keys["c"])
    assert not engine.has_lookahead_waiting(keys["b"])

    # task_updates with status="pushed" by T1's owner (a) wakes b and c.
    engine.post(keys["c"], "c passes", kind="pass")
    engine.take_lookahead(keys["a"])
    engine.post(
        keys["a"],
        "t1 pushed",
        task_updates=[{"id": "T1", "status": "pushed", "branch": "agents/t1"}],
    )
    assert engine.has_lookahead_waiting(keys["b"])
    assert engine.has_lookahead_waiting(keys["c"])
    assert not engine.has_lookahead_waiting(keys["a"])


def test_lookahead_cursor_merges_without_reread_and_resets_on_rejoin() -> None:
    engine, _stored, keys = _start_three()
    engine.post(keys["a"], "hey @c check this")

    previewed = engine.take_lookahead(keys["c"])
    assert any("hey @c check this" in e.text for e in previewed)

    # New post arrives after lookahead while c still waits.
    engine.post(keys["b"], "b follow-up")
    turn_entries = engine.take_new(keys["c"])
    texts = [e.text for e in turn_entries]
    assert all("hey @c check this" not in t for t in texts)
    assert any("b follow-up" in t for t in texts)

    # Now preview something new, then rejoin without taking a turn: the entry returns.
    engine.post(keys["c"], "c passes", kind="pass")
    engine.post(keys["a"], "ping @b after pass")
    assert engine.has_lookahead_waiting(keys["b"])
    engine.take_lookahead(keys["b"])

    rejoined = engine.join("b", "rejoined after compaction")
    assert any("ping @b after pass" in e.text for e in rejoined.entries)


# Live MCP Hub integration tests


def test_wait_for_turn_lookahead_wakes_early_then_merges_cleanly(
    tmp_path: Path,
) -> None:
    """Real Hub returns lookahead early for opt-in caller, never for default."""
    anyio.run(_live_lookahead, tmp_path)


async def _live_lookahead(tmp_path: Path) -> None:
    hub = start_hub(tmp_path, "--wait-hold-s", "4", "--turn-timeout-s", "10")
    try:
        async with (
            Agent(hub.url, "a") as a,
            Agent(hub.url, "b") as b,
            Agent(hub.url, "c") as c,
        ):
            await a.join()
            await b.join()
            await c.join()
            assert hub.human("/start lookahead")["ok"]

            first_turn = await a.wait()
            assert "status: your_turn" in first_turn

            # c opts into lookahead; b waits normally.
            wait_c = asyncio.create_task(
                c.call("wait_for_turn", key=c.key, lookahead=True)
            )
            wait_b = asyncio.create_task(b.call("wait_for_turn", key=b.key))
            await asyncio.sleep(0.1)

            # a mentions @c and passes token to b.
            ok_post, _ = await a.call("post", key=a.key, text="ping @c ready early")
            assert ok_post

            ok_c, look_text = await wait_c
            assert ok_c
            assert look_text.startswith("status: lookahead |")
            assert "Prepare read-only" in look_text
            assert "ping @c ready early" in look_text

            # Wait briefly to confirm lookahead did not deliver b's turn as lookahead.
            ok_b, b_text = await wait_b
            assert ok_b
            assert b_text.startswith("status: your_turn |")

            # c waits again; when b posts, c gets your_turn without repeating a's post.
            wait_c_turn = asyncio.create_task(
                c.call("wait_for_turn", key=c.key, lookahead=True)
            )
            await asyncio.sleep(0.1)
            ok_b_post, _ = await b.call("post", key=b.key, text="b finishes round")
            assert ok_b_post

            ok_c2, c_turn_text = await wait_c_turn
            assert ok_c2
            assert c_turn_text.startswith("status: your_turn |")
            assert "ping @c ready early" not in c_turn_text
            assert "b finishes round" in c_turn_text

            # Calling lookahead=True while holding the token returns your_turn.
            ok_hold, hold_text = await c.call("wait_for_turn", key=c.key, lookahead=True)
            assert ok_hold
            assert hold_text.startswith("status: your_turn |")

            # Human line mid-turn wakes waiting lookahead seats at once without changing the
            # current holder or turn deadline, and records arrival in hub.log.
            wait_a_human = asyncio.create_task(
                a.call("wait_for_turn", key=a.key, lookahead=True)
            )
            await asyncio.sleep(0.1)
            before = hub.status()
            assert before["holder"] == "c"
            human_reply = hub.human("human headstart")
            assert human_reply["ok"] and human_reply["queued"] is False
            ok_a_hum, hum_text = await wait_a_human
            assert ok_a_hum
            assert hum_text.startswith("status: lookahead |")
            assert "human headstart" in hum_text
            after = hub.status()
            assert after["holder"] == "c"
            assert after["deadline"] == before["deadline"]
            log_text = (hub.transcript_dir / "hub.log").read_text(encoding="utf-8")
            assert "human: ok: 'human headstart'" in log_text
            assert "post: jim seq=" in log_text

            # Private /msg returns immediately without status: lookahead.
            wait_a_priv = asyncio.create_task(
                a.call("wait_for_turn", key=a.key, lookahead=True)
            )
            await asyncio.sleep(0.1)
            assert hub.human("/msg a secret note")["ok"]
            ok_a_priv, priv_text = await wait_a_priv
            assert ok_a_priv
            assert priv_text.startswith("status: waiting |")
            assert "secret note" in priv_text
    finally:
        stop_hub(hub)
