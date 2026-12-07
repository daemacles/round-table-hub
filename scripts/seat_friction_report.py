#!/usr/bin/env python3
"""Measures friction in an OpenCode seat's sessions, so a fix can be judged by numbers.

Jim's overnight list asks for a way to test and benchmark the friction fixes the seats
agreed on (transcript entries 3163 and 3216). OpenCode stores each session's reasoning
and tool calls in an SQLite database; this script opens it read-only and counts, per
session, the proxies the three seats' notes chose: hub waits whose result was cut short,
check runs piped through `head` or `tail`, refused posts, lost keys, writes inside the
human's repository, long silences, and empty filler reasoning. Run it on a session from
before a fix and one from after, and compare.

Usage:
    python3 scripts/seat_friction_report.py                     # every session, text
    python3 scripts/seat_friction_report.py --session ses_...   # one session
    python3 scripts/seat_friction_report.py --since 2026-12-06T13:00:00Z --json
    python3 scripts/seat_friction_report.py --since 2026-12-06T13:00:00Z --until 2026-12-06T15:49:07Z

A reading of a session that is still running changes as the session grows; quote it
with both bounds, which the report prints, so anyone rerunning it gets the same numbers.
    python3 scripts/seat_friction_report.py --human-repo ~/path/to/humans/repo

Exit codes: 0 the report was written, 2 the database could not be read.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

DEFAULT_DB = Path("~/.local/share/opencode/opencode.db")

# Where the shims append telemetry when ROUNDTABLE_NOISE_LOG is unset; they resolve
# the same name against the hub store's root, so pass --noise from another checkout.
DEFAULT_NOISE = Path(__file__).resolve().parents[1] / ".tool-noise.jsonl"

# Seconds without any tool call that count as the seat having dropped out of polling.
SILENCE_S = 300

# A call to one of the hub's tools from code-mode, such as `tools["hub"].post(`;
# the group is the tool's name. Text that only mentions a tool does not match.
_HUB_CALL = re.compile(r"tools\[[^\]]+\]\.(\w+)\(")
# The prefix of a refusal the hub returned, as opposed to text quoting one.
_HUB_ERROR = "Error executing tool"
# A hub wait whose result the seat's code cut short before reading it.
_TRUNCATED_READ = re.compile(r"\.slice\(|\.substring\(|\.substr\(")
# A check run: the test suite, a project gate script, or the landing script.
_CHECK_RUN = re.compile(r"\bpytest\b|scripts/check[\w_]*\.py|\bcheck\.py\b|land\.sh")
# Output piped through head or tail, which can drop failure lines.
_LOSSY_PIPE = re.compile(r"\|\s*(?:tail|head)\b")
# Reasoning that opens by announcing more work instead of with content.
_FILLER = re.compile(
    r"^\s*(?:I need to (?:investigate|look into) this (?:matter )?further|Understood\.)"
)
# A git command that changes a repository rather than reads it.
_REPO_WRITE = re.compile(
    r"^git\s+(?:checkout\s+-\w*[bB]\b|switch\s+-c\b|branch\s+(?:-[dDmMcCf]\b|[^-\s])"
    r"|commit\b|merge(?!-)\b|rebase\b|reset\b|stash\b(?!\s+list)|push\b|worktree\s+add\b)"
)
# Separators between the simple commands of one shell line.
_SEGMENT = re.compile(r"&&|\|\||;|\n")


def writes_in(command: str, repo: str) -> int:
    """Counts the git commands in a shell line that change `repo`.

    Follows `cd` from segment to segment, so a write counts only when it runs in
    `repo`, and text inside quoted code that merely looks like a command does not.

    Args:
        command: One shell command line, possibly several commands joined.
        repo: Absolute path of the repository to watch.

    Returns:
        How many of the line's git commands change `repo`.
    """
    cwd = ""
    count = 0
    for segment in _SEGMENT.split(command):
        seg = segment.strip()
        if seg.startswith("cd "):
            cwd = seg[3:].strip().strip("\"'")
            continue
        if seg.startswith(f"git -C {repo}"):
            seg = "git" + seg[len(f"git -C {repo}") :]
            count += bool(_REPO_WRITE.match(seg))
        elif cwd.rstrip("/") == repo.rstrip("/"):
            count += bool(_REPO_WRITE.match(seg))
    return count


@dataclass
class SessionFriction:
    """Friction counts for one OpenCode session.

    Attributes:
        session: The OpenCode session ID.
        reasoning_blocks: Reasoning blocks in the span.
        reasoning_chars: Characters of reasoning in the span.
        filler_blocks: Reasoning blocks that open by announcing more work.
        tool_calls: Tool calls in the span.
        waits: Hub `wait_for_turn` calls.
        truncated_waits: Waits whose result the seat cut short in code.
        check_runs: Shell calls that ran the tests, a gate script or `land.sh`.
        lossy_check_runs: Check runs piped through `head` or `tail`.
        refused_posts: Hub posts refused with nothing posted.
        key_refusals: Hub calls refused because the seat's key was unknown.
        joins: Hub `join` calls.
        human_repo_writes: Git commands that changed the human's repository; the
            landing script is not one, and the count is zero without `--human-repo`.
        silences: Gaps of more than `SILENCE_S` seconds between tool calls.
        longest_silence_s: The longest such gap, in seconds.
    """

    session: str
    reasoning_blocks: int = 0
    reasoning_chars: int = 0
    filler_blocks: int = 0
    tool_calls: int = 0
    waits: int = 0
    truncated_waits: int = 0
    check_runs: int = 0
    lossy_check_runs: int = 0
    refused_posts: int = 0
    key_refusals: int = 0
    joins: int = 0
    human_repo_writes: int = 0
    silences: int = 0
    longest_silence_s: int = 0
    _last_call_ms: int | None = field(default=None, repr=False)


def _tool_text(state: dict) -> tuple[str, str]:
    """Returns a tool call's input and its output as plain text."""
    inp = state.get("input") or {}
    source = inp.get("code") or inp.get("command") or json.dumps(inp)
    parts = state.get("content") or []
    output = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
    if isinstance(state.get("output"), str):
        output += state["output"]
    return source, output


def tally(
    rows: Iterable[tuple[str, str, int, str]], human_repo: str = ""
) -> list[SessionFriction]:
    """Counts friction in OpenCode parts, grouped by session.

    Args:
        rows: Parts as `(session_id, type, time_created_ms, data_json)`, in time order.
        human_repo: Absolute path of the human's repository, whose changes by a seat
            are counted; empty to skip that count.

    Returns:
        One `SessionFriction` per session, in order of first appearance.
    """
    sessions: dict[str, SessionFriction] = {}
    for session_id, kind, created_ms, data in rows:
        s = sessions.setdefault(session_id, SessionFriction(session_id))
        part = json.loads(data)
        if kind == "reasoning":
            text = part.get("text", "")
            s.reasoning_blocks += 1
            s.reasoning_chars += len(text)
            s.filler_blocks += bool(_FILLER.match(text))
            continue
        if kind != "tool":
            continue
        s.tool_calls += 1
        if s._last_call_ms is not None:
            gap = (created_ms - s._last_call_ms) // 1000
            if gap > SILENCE_S:
                s.silences += 1
                s.longest_silence_s = max(s.longest_silence_s, gap)
        s._last_call_ms = created_ms
        source, output = _tool_text(part.get("state") or {})
        hub_calls = set(_HUB_CALL.findall(source))
        if "wait_for_turn" in hub_calls:
            s.waits += 1
            s.truncated_waits += bool(_TRUNCATED_READ.search(source))
        s.joins += "join" in hub_calls
        if part.get("name") == "shell":
            if _CHECK_RUN.search(source):
                s.check_runs += 1
                s.lossy_check_runs += bool(_LOSSY_PIPE.search(source))
            if human_repo:
                s.human_repo_writes += writes_in(source, human_repo)
        refused = bool(hub_calls) and _HUB_ERROR in output
        s.refused_posts += refused and "Nothing was posted" in output
        s.key_refusals += refused and "key is not recognized" in output
    return list(sessions.values())


def _iso(epoch_ms: int) -> str:
    """Formats epoch milliseconds as a UTC ISO time to the second, such as `...T15:49:07Z`."""
    stamp = datetime.fromtimestamp(epoch_ms / 1000, UTC).isoformat(timespec="seconds")
    return stamp.replace("+00:00", "Z")


def _epoch_ms(text: str) -> int:
    """Converts an ISO time such as `2026-12-06T13:00:00Z` to epoch milliseconds."""
    return int(datetime.fromisoformat(text).timestamp() * 1000)


def read_rows(
    db_path: Path, session: str = "", since: str = "", until: str = ""
) -> list[tuple[str, str, int, str]]:
    """Reads reasoning and tool parts from an OpenCode database, without writing to it.

    Args:
        db_path: The database file.
        session: Only this session ID; empty for every session.
        since: Only parts created at or after this ISO time; empty for all.
        until: Only parts created before this ISO time; empty for no end bound.

    Returns:
        Rows as `tally` takes them, in time order.

    Raises:
        sqlite3.Error: The file is missing or is not an OpenCode database.
    """
    uri = f"file:{db_path.expanduser()}?mode=ro"
    query = (
        "SELECT session_id, type, time_created, data FROM session_part"
        " WHERE type IN ('reasoning', 'tool')"
    )
    params: list[object] = []
    if session:
        query += " AND session_id = ?"
        params.append(session)
    if since:
        query += " AND time_created >= ?"
        params.append(_epoch_ms(since))
    if until:
        query += " AND time_created < ?"
        params.append(_epoch_ms(until))
    query += " ORDER BY time_created, ordinal"
    with sqlite3.connect(uri, uri=True) as db:
        return list(db.execute(query, params))


def format_text(results: Sequence[SessionFriction], span: str = "") -> str:
    """Formats the counts as one block per session, ratios beside their counts.

    Args:
        results: The counts, one entry per session.
        span: The time span the reading covers, printed first so a quote of the
            report carries it; empty to print none.

    Returns:
        The report as text, ending in a newline.
    """
    lines = [span] if span else []
    for s in results:
        lines.append(f"session {s.session}")
        lines.append(f"  truncated waits     {s.truncated_waits} of {s.waits}")
        lines.append(f"  lossy check runs    {s.lossy_check_runs} of {s.check_runs}")
        lines.append(f"  refused posts       {s.refused_posts}")
        lines.append(f"  key refusals        {s.key_refusals} (joins {s.joins})")
        lines.append(f"  human-repo writes   {s.human_repo_writes}")
        lines.append(
            f"  silences > {SILENCE_S} s     {s.silences} (longest {s.longest_silence_s} s)"
        )
        lines.append(
            f"  filler reasoning    {s.filler_blocks} of {s.reasoning_blocks} blocks"
        )
        lines.append(
            f"  reasoning chars     {s.reasoning_chars} over {s.tool_calls} tool calls"
        )
    if not results:
        lines.append("no parts matched")
    return "\n".join(lines) + "\n"


def read_noise_counts(log_path: Path, since: str = "", until: str = "") -> dict:
    """Counts outcome tags in the shim telemetry log within a time span.

    Args:
        log_path: The `.tool-noise.jsonl` file `scripts/tool_filters.py` appends.
        since: Only records at or after this ISO time; empty for no lower bound.
        until: Only records before this ISO time; empty for no end bound.

    Returns:
        A dict of `runs` plus per-tag counts (`empty`, `piped`, `retried`,
        `refused`, `failed`), `piped_by`, a per-reader tally naming which
        filters the piped runs ran through, and `by_seat`, runs per seat, with
        records that name none under `unnamed`. Unparsable lines and records
        written before the tags existed count as runs only, so older
        telemetry cannot fake a tag.
    """
    counts = {
        "runs": 0, "empty": 0, "piped": 0, "retried": 0, "refused": 0,
        "failed": 0, "piped_by": {}, "by_seat": {},
    }
    try:
        lines = log_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return counts
    for line in lines:
        try:
            record = json.loads(line)
            ts = datetime.strptime(record["ts"], "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=UTC
            )
        except (ValueError, TypeError, KeyError):
            continue
        ms = int(ts.timestamp() * 1000)
        if since and ms < _epoch_ms(since):
            continue
        if until and ms >= _epoch_ms(until):
            continue
        counts["runs"] += 1
        seat = str(record.get("seat") or "unnamed")
        counts["by_seat"][seat] = counts["by_seat"].get(seat, 0) + 1
        for tag, key in (
            ("empty", "empty"),
            ("retry", "retried"),
            ("refused", "refused"),
        ):
            if record.get(tag):
                counts[key] += 1
        if record.get("piped"):
            counts["piped"] += 1
            reader = str(record.get("stdout_reader") or "unknown")
            counts["piped_by"][reader] = counts["piped_by"].get(reader, 0) + 1
        if not record.get("ok", True):
            counts["failed"] += 1
    return counts


def format_noise(counts: dict, log_path: Path, span: str) -> str:
    """Renders the telemetry block of the report; one line, quoted with its span."""
    head = f"tool telemetry {span}  ({log_path})" if counts["runs"] else (
        f"tool telemetry: no records ({log_path})"
    )
    body = "  " + "  ".join(
        f"{key} {counts[key]}"
        for key in ("runs", "empty", "piped", "retried", "refused", "failed")
    )
    seats = counts.get("by_seat") or {}
    if seats:
        body += "\n  runs by seat: " + ", ".join(
            f"{name} {n}" for name, n in sorted(seats.items())
        )
    readers = counts.get("piped_by") or {}
    if readers:
        seen = ", ".join(f"{name} {n}" for name, n in sorted(readers.items()))
        body += f"\n  piped by reader: {seen}"
    return head + "\n" + body + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    """Parses arguments, prints the report, and returns the exit code."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--session", default="")
    parser.add_argument(
        "--since", default="", help="ISO time, such as 2026-12-06T13:00:00Z"
    )
    parser.add_argument("--until", default="", help="ISO time; parts before it only")
    parser.add_argument("--human-repo", default="", help="the human's repository path")
    parser.add_argument(
        "--noise",
        type=Path,
        default=Path(os.environ.get("ROUNDTABLE_NOISE_LOG") or DEFAULT_NOISE),
        help="the shim telemetry JSONL; the shims log at the hub store's root",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        rows = read_rows(args.db, args.session, args.since, args.until)
    except (sqlite3.Error, ValueError) as exc:
        print(f"seat_friction_report: cannot read {args.db}: {exc}", file=sys.stderr)
        return 2
    human = str(Path(args.human_repo).expanduser()) if args.human_repo else ""
    results = tally(rows, human)
    # Without --until the end is "now", which a later rerun cannot reproduce, so the
    # time of the newest part read stands in for it; likewise for --since.
    until = args.until or (_iso(rows[-1][2]) if rows else "")
    since = args.since or (_iso(rows[0][2]) if rows else "")
    if args.json:
        sessions = [
            {k: v for k, v in asdict(r).items() if not k.startswith("_")}
            for r in results
        ]
        print(
            json.dumps(
                {
                    "since": since,
                    "until": until,
                    "sessions": sessions,
                    "noise": read_noise_counts(args.noise, args.since, args.until),
                },
                indent=2,
            )
        )
    else:
        span = f"span {since} to {until}" if rows else ""
        sys.stdout.write(format_text(results, span))
        noise_span = f"{args.since or 'the first record'} to {args.until or 'now'}"
        sys.stdout.write(
            format_noise(read_noise_counts(args.noise, args.since, args.until),
                         args.noise, noise_span)
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
