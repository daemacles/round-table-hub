#!/usr/bin/env python3
"""Notices a round-table seat that has stopped polling, and brings it back without a human.

A seat whose harness stops calling the hub stalls the table until someone restarts it, and
overnight nobody is there to (Jim, transcript entry 3163). This script, run by another seat
or from a terminal, reads the hub's status, and when the watched seat has been silent too
long it walks a recovery ladder from cheapest to dearest: restart the seat's model server
if it is down, start the harness's background service if it is down, then send the seat's
session one prompt telling it to rejoin and catch up. It never kills a process, so a seat
cannot be taken down by its own watchdog (Jim, transcript entry 3176).

Machine-specific settings, such as folders and the model profile, come from a git-ignored
`scripts/seat_watchdog.local.toml`; `scripts/seat_watchdog.example.toml` shows its shape
(AGENTS.md, "Portable files").

Usage:
    python3 scripts/seat_watchdog.py --once            # one check, then exit
    python3 scripts/seat_watchdog.py                   # check every interval, forever
    python3 scripts/seat_watchdog.py --once --dry-run  # say what it would do, do nothing

Exit codes for `--once`: 0 the seat is healthy or was recovered, 1 a recovery step failed,
2 the hub or the settings could not be read.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

# The prompt sent to a stalled seat. It names every step, because the seat wakes with no
# memory of why it stopped and the hub's join reply alone does not tell it to catch up.
REJOIN_PROMPT = (
    "You stopped polling the round-table hub, and a watchdog has woken you. "
    "Call join again with your usual seat name, read the transcript since your last entry "
    "with read_transcript, then keep calling wait_for_turn until it says the session has "
    "ended. Do not end your session while the hub is running."
)


@dataclass(frozen=True)
class Settings:
    """Where the watched seat lives and how patient to be with it.

    Attributes:
        hub_url: Base address of the hub, such as `http://localhost:8765`.
        seat: The watched seat's name as the roster spells it.
        stale_after_s: Seconds of silence, in seconds since the seat's last hub call,
            after which a seat in rotation and not heads down counts as stalled.
        interval_s: Seconds between checks when running continuously.
        cooldown_s: Seconds to wait after a recovery before trying another one, so a
            seat that is slow to rejoin is not prompted again and again.
        model_health_url: Address that answers 200 while the seat's model server is up;
            empty to skip the model check.
        model_start: Command that starts the model server, run in `model_dir`.
        model_dir: Folder `model_start` runs in.
        harness_dir: Folder the seat's harness runs in; its sessions are listed there.
        session: The seat's harness session to prompt; empty to use the newest one.
        harness_path: Folders put first on `PATH` for every harness command, relative to
            `harness_dir` unless absolute, such as the seat's own command shims.
        harness_env: Extra environment variables for every harness command, such as the
            seat's name; the harness's background service inherits them when started.
        log_path: File each check and action is appended to, one JSON object per line.
    """

    hub_url: str
    seat: str
    stale_after_s: float = 1200.0
    interval_s: float = 120.0
    cooldown_s: float = 900.0
    model_health_url: str = ""
    model_start: tuple[str, ...] = ()
    model_dir: str = ""
    harness_dir: str = ""
    session: str = ""
    harness_path: tuple[str, ...] = ()
    harness_env: dict[str, str] = field(default_factory=dict)
    log_path: str = ".seat-watchdog.jsonl"


@dataclass
class Effects:
    """The outside world the watchdog touches, replaceable in tests.

    Attributes:
        get_json: Fetches a URL and returns its parsed JSON body; raises on failure.
        http_ok: Says whether a URL answers with status 200 within a few seconds.
        run: Runs a command in a folder with the given environment, or the watchdog's own
            when `None`, and returns its exit status and output.
        spawn: Starts a long-running command in a folder without waiting for it.
        now: Current time in Unix-epoch seconds.
        log: Receives one record per check or action.
    """

    get_json: Callable[[str], dict]
    http_ok: Callable[[str], bool]
    run: Callable[[Sequence[str], str, Mapping[str, str] | None], tuple[int, str]]
    spawn: Callable[[Sequence[str], str], None]
    now: Callable[[], float]
    log: Callable[[dict], None]
    actions: list[str] = field(default_factory=list)


def _parse_ts(text: str | None) -> float | None:
    """Converts the hub's `2026-12-06T14:47:31.843Z` timestamps to epoch seconds."""
    if not text:
        return None
    return datetime.fromisoformat(text).astimezone(UTC).timestamp()


def stall_reason(
    status: dict, seat: str, now: float, stale_after_s: float
) -> str | None:
    """Decides from the hub's status whether a seat has stalled.

    Args:
        status: The parsed body of the hub's `GET /status`.
        seat: The seat to judge.
        now: Current time, in Unix-epoch seconds.
        stale_after_s: Seconds of silence that count as a stall.

    Returns:
        A short reason when the seat has stalled, or `None` when it is healthy, heads
        down, out of rotation, or the session has ended.
    """
    if status.get("state") == "ended":
        return None
    entry = next((r for r in status.get("roster", []) if r.get("name") == seat), None)
    if entry is None:
        return f"{seat} is not on the roster"
    if not entry.get("in_rotation", False) or entry.get("leaving", False):
        return None
    heads_down = _parse_ts(entry.get("heads_down_until"))
    if heads_down is not None and heads_down > now:
        return None
    last = _parse_ts(entry.get("last_seen"))
    if last is None:
        return f"{seat} has never called the hub"
    silent = now - last
    if silent > stale_after_s:
        return f"{seat} silent for {int(silent)} s"
    return None


def newest_session(listing: str) -> str:
    """Returns the first session ID in `opencode session list` output, or empty text."""
    for line in listing.splitlines():
        head = line.split("\t", 1)[0].strip()
        if head.startswith("ses_"):
            return head
    return ""


def harness_environment(settings: Settings, base: Mapping[str, str]) -> dict[str, str]:
    """Builds the environment the seat's harness commands run in.

    The harness's background service inherits the environment of whoever starts it, so a
    service the watchdog starts must carry the seat's own settings, not the watchdog's.

    Args:
        settings: Supplies the seat's extra `PATH` folders and variables.
        base: The environment to start from, normally the watchdog's own.

    Returns:
        A copy of `base` with the seat's folders first on `PATH` and its variables set.
    """
    env = dict(base)
    env.update(settings.harness_env)
    if settings.harness_path:
        root = Path(settings.harness_dir)
        first = [str(root / p) for p in settings.harness_path]
        env["PATH"] = os.pathsep.join([*first, env.get("PATH", "")])
    return env


def recover(settings: Settings, fx: Effects, dry_run: bool) -> bool:
    """Walks the recovery ladder once, cheapest step first.

    Args:
        settings: Where the seat's model server and harness live.
        fx: The outside world.
        dry_run: Record each step the ladder would take, and take none.

    Returns:
        True when every step that was needed succeeded.

    Side effects:
        May start the model server, start the harness's background service, and send
        the seat's session one prompt. Each step is recorded through `fx.log` and
        appended to `fx.actions`.
    """
    ok = True
    env = harness_environment(settings, os.environ)

    def act(name: str, step: Callable[[], bool]) -> None:
        nonlocal ok
        fx.actions.append(name)
        if dry_run:
            fx.log({"action": name, "dry_run": True})
            return
        done = step()
        fx.log({"action": name, "ok": done})
        ok = ok and done

    if settings.model_health_url and not fx.http_ok(settings.model_health_url):

        def start_model() -> bool:
            fx.spawn(settings.model_start, settings.model_dir)
            # The model takes a while to load; wait for health before prompting the seat.
            for _ in range(60):
                if fx.http_ok(settings.model_health_url):
                    return True
                time.sleep(5)
            return False

        act("start model server", start_model)

    code, _ = fx.run(["opencode", "service", "status"], settings.harness_dir, env)
    if code != 0:
        act(
            "start harness service",
            lambda: (
                fx.run(["opencode", "service", "start"], settings.harness_dir, env)[0]
                == 0
            ),
        )

    def prompt_seat() -> bool:
        session = settings.session
        if not session:
            _, listing = fx.run(
                ["opencode", "session", "list"], settings.harness_dir, env
            )
            session = newest_session(listing)
        if not session:
            return False
        code, _ = fx.run(
            ["opencode", "run", "--session", session, "--auto", REJOIN_PROMPT],
            settings.harness_dir,
            env,
        )
        return code == 0

    act("prompt seat to rejoin", prompt_seat)
    return ok


def check_once(
    settings: Settings, fx: Effects, dry_run: bool, last_recovery: float
) -> tuple[int, float]:
    """Runs one check and, if the seat has stalled and the cooldown has passed, one recovery.

    Args:
        settings: The watchdog's settings.
        fx: The outside world.
        dry_run: Passed to `recover`.
        last_recovery: When the last recovery started, in epoch seconds; 0 for never.

    Returns:
        The exit code for this check, as the module docstring lists them, and the time of
        the latest recovery.
    """
    now = fx.now()
    try:
        status = fx.get_json(settings.hub_url.rstrip("/") + "/status")
    except (OSError, ValueError) as exc:  # A hub that is down or garbled is reported.
        fx.log({"check": "hub unreachable", "error": str(exc)})
        return 2, last_recovery
    reason = stall_reason(status, settings.seat, now, settings.stale_after_s)
    if reason is None:
        fx.log({"check": "healthy", "seat": settings.seat})
        return 0, last_recovery
    if last_recovery and now - last_recovery < settings.cooldown_s:
        fx.log({"check": "stalled, in cooldown", "reason": reason})
        return 0, last_recovery
    fx.log({"check": "stalled", "reason": reason})
    return (0 if recover(settings, fx, dry_run) else 1), now


def load_settings(path: Path, hub_url: str | None, seat: str | None) -> Settings:
    """Reads the local settings file, letting command-line values win."""
    data = tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if hub_url:
        data["hub_url"] = hub_url
    if seat:
        data["seat"] = seat
    for key in ("model_start", "harness_path"):
        if key in data:
            data[key] = tuple(data[key])
    for key in ("model_dir", "harness_dir"):
        if data.get(key):
            data[key] = str(Path(data[key]).expanduser())
    return Settings(**data)


def real_effects(log_path: str) -> Effects:
    """Builds the effects that touch the real hub, network and processes."""

    def get_json(url: str) -> dict:
        with urllib.request.urlopen(url, timeout=10) as resp:
            return json.loads(resp.read())

    def http_ok(url: str) -> bool:
        try:
            with urllib.request.urlopen(url, timeout=5) as resp:
                return resp.status == 200
        except OSError:
            return False

    def run(
        cmd: Sequence[str], cwd: str, env: Mapping[str, str] | None
    ) -> tuple[int, str]:
        # Output goes to a file, not a pipe: a command that starts a background server
        # can leave it holding an inherited pipe, and reading to its end would then hang.
        with tempfile.TemporaryFile("w+", encoding="utf-8") as out:
            done = subprocess.run(
                list(cmd),
                cwd=cwd or None,
                env=dict(env) if env is not None else None,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.STDOUT,
                timeout=600,
                check=False,
            )
            out.seek(0)
            return done.returncode, out.read()

    def spawn(cmd: Sequence[str], cwd: str) -> None:
        subprocess.Popen(
            list(cmd),
            cwd=cwd or None,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )

    def log(record: dict) -> None:
        record = {"ts": datetime.now(UTC).isoformat(timespec="seconds"), **record}
        print(json.dumps(record), flush=True)
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")

    return Effects(get_json, http_ok, run, spawn, time.time, log)


def main(argv: Sequence[str] | None = None) -> int:
    """Parses arguments and runs one check or the watch loop; returns the exit code."""
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--config", type=Path, default=here / "seat_watchdog.local.toml"
    )
    parser.add_argument("--hub")
    parser.add_argument("--seat")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        settings = load_settings(args.config, args.hub, args.seat)
    except (OSError, TypeError, tomllib.TOMLDecodeError) as exc:
        print(f"seat_watchdog: cannot read settings: {exc}", file=sys.stderr)
        return 2
    fx = real_effects(settings.log_path)
    last = 0.0
    while True:
        code, last = check_once(settings, fx, args.dry_run, last)
        if args.once:
            return code
        time.sleep(settings.interval_s)


if __name__ == "__main__":
    sys.exit(main())
