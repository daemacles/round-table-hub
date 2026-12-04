"""Brings the task ledger up to date with merges made while the hub was stopped.

Tasks are marked merged by agents' posts, so after Jim merges branches and restarts the hub the
ledger still says pushed, and tasks that need them stay blocked until someone notices
(transcript of 2026-12-03, entries 321 and 322). Jim restarts the hub after every merge, so the
hub checks once at startup, from two sources (entries 324 and 325):

- the record fast-forward.sh keeps beside the ledger of every task it has landed, which still
  holds after `--prune` deletes the merged branches;
- git, for merges made by hand: a task whose branch is contained in main.

A pushed task either source vouches for is recorded as merged. The hub only reads git and the
record; it changes neither.
"""

import json
import subprocess
from collections.abc import Callable
from pathlib import Path

from roundtable.engine import Engine
from roundtable.tasks import PUSHED

# The branch merges land on.
MAIN = "main"
# Longest one git call may take, in seconds, before the check gives up on that branch.
GIT_TIMEOUT_S = 10

Runner = Callable[[list[str]], int]


def git_runner(repo: Path) -> Runner:
    """Returns a function that runs a git command in a repository and gives its exit code.

    A git that cannot be started, or a call that times out, gives the code 128, the same as
    git's own "cannot answer", so callers treat it as unknown.
    """

    def run(args: list[str]) -> int:
        try:
            done = subprocess.run(
                ["git", "-C", str(repo), *args],
                capture_output=True,
                timeout=GIT_TIMEOUT_S,
                check=False,
            )
        except OSError, subprocess.TimeoutExpired:
            return 128
        return done.returncode

    return run


def read_merge_record(path: Path | None) -> tuple[set[str], list[str]]:
    """Reads the names of the tasks fast-forward.sh has landed.

    The file holds `{"merged": ["T1", ...]}`. A missing file means none.

    Returns:
        The task names, and a warning if the file exists but cannot be read as that shape.
    """
    if path is None or not path.exists():
        return set(), []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        names = data["merged"]
        if not isinstance(names, list):
            raise TypeError("merged is not a list")
        return {str(n) for n in names}, []
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return set(), [f"cannot read the merge record {path}: {exc}; using git alone"]


def reconcile_merged(
    engine: Engine, run: Runner, record: Path | None = None
) -> tuple[list[str], list[str]]:
    """Marks pushed tasks merged when the merge record lists them or git shows them on main.

    Args:
        engine: The session whose ledger to update.
        run: Runs one git command and returns its exit code; see `git_runner`.
        record: fast-forward.sh's record of landed tasks; `None` or a missing file means
            git is the only source.

    Returns:
        The tasks marked merged, and warnings: an unreadable record, or a task neither source
        vouches for whose branch git cannot answer about, such as one that was deleted. Those
        tasks are left as they were.

    Side effects:
        Records one hub entry if any task was marked merged.
    """
    recorded, warnings = read_merge_record(record)
    landed: list[str] = []
    for task in engine.tasks():
        if task.status != PUSHED:
            continue
        if task.id in recorded:
            landed.append(task.id)
            continue
        if not task.branch:
            continue
        # Exit 0: on main. Exit 1: not yet. Anything else: git cannot say, so leave it alone.
        code = run(["merge-base", "--is-ancestor", task.branch, MAIN])
        if code == 0:
            landed.append(task.id)
        elif code != 1:
            warnings.append(
                f"cannot tell whether {task.branch} ({task.id}) is on {MAIN}, and the merge "
                "record does not list it; leaving it pushed"
            )
    return engine.mark_merged_by_hub(landed), warnings
