"""Tests for how `land.sh` treats `jim/`, the folder only Jim writes.

Jim asked for one folder he can edit while agents land work, committed for him
and never written by them (transcript entry 769). Each test pins one guard: the
snapshot takes every kind of change under `jim/`, the undo hint never resets
past the snapshot, changes outside `jim/` still block the run, and a branch
that touches `jim/` is held back.
"""

import shutil
import subprocess
import sys
from pathlib import Path

from test_land import add_branch, merged_already, repo, run  # noqa: F401
from test_task_order import commit_on, git


def seed_jim(root: Path) -> None:
    """Commits a `jim/` folder holding two notes, as Jim's tracked starting point."""
    (root / "jim").mkdir()
    (root / "jim" / "keep.md").write_text("keep\n")
    (root / "jim" / "drop.md").write_text("drop\n")
    git(root, "add", "--", "jim")
    git(root, "commit", "-q", "-m", "jim: start")


def head_files(root: Path, rev: str) -> set[str]:
    """Returns the paths the tree at `rev` holds under `jim/`."""
    out = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", rev, "--", "jim/"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return set(out.split())


def snapshot_commit(root: Path) -> str:
    """Returns the short id of the newest commit whose message marks a snapshot."""
    return subprocess.run(
        ["git", "log", "-1", "--format=%h", "--grep=^jim: snapshot", "main"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def test_edits_new_and_deleted_files_under_jim_are_committed_before_merging(
    repo: Path,  # noqa: F811
) -> None:
    # Jim keeps typing while a seat lands work: an edited note, a new one and a
    # removed one must all reach main, as their own commit, and the branch still
    # lands on top of it.
    seed_jim(repo)
    add_branch(repo, "agents/a", "src/a.py")
    (repo / "jim" / "keep.md").write_text("keep, edited\n")
    (repo / "jim" / "new.md").write_text("new\n")
    (repo / "jim" / "drop.md").unlink()

    out = run(repo, "--only", "agents/a")

    assert out.returncode == 0, out.stderr
    assert merged_already(repo, "agents/a")
    snap = snapshot_commit(repo)
    assert snap, out.stdout
    assert head_files(repo, snap) == {"jim/keep.md", "jim/new.md"}
    shown = subprocess.run(
        ["git", "show", f"{snap}:jim/keep.md"], cwd=repo, capture_output=True, text=True, check=True
    ).stdout
    assert shown == "keep, edited\n"
    assert subprocess.run(
        ["git", "status", "--porcelain", "--", "jim/"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout == ""


def test_the_undo_hint_resets_to_the_snapshot_not_before_it(repo: Path) -> None:  # noqa: F811
    # Undoing a run must never take Jim's edits with it, so the commit the run
    # names for `git reset --hard` is the snapshot itself.
    seed_jim(repo)
    add_branch(repo, "agents/a", "src/a.py")
    (repo / "jim" / "keep.md").write_text("keep, edited\n")

    out = run(repo, "--only", "agents/a")

    assert out.returncode == 0, out.stderr
    assert f"git reset --hard {snapshot_commit(repo)}" in out.stdout


def test_uncommitted_changes_outside_jim_still_stop_the_run(repo: Path) -> None:  # noqa: F811
    # The exemption is for jim/ alone: an edit anywhere else is someone's work
    # in progress, and neither the snapshot nor a merge may sweep it up.
    seed_jim(repo)
    add_branch(repo, "agents/a", "src/a.py")
    (repo / "README.md").write_text("edited outside jim\n")
    (repo / "jim" / "keep.md").write_text("keep, edited\n")

    out = run(repo, "--only", "agents/a")

    assert out.returncode != 0
    assert "outside jim/" in out.stderr
    assert not merged_already(repo, "agents/a")
    assert snapshot_commit(repo) == ""


def test_a_branch_that_changes_jim_is_held_back(repo: Path) -> None:  # noqa: F811
    # Only Jim writes jim/; a branch that reaches in would merge over his live
    # edits, so it stays out and the run says why.
    seed_jim(repo)
    commit_on(repo, "agents/b", "jim/keep.md", "an agent's edit\n")
    git(repo, "checkout", "-q", "main")
    (repo / "jim" / "keep.md").write_text("Jim's live edit\n")

    out = run(repo, "--only", "agents/b")

    assert out.returncode != 0
    assert not merged_already(repo, "agents/b")
    assert "change jim/" in out.stdout
    assert (repo / "jim" / "keep.md").read_text() == "Jim's live edit\n"


def _ruff_executable() -> str:
    """Returns the path to the active `ruff` binary."""
    candidate = Path(sys.executable).with_name("ruff")
    if candidate.is_file():
        return str(candidate)
    return shutil.which("ruff") or "ruff"


def test_ruff_config_excludes_jim_python_files(tmp_path: Path) -> None:
    """Ruff skips Python scratch files under `jim/` when configured with repo `ruff.toml`."""
    repo_root = Path(__file__).resolve().parent.parent
    cfg = (repo_root / "ruff.toml").read_text(encoding="utf-8")
    (tmp_path / "ruff.toml").write_text(cfg, encoding="utf-8")
    (tmp_path / "jim").mkdir()
    (tmp_path / "jim" / "scratch.py").write_text(
        "import os\ndef bad(): pass\n", encoding="utf-8"
    )
    ruff = _ruff_executable()

    for args in (["check", "--no-cache", "."], ["check", "--no-cache", "--select", "D", "."]):
        done = subprocess.run(
            [ruff, *args], cwd=tmp_path, capture_output=True, text=True, check=False
        )
        assert done.returncode == 0, done.stdout + done.stderr

    (tmp_path / "ruff.toml").write_text(
        cfg.replace(', "jim"', ""), encoding="utf-8"
    )
    caught = subprocess.run(
        [ruff, "check", "--no-cache", "."],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert caught.returncode != 0


def test_pytest_config_excludes_jim_test_files(tmp_path: Path) -> None:
    """Pytest skips test-named files under `jim/` when configured with repo `pyproject.toml`."""
    repo_root = Path(__file__).resolve().parent.parent
    cfg = (repo_root / "pyproject.toml").read_text(encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text(cfg, encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_ok.py").write_text(
        "def test_ok() -> None:\n    pass\n", encoding="utf-8"
    )
    (tmp_path / "jim").mkdir()
    (tmp_path / "jim" / "test_scratch.py").write_text(
        "def test_should_not_run() -> None:\n    assert False\n", encoding="utf-8"
    )

    for args in (
        ["-m", "pytest", "-p", "no:cacheprovider", "-q"],
        ["-m", "pytest", "-p", "no:cacheprovider", "-q", "."],
    ):
        done = subprocess.run(
            [sys.executable, *args],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == 0, done.stdout + done.stderr
        assert "1 passed" in done.stdout

    # Without `"jim"` in `norecursedirs`, explicit `pytest .` collects `jim/test_scratch.py`.
    (tmp_path / "pyproject.toml").write_text(
        cfg.replace(', "jim"', ""), encoding="utf-8"
    )
    dot_caught = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", "."],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert dot_caught.returncode != 0

    # Without the `[tool.pytest.ini_options]` exclusion, bare `pytest` also collects `jim/`.
    (tmp_path / "pyproject.toml").write_text(
        cfg.split("[tool.pytest.ini_options]")[0], encoding="utf-8"
    )
    caught = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert caught.returncode != 0
