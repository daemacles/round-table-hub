"""Tests for the seat friction report over an OpenCode session database.

Invariants: each proxy counts only what it names. A hub refusal counts only when
the hub returned it, not when a transcript quotes one. A wait counts as truncated
only when its result was cut in code. A check run counts as lossy only when piped
through `head` or `tail`. A write to the human's repository counts only for a git
command that changes it and runs there. The database is opened read-only.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import seat_friction_report as sfr

HUMAN = "/srv/human/hub"


def _tool(name: str, source: str, output: str = "") -> str:
    """One tool part's data, shaped as OpenCode stores it."""
    key = "code" if name == "execute" else "command"
    return json.dumps(
        {
            "type": "tool",
            "name": name,
            "state": {
                "status": "completed",
                "input": {key: source},
                "content": [{"type": "text", "text": output}],
            },
        }
    )


def _reasoning(text: str) -> str:
    """One reasoning part's data."""
    return json.dumps({"type": "reasoning", "text": text})


HUB = 'await tools["round-table-hub"]'
ROWS = [
    (
        "s1",
        "reasoning",
        0,
        _reasoning("I need to look into this further. Let me check."),
    ),
    ("s1", "reasoning", 1, _reasoning("The suite passed, so post the review.")),
    (
        "s1",
        "tool",
        1_000,
        _tool(
            "execute", f"const r = {HUB}.wait_for_turn({{key}}); r.result.slice(0, 12)"
        ),
    ),
    (
        "s1",
        "tool",
        2_000,
        _tool("execute", f"const r = {HUB}.wait_for_turn({{key}}); r.result"),
    ),
    (
        "s1",
        "tool",
        3_000,
        _tool(
            "execute",
            f"{HUB}.post({{key, text}})",
            "Error: Error executing tool post: That key is not recognized.",
        ),
    ),
    ("s1", "tool", 4_000, _tool("execute", f"{HUB}.join({{name}})")),
    (
        "s1",
        "tool",
        5_000,
        _tool(
            "execute",
            f"{HUB}.post({{key, text}})",
            "Error: Error executing tool post: overlap. Nothing was posted.",
        ),
    ),
    # A transcript that quotes a refusal is not a refusal.
    (
        "s1",
        "tool",
        6_000,
        _tool(
            "execute",
            f"{HUB}.read_transcript({{key}})",
            "#12 Claude: it said Nothing was posted and key is not recognized",
        ),
    ),
    ("s1", "tool", 7_000, _tool("shell", "uv run pytest -q 2>&1 | tail -1")),
    ("s1", "tool", 8_000, _tool("shell", "uv run python scripts/check.py")),
    (
        "s1",
        "tool",
        9_000,
        _tool("shell", f"cd {HUMAN} && git checkout -qb agents/x origin/main"),
    ),
    (
        "s1",
        "tool",
        10_000,
        _tool("shell", f"cd {HUMAN} && git merge-base a b && git status"),
    ),
    (
        "s1",
        "tool",
        11_000,
        _tool("shell", f"cd {HUMAN} && ./land.sh --only agents/x --prune"),
    ),
    ("s1", "tool", 12_000, _tool("shell", "cd /elsewhere && git commit -m x")),
    # Ten minutes of silence before the last call.
    ("s1", "tool", 612_000, _tool("shell", "ls")),
    ("s2", "tool", 0, _tool("shell", "ls")),
]


def test_each_proxy_counts_only_what_it_names() -> None:
    s1, s2 = sfr.tally(ROWS, HUMAN)

    assert (s1.reasoning_blocks, s1.filler_blocks) == (2, 1)
    assert (s1.waits, s1.truncated_waits) == (2, 1)
    assert (s1.key_refusals, s1.refused_posts, s1.joins) == (1, 1, 1)
    # The tests, a gate script and the landing script each count as a check run.
    assert (s1.check_runs, s1.lossy_check_runs) == (3, 1)
    assert s1.human_repo_writes == 1
    assert (s1.silences, s1.longest_silence_s) == (1, 600)
    assert s1.tool_calls == 13
    assert s2.session == "s2" and s2.tool_calls == 1


def test_repo_writes_follow_the_working_folder() -> None:
    assert sfr.writes_in(f"cd {HUMAN} && git branch -D agents/x", HUMAN) == 1
    assert sfr.writes_in(f"cd {HUMAN} && git branch --show-current", HUMAN) == 0
    assert sfr.writes_in(f"cd {HUMAN} && cd /other && git commit -m x", HUMAN) == 0
    assert sfr.writes_in(f"git -C {HUMAN} commit -m x", HUMAN) == 1
    assert (
        sfr.writes_in(f'python3 -c "x >= 1" && cd {HUMAN} && git stash list', HUMAN)
        == 0
    )


def test_reads_a_database_read_only_and_filters_by_session_and_time(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "opencode.db"
    with sqlite3.connect(db_path) as db:
        db.execute(
            "CREATE TABLE session_part (message_id TEXT, session_id TEXT, ordinal INTEGER,"
            " type TEXT, call_id TEXT, time_created INTEGER, time_updated INTEGER, data TEXT)"
        )
        db.executemany(
            "INSERT INTO session_part VALUES ('m', ?, 0, ?, NULL, ?, ?, ?)",
            [(s, k, t, t, d) for s, k, t, d in ROWS],
        )
    before = db_path.read_bytes()

    rows = sfr.read_rows(db_path, session="s1", since="1970-01-01T00:00:05Z")
    assert [r[2] for r in rows][:2] == [5_000, 6_000]
    assert {r[0] for r in rows} == {"s1"}
    assert db_path.read_bytes() == before

    assert sfr.main(["--db", str(db_path), "--json"]) == 0


def test_an_unreadable_database_exits_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert sfr.main(["--db", str(tmp_path / "missing.db")]) == 2
    assert "cannot read" in capsys.readouterr().err


def test_a_bounded_reading_names_its_span_and_reproduces(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A reading quoted with both bounds gives the same numbers on a later rerun."""
    db_path = tmp_path / "opencode.db"
    with sqlite3.connect(db_path) as db:
        db.execute(
            "CREATE TABLE session_part (message_id TEXT, session_id TEXT, ordinal INTEGER,"
            " type TEXT, call_id TEXT, time_created INTEGER, time_updated INTEGER, data TEXT)"
        )
        db.executemany(
            "INSERT INTO session_part VALUES ('m', ?, 0, ?, NULL, ?, ?, ?)",
            [(s, k, t, t, d) for s, k, t, d in ROWS],
        )
    bounds = ["--since", "1970-01-01T00:00:01Z", "--until", "1970-01-01T00:00:05Z"]

    rows = sfr.read_rows(db_path, since=bounds[1], until=bounds[3])
    assert [r[2] for r in rows] == [1_000, 2_000, 3_000, 4_000]

    assert sfr.main(["--db", str(db_path), *bounds, "--json"]) == 0
    first = json.loads(capsys.readouterr().out)
    assert (first["since"], first["until"]) == (bounds[1], bounds[3])
    assert first["sessions"][0]["waits"] == 2

    # A part added later, inside no bound the reading named, changes nothing.
    with sqlite3.connect(db_path) as db:
        db.execute(
            "INSERT INTO session_part VALUES ('m', 's1', 0, 'tool', NULL, 9000000, 9000000, ?)",
            (_tool("execute", f"{HUB}.wait_for_turn({{key}})"),),
        )
    assert sfr.main(["--db", str(db_path), *bounds, "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == first

    assert sfr.main(["--db", str(db_path), *bounds]) == 0
    assert capsys.readouterr().out.startswith(
        "span 1970-01-01T00:00:01Z to 1970-01-01T00:00:05Z\n"
    )


def test_noise_counts_are_bounded_and_honest(tmp_path: Path) -> None:
    """Tag counts include only parseable records inside the quoted span."""
    log = tmp_path / ".tool-noise.jsonl"
    rows = [
        {"ts": "2026-12-06T10:00:00Z", "ok": True, "empty": True, "piped": True,
         "stdout_reader": "tail", "seat": "Claude"},
        {"ts": "2026-12-06T11:00:00Z", "ok": False, "retry": True, "refused": True},
        {"ts": "2026-12-07T11:00:00Z", "ok": True},
        {"ts": "garbage"},
    ]
    log.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    counts = sfr.read_noise_counts(
        log, "2026-12-06T00:00:00Z", "2026-12-07T00:00:00Z"
    )
    assert counts == {
        "runs": 2, "empty": 1, "piped": 1, "retried": 1, "refused": 1,
        "failed": 1, "piped_by": {"tail": 1},
        # Records written before the seat field, or without ROUNDTABLE_SEAT, are unnamed.
        "by_seat": {"Claude": 1, "unnamed": 1},
    }
