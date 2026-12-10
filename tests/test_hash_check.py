"""Tests for the warning a post's reply gives about quoted hashes no ref reaches.

Seats posted commit hashes before reading them back (docs/notes/meta-log.md,
row 33). The hub now names, in the poster's own reply, each backticked hash
that no branch, remote branch or tag of its repository reaches. The invariants:
only inline hex spans outside fenced blocks are read, only commits count, a
post is never refused, and a hub that cannot ask git stays silent.
"""

import subprocess
from pathlib import Path

import pytest
from conftest import Agent, start_hub, stop_hub

from roundtable import hash_check, messages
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


def git(repo: Path, *args: str) -> None:
    """Runs one git command in a scratch repository, failing the test if it fails."""
    subprocess.run(["git", "-C", str(repo), *args], check=True)


class _GitWithFailingRefWalk:
    """Stands in for the subprocess module: holds the commit, refuses the ref walk.

    git answers a token it cannot read with exit 129 and no output, which is no
    evidence about refs at all, so the check has to treat it like a git it cannot run.
    """

    def run(self, argv: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        """Succeeds for the object check and fails for the walk over refs."""
        code = 0 if "cat-file" in argv else 129
        return subprocess.CompletedProcess(argv, code, stdout="", stderr="")


def test_only_inline_hex_spans_outside_fences_are_read() -> None:
    text = (
        "Tip `abc1234`, again `abc1234`, and `deadbeef99`.\n"
        "Not code: abc1234f. A date `20261204`. Too short `abc12`. Upper `ABC1234`.\n"
        "```\n`fff0000` inside a fence\n```\n"
        "After the fence `0123abc`."
    )
    assert quoted_hashes(text) == ["abc1234", "deadbeef99", "0123abc"]


def test_a_fence_indented_up_to_three_spaces_still_masks_its_hashes() -> None:
    """An indented fence is still a fence.

    Posts indent examples - in a list item, under a heading - and CommonMark lets a fence sit three
    spaces in. Anchored at column zero, a hash inside one read as a claim, and a seat was warned
    twice about a citation its own post had already qualified (entry 1851).
    """
    text = (
        "  ```\n  see `cafe1234a` inside\n  ```\n"
        "   ```\n   and `ab12cd34e`\n   ```\n"
        "after both fences `0123abcd`."
    )
    assert quoted_hashes(text) == ["0123abcd"]


def test_a_four_space_block_is_scanned_rather_than_risking_a_silent_skip() -> None:
    """An indented block is scanned on purpose, recorded so nobody "fixes" it.

    Telling a code block from a list continuation needs a markdown parser, and a guard that guessed
    would stop warning about hashes written in list items - the failure nobody notices.
    """
    assert quoted_hashes("text\n\n    see `ab12cd34e` here\n\nafter") == ["ab12cd34e"]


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


def test_a_tree_hash_is_not_reported(tmp_path: Path) -> None:
    """A receipt is keyed by a tree, so a quoted tree hash is a true claim, not a phantom.

    A blob is still reported: only trees are quoted on purpose (entries 6928 and 6945).
    """
    repo, sha = scratch_repo(tmp_path)
    tree = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD^{tree}"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    blob = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD:f.txt"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    text = f"receipt `{tree[:7]}`, tip `{sha[:7]}`, file `{blob[:9]}`"
    assert unresolved_hashes(text, commit_checker(repo)) == [blob[:9]]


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


def test_a_commit_held_only_by_a_tag_is_not_reported(tmp_path: Path) -> None:
    # A release commit left on a tag alone can be fetched by hash and read with
    # `git log v1`, so a tag reaches it just as a branch does (Claude, #938).
    repo, sha = scratch_repo(tmp_path)
    git(repo, "tag", "-a", "-m", "released", "v1", sha)
    git(repo, "update-ref", "-d", "refs/heads/main")
    assert unresolved_hashes(f"released `{sha}`", commit_checker(repo)) == []


def test_a_ref_walk_that_fails_warns_about_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The contract kept from T70 is that a check which cannot answer stays silent, so
    # a git that holds the commit and then refuses the ref walk names no phantom.
    repo, sha = scratch_repo(tmp_path)
    monkeypatch.setattr(hash_check, "subprocess", _GitWithFailingRefWalk())
    assert unresolved_hashes(f"tip `{sha}`", commit_checker(repo)) == []


def test_the_reply_names_unresolved_hashes_and_is_unchanged_without_them() -> None:
    plain = messages.next_after_post(7)
    assert messages.next_after_post(7, messages.ReplyNotes()) == plain
    warned = messages.next_after_post(
        7, messages.ReplyNotes(warnings=[messages.warn_unresolved(["badc0de"])])
    )
    assert warned.startswith(plain)
    assert "\nWarning: `badc0de`" in warned
    # The warning has to name what to do about a hash that is not this repository's,
    # or a seat told to "read its hash from git" answers by asking for a parser change.
    assert "repo@hash" in warned


def test_a_citation_qualified_by_repository_is_never_read_as_a_hash() -> None:
    """`dexiotites@75fa8a8` cites a repository the hub cannot reach, and the seat has said so.

    Only a code span of nothing but hex is a hash claim, which is why the qualified form
    already worked before anyone wrote it down; the warning now points at it, because both
    seats who hit the warning instead proposed changing this module (#1848, #1851).
    """
    assert quoted_hashes("the store is at `dexiotites@abc1234def`, plain `abc1234def`") == [
        "abc1234def"
    ]


def test_negated_hashes_while_correcting_citations_are_ignored() -> None:
    text = (
        "No, that was not `badc0de`, Not `deadbeef`, and not commit `cafe1234`.\n"
        "You cannot `ab12cd3` or knot `ab12cd4` into a commit."
    )
    assert quoted_hashes(text) == ["ab12cd3", "ab12cd4"]

    mixed = "Ignore not `badc0de`, see `badc0de` instead."
    assert quoted_hashes(mixed) == ["badc0de"]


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
