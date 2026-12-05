"""Tests for the warning a post's reply gives about quoted hashes that name no commit.

Seats posted commit hashes before reading them back (docs/notes/meta-log.md,
row 33). The hub now names, in the poster's own reply, each backticked hash
that its repository does not hold. The invariants: only inline hex spans
outside fenced blocks are read, only commits count, a post is never refused,
and a hub that cannot ask git stays silent.
"""

import subprocess
from pathlib import Path

import pytest
from conftest import Agent, start_hub, stop_hub

from roundtable import messages
from roundtable.hash_check import commit_checker, quoted_hashes, unresolved_hashes
from roundtable.restart_vote import REPO_ENV


def scratch_repo(root: Path) -> tuple[Path, str]:
    """Creates a repository with one commit and returns it with that commit's full hash."""
    repo = root / "scratch-repo"
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    (repo / "f.txt").write_text("x\n")
    for args in (
        ["add", "f.txt"],
        ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c"],
    ):
        subprocess.run(["git", "-C", str(repo), *args], check=True)
    sha = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return repo, sha


def test_only_inline_hex_spans_outside_fences_are_read() -> None:
    text = (
        "Tip `abc1234`, again `abc1234`, and `deadbeef99`.\n"
        "Not code: abc1234f. A date `20261204`. Too short `abc12`. Upper `ABC1234`.\n"
        "```\n`fff0000` inside a fence\n```\n"
        "After the fence `0123abc`."
    )
    assert quoted_hashes(text) == ["abc1234", "deadbeef99", "0123abc"]


def test_only_commits_in_the_repository_resolve(tmp_path: Path) -> None:
    repo, sha = scratch_repo(tmp_path)
    blob = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD:f.txt"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    exists = commit_checker(repo)
    text = f"real `{sha[:7]}`, full `{sha}`, a file `{blob[:9]}`, made up `badc0de`"
    assert unresolved_hashes(text, exists) == [blob[:9], "badc0de"]


def test_a_commit_that_no_ref_reaches_is_reported(tmp_path: Path) -> None:
    # A rebased-away tip is a commit object git will happily resolve, and no seat
    # can fetch it by hash, so quoting it is exactly the mistake to warn about.
    repo, sha = scratch_repo(tmp_path)
    tree = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD^{tree}"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    orphan = subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@t",
            "commit-tree",
            tree,
            "-m",
            "left behind by a rebase",
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    # Full hashes are quoted rather than seven characters: the scan ignores a span
    # of hex with no letter in it, and a short slice can be all digits by chance.
    assert unresolved_hashes(f"tip `{orphan}`, real `{sha}`", commit_checker(repo)) == [orphan]


def test_the_reply_names_unresolved_hashes_and_is_unchanged_without_them() -> None:
    plain = messages.next_after_post(7)
    assert messages.next_after_post(7, []) == plain
    warned = messages.next_after_post(7, ["badc0de"])
    assert warned.startswith(plain)
    assert "`badc0de`" in warned


@pytest.mark.anyio
async def test_a_post_quoting_a_missing_hash_is_accepted_with_a_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Through a real hub: the post goes in, and only the made-up hash is named.
    repo, sha = scratch_repo(tmp_path)
    monkeypatch.setenv(REPO_ENV, str(repo))
    hub = start_hub(tmp_path, "--wait-hold-s", "2")
    try:
        async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
            await a.join()
            await b.join()
            assert hub.human("/start hashes")["ok"]
            await a.wait_until("your_turn")
            ok, reply = await a.call(
                "post", key=a.key, text=f"landed at `{sha[:7]}`, merge `badc0de`"
            )
            assert ok, reply
            assert "Posted as entry" in reply
            assert "`badc0de`" in reply
            assert sha[:7] not in reply
    finally:
        stop_hub(hub)
