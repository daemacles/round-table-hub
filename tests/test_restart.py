"""End-to-end tests for stopping and restarting the hub process.

Invariants: an interrupt with an agent's MCP stream open still exits quickly and writes no error
to the console; and `/restart` brings the same process back on the same port with the same
session, paused,
answering any agent that was waiting and recording the restart in the hub's log file.
"""

import asyncio
import json
import threading
import time
import urllib.request
from pathlib import Path

import httpx
from conftest import start_hub, stop_hub, wait_until_restarted
from mcp import Client, ClientSession
from mcp.client.streamable_http import streamable_http_client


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


def test_a_waiting_agent_gets_the_stop_answer_and_the_log_records_the_restart(
    tmp_path: Path,
) -> None:
    # An agent mid-wait when the hub stops must get the "hub stopping" reply, not a cut-off
    # call; ending its MCP session too soon used to drop that reply and log an error.
    hub = start_hub(tmp_path)
    try:

        async def agents() -> str:
            async with (
                streamable_http_client(f"{hub.base}/mcp") as (r1, w1),
                ClientSession(r1, w1) as first,
                streamable_http_client(f"{hub.base}/mcp") as (r2, w2),
                ClientSession(r2, w2) as second,
            ):
                await first.initialize()
                await second.initialize()
                await first.call_tool("join", {"name": "a", "description": "a"})
                joined = await second.call_tool(
                    "join", {"name": "b", "description": "b"}
                )
                key = joined.content[0].text.split("Your key is ")[1].split()[0]
                hub.human(
                    "/start a goal"
                )  # seat a holds the token, so b's wait is held
                waiting = asyncio.create_task(
                    second.call_tool("wait_for_turn", {"key": key})
                )
                await asyncio.sleep(0.5)
                await asyncio.to_thread(hub.human, "/restart")
                answer = await asyncio.wait_for(waiting, 10)
                return answer.content[0].text

        assert "hub stopping" in asyncio.run(agents())
        log = (hub.transcript_dir / "hub.log").read_text()
        assert "restart requested" in log
        assert "Traceback" not in log
        # Without this the stop below lands on the old process mid-restart, and the new one is
        # killed only after the stop timeout, which made this the suite's slowest test.
        wait_until_restarted(hub)
    finally:
        stop_hub(hub)


def test_interrupt_with_a_listen_stream_open_exits_cleanly(tmp_path: Path) -> None:
    # Clients on the newer MCP protocol hold a subscriptions/listen request open instead of a
    # session stream; the hub must end it on a stop too, or the web server's graceful wait
    # times out and logs a traceback.
    hub = start_hub(tmp_path)
    listening = threading.Event()

    async def listen() -> None:
        async with (
            Client(f"{hub.base}/mcp") as client,
            client.listen(tools_list_changed=True) as sub,
        ):
            listening.set()
            async for _ in sub:
                pass

    reader = threading.Thread(target=lambda: asyncio.run(listen()), daemon=True)
    reader.start()
    assert listening.wait(10)
    started = time.monotonic()
    assert stop_hub(hub) == 0
    assert time.monotonic() - started < 4
    log = (hub.transcript_dir / "hub.log").read_text()
    assert "Traceback" not in log, log[-2000:]
