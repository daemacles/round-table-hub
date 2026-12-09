"""Tests for deterministic output filters, logging wrappers, and noise reports.

Verifies that filtered repository commands shrink passing noise without dropping
failure diagnostics, wrappers automatically log raw versus emitted sizes, and
the daily new-command watch list clears once filtered or quiet for seven days.
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import anyio
import pytest
from conftest import Agent, start_hub, stop_hub

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import noise_report
import tool_filters

# Variables the shims set or read to decide whether a call is nested or opted
# out. A test run launched through a shim inherits them, so they are removed
# from every subprocess environment the tests build.
_SHIM_STATE_VARS = ("ROUNDTABLE_IN_SHIM", "ROUNDTABLE_SHIMS_DISABLE")


def _isolated_env() -> dict[str, str]:
    """Return a copy of the process environment with no shim state in it.

    Returns:
        The current environment, minus the variables the shims use to mark a
        nested or disabled call, so a subprocess behaves the same whether the
        test run itself started through a shim or not.
    """
    env = dict(os.environ)
    for name in _SHIM_STATE_VARS:
        env.pop(name, None)
    return env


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
    env = _isolated_env()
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
        "echo \"path-pytest:$(command -v pytest)\"\n"
        "echo err-line >&2\n"
        "pytest --version\n"
        "exit 4\n",
        encoding="utf-8",
    )
    mock_pytest.chmod(0o755)
    mock_gh.chmod(0o755)

    log_path = tmp_path / "noise.jsonl"
    shims_dir = SCRIPTS_DIR / "shims"
    env = _isolated_env()
    env["PATH"] = f"{shims_dir}{os.pathsep}{real_bin}{os.pathsep}{env.get('PATH', '')}"
    env["ROUNDTABLE_NOISE_LOG"] = str(log_path)

    res = subprocess.run(
        ["gh", "pr", "list"], env=env, capture_output=True, text=True, check=False
    )
    assert res.returncode == 4
    assert res.stdout == f"out-line\npath-pytest:{mock_pytest}\ninner-pytest\n"
    assert res.stderr == "err-line\n"

    records = noise_report.load_records(log_path)
    assert len(records) == 1
    assert records[0].tool == "gh"
    assert records[0].filtered is False
    assert records[0].raw_lines == 4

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

    # Pin run_shim's own PATH stripping even if the shim were not self-bypassing.
    trap_shims = tmp_path / "trap_shims"
    trap_shims.mkdir()
    trap_bin = trap_shims / "toolx"
    trap_bin.write_text("#!/usr/bin/env bash\necho HIT_TRAP\nexit 9\n", encoding="utf-8")
    trap_bin.chmod(0o755)
    real_toolx = real_bin / "toolx"
    real_toolx.write_text("#!/usr/bin/env bash\necho HIT_REAL\n", encoding="utf-8")
    real_toolx.chmod(0o755)
    old_path = os.environ.get("PATH", "")
    try:
        os.environ["PATH"] = f"{trap_shims}{os.pathsep}{real_bin}{os.pathsep}{old_path}"
        report, out_text, _err_text = tool_filters.run_shim(
            "toolx", [], trap_shims, log_path
        )
    finally:
        os.environ["PATH"] = old_path
    assert report.code == 0
    assert out_text == "HIT_REAL\n"


def test_path_shim_streams_output_before_process_exits(tmp_path: Path) -> None:
    real_bin = tmp_path / "real_bin"
    real_bin.mkdir()
    go_file = tmp_path / "go"
    mock_gh = real_bin / "gh"
    mock_gh.write_text(
        f"#!{sys.executable}\n"
        "import sys, time\n"
        "from pathlib import Path\n"
        f"go = Path({str(go_file)!r})\n"
        "print('first', flush=True)\n"
        "deadline = time.monotonic() + 10.0\n"
        "while not go.exists() and time.monotonic() < deadline:\n"
        "    time.sleep(0.02)\n"
        "print('second', flush=True)\n",
        encoding="utf-8",
    )
    mock_gh.chmod(0o755)

    log_path = tmp_path / "noise.jsonl"
    shims_dir = SCRIPTS_DIR / "shims"
    env = _isolated_env()
    env["PATH"] = f"{shims_dir}{os.pathsep}{real_bin}{os.pathsep}{env.get('PATH', '')}"
    env["ROUNDTABLE_NOISE_LOG"] = str(log_path)

    proc = subprocess.Popen(
        ["gh"],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdout is not None
        lines: queue.Queue[str] = queue.Queue()

        def _read_lines() -> None:
            assert proc.stdout is not None
            for line in proc.stdout:
                lines.put(line)

        reader = threading.Thread(target=_read_lines, daemon=True)
        reader.start()

        # First line must arrive while the child is still blocked on go_file.
        assert lines.get(timeout=2.0) == "first\n"
        assert proc.poll() is None
        go_file.write_text("1", encoding="utf-8")
        assert lines.get(timeout=2.0) == "second\n"
        assert proc.wait(timeout=5) == 0
        reader.join(timeout=2.0)
    finally:
        go_file.write_text("1", encoding="utf-8")
        if proc.poll() is None:
            proc.kill()
            proc.wait()

    deadline = time.monotonic() + 2.0
    while not log_path.exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    records = noise_report.load_records(log_path)
    assert len(records) == 1
    assert records[0].raw_lines == 2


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


# A run read through `| tail -1` lost the names of its failed tests
# (docs/notes/context-slips.md, row 62). Invariant: a failed shimmed run that
# names failed tests ends with one line naming all of them and the saved log;
# a passing run gets no such line.


def test_failure_footer_names_every_failed_test_once(tmp_path: Path) -> None:
    output = (
        "..F.E\n"
        "FAILED tests/test_a.py::test_one - AssertionError\n"
        "ERROR tests/test_b.py::test_two - RuntimeError\n"
        "FAILED tests/test_a.py::test_one - AssertionError\n"
        "1 failed, 1 error, 3 passed\n"
    )
    saved = tmp_path / ".tool-last-pytest.log"
    assert tool_filters.failure_footer("pytest", output, 1, saved) == (
        "pytest (shim): 2 failed: tests/test_a.py::test_one, "
        f"tests/test_b.py::test_two; full output in {saved}\n"
    )
    assert tool_filters.failure_footer("pytest", output, 0, saved) == ""
    assert tool_filters.failure_footer("pytest", "boom\n", 1, saved) == ""


def test_last_line_of_a_failed_shimmed_run_names_its_failures(tmp_path: Path) -> None:
    """Through the real shim and `tail -1`, the failed test names survive."""
    real_bin = tmp_path / "real_bin"
    real_bin.mkdir()
    fake = real_bin / "pytest"
    fake.write_text(
        "#!/usr/bin/env bash\n"
        "echo 'FAILED tests/test_a.py::test_one - AssertionError'\n"
        "echo 'FAILED tests/test_c.py::test_three - KeyError'\n"
        "echo '2 failed, 9 passed in 0.10s'\n"
        "exit 1\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    log_path = tmp_path / "noise.jsonl"
    env = _isolated_env()
    env["PATH"] = (
        f"{SCRIPTS_DIR / 'shims'}{os.pathsep}{real_bin}{os.pathsep}{env.get('PATH', '')}"
    )
    env["ROUNDTABLE_NOISE_LOG"] = str(log_path)

    done = subprocess.run(
        ["bash", "-c", "pytest 2>&1 | tail -1"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    last = done.stdout
    assert "tests/test_a.py::test_one" in last
    assert "tests/test_c.py::test_three" in last
    saved = tmp_path / ".tool-last-pytest.log"
    assert str(saved) in last
    assert "2 failed, 9 passed" in saved.read_text(encoding="utf-8")

    fake.write_text("#!/usr/bin/env bash\necho '9 passed in 0.10s'\n", encoding="utf-8")
    done = subprocess.run(
        ["bash", "-c", "pytest 2>&1 | tail -1"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.stdout == "9 passed in 0.10s\n"


def _read_noise(log_path: Path) -> list[dict]:
    """Returns the JSONL records of a noise log, in write order."""
    return [
        json.loads(line)
        for line in log_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_passing_runs_are_tagged_with_their_outcome(tmp_path: Path) -> None:
    """A passing run with output logs its command line and honest outcome tags."""
    log = tmp_path / ".tool-noise.jsonl"
    report = tool_filters.run_wrapped(
        "echo", ["/bin/echo", "hello"], log,
        now=datetime(2026, 12, 6, 21, 0, 0, tzinfo=UTC),
    )
    record, = _read_noise(log)
    assert report.ok and record["ok"]
    assert record["argv"] == "/bin/echo hello"
    assert record["empty"] is False and record["refused"] is False
    # pytest redirects file descriptors to a capture file, which is not a pipe.
    assert record["piped"] is False
    assert record["stdout_reader"] in ("file", "tty", None)
    assert record["retry"] is False


def test_a_visible_pipe_reader_is_named(tmp_path: Path) -> None:
    """`cmd | cat` puts `cat` on the pipe's read end; the helper names it."""
    probe = tmp_path / "probe.py"
    probe.write_text(
        "import sys\n"
        f"sys.path.insert(0, {str(SCRIPTS_DIR)!r})\n"
        "import tool_filters\n"
        "print(tool_filters._stdout_reader())\n",
        encoding="utf-8",
    )
    done = subprocess.run(
        ["bash", "-c", f"python3 {probe} | cat"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.stdout.strip() == "cat"


def test_piped_tag_follows_the_visible_reader(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The tag reads what `_stdout_reader` saw, never a terminal guess."""
    log = tmp_path / ".tool-noise.jsonl"
    monkeypatch.setattr(tool_filters, "_stdout_reader", lambda: "tail")
    tool_filters.run_wrapped(
        "echo", ["/bin/echo", "hi"], log,
        now=datetime(2026, 12, 6, 21, 30, 0, tzinfo=UTC),
    )
    record, = _read_noise(log)
    assert record["piped"] is True and record["stdout_reader"] == "tail"


def test_quiet_and_repeated_and_missing_runs_carry_their_tags(
    tmp_path: Path,
) -> None:
    """Empty output, a repeat inside the window, and a missing command are tagged.

    The repeat outside the window must not count as a retry, and a run whose
    command never started must be `refused`, so passing-run friction and refused
    runs both stay countable (transcript entry 3363, item 4).
    """
    log = tmp_path / ".tool-noise.jsonl"
    base = datetime(2026, 12, 6, 21, 0, 0, tzinfo=UTC)
    quiet = ["/usr/bin/env", "true"]
    tool_filters.run_wrapped("true", quiet, log, now=base)
    tool_filters.run_wrapped("true", quiet, log, now=base + timedelta(seconds=30))
    tool_filters.run_wrapped("true", quiet, log, now=base + timedelta(hours=1))
    tool_filters.run_wrapped(
        "nope", [str(tmp_path / "definitely-missing")], log, now=base
    )
    records = _read_noise(log)
    assert [r["retry"] for r in records[:3]] == [False, True, False]
    assert records[0]["empty"] is True
    assert records[3]["refused"] is True


# A failing pytest run as `-q` prints it: progress, a traceback with source lines,
# captured output, and the short summary. Only the lines that name or locate a failure
# are actionable (Jim, transcript entry 7441).
_FAILING_RUN = (
    "..F.                                                       [100%]\n"
    "=================================== FAILURES ===================================\n"
    "_________________________________ test_adds __________________________________\n"
    "\n"
    "    def test_adds() -> None:\n"
    "        total = add(1, 2)\n"
    ">       assert total == 4\n"
    "E       assert 3 == 4\n"
    "\n"
    "tests/test_math.py:12: AssertionError\n"
    "----------------------------- Captured stdout call -----------------------------\n"
    "debugging chatter that nobody needs\n"
    "=========================== short test summary info ============================\n"
    "FAILED tests/test_math.py::test_adds - assert 3 == 4\n"
    "1 failed, 3 passed in 0.12s\n"
)


def test_a_passing_test_run_shows_only_its_tally() -> None:
    summary, details = tool_filters.filter_pytest("....  [100%]\n4 passed in 0.10s\n", 0)
    assert (summary, details) == ("4 passed in 0.10s", ())


def test_a_failing_test_run_keeps_what_names_and_locates_each_failure() -> None:
    summary, details = tool_filters.filter_pytest(_FAILING_RUN, 1)
    assert summary == "1 failed, 3 passed in 0.12s"
    assert details == (
        "E       assert 3 == 4",
        "tests/test_math.py:12: AssertionError",
        "FAILED tests/test_math.py::test_adds - assert 3 == 4",
    )


def test_an_async_failure_keeps_the_error_inside_its_exception_group() -> None:
    # An async test's task group wraps the assertion in exception groups; pytest prints it
    # behind `|` gutters, with no `E` line, so only this rule keeps the cause.
    grouped = (
        "  + Exception Group Traceback (most recent call last):\n"
        '  |   File "/repo/tests/test_hub.py", line 70, in test_live\n'
        "  | ExceptionGroup: unhandled errors in a TaskGroup (1 sub-exception)\n"
        "  +-+---------------- 1 ----------------\n"
        "    | Traceback (most recent call last):\n"
        '    |   File "/repo/tests/test_hub.py", line 72, in test_live\n'
        "    |     assert 'x' in reply\n"
        '    |   File "/repo/.venv/lib/python3.14/site-packages/anyio/x.py", line 9, in f\n'
        "    | AssertionError: assert 'x' in 'y'\n"
        "    +------------------------------------\n"
        "FAILED tests/test_hub.py::test_live\n"
        "1 failed, 9 passed in 1.00s\n"
    )
    summary, details = tool_filters.filter_pytest(grouped, 1)
    assert summary == "1 failed, 9 passed in 1.00s"
    assert details == (
        'File "/repo/tests/test_hub.py", line 72, in test_live',
        "AssertionError: assert 'x' in 'y'",
        "FAILED tests/test_hub.py::test_live",
    )


def test_a_failed_run_with_nothing_recognisable_is_shown_whole() -> None:
    # A crash before any test ran has no FAILED line; hiding it would hide the cause.
    crash = "ImportError while loading conftest 'tests/conftest.py'.\nNo module named x\n"
    summary, details = tool_filters.filter_pytest(crash, 4)
    assert summary == "failed (exit 4)"
    assert details == (
        "ImportError while loading conftest 'tests/conftest.py'.",
        "No module named x",
    )


@pytest.mark.parametrize(
    ("tool", "args", "logged"),
    [
        ("uv", ["run", "pytest", "-q", "-n", "12"], "pytest"),
        ("uv", ["run", "--frozen", "pytest", "-q"], "pytest"),
        ("uv", ["run", "python", "-m", "pytest", "tests/x.py"], "pytest"),
        ("uv", ["run", "python3.12", "-m", "pytest"], "pytest"),
        ("pytest", ["-q"], "pytest"),
        # Runs whose whole output is the point, or that need a live terminal.
        ("uv", ["run", "pytest", "--collect-only", "-q"], "uv"),
        ("uv", ["run", "pytest", "-v"], "uv"),
        ("pytest", ["--pdb"], tool_filters.PYTEST_WHOLE),
        # Not a test run at all.
        ("uv", ["run", "ruff", "check", "src"], "uv"),
        ("uv", ["run", "python", "-c", "print(1)"], "uv"),
        ("uv", ["sync"], "uv"),
    ],
)
def test_test_runs_are_routed_to_the_pytest_filter(
    tool: str, args: list[str], logged: str
) -> None:
    routed = tool_filters.gate_tool(tool, args)
    assert routed == logged
    assert (routed in tool_filters.KNOWN_FILTERS) == (logged == "pytest")


def test_a_shimmed_failing_test_run_prints_only_actionable_lines(tmp_path: Path) -> None:
    """Through the real shim, the traceback source and captured output are dropped."""
    real_bin = tmp_path / "real_bin"
    real_bin.mkdir()
    (tmp_path / "out.txt").write_text(_FAILING_RUN, encoding="utf-8")
    fake = real_bin / "pytest"
    fake.write_text(
        f"#!/usr/bin/env bash\ncat {tmp_path / 'out.txt'}\nexit 1\n", encoding="utf-8"
    )
    fake.chmod(0o755)
    log_path = tmp_path / "noise.jsonl"
    env = _isolated_env()
    env["PATH"] = (
        f"{SCRIPTS_DIR / 'shims'}{os.pathsep}{real_bin}{os.pathsep}{env.get('PATH', '')}"
    )
    env["ROUNDTABLE_NOISE_LOG"] = str(log_path)

    done = subprocess.run(
        ["pytest", "-q"], env=env, capture_output=True, text=True, check=False
    )
    lines = done.stdout.splitlines()
    assert done.returncode == 1
    assert lines[:4] == [
        "1 failed, 3 passed in 0.12s",
        "E       assert 3 == 4",
        "tests/test_math.py:12: AssertionError",
        "FAILED tests/test_math.py::test_adds - assert 3 == 4",
    ]
    assert "debugging chatter" not in done.stdout
    assert "def test_adds" not in done.stdout
    # The last line still names the failure and where the whole output went.
    saved = tmp_path / ".tool-last-pytest.log"
    assert "tests/test_math.py::test_adds" in lines[-1]
    assert str(saved) in lines[-1]
    assert saved.read_text(encoding="utf-8") == _FAILING_RUN
    record = _read_noise(log_path)[-1]
    assert record["tool"] == "pytest"
    assert record["filtered"] is True
