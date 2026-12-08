"""Units of work the agents split a goal into, with who may work on what and in which order.

Jim asked for parallel work streams that do not conflict, with a dependency graph deciding who
may work on what when work overlaps (transcript of 2026-12-03, entry 235); the design was agreed
in entries 238 to 243. Each task names the files it will change and the tasks that must be
merged before it can start. The hub refuses a claim that would put two agents in the same files
at once, so collisions are caught before work begins rather than at merge time.

Like the asks list, the ledger keeps no file of its own: it is derived from transcript entries,
and the engine feeds every entry it records or replays through `TaskBook.apply`. A task can only
name tasks that already exist as its needs, so the graph cannot contain a cycle.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from roundtable.entry import Entry

# Task states, in the order a task normally passes through them.
OPEN = "open"
CLAIMED = "claimed"
PUSHED = "pushed"
MERGED = "merged"
CANCELLED = "cancelled"
# States in which a task's files are being changed on some branch.
ACTIVE = (CLAIMED, PUSHED)
# States an update may set directly; claiming and releasing have their own fields.
SETTABLE = (PUSHED, MERGED, CANCELLED)
# Fields a task open reads; `claim` takes the task at once and `heads_down` implies it.
# Anything else is refused rather than dropped, because a field the ledger silently
# ignores is a field its author believes works (docs/notes/context-slips.md, row 17).
OPEN_FIELDS = frozenset({"title", "owns", "needs", "claim", "heads_down", "branch"})
# Quorum of non-owner seats required to release an active task by vote.
RELEASE_VOTE_QUORUM = 2
# Fields a task update reads. `tip` rides with `review`; `owns` is absent because it
# has its own refusal below, naming the field that replaces it.
UPDATE_FIELDS = frozenset(
    {
        "id",
        "claim",
        "release",
        "vote_release",
        "heads_down",
        "add_owns",
        "status",
        "branch",
        "review",
        "tip",
    }
)
# Review verdicts: the work may land, or it needs changes first.
APPROVE = "approve"
CHANGES = "changes"
VERDICTS = (APPROVE, CHANGES)
# A branch tip as a reviewer gives it: an abbreviated or full commit name in hex.
_TIP = re.compile(r"^[0-9a-f]{7,40}$")
# Required prefix for task branches scanned by the merge script.
BRANCH_PREFIX = "agents/"
# Callback checking whether a branch exists and leads main; returns an error message or None.
BranchCheck = Callable[[str], str | None]
# Callback listing the files a branch changes that the given task paths do not cover.
ScopeCheck = Callable[[str, tuple[str, ...]], list[str]]

# Most tasks one post may open, and the most paths one task may own.
MAX_PER_POST = 10
MAX_PATHS = 40
MAX_TITLE_CHARS = 300


class TaskError(ValueError):
    """Task changes that break one or more ledger rules, with faulty schemas attached."""

    def __init__(self, *faults: str, schemas: tuple[str, ...] = ()) -> None:
        """Stores each broken-rule line and which post ledger lists failed.

        Args:
            faults: One line per broken rule.
            schemas: Ledger field names (`tasks` or `task_updates`) containing faults.
        """
        self.faults = list(faults)
        self.schemas = schemas
        super().__init__("\n".join(faults))


@dataclass
class Task:
    """One unit of work and its progress.

    Attributes:
        id: The hub-assigned name, `T` followed by a number counting up from 1 for the whole
            session; never reused.
        title: What the work is.
        owns: Repository paths the work will change. An entry ending in `/` is a folder and
            covers everything beneath it; any other entry is one file.
        needs: Tasks that must be merged before this one can be claimed.
        by: The participant that opened it.
        seq: The transcript entry that opened it.
        status: One of the module's state names.
        claimed_by: The agent doing the work, or `None` while open or after release.
        branch: The branch the work is pushed to, once known; otherwise `None`.
        updated_seq: The transcript entry that last changed it.
        reviews: Verdicts from agents other than the claimant, oldest first, each naming the
            reviewer, the verdict, the branch tip it applies to and the entry that recorded
            it. A verdict covers only that tip, so a later push needs a fresh review before
            the merge gate in scripts/task_order.py counts it (transcript of 2026-12-03,
            entries 368 and 370).
        release_votes: Names of seats that voted to release this active task, in vote order.
        day: UTC calendar date of the task's opening entry, or empty text when unknown.
    """

    id: str
    title: str
    owns: tuple[str, ...]
    needs: tuple[str, ...]
    by: str
    seq: int
    status: str = OPEN
    claimed_by: str | None = None
    branch: str | None = None
    updated_seq: int = 0
    reviews: tuple[dict[str, Any], ...] = ()
    release_votes: tuple[str, ...] = ()
    day: str = ""

    def to_json(self) -> dict[str, Any]:
        """Returns the task as a JSON-ready mapping for clients and the snapshot file."""
        return {
            "id": self.id,
            "title": self.title,
            "owns": list(self.owns),
            "needs": list(self.needs),
            "by": self.by,
            "seq": self.seq,
            "status": self.status,
            "claimed_by": self.claimed_by,
            "branch": self.branch,
            "updated_seq": self.updated_seq,
            "reviews": [dict(r) for r in self.reviews],
            "release_votes": list(self.release_votes),
        }


def normalize_path(raw: str) -> str:
    """Puts an owned path into the canonical form the overlap check compares.

    Strips surrounding space and a leading `./`, and collapses doubled slashes. A trailing `/`
    is kept, since it marks a folder.

    Raises:
        TaskError: The path is empty, absolute, or climbs out of the repository with `..`.
    """
    path = raw.strip()
    while path.startswith("./"):
        path = path[2:]
    while "//" in path:
        path = path.replace("//", "/")
    if not path or path == "/" or path.startswith("/"):
        raise TaskError(f"'{raw}' is not a repository-relative path.")
    if ".." in path.split("/"):
        raise TaskError(f"'{raw}' leaves the repository.")
    return path


# Logs that take appended rows only, which any number of tasks may own at once: git merges
# their concurrent appends with `merge=union` (`.gitattributes`), and
# `scripts/check_notes_append.py`, which `land.sh` runs, refuses a change that rewrites a
# record or repeats a row number (independent review, proposal 1; gold-list task F7).
APPEND_ONLY = frozenset({"docs/notes/context-slips.md", "docs/notes/meta-log.md"})


def notes_only(owns: tuple[str, ...] | list[str]) -> bool:
    """Reports whether every owned path targets an append-only notes log.

    Args:
        owns: Repository-relative paths declared for a task.
    """
    return bool(owns) and all(path in APPEND_ONLY for path in owns)


def paths_overlap(a: str, b: str) -> bool:
    """True when two canonical owned paths can name the same file.

    Two tasks naming the same append-only log do not overlap; a folder holding one still
    does, since a task owning the folder may change anything in it.
    """
    if a == b:
        return a not in APPEND_ONLY
    return (a.endswith("/") and b.startswith(a)) or (
        b.endswith("/") and a.startswith(b)
    )


def normalize_id(raw: str) -> str | None:
    """Turns a task name as typed into its canonical form.

    Accepts `T3`, `t3` or `3`. Returns `None` for anything else.
    """
    text = str(raw).strip().upper().removeprefix("T")
    return f"T{int(text)}" if text.isdigit() else None


def validate_branch(branch: str) -> str:
    """Checks that a task branch uses the prefix expected by the merge script.

    Args:
        branch: Proposed branch name from a task update.

    Returns:
        The trimmed branch name.

    Raises:
        TaskError: The branch lacks the required prefix, ends with a slash, contains
            whitespace, or includes double dots.
    """
    clean = branch.strip()
    if not clean.startswith(BRANCH_PREFIX) or len(clean) <= len(BRANCH_PREFIX):
        raise TaskError(
            f"Task branches must start with '{BRANCH_PREFIX}' so land.sh finds them."
        )
    if clean.endswith("/") or any(ch.isspace() for ch in clean) or ".." in clean:
        raise TaskError(f"'{branch}' is not a valid task branch name.")
    return clean


class TaskBook:
    """Every task in the session, rebuilt from the transcript entries applied to it.

    Holds no state that is not derived from those entries, so applying the same entries in the
    same order always produces the same book. `check` validates a post's task changes against
    the book before the post is recorded; `apply` then trusts what was recorded. Not
    thread-safe; the engine owns it and calls it under the engine's own serialization.
    """

    def __init__(self) -> None:
        """Creates an empty book; apply the session's entries to fill it."""
        self._tasks: dict[str, Task] = {}
        self._count = 0
        # Incremented on every change, so the server knows when to rewrite the snapshot.
        self.version = 0

    # ----- Reading ---------------------------------------------------------------------------

    def get(self, task_id: str) -> Task | None:
        """Returns the task with this canonical name, or `None` if there is none."""
        return self._tasks.get(task_id)

    def listing(self, include_finished: bool = False) -> list[Task]:
        """Returns tasks in the order opened; merged and cancelled ones only when asked."""
        return [
            t
            for t in self._tasks.values()
            if include_finished or t.status not in (MERGED, CANCELLED)
        ]

    def runnable(self, task: Task) -> bool:
        """True when every task this one needs has been merged."""
        return all(self._tasks[n].status == MERGED for n in task.needs)

    def claimed_by(self, agent: str) -> list[Task]:
        """Returns the tasks an agent has claimed and not yet pushed."""
        return [
            t
            for t in self._tasks.values()
            if t.claimed_by == agent and t.status == CLAIMED
        ]

    # ----- Validating ------------------------------------------------------------------------

    def check(
        self,
        actor: str,
        new: list[dict[str, Any]],
        updates: list[dict[str, Any]],
        *,
        branch_check: BranchCheck | None = None,
        scope_check: ScopeCheck | None = None,
        today: str = "",
    ) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
        """Validates the tasks a post opens and the changes it makes, before it is recorded.

        Updates naming tasks the ledger already holds are applied to the scratch copy
        first, so one post can finish or release an old task and open a replacement with
        the same paths or a dependency on it. Newly opened tasks run next, followed by
        updates targeting those new tasks or unknown entries. Every rule failure across all
        phases is collected so one refusal reports every fix needed. Nothing in the book
        changes; the returned values are what to record.

        Args:
            actor: The agent making the post.
            new: Tasks to open, each with `title`, and optionally `owns` and `needs` lists,
                `claim`, `heads_down`, and a `branch` that opens a claimed task pushed. A
                branch is recorded as the update a later post would make, and meets the
                same checks.
            updates: Changes, each with `id` and any of `claim`, `release` and `heads_down`
                as true or false, `add_owns` as new repository paths to append, `status` as
                one of the settable states, `branch`, and a `review` verdict with the `tip`
                it was given for.
            branch_check: Optional repository check verifying a pushed branch exists and leads
                main; called only when a post marks a task pushed or changes a pushed branch.
            scope_check: Optional repository check listing the files a pushed branch changes
                outside the task's paths; called when `branch_check` is, and any file it
                lists refuses the update.
            today: Current UTC date string for the daily cap, or empty text to skip the
                notes-only task cap.

        Returns:
            The tasks to open and the updates to apply, normalized, with updates that would
            change nothing left out.

        Raises:
            TaskError: One or more actions break a rule. Each line names which action it
                was, counting from 1 within its own list, and the rule it broke.
        """
        # Work on a scratch copy, so later actions in the same post see earlier ones.
        scratch = TaskBook()
        scratch._count = self._count
        scratch._tasks = {k: _copy(v) for k, v in self._tasks.items()}
        opened: list[dict[str, Any]] = []
        applied: list[dict[str, Any]] = []
        errors: list[str] = []
        fault_schemas: list[str] = []

        def mark_schema(name: str) -> None:
            if name not in fault_schemas:
                fault_schemas.append(name)

        existing_updates: list[tuple[int, Any]] = []
        later_updates: list[tuple[int, Any]] = []
        for index, raw in enumerate(updates):
            raw_id = raw.get("id", "") if isinstance(raw, dict) else ""
            task_id = normalize_id(raw_id) if raw_id else None
            if task_id is not None and self._tasks.get(task_id) is not None:
                existing_updates.append((index, raw))
            else:
                later_updates.append((index, raw))

        def run_updates(batch: list[tuple[int, Any]]) -> None:
            for index, raw in batch:
                named = raw.get("id") if isinstance(raw, dict) else None
                where = f" for {named}" if named else ""
                update, shape_faults = _parse_update_spec(raw)
                item_faults = list(shape_faults)
                if update is not None and update.get("id") is not None:
                    try:
                        changed = scratch._update(
                            update,
                            actor,
                            seq=0,
                            dry_run=True,
                            branch_check=branch_check,
                            scope_check=scope_check,
                        )
                    except TaskError as exc:
                        item_faults.extend(exc.faults)
                        changed = False
                    if not item_faults and changed:
                        recorded = _trim_add_owns(update, scratch.get(update["id"]))
                        applied.append(recorded)
                        scratch._update(recorded, actor, seq=0)
                if item_faults:
                    mark_schema("task_updates")
                    for fault in item_faults:
                        errors.append(f"Task update {index + 1}{where}: {fault}")

        run_updates(existing_updates)
        if len(new) > MAX_PER_POST:
            mark_schema("tasks")
            errors.append(f"A post may open at most {MAX_PER_POST} tasks.")
        else:
            for index, raw in enumerate(new):
                spec, shape_faults = _parse_task_spec(raw, scratch)
                item_faults = list(shape_faults)
                branch = spec.pop("branch", None) if spec is not None else None
                if spec is not None:
                    if today:
                        try:
                            scratch._check_notes_cap(spec, actor, today)
                        except TaskError as exc:
                            item_faults.extend(exc.faults)
                    if spec.get("claim"):
                        probe = Task(
                            f"T{scratch._count + 1}",
                            spec["title"],
                            tuple(spec["owns"]),
                            tuple(spec["needs"]),
                            actor,
                            0,
                        )
                        try:
                            scratch._check_claim(probe, actor)
                        except TaskError as exc:
                            item_faults.extend(exc.faults)
                if not item_faults and spec is not None:
                    scratch._open(spec, actor, seq=0, day=today)
                    spec["id"] = f"T{scratch._count}"
                    opened.append(spec)
                    if branch:
                        # Recorded as the update a later post would make, so the same
                        # checks run now and a replay needs no rule of its own.
                        push = {"id": spec["id"], "branch": branch, "status": PUSHED}
                        try:
                            scratch._update(
                                push,
                                actor,
                                seq=0,
                                dry_run=True,
                                branch_check=branch_check,
                                scope_check=scope_check,
                            )
                            scratch._update(push, actor, seq=0)
                            applied.append(push)
                        except TaskError as exc:
                            item_faults.extend(exc.faults)
                if item_faults:
                    mark_schema("tasks")
                    for fault in item_faults:
                        errors.append(
                            f"Task {index + 1} of the ones this post opens: {fault}"
                        )
        run_updates(later_updates)
        if errors:
            raise TaskError(*errors, schemas=tuple(fault_schemas))
        return tuple(opened), tuple(applied)

    # ----- Applying --------------------------------------------------------------------------

    def apply(self, entry: Entry) -> None:
        """Updates the book from one transcript entry; entries that touch no task are ignored.

        Must be called for every entry, in sequence order, both as entries are recorded and
        when a transcript is replayed, so that task numbers come out the same both times.
        """
        for spec in entry.tasks:
            self._open(spec, entry.speaker, entry.seq, trusted=True, day=entry.ts[:10])
        for update in entry.task_updates:
            # Recorded updates were checked when made; one a later rule would now refuse is
            # still applied, so a replay reproduces what happened.
            try:
                self._update(update, entry.speaker, entry.seq, trusted=True)
            except TaskError:
                continue
        if entry.tasks or entry.task_updates:
            self.version += 1

    def _check_notes_cap(self, spec: dict[str, Any], actor: str, today: str) -> None:
        """Refuses a seat's second non-cancelled notes-only task on the same UTC day.

        Several tasks may own the same append-only notes log under F7, so batching a
        day's rows onto one branch prevents one-row task churn from crowding review
        queues (gold-list task F8). Cancelled tasks do not count against the cap so a
        seat can replace an opening mistake.

        Raises:
            TaskError: The new spec owns only append-only logs and `actor` already opened
                one on `today` that was not cancelled.
        """
        if not notes_only(spec.get("owns", ())):
            return
        for other in self._tasks.values():
            if (
                other.by == actor
                and other.day == today
                and other.status != CANCELLED
                and notes_only(other.owns)
            ):
                raise TaskError(
                    f"{actor} already opened notes-only {other.id} on {today} UTC, and "
                    "a seat may open only one non-cancelled notes-only task a day. Add "
                    f"these rows to {other.id}'s branch, cancel {other.id} if mistaken, "
                    "attach a non-note path, or wait until tomorrow UTC."
                )

    def _open(
        self,
        spec: dict[str, Any],
        by: str,
        seq: int,
        *,
        trusted: bool = False,
        day: str = "",
    ) -> None:
        """Adds a task from a validated spec, claiming it at once if the spec asks.

        A claim made with the open follows the same rules as one made later - needs
        merged and no path overlap with another active task - unless this is a replay
        of a recorded post, where the checks already ran when the post was accepted.
        """
        self._count += 1
        task_id = f"T{self._count}"
        task = Task(
            task_id,
            spec["title"],
            tuple(spec.get("owns", ())),
            tuple(spec.get("needs", ())),
            by,
            seq,
            updated_seq=seq,
            day=day,
        )
        self._tasks[task_id] = task
        if spec.get("claim"):
            if not trusted:
                self._check_claim(task, by)
            task.claimed_by = by
            task.status = CLAIMED

    def _update(
        self,
        update: dict[str, Any],
        actor: str,
        seq: int,
        *,
        dry_run: bool = False,
        trusted: bool = False,
        branch_check: BranchCheck | None = None,
        scope_check: ScopeCheck | None = None,
    ) -> bool:
        """Applies one update, or with `dry_run` only reports whether it would change anything.

        Args:
            update: A normalized update.
            actor: Who made it.
            seq: The entry it was recorded in.
            dry_run: Check and report without changing anything.
            trusted: Skip the overlap, permission, and branch rules, for replaying the record.
            branch_check: Optional repository check verifying a pushed branch exists and leads
                main.
            scope_check: Optional repository check listing the files a pushed branch changes
                outside the task's paths, judged after this update's `add_owns`.

        Returns:
            Whether the update changes the task.

        Raises:
            TaskError: The update breaks a rule.
        """
        task = self._tasks.get(update["id"])
        if task is None:
            raise TaskError(f"There is no task named {update['id']}.")
        changed = False
        target = _copy(task)
        rule_faults: list[str] = []

        def check_step(fn: Any, *args: Any) -> bool:
            try:
                fn(*args)
            except TaskError as exc:
                rule_faults.extend(exc.faults)
                return False
            return True

        assign = update.get("assign")
        if trusted and assign:
            target.status = CLAIMED
            target.claimed_by = str(assign)
            target.release_votes = ()
            changed = True
        if update.get("release"):
            if task.status in ACTIVE and (trusted or task.claimed_by == actor):
                target.status, target.claimed_by = OPEN, None
                target.release_votes = ()
                changed = True
            elif not trusted and task.status in ACTIVE:
                rule_faults.append(
                    f"{task.id} is {task.status} by {task.claimed_by}, not you."
                )
        if update.get("claim"):
            if task.status == CLAIMED and task.claimed_by == actor:
                pass
            elif not trusted:
                if check_step(self._check_claim, task, actor):
                    target.status, target.claimed_by = CLAIMED, actor
                    target.release_votes = ()
                    changed = True
            else:
                target.status, target.claimed_by = CLAIMED, actor
                target.release_votes = ()
                changed = True
        if update.get("vote_release"):
            if trusted:
                if target.status in ACTIVE and actor not in target.release_votes:
                    target.release_votes = (*target.release_votes, actor)
                    changed = True
            elif check_step(self._check_vote_release, target, actor):
                target.release_votes = (*target.release_votes, actor)
                changed = True
        add_owns = update.get("add_owns") or []
        if add_owns:
            new_paths = [p for p in add_owns if p not in target.owns]
            if not trusted and target.status in (MERGED, CANCELLED):
                check_step(self._check_add_owns, target, new_paths, actor)
            elif new_paths and (
                trusted or check_step(self._check_add_owns, target, new_paths, actor)
            ):
                target.owns = (*target.owns, *new_paths)
                changed = True
        branch_changed = False
        branch = update.get("branch")
        if branch:
            if not trusted and target.status in (MERGED, CANCELLED):
                check_step(self._check_branch, target, branch)
            elif branch != target.branch and (
                trusted or check_step(self._check_branch_free, task.id, branch)
            ):
                target.branch = branch
                changed = True
                branch_changed = True
        pushed_now = False
        status = update.get("status")
        if (
            status
            and status != target.status
            and (trusted or check_step(self._check_status, target, status, actor))
        ):
            target.status = status
            if status in (MERGED, CANCELLED):
                target.release_votes = ()
            changed = True
            pushed_now = status == PUSHED
        if (
            not trusted
            and branch_check is not None
            and target.status == PUSHED
            and (pushed_now or branch_changed)
        ):
            if not target.branch:
                rule_faults.append(
                    f"{task.id} has no branch; set an {BRANCH_PREFIX}... branch before marking it pushed."
                )
            else:
                problem = branch_check(target.branch)
                if problem:
                    rule_faults.append(problem)
                # Checked after `add_owns` above, so a post that widens the paths and
                # pushes in one update is judged by the widened paths.
                elif scope_check is not None:
                    stray = scope_check(target.branch, target.owns)
                    if stray:
                        shown = ", ".join(stray[:5]) + (", ..." if len(stray) > 5 else "")
                        rule_faults.append(
                            f"{target.branch} changes {len(stray)} file(s) outside {task.id}'s "
                            f"paths: {shown}. Check the branch belongs to {task.id}; if it does, "
                            "add the paths with add_owns in the same update."
                        )
        review = update.get("review")
        if review and (trusted or check_step(self._check_review, task, actor)):
            record = {"by": actor, "verdict": review, "tip": update["tip"], "seq": seq}
            # The same verdict on the same tip from the same reviewer is already on record.
            if not any(
                (r["by"], r["verdict"], r["tip"]) == (actor, review, update["tip"])
                for r in target.reviews
            ):
                target.reviews = (*target.reviews, record)
                changed = True
        if rule_faults:
            raise TaskError(*rule_faults)
        if changed and not dry_run:
            target.updated_seq = seq
            self._tasks[task.id] = target
        return changed

    def _check_branch(self, task: Task, branch: str) -> None:
        """Refuses setting a branch on a finished task or reusing an active task's branch.

        Args:
            task: Target ledger task being updated.
            branch: Proposed branch name from the update payload.

        Raises:
            TaskError: The task is already merged or cancelled, or another unfinished task
                names that branch.
        """
        if task.status in (MERGED, CANCELLED):
            raise TaskError(
                f"{task.id} is already {task.status}, so its branch cannot change."
            )
        self._check_branch_free(task.id, branch)

    def _check_branch_free(self, task_id: str, branch: str) -> None:
        """Refuses to point a task at a branch another unfinished task already uses.

        One unfinished task per branch lets land.sh judge each branch by exactly one
        task's paths and state (transcript of 2026-12-03, entry 276). A finished task's branch
        may be reused.

        Raises:
            TaskError: Another task that is not merged or cancelled names the branch.
        """
        for other in self._tasks.values():
            if (
                other.id != task_id
                and other.branch == branch
                and other.status not in (MERGED, CANCELLED)
            ):
                raise TaskError(
                    f"Branch {branch} already carries {other.id}; use one branch per task."
                )

    def _check_needs_and_overlap(self, task: Task) -> None:
        """Refuses claiming or assigning when blockers are unmerged or active paths overlap.

        Raises:
            TaskError: A dependency is not merged or an active task overlaps an owned path.
        """
        waiting = [
            self._tasks[n] for n in task.needs if self._tasks[n].status != MERGED
        ]
        if waiting:
            # Each blocker's state and owner tell the claimant whom to wait on or review.
            states = "; ".join(
                f"{w.id} is {w.status}{f' by {w.claimed_by}' if w.claimed_by else ''}"
                for w in waiting
            )
            raise TaskError(
                f"{task.id} needs {', '.join(w.id for w in waiting)} merged first, so it "
                f"cannot be claimed yet: {states}. Claim it after they merge; review any "
                "that is pushed to speed that up."
            )
        for other in self._tasks.values():
            if other.id == task.id or other.status not in ACTIVE:
                continue
            for mine in task.owns:
                for theirs in other.owns:
                    if paths_overlap(mine, theirs):
                        raise TaskError(
                            f"{task.id} would change {mine}, which overlaps {theirs} in "
                            f"{other.id}, {other.status} by {other.claimed_by}. Wait for "
                            f"{other.id} to be merged, or open a task that needs it."
                        )

    def _check_claim(self, task: Task, actor: str) -> None:
        """Refuses a claim that is not allowed now.

        Raises:
            TaskError: The task is not open, a task it needs is not merged, or its paths
                overlap a claimed or pushed task.
        """
        if task.status != OPEN:
            holder = f" by {task.claimed_by}" if task.claimed_by else ""
            raise TaskError(
                f"{task.id} is {task.status}{holder}, so it cannot be claimed."
            )
        self._check_needs_and_overlap(task)

    def check_assign(self, task_id: str, seat_name: str) -> None:
        """Verifies that a task can be assigned to a seat by the human moderator.

        Args:
            task_id: Normalized task identifier.
            seat_name: Resolved target seat name.

        Raises:
            TaskError: The task does not exist, is finished, already belongs to that seat,
                or fails dependency or path-overlap checks.
        """
        task = self._tasks.get(task_id)
        if task is None:
            raise TaskError(f"There is no task named {task_id}.")
        if task.status in (MERGED, CANCELLED):
            raise TaskError(f"{task.id} is already {task.status}.")
        if task.claimed_by == seat_name:
            raise TaskError(f"{task.id} is already held by {seat_name}.")
        self._check_needs_and_overlap(task)

    def _check_vote_release(self, task: Task, actor: str) -> None:
        """Refuses a seat's vote to release a task when not allowed.

        Raises:
            TaskError: The task is open or finished, claimed by the voter, or already voted
                on by that voter.
        """
        if task.status == OPEN:
            raise TaskError(f"{task.id} is already open; no release vote is needed.")
        if task.status in (MERGED, CANCELLED):
            raise TaskError(f"{task.id} is already {task.status}.")
        if task.claimed_by == actor:
            raise TaskError(
                f"{task.id} is your own task; use release: true instead of voting."
            )
        if actor in task.release_votes:
            raise TaskError(
                f"You already voted to release {task.id} "
                f"({len(task.release_votes)}/{RELEASE_VOTE_QUORUM})."
            )

    def _check_review(self, task: Task, actor: str) -> None:
        """Refuses a review of a task that is not in progress, or of one's own work.

        Raises:
            TaskError: The task is not claimed or pushed, or the reviewer is its claimant.
        """
        if task.status not in ACTIVE:
            raise TaskError(
                f"{task.id} is {task.status}; only work in progress is reviewed."
            )
        if task.claimed_by == actor:
            raise TaskError(
                f"{task.id} is your own work; another agent must review it."
            )

    def _check_status(self, task: Task, status: str, actor: str) -> None:
        """Refuses a status change that is not allowed.

        Pushing is for the claimant; merging needs the work to have been claimed or pushed;
        cancelling is for whoever opened or claimed the task. Merged and cancelled tasks are
        final.

        Raises:
            TaskError: The change is not allowed.
        """
        if task.status in (MERGED, CANCELLED):
            raise TaskError(f"{task.id} is already {task.status}.")
        if status == PUSHED and task.claimed_by != actor:
            raise TaskError(
                f"Only the agent that claimed {task.id} can mark it pushed."
            )
        if status == MERGED and task.status not in ACTIVE:
            raise TaskError(f"{task.id} has not been claimed, so it cannot be merged.")
        if status == CANCELLED and actor not in (task.by, task.claimed_by):
            raise TaskError(f"Only whoever opened or claimed {task.id} can cancel it.")

    def _check_add_owns(self, task: Task, new_paths: list[str], actor: str) -> None:
        """Refuses path additions that violate status, ownership, limit, or overlap rules.

        Raises:
            TaskError: The task is finished, another participant owns the task, the path limit
                would be exceeded, or an added path overlaps an active task.
        """
        if task.status in (MERGED, CANCELLED):
            raise TaskError(
                f"{task.id} is already {task.status}, so its paths cannot change."
            )
        if task.status in ACTIVE and task.claimed_by != actor:
            raise TaskError(f"{task.id} is claimed by {task.claimed_by}, not you.")
        if task.status == OPEN and task.by != actor:
            raise TaskError(
                f"Only {task.by} who opened {task.id} or a claimant can add paths to it."
            )
        if len(task.owns) + len(new_paths) > MAX_PATHS:
            raise TaskError(f"A task may own at most {MAX_PATHS} paths.")
        for other in self._tasks.values():
            if other.id == task.id or other.status not in ACTIVE:
                continue
            for mine in new_paths:
                for theirs in other.owns:
                    if paths_overlap(mine, theirs):
                        raise TaskError(
                            f"{task.id} would change {mine}, which overlaps {theirs} in "
                            f"{other.id}, {other.status} by {other.claimed_by}. Wait for "
                            f"{other.id} to be merged, or open a separate task that needs it "
                            f"for {mine}."
                        )


def _trim_add_owns(update: dict[str, Any], task: Task | None) -> dict[str, Any]:
    """Drops already-owned paths from an update before recording it."""
    if task is None or "add_owns" not in update:
        return update
    fresh = [p for p in update["add_owns"] if p not in task.owns]
    if len(fresh) == len(update["add_owns"]):
        return update
    out = {k: v for k, v in update.items() if k != "add_owns"}
    if fresh:
        out["add_owns"] = fresh
    return out


def _copy(task: Task) -> Task:
    """Returns an independent copy of a task."""
    return Task(**{k: getattr(task, k) for k in Task.__dataclass_fields__})


def _collect_paths(raw: Any, faults: list[str]) -> list[str]:
    """Normalizes repository paths, appending per-item faults instead of stopping early.

    Args:
        raw: Sequence of path strings from a task field.
        faults: Collector receiving one message for each invalid path.
    """
    paths: list[str] = []
    for item in raw:
        try:
            path = normalize_path(str(item))
        except TaskError as exc:
            faults.extend(exc.faults)
            continue
        if path not in paths:
            paths.append(path)
    return paths


def _parse_task_spec(
    raw: Any, book: TaskBook
) -> tuple[dict[str, Any] | None, list[str]]:
    """Checks every field of a task-open payload and returns the partial spec and faults.

    Args:
        raw: Caller-supplied mapping describing a task to open.
        book: Task ledger used to verify referenced prerequisite task IDs.
    """
    if not isinstance(raw, dict):
        return None, ["Each task must be an object with a title, owns and needs."]
    faults: list[str] = []
    unknown = sorted(set(raw) - OPEN_FIELDS)
    if unknown:
        faults.append(
            f"A task open reads {', '.join(sorted(OPEN_FIELDS))}; "
            f"{' and '.join(unknown)} is not one of them. A field the ledger silently "
            "drops is a field believed wrongly (docs/notes/context-slips.md, row 17)."
        )
    title = str(raw.get("title", "")).strip()
    if not title or len(title) > MAX_TITLE_CHARS:
        faults.append(
            f"Each task needs a title of 1 to {MAX_TITLE_CHARS} characters."
        )
    raw_owns = raw.get("owns")
    owns: list[str] = []
    if raw_owns is not None:
        if not isinstance(raw_owns, list):
            faults.append("'owns' must be a list of repository paths.")
        else:
            owns = _collect_paths(raw_owns, faults)
            if len(owns) > MAX_PATHS:
                faults.append(f"A task may own at most {MAX_PATHS} paths.")
    needs: list[str] = []
    raw_needs = raw.get("needs")
    if raw_needs is not None:
        if not isinstance(raw_needs, list):
            faults.append("'needs' must be a list of task names.")
        else:
            for name in raw_needs:
                task_id = normalize_id(name)
                if task_id is None or book.get(task_id) is None:
                    faults.append(
                        f"A task can only need tasks that exist; there is no {name}."
                    )
                elif task_id not in needs:
                    needs.append(task_id)
    spec: dict[str, Any] = {"title": title, "owns": owns, "needs": needs}
    # Going heads down on a task means working it, so an open that asks for the lease
    # takes the task too.
    if raw.get("claim") or raw.get("heads_down"):
        spec["claim"] = True
    if raw.get("heads_down"):
        spec["heads_down"] = True
    branch = str(raw.get("branch") or "").strip()
    if branch:
        if spec.get("heads_down"):
            faults.append(
                "A task opened with a branch opens pushed, waiting for review; a heads-down "
                "lease is for work still being done, so ask for one or the other."
            )
        if not spec.get("claim"):
            faults.append(
                "A task opens with a branch only together with claim, because only the "
                "agent that claimed a task can mark it pushed."
            )
        try:
            spec["branch"] = validate_branch(branch)
        except TaskError as exc:
            faults.extend(exc.faults)
    return spec, faults


def _task_spec(raw: Any, book: TaskBook) -> dict[str, Any]:
    """Validates one task to open and returns it normalized.

    Raises:
        TaskError: One or more fields break a rule, with `faults` listing every failure.
    """
    spec, faults = _parse_task_spec(raw, book)
    if faults or spec is None:
        raise TaskError(*faults)
    return spec


def _parse_update_spec(raw: Any) -> tuple[dict[str, Any] | None, list[str]]:
    """Checks every field of a task-update payload and returns the valid parts and faults.

    Valid fields remain on the returned mapping even when another field fails validation,
    so callers still evaluate rule checks that depend on them.

    Args:
        raw: Caller-supplied mapping describing a task update.
    """
    if not isinstance(raw, dict):
        return None, ["Each task update must be an object with an id."]
    faults: list[str] = []
    task_id = normalize_id(raw.get("id", ""))
    if task_id is None:
        faults.append(f"'{raw.get('id')}' is not a task name like T3.")
    out: dict[str, Any] = {"id": task_id}
    for flag in ("claim", "release", "vote_release", "heads_down"):
        if raw.get(flag):
            out[flag] = True
    named_owns = "owns" in raw and raw["owns"] is not None
    if named_owns:
        faults.append(
            "Task paths are append-only: use 'add_owns' with new paths to add; existing owned paths cannot be removed."
        )
    # Checked after the `owns` guard so a seat that wrote `owns` hears the rule that
    # replaces it rather than that key repeated in unknown-field noise.
    unknown = sorted(set(raw) - UPDATE_FIELDS - ({"owns"} if named_owns else set()))
    if unknown:
        faults.append(
            f"A task update reads {', '.join(sorted(UPDATE_FIELDS))}; "
            f"{' and '.join(unknown)} is not one of them. A field the ledger silently "
            "drops is a field believed wrongly (docs/notes/context-slips.md, row 17)."
        )
    raw_add = raw.get("add_owns")
    if raw_add is not None:
        if not isinstance(raw_add, list):
            faults.append("'add_owns' must be a list of repository paths.")
        else:
            add_owns = _collect_paths(raw_add, faults)
            if add_owns:
                out["add_owns"] = add_owns
    status = raw.get("status")
    if status:
        if status not in SETTABLE:
            faults.append(
                f"Status must be one of {', '.join(SETTABLE)}; claim and release have their own fields."
            )
        else:
            out["status"] = status
    branch = str(raw.get("branch") or "").strip()
    if branch:
        try:
            out["branch"] = validate_branch(branch)
        except TaskError as exc:
            faults.extend(exc.faults)
    review = raw.get("review")
    if review:
        if review not in VERDICTS:
            faults.append(f"A review must be one of {', '.join(VERDICTS)}.")
        tip = str(raw.get("tip") or "").strip().lower()
        if not _TIP.match(tip):
            faults.append(
                "A review needs tip: the commit name of the branch tip you reviewed."
            )
        out["review"], out["tip"] = review, tip
    return out, faults


def _update_spec(raw: Any) -> dict[str, Any]:
    """Validates the shape of one update and returns it normalized.

    Raises:
        TaskError: One or more fields fail shape validation, with every fault attached.
    """
    out, faults = _parse_update_spec(raw)
    if faults or out is None:
        raise TaskError(*faults)
    return out
