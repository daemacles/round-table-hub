"""Tests for `Hub` constructor-injected ports and default git/task implementations.

Verifies that real `Hub` instances can be constructed cleanly around fake commit, merge-watcher,
and task-sink ports without touching git or monkey-patching fields after `__init__`, and that
`FileTaskSink` handles atomic writes and write failures cleanly.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from roundtable.console import Console
from roundtable.engine import Engine
from roundtable.hub_ports import FileTaskSink
from roundtable.limits import Limits
from roundtable.post_checks import PostFacts, collect
from roundtable.server import Hub


class _FakeMergeWatcher:
    """In-memory merge watcher recording attach calls and returning fixed landed commits."""

    def __init__(
        self,
        *,
        repo: Path | None = None,
        watcher_commit_exists: Any = None,
        landed: dict[str, str] | None = None,
    ) -> None:
        self.repo = repo
        self.watcher_commit_exists = watcher_commit_exists
        self.landed = landed or {}
        self.attached = 0
        self.looked_up: list[list[str]] = []

    def attach(self, engine: Engine, _console: Console) -> tuple[Path | None, Any]:
        self.attached += 1
        engine.merge_running = lambda: False
        return self.repo, self.watcher_commit_exists

    def landed_commits(
        self,
        ids: Any,
        *,
        tasks_file: Path | None,
        console: Console,
        repo: Path | None,
        git_runner: Any = None,
    ) -> dict[str, str]:
        _ = (tasks_file, console, repo, git_runner)
        wanted = list(ids)
        self.looked_up.append(wanted)
        return {task_id: self.landed[task_id] for task_id in wanted if task_id in self.landed}


def _make_engine() -> Engine:
    return Engine(Limits(), sink=lambda _e: None, clock=lambda: 100.0)


def test_injected_commit_exists_feeds_default_post_checks_and_overrides_watcher(
    tmp_path: Path,
) -> None:
    """Explicit `commit_exists` runs through `Hub.post_checks` without touching git."""
    engine = _make_engine()
    watcher = _FakeMergeWatcher(
        watcher_commit_exists=lambda _h: True,
    )
    hub = Hub(
        engine,
        Console(tmp_path / "console.log"),
        port=0,
        web=False,
        commit_exists=lambda h: h == "abc1234",
        merge_watcher=watcher,
    )
    assert watcher.attached == 1
    assert hub.commit_exists is not None

    warnings = collect(
        hub.post_checks,
        PostFacts(seq=1, text="good `abc1234`, missing `deadbee`", task_post=False),
    )
    assert len(warnings) == 1
    assert "`deadbee`" in warnings[0]
    assert "`abc1234`" not in warnings[0]


def test_injected_merge_watcher_wires_attach_and_serves_landed_commits(
    tmp_path: Path,
) -> None:
    """`Hub` delegates landed commit lookup to the injected watcher using resolved repo."""
    fake_repo = tmp_path / "fake-repo"
    watcher = _FakeMergeWatcher(repo=fake_repo, landed={"T1": "a" * 40})
    hub = Hub(
        _make_engine(),
        Console(tmp_path / "console.log"),
        port=0,
        web=False,
        merge_watcher=watcher,
    )
    assert hub.repo == fake_repo
    assert hub._landed_commits(["T1", "T2"]) == {"T1": "a" * 40}
    assert watcher.looked_up == [["T1", "T2"]]


def test_injected_task_sink_tracks_versions_and_retries_failed_writes(
    tmp_path: Path,
) -> None:
    """`Hub` calls `task_sink` at init and only when `tasks_version` advances after a write."""
    engine = _make_engine()
    a, b = engine.join("a", "agent a"), engine.join("b", "agent b")
    engine.start("go")
    holder_key = a.key if engine.status().holder == "a" else b.key

    written: list[dict[str, Any]] = []
    allow_write = [False]

    def sink(data: dict[str, Any]) -> bool:
        if not allow_write[0]:
            return False
        written.append(data)
        return True

    hub = Hub(
        engine,
        Console(tmp_path / "console.log"),
        port=0,
        web=False,
        task_sink=sink,
    )
    # Init failed to write, so the next notify still retries even at the same version.
    assert written == []
    allow_write[0] = True
    hub.notify()
    assert len(written) == 1
    assert written[0] == {"tasks": []}

    # Unchanged version does not write again.
    hub.notify()
    assert len(written) == 1

    # Opening a task advances `tasks_version` and triggers another write.
    engine.post(holder_key, "open work", tasks=[{"title": "task one", "owns": ["a.py"]}])
    hub.notify()
    assert len(written) == 2
    assert [t["id"] for t in written[1]["tasks"]] == ["T1"]


def test_file_task_sink_writes_atomically_and_reports_os_errors(tmp_path: Path) -> None:
    """`FileTaskSink` writes clean JSON files and warns on `OSError` without raising."""
    warnings: list[str] = []
    target = tmp_path / "tasks.json"
    sink = FileTaskSink(target, warnings.append)

    assert sink({"tasks": [{"id": "T1"}]}) is True
    assert json.loads(target.read_text(encoding="utf-8")) == {"tasks": [{"id": "T1"}]}
    assert not target.with_name("tasks.json.tmp").exists()
    assert warnings == []

    bad_target = tmp_path / "missing-dir" / "tasks.json"
    bad_sink = FileTaskSink(bad_target, warnings.append)
    assert bad_sink({"tasks": []}) is False
    assert len(warnings) == 1
    assert "could not write" in warnings[0]
