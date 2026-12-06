"""The human's private line to one seat, `/msg`, and the seat's private answer, `reply`.

Jim approved the design at entry 2556 of the transcript of 2026-12-06 (A27, entries 2482 and
2484). These tests pin its four promises: only the named seat is sent the line; it wakes that
seat's waiting call at once; neither the line nor the answer takes a turn, cancels a pass or
moves the token; and a seat can answer only what it was asked, once.
"""

import time
from pathlib import Path

import anyio
import pytest
from conftest import Agent, start_hub, stop_hub
from test_engine import seated

from roundtable.engine import HUMAN, Engine, Refusal, Seat, TurnStatus
from roundtable.entry import Entry
from roundtable.human_commands import handle_line
from roundtable.limits import Limits


def running(n: int = 3) -> tuple[Engine, list[Entry], object, dict[str, str]]:
    """Builds a started session of seats a, b, c...; returns their keys by name."""
    engine, stored, clock, keys = seated(n)
    engine.start("goal")
    names = [chr(ord("a") + i) for i in range(n)]
    return engine, stored, clock, dict(zip(names, keys, strict=True))


def test_only_the_named_seat_is_sent_the_line() -> None:
    engine, _stored, _clock, keys = running()
    for key in keys.values():
        engine.take_new(key)

    reply = handle_line(engine, "/msg b what is T224's state?")

    assert reply.ok, reply.text
    assert [e.text for e in engine.take_new(keys["b"])] == ["what is T224's state?"]
    assert engine.take_new(keys["a"]) == []
    assert engine.take_new(keys["c"]) == []
    seen_by_c, _ = engine.read_transcript(keys["c"], 0)
    assert not any(e.to for e in seen_by_c)
    seen_by_human, _ = engine.read_transcript(None, 0)
    assert any(e.to == "b" for e in seen_by_human)


def test_the_line_and_the_answer_leave_turns_and_passes_alone() -> None:
    # A public human line cancels the round's passes; a private one must not, or a /msg
    # would stop the table from ever pausing.
    engine, _stored, _clock, keys = running()
    engine.post(keys["a"], "", kind="pass")
    holder = engine.status().holder

    engine.human_msg("c", "a quick question")
    engine.reply(keys["c"], "a quick answer")

    assert engine.status().holder == holder == "b"
    assert engine.status_for(keys["c"]) is TurnStatus.WAITING
    engine.post(keys["b"], "", kind="pass")
    engine.post(keys["c"], "", kind="pass")
    assert engine.status().state == "paused"


def test_a_seat_answers_each_line_once_and_only_when_asked() -> None:
    engine, _stored, _clock, keys = running()
    with pytest.raises(Refusal, match="nothing to you privately"):
        engine.reply(keys["b"], "unprompted")

    engine.human_msg("b", "one")
    engine.reply(keys["b"], "answer")
    with pytest.raises(Refusal, match="nothing to you privately"):
        engine.reply(keys["b"], "second answer")

    engine.human_msg("b", "two")
    assert engine.reply(keys["b"], "answer two").to == HUMAN


def test_a_line_to_no_seat_or_with_no_text_is_refused() -> None:
    engine, _stored, _clock, _keys = running()
    assert not handle_line(engine, "/msg nobody hello").ok
    assert not handle_line(engine, "/msg b").ok


def test_the_waiting_flag_clears_once_the_seat_is_sent_the_line() -> None:
    engine, _stored, _clock, keys = running()
    engine.take_new(keys["b"])
    assert not engine.has_private_waiting(keys["b"])
    engine.human_msg("b", "ping")
    assert engine.has_private_waiting(keys["b"])
    assert not engine.has_private_waiting(keys["a"])
    engine.take_new(keys["b"])
    assert not engine.has_private_waiting(keys["b"])


def test_the_catch_up_leaves_private_lines_out() -> None:
    engine, _stored, _clock, keys = running()
    engine.post(keys["a"], "public work")
    engine.human_msg("b", "secret question")
    assert "secret question" not in (engine.catchup() or "")


def test_a_restore_keeps_lines_private() -> None:
    engine, stored, clock, keys = running()
    engine.human_msg("c", "private")
    engine.reply(keys["c"], "answer")

    again = Engine.restore(
        [Entry.from_json(e.to_json()) for e in stored],
        Limits(),
        sink=lambda _e: None,
        clock=clock,
    )

    assert [e.to for e in again.entries if e.to] == ["c", HUMAN]
    a_back = again.join("a", "back").key
    c_back = again.join("c", "back").key
    assert not any(e.to for e in again.read_transcript(a_back, 0)[0])
    assert len([e for e in again.read_transcript(c_back, 0)[0] if e.to]) == 2


@pytest.mark.anyio
async def test_a_line_wakes_a_waiting_seat_at_once(tmp_path: Path) -> None:
    """The hold is long, so only the wake can make the call return quickly."""
    hub = start_hub(tmp_path, "--wait-hold-s", "60")
    try:
        async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
            await a.join()
            await b.join()
            assert hub.human("/start private lines")["ok"]
            await a.wait_until("your_turn")
            await b.call("read_transcript", key=b.key, since_seq=0)

            async def send_soon() -> None:
                await anyio.sleep(1)
                await anyio.to_thread.run_sync(hub.human, "/msg b are you there?")

            started = time.monotonic()
            async with anyio.create_task_group() as tg:
                tg.start_soon(send_soon)
                ok, reply = await b.call("wait_for_turn", key=b.key)
            assert ok, reply
            assert time.monotonic() - started < 20
            assert reply.startswith("status: waiting")
            assert "[private] jim to b:\nare you there?" in reply
            assert "reply(key, text)" in reply

            ok, answer = await b.call("reply", key=b.key, text="here")
            assert ok, answer
            assert "The token has not moved" in answer
            ok, still = await a.call("wait_for_turn", key=a.key)
            assert still.startswith("status: your_turn")
            assert "here" not in still
    finally:
        stop_hub(hub)


def test_the_recipient_is_resolved_case_insensitively_and_recorded_exact() -> None:
    engine, _stored, _clock, keys = running()
    for key in keys.values():
        engine.take_new(key)

    reply = handle_line(engine, "/msg B wrong-case name still lands")

    assert reply.ok, reply.text
    assert reply.text.startswith("Sent privately to b "), reply.text
    assert [e.text for e in engine.take_new(keys["b"])] == ["wrong-case name still lands"]
    assert engine.take_new(keys["a"]) == []


def test_a_legacy_case_twin_resolves_on_the_exact_spelling() -> None:
    # A transcript from before case-insensitive joins can hold both spellings; a
    # restored twin arrives through the replayed join event, never through join().
    engine, _stored, _clock, keys = running()
    for key in keys.values():
        engine.take_new(key)
    engine._seats.append(Seat("B", "legacy twin", "bkey", 1))

    assert handle_line(engine, "/msg b for the lowercase one").ok
    assert handle_line(engine, "/msg B for the capital one").ok

    assert [e.text for e in engine.take_new(keys["b"])] == ["for the lowercase one"]


def test_a_third_spelling_between_legacy_twins_is_refused_naming_both() -> None:
    # Both twins may exist only in a restored legacy transcript; a spelling that
    # matches neither exactly resolves to neither of them, and says why.
    engine, _stored, _clock, _keys = running()
    engine._seats.append(Seat("Twin", "legacy twin", "tkey", 1))
    engine._seats.append(Seat("twin", "legacy twin", "tkey2", 1))

    reply = handle_line(engine, "/msg TWIN which one")

    assert not reply.ok
    assert "Twin, twin" in reply.text
