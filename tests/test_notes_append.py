"""The notes logs take appended rows from any number of tasks, and never a rewritten record.

Gold-list task F7 (transcript entries 3927 and 3941), from the independent review's
proposal 1: each notes row needed a task of its own, because two tasks could not own the
same log, and rows took four tasks and nine reviews in one evening. Now any number of tasks
may own `docs/notes/context-slips.md` and `docs/notes/meta-log.md`, git unions their
appends, and `scripts/check_notes_append.py` refuses a change that deletes a row, rewrites
the cells saying which record a row is, or leaves a row number used twice - the silent
result of two branches each appending the next number. Every past change to the two logs
passed it when it was written; corrections to a row's later cells and archived rows are
allowed, as that history needs.
"""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest
from test_engine import seated

from roundtable.engine import Refusal

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "check_notes_append", ROOT / "scripts" / "check_notes_append.py"
)
assert _spec is not None and _spec.loader is not None
notes = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(notes)

SLIPS = "docs/notes/context-slips.md"
META = "docs/notes/meta-log.md"
HEAD = "| # | Date | Seat | Entry | Kind | Claim |\n|---|---|---|---|---|---|\n"


def row(n: int, seat: str = "Claude", claim: str = "a claim") -> str:
    """One slip row numbered `n`."""
    return f"| {n} | 2026-12-07 | {seat} | 3900 | unmeasured claim | {claim} |"


def diff_of(old: str, new: str) -> str:
    """A unified diff from `old` to `new`, as git prints one with no context."""
    out = []
    for line in old.splitlines():
        if line not in new.splitlines():
            out.append("-" + line)
    for line in new.splitlines():
        if line not in old.splitlines():
            out.append("+" + line)
    return "\n".join(out)


def check(path: str, old: str, new: str, archive: str = "") -> list[str]:
    """Runs the file check on a change from `old` to `new`."""
    return notes.check_file(path, diff_of(old, new), new, archive)


# ----- What the check allows and refuses -------------------------------------------------------


def test_an_appended_row_passes() -> None:
    old = HEAD + row(1) + "\n"
    assert check(SLIPS, old, old + row(2) + "\n") == []


def test_a_deleted_row_is_refused() -> None:
    old = HEAD + row(1) + "\n" + row(2) + "\n"
    found = check(SLIPS, old, HEAD + row(2) + "\n")
    assert len(found) == 1 and "deletes row 1" in found[0]


def test_a_row_given_to_another_seat_is_refused() -> None:
    old = HEAD + row(1) + "\n"
    assert check(SLIPS, old, HEAD + row(1, seat="Gemini") + "\n")


def test_a_correction_to_a_later_cell_passes() -> None:
    old = HEAD + row(1) + "\n"
    assert check(SLIPS, old, HEAD + row(1, claim="the corrected claim") + "\n") == []


def test_a_row_moved_whole_to_the_archive_passes_and_one_dropped_does_not() -> None:
    old = HEAD + row(1) + "\n" + row(2) + "\n"
    new = HEAD + row(2) + "\n"
    assert check(META, old, new, archive=row(1)) == []
    assert check(META, old, new, archive="")
    # The row must appear in the archive as a whole line: one that only quotes it, or
    # holds it with more text around it, is not the record moved (QwenFlash, #4379).
    assert check(META, old, new, archive="> quoted: " + row(1))


def test_prose_above_the_table_may_change() -> None:
    old = "How to add a row: carefully.\n" + HEAD + row(1) + "\n"
    new = "How to add a row: append it.\n" + HEAD + row(1) + "\n"
    assert check(SLIPS, old, new) == []


# ----- Two branches appending the same next number ---------------------------------------------


def git(repo: Path, *args: str) -> str:
    """Runs git in `repo` and returns its output."""
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    ).stdout


def test_a_union_merge_of_two_appends_is_clean_for_git_and_caught_here(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    (repo / "docs" / "notes").mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.invalid")
    git(repo, "config", "user.name", "t")
    (repo / ".gitattributes").write_text((ROOT / ".gitattributes").read_text())
    log = repo / SLIPS
    log.write_text(HEAD + row(1) + "\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")
    for branch, seat in (("a", "Claude"), ("b", "Gemini")):
        git(repo, "checkout", "-q", "-b", branch, "main")
        log.write_text(HEAD + row(1) + "\n" + row(2, seat=seat) + "\n")
        git(repo, "commit", "-qam", branch)
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "a")
    git(
        repo, "merge", "-q", "--no-edit", "b"
    )  # No conflict: the union keeps both rows.
    done = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "check_notes_append.py"),
            "--diff",
            "main~2",
            "--head",
            "main",
        ],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 1
    assert "row 2 is already line" in done.stdout


# ----- The ledger ------------------------------------------------------------------------------


def test_two_tasks_may_own_the_same_log_but_not_its_folder() -> None:
    engine, _stored, _clock, keys = seated(2)
    engine.start("goal")
    engine.post(
        keys[0], "a row", tasks=[{"title": "slip a", "owns": [SLIPS], "claim": True}]
    )
    engine.post(
        keys[1], "b row", tasks=[{"title": "slip b", "owns": [SLIPS], "claim": True}]
    )
    with pytest.raises(Refusal, match="overlaps"):
        engine.post(
            keys[0],
            "notes",
            tasks=[{"title": "all", "owns": ["docs/notes/"], "claim": True}],
        )
