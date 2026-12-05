"""The hub's startup check that marks pushed tasks merged when git shows them on main.

Without it, a merge made while the hub was stopped leaves the task pushed and everything that
needs it blocked (transcript of 2026-12-03, entries 321 and 322). The invariants: only pushed
tasks whose branch is on main change; a branch git cannot answer about is left alone with a
warning; the change is one hub entry that survives a restore; and a real repository gives the
same answers as the fake one. The merge record is believed only when the branch is gone:
when git can see the branch, git decides, so a record left by an undone merge or overtaken
by a newer push marks nothing (entries 379 and 380).
"""

import subprocess
from pathlib import Path

import pytest
from test_engine import seated

from roundtable import server
from roundtable.engine import Engine
from roundtable.limits import Limits
from roundtable.messages import render_recently_merged
from roundtable.reconcile import git_runner, landed_commits, reconcile_merged


def pushed_ledger() -> tuple[Engine, list, object]:
    """Builds a session with T1 and T2 pushed on branches agents/b1 and agents/b2, and T3 needing T1."""
    engine, stored, clock, (a, b) = seated(2)
    engine.start("goal")
    engine.post(
        a,
        "plan",
        tasks=[
            {"title": "one", "owns": ["one"], "claim": True},
            {"title": "two", "owns": ["two"]},
            {"title": "three", "owns": ["three"], "needs": ["T1"]},
        ],
    )
    engine.post(
        b, "two", task_updates=[{"id": "T2", "claim": True, "branch": "agents/b2"}]
    )
    engine.post(
        a,
        "pushed",
        task_updates=[{"id": "T1", "status": "pushed", "branch": "agents/b1"}],
    )
    engine.post(b, "pushed", task_updates=[{"id": "T2", "status": "pushed"}])
    return engine, stored, clock


def fake_git(answers: dict[str, int]) -> object:
    """Returns a runner answering is-ancestor for each branch from a table of exit codes."""
    return lambda args: answers[args[2]]


def test_only_branches_on_main_are_marked_merged() -> None:
    engine, stored, _clock = pushed_ledger()
    merged, warnings = reconcile_merged(
        engine, fake_git({"agents/b1": 0, "agents/b2": 1})
    )
    assert merged == ["T1"] and warnings == []
    states = {t.id: t.status for t in engine.tasks(include_finished=True)}
    assert states == {"T1": "merged", "T2": "pushed", "T3": "open"}
    assert engine.task_json(engine.tasks()[-1])["runnable"] is True
    assert sum(1 for e in stored if e.event and e.event["type"] == "tasks_merged") == 1


def test_unanswerable_branch_is_left_pushed_with_a_warning() -> None:
    engine, stored, _clock = pushed_ledger()
    before = len(stored)
    merged, warnings = reconcile_merged(
        engine, fake_git({"agents/b1": 128, "agents/b2": 1})
    )
    assert merged == [] and len(stored) == before
    assert len(warnings) == 1 and "agents/b1 (T1)" in warnings[0]


def test_reconciled_merge_survives_restore() -> None:
    engine, stored, clock = pushed_ledger()
    reconcile_merged(engine, fake_git({"agents/b1": 0, "agents/b2": 0}))
    restored = Engine.restore(list(stored), Limits(), sink=stored.append, clock=clock)
    assert {t.id: t.status for t in restored.tasks(include_finished=True)} == {
        "T1": "merged",
        "T2": "merged",
        "T3": "open",
    }
    # Running the check again finds nothing left to change.
    assert reconcile_merged(restored, fake_git({}))[0] == []


def test_real_git_answers_the_three_ways(tmp_path: Path) -> None:
    def git(*args: str) -> None:
        subprocess.run(
            ["git", "-C", str(tmp_path), *args], check=True, capture_output=True
        )

    git("init", "-q", "-b", "main")
    git(
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.invalid",
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "a",
    )
    git("branch", "b1")
    git("checkout", "-q", "-b", "b2")
    git(
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.invalid",
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "b",
    )
    run = git_runner(tmp_path)
    assert run(["merge-base", "--is-ancestor", "b1", "main"]) == 0
    assert run(["merge-base", "--is-ancestor", "b2", "main"]) == 1
    assert run(["merge-base", "--is-ancestor", "gone", "main"]) not in (0, 1)
    assert git_runner(tmp_path / "missing")(["status"]) not in (0, 1)


def test_merge_record_covers_pruned_branches(tmp_path: Path) -> None:
    # --prune deletes the branches git would be asked about; the record still names the tasks.
    engine, _stored, _clock = pushed_ledger()
    record = tmp_path / "merged.json"
    record.write_text('{"merged": ["T1", "T9"]}')
    merged, warnings = reconcile_merged(
        engine, fake_git({"agents/b1": 128, "agents/b2": 128}), record
    )
    assert merged == ["T1"]
    assert len(warnings) == 1 and "agents/b2 (T2)" in warnings[0]


def test_unreadable_record_falls_back_to_git(tmp_path: Path) -> None:
    engine, _stored, _clock = pushed_ledger()
    record = tmp_path / "merged.json"
    record.write_text("not json")
    merged, warnings = reconcile_merged(
        engine, fake_git({"agents/b1": 0, "agents/b2": 1}), record
    )
    assert merged == ["T1"]
    assert len(warnings) == 1 and "cannot read the merge record" in warnings[0]


def test_stale_record_loses_to_git_when_the_branch_still_exists(tmp_path: Path) -> None:
    # The live case of entry 379: the record names T1 and T2, but the merge was undone for
    # T1 and T2 gained a newer tip; only a pruned branch lets the record decide.
    engine, _stored, _clock = pushed_ledger()
    record = tmp_path / "merged.json"
    record.write_text('{"merged": ["T1", "T2"]}')
    merged, warnings = reconcile_merged(
        engine, fake_git({"agents/b1": 1, "agents/b2": 1}), record
    )
    assert merged == []
    assert len(warnings) == 2 and all("has commits main lacks" in w for w in warnings)
    merged, _ = reconcile_merged(
        engine, fake_git({"agents/b1": 128, "agents/b2": 0}), record
    )
    assert merged == ["T1", "T2"]


def test_the_record_shapes_both_id_only_and_id_with_commit(tmp_path: Path) -> None:
    # A record written before the commit was recorded keeps working beside one written after, so
    # the upgrade needs no migration of the file on disk (entry 391).
    engine, _stored, _clock = pushed_ledger()
    record = tmp_path / "merged.json"
    record.write_text('{"merged": ["T1", {"id": "T2", "sha": "sha-b2"}]}')
    merged, warnings = reconcile_merged(
        engine, fake_git({"agents/b1": 128, "agents/b2": 128, "sha-b2": 0}), record
    )
    assert merged == ["T1", "T2"] and warnings == []


def test_a_recorded_commit_that_is_not_on_main_marks_nothing(tmp_path: Path) -> None:
    # The pruned branch is the one case the record is believed, and the commit is what turns that
    # from trust into a check: a record naming a commit main lacks describes a merge that is not
    # there, so the task stays pushed and the warning says so.
    engine, _stored, _clock = pushed_ledger()
    record = tmp_path / "merged.json"
    record.write_text('{"merged": [{"id": "T1", "sha": "sha-gone"}]}')
    merged, warnings = reconcile_merged(
        engine, fake_git({"agents/b1": 128, "agents/b2": 1, "sha-gone": 1}), record
    )
    assert merged == []
    assert len(warnings) == 1 and "sha-gone" in warnings[0]


def test_a_record_entry_of_neither_shape_warns_instead_of_becoming_a_name(
    tmp_path: Path,
) -> None:
    # The old reader stringified anything it did not understand, so an object entry turned into a
    # name matching no task and the task silently stopped being marked merged. A guess here would
    # be worse than a dropped entry, so it is dropped and said out loud.
    engine, _stored, _clock = pushed_ledger()
    record = tmp_path / "merged.json"
    record.write_text('{"merged": [{"task": "T1"}, "T2"]}')
    merged, warnings = reconcile_merged(
        engine, fake_git({"agents/b1": 128, "agents/b2": 128}), record
    )
    assert merged == ["T2"]
    assert any("neither a task name" in w for w in warnings)


def branchless_pushed() -> tuple[Engine, list, object]:
    """Builds a session with one pushed task that was never given a branch."""
    engine, stored, clock, (a, b) = seated(2)
    engine.start("goal")
    engine.post(a, "plan", tasks=[{"title": "one", "owns": ["one"]}])
    engine.post(b, "claim", task_updates=[{"id": "T1", "claim": True}])
    engine.post(a, "waiting on the push")
    engine.post(b, "pushed", task_updates=[{"id": "T1", "status": "pushed"}])
    return engine, stored, clock


def test_a_branchless_task_is_checked_by_its_recorded_commit(tmp_path: Path) -> None:
    # A task with no branch is the one case with nothing for git to be asked about, so before the
    # commit was recorded the hub had no choice but to trust the id. Now it checks when it can
    # (entry 397).
    engine, _stored, _clock = branchless_pushed()
    record = tmp_path / "merged.json"
    record.write_text('{"merged": [{"id": "T1", "sha": "sha-1"}]}')
    merged, warnings = reconcile_merged(engine, fake_git({"sha-1": 0}), record)
    assert merged == ["T1"] and warnings == []

    engine, _stored, _clock = branchless_pushed()
    record.write_text('{"merged": [{"id": "T1", "sha": "sha-gone"}]}')
    merged, warnings = reconcile_merged(engine, fake_git({"sha-gone": 1}), record)
    assert merged == []
    assert len(warnings) == 1 and "sha-gone" in warnings[0]


def test_a_commit_git_cannot_answer_about_still_leaves_the_record_in_charge(
    tmp_path: Path,
) -> None:
    # Only an explicit "not an ancestor" is evidence against the record. git failing outright —
    # a hub started somewhere with no repository, say — is not, and the record exists precisely for
    # the case where there is nothing else to ask (entry 401).
    for branchless in (True, False):
        engine, _stored, _clock = branchless_pushed() if branchless else pushed_ledger()
        record = tmp_path / "merged.json"
        record.write_text('{"merged": [{"id": "T1", "sha": "sha-1"}]}')
        merged, warnings = reconcile_merged(
            engine,
            fake_git({"sha-1": 128, "agents/b1": 128, "agents/b2": 128}),
            record,
        )
        assert "T1" in merged, branchless
        # T2 earns its own warning for the same silence, which is the rule from entry 380; what
        # must not happen is the recorded commit being read as evidence against the record.
        assert not any("sha-1" in w for w in warnings), branchless


# ----- The commit a task landed as, for the merged tail ----------------------------------------


def landed_repo(tmp_path: Path) -> tuple[object, Path]:
    """Builds a repository with one commit on `main` and one only on a branch.

    Returns:
        The git runner for that repository, and where its merge record should live.
    """

    def git(*args: str) -> None:
        subprocess.run(
            ["git", "-C", str(tmp_path), *args], check=True, capture_output=True
        )

    git("init", "-q", "-b", "main")
    git(
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.invalid",
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "on main",
    )
    git("checkout", "-q", "-b", "off-main")
    git(
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.invalid",
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "not on main",
    )
    return git_runner(tmp_path), tmp_path / "merged.json"


def test_landed_commits_returns_only_commits_git_confirms_on_main(
    tmp_path: Path,
) -> None:
    """The tail names a commit the store checked, never one a seat typed."""
    run, record = landed_repo(tmp_path)
    on_main = subprocess.run(
        ["git", "-C", str(tmp_path), "rev-parse", "main"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    record.write_text(
        f'{{"merged": [{{"id": "T1", "sha": "{on_main}"}}, {{"id": "T2", '
        f'"sha": "{"0" * 40}"}}, {{"id": "T3", "sha": "{"d" * 40}"}}, {{"id": "T4"}}]}}'
    )
    shas, warnings = landed_commits(record, run)
    assert shas == {"T1": on_main}
    assert warnings == []


def test_landed_commits_says_so_when_the_record_or_git_is_missing(
    tmp_path: Path,
) -> None:
    """No record and no git are both answered with no commits, and a warning, not a guess."""
    missing = tmp_path / "merged.json"
    shas, warnings = landed_commits(missing, git_runner(tmp_path / "no-repo"))
    assert shas == {} and warnings == []
    run, record = landed_repo(tmp_path)
    record.write_text("not json")
    shas, warnings = landed_commits(record, run)
    assert shas == {} and len(warnings) == 1 and "cannot read" in warnings[0]


def test_landed_commits_reads_both_shapes_the_record_has_ever_used(
    tmp_path: Path,
) -> None:
    """Bare names predate the sha; they are read, and they answer with no commit."""
    run, record = landed_repo(tmp_path)
    record.write_text('{"merged": ["T5", {"id": "T6"}]}')
    shas, warnings = landed_commits(record, run)
    assert shas == {} and warnings == []


def test_the_merged_tail_prints_a_verified_commit_and_omits_an_unverified_one() -> None:
    """The line a seat reads: a commit for the task git confirmed, nothing for the rest."""
    tasks = [
        {"id": "T1", "title": "one", "updated_seq": 5, "branch": "agents/one"},
        {"id": "T2", "title": "two", "updated_seq": 6},
    ]
    block = render_recently_merged(tasks, {"T1": "abc1234567890def"})
    assert "T1 merged at #5: one (branch agents/one) (abc123456)" in block
    assert block.index("T1") < block.index("T2")
    assert "T2 merged at #6: two" in block and "T2 merged at #6: two ()" not in block


# ----- The hub's cache over those commits -----------------------------------------------------


def counting_hub(
    tmp_path: Path, code: int, monkeypatch: pytest.MonkeyPatch
) -> tuple[object, list, Path]:
    """Builds a hub whose git calls are counted, with a record naming one landed task."""
    from roundtable.console import Console
    from roundtable.server import Hub

    engine, _stored, _clock, _keys = seated(1)
    record = tmp_path / "merged.json"
    record.write_text('{"merged": [{"id": "T1", "sha": "' + "a" * 40 + '"}]}')
    hub = Hub(
        engine,
        Console(lambda: False),
        port=0,
        web=False,
        tasks_file=tmp_path / "tasks.json",
    )
    hub.repo = tmp_path
    calls: list = []

    def fake(args: list[str]) -> int:
        calls.append(args)
        return code

    monkeypatch.setattr(server.reconcile, "git_runner", lambda _repo: fake)
    return hub, calls, record


def test_the_hub_verifies_a_landed_commit_once_and_remembers_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A turn's delivery asks git about a commit once, not once per turn."""
    hub, calls, _record = counting_hub(tmp_path, 0, monkeypatch)
    assert hub._landed_commits(["T1", "T2"]) == {"T1": "a" * 40}
    first = len(calls)
    assert hub._landed_commits(["T1", "T2"]) == {"T1": "a" * 40}
    assert len(calls) == first
    assert hub._landed_commits(["T2"]) == {}
    assert len(calls) == first


def test_the_hub_asks_again_after_a_record_change_and_never_trusts_a_stale_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A record that no longer names the task retires its cached commit."""
    hub, calls, record = counting_hub(tmp_path, 0, monkeypatch)
    assert hub._landed_commits(["T1"]) == {"T1": "a" * 40}
    record.write_text('{"merged": [{"id": "T9", "sha": "' + "b" * 40 + '"}]}')
    record.touch()
    assert hub._landed_commits(["T1", "T9"]) == {"T9": "b" * 40}
    assert len(calls) == 2


def test_the_hub_remembers_nothing_git_could_not_confirm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A git answer of `False` is not a commit, and is asked again rather than cached."""
    hub, calls, _record = counting_hub(tmp_path, 1, monkeypatch)
    assert hub._landed_commits(["T1"]) == {}
    assert hub._landed_commits(["T1"]) == {}
    assert len(calls) == 2


def test_hub_init_keeps_the_repository_set_by_watch_merges(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Starting a hub inside a repository keeps its git store wired for tail lookups."""
    from roundtable import restart_vote as rv
    from roundtable.console import Console
    from roundtable.server import Hub

    _run, record = landed_repo(tmp_path)
    on_main = subprocess.run(
        ["git", "-C", str(tmp_path), "rev-parse", "main"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    record.write_text(f'{{"merged": [{{"id": "T1", "sha": "{on_main}"}}]}}')
    monkeypatch.setenv(rv.REPO_ENV, str(tmp_path))
    engine, _stored, _clock, _keys = seated(1)
    hub = Hub(
        engine,
        Console(lambda: False),
        port=0,
        web=False,
        tasks_file=tmp_path / "tasks.json",
    )
    assert hub.repo == tmp_path
    assert hub.commit_exists is not None
    assert hub._landed_commits(["T1"]) == {"T1": on_main}


def test_your_turn_delivery_renders_verified_commits_from_real_hub(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Delivering a turn lists each merged task with its short commit hash from the store."""
    from roundtable import restart_vote as rv
    from roundtable.console import Console
    from roundtable.engine import TurnStatus
    from roundtable.server import Hub

    _run, record = landed_repo(tmp_path)
    on_main = subprocess.run(
        ["git", "-C", str(tmp_path), "rev-parse", "main"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    record.write_text(f'{{"merged": [{{"id": "T1", "sha": "{on_main}"}}]}}')
    monkeypatch.setenv(rv.REPO_ENV, str(tmp_path))
    engine, _stored, _clock, (a, b) = seated(2)
    engine.start("goal")
    engine.post(a, "plan", tasks=[{"title": "one", "owns": ["one"], "claim": True}])
    engine.post(b, "ok")
    engine.post(
        a, "pushed", task_updates=[{"id": "T1", "status": "pushed", "branch": "agents/b1"}]
    )
    reconcile_merged(engine, fake_git({"agents/b1": 0}))
    hub = Hub(
        engine,
        Console(lambda: False),
        port=0,
        web=False,
        tasks_file=tmp_path / "tasks.json",
    )
    assert hub._landed_commits(iter(["T1"])) == {"T1": on_main}
    rendered = hub._render_wait(TurnStatus.YOUR_TURN, [], engine.turn_context(a))
    assert "T1 merged at #" in rendered
    assert f"({on_main[:9]})" in rendered
