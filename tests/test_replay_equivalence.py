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
design. It also cancels an open restart vote on the record, so the vote is
compared through a fresh replay of the same entries. Everything else must match.
"""

from dataclasses import asdict
from typing import Any

from test_engine import FakeClock
from test_tasks import claim_heads_down, started

from roundtable import restart_vote as rv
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
    # The round tally has no public view; the round-end rules read it, so it is compared
    # directly.
    tally = engine._tally
    status["tally"] = {
        "round": tally.round,
        "passed": sorted(tally.passed),
        "done": sorted(tally.done),
        "took_turn": sorted(tally.took_turn),
    }
    return status


def restored(stored: list[Entry], clock: FakeClock) -> Engine:
    """Restores a second engine from a copy of the live engine's transcript."""
    return Engine.restore(list(stored), Limits(), sink=lambda _e: None, clock=clock)


def replayed_vote(stored: list[Entry]) -> dict[str, Any] | None:
    """Replays a transcript into a fresh vote book; returns the open vote as the engine shows it."""
    book = rv.VoteBook()
    for entry in stored:
        book.apply(entry)
    p = book.proposal
    if p is None:
        return None
    return {"by": p.by, "seq": p.seq, "reason": p.reason, "accepted": sorted(p.accepted)}


def keys_of(engine: Engine, a: str, b: str, c: str) -> str:
    """Returns the key of whichever of the three seats holds the token."""
    return {"a": a, "b": b, "c": c}[engine.status().holder or ""]


def test_a_restore_rebuilds_rounds_seats_asks_tasks_and_leases() -> None:
    # Each checkpoint exercises one more kind of event; a restore at any of
    # them must agree with the live engine on everything meant to survive.
    engine, stored, clock, (a, b, c) = started(lease_s=600)
    names = ("a", "b", "c")

    def check(label: str) -> None:
        live = durable(engine, names)
        again = durable(restored(stored, clock), names)
        # A restore cancels an open vote on purpose (the test below), so the vote is
        # compared through a replay of the same entries into a fresh book.
        vote = live.pop("restart")
        again.pop("restart")
        if vote is not None:
            # Who is still waited for depends on who is connected, not on the record.
            vote = {k: v for k, v in vote.items() if k != "waiting"}
        assert again == live, label
        assert replayed_vote(stored) == vote, label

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
    engine.post(keys_of(engine, a, b, c), "", kind="pass")
    check("a pass mid-round")
    # A human message typed during a turn waits in memory for the turn to end, so the
    # comparison is made once the next post has recorded it.
    engine.human_say("keep going")
    engine.post(keys_of(engine, a, b, c), "after the human")
    check("a human message after a pass")
    clock.advance(Limits().turn_timeout_s + 1)
    engine.tick()
    check("a turn that timed out")
    keys = {"a": a, "b": b, "c": c}
    key = keys_of(engine, a, b, c)
    engine.post(
        key,
        "going heads down",
        tasks=[{"title": "lease work", "owns": ["v/"], "heads_down": True}],
    )
    check("a heads-down lease")
    for _ in range(2):
        engine.post(keys[engine.status().holder], "speaking while a seat works")
    check("a lease that outlives other seats' posts")
    engine.heartbeat(key, "T2", finished=True)
    check("a lease ended by heartbeat")
    for _ in range(3):
        engine.post(keys[engine.status().holder], "", kind="pass", done=True)
    check("a round that ends in a pause")


def test_a_restore_without_an_agreed_restart_keeps_a_running_lease() -> None:
    # A hub that stops without a vote, such as a crash, must come back with the
    # heads-down spell the transcript says is still running.
    engine, stored, clock, (a, _b, _c) = started(lease_s=600)
    claim_heads_down(engine, a)
    assert engine.heads_down_until("a") is not None

    again = restored(stored, clock)

    assert again.heads_down_until("a") == engine.heads_down_until("a")


def test_a_restore_without_an_agreed_restart_cancels_the_open_vote_on_record() -> None:
    # A stop nobody agreed to has usually loaded new code already, so the vote is
    # stale; the restore must close it and say so, not drop it silently.
    engine, stored, clock, (a, _b, _c) = started()
    engine.post(a, "a proposes", restart="propose")
    assert engine.restart_proposal() is not None

    written: list[Entry] = []
    again = Engine.restore(list(stored), Limits(), sink=written.append, clock=clock)

    assert again.restart_proposal() is None
    assert [(e.event or {}).get("type") for e in written] == ["restart_cancelled", "reopen"]
    assert written[0].event is not None and written[0].event["by"] == "hub"
    # Replaying the file that now holds the cancellation agrees with it.
    assert replayed_vote(stored + written) is None


def test_restore_preserves_an_active_automatic_heads_down_lease() -> None:
    """An active automatic heads-down lease survives a crash restore cleanly."""
    engine, stored, clock, (_a, _b, _c) = started(auto_heads_down_s=30, lease_s=600)
    clock.advance(30)
    engine.tick()
    assert engine.heads_down_until("a") is not None

    again = restored(stored, clock)

    assert again.heads_down_until("a") == engine.heads_down_until("a")
    roster = {r["name"]: r for r in again.status().roster}
    assert roster["a"]["heads_down_auto"] is True
