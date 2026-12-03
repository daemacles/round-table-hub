"""End-to-end tests for stopping and restarting the hub process.

Invariants: an interrupt with an agent's MCP stream open still exits quickly and writes no error
to the console; and `/restart` brings the same process back on the same port with the same
session, paused.
"""

import json
import threading
import time
import urllib.request
from pathlib import Path

import httpx
from conftest import start_hub, stop_hub


def open_mcp_stream(base: str) -> threading.Thread:
    """Opens an MCP session and keeps reading its server-message stream, as a harness does.

    Returns:
        The reading thread, which ends when the hub closes the stream.
    """
    headers = {
        "content-type": "application/json",
        "accept": "application/json, text/event-stream",
    }
    init = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "1"},
        },
    }
    resp = httpx.post(f"{base}/mcp", json=init, headers=headers)
    sid = resp.headers.get("mcp-session-id")
    request = urllib.request.Request(
        f"{base}/mcp", headers={"accept": "text/event-stream", "mcp-session-id": sid}
    )
    opened = threading.Event()

    def read() -> None:
        # Reading until the hub closes the stream keeps the connection open, as a harness does.
        with urllib.request.urlopen(request, timeout=30) as stream:
            opened.set()
            stream.read()

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    assert opened.wait(5)
    return reader


def test_interrupt_with_an_open_stream_exits_cleanly(tmp_path: Path) -> None:
    hub = start_hub(tmp_path)
    reader = open_mcp_stream(hub.base)
    started = time.monotonic()
    assert stop_hub(hub) == 0
    assert time.monotonic() - started < 4
    reader.join(5)
    errors = hub.err_path.read_text()
    assert "Traceback" not in errors and "ERROR" not in errors, errors


def test_restart_command_reopens_the_session_in_the_same_process(
    tmp_path: Path,
) -> None:
    hub = start_hub(tmp_path)
    try:
        httpx.post(f"{hub.base}/human/line", json={"line": "before restart"})
        reply = httpx.post(f"{hub.base}/human/line", json={"line": "/restart"}).json()
        assert reply["ok"]
        deadline = time.monotonic() + 20
        texts: list[str] = []
        while time.monotonic() < deadline:
            try:
                data = httpx.get(
                    f"{hub.base}/human/events", params={"since_seq": 0}
                ).json()
                texts = [e["text"] for e in data["entries"]]
                if any("reopened" in t for t in texts):
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.2)
        assert "before restart" in texts
        assert any("reopened" in t for t in texts), json.dumps(texts)
        assert hub.proc.poll() is None
        assert len(list(hub.transcript_dir.glob("*.jsonl"))) == 1
    finally:
        stop_hub(hub)
