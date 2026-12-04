"""Which fields the hub's status page carries, now that the session has no goal.

The human's messages replaced the goal (transcript of 2026-12-03, entry 374), and the web page
stopped reading the goal field, so the status page drops it rather than reporting an empty value
forever. The invariant: no goal field, and the fields the web page reads are still present.
"""

from pathlib import Path

import pytest
from conftest import Agent, HubProcess, start_hub, stop_hub


def test_status_has_no_goal_and_keeps_what_the_page_reads(tmp_path: Path) -> None:
    hub = start_hub(tmp_path)
    try:
        status = hub.status()
    finally:
        stop_hub(hub)
    assert "goal" not in status
    for field in ("session", "state", "round", "holder", "roster", "queued", "restart"):
        assert field in status, field


@pytest.mark.anyio
async def test_the_roster_carries_every_state_the_page_labels_from(hub: HubProcess) -> None:
    """A seat's label comes from what the hub knows, so each fact behind it must be sent.

    The page used to guess `stale` from `last_seen` alone, which made a heads-down or dropped
    seat look dead (docs/notes/meta-log.md row 30). `heads_down_until` and `timed_out` are what
    tell those apart from a seat whose agent stopped answering; the dropped case itself is in
    test_timeout_skip.py.
    """
    async with Agent(hub.url, "worker") as agent:
        await agent.join()
        seat = next(s for s in hub.status()["roster"] if s["name"] == "worker")
    assert seat["claimed"] is True
    assert seat["timed_out"] is False
    assert seat["heads_down_until"] is None
    assert isinstance(seat["last_seen"], str)
