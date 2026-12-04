"""Tests for the hub's log file.

Invariants: the log rolls over past its size limit, keeping only the configured number of old
files, newest first; a failing disk never raises out of a write; and the installed tee copies
everything printed to standard streams into the log without changing what the terminal shows.
"""

import io
import sys
from pathlib import Path

import pytest

from roundtable.logfile import RotatingLog, _Tee, install


def test_log_rolls_over_and_keeps_only_the_newest_old_files(tmp_path: Path) -> None:
    log = RotatingLog(tmp_path / "hub.log", max_bytes=10, keep=2)
    for n in range(5):
        log.write(f"line {n} is long enough\n")
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ["hub.log", "hub.log.1", "hub.log.2"]
    assert (tmp_path / "hub.log").read_text() == "line 4 is long enough\n"
    assert (tmp_path / "hub.log.1").read_text() == "line 3 is long enough\n"


def test_a_failing_disk_never_raises_out_of_write(tmp_path: Path) -> None:
    class Failing:
        def tell(self) -> int:
            return 0

        def write(self, text: str) -> None:
            raise OSError("disk gone")

        def flush(self) -> None:
            pass

    log = RotatingLog(tmp_path / "hub.log")
    log._file = Failing()  # type: ignore[assignment]
    log.write("anything")  # must not raise: a full disk never stops the hub


class FakeTerminal(io.StringIO):
    """A terminal stream recording flushes and answering the questions callers ask."""

    def __init__(self) -> None:
        super().__init__()
        self.flushes = 0

    def isatty(self) -> bool:
        return True

    def fileno(self) -> int:
        return 42

    def flush(self) -> None:
        self.flushes += 1


def test_tee_writes_to_terminal_and_log_and_reports_length(tmp_path: Path) -> None:
    terminal = FakeTerminal()
    log = RotatingLog(tmp_path / "hub.log")
    tee = _Tee(terminal, log)
    assert tee.write("hello") == 5
    assert terminal.getvalue() == "hello"
    assert (tmp_path / "hub.log").read_text() == "hello"
    tee.flush()
    assert terminal.flushes == 1
    assert tee.isatty() is True  # colour choices must survive the wrapping
    assert tee.fileno() == 42


def test_install_copies_stdout_and_stderr_into_the_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out, err = io.StringIO(), io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    install(tmp_path / "nested" / "hub.log")  # creates the folder
    print("out line")
    print("err line", file=sys.stderr)
    assert out.getvalue() == "out line\n"
    assert err.getvalue() == "err line\n"
    text = (tmp_path / "nested" / "hub.log").read_text()
    assert text == "out line\nerr line\n"
