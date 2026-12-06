"""Tests for `scripts/check.py`, the single-facade runner and output-filter DTOs.

Covers the pure pipes-and-filters over pytest, ruff, repository scripts, and git diff/status,
the exception-only text and JSON DTO formatters, detached-worktree branch cleanup, and the
copy-aside mutation runner verifying byte-exact restoration without `git checkout --`.
"""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent


def _load():
    """Imports `scripts/check.py` by file path and returns the module."""
    spec = importlib.util.spec_from_file_location(
        "check_facade", _ROOT / "scripts" / "check.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_MOD = _load()


def _git(repo: Path, *args: str) -> str:
    """Runs git inside `repo` for synthetic test fixtures."""
    done = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout.strip()


def _init_sample_repo(repo: Path) -> None:
    """Creates a minimal git repository with one documented module and one passing test."""
    _git(repo, "init", "-q", "-b", "main")
    (repo / "ruff.toml").write_text(
        '[lint]\nextend-select = ["D"]\n\n'
        '[lint.pydocstyle]\nconvention = "google"\n\n'
        '[lint.per-file-ignores]\n"test_*.py" = ["D101", "D102", "D103", "D104"]\n',
        encoding="utf-8",
    )
    (repo / "app.py").write_text(
        '"""Sample calculator module."""\n\n\n'
        "def add(left: int, right: int) -> int:\n"
        '    """Returns the sum of two integers."""\n'
        "    return left + right\n\n\n"
        "def unused_flag() -> int:\n"
        '    """Returns a constant."""\n'
        "    return 1\n",
        encoding="utf-8",
    )
    (repo / "test_app.py").write_text(
        '"""Tests for the sample calculator."""\n\n'
        "import app\n\n\n"
        "def test_add() -> None:\n"
        "    assert app.add(2, 3) == 5\n",
        encoding="utf-8",
    )
    _git(repo, "add", "ruff.toml", "app.py", "test_app.py")
    _git(
        repo,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.invalid",
        "commit",
        "-q",
        "-m",
        "initial",
    )


def test_filter_pytest_output_strips_xdist_and_env_chatter() -> None:
    raw = (
        "Using CPython 3.14.8 interpreter at: /usr/bin/python3.14\n"
        "Creating virtual environment at: .venv\n"
        "warning: Failed to hardlink files; falling back to full copy.\n"
        "Installed 44 packages in 28ms\n"
        "bringing up nodes...\rbringing up nodes...\n"
        ".................................... [ 50%]\n"
        ".................................... [100%]\n"
        "464 passed in 20.68s\n"
    )
    summary, failures = _MOD.filter_pytest_output(raw, 0)
    assert summary == "464 passed in 20.68s"
    assert failures == ()

    fail_raw = (
        "bringing up nodes...\n"
        "..F [100%]\n"
        "FAILED tests/test_x.py::test_one - AssertionError: assert 1 == 2\n"
        "E       assert 1 == 2\n"
        "1 failed, 2 passed in 0.40s\n"
    )
    fail_summary, fail_lines = _MOD.filter_pytest_output(fail_raw, 1)
    assert fail_summary == "1 failed, 2 passed in 0.40s"
    assert fail_lines == (
        "FAILED tests/test_x.py::test_one - AssertionError: assert 1 == 2",
        "E       assert 1 == 2",
    )


def test_filter_ruff_and_script_outputs() -> None:
    assert _MOD.filter_ruff_output("All checks passed!\n", 0) == ("clean", ())
    ruff_fail = (
        "D103 Missing docstring in public function\n"
        " --> app.py:1:1\n"
        "  |\n"
        "1 | def broken():\n"
        "  | ^^^^^^^^^^\n"
        "warning: `incorrect-blank-line-before-class` (D203) is ignored.\n"
        "Found 1 error.\n"
    )
    summary, lines = _MOD.filter_ruff_output(ruff_fail, 1)
    assert summary == "Found 1 error."
    assert lines == ("D103 Missing docstring in public function", " --> app.py:1:1")

    assert _MOD.filter_script_output(
        "test-expectations", "checks: nothing removed\n", 0
    ) == (
        "checks: nothing removed",
        (),
    )
    exp_summary, exp_lines = _MOD.filter_script_output(
        "test-expectations", "tests/test_x.py: removed test_old\n", 0
    )
    assert exp_summary == "expectations changed"
    assert exp_lines == ("tests/test_x.py: removed test_old",)


def test_git_scope_and_formatter_dtos() -> None:
    assert _MOD.path_in_owns("./docs/notes/a.md", ("docs/notes/",)) is True
    assert _MOD.path_in_owns("scripts/check.py", ("scripts/check.py",)) is True
    assert _MOD.path_in_owns("src/server.py", ("scripts/check.py",)) is False

    git = _MOD.filter_git_state(
        target="agents/demo",
        base="main",
        tip="abc1234",
        committed_diff_out="scripts/check.py\n",
        working_diff_out="",
        untracked_out="stray.txt\n",
        status_out="?? stray.txt\n",
        owns=("scripts/check.py",),
        worktree_leaked=True,
    )
    assert git.changed == ("scripts/check.py", "stray.txt")
    assert git.unexpected == ("stray.txt",)
    assert git.worktree_leaked is True
    assert git.ok is False

    report = _MOD.CheckReport(
        tip="abc1234",
        base="main",
        ok=False,
        gates=(
            _MOD.GateResult(name="ruff", ok=True, code=0, summary="clean"),
            _MOD.GateResult(
                name="pytest",
                ok=False,
                code=1,
                summary="1 failed in 0.1s",
                details=("FAILED tests/test_x.py::test_a",),
            ),
        ),
        git=git,
        mutation=None,
    )
    text = _MOD.format_report_text(report)
    assert "checks abc1234 (agents/demo vs main): FAIL" in text
    assert "worktree=LEAKED" in text
    assert "unexpected files outside owns: stray.txt" in text
    assert "FAILED tests/test_x.py::test_a" in text
    # The untracked file makes the tree dirty, and the headline must say so.
    assert git.dirty == ("stray.txt",)
    assert "tree=DIRTY (1 paths)" in text.splitlines()[0]
    assert "work no commit holds: stray.txt" in text
    parsed = json.loads(_MOD.format_report_json(report))
    assert parsed["tip"] == "abc1234"
    assert parsed["git"]["unexpected"] == ["stray.txt"]


def test_run_checks_enforces_scope_and_detaches_branch_cleanly(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_sample_repo(repo)

    # Branch commit touching only app.py passes scoped check without leaving a detached worktree.
    _git(repo, "checkout", "-q", "-b", "agents/feat")
    (repo / "app.py").write_text(
        '"""Sample calculator module."""\n\n\n'
        "def add(left: int, right: int) -> int:\n"
        '    """Returns the sum of two integers."""\n'
        "    return left + right\n\n\n"
        "def unused_flag() -> int:\n"
        '    """Returns two."""\n'
        "    return 2\n",
        encoding="utf-8",
    )
    _git(repo, "add", "app.py")
    _git(
        repo,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.invalid",
        "commit",
        "-q",
        "-m",
        "update unused flag",
    )
    _git(repo, "checkout", "-q", "main")

    ok_report = _MOD.run_checks(
        repo, branch="agents/feat", base="main", owns=("app.py",), skip_pytest=True
    )
    assert ok_report.ok is True
    assert ok_report.git.changed == ("app.py",)
    assert ok_report.git.worktree_leaked is False
    # Temporary review worktree must have been cleaned up.
    worktrees = _git(repo, "worktree", "list", "--porcelain")
    assert worktrees.count("worktree ") == 1

    # Checking out the branch in another worktree must be reported as leaked.
    leaked_wt = tmp_path / "leaked-wt"
    _git(repo, "worktree", "add", str(leaked_wt), "agents/feat")
    try:
        leaked_report = _MOD.run_checks(
            repo, branch="agents/feat", base="main", owns=("app.py",), skip_pytest=True
        )
        assert leaked_report.git.worktree_leaked is True
        assert leaked_report.ok is False
    finally:
        _git(repo, "worktree", "remove", "--force", str(leaked_wt))

    # Wrong scope fails cleanly with exit code 1 from the CLI.
    code = _MOD.main(
        [
            "agents/feat",
            "--repo",
            str(repo),
            "--base",
            "main",
            "--owns",
            "other.py",
            "--no-pytest",
        ]
    )
    assert code == 1


def test_copy_aside_mutation_kills_survives_and_preserves_uncommitted_edits(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_sample_repo(repo)

    # Uncommitted edit stays intact because mutation restores original bytes instead of git checkout.
    app_file = repo / "app.py"
    with_uncommitted = app_file.read_text(encoding="utf-8") + "# uncommitted note\n"
    app_file.write_text(with_uncommitted, encoding="utf-8")

    killed_code = _MOD.main(
        [
            "--repo",
            str(repo),
            "--base",
            "main",
            "--owns",
            "app.py",
            "--no-pytest",
            "--jobs",
            "1",
            "--mutate-file",
            "app.py",
            "--mutate-find",
            "left + right",
            "--mutate-replace",
            "left - right",
            "--mutate-test",
            "test_app.py",
        ]
    )
    assert killed_code == 0
    assert app_file.read_text(encoding="utf-8") == with_uncommitted

    # Mutating an untested function leaves tests green -> exit 1 (SURVIVED), file still restored.
    survived_code = _MOD.main(
        [
            "--repo",
            str(repo),
            "--base",
            "main",
            "--owns",
            "app.py",
            "--no-pytest",
            "--jobs",
            "1",
            "--mutate-file",
            "app.py",
            "--mutate-find",
            "return 1",
            "--mutate-replace",
            "return 99",
            "--mutate-test",
            "test_app.py",
        ]
    )
    assert survived_code == 1
    assert app_file.read_text(encoding="utf-8") == with_uncommitted

    # Unmatched pattern or incomplete mutation flags exit 2 without touching files.
    missing_code = _MOD.main(
        [
            "--repo",
            str(repo),
            "--base",
            "main",
            "--no-pytest",
            "--mutate-file",
            "app.py",
            "--mutate-find",
            "does_not_exist",
            "--mutate-replace",
            "x",
        ]
    )
    assert missing_code == 2
    partial_code = _MOD.main(["--repo", str(repo), "--mutate-file", "app.py"])
    assert partial_code == 2


def test_missing_tool_reports_failed_gate_without_traceback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_sample_repo(repo)
    monkeypatch.setattr(_MOD, "_ruff_cmd", lambda _repo: ["missing-ruff-bin"])

    code = _MOD.main(["--repo", str(repo), "--base", "main", "--no-pytest", "--json"])
    assert code == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    ruff_gate = next(g for g in payload["gates"] if g["name"] == "ruff")
    assert ruff_gate["ok"] is False
    assert ruff_gate["code"] == 127
    assert "missing-ruff-bin: not found" in ruff_gate["summary"]

    summary, details = _MOD.filter_pytest_output("python3: No module named pytest\n", 1)
    assert summary == "failed (exit 1)"
    assert details == ("python3: No module named pytest",)


def test_a_clean_tree_report_carries_no_dirty_warning() -> None:
    """A tree with nothing uncommitted reports no dirty marker, and renames report the new path."""
    clean = _MOD.filter_git_state(
        target="HEAD",
        base="main",
        tip="abc1234",
        committed_diff_out="",
        working_diff_out="",
        untracked_out="",
        status_out="",
        owns=(),
        worktree_leaked=False,
    )
    report = _MOD.CheckReport(
        tip="abc1234", base="main", ok=True, gates=(), git=clean, mutation=None
    )
    text = _MOD.format_report_text(report)
    assert clean.clean is True and clean.dirty == ()
    assert "DIRTY" not in text and "uncommitted" not in text

    renamed = _MOD.filter_git_state(
        target="HEAD",
        base="main",
        tip="abc1234",
        committed_diff_out="",
        working_diff_out="",
        untracked_out="",
        status_out="R  old.py -> new.py\n M a.py\n",
        owns=(),
        worktree_leaked=False,
    )
    assert renamed.dirty == ("new.py", "a.py")
