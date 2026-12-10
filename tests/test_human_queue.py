"""A human message arrives immediately during a turn, and legacy queue files recover safely.

Human messages no longer wait in a hub-side queue during an active turn (transcript
entry 3299): `human_say` writes straight to the transcript so waiting seats see it at once.
Any `<session>-human-queue.json` left by an older hub is still adopted once on `Engine.restore`
and checked against the stored sequence numbers so restarts neither drop nor duplicate lines.

The store is real but small: `hub_ports.MemoryHumanQueue` for the engine's own rules and
`hub_ports.FileHumanQueue` for the file, with a fake that raises to stand for the process
dying. `Engine.restore` is the restart, as in `tests/test_engine.py`.
"""

import pytest
from test_engine import FakeClock

from roundtable import cli, hub_ports
from roundtable.engine import Engine, QueuedMessage, TurnStatus
from roundtable.entry import Entry
from roundtable.limits import Limits


class DeadProcess(Exception):
    """Stands for the hub stopping: nothing after it runs, in the engine or the test."""


class CrashingStore:
    """A queue store that stops the process on its `fail_on`-th write.

    Attributes:
        items: What the store holds, as `load` would answer it.
        writes: Every list written, oldest first, so a test can read what survived.
    """

    def __init__(self, fail_on: int | None = None) -> None:
        """Starts empty; raises `DeadProcess` on write number `fail_on`, if given."""
        self.items: tuple[dict[str, object], ...] = ()
        self.writes: list[list[dict[str, object]]] = []
        self._fail_on = fail_on

    def arm(self, fail_on: int | None) -> None:
        """Sets which write kills the process; `None` for a healthy one.

        A restore is a new process, so a test that crashed on purpose disarms before it:
        what is under test is what the store holds, not the fake's memory of dying.
        """
        self._fail_on = fail_on

    def load(self) -> tuple[dict[str, object], ...]:
        """Returns the stored messages."""
        return self.items

    def save(self, items: list[dict[str, object]]) -> None:
        """Stores `items`, or stops the process where the test asked it to die."""
        if self._fail_on is not None and len(self.writes) + 1 == self._fail_on:
            raise DeadProcess
        self.writes.append([dict(item) for item in items])
        self.items = tuple(dict(item) for item in items)


def make(queue: object | None = None) -> tuple[Engine, list[Entry], FakeClock, list[str]]:
    """A two-seat engine that has started, with `queue` as its waiting-message store.

    Returns:
        The engine, the entries its sink collected, its clock, and both seats' keys.
    """
    stored: list[Entry] = []
    clock = FakeClock()
    engine = Engine(
        Limits(random_first=False), sink=stored.append, clock=clock, queue=queue
    )
    keys = [engine.join("claude", "Claude Code").key, engine.join("gemini", "Antigravity").key]
    engine.start("goal")
    return engine, stored, clock, keys


def end_turn(engine: Engine, keys: list[str]) -> None:
    """Ends the turn in progress by passing, whichever seat holds the token, after reading."""
    for key in keys:
        if engine.status_for(key) is TurnStatus.YOUR_TURN:
            engine.take_new(key)
            engine.post(key, "", kind="pass")
            return
    raise AssertionError("no seat holds the token")


def human_lines(stored: list[Entry]) -> list[str]:
    """The human's recorded messages, in transcript order."""
    return [entry.text for entry in stored if entry.speaker == "jim"]


def holder(engine: Engine) -> str | None:
    """The seat holding the token, which is when a human message has to wait."""
    return engine.status().holder


# ----- immediate delivery during turns ---------------------------------------------------


def test_a_message_typed_during_a_turn_records_immediately_without_queueing() -> None:
    """Nothing waits in the queue store during a turn, and the holder keeps its turn."""
    store = hub_ports.MemoryHumanQueue()
    engine, stored, _clock, _keys = make(store)
    assert holder(engine) is not None, "expected a turn in progress"

    assert engine.human_say("change the plan") is False
    assert human_lines(stored) == ["change the plan"]
    assert store.load() == ()
    assert engine.status().queued == 0


def test_the_message_is_not_written_to_the_queue_file_during_a_turn(tmp_path) -> None:
    """Live messages go straight to the transcript without touching the legacy queue file."""
    path = tmp_path / "session-human-queue.json"
    engine, stored, _clock, _keys = make(
        hub_ports.FileHumanQueue(path, lambda _line: None)
    )
    engine.human_say("change the plan")

    assert human_lines(stored) == ["change the plan"]
    assert not path.exists()


def test_the_waiting_count_stays_zero_after_human_messages() -> None:
    """`status().queued` stays zero because each human message is recorded at once."""
    engine, stored, _clock, _keys = make(hub_ports.MemoryHumanQueue())
    engine.human_say("one")
    engine.human_say("two")
    assert engine.status().queued == 0
    assert human_lines(stored) == ["one", "two"]


# ----- a stop adopting a legacy queue file ------------------------------------------------


def test_a_stop_before_the_recording_loses_nothing() -> None:
    """Dying after stamping a legacy queue item: transcript lacked it, so restore records it."""
    store = hub_ports.MemoryHumanQueue()
    _engine, stored, _clock, _keys = make(store)
    stopped_at = stored[-1].seq
    store.save([{"text": "change the plan", "seq": stopped_at + 1}])

    reopened = Engine.restore(
        stored, Limits(), sink=stored.append, clock=FakeClock(), queue=store
    )

    assert human_lines(stored) == ["change the plan"]
    assert store.load() == ()
    assert reopened.status().queued == 0


def test_a_stop_after_the_recording_duplicates_nothing() -> None:
    """Dying just before clearing a legacy queue: transcript already has it, so restore leaves it."""
    store = hub_ports.MemoryHumanQueue()
    engine, stored, _clock, _keys = make(store)
    engine.human_say("change the plan")
    recorded_seq = stored[-1].seq
    store.save([{"text": "change the plan", "seq": recorded_seq}])

    reopened = Engine.restore(
        stored, Limits(), sink=stored.append, clock=FakeClock(), queue=store
    )

    assert human_lines(stored) == ["change the plan"]
    assert store.load() == ()
    assert reopened.status().queued == 0


def test_a_stop_between_two_messages_records_the_second_once() -> None:
    """Crash recovery on a legacy two-item flush skips what landed and records what did not."""
    store = CrashingStore(fail_on=3)
    engine, stored, _clock, keys = make(store)
    engine._human_queue = [QueuedMessage("first"), QueuedMessage("second")]
    recorded = engine._record_human

    def die_after_first(text: str) -> None:
        if human_lines(stored):
            raise DeadProcess
        recorded(text)

    engine._record_human = die_after_first  # type: ignore[method-assign]
    with pytest.raises(DeadProcess):
        end_turn(engine, keys)

    assert human_lines(stored) == ["first"]
    store.arm(None)
    reopened = Engine.restore(
        stored, Limits(), sink=stored.append, clock=FakeClock(), queue=store
    )

    assert human_lines(stored) == ["first", "second"]
    assert reopened.status().queued == 0


def test_a_clean_restart_adds_nothing() -> None:
    """A queue that was drained is not a queue that has something to say."""
    store = hub_ports.MemoryHumanQueue()
    engine, stored, _clock, keys = make(store)
    engine.human_say("change the plan")
    end_turn(engine, keys)
    assert store.load() == ()

    reopened = Engine.restore(
        stored, Limits(), sink=stored.append, clock=FakeClock(), queue=store
    )

    assert human_lines(stored) == ["change the plan"]
    assert reopened.status().queued == 0


def test_a_recovered_message_precedes_anything_typed_after_the_restart() -> None:
    """Legacy queued messages restore ahead of lines typed after the restart."""
    store = hub_ports.MemoryHumanQueue()
    _engine, stored, _clock, _keys = make(store)
    store.save([{"text": "typed during the turn", "seq": None}])

    reopened = Engine.restore(
        stored, Limits(), sink=stored.append, clock=FakeClock(), queue=store
    )
    reopened.human_say("typed after the restart")

    assert human_lines(stored) == ["typed during the turn", "typed after the restart"]


# ----- the store itself ------------------------------------------------------------------


def test_an_unreadable_queue_reopens_the_session_and_says_so(tmp_path) -> None:
    """A queue that cannot be read must not hold the whole session shut, nor be guessed at."""
    path = tmp_path / "session-human-queue.json"
    path.write_text("{not json", encoding="utf-8")
    warnings: list[str] = []

    assert hub_ports.FileHumanQueue(path, warnings.append).load() == ()
    assert warnings and "not JSON" in warnings[0]


def test_a_missing_queue_file_is_an_empty_queue(tmp_path) -> None:
    """The first message of a session is written before any file exists."""
    warnings: list[str] = []
    store = hub_ports.FileHumanQueue(tmp_path / "absent.json", warnings.append)
    assert store.load() == ()
    assert warnings == []


def test_the_file_store_writes_through_a_sibling_and_leaves_no_temporary(tmp_path) -> None:
    """A hub that dies mid-write must leave the previous list, not half a new one."""
    path = tmp_path / "session-human-queue.json"
    hub_ports.FileHumanQueue(path, lambda _line: None).save(
        [{"text": "one", "seq": None}, {"text": "two", "seq": 9}]
    )
    assert list(tmp_path.iterdir()) == [path], "a temporary file was left behind"
    assert hub_ports.FileHumanQueue(path, lambda _line: None).load() == (
        {"text": "one", "seq": None},
        {"text": "two", "seq": 9},
    )


def test_a_write_failure_is_reported_and_the_session_carries_on(tmp_path) -> None:
    """A read-only place to store the queue degrades the session; it does not stop a turn."""
    warnings: list[str] = []
    directory = tmp_path / "nope"
    directory.mkdir()
    directory.chmod(0o500)
    try:
        store = hub_ports.FileHumanQueue(directory / "queue.json", warnings.append)
        store.save([{"text": "one", "seq": None}])
    finally:
        directory.chmod(0o700)
    assert warnings and "could not write" in warnings[0]


def test_a_session_with_no_store_still_delivers_at_once() -> None:
    """Without a queue store, a human message still lands immediately."""
    engine, stored, _clock, _keys = make(None)
    assert engine.human_say("change the plan") is False
    assert human_lines(stored) == ["change the plan"]


def test_a_queued_message_carries_the_number_it_landed_at() -> None:
    """The stamp is the whole duplicate check, so its shape is part of the contract."""
    assert QueuedMessage("text").seq is None
    assert QueuedMessage("text", 12).seq == 12


def test_the_queue_file_belts_alongside_its_transcript(tmp_path) -> None:
    """Two sessions in one directory must not read each other's waiting messages."""
    transcript = tmp_path / "2026-12-05T15-00-00Z.jsonl"
    assert cli._queue_path(transcript) == tmp_path / "2026-12-05T15-00-00Z-human-queue.json"


def test_a_session_restored_in_the_lobby_adopts_any_legacy_queue(tmp_path) -> None:
    """The lobby restore path wires and clears any legacy queue store left on disk."""
    _lobby, _stored, clock, _keys = make(None)
    joined = Engine(Limits(random_first=False), sink=lambda _e: None, clock=clock)
    joined.join("claude", "Claude Code")
    joined.join("gemini", "Antigravity")  # a transcript with no round: the lobby

    path = tmp_path / "session-human-queue.json"
    store = hub_ports.FileHumanQueue(path, lambda _line: None)
    store.save([{"text": "typed before stop", "seq": None}])
    recorded: list[Entry] = []
    reopened = Engine.restore(
        list(joined._entries),
        Limits(),
        sink=recorded.append,
        clock=FakeClock(),
        queue=store,
    )
    assert reopened.state.name == "LOBBY", "the transcript has to reopen in the lobby"
    assert [e.text for e in recorded if e.speaker == "jim"] == ["typed before stop"]
    assert hub_ports.FileHumanQueue(path, lambda _line: None).load() == ()

    reopened.start("goal")
    reopened.human_say("typed during the first turn")
    assert [e.text for e in recorded if e.speaker == "jim"] == [
        "typed before stop",
        "typed during the first turn",
    ]
