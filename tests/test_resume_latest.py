"""End-to-end tests for `--resume-latest`, which lets a restarted hub carry on the same session.

The invariants: a restart with the flag reopens the newest unfinished session, paused, with its
transcript intact; and once that session has ended, the next restart starts a fresh one.
"""

from pathlib import Path

import httpx
from conftest import start_hub, stop_hub


def texts(base: str) -> list[str]:
    """Returns the text of every transcript entry the hub at `base` holds."""
    data = httpx.get(f"{base}/human/events", params={"since_seq": 0}).json()
    return [e["text"] for e in data["entries"]]


def test_restart_reopens_the_unfinished_session(tmp_path: Path) -> None:
    first = start_hub(tmp_path, "--resume-latest", name="first")
    httpx.post(f"{first.base}/human/line", json={"line": "before the restart"})
    stop_hub(first)

    second = start_hub(tmp_path, "--resume-latest", name="second")
    try:
        assert "before the restart" in texts(second.base)
        assert len(list(second.transcript_dir.glob("*.jsonl"))) == 1
    finally:
        stop_hub(second)


def test_restart_after_end_starts_a_new_session(tmp_path: Path) -> None:
    first = start_hub(tmp_path, "--resume-latest", name="first")
    httpx.post(f"{first.base}/human/line", json={"line": "old session"})
    assert httpx.post(f"{first.base}/human/line", json={"line": "/end"}).json()["ok"]
    stop_hub(first)

    second = start_hub(tmp_path, "--resume-latest", name="second")
    try:
        assert "old session" not in texts(second.base)
    finally:
        stop_hub(second)
