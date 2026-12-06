"""Tests for the seat watchdog: when it calls a seat stalled, and how it recovers one.

Invariants: a seat that is heads down, out of rotation, recently seen, or in an ended
session is never treated as stalled; a stalled seat gets the recovery ladder in order,
cheapest first, and only the steps it needs; a dry run takes no step; a second stall
inside the cooldown is not acted on; and an unreachable hub is reported, not acted on.
Nothing here touches a real process, network or hub.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "seat_watchdog",
    Path(__file__).resolve().parents[1] / "scripts" / "seat_watchdog.py",
)
wd = importlib.util.module_from_spec(_SPEC)
sys.modules["seat_watchdog"] = wd
_SPEC.loader.exec_module(wd)

NOW = 1_800_000_000.0


def _iso(epoch: float) -> str:
    """Formats epoch seconds the way the hub's status does."""
    from datetime import UTC, datetime

    return (
        datetime.fromtimestamp(epoch, UTC)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def _status(last_seen_ago: float, **seat: object) -> dict:
    """A hub status whose one seat, `Q`, was last seen `last_seen_ago` seconds before NOW."""
    entry = {
        "name": "Q",
        "in_rotation": True,
        "leaving": False,
        "last_seen": _iso(NOW - last_seen_ago),
        "heads_down_until": None,
    }
    entry.update(seat)
    return {"state": "running", "roster": [entry]}


class World:
    """Stub effects that record every command instead of running it."""

    def __init__(
        self, status: dict, model_up: bool = True, service_up: bool = True
    ) -> None:
        self.status = status
        self.model_up = model_up
        self.service_up = service_up
        self.commands: list[list[str]] = []
        self.spawned: list[list[str]] = []
        self.records: list[dict] = []
        self.envs: list[object] = []

    def effects(self) -> wd.Effects:
        """Builds an `Effects` bound to this world."""

        def get_json(url: str) -> dict:
            if self.status is None:
                raise OSError("connection refused")
            return self.status

        def run(cmd, cwd, env):
            self.commands.append(list(cmd))
            self.envs.append(env)
            if cmd[:3] == ["opencode", "service", "status"]:
                return (0 if self.service_up else 1), ""
            if cmd[:3] == ["opencode", "session", "list"]:
                return 0, "ses_newest\tTitle\tdate\nses_older\tOld\tdate\n"
            return 0, ""

        def spawn(cmd, cwd):
            self.spawned.append(list(cmd))
            self.model_up = True

        return wd.Effects(
            get_json=get_json,
            http_ok=lambda url: self.model_up,
            run=run,
            spawn=spawn,
            now=lambda: NOW,
            log=self.records.append,
        )


SETTINGS = wd.Settings(
    hub_url="http://hub",
    seat="Q",
    stale_after_s=1200,
    cooldown_s=900,
    model_health_url="http://model/health",
    model_start=("start-model",),
)


def test_healthy_heads_down_out_of_rotation_and_ended_are_not_stalls() -> None:
    assert wd.stall_reason(_status(60), "Q", NOW, 1200) is None
    assert (
        wd.stall_reason(_status(5000, heads_down_until=_iso(NOW + 60)), "Q", NOW, 1200)
        is None
    )
    assert wd.stall_reason(_status(5000, in_rotation=False), "Q", NOW, 1200) is None
    ended = _status(5000)
    ended["state"] = "ended"
    assert wd.stall_reason(ended, "Q", NOW, 1200) is None
    # A lapsed heads-down lease no longer shields a silent seat.
    lapsed = _status(5000, heads_down_until=_iso(NOW - 60))
    assert wd.stall_reason(lapsed, "Q", NOW, 1200) == "Q silent for 5000 s"


def test_a_stalled_seat_with_everything_up_is_only_prompted() -> None:
    world = World(_status(5000))
    code, _ = wd.check_once(SETTINGS, world.effects(), dry_run=False, last_recovery=0)
    assert code == 0
    assert world.spawned == []
    prompts = [c for c in world.commands if c[:2] == ["opencode", "run"]]
    assert len(prompts) == 1
    assert prompts[0][2:4] == ["--session", "ses_newest"]


def test_the_ladder_restarts_what_is_down_in_order() -> None:
    world = World(_status(5000), model_up=False, service_up=False)
    fx = world.effects()
    wd.check_once(SETTINGS, fx, dry_run=False, last_recovery=0)
    assert fx.actions == [
        "start model server",
        "start harness service",
        "prompt seat to rejoin",
    ]
    assert world.spawned == [["start-model"]]


def test_a_dry_run_takes_no_step() -> None:
    world = World(_status(5000), model_up=False, service_up=False)
    fx = world.effects()
    wd.check_once(SETTINGS, fx, dry_run=True, last_recovery=0)
    assert len(fx.actions) == 3
    assert world.spawned == []
    assert not [c for c in world.commands if c[:2] == ["opencode", "run"]]
    assert not [c for c in world.commands if c[:3] == ["opencode", "service", "start"]]


def test_a_second_stall_inside_the_cooldown_is_left_alone() -> None:
    world = World(_status(5000))
    code, last = wd.check_once(
        SETTINGS, world.effects(), dry_run=False, last_recovery=NOW - 60
    )
    assert code == 0 and last == NOW - 60
    assert not [c for c in world.commands if c[:2] == ["opencode", "run"]]


def test_an_unreachable_hub_is_reported_not_acted_on() -> None:
    world = World(None)
    code, _ = wd.check_once(SETTINGS, world.effects(), dry_run=False, last_recovery=0)
    assert code == 2
    assert world.commands == [] and world.spawned == []


def test_harness_commands_carry_the_seats_environment() -> None:
    """A harness service the watchdog starts inherits the seat's settings, not its own."""
    settings = wd.Settings(
        hub_url="http://hub",
        seat="Q",
        harness_dir="/seat",
        harness_path=("scripts/shims",),
        harness_env={"ROUNDTABLE_SEAT": "Q"},
    )
    env = wd.harness_environment(settings, {"PATH": "/usr/bin", "HOME": "/h"})
    assert env["PATH"] == "/seat/scripts/shims:/usr/bin"
    assert env["ROUNDTABLE_SEAT"] == "Q" and env["HOME"] == "/h"

    world = World(_status(5000), service_up=False)
    wd.check_once(settings, world.effects(), dry_run=False, last_recovery=0)
    starts = [
        e
        for c, e in zip(world.commands, world.envs, strict=True)
        if c[1:3] == ["service", "start"]
    ]
    assert len(starts) == 1 and starts[0]["ROUNDTABLE_SEAT"] == "Q"
    assert starts[0]["PATH"].startswith("/seat/scripts/shims")
