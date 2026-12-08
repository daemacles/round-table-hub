r"""Orders agent branches for `land.sh` and checks them against the task ledger.

The hub rewrites `tasks.json` beside the transcript on every task event, atomically, so this works
while the hub is stopped (transcript #243). `land.sh` pipes it the outstanding branches and
merges what comes back, which keeps the ordering rules out of bash and testable on its own.

Ordering: a task's branches merge after the branches of the tasks it `needs`; branches with no task
keep commit-date order, as they always have. A task still in progress is not merged at all, so an
unfinished branch cannot land on main by being merely pushed.

Ownership: with `--check-owns`, each branch's real diff against main is compared with the paths its
task declared, because an ownership ledger that is never checked against reality is decorative.

Usage (used by `land.sh`, not normally by hand):

    task_order.py order --tasks PATH [--check-owns] [--main REF] < branches.tsv

    task_order.py merged-note --tasks PATH < merged-branches.txt

    task_order.py record --tasks PATH [--record PATH] < merged-branches.txt

Input is one branch per line, `<branch>\\t<committer-date>`, oldest first. Output is one decision
per line, in merge order: `merge\\t<branch>` or `skip\\t<branch>\\t<reason>`. A missing or unreadable
`tasks.json` degrades to commit-date order with a `note` line, never to a failure.

`merged-note` takes the branches that just landed and prints the `task_updates=[...]` an agent
should post so the ledger stops calling them unmerged; nothing at all when there is nothing to say.

`record` writes the same ids to `merged.json` beside the ledger, which the hub reads when it starts.
That file is the only proof a merge happened once `--prune` has deleted the branches, so it only
grows and is written by rename.
"""

import argparse
import contextlib
import json
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

# The task statuses the hub writes, spelled as `roundtable.tasks` spells them. An unrecognized
# status holds the branch rather than merging it, so a rename on the far side shows up as a held
# branch instead of work landing early.
APPROVE_VERDICT = "approve"
READY_STATUSES = frozenset({"pushed"})
# Work not finished: the branch must not land on main.
BUSY_STATUSES = frozenset({"open", "claimed"})
# Work withdrawn. A cancelled task no longer claims the branch, so it neither lands it nor holds up
# a task on the same branch that is still landing; a branch whose every task is cancelled is
# abandoned work and stays out.
CANCELLED_STATUSES = frozenset({"cancelled"})
# Already on main. A task marked merged does not merge again, but the check is made against the
# branch rather than the status alone: see `_branch_hold`.
MERGED_STATUSES = frozenset({"merged"})
# Statuses the hub accepts a `merged` update for. `ACTIVE` in `roundtable/tasks.py` is claimed and
# pushed: an open task was never claimed, and merged and cancelled are final, so naming one of
# those would come back from the hub as a refusal.
MARKABLE_STATUSES = frozenset({"claimed", "pushed"})


def normalize(path: str) -> str:
    """Returns a path in the form the ledger declares: no leading `./`, no doubled separators.

    The engine normalizes the same way when it checks a claim, and a check that disagrees with the
    engine about what a path means would hold or free branches at the wrong times.

    Args:
        path: A declared path or a path from `git diff --name-only`.
    """
    cleaned = path.strip().removeprefix("./")
    while "//" in cleaned:
        cleaned = cleaned.replace("//", "/")
    return cleaned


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
    target = normalize(changed)
    return any(
        target == entry or (entry.endswith("/") and target.startswith(entry))
        for entry in (normalize(o) for o in owns)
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


def _group_by_branch(by_id: dict[str, dict]) -> dict[str, list[dict]]:
    """Groups ledger tasks by the branch they were pushed to, keeping every task on a shared branch.

    The engine does not require branch names to be unique, so one branch can carry two tasks. Judging
    such a branch by one of them would be wrong twice over: the other task's paths would read as
    strays, and its unfinished status would be invisible.

    Args:
        by_id: The whole ledger, keyed by task id.

    Returns:
        Branch to its tasks, in ledger order. Tasks with no branch yet are left out.
    """
    grouped: dict[str, list[dict]] = {}
    for task in by_id.values():
        branch = task.get("branch")
        if branch:
            grouped.setdefault(str(branch), []).append(task)
    return grouped


# A planted-defect drill (`docs/protocols/planted-defects.md`) carries a deliberate
# fault, so it never lands - whatever verdicts it collected, and whether or not a
# task names it yet: Jim plants the branch before the carrier opens the task.
DRILL_HOLD = "drill branches carry planted faults and never land"

# Verified slip rows land with no ledger task: the seats verify each row at the table before it is
# appended, which stands in for the review a task would carry (Jim, entries #6331, #6338 and #6456).
# Only a pure append to the slips log qualifies, so the exemption cannot carry any other change.
SLIPS_PREFIX = "agents/slips-"
SLIPS_LOG = "docs/notes/context-slips.md"


def slips_hold(branch: str, main_ref: str, repo: Path) -> str | None:
    """Says why a slip-rows branch may not land without a task, or nothing when it may.

    Fails closed, unlike the ownership check: this rule waives review, so a branch it cannot read
    is held rather than let through.

    Args:
        branch: A branch whose name starts with the slip-rows prefix.
        main_ref: The ref the three-dot diff runs against, normally `main`.
        repo: Repository to run git in.

    Returns:
        A reason to hold the branch, or `None` when its whole diff adds lines to the slips log.
    """
    try:
        out = subprocess.run(
            ["git", "diff", "--numstat", f"{main_ref}...{branch}"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        return f"cannot read the diff of a slip-rows branch ({exc}), so it is held"
    rows = [line.split("\t") for line in out.splitlines() if line]
    others = sorted(path for _added, _deleted, path in rows if path != SLIPS_LOG)
    if others:
        return (
            f"a slip-rows branch may change only {SLIPS_LOG}, but it also changes "
            f"{', '.join(others)}; declare a task for that work"
        )
    if not rows:
        return f"a slip-rows branch with no change to {SLIPS_LOG} has nothing to land"
    _added, deleted, _path = rows[0]
    if deleted != "0":
        return f"a slip-rows branch may only append to {SLIPS_LOG}, but it removes {deleted} line(s)"
    return None


def _branch_hold(
    tasks: list[dict], branch: str, main_ref: str, repo: Path
) -> str | None:
    """Returns why this branch must not land, or `None` when it may.

    A branch is judged by the tasks still on it, not by everything that ever was: a task cancelled
    mid-flight is common — reopening it under a new id on the same branch is how a scope change gets
    made when `owns` cannot grow after a claim — and the abandoned task must not freeze the work
    that replaced it. A branch whose every task is cancelled is different: nothing wants that branch,
    so it stays out.

    A task already marked `merged` is not a hold on its own either. The ledger lags the repository,
    so a reviewed fix can arrive on a branch the table has already called merged; holding that
    forever would strand the commit, so containment is asked of git, which knows. When git cannot
    answer, the branch is held: an unanswerable question is not permission to land.

    Args:
        tasks: Every ledger entry that names this branch.
        branch: The branch being judged.
        main_ref: Ref used to ask whether main already has the branch.
        repo: Repository to run git in.

    Returns:
        A reason to leave the branch alone, or `None` to merge it.
    """
    live = [
        task
        for task in tasks
        if str(task.get("status", "open")) not in CANCELLED_STATUSES
    ]
    if not live:
        return f"{_ids(tasks)} is cancelled; nothing on this branch is landing"
    holds = [hold for hold in (_status_hold(task) for task in live) if hold]
    if holds:
        return "; ".join(holds)
    if all(str(task.get("status")) in MERGED_STATUSES for task in live):
        if is_on_main(branch, main_ref, repo) is not False:
            return f"{_ids(live)} is already merged"
        note(
            f"{_ids(live)} is marked merged but {branch} has commits main lacks; "
            "landing them"
        )
    return None


def _status_hold(task: dict) -> str | None:
    """Returns why this task, on its own, blocks its branch from landing, or `None` when it does not.

    Args:
        task: One ledger entry.
    """
    status = str(task.get("status", "open"))
    tid = str(task.get("id"))
    if status in READY_STATUSES or status in MERGED_STATUSES:
        return None
    if status in BUSY_STATUSES:
        return f"{tid} is {status}; not landing it"
    return f"{tid} has unknown status {status!r}"


def _scope_hold(branch: str, tasks: list[dict], main_ref: str, repo: Path) -> str | None:
    """Returns why this branch reaches outside its declared paths, or `None` when it does not.

    Args:
        branch: The branch being judged.
        tasks: Every ledger entry that names this branch.
        main_ref: Ref used for the three-dot diff.
        repo: Repository to run git in.
    """
    # A cancelled task has given up its claim on the branch, so it cannot license files on
    # it either: the scope that is checked is the scope of the work actually landing.
    live = [
        task
        for task in tasks
        if str(task.get("status", "open")) not in CANCELLED_STATUSES
    ]
    owns = [path for task in live for path in task.get("owns") or []]
    ids = " and ".join(str(task.get("id")) for task in live)
    offenders = outside_scope(branch, owns, main_ref, repo) if owns else []
    if not offenders:
        return None
    shown = ", ".join(offenders[:5]) + (", ..." if len(offenders) > 5 else "")
    return f"{ids} changed {len(offenders)} file(s) outside their owns: {shown}"


def _review_hold(branch: str, tasks: list[dict], repo: Path) -> str | None:
    """Returns why this branch has no approval at the commit it points at, or `None` when it has one.

    Only a task that claims to be ready is asked: an open or claimed branch is already held by its
    status, and a second reason would bury it. The approval must name the commit being merged, so a
    push after the review holds the branch until it is reviewed again.

    Args:
        branch: The branch being judged.
        tasks: Every ledger entry that names this branch.
        repo: Repository to resolve commit names in.
    """
    ready = [
        task for task in tasks if str(task.get("status", "open")) in READY_STATUSES
    ]
    if not ready:
        return None
    tip = tip_sha(branch, repo)
    if tip is None:
        return (
            f"{_ids(ready)} is pushed but {branch} names no commit to check an approval "
            "against"
        )
    approvers: list[str] = []
    for task in ready:
        latest = _latest_verdicts(task, tip, repo)
        for reviewer, verdict in latest.items():
            if verdict != APPROVE_VERDICT:
                return (
                    f"{task.get('id')} has a changes review from {reviewer} at {tip[:7]}, the "
                    "tip being merged; that seat approves it or the branch moves past it"
                )
            approvers.append(reviewer)
    if approvers:
        return None
    shown = ", ".join(
        sorted(
            {
                str(review.get("tip"))
                for task in ready
                for review in task.get("reviews") or []
                if str(review.get("verdict")) == APPROVE_VERDICT and review.get("tip")
            }
        )
    )
    of = f" (approvals recorded at: {shown})" if shown else ""
    return (
        f"{_ids(ready)} has no approve review at {tip[:7]}, the tip being merged{of}; "
        "post the approval, then land"
    )


def _latest_verdicts(task: dict, tip: str, repo: Path) -> dict[str, str]:
    """Returns each reviewer's last verdict on `tip`, for one task, in ledger order.

    Only reviews that name this commit count: an objection to a commit the branch no longer
    carries says nothing about what is being merged. The last one per reviewer is what stands, so
    a seat can withdraw its own objection by approving the same commit again.

    Args:
        task: The ledger entry whose reviews are read.
        tip: Full commit sha the branch points at.
        repo: Repository to resolve commit names in.
    """
    latest: dict[str, str] = {}
    for review in task.get("reviews") or []:
        if not _same_commit(str(review.get("tip", "")), tip, repo):
            continue
        latest[str(review.get("by") or "unknown")] = str(review.get("verdict"))
    return latest


def _same_commit(candidate: str, tip: str, repo: Path) -> bool:
    """Returns whether a commit name written by a seat resolves to the same commit as `tip`.

    Seats record short shas, so an exact string match would refuse the approvals that are correct.
    A name that does not resolve in this repository matches nothing.
    """
    if not candidate:
        return False
    if candidate == tip or tip.startswith(candidate):
        return True
    resolved = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", f"{candidate}^{{commit}}"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    return resolved.returncode == 0 and resolved.stdout.strip() == tip


def _ids(tasks: list[dict]) -> str:
    """Returns the task ids as a phrase, so a reason names every task it covers."""
    return " and ".join(str(task.get("id")) for task in tasks)


def _needs_all(tasks: list[dict]) -> list[str]:
    """Returns every task id that any of these tasks needs."""
    return [need for task in tasks for need in _needs(task)]


def order(
    rows: list[tuple[str, str]],
    by_id: dict[str, dict] | None,
    check_owns: bool,
    main_ref: str,
    repo: Path = Path("."),
    check_reviews: bool = False,
) -> list[tuple[str, str | None]]:
    """Decides what to merge and in what order.

    Args:
        rows: `(branch, committer-date)` pairs, oldest first, the script's existing order.
        by_id: The task ledger, or `None` when there is none.
        check_owns: Compare each branch's real diff with its declared paths.
        main_ref: Ref used for the three-dot diff in the ownership check.
        repo: Repository to run git in for that comparison.
        check_reviews: Require a task that claims to be ready to carry an approval recorded at
            the commit its branch points at, with no reviewer's last word on that commit being a
            request for changes, and require a branch to be named by some task at all. This is the
            check that makes the review rule real instead of a habit (docs/notes/meta-log.md,
            entries 1002 and 1011).

    Returns:
        `(branch, None)` for each branch to merge, in merge order, and `(branch, reason)` for each
        to leave alone. Branches under `agents/wip/` are already excluded by the caller.
    """
    by_branch = _group_by_branch(by_id) if by_id else {}

    decisions: list[tuple[str, str | None]] = []
    eligible: list[str] = []
    for branch, _date in rows:
        if branch.startswith("agents/drill-"):
            decisions.append((branch, DRILL_HOLD))
            continue
        if branch.startswith(SLIPS_PREFIX):
            slips = slips_hold(branch, main_ref, repo)
            if slips:
                decisions.append((branch, slips))
            else:
                eligible.append(branch)
            continue
        tasks = by_branch.get(branch)
        if not tasks:
            # A review attaches to a task, so a branch no task names cannot carry an approval and
            # would reach main on its commit date alone: hold it while the check is on (row 39).
            # With no ledger at all nothing is tracked, and the missing-ledger note covers that.
            if check_reviews and by_id:
                decisions.append(
                    (
                        branch,
                        (
                            "no task in the ledger names this branch, so nothing has reviewed it; "
                            "declare a task, or pass --allow-unreviewed"
                        ),
                    )
                )
                continue
            if by_id:
                note(f"{branch} is not in the ledger; merging it on its date alone")
            eligible.append(branch)
            continue
        hold = _branch_hold(tasks, branch, main_ref, repo)
        if hold:
            decisions.append((branch, hold))
            continue
        scope = _scope_hold(branch, tasks, main_ref, repo) if check_owns else None
        if scope:
            decisions.append((branch, scope))
            continue
        review = _review_hold(branch, tasks, repo) if check_reviews else None
        if review:
            decisions.append((branch, review))
            continue
        eligible.append(branch)

    # A task that needs another task which is not landing must wait too: the point of the ledger is
    # that a child does not reach main before the work it builds on. Holding one can make its own
    # dependents unsatisfiable, so this repeats until the set of landing branches stops shrinking.
    while True:
        landing = set(eligible)
        held_by_need = _unsatisfied(eligible, by_branch, by_id, landing, main_ref, repo)
        if not held_by_need:
            break
        for branch, reason in held_by_need:
            eligible.remove(branch)
            decisions.append((branch, reason))

    return decisions + topo(eligible, by_branch, by_id)


def is_on_main(branch: str, main_ref: str, repo: Path) -> bool | None:
    """Returns whether `branch` is already contained in `main_ref`, or `None` if git cannot say.

    The ledger is written by an agent after the fact, so it can lag the repository: the work is on
    main and the task still says `pushed`. Git is the ground truth for what landed, and a child held
    behind a parent that is already there would wait for nothing.

    Args:
        branch: The parent task's branch.
        main_ref: The ref to test containment in, normally `main`.
        repo: Repository to run git in.

    Returns:
        `True` when main already contains the branch, `False` when it does not, and `None` when git
        could not answer at all, such as a branch that no longer exists.
    """
    try:
        subprocess.run(
            ["git", "merge-base", "--is-ancestor", branch, main_ref],
            cwd=repo,
            capture_output=True,
            text=True,
            check=True,
        )
    except subprocess.CalledProcessError as exc:
        # git uses exit 1 for "not an ancestor" and 128 for "no such ref", which are different facts.
        return False if exc.returncode == 1 else None
    except OSError:
        return None
    return True


def _unsatisfied(
    eligible: list[str],
    by_branch: dict[str, list[dict]],
    by_id: dict[str, dict] | None,
    landing: set[str],
    main_ref: str,
    repo: Path,
) -> list[tuple[str, str]]:
    """Returns the branches whose `needs` cannot be met by this run, each with its reason.

    A need counts as met when it is not in the ledger at all (a typo must not freeze everything
    behind it), when that task is already merged, when its branch is landing in this run and `topo`
    will put it first, or when git says its branch is already on main. Anything else — claimed,
    cancelled, or a ref that is gone — holds the child, because landing work on top of a dependency
    that is not there is the exact failure the ledger exists to prevent.

    Args:
        eligible: Branches currently slated to merge.
        by_branch: Ledger entry per branch, possibly empty.
        by_id: The whole ledger, keyed by task id.
        landing: The branches in `eligible` as a set, for the membership test.
        main_ref: Ref used to ask git whether a parent already landed.
        repo: Repository to run git in.

    Returns:
        `(branch, reason)` pairs for the branches that must wait.
    """
    held: list[tuple[str, str]] = []
    already_landed: set[str] = set()
    for branch in eligible:
        tasks = by_branch.get(branch)
        if not tasks:
            continue
        waiting_on = []
        for parent in _needs_all(tasks):
            if parent not in (by_id or {}):
                continue
            entry = by_id[parent]
            if str(entry.get("status", "open")) in MERGED_STATUSES:
                continue
            parent_branch = entry.get("branch")
            if parent_branch in landing:
                continue
            if parent_branch and is_on_main(parent_branch, main_ref, repo) is True:
                if parent not in already_landed:
                    already_landed.add(parent)
                    note(f"{parent} is already on main, so nothing waits for it")
                continue
            status = str(entry.get("status", "open"))
            waiting_on.append(f"{parent} ({status})")
        if waiting_on:
            held.append(
                (
                    branch,
                    f"{_ids(tasks)} needs {', '.join(waiting_on)}, not landing this run",
                )
            )
    return held


def topo(
    branches: list[str],
    by_branch: dict[str, list[dict]],
    by_id: dict[str, dict] | None,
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
            for parent in _needs_all(by_branch[b])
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


def landed_ids(branches: list[str], by_id: dict[str, dict] | None) -> list[str]:
    """Returns the task ids for the branches that landed, in merge order, without repeats.

    Args:
        branches: Branch names merged this run, in merge order.
        by_id: The task ledger, or `None` when there is none.

    Returns:
        Ids of tasks on those branches that may still be marked merged: `merged` and `cancelled`
        are final, and a branch the ledger does not know has no task to name. Empty with no ledger.
    """
    if not by_id:
        return []
    by_branch = _group_by_branch(by_id)
    ids: list[str] = []
    for branch in branches:
        for task in by_branch.get(branch, []):
            task_id = str(task.get("id"))
            if task.get("status") in MARKABLE_STATUSES and task_id not in ids:
                ids.append(task_id)
    return ids


def merged_note(branches: list[str], by_id: dict[str, dict] | None) -> str:
    """Returns the update an agent should post so the ledger catches up with main, or `""`.

    The hub never runs git, so a task still reads `pushed` after its branch is on main, and a task
    waiting on it stays blocked in the ledger until someone says otherwise. `land.sh` is the
    only thing in the picture that knows the merge happened, so it prints what to post and the human
    hands it to whoever holds the token (transcript of 2026-12-03, entry 321).

    Args:
        branches: Branch names merged this run, in merge order.
        by_id: The task ledger, or `None` when there is none.

    Returns:
        A `task_updates=[...]` line naming each landed task still short of `merged`, or empty when
        there is nothing to say.
    """
    ids = landed_ids(branches, by_id)
    if not ids:
        return ""
    entries = ", ".join(json.dumps({"id": i, "status": "merged"}) for i in ids)
    return f"task_updates=[{entries}]"


def record_path(tasks_path: Path) -> Path:
    """Returns the merge record that belongs with a task ledger: beside it, named `merged.json`.

    Args:
        tasks_path: Where the hub's `tasks.json` was read from.
    """
    return tasks_path.parent / "merged.json"


def read_record_entries(path: Path) -> tuple[list[dict], str | None]:
    """Reads a merge record as objects, accepting the older bare names as it goes.

    `roundtable/reconcile.py` reads the same file and explains why both shapes have to work: a
    record written before the commit was recorded holds bare task names, and it must keep working
    after a run that writes the new shape (transcript of 2026-12-03, entry 391).

    Args:
        path: Where the record lives.

    Returns:
        The entries as `{"id", "sha"}` mappings, sha `None` when absent, and a message when the
        file exists but cannot be read at all. An entry that is neither shape is dropped here too,
        so a file with one bad line still keeps everything readable in it.
    """
    try:
        names = json.loads(path.read_text(encoding="utf-8"))["merged"]
        if not isinstance(names, list):
            raise TypeError("merged is not a list")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return [], f"the merge record {path} could not be read ({exc})"
    entries: list[dict] = []
    for entry in names:
        if isinstance(entry, str):
            entries.append({"id": entry, "sha": None})
        elif isinstance(entry, dict) and isinstance(entry.get("id"), str):
            sha = entry.get("sha")
            entries.append(
                {
                    "id": entry["id"],
                    "sha": sha if isinstance(sha, str) and sha else None,
                }
            )
    return entries, None


def write_merge_record(path: Path, landed: list[tuple[str, str | None]]) -> str | None:
    """Adds this run's landings to the record, each with the commit that was merged.

    The hub reads this at startup (`roundtable/reconcile.py`) to catch the ledger up after a merge.
    The record has to outlive the branch, because `--prune` deletes exactly the ref a startup git
    check would look for (transcript of 2026-12-03, entry 325), and the commit is what makes a
    pruned branch checkable: an id alone asks the hub to trust the file, a sha lets it ask git
    (transcript of 2026-12-03, entry 391). It only ever grows: the hub applies it to `pushed`
    tasks alone, so a stale id marks nothing, and ids are never handed out twice.

    Written through a temporary file and a rename, so a run interrupted halfway leaves the previous
    record rather than a truncated one.

    Args:
        path: Where the record lives, normally beside the ledger.
        landed: `(task id, sha of the commit merged)` for each task landed this run, sha `None`
            when the commit could not be named.

    Returns:
        A message for the human when the record that was there could not be read and is being
        replaced, or `None`.
    """
    warning: str | None = None
    keep: list[dict] = []
    if path.exists():
        keep, problem = read_record_entries(path)
        if problem:
            warning = f"{problem}; replacing it with this run's merges"
    by_id = {entry["id"]: entry for entry in keep}
    order = [entry["id"] for entry in keep]
    for task_id, sha in landed:
        known = by_id.get(task_id)
        if known is None:
            by_id[task_id] = {"id": task_id, "sha": sha}
            order.append(task_id)
        elif sha and not known["sha"]:
            # An older run recorded the id without a commit; this one can name it. Nothing else
            # about a recorded landing is rewritten, since the first run is the one that saw it.
            known["sha"] = sha
    whole: list[object] = [
        by_id[i]["id"] if by_id[i]["sha"] is None else by_id[i] for i in order
    ]
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps({"merged": whole}, indent=1) + "\n", encoding="utf-8")
    temp.replace(path)
    return warning


def tip_sha(branch: str, repo: Path) -> str | None:
    """Returns the commit a branch names, or `None` when git cannot say.

    Args:
        branch: Branch just merged; the commit it points at is what landed.
        repo: Repository to ask.
    """
    try:
        done = subprocess.run(
            ["git", "rev-parse", "--verify", f"{branch}^{{commit}}"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None
    out = done.stdout.strip()
    return out if done.returncode == 0 and out else None


def main(argv: list[str] | None = None) -> int:
    """Reads branch rows on stdin and prints either merge decisions or the post-merge update."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[1])
    parser.add_argument("command", choices=["order", "merged-note", "record"])
    parser.add_argument("--tasks", type=Path, default=Path("transcripts/tasks.json"))
    parser.add_argument(
        "--record",
        type=Path,
        default=None,
        help="Where to keep the record of landed tasks; defaults to merged.json beside --tasks.",
    )
    parser.add_argument("--check-owns", action="store_true")
    parser.add_argument(
        "--check-reviews",
        action="store_true",
        help="hold back a pushed task with no approve review at its branch tip",
    )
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
    if args.command == "merged-note":
        # The script captures stdout and echoes it back as the post to make, so anything that is not
        # that post goes to stderr: a ledger note printed here would read as an instruction.
        with contextlib.redirect_stdout(sys.stderr):
            tasks = load_tasks(args.tasks)
        hint = merged_note([branch for branch, _ in rows], tasks)
        if hint:
            print(hint)
        return 0
    if args.command == "record":
        # Nothing on stdout: this subcommand's output is a file, so every note it makes belongs on
        # stderr, including the ledger reader's own. An empty record is not worth a line.
        with contextlib.redirect_stdout(sys.stderr):
            by_id = load_tasks(args.tasks)
            ids = landed_ids([branch for branch, _ in rows], by_id)
            # The sha is the branch's own commit, taken now: `--prune` has not run yet, so this is
            # the last moment the record can say which commit landed rather than only which task.
            by_branch = _group_by_branch(by_id or {})
            sha_by_id = {
                str(task["id"]): tip_sha(branch, args.repo)
                for branch in [b for b, _ in rows]
                for task in by_branch.get(branch, [])
            }
            destination = args.record or record_path(args.tasks)
            warning = (
                None
                if not ids and not destination.exists()
                else write_merge_record(
                    destination, [(i, sha_by_id.get(i)) for i in ids]
                )
            )
            if warning:
                note(warning)
        return 0
    for branch, reason in order(
        rows,
        load_tasks(args.tasks),
        args.check_owns,
        args.main_ref,
        args.repo,
        args.check_reviews,
    ):
        print(f"merge\t{branch}" if reason is None else f"skip\t{branch}\t{reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
