"""The ports the browser UI check hands to the hubs and browsers it starts.

The script used to take its ports from the kernel's ephemeral range by binding port 0,
the same race T383 removed for test hubs (transcript entries #7884 and #8003): between
the probe closing and the hub binding, the kernel could give that port to another
socket. These tests pin, through its public port helper only, that its ports come from
below that range and outside the test hubs' band, that a whole band is handed out before
any port repeats, that a port in use is passed over, and that the helper refuses when
the kernel's range reaches into its band.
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
    """Imports the UI check script as a module, without running its browser checks.

    Returns:
        The loaded module, also registered in `sys.modules` under its own name so the
        script's dataclasses resolve their annotations.
    """
    spec = importlib.util.spec_from_file_location("ui_check_ports", _SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


ui_check = _load_ui_check()


def _one_round() -> list[int]:
    """Returns the ports handed out up to, not including, the first one repeated."""
    seen: list[int] = []
    while True:
        port = ui_check.free_port()
        if port in seen:
            assert port == seen[0], "a port came back before the band was gone round"
            return seen
        seen.append(port)


def test_a_whole_band_comes_out_before_any_port_repeats() -> None:
    ports = _one_round()
    assert len(ports) > 500
    assert len(set(ports)) == len(ports)


def test_ui_check_ports_stay_below_the_kernels_ephemeral_range() -> None:
    low, _high = ephemeral_range()
    assert max(_one_round()) < low


def test_ui_check_ports_never_meet_a_test_hubs_port() -> None:
    test_ports = set().union(
        *(set(port_slice(w)) for w in ("", *(f"gw{i}" for i in range(64))))
    )
    assert not set(_one_round()) & test_ports


def test_ui_check_skips_a_port_already_in_use() -> None:
    """A port another process listens on is passed over for a whole round."""
    taken = socket.socket()
    try:
        taken.bind(("127.0.0.1", ui_check.free_port()))
        taken.listen()
        held = taken.getsockname()[1]
        assert held not in _one_round()
    finally:
        taken.close()


@pytest.mark.parametrize("low", [1024, 19000, 19500, 19999])
def test_ui_check_refuses_when_the_kernel_range_reaches_its_band(
    monkeypatch: pytest.MonkeyPatch, low: int
) -> None:
    monkeypatch.setattr(ui_check, "ephemeral_range", lambda: (low, 60999))
    with pytest.raises(RuntimeError):
        ui_check.free_port()


def test_ui_check_accepts_a_kernel_range_that_starts_just_above_its_band(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The test hubs' band starts where this one ends, and the kernel's may too."""
    band = _one_round()
    monkeypatch.setattr(ui_check, "ephemeral_range", lambda: (max(band) + 1, 60999))
    assert ui_check.free_port() in band
