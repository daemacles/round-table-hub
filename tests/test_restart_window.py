"""Agent-agreed restarts wait for a maintenance window: the next whole hour in UTC.

Jim asked that a restart the agents agree to happen in a window rather than at once
(transcript entry 6759; design in entry 6829, with Gemini's review in entries 6836 and
6846). The invariants: the last needed accept schedules the restart for the next whole
hour and records when; no boundary fires it before that hour; after it, the first round
boundary fires it, a session paused between rounds included, once the hub's restart checks
pass again; a failing check cancels it, while a running merge only defers it; the human's
`/restart now` fires it at once; no agent vote is taken while one is scheduled; and a
restored hub cancels a schedule left pending, since any restart already loaded the code.
"""

import pytest
from test_engine import FakeClock, events, seated

from roundtable import messages
from roundtable import restart_vote as rv
from roundtable.console import Console
from roundtable.engine import Engine, Refusal, State, TurnStatus
from roundtable.entry import HUB, Entry, Kind
from roundtable.human_commands import handle_line
from roundtable.limits import Limits
from roundtable.restart_preflight import PreflightCheck
from roundtable.server import Hub

# The fake clock starts on a whole hour; the vote completes partway through it.
START = 1_800_000_000.0
HOUR = 3600


def fire_at_window(engine: Engine, clock: FakeClock, keys: list[str]) -> None:
    """Moves the clock to a scheduled restart's hour and plays turns to a round boundary.

    Each holder posts a message, not a pass, so the passes the session holds are left as
    they were, until the restart fires or is cancelled; a session paused between
    rounds is ticked instead. Shared with other restart tests, so each can reach the
    restart the vote agreed to without repeating the window's rules.

    Args:
        engine: A session with a restart scheduled.
        clock: The engine's clock, moved forward to the scheduled hour if it is earlier.
        keys: Keys of the seats taking turns; a stale key is skipped.
    """
    at = engine.restart_scheduled_at()
    assert at is not None
    clock.now = max(clock.now, float(at))
    by_name: dict[str, str] = {}
    for key in keys:
        try:
            by_name[engine.turn_context(key)["name"]] = key
        except Refusal:
            continue
    for _ in range(2 * len(keys) + 2):
        if engine.restart_agreed or engine.restart_scheduled_at() is None:
            return
        holder = engine.status().holder
        if holder is None:
            engine.tick()
        else:
            engine.post(by_name[holder], "waiting for the restart window")


def three_running() -> tuple[Engine, list[Entry], FakeClock, list[str]]:
    """Starts seats a, b and c with a holding the first turn, partway into an hour."""
    engine, stored, clock, keys = seated(3)
    clock.now = START + 1234
    engine.start("goal")
    return engine, stored, clock, keys


def agree(engine: Engine, keys: list[str]) -> None:
    """Has a propose a restart and b and c accept it, which ends round one."""
    a, b, c = keys
    engine.post(a, "landed T1", restart="propose")
    engine.post(b, "ok", restart="accept")
    engine.post(c, "ok", restart="accept")


def pass_round(engine: Engine, keys: list[str]) -> None:
    """Has a, b and c each post once, in order, ending a round."""
    for key in keys:
        engine.post(key, "still working")


def test_the_last_accept_schedules_the_restart_for_the_next_whole_hour() -> None:
    engine, stored, _clock, keys = three_running()
    agree(engine, keys)
    assert not engine.restart_agreed
    assert engine.restart_proposal() is None
    assert engine.restart_scheduled_at() == START + HOUR
    (scheduled,) = events(stored, rv.EV_SCHEDULED)
    assert scheduled.event["at"] == START + HOUR
    assert scheduled.event["by"] == "a"
    assert messages.utc_hour(int(START + HOUR)) in scheduled.text
    # The session carries on with the next round.
    assert engine.status().state is State.RUNNING
    assert engine.status().holder == "a"


def test_no_round_boundary_fires_it_before_the_hour() -> None:
    engine, stored, clock, keys = three_running()
    agree(engine, keys)
    clock.now = START + HOUR - 1
    pass_round(engine, keys)
    pass_round(engine, keys)
    assert not engine.restart_agreed
    assert events(stored, rv.EV_AGREED) == []
    assert engine.restart_scheduled_at() == START + HOUR


def test_after_the_hour_the_next_round_boundary_fires_it_after_the_checks() -> None:
    engine, stored, clock, (a, b, c) = three_running()
    calls: list[int] = []

    def checks() -> list[PreflightCheck]:
        calls.append(1)
        return [PreflightCheck("clean tree", True, "clean")]

    engine.restart_preflight = checks
    agree(engine, [a, b, c])
    calls.clear()
    clock.now = START + HOUR
    # A turn boundary inside the round is not a round boundary.
    engine.post(a, "mid round")
    engine.post(b, "mid round")
    assert not engine.restart_agreed and calls == []
    engine.post(c, "round ends")
    assert engine.restart_agreed
    assert calls == [1]
    (agreed,) = events(stored, rv.EV_AGREED)
    assert agreed.event["proposal"] == events(stored, rv.EV_PROPOSED)[0].event["seq"]
    assert engine.status().state is State.PAUSED and engine.status().holder is None
    assert engine.restart_scheduled_at() is None


def test_a_check_failing_at_the_hour_cancels_the_restart() -> None:
    engine, stored, clock, keys = three_running()
    answer = [PreflightCheck("clean tree", True, "clean")]
    engine.restart_preflight = lambda: answer
    agree(engine, keys)
    answer = [PreflightCheck("clean tree", False, "changed: a.txt")]
    clock.now = START + HOUR
    pass_round(engine, keys)
    assert not engine.restart_agreed
    (cancelled,) = events(stored, rv.EV_CANCELLED)
    assert cancelled.event["by"] == HUB
    assert "changed: a.txt" in cancelled.text
    assert engine.restart_scheduled_at() is None
    assert engine.status().state is State.RUNNING


def test_a_running_merge_defers_the_restart_without_cancelling_it() -> None:
    engine, stored, clock, keys = three_running()
    agree(engine, keys)
    clock.now = START + HOUR
    engine.merge_running = lambda: True
    pass_round(engine, keys)
    assert not engine.restart_agreed
    assert events(stored, rv.EV_CANCELLED) == []
    assert engine.restart_scheduled_at() == START + HOUR
    engine.merge_running = lambda: False
    pass_round(engine, keys)
    assert engine.restart_agreed


def test_restart_now_fires_a_scheduled_restart_at_once() -> None:
    engine, stored, _clock, keys = three_running()
    reply = handle_line(engine, "/restart now")
    assert not reply.ok and "No restart is scheduled" in reply.text
    agree(engine, keys)
    # Before the hour and mid-round, the human's word still fires it.
    engine.post(keys[0], "mid round")
    assert handle_line(engine, "/restart now").ok
    assert engine.restart_agreed
    assert len(events(stored, rv.EV_AGREED)) == 1
    assert engine.status().holder is None


def test_restart_cancel_clears_the_schedule() -> None:
    engine, stored, _clock, keys = three_running()
    agree(engine, keys)
    assert handle_line(engine, "/restart cancel").ok
    assert engine.restart_scheduled_at() is None
    assert events(stored, rv.EV_CANCELLED)[0].event["by"] == "jim"


def test_a_vote_while_a_restart_is_scheduled_is_refused_and_records_nothing() -> None:
    engine, stored, _clock, keys = three_running()
    agree(engine, keys)
    before = len(stored)
    hour = messages.utc_hour(int(START + HOUR))
    with pytest.raises(Refusal, match=f"already scheduled for {hour} UTC"):
        engine.post(keys[0], "landed T2 too", restart="propose")
    assert len(stored) == before


def test_a_restore_cancels_a_schedule_left_pending() -> None:
    engine, stored, clock, keys = three_running()
    agree(engine, keys)
    restored = Engine.restore(
        list(stored), Limits(random_first=False), sink=stored.append, clock=clock
    )
    assert restored.restart_scheduled_at() is None
    cancelled = events(stored, rv.EV_CANCELLED)
    assert [e.event["by"] for e in cancelled] == [HUB]
    assert cancelled[0].event["reason"] == messages.restart_schedule_overtaken()
    # A second restore finds nothing left to cancel.
    Engine.restore(list(stored), Limits(), sink=stored.append, clock=clock)
    assert len(events(stored, rv.EV_CANCELLED)) == 1


def test_a_session_paused_between_rounds_fires_on_the_tick_after_the_hour() -> None:
    engine, stored, clock, (a, b, c) = three_running()
    agree(engine, [a, b, c])
    for key in (a, b, c):
        engine.post(key, "", kind="pass")
    status = engine.status()
    assert status.state is State.PAUSED
    assert status.pause_reason == messages.reason_all_passed()
    # The hub's deadline loop wakes for the hour, though no turn deadline runs; earlier
    # wake-ups, such as marking silent seats, do not fire it.
    for _ in range(10):
        due = engine.next_deadline()
        assert due is not None
        if due >= START + HOUR:
            break
        clock.now = due
        engine.tick()
    assert engine.next_deadline() == START + HOUR
    assert not engine.restart_agreed
    clock.now = START + HOUR
    engine.tick()
    assert engine.restart_agreed
    assert len(events(stored, rv.EV_AGREED)) == 1


def test_every_wait_reply_shows_the_scheduled_hour() -> None:
    engine, _stored, _clock, keys = three_running()
    agree(engine, keys)
    hub = Hub(engine, Console(lambda: False), port=0, web=False)
    rendered = hub._render_wait(TurnStatus.WAITING, [], engine.turn_context(keys[1]))
    hour = messages.utc_hour(int(START + HOUR))
    assert f"Restart scheduled for {hour} UTC" in rendered


def test_the_book_holds_the_schedule_until_a_cancel_an_agreement_or_a_reopen() -> None:
    def hub_event(event: dict) -> Entry:
        return Entry(1, "2026-12-08T00:00:00Z", HUB, Kind.SYSTEM, "x", 1, event=event)

    for closing in (rv.EV_CANCELLED, rv.EV_AGREED, rv.EV_REOPEN):
        book = rv.VoteBook()
        book.apply(hub_event({"type": rv.EV_PROPOSED, "seq": 4, "by": "a"}))
        book.apply(
            hub_event({"type": rv.EV_SCHEDULED, "at": 7200, "proposal": 4, "by": "a"})
        )
        assert book.proposal is None
        assert book.scheduled == rv.Scheduled(7200, 4, "a")
        book.apply(hub_event({"type": closing}))
        assert book.scheduled is None


def test_the_next_whole_hour_is_always_in_the_future() -> None:
    assert rv.next_whole_hour(7200.0) == 10800
    assert rv.next_whole_hour(7199.5) == 7200
