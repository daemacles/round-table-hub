"""Failover for a silent seat: claimed tasks release after the grace, and the seat is told.

Jim's rule (transcript of 2026-12-06, entry 2756; docs/notes/grab-bag-plan.md
item 3): a seat that holds claimed work and stops calling the hub for `failover_grace_s`
loses the claims so the table and any restart vote move on; the release is public and
the seat's next delivery says what it lost. Tested at engine level with a fake clock.
"""

from roundtable.engine import Engine, TurnStatus
from roundtable.entry import Entry
from roundtable.limits import Limits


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
    # Long past any grace these tests advance, so a tick that releases a silent seat
    # does not also fire the current holder's turn timeout or automatic heads-down.
    limit_overrides.setdefault("turn_timeout_s", 100_000)
    limit_overrides.setdefault("auto_heads_down_s", 0)
    engine = Engine(Limits(**limit_overrides), sink=stored.append, clock=clock)
    keys = [engine.join(chr(ord("a") + i), f"agent {i}").key for i in range(n)]
    engine.start("goal")
    return engine, stored, clock, keys


def events(stored: list[Entry], kind: str) -> list[Entry]:
    """Returns the system entries of one event type."""
    return [e for e in stored if e.event and e.event["type"] == kind]


def claim_a(engine: Engine, a: str) -> None:
    """Seat a opens and claims one task, staying in the rotation."""
    engine.post(
        a, "plan", tasks=[{"title": "backend", "owns": ["src/x.py"], "claim": True}]
    )


def test_a_silent_seat_loses_its_claimed_task_at_the_grace() -> None:
    engine, stored, clock, (a, _b, _c) = started()
    claim_a(engine, a)

    clock.advance(engine.limits.failover_grace_s)
    engine.tick()

    (task,) = engine.tasks()
    assert (task.status, task.claimed_by) == ("open", None)
    (release,) = events(stored, "tasks_released")
    assert release.event["name"] == "a"
    assert release.event["tasks"] == ["T1"]
    assert "T1" in release.text


def test_a_seat_that_keeps_calling_is_never_released() -> None:
    engine, stored, clock, (a, _b, _c) = started()
    claim_a(engine, a)
    # Polling the status is a call: a seat waiting for its turn refreshes last_seen the
    # same way, so the clock never leaves it silent for a full grace.
    for _ in range(4):
        clock.advance(engine.limits.failover_grace_s - 1)
        engine.status_for(a)
        engine.tick()

    assert engine.tasks()[0].status == "claimed"
    assert not events(stored, "tasks_released")


def test_a_silent_seat_without_claims_is_left_alone() -> None:
    engine, stored, clock, (a, _b, _c) = started()
    engine.post(a, "nothing to claim")

    clock.advance(engine.limits.failover_grace_s * 3)
    engine.tick()

    assert not events(stored, "tasks_released")


def test_the_deadline_for_a_claim_is_the_end_of_the_grace() -> None:
    engine, _stored, clock, (a, _b, _c) = started(failover_grace_s=60)
    claim_a(engine, a)

    assert engine.next_deadline() == clock.now + 60


def test_a_release_ends_the_heads_down_lease_with_the_claim() -> None:
    engine, _stored, clock, (a, _b, _c) = started()
    engine.post(
        a,
        "plan",
        tasks=[{"title": "backend", "owns": ["src/x.py"], "claim": True}],
        task_updates=[{"id": "T1", "heads_down": True}],
    )
    assert engine.heads_down_until("a") is not None

    clock.advance(engine.limits.failover_grace_s)
    engine.tick()

    assert engine.heads_down_until("a") is None
    assert engine.tasks()[0].status == "open"
    # The seat returns to the rotation: a release is not a drop.
    roster = {r["name"]: r for r in engine.status().roster}
    assert roster["a"]["in_rotation"]


def test_the_note_survives_other_seats_and_private_lines() -> None:
    engine, _stored, clock, (a, _b, _c) = started()
    claim_a(engine, a)
    clock.advance(engine.limits.failover_grace_s)
    engine.tick()

    note = engine.failover_note("a")
    assert "T1" in note and "last pushed commit" in note
    # Private lines are not turns and clear nothing, even the seat's own (the stated
    # rule, entry 2819); and the note belongs to a, not to whoever else posts.
    engine.human_msg("a", "you there")
    engine.reply(a, "here")
    assert engine.failover_note("a") == note
    engine.human_msg("b", "you there")
    assert engine.failover_note("a") == note
    assert engine.failover_note("b") == ""


def test_the_note_clears_when_the_seat_posts_in_public() -> None:
    engine, _stored, clock, (a, b, _c) = started()
    claim_a(engine, a)
    clock.advance(engine.limits.failover_grace_s)
    engine.tick()
    assert engine.failover_note("a") != ""

    engine.post(b, "carry on")  # token: a -> b -> c -> a
    engine.post(_key_for(engine, "c"), "carry on")
    assert engine.status_for(a) is TurnStatus.YOUR_TURN
    engine.post(a, "back now")

    assert engine.failover_note("a") == ""


def test_a_restored_hub_still_owes_the_note() -> None:
    engine, stored, clock, (a, _b, _c) = started()
    claim_a(engine, a)
    clock.advance(engine.limits.failover_grace_s)
    engine.tick()
    before = engine.failover_note("a")

    restored = Engine.restore(list(stored), Limits(), sink=lambda e: None, clock=clock)

    assert restored.failover_note("a") == before
    assert restored.tasks()[0].status == "open"


def _key_for(engine: Engine, name: str) -> str:
    """Returns a seat's key by name, for tests that only kept some keys."""
    for seat in engine._seats:  # test inspection of the roster's keys
        if seat.name == name:
            return str(seat.key)
    raise AssertionError(f"no seat {name}")
