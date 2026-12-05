"""Filesystem and git ports behind `Hub` constructor injection.

Separates repository watching, landed-commit verification, and atomic tasks-file persistence from
the MCP and HTTP server shell so tests can wire fakes cleanly without monkey-patching fields.
"""

import json
import os
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any, Protocol

from roundtable import hash_check as hc
from roundtable import reconcile
from roundtable import restart_vote as rv
from roundtable.console import Console
from roundtable.engine import Engine, Refusal
from roundtable.reconcile import pushed_branch_checker, pushed_scope_checker


class MergeWatcher(Protocol):
    """Port interface connecting a hub session to repository merge locks and commit state."""

    def attach(
        self, engine: Engine, console: Console
    ) -> tuple[Path | None, hc.CommitExists | None]:
        """Wires merge guards onto `engine` and returns the repository path and commit probe."""
        ...

    def landed_commits(
        self,
        ids: Iterable[str],
        *,
        tasks_file: Path | None,
        console: Console,
        repo: Path | None,
        git_runner: Callable[[Path], Callable[[list[str]], int]] | None = None,
    ) -> dict[str, str]:
        """Returns commits confirmed on `main` for `ids`."""
        ...


class GitMergeWatcher:
    """Connects a session to the repository merge lock and verifies landed task commits.

    Reads merge locks and git branch state on startup, then caches verified `merged.json` commits
    keyed by file stamp so each turn verifies only newly landed tasks.
    """

    def __init__(self) -> None:
        """Initializes an empty merge-record and commit cache."""
        self._record: tuple[tuple[int, int], dict[str, str | None]] | None = None
        self._verified: dict[str, str] = {}

    def attach(
        self, engine: Engine, console: Console
    ) -> tuple[Path | None, hc.CommitExists | None]:
        """Binds engine merge guards to the configured git store and returns repo accessors.

        Args:
            engine: Engine whose `merge_running`, `branch_check`, and `scope_check` callbacks are
                wired against the repository or failed closed on a bad override.
            console: Console receiving startup warnings when configuration is invalid.

        Returns:
            Pair of resolved repository path and `commit_exists` predicate, or `(None, None)` when
            no git repository is present or an invalid override fails closed.
        """
        override = os.environ.get(rv.REPO_ENV)
        repo = Path(override) if override else Path.cwd()
        lock = rv.merge_lock_path(repo)
        if override and lock is None:
            why = (
                f"{rv.REPO_ENV} is set to {override}, which is not a git repository, so the "
                "hub cannot tell whether a merge is running. Restart proposals are refused "
                "until it names the repository or is unset and the hub is restarted by hand."
            )
            console.warn(f"warning: {why}")

            def refuse() -> bool:
                raise Refusal(f"{why} Nothing was posted.")

            engine.merge_running = refuse
            engine.branch_check = lambda _branch: why
            return None, None
        engine.merge_running = lambda: rv.merge_running(lock)
        if lock is None:
            return None, None
        engine.branch_check = pushed_branch_checker(repo)
        engine.scope_check = pushed_scope_checker(
            repo, warn=lambda line: console.warn(f"warning: {line}")
        )
        return repo, hc.commit_checker(repo)

    def landed_commits(
        self,
        ids: Iterable[str],
        *,
        tasks_file: Path | None,
        console: Console,
        repo: Path | None,
        git_runner: Callable[[Path], Callable[[list[str]], int]] | None = None,
    ) -> dict[str, str]:
        """Returns commits confirmed on `main` for the named tasks, cached across turns.

        Args:
            ids: Task identifiers in display order, walked at most once.
            tasks_file: Hub tasks file whose parent holds `merged.json`, or `None`.
            console: Console receiving malformed merge-record warnings.
            repo: Repository used to run `git` verification, or `None` when disabled.
            git_runner: Optional runner factory used to inspect commits inside `repo`.

        Returns:
            Mapping from verified task id to full commit SHA on `main`.
        """
        if tasks_file is None or repo is None:
            return {}
        record = tasks_file.parent / "merged.json"
        try:
            stamp = record.stat()
        except OSError:
            return {}
        key = (stamp.st_mtime_ns, stamp.st_size)
        if self._record is None or self._record[0] != key:
            recorded, warnings = reconcile.read_merge_record(record)
            for line in warnings:
                console.warn(f"warning: {line}")
            self._record = (key, recorded)
            self._verified = {}
        recorded = self._record[1]
        make_runner = git_runner if git_runner is not None else reconcile.git_runner
        run = make_runner(repo)
        result: dict[str, str] = {}
        for task in ids:
            sha = recorded.get(task)
            if sha and task not in self._verified and reconcile.commit_landed(run, sha):
                self._verified[task] = sha
            if task in self._verified:
                result[task] = self._verified[task]
        return result


class FileTaskSink:
    """Atomically writes serialized task snapshots to disk for external tools.

    Writes through a sibling temporary file before replacing the target path so `land.sh` and
    human inspections never observe a partial JSON file.
    """

    def __init__(self, path: Path, warn: Callable[[str], None]) -> None:
        """Targets `path` and logs write failures through `warn`.

        Args:
            path: Destination JSON file path.
            warn: Callback receiving a formatted warning line when writing fails.
        """
        self._path = path
        self._warn = warn

    def __call__(self, data: dict[str, Any]) -> bool:
        """Persists `data` atomically and returns whether the write succeeded.

        Args:
            data: JSON-serializable task snapshot dictionary.

        Returns:
            `True` once replaced on disk, or `False` after logging an `OSError`.
        """
        temp = self._path.with_name(self._path.name + ".tmp")
        try:
            temp.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
            os.replace(temp, self._path)
        except OSError as exc:
            self._warn(f"warning: could not write {self._path}: {exc}")
            return False
        return True


class HumanQueue(Protocol):
    """Port for the store a human message waits in while a turn holds the token.

    Jim's decision (transcript entry 2109) is that a message typed during a turn survives a
    crash or a stop by hand, which needs a store the process does not own. The engine calls
    `save` whenever the waiting list changes and `load` once, while restoring; it never
    touches a path, so a test can hand it `MemoryHumanQueue` and a restart can hand it a file.
    """

    def load(self) -> tuple[dict[str, Any], ...]:
        """Returns the waiting messages, oldest first, as `save` wrote them.

        Returns:
            One mapping per message with keys `text` and `seq`. `seq` is the entry the message
            was recorded at, or `None` while it had not been recorded yet; an empty tuple when
            nothing waits. A store that cannot read answers empty rather than raising, since a
            queue nobody can read must not stop a session from reopening.
        """
        ...

    def save(self, items: Sequence[dict[str, Any]]) -> None:
        """Writes the whole waiting list, replacing what was there.

        Args:
            items: One mapping per waiting message, in the order typed, with `text` and `seq`.
        """
        ...


class MemoryHumanQueue:
    """A `HumanQueue` that lives only as long as the process.

    A hub with no writable store beside its transcript still delivers a message typed during a
    turn, but the message does not survive a stop. `cli` names the queue it wired, so the
    difference is visible at startup rather than discovered at a crash.
    """

    def __init__(self) -> None:
        """Starts with nothing waiting."""
        self._items: tuple[dict[str, Any], ...] = ()

    def load(self) -> tuple[dict[str, Any], ...]:
        """Returns the waiting messages as last saved."""
        return self._items

    def save(self, items: Sequence[dict[str, Any]]) -> None:
        """Replaces the in-memory list with `items`."""
        self._items = tuple(dict(item) for item in items)


class FileHumanQueue:
    """A `HumanQueue` as a file beside the transcript, written the way the task sink writes.

    The file is the only place a message exists between the moment it is typed and the moment
    it is recorded in the transcript, so it is replaced atomically through a sibling temporary
    file: a hub that dies mid-write leaves the previous list readable rather than a half-written
    one, which would be read as an empty queue and lose the message.
    """

    def __init__(self, path: Path, warn: Callable[[str], None]) -> None:
        """Stores the queue at `path`, reporting failures through `warn`.

        Args:
            path: The queue file, normally beside the transcript it belongs to.
            warn: Receives one line when a read or write fails; a failure is reported and
                carried past, because a session that cannot persist its queue is degraded
                rather than broken.
        """
        self._path = path
        self._warn = warn

    def load(self) -> tuple[dict[str, Any], ...]:
        """Returns the stored messages, or nothing when the file is absent or unreadable.

        Returns:
            The list as saved, oldest first. A file that is missing, empty, not JSON, or not a
            list of objects answers empty with a warning: the reopen matters more than the
            queue, and a queue nobody can read is reported rather than guessed at.
        """
        try:
            raw = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return ()
        except OSError as exc:
            self._warn(f"warning: could not read {self._path}: {exc}")
            return ()
        if not raw.strip():
            return ()
        try:
            data = json.loads(raw)
        except ValueError:
            self._warn(f"warning: {self._path} is not JSON; treating the queue as empty")
            return ()
        if not isinstance(data, list):
            self._warn(f"warning: {self._path} does not hold a list; treating it as empty")
            return ()
        return tuple(item for item in data if isinstance(item, dict) and item.get("text"))

    def save(self, items: Sequence[dict[str, Any]]) -> None:
        """Replaces the file with `items`, atomically."""
        temp = self._path.with_name(self._path.name + ".tmp")
        try:
            temp.write_text(json.dumps(list(items), indent=1) + "\n", encoding="utf-8")
            os.replace(temp, self._path)
        except OSError as exc:
            self._warn(f"warning: could not write {self._path}: {exc}")
