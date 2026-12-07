"""Tests for `scripts/check_md_tables.py`, the markdown table row check.

A pipe table fails silently: the source looks fine and the rendered page shifts a column, so this
is the kind of defect a reader sees and an author never does (transcript entry 1752). The rules
are pure functions over a file's text, so most of this file writes no git history; the exception
is `--diff`, whose whole job is to tell a row this change added from a row it merely left alone.

Two behaviours carry the weight. A row is counted the way GitHub counts it, which means an escaped
pipe is a character and a bare pipe inside code is a boundary - get that wrong and the checker
disagrees with the renderer, which is worse than no checker. And `--diff` must read a table's
header even when the header was not added, because the header is what decides whether an added row
is wrong.

The script is a standalone program, not an installed module, so it is imported by path.
"""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent


def _load_module():
    """Imports `scripts/check_md_tables.py` by path and returns the module."""
    spec = importlib.util.spec_from_file_location(
        "check_md_tables", _ROOT / "scripts" / "check_md_tables.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_md_tables"] = module
    spec.loader.exec_module(module)
    return module


tables = _load_module()

_HEADER = "| # | Check | Phase |"
_SEP = "|---|---|---|"


def find(text: str, only: set[int] | None = None) -> list[str]:
    """Returns the reasons this module reports for `text`, as file `doc.md`."""
    return [f.reason for f in tables.check_text("doc.md", text, only)]


def table(*rows: str) -> str:
    """A three-column table with `rows` beneath the header and separator."""
    return "\n".join([_HEADER, _SEP, *rows])


# ----- What a row counts as ---------------------------------------------------------------------


def test_a_row_with_the_header_count_is_not_reported() -> None:
    """The ordinary case, so every other test's silence means something."""
    assert find(table("| 1 | Join | 2 |")) == []


def test_a_row_short_of_its_header_is_reported() -> None:
    """The defect that started this: five cells in a six-column table, invisible in the source."""
    reasons = find(table("| 1 Join | 2 |"))
    assert len(reasons) == 1
    assert "2 cells" in reasons[0] and "header on line 1 has 3" in reasons[0]


def test_a_row_long_of_its_header_is_reported() -> None:
    """An extra cell shifts nothing visible in the source either, and truncates on the page."""
    assert any(
        "4 cells" in reason for reason in find(table("| 1 | Join | 2 | extra |"))
    )


def test_an_escaped_pipe_is_a_character_not_a_boundary() -> None:
    r"""An escaped pipe is a character, not a cell boundary.

    `\|` is how a pipe is written inside a cell, so counting it as a boundary would report
    the correct spelling as the defect.
    """
    assert find("| a | b\\|c |") == []
    assert tables.cell_count("| a | b\\|c |") == 2


def test_a_bare_pipe_in_code_is_reported_even_when_the_counts_agree() -> None:
    """The case a cell count alone cannot see.

    The row below reads as three cells, the same as its header, because the pipe inside the code
    span becomes the boundary the author forgot. Nothing shifts on the page, and the code span
    still breaks in half across two cells. `README.md:169` was this and a ragged row at once.
    """
    text = "| x | y | z |\n|---|---|---|\n| `a|b` | c |\n"
    reasons = find(text)
    assert len(reasons) == 1
    assert "unescaped |" in reasons[0] and "write \\|" in reasons[0]


def test_a_pipe_that_is_a_real_boundary_is_not_reported() -> None:
    """A pipe between cells is what a pipe is for; only one that ends a cell early is news."""
    assert find("| x | y | z |\n|---|---|---|\n| a | b | c |\n") == []


# ----- What is not a table ----------------------------------------------------------------------


def test_a_table_inside_a_code_fence_is_not_reported() -> None:
    """Documented examples of broken tables are documentation, not defects."""
    text = "Example:\n\n```markdown\n| a | b |\n|---|---|\n| 1 |\n```\n"
    assert find(text) == []


def test_a_managed_block_is_not_reported() -> None:
    """`dexiotites` rewrites its own block, so a seat could not fix a row inside it."""
    text = "<!-- dexiotites:begin -->\n| a | b |\n|---|---|\n| 1 |\n<!-- dexiotites:end -->\n"
    assert find(text) == []


def test_a_line_marked_allow_is_not_reported() -> None:
    """A row that is right as written opts out, the same convention as `md-wrap: allow`."""
    text = table("| 1 | two <!-- md-table: allow -->")
    assert find(text) == []


def test_pipes_without_a_separator_are_not_a_table() -> None:
    """The renderer needs the separator row, and so does this check, or prose becomes findings."""
    assert find("| a | b |\n| 1 |") == []


def test_a_fenced_example_does_not_make_the_next_row_a_header() -> None:
    """Context has to survive the fence.

    The table after an example must be measured against its own header, not a row inside the
    example.
    """
    text = "```\n| a |\n|---|\n```\n\n" + table("| 1 | two | three |")
    assert find(text) == []


# ----- Scope: what a change is answerable for ----------------------------------------------------


def git_repo(tmp_path: Path, name: str, text: str) -> Path:
    """Writes `text` to `name` in a fresh one-commit repository and returns the repository."""
    (tmp_path / name).write_text(text, encoding="utf-8")
    run = lambda *args: subprocess.run(
        ["git", *args], cwd=tmp_path, check=True, capture_output=True, text=True
    )
    run("init", "-q")
    run("add", ".")
    run("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base")
    return tmp_path


def test_diff_reports_an_added_ragged_row_against_an_untouched_header(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    """The header was not added and still decides.

    Scoping only the reported row, and reading the whole table for context, is the difference
    between a gate that asks a branch to fix its own row and one that cannot see the row at all.
    """
    repo = git_repo(
        tmp_path, "doc.md", _HEADER + "\n" + _SEP + "\n| 1 | two | three |\n"
    )
    (repo / "doc.md").write_text(
        _HEADER + "\n" + _SEP + "\n| 1 | two | three |\n| 4 five | six |\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(repo)
    assert tables.main(["--diff", "HEAD"]) == 1
    printed = capsys.readouterr().out
    assert "doc.md:4: 2 cells, its header on line 1 has 3" in printed


def test_diff_leaves_a_row_the_change_did_not_add_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    """A branch is not asked to repair a table it did not write, only to keep its own rows right."""
    repo = git_repo(tmp_path, "doc.md", _HEADER + "\n" + _SEP + "\n| 1 short |\n")
    (repo / "doc.md").write_text(
        _HEADER + "\n" + _SEP + "\n| 1 short |\n\nProse added by this change.\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(repo)
    assert tables.main(["--diff", "HEAD"]) == 0
    assert "1 changed files of 1" in capsys.readouterr().out


def test_a_clean_run_says_what_it_checked(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    """A pass and an empty run are different news; only one of them should read as a pass."""
    git_repo(tmp_path, "doc.md", _HEADER + "\n" + _SEP + "\n| 1 | two | three |\n")
    assert tables.main([str(tmp_path)]) == 0
    assert "markdown tables: no findings (1 files)" in capsys.readouterr().out


# ----- Running it -------------------------------------------------------------------------------


def test_a_missing_path_is_a_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    """Exit 2 means nothing was checked, which a reviewer must not read as a clean table."""
    assert tables.main([str(tmp_path / "absent.md")]) == 2
    assert "no such path" in capsys.readouterr().err


def test_the_repositorys_own_tables_are_clean() -> None:
    """The guard starts green on `main`.

    A gate that reports findings on the trunk is a gate that gets switched off
    (docs/notes/meta-log.md, row 40).
    """
    assert tables.main([str(_ROOT)]) == 0


def test_a_row_without_a_leading_pipe_is_still_a_row() -> None:
    """A short row missing its leading pipe still renders as a short row."""
    reasons = find(table("1 | Join", "| 2 |"))
    assert [r.split(",")[0] for r in reasons] == ["2 cells", "1 cells"]


def test_a_new_block_or_a_blank_line_ends_the_table() -> None:
    """A heading, list item, or quote after a table is its own block, not a short row."""
    for after in ("## Next", "- item", "> quote", "1. step", ""):
        assert find(table("| 1 | Join | 2 |", after, "loose | text")) == []


def test_indented_ragged_row_is_reported() -> None:
    """An indented row inside a list or quote is still part of the table and checked."""
    reasons = find(table("  | 1 | 2 |"))
    assert len(reasons) == 1 and "2 cells" in reasons[0]


def test_leading_pipe_omitted_gfm_table_catches_ragged_row() -> None:
    """A full GFM table written without outer pipes checks its rows against the header."""
    text = "a | b | c\n---|---|---\n1 | 2\n"
    reasons = find(text)
    assert len(reasons) == 1 and "2 cells" in reasons[0]


def test_ragged_separator_row_is_reported() -> None:
    """A separator row with fewer cells than the header fails rendering in GFM."""
    text = "| a | b | c |\n|---|---|\n| 1 | 2 | 3 |\n"
    reasons = find(text)
    assert len(reasons) == 1 and "separator has 2 cells" in reasons[0]

