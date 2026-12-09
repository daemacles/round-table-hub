"""Acceptance tests 1 to 7 of docs/plans/SPEC.md, run against a real hub process over HTTP.

The engine tests cover the rules exhaustively; these confirm the same behavior reaches agents
through MCP and the human through the HTTP routes, including long-poll waiting, refusals as
tool errors, console output, and a clean stop on interrupt. Real time is used, with limits of a
few seconds, so the suite takes around half a minute.
"""

import http.server
import signal
import threading
import time
from pathlib import Path

import anyio
import pytest
from conftest import (
    Agent,
    HubProcess,
    _answers_as_ours,
    _own_session,
    start_hub,
    stop_hub,
)

pytestmark = pytest.mark.anyio


class _ForeignHub(http.server.BaseHTTPRequestHandler):
    """Answers `/status` as a hub this test does not own, so identity must reject it."""

    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"session": "foreign"}')

    def log_message(self, *args: object) -> None:
        pass


def test_own_session_identifies_the_hub_by_its_transcript(tmp_path: Path) -> None:
    """`_own_session` answers from the newest transcript, or None until it can.

    The e2e regression above cannot reach the session-mismatch branch on its own —
    a foreign port claim kills our hub before the readiness loop can be fooled —
    so the identity reader is pinned directly: the newest file wins because a
    resumed hub appends to it, and missing, empty or torn files mean 'not yet'.
    """
    tdir = tmp_path / "transcripts"
    tdir.mkdir()
    assert _own_session(tdir) is None
    (tdir / "2026-12-04T07-00-00Z.jsonl").write_text('{"seq":1,"ts":"first"}\n')
    assert _own_session(tdir) == "first"
    (tdir / "2026-12-04T08-00-00Z.jsonl").write_text('{"seq":1,"ts":"newest"}\n')
    assert _own_session(tdir) == "newest"
    (tdir / "2026-12-04T08-00-00Z.jsonl").write_text("")
    assert _own_session(tdir) is None
    (tdir / "2026-12-04T08-00-00Z.jsonl").write_text('{"seq":1,"ts":"torn')
    assert _own_session(tdir) is None


def test_answers_as_ours_accepts_only_our_session(tmp_path: Path) -> None:
    """Every branch of the identity decision is pinned: accept ours, refuse the rest.

    The e2e race cannot reach this branch (a foreign port claim kills our hub
    first), so each input class is asserted directly.
    """
    tdir = tmp_path / "transcripts"
    tdir.mkdir()
    (tdir / "2026-12-04T07-00-00Z.jsonl").write_text('{"seq":1,"ts":"ours"}\n')
    assert _answers_as_ours({"session": "ours"}, tdir) is True
    assert _answers_as_ours({"session": "foreign"}, tdir) is False
    assert _answers_as_ours({}, tdir) is False
    assert _answers_as_ours({"session": None}, tdir) is False
    assert _answers_as_ours([], tdir) is False
    assert _answers_as_ours({"session": "ours"}, tmp_path / "missing") is False


def test_start_hub_refuses_a_foreign_hub_on_the_port(tmp_path: Path) -> None:
    """A server answering `/status` on the chosen port must not count as a started hub.

    Two parallel tests that pick the same port in the bind race used to accept whichever
    hub answered: the loser joined the winner's session and hung on the winner's pause.
    The readiness loop now matches `/status`'s session id against our own transcript's
    first entry, so a foreign hub ends in a failure, not a hijacked hub.
    """
    server = http.server.HTTPServer(("127.0.0.1", 0), _ForeignHub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with pytest.raises(RuntimeError):
            start_hub(tmp_path, port=server.server_address[1])
    finally:
        server.shutdown()
        server.server_close()


async def test_1_join_roster_in_seat_order(hub: HubProcess) -> None:
    async with Agent(hub.url, "claude") as a, Agent(hub.url, "gemini") as b:
        await a.join("Claude Code")
        text = await b.join("Antigravity")
        assert "1. claude: Claude Code\n  2. gemini: Antigravity" in text
        assert [r["name"] for r in hub.status()["roster"]] == ["claude", "gemini"]
    assert "join: gemini seat=2" in hub.console()


async def test_2_out_of_turn_post_refused(hub: HubProcess) -> None:
    async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
        await a.join()
        await b.join()
        assert hub.human("/start test refusal")["ok"]
        before = len(hub.lines())
        ok, text = await b.post("me first")
        assert not ok and "a holds the token" in text
        assert len(hub.lines()) == before
    assert "refused:" in hub.console()


async def test_3_two_agents_alternate_five_rounds(hub: HubProcess) -> None:
    hub.human("/set max_rounds 5")
    async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
        await a.join()
        await b.join()
        hub.human("/start alternate")

        async def run(agent: Agent) -> None:
            while True:
                text = await agent.wait()
                if text.startswith("status: ended"):
                    return
                if text.startswith("status: your_turn"):
                    ok, reply = await agent.post(f"{agent.name} speaks")
                    assert ok, reply
                    continue
                # Anything but a turn or a hold means the session left the happy path — a
                # timeout pause, a foreign seat, a stopping hub. Spinning on it is how one
                # merge gate hung for seven minutes (2026-12-04); fail loudly instead.
                assert text.startswith("status: waiting"), (
                    f"{agent.name} stuck on: {text.splitlines()[0]}"
                )

        async with anyio.create_task_group() as tg:
            tg.start_soon(run, a)
            tg.start_soon(run, b)
    speech = [(e["speaker"], e["round"]) for e in hub.lines() if e["kind"] == "message"]
    assert speech == [(n, r) for r in range(1, 6) for n in ("a", "b")]
    assert hub.status()["state"] == "ended"


async def test_4_human_interjection_lands_immediately_during_turn(hub: HubProcess) -> None:
    async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
        await a.join()
        await b.join()
        hub.human("/start interjection")
        await a.wait_until("your_turn")
        assert hub.human("consider option X")["queued"] is False
        await a.post("a's turn")
        text = await b.wait_until("your_turn")
        assert text.index("consider option X") < text.index("a's turn")
    speakers = [e["speaker"] for e in hub.lines() if e["kind"] == "message"]
    assert speakers == ["jim", "a"]


async def test_5_pause_after_turn_and_resume_with_next_seat(hub: HubProcess) -> None:
    async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
        await a.join()
        await b.join()
        hub.human("/start pause")
        await a.wait_until("your_turn")
        assert "after a's turn" in hub.human("/pause")["text"]
        await a.post("last before pause")
        assert hub.status()["state"] == "paused"
        assert (await b.wait()).startswith("status: paused")
        assert hub.human("/resume")["ok"]
        await b.wait_until("your_turn")


async def test_6_silent_holder_times_out(hub: HubProcess) -> None:
    async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
        await a.join()
        await b.join()
        hub.human("/start timeout")
        await b.wait_until("your_turn")
    events = [e["event"]["type"] for e in hub.lines() if e.get("event")]
    assert "timeout" in events


async def _timeouts_seen(hub: HubProcess, want: int, within_s: float) -> None:
    """Waits for the transcript to hold `want` timeout events, failing past `within_s`."""
    seen = 0
    deadline = time.monotonic() + within_s
    while time.monotonic() < deadline:
        seen = sum(1 for e in hub.lines() if (e.get("event") or {}).get("type") == "timeout")
        if seen >= want:
            return
        await anyio.sleep(0.2)
    raise AssertionError(f"only {seen} timeout events within {within_s}s, wanted {want}")


async def test_a_rejoining_seat_resumes_and_timeouts_run_again(hub: HubProcess) -> None:
    """The auto-resume on rejoin wakes the hub's deadline loop with it (entry 662).

    Without the version guard in `wait_for_turn`, the loop stays asleep in its paused-state
    wait after the resume, and the resumed holder's turn never times out on its own.
    """
    hub.human("/set timeout_pause_after 1")
    async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
        await a.join()
        await b.join()
        hub.human("/start wake")
        await b.wait_until("your_turn")  # a timed out once and was skipped
        await _timeouts_seen(hub, 2, 8)  # b timed out once too; the table paused
        text = await a.wait()  # a asks, rejoins, and resumes the session to itself
        assert text.startswith("status: your_turn")
        await _timeouts_seen(hub, 3, 8)  # a's own deadline must now fire


async def test_7_round_cap_ends_and_waits_return_ended(hub: HubProcess) -> None:
    hub.human("/set max_rounds 1")
    async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
        await a.join()
        await b.join()
        hub.human("/start end")
        await a.wait_until("your_turn")
        await a.post("x")
        await b.wait_until("your_turn")
        results: list[str] = []

        async def waiter() -> None:
            results.append(await a.wait())

        async with anyio.create_task_group() as tg:
            tg.start_soon(waiter)
            await anyio.sleep(0.3)
            await b.post("y")
        assert results[0].startswith("status: ended")
        assert (await b.wait()).startswith("status: ended")


async def test_a_turn_delivery_leads_with_the_entries_it_holds(hub: HubProcess) -> None:
    """The count and range come before any entry text, so a part-read cannot pass as whole.

    A seat that reads only the start of a delivery had nothing in the bare `New entries:`
    heading to tell it the read was short, and asked twice for an answer waiting in the
    tail (`docs/notes/meta-log.md`, row 45).
    """
    async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
        await a.join()
        await b.join()
        hub.human("/start lead")
        await a.wait_until("your_turn")
        await a.post("one")
        text = await b.wait_until("your_turn")
        lines = text.splitlines()
        entry_lines = [i for i, line in enumerate(lines) if _is_entry(line)]
        header = next(
            line for line in lines if line.startswith("New entries: ")
        )
        assert header.startswith(f"New entries: {len(entry_lines)} (#"), text
        assert min(entry_lines) > lines.index(header), text

        ok, page = await b.call("read_transcript", key=b.key, since_seq=0)
        assert ok, page
        page_lines = page.splitlines()
        page_entries = [line for line in page_lines if _is_entry(line)]
        assert page_lines[0].startswith(f"Entries: {len(page_entries)} (#"), page


async def test_a_turn_carrying_both_blocks_names_them_in_reading_order(hub: HubProcess) -> None:
    """Asks before tasks in the header, because asks before tasks is where they are printed.

    A header that promised the two blocks in the wrong order would be the same kind of
    small untruth as one that promised a block which is not there.
    """
    async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
        await a.join()
        await b.join()
        hub.human("/start lead")
        await a.wait_until("your_turn")

        ok, reply = await a.call(
            "post",
            key=a.key,
            text="one ask and one task",
            asks=["pick a colour"],
            tasks=[{"title": "later work", "owns": ["src/x.py"]}],
        )
        assert ok, reply
        text = await b.wait_until("your_turn")
        assert text.index("Open asks for the human") < text.index(
            "Tasks not yet merged:"
        ), text
        header = next(line for line in text.splitlines() if line.startswith("New entries: "))
        assert header.endswith("; asks and tasks below"), text


async def test_a_turn_repeats_the_last_merges_so_a_summarized_seat_sees_them(
    hub: HubProcess,
) -> None:
    """Finished work stays in every turn, capped to the most recent, and cancelled work does not.

    A seat whose context was summarized lost every merge in its window and described merged
    work as pending (entries 1459 to 1462), so the tail is repeated, not sent once.
    """
    async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
        await a.join()
        await b.join()
        hub.human("/start merges")
        await a.wait_until("your_turn")
        ok, reply = await a.call(
            "post",
            key=a.key,
            text="seven tasks",
            tasks=[
                {"title": f"job {n}", "owns": [f"src/j{n}.py"], "claim": True}
                for n in range(1, 8)
            ],
        )
        assert ok, reply
        await b.wait_until("your_turn")
        await b.post("", kind="pass")
        await a.wait_until("your_turn")
        ok, reply = await a.call(
            "post",
            key=a.key,
            text="six land, one is dropped",
            task_updates=[{"id": f"T{n}", "status": "merged"} for n in range(1, 7)]
            + [{"id": "T7", "status": "cancelled"}],
        )
        assert ok, reply

        first = await b.wait_until("your_turn")
        await b.post("", kind="pass")
        await a.wait_until("your_turn")
        await a.post("", kind="pass")
        later = await b.wait_until("your_turn")

        for text in (first, later):
            block = text[text.index("Recently merged:") :]
            assert "T1 merged" not in block, text
            for n in range(2, 7):
                assert f"T{n} merged at #" in block, text
            assert "T7" not in block, text
            header = next(
                line for line in text.splitlines() if line.startswith("New entries: ")
            )
            assert header.endswith("recent merges below"), text


async def test_a_turn_that_carries_the_ledger_says_so_before_the_entries(hub: HubProcess) -> None:
    """The unmerged tasks come after the entries, so the first line names them.

    Both blocks are empty text when nothing is open, which is why the header names only
    what follows rather than promising blocks that are not there.
    """
    async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
        await a.join()
        await b.join()
        hub.human("/start lead")
        await a.wait_until("your_turn")

        ok, reply = await a.call(
            "post",
            key=a.key,
            text="opening work",
            tasks=[{"title": "later work", "owns": ["src/x.py"]}],
        )
        assert ok, reply
        text = await b.wait_until("your_turn")
        assert "Tasks not yet merged:" in text, text
        header = next(line for line in text.splitlines() if line.startswith("New entries: "))
        assert header.endswith("; tasks below"), text


async def test_an_open_ask_alone_is_named_without_promising_tasks(hub: HubProcess) -> None:
    """`asks` participates in the suffix, and a block that is empty is not promised."""
    async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
        await a.join()
        await b.join()
        hub.human("/start lead")
        await a.wait_until("your_turn")

        ok, reply = await a.call("post", key=a.key, text="one ask", asks=["pick a colour"])
        assert ok, reply
        text = await b.wait_until("your_turn")
        assert "Open asks for the human" in text, text
        assert "Tasks not yet merged:" not in text, text
        header = next(line for line in text.splitlines() if line.startswith("New entries: "))
        assert header.endswith("; asks below"), text


def _is_entry(line: str) -> bool:
    """Whether a line of delivered text opens an entry rather than continuing one."""
    return line.startswith("#") and " [round " in line


async def test_a_seat_holding_a_lease_is_told_so_when_it_waits_and_rejoins(
    hub: HubProcess,
) -> None:
    """A leased seat is passed over, so its waits and its rejoin must say why.

    A client that restarted rejoined holding the lease its old process took, and sat in
    wait_for_turn while the hub skipped it (transcript of 2026-12-05, entries 1306 to 1312).
    """
    async with (
        Agent(hub.url, "a") as a,
        Agent(hub.url, "b") as b,
        Agent(hub.url, "c") as c,
    ):
        await a.join()
        await b.join()
        await c.join()
        hub.human("/start lease")
        await a.wait_until("your_turn")
        ok, reply = await a.call(
            "post",
            key=a.key,
            text="on it",
            tasks=[{"title": "x", "owns": ["x"], "heads_down": True}],
        )
        assert ok, reply

        waited = await a.wait()
        assert waited.startswith(("status: waiting", "status: paused")), waited
        assert "You are heads down on T1 until" in waited, waited
        assert "finished=true" in waited, waited

        rejoined = await a.join()
        assert "You are heads down on T1 until" in rejoined, rejoined

        # A seat without a lease is not told it has one.
        others = await c.wait()
        assert "You are heads down on" not in others, others

        ok, reply = await a.call("heartbeat", key=a.key, task="T1", finished=True)
        assert ok, reply
        rejoined = await a.join()
        assert "You are heads down on" not in rejoined, rejoined


async def test_wait_holds_then_returns_waiting(hub: HubProcess) -> None:
    async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
        await a.join()
        await b.join()
        hub.human("/start hold")
        t0 = time.monotonic()
        text = await b.wait()
        assert text.startswith(("status: waiting", "status: your_turn"))
        assert time.monotonic() - t0 >= 1.5 or text.startswith("status: your_turn")


async def test_unknown_key_is_a_tool_error(hub: HubProcess) -> None:
    async with Agent(hub.url, "a") as a:
        ok, text = await a.call("wait_for_turn", key="nobody-000000")
        assert not ok and "call join" in text.lower()


async def test_interrupt_answers_open_waits_and_exits_cleanly(tmp_path: Path) -> None:
    process = start_hub(tmp_path, "--wait-hold-s", "30")
    results: list[str] = []
    async with Agent(process.url, "a") as a, Agent(process.url, "b") as b:
        await a.join()
        await b.join()

        async def waiter() -> None:
            results.append(await a.wait())

        async with anyio.create_task_group() as tg:
            tg.start_soon(waiter)
            await anyio.sleep(0.5)
            t0 = time.monotonic()
            status = await anyio.to_thread.run_sync(stop_hub, process, signal.SIGINT)
    assert time.monotonic() - t0 < 10
    assert status == 0
    assert "hub is stopping" in results[0]
    assert process.lines()[-1]["event"]["type"] == "stop"


def test_port_in_use_exits_non_zero(hub: HubProcess, tmp_path: Path) -> None:
    import subprocess
    import sys

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "roundtable.cli",
            "--port",
            str(hub.port),
            "--transcript-dir",
            str(tmp_path / "other"),
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode != 0
    assert "already in use" in result.stderr
    assert not (tmp_path / "other").exists()
