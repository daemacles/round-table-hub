"""Copies everything the hub prints to a log file, so errors can be read after the fact.

The hub's own lines, and the tracebacks the web server and MCP library log, all go to
standard output or standard error. Wrapping those two streams once, before the web server
sets up its logging, captures all of it without changing what the terminal shows. Jim asked
for this so agents can read hub errors without him copying them from the terminal
(transcript of 2026-12-03, entry 83).
"""

import io
import sys
from pathlib import Path
from typing import TextIO

# Size at which the log rolls over to a fresh file, in bytes.
MAX_BYTES = 5 * 1024 * 1024
# How many rolled-over files are kept beside the current one: hub.log.1 is the newest.
KEEP = 3


class RotatingLog:
    """An append-only text file that rolls over when it grows past a size.

    Rolled-over files are renamed with a numeric suffix, newest first; the oldest beyond the
    kept count is deleted. Not thread-safe; the hub writes from its event loop thread, and a
    stray write from another thread at worst interleaves lines.
    """

    def __init__(
        self, path: Path, max_bytes: int = MAX_BYTES, keep: int = KEEP
    ) -> None:
        """Opens the log for appending, creating its folder if needed.

        Args:
            path: The current log file.
            max_bytes: Size in bytes past which the next write first rolls the file over.
            keep: Number of rolled-over files to keep.

        Raises:
            OSError: The folder or file cannot be created.
        """
        self.path = path
        self._max = max_bytes
        self._keep = keep
        path.parent.mkdir(parents=True, exist_ok=True)
        self._file = path.open("a", encoding="utf-8")

    def write(self, text: str) -> None:
        """Appends text and flushes it, rolling the file over first if it has grown too big.

        A failure to write is ignored, so a full disk never stops the hub.
        """
        try:
            if self._file.tell() > self._max:
                self._roll()
            self._file.write(text)
            self._file.flush()
        except OSError:
            pass

    def _roll(self) -> None:
        """Renames the current file and its older copies up one number and starts a new one."""
        self._file.close()
        for n in range(self._keep, 0, -1):
            older = self.path.with_name(f"{self.path.name}.{n}")
            newer = (
                self.path
                if n == 1
                else self.path.with_name(f"{self.path.name}.{n - 1}")
            )
            if newer.exists():
                newer.replace(older)
        self._file = self.path.open("a", encoding="utf-8")


class _Tee(io.TextIOBase):
    """A text stream that writes to the terminal stream it replaces and to the log."""

    def __init__(self, terminal: TextIO, log: RotatingLog) -> None:
        self._terminal = terminal
        self._log = log

    def write(self, text: str) -> int:
        self._terminal.write(text)
        self._log.write(text)
        return len(text)

    def flush(self) -> None:
        self._terminal.flush()

    def isatty(self) -> bool:
        # The web server colours its output only on a terminal; keep its choice unchanged.
        return self._terminal.isatty()

    def fileno(self) -> int:
        return self._terminal.fileno()


def install(path: Path) -> RotatingLog:
    """Starts copying standard output and standard error to a rotating log file.

    Call once, before the web server is configured, because its logging binds to the
    streams in place at that moment.

    Args:
        path: The log file; its folder is created if missing.

    Returns:
        The open log.

    Raises:
        OSError: The log cannot be created.
    """
    log = RotatingLog(path)
    sys.stdout = _Tee(sys.stdout, log)
    sys.stderr = _Tee(sys.stderr, log)
    return log
