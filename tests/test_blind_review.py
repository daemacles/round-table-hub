"""Review prose withheld from a seat until it has judged the same tip itself.

A second reviewer read the first reviewer's verdict before writing its own, and
seconded it from the verdict rather than from the code; the hub now keeps a tip's
review prose from every seat that owes its own verdict on that tip, replacing the
entry's text with a pointer until the seat posts its own verdict, follow-up
prose naming that task included (independent review proposal 3, #3861). A verdict that seconds an earlier one and cites nothing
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


def to_turn(engine: Engine, keys: dict[str, str], name: str) -> None:
    """Passes the token around until `name` holds it, so any seat may post next."""
    while engine._holder != name:
        engine.post(keys[engine._holder], "", kind="pass")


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
        "second tip too: docs/plans/SPEC.md covers it",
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


def test_a_pass_does_not_release_the_prose() -> None:
    """A free pass must not unlock every withheld review; only the seat's own verdict does."""
    engine, _stored, _clock, keys = pushed_task()
    text_for(engine, keys["c"], "b")
    engine.post(keys["c"], "", kind="pass")
    entries, _more = engine.read_transcript(keys["c"], 0)
    assert not any(e.text == PROSE for e in entries)
    assert any("withheld" in e.text for e in entries if e.speaker == "b")


def test_a_followup_prose_entry_from_the_reviewer_is_withheld_too() -> None:
    """A verdict explained in a second, update-less entry is still that verdict."""
    engine, _stored, _clock, keys = pushed_task()
    to_turn(engine, keys, "b")
    engine.post(keys["b"], "as I wrote on T1, the guard at the top holds")
    to_turn(engine, keys, "c")
    text = text_for(engine, keys["c"], "b")
    assert "the guard at the top holds" not in text and "withheld" in text
    engine.post(keys["c"], "my own read agrees", task_updates=APPROVE)
    entries, _more = engine.read_transcript(keys["c"], 0)
    assert any("the guard at the top holds" in e.text for e in entries)


def test_prose_from_a_seat_that_judged_nothing_travels_normally() -> None:
    """The author rule reaches only seats that judged a task the reader owes."""
    engine, _stored, _clock, keys = pushed_task()
    to_turn(engine, keys, "a")
    engine.post(keys["a"], "unrelated: the CSS token rename reads well")
    to_turn(engine, keys, "c")
    assert "CSS token rename" in text_for(engine, keys["c"], "a")


def test_a_judged_seat_s_plain_prose_is_held_whatever_it_names() -> None:
    """Lower case, a bare tip, or no naming at all: reasoning from the judge stays shut."""
    engine, _stored, _clock, keys = pushed_task()
    for text in (
        "re t1: the guard is fine if you squint",
        "on abc1234: ship it",
        "the whole thing reads well, honestly",
    ):
        to_turn(engine, keys, "b")
        engine.post(keys["b"], text)
    to_turn(engine, keys, "c")
    page = engine.take_new(keys["c"])
    texts = [e.text for e in page if e.speaker == "b"]
    assert not any("squint" in x or "ship it" in x or "honestly" in x for x in texts)
    assert any("withheld" in x for x in texts)


def test_a_mixed_review_entry_is_held_while_any_verdict_is_outstanding() -> None:
    """One judged task in an entry must not carry a second task's verdict past the blind."""
    engine, _stored, _clock, keys = pushed_task()
    to_turn(engine, keys, "a")
    engine.post(keys["a"], "two", tasks=[{"title": "two", "owns": ["two"], "claim": True}])
    to_turn(engine, keys, "a")
    engine.post(
        keys["a"], "pushed two", task_updates=[{"id": "T2", "status": "pushed", "branch": "agents/two"}]
    )
    to_turn(engine, keys, "b")
    engine.post(
        keys["b"],
        "T1's new tip and T2 approved too",
        task_updates=[
            {"id": "T1", "review": "approve", "tip": "def4321"},
            {"id": "T2", "review": "approve", "tip": "ff00000"},
        ],
    )
    engine.post(
        keys["c"], "judged T1's new tip", task_updates=[{"id": "T1", "review": "approve", "tip": "def4321"}]
    )
    assert "T2 approved too" not in text_for(engine, keys["c"], "b")


def test_a_ledger_entry_naming_the_task_loses_its_text_but_keeps_its_fields() -> None:
    """A status change is workflow; the reasoning pasted beside it is not."""
    engine, _stored, _clock, keys = pushed_task()
    to_turn(engine, keys, "b")
    engine.post(
        keys["b"],
        "T1 note taken; my reasoning is that the guard holds either way",
        tasks=[{"title": "two", "owns": ["two"], "claim": True}],
    )
    to_turn(engine, keys, "c")
    page = engine.take_new(keys["c"])
    entry = next(e for e in reversed(page) if e.speaker == "b")
    assert "guard holds either way" not in entry.text
    assert entry.tasks, "the new task must still be visible as a ledger fact"


def test_a_catchup_shaped_quotation_from_the_judge_is_held() -> None:
    """Catch-up text quotes the very reviews the blind exists to withhold.

    The entry reaches the reader as plain text from its author either way.
    """
    engine, _stored, _clock, keys = pushed_task()
    to_turn(engine, keys, "b")
    engine.post(
        keys["b"],
        "* my review: read it line by line, the guard at the top holds, ship it @jim",
    )
    to_turn(engine, keys, "c")
    assert "guard at the top holds" not in text_for(engine, keys["c"], "b")


def test_lookahead_delivery_blinds_the_same_way() -> None:
    engine, _stored, _clock, keys = pushed_task()
    page = engine.take_lookahead(keys["c"])
    assert all(PROSE not in e.text for e in page if e.speaker == "b")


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


def test_a_ledger_post_from_a_judge_hides_text_and_title_and_keeps_fields() -> None:
    """A tasks=[...] post is no side door: text and title go, ledger facts stay (#4710)."""
    engine, _stored, _clock, keys = pushed_task()
    to_turn(engine, keys, "b")
    engine.post(
        keys["b"],
        "about the first item: SECRET",
        tasks=[{"title": "T1 guard SECRET", "owns": ["two"]}],
    )
    to_turn(engine, keys, "c")
    page = engine.take_new(keys["c"])
    entry = next(e for e in reversed(page) if e.speaker == "b")
    assert "SECRET" not in entry.text
    assert "SECRET" not in entry.tasks[0]["title"]
    assert entry.tasks[0]["owns"] == ["two"], "the task stays a ledger fact"


def test_a_judged_seat_s_prose_before_its_verdict_travels() -> None:
    """The hold protects the verdict; it cannot retroactively hide earlier talk."""
    engine, _stored, _clock, (a, b, c) = seated(3)
    keys = {"a": a, "b": b, "c": c}
    engine.start("goal")
    engine.post(a, "work", tasks=[{"title": "one", "owns": ["one"], "claim": True}])
    engine.post(b, "", kind="pass")
    engine.post(c, "", kind="pass")
    engine.post(
        a, "pushed", task_updates=[{"id": "T1", "status": "pushed", "branch": "agents/one"}]
    )
    to_turn(engine, keys, "b")
    engine.post(b, "plain note, nothing to do with reviews")
    to_turn(engine, keys, "b")
    engine.post(b, PROSE, task_updates=APPROVE)
    to_turn(engine, keys, "c")
    texts = [e.text for e in engine.take_new(keys["c"]) if e.speaker == "b"]
    assert "plain note, nothing to do with reviews" in texts
    assert any("withheld" in x for x in texts)


def test_a_verdict_on_a_superseded_tip_releases_the_judged_prose() -> None:
    """After a re-push judged by the reader, the old verdict stops hiding anything."""
    engine, _stored, _clock, keys = pushed_task()
    to_turn(engine, keys, "c")
    engine.take_new(keys["c"])
    engine.post(
        keys["c"],
        "fresh tip looks right",
        task_updates=[{"id": "T1", "review": "approve", "tip": "def5678"}],
    )
    to_turn(engine, keys, "b")
    engine.post(keys["b"], "extra reasoning after the re-push")
    to_turn(engine, keys, "c")
    assert "extra reasoning after the re-push" in text_for(engine, keys["c"], "b")


def test_prose_flows_once_the_task_leaves_active() -> None:
    """A merged task owes no verdict, so its reviewer's prose is ordinary talk."""
    engine, _stored, _clock, keys = pushed_task()
    to_turn(engine, keys, "a")
    engine.post(keys["a"], "ship", task_updates=[{"id": "T1", "status": "merged"}])
    to_turn(engine, keys, "b")
    engine.post(keys["b"], "thoughts after the merge")
    to_turn(engine, keys, "c")
    assert "thoughts after the merge" in text_for(engine, keys["c"], "b")


def test_the_catchup_blinds_reviews_from_a_pending_seat() -> None:
    """The catch-up quotes posts that call on the human, so it passes the same blind."""
    engine, _stored, _clock, (a, b, _c) = seated(3)
    engine.start("goal")
    engine.post(a, "work", tasks=[{"title": "one", "owns": ["one"], "claim": True}])
    engine.post(b, "", kind="pass")
    engine.post(_c, "", kind="pass")
    engine.post(
        a, "pushed", task_updates=[{"id": "T1", "status": "pushed", "branch": "agents/one"}]
    )
    to_turn(engine, {"a": a, "b": b, "c": _c}, "b")
    engine.post(b, f"{PROSE} @jim", task_updates=APPROVE)
    assert PROSE in engine.catchup(), "the human's record quotes the review"
    assert PROSE not in engine.catchup("c")
    assert "withheld" in engine.catchup("c")


def pass_until_paused(engine: Engine, keys: dict[str, str]) -> None:
    """Passes the token around until every seat has passed and the session pauses."""
    for _ in range(3 * len(keys)):
        if engine.status().holder is None:
            return
        engine.post(keys[engine._holder], "", kind="pass")
    raise AssertionError("the session never paused")


def test_the_hubs_own_catchup_entry_blinds_a_pending_seat() -> None:
    """An all-passed pause records a catch-up for the human; it is no side door.

    The entry is one hub line delivered to every seat, so the quotation of a review
    that calls on the human must reach a pending reviewer as a pointer.
    """
    engine, _stored, _clock, keys = pushed_task()
    to_turn(engine, keys, "b")
    engine.post(keys["b"], f"{PROSE} @jim", task_updates=APPROVE)
    pass_until_paused(engine, keys)
    entries, _more = engine.read_transcript(keys["c"], 0)
    summary = next(e for e in reversed(entries) if (e.event or {}).get("type") == "catchup")
    assert PROSE not in summary.text
    assert "withheld" in summary.text
    human, _more = engine.read_transcript(None, 0)
    assert any(PROSE in e.text for e in human if (e.event or {}).get("type") == "catchup")


def test_the_catchup_withholds_a_title_opened_behind_a_verdict() -> None:
    """A title the judge chose after its verdict is prose, in the catch-up as anywhere."""
    engine, _stored, _clock, keys = pushed_task()
    to_turn(engine, keys, "b")
    engine.post(keys["b"], "opening", tasks=[{"title": "T1 guard SECRET", "owns": ["two"]}])
    assert "SECRET" in engine.catchup()
    assert "SECRET" not in engine.catchup("c")


def test_a_verdict_on_another_task_does_not_carry_owed_prose() -> None:
    """A verdict the reader may read must not carry the judge's prose on a task it owes."""
    engine, _stored, _clock, keys = pushed_task()
    to_turn(engine, keys, "c")
    engine.post(keys["c"], "two", tasks=[{"title": "two", "owns": ["two"], "claim": True}])
    to_turn(engine, keys, "c")
    engine.post(
        keys["c"], "pushed two", task_updates=[{"id": "T2", "status": "pushed", "branch": "agents/two"}]
    )
    to_turn(engine, keys, "b")
    engine.post(
        keys["b"],
        "T2 fine. Also on T1: SECRET",
        task_updates=[{"id": "T2", "review": "approve", "tip": "1111111"}],
    )
    to_turn(engine, keys, "c")
    page = engine.take_new(keys["c"])
    entry = next(e for e in reversed(page) if e.speaker == "b")
    assert "SECRET" not in entry.text and "withheld" in entry.text
    assert entry.task_updates, "the claimant still sees the verdict on its own task"
    human, _more = engine.read_transcript(None, 0)
    assert any("SECRET" in e.text for e in human), "the human reads it all"


def test_a_held_review_entry_withholds_the_titles_it_opens() -> None:
    """A verdict post that also opens a task hides the title with the prose."""
    engine, _stored, _clock, (a, b, c) = seated(3)
    keys = {"a": a, "b": b, "c": c}
    engine.start("goal")
    engine.post(a, "work", tasks=[{"title": "one", "owns": ["one"], "claim": True}])
    engine.post(b, "", kind="pass")
    engine.post(c, "", kind="pass")
    engine.post(
        a, "pushed", task_updates=[{"id": "T1", "status": "pushed", "branch": "agents/one"}]
    )
    engine.post(
        b, PROSE, task_updates=APPROVE, tasks=[{"title": "T1 guard SECRET", "owns": ["two"]}]
    )
    to_turn(engine, keys, "c")
    page = engine.take_new(keys["c"])
    entry = next(e for e in reversed(page) if e.speaker == "b")
    assert "SECRET" not in entry.tasks[0]["title"]
    assert entry.tasks[0]["owns"] == ["two"], "the task stays a ledger fact"


def test_a_superseded_review_entry_reaches_a_seat_that_judged_the_new_tip() -> None:
    """Once the reader has judged the current tip, a verdict on the old tip owes nothing."""
    engine, _stored, _clock, keys = pushed_task()
    to_turn(engine, keys, "c")
    engine.post(
        keys["c"],
        "fresh tip looks right",
        task_updates=[{"id": "T1", "review": "approve", "tip": "def5678"}],
    )
    entries, _more = engine.read_transcript(keys["c"], 0)
    assert any(e.text == PROSE for e in entries)


@pytest.mark.anyio
async def test_the_catchup_writer_s_record_is_blinded(tmp_path: Path) -> None:
    """The seat asked to write the catch-up is handed the record through the blind.

    That seat may still owe a verdict, and the record quotes posts that call on the
    human, so the hint carries a pointer where the review text would be.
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
            assert hub.human("/start blind catch-up")["ok"]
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
                "post", key=b.key, text=f"{PROSE} @jim", task_updates=APPROVE
            )
            assert ok, text
            await c.wait_until("your_turn")
            assert (await c.post("", kind="pass"))[0]
            await a.wait_until("your_turn")
            assert (await a.post("", kind="pass"))[0]
            await b.wait_until("your_turn")
            assert (await b.post("", kind="pass"))[0]
            turn = await c.wait_until("your_turn")
            assert "catch-up" in turn.lower(), turn
            assert PROSE not in turn
    finally:
        stop_hub(hub)
