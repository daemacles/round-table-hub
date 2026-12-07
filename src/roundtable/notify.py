"""Pings the human's phone when the table has paused with nothing left to wait for.

Jim follows the table from elsewhere, and a session paused because every seat passed sits
idle until he looks (transcript entry 4152). When that pause comes with no seat still
heads down, the hub can ping a phone through KDE Connect. The human turns this on and names
the device in the web client; the settings live in a file beside the transcript, which
`.gitignore` keeps out of the repository, so a device ID is never committed.

The engine decides when; this module holds the settings and runs the command. The command
runs in the background and its failure is only logged, because a ping that cannot be sent
must never stall the hub.
"""

import json
import os
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

# The settings file's name, in the transcript folder.
FILE_NAME = "notify.json"

# The text the phone shows.
MESSAGE = "Table is paused"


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


def pinger(
    path: Path,
    warn: Callable[[str], None],
    run: Callable[[list[str]], object] | None = None,
) -> Callable[[], None]:
    """Returns the callback the engine calls when the table pauses idle.

    Args:
        path: The settings file, read on every call so a change in the web client applies
            to the next pause without a restart.
        warn: Where a failure to start the command is reported.
        run: Starts a command without waiting for it; `None` uses `subprocess.Popen`
            with its output discarded. A test passes its own.
    """
    start = run or (
        lambda args: subprocess.Popen(
            args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
    )

    def ping() -> None:
        args = command(load(path))
        if args is None:
            return
        try:
            start(args)
        except OSError as exc:
            warn(f"warning: cannot ping the phone with kdeconnect-cli: {exc}")

    return ping
