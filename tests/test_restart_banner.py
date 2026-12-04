"""The banner the hub prints as it restarts, so a restart is easy to spot in the terminal.

Jim asked for a visual RESTART marker in the hub's output (transcript of 2026-12-03, entry
423). The invariant: the restart path prints the banner before it replaces the process, so
the banner is the last thing the old hub writes.
"""

import pytest

from roundtable import cli
from roundtable.console import Console


class Replaced(Exception):
    """Raised in place of replacing the process, so the test can look at what was printed."""


def test_restart_prints_the_banner_before_replacing_the_process(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fake_execv(*_args: object) -> None:
        raise Replaced

    monkeypatch.setattr(cli.os, "execv", fake_execv)
    with pytest.raises(Replaced):
        cli.restart(Console(lambda: False), ["--port", "1"])
    out = capsys.readouterr().out
    assert cli.RESTART_BANNER in out
    assert out.index(cli.RESTART_BANNER) < out.index("restarting")
