"""Transcript file storage: format, durability ordering, crash repair and replay.

Checks that every line the hub writes conforms to the shipped JSON Schema, that the engine
hands each entry to storage before keeping it, that a torn final line is dropped and repaired
while damage elsewhere is an error, and that a session read back from disk restores to the
same seats and round as the live engine.
"""

import json
from importlib import resources
from pathlib import Path

import jsonschema
import pytest

from roundtable.engine import Engine, State
from roundtable.entry import Entry
from roundtable.limits import Limits
from roundtable.transcript import (
    TranscriptError,
    TranscriptWriter,
    latest_open,
    load,
)


def schema() -> dict:
    """Loads the JSON Schema shipped inside the package."""
    text = (
        resources.files("roundtable").joinpath("schema/entry.schema.json").read_text()
    )
    return json.loads(text)


def run_session(path: Path) -> Engine:
    """Plays a short session covering every entry kind, writing it to a real file."""
    writer = TranscriptWriter(path)
    clock = iter(range(1_800_000_000, 1_800_100_000)).__next__
    engine = Engine(
        Limits(random_first=False), sink=writer.append, clock=lambda: float(clock())
    )
    a = engine.join("a", "agent a").key
    b = engine.join("b", "agent b").key
    engine.set_limit("max_rounds", "5")
    engine.start("write a haiku")
    engine.human_say("keep it short")
    engine.post(a, "first line", done=False)
    engine.post(b, "", kind="pass", done=True)
    engine.post(a, "second", done=True)
    writer.close()
    return engine


def test_every_line_conforms_to_schema(tmp_path: Path) -> None:
    path = tmp_path / "t.jsonl"
    run_session(path)
    validator = jsonschema.Draft202012Validator(schema())
    lines = path.read_text().splitlines()
    assert len(lines) > 8
    for line in lines:
        validator.validate(json.loads(line))


def test_schema_rejects_event_on_speech_and_done_on_system() -> None:
    validator = jsonschema.Draft202012Validator(schema())
    base = {"seq": 1, "ts": "2026-12-02T00:00:00.000Z", "round": 1, "text": "x"}
    bad_speech = {
        **base,
        "speaker": "a",
        "kind": "message",
        "done": False,
        "event": {"type": "join"},
    }
    bad_system = {**base, "speaker": "hub", "kind": "system", "done": True}
    for doc in (bad_speech, bad_system):
        assert not validator.is_valid(doc)


def test_sink_failure_leaves_entry_unrecorded() -> None:
    calls: list[Entry] = []

    def failing_sink(entry: Entry) -> None:
        calls.append(entry)
        if len(calls) > 1:
            raise OSError("disk full")

    engine = Engine(Limits(random_first=False), sink=failing_sink, clock=lambda: 0.0)
    with pytest.raises(OSError):
        engine.join("a", "x")
    assert len(engine.entries) == 1


def test_load_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "t.jsonl"
    live = run_session(path)
    assert load(path) == live.entries


def test_torn_final_line_is_dropped_and_file_repaired(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "t.jsonl"
    live = run_session(path)
    intact = path.read_bytes()
    path.write_bytes(intact + b'{"seq": 99, "ts": "2026-')
    entries = load(path)
    assert entries == live.entries
    assert path.read_bytes() == intact
    assert "incomplete final line" in capsys.readouterr().err


def test_damage_before_the_end_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "t.jsonl"
    run_session(path)
    lines = path.read_text().splitlines(keepends=True)
    lines[2] = "not json\n"
    path.write_text("".join(lines))
    with pytest.raises(TranscriptError, match="line 3"):
        load(path)


def test_sequence_gap_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "t.jsonl"
    run_session(path)
    lines = path.read_text().splitlines(keepends=True)
    del lines[3]
    path.write_text("".join(lines))
    with pytest.raises(TranscriptError, match="expected seq 4"):
        load(path)


def test_restore_from_file_matches_live_state(tmp_path: Path) -> None:
    path = tmp_path / "t.jsonl"
    live = run_session(path)
    writer = TranscriptWriter(path)
    limits = Limits()
    restored = Engine.restore(
        load(path), limits, sink=writer.append, clock=lambda: 1_900_000_000.0
    )
    writer.close()
    assert restored.state is State.PAUSED
    assert limits.max_rounds == 5

    # Whether an agent is connected is not session state, so a restore starts with none.
    def seats(engine: Engine) -> list[dict]:
        return [
            {k: v for k, v in s.items() if k not in ("claimed", "last_seen")}
            for s in engine.status().roster
        ]

    assert seats(restored) == seats(live)
    assert restored.status().round == live.status().round
    assert restored.status().goal == live.status().goal
    assert [e.seq for e in load(path)] == list(range(1, len(live.entries) + 2))


def test_ended_session_restores_as_ended(tmp_path: Path) -> None:
    path = tmp_path / "t.jsonl"
    live = run_session(path)
    writer = TranscriptWriter(path)
    live._sink = writer.append
    live.end()
    writer.close()
    restored = Engine.restore(
        load(path), Limits(), sink=lambda e: None, clock=lambda: 0.0
    )
    assert restored.state is State.ENDED


# ----- latest_open ------------------------------------------------------------------------------


def test_latest_open_finds_the_unfinished_newest(tmp_path: Path) -> None:
    assert latest_open(tmp_path) is None  # empty folder
    assert latest_open(tmp_path / "absent") is None  # missing folder counts as empty
    old = tmp_path / "2026-12-01T00-00-00Z.jsonl"
    run_session(old)
    assert latest_open(tmp_path) == old
    newest = tmp_path / "2026-12-02T00-00-00Z.jsonl"
    run_session(newest)
    assert latest_open(tmp_path) == newest


def test_latest_open_ignores_an_older_session_behind_an_ended_one(tmp_path: Path) -> None:
    old = tmp_path / "2026-12-01T00-00-00Z.jsonl"
    run_session(old)
    newest = tmp_path / "2026-12-02T00-00-00Z.jsonl"
    live = run_session(newest)
    writer = TranscriptWriter(newest)
    live._sink = writer.append
    live.end()
    writer.close()
    assert latest_open(tmp_path) is None


def test_latest_open_trims_a_part_written_last_line(tmp_path: Path) -> None:
    path = tmp_path / "2026-12-01T00-00-00Z.jsonl"
    run_session(path)
    with path.open("a", encoding="utf-8") as f:
        f.write('{"seq": 99, "trunc')
    assert latest_open(tmp_path) == path


def test_latest_open_refuses_a_file_it_cannot_read(tmp_path: Path) -> None:
    path = tmp_path / "2026-12-01T00-00-00Z.jsonl"
    path.write_text('{"not": "an entry"}\n', encoding="utf-8")
    with pytest.raises(TranscriptError):
        latest_open(tmp_path)
