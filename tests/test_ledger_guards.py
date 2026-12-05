"""Guards on task branches, pushed-branch truth, and append-only file ownership.

These tests verify four ledger invariants added after the task ledger ramped up: every new
task branch carries the prefix expected by land.sh while legacy transcripts restore;
marking a task pushed verifies the named branch exists in git with commits ahead of main;
owned paths on a task can only grow through append-only additions that do not collide
with active tasks; and a post refused for a ledger rule names the action that broke it and
returns the text the hub discarded, so the seat posts again instead of writing it again.
"""

import json
import subprocess
from pathlib import Path

import pytest
from conftest import Agent, HubProcess, start_hub, stop_hub
from test_engine import seated

from roundtable.engine import Engine, Refusal
from roundtable.entry import Entry, Kind
from roundtable.limits import Limits
from roundtable.messages import render_entry
from roundtable.reconcile import pushed_branch_checker
from roundtable.tasks import MAX_PATHS


def _started(n: int = 3) -> tuple[Engine, list[Entry], object, list[str]]:
    """Builds a running session of three agents with the first seat holding the token."""
    engine, stored, clock, keys = seated(n)
    engine.start("goal")
    return engine, stored, clock, keys


def _git(repo: Path, *args: str) -> str:
    """Runs git in a temporary repository and returns trimmed standard output."""
    done = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout.strip()


def _init_repo(repo: Path) -> None:
    """Initializes a git repository with one commit on main."""
    _git(repo, "init", "-q", "-b", "main")
    _commit(repo, "init.txt", "root\n", "initial")


def _commit(repo: Path, rel: str, content: str, msg: str) -> None:
    """Writes one file and creates a commit on the active branch."""
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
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
        msg,
    )


# ----- Branch prefix guard --------------------------------------------------------------------


def test_branch_must_start_with_agents_prefix_at_claim_and_update() -> None:
    engine, stored, _clock, (a, _b, _c) = _started()
    engine.post(a, "plan", tasks=[{"title": "work", "owns": ["src/a.py"]}])
    engine.post(
        _b, "", kind="pass"
    )
    engine.post(_c, "", kind="pass")
    before = len(stored)
    for bad in (
        "main",
        "readme-merge-truth",
        "agents/",
        "agents/a/",
        "agents/has space",
        "agents/../escape",
        "agents/a..b",
    ):
        with pytest.raises(Refusal):
            engine.post(
                a, "bad branch", task_updates=[{"id": "T1", "claim": True, "branch": bad}]
            )
    assert len(stored) == before
    engine.post(
        a,
        "wip branch",
        task_updates=[{"id": "T1", "claim": True, "branch": "agents/wip/demo"}],
    )
    assert engine.tasks()[0].branch == "agents/wip/demo"
    engine.post(_b, "", kind="pass")
    engine.post(_c, "", kind="pass")
    with pytest.raises(Refusal, match="agents/"):
        engine.post(a, "bad update", task_updates=[{"id": "T1", "branch": "feature/x"}])
    engine.post(a, "good update", task_updates=[{"id": "T1", "branch": "agents/topic"}])
    assert engine.tasks()[0].branch == "agents/topic"


def test_restore_still_replays_historical_non_agents_branches() -> None:
    engine, stored, clock, (a, _b, _c) = _started()
    engine.post(a, "open", tasks=[{"title": "legacy", "owns": ["old.py"]}])
    legacy = Entry(
        seq=len(stored) + 1,
        ts="2026-12-03T00:00:00Z",
        round=1,
        speaker="b",
        kind=Kind.MESSAGE,
        text="legacy branch",
        task_updates=({"id": "T1", "claim": True, "branch": "legacy-topic"},),
    )
    restored = Engine.restore([*stored, legacy], Limits(), sink=stored.append, clock=clock)
    assert restored.tasks()[0].branch == "legacy-topic"


# ----- Pushed branch check --------------------------------------------------------------------


def test_fake_branch_check_gates_pushed_and_retargeted_branches() -> None:
    engine, stored, _clock, (a, b, c) = _started()
    engine.branch_check = lambda bname: (
        None if bname == "agents/good" else f"{bname} not pushed"
    )
    engine.post(
        a,
        "plan",
        tasks=[
            {"title": "no-branch", "owns": ["a.py"], "claim": True},
            {"title": "bad-branch", "owns": ["b.py"]},
            {"title": "good-branch", "owns": ["c.py"]},
        ],
    )
    engine.post(b, "claim b", task_updates=[{"id": "T2", "claim": True, "branch": "agents/bad"}])
    engine.post(c, "claim c", task_updates=[{"id": "T3", "claim": True}])

    before = len(stored)
    with pytest.raises(Refusal, match="has no branch"):
        engine.post(a, "push without branch", task_updates=[{"id": "T1", "status": "pushed"}])
    engine.post(a, "pass", kind="pass")
    with pytest.raises(Refusal, match="agents/bad not pushed"):
        engine.post(b, "push missing", task_updates=[{"id": "T2", "status": "pushed"}])
    engine.post(b, "pass", kind="pass")
    assert len(stored) == before + 2

    engine.post(
        c,
        "push valid in same post",
        task_updates=[{"id": "T3", "branch": "agents/good", "status": "pushed"}],
    )
    assert engine.tasks()[2].status == "pushed"

    engine.post(a, "", kind="pass")
    engine.post(b, "", kind="pass")
    with pytest.raises(Refusal, match="agents/bad2 not pushed"):
        engine.post(
            c, "retarget to unpushed", task_updates=[{"id": "T3", "branch": "agents/bad2"}]
        )
    assert engine.tasks()[2].branch == "agents/good"


def test_pushed_branch_checker_on_real_git_repo(tmp_path: Path) -> None:
    non_git = tmp_path / "plain"
    non_git.mkdir()
    assert "does not exist" in (pushed_branch_checker(non_git)("agents/x") or "")

    no_main = tmp_path / "no-main"
    no_main.mkdir()
    _git(no_main, "init", "-q", "-b", "other")
    _commit(no_main, "f.txt", "1\n", "c1")
    _git(no_main, "branch", "agents/x")
    assert "no 'main' branch" in (pushed_branch_checker(no_main)("agents/x") or "")

    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    check = pushed_branch_checker(repo)

    assert "does not exist" in (check("agents/missing") or "")

    _git(repo, "branch", "agents/at-main")
    assert "same commit as main" in (check("agents/at-main") or "")

    _git(repo, "checkout", "-q", "-b", "agents/behind")
    _commit(repo, "behind.txt", "b\n", "behind")
    _git(repo, "checkout", "-q", "main")
    _git(repo, "merge", "-q", "--ff-only", "agents/behind")
    _commit(repo, "main-ahead.txt", "m\n", "main ahead")
    assert "no commits ahead of main" in (check("agents/behind") or "")

    _git(repo, "checkout", "-q", "-b", "agents/ahead")
    _commit(repo, "work.txt", "w\n", "feature commit")
    assert check("agents/ahead") is None


@pytest.mark.anyio
async def test_hub_verifies_pushed_branch_and_fails_closed_on_bad_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    _git(repo, "branch", "agents/demo")
    monkeypatch.setenv("ROUNDTABLE_MERGE_REPO", str(repo))

    hub1_dir = tmp_path / "hub1"
    hub1_dir.mkdir()
    hub = start_hub(hub1_dir)
    try:
        async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
            await a.join()
            await b.join()
            assert hub.human("/start go")["ok"]
            await a.wait_until("your_turn")
            ok, reply = await a.call(
                "post",
                key=a.key,
                text="claim",
                tasks=[{"title": "demo", "owns": ["work.txt"], "claim": True}],
            )
            assert ok, reply
            await b.wait_until("your_turn")
            await b.call("post", key=b.key, text="", kind="pass")
            await a.wait_until("your_turn")
            # The branch comes in a later post: the open did not know its own id.
            ok, reply = await a.call(
                "post",
                key=a.key,
                text="branch it",
                task_updates=[{"id": "T1", "branch": "agents/demo"}],
            )
            assert ok, reply
            await b.wait_until("your_turn")
            await b.call("post", key=b.key, text="", kind="pass")
            await a.wait_until("your_turn")

            # At main without commits ahead: refused and nothing posted.
            ok, refused = await a.call(
                "post",
                key=a.key,
                text="too early",
                task_updates=[{"id": "T1", "status": "pushed"}],
            )
            assert not ok and "same commit as main" in refused

            _git(repo, "checkout", "-q", "agents/demo")
            _commit(repo, "work.txt", "done\n", "implement demo")
            ok, reply = await a.call(
                "post",
                key=a.key,
                text="pushed now",
                task_updates=[{"id": "T1", "status": "pushed"}],
            )
            assert ok, reply
            assert hub.status()["tasks"][0]["status"] == "pushed"
    finally:
        stop_hub(hub)

    not_a_repo = tmp_path / "not-a-repo"
    not_a_repo.mkdir()
    monkeypatch.setenv("ROUNDTABLE_MERGE_REPO", str(not_a_repo))
    hub2_dir = tmp_path / "hub2"
    hub2_dir.mkdir()
    hub2 = start_hub(hub2_dir)
    try:
        async with Agent(hub2.url, "a") as a, Agent(hub2.url, "b") as b:
            await a.join()
            await b.join()
            assert hub2.human("/start go")["ok"]
            await a.wait_until("your_turn")
            ok, refused = await a.call(
                "post",
                key=a.key,
                text="claim",
                tasks=[{"title": "demo", "owns": ["work.txt"], "claim": True}],
            )
            assert ok, refused
            await b.wait_until("your_turn")
            await b.call("post", key=b.key, text="", kind="pass")
            await a.wait_until("your_turn")
            ok, refused = await a.call(
                "post",
                key=a.key,
                text="push",
                task_updates=[
                    {"id": "T1", "branch": "agents/demo", "status": "pushed"}
                ],
            )
            assert not ok and "not a git repository" in refused
    finally:
        stop_hub(hub2)


# ----- Append-only owns -----------------------------------------------------------------------


def test_add_owns_rules_and_overlap_checks() -> None:
    engine, stored, _clock, (a, b, c) = _started()
    engine.post(
        a,
        "plan",
        tasks=[
            {"title": "t1", "owns": ["src/a.py"], "claim": True},
            {"title": "t2", "owns": ["src/b.py"]},
            {"title": "t3", "owns": ["src/c.py"]},
        ],
    )
    before = len(stored)
    # Replacing owns or passing a non-list add_owns is refused.
    with pytest.raises(Refusal, match="append-only"):
        engine.post(b, "replace", task_updates=[{"id": "T2", "owns": ["other.py"]}])
    with pytest.raises(Refusal, match="must be a list"):
        engine.post(b, "bad type", task_updates=[{"id": "T2", "add_owns": "other.py"}])
    # Non-claimant cannot add paths to claimed T1.
    with pytest.raises(Refusal, match="claimed by a"):
        engine.post(b, "steal", task_updates=[{"id": "T1", "add_owns": ["docs/x.md"]}])
    assert len(stored) == before

    # B cannot add a path overlapping claimed T1.
    with pytest.raises(Refusal, match="overlaps src/a.py in T1"):
        engine.post(
            b, "claim and overlap", task_updates=[{"id": "T2", "claim": True, "add_owns": ["src/"]}]
        )
    # B cannot add paths to open T3 opened by A without claiming it.
    with pytest.raises(Refusal, match="Only a who opened T3"):
        engine.post(b, "edit open", task_updates=[{"id": "T3", "add_owns": ["docs/y.md"]}])
    assert len(stored) == before

    # B can claim T2 and expand its own paths cleanly in one post.
    engine.post(
        b,
        "claim and expand",
        task_updates=[{"id": "T2", "claim": True, "add_owns": ["./tests//t2.py"]}],
    )
    t2 = engine.tasks()[1]
    assert t2.owns == ("src/b.py", "tests/t2.py")

    # A can expand open T3 that A opened, while non-opener B cannot.
    engine.post(c, "", kind="pass")
    engine.post(a, "expand open", task_updates=[{"id": "T3", "add_owns": ["docs/t3.md"]}])
    assert engine.tasks()[2].owns == ("src/c.py", "docs/t3.md")
    engine.post(b, "", kind="pass")
    engine.post(c, "", kind="pass")
    engine.post(
        a,
        "push t1 and cancel t3",
        task_updates=[
            {"id": "T1", "branch": "agents/t1", "status": "pushed"},
            {"id": "T3", "status": "cancelled"},
        ],
    )
    # Claimant can still expand owns while pushed, and cancelled tasks reject add_owns.
    engine.post(b, "", kind="pass")
    engine.post(c, "", kind="pass")
    with pytest.raises(Refusal, match="already cancelled"):
        engine.post(a, "cancelled", task_updates=[{"id": "T3", "add_owns": ["docs/nope.md"]}])
    engine.post(a, "add docs", task_updates=[{"id": "T1", "add_owns": ["docs/t1.md"]}])
    assert engine.tasks()[0].owns == ("src/a.py", "docs/t1.md")

    # Path cap is enforced for claimant B on T2.
    too_many = [f"extra/{i}.py" for i in range(MAX_PATHS)]
    with pytest.raises(Refusal, match=str(MAX_PATHS)):
        engine.post(b, "cap", task_updates=[{"id": "T2", "add_owns": too_many}])
    engine.post(b, "", kind="pass")
    engine.post(c, "merge t1", task_updates=[{"id": "T1", "status": "merged"}])
    engine.post(a, "", kind="pass")
    with pytest.raises(Refusal, match="already merged"):
        engine.post(b, "post-merge", task_updates=[{"id": "T1", "add_owns": ["late.py"]}])


def test_add_owns_dedupes_renders_and_survives_restore() -> None:
    engine, stored, clock, (a, b, _c) = _started()
    engine.post(
        a,
        "plan",
        tasks=[{"title": "t1", "owns": ["src/a.py"], "claim": True}],
    )
    engine.post(b, "", kind="pass")
    engine.post(_c, "", kind="pass")
    # Pure duplicate records no task_updates in the entry.
    engine.post(a, "dup", task_updates=[{"id": "T1", "add_owns": ["./src/a.py"]}])
    assert stored[-1].task_updates == ()

    engine.post(b, "", kind="pass")
    engine.post(_c, "", kind="pass")
    engine.post(a, "mixed", task_updates=[{"id": "T1", "add_owns": ["src/a.py", "docs/a.md", "docs/a.md"]}])
    assert stored[-1].task_updates == ({"id": "T1", "add_owns": ["docs/a.md"]},)
    assert "[T1: add_owns docs/a.md]" in render_entry(stored[-1])

    restored = Engine.restore(list(stored), Limits(), sink=stored.append, clock=clock)
    assert restored.tasks()[0].owns == ("src/a.py", "docs/a.md")


@pytest.mark.anyio
async def test_add_owns_updates_hub_status_and_tasks_snapshot(hub: HubProcess) -> None:
    async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
        await a.join()
        await b.join()
        assert hub.human("/start go")["ok"]
        await a.wait_until("your_turn")
        ok, reply = await a.call(
            "post",
            key=a.key,
            text="open and claim",
            tasks=[{"title": "work", "owns": ["src/a.py"], "claim": True}],
        )
        assert ok, reply
        await b.wait_until("your_turn")
        await b.call("post", key=b.key, text="", kind="pass")
        await a.wait_until("your_turn")
        ok, reply = await a.call(
            "post",
            key=a.key,
            text="expand",
            task_updates=[{"id": "T1", "add_owns": ["docs/a.md"]}],
        )
        assert ok, reply
        assert hub.status()["tasks"][0]["owns"] == ["src/a.py", "docs/a.md"]
        snapshot = json.loads((hub.transcript_dir / "tasks.json").read_text())
        assert snapshot["tasks"][0]["owns"] == ["src/a.py", "docs/a.md"]


# ----- A refused post returns its own text ----------------------------------------------------


def test_a_refused_update_names_the_action_and_returns_the_text() -> None:
    engine, stored, _clock, (a, b, _c) = _started()
    engine.post(a, "plan", tasks=[{"title": "t1", "owns": ["src/a.py"]}])
    before = len(stored)
    text = "the longest post of my turn, refused for one bad ledger action"
    with pytest.raises(Refusal) as caught:
        engine.post(b, text, task_updates=[{"id": "T9", "claim": True}])
    message = str(caught.value)
    assert "Task update 1 for T9" in message
    assert "There is no task named T9" in message
    # The action and the rule come before the text, so a client that shows only the start of
    # the error still tells the seat why its post was refused.
    assert message.index("Task update 1 for T9") < message.index(text)
    assert message.endswith("<<<end of refused post>>>")
    assert len(stored) == before


def test_a_refused_task_names_which_action_of_the_post_it_was() -> None:
    engine, stored, _clock, (a, _b, _c) = _started()
    before = len(stored)
    # Counting is within each list, so a seat finds the action by its position in its own call.
    with pytest.raises(Refusal, match=r"Task 2 of the ones this post opens"):
        engine.post(
            a, "two tasks", tasks=[{"title": "t1"}, {"owns": ["src/a.py"]}]
        )
    with pytest.raises(Refusal, match=r"Task update 1: 'None' is not a task name"):
        engine.post(a, "no id", task_updates=[{"claim": True}])
    assert len(stored) == before
