"""The Entry record: which optional fields appear in the stored mapping.

to_json is the transcript's wire format: optional collections appear only when they carry
something, so untouched entries stay small and a reader can tell "absent" from "empty".
from_json must rebuild an entry that stores identically.
"""

from typing import Any

from roundtable.entry import Entry, Kind


def entry(**overrides: Any) -> Entry:
    """One entry with neutral defaults, overridden per test."""
    fields: dict[str, Any] = {
        "seq": 1,
        "ts": "2026-12-04T00:00:00Z",
        "speaker": "a",
        "kind": Kind.MESSAGE,
        "text": "x",
        "round": 2,
    }
    fields.update(overrides)
    return Entry(**fields)


def test_to_json_omits_optional_fields_that_carry_nothing() -> None:
    out = entry().to_json()
    assert out == {
        "seq": 1,
        "ts": "2026-12-04T00:00:00Z",
        "speaker": "a",
        "kind": "message",
        "text": "x",
        "round": 2,
        "done": False,
    }


def test_to_json_carries_every_optional_field_that_carries_something() -> None:
    full = entry(
        kind=Kind.PASS,
        text="",
        done=True,
        event={"type": "set", "name": "max_rounds", "value": 5},
        mentions=({"token": "@b", "name": "b"},),
        asks=("do it",),
        closes=("A1",),
        tasks=({"title": "t", "owns": ["p"]},),
        task_updates=({"id": "T1", "status": "pushed"},),
    )
    out = full.to_json()
    assert out["event"]["type"] == "set"
    assert out["mentions"] == [{"token": "@b", "name": "b"}]
    assert out["asks"] == ["do it"]
    assert out["closes"] == ["A1"]
    assert out["tasks"] == [{"title": "t", "owns": ["p"]}]
    assert out["task_updates"] == [{"id": "T1", "status": "pushed"}]
    assert out["done"] is True


def test_from_json_round_trips_a_full_entry() -> None:
    full = entry(
        event={"type": "join", "name": "a"},
        mentions=({"token": "@b", "name": "b"},),
        asks=("do it",),
        closes=("A1",),
        tasks=({"title": "t"},),
        task_updates=({"id": "T1", "claim": True},),
    )
    assert Entry.from_json(full.to_json()) == full
