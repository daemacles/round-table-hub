"""A pass that keeps a seat out of the rotation until someone posts a message.

A seat with nothing to add took empty turns while the others built, each a full round
trip, with the session pausing and resuming around them; docs/notes/meta-log.md row 74
records five such passes in a row. A pass with `until="message"` now takes the seat out
of the rotation, like a heads-down seat, until another seat or the human posts a
message. These tests pin who it skips, what brings it back, the pause when every seat
left is waiting, the refusals, and that a restore rebuilds who is waiting.
"""

import pytest
from test_replay_equivalence import restored
from test_tasks import started

from roundtable import messages
from roundtable.engine import Engine, Refusal, State, TurnStatus


def waiting(engine: Engine) -> set[str]:
    """Returns the seats the status roster shows as waiting for a message."""
    return {s["name"] for s in engine.status().roster if s["waiting_for_message"]}


def test_a_waiting_seat_is_passed_over_until_a_message() -> None:
    engine, _stored, _clock, (a, b, c) = started(3)
    engine.post(a, "", kind="pass", until="message")
    engine.post(b, "", kind="pass")
    engine.post(c, "", kind="pass")
    # a was skipped, so b and c passing is a whole round of passes, and the table pauses.
    assert engine.state is State.PAUSED
    assert engine.status().pause_reason == messages.reason_all_passed()


def test_another_seats_message_brings_it_back_and_a_pass_does_not() -> None:
    engine, _stored, _clock, (a, b, c) = started(3)
    engine.post(a, "", kind="pass", until="message")
    engine.post(b, "", kind="pass")
    assert waiting(engine) == {"a"}, "a pass is not a message"
    engine.post(c, "Here is a real message.")
    assert waiting(engine) == set()
    assert engine.status_for(a) is TurnStatus.YOUR_TURN


def test_the_human_line_brings_every_waiting_seat_back() -> None:
    engine, _stored, _clock, (a, b, c) = started(3)
    engine.post(a, "", kind="pass", until="message")
    engine.post(b, "", kind="pass", until="message")
    engine.human_say("both of you, look at this")
    assert waiting(engine) == set()
    engine.take_new(c)
    engine.post(c, "", kind="pass")
    assert engine.status_for(a) is TurnStatus.YOUR_TURN


def test_when_every_seat_waits_the_table_pauses_and_says_why() -> None:
    engine, _stored, _clock, (a, b) = started(2)
    engine.post(a, "", kind="pass", until="message")
    engine.post(b, "", kind="pass", until="message")
    assert engine.state is State.PAUSED
    assert engine.status().pause_reason == messages.reason_all_waiting()
    engine.human_say("over to you")
    assert engine.state is State.RUNNING


def test_until_is_refused_on_a_message_on_a_spell_and_for_other_values() -> None:
    engine, stored, _clock, (a, _b, _c) = started(3)
    before = len(stored)
    with pytest.raises(Refusal):
        engine.post(a, "A real message.", until="message")
    with pytest.raises(Refusal):
        engine.post(a, "", kind="pass", until="message", heads_down="answer #1")
    with pytest.raises(Refusal):
        engine.post(a, "", kind="pass", until="tomorrow")
    assert len(stored) == before, "a refused post records nothing"


def test_a_restore_rebuilds_who_is_waiting() -> None:
    engine, stored, clock, (a, b, c) = started(3)
    engine.post(a, "", kind="pass", until="message")
    engine.post(b, "", kind="pass")
    assert waiting(restored(stored, clock)) == {"a"}
    engine.post(c, "a message")
    assert waiting(restored(stored, clock)) == set()
