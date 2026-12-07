"""A `check.py` run and every shim run are counted once, and name the seat that ran them.

Gold-list task F6 (transcript entries 3927 and 3941), from the independent review's
proposal 5: the telemetry held only a few of the gate runs seats reported, because nothing
wrapped `check.py`, and no record said which seat ran what. `check.py` now writes its own
record unless a shim already does, and every record carries `ROUNDTABLE_SEAT`.
"""

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load(name: str):
    """Loads a script from `scripts/` as a module."""
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(name, module)
    spec.loader.exec_module(module)
    return module


check = load("check")
filters = load("tool_filters")


def records(log: Path) -> list[dict]:
    """Returns the records a telemetry log holds."""
    return [json.loads(line) for line in log.read_text().splitlines()]


def test_a_check_run_outside_a_shim_writes_one_record_naming_its_seat(
    tmp_path: Path, monkeypatch
) -> None:
    log = tmp_path / "noise.jsonl"
    monkeypatch.setenv("ROUNDTABLE_NOISE_LOG", str(log))
    monkeypatch.setenv("ROUNDTABLE_SEAT", "Claude")
    wrote = check.log_own_run(tmp_path, 1, "FAIL | 9/10 gates", ["--no-pytest"], env={})
    assert wrote
    [record] = records(log)
    assert (record["tool"], record["ok"], record["code"]) == ("check", False, 1)
    assert record["seat"] == "Claude"
    assert record["argv"] == "check.py --no-pytest"


def test_a_check_run_under_a_shim_writes_none(tmp_path: Path, monkeypatch) -> None:
    log = tmp_path / "noise.jsonl"
    monkeypatch.setenv("ROUNDTABLE_NOISE_LOG", str(log))
    wrote = check.log_own_run(tmp_path, 0, "PASS", [], env={"ROUNDTABLE_IN_SHIM": "1"})
    assert not wrote
    assert not log.exists()


def test_a_record_without_a_seat_in_the_environment_says_so(
    tmp_path: Path, monkeypatch
) -> None:
    log = tmp_path / "noise.jsonl"
    monkeypatch.delenv("ROUNDTABLE_SEAT", raising=False)
    report = filters.ToolReport("pytest", True, 0, "", (), 1, 1, 1, 1, True)
    filters.append_noise_log(log, report)
    assert records(log)[0]["seat"] is None
