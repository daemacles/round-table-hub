#!/usr/bin/env python3
"""Counts the slips logged in docs/notes/context-slips.md and flags kinds worth a check.

Jim asked for the slip counts to feed which rules get enforced in code, and what gets
injected into prompts where code cannot reach; he and the seats read them once there is
enough data to act on (transcript of 2026-12-06, entry 2756; `docs/notes/grab-bag-plan.md`,
item 5). Every count prints its denominator, because a count with no `n` invites the
over-reading slip row 55 records (entry 2760).

Usage: `python3 scripts/slip_stats.py [path]`, with the slips log as the default path.
Prints the report and exits 0; exits 2 when the file has no slip table.
"""

import argparse
import sys
from collections import Counter
from pathlib import Path

DEFAULT_LOG = (
    Path(__file__).resolve().parent.parent / "docs" / "notes" / "context-slips.md"
)

# Kinds with at least this many rows and no check in code are flagged as candidates.
FLAG_AT = 3

# How the hub guards each kind today. Only a check in code counts as enforcement; every
# kind not listed here relies on the prompt alone. `unread result` is covered for commit
# hashes only, by a warning on the post (src/roundtable/hash_check.py).
ENFORCED_IN_CODE = {"unread result": "hash_check.py warns, commit hashes only"}

# The columns of the slips table, in order.
COLUMNS = (
    "#",
    "date",
    "seat",
    "entry",
    "kind",
    "claimed",
    "record",
    "caught",
    "near",
)


def parse_rows(text: str) -> list[dict[str, str]]:
    """Reads the slip rows from the log's Markdown table.

    Args:
        text: The whole slips log.

    Returns:
        One mapping per row, keyed by `COLUMNS`, cells stripped. Rows whose first cell is
        not a number, such as the header and its rule, are skipped.
    """
    rows = []
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < len(COLUMNS) or not cells[0].isdigit():
            continue
        rows.append(
            dict(zip(COLUMNS, cells[: len(COLUMNS) - 1] + [cells[-1]], strict=True))
        )
    return rows


def near_compaction(cell: str) -> str:
    """Reduces a Near compaction cell to `yes`, `no` or `unknown`.

    Cells often explain themselves after the answer, such as `no - posted 08:38`; only the
    first word is the answer. Anything else counts as unknown.
    """
    first = cell.lower().replace("-", " ").replace(":", " ").replace("(", " ").split()
    word = first[0] if first else ""
    return word if word in ("yes", "no") else "unknown"


def seats(cell: str) -> list[str]:
    """Splits a Seat cell naming several seats into each seat's name."""
    return [s.strip() for s in cell.split(",") if s.strip()]


def _share(count: int, total: int) -> str:
    """Formats a count with its denominator."""
    return f"{count}/{total}"


def report(rows: list[dict[str, str]]) -> str:
    """Builds the plain-text report: counts by seat, kind and compaction, then flags.

    Args:
        rows: Rows from `parse_rows`.

    Returns:
        The report, one fact per line, every count shown against its denominator.
    """
    n = len(rows)
    by_seat: Counter[str] = Counter()
    for row in rows:
        by_seat.update(seats(row["seat"]))
    by_kind = Counter(row["kind"].strip("`") for row in rows)
    by_near = Counter(near_compaction(row["near"]) for row in rows)
    lines = [
        f"Slips logged: n={n}",
        "",
        "By seat (a row naming two seats counts for each):",
    ]
    lines += [f"  {seat}: {_share(c, n)}" for seat, c in by_seat.most_common()]
    lines += ["", "By kind:"]
    for kind, c in by_kind.most_common():
        guard = ENFORCED_IN_CODE.get(kind, "prompt only")
        lines.append(f"  {kind}: {_share(c, n)} ({guard})")
    lines += ["", "Near a compaction:"]
    lines += [f"  {k}: {_share(by_near[k], n)}" for k in ("yes", "no", "unknown")]
    flagged = [
        (kind, c)
        for kind, c in by_kind.most_common()
        if c >= FLAG_AT and kind not in ENFORCED_IN_CODE
    ]
    lines += [
        "",
        f"Candidates for a check or a prompt injection ({FLAG_AT}+ rows, no code):",
    ]
    lines += [f"  {kind}: {_share(c, n)}" for kind, c in flagged] or ["  none"]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """Prints the report for the log named on the command line, or the default log.

    Returns:
        0 after printing, or 2 when the file has no slip rows.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", nargs="?", type=Path, default=DEFAULT_LOG)
    args = parser.parse_args(argv)
    rows = parse_rows(args.path.read_text(encoding="utf-8"))
    if not rows:
        print(f"slip stats: no slip rows in {args.path}", file=sys.stderr)
        return 2
    print(report(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
