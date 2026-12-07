"""Review prose withheld from a seat until it has judged the same tip itself.

A second reviewer read the first reviewer's verdict before writing its own, and
seconded it from the verdict rather than from the code; the hub now keeps a tip's
review prose from every seat that owes its own verdict on that tip, replacing the
entry's text with a pointer until the seat posts a verdict or passes (independent
review proposal 3, #3861). A verdict that seconds an earlier one and cites nothing
draws a warning in the post reply. The claimant, the author and the human always
read everything.
"""

import subprocess
from pathlib import Path

import pytest
from conftest import Agent, start_hub, stop_hub
from test_engine import seated

from roundtable.engine import Engine
from roundtable.limits import Limits

APPROVE = [{"id": "T1", "review": "approve", "tip": "abc1234"}]
PROSE = "read it line by line, the guard at the top holds, ship it"


def pushed_task() -> tuple[Engine, list, object, dict[str, str]]:
    """Builds a session where a has claimed and pushed T1 and b has reviewed the tip."""
    engine, stored, clock, keys = seated(3)
    engine.start("goal")
    a, b, c = keys
    engine.post(a, "work", tasks=[{"title": "one", "owns": ["one"], "claim": True}])
    engine.post(b, "", kind="pass")
    engine.post(c, "", kind="pass")
    engine.post(
        a, "pushed", task_updates=[{"id": "T1", "status": "pushed", "branch": "agents/one"}]
    )
    engine.post(b, PROSE, task_updates=APPROVE)
    return engine, stored, clock, {"a": a, "b": b, "c": c}


def text_for(engine: Engine, key: str, speaker: str) -> str:
    """Returns what `key`'s latest delivery shows of `speaker`'s newest post."""
    page = engine.take_new(key)
    return next(e.text for e in reversed(page) if e.speaker == speaker)


def test_a_pending_reviewer_meets_a_pointer_not_the_prose() -> None:
    engine, _stored, _clock, keys = pushed_task()
    text = text_for(engine, keys["c"], "b")
    assert PROSE not in text
    assert "withheld" in text and "T1" in text and "abc1234" in text


def test_the_pointer_keeps_the_entrys_place_and_hides_the_verdict() -> None:
    engine, _stored, _clock, keys = pushed_task()
    page = engine.take_new(keys["c"])
    entry = next(e for e in reversed(page) if e.speaker == "b")
    assert entry.task_updates == (), "the verdict itself must not ride along"
    assert entry.seq is not None and entry.kind == "message"


def test_the_claimant_reads_every_verdict() -> None:
    engine, _stored, _clock, keys = pushed_task()
    assert PROSE in text_for(engine, keys["a"], "b")


def test_the_human_reads_every_verdict() -> None:
    engine, _stored, _clock, _keys = pushed_task()
    entries, _more = engine.read_transcript(None, 0)
    assert any(e.text == PROSE for e in entries)


def test_an_earlier_verdict_on_another_tip_still_blinds() -> None:
    engine, _stored, _clock, keys = pushed_task()
    engine.post(keys["c"], "first tip looked right", task_updates=APPROVE)
    engine.post(keys["a"], "", kind="pass")
    engine.post(
        keys["b"],
        "second tip too: docs/SPEC.md covers it",
        task_updates=[{"id": "T1", "review": "approve", "tip": "def4321"}],
    )
    text = text_for(engine, keys["c"], "b")
    assert "second tip too" not in text, "a new tip needs a new independent verdict"


def test_a_verdict_on_the_tip_releases_the_prose() -> None:
    engine, _stored, _clock, keys = pushed_task()
    text_for(engine, keys["c"], "b")  # c has met the pointer
    engine.post(keys["c"], "my own read agrees", task_updates=APPROVE)
    entries, _more = engine.read_transcript(keys["c"], 0)
    assert any(e.text == PROSE for e in entries)


def test_a_pass_after_the_review_releases_the_prose() -> None:
    engine, _stored, _clock, keys = pushed_task()
    text_for(engine, keys["c"], "b")
    engine.post(keys["c"], "", kind="pass")
    entries, _more = engine.read_transcript(keys["c"], 0)
    assert any(e.text == PROSE for e in entries)


def test_a_finished_task_reveals_its_reviews() -> None:
    engine, _stored, _clock, keys = pushed_task()
    text_for(engine, keys["c"], "b")  # c meets the pointer, and says nothing of it
    engine.post(keys["c"], "looking")
    engine.post(keys["a"], "done", task_updates=[{"id": "T1", "status": "merged"}])
    entries, _more = engine.read_transcript(keys["c"], 0)
    assert any(e.text == PROSE for e in entries)


def test_a_restarted_hub_blinds_the_same_way() -> None:
    _engine, stored, clock, _keys = pushed_task()
    again = Engine.restore(list(stored), Limits(), sink=stored.append, clock=clock)
    page = again.join("c", "back after the restart").entries
    assert all(PROSE not in e.text for e in page if e.speaker == "b")


def test_a_first_verdict_on_a_tip_seconds_nothing() -> None:
    engine, stored, _clock, _keys = pushed_task()
    seq_b = next(e.seq for e in reversed(stored) if e.speaker == "b")
    assert engine.seconded_reviews(seq_b) == ()


def test_a_seconding_verdict_without_evidence_is_named() -> None:
    engine, _stored, _clock, keys = pushed_task()
    seq_c = engine.post(keys["c"], "what b says", task_updates=APPROVE)
    assert engine.seconded_reviews(seq_c) == ("T1",)


def test_a_seconding_verdict_with_evidence_is_left_alone() -> None:
    engine, _stored, _clock, keys = pushed_task()
    seq_c = engine.post(
        keys["c"],
        "the guard at src/roundtable/engine.py:612 holds here too",
        task_updates=APPROVE,
    )
    assert engine.seconded_reviews(seq_c) == ()


def test_a_seconding_verdict_citing_only_an_entry_is_still_named() -> None:
    engine, _stored, _clock, keys = pushed_task()
    seq_b = next(e.seq for e in reversed(engine._entries) if e.speaker == "b")
    seq_c = engine.post(
        keys["c"], f"agree with {seq_b}, see #{seq_b}", task_updates=APPROVE
    )
    assert engine.seconded_reviews(seq_c) == ("T1",), (
        "an entry number names where the first verdict lives, not what was checked"
    )


def test_a_tip_written_to_different_lengths_is_the_same_tip() -> None:
    engine, _stored, _clock, keys = pushed_task()
    engine.post(keys["c"], "", kind="pass")
    engine.post(keys["a"], "", kind="pass")
    engine.post(
        keys["b"],
        "the long tip reads right",
        task_updates=[
            {"id": "T1", "review": "approve", "tip": "abcdef90123456789012345678901234567890"}
        ],
    )
    seq_c = engine.post(
        keys["c"], "ditto on the long tip", task_updates=[{"id": "T1", "review": "approve", "tip": "abcdef9"}]
    )
    assert engine.seconded_reviews(seq_c) == ("T1",)


def pushed_branch(repo: Path) -> None:
    """Gives the hub's own repository a `main` and an `agents/one` commit ahead of it."""

    def git(*args: str) -> None:
        subprocess.run(
            [
                "git", "-C", str(repo),
                "-c", "user.name=tester", "-c", "user.email=t@example.invalid",
                *args,
            ],
            check=True,
            capture_output=True,
        )

    git("commit", "--allow-empty", "-m", "root")
    git("checkout", "-q", "-b", "agents/one")
    git("commit", "--allow-empty", "-m", "work")
    git("checkout", "-q", "main")


@pytest.mark.anyio
async def test_a_live_hub_blinds_the_pending_reviewer_and_flags_the_second(
    tmp_path: Path,
) -> None:
    """The whole route through a real hub: the withheld page and the warning reply.

    The engine tests prove the prose is held and the seconding found; this proves the
    hub actually delivers the one and appends the other, which is where the wiring
    between the engine's answers and a seat's reply can go missing.
    """
    hub = start_hub(tmp_path, "--random-first", "false")
    pushed_branch(tmp_path / "hub-repo")
    try:
        async with (
            Agent(hub.url, "a") as a,
            Agent(hub.url, "b") as b,
            Agent(hub.url, "c") as c,
        ):
            await a.join()
            await b.join()
            await c.join()
            assert hub.human("/start blind review")["ok"]
            ok, text = await a.call(
                "post",
                key=a.key,
                text="work",
                tasks=[{"title": "one", "owns": ["one"], "claim": True}],
            )
            assert ok, text
            await b.wait_until("your_turn")
            assert (await b.post("", kind="pass"))[0]
            await c.wait_until("your_turn")
            assert (await c.post("", kind="pass"))[0]
            await a.wait_until("your_turn")
            ok, text = await a.call(
                "post",
                key=a.key,
                text="pushed",
                task_updates=[{"id": "T1", "status": "pushed", "branch": "agents/one"}],
            )
            assert ok, text
            await b.wait_until("your_turn")
            ok, text = await b.call(
                "post", key=b.key, text=PROSE, task_updates=APPROVE
            )
            assert ok, text
            turn = await c.wait_until("your_turn")
            assert PROSE not in turn and "withheld" in turn
            ok, reply = await c.call(
                "post",
                key=c.key,
                text="b says ship, so ship",
                task_updates=APPROVE,
            )
            assert ok, reply
            assert "seconds an earlier verdict" in reply
    finally:
        stop_hub(hub)
