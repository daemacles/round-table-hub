"""Tests for `scripts/restore_check.py`, the read-only live transcript restore check.

Verifies that valid sessions replay cleanly through `Engine.restore`, corrupt lines, seq gaps,
or engine replay refusals fail with exit 1 without mutating or truncating the transcript bytes
on disk, ended sessions require `--allow-ended` when picked from a directory, and JSON/text DTO
outputs format accurately, and `--at-seq N` reports the board as it stood after entry N.
"""

import importlib.util
import json
import sys
from pathlib import Path

from roundtable.engine import Engine
from roundtable.entry import Entry
from roundtable.limits import Limits

_ROOT = Path(__file__).resolve().parent.parent


def _load():
    """Imports `scripts/restore_check.py` by file path and returns the module."""
    spec = importlib.util.spec_from_file_location(
        "restore_check", _ROOT / "scripts" / "restore_check.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_MOD = _load()


def _write_sample_transcript(path: Path, *, end_session: bool = False) -> list[Entry]:
    """Creates a minimal real session on `Engine` and writes its JSONL entries to `path`."""
    entries: list[Entry] = []
    engine = Engine(Limits(random_first=False), sink=entries.append, clock=lambda: 1.0)
    a = engine.join("Alice", "a").key
    engine.join("Bob", "b")
    engine.start("goal")
    engine.post(a, "hello", tasks=[{"title": "t1", "owns": ["a.py"], "claim": True}])
    if end_session:
        engine.end()
    lines = [
        json.dumps(entry.to_json(), ensure_ascii=False, separators=(",", ":"))
        for entry in entries
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return entries


def test_restore_check_replays_newest_open_session_and_formats_dtos(
    tmp_path: Path, capsys
) -> None:
    transcripts = tmp_path / "transcripts"
    transcripts.mkdir()
    _write_sample_transcript(
        transcripts / "2026-12-03T00-00-00Z.jsonl", end_session=True
    )
    open_file = transcripts / "2026-12-03T01-00-00Z.jsonl"
    entries = _write_sample_transcript(open_file, end_session=False)

    code = _MOD.main(["--repo", str(tmp_path)])
    assert code == 0
    out = capsys.readouterr().out.strip()
    assert out.startswith("restore no-git (2026-12-03T01-00-00Z.jsonl): PASS")
    assert f"| {len(entries)} entries |" in out
    assert "| paused round 1 | 1 tasks" in out

    json_code = _MOD.main([str(open_file), "--repo", str(tmp_path), "--json"])
    assert json_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload == {
        "tip": "no-git",
        "transcript": "2026-12-03T01-00-00Z.jsonl",
        "ok": True,
        "entries": len(entries),
        "tasks": 1,
        "state": "paused",
        "round": 1,
        "error": None,
        "at_seq": None,
        "board": None,
    }


def test_restore_check_fails_without_truncating_or_mutating_torn_file(
    tmp_path: Path, capsys
) -> None:
    session = tmp_path / "2026-12-03T01-00-00Z.jsonl"
    _write_sample_transcript(session)
    torn_bytes = session.read_bytes() + b'{"seq": 999, "partial": '
    session.write_bytes(torn_bytes)

    code = _MOD.main([str(session), "--repo", str(tmp_path)])
    assert code == 1
    out = capsys.readouterr().out
    assert "FAIL | " in out
    assert "incomplete final line" in out
    # Read-only check must never truncate a live transcript file.
    assert session.read_bytes() == torn_bytes


def test_restore_check_catches_seq_gaps_corrupt_replay_and_missing_or_ended_targets(
    tmp_path: Path, capsys
) -> None:
    transcripts = tmp_path / "transcripts"
    assert _MOD.main(["--repo", str(tmp_path)]) == 2
    assert "does not exist" in capsys.readouterr().err

    transcripts.mkdir()
    assert _MOD.main(["--repo", str(tmp_path)]) == 2
    assert "no transcript files" in capsys.readouterr().err

    ended = transcripts / "2026-12-03T00-00-00Z.jsonl"
    _write_sample_transcript(ended, end_session=True)
    assert _MOD.main(["--repo", str(tmp_path)]) == 2
    assert "already ended" in capsys.readouterr().err
    assert _MOD.main(["--repo", str(tmp_path), "--allow-ended"]) == 0
    assert "PASS |" in capsys.readouterr().out

    # Seq gap yields exit 1 with error details.
    gap = tmp_path / "gap.jsonl"
    entries = _write_sample_transcript(gap)
    lines = gap.read_text(encoding="utf-8").splitlines()
    second = json.loads(lines[1])
    second["seq"] = len(entries) + 10
    lines[1] = json.dumps(second)
    gap.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert _MOD.main([str(gap), "--repo", str(tmp_path)]) == 1
    assert "expected seq 2" in capsys.readouterr().out


def _write_task_history(path: Path) -> dict[str, int]:
    """Writes a session in which T1 is opened, then pushed, then struck from the board.

    Returns:
        The seq of each step: `opened`, `asked` and `pushed`.
    """
    entries: list[Entry] = []
    engine = Engine(Limits(random_first=False), sink=entries.append, clock=lambda: 1.0)
    a = engine.join("Alice", "a").key
    b = engine.join("Bob", "b").key
    engine.start("goal")
    engine.post(a, "mine", tasks=[{"title": "t1", "owns": ["a.py"], "claim": True}])
    steps = {"opened": entries[-1].seq}
    engine.post(b, "need a key", asks=["Jim, mint a key"])
    steps["asked"] = entries[-1].seq
    engine.post(
        a,
        "done",
        task_updates=[{"id": "T1", "status": "pushed", "branch": "agents/t1"}],
    )
    steps["pushed"] = entries[-1].seq
    lines = [
        json.dumps(entry.to_json(), ensure_ascii=False, separators=(",", ":"))
        for entry in entries
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return steps


def test_at_seq_shows_the_board_as_it_stood_after_that_entry(
    tmp_path: Path, capsys
) -> None:
    session = tmp_path / "s.jsonl"
    steps = _write_task_history(session)
    before = session.read_bytes()

    assert _MOD.main([str(session), "--at-seq", str(steps["opened"])]) == 0
    out = capsys.readouterr().out
    assert f"| {steps['opened']} entries |" in out
    assert f"as of #{steps['opened']}" in out
    assert "T1 [claimed by Alice]" in out
    assert "Jim, mint a key" not in out

    assert _MOD.main([str(session), "--at-seq", str(steps["pushed"]), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["at_seq"] == steps["pushed"]
    assert "T1 [pushed by Alice]" in payload["board"]
    assert "Jim, mint a key" in payload["board"]

    # An early stop is still read-only.
    assert session.read_bytes() == before


def test_at_seq_before_any_task_says_the_board_was_empty(
    tmp_path: Path, capsys
) -> None:
    session = tmp_path / "s.jsonl"
    _write_task_history(session)
    assert _MOD.main([str(session), "--at-seq", "1"]) == 0
    assert "No open asks or unfinished tasks." in capsys.readouterr().out


def test_at_seq_outside_the_transcript_is_a_bad_argument(
    tmp_path: Path, capsys
) -> None:
    session = tmp_path / "s.jsonl"
    steps = _write_task_history(session)
    for bad in ("0", str(steps["pushed"] + 1)):
        assert _MOD.main([str(session), "--at-seq", bad]) == 2
        assert f"holds entries 1 to {steps['pushed']}" in capsys.readouterr().err
