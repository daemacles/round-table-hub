"""Which fields the hub's status page carries, now that the session has no goal.

The human's messages replaced the goal (transcript of 2026-12-03, entry 374), and the web page
stopped reading the goal field, so the status page drops it rather than reporting an empty value
forever. The invariant: no goal field, and the fields the web page reads are still present.
"""

from pathlib import Path

from conftest import start_hub, stop_hub


def test_status_has_no_goal_and_keeps_what_the_page_reads(tmp_path: Path) -> None:
    hub = start_hub(tmp_path)
    try:
        status = hub.status()
    finally:
        stop_hub(hub)
    assert "goal" not in status
    for field in ("session", "state", "round", "holder", "roster", "queued", "restart"):
        assert field in status, field
