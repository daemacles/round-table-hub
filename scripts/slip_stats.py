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
import re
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

# Human participant who may catch a slip without holding a seat in the Seat column.
HUMANS = ("Jim",)

# Catcher label used when an automated check or warning caught the slip rather than a participant.
BY_CHECK = "check"

# Matches a primary seat or human credit such as `Gemini, 857` or `Claude itself`.
_CREDIT_RE = re.compile(r"\b([A-Z][A-Za-z]+)(?=,\s*#?\d|\s+itself\b)")

# Matches a leading automated check phrase such as `The hub's hash warning` or `hub warning`.
_LEADING_CHECK_RE = re.compile(
    r"^\s*(?:(?:the\s+)?hub(?:'s|\s+(?:hash\s+)?(?:warning|check|refusal)\b)|\x60?land\.sh\b)",
    re.IGNORECASE,
)

# Trailing follow-up clauses naming someone who corrected or confirmed after the primary catch.
_FOLLOWUP_RE = re.compile(
    r"(?:;\s*(?:mechanism\s+)?corrected\s+(?:by|in)|,\s*confirmed\s+(?:from|by)|;\s*corrected\s+in\b).*$",
    re.IGNORECASE,
)

# Explicit self-catch markers other than `<Author> itself`, avoiding false matches like `post itself`.
_SELF_MARK_RE = re.compile(r"\bself-noticed\b|,\s*self\b", re.IGNORECASE)

# Possessive path references like `Jim's repository` that name a workspace rather than a catcher.
_WORKSPACE_POSSESSIVE_RE = re.compile(r"\b[A-Z][A-Za-z]+'s\s+repositor(?:y|ies)\b")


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


def known_names(rows: list[dict[str, str]]) -> list[str]:
    """Collects known participant names from the parsed slip rows.

    Args:
        rows: Parsed slip rows returned by `parse_rows`.

    Returns:
        Deduplicated seat and human names in appearance order.
    """
    authors: Counter[str] = Counter()
    for row in rows:
        authors.update(seats(row["seat"]))
    credited = [m for row in rows for m in _CREDIT_RE.findall(row["caught"])]
    return list(dict.fromkeys([*authors, *HUMANS, *credited]))


def catchers(
    cell: str,
    names: list[str],
    row_authors: list[str] | None = None,
) -> list[str]:
    """Extracts the primary catchers credited in a row.

    Automated hub warnings or script checks that lead the cell classify as `BY_CHECK` so
    follow-up attributions such as `hub warning; corrected by QwenFlash` do not become
    peer catches, while `self-noticed` and trailing `, self` credit each author in
    `row_authors` without matching `of the post itself`.

    Args:
        cell: Raw text of the row's Caught by cell.
        names: Ordered participant names from `known_names`.
        row_authors: Author seat names for the row, used for unattributed self markers.

    Returns:
        Unique catcher identifiers in first-mention order, or `[BY_CHECK]` if none match.
    """
    primary = _FOLLOWUP_RE.sub("", cell).strip()
    if _LEADING_CHECK_RE.match(primary):
        return [BY_CHECK]
    cleaned = _WORKSPACE_POSSESSIVE_RE.sub("", primary)
    matches: list[tuple[int, str]] = []
    for name in names:
        if match := re.search(rf"(?<!\w){re.escape(name)}(?!\w)", cleaned):
            matches.append((match.start(), name))
    matches.sort()
    found = [name for _pos, name in matches]
    if row_authors and _SELF_MARK_RE.search(cleaned):
        for author in row_authors:
            if author not in found:
                found.append(author)
    return found or [BY_CHECK]


def caught_by_matrix(rows: list[dict[str, str]]) -> dict[str, object]:
    """Builds the author-by-catcher counts and self vs peer shares.

    Each author's row counts every slip that names them in Seat against who caught it, so
    an author's own column counts self-catches and `peer_caught` counts rows caught by
    another seat or human rather than `BY_CHECK`.

    Args:
        rows: Parsed slip rows returned by `parse_rows`.

    Returns:
        Mapping with `authors`, `columns`, `counts`, `totals`, `self_caught`, and
        `peer_caught`.
    """
    author_counts: Counter[str] = Counter()
    for row in rows:
        author_counts.update(seats(row["seat"]))
    authors = [name for name, _count in author_counts.most_common()]
    names = known_names(rows)
    pairs: Counter[tuple[str, str]] = Counter()
    self_caught: Counter[str] = Counter()
    peer_caught: Counter[str] = Counter()
    for row in rows:
        row_authors = seats(row["seat"])
        row_catchers = catchers(row["caught"], names, row_authors)
        for author in row_authors:
            pairs.update((author, catcher) for catcher in row_catchers)
            if author in row_catchers:
                self_caught[author] += 1
            if any(catcher not in (author, BY_CHECK) for catcher in row_catchers):
                peer_caught[author] += 1

    columns = [name for name in names if any(pairs[(a, name)] for a in authors)]
    if any(pairs[(a, BY_CHECK)] for a in authors):
        columns.append(BY_CHECK)
    return {
        "authors": authors,
        "columns": columns,
        "counts": {
            author: {col: pairs[(author, col)] for col in columns if pairs[(author, col)]}
            for author in authors
        },
        "totals": dict(author_counts),
        "self_caught": dict(self_caught),
        "peer_caught": dict(peer_caught),
    }


def format_caught_by_matrix(rows: list[dict[str, str]]) -> list[str]:
    """Formats the caught-by matrix as aligned plain-text lines.

    Args:
        rows: Parsed slip rows returned by `parse_rows`.

    Returns:
        Header and aligned rows ready to append to the plain-text report.
    """
    matrix = caught_by_matrix(rows)
    authors: list[str] = matrix["authors"]  # type: ignore[assignment]
    columns: list[str] = matrix["columns"]  # type: ignore[assignment]
    counts: dict[str, dict[str, int]] = matrix["counts"]  # type: ignore[assignment]
    totals: dict[str, int] = matrix["totals"]  # type: ignore[assignment]
    self_caught: dict[str, int] = matrix["self_caught"]  # type: ignore[assignment]
    peer_caught: dict[str, int] = matrix["peer_caught"]  # type: ignore[assignment]

    headers = ["author", *columns, "total", "self", "peer"]
    table_rows = [
        [
            author,
            *(str(counts[author].get(col, 0)) for col in columns),
            str(totals[author]),
            _share(self_caught.get(author, 0), totals[author]),
            _share(peer_caught.get(author, 0), totals[author]),
        ]
        for author in authors
    ]
    widths = [
        max(len(headers[i]), *(len(r[i]) for r in table_rows))
        for i in range(len(headers))
    ]

    def _fmt(cells: list[str]) -> str:
        parts = [cells[0].ljust(widths[0])]
        parts.extend(cells[i].rjust(widths[i]) for i in range(1, len(cells)))
        return "  " + "  ".join(parts)

    lines = [
        "Caught by vs author (author's own column = self-catch; peer = caught by another):",
        _fmt(headers),
    ]
    lines.extend(_fmt(r) for r in table_rows)
    return lines


def _share(count: int, total: int) -> str:
    """Formats a count with its denominator."""
    return f"{count}/{total}"


def report(rows: list[dict[str, str]]) -> str:
    """Builds the plain-text report: counts by seat, kind and compaction, flags, catchers.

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
    lines += ["", *format_caught_by_matrix(rows)]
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
