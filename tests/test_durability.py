"""Acceptance test 8 of docs/plans/SPEC.md: the transcript survives a hard crash and the session reopens.

The hub is killed with SIGKILL, which gives it no chance to flush or record anything, partway
through a session. A new hub reopens the same file. The transcript must have every sequence
number exactly once, the session must be paused until the first agent rejoins, which resumes
it, and agents rejoining under their old names must continue with the right seat in the right
round.
"""

import signal
from pathlib import Path

import pytest
from conftest import Agent, start_hub, stop_hub

pytestmark = pytest.mark.anyio


async def test_8_kill_and_restart_keeps_transcript_and_reopens_paused(
    tmp_path: Path,
) -> None:
    first = start_hub(tmp_path, "--wait-hold-s", "2", "--max-rounds", "9", name="first")
    async with (
        Agent(first.url, "a") as a,
        Agent(first.url, "b") as b,
        Agent(first.url, "c") as c,
    ):
        await a.join()
        await b.join()
        await c.join()
        first.human("/start survive a crash")
        for agent in (a, b, c, a):
            await agent.wait_until("your_turn")
            ok, reply = await agent.post(f"{agent.name} before the crash")
            assert ok, reply
    path = first.transcript_path()
    before = first.lines()
    stop_hub(first, signal.SIGKILL)

    second = start_hub(
        tmp_path, "--transcript", str(path), port=first.port, name="second"
    )
    try:
        lines = second.lines()
        assert [e["seq"] for e in lines] == list(range(1, len(lines) + 1))
        assert lines[: len(before)] == before
        assert lines[-1]["event"]["type"] == "reopen"
        status = second.status()
        assert status["state"] == "paused"
        assert status["round"] == 2
        assert status["limits"]["max_rounds"] == 9
        assert [r["name"] for r in status["roster"]] == ["a", "b", "c"]
        async with (
            Agent(second.url, "a") as a2,
            Agent(second.url, "b") as b2,
            Agent(second.url, "c") as c2,
        ):
            # The first agent back resumes the session, so b, whose turn is due, rejoins
            # first and keeps it (transcript of 2026-12-03, entry 374).
            for seat, agent in ((2, b2), (1, a2), (3, c2)):
                assert f"seat {seat}." in await agent.join()
            await b2.wait_until("your_turn")
            ok, _ = await b2.post("b after the restart")
            assert ok
        final = second.lines()
        assert [e["seq"] for e in final] == list(range(1, len(final) + 1))
        rounds = [
            (e["speaker"], e["round"])
            for e in final
            if e["kind"] == "message" and e["speaker"] != "jim"
        ]
        assert rounds[-1] == ("b", 2)
    finally:
        stop_hub(second)
