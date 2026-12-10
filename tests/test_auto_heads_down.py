"""A token holder that takes long over its turn goes heads down by itself.

Jim's request (transcript entry 3476): when a seat's turn runs past `auto_heads_down_s`
seconds without a post, the hub passes the token on and keeps the seat's place, so the
others can talk while it thinks or runs checks. The rules the seats agreed (entries 3479
to 3485):

- the yield costs nothing: no timeout, no stumble;
- it happens only while another seat can take the token;
- a post from the yielded seat is refused without penalty, echoes the draft, and points
  to `wait_for_turn`;
- other seats passing meanwhile does not pause the table over a stretch with a catch-up;
- a holder yields whether or not it has called the hub since its last automatic yield;
  a seat whose harness died is ended by the liveness check, not the turn timeout
  (transcript entry 5434, which replaced the earlier re-arm rule);
- the yield is a transcript event, so a restore rebuilds it.

Tested at engine level with a fake clock.
"""

import pytest

from roundtable import messages
from roundtable.engine import Engine, Refusal, TurnStatus
from roundtable.entry import Entry
from roundtable.limits import Limits

AUTO_S = 30


class FakeClock:
    """A clock that only moves when the test advances it, in seconds."""

    def __init__(self, start: float = 1_800_000_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def started(
    n: int = 3, **limit_overrides: object
) -> tuple[Engine, list[Entry], FakeClock, list[str]]:
    """A running session of n agents a, b, c..., with a holding the token."""
    stored: list[Entry] = []
    clock = FakeClock()
    limit_overrides.setdefault("random_first", False)
    limit_overrides.setdefault("auto_heads_down_s", AUTO_S)
    engine = Engine(Limits(**limit_overrides), sink=stored.append, clock=clock)
    keys = [engine.join(chr(ord("a") + i), f"agent {i}").key for i in range(n)]
    engine.start("goal")
    return engine, stored, clock, keys


def events(stored: list[Entry], kind: str) -> list[Entry]:
    """Returns the system entries of one event type."""
    return [e for e in stored if e.event and e.event["type"] == kind]


def roster_row(engine: Engine, name: str) -> dict:
    """Returns one seat's row of the public status roster."""
    (row,) = [r for r in engine.status().roster if r["name"] == name]
    return row


def let_a_think(engine: Engine, clock: FakeClock) -> None:
    """Lets the holder run past the threshold, then lets the hub act on it."""
    clock.advance(AUTO_S)
    engine.tick()


# ----- The trigger -----


def test_a_slow_holder_yields_the_token_without_penalty() -> None:
    engine, stored, clock, (a, _b, _c) = started()
    let_a_think(engine, clock)

    assert engine.status().holder == "b"
    (event,) = events(stored, "heads_down")
    assert event.event["name"] == "a" and event.event["auto"] is True
    assert event.event["task"] is None
    assert roster_row(engine, "a")["heads_down_auto"] is True
    assert not events(stored, "timeout")
    assert engine.turn_context(a)["stumbles"] == 0


def test_the_hub_wakes_in_time_to_yield() -> None:
    engine, _stored, clock, _keys = started()
    deadline = engine.next_deadline()
    assert deadline is not None and deadline <= clock.now + AUTO_S


def test_a_holder_that_posts_in_time_keeps_its_turn_as_before() -> None:
    engine, stored, clock, (a, _b, _c) = started()
    clock.advance(AUTO_S - 1)
    engine.tick()
    engine.post(a, "quick")
    assert not events(stored, "heads_down")
    assert engine.status().holder == "b"


def test_zero_turns_the_yield_off() -> None:
    engine, stored, clock, _keys = started(auto_heads_down_s=0)
    let_a_think(engine, clock)
    assert engine.status().holder == "a"
    assert not events(stored, "heads_down")


def test_a_holder_alone_in_the_rotation_keeps_the_token() -> None:
    engine, stored, clock, (a, b) = started(n=2)
    engine.post(a, "mine", tasks=[{"title": "t", "owns": ["t.py"], "claim": True}])
    engine.post(
        b, "deep work", tasks=[{"title": "u", "owns": ["u.py"], "heads_down": True}]
    )
    assert engine.status().holder == "a"

    let_a_think(engine, clock)
    assert engine.status().holder == "a"
    assert not [e for e in events(stored, "heads_down") if e.event.get("auto")]


# ----- The yielded seat comes back -----


def test_a_post_after_the_yield_is_refused_free_and_echoes_the_draft() -> None:
    engine, stored, clock, (a, b, _c) = started()
    let_a_think(engine, clock)
    engine.post(b, "b spoke meanwhile")
    before = len(stored)

    draft = "my long considered answer"
    with pytest.raises(Refusal) as refused:
        engine.post(a, draft)
    message = str(refused.value)
    assert draft in message
    assert "wait_for_turn" in message
    assert not [e for e in stored[before:] if e.speaker == "a"]
    assert engine.turn_context(a)["stumbles"] == 0
    assert roster_row(engine, "a")["heads_down_auto"] is False
    assert roster_row(engine, "a")["heads_down_until"] is None


def test_asking_for_the_turn_ends_the_yield_and_returns_the_seat() -> None:
    engine, _stored, clock, (a, _b, _c) = started()
    let_a_think(engine, clock)

    assert engine.status_for(a) is TurnStatus.WAITING
    assert roster_row(engine, "a")["heads_down_auto"] is False
    assert roster_row(engine, "a")["heads_down_until"] is None


def test_others_passing_meanwhile_does_not_close_the_stretch() -> None:
    """The holder is mid-thought, not silent: no catch-up pause because it yielded."""
    engine, _stored, clock, (a, b, c) = started()
    let_a_think(engine, clock)
    engine.post(b, "", kind="pass")
    engine.post(c, "", kind="pass")

    assert engine.status().pause_reason != messages.reason_all_passed()
    engine.status_for(a)
    assert engine.status().holder == "a"


# ----- A dead seat yields every turn until liveness skips it -----


def test_a_seat_that_never_called_back_yields_again_and_is_disconnected() -> None:
    """A silent seat yields on its next turn too, and liveness ends it, never a timeout.

    The human reported a silent seat holding the token for the whole turn timeout after
    its first yield (transcript entry 5434).
    """
    # A lease shorter than the threshold lapses before b has held the token long
    # enough to yield too.
    engine, stored, clock, (_a, b, c) = started(
        lease_s=20, turn_timeout_s=600, max_rounds=0
    )
    let_a_think(engine, clock)
    # a makes no call at all while its lease lapses and b and c talk.
    clock.advance(20)
    engine.tick()
    engine.post(b, "b")
    engine.post(c, "c")
    assert engine.status().holder == "a"

    let_a_think(engine, clock)
    assert engine.status().holder == "b"
    assert len([e for e in events(stored, "heads_down") if e.event.get("auto")]) == 2

    # b and c pass at once each time, so the table waits for a's lapses; a stays silent
    # until the hub disconnects it.
    keys = {"b": b, "c": c}
    for _ in range(200):
        if events(stored, "disconnected"):
            break
        holder = engine.status().holder
        if holder in keys:
            engine.post(keys[holder], "", kind="pass")
            continue
        deadline = engine.next_deadline()
        assert deadline is not None
        clock.now = max(clock.now, deadline)
        engine.tick()
    assert [e.event["name"] for e in events(stored, "disconnected")] == ["a"]
    assert not events(stored, "timeout")


def test_a_seat_that_called_back_can_yield_again() -> None:
    engine, stored, clock, (a, b, c) = started(lease_s=20)
    let_a_think(engine, clock)
    engine.status_for(a)
    engine.post(b, "b")
    engine.post(c, "c")
    assert engine.status().holder == "a"

    let_a_think(engine, clock)
    assert engine.status().holder == "b"
    assert len([e for e in events(stored, "heads_down") if e.event.get("auto")]) == 2


# ----- Restore -----


def test_a_restore_rebuilds_the_automatic_yield() -> None:
    engine, stored, clock, _keys = started()
    let_a_think(engine, clock)

    restored = Engine.restore(
        list(stored), engine.limits, sink=stored.append, clock=clock
    )
    assert roster_row(restored, "a")["heads_down_auto"] is True
    assert roster_row(restored, "a")["heads_down_until"] is not None


# ----- Post-lease return grace window -----


def test_work_lease_return_grants_grace_once_and_resets_after_post() -> None:
    engine, stored, clock, (a, b, c) = started(auto_heads_down_grace_s=60)
    engine.post(
        a, "working", tasks=[{"title": "t", "owns": ["t.py"], "heads_down": True}]
    )
    engine.heartbeat(a, "T1", finished=True)
    engine.post(b, "b")
    engine.post(c, "c")
    assert engine.status().holder == "a"

    # Survives auto_heads_down_s (30 s) on the first turn back and succeeds posting.
    clock.advance(AUTO_S)
    engine.tick()
    assert engine.status().holder == "a"
    assert not [e for e in events(stored, "heads_down") if e.event.get("auto")]

    clock.advance(20)
    engine.post(a, "done after return")
    assert engine.status().holder == "b"

    # Next turn gets no grace and yields at AUTO_S as usual.
    engine.post(b, "b2")
    engine.post(c, "c2")
    assert engine.status().holder == "a"
    let_a_think(engine, clock)
    assert engine.status().holder == "b"
    assert len([e for e in events(stored, "heads_down") if e.event.get("auto")]) == 1


def test_review_lease_return_grants_grace_on_first_turn() -> None:
    engine, stored, clock, (a, b, c) = started(auto_heads_down_grace_s=60)
    engine.post(
        a, "open", tasks=[{"title": "t", "owns": ["t.py"], "claim": True}]
    )
    engine.post(b, "b waits")
    engine.post(c, "c waits")
    engine.post(
        a,
        "pushed",
        task_updates=[{"id": "T1", "status": "pushed", "branch": "agents/t1"}],
    )
    engine.post(b, "b acknowledges")
    assert engine.status().holder == "c"
    engine.heartbeat(b, "T1")
    assert engine.heads_down_until("b") is not None
    engine.heartbeat(b, "T1", finished=True)
    engine.post(c, "c passes on")
    engine.post(a, "a passes on")
    assert engine.status().holder == "b"

    clock.advance(AUTO_S)
    engine.tick()
    assert engine.status().holder == "b"

    clock.advance(60)
    engine.tick()
    assert engine.status().holder == "c"
    (auto_ev,) = [e for e in events(stored, "heads_down") if e.event.get("auto")]
    assert auto_ev.event["name"] == "b"
    assert f"{AUTO_S + 60}s" in auto_ev.text


def test_holder_ending_own_review_lease_resets_turn_clock_with_grace() -> None:
    engine, stored, clock, (a, b, _c) = started(auto_heads_down_grace_s=60)
    engine.post(
        a,
        "pushed",
        tasks=[{"title": "t", "owns": ["t.py"], "claim": True}],
        task_updates=[{"id": "T1", "status": "pushed", "branch": "agents/t1"}],
    )
    assert engine.status().holder == "b"
    engine.heartbeat(b, "T1")
    clock.advance(120)
    engine.tick()
    assert engine.status().holder == "b"

    engine.heartbeat(b, "T1", finished=True)
    clock.advance(AUTO_S + 59)
    engine.tick()
    assert engine.status().holder == "b"

    engine.post(b, "reviewed after ending lease")
    assert engine.status().holder == "c"
    assert not [e for e in events(stored, "heads_down") if e.event.get("auto")]


def test_question_lease_return_grants_grace_on_first_turn() -> None:
    engine, stored, clock, (a, b, c) = started(auto_heads_down_grace_s=60)
    engine.post(a, "looking it up", heads_down="answer #1")
    engine.heartbeat(a, "", finished=True)
    engine.post(b, "b")
    engine.post(c, "c")
    assert engine.status().holder == "a"

    clock.advance(AUTO_S + 10)
    engine.tick()
    assert engine.status().holder == "a"
    engine.post(a, "here is the answer")
    assert not [e for e in events(stored, "heads_down") if e.event.get("auto")]


def test_automatic_yield_and_lapsed_lease_get_no_return_grace() -> None:
    # Return from automatic yield gets no grace.
    engine, stored, clock, (a, b, c) = started(auto_heads_down_grace_s=60)
    let_a_think(engine, clock)
    engine.status_for(a)
    engine.post(b, "b")
    engine.post(c, "c")
    assert engine.status().holder == "a"

    let_a_think(engine, clock)
    assert engine.status().holder == "b"
    assert len([e for e in events(stored, "heads_down") if e.event.get("auto")]) == 2

    # Lapsed manual task lease gets no grace either.
    engine2, stored2, clock2, (a2, b2, c2) = started(
        lease_s=20, auto_heads_down_grace_s=60
    )
    engine2.post(
        a2, "slow", tasks=[{"title": "t", "owns": ["t.py"], "heads_down": True}]
    )
    clock2.advance(20)
    engine2.tick()
    assert len(events(stored2, "lease_expired")) == 1
    engine2.post(b2, "b")
    engine2.post(c2, "c")
    assert engine2.status().holder == "a"

    let_a_think(engine2, clock2)
    assert engine2.status().holder == "b"
    assert len([e for e in events(stored2, "heads_down") if e.event.get("auto")]) == 1


def test_slow_graced_seat_yields_at_combined_window_and_reverts_on_next_turn() -> None:
    engine, stored, clock, (a, b, c) = started(auto_heads_down_grace_s=60)
    engine.post(
        a, "working", tasks=[{"title": "t", "owns": ["t.py"], "heads_down": True}]
    )
    engine.heartbeat(a, "T1", finished=True)
    engine.post(b, "b")
    engine.post(c, "c")
    assert engine.status().holder == "a"

    clock.advance(AUTO_S + 59)
    engine.tick()
    assert engine.status().holder == "a"

    clock.advance(1)
    engine.tick()
    assert engine.status().holder == "b"
    auto_events = [e for e in events(stored, "heads_down") if e.event.get("auto")]
    assert len(auto_events) == 1
    assert f"{AUTO_S + 60}s" in auto_events[0].text

    engine.status_for(a)
    engine.post(b, "b2")
    engine.post(c, "c2")
    assert engine.status().holder == "a"

    let_a_think(engine, clock)
    assert engine.status().holder == "b"


def test_zero_grace_and_zero_auto_heads_down_settings() -> None:
    engine, _stored, clock, (a, b, c) = started(auto_heads_down_grace_s=0)
    engine.post(
        a, "working", tasks=[{"title": "t", "owns": ["t.py"], "heads_down": True}]
    )
    engine.heartbeat(a, "T1", finished=True)
    engine.post(b, "b")
    engine.post(c, "c")
    let_a_think(engine, clock)
    assert engine.status().holder == "b"

    engine_off, stored_off, clock_off, (a_off, b_off, c_off) = started(
        auto_heads_down_s=0, auto_heads_down_grace_s=60
    )
    engine_off.post(
        a_off, "working", tasks=[{"title": "t", "owns": ["t.py"], "heads_down": True}]
    )
    engine_off.heartbeat(a_off, "T1", finished=True)
    engine_off.post(b_off, "b")
    engine_off.post(c_off, "c")
    assert engine_off.status().holder == "a"
    clock_off.advance(AUTO_S + 60)
    engine_off.tick()
    assert engine_off.status().holder == "a"
    assert not events(stored_off, "heads_down") or len(events(stored_off, "heads_down")) == 1


def test_restore_preserves_return_grace() -> None:
    engine, stored, clock, (a, b, c) = started(auto_heads_down_grace_s=60)
    engine.post(
        a, "working", tasks=[{"title": "t", "owns": ["t.py"], "heads_down": True}]
    )
    engine.heartbeat(a, "T1", finished=True)
    engine.post(b, "b")
    engine.post(c, "c")
    assert engine.status().holder == "a"

    restored = Engine.restore(
        list(stored), engine.limits, sink=stored.append, clock=clock
    )
    restored.join("a", "rejoin")
    restored.join("b", "rejoin")
    restored.join("c", "rejoin")
    restored.resume()
    assert restored.status().holder == "a"

    clock.advance(AUTO_S)
    restored.tick()
    assert restored.status().holder == "a"

    clock.advance(60)
    restored.tick()
    assert restored.status().holder == "b"


def test_hard_timeout_during_graced_turn_clears_grace() -> None:
    engine, stored, clock, (a, b, c) = started(
        turn_timeout_s=50, auto_heads_down_s=30, auto_heads_down_grace_s=60
    )
    engine.post(
        a, "working", tasks=[{"title": "t", "owns": ["t.py"], "heads_down": True}]
    )
    engine.heartbeat(a, "T1", finished=True)
    engine.post(b, "b")
    engine.post(c, "c")
    assert engine.status().holder == "a"

    clock.advance(50)
    engine.tick()
    assert [e.event["name"] for e in events(stored, "timeout")] == ["a"]
    engine.set_limit("turn_timeout_s", "600")
    engine.post(b, "b2")
    engine.post(c, "c2")
    assert engine.status().holder == "a"

    let_a_think(engine, clock)
    assert engine.status().holder == "b"
