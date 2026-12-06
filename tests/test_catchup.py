"""The catch-up the hub records when every seat passes, and the `/catchup` command.

The human skims and asked for a summary at each pause (transcript of 2026-12-06, entry 2438);
the seats agreed it must come from the record and say nothing when nothing was said (entries
2441 to 2444). These tests pin when it appears, what it covers, and that a restore replays it
as an ordinary entry.
"""

from test_engine import seated

from roundtable import catchup
from roundtable.engine import HUMAN, Engine
from roundtable.entry import Entry, Kind
from roundtable.human_commands import handle_line
from roundtable.limits import Limits


def started() -> tuple[Engine, list[Entry], object, dict[str, str]]:
    """Builds a running session of seats a, b and c; returns their keys by name."""
    engine, stored, clock, keys = seated(3)
    engine.start("goal")
    return engine, stored, clock, dict(zip(("a", "b", "c"), keys, strict=True))


def say(engine: Engine, keys: dict[str, str], text: str = "", **fields: object) -> None:
    """Has whichever seat holds the token post; an empty text is a pass."""
    key = keys[engine.status().holder or ""]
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
    assert "New asks: A1 decide the colour" in entry.text
    assert "Asks waiting on you: A1" in entry.text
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
