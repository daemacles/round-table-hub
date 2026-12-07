"""The hub pings the human's phone when every seat passed and no heads-down work remains.

Jim's request (transcript entry 4152): a table paused because every seat passed sits idle
until he looks, so the hub pings his phone through `kdeconnect-cli` - but not while a seat
is still heads down, since that work brings the table back by itself. He turns it on and
names the device in the web client, through `GET` and `PUT /notify`; the settings sit in
the transcript folder, outside git, so the device ID is never committed.
"""

import stat
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest
from starlette.testclient import TestClient
from test_engine import seated
from test_tasks import started

from roundtable import notify
from roundtable.console import Console
from roundtable.server import Hub

# ----- When the engine calls for a ping --------------------------------------------------------


def test_a_round_every_seat_passed_with_no_one_heads_down_calls_for_a_ping() -> None:
    engine, _stored, _clock, (a, b, c) = started(3)
    calls: list[int] = []
    engine.on_idle_pause = lambda: calls.append(1)
    for key in (a, b, c):
        engine.post(key, "", kind="pass")
    assert engine.status().state.value == "paused"
    assert calls == [1]


def test_no_ping_while_a_seat_is_heads_down() -> None:
    engine, _stored, _clock, (a, b, c) = started(3)
    calls: list[int] = []
    engine.on_idle_pause = lambda: calls.append(1)
    engine.post(
        a, "building", tasks=[{"title": "x", "owns": ["x.py"], "heads_down": True}]
    )
    engine.post(b, "", kind="pass")
    engine.post(c, "", kind="pass")
    assert engine.status().state.value == "paused"
    assert calls == []


def test_a_round_with_a_message_calls_for_no_ping() -> None:
    engine, _stored, _clock, (a, b, c) = started(3)
    calls: list[int] = []
    engine.on_idle_pause = lambda: calls.append(1)
    engine.post(a, "a finding")
    engine.post(b, "", kind="pass")
    engine.post(c, "", kind="pass")
    assert calls == []


# ----- The ping itself -------------------------------------------------------------------------


def now(job: Callable[[], None]) -> None:
    """Runs a ping attempt at once, in place of the background thread."""
    job()


def test_the_ping_runs_kdeconnect_for_the_stored_device_and_nothing_when_off(
    tmp_path: Path,
) -> None:
    path = tmp_path / notify.FILE_NAME
    ran: list[list[str]] = []

    def ok(args: list[str]) -> tuple[int, str]:
        ran.append(args)
        return 0, ""

    ping = notify.pinger(path, warn=lambda _: None, run=ok, spawn=now)
    ping()
    assert ran == []
    notify.save(path, notify.Settings(True, "abc_123"))
    ping()
    assert ran == [["kdeconnect-cli", "-d", "abc_123", "--ping-msg", "Table is paused"]]
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_a_ping_that_fails_is_logged_with_kdeconnects_error(tmp_path: Path) -> None:
    # An unreachable phone is the failure Jim hit first (entry 4289); it must not be silent.
    path = tmp_path / notify.FILE_NAME
    notify.save(path, notify.Settings(True, "abc"))
    warned: list[str] = []

    def unreachable(_args: list[str]) -> tuple[int, str]:
        return 1, "Error: No such object path '/modules/kdeconnect/devices/abc/ping'\n"

    notify.pinger(path, warned.append, run=unreachable, spawn=now)()
    assert len(warned) == 1 and "No such object path" in warned[0]


def test_a_ping_that_cannot_start_or_hangs_is_a_result_not_a_raise() -> None:
    def missing(_args: list[str]) -> tuple[int, str]:
        raise FileNotFoundError("kdeconnect-cli")

    def hangs(args: list[str]) -> tuple[int, str]:
        raise subprocess.TimeoutExpired(args, notify.PING_TIMEOUT_S)

    for run in (missing, hangs):
        result = notify.send(["kdeconnect-cli"], run)
        assert not result.ok and result.code == -1 and "kdeconnect-cli" in result.detail


def test_a_test_ping_goes_to_the_saved_device_even_when_pings_are_off(
    tmp_path: Path,
) -> None:
    path = tmp_path / notify.FILE_NAME
    ran: list[list[str]] = []

    def ok(args: list[str]) -> tuple[int, str]:
        ran.append(args)
        return 0, ""

    assert not notify.send_test(path, ok).ok
    assert ran == []
    notify.save(path, notify.Settings(False, "dev9"))
    assert notify.send_test(path, ok) == notify.PingResult(True, 0, "")
    assert ran == [["kdeconnect-cli", "-d", "dev9", "--ping-msg", "Table is paused"]]


@pytest.mark.parametrize(
    "body",
    [
        [],
        {"enabled": "yes", "device": "a"},
        {"enabled": True, "device": "a b"},
        {"enabled": True, "device": "-x"},
        {"enabled": True, "device": 3},
    ],
)
def test_settings_that_are_not_a_flag_and_a_plain_id_are_refused(body: object) -> None:
    with pytest.raises((TypeError, ValueError)):
        notify.parse(body)


# ----- The /notify routes ----------------------------------------------------------------------


def client(tmp_path: Path, notify_file: Path | None) -> tuple[TestClient, Hub]:
    """A client for a hub keeping its notify settings in `notify_file`."""
    engine, _stored, _clock, _keys = seated(2)
    hub = Hub(
        engine,
        Console(tmp_path / "console.log"),
        port=0,
        web=False,
        post_checks=[],
        notify_file=notify_file,
    )
    return TestClient(hub.mcp.streamable_http_app(host="127.0.0.1")), hub


def test_settings_round_trip_through_the_route_and_wire_the_ping(
    tmp_path: Path,
) -> None:
    http, hub = client(tmp_path, tmp_path / notify.FILE_NAME)
    assert http.get("/notify").json() == {"enabled": False, "device": ""}
    put = http.put("/notify", json={"enabled": True, "device": "dev1"})
    assert put.status_code == 200 and put.json() == {"enabled": True, "device": "dev1"}
    assert http.get("/notify").json() == {"enabled": True, "device": "dev1"}
    assert http.put("/notify", json={"enabled": 1}).status_code == 400
    assert hub.engine.on_idle_pause is not None


def test_a_hub_with_no_settings_file_has_no_route_and_never_pings(
    tmp_path: Path,
) -> None:
    http, hub = client(tmp_path, None)
    assert http.get("/notify").status_code == 404
    assert hub.engine.on_idle_pause is None
