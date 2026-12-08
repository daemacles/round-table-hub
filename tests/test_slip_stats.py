"""Tests for the slip counts that feed which rules get a check in code.

Jim asked for counts by seat, kind and compaction proximity, read when there is enough
data to act on (transcript of 2026-12-06, entry 2756; plan item 5). These tests pin that
every count shows its denominator, which kinds are flagged, and that a landing which
changes the slips log prints the report while one that does not stays quiet.
"""

import shutil
import sys
from pathlib import Path

import pytest
from test_land import (
    add_branch,
    approval,
    git,
    repo,  # noqa: F401 - the fixture, reused under its own name
    run,
    write_ledger,
)

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "scripts"))

import slip_stats

HEADER = (
    "| # | Date | Seat | Entry | Kind | What was claimed | What the record shows | "
    "Caught by | Near compaction |\n|---|---|---|---|---|---|---|---|---|\n"
)


def row(n: int, seat: str, kind: str, near: str, caught: str = "x") -> str:
    """Returns one slips-table row with filler in columns the count helpers ignore."""
    return f"| {n} | 2026-12-06 | {seat} | {100 + n} | {kind} | c | r | {caught} | {near} |\n"


def test_every_count_carries_its_denominator() -> None:
    text = (
        HEADER
        + row(1, "A", "phantom event", "yes - just after")
        + row(2, "B", "guessed id", "no")
    )
    out = slip_stats.report(slip_stats.parse_rows(text))
    assert "Slips logged: n=2" in out
    assert "A: 1/2" in out and "B: 1/2" in out
    assert "yes: 1/2" in out and "no: 1/2" in out and "unknown: 0/2" in out


def test_a_row_naming_two_seats_counts_for_each() -> None:
    out = slip_stats.report(
        slip_stats.parse_rows(HEADER + row(1, "A, B", "misattribution", "no"))
    )
    assert "A: 1/1" in out and "B: 1/1" in out


def test_only_frequent_kinds_without_a_check_in_code_are_flagged() -> None:
    rows = [row(i, "A", "phantom event", "no") for i in range(1, 4)]
    rows += [row(i, "A", "unread result", "no") for i in range(4, 8)]
    rows += [row(8, "A", "guessed id", "no")]
    out = slip_stats.report(slip_stats.parse_rows(HEADER + "".join(rows)))
    flagged = out.split("Candidates")[1]
    assert "phantom event: 3/8" in flagged
    assert "unread result" not in flagged  # covered by the hash check
    assert "guessed id" not in flagged  # below the mark


def test_caught_by_matrix_counts_self_peer_human_and_check() -> None:
    text = HEADER + "".join(
        [
            row(1, "A", "unread result", "no", "A itself, 101"),
            row(2, "A", "unread result", "no", "self-noticed, 102"),
            row(3, "A", "unread result", "no", "B, 103"),
            row(4, "A", "unread result", "no", "B, 104; A, 105"),
            row(5, "A", "unread result", "no", "Jim, in chat"),
            row(6, "A, B", "unread result", "no", "B, 107"),
            row(7, "B", "unread result", "no", "Carl, 108"),
            row(8, "B", "unread result", "no", "`land.sh --check-owns`"),
        ]
    )
    rows = slip_stats.parse_rows(text)
    matrix = slip_stats.caught_by_matrix(rows)
    assert matrix["authors"] == ["A", "B"]
    assert matrix["columns"] == ["A", "B", "Jim", "Carl", "check"]
    assert matrix["totals"] == {"A": 6, "B": 3}
    assert matrix["counts"]["A"] == {"A": 3, "B": 3, "Jim": 1}
    assert matrix["counts"]["B"] == {"B": 1, "Carl": 1, "check": 1}
    assert matrix["self_caught"] == {"A": 3, "B": 1}
    assert matrix["peer_caught"] == {"A": 4, "B": 1}

    out = slip_stats.report(rows)
    assert "Caught by vs author" in out
    tokenized = [line.split() for line in out.splitlines()]
    assert ["author", "A", "B", "Jim", "Carl", "check", "total", "self", "peer"] in tokenized
    assert ["A", "3", "3", "1", "0", "0", "6", "3/6", "4/6"] in tokenized
    assert ["B", "0", "1", "0", "1", "1", "3", "1/3", "1/3"] in tokenized


def test_hub_warning_with_followup_seat_counts_as_check_and_ignores_workspace() -> None:
    names = ["Claude", "QwenFlash", "Gemini", "Jim"]
    # Regression guard for live log rows 11, 57, and 76 (#4370).
    assert slip_stats.catchers(
        "The hub's hash warning, in the reply to 976, confirmed from the reflog by QwenFlash in 978",
        names,
        ["Claude"],
    ) == ["check"]
    assert slip_stats.catchers(
        "hub warning; corrected by QwenFlash, #3620",
        names,
        ["QwenFlash"],
    ) == ["check"]
    assert slip_stats.catchers(
        "Hub refusal of the post itself, 2884",
        names,
        ["QwenFlash"],
    ) == ["check"]
    assert slip_stats.catchers(
        "The hub's hash warning caught it and QwenFlash noted it later",
        names,
        ["Claude"],
    ) == ["check"]
    # Regression guard for row 22: possessive workspace name must not credit Jim.
    assert slip_stats.catchers(
        "Claude, 1206, from Jim's repository",
        names,
        ["Claude"],
    ) == ["Claude"]
    # Secondary correction after a peer catch stays attributed to the catching seat.
    assert slip_stats.catchers(
        "Claude, 1002, and Gemini, 1003; mechanism corrected by Claude, 1008",
        names,
        ["QwenFlash"],
    ) == ["Claude", "Gemini"]


def test_live_log_caught_by_matrix_matches_verified_counts() -> None:
    rows = slip_stats.parse_rows(slip_stats.DEFAULT_LOG.read_text(encoding="utf-8"))
    names = slip_stats.known_names(rows)
    by_num = {r["#"]: r for r in rows}
    assert slip_stats.catchers(by_num["11"]["caught"], names, ["Claude"]) == ["check"]
    assert slip_stats.catchers(by_num["57"]["caught"], names, ["QwenFlash"]) == ["check"]
    assert slip_stats.catchers(by_num["76"]["caught"], names, ["QwenFlash"]) == ["check"]

    # Pin exact counts to the historical prefix through row 88 so appending new
    # entries to the live append-only slip log does not break historical assertions.
    through_88 = [r for r in rows if r["#"].isdigit() and int(r["#"]) <= 88]
    matrix = slip_stats.caught_by_matrix(through_88)
    assert "Jim" not in matrix["columns"]
    # Jim may catch a slip, but only a row whose Caught by cell credits him by name,
    # such as `Jim, #5414`, may count him; a phrase like `Jim's repository` in a cell
    # names a workspace, not a catcher.
    for row in rows:
        found = slip_stats.catchers(row["caught"], names, slip_stats.seats(row["seat"]))
        if "Jim" in found:
            assert row["caught"].startswith("Jim,"), f"row {row['#']}: {row['caught']}"
    assert matrix["counts"]["QwenFlash"]["check"] == 3
    assert matrix["counts"]["Claude"]["check"] == 2
    assert matrix["self_caught"]["Gemini"] == 3
    assert "Caught by vs author" in slip_stats.report(rows)


@pytest.mark.parametrize(
    ("cell", "expected"),
    [
        ("yes", "yes"),
        ("no: the ids were inferred", "no"),
        ("unknown - a seat", "unknown"),
        ("", "unknown"),
    ],
)
def test_a_near_compaction_cell_is_read_by_its_first_word(
    cell: str, expected: str
) -> None:
    assert slip_stats.near_compaction(cell) == expected


def test_the_live_log_parses() -> None:
    # Guards against a table change that would make the report silently count nothing.
    assert slip_stats.main([]) == 0


def test_a_file_with_no_rows_is_an_error(tmp_path: Path) -> None:
    empty = tmp_path / "slips.md"
    empty.write_text("# nothing here\n")
    assert slip_stats.main([str(empty)]) == 2


def _with_slips_log(repo: Path) -> None:  # noqa: F811
    """Gives the test repository the script and a slips log on main."""
    shutil.copy(_ROOT / "scripts" / "slip_stats.py", repo / "scripts" / "slip_stats.py")
    notes = repo / "docs" / "notes"
    notes.mkdir(parents=True)
    (notes / "context-slips.md").write_text(HEADER + row(1, "A", "phantom event", "no"))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "slips log")


def test_a_landing_that_adds_a_slip_prints_the_counts(repo: Path) -> None:  # noqa: F811
    _with_slips_log(repo)
    git(repo, "checkout", "-q", "-b", "agents/slip")
    log = repo / "docs" / "notes" / "context-slips.md"
    log.write_text(log.read_text() + row(2, "B", "guessed id", "yes"))
    git(repo, "commit", "-qam", "slip row")
    git(repo, "checkout", "-q", "main")
    write_ledger(
        repo,
        {
            "id": "T1",
            "branch": "agents/slip",
            "status": "pushed",
            "reviews": [approval(repo, "agents/slip")],
        },
    )

    out = run(repo, "--only", "agents/slip")

    assert out.returncode == 0, out.stderr
    assert "Slips logged: n=2" in out.stdout


def test_a_landing_that_leaves_the_log_alone_prints_nothing_of_it(repo: Path) -> None:  # noqa: F811
    _with_slips_log(repo)
    add_branch(repo, "agents/other", "other.txt")
    write_ledger(
        repo,
        {
            "id": "T1",
            "branch": "agents/other",
            "status": "pushed",
            "reviews": [approval(repo, "agents/other")],
        },
    )

    out = run(repo, "--only", "agents/other")

    assert out.returncode == 0, out.stderr
    assert "Slips logged" not in out.stdout
