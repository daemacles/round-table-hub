"""The ports test hubs listen on, and what a failed restart reports.

The T380 land run failed when a test's hub restarted and never came back
(transcript entry #7884). Test hubs took their ports from the kernel's ephemeral
range, the same range the kernel picks from for every outbound connection and for
other workers' port searches, so in the second a restarting hub had its port closed
another socket could take it, and the restarted hub exited with "already in use".
The failure then showed only the console, which held no reason. These tests pin
both halves: ports come from outside that range, in slices no two workers share,
and a restart that cannot start names its reason.
"""

import socket
import time
from pathlib import Path

import pytest
from conftest import (
    ephemeral_range,
    free_port,
    port_slice,
    start_hub,
    stop_hub,
    wait_until_restarted,
)


def test_hub_ports_stay_below_the_kernels_ephemeral_range() -> None:
    low, _high = ephemeral_range()
    for worker in ("", "gw0", "gw7", "gw11", "gw99"):
        ports = port_slice(worker)
        assert ports.stop <= low, worker
    port = free_port()
    assert port < low


def test_each_worker_has_its_own_slice() -> None:
    slices = [set(port_slice(w)) for w in ("", *(f"gw{i}" for i in range(16)))]
    for i, one in enumerate(slices):
        for other in slices[i + 1 :]:
            assert not one & other


def test_a_worker_does_not_hand_out_a_port_twice_in_a_row() -> None:
    first, second = free_port(), free_port()
    assert first != second


def test_a_restart_that_loses_its_port_says_why(tmp_path: Path) -> None:
    """The scenario of #7884: another socket takes the port while the hub restarts."""
    hub = start_hub(tmp_path)
    thief = None
    try:
        hub.human("/restart")
        deadline = time.monotonic() + 5
        while thief is None and time.monotonic() < deadline:
            sock = socket.socket()
            try:
                sock.bind(("127.0.0.1", hub.port))
                sock.listen()
                thief = sock
            except OSError:
                sock.close()
                time.sleep(0.005)
        assert thief is not None, "the restarting hub never let its port go"
        with pytest.raises(RuntimeError, match="already in use"):
            wait_until_restarted(hub, timeout_s=10)
        assert hub.proc.poll() is not None
    finally:
        if thief is not None:
            thief.close()
        stop_hub(hub)
