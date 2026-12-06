"""Tests for the harness compaction hook scripts and example configs."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
HOOKS_DIR = REPO_ROOT / "hooks"


class _RecordedServer:
    """In-process HTTP server capturing JSON POST bodies sent to `/compacted`."""

    def __init__(self, status_code: int = 200) -> None:
        self.status_code = status_code
        self.requests: list[tuple[str, object]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length).decode("utf-8") if length else "{}"
                outer.requests.append((self.path, json.loads(raw)))
                self.send_response(outer.status_code)
                self.end_headers()

            def log_message(self, format: str, *args: object) -> None:
                return

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    @property
    def url(self) -> str:
        host, port = self._httpd.server_address
        return f"http://{host}:{port}"

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()


def _closed_port_url() -> str:
    srv = _RecordedServer()
    url = srv.url
    srv.close()
    return url


def _write_transcript(path: Path, entries: list[dict[str, object]]) -> None:
    lines = [json.dumps(item) for item in entries]
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


# Shell hook tests


def test_shell_hook_posts_seat_to_compacted() -> None:
    srv = _RecordedServer()
    try:
        res = subprocess.run(
            ["bash", str(HOOKS_DIR / "report-compacted.sh"), "Claude", srv.url],
            capture_output=True,
            text=True,
            check=False,
        )
    finally:
        srv.close()

    assert res.returncode == 0
    assert srv.requests == [("/compacted", {"seat": "Claude"})]


def test_shell_hook_fails_open_when_hub_unreachable_or_seat_missing() -> None:
    res_unreachable = subprocess.run(
        ["bash", str(HOOKS_DIR / "report-compacted.sh"), "Claude", _closed_port_url()],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_unreachable.returncode == 0

    env = dict(os.environ)
    env.pop("ROUNDTABLE_SEAT", None)
    res_no_seat = subprocess.run(
        ["bash", str(HOOKS_DIR / "report-compacted.sh")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_no_seat.returncode == 0


# OpenCode plugin tests


@pytest.mark.skipif(shutil.which("node") is None, reason="node binary required")
def test_opencode_plugin_handles_compacted_and_ignores_other_events() -> None:
    plugin_url = (HOOKS_DIR / "opencode-compacted.js").resolve().as_uri()
    srv = _RecordedServer()
    try:
        env = dict(os.environ)
        env["ROUNDTABLE_SEAT"] = "QwenFlash"
        env["ROUNDTABLE_HUB_URL"] = srv.url
        # The default-export shape check is the OpenCode v2 loader contract: a
        # bare function default is refused at load with Expected object at
        # ["default"], so the module must default to {id, setup}.
        script = (
            f"import mod from {json.dumps(plugin_url)};"
            "if (typeof mod !== 'object' || mod === null"
            "  || typeof mod.id !== 'string' || typeof mod.setup !== 'function')"
            "  { console.error('default export must be {id, setup}'); process.exit(1); }"
            "const hooks = await mod.setup();"
            "await hooks.event({ event: { type: 'session.updated' } });"
            "await hooks.event({ event: { type: 'session.compacted' } });"
        )
        res = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
    finally:
        srv.close()

    assert res.returncode == 0, res.stderr
    assert srv.requests == [("/compacted", {"seat": "QwenFlash"})]


@pytest.mark.skipif(shutil.which("node") is None, reason="node binary required")
def test_opencode_plugin_fails_open_when_hub_unreachable() -> None:
    plugin_url = (HOOKS_DIR / "opencode-compacted.js").resolve().as_uri()
    env = dict(os.environ)
    env["ROUNDTABLE_SEAT"] = "QwenFlash"
    env["ROUNDTABLE_HUB_URL"] = _closed_port_url()
    script = (
        f"import mod from {json.dumps(plugin_url)};"
        "const hooks = await mod.setup();"
        "await hooks.event({ event: { type: 'session.compacted' } });"
    )
    res = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr


# Antigravity hook tests


def _run_antigravity(
    payload: dict[str, object], hub_url: str, state_dir: Path, seat: str = "Gemini"
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(HOOKS_DIR / "antigravity_compacted.py"),
            "--seat",
            seat,
            "--hub",
            hub_url,
            "--state-dir",
            str(state_dir),
        ],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
    )


def test_antigravity_hook_dedups_and_tracks_new_checkpoints(tmp_path: Path) -> None:
    transcript = tmp_path / "transcript.jsonl"
    state_dir = tmp_path / "state"
    payload: dict[str, object] = {
        "conversationId": "conv-1",
        "transcriptPath": str(transcript),
    }
    srv = _RecordedServer()
    try:
        # Non-compaction entries trigger nothing.
        _write_transcript(
            transcript,
            [
                {"step_index": 1, "type": "PLANNER_RESPONSE", "source": "MODEL"},
                {
                    "step_index": 2,
                    "type": "CHECKPOINT",
                    "source": "SYSTEM",
                    "created_at": "2026-12-06T10:00:00Z",
                    "content": "Unrelated system checkpoint",
                },
            ],
        )
        res = _run_antigravity(payload, srv.url, state_dir)
        assert res.returncode == 0
        assert json.loads(res.stdout) == {}
        assert srv.requests == []

        # First compaction checkpoint posts once.
        _write_transcript(
            transcript,
            [
                {
                    "step_index": 10,
                    "type": "CHECKPOINT",
                    "source": "SYSTEM",
                    "created_at": "2026-12-06T10:54:03Z",
                    "content": "# Resuming from a compaction\nSummary here.",
                }
            ],
        )
        res = _run_antigravity(payload, srv.url, state_dir)
        assert res.returncode == 0
        assert json.loads(res.stdout) == {}
        assert srv.requests == [("/compacted", {"seat": "Gemini"})]

        # Re-running before another compaction is a no-op.
        res_again = _run_antigravity(payload, srv.url, state_dir)
        assert res_again.returncode == 0
        assert json.loads(res_again.stdout) == {}
        assert srv.requests == [("/compacted", {"seat": "Gemini"})]

        # A second compaction checkpoint posts a second time.
        _write_transcript(
            transcript,
            [
                {
                    "step_index": 10,
                    "type": "CHECKPOINT",
                    "source": "SYSTEM",
                    "created_at": "2026-12-06T10:54:03Z",
                    "content": "# Resuming from a compaction\nSummary 1.",
                },
                {
                    "step_index": 42,
                    "type": "CHECKPOINT",
                    "source": "SYSTEM",
                    "created_at": "2026-12-06T11:30:00Z",
                    "content": "# Resuming from a compaction\nSummary 2.",
                },
            ],
        )
        res_second = _run_antigravity(payload, srv.url, state_dir)
        assert res_second.returncode == 0
        assert json.loads(res_second.stdout) == {}
        assert len(srv.requests) == 2
    finally:
        srv.close()


def test_antigravity_hook_retries_after_hub_outage(tmp_path: Path) -> None:
    transcript = tmp_path / "transcript.jsonl"
    state_dir = tmp_path / "state"
    _write_transcript(
        transcript,
        [
            {
                "step_index": 5,
                "type": "CHECKPOINT",
                "source": "SYSTEM",
                "created_at": "2026-12-06T11:00:00Z",
                "content": "# Resuming from a compaction\nSummary.",
            }
        ],
    )
    payload: dict[str, object] = {
        "conversationId": "conv-retry",
        "transcriptPath": str(transcript),
    }

    # Unreachable hub leaves the marker unwritten so the next turn retries.
    res_fail = _run_antigravity(payload, _closed_port_url(), state_dir)
    assert res_fail.returncode == 0
    assert json.loads(res_fail.stdout) == {}

    srv = _RecordedServer()
    try:
        res_ok = _run_antigravity(payload, srv.url, state_dir)
        assert res_ok.returncode == 0
        assert json.loads(res_ok.stdout) == {}
        assert srv.requests == [("/compacted", {"seat": "Gemini"})]
    finally:
        srv.close()


# Example configuration checks


def test_example_hook_configs_parse_cleanly() -> None:
    claude_cfg = json.loads(
        (HOOKS_DIR / "claude-code-settings.example.json").read_text(encoding="utf-8")
    )
    assert claude_cfg["hooks"]["SessionStart"][0]["matcher"] == "compact"

    agy_cfg = json.loads(
        (HOOKS_DIR / "antigravity-hooks.example.json").read_text(encoding="utf-8")
    )
    assert agy_cfg["roundtable-compacted"]["PreInvocation"][0]["type"] == "command"
