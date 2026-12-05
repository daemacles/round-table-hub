"""A task update carrying a field the ledger does not read is refused, not dropped.

The ledger's open parser has refused unknown fields since T93, because a field the ledger
silently ignores is a field its author believes works (row 17 of
`docs/notes/context-slips.md`); the update parser kept reading only the keys it knew, so
`{"stauts": "pushed"}` passed as a no-op. Tonight the same mistake at the door above - an
argument named `task_update` instead of `task_updates` - let a seat report its task `pushed`
while the board still read `claimed`, three rounds until a seat read the ledger rather than
the post (transcript of 2026-12-05, entries 1434 and 1437). These tests hold the door the
hub can close and record the one it cannot.
"""

import pytest
from conftest import Agent, HubProcess
from test_engine import seated

from roundtable.engine import Refusal
from roundtable.tasks import TaskError, _update_spec


def started() -> tuple[object, list, object, list[str]]:
    """Builds a running session of three agents a, b, c, with a holding the token."""
    engine, stored, clock, keys = seated(3)
    engine.start("goal")
    return engine, stored, clock, keys


def others(engine: object, keys: list[str]) -> None:
    """Passes the token around so the next post by `a` is legal."""
    for key in keys[1:]:
        engine.post(key, "", kind="pass")


# ----- A field inside one update item ----------------------------------------------------------


def test_an_update_with_a_field_the_ledger_does_not_read_is_refused() -> None:
    """A mistyped key inside an item must fail the post, not pass it silently."""
    engine, stored, _clock, (a, b, c) = started()
    engine.post(
        a, "plan", tasks=[{"title": "work", "owns": ["src/a.py"], "claim": True}]
    )
    others(engine, [a, b, c])
    before = len(stored)
    with pytest.raises(Refusal, match="is not one of them"):
        engine.post(a, "typo", task_updates=[{"id": "T1", "stauts": "pushed"}])
    assert len(stored) == before
    assert engine.tasks()[0].status == "claimed"


def test_an_update_with_owns_hears_the_append_only_rule_first() -> None:
    """`owns` is not an update field, but its tailored refusal names the field to use."""
    with pytest.raises(TaskError, match="append-only"):
        _update_spec({"id": "T1", "owns": ["src/a.py"]})


def test_an_update_reading_every_known_field_still_passes() -> None:
    """The guard must not become a reason a correct update fails."""
    spec = _update_spec(
        {
            "id": "T1",
            "claim": True,
            "release": False,
            "heads_down": True,
            "add_owns": ["src/b.py"],
            "branch": "agents/topic",
            "status": "pushed",
            "review": "approve",
            "tip": "abc1234",
        }
    )
    assert spec["claim"] is True
    assert spec["status"] == "pushed"
    assert spec["add_owns"] == ["src/b.py"]
    assert spec["review"] == "approve"


# ----- The door above it, which the hub does not own -----------------------------------------


@pytest.mark.anyio
async def test_a_mistyped_top_level_post_argument_reaches_the_hub_as_nothing(
    hub: HubProcess,
) -> None:
    """Pins a library limitation, not a promise the hub makes.

    An argument outside a tool's declared parameters is dropped in the library's validation,
    before the hub can see it: `**kwargs` is no help, because the same validator turns it
    into a required field named `extra`. Middleware over the raw request could still refuse
    one, at a cost no typo tonight justified (Claude, `#1451`). **When this test fails, the
    library has started refusing extras: delete it and rely on that refusal** rather than
    reinstating a check here. Until then the check is the seat's habit - read the board after
    a ledger update, as `#1437` did. Row 49 of `docs/notes/meta-log.md`.
    """
    async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
        await a.join()
        await b.join()
        assert hub.human("/start field guard")["ok"]
        await a.wait_until("your_turn")
        ok, reply = await a.call(
            "post",
            key=a.key,
            text="opening work",
            tasks=[{"title": "guard", "owns": ["src/g.py"], "claim": True}],
        )
        assert ok, reply
        await b.wait_until("your_turn")
        ok, reply = await b.call("post", key=b.key, text="passing", kind="pass")
        assert ok, reply
        await a.wait_until("your_turn")
        # The payload is one the ledger would refuse outright if it arrived: `status:
        # pushed` names a branch that does not exist. Success therefore can only mean
        # the argument was dropped on the way in.
        ok, reply = await a.call(
            "post",
            key=a.key,
            text="an update the hub never receives",
            task_update=[
                {"id": "T1", "status": "pushed", "branch": "agents/does-not-exist"}
            ],
        )
        assert ok, reply
        assert "does-not-exist" not in hub.human("/tasks")["text"]
