"""Pinning tests for the standing-rule lifecycle table in `docs/standing-prompt.md`.

Invariants: every bold working rule under `## Working rules` in `docs/standing-prompt.md`
must appear in the `### Rule lifecycle` table with a recognized status, non-empty evidence,
and non-empty retirement criterion (PMB analysis section 3 item 5, transcript entry 3363).
"""

from __future__ import annotations

import re
from pathlib import Path

DOC_PATH = Path(__file__).resolve().parent.parent / "docs" / "standing-prompt.md"
VALID_STATUSES = frozenset({"active", "code-enforced", "retired"})
EXPECTED_HEADERS = ("Rule", "Status", "Evidence", "Retire when")


def parse_working_rules_and_lifecycle(
    markdown: str,
) -> tuple[list[str], list[tuple[str, str, str, str]]]:
    """Extract bold working rules and lifecycle table rows from `docs/standing-prompt.md`.

    Args:
        markdown: Full markdown contents of `docs/standing-prompt.md`.

    Returns:
        Normalized working-rule titles and parsed 4-column lifecycle rows.

    Raises:
        ValueError: Required headings or table headers are missing or malformed.
    """
    working_marker = "\n## Working rules\n"
    lifecycle_marker = "\n### Rule lifecycle\n"
    if working_marker not in markdown or lifecycle_marker not in markdown:
        raise ValueError("missing Working rules or Rule lifecycle section")
    rules_body = markdown.split(working_marker, 1)[1].split(lifecycle_marker, 1)[0]
    lifecycle_body = markdown.split(lifecycle_marker, 1)[1]

    rules: list[str] = []
    for block in rules_body.split("\n\n"):
        stripped = block.lstrip()
        if not stripped.startswith("**"):
            continue
        match = re.match(r"^\*\*(.+?)\*\*", stripped, flags=re.DOTALL)
        if match:
            title = " ".join(match.group(1).split()).rstrip(".")
            rules.append(title)

    table_lines = [line.strip() for line in lifecycle_body.splitlines() if line.strip().startswith("|")]
    if len(table_lines) < 3:
        raise ValueError("lifecycle table must have header, separator, and data rows")
    headers = tuple(cell.strip() for cell in table_lines[0].strip("|").split("|"))
    if headers != EXPECTED_HEADERS:
        raise ValueError(f"unexpected lifecycle table headers: {headers!r}")

    rows: list[tuple[str, str, str, str]] = []
    for raw in table_lines[2:]:
        cells = [cell.strip() for cell in raw.strip("|").split("|")]
        if len(cells) != 4:
            raise ValueError(f"expected 4 cells in lifecycle row, got {cells!r}")
        rows.append((cells[0], cells[1], cells[2], cells[3]))
    return rules, rows


def validate_lifecycle(markdown: str) -> None:
    """Validate 1-to-1 rule coverage, allowed statuses, and populated evidence/retire cells.

    Args:
        markdown: Markdown content formatted like `docs/standing-prompt.md`.

    Raises:
        AssertionError: Coverage mismatch, invalid status, or blank cell detected.
    """
    rules, rows = parse_working_rules_and_lifecycle(markdown)
    table_rules = [row[0] for row in rows]
    assert len(table_rules) == len(set(table_rules)), "duplicate rule in lifecycle table"
    missing = [rule for rule in rules if rule not in set(table_rules)]
    extra = [rule for rule in table_rules if rule not in set(rules)]
    assert not missing, f"working rules missing from lifecycle table: {missing}"
    assert not extra, f"unknown rules in lifecycle table: {extra}"
    for rule, status, evidence, retire_when in rows:
        assert status in VALID_STATUSES, f"invalid status {status!r} for {rule!r}"
        assert evidence, f"missing evidence for {rule!r}"
        assert retire_when, f"missing retire-when criterion for {rule!r}"


def test_standing_prompt_rules_have_complete_lifecycle_table() -> None:
    content = DOC_PATH.read_text(encoding="utf-8")
    rules, rows = parse_working_rules_and_lifecycle(content)
    assert len(rules) >= 19
    assert len(rows) == len(rules)
    validate_lifecycle(content)


def test_f14_rules_and_rows_are_pinned() -> None:
    """Pins the F14 additions: each new rule appears as prose and as a table row.

    The cadence rule is enforced by `TaskBook.check` and the notes-append gate,
    and the answer-first rule is Jim's standing instruction (entry #5225); a
    future rule sweep must delete the row with the rule, not the rule alone.
    """
    content = DOC_PATH.read_text(encoding="utf-8")
    _rules, rows = parse_working_rules_and_lifecycle(content)
    table_rules = {row[0] for row in rows}
    for title in ("Keep the notes cadence", "Answer a general question once"):
        assert f"**{title}.**" in content, f"{title!r} missing from Working rules"
        assert title in table_rules, f"{title!r} missing from lifecycle table"
    statuses = {row[0]: row[1] for row in rows}
    assert statuses["Keep the notes cadence"] == "code-enforced"
    assert statuses["Answer a general question once"] == "active"


def test_validate_lifecycle_rejects_missing_rule_or_blank_retire_when() -> None:
    content = DOC_PATH.read_text(encoding="utf-8")
    with_extra_rule = content.replace(
        "\n### Rule lifecycle\n",
        "\n**Undocumented rule.** Never skip validation.\n\n### Rule lifecycle\n",
    )
    try:
        validate_lifecycle(with_extra_rule)
    except AssertionError as exc:
        assert "Undocumented rule" in str(exc)
    else:
        raise AssertionError("expected AssertionError for undocumented rule")

    blanked_retire = content.replace(
        "| Review the exact tip | code-enforced |",
        "| Review the exact tip | bogus |",
    )
    try:
        validate_lifecycle(blanked_retire)
    except AssertionError as exc:
        assert "invalid status" in str(exc)
    else:
        raise AssertionError("expected AssertionError for invalid status")
