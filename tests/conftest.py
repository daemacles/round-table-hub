"""Shared fixtures for the end-to-end tests: a real hub process and scripted mock clients.

Each test that asks for `hub` gets a fresh `roundtable-hub` subprocess on a free port, writing
to a temporary transcript directory, with short limits so timeouts and holds complete in
seconds. Mock agents talk to it through the MCP SDK's own client; the mock human uses the
plain HTTP routes, as the real human client does.
"""

import asyncio
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Self

import httpx
import pytest
from mcp import Client

from roundtable.restart_vote import REPO_ENV


@pytest.fixture(autouse=True)
def _no_inherited_hub_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Removes every hub setting the launching shell passed in, before each test.

    A seat runs pytest from a harness that may set shim, seat, hub-address or
    merge-repository variables. Left in place they change what the code under test
    does, so a suite could pass or fail depending on who launched it. A test that
    needs one of them sets it itself with `monkeypatch.setenv`.

    Args:
        monkeypatch: Restores the removed variables when the test ends.
    """
    for name in [n for n in os.environ if n.startswith("ROUNDTABLE_")]:
        monkeypatch.delenv(name)


@pytest.fixture
def anyio_backend() -> str:
    """Runs async tests on asyncio, the loop the hub itself uses."""
    return "asyncio"


def empty_repo(path: Path) -> Path:
    """Makes an empty git repository whose merge lock no `land.sh` run holds.

    Args:
        path: Directory to create and initialise. A directory that already holds a
            repository is fine: the port-retry loop and a hub restarted in place both
            come back through here with the same path, and `git init` reinitialises.

    Returns:
        The same path, so a caller can use it inline.

    Raises:
        subprocess.CalledProcessError: `git init` failed.
    """
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    return path


# Test hubs take ports from a fixed band below the kernel's ephemeral range. A port the
# kernel picks for `bind(0)` or for an outbound connection comes from that range, so a hub
# port taken from it could be handed to another socket in the second a restarting hub has
# it closed, and the restarted hub then exits with "already in use" (transcript entry
# #7884, `tests/test_test_ports.py`). Each xdist worker gets its own slice of the band, so
# two workers never hand out the same port either.
_PORT_BAND_START = 20000
_PORT_SLICE = 400
# Where each worker's search resumes, so a port is handed out again only after the
# worker has gone round its whole slice.
_port_cursor = 0


def ephemeral_range() -> tuple[int, int]:
    """Returns the first and last port the kernel picks from for sockets that name none.

    Linux publishes its range; elsewhere this assumes the IANA dynamic range, 49152 to
    65535, which macOS and Windows use.
    """
    try:
        low, high = Path("/proc/sys/net/ipv4/ip_local_port_range").read_text().split()
        return int(low), int(high)
    except (OSError, ValueError):
        return 49152, 65535


def port_slice(worker: str) -> range:
    """Returns the ports one pytest process may hand to the hubs it starts.

    Args:
        worker: The xdist worker id, such as `gw3`, or empty text for a run without
            xdist.

    Returns:
        A slice of the test band that no other worker's slice overlaps and that ends
        below the kernel's ephemeral range.
    """
    slices = (ephemeral_range()[0] - _PORT_BAND_START) // _PORT_SLICE
    index = int(worker[2:]) + 1 if worker[:2] == "gw" and worker[2:].isdigit() else 0
    start = _PORT_BAND_START + (index % slices) * _PORT_SLICE
    return range(start, start + _PORT_SLICE)


def free_port() -> int:
    """Returns a TCP port on 127.0.0.1 that nothing is listening on right now.

    The port comes from this worker's slice of the test band, so neither the kernel nor
    another worker will hand it to a different socket while a test's hub restarts.

    Raises:
        RuntimeError: Every port in the slice is in use.
    """
    global _port_cursor
    ports = port_slice(os.environ.get("PYTEST_XDIST_WORKER", ""))
    for step in range(len(ports)):
        port = ports[(_port_cursor + step) % len(ports)]
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                continue
        _port_cursor = (_port_cursor + step + 1) % len(ports)
        return port
    raise RuntimeError(f"every port from {ports.start} to {ports.stop - 1} is in use")


@dataclass
class HubProcess:
    """A running hub subprocess and how to reach it.

    Attributes:
        proc: The process; its standard output and error are captured to files.
        port: Where it listens.
        transcript_dir: Its transcript directory.
        out_path: Captured console output.
        err_path: Captured warnings and errors.
    """

    proc: subprocess.Popen[bytes]
    port: int
    transcript_dir: Path
    out_path: Path
    err_path: Path
    args: list[str] = field(default_factory=list)

    @property
    def url(self) -> str:
        """The MCP endpoint agents register."""
        return f"http://127.0.0.1:{self.port}/mcp"

    @property
    def base(self) -> str:
        """The base URL of the human routes."""
        return f"http://127.0.0.1:{self.port}"

    def transcript_path(self) -> Path:
        """Returns the session file this hub writes."""
        (path,) = self.transcript_dir.glob("*.jsonl")
        return path

    def lines(self) -> list[dict]:
        """Returns every transcript line, parsed."""
        return [
            json.loads(line) for line in self.transcript_path().read_text().splitlines()
        ]

    def human(self, line: str) -> dict:
        """Sends one line as the human and returns the hub's reply."""
        return httpx.post(
            f"{self.base}/human/line", json={"line": line}, timeout=10
        ).json()

    def status(self) -> dict:
        """Returns the hub's status snapshot."""
        return httpx.get(f"{self.base}/status", timeout=10).json()

    def console(self) -> str:
        """Returns everything the hub has printed so far."""
        return self.out_path.read_text()


def start_hub(
    tmp_path: Path, *extra: str, port: int | None = None, name: str = "hub"
) -> HubProcess:
    """Launches a hub subprocess and waits until it answers.

    A port chosen here is tried up to three times, because `free_port` cannot hold what it found:
    see the note in the loop. A port the caller named is used once, since a clash there is the
    caller's fact to see.

    Args:
        tmp_path: Directory for the transcripts and captured output.
        extra: Additional command-line flags.
        port: Port to use; a free one when `None`.
        name: Prefix for the captured-output file names, so restarts do not overwrite.

    Raises:
        RuntimeError: The hub exited or did not answer within ten seconds.
    """
    attempts = 1 if port is not None else 3
    failure: RuntimeError | None = None
    for _ in range(attempts):
        try:
            return _start_hub_once(tmp_path, port or free_port(), extra, name)
        except RuntimeError as exc:
            # Only a port that was taken from under us is worth another try; anything else the hub
            # died of is the real failure and saying so twice would only bury it. Two texts mean the
            # same port is gone: the hub's own check before it binds, and the kernel's when the bind
            # itself loses the race, so the match ignores case and capitalisation.
            if "already in use" not in str(exc).lower():
                raise
            failure = exc
    assert failure is not None
    raise RuntimeError(f"no free port could be claimed for the hub: {failure}")


def _own_session(tdir: Path) -> str | None:
    """Returns the session id our hub would report, read from its own transcript file.

    `/status` answers with the timestamp of the transcript's first entry, and the
    transcript directory is unique per test, so that timestamp identifies our hub:
    a foreign hub on the same port reports its own session from its own directory.
    Returns None while the file is missing, empty, or its first line is still being
    written, which the readiness loop treats as 'not answering yet'.
    """
    files = sorted(tdir.glob("*.jsonl"), reverse=True)
    if not files:
        return None
    try:
        with files[0].open() as file:
            first = file.readline()
        return json.loads(first)["ts"] if first else None
    except (OSError, ValueError, KeyError):
        return None


def _answers_as_ours(body: object, tdir: Path) -> bool:
    """True when a `/status` payload identifies our hub: its session is our transcript's.

    False for a missing or empty transcript (we are not up yet), a body that is
    not a JSON object, a body without a session, and any other session id.
    """
    expected = _own_session(tdir)
    return (
        expected is not None
        and isinstance(body, dict)
        and body.get("session") == expected
    )


def _start_hub_once(
    tmp_path: Path, port: int, extra: tuple[str, ...], name: str
) -> HubProcess:
    """Launches one hub subprocess on one port and waits until it answers."""
    tdir = tmp_path / "transcripts"
    out_path, err_path = tmp_path / f"{name}.out", tmp_path / f"{name}.err"
    args = [
        sys.executable,
        "-m",
        "roundtable.cli",
        "--port",
        str(port),
        "--transcript-dir",
        str(tdir),
        # Seat order, so scripted agents know who speaks first; tests of the random order
        # pass the flag again to turn it on.
        "--random-first",
        "off",
        *extra,
    ]
    # PYTHONFAULTHANDLER lets `kill -SIGABRT <pid>` on a wedged hub print its thread stacks
    # into the captured .err file; the hub is a separate process, so pytest's own
    # faulthandler_timeout in the gate cannot reach it (transcript of 2026-12-03, entry 540).
    env = {**os.environ, "PYTHONFAULTHANDLER": "1"}
    # A hub with no repository named watches the folder it was started from, and under
    # `land.sh` that folder's merge lock is held, so a test that proposes a restart is
    # refused with "A merge is running" and fails only when something is being landed
    # (transcript entry 2333). A test that names a repository keeps its own: this is a
    # default for the child process, not an override of the caller's environment.
    env.setdefault(REPO_ENV, str(empty_repo(tmp_path / "hub-repo")))
    proc = subprocess.Popen(
        args, stdout=out_path.open("wb"), stderr=err_path.open("wb"), env=env
    )
    hub = HubProcess(proc, port, tdir, out_path, err_path, args)
    deadline = time.monotonic() + 10
    seen: object = None
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"hub exited: {err_path.read_text()}")
        # Two tests that pick the same port in the bind race used to accept whichever hub
        # answered `/status`: the loser's agents joined the winner's session, and the loser
        # hung on a pause the winner's seat timeouts caused (a merge gate ate seven minutes
        # on 2026-12-04 with four seats in a two-seat test). Only our own process proves the
        # port, and it proves it through the transcript: `/status` echoes the first entry's
        # timestamp of the transcript the hub has open, and the transcript directory is
        # unique per test, so the answer identifies the hub. The console's `listening:`
        # line cannot prove it: cli.py prints it before `hub.serve()` binds the port.
        try:
            body = httpx.get(f"{hub.base}/status", timeout=1).json()
            seen = body.get("session") if isinstance(body, dict) else None
            if _answers_as_ours(body, tdir):
                return hub
        except (httpx.HTTPError, ValueError):
            pass
        time.sleep(0.1)
    proc.kill()
    raise RuntimeError(
        f"hub did not start: port {port} answered with session {seen}, "
        f"never our own {_own_session(tdir)}"
    )


def stop_hub(hub: HubProcess, sig: int = signal.SIGINT) -> int:
    """Stops a hub with a signal and returns its exit status."""
    if hub.proc.poll() is None:
        hub.proc.send_signal(sig)
        try:
            return hub.proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            hub.proc.kill()
            return hub.proc.wait()
    return hub.proc.returncode


def wait_until_restarted(
    hub: HubProcess, starts: int = 2, timeout_s: float = 10
) -> None:
    """Waits until a hub that is restarting in place is up again and answering.

    A stop signal sent while the old process is still shutting down for a restart is taken by
    that process, which then starts the new one anyway; the new process never sees a signal, so
    stopping it waits out the whole stop timeout. Call this after a restart and before
    `stop_hub`, so the signal reaches the process that is actually running.

    Args:
        hub: The hub that was told to restart.
        starts: How many times the hub must have printed its listening line, counting the first
            start: two after one restart.
        timeout_s: Seconds to wait, in total, before giving up.

    Raises:
        RuntimeError: The hub exited, or was not up again within the timeout; the
            message carries the end of its error output and console.
    """
    deadline = time.monotonic() + timeout_s
    while hub.console().count("listening:") < starts:
        # A restarted hub that could not start exits at once and says why only on its
        # error stream, so that goes in the failure rather than waiting out the clock.
        exited = hub.proc.poll()
        if exited is not None or time.monotonic() > deadline:
            raise RuntimeError(
                "hub did not come back after a restart"
                f" (exit status {exited}): {hub.err_path.read_text()[-2000:]}\n"
                f"console: {hub.console()[-2000:]}"
            )
        time.sleep(0.05)
    # The listening line is printed just before the server binds, so wait for an answer too.
    while True:
        try:
            hub.status()
            return
        except httpx.HTTPError:
            if time.monotonic() > deadline:
                raise RuntimeError(
                    "hub printed its listening line but never answered"
                ) from None
            time.sleep(0.05)


@pytest.fixture
def hub(tmp_path: Path) -> Iterator[HubProcess]:
    """A fresh hub with a two-second hold and a three-second turn timeout."""
    process = start_hub(tmp_path, "--wait-hold-s", "2", "--turn-timeout-s", "3")
    yield process
    stop_hub(process)


class Agent:
    """A scripted mock agent: one MCP client connection plus the key from joining.

    Use as an async context manager, then call the tools by their methods.
    """

    def __init__(self, url: str, name: str) -> None:
        """Prepares an agent that will connect to the given MCP endpoint under a name."""
        self.client = Client(url)
        self.name = name
        self.key = ""

    async def __aenter__(self) -> Self:
        await self.client.__aenter__()
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.client.__aexit__(*exc)

    async def call(self, tool: str, **args: object) -> tuple[bool, str]:
        """Calls a tool and returns whether it succeeded and its text.

        A 30 s ceiling bounds every call. Scripted test turns answer within
        seconds, so a call silent for 30 s means the hub stopped answering; a
        loud TimeoutError then beats the silent re-wait loop that ate one merge
        gate, transcript of 2026-12-03, entries 510 and 540. A test that
        legitimately holds a wait past 30 s must raise this ceiling.
        """
        try:
            async with asyncio.timeout(30):
                result = await self.client.call_tool(tool, args)
        except TimeoutError as exc:
            raise TimeoutError(f"{self.name}: {tool} did not answer within 30 s") from exc
        return (not result.is_error), result.content[0].text

    async def join(self, description: str = "mock agent") -> str:
        """Joins under this agent's name and remembers the key."""
        ok, text = await self.call("join", name=self.name, description=description)
        assert ok, text
        self.key = re.search(r"Your key is (\S+)", text).group(1)
        return text

    async def wait(self) -> str:
        """Calls wait_for_turn once and returns its text."""
        ok, text = await self.call("wait_for_turn", key=self.key)
        assert ok, text
        return text

    async def wait_until(self, status: str, attempts: int = 10) -> str:
        """Calls wait_for_turn until its status line names the given status."""
        for _ in range(attempts):
            text = await self.wait()
            if text.startswith(f"status: {status}"):
                return text
        raise AssertionError(
            f"{self.name} never saw status {status}; last: {text[:200]}"
        )

    async def post(
        self, text: str, kind: str = "message", done: bool = False
    ) -> tuple[bool, str]:
        """Posts and returns whether it was accepted and the hub's reply."""
        return await self.call("post", key=self.key, text=text, kind=kind, done=done)
