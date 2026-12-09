"""The hub runs the restart checks itself, on a proposal and again before the restart fires.

Gold-list task F5 (transcript entries 3927 and 3941), from the independent review's
proposal 5: seats were asked to check by hand, before a restart, that the hub's repository
stood on `main` with a clean tree and that the live transcript restored under the new code,
and skipped it. The invariants covered here:

- The checks: off `main` fails; any tracked change or untracked file outside the human's
  sandbox `jim/` fails; changes inside `jim/` never do; a transcript that will not replay
  fails. Git's status listing is parsed so no path loses a letter.
- A proposal whose checks fail is refused with every outcome and records nothing; one that
  passes carries the outcomes in its record.
- The checks run again when the restart the vote scheduled fires; a failure then cancels
  the restart on the record, with the outcomes, and the session carries on.
- A hub with no checks wired, as outside git, proposes and restarts as before.
"""

import json
import subprocess
from pathlib import Path

import pytest
from test_engine import events, seated
from test_restart_window import fire_at_window

from roundtable import restart_vote as rv
from roundtable.engine import Engine, Refusal, State
from roundtable.entry import HUB
from roundtable.limits import Limits
from roundtable.restart_preflight import PreflightCheck, dirty_paths, preflight_checker


def git(repo: Path, *args: str) -> str:
    """Runs git in `repo` and returns its trimmed output."""
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()


def live_transcript(path: Path) -> None:
    """Writes a short running session, as a live hub would have it, to `path`."""
    engine, stored, _clock, _keys = seated(2)
    engine.start("goal")
    path.write_text("\n".join(json.dumps(e.to_json()) for e in stored) + "\n")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository on `main` with a committed file at the top and one inside `jim/`."""
    root = tmp_path / "hub"
    (root / "jim").mkdir(parents=True)
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "t@example.invalid")
    git(root, "config", "user.name", "t")
    (root / "a.txt").write_text("a")
    (root / "jim" / "notes.md").write_text("notes")
    git(root, "add", "a.txt", "jim/notes.md")
    git(root, "commit", "-qm", "a")
    return root


def by_name(checks: list[PreflightCheck]) -> dict[str, bool]:
    """Maps each check's name to whether it passed."""
    return {c.name: c.ok for c in checks}


def clean_tree(checks: list[PreflightCheck]) -> PreflightCheck:
    """Returns the clean-tree outcome from a run of the checks."""
    return next(c for c in checks if c.name == "clean tree")


# ----- The checks ------------------------------------------------------------------------------


def test_a_clean_main_with_a_restorable_transcript_passes(
    repo: Path, tmp_path: Path
) -> None:
    transcript = tmp_path / "live.jsonl"
    live_transcript(transcript)
    checks = preflight_checker(repo, transcript)()
    assert by_name(checks) == {"on main": True, "clean tree": True, "restore": True}
    assert "PASS" in checks[2].detail


def test_a_changed_tracked_file_fails_and_is_named_whole(
    repo: Path, tmp_path: Path
) -> None:
    # A modified file's status record starts with a space; a parser that strips the output
    # before slicing off the status letters names this file `.txt`.
    (repo / "a.txt").write_text("changed")
    check = clean_tree(preflight_checker(repo, tmp_path / "live.jsonl")())
    assert check.ok is False
    assert "a.txt" in check.detail


def test_an_untracked_file_outside_the_sandbox_fails_the_clean_tree_check(
    repo: Path, tmp_path: Path
) -> None:
    (repo / "stray.py").write_text("x")
    check = clean_tree(preflight_checker(repo, tmp_path / "live.jsonl")())
    assert check.ok is False
    assert "stray.py" in check.detail


def test_changes_inside_the_sandbox_leave_the_tree_clean(
    repo: Path, tmp_path: Path
) -> None:
    (repo / "jim" / "notes.md").write_text("edited by the human")
    (repo / "jim" / "draft.md").write_text("new and untracked")
    assert clean_tree(preflight_checker(repo, tmp_path / "live.jsonl")()).ok is True


def test_status_records_are_parsed_whole_and_renames_judged_by_both_paths() -> None:
    assert dirty_paths(" M a.txt\0?? b.txt\0") == ["a.txt", "b.txt"]
    # A rename inside the sandbox is the human's; one out of it changes the tree. The
    # original path's field must not be read as a record of its own.
    assert dirty_paths("R  jim/new.md\0jim/old.md\0 M jim/x\0") == []
    assert dirty_paths("R  docs/x.md\0jim/old.md\0") == ["docs/x.md"]
    assert dirty_paths("R  jim/x.md\0docs/old.md\0") == ["jim/x.md"]
    assert dirty_paths("") == []


def test_another_branch_checked_out_fails_the_main_check(
    repo: Path, tmp_path: Path
) -> None:
    git(repo, "checkout", "-q", "-b", "agents/other")
    checks = preflight_checker(repo, tmp_path / "live.jsonl")()
    assert by_name(checks)["on main"] is False
    assert "agents/other" in checks[0].detail


def test_a_transcript_that_will_not_restore_fails_the_restore_check(
    repo: Path, tmp_path: Path
) -> None:
    broken = tmp_path / "live.jsonl"
    broken.write_text("{not json\n")
    assert by_name(preflight_checker(repo, broken)())["restore"] is False


# ----- What a proposal and a restart do with them ----------------------------------------------

PASSED = [PreflightCheck("on main", True, "main at abc1234")]
DIRTY = [
    PreflightCheck("on main", True, "main at abc1234"),
    PreflightCheck("clean tree", False, "changed: a.txt"),
]


class Checks:
    """Stands in for the hub's restart checks, answering what the test last set.

    Attributes:
        answer: The outcomes the next call returns.
        calls: How many times the checks have run.
    """

    def __init__(self, answer: list[PreflightCheck]) -> None:
        """Starts answering `answer`."""
        self.answer = answer
        self.calls = 0

    def __call__(self) -> list[PreflightCheck]:
        """Returns the current answer and counts the call."""
        self.calls += 1
        return self.answer


def running(seats: int, checks: Checks | None):
    """A running session of `seats` seats whose restart checks are `checks`, a to post."""
    engine, stored, clock, keys = seated(seats)
    engine.start("goal")
    engine.restart_preflight = checks
    return engine, stored, clock, keys


def test_a_failed_check_refuses_the_proposal_and_records_nothing() -> None:
    engine, stored, _clock, keys = running(2, Checks(DIRTY))
    before = len(stored)
    with pytest.raises(Refusal) as caught:
        engine.post(keys[0], "landed the fix", restart="propose")
    text = str(caught.value)
    assert "clean tree" in text and "changed: a.txt" in text
    assert "main at abc1234" in text
    assert len(stored) == before
    assert engine.restart_proposal() is None
    assert engine.status().holder == "a"


def test_a_passing_proposal_carries_its_checks_in_the_record() -> None:
    engine, stored, _clock, keys = running(2, Checks(PASSED))
    engine.post(keys[0], "landed the fix", restart="propose")
    (proposed,) = events(stored, rv.EV_PROPOSED)
    assert proposed.event["preflight"] == [
        {"name": "on main", "ok": True, "detail": "main at abc1234"}
    ]
    assert "main at abc1234" in proposed.text


def test_checks_failing_when_the_vote_carries_cancel_the_restart_on_the_record(
    tmp_path: Path,
) -> None:
    checks = Checks(PASSED)
    engine, stored, clock, (a, b, c) = running(3, checks)
    engine.post(a, "landed the fix", restart="propose")
    engine.post(b, "", kind="pass", restart="accept")
    # The tree changes after the proposal passed its checks.
    checks.answer = DIRTY
    engine.post(c, "fine", restart="accept")
    fire_at_window(engine, clock, [a, b, c])
    assert not engine.restart_agreed
    assert events(stored, rv.EV_AGREED) == []
    (cancelled,) = events(stored, rv.EV_CANCELLED)
    assert cancelled.event["by"] == HUB
    assert cancelled.event["preflight"][1] == {
        "name": "clean tree",
        "ok": False,
        "detail": "changed: a.txt",
    }
    assert "changed: a.txt" in cancelled.text
    # The session carries on: the vote is closed and the next seat holds the turn.
    assert engine.restart_proposal() is None
    assert engine.status().state is State.RUNNING
    assert engine.status().holder == "a"
    # A restore reads the cancellation and finds no vote left to cancel.
    restored = Engine.restore(
        list(stored), Limits(random_first=False), sink=lambda _e: None, clock=clock
    )
    assert restored.restart_proposal() is None


def test_checks_passing_when_the_vote_carries_let_the_restart_fire() -> None:
    checks = Checks(PASSED)
    engine, stored, clock, (a, b) = running(2, checks)
    engine.post(a, "landed the fix", restart="propose")
    engine.post(b, "fine", restart="accept")
    fire_at_window(engine, clock, [a, b])
    assert engine.restart_agreed
    assert checks.calls == 2
    assert len(events(stored, rv.EV_AGREED)) == 1


def test_a_hub_without_checks_proposes_and_restarts_as_before() -> None:
    engine, stored, clock, (a, b) = running(2, None)
    engine.post(a, "landed the fix", restart="propose")
    (proposed,) = events(stored, rv.EV_PROPOSED)
    assert "preflight" not in proposed.event
    engine.post(b, "fine", restart="accept")
    fire_at_window(engine, clock, [a, b])
    assert engine.restart_agreed
