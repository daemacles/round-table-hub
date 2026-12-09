"""Durable storage for a session's transcript: one JSON Lines file per session.

The engine hands each new entry to a `TranscriptWriter`, which writes it and forces it to disk
before returning, so an entry the hub has acknowledged survives a crash (docs/plans/SPEC.md, Message
model). On restart, `load` reads the file back for the engine to rebuild its state.

A crash can leave a half-written final line. `load` drops it with a warning and truncates the
file, because that entry was never acknowledged. Damage anywhere else is an error, since it
cannot come from a crash during an append.
"""

import datetime
import json
import os
import sys
from pathlib import Path

from roundtable.entry import Entry


class TranscriptError(Exception):
    """Raised when a transcript file is damaged in a way a crash cannot explain."""


class TranscriptWriter:
    """Appends entries to one session's transcript file, each forced to disk before returning.

    Owns an open file handle from construction until `close`. Not safe for concurrent use;
    the hub calls it only from its single event loop.
    """

    def __init__(self, path: Path) -> None:
        """Creates the object; see the class description for its lifecycle.

        Args:
            path: The session's transcript file. Created if absent, appended to if present.
        """
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._file = path.open("a", encoding="utf-8")

    def append(self, entry: Entry) -> None:
        """Writes one entry as one line and waits until the operating system has it on disk.

        Args:
            entry: The entry to store. Its sequence number must follow the previous one.

        Raises:
            OSError: The write or sync failed. The hub treats this as fatal.
        """
        line = json.dumps(entry.to_json(), ensure_ascii=False, separators=(",", ":"))
        self._file.write(line + "\n")
        self._file.flush()
        # Flush alone survives a killed process; the sync also survives power loss.
        os.fsync(self._file.fileno())

    def close(self) -> None:
        """Closes the file. Safe to call more than once."""
        if not self._file.closed:
            self._file.close()


def load(path: Path) -> list[Entry]:
    """Reads a transcript file back, repairing a torn final line left by a crash.

    Args:
        path: The transcript file to read.

    Returns:
        Every complete entry, in order.

    Side effects:
        If the last line is incomplete, warns on standard error and truncates the file to
        end after the last complete line.

    Raises:
        TranscriptError: A line other than the last is unreadable, or sequence numbers are
            not 1, 2, 3 and so on without gaps.
        OSError: The file cannot be read or truncated.
    """
    raw = path.read_bytes()
    lines = raw.split(b"\n")
    # A file that ends with a newline splits into a trailing empty piece; that is not a line.
    tail = lines.pop()
    entries: list[Entry] = []
    good_bytes = 0
    for number, line in enumerate(lines, start=1):
        try:
            entries.append(Entry.from_json(json.loads(line)))
        except (ValueError, KeyError) as exc:
            raise TranscriptError(
                f"{path}: line {number} is unreadable: {exc}"
            ) from exc
        good_bytes += len(line) + 1
    if tail:
        print(
            f"warning: {path}: dropping an incomplete final line left by a crash",
            file=sys.stderr,
        )
        with path.open("r+b") as f:
            f.truncate(good_bytes)
    for expected, entry in enumerate(entries, start=1):
        if entry.seq != expected:
            raise TranscriptError(f"{path}: expected seq {expected}, found {entry.seq}")
    return entries


def new_path(directory: Path, started: datetime.datetime) -> Path:
    """Chooses the file name for a new session's transcript.

    Args:
        directory: The transcript directory.
        started: When the session started; converted to UTC for the name.

    Returns:
        A path named by the start time, for example `2026-12-02T23-59-38Z.jsonl`.
    """
    stamp = started.astimezone(datetime.UTC).strftime("%Y-%m-%dT%H-%M-%SZ")
    return directory / f"{stamp}.jsonl"


def latest_open(directory: Path) -> Path | None:
    """Finds the newest session in a directory that has not ended, for reopening on restart.

    Args:
        directory: The transcript directory. A missing directory counts as empty.

    Returns:
        The newest transcript, by its start-time name, with no end event; None when there is
        none. Only the newest file is considered, so an older unfinished session is never
        revived over a newer finished one.

    Raises:
        TranscriptError: The newest file cannot be read as a transcript.

    Side effects:
        Reading the file trims a partly written last line, as `load` does.
    """
    path = newest(directory)
    if path is None:
        return None
    ended = any((e.event or {}).get("type") == "end" for e in load(path))
    return None if ended else path


def newest(directory: Path) -> Path | None:
    """Finds the most recently started session file in a directory, ended or not.

    Args:
        directory: The transcript directory. A missing directory counts as empty.

    Returns:
        The transcript whose start-time name sorts last, or None when there is none.
    """
    files = sorted(directory.glob("*.jsonl")) if directory.is_dir() else []
    return files[-1] if files else None
