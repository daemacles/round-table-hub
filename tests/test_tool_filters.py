"""Tests for deterministic output filters, logging wrappers, and noise reports.

Verifies that filtered repository commands shrink passing noise without dropping
failure diagnostics, wrappers automatically log raw versus emitted sizes, and
the daily new-command watch list clears once filtered or quiet for seven days.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import anyio
from conftest import Agent, start_hub, stop_hub

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import noise_report
import tool_filters

# Output filter tests


def test_filter_ui_check_collapses_passes_and_preserves_failures() -> None:
    passing = (
        "Using CPython 3.14.8\n"
        "PASS page loads cleanly\n"
        "PASS sidebar renders\n"
        "PASS saved screenshot to /tmp/shot.png\n"
    )
    summary, details = tool_filters.filter_ui_check(passing, 0)
    assert summary == "ui_check PASS (3 checks)"
    assert details == ("PASS saved screenshot to /tmp/shot.png",)

    failing = (
        "PASS page loads cleanly\n"
        "Traceback (most recent call last):\n"
        "AssertionError: expected button visible\n"
    )
    fail_summary, fail_details = tool_filters.filter_ui_check(failing, 1)
    assert fail_summary == "ui_check FAIL (exit 1, 1 passed)"
    assert fail_details == (
        "Traceback (most recent call last):",
        "AssertionError: expected button visible",
    )


def test_filter_restore_check_strips_uv_noise_and_keeps_errors() -> None:
    passing = (
        "Using CPython 3.14.8\n"
        "warning: Failed to hardlink files\n"
        "restore 4be95b3 (2026-12-03T02-16-19Z.jsonl): PASS | 2862 entries\n"
    )
    summary, details = tool_filters.filter_restore_check(passing, 0)
    assert summary.startswith("restore 4be95b3")
    assert details == ()

    failing = "Using CPython 3.14.8\nTranscriptError: truncated line 42\n"
    fail_summary, fail_details = tool_filters.filter_restore_check(failing, 1)
    assert fail_summary == "restore_check FAIL (exit 1)"
    assert fail_details == ("TranscriptError: truncated line 42",)


def test_filter_land_strips_pytest_chatter_and_keeps_actionable_lines() -> None:
    passing = (
        "Using CPython 3.14.8\n"
        "Outstanding branches, in merge order:\n"
        "  agents/foo  1234abc fix it\n"
        "Held back by the task ledger:\n"
        "  agents/bar  (T242 has no approve review at 2421793)\n"
        "checks: tests/test_foo.py:12 removed assertion assert x == 1\n"
        "Checking markdown line width on what this run merged...\n"
        "Linting the merged main...\n"
        "All checks passed!\n"
        "All checks passed!\n"
        "Running the tests on the merged main...\n"
        "bringing up nodes...\n"
        ".... [ 50%]\n"
        "739 passed in 22.80s\n"
        "task_updates=[{'id': 'T241', 'status': 'merged'}]\n"
        "Deleted merged branch agents/foo\n"
        "Slip counts after this run (docs/notes/context-slips.md changed):\n"
        "Slips logged: n=57\n"
        "Candidates for a check or a prompt injection (3+ rows, no code):\n"
        "  code not read: 5/57\n"
    )
    summary, details = tool_filters.filter_land(passing, 0)
    assert summary == "land PASS (739 passed in 22.80s)"
    joined = "\n".join(details)
    assert "checks: tests/test_foo.py:12 removed assertion" in joined
    assert "T242 has no approve review at 2421793" in joined
    assert "task_updates=[{'id': 'T241', 'status': 'merged'}]" in joined
    assert "Deleted merged branch agents/foo" in joined
    assert "Slips logged: n=57" in joined
    assert "code not read: 5/57" in joined
    assert "All checks passed!" not in joined
    assert "bringing up nodes..." not in joined

    failing = (
        "bringing up nodes...\n"
        "FAILED tests/test_engine.py::test_timeout\n"
        "To undo every merge: git reset --hard abc123\n"
    )
    fail_summary, fail_details = tool_filters.filter_land(failing, 1)
    assert fail_summary == "land FAIL (exit 1)"
    assert fail_details == (
        "FAILED tests/test_engine.py::test_timeout",
        "To undo every merge: git reset --hard abc123",
    )


# Wrapper and telemetry logging tests


def test_generic_wrapper_logs_sizes_preserves_output_and_exit_code(
    tmp_path: Path,
) -> None:
    log_path = tmp_path / "noise.jsonl"
    env = dict(os.environ)
    env["ROUNDTABLE_NOISE_LOG"] = str(log_path)

    res = subprocess.run(
        [
            "bash",
            str(SCRIPTS_DIR / "wrap" / "run"),
            "custom_tool",
            "--",
            sys.executable,
            "-c",
            "import sys; print('alpha'); print('beta'); sys.exit(3)",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 3
    assert res.stdout == "alpha\nbeta\n"

    records = noise_report.load_records(log_path)
    assert len(records) == 1
    assert records[0].tool == "custom_tool"
    assert records[0].filtered is False
    assert records[0].raw_lines == 2
    assert records[0].emitted_lines == 2


def test_tool_filters_cli_json_records_filtered_savings(tmp_path: Path) -> None:
    log_path = tmp_path / "noise.jsonl"
    res = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS_DIR / "tool_filters.py"),
            "ui_check",
            "--json",
            "--log-file",
            str(log_path),
            "--",
            sys.executable,
            "-c",
            "print('PASS one'); print('PASS two'); print('PASS three')",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0
    payload = json.loads(res.stdout)
    assert payload["summary"] == "ui_check PASS (3 checks)"
    assert payload["filtered"] is True
    assert payload["emitted_bytes"] < payload["raw_bytes"]


def test_wrapper_scripts_are_valid_bash() -> None:
    for name in ("ui_check", "restore_check", "land", "run"):
        path = SCRIPTS_DIR / "wrap" / name
        assert os.access(path, os.X_OK), f"{path} must be executable"
        res = subprocess.run(
            ["bash", "-n", str(path)], capture_output=True, text=True, check=False
        )
        assert res.returncode == 0, res.stderr


# Daily and weekly noise report tests


def test_daily_watch_lifecycle_and_weekly_baseline(tmp_path: Path) -> None:
    log_path = tmp_path / "noise.jsonl"
    base = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    entries = [
        {
            "ts": (base - timedelta(days=8)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tool": "old_quiet",
            "filtered": False,
            "raw_lines": 5,
            "raw_bytes": 100,
            "emitted_lines": 5,
            "emitted_bytes": 100,
        },
        {
            "ts": (base - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tool": "old_quiet",
            "filtered": False,
            "raw_lines": 8,
            "raw_bytes": 160,
            "emitted_lines": 8,
            "emitted_bytes": 160,
        },
        {
            "ts": (base - timedelta(days=9)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tool": "old_noisy",
            "filtered": False,
            "raw_lines": 10,
            "raw_bytes": 200,
            "emitted_lines": 10,
            "emitted_bytes": 200,
        },
        {
            "ts": (base - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tool": "old_noisy",
            "filtered": False,
            "raw_lines": 120,
            "raw_bytes": 6000,
            "emitted_lines": 120,
            "emitted_bytes": 6000,
        },
        {
            "ts": (base - timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tool": "brand_new",
            "filtered": False,
            "raw_lines": 4,
            "raw_bytes": 80,
            "emitted_lines": 4,
            "emitted_bytes": 80,
        },
        {
            "ts": (base - timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tool": "ui_check",
            "filtered": True,
            "raw_lines": 30,
            "raw_bytes": 2400,
            "emitted_lines": 1,
            "emitted_bytes": 24,
        },
    ]
    log_path.write_text(
        "\n".join(json.dumps(item) for item in entries) + "\n", encoding="utf-8"
    )

    records = noise_report.load_records(log_path)
    summary = noise_report.build_summary(records, now=base)

    daily_by_tool = {item.tool: item for item in summary.daily_watch}
    assert set(daily_by_tool) == {"brand_new", "old_noisy"}
    assert daily_by_tool["brand_new"].reason == "new"
    assert daily_by_tool["old_noisy"].reason == "noisy"
    assert "old_quiet" not in daily_by_tool
    assert "ui_check" not in daily_by_tool

    weekly_by_tool = {entry.tool: entry for entry in summary.weekly_baseline}
    assert weekly_by_tool["ui_check"].runs == 1
    assert weekly_by_tool["ui_check"].saved_bytes == 2376

    cli_res = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS_DIR / "noise_report.py"),
            "--log-file",
            str(log_path),
            "--now",
            base.strftime("%Y-%m-%dT%H:%M:%SZ"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert cli_res.returncode == 0
    assert "Noise telemetry (n=6 total" in cli_res.stdout
    assert "saved=2376B" in cli_res.stdout


# PATH shims and join environment reminder tests


def test_path_shims_are_executable_valid_bash() -> None:
    shims = sorted((SCRIPTS_DIR / "shims").iterdir())
    assert {p.name for p in shims} >= {
        "_dispatch",
        "pytest",
        "ruff",
        "uv",
        "gh",
        "node",
        "ui_check",
        "restore_check",
        "land",
    }
    for path in shims:
        assert os.access(path, os.X_OK), f"{path} must be executable"
        res = subprocess.run(
            ["bash", "-n", str(path)], capture_output=True, text=True, check=False
        )
        assert res.returncode == 0, res.stderr


def test_path_shim_strips_shim_dir_preserves_streams_and_skips_nested_log(
    tmp_path: Path,
) -> None:
    real_bin = tmp_path / "real_bin"
    real_bin.mkdir()
    mock_pytest = real_bin / "pytest"
    mock_pytest.write_text("#!/usr/bin/env bash\necho inner-pytest\n", encoding="utf-8")
    mock_gh = real_bin / "gh"
    mock_gh.write_text(
        "#!/usr/bin/env bash\n"
        "echo out-line\n"
        "echo err-line >&2\n"
        "pytest --version\n"
        "exit 4\n",
        encoding="utf-8",
    )
    mock_pytest.chmod(0o755)
    mock_gh.chmod(0o755)

    log_path = tmp_path / "noise.jsonl"
    shims_dir = SCRIPTS_DIR / "shims"
    env = dict(os.environ)
    env["PATH"] = f"{shims_dir}{os.pathsep}{real_bin}{os.pathsep}{env.get('PATH', '')}"
    env["ROUNDTABLE_NOISE_LOG"] = str(log_path)

    res = subprocess.run(
        ["gh", "pr", "list"], env=env, capture_output=True, text=True, check=False
    )
    assert res.returncode == 4
    assert res.stdout == "out-line\ninner-pytest\n"
    assert res.stderr == "err-line\n"

    records = noise_report.load_records(log_path)
    assert len(records) == 1
    assert records[0].tool == "gh"
    assert records[0].filtered is False
    assert records[0].raw_lines == 3

    # strip_dir_from_path drops relative/normalized matches while preserving order.
    stripped = tool_filters.strip_dir_from_path(
        f"{shims_dir}{os.pathsep}{real_bin}{os.pathsep}/usr/bin", shims_dir
    )
    assert stripped == f"{real_bin}{os.pathsep}/usr/bin"

    # With ROUNDTABLE_IN_SHIM=1 already set, direct invocation logs nothing extra.
    nested_env = dict(env)
    nested_env["ROUNDTABLE_IN_SHIM"] = "1"
    nested = subprocess.run(
        ["pytest", "--version"],
        env=nested_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert nested.returncode == 0
    assert nested.stdout == "inner-pytest\n"
    assert len(noise_report.load_records(log_path)) == 1


def test_join_and_rejoin_carry_environment_setup_reminder(tmp_path: Path) -> None:
    anyio.run(_check_join_reminder, tmp_path)


async def _check_join_reminder(tmp_path: Path) -> None:
    hub = start_hub(tmp_path, "--wait-hold-s", "2", "--turn-timeout-s", "5")
    try:
        async with Agent(hub.url, "a") as agent:
            first = await agent.join()
            assert "Environment check:" in first
            assert "scripts/shims" in first
            assert "docs/compaction-hooks.md" in first

            rejoined = await agent.join()
            assert "Environment check:" in rejoined
    finally:
        stop_hub(hub)
