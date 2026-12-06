#!/usr/bin/env python3
"""Summarizes wrapper noise telemetry on daily new-command and weekly baseline cadences.

New unfiltered commands appear in the daily watch report until added to
`KNOWN_FILTERS` or seven full days pass without noisy output; the weekly
baseline covers all wrapped tools over the trailing week with run counts shown.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import statistics
import sys
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from tool_filters import KNOWN_FILTERS, default_log_path

WATCH_DAYS = 7
DEFAULT_NOISE_LINES = 40
DEFAULT_NOISE_BYTES = 4096


@dataclass(frozen=True)
class LogRecord:
    """One parsed run entry loaded from `.tool-noise.jsonl`.

    Attributes:
        ts: UTC timestamp when the wrapped command ran.
        tool: Logical command name recorded by the wrapper.
        filtered: Whether the wrapper held a filter at runtime.
        raw_lines: Line count emitted by the command before filtering.
        raw_bytes: UTF-8 byte count emitted before filtering.
        emitted_lines: Line count printed after filtering.
        emitted_bytes: UTF-8 byte count printed after filtering.
    """

    ts: datetime
    tool: str
    filtered: bool
    raw_lines: int
    raw_bytes: int
    emitted_lines: int
    emitted_bytes: int


@dataclass(frozen=True)
class DailyWatchItem:
    """One unfiltered command still requiring daily inspection.

    Attributes:
        tool: Unfiltered command name.
        reason: Why it stays on the daily list, either `new` or `noisy`.
        runs: Total recorded runs for this tool (`n`).
        noisy_runs: Runs in the trailing 7 days exceeding noise thresholds.
        max_lines: Maximum raw lines seen across runs in the window.
        max_bytes: Maximum raw bytes seen across runs in the window.
        first_seen: ISO UTC timestamp of the tool's earliest logged run.
        last_seen: ISO UTC timestamp of the tool's latest logged run.
    """

    tool: str
    reason: str
    runs: int
    noisy_runs: int
    max_lines: int
    max_bytes: int
    first_seen: str
    last_seen: str


@dataclass(frozen=True)
class WeeklyEntry:
    """Trailing 7-day baseline summary for one wrapped tool.

    Attributes:
        tool: Wrapped command name.
        filtered: True when `tool` now has a filter in `KNOWN_FILTERS`.
        runs: Trailing 7-day run count (`n`).
        max_lines: Maximum raw lines in the trailing 7 days.
        median_lines: Median raw lines in the trailing 7 days.
        raw_bytes: Total raw bytes across trailing 7-day runs.
        saved_bytes: Total bytes removed by filtering across trailing 7-day runs.
    """

    tool: str
    filtered: bool
    runs: int
    max_lines: int
    median_lines: float
    raw_bytes: int
    saved_bytes: int


@dataclass(frozen=True)
class NoiseSummary:
    """Combined daily watch list and weekly baseline DTO.

    Attributes:
        as_of: Reference UTC timestamp used to evaluate the 7-day window.
        total_records: Total valid log records read (`n`).
        daily_watch: Unfiltered tools still inside the daily reporting rules.
        weekly_baseline: Per-tool baseline statistics over the trailing 7 days.
    """

    as_of: str
    total_records: int
    daily_watch: tuple[DailyWatchItem, ...]
    weekly_baseline: tuple[WeeklyEntry, ...]


def _parse_ts(value: str) -> datetime:
    """Parse an ISO-8601 UTC timestamp string into an aware datetime."""
    cleaned = value[:-1] + "+00:00" if value.endswith("Z") else value
    dt = datetime.fromisoformat(cleaned)
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def load_records(log_path: Path) -> list[LogRecord]:
    """Read valid JSONL records from `log_path`, returning empty if absent.

    Args:
        log_path: Path to the JSONL noise telemetry log.

    Returns:
        Parsed `LogRecord` entries ordered as stored in the file.
    """
    if not log_path.is_file():
        return []
    records: list[LogRecord] = []
    for raw_line in log_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            ts = _parse_ts(str(obj["ts"]))
            tool = str(obj["tool"])
            if not tool:
                continue
            records.append(
                LogRecord(
                    ts=ts,
                    tool=tool,
                    filtered=bool(obj.get("filtered", False)),
                    raw_lines=int(obj.get("raw_lines", 0)),
                    raw_bytes=int(obj.get("raw_bytes", 0)),
                    emitted_lines=int(obj.get("emitted_lines", 0)),
                    emitted_bytes=int(obj.get("emitted_bytes", 0)),
                )
            )
        except (ValueError, KeyError, TypeError):
            continue
    return records


def build_summary(
    records: Sequence[LogRecord],
    *,
    now: datetime | None = None,
    noise_lines: int = DEFAULT_NOISE_LINES,
    noise_bytes: int = DEFAULT_NOISE_BYTES,
    known_filters: Sequence[str] | None = None,
) -> NoiseSummary:
    """Compute daily watch items and weekly baseline metrics from telemetry logs.

    Args:
        records: Parsed telemetry entries from the noise log.
        now: Reference UTC timestamp; defaults to current UTC time.
        noise_lines: Raw line count at or above which a run counts as noisy.
        noise_bytes: Raw byte count at or above which a run counts as noisy.
        known_filters: Filtered tool names to exclude from daily watch; defaults
            to `KNOWN_FILTERS`.

    Returns:
        Completed `NoiseSummary` DTO for rendering or JSON serialization.
    """
    ref = (now or datetime.now(UTC)).astimezone(UTC)
    cutoff = ref - timedelta(days=WATCH_DAYS)
    filtered_set = set(KNOWN_FILTERS if known_filters is None else known_filters)

    by_tool: dict[str, list[LogRecord]] = defaultdict(list)
    for rec in records:
        by_tool[rec.tool].append(rec)

    daily: list[DailyWatchItem] = []
    weekly: list[WeeklyEntry] = []

    for tool in sorted(by_tool):
        all_runs = sorted(by_tool[tool], key=lambda r: r.ts)
        first_ts = all_runs[0].ts
        last_ts = all_runs[-1].ts
        recent = [r for r in all_runs if cutoff <= r.ts <= ref]
        noisy_recent = [
            r
            for r in recent
            if r.raw_lines >= noise_lines or r.raw_bytes >= noise_bytes
        ]

        if tool not in filtered_set:
            age_days = (ref - first_ts).total_seconds() / 86400.0
            if age_days < WATCH_DAYS or noisy_recent:
                reason = "noisy" if noisy_recent else "new"
                window = recent or all_runs
                daily.append(
                    DailyWatchItem(
                        tool=tool,
                        reason=reason,
                        runs=len(all_runs),
                        noisy_runs=len(noisy_recent),
                        max_lines=max(r.raw_lines for r in window),
                        max_bytes=max(r.raw_bytes for r in window),
                        first_seen=first_ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        last_seen=last_ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    )
                )

        if recent:
            raw_b = sum(r.raw_bytes for r in recent)
            emitted_b = sum(r.emitted_bytes for r in recent)
            weekly.append(
                WeeklyEntry(
                    tool=tool,
                    filtered=tool in filtered_set,
                    runs=len(recent),
                    max_lines=max(r.raw_lines for r in recent),
                    median_lines=float(
                        statistics.median(r.raw_lines for r in recent)
                    ),
                    raw_bytes=raw_b,
                    saved_bytes=max(0, raw_b - emitted_b),
                )
            )

    daily.sort(key=lambda item: (-item.noisy_runs, -item.max_bytes, item.tool))
    weekly.sort(key=lambda item: (-item.raw_bytes, item.tool))
    return NoiseSummary(
        as_of=ref.strftime("%Y-%m-%dT%H:%M:%SZ"),
        total_records=len(records),
        daily_watch=tuple(daily),
        weekly_baseline=tuple(weekly),
    )


def format_report(summary: NoiseSummary, mode: str = "auto") -> str:
    """Format daily watch and weekly baseline sections with explicit `n` counts.

    Args:
        summary: Computed noise summary DTO.
        mode: Report section selector, one of `auto`, `daily`, or `weekly`.

    Returns:
        Human-readable multi-line report string.
    """
    lines = [f"Noise telemetry (n={summary.total_records} total, as of {summary.as_of})"]
    if mode in ("auto", "daily"):
        lines.append(f"Daily new-command watch ({len(summary.daily_watch)} tools):")
        if summary.daily_watch:
            for item in summary.daily_watch:
                lines.append(
                    f"  {item.tool}: {item.reason} | n={item.runs} | "
                    f"noisy_7d={item.noisy_runs} | max={item.max_lines}L/{item.max_bytes}B"
                )
        else:
            lines.append("  none")
    if mode in ("auto", "weekly"):
        lines.append(f"Weekly baseline ({len(summary.weekly_baseline)} tools in 7d):")
        if summary.weekly_baseline:
            for entry in summary.weekly_baseline:
                status = "filtered" if entry.filtered else "unfiltered"
                lines.append(
                    f"  {entry.tool}: n={entry.runs} | {status} | "
                    f"med={entry.median_lines:g}L | max={entry.max_lines}L | "
                    f"raw={entry.raw_bytes}B | saved={entry.saved_bytes}B"
                )
        else:
            lines.append("  none")
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    """Run the noise summary CLI over the local wrapper telemetry log.

    Args:
        argv: Optional CLI argument list; defaults to process arguments.

    Returns:
        Always `0` after printing the requested daily or weekly report.
    """
    parser = argparse.ArgumentParser(
        description="Summarize wrapped command output noise on daily and weekly schedules."
    )
    parser.add_argument(
        "--log-file",
        type=Path,
        default=None,
        help="Path to the noise telemetry JSONL log.",
    )
    parser.add_argument(
        "--mode",
        choices=("auto", "daily", "weekly"),
        default="auto",
        help="Which report sections to render in text mode.",
    )
    parser.add_argument(
        "--now",
        default=None,
        help="Override current UTC timestamp as ISO-8601 string.",
    )
    parser.add_argument(
        "--noise-lines",
        type=int,
        default=DEFAULT_NOISE_LINES,
        help="Minimum raw line count considered noisy.",
    )
    parser.add_argument(
        "--noise-bytes",
        type=int,
        default=DEFAULT_NOISE_BYTES,
        help="Minimum raw byte count considered noisy.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit the structured NoiseSummary DTO as JSON.",
    )
    args = parser.parse_args(argv)

    records = load_records(args.log_file or default_log_path())
    ref = _parse_ts(args.now) if args.now else None
    summary = build_summary(
        records,
        now=ref,
        noise_lines=args.noise_lines,
        noise_bytes=args.noise_bytes,
    )
    if args.json:
        sys.stdout.write(json.dumps(dataclasses.asdict(summary)) + "\n")
    else:
        sys.stdout.write(format_report(summary, mode=args.mode))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
