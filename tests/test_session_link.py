"""Tests for session continuity: a plain restart reopens the session, and a new one links back.

The invariants: a hub started with no session flags reopens the newest unended session rather
than forking the transcript; `--new` starts a fresh session whose first entry names the one
before it and that session's last entry; the link survives a reopen; and seats can page the
earlier session with `read_previous`, which refuses when there is nothing to read.
"""

from pathlib import Path

import httpx
import pytest
from conftest import start_hub, stop_hub

from roundtable import cli
from roundtable.console import Console
from roundtable.engine import Engine, Refusal
from roundtable.entry import Entry
from roundtable.limits import Limits


def texts(base: str) -> list[str]:
    """Returns the text of every transcript entry the hub at `base` holds."""
    data = httpx.get(f"{base}/human/events", params={"since_seq": 0}).json()
    return [e["text"] for e in data["entries"]]


def test_plain_restart_reopens_the_unended_session(tmp_path: Path) -> None:
    # The fork of 2026-12-09: a restart without --resume-latest started a second session.
    first = start_hub(tmp_path, name="first")
    httpx.post(f"{first.base}/human/line", json={"line": "before the restart"})
    stop_hub(first)

    second = start_hub(tmp_path, name="second")
    try:
        assert "before the restart" in texts(second.base)
        assert len(list(second.transcript_dir.glob("*.jsonl"))) == 1
    finally:
        stop_hub(second)


def test_new_starts_a_fresh_session_that_names_the_old_one(tmp_path: Path) -> None:
    first = start_hub(tmp_path, name="first")
    httpx.post(f"{first.base}/human/line", json={"line": "old session"})
    old_files = sorted(first.transcript_dir.glob("*.jsonl"))
    stop_hub(first)
    # Counted from the file after the stop, which records its own entry.
    old_count = len(old_files[0].read_text().splitlines())

    second = start_hub(tmp_path, "--new", name="second")
    try:
        lines = texts(second.base)
        assert "old session" not in lines
        assert f"It follows the session in {old_files[0].name}" in lines[0]
        assert f"whose last entry is #{old_count}" in lines[0]
        assert len(list(second.transcript_dir.glob("*.jsonl"))) == 2
    finally:
        stop_hub(second)


@pytest.mark.parametrize("flag", ["--new", "--ne"])
def test_a_restart_of_a_hub_started_with_new_reopens_its_session(
    flag: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Gemini's review of T370: a restart that kept --new would fork a session per restart.
    calls: list[list[str]] = []
    monkeypatch.setattr(cli.os, "execv", lambda exe, args: calls.append(list(args)))
    cli.restart(Console(lambda: False), ["--port", "1", flag])
    assert calls
    assert flag not in calls[0]
    assert "--resume-latest" in calls[0]


def test_new_with_a_named_transcript_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="cannot be used together"):
        start_hub(tmp_path, "--new", "--transcript", str(tmp_path / "x.jsonl"))


def _engine(stored: list[Entry], previous: dict[str, object] | None) -> Engine:
    """Builds a fresh engine that writes into `stored`."""
    return Engine(Limits(), sink=stored.append, clock=lambda: 1000.0, previous=previous)


def test_the_link_is_recorded_and_survives_a_reopen() -> None:
    stored: list[Entry] = []
    link = {"file": "2026-12-03T02-16-19Z.jsonl", "last_seq": 7287}
    _engine(stored, link)
    assert stored[0].event is not None
    assert stored[0].event["previous"] == link

    reopened = Engine.restore(stored, Limits(), sink=lambda e: None, clock=lambda: 2000.0)
    assert reopened.previous == link


def test_read_previous_pages_the_earlier_session() -> None:
    earlier: list[Entry] = []
    old = _engine(earlier, None)
    old.join("a", "agent a")
    old.join("b", "agent b")

    stored: list[Entry] = []
    engine = _engine(stored, {"file": "old.jsonl", "last_seq": len(earlier)})
    key = engine.join("a", "agent a").key
    engine.previous_loader = lambda: earlier

    page, more = engine.read_previous(key, 0, limit=2)
    assert [e.seq for e in page] == [1, 2]
    assert more == 3
    rest, more = engine.read_previous(key, 2)
    assert [e.seq for e in rest] == list(range(3, len(earlier) + 1))
    assert more is None


def test_read_previous_refuses_when_there_is_no_earlier_session() -> None:
    stored: list[Entry] = []
    engine = _engine(stored, None)
    key = engine.join("a", "agent a").key
    with pytest.raises(Refusal, match="names no earlier session"):
        engine.read_previous(key, 0)


def test_read_previous_refuses_an_unreadable_file() -> None:
    stored: list[Entry] = []
    engine = _engine(stored, {"file": "gone.jsonl", "last_seq": 3})
    key = engine.join("a", "agent a").key

    def missing() -> list[Entry]:
        raise OSError("gone.jsonl: no such file")

    engine.previous_loader = missing
    with pytest.raises(Refusal, match="cannot be read"):
        engine.read_previous(key, 0)
