"""Tests for the hub's log file.

Invariant: the log rolls over past its size limit, keeping only the configured number of old
files, newest first.
"""

from pathlib import Path

from roundtable.logfile import RotatingLog


def test_log_rolls_over_and_keeps_only_the_newest_old_files(tmp_path: Path) -> None:
    log = RotatingLog(tmp_path / "hub.log", max_bytes=10, keep=2)
    for n in range(5):
        log.write(f"line {n} is long enough\n")
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ["hub.log", "hub.log.1", "hub.log.2"]
    assert (tmp_path / "hub.log").read_text() == "line 4 is long enough\n"
    assert (tmp_path / "hub.log.1").read_text() == "line 3 is long enough\n"
