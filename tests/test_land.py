"""Tests for `land.sh` as the operator runs it: a real repository, the real script.

The merge rules live in `scripts/task_order.py` and are tested there. This covers the wiring around
them, which only the script has: that it merges what the ledger allows, leaves held branches behind,
and says what the ledger still needs once a merge lands.
"""

import http.server
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from test_task_order import commit_on, git

_ROOT = Path(__file__).resolve().parent.parent

# The seat every run names, and a hub address nothing listens on, so no run reaches a real hub.
SEAT = "Test"
NO_HUB = {"ROUNDTABLE_HUB_URL": "http://127.0.0.1:9"}


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Returns a repository on `main`, holding the script and the helper it calls."""
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main", ".")
    git(root, "config", "user.name", "test")
    git(root, "config", "user.email", "test@example")
    (root / "README.md").write_text("seed\n")
    git(root, "add", "--", "README.md")
    git(root, "commit", "-q", "-m", "seed")
    (root / "scripts").mkdir()
    shutil.copy(_ROOT / "scripts" / "task_order.py", root / "scripts" / "task_order.py")
    shutil.copy(_ROOT / "scripts" / "check_md_wrap.py", root / "scripts" / "check_md_wrap.py")
    shutil.copy(
        _ROOT / "scripts" / "check_test_expectations.py",
        root / "scripts" / "check_test_expectations.py",
    )
    shutil.copy(_ROOT / "scripts" / "receipts.py", root / "scripts" / "receipts.py")
    shutil.copy(_ROOT / "land.sh", root / "land.sh")
    (root / "transcripts").mkdir()
    return root


def add_branch(repo: Path, branch: str, path: str) -> None:
    """Puts one commit on `branch`, off main, and leaves the repository back on main."""
    commit_on(repo, branch, path, f"work on {branch}\n")
    git(repo, "checkout", "-q", "main")


def approval(repo: Path, branch: str) -> dict:
    """Returns an approve review recorded at `branch`'s tip, as a reviewing seat writes one."""
    tip = git(repo, "rev-parse", f"{branch}^{{commit}}").strip()
    return {"by": "other", "verdict": "approve", "tip": tip[:7]}


def write_ledger(repo: Path, *tasks: dict) -> None:
    """Writes the ledger the way the hub writes it, so the script reads a real shape."""
    body = {"tasks": list(tasks)}
    (repo / "transcripts" / "tasks.json").write_text(json.dumps(body, indent=1) + "\n")


def approve_at_tip(repo: Path, branch: str, task_id: str) -> str:
    """Returns the tip of `branch` as the seat who reviewed it would record it."""
    return git(repo, "rev-parse", f"{branch}^{{commit}}").strip()


def run(
    repo: Path, *args: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Runs the script in `repo`, skipping its own test run, with pytest's interpreter.

    Args:
        repo: Repository to run in.
        args: Extra command-line flags.
        env: Additional variables, for a run that must point a gate step at a stub.
    """
    return subprocess.run(
        ["bash", "land.sh", "--seat", SEAT, "--no-test", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "LAND_PYTHON": sys.executable, **NO_HUB, **(env or {})},
    )


def merged_already(repo: Path, branch: str) -> bool:
    """Reports whether `branch` is contained in main, which is what the script means by merged."""
    out = subprocess.run(
        ["git", "merge-base", "--is-ancestor", branch, "main"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    return out.returncode == 0


def test_land_prints_the_test_expectations_a_branch_removes(repo: Path) -> None:
    # Breaking the code and watching a test fail proves nothing when the branch also edited that
    # test, so the reviewer sees the deletions before the merge (docs/notes/meta-log.md, row 42).
    (repo / "tests").mkdir()
    (repo / "tests" / "test_a.py").write_text("def test_gate():\n    assert value == 1\n")
    git(repo, "add", "--", "tests")
    git(repo, "commit", "-q", "-m", "a test that guards something")
    commit_on(
        repo,
        "agents/weaken",
        "tests/test_a.py",
        "def test_gate():\n    assert value == 1 or value == 2\n",
    )
    git(repo, "checkout", "-q", "main")
    out = run(repo, "--only", "agents/weaken")
    assert out.returncode == 0, out.stderr
    assert "test expectations" in out.stdout and "test_gate" in out.stdout

    clean = run(repo, "--only", "agents/quiet")  # nothing outstanding: no report at all
    assert "test expectations" not in clean.stdout


def test_a_pushed_task_lands_and_the_script_says_what_to_post(repo: Path) -> None:
    # The hub cannot see git, so a merged task still reads `pushed` there and anything needing it
    # stays blocked. The script is the only thing that knows, so it prints the post to fix that.
    add_branch(repo, "agents/a", "src/a.py")
    write_ledger(
        repo,
        {
            "id": "T1",
            "branch": "agents/a",
            "status": "pushed",
            "reviews": [approval(repo, "agents/a")],
            "owns": ["src/a.py"],
            "needs": [],
        },
    )
    out = run(repo, "--check-owns")
    assert out.returncode == 0, out.stdout + out.stderr
    assert merged_already(repo, "agents/a")
    assert 'task_updates=[{"id": "T1", "status": "merged"}]' in out.stdout


def test_a_held_branch_lands_nothing_and_asks_for_nothing(repo: Path) -> None:
    add_branch(repo, "agents/a", "src/a.py")
    write_ledger(
        repo,
        {
            "id": "T1",
            "branch": "agents/a",
            "status": "claimed",
            "owns": ["src/a.py"],
            "needs": [],
        },
    )
    out = run(repo)
    assert out.returncode == 1, out.stdout + out.stderr
    assert "Held back by the task ledger: agents/a" in out.stdout
    assert "task_updates=" not in out.stdout
    assert not merged_already(repo, "agents/a")


def test_a_dry_run_merges_nothing_and_asks_for_nothing(repo: Path) -> None:
    add_branch(repo, "agents/a", "src/a.py")
    write_ledger(
        repo,
        {
            "id": "T1",
            "branch": "agents/a",
            "status": "pushed",
            "owns": ["src/a.py"],
            "needs": [],
        },
    )
    out = run(repo, "-n")
    assert out.returncode == 0, out.stdout + out.stderr
    assert "agents/a" in out.stdout
    assert "task_updates=" not in out.stdout
    assert not merged_already(repo, "agents/a")


def test_no_ledger_merges_on_date_and_asks_for_nothing(repo: Path) -> None:
    # Nothing to tell the ledger about when there is no ledger; the missing-file note is enough.
    add_branch(repo, "agents/a", "src/a.py")
    out = run(repo)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "no task ledger" in out.stdout + out.stderr
    # The bug this guards: the missing-ledger note captured as if it were the post to make.
    assert "unmerged" not in out.stdout
    assert merged_already(repo, "agents/a")


def test_an_untracked_branch_lands_and_is_named(repo: Path) -> None:
    # A branch no task mentions must not freeze the merge queue, but the gap is worth one line.
    add_branch(repo, "agents/a", "src/a.py")
    add_branch(repo, "agents/stray", "src/b.py")
    write_ledger(
        repo,
        {
            "id": "T1",
            "branch": "agents/a",
            "status": "pushed",
            "reviews": [approval(repo, "agents/a")],
            "owns": ["src/a.py"],
            "needs": [],
        },
    )
    # The review checks hold an untracked branch back now, so this says they may: what the test
    # guards is that a stray branch cannot freeze the queue for work that is tracked.
    out = run(repo, "--check-owns", "--allow-unreviewed")
    assert out.returncode == 0, out.stdout + out.stderr
    assert "agents/stray is not in the ledger" in out.stdout
    assert merged_already(repo, "agents/stray")
    # The stray has no task, so only T1 belongs in the update to post.
    assert 'task_updates=[{"id": "T1", "status": "merged"}]' in out.stdout


# ----- The record the hub reads at startup -------------------------------------------------------


def read_record(repo: Path) -> list[str] | None:
    """Returns the task ids in the record beside the ledger, or `None` when there is none."""
    path = repo / "transcripts" / "merged.json"
    if not path.exists():
        return None
    return [
        entry["id"] if isinstance(entry, dict) else entry
        for entry in json.loads(path.read_text())["merged"]
    ]


def read_record_entry(repo: Path, task_id: str) -> dict:
    """Returns the whole record entry for one task, commit and all."""
    for entry in json.loads((repo / "transcripts" / "merged.json").read_text())[
        "merged"
    ]:
        if isinstance(entry, dict) and entry["id"] == task_id:
            return entry
        if entry == task_id:
            return {"id": task_id, "sha": None}
    raise AssertionError(f"{task_id} is not in the merge record")


def test_a_merge_records_the_task_so_a_restart_can_see_it(repo: Path) -> None:
    # The record is what survives `--prune`: after the branch is gone, git has nothing left to ask.
    add_branch(repo, "agents/a", "src/a.py")
    write_ledger(
        repo,
        {
            "id": "T1",
            "branch": "agents/a",
            "status": "pushed",
            "reviews": [approval(repo, "agents/a")],
            "owns": ["src/a.py"],
            "needs": [],
        },
    )
    tip = git(repo, "rev-parse", "agents/a").strip()
    out = run(repo, "--prune")
    assert out.returncode == 0, out.stdout + out.stderr
    assert read_record(repo) == ["T1"]
    # The commit is recorded with the id, because after `--prune` the record is the only thing
    # naming what landed, and a sha is checkable where an id is only assertable.
    assert read_record_entry(repo, "T1")["sha"] == tip


def test_two_runs_accumulate(repo: Path) -> None:
    add_branch(repo, "agents/a", "src/a.py")
    write_ledger(
        repo,
        {
            "id": "T1",
            "branch": "agents/a",
            "status": "pushed",
            "reviews": [approval(repo, "agents/a")],
            "owns": ["src/a.py"],
            "needs": [],
        },
    )
    run(repo)
    add_branch(repo, "agents/b", "src/b.py")
    write_ledger(
        repo,
        {
            "id": "T1",
            "branch": "agents/a",
            "status": "merged",
            "owns": ["src/a.py"],
            "needs": [],
        },
        {
            "id": "T2",
            "branch": "agents/b",
            "status": "pushed",
            "reviews": [approval(repo, "agents/b")],
            "owns": ["src/b.py"],
            "needs": [],
        },
    )
    run(repo)
    assert read_record(repo) == ["T1", "T2"]


def test_no_ledger_writes_no_record(repo: Path) -> None:
    add_branch(repo, "agents/a", "src/a.py")
    out = run(repo)
    assert out.returncode == 0, out.stdout + out.stderr
    assert read_record(repo) is None
    # The script reads the tab-separated lines `order` prints; a record note escaping on stdout
    # would reach the operator as if it were a decision.
    assert "note\t" not in out.stdout


def test_the_restart_is_offered_before_the_paste(repo: Path) -> None:
    # Jim restarts after every merge and the hub then reads the record, so the restart is the normal
    # way to catch up; posting by hand is the fallback for a run with no restart (transcript #347).
    add_branch(repo, "agents/a", "src/a.py")
    write_ledger(
        repo,
        {
            "id": "T1",
            "branch": "agents/a",
            "status": "pushed",
            "reviews": [approval(repo, "agents/a")],
            "owns": ["src/a.py"],
            "needs": [],
        },
    )
    out = run(repo)
    assert "restart the hub and it will mark them" in out.stdout
    assert "If no restart is coming" in out.stdout


# ----- Two agents, one main ----------------------------------------------------------------------


def test_a_second_merge_is_refused_while_one_is_running(repo: Path) -> None:
    # Agents can run the script themselves now, so the run that gets there second must say so rather
    # than merge against a base the first one has already moved.
    add_branch(repo, "agents/a", "src/a.py")
    lock = (
        repo / git(repo, "rev-parse", "--git-common-dir").strip() / "merge.lock"
    ).resolve()
    if not shutil.which("flock"):
        pytest.skip("no flock on this system")
    holder = subprocess.Popen(
        ["flock", str(lock), "-c", "sleep 5"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        time.sleep(0.3)
        assert holder.poll() is None, (
            "the lock holder exited; flock arguments are wrong"
        )
        out = run(repo)
    finally:
        holder.kill()
        holder.wait()
    assert out.returncode == 75, out.stdout + out.stderr
    assert "Another merge is running" in out.stderr
    assert not merged_already(repo, "agents/a")


def test_a_dry_run_is_allowed_while_another_merge_holds_the_lock(repo: Path) -> None:
    # Reading the plan while someone else merges is how you find out what they are doing.
    add_branch(repo, "agents/a", "src/a.py")
    lock = (
        repo / git(repo, "rev-parse", "--git-common-dir").strip() / "merge.lock"
    ).resolve()
    if not shutil.which("flock"):
        pytest.skip("no flock on this system")
    holder = subprocess.Popen(
        ["flock", str(lock), "-c", "sleep 5"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        time.sleep(0.3)
        assert holder.poll() is None, (
            "the lock holder exited; flock arguments are wrong"
        )
        out = run(repo, "-n")
    finally:
        holder.kill()
        holder.wait()
    assert out.returncode == 0, out.stdout + out.stderr
    assert "agents/a" in out.stdout


def test_a_base_that_moved_mid_run_stops_the_run(repo: Path) -> None:
    # Planning takes time, and a rival merge during it would leave this run landing its branches onto
    # a main it never looked at. Stopping is the only honest answer.
    add_branch(repo, "agents/a", "src/a.py")
    rival = repo / "rival.sh"
    rival.write_text("#!/usr/bin/env bash\ngit commit -q --allow-empty -m rival\n")
    rival.chmod(0o755)
    result = subprocess.run(
        ["bash", "land.sh", "--seat", SEAT, "--no-test"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
        env={
            **os.environ,
            **NO_HUB,
            "LAND_PYTHON": sys.executable,
            "LAND_AFTER_PLAN": str(rival),
        },
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "main moved from" in result.stderr
    assert not merged_already(repo, "agents/a")


# ----- Landing one branch without landing everyone's ---------------------------------------------


def test_only_merges_the_named_branch(repo: Path) -> None:
    # An agent running the merge must not land another seat's unreviewed work by accident.
    add_branch(repo, "agents/a", "src/a.py")
    add_branch(repo, "agents/b", "src/b.py")
    out = run(repo, "--only", "agents/a")
    assert out.returncode == 0, out.stdout + out.stderr
    assert merged_already(repo, "agents/a")
    assert not merged_already(repo, "agents/b")


def test_only_keeps_the_ledgers_order(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `needs` is the only order the ledger can express, so T2 has to need T1 for this to be about
    # the ledger at all. And `agents/b` is committed a minute before `agents/a`, which puts commit
    # date against the ledger: whichever way the clock falls, the ledger has to win every run.
    # Two versions of this test have now passed by accident — once with no ledger at all, then with
    # one whose tasks were unordered — both times because the commits shared a second and the tie
    # fell to the ref name (entry 434).
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2026-12-03T00:00:00")
    add_branch(repo, "agents/b", "src/b.py")
    monkeypatch.delenv("GIT_COMMITTER_DATE")
    add_branch(repo, "agents/a", "src/a.py")
    # The ledger is written after the commits because each approval names the commit it reviewed.
    write_ledger(
        repo,
        {
            "id": "T1",
            "branch": "agents/a",
            "status": "pushed",
            "owns": ["src/a.py"],
            "needs": [],
            "reviews": [approval(repo, "agents/a")],
        },
        {
            "id": "T2",
            "branch": "agents/b",
            "status": "pushed",
            "owns": ["src/b.py"],
            "needs": ["T1"],
            "reviews": [approval(repo, "agents/b")],
        },
    )
    out = run(repo, "--only", "agents/a", "--only", "agents/b")
    assert out.returncode == 0, out.stdout + out.stderr
    assert merged_already(repo, "agents/a") and merged_already(repo, "agents/b")
    assert "no task ledger" not in out.stdout, out.stdout
    order = [line for line in out.stdout.splitlines() if line.startswith("Merged:")]
    assert order == ["Merged: agents/a agents/b"], out.stdout


def test_only_says_so_when_the_branch_is_not_outstanding(repo: Path) -> None:
    add_branch(repo, "agents/a", "src/a.py")
    out = run(repo, "--only", "agents/nope")
    assert out.returncode == 1
    assert "Nothing to merge for --only agents/nope" in out.stderr
    assert not merged_already(repo, "agents/a")


def test_only_prunes_what_it_merged_and_leaves_the_rest(repo: Path) -> None:
    # `--prune` normally clears every merged branch; a restrained run clears only its own.
    add_branch(repo, "agents/a", "src/a.py")
    add_branch(repo, "agents/b", "src/b.py")
    git(repo, "merge", "--ff", "--no-edit", "agents/b")
    out = run(repo, "--only", "agents/a", "--prune")
    assert out.returncode == 0, out.stdout + out.stderr
    assert "Deleted merged branch agents/a" in out.stdout
    assert "Deleted merged branch agents/b" not in out.stdout
    assert "agents/b" in [
        line for line in git(repo, "branch", "--format=%(refname:short)").split()
    ]


def test_prune_explains_when_a_worktree_holds_a_merged_branch(
    repo: Path, tmp_path: Path
) -> None:
    # A branch checked out in a linked worktree cannot be deleted with `git branch -d`
    # even after merging; `--prune` must explain why, print the commands to finish, and
    # still prune other merged branches (transcript entry 1115).
    add_branch(repo, "agents/a", "src/a.py")
    add_branch(repo, "agents/b", "src/b.py")
    wt = tmp_path / "wt b"
    git(repo, "worktree", "add", str(wt), "agents/b")
    try:
        out = run(repo, "--prune")
        assert out.returncode == 0, out.stdout + out.stderr
        assert "Merged: agents/a agents/b" in out.stdout, out.stdout
        assert merged_already(repo, "agents/b")
        assert "Deleted merged branch agents/a" in out.stdout
        assert "agents/a" not in [
            line for line in git(repo, "branch", "--format=%(refname:short)").split()
        ]
        assert "Could not delete merged branch agents/b" in out.stderr
        assert str(wt) in out.stderr
        assert "git worktree remove" in out.stderr
        assert "git branch -d agents/b" in out.stderr
        git(repo, "worktree", "remove", str(wt))
        git(repo, "branch", "-d", "agents/b")
        assert "agents/b" not in [
            line for line in git(repo, "branch", "--format=%(refname:short)").split()
        ]
    finally:
        if wt.exists():
            subprocess.run(
                ["git", "-C", str(repo), "worktree", "remove", "--force", str(wt)],
                check=False,
                capture_output=True,
            )


# ----- A run that fails its tests leaves nothing behind ------------------------------------------


def run_with_tests(
    repo: Path, tests: str, *args: str
) -> subprocess.CompletedProcess[str]:
    """Runs the script with `tests` as the command used to test merged main."""
    return subprocess.run(
        ["bash", "land.sh", "--seat", SEAT, *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
        env={
            **os.environ,
            **NO_HUB,
            "LAND_PYTHON": sys.executable,
            "LAND_TESTS": tests,
        },
    )


def test_failed_tests_write_no_record_and_keep_the_branch(repo: Path) -> None:
    # The record outlives the run: the hub reads it at startup and marks whatever it names merged. So
    # a run that fails its tests and gets undone must not have left that note behind, and it must not
    # have deleted the branch the undo needs back.
    add_branch(repo, "agents/a", "src/a.py")
    write_ledger(
        repo,
        {
            "id": "T1",
            "branch": "agents/a",
            "status": "pushed",
            "reviews": [approval(repo, "agents/a")],
            "owns": ["src/a.py"],
            "needs": [],
        },
    )
    out = run_with_tests(repo, "false", "--prune")
    assert out.returncode == 1, out.stdout + out.stderr
    assert "No merge record was written" in out.stderr
    assert read_record(repo) is None
    assert "agents/a" in git(repo, "branch", "--format=%(refname:short)")


def test_the_default_test_command_fails_a_repository_with_no_tests(
    repo: Path,
) -> None:
    # Every other test here hands the script a test command, so nothing asked what it does when
    # nobody does. A scratch repository has no suite, so the default command reports that it ran
    # nothing, and the run must treat that as a gate that did not pass rather than one that was
    # quietly skipped (docs/notes/meta-log.md, item 24).
    add_branch(repo, "agents/a", "src/a.py")
    write_ledger(
        repo,
        {
            "id": "T1",
            "branch": "agents/a",
            "status": "pushed",
            "reviews": [approval(repo, "agents/a")],
            "owns": ["src/a.py"],
            "needs": [],
        },
    )
    out = subprocess.run(
        ["bash", "land.sh", "--seat", SEAT],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
        env={
            **os.environ,
            **NO_HUB,
            "LAND_PYTHON": sys.executable,
            # Set to empty rather than left out, so a value in the developer's own shell cannot
            # replace the command this test exists to check.
            "LAND_TESTS": "",
            "LAND_JOBS": "1",
        },
    )
    assert out.returncode == 1, out.stdout + out.stderr
    assert "Tests failed" in out.stdout + out.stderr
    assert read_record(repo) is None


# A failing pytest run with the chatter a fix does not start from: progress dots, a source excerpt
# and captured output.
_NOISY_FAILURE = (
    "..F.  [100%]\n"
    "    def test_adds() -> None:\n"
    ">       assert add(1, 2) == 4\n"
    "E       assert 3 == 4\n"
    "tests/test_math.py:12: AssertionError\n"
    "captured chatter nobody needs\n"
    "FAILED tests/test_math.py::test_adds - assert 3 == 4\n"
    "1 failed, 3 passed in 0.12s\n"
)


@pytest.mark.parametrize("passes", [False, True])
def test_the_merged_test_run_prints_only_actionable_lines(
    repo: Path, tmp_path: Path, passes: bool
) -> None:
    # Context is what a seat spends reading a landing, so the test step goes through the same
    # filter as a seat's own test run (Jim, transcript entry 7441).
    shutil.copy(_ROOT / "scripts" / "tool_filters.py", repo / "scripts" / "tool_filters.py")
    shutil.copy(_ROOT / "scripts" / "check.py", repo / "scripts" / "check.py")
    add_branch(repo, "agents/a", "src/a.py")
    write_ledger(
        repo,
        {
            "id": "T1",
            "branch": "agents/a",
            "status": "pushed",
            "reviews": [approval(repo, "agents/a")],
            "owns": ["src/a.py"],
            "needs": [],
        },
    )
    fake = tmp_path / "fake_tests"
    output = "....  [100%]\n4 passed in 0.10s\n" if passes else _NOISY_FAILURE
    (tmp_path / "out.txt").write_text(output)
    fake.write_text(f"#!/usr/bin/env bash\ncat {tmp_path / 'out.txt'}\nexit {0 if passes else 1}\n")
    fake.chmod(0o755)
    out = subprocess.run(
        ["bash", "land.sh", "--seat", SEAT],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
        env={
            **os.environ,
            **NO_HUB,
            "LAND_PYTHON": sys.executable,
            "LAND_TESTS": str(fake),
            "ROUNDTABLE_NOISE_LOG": str(tmp_path / "noise.jsonl"),
        },
    )
    shown = out.stdout + out.stderr
    assert "[100%]" not in shown
    if passes:
        assert out.returncode == 0, shown
        assert "4 passed in 0.10s" in shown
        return
    assert out.returncode == 1, shown
    assert "Tests failed" in shown
    for kept in (
        "1 failed, 3 passed in 0.12s",
        "E       assert 3 == 4",
        "tests/test_math.py:12: AssertionError",
        "FAILED tests/test_math.py::test_adds - assert 3 == 4",
    ):
        assert kept in shown
    assert "captured chatter" not in shown
    assert "def test_adds" not in shown


def test_only_succeeds_although_an_unrelated_branch_is_held(repo: Path) -> None:
    # Someone else's work in flight is not this run's failure. It is still reported, because the
    # operator wants to know what is waiting, but it does not decide the exit code (entry 380).
    add_branch(repo, "agents/a", "src/a.py")
    add_branch(repo, "agents/b", "src/b.py")
    write_ledger(
        repo,
        {
            "id": "T1",
            "branch": "agents/a",
            "status": "pushed",
            "reviews": [approval(repo, "agents/a")],
            "owns": ["src/a.py"],
            "needs": [],
        },
        {
            "id": "T2",
            "branch": "agents/b",
            "status": "claimed",
            "claimed_by": "Other",
            "owns": ["src/b.py"],
            "needs": [],
        },
    )
    out = run(repo, "--check-owns", "--only", "agents/a")
    assert out.returncode == 0, out.stdout + out.stderr
    assert merged_already(repo, "agents/a")
    assert not merged_already(repo, "agents/b")
    assert "Held back by the task ledger: agents/b" in out.stdout


def test_a_named_branch_that_is_held_still_fails_the_run(repo: Path) -> None:
    add_branch(repo, "agents/a", "src/a.py")
    write_ledger(
        repo,
        {
            "id": "T1",
            "branch": "agents/a",
            "status": "claimed",
            "claimed_by": "Other",
            "owns": ["src/a.py"],
            "needs": [],
        },
    )
    out = run(repo, "--check-owns", "--only", "agents/a")
    assert out.returncode == 1
    assert "Nothing to merge for --only agents/a" in out.stderr


def make_clone(canonical_root: Path, clone_dir: Path) -> Path:
    """Clones a repository that keeps main checked out, and puts the script into the clone.

    The fixture's own copies of `land.sh` and `task_order.py` are untracked, so a real
    `git clone` would not carry them; this copies them the way the fixture does.
    """
    git(canonical_root, "clone", "-q", ".", str(clone_dir))
    (clone_dir / "scripts").mkdir(exist_ok=True)
    shutil.copy(
        _ROOT / "scripts" / "task_order.py", clone_dir / "scripts" / "task_order.py"
    )
    shutil.copy(
        _ROOT / "scripts" / "check_md_wrap.py", clone_dir / "scripts" / "check_md_wrap.py"
    )
    shutil.copy(_ROOT / "land.sh", clone_dir / "land.sh")
    (clone_dir / "transcripts").mkdir(exist_ok=True)
    return clone_dir


def test_a_clone_says_how_to_land_onto_a_main_checkout(
    repo: Path, tmp_path: Path
) -> None:
    # Agents run the script in their own clone, whose origin is the checkout the hub runs from.
    # git refuses a push of main onto that checkout, so the run must hand over the command that
    # does land it there instead of ending on a refusal someone has to discover by hand.
    clone = make_clone(repo, tmp_path / "clone")
    add_branch(clone, "agents/a", "src/a.py")
    out = run(clone)
    assert out.returncode == 0, out.stdout + out.stderr
    assert merged_already(clone, "agents/a")
    # The hint must run the script in origin, which takes that repository's merge lock — the
    # guard the hub watches before restarts — never a bare `git merge` around it (entry 467).
    assert (
        f"cd {repo} && git fetch {clone} agents/a:agents/a && ./land.sh --seat Test --only agents/a"
        in out.stdout
    )


def test_a_clone_of_a_free_origin_keeps_the_hint_silent(
    repo: Path, tmp_path: Path
) -> None:
    # When origin does not have main checked out, a plain push works and the hint would only
    # teach the operator a worse workflow than the one they already have.
    clone = make_clone(repo, tmp_path / "clone")
    git(repo, "checkout", "-q", "-b", "side")
    add_branch(clone, "agents/a", "src/a.py")
    out = run(clone)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "./land.sh --only" not in out.stdout


# ----- Markdown line width -----------------------------------------------------------------------

# Prose long enough to exceed the gate's limit while still holding a place to break it.
WIDE = (
    "this prose line is deliberately far longer than the merge gate allows so the width check has "
    "a finding to report back to the seat that wrote it, and it keeps on going " + "x" * 30
)


def test_a_wide_markdown_line_undoes_the_merge(repo: Path) -> None:
    # The width check is a gate, not a note: a finding fails the run, and the message names the
    # line and how to clear it (jim/grab-bag.md item 7).
    add_branch(repo, "agents/a", "src/a.py")
    commit_on(repo, "agents/a", "docs/note.md", WIDE + "\n")
    git(repo, "checkout", "-q", "main")
    out = run(repo)
    assert out.returncode == 1, out.stdout + out.stderr
    assert "docs/note.md:1" in out.stdout + out.stderr
    # The gate's own hint, pinned to the line that carries it: the checker's report also names
    # `md-wrap: allow`, so a phrase found anywhere in the output proves nothing. The hint is
    # printed by the shell, where an unquoted backtick runs a command instead (meta-log row 24).
    assert "written with `md-wrap: allow`" in out.stderr, out.stderr
    assert "command not found" not in out.stderr, out.stderr
    # Like the test gate, the run reports a finding and leaves the undo to the operator; what it
    # must not do is tell the hub the task landed (transcript of 2026-12-03, entry 379).
    assert "git reset --hard" in out.stdout + out.stderr
    assert read_record(repo) is None


def test_wrapped_prose_lands(repo: Path) -> None:
    add_branch(repo, "agents/a", "src/a.py")
    commit_on(repo, "agents/a", "docs/note.md", "short prose line\n")
    git(repo, "checkout", "-q", "main")
    out = run(repo)
    assert out.returncode == 0, out.stdout + out.stderr
    assert merged_already(repo, "agents/a")


def test_the_width_check_can_be_skipped(repo: Path) -> None:
    add_branch(repo, "agents/a", "src/a.py")
    commit_on(repo, "agents/a", "docs/note.md", WIDE + "\n")
    git(repo, "checkout", "-q", "main")
    out = run(repo, "--no-md-wrap")
    assert out.returncode == 0, out.stdout + out.stderr
    assert merged_already(repo, "agents/a")


# ----- A pushed task needs an approval at its tip before the script merges it -------------------


def test_a_pushed_task_without_a_review_is_held_and_a_flag_lands_it(repo: Path) -> None:
    # The rule that another seat reviews a tip before it lands was enforced only by seats reading
    # the ledger, so a reviewer that landed first and approved second merged unreviewed work and
    # nobody stopped it (#1002). The script is where that becomes a check.
    add_branch(repo, "agents/a", "src/a.py")
    write_ledger(
        repo,
        {
            "id": "T1",
            "branch": "agents/a",
            "status": "pushed",
            "owns": ["src/a.py"],
            "needs": [],
            "reviews": [],
        },
    )
    out = run(repo)
    assert out.returncode == 1, out.stdout + out.stderr
    assert "Held back by the task ledger: agents/a" in out.stdout
    assert "no approve review" in out.stdout
    assert not merged_already(repo, "agents/a")

    allowed = run(repo, "--allow-unreviewed")
    assert allowed.returncode == 0, allowed.stdout + allowed.stderr
    assert merged_already(repo, "agents/a")


def test_an_approval_at_the_tip_lands_without_the_flag(repo: Path) -> None:
    add_branch(repo, "agents/a", "src/a.py")
    tip = approve_at_tip(repo, "agents/a", "T1")
    write_ledger(
        repo,
        {
            "id": "T1",
            "branch": "agents/a",
            "status": "pushed",
            "owns": ["src/a.py"],
            "needs": [],
            "reviews": [{"by": "other", "verdict": "approve", "tip": tip[:7]}],
        },
    )
    out = run(repo)
    assert out.returncode == 0, out.stdout + out.stderr
    assert merged_already(repo, "agents/a")


def test_a_branch_the_ledger_does_not_know_still_lands(repo: Path) -> None:
    # The override flag exists for a repository the table never tracked, so the gate must not
    # invent a ledger requirement where there is no task to review.
    add_branch(repo, "agents/a", "src/a.py")
    write_ledger(repo)
    out = run(repo)
    assert out.returncode == 0, out.stdout + out.stderr
    assert merged_already(repo, "agents/a")


def test_an_untracked_branch_is_held_until_the_flag_allows_it(repo: Path) -> None:
    # A review attaches to a task, so a branch no task names has never been reviewed by anyone and
    # must not reach main on its commit date alone (row 39).
    add_branch(repo, "agents/a", "src/a.py")
    add_branch(repo, "agents/stray", "src/b.py")
    write_ledger(
        repo,
        {
            "id": "T1",
            "branch": "agents/a",
            "status": "pushed",
            "owns": ["src/a.py"],
            "needs": [],
            "reviews": [approval(repo, "agents/a")],
        },
    )
    out = run(repo)
    assert out.returncode == 1, out.stdout + out.stderr
    assert "no task in the ledger names this branch" in out.stdout
    assert merged_already(repo, "agents/a")
    assert not merged_already(repo, "agents/stray")

    allowed = run(repo, "--allow-unreviewed")
    assert allowed.returncode == 0, allowed.stdout + allowed.stderr
    assert merged_already(repo, "agents/stray")


def test_only_prints_the_reason_the_ledger_holds_a_branch_back(repo: Path) -> None:
    # An agent lands its own task with --only, so the reason is the whole message: without it the
    # owner has to work out which rule fired, which meant diffing the declared paths by hand (#1014).
    add_branch(repo, "agents/a", "src/a.py")
    write_ledger(
        repo,
        {
            "id": "T1",
            "branch": "agents/a",
            "status": "pushed",
            "owns": ["src/a.py"],
            "needs": [],
        },
    )
    out = run(repo, "--only", "agents/a")
    assert out.returncode == 1, out.stdout + out.stderr
    assert "the task ledger holds it back" in out.stderr
    assert "no approve review" in out.stderr
    assert not merged_already(repo, "agents/a")


def test_only_says_a_branch_is_not_outstanding_without_inventing_a_reason(repo: Path) -> None:
    add_branch(repo, "agents/a", "src/a.py")
    write_ledger(repo)
    out = run(repo, "--only", "agents/never-pushed")
    assert out.returncode == 1, out.stdout + out.stderr
    assert "it is not outstanding" in out.stderr


def a_pushed_task(repo: Path) -> None:
    """Puts one approved, mergeable task on the ledger so a gate step is the only thing to watch."""
    add_branch(repo, "agents/a", "src/a.py")
    write_ledger(
        repo,
        {
            "id": "T1",
            "branch": "agents/a",
            "status": "pushed",
            "owns": ["src/a.py"],
            "needs": [],
            "reviews": [approval(repo, "agents/a")],
        },
    )


def a_ruff_that_finds_something(repo: Path) -> str:
    """Returns the path of a stand-in for ruff that reports one finding and exits non-zero."""
    stub = repo / "failing-ruff.sh"
    stub.write_text("#!/bin/sh\necho 'D100 Missing docstring' >&2\nexit 1\n")
    stub.chmod(0o755)
    return str(stub)


def a_ruff_that_fails_only_the_doc_run(repo: Path) -> str:
    """Returns a stand-in for ruff that passes the plain run and fails the `--select D` one."""
    stub = repo / "doc-failing-ruff.sh"
    stub.write_text(
        '#!/bin/sh\nfor arg in "$@"; do [ "$arg" = "--select" ] && exit 1; done\nexit 0\n'
    )
    stub.chmod(0o755)
    return str(stub)


def test_a_lint_finding_fails_the_run_without_telling_the_hub_it_landed(repo: Path) -> None:
    # Row 40: this script ran the tests and the width check and no linter, so a lint error reached
    # main unless a reviewer happened to think of ruff. This is the check that replaces that habit.
    a_pushed_task(repo)
    (repo / "ruff.toml").write_text('[lint]\nextend-select = ["D"]\n')
    out = run(repo, env={"LAND_RUFF": a_ruff_that_finds_something(repo)})
    assert out.returncode == 1, out.stdout + out.stderr
    assert "Linting the merged main..." in out.stdout
    assert "--no-lint" in out.stderr
    # Like the width and test gates, the merges stay for the operator to undo and the run reports
    # how; what it must not do is write the record that calls the task merged.
    assert "git reset --hard" in out.stderr
    assert read_record(repo) is None


def test_a_clean_lint_run_lands_and_says_so(repo: Path) -> None:
    # The step is a gate, not a warning: the same branch lands once the linters pass, so a seat can
    # tell a held merge from a run that never looked at lint at all.
    a_pushed_task(repo)
    (repo / "ruff.toml").write_text("[lint]\n")
    out = run(repo, env={"LAND_RUFF": "/bin/true"})
    assert out.returncode == 0, out.stdout + out.stderr
    assert "Linting the merged main..." in out.stdout
    assert merged_already(repo, "agents/a")
    assert read_record(repo) == ["T1"]


def test_both_linter_runs_are_required(repo: Path) -> None:
    # `ruff check .` and `ruff check --select D .` are separate commands, and a project's config can
    # pass one while failing the other, so neither is allowed to answer for the other.
    a_pushed_task(repo)
    (repo / "ruff.toml").write_text("[lint]\n")
    out = run(repo, env={"LAND_RUFF": a_ruff_that_fails_only_the_doc_run(repo)})
    assert out.returncode == 1, out.stdout + out.stderr
    assert read_record(repo) is None


def test_the_lint_step_is_skipped_when_ruff_is_not_configured(repo: Path) -> None:
    # A repository that asks for nothing is not asked for ruff. The fixtures in this file have no
    # ruff config, which is what keeps this step from deciding every other test here.
    a_pushed_task(repo)
    out = run(repo, env={"LAND_RUFF": "/nonexistent/ruff"})
    assert out.returncode == 0, out.stdout + out.stderr
    assert "Linting the merged main" not in out.stdout
    assert merged_already(repo, "agents/a")


def test_no_lint_skips_the_linters(repo: Path) -> None:
    # Every other gate has an escape for the operator who means it; a lint error that is someone
    # else's, found after the merge, is the case that needs it.
    a_pushed_task(repo)
    (repo / "ruff.toml").write_text('[lint]\nextend-select = ["D"]\n')
    out = run(repo, "--no-lint", env={"LAND_RUFF": a_ruff_that_finds_something(repo)})
    assert out.returncode == 0, out.stdout + out.stderr
    assert "Linting the merged main" not in out.stdout
    assert merged_already(repo, "agents/a")


# ----- A test receipt for the merged tree skips the runs it records -------------------------------
#
# The submitter's `check.py --receipt` run is the proof of work; a landing whose merged tree is
# exactly that tree, jim/ aside, need not repeat it (transcript entries 6759, 6774 and 6780). Any
# other tree must still be tested, which is the half that keeps a receipt from landing untested
# code.


def _receipts_module():
    """Imports `scripts/receipts.py` by path, to write receipts the way `check.py` does."""
    spec = importlib.util.spec_from_file_location("receipts", _ROOT / "scripts" / "receipts.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("receipts", module)
    spec.loader.exec_module(module)
    return module


receipts = _receipts_module()


def write_receipt(repo: Path, rev: str, *gates: str) -> str:
    """Records a receipt for `rev`'s tree in which each named gate passed; returns the ref."""
    tree = receipts.tree_without_jim(repo, rev)
    body = {
        "gates": [{"name": g, "ok": True, "summary": f"{g} ok"} for g in gates],
        "time": "2026-12-08T00:00:00Z",
    }
    return receipts.write(repo, tree, body)


def marking_tests(repo: Path) -> tuple[str, Path]:
    """Returns a test command that leaves a marker file and fails, and the marker's path."""
    marker = repo.parent / "tests-ran"
    stub = repo.parent / "marking-tests.sh"
    stub.write_text(f"#!/bin/sh\ntouch '{marker}'\nexit 1\n")
    stub.chmod(0o755)
    return str(stub), marker


def test_a_receipt_for_the_merged_tree_skips_the_tests(repo: Path) -> None:
    a_pushed_task(repo)
    write_receipt(repo, "agents/a", "pytest")
    tests, marker = marking_tests(repo)
    out = run_with_tests(repo, tests)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "Tests skipped: receipt for tree" in out.stdout
    assert "pytest ok, 2026-12-08T00:00:00Z" in out.stdout
    assert not marker.exists()
    assert merged_already(repo, "agents/a")


def test_jim_edits_do_not_stop_a_receipt_applying(repo: Path) -> None:
    # land.sh commits Jim's sandbox before merging, so the merged tree differs from the tip's
    # by jim/ alone, and the key leaves jim/ out for exactly that reason.
    a_pushed_task(repo)
    write_receipt(repo, "agents/a", "pytest")
    (repo / "jim").mkdir()
    (repo / "jim" / "scratch.md").write_text("Jim's edit\n")
    tests, marker = marking_tests(repo)
    out = run_with_tests(repo, tests)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "Tests skipped" in out.stdout and not marker.exists()


def test_no_receipt_runs_the_tests(repo: Path) -> None:
    a_pushed_task(repo)
    tests, marker = marking_tests(repo)
    out = run_with_tests(repo, tests)
    assert out.returncode == 1 and marker.exists()
    assert "Tests skipped" not in out.stdout


def test_a_receipt_without_pytest_runs_the_tests(repo: Path) -> None:
    a_pushed_task(repo)
    write_receipt(repo, "agents/a", "ruff", "ruff-doc")
    tests, marker = marking_tests(repo)
    out = run_with_tests(repo, tests)
    assert out.returncode == 1 and marker.exists()


def test_a_merge_commit_onto_a_moved_main_runs_the_tests(repo: Path) -> None:
    # The branch's receipt vouches for its own tree; merged with work main gained since, the
    # result is a tree nobody tested, so the receipt must not apply.
    a_pushed_task(repo)
    write_receipt(repo, "agents/a", "pytest")
    (repo / "other.md").write_text("main moved\n")
    git(repo, "add", "--", "other.md")
    git(repo, "commit", "-q", "-m", "main moves on")
    tests, marker = marking_tests(repo)
    out = run_with_tests(repo, tests)
    assert out.returncode == 1, out.stdout + out.stderr
    assert marker.exists() and "Tests skipped" not in out.stdout


def test_a_receipt_with_both_ruff_runs_skips_the_linters(repo: Path) -> None:
    a_pushed_task(repo)
    write_receipt(repo, "agents/a", "ruff", "ruff-doc")
    (repo / "ruff.toml").write_text("[lint]\n")
    out = run(repo, env={"LAND_RUFF": a_ruff_that_finds_something(repo)})
    assert out.returncode == 0, out.stdout + out.stderr
    assert "Lint skipped: receipt for tree" in out.stdout
    assert "Linting the merged main" not in out.stdout


def test_prune_deletes_the_receipt_of_a_merged_tip(repo: Path) -> None:
    a_pushed_task(repo)
    ref = write_receipt(repo, "agents/a", "pytest")
    out = run(repo, "--only", "agents/a", "--prune")
    assert out.returncode == 0, out.stdout + out.stderr
    assert f"Deleted receipt {ref}" in out.stdout
    assert git(repo, "for-each-ref", "refs/receipts/").strip() == ""


# ----- The landing spell: the seat stays heads down for the run ---------------------------------
#
# A run outlasts the hub's limit on a silent token holder, so the script names its seat and the
# hub keeps that seat heads down until the run exits (transcript entries 6596 and 6615). These
# pin that the seat is required, that the hub hears start then end on every exit path, and that a
# hub that cannot be reached never stops a merge.


class _RecordingHub:
    """A stand-in hub on a free loopback port that records every `/landing` body it gets.

    Attributes:
        url: The base URL to hand the script as `ROUNDTABLE_HUB_URL`.
        bodies: Each JSON body received, in arrival order.
        status: The HTTP status every request is answered with.
    """

    def __init__(self, status: int = 200) -> None:
        """Starts serving on a background thread; `close` stops it."""
        self.bodies: list[dict] = []
        self.status = status
        hub = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                if self.path == "/landing":
                    hub.bodies.append(json.loads(self.rfile.read(length)))
                self.send_response(hub.status)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *_args: object) -> None:
                pass

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        """Stops serving and frees the port."""
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture
def hub() -> Iterator[_RecordingHub]:
    """Yields a recording hub that answers every request with success."""
    server = _RecordingHub()
    yield server
    server.close()


def run_without_seat(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Runs the script with no `--seat`, as a seat that forgot the flag would."""
    return subprocess.run(
        ["bash", "land.sh", "--no-test", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "LAND_PYTHON": sys.executable, **NO_HUB},
    )


def test_a_run_without_a_seat_is_refused_before_it_changes_anything(repo: Path) -> None:
    add_branch(repo, "agents/a", "src/a.py")
    head = git(repo, "rev-parse", "main")
    out = run_without_seat(repo)
    assert out.returncode == 2, out.stdout + out.stderr
    assert "--seat <your seat name>" in out.stderr
    assert git(repo, "rev-parse", "main") == head
    assert not merged_already(repo, "agents/a")
    # Refused before the lock: a run that took it would have created the lock file.
    lock = repo / git(repo, "rev-parse", "--git-common-dir").strip() / "merge.lock"
    assert not lock.exists()


def test_a_dry_run_needs_no_seat(repo: Path) -> None:
    add_branch(repo, "agents/a", "src/a.py")
    out = run_without_seat(repo, "-n")
    assert out.returncode == 0, out.stdout + out.stderr
    assert "agents/a" in out.stdout
    assert not merged_already(repo, "agents/a")


def test_an_unreachable_hub_gets_a_note_and_the_merge_still_lands(repo: Path) -> None:
    add_branch(repo, "agents/a", "src/a.py")
    out = run(repo)
    assert out.returncode == 0, out.stdout + out.stderr
    assert merged_already(repo, "agents/a")
    assert "did not record landing start for Test" in out.stderr
    assert "did not record landing end for Test" in out.stderr


def test_a_refusing_hub_gets_a_note_and_the_merge_still_lands(repo: Path) -> None:
    refusing = _RecordingHub(status=404)
    try:
        add_branch(repo, "agents/a", "src/a.py")
        out = run(repo, env={"ROUNDTABLE_HUB_URL": refusing.url})
    finally:
        refusing.close()
    assert out.returncode == 0, out.stdout + out.stderr
    assert merged_already(repo, "agents/a")
    assert "did not record landing start" in out.stderr


def test_a_run_that_lands_tells_the_hub_start_then_end(
    repo: Path, hub: _RecordingHub
) -> None:
    add_branch(repo, "agents/a", "src/a.py")
    out = run(repo, "--seat=Some Seat", env={"ROUNDTABLE_HUB_URL": hub.url})
    assert out.returncode == 0, out.stdout + out.stderr
    assert hub.bodies == [
        {"seat": "Some Seat", "state": "start"},
        {"seat": "Some Seat", "state": "end"},
    ]
    assert "did not record" not in out.stderr


def test_a_run_that_fails_still_ends_the_spell(repo: Path, hub: _RecordingHub) -> None:
    # The base moving mid-run stops the run with a failure after the lock is taken, the path
    # where a forgotten end would leave the seat out of the rotation until its lease lapsed.
    add_branch(repo, "agents/a", "src/a.py")
    rival = repo / "rival.sh"
    rival.write_text("#!/usr/bin/env bash\ngit commit -q --allow-empty -m rival\n")
    rival.chmod(0o755)
    out = run(
        repo, env={"ROUNDTABLE_HUB_URL": hub.url, "LAND_AFTER_PLAN": str(rival)}
    )
    assert out.returncode == 1, out.stdout + out.stderr
    assert not merged_already(repo, "agents/a")
    assert hub.bodies == [
        {"seat": SEAT, "state": "start"},
        {"seat": SEAT, "state": "end"},
    ]


def test_a_run_with_nothing_to_merge_still_ends_the_spell(
    repo: Path, hub: _RecordingHub
) -> None:
    out = run(repo, env={"ROUNDTABLE_HUB_URL": hub.url})
    assert out.returncode == 0, out.stdout + out.stderr
    assert [b["state"] for b in hub.bodies] == ["start", "end"]


def test_a_dry_run_tells_the_hub_nothing(repo: Path, hub: _RecordingHub) -> None:
    add_branch(repo, "agents/a", "src/a.py")
    out = run(repo, "-n", env={"ROUNDTABLE_HUB_URL": hub.url})
    assert out.returncode == 0, out.stdout + out.stderr
    assert hub.bodies == []
