"""Tests for the warning a post's reply gives about entry numbers that cannot exist yet.

A seat drafted a reply to entries nobody had posted (docs/notes/context-slips.md,
row 15); the agreed check warns, never refuses, on a citation at or above the
post's own number (transcript entries 1032 and 1033). The invariants: fenced
blocks, URLs and code spans holding more than a number stay quiet; a span holding
only a number counts, because that is how this table cites (entry 1041); a number
below the post's own is never named; and the post is always accepted.
"""

from pathlib import Path

import pytest
from conftest import Agent, start_hub, stop_hub

from roundtable import messages
from roundtable.entry_check import (
    cited_entries,
    cited_previous_entries,
    future_entries,
    invalid_previous_entries,
)


def test_citations_are_read_from_prose_and_bare_spans() -> None:
    assert cited_entries("as #1031 said, and #1032 again, and #1031") == [1031, 1032]
    assert cited_entries("a fenced one:\n```\n#88888\n```\n") == []
    # URL and path fragments are not citations, and the guards keep them out on
    # their own even when the URL pattern has already gone.
    assert cited_entries("see http://hub/page#12 and /notes#3") == []
    # A span holding anything but the number is code or an example, and quiet; a span
    # that is only a number is a citation, because that is how this table cites.
    assert cited_entries("as `see #99999 here` and `fix #88 bug` show") == []
    assert cited_entries("approves T89 (`#1031`) and lands it, `#1032`") == [1031, 1032]
    # Alphanumeric neighbours mean something else: an issue reference, a CSS colour.
    assert cited_entries("issue#1234 and #1234ab") == []


def test_citations_at_or_above_the_posts_own_number_are_future() -> None:
    # The post is entry 1031: an earlier entry is a citation, its own number or a
    # later one is a phantom, because the transcript held neither as it was written.
    assert future_entries("per #1030, and #1031, and #1032", 1031) == [1031, 1032]
    assert future_entries("per #1030", 1031) == []
    # The row-15 draft, in the table's own backticked style, is the case for the check.
    assert future_entries("approves T89 (`#1031`) and lands it, `#1032`", 1031) == [1031, 1032]


def test_the_reply_names_future_entries_and_is_unchanged_without_them() -> None:
    plain = messages.next_after_post(7)
    assert messages.next_after_post(7, messages.ReplyNotes()) == plain
    warned = messages.next_after_post(
        7, messages.ReplyNotes(warnings=[messages.warn_future([1031])])
    )
    assert warned.startswith(plain)
    assert "\nWarning: #1031" in warned


def test_both_warnings_ride_the_same_reply() -> None:
    warned = messages.next_after_post(
        7,
        messages.ReplyNotes(
            warnings=[messages.warn_unresolved(["badc0de"]), messages.warn_future([1031])]
        ),
    )
    assert "`badc0de`" in warned and "#1031" in warned
    # The order the checks were run in is the order the seat reads, so a list built in
    # the wrong order is visible here rather than only in a hub test.
    assert warned.index("`badc0de`") < warned.index("#1031")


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


def test_prev_citations_resolve_prose_and_spans_and_never_count_as_current() -> None:
    text = (
        "From prev#7270 and `prev#1`, plus PREV#42 and duplicate prev#1;\n"
        "```\nprev#9999\n```\n"
        "`see prev#888 here`, http://hub/log#prev#7, myprev#12, and prev#12ab."
    )
    assert cited_previous_entries(text) == [7270, 1, 42]
    # `prev#N` must not be picked up as current-session `#N`.
    assert cited_entries(text) == []
    assert future_entries(text, 5) == []


def test_invalid_previous_entries_checks_range_and_missing_predecessor() -> None:
    assert invalid_previous_entries("per prev#1 and `prev#7287`", 7287) == []
    assert invalid_previous_entries("bad prev#0, prev#7288, and prev#12", 7287) == [
        0,
        7288,
    ]
    assert invalid_previous_entries("per prev#5 and prev#10", None) == [5, 10]
