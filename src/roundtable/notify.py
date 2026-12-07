"""Pings the human's phone when the table has paused with nothing left to wait for.

Jim follows the table from elsewhere, and a session paused because every seat passed sits
idle until he looks (transcript entry 4152). When that pause comes with no seat still
heads down, the hub can ping a phone through KDE Connect. The human turns this on and names
the device in the web client; the settings live in a file beside the transcript, which
`.gitignore` keeps out of the repository, so a device ID is never committed.

The engine decides when; this module holds the settings and runs the command. An automatic
ping runs on its own thread and its failure is logged with `kdeconnect-cli`'s error, because
a ping that cannot be sent must never stall the hub. A test ping, asked for from the web
client, waits for the command and reports its result (transcript entry 4285).
"""

import json
import os
import subprocess
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

# The settings file's name, in the transcript folder.
FILE_NAME = "notify.json"

# The text the phone shows.
MESSAGE = "Table is paused"

# Longest one ping may take, in seconds; KDE Connect answers at once when the phone is
# reachable, so a longer wait means it is stuck.
PING_TIMEOUT_S = 15


@dataclass(frozen=True)
class Settings:
    """Whether to ping, and which KDE Connect device.

    Attributes:
        enabled: Whether the hub pings at all.
        device: The KDE Connect device ID, as `kdeconnect-cli -l` lists it; empty for none.
    """

    enabled: bool = False
    device: str = ""

    def to_json(self) -> dict[str, object]:
        """Returns the settings as the `/notify` routes send them."""
        return {"enabled": self.enabled, "device": self.device}


def parse(data: object) -> Settings:
    """Returns settings from a `/notify` request body.

    Raises:
        TypeError: The body is not an object holding a boolean `enabled` and a string
            `device`.
        ValueError: The device ID holds anything but letters, digits, `_` and `-`, or
            starts with `-`.
    """
    if not isinstance(data, dict):
        raise TypeError('Send JSON: {"enabled": true, "device": "<id>"}.')
    enabled, device = data.get("enabled"), data.get("device", "")
    if not isinstance(enabled, bool) or not isinstance(device, str):
        raise TypeError("`enabled` must be true or false and `device` a string.")
    device = device.strip()
    # Passed to a command as one argument, never through a shell; the check keeps a typo
    # from reaching kdeconnect-cli as something it would read as an option.
    if device and not all(c.isalnum() or c in "_-" for c in device):
        raise ValueError("A device ID holds only letters, digits, `_` and `-`.")
    if device.startswith("-"):
        raise ValueError("A device ID cannot start with `-`.")
    return Settings(enabled, device)


def load(path: Path) -> Settings:
    """Returns the stored settings; a missing or unreadable file means off."""
    try:
        return parse(json.loads(path.read_text(encoding="utf-8")))
    except OSError, ValueError, TypeError:
        return Settings()


def save(path: Path, settings: Settings) -> None:
    """Stores the settings, readable by the owner only.

    Raises:
        OSError: The folder cannot be written.
    """
    temp = path.with_name(path.name + ".tmp")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(settings.to_json(), fh)
    os.replace(temp, path)


def command(settings: Settings) -> list[str] | None:
    """Returns the ping command for these settings, or `None` when no ping is due."""
    if not settings.enabled or not settings.device:
        return None
    return ["kdeconnect-cli", "-d", settings.device, "--ping-msg", MESSAGE]


@dataclass(frozen=True)
class PingResult:
    """What one ping attempt did.

    Attributes:
        ok: Whether `kdeconnect-cli` ran and exited 0.
        code: Its exit status; -1 when it could not run or ran out of time.
        detail: Its last line of error output, or why it could not run; empty on success.
    """

    ok: bool
    code: int
    detail: str

    def to_json(self) -> dict[str, object]:
        """Returns the result as `POST /notify/test` sends it."""
        return {"ok": self.ok, "code": self.code, "detail": self.detail}


# A runner takes the command and returns its exit status and error output; injected so a
# test needs no KDE Connect.
Runner = Callable[[list[str]], tuple[int, str]]


def _run(args: list[str]) -> tuple[int, str]:
    """Runs a command to completion within `PING_TIMEOUT_S` and returns status and stderr."""
    done = subprocess.run(
        args, capture_output=True, text=True, timeout=PING_TIMEOUT_S, check=False
    )
    return done.returncode, done.stderr


def send(args: list[str], run: Runner | None = None) -> PingResult:
    """Runs one ping command and reports what happened; never raises.

    Args:
        args: The command, as `command` builds it.
        run: Runs it; `None` runs it for real, waiting at most `PING_TIMEOUT_S`.
    """
    try:
        code, err = (run or _run)(args)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return PingResult(False, -1, f"could not run kdeconnect-cli: {exc}")
    lines = err.strip().splitlines()
    detail = "" if code == 0 else (lines[-1] if lines else f"exit {code}")
    return PingResult(code == 0, code, detail)


def send_test(path: Path, run: Runner | None = None) -> PingResult:
    """Sends one ping now to the stored device, whether or not pings are enabled.

    Args:
        path: The settings file.
        run: As for `send`.

    Returns:
        The attempt's result; with no device stored, a failed result saying so, and nothing
        is run.
    """
    device = load(path).device
    if not device:
        return PingResult(False, -1, "No device ID is saved; save one first.")
    return send(command(Settings(True, device)) or [], run)


def pinger(
    path: Path,
    warn: Callable[[str], None],
    run: Runner | None = None,
    spawn: Callable[[Callable[[], None]], None] | None = None,
) -> Callable[[], None]:
    """Returns the callback the engine calls when the table pauses idle.

    Args:
        path: The settings file, read on every call so a change in the web client applies
            to the next pause without a restart.
        warn: Where a ping that fails is reported, with `kdeconnect-cli`'s error, since the
            human is not watching when it fires.
        run: As for `send`.
        spawn: Starts the attempt so the caller does not wait for it; `None` uses a daemon
            thread. A test passes one that runs it at once.
    """

    def attempt(args: list[str]) -> None:
        result = send(args, run)
        if not result.ok:
            warn(f"warning: phone ping failed ({result.code}): {result.detail}")

    def ping() -> None:
        args = command(load(path))
        if args is None:
            return
        if spawn is not None:
            spawn(lambda: attempt(args))
        else:
            threading.Thread(target=attempt, args=(args,), daemon=True).start()

    return ping
