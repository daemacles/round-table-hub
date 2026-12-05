"""Tests for the warning a post's reply gives about entry numbers that cannot exist yet.

A seat drafted a reply to entries nobody had posted (docs/notes/context-slips.md,
row 15); the agreed check warns, never refuses, on a citation at or above the
post's own number (transcript entries 1032 and 1033). The invariants: only prose
counts - fenced blocks, inline code and URL fragments stay quiet - a number below
the post's own is never named, and the post is always accepted.
"""

from pathlib import Path

import pytest
from conftest import Agent, start_hub, stop_hub

from roundtable import messages
from roundtable.entry_check import cited_entries, future_entries


def test_prose_citations_are_read_and_code_is_not() -> None:
    assert cited_entries("as #1031 said, and #1032 again, and #1031") == [1031, 1032]
    assert cited_entries("a synthetic `#99999` and a fenced one:\n```\n#88888\n```\n") == []
    assert cited_entries("see http://hub/page#12 and /notes#3") == [3]


def test_citations_at_or_above_the_posts_own_number_are_future() -> None:
    # The post is entry 1031: an earlier entry is a citation, its own number or a
    # later one is a phantom, because the transcript held neither as it was written.
    assert future_entries("per #1030, and #1031, and #1032", 1031) == [1031, 1032]
    assert future_entries("per #1030", 1031) == []


def test_the_reply_names_future_entries_and_is_unchanged_without_them() -> None:
    plain = messages.next_after_post(7)
    assert messages.next_after_post(7, [], []) == plain
    warned = messages.next_after_post(7, [], [1031])
    assert warned.startswith(plain)
    assert "#1031" in warned


def test_both_warnings_ride_the_same_reply() -> None:
    warned = messages.next_after_post(7, ["badc0de"], [1031])
    assert "`badc0de`" in warned and "#1031" in warned


@pytest.mark.anyio
async def test_a_post_citing_a_future_entry_is_accepted_with_a_warning(tmp_path: Path) -> None:
    # Through a real hub: the post goes in, the future number is named, and an
    # earlier one - the entry the hub itself holds - is left alone.
    hub = start_hub(tmp_path, "--wait-hold-s", "2")
    try:
        async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
            await a.join()
            await b.join()
            assert hub.human("/start cites")["ok"]
            await a.wait_until("your_turn")
            ok, reply = await a.call(
                "post", key=a.key, text="approved #99999, landing at #99998", done=True
            )
            assert ok, reply
            assert "Posted as entry" in reply
            assert "#99999" in reply
            assert "#99998" in reply
            await b.wait_until("your_turn")
            ok, quiet = await b.call(
                "post", key=b.key, text="agreeing with the join above", done=True
            )
            assert ok, quiet
            assert "Warning" not in quiet
    finally:
        stop_hub(hub)
