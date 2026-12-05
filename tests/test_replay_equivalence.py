"""Replay equivalence: a restored engine must hold the state the live one held.

The engine changes its own state through live calls, and rebuilds it on restore
through a separate pass over the transcript's events; asks and tasks share one
`apply(entry)` for both (docs/changes/refactor-brief-1.md, "The one new
finding"). These tests drive a live engine, restore a second one from the same
transcript at each checkpoint, and compare the state that is meant to survive.
They are the scaffolding that makes extracting reducers from `Engine` safe
(brief, step 0.1).

What a restore deliberately does not keep is left out of the comparison: it
reopens the session paused with no token holder, appends its own reopening
entry, and forgets which agents were connected, so those fields differ by
design. Everything else must match.
"""

from dataclasses import asdict
from typing import Any

import pytest
from test_engine import FakeClock
from test_tasks import claim_heads_down, started

from roundtable.engine import Engine
from roundtable.entry import Entry
from roundtable.limits import Limits

# Roster fields that describe a live connection, which a restore starts without.
_CONNECTION_FIELDS = ("claimed", "last_seen", "timed_out")


def durable(engine: Engine, names: tuple[str, ...]) -> dict[str, Any]:
    """Returns the part of an engine's state a restore is meant to rebuild.

    Args:
        engine: The engine to read.
        names: The seat names whose heads-down leases to include.
    """
    status = asdict(engine.status())
    for key in ("state", "holder", "deadline", "pause_reason", "last_seq"):
        status.pop(key)
    status["roster"] = [
        {k: v for k, v in seat.items() if k not in _CONNECTION_FIELDS}
        for seat in status["roster"]
    ]
    status["leases"] = {name: engine.heads_down_until(name) for name in names}
    return status


def restored(stored: list[Entry], clock: FakeClock) -> Engine:
    """Restores a second engine from a copy of the live engine's transcript."""
    return Engine.restore(list(stored), Limits(), sink=lambda _e: None, clock=clock)


def without_leases(state: dict[str, Any]) -> dict[str, Any]:
    """Drops every lease field and the open restart vote.

    Both are pinned by their own expected-failure tests below, so this
    comparison covers everything else.
    """
    state = dict(state)
    state.pop("leases")
    state.pop("restart")
    state["roster"] = [
        {k: v for k, v in seat.items() if k != "heads_down_until"}
        for seat in state["roster"]
    ]
    state["tasks"] = [
        {k: v for k, v in task.items() if k != "heads_down_until"}
        for task in state["tasks"]
    ]
    return state


def test_a_restore_rebuilds_rounds_seats_asks_and_tasks() -> None:
    # Each checkpoint exercises one more kind of event; a restore at any of
    # them must agree with the live engine on everything meant to survive.
    engine, stored, clock, (a, b, c) = started(lease_s=600)
    names = ("a", "b", "c")

    def check(label: str) -> None:
        live = without_leases(durable(engine, names))
        again = without_leases(durable(restored(stored, clock), names))
        assert again == live, label

    check("started")
    engine.post(a, "a speaks", asks=["decide the colour"])
    check("a post that opens an ask")
    engine.post(b, "", kind="pass")
    check("a pass")
    engine.post(c, "c opens work", tasks=[{"title": "work", "owns": ["w/"]}])
    check("a post that opens a task")
    engine.post(a, "a claims it", task_updates=[{"id": "T1", "claim": True}])
    check("a claim")
    engine.post(b, "b proposes", restart="propose")
    check("an open restart proposal")
    engine.post(c, "c objects", restart="object")
    check("a cancelled proposal")
    engine.close_ask("A1")
    check("a closed ask")
    engine.post(a, "", kind="pass", done=True)
    engine.post(b, "", kind="pass", done=True)
    engine.post(c, "", kind="pass", done=True)
    check("a round that ends in a pause")


@pytest.mark.xfail(
    strict=True,
    reason=(
        "Leases come back only from an agreed restart's snapshot, not from the "
        "heads_down events the transcript holds; step 2 of "
        "docs/changes/refactor-brief-1.md fixes this, and the strict marker then "
        "fails the suite until it is removed."
    ),
)
def test_a_restore_without_an_agreed_restart_keeps_a_running_lease() -> None:
    # A hub that stops without a vote, such as a crash, must come back with the
    # heads-down spell the transcript says is still running.
    engine, stored, clock, (a, _b, _c) = started(lease_s=600)
    claim_heads_down(engine, a)
    assert engine.heads_down_until("a") is not None

    again = restored(stored, clock)

    assert again.heads_down_until("a") == engine.heads_down_until("a")


@pytest.mark.xfail(
    strict=True,
    reason=(
        "An open restart vote is not rebuilt on restore, and no spec says "
        "whether it should survive a stop nobody agreed to; step 2 settles it "
        "with the restart reducer, and the strict marker then fails the suite "
        "until it is removed or the test is changed to the decided behaviour."
    ),
)
def test_a_restore_without_an_agreed_restart_keeps_an_open_restart_vote() -> None:
    # The transcript records the proposal; a hub that stops before the vote
    # finishes comes back with no proposal open.
    engine, stored, clock, (a, _b, _c) = started()
    engine.post(a, "a proposes", restart="propose")
    assert engine.restart_proposal() is not None

    again = restored(stored, clock)

    assert again.restart_proposal() == engine.restart_proposal()
