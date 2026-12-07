r"""Reports a change to an append-only notes log that does more than add rows.

`docs/notes/context-slips.md` and `docs/notes/meta-log.md` are numbered logs: each row is a
record, and rows are only ever added. The task ledger lets any number of tasks own them at
once, and git merges concurrent appends with `merge=union` (`.gitattributes`), so notes no
longer need a task of their own to land (independent review, proposal 1; gold-list task F7,
transcript entries 3927 and 3941). That freedom is safe only while every change is an
append, so this check holds the line:

  - a numbered row the change deletes, or whose cells saying which record it is it
    rewrites, is reported, since that is history rewritten (`FIXED_CELLS`). A row may
    correct its later cells, a row moved whole into the log's archive was archived, not
    deleted (`ARCHIVE`), and the prose above a table may change like any prose;
  - a row number used twice in a log is reported, which is what a union merge of two
    branches each appending the next number produces, with no conflict to warn anyone.

A log's `APPEND_ONLY` path is checked only when the change touches it.

Usage:
    python3 scripts/check_notes_append.py --diff BASE [--head REV]

Prints findings as `path:line: reason`, then a summary. Exit codes: 0 clean, 1 with
findings, 2 for a git failure.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

# The logs that take appends only. The task ledger reads the same list, so a path exempted
# from its overlap guard is one this check guards (`roundtable.tasks.APPEND_ONLY`).
APPEND_ONLY = ("docs/notes/context-slips.md", "docs/notes/meta-log.md")

# How many leading cells of a numbered row say which record it is; no later change may
# alter them, while the cells after may be corrected. Both logs' histories show such
# corrections landing after review: a meta-log row's Fix and Status follow its fix
# (commit 356f963), and a slip row's Kind and Near compaction were corrected once checked
# (commits ae68a35 and ea40738).
FIXED_CELLS: dict[str, int] = {
    "docs/notes/context-slips.md": 4,
    "docs/notes/meta-log.md": 4,
}

# Where a log's finished rows move to; a row removed from the log that appears there whole
# was archived, not deleted.
ARCHIVE = {"docs/notes/meta-log.md": "docs/notes/meta-log-archive.md"}

# A table row whose first cell is a row number, such as `| 81 | 2026-12-07 | ...`.
_NUMBERED_ROW = re.compile(r"^\|\s*(\d+)\s*\|")


def diff_lines(diff: str, marker: str) -> list[str]:
    """Returns the lines a unified diff removes or adds, without their marker.

    Args:
        diff: `git diff` output for one file.
        marker: `-` for removed lines or `+` for added ones.
    """
    header = marker * 3
    return [
        line[1:]
        for line in diff.splitlines()
        if line.startswith(marker) and not line.startswith(header)
    ]


def cells(row: str) -> list[str]:
    """Returns a table row's cells, trimmed, splitting at unescaped pipes."""
    body = row.strip().removeprefix("|").removesuffix("|")
    return [cell.strip() for cell in re.split(r"(?<!\\)\|", body)]


def row_number(line: str) -> int | None:
    """Returns the row number a log line starts with, or `None` for any other line."""
    match = _NUMBERED_ROW.match(line)
    return int(match.group(1)) if match else None


def duplicate_rows(text: str) -> list[tuple[int, int, int]]:
    """Returns each row number used more than once, with where it first and next appear.

    Args:
        text: A whole log file.

    Returns:
        Tuples of the row number, the line it first appears on and the line repeating it,
        one-based, in the order the repeats appear.
    """
    first: dict[int, int] = {}
    repeats: list[tuple[int, int, int]] = []
    for number, line in enumerate(text.splitlines(), start=1):
        row = row_number(line)
        if row is None:
            continue
        if row in first:
            repeats.append((row, first[row], number))
        else:
            first[row] = number
    return repeats


def allowed_removal(line: str, added: list[str], fixed: int, archive: str) -> bool:
    """Says whether removing one line is an allowed change rather than history rewritten.

    Args:
        line: The removed line.
        added: Every line the same change adds to the log.
        fixed: Leading cells of a row no change may alter.
        archive: The log's archive as the change leaves it, or empty text.

    Returns:
        True for a line that is not a numbered row, a row rewritten with its fixed cells
        kept, or a row that now appears whole in the archive.
    """
    number = row_number(line)
    if number is None:
        # The log's own instructions above its table change like any prose (commit e040020).
        return True
    if archive and line in archive.splitlines():
        return True
    kept = cells(line)[:fixed]
    return any(
        row_number(new) == number and cells(new)[:fixed] == kept for new in added
    )


def check_file(path: str, diff: str, text: str, archive: str = "") -> list[str]:
    """Reports what a change to one append-only log does besides adding rows.

    Args:
        path: The log's repository path, used in findings and to look up its rules.
        diff: The change to it, as `git diff` prints it.
        text: The log as the change leaves it.
        archive: Its archive as the change leaves it, or empty text when it has none.

    Returns:
        Findings as `path:line: reason`; a removed line has no line in the new file, so it
        is reported against line 0 with its text.
    """
    added = diff_lines(diff, "+")
    fixed = FIXED_CELLS.get(path, 4)
    findings = [
        f"{path}:0: deletes row {row_number(line)} or changes its first {fixed} cells - keep"
        f" the record and append a new row instead: {line[:80]}"
        for line in diff_lines(diff, "-")
        if not allowed_removal(line, added, fixed, archive)
    ]
    findings += [
        f"{path}:{again}: row {row} is already line {first} - number the new row after "
        "the last one"
        for row, first, again in duplicate_rows(text)
    ]
    return findings


def _git(args: Sequence[str]) -> str:
    """Runs git in the current directory and returns its output.

    Raises:
        SystemExit: git failed, with status 2 and its message.
    """
    done = subprocess.run(["git", *args], capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise SystemExit(
            f"notes append: git {' '.join(args)} failed: {done.stderr.strip()}"
        )
    return done.stdout


def _read(path: str, head: str | None) -> str:
    """Returns a file as `head` has it, or the working tree when `head` is `None`.

    A file that does not exist there reads as empty text.
    """
    if head:
        done = subprocess.run(
            ["git", "show", f"{head}:{path}"],
            capture_output=True,
            text=True,
            check=False,
        )
        return done.stdout if done.returncode == 0 else ""
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def main(argv: Sequence[str]) -> int:
    """Checks the append-only logs a change touches and prints the findings.

    Args:
        argv: Command-line arguments after the program name.

    Returns:
        0 when clean, 1 with findings; a git failure exits with 2.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--diff", required=True, metavar="BASE", help="revision to diff against"
    )
    parser.add_argument(
        "--head", default=None, help="revision to check; default the working tree"
    )
    args = parser.parse_args(argv)
    findings: list[str] = []
    for path in APPEND_ONLY:
        span = [args.diff, args.head] if args.head else [args.diff]
        diff = _git(["diff", "--no-color", "-U0", *span, "--", path])
        if not diff:
            continue
        text = _read(path, args.head)
        archive = _read(ARCHIVE[path], args.head) if path in ARCHIVE else ""
        findings += check_file(path, diff, text, archive)
    for finding in findings:
        print(finding)
    if findings:
        print(
            f"{len(findings)} finding(s). The notes logs take new rows only: restore the "
            "edited lines and renumber any repeated row."
        )
        return 1
    print("notes append: no findings")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
