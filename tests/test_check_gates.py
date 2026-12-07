"""Tests that `scripts/check.py` still attempts every gate it claims to run.

Step 0.3 of the 1.x refactor brief. `check.py` is a composition root: `land.sh` trusts the
summary line it prints, so a refactor that dropped a gate from discovery would print `PASS`
with one fewer check and nothing else would notice. This pins the *set* of gates by name,
and the one documented reduction, `--no-pytest` - the difference between a `9/9` line and a
`8/8` one that a reviewer otherwise has to know how to read.

The gates are not executed here: the process call is replaced at the seam where `check.py`
leaves Python, so the test measures which gates were attempted and nothing else. Running
them for real is `check.py`'s own job, exercised by `tests/test_check.py`.
"""

import importlib.util
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent

# The ten gates a finish run must attempt, named as `check.py` names them. Changing this
# list without changing `check.py`, or the other way round, is the failure this pins.
EXPECTED = [
    "portable-paths",
    "md-wrap",
    "md-tables",
    "citations",
    "test-expectations",
    "ruff",
    "ruff-doc",
    "js-docs",
    "bug-patterns",
    "pytest",
]


def _load_module():
    """Imports `scripts/check.py` by path and returns the module."""
    spec = importlib.util.spec_from_file_location("check", _ROOT / "scripts" / "check.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["check"] = module
    spec.loader.exec_module(module)
    return module


check = _load_module()


def _gate_names(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, skip_pytest: bool, code: int = 0
) -> list[tuple[str, bool]]:
    """Runs `_run_gates` with the process call replaced, as `(name, ok)` in attempt order.

    Args:
        monkeypatch: Pytest's, to replace the process call.
        tmp_path: Used as the repository directory; nothing is read from it.
        skip_pytest: Passed through, the flag `--no-pytest` sets.
        code: The exit status every gate is made to return, so a failure can be simulated.
    """

    def run(_cmd, *, cwd, env):  # same call signature as `check._run_cmd`, which is keyword-only
        assert cwd is not None and env is not None  # a gate run without them would check nothing
        return code, "simulated"

    monkeypatch.setattr(check, "_run_cmd", run)
    results = check._run_gates(tmp_path, base="HEAD", skip_pytest=skip_pytest, jobs=1)
    return [(r.name, r.ok) for r in results]


def test_a_finish_run_attempts_every_expected_gate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Ten gates, by name, in the order the summary prints them."""
    assert [name for name, _ok in _gate_names(monkeypatch, tmp_path, False)] == EXPECTED


def test_no_pytest_drops_the_pytest_gate_and_nothing_else(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The reduction a reviewer must be able to read off `8/8 gates`.

    Skipping pytest is legitimate for a markdown-only diff, but it has to be the only
    change: a flag that quietly dropped a second gate would print the same innocent line.
    """
    names = [name for name, _ok in _gate_names(monkeypatch, tmp_path, True)]
    assert names == [n for n in EXPECTED if n != "pytest"]


def test_a_failing_gate_is_reported_not_swallowed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A non-zero gate must mark the run, or the word `PASS` would mean nothing."""
    assert [name for name, ok in _gate_names(monkeypatch, tmp_path, False, code=1) if not ok] == (
        EXPECTED
    )
