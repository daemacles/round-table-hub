"""Tests for `fast-forward.sh` as the operator runs it: a real repository, the real script.

The merge rules live in `scripts/task_order.py` and are tested there. This covers the wiring around
them, which only the script has: that it merges what the ledger allows, leaves held branches behind,
and says what the ledger still needs once a merge lands.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from test_task_order import commit_on, git

_ROOT = Path(__file__).resolve().parent.parent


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
    shutil.copy(_ROOT / "fast-forward.sh", root / "fast-forward.sh")
    (root / "transcripts").mkdir()
    return root


def add_branch(repo: Path, branch: str, path: str) -> None:
    """Puts one commit on `branch`, off main, and leaves the repository back on main."""
    commit_on(repo, branch, path, f"work on {branch}\n")
    git(repo, "checkout", "-q", "main")


def write_ledger(repo: Path, *tasks: dict) -> None:
    """Writes the ledger the way the hub writes it, so the script reads a real shape."""
    body = {"tasks": list(tasks)}
    (repo / "transcripts" / "tasks.json").write_text(json.dumps(body, indent=1) + "\n")


def run(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Runs the script in `repo`, skipping its own test run, with pytest's interpreter."""
    return subprocess.run(
        ["bash", "fast-forward.sh", "--no-test", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "FAST_FORWARD_PYTHON": sys.executable},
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
            "owns": ["src/a.py"],
            "needs": [],
        },
    )
    out = run(repo, "--check-owns")
    assert out.returncode == 0, out.stdout + out.stderr
    assert "agents/stray is not in the ledger" in out.stdout
    assert merged_already(repo, "agents/stray")
    # The stray has no task, so only T1 belongs in the update to post.
    assert 'task_updates=[{"id": "T1", "status": "merged"}]' in out.stdout
