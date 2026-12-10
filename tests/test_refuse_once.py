"""Posts the hub holds back once per turn and accepts when sent again.

A warning given after a post is recorded did not stop two mistakes. Seats kept asking
the human to decide in prose with no asks, so the request never reached the human's
list; docs/notes/meta-log.md row 79 records it. A seat also passed over a human question
that arrived during its turn, after its wait had returned, at transcript entries #7918
to #7921. The hub now refuses each such post the first time and records nothing, then
accepts the same post sent again in that turn. These tests pin what is refused, that
the resend goes through, that a later turn or a newer line starts afresh, and the cases
that must never be refused.
"""

import pytest
from test_tasks import started

from roundtable.engine import Engine, Refusal, TurnStatus

ASK = "@Jim, should we push to dexiotites?"


def spoken(engine: Engine) -> list[str]:
    """Returns the text of every seat message and pass recorded, oldest first."""
    return [e.text for e in engine.entries if e.speaker in ("a", "b", "c")]


def test_a_prose_request_is_refused_once_then_accepted() -> None:
    engine, _stored, _clock, (a, b, _c) = started(3)
    with pytest.raises(Refusal) as refused:
        engine.post(a, ASK)
    assert ASK in str(refused.value), "the draft comes back in the refusal"
    assert ASK not in spoken(engine), "a refused post records nothing"
    assert engine.status_for(a) is TurnStatus.YOUR_TURN, "the seat keeps its turn"

    engine.post(a, ASK)
    assert spoken(engine).count(ASK) == 1
    assert engine.status_for(b) is TurnStatus.YOUR_TURN


def test_a_request_carrying_asks_or_plain_information_is_not_refused() -> None:
    engine, _stored, _clock, (a, b, c) = started(3)
    engine.post(a, ASK, asks=["Decide whether to push to dexiotites"])
    engine.post(b, "@Jim on #2419: agreed.")
    engine.post(c, "", kind="pass")
    assert len(spoken(engine)) == 3


def test_the_resend_counts_only_within_the_turn_it_was_refused_in() -> None:
    engine, _stored, _clock, (a, b, c) = started(3)
    with pytest.raises(Refusal):
        engine.post(a, ASK)
    engine.post(a, "Something else, after all.")
    engine.post(b, "", kind="pass")
    engine.post(c, "", kind="pass")
    engine.human_say("go on")
    for key in (a, b, c):
        if engine.status_for(key) is TurnStatus.YOUR_TURN:
            engine.take_new(key)
            with pytest.raises(Refusal):
                engine.post(key, ASK)
            return
    raise AssertionError("no seat holds the token")


def test_a_pass_over_a_human_line_from_the_seats_own_turn_is_refused_once() -> None:
    engine, _stored, _clock, (a, b, _c) = started(3)
    engine.human_say("blue, and keep going")
    with pytest.raises(Refusal) as refused:
        engine.post(a, "", kind="pass")
    assert "blue, and keep going" in str(refused.value), "the refusal quotes the line"
    assert engine.status_for(a) is TurnStatus.YOUR_TURN

    engine.post(a, "", kind="pass")
    assert engine.status_for(b) is TurnStatus.YOUR_TURN


def test_a_seat_that_read_the_line_may_pass_at_once() -> None:
    engine, _stored, _clock, (a, b, _c) = started(3)
    engine.human_say("blue, and keep going")
    engine.take_new(a)
    engine.post(a, "", kind="pass")
    assert engine.status_for(b) is TurnStatus.YOUR_TURN


def test_a_message_over_a_human_line_is_not_refused() -> None:
    """Only a pass ignores the line; a message at least says something."""
    engine, _stored, _clock, (a, b, _c) = started(3)
    engine.human_say("blue, and keep going")
    engine.post(a, "Taking blue.")
    assert engine.status_for(b) is TurnStatus.YOUR_TURN


def test_a_human_line_from_before_the_turn_began_does_not_refuse_a_pass() -> None:
    """The wait that hands over the token delivers it, so the seat has been sent it."""
    engine, _stored, _clock, (a, b, c) = started(3)
    engine.human_say("for whoever is next")
    engine.take_new(a)
    engine.post(a, "", kind="pass")
    # The line came in during a's turn, so b's grant already carries it.
    engine.post(b, "", kind="pass")
    assert engine.status_for(c) is TurnStatus.YOUR_TURN


def test_a_private_line_to_another_seat_does_not_refuse_a_pass() -> None:
    engine, _stored, _clock, (a, b, _c) = started(3)
    engine.human_msg("b", "just for you")
    engine.post(a, "", kind="pass")
    assert engine.status_for(b) is TurnStatus.YOUR_TURN


def test_a_newer_human_line_after_the_refusal_refuses_the_resend_too() -> None:
    engine, _stored, _clock, (a, _b, _c) = started(3)
    engine.human_say("first thought")
    with pytest.raises(Refusal):
        engine.post(a, "", kind="pass")
    engine.human_say("second thought")
    with pytest.raises(Refusal) as refused:
        engine.post(a, "", kind="pass")
    assert "second thought" in str(refused.value)
    engine.post(a, "", kind="pass")


def test_a_different_prose_request_in_the_same_turn_is_refused_too() -> None:
    engine, _stored, _clock, (a, _b, _c) = started(3)
    with pytest.raises(Refusal):
        engine.post(a, ASK)
    with pytest.raises(Refusal):
        engine.post(a, "@Jim, which threshold do you want?")
    engine.post(a, ASK)
    assert ASK in spoken(engine)


def test_both_rules_in_one_turn_keep_their_own_resend() -> None:
    """A refused pass, then a refused prose request: the pass sent again still goes."""
    engine, _stored, _clock, (a, b, _c) = started(3)
    engine.human_say("blue, and keep going")
    with pytest.raises(Refusal):
        engine.post(a, "", kind="pass")
    with pytest.raises(Refusal):
        engine.post(a, ASK)
    engine.post(a, "", kind="pass")
    assert engine.status_for(b) is TurnStatus.YOUR_TURN


def test_a_line_seen_during_lookahead_does_not_refuse_a_pass() -> None:
    """A seat that previewed the line while waiting has been sent it."""
    engine, _stored, _clock, (a, b, _c) = started(3)
    engine.post(a, "", kind="pass")
    engine.human_say("for b")
    engine.take_lookahead(b)
    engine.post(b, "", kind="pass")
    assert engine.status_for(b) is not TurnStatus.YOUR_TURN


def test_a_seats_reply_to_the_human_does_not_refuse_a_pass() -> None:
    """Only the human's own lines to the table count, not a private exchange."""
    engine, _stored, _clock, (a, b, _c) = started(3)
    engine.human_msg("b", "a question for b alone")
    engine.reply(b, "an answer for jim")
    engine.post(a, "", kind="pass")
    assert engine.status_for(b) is TurnStatus.YOUR_TURN


def test_a_refused_pass_returns_its_draft_text() -> None:
    engine, _stored, _clock, (a, _b, _c) = started(3)
    engine.human_say("blue, and keep going")
    with pytest.raises(Refusal) as refused:
        engine.post(a, "Nothing from me this round.", kind="pass")
    assert "Nothing from me this round." in str(refused.value)


def test_a_pass_in_a_later_turn_is_refused_afresh() -> None:
    engine, _stored, _clock, (a, b, c) = started(3)
    engine.human_say("first")
    with pytest.raises(Refusal):
        engine.post(a, "", kind="pass")
    engine.post(a, "", kind="pass")
    engine.take_new(b)
    engine.post(b, "", kind="pass")
    engine.take_new(c)
    engine.post(c, "", kind="pass")
    engine.human_say("again")
    for key in (a, b, c):
        if engine.status_for(key) is TurnStatus.YOUR_TURN:
            engine.take_new(key)
            engine.human_say("and once more")
            with pytest.raises(Refusal):
                engine.post(key, "", kind="pass")
            return
    raise AssertionError("no seat holds the token")


def test_a_seats_own_private_answer_does_not_refuse_its_pass() -> None:
    """A seat answers the human privately in its turn; its own line is not unread."""
    engine, _stored, _clock, (a, b, _c) = started(3)
    engine.human_msg("a", "a question for a alone")
    engine.take_new(a)
    engine.reply(a, "an answer for jim")
    engine.post(a, "", kind="pass")
    assert engine.status_for(b) is TurnStatus.YOUR_TURN
