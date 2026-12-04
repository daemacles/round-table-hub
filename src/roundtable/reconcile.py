"""Brings the task ledger up to date with merges made while the hub was stopped.

Tasks are marked merged by agents' posts, so after Jim merges branches and restarts the hub the
ledger still says pushed, and tasks that need them stay blocked until someone notices
(transcript of 2026-12-03, entries 321 and 322). Jim restarts the hub after every merge, so the
hub checks once at startup: a pushed task whose branch git shows on main is recorded as merged.
The hub only reads git, never writes to it.
"""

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


def reconcile_merged(engine: Engine, run: Runner) -> tuple[list[str], list[str]]:
    """Marks pushed tasks merged when git shows their branch is contained in main.

    Args:
        engine: The session whose ledger to update.
        run: Runs one git command and returns its exit code; see `git_runner`.

    Returns:
        The tasks marked merged, and warnings for branches git could not answer about, such
        as a branch that no longer exists. Those tasks are left as they were.

    Side effects:
        Records one hub entry if any task was marked merged.
    """
    on_main: list[str] = []
    warnings: list[str] = []
    for task in engine.tasks():
        if task.status != PUSHED or not task.branch:
            continue
        # Exit 0: on main. Exit 1: not yet. Anything else: git cannot say, so leave it alone.
        code = run(["merge-base", "--is-ancestor", task.branch, MAIN])
        if code == 0:
            on_main.append(task.id)
        elif code != 1:
            warnings.append(
                f"cannot tell whether {task.branch} ({task.id}) is on {MAIN}; leaving it pushed"
            )
    return engine.mark_merged_by_hub(on_main), warnings
