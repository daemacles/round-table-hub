"""Seat keys survive a planned hub restart, and only a planned one.

Gold-list task F9, from the independent review's proposal 4: every restart voided every
key, so each seat had to join again, and the hub took each rejoin for a lost context. The
hub now stores the keys beside its transcript. A restore after a restart the agents agreed
to, or one the human asked for with `/restart`, gives them back, and an agent's first call
with its old key brings its seat back and resumes the session. These invariants hold:

- A crash or any other unplanned stop voids every key, even one that follows a planned
  restart whose keys are still in the file.
- A seat that left before the restart gets no working key afterwards, on either path.
- Coming back after a planned restart is no context compaction, and no entry says the
  seat rejoined without a hub restart.
- The key file is replaced whole, readable by its owner only; a missing or damaged file
  reads as no keys, and an engine with nowhere to store keys behaves as before.
"""

import json
import signal
import stat
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import Agent, start_hub, stop_hub, wait_until_restarted
from test_engine import FakeClock, events, make
from test_restart_window import fire_at_window

from roundtable import compaction, key_store
from roundtable.engine import Engine, Refusal, State
from roundtable.entry import Entry
from roundtable.limits import Limits

# A seat that rejoined while it still held a working key is reported with this wording
# before F9; it must not appear once the hub has restarted.
WITHOUT_RESTART = "without a hub restart"


def replacing(kept: dict[str, str]) -> Callable[[dict[str, str]], None]:
    """Returns a key sink that replaces the whole of `kept` on each write, as the file is."""

    def sink(keys: dict[str, str]) -> None:
        kept.clear()
        kept.update(keys)

    return sink


def agreed_restart(
    kept: dict[str, str], names: tuple[str, ...] = ("a", "b", "c")
) -> tuple[list[Entry], FakeClock, list[str]]:
    """Runs a session to a restart every seat agreed to, storing keys as the hub would.

    Returns:
        The transcript so far, the engine's clock, and each seat's key in seat order.
    """
    engine, stored, clock = make()
    engine.key_sink = replacing(kept)
    keys = [engine.join(name, name).key for name in names]
    engine.start("goal")
    engine.post(keys[0], "landed", restart="propose")
    for key in keys[1:]:
        engine.post(key, "ok", restart="accept")
    fire_at_window(engine, clock, keys)
    assert engine.restart_agreed
    return stored, clock, keys


def reopen(
    stored: list[Entry], clock: FakeClock, kept: dict[str, str] | None
) -> Engine:
    """Restores the session from its transcript, handing it the stored keys."""
    return Engine.restore(
        list(stored), Limits(), sink=stored.append, clock=clock, keys=kept
    )


def texts(stored: list[Entry]) -> str:
    """Returns every entry's text, joined, for checks on what the transcript claims."""
    return "\n".join(e.text for e in stored)


# ----- Restored only after a planned restart --------------------------------------------------


def test_an_agreed_restart_keeps_every_key_and_the_first_call_resumes() -> None:
    kept: dict[str, str] = {}
    stored, clock, (a, b, c) = agreed_restart(kept)
    assert set(kept) == {"a", "b", "c"}
    restored = reopen(stored, clock, kept)
    assert restored.status().state is State.PAUSED
    restored.status_for(b)
    assert restored.status().state is State.RUNNING
    assert [e.event["name"] for e in events(stored, "key_kept")] == ["b"]
    # The other seats are away until they call, as seats not yet rejoined were.
    assert restored.status().holder == "b"
    restored.status_for(a)
    restored.status_for(c)
    assert events(stored, compaction.EVENT) == []


def test_a_restart_the_human_asked_for_keeps_the_keys() -> None:
    kept: dict[str, str] = {}
    engine, stored, clock = make()
    engine.key_sink = replacing(kept)
    a, b = (engine.join(name, name).key for name in ("a", "b"))
    engine.start("goal")
    # `/restart` makes the server stop the hub as a planned restart.
    engine.record_stop(planned=True)
    restored = reopen(stored, clock, kept)
    restored.status_for(a)
    restored.status_for(b)
    assert restored.status().state is State.RUNNING
    assert events(stored, compaction.EVENT) == []


@pytest.mark.parametrize("stop", ["crash", "interrupt"])
def test_a_stop_nobody_planned_voids_the_keys(stop: str) -> None:
    kept: dict[str, str] = {}
    engine, stored, clock = make()
    engine.key_sink = replacing(kept)
    keys = [engine.join(name, name).key for name in ("a", "b")]
    engine.start("goal")
    if stop == "interrupt":
        engine.record_stop()
    assert set(kept) == {"a", "b"}
    restored = reopen(stored, clock, kept)
    for key in keys:
        with pytest.raises(Refusal, match="not recognized"):
            restored.status_for(key)


@pytest.mark.parametrize("planned_by", ["agents", "human"])
def test_a_crash_after_a_planned_restart_voids_the_kept_keys(planned_by: str) -> None:
    # The key file still holds the keys a planned restart handed back; a later crash
    # must not hand them back again.
    kept: dict[str, str] = {}
    if planned_by == "agents":
        stored, clock, (a, b, _c) = agreed_restart(kept)
    else:
        engine, stored, clock = make()
        engine.key_sink = replacing(kept)
        a, b = (engine.join(name, name).key for name in ("a", "b"))
        engine.start("goal")
        engine.record_stop(planned=True)
    first = reopen(stored, clock, kept)
    first.status_for(a)
    crashed = reopen(stored, clock, kept)
    for key in (a, b):
        with pytest.raises(Refusal, match="not recognized"):
            crashed.status_for(key)


# ----- A leaver keeps no key ------------------------------------------------------------------


def test_a_seat_that_left_before_an_agreed_restart_has_no_key_after_it() -> None:
    kept: dict[str, str] = {}
    engine, stored, clock = make()
    engine.key_sink = replacing(kept)
    a, b, c = (engine.join(name, name).key for name in ("a", "b", "c"))
    engine.start("goal")
    # Seat a holds the token, so c is only marked as leaving until the next boundary.
    engine.leave(c)
    engine.post(a, "landed", restart="propose")
    engine.post(b, "ok", restart="accept")
    fire_at_window(engine, clock, [a, b])
    assert engine.restart_agreed
    assert set(kept) == {"a", "b"}
    restored = reopen(stored, clock, kept)
    restored.status_for(a)
    with pytest.raises(Refusal, match="not recognized"):
        restored.status_for(c)


def test_a_seat_leaving_when_the_human_restarts_has_no_key_after_it() -> None:
    kept: dict[str, str] = {}
    engine, stored, clock = make()
    engine.key_sink = replacing(kept)
    _a, b, c = (engine.join(name, name).key for name in ("a", "b", "c"))
    engine.start("goal")
    # Seat a holds the token, so c is still seated, marked as leaving, at the stop.
    engine.leave(c)
    engine.record_stop(planned=True)
    assert set(kept) == {"a", "b"}
    restored = reopen(stored, clock, kept)
    restored.status_for(b)
    with pytest.raises(Refusal, match="not recognized"):
        restored.status_for(c)
    assert "c" not in [s["name"] for s in restored.status().roster]


def test_a_leavers_key_left_in_a_stale_file_is_not_restored() -> None:
    # A file written before the leave still names the leaver; the transcript decides.
    kept: dict[str, str] = {}
    engine, stored, clock = make()
    a, b, c = (engine.join(name, name).key for name in ("a", "b", "c"))
    stale = {"a": a, "b": b, "c": c}
    engine.start("goal")
    engine.leave(c)
    engine.record_stop(planned=True)
    restored = reopen(stored, clock, stale)
    restored.status_for(a)
    with pytest.raises(Refusal, match="not recognized"):
        restored.status_for(c)
    assert kept == {}


# ----- A planned return is no compaction ------------------------------------------------------


def test_rejoining_on_a_kept_key_not_yet_used_is_no_compaction() -> None:
    kept: dict[str, str] = {}
    stored, clock, _keys = agreed_restart(kept)
    restored = reopen(stored, clock, kept)
    joined = restored.join("a", "back")
    assert joined.rejoin_warning == ""
    assert events(stored, compaction.EVENT) == []
    assert WITHOUT_RESTART not in texts(stored)


def test_a_rejoin_after_using_the_kept_key_is_still_a_compaction() -> None:
    kept: dict[str, str] = {}
    stored, clock, (a, _b, _c) = agreed_restart(kept)
    restored = reopen(stored, clock, kept)
    restored.status_for(a)
    restored.join("a", "lost it")
    assert [e.event["name"] for e in events(stored, compaction.EVENT)] == ["a"]
    # The hub did restart in this session, so the record must not say otherwise.
    assert WITHOUT_RESTART not in texts(stored)


# ----- The key file and a hub with nowhere to store keys --------------------------------------


def test_the_key_file_round_trips_for_its_owner_only(tmp_path: Path) -> None:
    path = key_store.path_for(tmp_path / "t.jsonl")
    assert path.parent == tmp_path
    key_store.save(path, {"a": "a-123456"})
    assert key_store.load(path) == {"a": "a-123456"}
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    # A rewrite replaces the file and leaves no temporary file behind.
    key_store.save(path, {"b": "b-654321"})
    assert key_store.load(path) == {"b": "b-654321"}
    assert sorted(p.name for p in tmp_path.iterdir()) == [path.name]


@pytest.mark.parametrize(
    "content",
    ["not json", "[1, 2]", '{"a": 5}', "\udcff".encode("utf-8", "surrogatepass")],
)
def test_a_damaged_key_file_reads_as_no_keys(
    tmp_path: Path, content: str | bytes
) -> None:
    path = tmp_path / "t-keys.json"
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content)
    assert key_store.load(path) == {}
    assert key_store.load(tmp_path / "absent.json") == {}


def test_an_engine_with_nowhere_to_store_keys_voids_them_as_before() -> None:
    engine, stored, clock = make()
    a, b = (engine.join(name, name).key for name in ("a", "b"))
    engine.start("goal")
    engine.post(a, "landed", restart="propose")
    engine.post(b, "ok", restart="accept")
    restored = reopen(stored, clock, None)
    with pytest.raises(Refusal, match="not recognized"):
        restored.status_for(a)
    restored.join("a", "back")
    assert events(stored, compaction.EVENT) == []


def test_a_key_file_that_cannot_be_written_does_not_stop_a_join() -> None:
    engine, _stored, _clock = make()

    def broken(_keys: dict[str, str]) -> None:
        raise OSError("disk full")

    engine.key_sink = broken
    assert engine.join("a", "a").key


# ----- Through a real hub process -------------------------------------------------------------


@pytest.mark.anyio
async def test_a_real_hub_keeps_keys_through_restart_and_voids_them_on_interrupt(
    tmp_path: Path,
) -> None:
    hub = start_hub(tmp_path, "--wait-hold-s", "1")
    try:
        async with (
            Agent(hub.url, "a") as a,
            Agent(hub.url, "b") as b,
            Agent(hub.url, "c") as c,
        ):
            for agent in (a, b, c):
                await agent.join()
            hub.human("/start goal")
            ok, text = await c.call("leave", key=c.key)
            assert ok, text
        keys_file = key_store.path_for(hub.transcript_path())
        assert stat.S_IMODE(keys_file.stat().st_mode) == 0o600
        assert hub.human("/restart")["ok"]
        wait_until_restarted(hub)
        async with Agent(hub.url, "a") as a2, Agent(hub.url, "c") as c2:
            ok, text = await a2.call("read_transcript", key=a.key)
            assert ok, text
            ok, text = await c2.call("read_transcript", key=c.key)
            assert not ok and "not recognized" in text
        lines = hub.lines()
        assert not [
            x for x in lines if (x.get("event") or {}).get("type") == "compacted"
        ]
        assert json.loads(keys_file.read_text()).keys() == {"a", "b"}
    finally:
        stop_hub(hub)
    # An interrupt is a stop nobody planned: the reopened hub honours no old key.
    again = start_hub(
        tmp_path,
        "--wait-hold-s",
        "1",
        "--transcript",
        str(hub.transcript_path()),
        name="again",
    )
    try:
        async with Agent(again.url, "b") as b2:
            ok, text = await b2.call("read_transcript", key=b.key)
            assert not ok and "not recognized" in text
    finally:
        assert stop_hub(again, signal.SIGINT) == 0
