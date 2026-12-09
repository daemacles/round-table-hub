"""Tests for prior-session catch-up delivery on join and live `prev#N` citation checks.

Covers reverse catch-up selection across seat-written summaries paired with companion
`Addressed to you` system events, hub-generated fallback summaries, private visibility,
omission on rejoin or missing files, and end-to-end hub `join` and `post` behaviour.
"""

from pathlib import Path

import pytest
from conftest import Agent, start_hub, stop_hub

from roundtable.console import Console
from roundtable.engine import Engine
from roundtable.entry import Entry, Kind
from roundtable.limits import Limits
from roundtable.server import Hub


def _old_engine(entries: list[Entry]) -> Engine:
    """Creates a seed engine whose entries append to `entries` for prior-session tests."""
    return Engine(Limits(), sink=entries.append, clock=lambda: 1000.0)


def _hub(engine: Engine, tmp_path: Path) -> Hub:
    """Creates a non-serving `Hub` instance for testing join formatting directly."""
    return Hub(engine, Console(tmp_path / "console.log"), port=0, web=False)


def test_join_delivers_seat_catchup_over_addressed_system_note(tmp_path: Path) -> None:
    earlier: list[Entry] = []
    old = _old_engine(earlier)
    keys = {
        "a": old.join("a", "seat a").key,
        "b": old.join("b", "seat b").key,
    }
    old.start("goal")
    first = old.status().holder
    assert first is not None
    second = "b" if first == "a" else "a"
    old.post(keys[first], "@jim check #1", kind=Kind.MESSAGE)
    old.post(keys[second], "", kind=Kind.PASS)
    r2_first = old.status().holder
    assert r2_first is not None
    r2_second = "b" if r2_first == "a" else "a"
    old.post(keys[r2_first], "", kind=Kind.PASS)
    pass_seq = old.post(keys[r2_second], "* Built thing [T1] [#4]", kind=Kind.PASS, catchup=True)
    # Earlier session has both a seat-written bullet pass and the companion system catchup.
    assert any(
        e.kind is Kind.SYSTEM and (e.event or {}).get("type") == "catchup"
        for e in earlier
    )

    stored: list[Entry] = []
    eng = Engine(
        Limits(),
        sink=stored.append,
        clock=lambda: 2000.0,
        previous={"file": "2026-12-08.jsonl", "last_seq": len(earlier)},
    )
    eng.previous_loader = lambda: earlier
    hub = _hub(eng, tmp_path)

    join_text = hub._render_join(eng.join("a", "seat a"))
    assert f"Previous session catch-up (2026-12-08.jsonl, prev#{pass_seq}):" in join_text
    assert "* Built thing [T1] [#4]" in join_text
    assert "Addressed to you:" not in join_text

    # Rejoining the same seat should not re-emit the previous-session catch-up.
    rejoin_text = hub._render_join(eng.join("a", "seat a"))
    assert "Previous session catch-up" not in rejoin_text


def test_join_falls_back_to_hub_catchup_when_seats_passed_plainly(tmp_path: Path) -> None:
    earlier: list[Entry] = []
    old = _old_engine(earlier)
    keys = {
        "a": old.join("a", "seat a").key,
        "b": old.join("b", "seat b").key,
    }
    old.start("goal")
    first = old.status().holder
    assert first is not None
    second = "b" if first == "a" else "a"
    old.post(
        keys[first],
        "opening task",
        tasks=[{"title": "prior task", "owns": ["src/roundtable/x.py"]}],
    )
    old.post(keys[second], "", kind=Kind.PASS)
    r2_first = old.status().holder
    assert r2_first is not None
    r2_second = "b" if r2_first == "a" else "a"
    old.post(keys[r2_first], "", kind=Kind.PASS)
    old.post(keys[r2_second], "", kind=Kind.PASS)

    stored: list[Entry] = []
    eng = Engine(
        Limits(),
        sink=stored.append,
        clock=lambda: 2000.0,
        previous={"file": "2026-12-08.jsonl", "last_seq": len(earlier)},
    )
    eng.previous_loader = lambda: earlier
    hub = _hub(eng, tmp_path)

    join_text = hub._render_join(eng.join("b", "seat b"))
    assert "Previous session catch-up (2026-12-08.jsonl, prev#" in join_text
    assert "Since the last pause" in join_text


def test_join_skips_prev_catchup_when_missing_empty_or_unreadable(tmp_path: Path) -> None:
    earlier: list[Entry] = []
    old = _old_engine(earlier)
    old.join("a", "seat a")

    stored: list[Entry] = []
    eng = Engine(
        Limits(),
        sink=stored.append,
        clock=lambda: 2000.0,
        previous={"file": "no-pause.jsonl", "last_seq": len(earlier)},
    )
    eng.previous_loader = lambda: earlier
    hub = _hub(eng, tmp_path)
    assert "Previous session catch-up" not in hub._render_join(eng.join("a", "seat a"))

    # An unreadable earlier file still allows joining cleanly with no catch-up note.
    stored2: list[Entry] = []
    eng2 = Engine(
        Limits(),
        sink=stored2.append,
        clock=lambda: 2000.0,
        previous={"file": "missing.jsonl", "last_seq": 4},
    )

    def broken() -> list[Entry]:
        raise OSError("missing.jsonl: gone")

    eng2.previous_loader = broken
    hub2 = _hub(eng2, tmp_path)
    assert "Previous session catch-up" not in hub2._render_join(eng2.join("a", "seat a"))


@pytest.mark.anyio
async def test_new_session_delivers_prior_catchup_and_validates_prev_citations(
    tmp_path: Path,
) -> None:
    first = start_hub(tmp_path, "--wait-hold-s", "2", name="first")
    old_name = ""
    try:
        async with Agent(first.url, "a") as a, Agent(first.url, "b") as b:
            await a.join()
            await b.join()
            assert first.human("/start session-one")["ok"]
            agents = {"a": a, "b": b}
            first_name = first.status()["holder"]
            second_name = "b" if first_name == "a" else "a"

            await agents[first_name].wait_until("your_turn")
            ok, reply = await agents[first_name].call(
                "post",
                key=agents[first_name].key,
                text="opened work in session one",
                tasks=[{"title": "work", "owns": ["src/roundtable/x.py"]}],
            )
            assert ok, reply

            await agents[second_name].wait_until("your_turn")
            ok, reply = await agents[second_name].call(
                "post", key=agents[second_name].key, text="", kind="pass"
            )
            assert ok, reply

            r2_first = first.status()["holder"]
            r2_second = "b" if r2_first == "a" else "a"

            await agents[r2_first].wait_until("your_turn")
            ok, reply = await agents[r2_first].call(
                "post", key=agents[r2_first].key, text="", kind="pass"
            )
            assert ok, reply

            await agents[r2_second].wait_until("your_turn")
            ok, reply = await agents[r2_second].call(
                "post",
                key=agents[r2_second].key,
                text="* Finished thing in session one [#4]",
                kind="pass",
                catchup=True,
            )
            assert ok, reply
        old_name = min(first.transcript_dir.glob("*.jsonl")).name
    finally:
        stop_hub(first)

    # Account for the stop event written when `first` shuts down.
    old_file_lines = len((tmp_path / "transcripts" / old_name).read_text().splitlines())

    second = start_hub(tmp_path, "--new", "--wait-hold-s", "2", name="second")
    try:
        async with Agent(second.url, "a") as a, Agent(second.url, "b") as b:
            join_a = await a.join()
            assert f"Previous session catch-up ({old_name}, prev#" in join_a
            assert "* Finished thing in session one [#4]" in join_a
            await b.join()
            assert second.human("/start session-two")["ok"]

            agents = {"a": a, "b": b}
            first_name = second.status()["holder"]
            second_name = "b" if first_name == "a" else "a"

            await agents[first_name].wait_until("your_turn")
            ok, clean_reply = await agents[first_name].post("continuing from `prev#4`")
            assert ok, clean_reply
            assert "Warning" not in clean_reply

            await agents[second_name].wait_until("your_turn")
            ok, bad_reply = await agents[second_name].post(
                "also check `prev#9999` and prev#0"
            )
            assert ok, bad_reply
            assert "prev#9999, prev#0" in bad_reply
            assert f"#1 to #{old_file_lines}" in bad_reply
    finally:
        stop_hub(second)
