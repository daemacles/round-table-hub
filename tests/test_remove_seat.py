"""Human seat removal via `/remove <seat>`: roster cleanup, key store, leases, and replay.

Covers Jim's `#5568` request split under `#5606` / `#5609`:

- `/remove <seat>` resolves exact or case-insensitive seat names, drops the seat from the
  roster immediately, voids its key, updates the kept-keys store, and frees `max_seats`;
- claimed tasks held by that seat return to `open` (keeping any branch and clearing
  release votes) while already-`pushed` tasks stay `pushed`;
- any active heads-down lease on the removed seat ends both live and under `Engine.restore`;
- removing the current token holder moves the token on (or pauses if no seats remain);
- replay equivalence holds across removals before and after restore.
"""

import pytest
from test_engine import events, seated
from test_replay_equivalence import durable, restored

from roundtable import messages
from roundtable.engine import Refusal, State, TurnStatus
from roundtable.human_commands import COMMANDS, handle_line


def _started(n: int = 3, **limits: object):
    """Starts a session with n seats and deterministic turn order."""
    limits.setdefault("random_first", False)
    limits.setdefault("max_rounds", 0)
    limits.setdefault("liveness_s", 0)
    engine, stored, clock, keys = seated(n, **limits)
    engine.start("goal")
    return engine, stored, clock, keys


def test_remove_disconnected_seat_frees_slot_and_clears_disconnected_and_key() -> None:
    stored_keys: list[dict[str, str]] = []
    engine, stored, clock, (a, b, c) = _started(
        auto_heads_down_s=30, lease_s=60, turn_timeout_s=100, wait_hold_s=50, max_seats=3
    )
    engine.key_sink = stored_keys.append
    live = {"a": a, "b": b}
    for _ in range(100):
        if events(stored, "disconnected"):
            break
        clock.advance(10)
        engine.tick()
        holder = engine.status().holder
        if holder in live:
            engine.post(live[holder], "here")
    assert [s["name"] for s in engine.status().roster] == ["a", "b", "c"]

    # Case-insensitive match removes `c`, drops its key from key_sink, and clears disconnected.
    reply = handle_line(engine, "/remove C")
    assert reply.ok and "removed c" in reply.text
    assert [s["name"] for s in engine.status().roster] == ["a", "b"]
    assert engine.disconnected_seats() == []
    assert stored_keys and "c" not in stored_keys[-1]
    assert set(stored_keys[-1]) == {"a", "b"}
    with pytest.raises(Refusal):
        engine.status_for(c)

    # Freed slot lets a new seat (e.g., `Local`) join within max_seats=3.
    joined = engine.join("Local", "local model")
    assert [name for name, _desc in joined.roster] == ["a", "b", "Local"]


def test_remove_releases_claimed_keeps_pushed_and_ends_lease() -> None:
    engine, stored, _clock, (a, b, _c) = _started()
    engine.post(
        a,
        "work",
        tasks=[
            {"title": "claimed_one", "owns": ["a.py"], "claim": True, "heads_down": True},
            {
                "title": "pushed_one",
                "owns": ["p.py"],
                "claim": True,
                "branch": "agents/p",
            },
        ],
    )
    assert engine.heads_down_until("a") is not None
    engine.post(b, "vote release on T1", task_updates=[{"id": "T1", "vote_release": True}])

    reply = handle_line(engine, "/remove a")
    assert reply.ok and "released T1 to open" in reply.text
    assert engine.heads_down_until("a") is None
    t1 = engine._tasks.get("T1")
    t2 = engine._tasks.get("T2")
    assert (t1.status, t1.claimed_by, t1.release_votes) == ("open", None, ())
    assert (t2.status, t2.claimed_by, t2.branch) == ("pushed", "a", "agents/p")
    leave_evs = [e for e in events(stored, "leave") if e.event.get("name") == "a"]
    assert len(leave_evs) == 1 and leave_evs[0].event["released"] == ["T1"]


def test_remove_holder_moves_token_and_removing_last_seat_pauses() -> None:
    engine, _stored, _clock, (_a, b) = _started(n=2)
    assert engine.status().holder == "a"
    reply = handle_line(engine, "/remove a")
    assert reply.ok
    assert engine.status().holder == "b"
    assert engine.status_for(b) is TurnStatus.YOUR_TURN

    reply2 = handle_line(engine, "/remove b")
    assert reply2.ok
    assert engine.state is State.PAUSED
    assert engine.status().pause_reason == messages.reason_no_seats()


def test_remove_seat_survives_restore_and_refusals_work() -> None:
    engine, stored, clock, (a, _b, _c) = _started()
    engine.post(
        a,
        "claim heads down",
        tasks=[{"title": "t1", "owns": ["t1.py"], "claim": True, "heads_down": True}],
    )
    assert handle_line(engine, "/remove a").ok
    names = ("a", "b", "c")
    again = restored(stored, clock)
    assert durable(again, names) == durable(engine, names)
    assert again.heads_down_until("a") is None

    assert not handle_line(engine, "/remove").ok
    assert not handle_line(engine, "/remove ghost").ok
    assert "/remove" in {cmd.name for cmd in COMMANDS}
    assert handle_line(engine, "/end").ok
    assert not handle_line(engine, "/remove b").ok
