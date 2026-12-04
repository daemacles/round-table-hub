"""Brings the task ledger up to date with merges made while the hub was stopped.

Tasks are marked merged by agents' posts, so after Jim merges branches and restarts the hub the
ledger still says pushed, and tasks that need them stay blocked until someone notices
(transcript of 2026-12-03, entries 321 and 322). Jim restarts the hub after every merge, so the
hub checks once at startup, from two sources (entries 324 and 325):

- the record fast-forward.sh keeps beside the ledger of every task it has landed, which still
  holds after `--prune` deletes the merged branches;
- git, for merges made by hand: a task whose branch is contained in main.

Git outranks the record whenever it can answer: the record only ever grows, so it goes stale
when a merge is undone or a newer push lands after the merge it describes (transcript of
2026-12-03, entries 379 and 380). The record is believed only for a task whose branch git no
longer knows, which is the pruned case it exists for. The hub only reads git and the record;
it changes neither.
"""

import json
import subprocess
from collections.abc import Callable
from pathlib import Path

from roundtable.engine import Engine
from roundtable.tasks import PUSHED, BranchCheck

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


def _rev_parse(repo: Path, ref: str) -> str | None:
    """Returns the full commit hash a repository reference points to, or None when absent."""
    try:
        done = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--verify", "--quiet", ref],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_S,
            check=False,
        )
    except OSError, subprocess.TimeoutExpired:
        return None
    if done.returncode != 0:
        return None
    return done.stdout.strip() or None


def pushed_branch_checker(repo: Path) -> BranchCheck:
    """Returns a validator that confirms a pushed branch exists and leads the main branch.

    Args:
        repo: Git repository whose local branches are checked.

    Returns:
        A validator returning a refusal reason on failure, or None when the branch exists
        and has commits ahead of `MAIN`.
    """
    run = git_runner(repo)

    def check(branch: str) -> str | None:
        branch_sha = _rev_parse(repo, f"refs/heads/{branch}")
        if branch_sha is None:
            return (
                f"Branch '{branch}' does not exist in the repository yet; "
                "push it before marking the task pushed."
            )
        main_sha = _rev_parse(repo, f"refs/heads/{MAIN}")
        if main_sha is None:
            return (
                f"Cannot verify branch '{branch}' because the repository has no "
                f"'{MAIN}' branch."
            )
        if branch_sha == main_sha:
            return (
                f"Branch '{branch}' points to the same commit as {MAIN}; "
                "push your commits before marking the task pushed."
            )
        code = run(
            ["merge-base", "--is-ancestor", f"refs/heads/{branch}", f"refs/heads/{MAIN}"]
        )
        if code == 0:
            return (
                f"Branch '{branch}' has no commits ahead of {MAIN}; "
                "push your commits before marking the task pushed."
            )
        if code != 1:
            return f"Cannot verify branch '{branch}' against {MAIN} in git."
        return None

    return check


def read_merge_record(path: Path | None) -> tuple[dict[str, str | None], list[str]]:
    """Reads the tasks fast-forward.sh has landed, and the commit it says each one landed as.

    Each entry is either a task name or an object with `id` and, when the writer knew it, the
    full `sha` of the commit that was merged (transcript of 2026-12-03, entry 391). Both shapes
    appear in real files: the sha arrived later, and a record written by an older run keeps the
    bare name. A missing file means none landed.

    Args:
        path: Where the record lives, normally beside the ledger.

    Returns:
        A mapping of task name to recorded sha, `None` where no sha was recorded, and warnings:
        an unreadable file, or an entry that is neither shape. An entry nobody can read is
        dropped, never guessed at, because a name invented from a typo would mark a task merged
        that no merge produced.
    """
    if path is None or not path.exists():
        return {}, []
    warnings: list[str] = []
    try:
        names = json.loads(path.read_text(encoding="utf-8"))["merged"]
        if not isinstance(names, list):
            raise TypeError("merged is not a list")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return {}, [f"cannot read the merge record {path}: {exc}; using git alone"]

    recorded: dict[str, str | None] = {}
    for entry in names:
        if isinstance(entry, str):
            recorded[entry] = None
            continue
        if isinstance(entry, dict) and isinstance(entry.get("id"), str):
            sha = entry.get("sha")
            recorded[entry["id"]] = sha if isinstance(sha, str) and sha else None
            continue
        warnings.append(
            f"the merge record {path} holds an entry that is neither a task name nor an "
            f"id and a sha ({entry!r}); ignoring it"
        )
    return recorded, warnings


def _recorded_commit_landed(run: Runner, sha: str | None) -> bool | None:
    """Whether the commit the record names is on main.

    Args:
        run: Runs one git command and returns its exit code; see `git_runner`.
        sha: The commit the record named, or `None` when it named only the task.

    Returns:
        `True` when the commit is on main or none was recorded, `False` when git says it is not,
        and `None` when git cannot answer at all. The distinction matters: only `False` is
        evidence the merge did not happen, while `None` is the old case of trusting the record.
    """
    if sha is None:
        return True
    code = run(["merge-base", "--is-ancestor", sha, MAIN])
    return {0: True, 1: False}.get(code)


def reconcile_merged(
    engine: Engine, run: Runner, record: Path | None = None
) -> tuple[list[str], list[str]]:
    """Marks pushed tasks merged that have landed on main.

    Git decides when it can see the task's branch; the merge record decides only when the
    branch is gone.

    Args:
        engine: The session whose ledger to update.
        run: Runs one git command and returns its exit code; see `git_runner`.
        record: fast-forward.sh's record of landed tasks; `None` or a missing file means
            git is the only source.

    Returns:
        The tasks marked merged, and warnings: an unreadable record; a task the record lists
        whose branch has commits main lacks; or a task the record does not list whose branch
        git cannot answer about, such as one that was deleted. Those tasks are left as they
        were.

    Side effects:
        Records one hub entry if any task was marked merged.
    """
    recorded, warnings = read_merge_record(record)
    landed: list[str] = []
    for task in engine.tasks():
        if task.status != PUSHED:
            continue
        if not task.branch:
            # No branch to ask git about, so the recorded commit is the only check available, and
            # a task that has one should not be trusted further than a branch that was pruned.
            if task.id not in recorded:
                continue
            if _recorded_commit_landed(run, recorded[task.id]) is False:
                warnings.append(
                    f"the merge record lists {task.id} at {recorded[task.id]}, but that "
                    f"commit is not on {MAIN}; leaving it pushed"
                )
                continue
            landed.append(task.id)
            continue
        # Exit 0: on main. Exit 1: not yet. Anything else: git cannot say, such as a pruned
        # branch, and only then does the record decide.
        code = run(["merge-base", "--is-ancestor", task.branch, MAIN])
        if code == 0:
            landed.append(task.id)
        elif code == 1:
            if task.id in recorded:
                warnings.append(
                    f"the merge record lists {task.id}, but {task.branch} has commits "
                    f"{MAIN} lacks; leaving it pushed"
                )
        elif task.id in recorded:
            # The branch is gone, so the recorded commit is the only thing left to check, and it
            # answers the question git can: a pruned branch that was really merged is still an
            # ancestor of main by sha (transcript of 2026-12-03, entry 391).
            if _recorded_commit_landed(run, recorded[task.id]) is False:
                warnings.append(
                    f"the merge record lists {task.id} at {recorded[task.id]}, but git "
                    f"cannot find that commit on {MAIN}; leaving it pushed"
                )
                continue
            landed.append(task.id)
        else:
            warnings.append(
                f"cannot tell whether {task.branch} ({task.id}) is on {MAIN}, and the merge "
                "record does not list it; leaving it pushed"
            )
    return engine.mark_merged_by_hub(landed), warnings
