"""Tests for the warning a post's reply gives when the post runs long.

Posts grew by carrying check output and narration that git, the ledger and a
rerun already hold (transcript entries 1634 to 1653). The agreed check warns,
never refuses, on a task post above `WARN_CHARS`, and names which kind of text to
cut; discussion is never warned (entries 1718 to 1721). The invariants: a post at
the mark is quiet; a long task post made of check lines is told so; a long task
post made of prose is pointed at the commit message; a long discussion post, or
one carrying only asks, is quiet; every reply names the post's length (entry
1829); a long task post also puts a note in the transcript that the next seat
reads, while a quiet post leaves none (entry 1779); and the post is always
accepted.
"""

from pathlib import Path

import pytest
from conftest import Agent, start_hub, stop_hub

from roundtable import transcript as transcript_mod
from roundtable.engine import Engine
from roundtable.length_check import (
    WARN_CHARS,
    check_output_chars,
    long_post_note,
    long_post_warning,
)
from roundtable.limits import Limits

CHECK_LINE = "- `uv run pytest -q -n 12 --dist worksteal`: 454 passed in 21.41s\n"


def test_a_post_at_the_mark_draws_no_warning() -> None:
    assert long_post_warning("x" * WARN_CHARS, task_post=True) is None


def test_a_long_post_of_check_lines_is_told_to_give_failures_only() -> None:
    text = "Verdict: approve.\n" + CHECK_LINE * 60
    warning = long_post_warning(text, task_post=True)
    assert warning is not None
    assert f"{check_output_chars(text):,} of them are check-output lines" in warning


def test_a_long_post_of_prose_is_pointed_at_the_commit_message() -> None:
    warning = long_post_warning("The design argument, at length. " * 100, task_post=True)
    assert warning is not None
    assert "commit message" in warning
    assert "check-output" not in warning


def test_a_long_discussion_post_draws_no_warning() -> None:
    assert long_post_warning("Thinking it through, at length. " * 100, task_post=False) is None


def test_the_note_names_seat_entry_and_kind_and_follows_the_warning() -> None:
    long_checks = "Verdict: approve.\n" + CHECK_LINE * 60
    note = long_post_note("Gemini", 42, long_checks, task_post=True)
    assert note is not None
    assert note.startswith("Gemini's task post #42 is ")
    assert "mostly check output" in note
    assert long_post_note("Gemini", 42, long_checks, task_post=False) is None
    assert long_post_note("Gemini", 42, "short", task_post=True) is None


def test_only_lines_reporting_a_check_count_as_check_output() -> None:
    assert check_output_chars("All checks passed!\nthe fix reads ids once") == len(
        "All checks passed!"
    )


@pytest.mark.anyio
async def test_a_long_task_post_is_warned_and_a_long_discussion_post_is_not(tmp_path: Path) -> None:
    # Through a real hub: a long task post goes in and its reply names the length;
    # a long post carrying only an ask is discussion and gets no warning at all.
    hub = start_hub(tmp_path, "--wait-hold-s", "2")
    try:
        async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
            await a.join()
            await b.join()
            assert hub.human("/start long")["ok"]
            await a.wait_until("your_turn")
            long_task = "Verdict: approve.\n" + CHECK_LINE * 60
            ok, reply = await a.call(
                "post",
                key=a.key,
                text=long_task,
                tasks=[{"title": "a task", "owns": ["src/x.py"]}],
            )
            assert ok, reply
            # Every accepted post reports its own length, warned or not (entry 1829).
            assert f"({len(long_task):,} characters)" in reply
            assert f"over the {WARN_CHARS:,} mark" in reply
            seen_by_b = await b.wait_until("your_turn")
            assert "a's task post #" in seen_by_b, seen_by_b
            discussion = "Thinking it through, at length. " * 100
            ok, quiet = await b.call(
                "post",
                key=b.key,
                text=discussion,
                asks=["decide the colour"],
            )
            assert ok, quiet
            assert "Warning" not in quiet
            assert f"({len(discussion):,} characters)" in quiet
            seen_by_a = await a.wait_until("your_turn")
            assert "b's task post" not in seen_by_a, seen_by_a
    finally:
        stop_hub(hub)
    # The note is an ordinary hub event: a restart replays the transcript holding it.
    (path,) = tmp_path.glob("**/*.jsonl")
    entries = transcript_mod.load(path)
    assert any((e.event or {}).get("type") == "long_post" for e in entries)
    Engine.restore(entries, Limits(), sink=lambda _e: None, clock=lambda: 0.0)
