"""Tests for `scripts/task_order.py`, the merge-order and path-ownership rules of `land.sh`.

The script is a standalone program, not an installed module, so it is imported by path. Ordering is
a pure function over `(rows, ledger)`; only the ownership check needs a real repository, so most of
this file never runs git.
"""

import importlib.util
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent


def _load_module():
    """Imports `scripts/task_order.py` by path and returns the module."""
    spec = importlib.util.spec_from_file_location(
        "task_order", _ROOT / "scripts" / "task_order.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["task_order"] = module
    spec.loader.exec_module(module)
    return module


task_order = _load_module()


def git(repo: Path, *args: str) -> str:
    """Runs git in `repo` with a fixed identity and returns its stdout."""
    out = subprocess.run(
        ["git", "-c", "user.name=test", "-c", "user.email=test@example", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    return out.stdout


def ledger(*tasks: dict) -> dict[str, dict]:
    """Builds a ledger from task dicts, keyed by id, as `load_tasks` would return it."""
    return {str(t["id"]): t for t in tasks}


def decisions(
    rows: list[str],
    tasks: dict[str, dict] | None,
    check_owns: bool = False,
    repo: Path = Path("."),
    check_reviews: bool = False,
) -> list[tuple[str, str | None]]:
    """Runs `order` over branch names dated by their position and returns its decisions."""
    dated = [(b, str(1_700_000_000 + i)) for i, b in enumerate(rows)]
    return task_order.order(dated, tasks, check_owns, "main", repo, check_reviews)


def head_of(repo: Path, branch: str) -> str:
    """Returns the full commit sha a branch points at, as a review's tip would name it."""
    return git(repo, "rev-parse", f"{branch}^{{commit}}").strip()


def commit_on(repo: Path, branch: str, path: str, content: str) -> None:
    """Commits `content` at `path` on `branch`, creating the branch off main if it is new."""
    if branch in git(repo, "branch", "--list", branch):
        git(repo, "checkout", "-q", branch)
    else:
        git(repo, "checkout", "-q", "-b", branch)
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content)
    git(repo, "add", "--", path)
    git(repo, "commit", "-q", "-m", f"work on {branch}")


# ----- Ordering ----------------------------------------------------------------------------------


def test_no_ledger_keeps_commit_date_order() -> None:
    assert decisions(["agents/a", "agents/b"], None) == [
        ("agents/a", None),
        ("agents/b", None),
    ]


def test_child_merges_after_the_task_it_needs() -> None:
    # The child is the older commit, so only the ledger can put the parent first.
    tasks = ledger(
        {"id": "T1", "branch": "agents/parent", "status": "pushed", "needs": []},
        {"id": "T2", "branch": "agents/child", "status": "pushed", "needs": ["T1"]},
    )
    assert [b for b, _ in decisions(["agents/child", "agents/parent"], tasks)] == [
        "agents/parent",
        "agents/child",
    ]


def test_need_already_on_main_does_not_hold_the_child() -> None:
    # T1 is merged, so its branch is not in this run and must not block T2.
    tasks = ledger(
        {"id": "T1", "branch": "agents/gone", "status": "merged", "needs": []},
        {"id": "T2", "branch": "agents/child", "status": "pushed", "needs": ["T1"]},
    )
    assert decisions(["agents/child"], tasks) == [("agents/child", None)]


def test_unfinished_and_cancelled_tasks_are_held_with_a_reason() -> None:
    tasks = ledger(
        {
            "id": "T1",
            "branch": "agents/half_done",
            "status": "claimed",
            "needs": [],
        },
        {"id": "T2", "branch": "agents/dead", "status": "cancelled", "needs": []},
    )
    held = dict(decisions(["agents/half_done", "agents/dead"], tasks))
    assert "claimed" in held["agents/half_done"]
    assert "cancelled" in held["agents/dead"]


def test_already_merged_task_is_not_merged_a_second_time() -> None:
    tasks = ledger(
        {"id": "T1", "branch": "agents/late", "status": "merged", "needs": []}
    )
    held = dict(decisions(["agents/late"], tasks))
    assert "already merged" in held["agents/late"]


def test_a_cancelled_task_does_not_hold_the_task_that_replaced_it(
    repo: Path,
) -> None:
    # Reopening a task under a new id on the same branch is how a scope change gets made once `owns`
    # is fixed, so the abandoned task must not freeze the work that took its place. This is the
    # shape of `agents/reconcile-merged`: T7 cancelled, T8 pushed, one branch.
    commit_on(repo, "agents/pair", "src/a.py", "work\n")
    tasks = ledger(
        {
            "id": "T7",
            "branch": "agents/pair",
            "status": "cancelled",
            "needs": [],
            "owns": ["src/a.py"],
        },
        {
            "id": "T8",
            "branch": "agents/pair",
            "status": "pushed",
            "needs": [],
            "owns": ["src/a.py"],
        },
    )
    assert decisions(["agents/pair"], tasks, check_owns=True, repo=repo) == [
        ("agents/pair", None)
    ]


DRILL_HOLD = task_order.DRILL_HOLD


def test_a_drill_branch_never_lands_however_reviewed(repo: Path) -> None:
    # The planted-defect protocol puts deliberate faults on agents/drill-* branches; a
    # round where every seat approves is a finding to score, not a merge to run.
    commit_on(repo, "agents/drill-1", "src/a.py", "planted\n")
    tasks = ledger(
        {
            "id": "T9",
            "branch": "agents/drill-1",
            "status": "pushed",
            "needs": [],
            "owns": ["src/a.py"],
            "reviews": [{"seat": "Claude", "verdict": "approve", "tip": "abc1234"}],
        }
    )
    assert decisions(["agents/drill-1"], tasks, repo=repo) == [
        ("agents/drill-1", DRILL_HOLD)
    ]


def test_a_drill_branch_without_a_task_never_lands(repo: Path) -> None:
    # Jim plants the branch before the carrier opens its task, so the hold cannot live
    # behind the ledger lookup; an unrelated ledger and no ledger at both stand aside.
    commit_on(repo, "agents/drill-1", "src/a.py", "planted\n")
    commit_on(repo, "agents/other", "src/b.py", "work\n")
    unrelated = ledger(
        {"id": "T1", "branch": "agents/other", "status": "pushed", "needs": [], "owns": ["src/b.py"]}
    )
    assert decisions(["agents/drill-1"], unrelated, repo=repo) == [
        ("agents/drill-1", DRILL_HOLD)
    ]
    assert decisions(["agents/drill-1"], None, repo=repo) == [("agents/drill-1", DRILL_HOLD)]


def test_a_cancelled_task_does_not_widen_what_a_branch_may_touch(
    repo: Path,
) -> None:
    # The scope checked is the scope of the work landing, so a cancelled task's paths cannot licence
    # files the live task never claimed.
    commit_on(repo, "agents/pair", "src/a.py", "work\n")
    commit_on(repo, "agents/pair", "src/other.py", "stray\n")
    tasks = ledger(
        {
            "id": "T7",
            "branch": "agents/pair",
            "status": "cancelled",
            "needs": [],
            "owns": ["src/other.py"],
        },
        {
            "id": "T8",
            "branch": "agents/pair",
            "status": "pushed",
            "needs": [],
            "owns": ["src/a.py"],
        },
    )
    held = dict(decisions(["agents/pair"], tasks, check_owns=True, repo=repo))
    assert "outside their owns" in held["agents/pair"]


def test_a_merged_task_lands_a_fix_main_never_got(repo: Path) -> None:
    # The ledger is written after the fact, so a reviewed fix can reach a branch the table already
    # called merged. Git says main lacks the commit, and git is the ground truth.
    commit_on(repo, "agents/late", "src/a.py", "first\n")
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "--no-edit", "agents/late")
    commit_on(repo, "agents/late", "src/fix.py", "reviewed fix\n")
    git(repo, "checkout", "-q", "main")
    tasks = ledger(
        {"id": "T1", "branch": "agents/late", "status": "merged", "needs": []}
    )
    assert decisions(["agents/late"], tasks, repo=repo) == [("agents/late", None)]


def test_a_merged_task_whose_branch_main_has_is_left_alone(repo: Path) -> None:
    commit_on(repo, "agents/late", "src/a.py", "work\n")
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "--no-edit", "agents/late")
    git(repo, "checkout", "-q", "main")
    tasks = ledger(
        {"id": "T1", "branch": "agents/late", "status": "merged", "needs": []}
    )
    held = dict(decisions(["agents/late"], tasks, repo=repo))
    assert "already merged" in held["agents/late"]


def test_a_branch_whose_every_task_is_cancelled_stays_out(repo: Path) -> None:
    commit_on(repo, "agents/dead", "src/a.py", "abandoned\n")
    tasks = ledger(
        {"id": "T1", "branch": "agents/dead", "status": "cancelled", "needs": []}
    )
    held = dict(decisions(["agents/dead"], tasks, repo=repo))
    assert "nothing on this branch is landing" in held["agents/dead"]


def test_unrecognized_status_holds_the_branch() -> None:
    # The hub writes these statuses. If it renames one, the safe failure is a held branch the
    # operator sees, not work landing on main before it is ready.
    tasks = ledger(
        {"id": "T1", "branch": "agents/new", "status": "in_review", "needs": []}
    )
    held = dict(decisions(["agents/new"], tasks))
    assert "unknown status" in held["agents/new"]


def test_child_waits_when_its_dependency_is_not_landing() -> None:
    # T2 is pushed, but T1 is still claimed, so T2 would land on top of work that is not there.
    tasks = ledger(
        {"id": "T1", "branch": "agents/base", "status": "claimed", "needs": []},
        {"id": "T2", "branch": "agents/child", "status": "pushed", "needs": ["T1"]},
    )
    held = dict(decisions(["agents/base", "agents/child"], tasks))
    assert "needs T1" in held["agents/child"]


def test_a_hold_propagates_to_the_tasks_that_need_it() -> None:
    # T3 needs T2, which needs the still-claimed T1, so all three must wait for T1.
    tasks = ledger(
        {"id": "T1", "branch": "agents/base", "status": "claimed", "needs": []},
        {"id": "T2", "branch": "agents/mid", "status": "pushed", "needs": ["T1"]},
        {"id": "T3", "branch": "agents/leaf", "status": "pushed", "needs": ["T2"]},
    )
    held = dict(decisions(["agents/base", "agents/mid", "agents/leaf"], tasks))
    assert "needs T1" in held["agents/mid"]
    assert "needs T2" in held["agents/leaf"]


def test_merged_dependency_does_not_hold_the_child() -> None:
    tasks = ledger(
        {"id": "T1", "branch": "agents/gone", "status": "merged", "needs": []},
        {"id": "T2", "branch": "agents/child", "status": "pushed", "needs": ["T1"]},
    )
    assert decisions(["agents/child"], tasks) == [("agents/child", None)]


def test_unknown_need_does_not_block_or_crash() -> None:
    # Agents write the ledger, so a typo in `needs` must not freeze every merge behind it.
    tasks = ledger(
        {"id": "T2", "branch": "agents/child", "status": "pushed", "needs": ["T99"]}
    )
    assert decisions(["agents/child"], tasks) == [("agents/child", None)]


def test_cycle_degrades_to_commit_date_order(
    capsys: pytest.CaptureFixture[str],
) -> None:
    tasks = ledger(
        {"id": "T1", "branch": "agents/a", "status": "pushed", "needs": ["T2"]},
        {"id": "T2", "branch": "agents/b", "status": "pushed", "needs": ["T1"]},
    )
    rows = decisions(["agents/a", "agents/b"], tasks)
    assert rows == [("agents/a", None), ("agents/b", None)]
    assert "cycle" in capsys.readouterr().out


def test_a_parent_already_on_main_does_not_hold_the_child(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # The ledger is written after the fact, so T1 can still say pushed after its branch landed.
    commit_on(repo, "agents/base", "src/base.py", "landed\n")
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "--no-ff", "-m", "land T1", "agents/base")
    commit_on(repo, "agents/child", "src/child.py", "built on it\n")
    tasks = ledger(
        {"id": "T1", "branch": "agents/base", "status": "pushed", "needs": []},
        {"id": "T2", "branch": "agents/child", "status": "pushed", "needs": ["T1"]},
    )
    assert decisions(["agents/child"], tasks, repo=repo) == [("agents/child", None)]
    assert "already on main" in capsys.readouterr().out


def test_an_abandoned_dependency_says_so(repo: Path) -> None:
    # A cancelled parent never lands, so the child is held indefinitely and the reason has to show
    # why, or the operator hunts for a stuck build instead of a task that was dropped.
    tasks = ledger(
        {"id": "T1", "branch": "agents/dead", "status": "cancelled", "needs": []},
        {"id": "T2", "branch": "agents/child", "status": "pushed", "needs": ["T1"]},
    )
    held = dict(decisions(["agents/child"], tasks, repo=repo))
    assert "T1 (cancelled)" in held["agents/child"]


def test_a_vanished_parent_ref_is_reported_as_unknown(repo: Path) -> None:
    # git answers "not an ancestor" and "no such ref" differently; the second is not a fact about main.
    assert task_order.is_on_main("agents/nothing-here", "main", repo) is None
    assert task_order.is_on_main("main", "main", repo) is True


def test_two_tasks_on_one_branch_are_judged_together(repo: Path) -> None:
    # The engine does not make branch names unique, so one branch can carry two tasks. Its owns is
    # the union, and either task being unfinished holds the whole branch.
    commit_on(repo, "agents/pair", "src/a.py", "T1 work\n")
    commit_on(repo, "agents/pair", "src/b.py", "T2 work\n")
    pair = ledger(
        {
            "id": "T1",
            "branch": "agents/pair",
            "status": "pushed",
            "needs": [],
            "owns": ["src/a.py"],
        },
        {
            "id": "T2",
            "branch": "agents/pair",
            "status": "pushed",
            "needs": [],
            "owns": ["src/b.py"],
        },
    )
    assert decisions(["agents/pair"], pair, check_owns=True, repo=repo) == [
        ("agents/pair", None)
    ]

    half = ledger(
        {
            "id": "T1",
            "branch": "agents/pair",
            "status": "pushed",
            "needs": [],
            "owns": ["src/a.py"],
        },
        {
            "id": "T2",
            "branch": "agents/pair",
            "status": "claimed",
            "needs": [],
            "owns": ["src/b.py"],
        },
    )
    held = dict(decisions(["agents/pair"], half, check_owns=True, repo=repo))
    assert "T2 is claimed" in held["agents/pair"]

    narrow = ledger(
        {
            "id": "T1",
            "branch": "agents/pair",
            "status": "pushed",
            "needs": [],
            "owns": ["src/a.py"],
        }
    )
    held = dict(decisions(["agents/pair"], narrow, check_owns=True, repo=repo))
    assert "src/b.py" in held["agents/pair"]


def test_a_branch_the_ledger_does_not_know_is_named(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # An untracked branch still merges, on the table's policy: a stray local branch must not be able
    # to freeze every other merge. The note is what makes the gap visible instead of silent.
    tasks = ledger(
        {"id": "T1", "branch": "agents/known", "status": "pushed", "needs": []}
    )
    assert decisions(["agents/known", "agents/stray"], tasks) == [
        ("agents/known", None),
        ("agents/stray", None),
    ]
    out = capsys.readouterr().out
    assert "agents/stray is not in the ledger" in out
    assert "agents/known is not in the ledger" not in out


def test_no_ledger_does_not_call_every_branch_untracked(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Without a ledger the fallback note already explains the ordering; naming every branch as
    # untracked on top of that is noise that hides the one message that matters.
    assert decisions(["agents/a", "agents/b"], None) == [
        ("agents/a", None),
        ("agents/b", None),
    ]
    assert "not in the ledger" not in capsys.readouterr().out


# ----- Post-merge ledger note --------------------------------------------------------------------


def test_merged_branches_become_the_update_to_post() -> None:
    # The hub never runs git, so the merge is invisible there until an agent posts. The branches
    # that landed are the whole input, and they come out in the order they were merged.
    tasks = ledger(
        {"id": "T1", "branch": "agents/a", "status": "pushed", "needs": []},
        {"id": "T2", "branch": "agents/b", "status": "pushed", "needs": []},
    )
    assert task_order.merged_note(["agents/b", "agents/a"], tasks) == (
        'task_updates=[{"id": "T2", "status": "merged"}, {"id": "T1", "status": "merged"}]'
    )


def test_the_note_skips_what_it_cannot_say() -> None:
    # Already merged reads final, cancelled cannot be merged at all, open was never claimed so the
    # hub refuses it, a task with no branch did not land, and a branch the ledger does not know has
    # no task to name. None of them belong in the post.
    tasks = ledger(
        {"id": "T1", "branch": "agents/a", "status": "merged", "needs": []},
        {"id": "T2", "branch": "agents/b", "status": "cancelled", "needs": []},
        {"id": "T3", "branch": "agents/c", "status": "open", "needs": []},
    )
    assert (
        task_order.merged_note(
            ["agents/a", "agents/b", "agents/c", "agents/stray"], tasks
        )
        == ""
    )


def test_no_ledger_asks_for_no_update() -> None:
    assert task_order.merged_note(["agents/a"], None) == ""


def test_a_shared_branch_names_every_task_riding_on_it() -> None:
    tasks = ledger(
        {"id": "T1", "branch": "agents/a", "status": "pushed", "needs": []},
        {"id": "T2", "branch": "agents/a", "status": "claimed", "needs": []},
    )
    line = task_order.merged_note(["agents/a"], tasks)
    assert '"T1"' in line and '"T2"' in line


# ----- Ownership -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("changed", "owns", "covered"),
    [
        ("src/a.py", ["src/a.py"], True),
        ("src/a.py", ["src/b.py"], False),
        ("src/pkg/a.py", ["src/pkg/"], True),
        # A directory entry is a prefix of a path, not of a name that merely starts with it.
        ("src/pkg_extra/a.py", ["src/pkg/"], False),
        ("src/a.py", ["src/"], True),
    ],
)
def test_is_covered_matches_files_and_directory_prefixes(
    changed: str, owns: list[str], covered: bool
) -> None:
    assert task_order.is_covered(changed, owns) is covered


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository on `main` with one commit, for tests that need a real diff."""
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    (root / "README.md").write_text("base\n")
    git(root, "add", "README.md")
    git(root, "commit", "-q", "-m", "base")
    return root


def test_check_owns_holds_a_branch_that_strayed(repo: Path) -> None:
    commit_on(repo, "agents/stray", "unclaimed.py", "surprise\n")
    tasks = ledger(
        {"id": "T1", "branch": "agents/stray", "status": "pushed", "owns": ["claimed/"]}
    )
    held = dict(decisions(["agents/stray"], tasks, check_owns=True, repo=repo))
    assert "unclaimed.py" in held["agents/stray"]


def test_check_owns_allows_work_inside_declared_paths(repo: Path) -> None:
    commit_on(repo, "agents/tidy", "claimed/work.py", "as declared\n")
    tasks = ledger(
        {"id": "T1", "branch": "agents/tidy", "status": "pushed", "owns": ["claimed/"]}
    )
    assert decisions(["agents/tidy"], tasks, check_owns=True, repo=repo) == [
        ("agents/tidy", None)
    ]


def test_ownership_is_only_checked_when_asked(repo: Path) -> None:
    commit_on(repo, "agents/stray", "unclaimed.py", "surprise\n")
    tasks = ledger(
        {"id": "T1", "branch": "agents/stray", "status": "pushed", "owns": ["claimed/"]}
    )
    assert decisions(["agents/stray"], tasks, check_owns=False, repo=repo) == [
        ("agents/stray", None)
    ]


def test_unreadable_diff_is_reported_but_does_not_hold(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # A branch whose base ref is missing is merged anyway, but the operator is told the check ran.
    commit_on(repo, "agents/any", "src/a.py", "work\n")
    tasks = ledger(
        {"id": "T1", "branch": "agents/any", "status": "pushed", "owns": ["other/"]}
    )
    assert task_order.order(
        [("agents/any", "1")], tasks, True, "no-such-ref", repo
    ) == [("agents/any", None)]
    assert "treating its paths as in scope" in capsys.readouterr().out


# ----- Ledger reading ----------------------------------------------------------------------------


def test_missing_or_broken_ledger_falls_back_without_failing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert task_order.load_tasks(tmp_path / "nope.json") is None
    broken = tmp_path / "tasks.json"
    broken.write_text('{"tasks": [trunca')
    assert task_order.load_tasks(broken) is None
    broken.write_text('{"tasks": []}')
    assert task_order.load_tasks(broken) is None
    assert capsys.readouterr().out.count("commit-date order") == 3


# ----- Merge record ------------------------------------------------------------------------------


def test_the_record_sits_beside_the_ledger() -> None:
    assert task_order.record_path(Path("transcripts/tasks.json")) == Path(
        "transcripts/merged.json"
    )


def test_the_record_starts_with_this_runs_merges(tmp_path: Path) -> None:
    record = tmp_path / "merged.json"
    assert task_order.write_merge_record(record, [("T1", None), ("T4", None)]) is None
    assert json.loads(record.read_text())["merged"] == ["T1", "T4"]


def test_the_record_names_the_commit_each_task_landed_as(tmp_path: Path) -> None:
    # An id asks the hub to trust the file; a commit lets it ask git, which is the only check left
    # once `--prune` has deleted the branch (entry 391).
    record = tmp_path / "merged.json"
    assert task_order.write_merge_record(record, [("T1", "abc123")]) is None
    assert json.loads(record.read_text())["merged"] == [{"id": "T1", "sha": "abc123"}]


def test_an_id_recorded_without_a_commit_gains_one(tmp_path: Path) -> None:
    # A run by an older script left the bare name; a later run that can name the commit fills it
    # in rather than leaving the record half-explained forever.
    record = tmp_path / "merged.json"
    task_order.write_merge_record(record, [("T1", None)])
    task_order.write_merge_record(record, [("T1", "abc123")])
    assert json.loads(record.read_text())["merged"] == [{"id": "T1", "sha": "abc123"}]


def test_a_commit_already_recorded_is_not_rewritten(tmp_path: Path) -> None:
    # The first run is the one that saw the merge, so a later run naming a different commit for the
    # same id means the record was overtaken, and silently overwriting it would hide that.
    record = tmp_path / "merged.json"
    task_order.write_merge_record(record, [("T1", "abc123")])
    task_order.write_merge_record(record, [("T1", "def456")])
    assert json.loads(record.read_text())["merged"] == [{"id": "T1", "sha": "abc123"}]


def test_the_record_adds_and_never_removes(tmp_path: Path) -> None:
    # The hub applies the record to `pushed` tasks alone, so an id that has since been merged marks
    # nothing; dropping an id would lose the proof a prune already deleted the branch for.
    record = tmp_path / "merged.json"
    task_order.write_merge_record(record, [("T1", None)])
    task_order.write_merge_record(record, [("T2", None), ("T1", None)])
    assert json.loads(record.read_text())["merged"] == ["T1", "T2"]


def test_an_unreadable_record_is_replaced_and_said_so(tmp_path: Path) -> None:
    # The hub falls back to git alone when it cannot read the record, so a broken file is worth more
    # damage than it is worth keeping: replace it, but tell the operator.
    record = tmp_path / "merged.json"
    record.write_text("{not json")
    warning = task_order.write_merge_record(record, [("T1", None)])
    assert warning is not None and "could not be read" in warning
    assert json.loads(record.read_text())["merged"] == ["T1"]


def test_the_record_command_writes_a_file_and_says_nothing_on_stdout(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # `order` speaks on stdout and the script reads it, so a second subcommand that also spoke there
    # would have its notes read as instructions. Everything it has to say goes to stderr (entry 352).
    tasks = tmp_path / "tasks.json"
    tasks.write_text(
        json.dumps(
            {
                "tasks": [
                    {"id": "T1", "branch": "agents/a", "status": "pushed", "needs": []}
                ]
            }
        )
    )
    record = tmp_path / "merged.json"
    monkeypatch.setattr(sys, "stdin", io.StringIO("agents/a\n"))
    assert (
        task_order.main(["record", "--tasks", str(tasks), "--record", str(record)]) == 0
    )
    assert json.loads(record.read_text())["merged"] == ["T1"]
    assert capsys.readouterr().out == ""


def test_a_missing_ledger_leaves_the_record_command_silent_on_stdout(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    record = tmp_path / "merged.json"
    monkeypatch.setattr(sys, "stdin", io.StringIO("agents/a\n"))
    assert (
        task_order.main(
            ["record", "--tasks", str(tmp_path / "nope.json"), "--record", str(record)]
        )
        == 0
    )
    assert not record.exists()
    assert capsys.readouterr().out == ""


# ----- A branch needs an approval at the commit being merged ----------------------------------


def test_a_pushed_task_without_a_review_is_held(repo: Path) -> None:
    # The rule that a seat reviews a tip before it lands is enforced today only by seats reading the
    # ledger; T82 reached main that way with the approval recorded after the merge (#1002).
    commit_on(repo, "agents/a", "src/a.py", "work\n")
    tasks = ledger(
        {
            "id": "T1",
            "branch": "agents/a",
            "status": "pushed",
            "needs": [],
            "owns": ["src/a.py"],
            "reviews": [],
        }
    )
    held = decisions(["agents/a"], tasks, check_reviews=True, repo=repo)
    assert len(held) == 1
    branch, reason = held[0]
    assert branch == "agents/a"
    assert reason is not None and "T1" in reason and "no approve review" in reason


def test_an_approval_of_an_older_tip_does_not_let_a_newer_commit_land(repo: Path) -> None:
    # A force-push after the review is exactly the case: T83 moved 6bffdd3 -> 1a6c5c3 (#1002), so an
    # approval must name the commit being merged, not any commit the branch once had.
    commit_on(repo, "agents/a", "src/a.py", "reviewed\n")
    reviewed = head_of(repo, "agents/a")
    commit_on(repo, "agents/a", "src/a.py", "added after the review\n")
    tasks = ledger(
        {
            "id": "T1",
            "branch": "agents/a",
            "status": "pushed",
            "needs": [],
            "owns": ["src/a.py"],
            "reviews": [{"by": "other", "verdict": "approve", "tip": reviewed}],
        }
    )
    assert decisions(["agents/a"], tasks, check_reviews=True, repo=repo)[0][1] is not None
    # The same approval does license the commit it was made at.
    git(repo, "reset", "-q", "--hard", reviewed)
    assert decisions(["agents/a"], tasks, check_reviews=True, repo=repo) == [
        ("agents/a", None)
    ]


def test_an_approval_at_the_tip_lets_the_branch_land(repo: Path) -> None:
    # Seats record a short sha, so a prefix of the commit being merged is the same commit.
    commit_on(repo, "agents/a", "src/a.py", "work\n")
    tip = head_of(repo, "agents/a")
    for recorded in (tip, tip[:7]):
        tasks = ledger(
            {
                "id": "T1",
                "branch": "agents/a",
                "status": "pushed",
                "needs": [],
                "owns": ["src/a.py"],
                "reviews": [{"by": "other", "verdict": "approve", "tip": recorded}],
            }
        )
        assert decisions(["agents/a"], tasks, check_reviews=True, repo=repo) == [
            ("agents/a", None)
        ]


def test_a_changes_verdict_is_not_an_approval(repo: Path) -> None:
    commit_on(repo, "agents/a", "src/a.py", "work\n")
    tasks = ledger(
        {
            "id": "T1",
            "branch": "agents/a",
            "status": "pushed",
            "needs": [],
            "owns": ["src/a.py"],
            "reviews": [{"by": "other", "verdict": "changes", "tip": head_of(repo, "agents/a")}],
        }
    )
    assert decisions(["agents/a"], tasks, check_reviews=True, repo=repo)[0][1] is not None


def test_the_review_gate_says_nothing_about_a_branch_with_no_ledger(repo: Path) -> None:
    # The override flag exists for this: a repository, or a branch, the table never tracked.
    commit_on(repo, "agents/a", "src/a.py", "work\n")
    assert decisions(["agents/a"], None, check_reviews=True, repo=repo) == [
        ("agents/a", None)
    ]
    assert decisions(["agents/a"], ledger(), check_reviews=True, repo=repo) == [
        ("agents/a", None)
    ]


def test_a_task_that_is_not_ready_needs_no_review_yet(repo: Path) -> None:
    # Only work claiming to be ready is asked for an approval; an open task's branch is already
    # held by its status, and asking twice would bury the real reason.
    commit_on(repo, "agents/a", "src/a.py", "work\n")
    tasks = ledger(
        {"id": "T1", "branch": "agents/a", "status": "claimed", "needs": [], "owns": []}
    )
    held = decisions(["agents/a"], tasks, check_reviews=True, repo=repo)[0][1]
    assert held is not None and "no approve review" not in held


def test_a_changes_review_at_the_tip_holds_even_beside_an_approval(repo: Path) -> None:
    # A second reviewer's objection is the point of having two: an earlier approval from another
    # seat must not answer it (#1014). T84 landed under exactly this shape.
    commit_on(repo, "agents/a", "src/a.py", "work\n")
    tip = head_of(repo, "agents/a")
    tasks = ledger(
        {
            "id": "T1",
            "branch": "agents/a",
            "status": "pushed",
            "needs": [],
            "owns": ["src/a.py"],
            "reviews": [
                {"by": "first", "verdict": "approve", "tip": tip[:7], "seq": 10},
                {"by": "second", "verdict": "changes", "tip": tip[:7], "seq": 11},
            ],
        }
    )
    held = decisions(["agents/a"], tasks, check_reviews=True, repo=repo)
    assert held[0][1] is not None and "second" in held[0][1]


def test_a_reviewer_who_withdraws_their_changes_at_the_tip_lets_it_land(repo: Path) -> None:
    commit_on(repo, "agents/a", "src/a.py", "work\n")
    tip = head_of(repo, "agents/a")
    tasks = ledger(
        {
            "id": "T1",
            "branch": "agents/a",
            "status": "pushed",
            "needs": [],
            "owns": ["src/a.py"],
            "reviews": [
                {"by": "first", "verdict": "approve", "tip": tip[:7], "seq": 10},
                {"by": "second", "verdict": "changes", "tip": tip[:7], "seq": 11},
                {"by": "second", "verdict": "approve", "tip": tip[:7], "seq": 12},
            ],
        }
    )
    assert decisions(["agents/a"], tasks, check_reviews=True, repo=repo) == [("agents/a", None)]


def test_a_changes_review_at_an_older_tip_does_not_hold_a_new_commit(repo: Path) -> None:
    # The tip is what is being asked about, both ways: an objection to a commit this branch no
    # longer carries holds nothing, which is why a push after an objection needs a fresh review.
    commit_on(repo, "agents/a", "src/a.py", "objected to\n")
    objected = head_of(repo, "agents/a")
    commit_on(repo, "agents/a", "src/a.py", "fixed\n")
    tip = head_of(repo, "agents/a")
    tasks = ledger(
        {
            "id": "T1",
            "branch": "agents/a",
            "status": "pushed",
            "needs": [],
            "owns": ["src/a.py"],
            "reviews": [
                {"by": "second", "verdict": "changes", "tip": objected[:7], "seq": 11},
                {"by": "first", "verdict": "approve", "tip": tip[:7], "seq": 12},
            ],
        }
    )
    assert decisions(["agents/a"], tasks, check_reviews=True, repo=repo) == [("agents/a", None)]


def test_a_branch_no_task_names_is_held_when_reviews_are_checked(repo: Path) -> None:
    # The ledger is how a review attaches to work, so a branch outside it cannot be reviewed and
    # must not reach main on the strength of its commit date alone (row 39, entry 1011).
    commit_on(repo, "agents/stray", "src/a.py", "work\n")
    held = decisions(["agents/stray"], ledger({"id": "T1", "branch": "agents/x"}),
                     check_reviews=True, repo=repo)
    assert held[0][1] is not None and "no task in the ledger" in held[0][1]


def test_a_branch_no_task_names_still_lands_when_reviews_are_not_checked(repo: Path) -> None:
    commit_on(repo, "agents/stray", "src/a.py", "work\n")
    assert decisions(["agents/stray"], ledger({"id": "T1", "branch": "agents/x"}), repo=repo) == [
        ("agents/stray", None)
    ]


# ----- Slip rows land without a task -------------------------------------------------------------

SLIPS_LOG = task_order.SLIPS_LOG
_LOG_BASE = "| # | Seat |\n|---|---|\n| 1 | Claude |\n"


@pytest.fixture
def slips_repo(repo: Path) -> Path:
    """The base repository with a slips log already on `main`."""
    commit_on(repo, "main", SLIPS_LOG, _LOG_BASE)
    return repo


# The reviewed-ledger rule holds an untasked branch; the slip-rows exemption lets an
# append to the slips log through it, with or without a ledger, and nothing else.
def test_a_slip_rows_branch_that_only_appends_lands_with_no_task(slips_repo: Path) -> None:
    commit_on(slips_repo, "agents/slips-claude-1208", SLIPS_LOG, _LOG_BASE + "| 2 | Gemini |\n")
    unrelated = ledger({"id": "T1", "branch": "agents/other", "status": "claimed", "needs": []})
    branch = "agents/slips-claude-1208"
    assert decisions([branch], unrelated, repo=slips_repo, check_reviews=True) == [(branch, None)]
    assert decisions([branch], None, repo=slips_repo, check_reviews=True) == [(branch, None)]


def test_a_slip_rows_branch_that_removes_a_row_is_held(slips_repo: Path) -> None:
    commit_on(slips_repo, "agents/slips-claude-1208", SLIPS_LOG, "| # | Seat |\n|---|---|\n")
    held = dict(decisions(["agents/slips-claude-1208"], None, repo=slips_repo))
    assert "removes 1 line" in (held["agents/slips-claude-1208"] or "")


def test_a_slip_rows_branch_that_touches_another_file_is_held(slips_repo: Path) -> None:
    commit_on(slips_repo, "agents/slips-claude-1208", SLIPS_LOG, _LOG_BASE + "| 2 | Gemini |\n")
    commit_on(slips_repo, "agents/slips-claude-1208", "src/a.py", "smuggled\n")
    held = dict(decisions(["agents/slips-claude-1208"], None, repo=slips_repo))
    assert "src/a.py" in (held["agents/slips-claude-1208"] or "")


def test_a_slip_rows_branch_with_no_change_to_the_log_is_held(slips_repo: Path) -> None:
    git(slips_repo, "branch", "agents/slips-claude-1208", "main")
    held = dict(decisions(["agents/slips-claude-1208"], None, repo=slips_repo))
    assert held["agents/slips-claude-1208"] is not None
