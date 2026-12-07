"""Agents agreeing to restart the hub: proposing, voting, restarting between turns, resuming.

Jim asked for agents to restart the hub themselves, race free and by consensus, without
stopping background work or losing messages (transcript of 2026-12-03, entries 360 and 369;
design in entries 365 and 366). The invariants: every other seat taking turns must accept,
and a pass is not an answer; one objection or the human cancels; refused votes record
nothing; no proposal while a merge holds the merge lock; the restart happens at a turn
boundary with no token held; heads-down seats are not waited for and keep their leases
across the restart; and the restored session resumes as soon as one agent rejoins, with
seats not yet back skipped until they return (entry 374).
"""

import asyncio
import contextlib
import fcntl
import os
import subprocess
import time
from pathlib import Path

import httpx
import pytest
from conftest import start_hub, stop_hub
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from test_engine import events, seated

from roundtable import messages
from roundtable import restart_vote as rv
from roundtable.engine import Engine, Refusal, State
from roundtable.entry import HUB, Entry, Kind
from roundtable.human_commands import handle_line
from roundtable.limits import Limits
from roundtable.restart_vote import REPO_ENV, merge_lock_path, merge_running


def three_running() -> tuple[Engine, list, object, list[str]]:
    """Starts a session with seats a, b and c, a holding the first turn."""
    engine, stored, clock, keys = seated(3)
    engine.start("goal")
    assert engine.status().holder == "a"
    return engine, stored, clock, keys


def test_unanimous_accepts_restart_at_the_turn_boundary() -> None:
    engine, stored, _clock, (a, b, c) = three_running()
    engine.post(a, "landed T11", restart="propose")
    assert engine.restart_proposal()["waiting"] == ["b", "c"]
    engine.post(b, "", kind="pass", restart="accept")
    assert not engine.restart_agreed
    engine.post(c, "fine", restart="accept")
    assert engine.restart_agreed
    # A rejoin now would be lost with the old process, so it is refused until the restart.
    with pytest.raises(Refusal, match="restarting"):
        engine.join("a", "early")
    status = engine.status()
    assert status.state is State.PAUSED and status.holder is None
    (agreed,) = events(stored, "restart_agreed")
    assert agreed.event["expect"] == ["a", "b", "c"]
    assert engine.restart_proposal() is None


def test_a_pass_is_not_consent_and_an_objection_cancels() -> None:
    engine, stored, _clock, (a, b, c) = three_running()
    engine.post(a, "landed T11", restart="propose")
    engine.post(b, "", kind="pass")
    assert engine.restart_proposal()["waiting"] == ["b", "c"]
    engine.post(c, "T12 is mid-push", restart="object")
    assert engine.restart_proposal() is None and not engine.restart_agreed
    assert events(stored, "restart_cancelled")[0].event["by"] == "c"


@pytest.mark.parametrize(
    ("setup", "vote", "text", "match"),
    [
        (False, "accept", "x", "No restart is proposed"),
        (False, "propose", "", "needs a message"),
        (False, "maybe", "x", "propose, accept or object"),
        (True, "propose", "again", "already proposed"),
        (True, "object", "", "needs a message"),
    ],
)
def test_refused_votes_record_nothing(
    setup: bool, vote: str, text: str, match: str
) -> None:
    engine, stored, _clock, (a, b, _c) = three_running()
    if setup:
        engine.post(a, "landed", restart="propose")
    holder = b if setup else a
    before = len(stored)
    with pytest.raises(Refusal, match=match):
        engine.post(holder, text, kind="message" if text else "pass", restart=vote)
    assert len(stored) == before


def test_proposer_cannot_vote_on_its_own_proposal() -> None:
    engine, stored, _clock, (a, b, c) = three_running()
    engine.post(a, "landed", restart="propose")
    engine.post(b, "ok", restart="accept")
    engine.post(c, "", kind="pass")
    before = len(stored)
    with pytest.raises(Refusal, match="You proposed"):
        engine.post(a, "", kind="pass", restart="accept")
    assert len(stored) == before


def test_no_proposal_while_a_merge_runs() -> None:
    engine, stored, _clock, (a, _b, _c) = three_running()
    engine.merge_running = lambda: True
    before = len(stored)
    with pytest.raises(Refusal, match="merge is running"):
        engine.post(a, "landed", restart="propose")
    assert engine.restart_proposal() is None and len(stored) == before


def test_leaving_seat_stops_being_waited_for() -> None:
    engine, _stored, _clock, (a, b, c) = three_running()
    engine.post(a, "landed", restart="propose")
    engine.post(b, "ok", restart="accept")
    # c leaves while holding the token: its turn ends and nobody is left to answer.
    engine.leave(c)
    assert engine.restart_agreed


def test_human_cancels_with_restart_cancel() -> None:
    engine, _stored, _clock, (a, _b, _c) = three_running()
    engine.post(a, "landed", restart="propose")
    assert handle_line(engine, "/restart cancel").ok
    assert engine.restart_proposal() is None
    assert not handle_line(engine, "/restart cancel").ok


def heads_down_agreement() -> tuple[Engine, list, object]:
    """Agrees a restart among a and b while c works heads down on T1."""
    engine, stored, clock, (a, b, c) = three_running()
    engine.post(a, "plan", tasks=[{"title": "work", "owns": ["x"]}])
    engine.post(b, "", kind="pass")
    engine.post(
        c, "on it", task_updates=[{"id": "T1", "claim": True, "heads_down": True}]
    )
    assert engine.heads_down_until("c") is not None
    engine.post(a, "landed", restart="propose")
    assert engine.restart_proposal()["waiting"] == ["b"]
    engine.post(b, "ok", restart="accept")
    assert engine.restart_agreed
    return engine, stored, clock


def test_heads_down_seat_is_not_asked_and_keeps_its_lease() -> None:
    _engine, stored, clock = heads_down_agreement()
    (agreed,) = events(stored, "restart_agreed")
    assert agreed.event["expect"] == ["a", "b"] and "c" in agreed.event["leases"]
    restored = Engine.restore(list(stored), Limits(), sink=stored.append, clock=clock)
    assert restored.heads_down_until("c") is not None
    assert restored.status().state is State.PAUSED


def test_auto_heads_down_seat_still_votes_on_open_restart() -> None:
    engine, stored, clock, (a, b, c) = three_running()
    engine.post(a, "landed", restart="propose")
    clock.advance(engine.limits.auto_heads_down_s)
    engine.tick()
    assert engine.restart_proposal()["waiting"] == ["b", "c"]
    engine.post(c, "ok", restart="accept")
    assert not engine.restart_agreed
    assert engine.restart_proposal()["waiting"] == ["b"]
    engine.post(a, "", kind="pass")
    engine.post(c, "", kind="pass")
    assert engine.status().pause_reason == messages.reason_waiting_for_auto_heads_down()
    engine.status_for(b)
    engine.post(a, "", kind="pass")
    assert engine.status().holder == "b"
    engine.post(b, "ok", restart="accept")
    assert engine.restart_agreed
    (agreed,) = events(stored, "restart_agreed")
    assert agreed.event["expect"] == ["a", "b", "c"]


def test_auto_heads_down_seat_can_object_on_return() -> None:
    engine, stored, clock, (a, b, c) = three_running()
    engine.post(a, "landed", restart="propose")
    clock.advance(engine.limits.auto_heads_down_s)
    engine.tick()
    engine.post(c, "ok", restart="accept")
    assert not engine.restart_agreed
    engine.post(a, "", kind="pass")
    engine.post(c, "", kind="pass")
    engine.status_for(b)
    engine.post(a, "", kind="pass")
    assert engine.status().holder == "b"
    engine.post(b, "wait for my check", restart="object")
    assert engine.restart_proposal() is None and not engine.restart_agreed
    assert events(stored, "restart_cancelled")[0].event["by"] == "b"


def test_seat_already_auto_heads_down_when_restart_proposed_still_votes() -> None:
    engine, _stored, clock, (_a, b, c) = three_running()
    clock.advance(engine.limits.auto_heads_down_s)
    engine.tick()
    engine.post(b, "landed", restart="propose")
    assert engine.restart_proposal()["waiting"] == ["a", "c"]
    engine.post(c, "ok", restart="accept")
    assert not engine.restart_agreed
    assert engine.restart_proposal()["waiting"] == ["a"]


def test_restored_session_resumes_when_the_first_agent_rejoins() -> None:
    # Any restart resumes as soon as one agent is back (transcript of 2026-12-03, entry 374).
    _engine, stored, clock = heads_down_agreement()
    restored = Engine.restore(list(stored), Limits(), sink=stored.append, clock=clock)
    assert restored.status().state is State.PAUSED
    restored.join("a", "back")
    status = restored.status()
    assert status.state is State.RUNNING and status.holder == "a"
    # An ordinary restore, not agreed by the agents, resumes the same way.
    again = Engine.restore(list(stored), Limits(), sink=stored.append, clock=clock)
    again.join("b", "back")
    assert again.status().state is State.RUNNING


def test_seat_not_yet_back_is_skipped_until_it_rejoins() -> None:
    _engine, stored, clock = heads_down_agreement()
    restored = Engine.restore(list(stored), Limits(), sink=stored.append, clock=clock)
    a = restored.join("a", "back").key
    # b has not rejoined and c is heads down, so the token comes straight back to a.
    restored.post(a, "still here")
    assert restored.status().holder == "a"
    assert [r["name"] for r in restored.status().roster] == ["a", "b", "c"]
    restored.join("b", "back")
    restored.post(a, "b is back")
    assert restored.status().holder == "b"


def test_lone_pass_before_the_others_rejoin_resumes_when_one_returns() -> None:
    # The first agent back passed while the other two had not rejoined; the round ended with
    # every present seat passed and the session paused, though the absent seats had had no
    # say (transcript of 2026-12-03, entries 486 to 489).
    _engine, stored, clock, _keys = three_running()
    restored = Engine.restore(list(stored), Limits(), sink=stored.append, clock=clock)
    a = restored.join("a", "back").key
    restored.post(a, "", kind="pass")
    status = restored.status()
    assert status.state is State.PAUSED
    assert status.pause_reason == messages.reason_all_passed()
    restored.join("b", "back")
    assert restored.status().state is State.RUNNING


def test_human_line_before_anyone_rejoins_waits_for_the_first_agent() -> None:
    _engine, stored, clock = heads_down_agreement()
    restored = Engine.restore(list(stored), Limits(), sink=stored.append, clock=clock)
    assert handle_line(restored, "anyone there?").ok
    assert restored.status().state is State.PAUSED
    restored.join("b", "back")
    assert restored.status().state is State.RUNNING


def test_merge_lock_probe_reads_the_lock_not_the_file(tmp_path: Path) -> None:
    lock = tmp_path / "merge.lock"
    assert not merge_running(lock)
    lock.write_text("")
    # A lock file left behind by a finished merge is not a running merge.
    assert not merge_running(lock)
    fd = os.open(lock, os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        assert merge_running(lock)
    finally:
        os.close(fd)
    assert not merge_running(lock)


def test_agreed_restart_runs_end_to_end_on_a_real_hub(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Two agents agree over MCP; the hub restarts itself in the same process and resumes as
    # soon as both rejoin, with no human command after the start.

    # This test runs inside land.sh's test step, which holds the real merge lock, so
    # the hub watches a scratch repository's lock instead.
    scratch = tmp_path / "scratch-repo"
    subprocess.run(["git", "init", "-q", str(scratch)], check=True, capture_output=True)
    monkeypatch.setenv(REPO_ENV, str(scratch))
    # Proposed at once with no code changed, which the restart guard would refuse.
    hub = start_hub(tmp_path, "--no-restart-guard")

    async def call(name: str, args: dict) -> str:
        async with (
            streamable_http_client(f"{hub.base}/mcp") as (r, w),
            ClientSession(r, w) as s,
        ):
            await s.initialize()
            result = await s.call_tool(name, args)
            assert not result.is_error, result.content[0].text
            return result.content[0].text

    def key_of(joined: str) -> str:
        return joined.split("Your key is ")[1].split()[0]

    def wait_state(state: str) -> dict:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                status = httpx.get(f"{hub.base}/status", timeout=2).json()
                if status["state"] == state:
                    return status
            except httpx.HTTPError:
                pass
            time.sleep(0.2)
        raise AssertionError(f"hub never reached {state}")

    def agree_through_the_restart(name: str, args: dict) -> None:
        """Makes the call the hub answers by restarting itself, where no answer can be promised.

        `notify` schedules the shutdown with `call_soon`, so the hub can go before this call's
        response is written, and the client then raises whatever the broken connection gives
        (transcript of 2026-12-04, entries 1022 and 1024). Whether the restart happened is
        `wait_state`'s to decide, from the state the hub reports, so tolerating a lost answer
        cannot agree a restart into passing.

        Args:
            name: Tool to call, as `call` takes it.
            args: Arguments for it, as `call` takes them.
        """
        with contextlib.suppress(Exception):
            # Every shape of a call into a hub that is dying counts: the stream ending
            # mid-response, or the session's teardown failing to reconnect. `wait_state` is what
            # decides whether the restart happened.
            asyncio.run(call(name, args))

    try:
        keys = {
            n: key_of(asyncio.run(call("join", {"name": n, "description": n})))
            for n in "ab"
        }
        assert hub.human("/start agree")["ok"]
        holder = wait_state("running")["holder"]
        other = "b" if holder == "a" else "a"
        asyncio.run(
            call("post", {"key": keys[holder], "text": "landed", "restart": "propose"})
        )
        turn = asyncio.run(call("wait_for_turn", {"key": keys[other]}))
        assert "Restart proposed by" in turn
        # The hub restarts in answer to this call, so the call itself may not come back: the state
        # poll below is what proves the restart, as the rejoin loop after it already assumes.
        agree_through_the_restart(
            "post", {"key": keys[other], "text": "ok", "restart": "accept"}
        )
        wait_state("paused")
        # The restarted hub answers again once it is back; both rejoin and it resumes alone.
        rejoined = set()
        deadline = time.monotonic() + 30
        while rejoined != {"a", "b"} and time.monotonic() < deadline:
            for name in sorted({"a", "b"} - rejoined):
                try:
                    asyncio.run(call("join", {"name": name, "description": name}))
                    rejoined.add(name)
                except Exception:  # noqa: BLE001 - the hub is still restarting.
                    time.sleep(0.3)
        wait_state("running")
        log = (hub.transcript_dir / "hub.log").read_text()
        assert "restart agreed by the agents" in log
        assert "Traceback" not in log, log[-2000:]
        assert hub.proc.poll() is None
    finally:
        stop_hub(hub)


def test_every_worktree_finds_the_same_lock(tmp_path: Path) -> None:
    # land.sh locks the shared git folder, so a linked worktree must find that lock
    # and not one of its own (transcript of 2026-12-03, entry 373).
    repo = tmp_path / "repo"

    def git(*args: str) -> None:
        subprocess.run(["git", *args], check=True, capture_output=True)

    git("init", "-q", "-b", "main", str(repo))
    git(
        "-C",
        str(repo),
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.invalid",
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "a",
    )
    git("-C", str(repo), "worktree", "add", "-q", "-b", "side", str(tmp_path / "side"))
    main_lock = merge_lock_path(repo)
    assert main_lock is not None
    assert merge_lock_path(tmp_path / "side").resolve() == main_lock.resolve()
    assert merge_lock_path(tmp_path / "nothing") is None


def test_a_merge_repo_override_that_is_not_a_repository_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A typo in the override must not silently remove the guard against restarting mid-merge
    # (transcript of 2026-12-03, entry 382): proposals are refused and startup warns.
    monkeypatch.setenv(REPO_ENV, str(tmp_path / "no-such-repo"))
    hub = start_hub(tmp_path)

    async def call(name: str, args: dict) -> tuple[bool, str]:
        async with (
            streamable_http_client(f"{hub.base}/mcp") as (r, w),
            ClientSession(r, w) as s,
        ):
            await s.initialize()
            result = await s.call_tool(name, args)
            return result.is_error, result.content[0].text

    try:
        keys = {}
        for name in "ab":
            _, joined = asyncio.run(call("join", {"name": name, "description": name}))
            keys[name] = joined.split("Your key is ")[1].split()[0]
        assert hub.human("/start fail closed")["ok"]
        holder = hub.status()["holder"]
        failed, text = asyncio.run(
            call("post", {"key": keys[holder], "text": "landed", "restart": "propose"})
        )
        assert failed and REPO_ENV in text and "not a git repository" in text
        assert "not a git repository" in (hub.transcript_dir / "hub.log").read_text()
    finally:
        stop_hub(hub)


# ----- merge_lock_path and merge_running ---------------------------------------------------------


def test_no_merge_lock_path_outside_a_repository(tmp_path: Path) -> None:
    assert merge_lock_path(tmp_path) is None


def test_merge_lock_path_lives_in_the_shared_common_dir(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    assert merge_lock_path(tmp_path) == tmp_path / ".git" / "merge.lock"


def test_merge_lock_path_is_none_when_git_cannot_be_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def raiser(*args: object, **kwargs: object) -> None:
        raise OSError("no git")

    monkeypatch.setattr("roundtable.restart_vote.subprocess.run", raiser)
    assert merge_lock_path(tmp_path) is None


def test_a_lock_that_cannot_be_opened_counts_as_free(tmp_path: Path) -> None:
    lock = tmp_path / "merge.lock"
    lock.write_text("")
    lock.chmod(0)
    assert merge_running(lock) is False


# ----- The vote book: which entries open, extend and close a vote ----------------------------
# The engine and a restore both feed it through `VoteBook.apply`; an equivalence test cannot
# see a mistake in these shared rules, so they are pinned here.


def _vote_entry(event: dict[str, object]) -> Entry:
    """Builds a hub entry carrying one vote event."""
    return Entry(1, "2026-12-05T00:00:00Z", HUB, Kind.SYSTEM, "x", 1, event=event)


def _opened() -> rv.VoteBook:
    """Returns a book holding a's open proposal, with b already accepting."""
    book = rv.VoteBook()
    book.apply(_vote_entry({"type": rv.EV_PROPOSED, "by": "a", "seq": 9, "reason": "new code"}))
    book.apply(_vote_entry({"type": rv.EV_ACCEPTED, "by": "b"}))
    return book


def test_the_book_opens_a_vote_with_its_reason_and_adds_each_accept() -> None:
    proposal = _opened().proposal
    assert proposal is not None
    assert (proposal.by, proposal.seq, proposal.reason, proposal.accepted) == (
        "a",
        9,
        "new code",
        {"b"},
    )


def test_a_proposal_recorded_without_its_reason_gets_an_empty_one() -> None:
    # Transcripts from before the event carried the reason must still replay.
    book = rv.VoteBook()
    book.apply(_vote_entry({"type": rv.EV_PROPOSED, "by": "a", "seq": 9}))
    assert book.proposal is not None and book.proposal.reason == ""


def test_a_cancel_an_agreement_or_a_reopen_closes_the_vote() -> None:
    for kind in (rv.EV_CANCELLED, rv.EV_AGREED, rv.EV_REOPEN):
        book = _opened()
        book.apply(_vote_entry({"type": kind, "by": "c"}))
        assert book.proposal is None, kind


def test_an_accept_with_no_vote_open_and_other_entries_change_nothing() -> None:
    book = rv.VoteBook()
    book.apply(_vote_entry({"type": rv.EV_ACCEPTED, "by": "b"}))
    assert book.proposal is None
    book = _opened()
    book.apply(_vote_entry({"type": "heads_down", "name": "c", "task": "T1"}))
    book.apply(Entry(2, "2026-12-05T00:00:01Z", "c", Kind.MESSAGE, "hi", 1))
    assert book.proposal is not None and book.proposal.accepted == {"b"}
