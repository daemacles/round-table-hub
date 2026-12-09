"""Tests for test receipts: `scripts/receipts.py` and how `scripts/check.py` writes and reads them.

A receipt lets a reviewer skip gates the submitter already ran (transcript entries 6759, 6774
and 6780), so the property every test here guards is the one that makes skipping safe: a
receipt applies only to the exact tree it was taken on, `jim/` aside, and only a fully passing
run writes one. `land.sh`'s use of receipts is tested with the rest of that script in
`tests/test_land.py`.
"""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent


def _load(name: str, file: str):
    """Imports a script from `scripts/` by path and returns the module."""
    spec = importlib.util.spec_from_file_location(name, _ROOT / "scripts" / file)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


receipts = _load("receipts", "receipts.py")
check = _load("check_for_receipts", "check.py")


def git(repo: Path, *args: str) -> str:
    """Runs git in `repo` with a fixed identity and returns its stripped stdout."""
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def commit(repo: Path, path: str, content: str) -> str:
    """Writes `content` at `path`, commits it, and returns the new commit's hash."""
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", f"edit {path}")
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Returns a repository on `main` with one commit."""
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main", ".")
    commit(root, "app.py", "x = 1\n")
    return root


def a_receipt(*gates: tuple[str, bool]) -> dict:
    """Returns a receipt body recording the given `(name, ok)` gates."""
    return {
        "gates": [{"name": n, "ok": ok, "summary": f"{n} summary"} for n, ok in gates],
        "time": "2026-12-08T00:00:00Z",
    }


# ----- The key: a tree with jim/ left out ---------------------------------------------------------


def test_commits_differing_only_under_jim_share_a_key(repo: Path) -> None:
    # land.sh snapshots Jim's sandbox into a commit of its own, so his edits must not
    # change the key or no landing would ever find the submitter's receipt.
    first = git(repo, "rev-parse", "HEAD")
    second = commit(repo, "jim/notes.md", "scratch\n")
    assert git(repo, "rev-parse", f"{first}^{{tree}}") != git(repo, "rev-parse", f"{second}^{{tree}}")
    assert receipts.tree_without_jim(repo, first) == receipts.tree_without_jim(repo, second)


def test_any_change_outside_jim_changes_the_key(repo: Path) -> None:
    first = git(repo, "rev-parse", "HEAD")
    second = commit(repo, "app.py", "x = 2\n")
    third = commit(repo, "jimmy/a.py", "y = 1\n")  # a sibling name is not jim/
    keys = {receipts.tree_without_jim(repo, r) for r in (first, second, third)}
    assert len(keys) == 3


def test_the_working_tree_key_matches_the_commit_of_the_same_content(repo: Path) -> None:
    # A submitter may run the checks before committing; the receipt still has to fit the
    # commit that holds exactly what was tested, and no other.
    (repo / "app.py").write_text("x = 3\n")
    (repo / "new.py").write_text("z = 1\n")
    (repo / "jim").mkdir()
    (repo / "jim" / "scratch.md").write_text("not in the key\n")
    before = receipts.worktree_tree_without_jim(repo)
    git(repo, "add", "app.py", "new.py")
    git(repo, "commit", "-q", "-m", "commit what was tested")
    assert before == receipts.tree_without_jim(repo, "HEAD")
    (repo / "app.py").write_text("x = 4\n")
    assert receipts.worktree_tree_without_jim(repo) != before


def test_the_working_tree_key_sees_an_edit_that_file_stats_cannot(repo: Path) -> None:
    # A same-size edit inside the same second leaves a file's size and times as git cached
    # them, so a key built from cached stats names the old content; that raced a landing at
    # transcript entry 7569. Pinning the time and ignoring ctime makes the race certain.
    git(repo, "config", "core.trustctime", "false")
    app = repo / "app.py"
    app.write_text("x = 3\n")
    os.utime(app, (1_700_000_000, 1_700_000_000))
    git(repo, "add", "app.py")
    git(repo, "commit", "-q", "-m", "pin the stats")
    before = receipts.worktree_tree_without_jim(repo)
    app.write_text("x = 4\n")
    os.utime(app, (1_700_000_000, 1_700_000_000))
    assert receipts.worktree_tree_without_jim(repo) != before


# ----- Write, look up, prune ----------------------------------------------------------------------


def test_a_written_receipt_is_found_by_any_commit_with_that_tree(repo: Path) -> None:
    tree = receipts.tree_without_jim(repo, "HEAD")
    ref = receipts.write(repo, tree, a_receipt(("pytest", True)))
    assert ref == f"refs/receipts/{tree}"
    found = receipts.lookup(repo, "HEAD")
    assert found is not None and found["tree"] == tree
    commit(repo, "jim/x.md", "sandbox\n")
    assert receipts.lookup(repo, "HEAD") == found
    commit(repo, "app.py", "x = 9\n")
    assert receipts.lookup(repo, "HEAD") is None


def test_a_receipt_filed_under_the_wrong_tree_is_ignored(repo: Path) -> None:
    # The ref name is the only index; a blob whose own tree disagrees must not vouch.
    tree = receipts.tree_without_jim(repo, "HEAD")
    other = receipts.write(repo, "0" * 40, a_receipt(("pytest", True)))
    git(repo, "update-ref", f"refs/receipts/{tree}", git(repo, "rev-parse", other))
    assert receipts.lookup(repo, "HEAD") is None


def test_covers_needs_every_named_gate_recorded_passing() -> None:
    body = {**a_receipt(("pytest", True), ("ruff", True), ("ruff-doc", False)), "tree": "a" * 40}
    assert receipts.covers(body, ["pytest"]) == "aaaaaaa (pytest summary, 2026-12-08T00:00:00Z)"
    assert receipts.covers(body, ["ruff", "ruff-doc"]) is None
    assert receipts.covers(body, ["js-docs"]) is None
    assert receipts.covers(body, []) is None


def test_prune_deletes_the_receipt_and_ignores_what_it_cannot_find(repo: Path) -> None:
    tree = receipts.tree_without_jim(repo, "HEAD")
    receipts.write(repo, tree, a_receipt(("pytest", True)))
    assert receipts.prune(repo, ["HEAD", "no-such-branch"]) == [f"refs/receipts/{tree}"]
    assert receipts.lookup(repo, "HEAD") is None
    assert receipts.prune(repo, ["HEAD"]) == []


def test_the_command_line_answers_for_land_sh(repo: Path) -> None:
    def cli(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(_ROOT / "scripts" / "receipts.py"), *args],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )

    assert cli("covers", "HEAD", "pytest").returncode == 1
    tree = receipts.tree_without_jim(repo, "HEAD")
    receipts.write(repo, tree, a_receipt(("pytest", True)))
    out = cli("covers", "HEAD", "pytest")
    assert out.returncode == 0 and out.stdout.startswith(tree[:7])
    assert cli("covers", "HEAD", "ruff").returncode == 1
    assert cli("tree", "HEAD").stdout.strip() == tree
    assert "Deleted receipt" in cli("prune", "HEAD").stdout
    assert cli("lookup", "HEAD").returncode == 1


# ----- check.py writes a receipt only for a passing run -------------------------------------------


def fake_gates(monkeypatch: pytest.MonkeyPatch, failing: str | None = None) -> list[str]:
    """Replaces gate execution so every gate passes except `failing`, and records what ran.

    Args:
        monkeypatch: Pytest's, to replace the gate runner.
        failing: Name of the one gate made to fail, or `None` for an all-pass run.

    Returns:
        A list that collects the name of each gate actually run, in order.
    """
    ran: list[str] = []
    names = [
        "portable-paths", "md-wrap", "md-tables", "citations", "test-expectations",
        "ruff", "ruff-doc", "js-docs", "bug-patterns", "pytest",
    ]

    def run_gates(repo, base, skip_pytest, jobs, transcript=None, reuse=None):
        out = []
        for name in names:
            if skip_pytest and name == "pytest":
                continue
            if reuse and name in reuse:
                out.append(reuse[name])
                continue
            ran.append(name)
            ok = name != failing
            out.append(check.GateResult(name, ok, 0 if ok else 1, "1 passed" if ok else "bad"))
        return tuple(out)

    monkeypatch.setattr(check, "_run_gates", run_gates)
    return ran


def receipt_refs(repo: Path) -> list[str]:
    """Returns every receipt ref in `repo`."""
    return git(repo, "for-each-ref", "--format=%(refname)", "refs/receipts/").split()


def test_a_passing_run_writes_a_receipt_for_its_tree(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_gates(monkeypatch)
    report = check.run_checks(repo, base="main", write_receipt=True)
    tree = receipts.tree_without_jim(repo, "HEAD")
    assert report.receipt_ref == f"refs/receipts/{tree}"
    body = receipts.lookup(repo, "HEAD")
    assert body is not None
    assert body["commit"] == git(repo, "rev-parse", "HEAD")
    assert {g["name"] for g in body["gates"]} >= {"pytest", "ruff"}
    assert all(g["ok"] for g in body["gates"]) and body["python"] and body["time"]
    assert f"git push origin refs/receipts/{tree}" in check.format_report_text(report)


def test_a_run_with_a_failing_gate_never_writes_a_receipt(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_gates(monkeypatch, failing="ruff-doc")
    report = check.run_checks(repo, base="main", write_receipt=True)
    assert not report.ok and report.receipt_ref is None
    assert report.receipt_error == "the run did not pass"
    assert receipt_refs(repo) == []


def test_a_dirty_tree_outside_jim_gets_no_receipt(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Gates that judge the diff read only committed work, so a receipt for uncommitted
    # files would vouch for content they never saw (#6811).
    (repo / "untracked.md").write_text("x" * 120 + "\n")
    fake_gates(monkeypatch)
    report = check.run_checks(repo, base="main", write_receipt=True)
    assert report.receipt_ref is None
    assert report.receipt_error is not None and "commit them first" in report.receipt_error
    assert receipt_refs(repo) == []


def test_uncommitted_work_under_jim_still_gets_a_receipt(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (repo / "jim").mkdir()
    (repo / "jim" / "notes.md").write_text("Jim's sandbox is outside the key\n")
    fake_gates(monkeypatch)
    report = check.run_checks(repo, base="main", write_receipt=True)
    assert report.receipt_ref is not None


def test_without_the_flag_no_receipt_is_written(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_gates(monkeypatch)
    assert check.run_checks(repo, base="main").receipt_ref is None
    assert receipt_refs(repo) == []


# ----- A branch check reuses what the receipt recorded --------------------------------------------


@pytest.fixture
def branch_with_receipt(repo: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Puts work on `agents/x` and records a receipt for its tip without pytest in it."""
    git(repo, "checkout", "-q", "-b", "agents/x")
    commit(repo, "app.py", "x = 5\n")
    fake_gates(monkeypatch)
    assert check.run_checks(repo, base="main", skip_pytest=True, write_receipt=True).receipt_ref
    git(repo, "checkout", "-q", "main")
    return repo


def test_a_branch_check_runs_only_the_gates_the_receipt_lacks(
    branch_with_receipt: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran = fake_gates(monkeypatch)
    report = check.run_checks(branch_with_receipt, branch="agents/x", base="main")
    # The receipt was taken with --no-pytest, so pytest is the one gate left to run.
    # test-expectations always runs again: its findings live in details a receipt drops.
    assert sorted(ran) == ["pytest", "test-expectations"]
    assert report.ok and report.receipt is not None
    text = check.format_report_text(report)
    assert "receipt: 8 gates at 2026-" in text
    assert "taken from the receipt, not run: portable-paths" in text


def test_no_receipt_runs_every_gate(
    branch_with_receipt: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran = fake_gates(monkeypatch)
    report = check.run_checks(
        branch_with_receipt, branch="agents/x", base="main", use_receipt=False
    )
    assert len(ran) == 10 and report.receipt is None


def test_a_moved_base_reruns_the_gates_that_judge_the_diff(
    branch_with_receipt: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # md-wrap and its kin read the diff against the base, which the tree alone does not fix.
    commit(branch_with_receipt, "other.py", "moved = 1\n")
    ran = fake_gates(monkeypatch)
    check.run_checks(branch_with_receipt, branch="agents/x", base="main")
    assert sorted(ran) == sorted(["md-wrap", "md-tables", "citations", "test-expectations", "pytest"])


def test_a_new_tip_gets_no_reuse(
    branch_with_receipt: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    git(branch_with_receipt, "checkout", "-q", "agents/x")
    commit(branch_with_receipt, "app.py", "x = 6\n")
    git(branch_with_receipt, "checkout", "-q", "main")
    ran = fake_gates(monkeypatch)
    report = check.run_checks(branch_with_receipt, branch="agents/x", base="main")
    assert len(ran) == 10 and report.receipt is None


def test_the_receipt_json_round_trips_through_git(repo: Path) -> None:
    tree = receipts.tree_without_jim(repo, "HEAD")
    receipts.write(repo, tree, a_receipt(("pytest", True)))
    raw = git(repo, "cat-file", "blob", f"refs/receipts/{tree}")
    assert json.loads(raw)["gates"][0] == {"name": "pytest", "ok": True, "summary": "pytest summary"}
