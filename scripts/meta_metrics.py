#!/usr/bin/env python3
"""Measures, over a span of the hub transcript, the friction the #8032 hub changes target.

Jim asked how to judge whether the six improvements of entry 8032 help, and approved one
script so every reading uses the same method (entry 8274, ask A82, answered at 8303).
Each count is reported raw and per hour the session was running, because sessions differ
in length and a paused table produces no friction to count. The 2026-12-10 baseline is
entries 7769 to 8199, measured before those changes went live.

What it counts, and the change each count judges:
- automatic heads-down yields within the grace window after the same seat's own lease
  or landing ended (the grace window, meta-log row 78);
- seat messages that ask the human to decide in prose with no asks, and seat passes
  straight after a human line (refuse once, meta-log row 79 and entry 7935);
- seat passes, pauses and waits for the next message (pass until message, row 74);
- hub catch-ups, and those that carry a late catch-up forward (row 71);
- refusals of those kinds in the hub's log, when a log is given.
Warnings on accepted posts, such as the old-context and missing-commit warnings, reach
only the posting seat and are not logged, so this script cannot count them.

Usage:
    python3 scripts/meta_metrics.py --transcript PATH [--log PATH] [--from N] [--to N]
        [--human NAME] [--grace SECONDS] [--json]

Exit codes: 0 the report was written, 2 the transcript could not be read or the span
holds no entries.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from roundtable import messages
from roundtable.limits import Limits
from roundtable.post_checks import prose_ask_is_decision

HUB = "hub"

# The opening words of the hub's log lines for the refusals each change adds or removes;
# they come from `src/roundtable/messages.py` and the log prefix in `server.py`.
REFUSALS = {
    "prose_ask": "refused: Nothing was posted: this reads as a decision",
    "pass_over_human": "refused: Nothing was posted: the human wrote during your turn",
    "catchup_not_due": "refused: No catch-up is due",
    "after_auto_heads_down": "refused: You were automatically placed heads down",
}

# Pauses while a seat still works heads down; the table is busy through them, so they do
# not stop the running clock. The same set marks a pause as transient in `catchup.py`.
WORKING_PAUSES = frozenset(
    {
        messages.reason_all_heads_down(),
        messages.reason_waiting_for_auto_heads_down(),
        messages.reason_waiting_for_heads_down(),
    }
)

# The hub's text for a pause summary that carries an earlier catch-up forward.
LATE_CATCHUP_LEAD = "Earlier catch-up (written at #"


@dataclass
class Report:
    """One reading: the span measured and every count in it.

    `running_hours` excludes the time between each settled pause and the next resume,
    so the per-hour rates compare readings from sessions of different shape.
    """

    first_seq: int
    last_seq: int
    first_ts: str
    last_ts: str
    running_hours: float
    counts: dict[str, int] = field(default_factory=dict)
    refusals: dict[str, int] | None = None

    def per_hour(self) -> dict[str, float]:
        """Returns each count divided by the running hours, or empty when none ran."""
        if self.running_hours <= 0:
            return {}
        merged = dict(self.counts) | (self.refusals or {})
        return {k: round(v / self.running_hours, 2) for k, v in merged.items()}


def _time(ts: str) -> datetime:
    """Parses a transcript or log timestamp, which ends in Z for UTC."""
    return datetime.fromisoformat(ts)


def load(path: Path) -> list[dict]:
    """Reads a transcript's entries, skipping blank lines and lines with no entry number.

    Raises:
        OSError: The file cannot be read.
        json.JSONDecodeError: A line is not JSON.
    """
    entries = []
    for line in path.read_text().splitlines():
        if line.strip():
            entry = json.loads(line)
            if "seq" in entry:
                entries.append(entry)
    return entries


def running_hours(entries: list[dict]) -> float:
    """Sums the time the session was running or working heads down across a span, in hours.

    The span starts running; each settled pause, such as one waiting for the human,
    stops the clock and the next resume starts it again. A pause while a seat works
    heads down leaves the clock running.
    """
    total = 0.0
    started: datetime | None = _time(entries[0]["ts"])
    for entry in entries:
        event = entry.get("event") or {}
        kind = event.get("type")
        settled = kind == "pause" and event.get("reason") not in WORKING_PAUSES
        if settled and started is not None:
            total += (_time(entry["ts"]) - started).total_seconds()
            started = None
        elif kind == "resume" and started is None:
            started = _time(entry["ts"])
    if started is not None:
        total += (_time(entries[-1]["ts"]) - started).total_seconds()
    return total / 3600


def count(entries: list[dict], human: str, grace_s: float) -> dict[str, int]:
    """Counts the transcript-side metrics over a span of entries.

    Args:
        entries: The span, oldest first.
        human: The human participant's name.
        grace_s: The grace window after a seat's own lease or landing ends, in seconds.

    Returns:
        Each metric's raw count, keyed by name.
    """
    counts: Counter[str] = Counter()
    # A seat's open spell, and when its last non-automatic spell ended.
    open_auto: dict[str, bool] = {}
    own_end: dict[str, datetime] = {}
    last_spoken: dict | None = None
    for entry in entries:
        event = entry.get("event") or {}
        kind = event.get("type")
        name = event.get("name")
        if kind == "heads_down":
            auto = bool(event.get("auto"))
            open_auto[name] = auto
            if auto:
                counts["auto_yields"] += 1
                ended = own_end.get(name)
                if ended and (_time(entry["ts"]) - ended).total_seconds() <= grace_s:
                    counts["auto_yields_in_grace"] += 1
        elif kind == "heads_down_end":
            # Only the end of a seat's own work opens a grace window, not its return
            # from an automatic yield.
            if not open_auto.pop(name, False):
                own_end[name] = _time(entry["ts"])
        elif kind == "pause":
            counts["pauses"] += 1
        elif kind == "wait_for_message":
            counts["waits_for_message"] += 1
        elif kind == "catchup":
            counts["hub_catchups"] += 1
            if entry["text"].startswith(LATE_CATCHUP_LEAD):
                counts["late_catchups_kept"] += 1
        if entry["kind"] == "system" or entry.get("to") is not None:
            continue
        seat = entry["speaker"] not in (human, HUB)
        if seat and entry["kind"] == "message":
            counts["seat_messages"] += 1
            if entry.get("asks"):
                counts["messages_with_asks"] += 1
            elif prose_ask_is_decision(entry["text"], human):
                counts["prose_asks_without_asks"] += 1
        if seat and entry["kind"] == "pass":
            counts["seat_passes"] += 1
            if entry.get("catchup"):
                counts["seat_catchups"] += 1
            if (
                last_spoken is not None
                and last_spoken["speaker"] == human
                and last_spoken["kind"] == "message"
            ):
                counts["passes_after_human_line"] += 1
        last_spoken = entry
    return dict(counts)


def count_refusals(log: Path, start: datetime, end: datetime) -> dict[str, int]:
    """Counts the refusals of each tracked kind that the hub logged within a time span.

    Args:
        log: The hub's log file; each line starts with an ISO time.
        start: The first entry's time; earlier lines are skipped.
        end: The last entry's time; later lines are skipped.

    Raises:
        OSError: The log cannot be read.
    """
    found = dict.fromkeys(REFUSALS, 0)
    for line in log.read_text(errors="replace").splitlines():
        stamp, _, rest = line.partition(" ")
        try:
            when = _time(stamp)
        except ValueError:
            continue
        if not start <= when <= end:
            continue
        for key, lead in REFUSALS.items():
            if rest.startswith(lead):
                found[key] += 1
    return found


def measure(
    entries: list[dict],
    human: str,
    grace_s: float,
    log: Path | None = None,
) -> Report:
    """Builds one reading over a non-empty span of entries.

    Args:
        entries: The span, oldest first.
        human: The human participant's name.
        grace_s: The grace window in seconds.
        log: The hub's log, or `None` to leave refusals out.
    """
    first, last = entries[0], entries[-1]
    refusals = None
    if log is not None:
        refusals = count_refusals(log, _time(first["ts"]), _time(last["ts"]))
    return Report(
        first_seq=first["seq"],
        last_seq=last["seq"],
        first_ts=first["ts"],
        last_ts=last["ts"],
        running_hours=round(running_hours(entries), 2),
        counts=count(entries, human, grace_s),
        refusals=refusals,
    )


def render(report: Report) -> str:
    """Formats a reading as plain text, each count beside its rate per running hour."""
    rates = report.per_hour()
    lines = [
        (
            f"Entries #{report.first_seq}-#{report.last_seq} "
            f"({report.first_ts} to {report.last_ts}), "
            f"{report.running_hours} running hours"
        ),
    ]
    rows = sorted(report.counts.items())
    if report.refusals is not None:
        rows += [(f"refused_{k}", v) for k, v in report.refusals.items()]
    else:
        lines.append("Refusals: no hub log given")
    for key, value in rows:
        rate = rates.get(key.removeprefix("refused_"), rates.get(key))
        shown = "-" if rate is None else rate
        lines.append(f"  {key:<28} {value:>5}  {shown:>6}/h")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """Runs the command line; see the module docstring for the options and exit codes."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--transcript", type=Path, required=True)
    parser.add_argument("--log", type=Path, help="the hub's log, for refusal counts")
    parser.add_argument("--from", dest="first", type=int, default=None)
    parser.add_argument("--to", dest="last", type=int, default=None)
    parser.add_argument("--human", default="jim")
    parser.add_argument(
        "--grace",
        type=float,
        default=Limits().auto_heads_down_grace_s,
        help="grace window in seconds; the hub's own limit by default",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        entries = load(args.transcript)
    except (OSError, json.JSONDecodeError) as err:
        print(f"meta_metrics: cannot read {args.transcript}: {err}", file=sys.stderr)
        return 2
    entries = [
        e
        for e in entries
        if (args.first is None or e["seq"] >= args.first)
        and (args.last is None or e["seq"] <= args.last)
    ]
    if not entries:
        print("meta_metrics: no entries in that span", file=sys.stderr)
        return 2
    report = measure(entries, args.human, args.grace, args.log)
    if args.json:
        print(json.dumps(asdict(report) | {"per_hour": report.per_hour()}, indent=2))
    else:
        print(render(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
