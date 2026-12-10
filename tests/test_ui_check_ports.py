"""The ports `scripts/ui_check.py` hands to the hubs and browsers it starts.

The script took its ports from the kernel's ephemeral range by binding port 0, the
same race T383 removed for test hubs (transcript entries #7884 and #8003): between the
probe closing and the hub binding, the kernel could give that port to another socket.
These tests pin that its ports come from below that range, outside the test hubs' band,
and that it never hands out a port something is already listening on.
"""

from __future__ import annotations

import importlib.util
import socket
import sys
from pathlib import Path

import pytest
from conftest import ephemeral_range, port_slice

_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "ui_check.py"


def _load_ui_check():
    spec = importlib.util.spec_from_file_location("ui_check_ports", _SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


ui_check = _load_ui_check()


def test_ui_check_ports_stay_below_the_kernels_ephemeral_range() -> None:
    low, _high = ephemeral_range()
    for _ in range(20):
        assert ui_check.free_port() < low


def test_ui_check_ports_never_meet_a_test_hubs_port() -> None:
    test_ports = set().union(
        *(set(port_slice(w)) for w in ("", *(f"gw{i}" for i in range(64))))
    )
    for _ in range(20):
        assert ui_check.free_port() not in test_ports


def test_ui_check_does_not_hand_out_a_port_twice_in_a_row() -> None:
    assert ui_check.free_port() != ui_check.free_port()


def test_ui_check_skips_a_port_already_in_use() -> None:
    """A port another process listens on is passed over, not handed out."""
    taken = socket.socket()
    try:
        taken.bind(("127.0.0.1", ui_check.free_port()))
        taken.listen()
        held = taken.getsockname()[1]
        ui_check._port_cursor = ui_check._PORT_BAND.index(held)
        assert ui_check.free_port() != held
    finally:
        taken.close()


def test_ui_check_refuses_when_the_kernel_range_reaches_its_band(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ui_check, "ephemeral_range", lambda: (19500, 60999))
    with pytest.raises(RuntimeError, match="ephemeral range"):
        ui_check.free_port()
