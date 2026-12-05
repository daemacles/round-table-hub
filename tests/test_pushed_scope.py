"""Marking a task pushed is refused when its branch changes files the task does not own.

Twice a seat marked a code task pushed against a docs branch, because it named a task id
the ledger had given to other work (transcript entries 1037 and 1117). land.sh's
`--check-owns` held both branches back, but only at landing, after a reviewer had read the
wrong branch. These scenarios pin the check at the moment of the push instead: a branch
outside the task's paths is refused and nothing is recorded, a post that widens the paths
and pushes together is accepted, a folder entry covers what lies under it, and a repository
git cannot read lets the push through rather than freezing the ledger.
"""

import subprocess
from pathlib import Path

import pytest
from test_engine import seated

from roundtable.engine import Engine, Refusal
from roundtable.reconcile import pushed_branch_checker, pushed_scope_checker


def _git(repo: Path, *args: str) -> None:
    """Runs git in a temporary repository, failing the test if git fails."""
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def _commit(repo: Path, rel: str) -> None:
    """Writes one file and commits it on the active branch."""
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{rel}\n", encoding="utf-8")
    _git(repo, "add", rel)
    _git(
        repo,
        "-c",
        "user.name=tester",
        "-c",
        "user.email=tester@example.invalid",
        "commit",
        "-q",
        "-m",
        rel,
    )


def _repo_with_branch(root: Path, branch: str, files: list[str]) -> Path:
    """Builds a repository whose `branch` adds `files` on top of one commit on main."""
    repo = root / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _commit(repo, "README.md")
    _git(repo, "checkout", "-q", "-b", branch)
    for rel in files:
        _commit(repo, rel)
    _git(repo, "checkout", "-q", "main")
    return repo


def _engine_on(repo: Path) -> tuple[Engine, list, list[str]]:
    """Starts a two-seat session that checks pushes against `repo`, as the hub does."""
    engine, stored, _clock, keys = seated(2)
    engine.start("goal")
    engine.branch_check = pushed_branch_checker(repo)
    engine.scope_check = pushed_scope_checker(repo)
    return engine, stored, keys


def test_a_branch_outside_the_tasks_paths_is_refused_and_records_nothing(
    tmp_path: Path,
) -> None:
    # The #1117 shape: a code task pushed against a branch that holds only docs.
    repo = _repo_with_branch(tmp_path, "agents/docs", ["docs/notes/meta-log.md"])
    engine, stored, (a, _b) = _engine_on(repo)
    engine.post(
        a, "open", tasks=[{"title": "code", "owns": ["src/a.py"], "claim": True}]
    )
    engine.post(_b, "", kind="pass")
    before = len(stored)
    with pytest.raises(Refusal, match="docs/notes/meta-log.md") as refused:
        engine.post(
            a,
            "push",
            task_updates=[{"id": "T1", "branch": "agents/docs", "status": "pushed"}],
        )
    assert "add_owns" in str(refused.value)
    assert len(stored) == before
    assert engine.tasks()[0].status == "claimed"


def test_widening_the_paths_in_the_same_post_lets_the_push_through(
    tmp_path: Path,
) -> None:
    repo = _repo_with_branch(tmp_path, "agents/mixed", ["src/a.py", "tests/test_a.py"])
    engine, _stored, (a, _b) = _engine_on(repo)
    engine.post(
        a, "open", tasks=[{"title": "code", "owns": ["src/a.py"], "claim": True}]
    )
    engine.post(_b, "", kind="pass")
    engine.post(
        a,
        "push",
        task_updates=[
            {
                "id": "T1",
                "add_owns": ["tests/test_a.py"],
                "branch": "agents/mixed",
                "status": "pushed",
            }
        ],
    )
    assert engine.tasks()[0].status == "pushed"


def test_a_folder_entry_covers_the_files_under_it(tmp_path: Path) -> None:
    repo = _repo_with_branch(tmp_path, "agents/notes", ["docs/notes/a.md", "docs/b.md"])
    engine, _stored, (a, _b) = _engine_on(repo)
    engine.post(a, "open", tasks=[{"title": "docs", "owns": ["docs/"], "claim": True}])
    engine.post(_b, "", kind="pass")
    engine.post(
        a,
        "push",
        task_updates=[{"id": "T1", "branch": "agents/notes", "status": "pushed"}],
    )
    assert engine.tasks()[0].status == "pushed"


def test_a_repository_git_cannot_read_lets_the_push_through(tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    warnings: list[str] = []
    # Fails open, so a broken check never blocks the ledger; the branch check still guards.
    assert (
        pushed_scope_checker(plain, warn=warnings.append)("agents/x", ("src/a.py",))
        == []
    )
    # ...but says so, because a check that quietly stops checking is worse than none.
    assert len(warnings) == 1 and "agents/x" in warnings[0]
