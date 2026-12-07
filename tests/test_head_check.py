"""A joining seat's checkout is placed against the hub's `main` and the join records where.

Gold-list task F4 (transcript entries 3927 and 3941), from the independent review's
proposal 5: the rule asking a seat to quote its HEAD after a rejoin was the one seats most
often skipped. A seat now passes its HEAD to `join`; the hub records whether that commit is
`main`, behind it, ahead of it, diverged from it, or unknown to the hub, and records a join
that gave no HEAD as unreported. The record holds the comparison as event fields as well as
a sentence, and the join reply carries the same sentence. A HEAD must be written as a hash,
so a branch name cannot stand in for the seat's commit. A hub with no repository records
joins as before.
"""

import subprocess
from pathlib import Path

import pytest
from test_engine import make

from roundtable import head_check as hc
from roundtable import restart_vote as rv
from roundtable.console import Console
from roundtable.engine import Refusal
from roundtable.server import Hub


def git(repo: Path, *args: str) -> str:
    """Runs git in `repo` and returns its trimmed output."""
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()


def commit(repo: Path, name: str) -> str:
    """Commits a new file named `name` and returns the full commit hash."""
    (repo / name).write_text(name)
    git(repo, "add", name)
    git(repo, "commit", "-qm", name)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository whose main has three commits, with a side branch off the first."""
    root = tmp_path / "hub"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "t@example.invalid")
    git(root, "config", "user.name", "t")
    commit(root, "one")
    git(root, "branch", "side")
    commit(root, "two")
    commit(root, "three")
    return root


# ----- Placing a commit ------------------------------------------------------------------------


def test_each_place_a_head_can_stand_is_named(repo: Path) -> None:
    check = hc.head_checker(repo)
    tip = git(repo, "rev-parse", "main")
    first = git(repo, "rev-parse", "main~2")
    assert check(tip).status == hc.CURRENT
    assert check(tip[:7]).status == hc.CURRENT
    behind = check(first)
    assert (behind.status, behind.behind, behind.ahead) == (hc.BEHIND, 2, 0)

    git(repo, "checkout", "-q", "-b", "work")
    ahead = check(commit(repo, "four"))
    assert (ahead.status, ahead.ahead, ahead.behind) == (hc.AHEAD, 1, 0)

    git(repo, "checkout", "-q", "side")
    diverged = check(commit(repo, "five"))
    assert (diverged.status, diverged.ahead, diverged.behind) == (hc.DIVERGED, 1, 2)

    assert check("0" * 40).status == hc.UNKNOWN


def test_a_ref_named_in_hex_does_not_stand_in_for_a_commit(repo: Path) -> None:
    # git resolves a ref before an abbreviated hash, so a branch named in hex digits would
    # otherwise be taken as the seat's commit and reported current.
    git(repo, "branch", "deadbeef", "main")
    assert hc.head_checker(repo)("deadbeef").status == hc.UNKNOWN


def test_a_repository_git_cannot_read_answers_unknown(tmp_path: Path) -> None:
    assert hc.head_checker(tmp_path)("abc1234").status == hc.UNKNOWN


# ----- What the join records -------------------------------------------------------------------


def checked_engine(report: hc.HeadReport | None = None):
    """An engine whose HEAD check returns `report` for any commit."""
    engine, stored, _clock = make()
    engine.head_check = lambda head: (
        report or hc.HeadReport(head, hc.CURRENT, "abc1234")
    )
    return engine, stored


def test_a_stale_head_is_recorded_without_the_seat_quoting_it() -> None:
    stale = hc.HeadReport("1234567", hc.BEHIND, "abc1234", behind=3)
    engine, stored = checked_engine(stale)
    result = engine.join("a", "agent", head="1234567")
    joined = stored[-1]
    assert "a's checkout is 3 commit(s) behind main (abc1234): pull main" in joined.text
    assert result.head_note.startswith("Your checkout is 3 commit(s) behind")


def test_the_join_event_holds_the_comparison_as_fields() -> None:
    engine, stored = checked_engine(
        hc.HeadReport("1234567", hc.DIVERGED, "abc1234", behind=2, ahead=1)
    )
    engine.join("a", "agent", head="1234567")
    event = stored[-1].event
    assert {k: v for k, v in event.items() if k.startswith("head")} == {
        "head": "1234567",
        "head_status": hc.DIVERGED,
        "head_main": "abc1234",
        "head_behind": 2,
        "head_ahead": 1,
    }


def test_a_seat_only_ahead_of_main_is_told_it_is_ahead() -> None:
    engine, stored = checked_engine(
        hc.HeadReport("1234567", hc.AHEAD, "abc1234", ahead=2)
    )
    result = engine.join("a", "agent", head="1234567")
    assert result.head_note == "Your checkout is 2 commit(s) ahead of main (abc1234)."
    for text in (result.head_note, stored[-1].text):
        assert "behind" not in text
        assert "diverged" not in text
        assert "lacks" not in text
        assert "pull" not in text


def test_a_rejoin_is_placed_too() -> None:
    engine, stored = checked_engine(
        hc.HeadReport("1234567", hc.DIVERGED, "abc1234", 2, 1)
    )
    engine.join("a", "agent", head="1234567")
    engine.join("a", "agent", head="1234567")
    # A rejoin with a live key also records a compaction after it, so find the rejoin.
    rejoin = next(
        e for e in reversed(stored) if e.event and e.event["type"] == "rejoin"
    )
    assert rejoin.event["head_status"] == hc.DIVERGED
    assert "has 1 commit(s) main lacks and lacks 2 of main (abc1234)" in rejoin.text


def test_a_join_without_a_head_is_recorded_as_unreported() -> None:
    engine, stored = checked_engine()
    result = engine.join("a", "agent")
    assert stored[-1].event["head"] is None
    assert stored[-1].event["head_status"] == hc.UNREPORTED
    assert "a's checkout's HEAD was not reported" in stored[-1].text
    assert "pass head" in result.head_note


@pytest.mark.parametrize("head", ["main", "HEAD", "origin/main", "abc123", "abc1234z"])
def test_a_head_that_is_not_a_hash_is_refused(head: str) -> None:
    engine, stored = checked_engine()
    with pytest.raises(Refusal, match="head must be a commit hash") as refused:
        engine.join("a", "agent", head=head)
    assert f"not '{head}'" in str(refused.value)
    assert not any(e.event and e.event["type"] == "join" for e in stored)


def test_a_hub_without_a_repository_records_joins_as_before() -> None:
    engine, stored, _clock = make()
    result = engine.join("a", "agent", head="1234567")
    assert not any(k.startswith("head") for k in stored[-1].event)
    assert "checkout" not in stored[-1].text
    assert result.head_note == ""


# ----- Through the hub -------------------------------------------------------------------------


def test_a_hub_on_a_repository_warns_a_stale_seat_in_its_join_reply(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(rv.REPO_ENV, str(repo))
    engine, _stored, _clock = make()
    hub = Hub(engine, Console(tmp_path / "console.log"), port=0, web=False)
    old = git(repo, "rev-parse", "main~1")
    reply = hub._render_join(engine.join("a", "agent", head=old))
    main = git(repo, "rev-parse", "--short", "main")
    assert f"Your checkout is 1 commit(s) behind main ({main}): pull main" in reply
