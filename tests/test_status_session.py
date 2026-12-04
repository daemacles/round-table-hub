"""The session name in /status stays the same across a restart that reopens the session.

The web page keys the reading position and collapsed sections it saves in the browser by this
name (transcript of 2026-12-03, entries 297 to 301), so it must not change while the session
lives, and must differ between sessions.
"""

from pathlib import Path

from conftest import start_hub, stop_hub


def test_session_name_survives_restart_and_differs_between_sessions(
    tmp_path: Path,
) -> None:
    hub = start_hub(tmp_path)
    try:
        first = hub.status()["session"]
        assert first and first.endswith("Z")
        transcript = hub.transcript_path()
    finally:
        stop_hub(hub)
    again = start_hub(tmp_path, "--transcript", str(transcript), name="again")
    try:
        assert again.status()["session"] == first
    finally:
        stop_hub(again)
    (tmp_path / "other").mkdir()
    other = start_hub(tmp_path / "other", name="other")
    try:
        assert other.status()["session"] != first
    finally:
        stop_hub(other)
