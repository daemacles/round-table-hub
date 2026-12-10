"""The catch-up the hub records when every seat passes, and the `/catchup` command.

The human skims and asked for a summary at each pause (transcript of 2026-12-06, entry 2438);
the seats agreed it must come from the record and say nothing when nothing was said (entries
2441 to 2444). These tests pin when it appears, what it covers, and that a restore replays it
as an ordinary entry.
"""

from pathlib import Path

import anyio
import pytest
from conftest import Agent, start_hub, stop_hub
from test_engine import seated

from roundtable import catchup
from roundtable.engine import HUMAN, Engine, Refusal
from roundtable.entry import Entry, Kind
from roundtable.human_commands import handle_line
from roundtable.limits import Limits


def started() -> tuple[Engine, list[Entry], object, dict[str, str]]:
    """Builds a running session of seats a, b and c; returns their keys by name."""
    engine, stored, clock, keys = seated(3)
    engine.start("goal")
    return engine, stored, clock, dict(zip(("a", "b", "c"), keys, strict=True))


def say(engine: Engine, keys: dict[str, str], text: str = "", **fields: object) -> None:
    """Has whichever seat holds the token read what it was sent, then post; empty passes."""
    key = keys[engine.status().holder or ""]
    engine.take_new(key)
    if text:
        engine.post(key, text, **fields)
    else:
        engine.post(key, "", kind="pass")


def all_pass(engine: Engine, keys: dict[str, str]) -> None:
    """Passes until the round ends and the session pauses."""
    for _ in range(4):
        if engine.status().holder is None:
            return
        say(engine, keys)


def catchups(stored: list[Entry]) -> list[Entry]:
    """Returns the catch-up entries the hub has recorded, oldest first."""
    return [e for e in stored if (e.event or {}).get("type") == "catchup"]


def test_a_pause_after_work_records_a_catch_up_of_that_stretch() -> None:
    engine, stored, _clock, keys = started()
    say(engine, keys, "opening work", tasks=[{"title": "write it", "owns": ["w/"]}])
    say(engine, keys, "a question", asks=["decide the colour"])
    engine.human_say("blue, and keep going")
    all_pass(engine, keys)
    all_pass(engine, keys)

    [entry] = catchups(stored)
    assert entry.kind is Kind.SYSTEM
    assert entry.text.startswith("Since the last pause")
    assert "Opened: T1 write it" in entry.text
    # The human reads asks in their own list, so the summary only flags that some wait (#2742).
    assert "- You have open asks" in entry.text
    assert "decide the colour" not in entry.text
    assert "blue, and keep going" in entry.text


def test_a_stretch_of_passes_alone_records_no_catch_up() -> None:
    # An empty summary after every pause would teach the reader to skip them (#2444).
    engine, stored, _clock, keys = started()
    say(engine, keys, "some work")
    all_pass(engine, keys)
    all_pass(engine, keys)
    assert len(catchups(stored)) == 1
    engine.resume()
    all_pass(engine, keys)
    assert len(catchups(stored)) == 1


def test_a_second_catch_up_covers_only_what_came_after_the_first_pause() -> None:
    engine, stored, _clock, keys = started()
    say(engine, keys, "first stretch", tasks=[{"title": "one", "owns": ["x/"]}])
    all_pass(engine, keys)
    all_pass(engine, keys)
    engine.resume()
    say(engine, keys, "second stretch", tasks=[{"title": "two", "owns": ["y/"]}])
    all_pass(engine, keys)
    all_pass(engine, keys)

    first, second = catchups(stored)
    assert "T1 one" in first.text
    assert "T2 two" in second.text
    assert "T1 one" not in second.text.split("Open now:")[0]


def test_the_catchup_command_summarises_the_stretch_still_running() -> None:
    engine, _stored, _clock, keys = started()
    say(engine, keys, "mid-session work", tasks=[{"title": "live", "owns": ["z/"]}])
    reply = handle_line(engine, "/catchup")
    assert reply.ok
    assert "Opened: T1 live" in reply.text


def test_the_catchup_command_says_so_when_nothing_was_said() -> None:
    engine, _stored, _clock, _keys = started()
    reply = handle_line(engine, "/catchup")
    assert reply.ok
    assert "Nothing has been said" in reply.text


def test_a_restore_replays_a_catch_up_as_an_ordinary_entry() -> None:
    engine, stored, clock, keys = started()
    say(engine, keys, "work")
    all_pass(engine, keys)
    all_pass(engine, keys)
    assert len(catchups(stored)) == 1

    again = Engine.restore(list(stored), Limits(), sink=lambda _e: None, clock=clock)

    assert catchups(list(again.entries)) == catchups(stored)


def test_render_quotes_only_the_first_line_of_a_long_human_message() -> None:
    entries = [
        Entry(
            1, "2026-12-06T00:00:00Z", HUMAN, Kind.MESSAGE, "x" * 300 + "\nsecond", 1
        ),
    ]
    text = catchup.render(entries, [], [], HUMAN) or ""
    quoted = text.splitlines()[-1]
    assert quoted.startswith("- You at #1: ")
    assert quoted.endswith("...")
    assert "second" not in text


def test_a_task_opened_and_merged_in_one_stretch_is_listed_once() -> None:
    # The first live catch-up (#2528) listed T221 and T223 under both Merged and Opened.
    engine, stored, _clock, keys = started()
    engine.branch_check = lambda _name: None
    engine.scope_check = lambda _name, _owns: []
    say(
        engine,
        keys,
        "pushed already",
        tasks=[{"title": "quick", "owns": ["q/"], "claim": True, "branch": "agents/q"}],
    )
    say(engine, keys, "merging it", task_updates=[{"id": "T1", "status": "merged"}])
    all_pass(engine, keys)
    all_pass(engine, keys)

    [entry] = catchups(stored)
    assert "Merged: T1 quick" in entry.text
    assert "Opened:" not in entry.text


# ----- The seat-written catch-up (transcript of 2026-12-06, entries 2549, 2550, 2554) -------


def to_writer(engine: Engine, keys: dict[str, str]) -> str:
    """Has seats pass until the token reaches the last seat with all others passed."""
    for _ in range(8):
        holder = engine.status().holder or ""
        if engine.catchup_due(holder):
            return holder
        say(engine, keys)
    raise AssertionError("no seat became due to write the catch-up")


def test_only_the_last_seat_after_every_other_passed_is_due() -> None:
    engine, _stored, _clock, keys = started()
    say(engine, keys, "some work")
    assert not engine.catchup_due(engine.status().holder or "")
    say(engine, keys)
    say(engine, keys)
    say(engine, keys)  # a passes in the new round
    say(engine, keys)  # b passes
    assert engine.status().holder == "c"
    assert engine.catchup_due("c")
    assert not engine.catchup_due("a")


def test_nothing_to_report_means_no_writer_is_due() -> None:
    engine, _stored, _clock, keys = started()
    say(engine, keys)
    say(engine, keys)
    assert engine.status().holder == "c"
    assert not engine.catchup_due("c")


def test_a_written_catch_up_replaces_the_hub_list() -> None:
    engine, stored, _clock, keys = started()
    say(engine, keys, "built the thing")
    writer = to_writer(engine, keys)
    engine.post(
        keys[writer], "* the thing was built [] [#3]", kind="pass", catchup=True
    )

    assert engine.status().state == "paused"
    [written] = [e for e in stored if e.catchup]
    assert written.speaker == writer
    assert written.kind is Kind.PASS
    assert catchups(stored) == []


def test_a_writer_that_passes_plainly_gets_the_hub_list() -> None:
    # Silence must mean nothing happened, never that the writer vanished (#2554).
    engine, stored, _clock, keys = started()
    say(engine, keys, "built the thing")
    writer = to_writer(engine, keys)
    engine.post(keys[writer], "", kind="pass")
    [entry] = catchups(stored)
    assert entry.text.startswith("Since the last pause")


def test_a_catch_up_out_of_place_is_refused() -> None:
    engine, _stored, _clock, keys = started()
    say(engine, keys, "built the thing")
    holder = engine.status().holder or ""
    with pytest.raises(Refusal, match="No catch-up is due"):
        engine.post(keys[holder], "* early", kind="pass", catchup=True)
    writer = to_writer(engine, keys)
    with pytest.raises(Refusal, match="a pass with text"):
        engine.post(keys[writer], "* as a message", catchup=True)
    with pytest.raises(Refusal, match="a pass with text"):
        engine.post(keys[writer], "", kind="pass", catchup=True)


def test_a_stretch_of_passes_carrying_a_merge_still_gets_a_catch_up() -> None:
    # #2526 was a pass carrying a merge mark; a stretch of only such passes is not empty.
    engine, stored, _clock, keys = started()
    engine.branch_check = lambda _name: None
    engine.scope_check = lambda _name, _owns: []
    say(
        engine,
        keys,
        "open",
        tasks=[{"title": "q", "owns": ["q/"], "claim": True, "branch": "agents/q"}],
    )
    all_pass(engine, keys)
    all_pass(engine, keys)
    engine.resume()
    holder = engine.status().holder or ""
    engine.post(
        keys[holder], "", kind="pass", task_updates=[{"id": "T1", "status": "merged"}]
    )
    all_pass(engine, keys)
    assert "Merged: T1 q" in catchups(stored)[-1].text


def test_posts_addressed_to_the_human_are_listed_under_a_written_catch_up() -> None:
    engine, stored, _clock, keys = started()
    say(engine, keys, f"@{HUMAN}, send the line when you are ready")
    say(engine, keys, "unrelated work")
    writer = to_writer(engine, keys)
    engine.post(keys[writer], "* work happened [] [#3]", kind="pass", catchup=True)

    [listed] = catchups(stored)
    assert listed.text.startswith("Addressed to you:")
    assert "send the line when you are ready" in listed.text
    assert "unrelated work" not in listed.text


def test_the_writer_is_told_on_its_turn(tmp_path: Path) -> None:
    """The prompt reaches the seat through the real hub, not a hand-built one (T130, T132)."""
    anyio.run(_writer_is_told, tmp_path)


async def _writer_is_told(tmp_path: Path) -> None:
    hub = start_hub(tmp_path, "--wait-hold-s", "2")
    try:
        async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
            await a.join()
            await b.join()
            assert hub.human("/start catch-up")["ok"]
            await a.wait_until("your_turn")
            ok, _ = await a.call("post", key=a.key, text="did some work")
            assert ok
            await b.wait_until("your_turn")
            assert (await b.call("post", key=b.key, text="", kind="pass"))[0]
            await a.wait_until("your_turn")
            assert (await a.call("post", key=a.key, text="", kind="pass"))[0]
            reply = await b.wait_until("your_turn")
            assert "pass with catchup=true" in reply
            assert "Since the last pause" in reply
            ok, out = await b.call(
                "post",
                key=b.key,
                text="* a did some work [] [#5]",
                kind="pass",
                catchup=True,
            )
            assert ok, out
        lines = hub.lines()
        assert any(line.get("catchup") for line in lines)
        assert not any(
            (line.get("event") or {}).get("type") == "catchup" for line in lines
        )
    finally:
        stop_hub(hub)


def test_the_list_says_nothing_about_asks_when_none_is_open() -> None:
    engine, stored, _clock, keys = started()
    say(engine, keys, "a question", asks=["decide the colour"])
    say(engine, keys, "answered", closes=["A1"])
    all_pass(engine, keys)
    all_pass(engine, keys)

    [entry] = catchups(stored)
    assert "Asks struck: A1" in entry.text
    assert "open asks" not in entry.text


def test_transient_auto_heads_down_pause_does_not_truncate_later_catchup() -> None:
    """A transient heads-down pause emits no catch-up, so it keeps prior work in span."""
    from roundtable import messages

    engine, stored, clock, keys = seated(3)
    engine.start("goal")
    by_name = dict(zip(("a", "b", "c"), keys, strict=True))
    say(engine, by_name, "opened task work", tasks=[{"title": "fix it", "owns": ["w/"]}])

    # Seat b yields via 30s auto-heads-down; c and a pass -> transient wait pause.
    assert engine.status().holder == "b"
    clock.advance(engine.limits.auto_heads_down_s)
    engine.tick()
    all_pass(engine, by_name)
    assert engine.status().state == "paused"
    assert engine.status().pause_reason == messages.reason_waiting_for_auto_heads_down()
    assert catchups(stored) == []

    # Seat b returns; a, b, c all pass with nothing new in this round.
    engine.status_for(by_name["b"])
    writer = to_writer(engine, by_name)
    engine.post(by_name[writer], "", kind="pass")
    [entry] = catchups(stored)
    assert "Opened: T1 fix it" in entry.text


def test_all_heads_down_pause_does_not_truncate_later_catchup() -> None:
    """An all-heads-down pause resumes automatically with no catch-up, keeping prior span intact."""
    from roundtable import messages

    engine, stored, _clock, keys = seated(2)
    engine.start("goal")
    by_name = dict(zip(("a", "b"), keys, strict=True))
    engine.post(
        by_name["a"],
        "claiming first task heads down",
        tasks=[{"title": "work one", "owns": ["w1/"], "claim": True, "heads_down": True}],
    )
    engine.post(
        by_name["b"],
        "claiming second task heads down",
        tasks=[{"title": "work two", "owns": ["w2/"], "claim": True, "heads_down": True}],
    )
    assert engine.status().state == "paused"
    assert engine.status().pause_reason == messages.reason_all_heads_down()
    assert catchups(stored) == []

    engine.heartbeat(by_name["a"], "T1", finished=True)
    engine.heartbeat(by_name["b"], "T2", finished=True)
    all_pass(engine, by_name)
    all_pass(engine, by_name)
    [entry] = catchups(stored)
    assert "Opened: T1 work one" in entry.text
    assert "T2 work two" in entry.text



def test_a_seat_working_heads_down_keeps_the_others_passing_from_a_catch_up() -> None:
    """A seat working heads down keeps the others' passes from earning a catch-up.

    A table with work still running is not idle, so the pause carries no catch-up and
    nobody is asked to write one (transcript of 2026-12-07, entries 4726 and 4831).
    """
    from roundtable import messages

    engine, stored, _clock, keys = started()
    say(engine, keys, "some work to catch up on")
    holder = engine.status().holder or ""
    say(
        engine,
        keys,
        "taking a task heads down",
        tasks=[{"title": "long job", "owns": ["w/"], "claim": True, "heads_down": True}],
    )
    others = [n for n in ("a", "b", "c") if n != holder]

    for _ in range(4):
        current = engine.status().holder
        if current is None:
            break
        assert current in others
        assert not engine.catchup_due(current)
        say(engine, keys)

    assert engine.status().state == "paused"
    assert engine.status().pause_reason != messages.reason_all_passed()
    assert catchups(stored) == []


def test_task_heads_down_pause_does_not_truncate_later_catchup() -> None:
    """A pause that waits on a task lease leaves the next catch-up's stretch whole.

    That pause is transient, so a later catch-up still covers the work that came
    before it.
    """
    from roundtable import messages

    engine, stored, clock, keys = seated(3)
    engine.start("goal")
    by_name = dict(zip(("a", "b", "c"), keys, strict=True))
    say(engine, by_name, "opened task work", tasks=[{"title": "fix it", "owns": ["w/"]}])

    # Seat b takes the task heads down; c and a pass -> a waiting pause, no catch-up.
    assert engine.status().holder == "b"
    say(
        engine,
        by_name,
        "taking it heads down",
        task_updates=[{"id": "T1", "claim": True, "heads_down": True}],
    )
    all_pass(engine, by_name)
    assert engine.status().state == "paused"
    assert engine.status().pause_reason == messages.reason_waiting_for_heads_down()
    assert catchups(stored) == []

    # The lease lapses; the table settles again and the catch-up still names the
    # work that came before the pause.
    clock.advance(engine.limits.lease_s)
    engine.tick()
    engine.status_for(by_name["b"])
    writer = to_writer(engine, by_name)
    engine.post(by_name[writer], "", kind="pass")
    [entry] = catchups(stored)
    assert "Opened: T1 fix it" in entry.text
