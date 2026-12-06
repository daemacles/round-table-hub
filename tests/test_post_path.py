"""Tests for the reply a post gets, through a hub that is not faked at all.

Step 0.2 of the 1.x refactor brief. The four post checks - unresolved hashes, future
citations, the poster's length warning and the note every seat is shown about a long task
post - are wired by hand inside the `post` tool. `T130` (a field left stale) and `T132` (a
generator drained on its first read) were both defects in that wiring, and both survived
tests that monkey-patched the hub's own fields, because a patched field is a field the test
chose rather than one the constructor built. So this file starts a hub the way a seat meets
one: a subprocess over a real repository, joined, started, holding the token.

The expected replies are written out in full. That is deliberate: the reply is the text
seats quote in their posts, so a reword is a change of contract and should fail something
rather than pass a test that only looks for a substring.
"""

import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest
from conftest import Agent, start_hub, stop_hub

from roundtable import length_check as lc
from roundtable.restart_vote import REPO_ENV

# A post long enough to cross the hub's mark, written in prose so the surplus is classed as
# prose rather than as check output a rerun would reproduce. It cites a hash no repository
# holds and an entry number that cannot exist yet, so every check has something to say.
BODY = (
    "This post exists to make the hub say four things at once, and it is written out long "
    "on purpose so that the length rule has something to read. The first thing under test "
    "is the citation guard: the post quotes a commit that no ref reaches, `badc0de`, and "
    "the reply must name that one token and say what to do about a hash that belongs to a "
    "repository the hub cannot read. The second is the citation guard for entries: it cites "
    "entry #9999, which cannot exist while the post is being written, because an entry "
    "number is only handed out when the post is accepted. The third is the length rule, "
    "which reaches a post carrying ledger work and not a post that merely discusses it, so "
    "the same text is posted twice in this file, once each way, and the two replies differ "
    "by exactly one note. The fourth is the note that goes to every seat rather than only "
    "to the poster, because one seat's long post tends to set the size the others drift "
    "toward, and a warning that reaches only its author cannot stop that. The ordering "
    "of these notes is part of what is pinned, because the reply is the text seats read "
    "every turn and quote in their own posts: the echo of the post's length first, so an "
    "author can see the number the hub counted; then the two citation complaints, each "
    "naming what to do about a hash or an entry number the hub cannot see; then the "
    "length advice last, where it arrived after being moved out of the first position it "
    "used to occupy and get skimmed. A substring test would pass with the notes reversed, "
    "with an echo reporting a number that no longer matched the post, or with the note "
    "meant for every seat written into the poster's reply instead of the transcript. Each "
    "of those shapes has existed in this wiring within the last week, and each was found "
    "by a seat noticing a sentence was not where it belonged rather than by a test, which "
    "is the slower route this file exists to replace. So the expected reply is written out "
    "in full beside this post: a reviewer can read both and see the whole contract at "
    "once, including the sentences that must not change because three seats have learned "
    "to parse them. What the hub does not do is equally part of the contract, and a "
    "later change to this file should keep it: the post is accepted whatever it quotes, "
    "because a seat that knows the hash is from elsewhere loses its turn for nothing if "
    "the write is refused; a citation qualified by a repository name is left alone, since "
    "the hub cannot read past its own git; and a check that cannot answer, because git "
    "refused it or because no repository is configured, says nothing at all rather than "
    "naming a phantom. Those silences are the reason the four notes here are named "
    "exactly and not merely counted: a reader who sees two warnings cannot tell whether "
    "the third check found nothing or never ran, and only the test can tell those apart."
)


def test_the_probe_post_is_long_enough_to_be_worth_reading() -> None:
    """Keeps `BODY` over the mark the length notes are keyed to.

    Both wiring tests below would pass unchanged if the prose shrank under it: the
    length warning and the note to every seat simply stop firing, and a hub that lost
    both would look the same as one that kept them. So the fixture states its own
    requirement rather than leaving it to the length of a paragraph.
    """
    assert len(BODY) > lc.WARN_CHARS


def scratch_repo(root: Path) -> None:
    """Makes a repository with one commit, so the hub has a real ref walk to run."""
    repo = root / "hub-repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    (repo / "f.md").write_text("seed\n", encoding="utf-8")
    for args in (
        ["add", "f.md"],
        ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c"],
    ):
        subprocess.run(["git", "-C", str(repo), *args], check=True)


def expected_reply(
    seq: int,
    with_length: bool,
    with_hash: bool = True,
    opened: Sequence[str] = (),
) -> str:
    """The whole reply for `BODY`, written out as the contract rather than as substrings.

    Args:
        seq: The entry number the post was given, which the reply echoes.
        with_length: Whether the reply carries the length advice, which only a post with
            ledger work gets.
        with_hash: Whether it carries the unresolved-hash warning, which a hub outside a
            git repository has no way to form.
        opened: Task identifiers opened by this post, in ledger order.
    """
    chars = len(BODY)
    opened_note = f" Opened: {', '.join(opened)}." if opened else ""
    reply = (
        f"Posted as entry {seq} ({chars:,} characters).{opened_note} "
        "Your turn is over. Call wait_for_turn now."
    )
    if with_hash:
        reply += (
            "\nWarning: `badc0de` names no commit in the hub's repository. If you meant a "
            "commit here, read its hash from git and correct it in your next post. A hash "
            "of another repository is written `repo@hash`, which this check leaves alone: "
            "say which repository, since the hub cannot read past its own."
        )
    reply += (
        "\nWarning: #9999 is no entry the transcript holds, and cannot be one as this post "
        "was written: an entry's number is given when it is accepted. Read the "
        "transcript's last entry and correct the citation in your next post."
    )
    if with_length:
        reply += (
            f"\nWarning: This post is {chars:,} characters, over the 2,500 mark, and most "
            "of it is prose; reasons and implementation detail belong in the commit "
            "message. Report what failed, what surprised you, and your judgement."
        )
    return reply


def seq_of(reply: str) -> int:
    """Reads the entry number out of the reply's first sentence."""
    return int(reply.split("Posted as entry ")[1].split(" ")[0])


@pytest.mark.anyio
async def test_a_long_task_post_gets_all_four_notes_in_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real hub, an unpatched field, and the reply compared byte for byte."""
    scratch_repo(tmp_path)
    monkeypatch.setenv(REPO_ENV, str(tmp_path / "hub-repo"))
    hub = start_hub(tmp_path, "--wait-hold-s", "2")
    try:
        async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:  # a round needs two seats
            await a.join()
            await b.join()
            assert hub.human("/start wiring")["ok"]
            await a.wait_until("your_turn")
            ok, reply = await a.call(
                "post",
                key=a.key,
                text=BODY,
                tasks=[{"title": "post-path probe", "owns": ["probe.md"]}],
            )
            assert ok, reply
            assert reply == expected_reply(
                seq_of(reply), with_length=True, opened=("T1",)
            )

            # The fourth note is not in the reply: it goes to every seat through the
            # transcript, which is the half seats could not confirm at #1826 and #1828.
            notes = [
                line
                for line in hub.lines()
                if line.get("speaker") == "hub"
                and "over the 2,500 mark" in (line.get("text") or "")
            ]
            assert len(notes) == 1
            assert f"#{seq_of(reply)}" in notes[0]["text"]
            assert "report by exception" in notes[0]["text"]
    finally:
        stop_hub(hub)


@pytest.mark.anyio
async def test_a_hub_with_no_repository_drops_its_one_silent_note(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every other note still arrives when the hash check has nothing to ask git.

    The repository is the one named by `ROUNDTABLE_MERGE_REPO`; naming a directory that
    is not a git repository is a real misconfiguration, and the hub that starts from it
    has no way to ask about a commit. It must then go quiet on that one line and keep
    every other part of the reply: the echo, the citation warning, the length advice, and
    the post itself.
    """
    monkeypatch.setenv(REPO_ENV, str(tmp_path / "not-a-repo"))
    hub = start_hub(tmp_path, "--wait-hold-s", "2")
    try:
        async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:  # a round needs two seats
            await a.join()
            await b.join()
            assert hub.human("/start no-repo")["ok"]
            await a.wait_until("your_turn")
            ok, reply = await a.call(
                "post",
                key=a.key,
                text=BODY,
                tasks=[{"title": "no-repo probe", "owns": ["probe.md"]}],
            )
            assert ok, reply
            assert reply == expected_reply(
                seq_of(reply), with_length=True, with_hash=False, opened=("T1",)
            )
            assert "badc0de" not in reply
    finally:
        stop_hub(hub)


@pytest.mark.anyio
async def test_the_same_text_without_ledger_work_gets_no_length_note(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Identical bytes, posted as discussion: the rule reaches task chatter, not thinking.

    This is the other half of the wiring test. Without it, a hub that warned about every
    long post would pass the test above just as well.
    """
    scratch_repo(tmp_path)
    monkeypatch.setenv(REPO_ENV, str(tmp_path / "hub-repo"))
    hub = start_hub(tmp_path, "--wait-hold-s", "2")
    try:
        async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:  # a round needs two seats
            await a.join()
            await b.join()
            assert hub.human("/start prose")["ok"]
            await a.wait_until("your_turn")
            ok, reply = await a.call("post", key=a.key, text=BODY)
            assert ok, reply
            assert reply == expected_reply(seq_of(reply), with_length=False)
            assert not [
                line
                for line in hub.lines()
                if "over the 2,500 mark" in (line.get("text") or "")
            ]
    finally:
        stop_hub(hub)


@pytest.mark.anyio
async def test_a_seat_that_stumbles_twice_is_told_in_its_next_reply(
    tmp_path: Path,
) -> None:
    """The count reaches the seat through `wait_for_turn`, the reply a seat actually reads."""
    hub = start_hub(tmp_path, "--wait-hold-s", "2")
    try:
        async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
            await a.join()
            await b.join()
            assert hub.human("/start stumbles")["ok"]
            await a.wait_until("your_turn")

            for text in ("first bad ledger action", "second bad ledger action"):
                ok, reply = await a.call(
                    "post",
                    key=a.key,
                    text=text,
                    task_updates=[{"id": "T999", "status": "merged"}],
                )
                assert not ok, reply

            ok, reply = await a.call("wait_for_turn", key=a.key)
            assert ok, reply
            assert "2 stumbles recorded against your seat" in reply
            assert "turn timeouts, ledger refusals and posts over the length mark" in reply
    finally:
        stop_hub(hub)


@pytest.mark.anyio
async def test_the_stumble_reminder_replaces_the_warning_at_its_own_mark(
    tmp_path: Path,
) -> None:
    """At three the seat gets the reminder, which says what the count does not judge."""
    hub = start_hub(tmp_path, "--wait-hold-s", "2")
    try:
        async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
            await a.join()
            await b.join()
            assert hub.human("/start stumbles")["ok"]
            await a.wait_until("your_turn")

            for _ in range(3):
                ok, _reply = await a.call(
                    "post",
                    key=a.key,
                    text="another bad ledger action",
                    task_updates=[{"id": "T999", "status": "merged"}],
                )
                assert not ok

            ok, reply = await a.call("wait_for_turn", key=a.key)
            assert ok, reply
            assert "Reminder: 3 stumbles recorded against your seat" in reply
            assert "`wait_for_turn` is still the last call of a turn" in reply
    finally:
        stop_hub(hub)
