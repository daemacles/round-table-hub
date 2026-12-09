#!/usr/bin/env python3
"""Deterministic output filters and automatic noise logging for repository tools.

Each wrapper runs a command, distills known noisy output into a compact report
without hiding failures, and appends raw versus emitted byte and line counts to
the local noise log so newly noisy commands surface automatically.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import IO

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import check as check_mod

DEFAULT_LOG_NAME = ".tool-noise.jsonl"


@dataclass(frozen=True)
class ToolReport:
    """Filtered command result alongside raw and emitted size telemetry.

    Attributes:
        tool: Logical command name passed by the wrapper or caller.
        ok: True only when the underlying command exited with zero status.
        code: Exit status returned by the wrapped command.
        summary: Concise single-line verdict for filtered tools, or empty when
            passed through unfiltered.
        details: Preserved failure diagnostics, screenshot lines, or raw output
            lines when passed through unfiltered.
        raw_lines: Line count emitted by the underlying command before filtering.
        raw_bytes: UTF-8 byte count of raw combined stdout and stderr.
        emitted_lines: Line count printed after applying the filter.
        emitted_bytes: UTF-8 byte count printed after applying the filter.
        filtered: True when a deterministic filter handled `tool`.
        argv: Command line run, truncated; empty for telemetry written before
            this field existed.
    """

    tool: str
    ok: bool
    code: int
    summary: str
    details: tuple[str, ...]
    raw_lines: int
    raw_bytes: int
    emitted_lines: int
    emitted_bytes: int
    filtered: bool
    argv: str = ""


def filter_ui_check(output: str, code: int) -> tuple[str, tuple[str, ...]]:
    """Collapse passing browser checks while preserving failure traces whole.

    Args:
        output: Combined stdout and stderr captured from the UI check script.
        code: Process exit status returned by the UI check script.

    Returns:
        Summary verdict line and preserved diagnostic or screenshot lines.
    """
    cleaned = check_mod._clean_lines(output)
    passed: list[str] = []
    other: list[str] = []
    screenshots: list[str] = []
    for line in cleaned:
        if line.startswith("PASS "):
            passed.append(line)
            if line.startswith("PASS saved screenshot"):
                screenshots.append(line)
        else:
            other.append(line)
    if code == 0:
        return f"ui_check PASS ({len(passed)} checks)", tuple(screenshots)
    details = tuple(other) if other else tuple(cleaned)
    return f"ui_check FAIL (exit {code}, {len(passed)} passed)", details


def filter_restore_check(output: str, code: int) -> tuple[str, tuple[str, ...]]:
    """Strip environment setup chatter from read-only transcript replay checks.

    Args:
        output: Combined stdout and stderr from the transcript restore check.
        code: Process exit status returned by the transcript restore check.

    Returns:
        Single-line restore verdict and full error lines when failing.
    """
    cleaned = check_mod._clean_lines(output)
    restore_lines = [line for line in cleaned if line.startswith("restore ")]
    if code == 0:
        summary = restore_lines[-1] if restore_lines else "restore_check PASS"
        return summary, ()
    summary = (
        restore_lines[-1] if restore_lines else f"restore_check FAIL (exit {code})"
    )
    return summary, tuple(cleaned)


_LAND_CHATTER = frozenset(
    {
        "All checks passed!",
        "Checking markdown line width on what this run merged...",
        "Linting the merged main...",
        "Running the tests on the merged main...",
    }
)


def filter_land(output: str, code: int) -> tuple[str, tuple[str, ...]]:
    """Distill branch landing output while dropping only progress and lint chatter.

    Args:
        output: Combined stdout and stderr produced by the landing script.
        code: Process exit status returned by the landing script.

    Returns:
        Concise landing verdict and every non-chatter line from the landing run.
    """
    kept = [
        line
        for line in check_mod._clean_lines(output)
        if not check_mod._PYTEST_PROGRESS_RE.match(line)
    ]
    tally = ""
    for line in kept:
        if check_mod._PYTEST_SUMMARY_RE.match(line):
            tally = line.lstrip("= ").rstrip("= ")
    if code != 0:
        summary = f"land FAIL (exit {code})"
        return summary, tuple(kept)
    summary = f"land PASS ({tally})" if tally else "land PASS"
    details = tuple(
        line
        for line in kept
        if line not in _LAND_CHATTER and not check_mod._PYTEST_SUMMARY_RE.match(line)
    )
    return summary, details


# A traceback's location line, such as `tests/test_x.py:12: AssertionError`, which says
# where a failure happened when the `E` lines only say what.
_PYTEST_LOCATION_RE = re.compile(r"^\S+\.py:\d+: \S")
# Inside an exception group, which an async test's task group raises, pytest prints the
# real error on a line behind `|` gutters rather than as an `E` line. The pattern matches
# the exception there, `| AssertionError: ...`, and leaves out the groups that wrap it.
_GROUP_LEAF_RE = re.compile(r"^[\s|]*\|\s+((?![\w.]*ExceptionGroup:)[A-Za-z_][\w.]*: .*)$")
# A frame inside an exception group, `| File "path", line N, in name`, with the path.
_GROUP_FRAME_RE = re.compile(r'^[\s|]*\|\s+(File "([^"]+)", line \d+, in .*)$')
# Where third-party and standard-library frames live; the frame worth showing is the
# last one outside them, in this repository's own code.
_FOREIGN_FRAME = re.compile(r"site-packages|/usr/lib/|/lib/python\d")


def filter_pytest(output: str, code: int) -> tuple[str, tuple[str, ...]]:
    """Reduces a test run to its tally, and on failure to what names and locates each one.

    Context is what a seat spends reading output, so a passing run shows one line and a
    failing run shows only the lines a fix starts from (Jim, transcript entry 7441).

    Args:
        output: Combined stdout and stderr of a pytest run.
        code: The run's exit status.

    Returns:
        The tally line, and on failure each `FAILED` or `ERROR` line, each `E` line, each
        traceback location, and for an exception group its innermost error with the last
        frame in this repository's code, in the order pytest printed them. A failed run with none of
        those, such as a crash at collection, keeps every line but the progress dots, so
        the filter never hides why a run failed.
    """
    summary, _ = check_mod.filter_pytest_output(output, code)
    if code == 0:
        return summary, ()
    kept: list[str] = []
    rest: list[str] = []
    own_frame = ""
    for line in check_mod._clean_lines(output):
        if check_mod._PYTEST_PROGRESS_RE.match(line):
            continue
        rest.append(line)
        if check_mod._PYTEST_SUMMARY_RE.match(line):
            continue
        if line.startswith(("FAILED ", "ERROR ", "E   ")) or _PYTEST_LOCATION_RE.match(line):
            kept.append(line)
            continue
        frame = _GROUP_FRAME_RE.match(line)
        if frame is not None:
            if not _FOREIGN_FRAME.search(frame.group(2)):
                own_frame = frame.group(1)
            continue
        leaf = _GROUP_LEAF_RE.match(line)
        if leaf is not None:
            kept.extend([own_frame, leaf.group(1)] if own_frame else [leaf.group(1)])
            own_frame = ""
    return summary, tuple(kept if kept else rest)


def filter_passthrough(
    tool: str, output: str, code: int
) -> tuple[str, tuple[str, ...]]:
    """Preserve raw lines unchanged when no deterministic filter is registered.

    Args:
        tool: Command identifier, unused in passthrough output.
        output: Raw combined stdout and stderr from the wrapped command.
        code: Process exit status, unused in passthrough output.

    Returns:
        Empty summary and every raw output line unchanged.
    """
    del tool, code
    return "", tuple(output.splitlines())


KNOWN_FILTERS: dict[str, Callable[[str, int], tuple[str, tuple[str, ...]]]] = {
    "ui_check": filter_ui_check,
    "restore_check": filter_restore_check,
    "land": filter_land,
    "pytest": filter_pytest,
}


# The repository's own gate scripts, by file name, and the tool each is logged and filtered
# as when run through `uv run`. Without this a gate run under the `uv` shim was logged as
# `uv`, so its own filter never applied and the telemetry could not count it (gold-list F6,
# "gates routed through wrappers"; the mapping is gemini/f6's, folded into the synthesis).
GATE_SCRIPTS: dict[str, str] = {
    "ui_check.py": "ui_check",
    "restore_check.py": "restore_check",
    "check.py": "check",
}


# Test-run options whose output is the point of the run, or that need a live terminal, so
# a run using any of them is shown whole: listings, verbose and uncaptured runs, help, and
# the interactive debugger, which would wait for input the filter never shows.
_PYTEST_UNFILTERED = frozenset(
    {
        "--collect-only",
        "--co",
        "-v",
        "-vv",
        "-vvv",
        "--verbose",
        "-s",
        "--capture=no",
        "-h",
        "--help",
        "--version",
        "-V",
        "--fixtures",
        "--markers",
        "--setup-plan",
        "--pdb",
        "--trace",
    }
)
# The name a bare test run that must be shown whole is logged as: not in `KNOWN_FILTERS`.
PYTEST_WHOLE = "pytest-whole"
# A Python interpreter's name, such as `python`, `python3` or `python3.12`.
_PYTHON_NAME = re.compile(r"^python(?:3(?:\.\d+)?)?$")


def _pytest_args(tool: str, args: Sequence[str]) -> list[str] | None:
    """Returns the arguments a command passes to pytest, or `None` when it runs no pytest.

    Args:
        tool: The command the shim caught.
        args: Its arguments.

    Returns:
        What follows `pytest` for a bare `pytest`, for `uv run pytest`, and for `uv run`
        with an interpreter and `-m pytest`; `None` for anything else. Options before the
        command that `uv run` takes are skipped, so one that takes a separate value can
        hide the command, which leaves the run unfiltered rather than wrongly filtered.
    """
    if tool == "pytest":
        return list(args)
    if tool != "uv" or not args or args[0] != "run":
        return None
    rest = list(args[1:])
    while rest and rest[0].startswith("-"):
        rest.pop(0)
    if rest and rest[0] in ("pytest", "py.test"):
        return rest[1:]
    if len(rest) >= 3 and _PYTHON_NAME.match(rest[0]) and rest[1:3] == ["-m", "pytest"]:
        return rest[3:]
    return None


def gate_tool(tool: str, args: Sequence[str]) -> str:
    """Returns the name a shimmed command is logged and filtered as.

    Args:
        tool: The command the shim caught, such as `uv`.
        args: Its arguments.

    Returns:
        `pytest` for a test run, so its output is filtered. A test run with an option in
        `_PYTEST_UNFILTERED` is shown whole: it keeps `uv`, and a bare one becomes
        `PYTEST_WHOLE`. When `uv` runs one of `GATE_SCRIPTS` from `scripts/`, the gate's
        own name; else `tool`. A gate asked for `--json` keeps `uv`, so its
        machine-readable output is never filtered.
    """
    test_args = _pytest_args(tool, args)
    if test_args is not None:
        if _PYTEST_UNFILTERED.isdisjoint(test_args):
            return "pytest"
        # A bare `pytest` caught by its shim would otherwise keep the filter's own name.
        return PYTEST_WHOLE if tool == "pytest" else tool
    if tool != "uv" or "--json" in args:
        return tool
    for arg in args:
        path = arg.replace("\\", "/")
        name = path.rsplit("/", 1)[-1]
        if name in GATE_SCRIPTS and (path == name or path.endswith("scripts/" + name)):
            return GATE_SCRIPTS[name]
    return tool


def build_report(tool: str, output: str, code: int, argv: str = "") -> ToolReport:
    """Apply any registered filter to raw output and measure byte and line savings.

    Args:
        tool: Logical command name looked up in `KNOWN_FILTERS`.
        output: Raw combined stdout and stderr emitted by the command.
        code: Process exit status returned by the command.
        argv: Command line run, recorded in telemetry so retries can be spotted.

    Returns:
        Completed `ToolReport` with filtered lines and size measurements.
    """
    fn = KNOWN_FILTERS.get(tool)
    if fn is not None:
        summary, details = fn(output, code)
        filtered = True
    else:
        summary, details = filter_passthrough(tool, output, code)
        filtered = False

    emitted_parts = ([summary] if summary else []) + list(details)
    emitted_text = ("\n".join(emitted_parts) + "\n") if emitted_parts else ""
    raw_lines = len(output.splitlines())
    raw_bytes = len(output.encode("utf-8"))
    return ToolReport(
        tool=tool,
        ok=code == 0,
        code=code,
        summary=summary,
        details=details,
        raw_lines=raw_lines,
        raw_bytes=raw_bytes,
        emitted_lines=len(emitted_parts),
        emitted_bytes=len(emitted_text.encode("utf-8")),
        filtered=filtered,
        argv=argv[:160],
    )


def _stdout_reader() -> str | None:
    """Who consumes the shim's stdout, so the `piped` tag measures rather than guesses.

    A terminal and a redirect are not pipes; a harness that captures output
    holds the pipe's read end as an anonymous fd, which is not a filter the
    seat chose. Only a process holding the read end as *its* stdin - what
    `cmd | tail` puts there - counts as piping the verdict away.

    Returns:
        The consuming process's name when stdout is a pipe whose read end is
        some process's standard input; `tty` for a terminal; `file` for a
        redirect; `None` when nothing can be seen, including off Linux.
    """
    try:
        target = os.readlink("/proc/self/fd/1")
    except OSError:
        return None
    if target.startswith("/dev/"):
        return "tty"
    if not target.startswith("pipe:["):
        return "file"
    proc = Path("/proc")
    try:
        pids = [entry for entry in proc.iterdir() if entry.name.isdigit()]
    except OSError:
        return None
    for entry in pids:
        try:
            if os.readlink(entry / "fd" / "0") == target:
                name = (entry / "comm").read_text(encoding="utf-8").strip()
                return name or "unknown"
        except OSError:
            continue
    return None


def _seen_recently(
    log_path: Path, report: ToolReport, now: datetime, window_s: int
) -> bool:
    """Whether the same tool and command ran within `window_s` seconds before `now`.

    Args:
        log_path: The noise log to scan; a missing file means no earlier run.
        report: The run being recorded; only `tool` and `argv` are matched.
        now: Timestamp of the run being recorded.
        window_s: Look-back window in seconds.

    Returns:
        True when an earlier record names the same tool and command line inside
        the window, which marks this run as a retry of an outcome the seat may
        already have read.
    """
    if not report.argv:
        return False
    try:
        lines = log_path.read_text(encoding="utf-8").splitlines()[-200:]
    except OSError:
        return False
    for line in reversed(lines):
        try:
            record = json.loads(line)
            when = datetime.strptime(record["ts"], "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=UTC
            )
        except (ValueError, TypeError, KeyError):
            continue
        if (now - when).total_seconds() > window_s:
            return False
        if record.get("tool") == report.tool and record.get("argv") == report.argv:
            return True
    return False


def append_noise_log(
    log_path: Path,
    report: ToolReport,
    now: datetime | None = None,
    retry_window_s: int = 120,
) -> None:
    """Append one JSONL noise telemetry record, failing open on write errors.

    Every run is tagged with its outcome, passing runs included, so the friction
    report can count quiet friction (transcript entry 3363, PMB section 3 item 4):
    `empty` for no output at all, `piped` for output handed to a pipe rather than
    a terminal, `retry` for a repeat of the same command inside `retry_window_s`,
    and `refused` for a command that never ran (exit 126 or 127).

    Args:
        log_path: Target JSONL file path for noise measurements.
        report: Completed `ToolReport` whose sizes and outcome are recorded.
        now: Optional timestamp override in UTC; defaults to current UTC time.
        retry_window_s: Look-back window for the `retry` tag.
    """
    stamp = now or datetime.now(UTC)
    ts = stamp.strftime("%Y-%m-%dT%H:%M:%SZ")
    reader = _stdout_reader()
    record = {
        "ts": ts,
        "tool": report.tool,
        "filtered": report.filtered,
        "ok": report.ok,
        "code": report.code,
        "raw_lines": report.raw_lines,
        "raw_bytes": report.raw_bytes,
        "emitted_lines": report.emitted_lines,
        "emitted_bytes": report.emitted_bytes,
        "argv": report.argv,
        "empty": report.raw_lines == 0,
        "stdout_reader": reader,
        "piped": reader not in (None, "tty", "file"),
        "refused": report.code in (126, 127),
        "retry": _seen_recently(log_path, report, stamp, retry_window_s),
        # Which seat ran the command, so a report can count friction per seat; `None`
        # when the environment does not name one (docs/output-filters.md).
        "seat": os.environ.get("ROUNDTABLE_SEAT", "").strip() or None,
    }
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except OSError:
        pass


def default_log_path(repo: Path | None = None) -> Path:
    """Resolve the telemetry log path from environment or repository root.

    Args:
        repo: Optional repository root; defaults to the parent of `scripts`.

    Returns:
        Path to the JSONL log file where wrapper telemetry should be appended.
    """
    override = os.environ.get("ROUNDTABLE_NOISE_LOG", "").strip()
    if override:
        return Path(override)
    root = repo or _SCRIPTS_DIR.parent
    return root / DEFAULT_LOG_NAME


# A pytest result line naming one failed or erroring test, as its short summary
# prints it: `FAILED tests/test_x.py::test_y - AssertionError`.
_PYTEST_FAILURE = re.compile(r"^(FAILED|ERROR) (\S+)", re.MULTILINE)


def failure_footer(tool: str, output: str, code: int, saved_to: Path | None) -> str:
    """Builds one closing line that names every failed test of a failed run.

    A caller that keeps only the last line of a test run, such as one piped
    through `tail -1`, otherwise loses the names of the tests that failed
    (docs/notes/context-slips.md, row 62). The footer repeats them on one line,
    with the file holding the whole output, so the last line is enough.

    Args:
        tool: Command name, shown at the start of the line.
        output: The run's combined output.
        code: The run's exit status.
        saved_to: The file the whole output was saved to, or `None` when it
            was not saved.

    Returns:
        The footer line ending in a newline, or empty text when the run passed
        or its output names no failed test.
    """
    if code == 0:
        return ""
    names = list(dict.fromkeys(m.group(2) for m in _PYTEST_FAILURE.finditer(output)))
    if not names:
        return ""
    where = f"; full output in {saved_to}" if saved_to is not None else ""
    return f"{tool} (shim): {len(names)} failed: {', '.join(names)}{where}\n"


def save_last_output(log_path: Path, tool: str, output: str) -> Path | None:
    """Saves a run's whole output beside the noise log, replacing the last one.

    Args:
        log_path: The noise log; the file is written in the same folder.
        tool: Command name, which names the file.
        output: The run's combined output.

    Returns:
        The file written, or `None` when it could not be written.
    """
    path = log_path.parent / f".tool-last-{tool}.log"
    try:
        path.write_text(output, encoding="utf-8")
    except OSError:
        return None
    return path


def strip_dir_from_path(path_env: str, drop_dir: Path) -> str:
    """Remove entries matching the given directory from a search path string.

    Args:
        path_env: Platform search path string separated by `os.pathsep`.
        drop_dir: Shim folder to exclude so nested tool calls do not recurse.

    Returns:
        Filtered search path preserving the order of remaining directories.
    """
    raw_target = os.path.normpath(str(drop_dir))
    try:
        resolved_target = str(drop_dir.resolve())
    except OSError:
        resolved_target = raw_target
    kept: list[str] = []
    for entry in path_env.split(os.pathsep):
        if not entry:
            continue
        if os.path.normpath(entry) == raw_target:
            continue
        try:
            if str(Path(entry).resolve()) == resolved_target:
                continue
        except OSError:
            pass
        kept.append(entry)
    return os.pathsep.join(kept)


def _pump_stream(
    pipe: IO[bytes] | None, sink: IO[bytes] | None, chunks: list[bytes]
) -> None:
    """Forward raw pipe bytes to an optional stream immediately while recording them."""
    if pipe is None:
        return
    fd = pipe.fileno()
    while True:
        chunk = os.read(fd, 4096)
        if not chunk:
            break
        chunks.append(chunk)
        if sink is not None:
            sink.write(chunk)
            sink.flush()


def _run_passthrough_streaming(
    cmd: Sequence[str],
    *,
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
    stream_out: IO[bytes] | None = None,
    stream_err: IO[bytes] | None = None,
) -> tuple[str, str, int]:
    """Run a command with unbuffered live forwarding of stdout and stderr."""
    try:
        proc = subprocess.Popen(
            list(cmd),
            cwd=str(cwd) if cwd is not None else None,
            env=dict(env) if env is not None else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        )
    except OSError as exc:
        err_text = f"{cmd[0]}: {exc}\n"
        if stream_err is not None:
            stream_err.write(err_text.encode("utf-8"))
            stream_err.flush()
        return "", err_text, 127

    out_chunks: list[bytes] = []
    err_chunks: list[bytes] = []
    t_out = threading.Thread(
        target=_pump_stream, args=(proc.stdout, stream_out, out_chunks), daemon=True
    )
    t_err = threading.Thread(
        target=_pump_stream, args=(proc.stderr, stream_err, err_chunks), daemon=True
    )
    t_out.start()
    t_err.start()
    t_out.join()
    t_err.join()
    code = proc.wait()
    out_text = b"".join(out_chunks).decode("utf-8", errors="replace")
    err_text = b"".join(err_chunks).decode("utf-8", errors="replace")
    return out_text, err_text, code


def _run_filtered(
    tool: str,
    argv: Sequence[str],
    log_path: Path,
    *,
    cwd: Path | None,
    now: datetime | None,
    env: Mapping[str, str],
) -> tuple[ToolReport, str]:
    """Runs a command under its registered filter and keeps its raw output for the footer.

    Args:
        tool: A name in `KNOWN_FILTERS`.
        argv: Exact executable and arguments to run.
        log_path: Telemetry log appended to.
        cwd: Working directory for the child, or `None` for the current one.
        now: Timestamp for the log entry, or `None` for the current time.
        env: The child's environment.

    Returns:
        The recorded report and the run's whole combined output.
    """
    try:
        done = subprocess.run(
            list(argv),
            cwd=str(cwd) if cwd is not None else None,
            env=dict(env),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            check=False,
        )
        output, code = done.stdout or "", done.returncode
    except OSError as exc:
        output, code = f"{argv[0]}: {exc}\n", 127
    report = build_report(tool, output, code, argv=" ".join(argv))
    append_noise_log(log_path, report, now=now)
    return report, output


def run_wrapped(
    tool: str,
    argv: Sequence[str],
    log_path: Path,
    *,
    cwd: Path | None = None,
    now: datetime | None = None,
    env: Mapping[str, str] | None = None,
    stream_out: IO[bytes] | None = None,
    stream_err: IO[bytes] | None = None,
) -> ToolReport:
    """Execute one command, filter its output, and log noise telemetry.

    Args:
        tool: Logical command name for filtering and noise aggregation.
        argv: Exact executable and argument sequence to run.
        log_path: Telemetry JSONL log file to append to.
        cwd: Working directory for the subprocess; defaults to current directory.
        now: Optional UTC timestamp passed through to the log entry.
        env: Optional environment mapping passed to the subprocess.
        stream_out: Optional binary stream receiving passthrough stdout live.
        stream_err: Optional binary stream receiving passthrough stderr live.

    Returns:
        Completed `ToolReport` reflecting the command outcome and sizes.

    Raises:
        ValueError: `argv` is empty.
    """
    if not argv:
        raise ValueError("command arguments must not be empty")
    if tool not in KNOWN_FILTERS and (stream_out is not None or stream_err is not None):
        out_text, err_text, code = _run_passthrough_streaming(
            argv, cwd=cwd, env=env, stream_out=stream_out, stream_err=stream_err
        )
        gap = "\n" if out_text and err_text and not out_text.endswith("\n") else ""
        output = out_text + gap + err_text
    else:
        try:
            done = subprocess.run(
                list(argv),
                cwd=str(cwd) if cwd is not None else None,
                env=dict(env) if env is not None else None,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                check=False,
            )
            output = done.stdout or ""
            code = done.returncode
        except OSError as exc:
            output = f"{argv[0]}: {exc}\n"
            code = 127
    report = build_report(tool, output, code, argv=" ".join(argv))
    append_noise_log(log_path, report, now=now)
    return report


def run_shim(
    tool: str,
    args: Sequence[str],
    shim_dir: Path,
    log_path: Path,
    *,
    cwd: Path | None = None,
    now: datetime | None = None,
    stream_out: IO[bytes] | None = None,
    stream_err: IO[bytes] | None = None,
) -> tuple[ToolReport, str, str]:
    """Resolve and run the real executable behind a shim without recursing.

    Args:
        tool: Command basename invoked through the shim.
        args: Arguments forwarded to the underlying executable.
        shim_dir: Directory holding shims, stripped from child `PATH`.
        log_path: Telemetry JSONL log file to append to.
        cwd: Optional working directory for the child process.
        now: Optional UTC timestamp passed through to the log entry.
        stream_out: Optional binary stream receiving live stdout before exit.
        stream_err: Optional binary stream receiving live stderr before exit.

    Returns:
        Tuple of the recorded report, unstreamed stdout text, and unstreamed
        stderr text.

    Side effects:
        When the run fails and names failed tests, saves its whole output
        beside `log_path` and ends stdout with a line naming every failed test
        and that file, so a caller reading only the last line still has them.
    """
    clean_env = dict(os.environ)
    clean_path = strip_dir_from_path(clean_env.get("PATH", ""), shim_dir)
    clean_env["PATH"] = clean_path
    clean_env["ROUNDTABLE_IN_SHIM"] = "1"
    logged = gate_tool(tool, args)
    real_bin = shutil.which(tool, path=clean_path)
    if real_bin is None:
        err_text = f"{tool}: command not found\n"
        if stream_err is not None:
            stream_err.write(err_text.encode("utf-8"))
            stream_err.flush()
        report = build_report(logged, err_text, 127, argv=" ".join([tool, *args]))
        append_noise_log(log_path, report, now=now)
        return report, "", "" if stream_err is not None else err_text
    cmd = [real_bin, *args]
    if logged in KNOWN_FILTERS:
        report, output = _run_filtered(logged, cmd, log_path, cwd=cwd, now=now, env=clean_env)
        text = format_text(report)
        # A filtered test run keeps the closing line naming every failure and the file
        # holding the whole output, so nothing the filter dropped is out of reach.
        if report.code != 0 and _PYTEST_FAILURE.search(output):
            text += failure_footer(
                tool, output, report.code, save_last_output(log_path, tool, output)
            )
        return report, text, ""
    out_text, err_text, code = _run_passthrough_streaming(
        cmd, cwd=cwd, env=clean_env, stream_out=stream_out, stream_err=stream_err
    )
    gap = "\n" if out_text and err_text and not out_text.endswith("\n") else ""
    output = out_text + gap + err_text
    report = build_report(logged, output, code, argv=" ".join(cmd))
    append_noise_log(log_path, report, now=now)
    # The footer goes to stdout after everything else, so it is the last line
    # a caller sees whether or not it merged stderr into stdout.
    footer = ""
    if code != 0 and _PYTEST_FAILURE.search(output):
        footer = failure_footer(
            tool, output, code, save_last_output(log_path, tool, output)
        )
    if footer and stream_out is not None:
        stream_out.write(footer.encode("utf-8"))
        stream_out.flush()
    elif footer:
        out_text += footer
    if stream_out is not None or stream_err is not None:
        return report, "" if stream_out is not None else out_text, (
            "" if stream_err is not None else err_text
        )
    return report, out_text, err_text


def format_text(report: ToolReport) -> str:
    """Format a `ToolReport` for terminal display.

    Args:
        report: Completed command report.

    Returns:
        Multi-line string ending in a newline when non-empty.
    """
    lines = ([report.summary] if report.summary else []) + list(report.details)
    return ("\n".join(lines) + "\n") if lines else ""


def _parse_args(
    argv: Sequence[str] | None = None,
) -> tuple[argparse.Namespace, list[str]]:
    """Parse wrapper CLI flags and target command arguments."""
    raw = list(sys.argv[1:] if argv is None else argv)
    if "--" in raw:
        split_at = raw.index("--")
        head, cmd = raw[:split_at], raw[split_at + 1 :]
    else:
        head, cmd = raw, []
    parser = argparse.ArgumentParser(
        description="Run a command through deterministic filters and log noise stats."
    )
    parser.add_argument("tool", help="Logical tool name used for filter lookup and logs.")
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit the structured ToolReport DTO as JSON instead of text.",
    )
    parser.add_argument(
        "--log-file",
        type=Path,
        default=None,
        help="Override the JSONL telemetry output path.",
    )
    parser.add_argument(
        "--shim-dir",
        type=Path,
        default=None,
        help="Strip this shim directory from PATH and resolve the real binary.",
    )
    if not cmd:
        args, remainder = parser.parse_known_args(head)
        cmd = remainder
    else:
        args = parser.parse_args(head)
    return args, cmd


def main(argv: Sequence[str] | None = None) -> int:
    """Run the wrapper CLI, print filtered output, and mirror the command exit code.

    Args:
        argv: Optional argument list; defaults to process arguments.

    Returns:
        Exit code from the wrapped command, or `2` when no command was given.
    """
    args, cmd = _parse_args(argv)
    log_path = args.log_file or default_log_path()
    if args.shim_dir is not None:
        stream_out = None if args.json else sys.stdout.buffer
        stream_err = None if args.json else sys.stderr.buffer
        report, out_text, err_text = run_shim(
            args.tool,
            cmd,
            args.shim_dir,
            log_path,
            stream_out=stream_out,
            stream_err=stream_err,
        )
        if args.json:
            sys.stdout.write(json.dumps(dataclasses.asdict(report)) + "\n")
        else:
            if out_text:
                sys.stdout.write(out_text)
            if err_text:
                sys.stderr.write(err_text)
        return report.code
    if not cmd:
        sys.stderr.write("tool_filters: missing command after `--`\n")
        return 2
    stream_out = None if args.json or args.tool in KNOWN_FILTERS else sys.stdout.buffer
    stream_err = None if args.json or args.tool in KNOWN_FILTERS else sys.stderr.buffer
    report = run_wrapped(
        args.tool,
        cmd,
        log_path,
        stream_out=stream_out,
        stream_err=stream_err,
    )
    if args.json:
        sys.stdout.write(json.dumps(dataclasses.asdict(report)) + "\n")
    elif stream_out is None:
        sys.stdout.write(format_text(report))
    return report.code


if __name__ == "__main__":
    raise SystemExit(main())
