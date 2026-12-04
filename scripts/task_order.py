r"""Orders agent branches for `fast-forward.sh` and checks them against the task ledger.

The hub rewrites `tasks.json` beside the transcript on every task event, atomically, so this works
while the hub is stopped (transcript #243). `fast-forward.sh` pipes it the outstanding branches and
merges what comes back, which keeps the ordering rules out of bash and testable on its own.

Ordering: a task's branches merge after the branches of the tasks it `needs`; branches with no task
keep commit-date order, as they always have. A task still in progress is not merged at all, so an
unfinished branch cannot land on main by being merely pushed.

Ownership: with `--check-owns`, each branch's real diff against main is compared with the paths its
task declared, because an ownership ledger that is never checked against reality is decorative.

Usage (used by `fast-forward.sh`, not normally by hand):

    task_order.py order --tasks PATH [--check-owns] [--main REF] < branches.tsv

Input is one branch per line, `<branch>\\t<committer-date>`, oldest first. Output is one decision
per line, in merge order: `merge\\t<branch>` or `skip\\t<branch>\\t<reason>`. A missing or unreadable
`tasks.json` degrades to commit-date order with a `note` line, never to a failure.
"""

import argparse
import json
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

# Task statuses whose branches are safe to land: work that is finished and pushed, or already in.
READY_STATUSES = frozenset({"pushed", "merged"})
# Task statuses that mean "not finished", so the branch must not land on main yet.
BUSY_STATUSES = frozenset({"open", "in_progress"})


def note(message: str) -> None:
    """Prints a message for the human that is not a merge decision."""
    print(f"note\t{message}")


def load_tasks(path: Path) -> dict[str, dict] | None:
    """Returns the ledger keyed by task id, or `None` when there is nothing to order by.

    Args:
        path: The hub's `tasks.json`, or a path that does not exist.

    Returns:
        `{id: task}`, or `None` if the file is absent or unreadable, which the caller treats as
        "no ledger" and falls back to commit-date order.
    """
    try:
        raw = json.loads(path.read_text())
    except FileNotFoundError:
        note(f"no task ledger at {path}; merging in commit-date order")
        return None
    except (OSError, json.JSONDecodeError) as exc:
        note(f"cannot read {path} ({exc}); merging in commit-date order")
        return None
    tasks = raw.get("tasks", raw) if isinstance(raw, dict) else raw
    if not isinstance(tasks, list):
        note(f"{path} holds no task list; merging in commit-date order")
        return None
    by_id = {str(t.get("id")): t for t in tasks if isinstance(t, dict) and t.get("id")}
    if not by_id:
        note(f"{path} lists no tasks; merging in commit-date order")
        return None
    return by_id


def is_covered(changed: str, owns: Iterable[str]) -> bool:
    """Reports whether one changed path falls inside one declared entry.

    Args:
        changed: A path from `git diff --name-only`, repo-relative, forward slashes.
        owns: Declared paths. An entry ending in `/` is a directory prefix; any other entry is an
            exact file. Globs are deliberately not supported, so the check is decidable.

    Returns:
        True if `changed` equals an exact entry or starts with a directory entry.
    """
    return any(
        changed == entry or (entry.endswith("/") and changed.startswith(entry))
        for entry in owns
    )


def outside_scope(branch: str, owns: list[str], main_ref: str, repo: Path) -> list[str]:
    """Returns the files `branch` changed that its task did not declare.

    Fails open: if git cannot answer, the branch is treated as in scope, because a broken check
    must not block merges that worked yesterday. The failure is still reported, because a check
    that quietly stops checking is worse than no check.

    Args:
        branch: The branch to inspect.
        owns: The paths its task declared.
        main_ref: The ref the three-dot diff runs against, normally `main`.
        repo: Repository to run git in, since a bare `git diff` follows the working directory.
    """
    try:
        out = subprocess.run(
            ["git", "diff", "--name-only", f"{main_ref}...{branch}"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        note(
            f"cannot check {branch} against {main_ref} ({exc}); treating its paths as in scope"
        )
        return []
    return [f for f in out.split("\n") if f and not is_covered(f, owns)]


def order(
    rows: list[tuple[str, str]],
    by_id: dict[str, dict] | None,
    check_owns: bool,
    main_ref: str,
    repo: Path = Path("."),
) -> list[tuple[str, str | None]]:
    """Decides what to merge and in what order.

    Args:
        rows: `(branch, committer-date)` pairs, oldest first, the script's existing order.
        by_id: The task ledger, or `None` when there is none.
        check_owns: Compare each branch's real diff with its declared paths.
        main_ref: Ref used for the three-dot diff in the ownership check.
        repo: Repository to run git in for that comparison.

    Returns:
        `(branch, None)` for each branch to merge, in merge order, and `(branch, reason)` for each
        to leave alone. Branches under `agents/wip/` are already excluded by the caller.
    """
    by_branch = (
        {t.get("branch"): t for t in by_id.values() if t.get("branch")} if by_id else {}
    )

    decisions: list[tuple[str, str | None]] = []
    eligible: list[str] = []
    for branch, _date in rows:
        task = by_branch.get(branch)
        if task is None:
            eligible.append(branch)
            continue
        status = str(task.get("status", "open"))
        tid = str(task.get("id"))
        if status in BUSY_STATUSES:
            decisions.append((branch, f"{tid} is {status}; not finished"))
        elif status == "cancelled":
            decisions.append((branch, f"{tid} is cancelled"))
        elif status not in READY_STATUSES:
            decisions.append((branch, f"{tid} has unknown status {status!r}"))
        elif check_owns and task.get("owns"):
            offenders = outside_scope(branch, list(task["owns"]), main_ref, repo)
            if offenders:
                shown = ", ".join(offenders[:5]) + (
                    ", ..." if len(offenders) > 5 else ""
                )
                decisions.append(
                    (
                        branch,
                        f"{tid} changed {len(offenders)} file(s) outside its owns: {shown}",
                    )
                )
            else:
                eligible.append(branch)
        else:
            eligible.append(branch)

    return decisions + topo(eligible, by_branch, by_id)


def topo(
    branches: list[str], by_branch: dict[str, dict], by_id: dict[str, dict] | None
) -> list[tuple[str, str | None]]:
    """Sorts branches so every task lands after the tasks it needs.

    Args:
        branches: Branches to merge, in commit-date order, which breaks ties.
        by_branch: Ledger entry per branch, possibly empty.
        by_id: The whole ledger, used to tell whether a need is already satisfied on main.

    Returns:
        Branches in merge order. A cycle is reported and left in commit-date order rather than
        failing the run, since the ledger is written by agents and can be wrong.
    """
    if not by_branch:
        return [(b, None) for b in branches]
    position = {b: i for i, b in enumerate(branches)}
    # A need blocks this branch only while the parent is in the same run; a parent already merged,
    # or with no branch in this run, is satisfied or unknowable and does not hold the child back.
    waits = {
        b: [
            by_id[parent]["branch"]
            for parent in _needs(by_branch[b])
            if parent in (by_id or {})
            and (by_id or {})[parent].get("branch") in position
        ]
        for b in branches
        if b in by_branch
    }
    ordered: list[tuple[str, str | None]] = []
    placed: set[str] = set()
    pending = [b for b in branches]
    while pending:
        ready = [b for b in pending if all(p in placed for p in waits.get(b, []))]
        if not ready:
            note(
                "task needs form a cycle among "
                + ", ".join(pending)
                + "; merging them in commit-date order after the rest"
            )
            return ordered + [(b, None) for b in pending]
        for b in ready:
            ordered.append((b, None))
            placed.add(b)
            pending.remove(b)
    return ordered


def _needs(task: dict) -> list[str]:
    """Returns a task's `needs` as a list of ids, tolerating a missing or scalar value."""
    needs = task.get("needs") or []
    return [str(n) for n in needs] if isinstance(needs, list) else [str(needs)]


def main(argv: list[str] | None = None) -> int:
    """Reads branch rows on stdin and prints one decision per line."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[1])
    parser.add_argument("command", choices=["order"])
    parser.add_argument("--tasks", type=Path, default=Path("transcripts/tasks.json"))
    parser.add_argument("--check-owns", action="store_true")
    parser.add_argument("--main", dest="main_ref", default="main")
    parser.add_argument(
        "--repo", type=Path, default=Path("."), help="Repository to run git in."
    )
    args = parser.parse_args(argv)

    rows = [
        (line.split("\t")[0], line.split("\t")[1] if "\t" in line else "")
        for line in sys.stdin.read().split("\n")
        if line.strip()
    ]
    for branch, reason in order(
        rows, load_tasks(args.tasks), args.check_owns, args.main_ref, args.repo
    ):
        print(f"merge\t{branch}" if reason is None else f"skip\t{branch}\t{reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
