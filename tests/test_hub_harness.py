"""Tests for the test harness's own hub launcher.

`start_hub` starts the hub every other file in this directory talks to, so the one thing it does
beside starting a hub — retrying a port that was taken from under it — is worth a test of its own
rather than being trusted to fail loudly. It fails quietly otherwise: a hub that dies at startup
looks like a bug in whatever product code the unlucky test was exercising
(`docs/notes/meta-log.md`, item 24).
"""

from __future__ import annotations

import socket
from pathlib import Path

import conftest
import httpx
import pytest
from conftest import start_hub, stop_hub


def hold_a_port() -> socket.socket:
    """Returns a listening socket on a port nothing else can start a hub on."""
    held = socket.socket()
    held.bind(("127.0.0.1", 0))
    held.listen()
    return held


def test_a_port_taken_during_startup_is_tried_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `free_port` closes the socket before handing its number over, so a second worker can be given
    # the same port before the hub binds it. The hub refuses that port in its own start-up check,
    # whose wording is not the kernel's, and a retry that matched only the kernel's text would let
    # this exact case through as a failure (entry 431).
    held = hold_a_port()
    stolen = held.getsockname()[1]
    ports = iter([stolen, conftest.free_port()])
    monkeypatch.setattr(conftest, "free_port", lambda: next(ports))
    try:
        hub = start_hub(tmp_path)
    finally:
        held.close()
    try:
        assert hub.port != stolen
        assert httpx.get(f"{hub.base}/status", timeout=5).status_code == 200
    finally:
        stop_hub(hub)


def test_a_port_the_caller_named_is_not_retried(tmp_path: Path) -> None:
    # A caller that named its port knows something about it — a restart test aims at the port it is
    # about to free — so a clash there is the caller's fact to see, not something to paper over.
    held = hold_a_port()
    try:
        with pytest.raises(RuntimeError, match="already in use"):
            start_hub(tmp_path, port=held.getsockname()[1])
    finally:
        held.close()
