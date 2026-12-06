"""Starts and stops a throwaway hub that cannot outlive the script that started it.

Check scripts such as `ui_check.py` and `live_acceptance.py` start a private hub for the
length of one run. A hard kill of such a script skips its cleanup, and its hub used to keep
running for hours on a random port (transcript entry 3288). The hub started here runs from
the current Python with no `uv` process between, sits in its own process group so one
signal reaches everything it spawned, and on Linux is ended by the kernel when its parent
dies.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
from collections.abc import Sequence
from typing import IO

# Runs first in the hub's own interpreter: on Linux it asks the kernel to send the hub
# SIGTERM when its parent exits, exits at once if that parent is already gone, and then runs
# the hub's command line. Doing this inside the child rather than in a `preexec_fn` keeps
# `start_hub` safe to call from a launcher that already runs threads.
_BOOT = """
import ctypes, os, runpy, signal, sys
parent = int(sys.argv.pop(1))
if sys.platform.startswith("linux"):
    ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGTERM)  # 1 is PR_SET_PDEATHSIG
    if os.getppid() != parent:
        sys.exit(1)
sys.argv[0] = "roundtable-hub"
runpy.run_module("roundtable.cli", run_name="__main__")
"""


def start_hub(
    args: Sequence[str],
    *,
    stdout: IO[bytes] | int | None = None,
    stderr: IO[bytes] | int | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.Popen[bytes]:
    """Starts a hub that ends when the calling script ends, however it ends.

    Args:
        args: Arguments for the hub's command line, such as `["--port", "8123"]`; the
            program itself is supplied here.
        stdout: Where the hub's output goes, as for `subprocess.Popen`; `None` inherits.
        stderr: Where the hub's errors go, as for `subprocess.Popen`; `None` inherits.
        env: The hub's environment; `None` inherits the caller's.

    Returns:
        The running hub process. Stop it with `stop_hub`.

    Side effects:
        Prints the hub's process ID to standard error, so a hub that does outlive its
        script still names who started it.
    """
    proc = subprocess.Popen(
        [sys.executable, "-c", _BOOT, str(os.getpid()), *args],
        stdout=stdout,
        stderr=stderr,
        env=env,
        start_new_session=True,
    )
    print(
        f"hub_child: started hub pid {proc.pid} for pid {os.getpid()}", file=sys.stderr
    )
    return proc


def stop_hub(
    proc: subprocess.Popen[bytes], sig: int = signal.SIGINT, wait_s: float = 20
) -> None:
    """Stops a hub from `start_hub` and everything it started.

    Args:
        proc: The hub process.
        sig: The first signal sent to the hub's process group; the hub saves its
            transcript on an interrupt.
        wait_s: Seconds to wait after that signal before killing the group outright.

    Side effects:
        Signals every process in the hub's group. A hub that has already exited is left
        alone.
    """
    if proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, sig)
        proc.wait(timeout=wait_s)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
    except ProcessLookupError:
        pass
