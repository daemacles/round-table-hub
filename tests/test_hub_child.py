"""Tests for the throwaway-hub helper that check scripts start their private hub with.

Invariants: a hub started by `start_hub` does not outlive a launcher killed with SIGKILL,
which skips every cleanup the launcher wrote (transcript entry 3288); `stop_hub` ends the
hub; and the hub's process ID is printed so a leak would name its launcher.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import hub_child

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="the parent-death signal is Linux-only"
)


def _alive(pid: int) -> bool:
    """Whether a process with this ID exists and has not been reaped as a zombie."""
    try:
        state = Path(f"/proc/{pid}/stat").read_text().split(")")[-1].split()[0]
    except OSError:
        return False
    return state != "Z"


def _wait_until(predicate, timeout_s: float) -> bool:
    """Polls `predicate` every 0.05 s until it is true or `timeout_s` seconds pass."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()


def test_a_hub_dies_with_a_launcher_killed_hard(tmp_path: Path) -> None:
    """The launcher starts a hub, reports its ID, then SIGKILLs itself; the hub follows."""
    launcher = tmp_path / "launcher.py"
    launcher.write_text(
        textwrap.dedent(
            f"""
            import os, signal, subprocess, sys, time
            sys.path.insert(0, {str(SCRIPTS_DIR)!r})
            from hub_child import start_hub
            # The hub must not hold the launcher's output pipes, or a hub that survives
            # keeps `subprocess.run` below waiting for them to close.
            hub = start_hub(
                ["--port", "0", "--transcript-dir", {str(tmp_path / "t")!r}],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            print(hub.pid, flush=True)
            time.sleep(1.5)
            os.kill(os.getpid(), signal.SIGKILL)
            """
        )
    )
    run = subprocess.run(
        [sys.executable, str(launcher)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert run.returncode == -9
    hub_pid = int(run.stdout.split()[0])
    try:
        assert f"started hub pid {hub_pid}" in run.stderr
        assert _wait_until(lambda: not _alive(hub_pid), 10), (
            f"hub {hub_pid} outlived its launcher"
        )
    finally:
        # A failing run must not leave the very leak it reports.
        if _alive(hub_pid):
            os.kill(hub_pid, signal.SIGKILL)


def test_stop_hub_ends_a_running_hub(tmp_path: Path) -> None:
    hub = hub_child.start_hub(
        ["--port", "0", "--transcript-dir", str(tmp_path / "t")],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        time.sleep(1.0)
        assert hub.poll() is None
    finally:
        hub_child.stop_hub(hub, wait_s=10)
    assert hub.poll() is not None
    assert not _alive(hub.pid)
    # A second stop of an exited hub is harmless.
    hub_child.stop_hub(hub)
