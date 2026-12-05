"""Tests for what the hub's console records when it refuses an agent's call.

A refused post now returns its text to the seat so it can post again without
writing it twice (docs/notes/meta-log.md, row 35). That text is for the seat
only: the console, which Jim reads and `hub.log` keeps, should record why the
call was refused and nothing of the post (transcript entries 972 and 973).
"""

import pytest
from conftest import Agent, HubProcess

pytestmark = pytest.mark.anyio

MARKER = "unique-body-line-for-the-log-test"


async def test_a_refused_post_reaches_the_seat_whole_and_the_console_by_its_rule(
    hub: HubProcess,
) -> None:
    async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
        await a.join()
        await b.join()
        assert hub.human("/start refusal log")["ok"]
        await a.wait_until("your_turn")
        ok, reply = await a.call(
            "post",
            key=a.key,
            text=f"first line\n{MARKER}\nlast line",
            task_updates=[{"id": "T9", "claim": True}],
        )
        assert not ok
        assert MARKER in reply
    console = hub.console()
    assert "refused: Task update 1 for T9" in console
    assert "Nothing was posted." in console
    assert MARKER not in console
