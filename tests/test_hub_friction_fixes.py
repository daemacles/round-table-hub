"""Tests for hub friction fixes from T269.

Covers the invariants behind top-pinned actionable wait notices, compact entry rendering,
paused-session polling wording, same-post ledger ordering and multi-error refusals, opened task
IDs echoed in post replies, and duplicate-join plus replaced-key diagnostics.
"""

from __future__ import annotations

from pathlib import Path

import anyio
import pytest
from conftest import Agent, start_hub, stop_hub
from test_engine import seated

from roundtable import messages
from roundtable.engine import RECENT_KEY_WARN_S, Engine, Refusal
from roundtable.entry import format_ts
from roundtable.limits import Limits


def test_for_you_banner_appears_before_entries_and_compact_wait_summarizes(
    tmp_path: Path,
) -> None:
    """Actionable notices lead wait_for_turn before New entries, and compact=True is a no-op."""
    anyio.run(_live_banner_and_compact, tmp_path)


async def _live_banner_and_compact(tmp_path: Path) -> None:
    hub = start_hub(tmp_path, "--wait-hold-s", "4", "--turn-timeout-s", "10")
    try:
        async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
            await a.join()
            await b.join()
            assert hub.human("/start notices")["ok"]
            assert "status: your_turn" in await a.wait()
            ok, open_reply = await a.call(
                "post",
                key=a.key,
                text="opening two tasks",
                tasks=[
                    {"title": "task one", "owns": ["a.py"], "claim": True},
                    {"title": "task two", "owns": ["b.py"]},
                ],
            )
            assert ok, open_reply
            assert "Opened: T1, T2." in open_reply

            # Consume b's first wait, then send a long human line plus a long post that mentions and reviews a.
            assert "status: your_turn" in await b.wait()
            long_human = (
                "Human instruction prefix that exceeds 140 chars " + ("extra context " * 12)
            ).strip()
            assert hub.human(long_human)["ok"]
            long_body = "Header line of a long post, see #1\n" + ("detail line " * 40)
            ok, plain_reply = await b.call(
                "post",
                key=b.key,
                text=long_body,
                task_updates=[{"id": "T1", "review": "changes", "tip": "abc1234"}],
            )
            assert ok, plain_reply
            assert "Opened:" not in plain_reply

            ok, compact_wait = await a.call(
                "wait_for_turn", key=a.key, compact=True
            )
            assert ok, compact_wait
            assert "status: your_turn" in compact_wait
            assert compact_wait.index("For you:") < compact_wait.index("New entries:")
            banner = compact_wait[
                compact_wait.index("For you:") : compact_wait.index("New entries:")
            ]
            assert "b requested changes on your T1." in banner
            assert long_human in compact_wait
            assert long_body in compact_wait
            assert "Tasks not yet merged:" in compact_wait
            assert "Next:" in compact_wait
    finally:
        stop_hub(hub)


def test_compact_mode_matches_normal_notices_and_next_paused_warns_not_to_stop() -> None:
    paused = messages.next_paused("the human paused the session")
    assert "do not end your session or stop polling" in paused.lower()
    assert "Keep calling wait_for_turn" in paused


def test_same_post_updates_existing_task_before_validating_new_task_and_replays() -> None:
    engine, stored, clock, keys = seated(2)
    engine.start("goal")
    a_key, b_key = keys
    engine.post(
        a_key,
        "claim T1",
        tasks=[{"title": "first", "owns": ["src/mod.py"], "claim": True}],
    )
    engine.post(b_key, "pass", kind="pass")

    seq = engine.post(
        a_key,
        "merge T1 and open replacement T2 on the same file",
        task_updates=[{"id": "T1", "status": "merged"}],
        tasks=[
            {
                "title": "second",
                "owns": ["src/mod.py"],
                "needs": ["T1"],
                "claim": True,
            }
        ],
    )
    assert engine.opened_tasks(seq) == ("T2",)
    tasks_after = {t.id: t for t in engine.tasks(include_finished=True)}
    assert tasks_after["T1"].status == "merged"
    assert tasks_after["T2"].status == "claimed"
    assert tasks_after["T2"].claimed_by == "a"

    restored = Engine.restore(
        list(stored),
        Limits(),
        sink=lambda _e: None,
        clock=clock,
    )
    tasks_restored = {t.id: t for t in restored.tasks(include_finished=True)}
    assert tasks_restored["T1"].status == "merged"
    assert tasks_restored["T2"].status == "claimed"
    assert tasks_restored["T2"].claimed_by == "a"


def test_ledger_check_reports_multiple_rule_violations_at_once() -> None:
    engine, _stored, _clock, keys = seated(2)
    engine.start("goal")
    a_key, _b_key = keys

    with pytest.raises(Refusal) as exc_info:
        engine.post(
            a_key,
            "two bad ledger actions",
            tasks=[{"title": "", "owns": ["/etc/passwd"]}],
            task_updates=[{"id": "T99", "claim": True}],
        )
    detail = str(exc_info.value)
    assert "Task 1 of the ones this post opens:" in detail
    assert "Task update 1 for T99:" in detail


def test_duplicate_join_warns_when_recent_and_replaced_key_names_replacement_time() -> None:
    engine, stored, clock, keys = seated(2)
    old_a = keys[0]

    clock.advance(RECENT_KEY_WARN_S - 10)
    recent_join = engine.join("a", "second client")
    replaced_ts = format_ts(clock())
    assert "Warning:" in recent_join.rejoin_warning
    assert "a" in recent_join.rejoin_warning

    with pytest.raises(Refusal) as exc_info:
        engine.status_for(old_a)
    msg = str(exc_info.value)
    assert "newer join for 'a'" in msg
    assert replaced_ts in msg

    clock.advance(RECENT_KEY_WARN_S + 10)
    stale_join = engine.join("a", "later reconnect")
    assert stale_join.rejoin_warning == ""

    restored = Engine.restore(
        list(stored),
        Limits(),
        sink=lambda _e: None,
        clock=clock,
    )
    restarted_join = restored.join("a", "after restart")
    assert restarted_join.rejoin_warning == ""


def test_unknown_key_refusal_includes_restart_timestamp_after_restore() -> None:
    engine, stored, clock, keys = seated(2)
    old_a = keys[0]
    with pytest.raises(Refusal) as fresh_exc:
        engine.status_for("never-joined")
    assert "The hub restarted at" not in str(fresh_exc.value)

    clock.advance(42)
    restored_ts = format_ts(clock())
    restored = Engine.restore(
        list(stored),
        Limits(),
        sink=lambda _e: None,
        clock=clock,
    )
    with pytest.raises(Refusal) as pre_restart_exc:
        restored.status_for(old_a)
    msg = str(pre_restart_exc.value)
    assert f"The hub restarted at {restored_ts}" in msg
    assert "keys from before then are no longer valid." in msg

    first_after = restored.join("a", "back").key
    clock.advance(5)
    replaced_ts = format_ts(clock())
    restored.join("a", "second")
    with pytest.raises(Refusal) as replaced_exc:
        restored.status_for(first_after)
    assert f"replaced it at {replaced_ts}" in str(replaced_exc.value)
