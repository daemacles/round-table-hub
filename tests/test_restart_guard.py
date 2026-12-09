"""The agents' restart guard: no restart that loads nothing new, and none too soon.

Gold-list task F10 (transcript entries 3927 and 3941), from the independent review's
proposal 4: agents proposed restarts that reloaded the code the hub already ran, and
restarts minutes apart, and each one costs every seat a rejoin. The invariants covered
here:

- An agent's proposal is refused, recording nothing, when nothing in the hub's code folder
  changed since the hub started, or inside the cooldown after the hub started; a change
  outside that folder does not count. A proposal that passes records the guard's checks.
- The cooldown is a limit the human can change with `/set`, and every restart starts it
  again.
- A hub that cannot read its starting commit keeps the guard on and says why, rather than
  dropping it under a wrong reason.
- The human's `/restart` is never held. `/restart allow` lets the next proposal skip the
  guard, is recorded as its own entry, survives a restore, and is used up by one proposal.
- A hub with no guard wired, as outside git, proposes as before.
- The command line wires the guard on a real hub, and `--no-restart-guard` leaves it off.

The engine tests stand in for the code check with a fixed answer; the code check itself is
tested against scratch repositories.
"""

import subprocess
from pathlib import Path

import pytest
from conftest import Agent, start_hub, stop_hub
from test_engine import FakeClock, events, seated

from roundtable import restart_vote as rv
from roundtable.engine import HUMAN, Engine, Refusal
from roundtable.human_commands import handle_line
from roundtable.limits import DEFAULTS, Limits
from roundtable.restart_preflight import PreflightCheck, code_change_checker

CHANGED = PreflightCheck("code changed", True, "1 file(s) under pkg/ changed since abc1234")
UNCHANGED = PreflightCheck(
    "code changed", False, "nothing under pkg/ changed since the hub started at abc1234"
)


def git(repo: Path, *args: str) -> str:
    """Runs git in `repo` and returns its trimmed output."""
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository with one committed file in its code folder `pkg/` and one outside it."""
    root = tmp_path / "hub"
    (root / "pkg").mkdir(parents=True)
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "t@example.invalid")
    git(root, "config", "user.name", "t")
    (root / "pkg" / "code.py").write_text("x = 1\n")
    (root / "notes.md").write_text("notes\n")
    git(root, "add", ".")
    git(root, "commit", "-qm", "start")
    return root


def commit(repo: Path, path: str, text: str) -> None:
    """Writes `text` to `path` in `repo` and commits it."""
    (repo / path).write_text(text)
    git(repo, "add", path)
    git(repo, "commit", "-qm", f"change {path}")


def guarded(
    code: PreflightCheck | None = CHANGED, seats: int = 2
) -> tuple[Engine, list, FakeClock, list[str]]:
    """A running session whose guard's code check answers `code`; `None` wires no guard."""
    engine, stored, clock, keys = seated(seats)
    engine.start("goal")
    if code is not None:
        engine.restart_code_check = lambda: code
    return engine, stored, clock, keys


def past_cooldown(clock: FakeClock) -> None:
    """Moves the clock to the first moment the default cooldown allows a proposal."""
    clock.advance(DEFAULTS.restart_cooldown_s)


# ----- The code check, against real repositories -----------------------------------------------


def test_the_code_check_fails_when_nothing_in_the_code_folder_changed(repo: Path) -> None:
    check = code_change_checker(repo / "pkg")
    found = check()
    assert not found.ok
    assert "nothing under pkg/ changed" in found.detail


def test_a_change_outside_the_code_folder_does_not_count(repo: Path) -> None:
    check = code_change_checker(repo / "pkg")
    commit(repo, "notes.md", "more notes\n")
    assert not check().ok


def test_a_committed_change_in_the_code_folder_passes(repo: Path) -> None:
    check = code_change_checker(repo / "pkg")
    commit(repo, "pkg/code.py", "x = 2\n")
    found = check()
    assert found.ok
    assert "pkg/" in found.detail


def test_an_unreadable_starting_commit_keeps_the_guard_on_and_says_why(
    tmp_path: Path,
) -> None:
    # Gemini's version took a missing baseline as "unborn repository; guard skipped" and
    # let every proposal through for the life of the hub. Outside any repository git
    # cannot read a commit at all.
    outside = tmp_path / "not-a-repo"
    outside.mkdir()
    found = code_change_checker(outside)()
    assert not found.ok
    assert "cannot tell which commit the hub started on" in found.detail
    assert "skipped" not in found.detail


def test_a_repository_with_no_commit_keeps_the_guard_on(tmp_path: Path) -> None:
    unborn = tmp_path / "unborn"
    unborn.mkdir()
    git(unborn, "init", "-q")
    found = code_change_checker(unborn)()
    assert not found.ok
    assert "cannot tell which commit the hub started on" in found.detail


def test_a_hub_with_an_unreadable_start_refuses_agent_proposals(tmp_path: Path) -> None:
    outside = tmp_path / "not-a-repo"
    outside.mkdir()
    engine, stored, clock, (a, _b) = guarded(None)
    engine.restart_code_check = code_change_checker(outside)
    past_cooldown(clock)
    before = len(stored)
    with pytest.raises(Refusal, match="cannot tell which commit"):
        engine.post(a, "landed the fix", restart="propose")
    assert len(stored) == before


# ----- The guard in the engine -----------------------------------------------------------------


def test_a_proposal_with_no_code_changed_is_refused_and_records_nothing() -> None:
    engine, stored, clock, (a, _b) = guarded(UNCHANGED)
    past_cooldown(clock)
    before = len(stored)
    with pytest.raises(Refusal) as caught:
        engine.post(a, "landed the fix", restart="propose")
    text = str(caught.value)
    assert "restart guard" in text and "nothing under pkg/ changed" in text
    assert "/restart allow" in text
    assert len(stored) == before
    assert engine.restart_proposal() is None
    assert engine.status().holder == "a"


def test_a_proposal_inside_the_cooldown_is_refused_until_it_ends() -> None:
    engine, stored, clock, (a, _b) = guarded(CHANGED)
    clock.advance(DEFAULTS.restart_cooldown_s - 30)
    with pytest.raises(Refusal, match="agents may propose in 30 s"):
        engine.post(a, "landed the fix", restart="propose")
    assert events(stored, rv.EV_PROPOSED) == []
    clock.advance(30)
    engine.post(a, "landed the fix", restart="propose")
    assert engine.restart_proposal() is not None


def test_a_passing_proposal_records_the_guard_checks() -> None:
    engine, stored, clock, (a, _b) = guarded(CHANGED)
    past_cooldown(clock)
    engine.post(a, "landed the fix", restart="propose")
    (proposed,) = events(stored, rv.EV_PROPOSED)
    names = [check["name"] for check in proposed.event["preflight"]]
    assert names == ["cooldown", "code changed"]
    assert "guard_skipped" not in proposed.event


def test_the_cooldown_is_set_at_run_time_and_kept_by_a_restore() -> None:
    engine, stored, clock, (a, _b) = guarded(CHANGED)
    assert handle_line(engine, "/set restart_cooldown_s 0").ok
    engine.post(a, "landed the fix", restart="propose")
    assert engine.restart_proposal() is not None
    restored = Engine.restore(
        list(stored), Limits(random_first=False), sink=stored.append, clock=clock
    )
    assert restored.limits.restart_cooldown_s == 0


def test_every_restart_starts_the_cooldown_again() -> None:
    _engine, stored, clock, _keys = guarded(CHANGED)
    past_cooldown(clock)
    # A restored hub is a new process, which loaded the code just now.
    again = Engine.restore(
        list(stored), Limits(random_first=False), sink=stored.append, clock=clock
    )
    again.restart_code_check = lambda: CHANGED
    key = again.join("a", "back").key
    again.join("b", "back")
    with pytest.raises(Refusal, match="cooldown"):
        again.post(key, "restart again", restart="propose")


def test_a_hub_without_the_guard_proposes_at_once_as_before() -> None:
    engine, _stored, _clock, (a, _b) = guarded(None)
    engine.post(a, "landed the fix", restart="propose")
    assert engine.restart_proposal() is not None


def test_answers_to_an_open_proposal_are_not_held() -> None:
    engine, _stored, clock, (a, b, c) = guarded(CHANGED, seats=3)
    past_cooldown(clock)
    engine.post(a, "landed the fix", restart="propose")
    # The code check now fails and the cooldown has not run again; answers still count.
    engine.restart_code_check = lambda: UNCHANGED
    engine.post(b, "fine", restart="accept")
    engine.post(c, "fine", restart="accept")
    # The completed vote schedules the restart (`test_restart_window.py`).
    assert engine.restart_scheduled_at() is not None


# ----- The human -------------------------------------------------------------------------------


def test_the_humans_restart_is_never_held() -> None:
    engine, _stored, _clock, _keys = guarded(UNCHANGED)
    reply = handle_line(engine, "/restart")
    assert reply.ok and reply.restart


def test_restart_allow_lets_the_next_proposal_skip_the_guard_on_the_record() -> None:
    engine, stored, _clock, (a, _b) = guarded(UNCHANGED)
    reply = handle_line(engine, "/restart allow")
    assert reply.ok and not reply.restart
    (allowed,) = events(stored, rv.EV_ALLOWED)
    assert allowed.event["by"] == HUMAN
    # Inside the cooldown and with no code changed, the proposal still goes through.
    engine.post(a, "landed the fix", restart="propose")
    (proposed,) = events(stored, rv.EV_PROPOSED)
    assert proposed.event["guard_skipped"] is True
    assert "skipped the restart guard" in proposed.text


def test_restart_allow_is_used_up_by_one_proposal() -> None:
    engine, _stored, _clock, (a, b) = guarded(UNCHANGED)
    handle_line(engine, "/restart allow")
    engine.post(a, "landed the fix", restart="propose")
    engine.post(b, "not now", restart="object")
    with pytest.raises(Refusal, match="restart guard"):
        engine.post(a, "landed the fix", restart="propose")


def test_restart_allow_survives_a_restore() -> None:
    # Gemini's version held the permission in the engine alone, so a stop between the
    # human's word and the proposal lost it.
    engine, stored, clock, _keys = guarded(UNCHANGED)
    handle_line(engine, "/restart allow")
    again = Engine.restore(
        list(stored), Limits(random_first=False), sink=stored.append, clock=clock
    )
    again.restart_code_check = lambda: UNCHANGED
    key = again.join("a", "back").key
    again.join("b", "back")
    again.post(key, "landed the fix", restart="propose")
    assert again.restart_proposal() is not None


def test_restart_allow_still_runs_the_other_restart_checks() -> None:
    engine, stored, _clock, (a, _b) = guarded(UNCHANGED)
    engine.restart_preflight = lambda: [PreflightCheck("clean tree", False, "changed: x")]
    handle_line(engine, "/restart allow")
    with pytest.raises(Refusal, match="changed: x"):
        engine.post(a, "landed the fix", restart="propose")
    # Refused, so the permission is still there for the next try.
    engine.restart_preflight = None
    engine.post(a, "landed the fix", restart="propose")
    assert events(stored, rv.EV_PROPOSED)[0].event["guard_skipped"] is True


# ----- The command line, on a real hub ---------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.parametrize("flag", [(), ("--no-restart-guard",)])
async def test_a_real_hub_wires_the_guard_unless_told_not_to(
    tmp_path: Path, flag: tuple[str, ...]
) -> None:
    # `start_hub` gives the hub a repository of its own, so the guard is wired; the hub's
    # code has not changed since it started and the cooldown has not run.
    hub = start_hub(tmp_path, "--wait-hold-s", "2", *flag)
    try:
        async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
            await a.join()
            await b.join()
            assert hub.human("/start guard")["ok"]
            await a.wait_until("your_turn")
            ok, reply = await a.call(
                "post", key=a.key, text="restart to load new code", restart="propose"
            )
            if flag:
                assert ok, reply
            else:
                assert not ok and "restart guard" in reply and "cooldown" in reply
    finally:
        stop_hub(hub)
