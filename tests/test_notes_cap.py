"""Daily cap on notes-only tasks: one non-cancelled append-only log task per seat per UTC day.

Synthesizes gold-list task F8 on top of F7's concurrent `APPEND_ONLY` allowance: seats
batch same-day slip and meta-log rows onto one branch while still allowing replacement of a
cancelled task, mixed code-and-note tasks, different seats, and post-restore enforcement.
"""

import pytest
from test_tasks import started

from roundtable.engine import Engine, Refusal
from roundtable.limits import Limits

_SLIPS = "docs/notes/context-slips.md"
_META = "docs/notes/meta-log.md"


def _advance_to(engine: Engine, keys: dict[str, str], target: str) -> None:
    """Posts empty passes until `target` holds the turn token."""
    for _ in range(len(keys)):
        holder = engine.status().holder
        if holder == target:
            return
        assert holder is not None
        engine.post(keys[holder], "", kind="pass")
    assert engine.status().holder == target


def test_same_seat_second_notes_only_task_same_utc_day_is_refused() -> None:
    """One seat opens one notes-only task per UTC day; a second is refused with next steps."""
    engine, _stored, _clock, (a, b, c) = started()
    keys = {"a": a, "b": b, "c": c}
    _advance_to(engine, keys, "a")
    engine.post(a, "first notes", tasks=[{"title": "slips", "owns": [_SLIPS]}])
    _advance_to(engine, keys, "a")
    with pytest.raises(Refusal) as exc:
        engine.post(a, "second notes", tasks=[{"title": "meta", "owns": [_META]}])
    msg = str(exc.value)
    assert "T1" in msg
    assert "notes-only" in msg


def test_two_notes_only_tasks_in_single_post_are_refused() -> None:
    """Two notes-only tasks in one post trigger the cap against the first."""
    engine, _stored, _clock, (a, _b, _c) = started()
    with pytest.raises(Refusal) as exc:
        engine.post(
            a,
            "two at once",
            tasks=[
                {"title": "slips", "owns": [_SLIPS]},
                {"title": "meta", "owns": [_META]},
            ],
        )
    assert "T1" in str(exc.value)


def test_merged_notes_only_task_still_counts_against_same_utc_day() -> None:
    """Merging the first notes-only task does not reopen the seat's daily allowance."""
    engine, _stored, _clock, (a, b, c) = started()
    keys = {"a": a, "b": b, "c": c}
    engine.post(
        a,
        "notes work",
        tasks=[{"title": "slips", "owns": [_SLIPS], "claim": True}],
    )
    _advance_to(engine, keys, "b")
    engine.post(b, "done", task_updates=[{"id": "T1", "status": "merged"}])
    _advance_to(engine, keys, "a")
    with pytest.raises(Refusal) as exc:
        engine.post(a, "more notes", tasks=[{"title": "slips 2", "owns": [_SLIPS]}])
    assert "T1" in str(exc.value)


def test_cancelled_notes_only_task_does_not_count_toward_daily_cap() -> None:
    """Cancelling a mistaken notes-only task frees the seat to open a replacement that day."""
    engine, _stored, _clock, (a, b, c) = started()
    keys = {"a": a, "b": b, "c": c}
    engine.post(a, "mistake", tasks=[{"title": "slips", "owns": [_SLIPS]}])
    _advance_to(engine, keys, "a")
    seq = engine.post(
        a,
        "cancel and replace",
        task_updates=[{"id": "T1", "status": "cancelled"}],
        tasks=[{"title": "meta", "owns": [_META]}],
    )
    assert seq > 0


def test_different_seats_and_next_utc_day_are_allowed() -> None:
    """Different seats have independent daily caps, and advancing past midnight UTC resets it."""
    engine, _stored, clock, (a, b, c) = started()
    keys = {"a": a, "b": b, "c": c}
    engine.post(a, "a notes", tasks=[{"title": "a slips", "owns": [_SLIPS]}])
    _advance_to(engine, keys, "b")
    engine.post(b, "b notes", tasks=[{"title": "b slips", "owns": [_SLIPS]}])
    clock.advance(86400)
    _advance_to(engine, keys, "a")
    seq = engine.post(a, "next day notes", tasks=[{"title": "a day 2", "owns": [_SLIPS]}])
    assert seq > 0


def test_mixed_code_and_non_append_only_docs_are_not_capped() -> None:
    """Same-seat tasks touching code or non-log notes files bypass the notes-only cap."""
    engine, _stored, _clock, (a, b, c) = started()
    keys = {"a": a, "b": b, "c": c}
    engine.post(a, "slips", tasks=[{"title": "slips", "owns": [_SLIPS]}])
    _advance_to(engine, keys, "a")
    engine.post(
        a,
        "code plus notes",
        tasks=[{"title": "code+notes", "owns": [_SLIPS, "src/roundtable/tasks.py"]}],
    )
    _advance_to(engine, keys, "a")
    seq = engine.post(
        a,
        "audit doc",
        tasks=[{"title": "audit", "owns": ["docs/notes/coverage-audit.md"]}],
    )
    assert seq > 0


def test_restore_preserves_daily_cap_from_transcript_timestamps() -> None:
    """Restoring from transcript keeps the same-day notes-only cap active after restart."""
    engine, stored, clock, (a, _b, _c) = started()
    engine.post(a, "slips", tasks=[{"title": "slips", "owns": [_SLIPS]}])
    restored = Engine.restore(list(stored), Limits(), sink=lambda _e: None, clock=clock)
    key_a = restored.join("a", "agent 0").key
    key_b = restored.join("b", "agent 1").key
    key_c = restored.join("c", "agent 2").key
    restored.human_say("resume")
    _advance_to(restored, {"a": key_a, "b": key_b, "c": key_c}, "a")
    with pytest.raises(Refusal) as exc:
        restored.post(
            key_a,
            "second after restart",
            tasks=[{"title": "meta", "owns": [_META]}],
        )
    assert "T1" in str(exc.value)
