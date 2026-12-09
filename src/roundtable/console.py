"""The hub's console output: one timestamped line per event on standard output.

The engine and server report status changes here (docs/plans/SPEC.md, Hub functionality). Errors and
warnings go to standard error. Per-call detail, such as every waiting call and its result, is
printed only while the verbose limit is on, which the human can toggle at run time.
"""

import datetime
import sys
from collections.abc import Callable


class Console:
    """Writes the hub's event log to the terminal.

    Stateless apart from how it learns whether verbose output is on. Call only from the hub's
    event loop thread, so lines never interleave.
    """

    def __init__(self, verbose: Callable[[], bool]) -> None:
        """Creates the console.

        Args:
            verbose: Returns whether per-call detail should be printed; asked on every detail
                line, so a run-time change takes effect at once.
        """
        self._verbose = verbose

    def info(self, line: str) -> None:
        """Prints one event line to standard output."""
        print(f"{_stamp()} {line}", flush=True)

    def detail(self, line: str) -> None:
        """Prints one per-call detail line, only while verbose output is on."""
        if self._verbose():
            print(f"{_stamp()} [detail] {line}", flush=True)

    def warn(self, line: str) -> None:
        """Prints one warning or error line to standard error."""
        print(f"{_stamp()} {line}", file=sys.stderr, flush=True)


def _stamp() -> str:
    """Returns the current UTC time as text for the start of a console line."""
    return (
        datetime.datetime.now(datetime.UTC)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )
