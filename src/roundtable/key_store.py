"""Keeps each seat's key on disk beside the transcript, so a planned restart keeps them.

Without this file every restart voided every key: each seat had to join again, and the
hub read each of those rejoins as a lost context and recorded a compaction that never
happened. Gold-list task F9, transcript entries 3927 and 3932, took this from the
independent review's proposal 4.

The engine hands the current keys to `save` whenever a seat joins, a seat asks to leave,
or the hub stops for a planned restart. The command line reads them back with `load` and
passes them to the restore, which uses them only when the transcript records a planned
restart: one the agents agreed to, or one the human asked for with `/restart`.

The file holds secrets. It is written with owner-only permissions, and it sits beside the
transcript, whose default folder `.gitignore` keeps out of the repository.
"""

import json
import os
import tempfile
from pathlib import Path


def path_for(transcript: Path) -> Path:
    """Returns the key file kept beside a transcript, named after it.

    Named after the transcript as the human queue file is, so two sessions in one folder
    never read each other's keys.
    """
    return transcript.with_name(transcript.stem + "-keys.json")


def load(path: Path) -> dict[str, str]:
    """Returns the seat keys a key file holds, by seat name.

    A missing, unreadable or malformed file reads as no keys. Seats then join again, as
    they did before keys were kept, so a damaged file never stops the hub.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)}


def save(path: Path, keys: dict[str, str]) -> None:
    """Replaces the key file with the given keys, readable by its owner only.

    A stop part way through the write leaves the previous file whole.

    Args:
        path: The key file, as `path_for` names it. Its folder must exist.
        keys: Each seated agent's key, by seat name. Empty writes an empty file.

    Raises:
        OSError: The folder cannot be written. No partial file is left behind.
    """
    # A fresh temporary file is created owner-only, whatever an earlier one's mode was,
    # and the rename replaces the old file in one step.
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(keys, fh, sort_keys=True)
        os.replace(temp, path)
    except OSError:
        Path(temp).unlink(missing_ok=True)
        raise
