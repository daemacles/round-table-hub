"""Tests for the warning a post's reply gives when the post runs long.

Posts grew by carrying check output and narration that git, the ledger and a
rerun already hold (transcript entries 1634 to 1653). The agreed check warns,
never refuses, above `WARN_CHARS`, and names which kind of text to cut. The
invariants: a post at the mark is quiet; a long post made of check lines is told
so; a long post made of prose is pointed at the commit message; and the post is
always accepted.
"""

from pathlib import Path

import pytest
from conftest import Agent, start_hub, stop_hub

from roundtable.length_check import WARN_CHARS, check_output_chars, long_post_warning

CHECK_LINE = "- `uv run pytest -q -n 12 --dist worksteal`: 454 passed in 21.41s\n"


def test_a_post_at_the_mark_draws_no_warning() -> None:
    assert long_post_warning("x" * WARN_CHARS) is None


def test_a_long_post_of_check_lines_is_told_to_give_failures_only() -> None:
    text = "Verdict: approve.\n" + CHECK_LINE * 60
    warning = long_post_warning(text)
    assert warning is not None
    assert f"{check_output_chars(text):,} of them are check-output lines" in warning


def test_a_long_post_of_prose_is_pointed_at_the_commit_message() -> None:
    warning = long_post_warning("The design argument, at length. " * 100)
    assert warning is not None
    assert "commit message" in warning
    assert "check-output" not in warning


def test_only_lines_reporting_a_check_count_as_check_output() -> None:
    assert check_output_chars("All checks passed!\nthe fix reads ids once") == len(
        "All checks passed!"
    )


@pytest.mark.anyio
async def test_a_long_post_is_accepted_with_a_warning(tmp_path: Path) -> None:
    # Through a real hub: the long post goes in and its reply names the length;
    # a short one gets no warning at all.
    hub = start_hub(tmp_path, "--wait-hold-s", "2")
    try:
        async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
            await a.join()
            await b.join()
            assert hub.human("/start long")["ok"]
            await a.wait_until("your_turn")
            ok, reply = await a.call(
                "post", key=a.key, text="Verdict: approve.\n" + CHECK_LINE * 60, done=True
            )
            assert ok, reply
            assert "Posted as entry" in reply
            assert f"over the {WARN_CHARS:,} mark" in reply
            await b.wait_until("your_turn")
            ok, quiet = await b.call("post", key=b.key, text="approve at the tip", done=True)
            assert ok, quiet
            assert "Warning" not in quiet
    finally:
        stop_hub(hub)
