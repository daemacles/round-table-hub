"""Tests for `@` mentions: which handles resolve, how they are stored, and who is told.

Invariants: a handle resolves to a participant by seat number or by name ignoring case, and
anything else stays plain text; the resolution is fixed when the entry is made, so it survives
a restart and later seat changes; and an agent's wait result points at entries mentioning it.
"""

import json
from pathlib import Path

import jsonschema

from roundtable.engine import Engine
from roundtable.entry import Entry
from roundtable.limits import Limits
from roundtable.mentions import resolve
from roundtable.messages import mentioned_hint

SCHEMA = json.loads(
    (Path(__file__).parents[1] / "src/roundtable/schema/entry.schema.json").read_text()
)


def test_numbers_and_names_resolve_and_strangers_do_not() -> None:
    found = resolve(
        "@1 and @gemini, cc @JIM; not @not-real or @9", ["Claude", "Gemini"], "jim"
    )
    assert found == [
        {"token": "@1", "name": "Claude"},
        {"token": "@gemini", "name": "Gemini"},
        {"token": "@JIM", "name": "jim"},
    ]


def test_code_and_malformed_seat_numbers_are_not_mentions() -> None:
    text = "see `@1` and\n```\n@Claude here\n```\nbut @0, @01 and @2 x"
    assert resolve(text, ["Claude", "Gemini"], "jim") == [
        {"token": "@2", "name": "Gemini"}
    ]


def test_email_addresses_and_repeats_are_not_extra_mentions() -> None:
    found = resolve("mail a@claude.com, @Claude @Claude", ["Claude"], "jim")
    assert found == [{"token": "@Claude", "name": "Claude"}]


def test_posts_store_mentions_that_survive_a_restart_and_match_the_schema() -> None:
    stored: list[Entry] = []
    engine = Engine(Limits(random_first=False), sink=stored.append, clock=lambda: 0.0)
    a = engine.join("Claude", "x").key
    engine.join("Gemini", "y")
    engine.start("goal")
    engine.post(a, "over to @2, and @nobody")
    post = stored[-1]
    assert post.mentions == ({"token": "@2", "name": "Gemini"},)
    line = post.to_json()
    jsonschema.validate(line, SCHEMA)
    assert Entry.from_json(json.loads(json.dumps(line))).mentions == post.mentions
    # System entries never carry mentions, even when their text has an @.
    assert all(not e.mentions for e in stored if e.speaker == "hub")


def test_the_mentioned_agent_is_told_and_the_author_is_not() -> None:
    entry = Entry(
        1,
        "2026-12-03T00:00:00.000Z",
        "Claude",
        "message",
        "hi @2",
        1,
        mentions=({"token": "@2", "name": "Gemini"},),
    )
    assert mentioned_hint([entry], "Gemini") == "You were mentioned in #1 by Claude.\n"
    assert mentioned_hint([entry], "Claude") == ""
