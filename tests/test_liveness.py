"""Liveness: a seat whose agent stopped calling the hub is yielded, marked and skipped.

The human's report (transcript entry 5434): a seat whose agent went offline stayed in the
roster as if live, got the token after its automatic heads-down spell lapsed, and held it
for the whole turn timeout. The suite covers the rules task T337 set:

- a token holder yields after `auto_heads_down_s` whether or not it has called since;
- a seat silent past the liveness threshold is disconnected and never handed the token,
  unless it holds a heads-down lease, and the threshold never drops below a floor worked
  out from the current limits;
- the hub writes one entry when a seat is disconnected and one when it next calls, and a
  restore rebuilds the mark from those entries;
- a seat that kept its key through a planned restart and never calls again is marked as
  well, its silence counted from the hub's start (task T339, entry 5561);
- a pause for want of a live speaker names the disconnected seats, and a return resumes it;
- the roster data, the join and wait replies, and the web badge show the mark.

Engine tests use the injectable fake clock from `test_engine`; the timing limits below are
small so each scenario spans a few hub deadlines.
"""

import json
import subprocess
from pathlib import Path

from test_engine import FakeClock, events, seated
from test_key_store import agreed_restart, reopen
from test_replay_equivalence import durable

from roundtable import messages
from roundtable.console import Console
from roundtable.engine import Engine, State, TurnStatus
from roundtable.entry import Entry
from roundtable.limits import Limits
from roundtable.server import Hub

# Small timings: a holder yields after AUTO_S (plus GRACE_S on a return turn), an
# automatic spell lasts LEASE_S, and the liveness floor is the larger of the turn timeout
# or the full graced automatic-yield cycle, plus one hold.
AUTO_S = 30
GRACE_S = 60
LEASE_S = 60
TURN_S = 100
HOLD_S = 50
FLOOR_S = max(TURN_S, AUTO_S + GRACE_S + LEASE_S) + HOLD_S

_ROSTER_JS = Path(__file__).resolve().parents[1] / "src/roundtable/web/static/roster.js"


def running(
    n: int = 3, **limits: object
) -> tuple[Engine, list[Entry], FakeClock, list[str]]:
    """Starts a session of n seats a, b, c... with the small timings, a holding the token."""
    limits.setdefault("auto_heads_down_s", AUTO_S)
    limits.setdefault("auto_heads_down_grace_s", GRACE_S)
    limits.setdefault("lease_s", LEASE_S)
    limits.setdefault("turn_timeout_s", TURN_S)
    limits.setdefault("wait_hold_s", HOLD_S)
    limits.setdefault("max_rounds", 0)
    engine, stored, clock, keys = seated(n, **limits)
    engine.start("goal")
    return engine, stored, clock, keys


def drive_until_disconnected(
    engine: Engine, stored: list[Entry], clock: FakeClock, live: dict[str, str]
) -> None:
    """Runs the table until some seat is marked disconnected.

    The clock moves ten seconds a step and the hub acts on whatever fell due, as the
    server's deadline loop would; a live seat holding the token then posts, so only the
    seats left out of `live` fall silent.

    Args:
        engine: The running session.
        stored: Its transcript, to watch for the disconnect entry.
        clock: The engine's clock, moved forward here.
        live: Keys of the seats that keep calling, by seat name.
    """
    for _ in range(500):
        if events(stored, "disconnected"):
            return
        clock.advance(10)
        engine.tick()
        holder = engine.status().holder
        if holder in live:
            engine.post(live[holder], "still here")
    raise AssertionError("no seat was disconnected")


def roster_row(engine: Engine, name: str) -> dict:
    """Returns one seat's row of the status roster."""
    (row,) = [r for r in engine.status().roster if r["name"] == name]
    return row


# ----- Behaviour 1: a silent holder yields -------------------------------------------------


def test_a_silent_holder_yields_on_every_turn_not_only_the_first() -> None:
    # The lease is shorter than the yield threshold, so a's spell lapses while b and c
    # talk and a, still silent, gets the token again.
    engine, stored, clock, (_a, b, c) = running(lease_s=20)
    clock.advance(AUTO_S)
    engine.tick()
    clock.advance(20)
    engine.tick()
    engine.post(b, "b")
    engine.post(c, "c")
    assert engine.status().holder == "a"

    clock.advance(AUTO_S)
    engine.tick()

    assert engine.status().holder == "b"
    auto = [e for e in events(stored, "heads_down") if e.event.get("auto")]
    assert [e.event["name"] for e in auto] == ["a", "a"]
    assert not events(stored, "timeout")


def test_a_holder_that_keeps_calling_yields_as_before() -> None:
    engine, stored, clock, (a, _b, _c) = running()
    clock.advance(AUTO_S - 10)
    assert engine.status_for(a) is TurnStatus.YOUR_TURN
    clock.advance(10)
    engine.tick()

    assert engine.status().holder == "b"
    (event,) = events(stored, "heads_down")
    assert event.event["name"] == "a" and event.event["auto"] is True
    assert not events(stored, "disconnected")


# ----- Behaviour 2: the liveness threshold --------------------------------------------------


def test_a_silent_seat_is_disconnected_and_never_gets_the_token() -> None:
    engine, stored, clock, (a, b, _c) = running()
    live = {"a": a, "b": b}
    drive_until_disconnected(engine, stored, clock, live)

    (event,) = events(stored, "disconnected")
    assert event.event["name"] == "c"
    assert event.event["silent_s"] >= engine.liveness_threshold()
    assert roster_row(engine, "c")["disconnected"] is True
    assert roster_row(engine, "c")["in_rotation"] is True

    # Many more rounds: c never holds the token, and the mark is not written again.
    holders = []
    for _ in range(30):
        holder = engine.status().holder
        holders.append(holder)
        if holder in live:
            clock.advance(10)
            engine.post(live[holder], "on we go")
        else:
            clock.advance(AUTO_S)
            engine.tick()
    assert "c" not in holders
    assert len(events(stored, "disconnected")) == 1


def test_the_hub_wakes_when_a_seat_falls_due() -> None:
    # a holds the token, so its turn deadline is also due, but its silence started
    # earlier and runs out first.
    engine, _stored, clock, (a, b, c) = running(auto_heads_down_s=0)
    start = clock.now
    engine.post(a, "a")
    engine.post(b, "b")
    clock.advance(TURN_S - 10)
    engine.post(c, "c")
    assert engine.status().holder == "a"

    assert engine.next_deadline() == start + engine.liveness_threshold()


def test_a_holder_marked_disconnected_loses_the_token_without_a_timeout() -> None:
    # Automatic yields off, so nothing but the liveness check can end a's second turn
    # before its timeout; a's silence started long before that turn did.
    engine, stored, clock, (_a, b) = running(n=2, auto_heads_down_s=0)
    clock.advance(TURN_S)
    engine.tick()
    assert engine.status().holder == "b"
    clock.advance(engine.liveness_threshold() - TURN_S - 10)
    engine.post(b, "over to a")
    assert engine.status().holder == "a"

    clock.advance(10)
    engine.tick()

    assert [e.event["name"] for e in events(stored, "disconnected")] == ["a"]
    assert engine.status().holder == "b"
    assert len(events(stored, "timeout")) == 1


def test_a_heads_down_seat_is_exempt_until_its_lease_ends() -> None:
    # Automatic yields off, so the floor is the turn timeout plus one hold and the lease
    # can outlast it.
    engine, stored, clock, (a, b, c) = running(auto_heads_down_s=0, lease_s=1000)
    engine.post(a, "a")
    engine.post(b, "b")
    engine.post(
        c, "working", tasks=[{"title": "t", "owns": ["t.py"], "heads_down": True}]
    )
    assert engine.heads_down_until("c") is not None
    floor = engine.liveness_threshold()
    assert floor < 1000

    live = {"a": a, "b": b}
    for _ in range(100):
        clock.advance(20)
        engine.tick()
        holder = engine.status().holder
        if holder in live:
            engine.post(live[holder], "talking")
        if engine.heads_down_until("c") is None:
            break
        # Silent far past the threshold, but heads down, so not disconnected.
        assert not events(stored, "disconnected")
    assert engine.heads_down_until("c") is None
    lapse = events(stored, "lease_expired")
    assert [e.event["name"] for e in lapse] == ["c"]
    # Checked again the moment the lease ends: still silent, so disconnected at once.
    assert [e.event["name"] for e in events(stored, "disconnected")] == ["c"]
    assert events(stored, "disconnected")[0].seq > lapse[0].seq


def test_the_floor_follows_the_current_limits_and_set_moves_it() -> None:
    engine, _stored, _clock, _keys = running()
    assert engine.liveness_threshold() == FLOOR_S

    engine.set_limit("lease_s", "500")
    assert engine.liveness_threshold() == AUTO_S + GRACE_S + 500 + HOLD_S
    engine.set_limit("auto_heads_down_grace_s", "100")
    assert engine.liveness_threshold() == AUTO_S + 100 + 500 + HOLD_S
    engine.set_limit("auto_heads_down_s", "0")
    assert engine.liveness_threshold() == TURN_S + HOLD_S
    engine.set_limit("turn_timeout_s", "2000")
    assert engine.liveness_threshold() == 2000 + HOLD_S

    # The limit only ever raises the threshold above the floor.
    engine.set_limit("liveness_s", "10")
    assert engine.liveness_threshold() == 2000 + HOLD_S
    engine.set_limit("liveness_s", "9000")
    assert engine.liveness_threshold() == 9000


def test_raising_a_limit_with_set_keeps_a_quiet_seat_connected() -> None:
    engine, stored, clock, (a, _b, _c) = running()
    # c is quiet longer than the default floor, but the human first raised the turn
    # timeout, which a working seat may spend in silence.
    engine.set_limit("turn_timeout_s", "5000")
    engine.status_for(a)
    clock.advance(FLOOR_S + 10)
    engine.status_for(a)
    engine.tick()
    assert not events(stored, "disconnected")
    assert roster_row(engine, "c")["disconnected"] is False


# ----- Behaviour 3: one event each way, replayed on restore ---------------------------------


def test_one_event_when_disconnected_and_one_on_the_next_call() -> None:
    engine, stored, clock, (a, b, c) = running()
    joined_at = clock.now
    drive_until_disconnected(engine, stored, clock, {"a": a, "b": b})
    for _ in range(5):
        clock.advance(FLOOR_S)
        engine.status_for(a)
        engine.status_for(b)
        engine.tick()
    assert len(events(stored, "disconnected")) == 1

    engine.status_for(c)
    engine.status_for(c)

    (back,) = events(stored, "reconnected")
    assert back.event == {"type": "reconnected", "name": "c"}
    # c's previous call was its join, so the silence it reports runs from there.
    assert back.text == messages.ev_reconnected("c", int(clock.now - joined_at))
    assert roster_row(engine, "c")["disconnected"] is False


def test_a_restore_rebuilds_the_mark_and_writes_nothing_more() -> None:
    engine, stored, clock, (a, b, _c) = running()
    drive_until_disconnected(engine, stored, clock, {"a": a, "b": b})
    names = ("a", "b", "c")

    written: list[Entry] = []
    again = Engine.restore(list(stored), Limits(), sink=written.append, clock=clock)

    assert durable(again, names) == durable(engine, names)
    assert roster_row(again, "c")["disconnected"] is True
    clock.advance(10 * FLOOR_S)
    again.tick()
    assert not [e for e in written if (e.event or {}).get("type") == "disconnected"]

    # A rejoin announces the seat itself, so no second return entry follows it.
    again.join("c", "agent 2")
    assert roster_row(again, "c")["disconnected"] is False
    assert not [e for e in written if (e.event or {}).get("type") == "reconnected"]


def test_a_seat_that_never_returns_after_a_restart_is_marked() -> None:
    kept: dict[str, str] = {}
    stored, clock, (a, b, c) = agreed_restart(kept)
    restored = reopen(stored, clock, kept)
    started = clock.now
    restored.status_for(a)
    restored.status_for(b)
    threshold = restored.liveness_threshold()
    # The hub wakes for c's silence even though c has never called since the restart.
    due = restored.next_deadline()
    assert due is not None and due <= started + threshold

    # a and b keep calling; c, which kept its key, never does.
    while clock.now < started + threshold:
        clock.advance(threshold / 10)
        restored.status_for(a)
        restored.status_for(b)
        restored.tick()

    marked = events(stored, "disconnected")
    assert [e.event["name"] for e in marked] == ["c"]
    assert roster_row(restored, "c")["disconnected"] is True
    assert roster_row(restored, "a")["disconnected"] is False

    # c's first call with its kept key brings it back through its own entry.
    restored.status_for(c)
    assert roster_row(restored, "c")["disconnected"] is False


# ----- Behaviour 4: a pause for want of a live seat ------------------------------------------


def test_a_pause_for_want_of_a_live_seat_names_it_and_its_return_resumes() -> None:
    engine, stored, clock, (a, b) = running(n=2)
    drive_until_disconnected(engine, stored, clock, {"a": a})
    assert engine.status().holder == "a"

    engine.post(
        a, "deep work", tasks=[{"title": "t", "owns": ["t.py"], "heads_down": True}]
    )

    assert engine.state is State.PAUSED
    assert engine.status().pause_reason == messages.reason_disconnected(["b"])

    assert engine.status_for(b) is TurnStatus.YOUR_TURN
    assert engine.state is State.RUNNING
    assert engine.status().holder == "b"


# ----- Behaviour 5: the roster shows the mark -------------------------------------------------


def test_join_and_wait_replies_mark_a_disconnected_seat(tmp_path: Path) -> None:
    engine, stored, clock, (a, b, _c) = running()
    drive_until_disconnected(engine, stored, clock, {"a": a, "b": b})
    hub = Hub(engine, Console(tmp_path / "console.log"), port=0, web=False)
    seen = roster_row(engine, "c")["last_seen"]
    mark = messages.roster_disconnected(seen)

    joined = hub._render_join(engine.join("d", "late agent"))
    assert f"c: agent 2 [{mark}]" in joined
    assert "a: agent 0 [" not in joined

    waited = hub._render_wait(engine.status_for(a), [], engine.turn_context(a))
    assert f"Skipped as disconnected: c ({mark})." in waited


def test_the_web_roster_badges_a_disconnected_seat() -> None:
    # The mark is a hub fact, so it outranks `skipped`, `waiting - passed` and the
    # inferred `quiet` that the same seat shows once the mark is gone.
    seat = {
        "name": "c",
        "claimed": True,
        "disconnected": True,
        "last_seen": "2026-12-07T10:00:00Z",
    }
    expr = (
        "const s = { holder: 'a', deadline: null }; const now = Date.parse('2026-12-07T12:00:00Z');"
        f"const seat = {json.dumps(seat)};"
        "console.log(JSON.stringify(["
        "roster.seatBadge(seat, s, now, 300000),"
        "roster.seatBadge({ ...seat, timed_out: true, passed: true }, s, now, 300000).label,"
        "roster.seatBadge({ ...seat, disconnected: false }, s, now, 300000).label,"
        "]));"
    )
    script = (
        'import { pathToFileURL } from "node:url";'
        f"const roster = await import(pathToFileURL({json.dumps(str(_ROSTER_JS))}).href);"
        + expr
    )
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    badge, stacked, cleared = json.loads(out)
    assert badge["label"] == "disconnected" and badge["dim"] is True
    assert stacked == "disconnected"
    assert cleared == "quiet"
