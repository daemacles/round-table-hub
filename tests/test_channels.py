"""Derived channels: every transcript entry lands in work, ops or discussion.

The design the seats agreed and Jim approved (transcript of 2026-12-07, entries 5694 and
5750): the channel comes from fields the entry already records, a post that changes the
ledger is work even when it also argues a design, and every hub event is sorted. These
tests pin those rules, and check that each event type the hub's source can emit was
sorted on purpose rather than falling to ops by default.
"""

import importlib
import re
from pathlib import Path

import httpx
import pytest
from conftest import HubProcess
from test_engine import seated

from roundtable import channels
from roundtable.channels import Channel, classify
from roundtable.engine import Engine
from roundtable.entry import HUB, Entry, Kind
from roundtable.limits import Limits

SRC = Path(channels.__file__).parent

# How the hub's modules name the modules whose event constants they use.
ALIASES = {
    "rv": "restart_vote",
    "failover_mod": "failover",
    "compaction_mod": "compaction",
    "asks_mod": "asks",
    "leases_mod": "leases",
}


def entry(**fields: object) -> Entry:
    """An entry with harmless defaults for every field a test does not set."""
    base: dict[str, object] = {
        "seq": 1,
        "ts": "2026-12-08T00:00:00Z",
        "speaker": "a",
        "kind": Kind.MESSAGE,
        "text": "words",
        "round": 1,
    }
    base.update(fields)
    return Entry(**base)  # type: ignore[arg-type]


def event(kind: str) -> Entry:
    """A hub event entry of the given type."""
    return entry(speaker=HUB, kind=Kind.SYSTEM, text="hub", event={"type": kind})


def emitted_event_types() -> set[str]:
    """Every event type the hub's source writes as `"type": ...`, resolved to its string."""
    found: set[str] = set()
    pattern = re.compile(r'"type":\s*(?:"([a-z_]+)"|([A-Za-z_]+)\.([A-Z_]+))')
    for path in SRC.glob("*.py"):
        for literal, alias, name in pattern.findall(path.read_text()):
            if literal:
                found.add(literal)
                continue
            assert alias in ALIASES, f"{path.name}: unknown module alias {alias}"
            module = importlib.import_module(f"roundtable.{ALIASES[alias]}")
            found.add(getattr(module, name))
    return found


def test_every_event_type_the_hub_emits_is_sorted_on_purpose() -> None:
    # A new event type would still classify, as ops by default; this makes its author
    # decide, because an event that moves the ledger belongs to work.
    emitted = emitted_event_types()
    assert len(emitted) > 20, "the source scan found too few event types to trust"
    unsorted = emitted - channels.WORK_EVENTS - channels.OPS_EVENTS
    assert not unsorted, f"add these to WORK_EVENTS or OPS_EVENTS: {sorted(unsorted)}"


def test_no_event_type_is_both_work_and_ops() -> None:
    assert not channels.WORK_EVENTS & channels.OPS_EVENTS


@pytest.mark.parametrize("kind", sorted(channels.WORK_EVENTS))
def test_ledger_and_lease_events_are_work(kind: str) -> None:
    assert classify(event(kind)) is Channel.WORK


@pytest.mark.parametrize("kind", sorted(channels.OPS_EVENTS))
def test_hub_running_events_are_ops(kind: str) -> None:
    assert classify(event(kind)) is Channel.OPS


def test_an_event_type_the_hub_does_not_know_yet_is_ops() -> None:
    assert classify(event("something_new")) is Channel.OPS
    assert classify(entry(speaker=HUB, kind=Kind.SYSTEM, text="hub")) is Channel.OPS


def test_a_post_that_opens_or_updates_tasks_is_work_even_with_design_prose() -> None:
    opens = entry(text="a long design argument", tasks=({"title": "t", "owns": []},))
    updates = entry(
        kind=Kind.PASS, text="", task_updates=({"id": "T1", "claim": True},)
    )
    assert classify(opens) is Channel.WORK
    assert classify(updates) is Channel.WORK


def test_a_post_that_opens_or_strikes_an_ask_is_work() -> None:
    # The hub's own ask events are work, so the posts that open and strike asks are too.
    assert classify(entry(text="Jim, do x", asks=("do x",))) is Channel.WORK
    assert classify(entry(kind=Kind.PASS, text="", closes=("A1",))) is Channel.WORK


def test_a_human_line_that_creates_a_task_is_work() -> None:
    # The human's /create-task is recorded as a message carrying the new task.
    line = entry(speaker="jim", text="/create-task x", tasks=({"title": "x"},))
    assert classify(line) is Channel.WORK


def test_a_catch_up_pass_is_ops() -> None:
    assert classify(entry(kind=Kind.PASS, text="while you were out", catchup=True)) is (
        Channel.OPS
    )


def test_a_compaction_review_post_is_ops_unless_it_changes_the_ledger() -> None:
    # Jim, entry 6058: self-reviews and peer reviews are running the hub, not discussion.
    assert classify(entry(text="self-review: clean", review=True)) is Channel.OPS
    assert classify(entry(kind=Kind.PASS, text="", review=True)) is Channel.OPS
    opened = entry(review=True, tasks=({"title": "t", "owns": ["x.py"]},))
    assert classify(opened) is Channel.WORK


def test_plain_speech_passes_and_private_lines_are_discussion() -> None:
    assert classify(entry()) is Channel.DISCUSSION
    assert classify(entry(kind=Kind.PASS, text="")) is Channel.DISCUSSION
    assert classify(entry(speaker="jim", text="why?", to="a")) is Channel.DISCUSSION


def test_parse_reads_names_in_any_case_and_treats_empty_as_no_filter() -> None:
    assert channels.parse(None) is None
    assert channels.parse([]) is None
    assert channels.parse(["Work", " ops "]) == {Channel.WORK, Channel.OPS}


def test_parse_refuses_an_unknown_name_and_lists_the_valid_ones() -> None:
    with pytest.raises(ValueError, match="work, ops, discussion"):
        channels.parse(["chatter"])


# ----- Reading the transcript by channel ------------------------------------------------------


def two_seat_session() -> tuple[Engine, str, list[int]]:
    """A running session in which a posts design prose and b opens a task, then a passes.

    Returns the engine, b's key, and the sequence numbers of the three posts in order.
    """
    engine = Engine(
        Limits(random_first=False), sink=lambda _e: None, clock=lambda: 1.0e9
    )
    a = engine.join("a", "agent a").key
    b = engine.join("b", "agent b").key
    engine.start("goal")
    seqs = [
        engine.post(a, "a design argument"),
        engine.post(b, "opening work", tasks=[{"title": "t", "owns": ["x.py"]}]),
        engine.post(a, "", kind="pass"),
    ]
    return engine, b, seqs


def test_reading_one_channel_returns_only_its_entries() -> None:
    engine, b, (design, opening, passed) = two_seat_session()
    page, more = engine.read_transcript(b, 0, channels=frozenset({Channel.DISCUSSION}))
    assert [e.seq for e in page] == [design, passed] and more is None
    page, _ = engine.read_transcript(b, 0, channels=frozenset({Channel.WORK}))
    assert [e.seq for e in page] == [opening]
    page, _ = engine.read_transcript(b, 0, channels=frozenset({Channel.OPS}))
    assert page and all(e.kind is Kind.SYSTEM for e in page)


def test_a_filtered_page_fills_to_the_limit_and_resumes_after_its_last_entry() -> None:
    # Ops entries sit between the two discussion posts, so a filter that only looked
    # inside one unfiltered page would come back short or skip the second post.
    engine, b, (design, _opening, passed) = two_seat_session()
    only = frozenset({Channel.DISCUSSION})
    page, more = engine.read_transcript(b, 0, limit=1, channels=only)
    assert [e.seq for e in page] == [design] and more == design + 1
    page, more = engine.read_transcript(b, more - 1, limit=1, channels=only)
    assert [e.seq for e in page] == [passed]


def test_the_hub_marks_the_posts_made_on_review_turns_and_only_those() -> None:
    # With no turns to wait, b reviews itself on its next turn and c, the next holder,
    # reviews b; every other post stays discussion.
    engine, stored, _clock, keys = seated(3, review_after_turns=0)
    engine.start("goal")
    named = dict(zip(("a", "b", "c"), keys, strict=True))
    engine.report_compaction("b")
    posts = []
    for _ in range(4):
        holder = engine.status().holder or ""
        prompt = engine.review_prompt(holder)
        seq = engine.post(named[holder], f"{holder} posts")
        posts.append((holder, bool(prompt), seq))
    by_seq = {e.seq: e for e in stored}
    assert [(h, asked) for h, asked, _ in posts] == [
        ("a", False),
        ("b", True),
        ("c", True),
        ("a", False),
    ]
    for _holder, asked, seq in posts:
        written = by_seq[seq]
        assert written.review is asked
        assert classify(written) is (Channel.OPS if asked else Channel.DISCUSSION)
        assert Entry.from_json(written.to_json()).review is asked


def test_no_filter_reads_every_entry_as_before() -> None:
    engine, b, _ = two_seat_session()
    every, _ = engine.read_transcript(b, 0, limit=500)
    assert len(every) == engine.status().last_seq


def test_the_browser_gets_each_entrys_channel(hub: HubProcess) -> None:
    # The page filters on this field, so every entry it is sent must carry a valid one.
    httpx.post(f"{hub.base}/human/line", json={"line": "a question for the table"})
    data = httpx.get(f"{hub.base}/human/events", params={"since_seq": 0}).json()
    by_text = {e["text"]: e["channel"] for e in data["entries"]}
    assert set(by_text.values()) <= {c.value for c in Channel}
    assert by_text["a question for the table"] == "discussion"
