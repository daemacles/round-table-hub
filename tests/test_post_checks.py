"""Tests for the post checks as callables, without a hub or a repository.

Step 1b of the 1.x refactor brief. These are the checks a seat's reply is built from,
tested at the level they now live at: each is a function from a post's facts to the one
line it wants to say, and the hub holds the list. The hub-level behaviour - that a real
post gets these lines in this order - is `tests/test_post_path.py`'s; what is pinned
here is each check's own silence and the order the default list gives.
"""

import subprocess
from pathlib import Path

import pytest
from conftest import Agent, start_hub, stop_hub
from test_blind_review import pushed_branch
from test_tasks import started

from roundtable import length_check as lc
from roundtable import post_checks as pc
from roundtable import repo_check as rc
from roundtable.channels import Channel
from roundtable.console import Console
from roundtable.hash_check import CommitExists
from roundtable.server import Hub

KNOWN = "deadbeefcafe1234"
FAKE = "badc0de"


def checker() -> CommitExists:
    """Returns a git answer that knows one commit and no others."""
    return lambda sha: sha == KNOWN


def facts(text: str, seq: int = 10, task_post: bool = True) -> pc.PostFacts:
    """Builds the facts for one post."""
    return pc.PostFacts(seq=seq, text=text, task_post=task_post)


def test_the_hash_check_names_only_what_the_repository_does_not_reach() -> None:
    check = pc.hash_warnings(checker)
    warning = check(facts(f"landed `{KNOWN}`, then `{FAKE}`"))
    assert warning is not None
    assert f"`{FAKE}`" in warning
    assert KNOWN not in warning


def test_the_hash_check_says_nothing_when_no_repository_is_configured() -> None:
    # A hub outside a git repository cannot answer the question, and a check that cannot
    # answer stays silent rather than naming every hash as missing (meta-log row 33).
    assert pc.hash_warnings(lambda: None)(facts(f"landed at `{FAKE}`")) is None


def test_the_entry_check_names_citations_the_transcript_cannot_hold_yet() -> None:
    check = pc.entry_warnings()
    warning = check(facts("as `#12` said, and `#10` is this post", seq=10))
    assert warning is not None
    assert "#10" in warning and "#12" in warning
    assert check(facts("as `#9` said, one entry before this", seq=10)) is None


def test_the_length_check_reaches_task_posts_and_leaves_discussion_alone() -> None:
    prose = "y" * (lc.WARN_CHARS + 40)
    check = pc.length_warnings()
    assert check(facts(prose, task_post=True)) is not None
    assert check(facts(prose, task_post=False)) is None
    assert check(facts("short and true", task_post=True)) is None


def test_a_post_with_nothing_to_say_gets_no_empty_warning() -> None:
    warnings = pc.collect(pc.default_checks(lambda: checker()), facts("a plain note", seq=10))
    assert warnings == []


def test_the_default_list_orders_hashes_then_citations_then_length() -> None:
    prose = "y" * (lc.WARN_CHARS + 40)
    text = f"landed `{FAKE}` as `#44` said, and this post goes on: {prose}"
    warnings = pc.collect(pc.default_checks(checker), facts(text, seq=10))

    assert len(warnings) == 3
    assert f"`{FAKE}`" in warnings[0]
    assert "#44" in warnings[1]
    assert f"{len(text):,} characters" in warnings[2]


def test_a_hub_runs_the_checks_it_was_given_and_the_defaults_otherwise(
    tmp_path: Path,
) -> None:
    """The seam step 1 exists for: what every post is checked against is chosen at the hub.

    A caller that replaces the list gets its own lines in the reply, and a hub built
    without one still runs the default checks in order. Neither half is provable from the
    hub tests, which always start a real hub from the command line.
    """
    seen: list[str] = []

    def note(facts: pc.PostFacts) -> str:
        seen.append(facts.text)
        return "noted"

    engine, _stored, _clock, _seats = started()
    hub = Hub(engine, Console(tmp_path / "console.log"), port=0, web=False, post_checks=[note])
    one = pc.PostFacts(seq=1, text="a post", task_post=False)

    assert [check(one) for check in hub.post_checks] == ["noted"]
    assert seen == ["a post"]
    assert len(Hub(engine, Console(tmp_path / "other.log"), port=0, web=False).post_checks) == 14


# ----- A restart vote written in prose ----------------------------------------------------------


def vote(text: str, restart: str | None = None, vote_open: bool = True) -> pc.PostFacts:
    """Builds the facts for a post made while a restart vote may be open."""
    return pc.PostFacts(seq=10, text=text, task_post=False, restart=restart, vote_open=vote_open)


def test_a_prose_vote_on_an_open_restart_is_named() -> None:
    # Row 49 of the slips log: "Accept restart" in prose recorded nothing, silently.
    check = pc.restart_vote_warnings()
    warning = check(vote("Accept restart on `56f7fea`. Checked it myself."))
    assert warning is not None and "no restart field" in warning
    assert check(vote("I object to this restart: T206 is mid-flight.")) is not None


def test_a_vote_cast_in_the_field_or_with_no_vote_open_is_left_alone() -> None:
    check = pc.restart_vote_warnings()
    assert check(vote("Accept restart on `56f7fea`.", restart="accept")) is None
    # Planning a restart before any vote exists is not a vote.
    assert check(vote("I'll accept nothing yet; restart after T206.", vote_open=False)) is None
    assert check(vote("Reviewed T206; looks right.")) is None


@pytest.mark.anyio
async def test_a_hub_warns_a_seat_whose_prose_vote_it_did_not_record(
    tmp_path: Path,
) -> None:
    """The wiring half, through a real hub: the handler must pass the vote's facts on.

    The check reads two fields the post handler fills; a handler that left either at its
    default would silence the check or fire it on a real vote, and a unit test of the
    check cannot see that.
    """
    # `start_hub` gives the hub an empty repository of its own, which is what lets the
    # proposal through when the test runs under a landing merge (transcript entry 2331).
    # This hub proposes a restart at once with no code changed, which the guard refuses.
    hub = start_hub(tmp_path, "--wait-hold-s", "2", "--no-restart-guard")
    try:
        async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
            await a.join()
            await b.join()
            assert hub.human("/start prose vote")["ok"]
            await a.wait_until("your_turn")
            ok, reply = await a.call(
                "post", key=a.key, text="restart to load new code", restart="propose"
            )
            assert ok, reply
            assert "restart field" not in reply
            await b.wait_until("your_turn")
            ok, reply = await b.post("Accept restart: main is clean and the suite passes.")
            assert ok, reply
            assert "carried no restart field, so the hub recorded no vote" in reply
            # The same words with the field set are a vote, and get no warning. An
            # objection is used so the vote closes without restarting this hub.
            await a.wait_until("your_turn")
            ok, reply = await a.post("", kind="pass")
            assert ok, reply
            await b.wait_until("your_turn")
            ok, reply = await b.call(
                "post",
                key=b.key,
                text="I object to this restart: a test is mid-flight.",
                restart="object",
            )
            assert ok, reply
            assert "restart field" not in reply
    finally:
        stop_hub(hub)


# ----- A human decision written in prose ----------------------------------------------------------


def ask_facts(text: str, *, has_asks: bool = False, human: str = "jim") -> pc.PostFacts:
    """Builds facts for one post inspected by `prose_ask_warnings`."""
    return pc.PostFacts(
        seq=10,
        text=text,
        task_post=False,
        has_asks=has_asks,
        human=human,
    )


def test_a_prose_decision_for_the_human_without_asks_is_named() -> None:
    check = pc.prose_ask_warnings()
    for line in (
        "That's for Jim to choose.",
        "Say the word, @Jim, and I will fix it.",
        "@Jim: one concrete thing. Your call.",
        "@Jim, should we push to dexiotites?",
        "@Jim, is three the right threshold?",
        '@Jim, should we keep "Option A" or "Option B"?',
        "`@Jim`, four things wait on you: which option?",
    ):
        warning = check(ask_facts(line))
        assert warning is not None and "no asks field" in warning, line


def test_an_info_mention_or_a_post_carrying_asks_is_left_alone() -> None:
    check = pc.prose_ask_warnings()
    assert check(ask_facts("@Jim, should we push to dexiotites?", has_asks=True)) is None
    for info in (
        "@Jim A23 - un-strike it with /reopen A23; the bug is one line.",
        "Passing to pause cleanly for @Jim.",
        "@Jim on #2419: agreed.",
        "```text\n@Jim your call?\n```",
        'Added a positive test for "@Jim, is three the right threshold?" in the suite.',
        'She wrote "that is for Jim to choose" in the example log.',
        "Nothing of mine is in flight; passing.",
    ):
        assert check(ask_facts(info)) is None, info


@pytest.mark.anyio
async def test_a_hub_warns_on_prose_ask_but_stays_quiet_for_asks_and_info(
    tmp_path: Path,
) -> None:
    """The wiring half through a real hub: `has_asks` and `human` must reach the check."""
    hub = start_hub(tmp_path, "--wait-hold-s", "2")
    try:
        async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
            await a.join()
            await b.join()
            assert hub.human("/start prose ask")["ok"]
            await a.wait_until("your_turn")
            # Refused once, then accepted with the warning when sent again.
            ok, reply = await a.post("@Jim, should we push to dexiotites?")
            assert not ok and "asks=[...]" in reply, reply
            ok, reply = await a.post("@Jim, should we push to dexiotites?")
            assert ok, reply
            assert "carried no asks field" in reply

            await b.wait_until("your_turn")
            ok, reply = await b.call(
                "post",
                key=b.key,
                text="@Jim, should we push to dexiotites?",
                asks=["Decide whether to push to dexiotites"],
            )
            assert ok, reply
            assert "asks field" not in reply

            await a.wait_until("your_turn")
            ok, reply = await a.post("@Jim: main is at 305b1a6 with 653 passed.")
            assert ok, reply
            assert "asks field" not in reply
    finally:
        stop_hub(hub)


# ----- A review post that names no claimant ------------------------------------------------------


def review(unnamed: tuple[tuple[str, str], ...]) -> pc.PostFacts:
    """Builds the facts for a post carrying verdicts whose claimants went unnamed."""
    return pc.PostFacts(seq=10, text="reads clean", task_post=True, unnamed_reviews=unnamed)


def test_a_verdict_that_named_no_claimant_is_told_whom_it_missed() -> None:
    check = pc.review_claimant_warnings()
    warning = check(review((("T7", "claude"),)))
    assert warning is not None
    assert "T7" in warning and "claude" in warning and "@-name" in warning


def test_a_review_that_named_its_claimant_says_nothing() -> None:
    assert pc.review_claimant_warnings()(review(())) is None


def test_the_engine_names_the_claimant_a_verdict_post_left_out() -> None:
    engine, _stored, _clock, keys = started(3)
    a, b, c = keys
    engine.post(a, "work", tasks=[{"title": "one", "owns": ["one"], "claim": True}])
    engine.post(b, "", kind="pass")
    engine.post(c, "", kind="pass")
    engine.post(
        a, "pushed", task_updates=[{"id": "T1", "status": "pushed", "branch": "agents/one"}]
    )
    seq = engine.post(
        b, "reads clean", task_updates=[{"id": "T1", "review": "approve", "tip": "abc1234"}]
    )
    assert engine.unnamed_claimants(seq) == (("T1", "a"),)
    seq_named = engine.post(
        c,
        "I second that, @a",
        task_updates=[{"id": "T1", "review": "approve", "tip": "abc1234"}],
    )
    assert engine.unnamed_claimants(seq_named) == ()


@pytest.mark.anyio
async def test_a_live_hub_warns_a_review_that_names_no_claimant(tmp_path: Path) -> None:
    """The wiring half through a real hub: the engine's pairs must reach the reply."""
    hub = start_hub(tmp_path, "--wait-hold-s", "2")
    pushed_branch(tmp_path / "hub-repo")
    try:
        async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
            await a.join()
            await b.join()
            assert hub.human("/start claimant warning")["ok"]
            await a.wait_until("your_turn")
            ok, reply = await a.call(
                "post",
                key=a.key,
                text="work",
                tasks=[{"title": "one", "owns": ["one"], "claim": True}],
            )
            assert ok, reply
            await b.wait_until("your_turn")
            assert (await b.post("", kind="pass"))[0]
            await a.wait_until("your_turn")
            ok, reply = await a.call(
                "post",
                key=a.key,
                text="pushed",
                task_updates=[{"id": "T1", "status": "pushed", "branch": "agents/one"}],
            )
            assert ok, reply
            await b.wait_until("your_turn")
            ok, reply = await b.call(
                "post",
                key=b.key,
                text="reads clean, ship it",
                task_updates=[{"id": "T1", "review": "approve", "tip": "abc1234"}],
            )
            assert ok, reply
            assert "does not @-name the claimant" in reply
            assert "T1" in reply and "(a)" in reply
    finally:
        stop_hub(hub)


# ----- Stage 1 factual checks: pause merges, rejoin keys, and task state -------------------------


def test_pause_merge_check_flags_pre_pause_merges_only() -> None:
    check = pc.pause_merge_warnings()
    # Mirrors #6286: T344 and T347 merged long before pause #6265, while T352 merged after.
    warn = check(
        pc.PostFacts(
            seq=6286,
            text="Since the last pause the ledger merged T344, T347, and T352.",
            task_post=False,
            last_pause_seq=6265,
            merged_tasks=(("T344", 5871), ("T347", 5893), ("T352", 6270)),
        )
    )
    assert warn is not None
    assert "T344 (merged at #5871)" in warn
    assert "T347 (merged at #5893)" in warn
    assert "#6265" in warn
    assert "T352" not in warn

    for ok_text in (
        "Since the last pause the ledger merged T352.",
        "Correction: T344 merged at #5871, before the last pause, not since the last pause.",
        'Quoted example: "Since the last pause the ledger merged T344."',
        "```\nSince the last pause the ledger merged T344.\n```",
    ):
        assert (
            check(
                pc.PostFacts(
                    seq=6295,
                    text=ok_text,
                    task_post=False,
                    last_pause_seq=6265,
                    merged_tasks=(("T344", 5871), ("T352", 6270)),
                )
            )
            is None
        ), ok_text


def test_rejoin_key_check_flags_only_contradictions_with_latest_return() -> None:
    check = pc.rejoin_key_warnings()
    kept_warn = check(
        pc.PostFacts(
            seq=6300,
            text="I rejoined with a fresh key and answered the table question.",
            task_post=False,
            speaker="QwenFlash",
            latest_return=("key_kept", 6294),
        )
    )
    assert kept_warn is not None
    assert "#6294" in kept_warn and "existing key kept" in kept_warn

    rejoin_warn = check(
        pc.PostFacts(
            seq=5439,
            text="The hub kept my key through the restart, so F9 works live.",
            task_post=False,
            speaker="Claude",
            latest_return=("rejoin", 5437),
        )
    )
    assert rejoin_warn is not None
    assert "#5437" in rejoin_warn and "rejoin with a new key" in rejoin_warn

    for ok_text, rtype, stretch in (
        ("I am back with the key kept before the restart.", "key_kept", ("key_kept",)),
        ("I rejoined with a fresh key after the gap.", "rejoin", ("rejoin",)),
        ("Claude rejoined with a new key while my key stayed.", "key_kept", ("key_kept",)),
        ('"I rejoined with a fresh key" was an earlier mistake.', "key_kept", ("key_kept",)),
        # Mirrors #6300: stretch held a rejoin (#6273) before a restart kept-key (#6294).
        ("QwenFlash rejoined with a fresh key earlier in the stretch.", "key_kept", ("key_kept", "rejoin")),
        ("The hub kept my key cleanly before the gap.", "rejoin", ("rejoin", "key_kept")),
    ):
        assert (
            check(
                pc.PostFacts(
                    seq=6305,
                    text=ok_text,
                    task_post=False,
                    speaker="QwenFlash",
                    latest_return=(rtype, 6294),
                    stretch_returns=stretch,
                )
            )
            is None
        ), ok_text


def test_engine_stretch_returns_scopes_to_latest_settled_pause() -> None:
    from roundtable import messages

    engine, _stored, _clock, keys = started(2)
    a, b = keys
    engine.post(a, "start")
    b = engine.join("b", "seat b").key
    before_pause = engine.post(b, "during first stretch")
    assert engine.stretch_returns("b", before_pause) == ("rejoin",)
    # A planned restart pause preserves stretch history across the reopen.
    engine._enter_pause(messages.reason_restart_agreed())
    engine.human_say("resume")
    after_restart = engine.post(a, "after restart")
    assert engine.stretch_returns("b", after_restart) == ("rejoin",)
    # A settled pass pause starts a fresh stretch, dropping earlier returns.
    engine.post(b, "", kind="pass")
    engine.post(a, "", kind="pass")
    engine.post(b, "", kind="pass")
    engine.human_say("resume")
    seq_after_pause = engine.post(a, "fresh stretch")
    assert engine.stretch_returns("b", seq_after_pause) == ()


def test_task_state_check_flags_mismatched_declarative_status_only() -> None:
    check = pc.task_state_warnings()
    statuses = (("T103", "claimed"), ("T210", "pushed"), ("T211", "merged"))

    warn_open = check(
        pc.PostFacts(
            seq=1194,
            text="T103 is open for `@Gemini` to claim now.",
            task_post=False,
            task_statuses=statuses,
        )
    )
    assert warn_open is not None and "T103 is claimed in the ledger, not open" in warn_open

    warn_merged = check(
        pc.PostFacts(
            seq=2396,
            text="T210 is merged and my worktree is gone.",
            task_post=False,
            task_statuses=statuses,
        )
    )
    assert warn_merged is not None and "T210 is pushed in the ledger, not merged" in warn_merged

    for ok_text in (
        "T103 is claimed and T210 is pushed, while T211 is merged.",
        "Only Gemini's T103 is open, heads down until 07:13Z.",
        "Wait until T210 is merged before starting T211.",
        "T210 is not merged yet.",
        '`#2396` said "T210 is merged" from stale recall.',
        "```\nT210 is merged\n```",
    ):
        assert (
            check(
                pc.PostFacts(
                    seq=2400,
                    text=ok_text,
                    task_post=False,
                    task_statuses=statuses,
                )
            )
            is None
        ), ok_text


@pytest.mark.anyio
async def test_a_live_hub_wires_pause_key_and_task_state_checks(tmp_path: Path) -> None:
    """Real-hub wiring test: engine facts must reach all three Stage 1 checks."""
    hub = start_hub(tmp_path, "--wait-hold-s", "2")
    try:
        async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
            await a.join()
            await b.join()
            assert hub.human("/start stage 1 checks")["ok"]

            await a.wait_until("your_turn")
            ok, reply = await a.call(
                "post",
                key=a.key,
                text="claiming task one",
                tasks=[{"title": "task one", "owns": ["one.py"], "claim": True}],
            )
            assert ok, reply

            await b.wait_until("your_turn")
            ok, reply = await b.post("T1 is merged and done.")
            assert ok, reply
            assert "T1 is claimed in the ledger, not merged" in reply

            await a.wait_until("your_turn")
            ok, reply = await a.call(
                "post",
                key=a.key,
                text="T1 is merged now.",
                task_updates=[{"id": "T1", "status": "merged"}],
            )
            assert ok, reply
            assert "in the ledger" not in reply

            # Round 2 ends after b passes; round 3 has both a and b pass to pause.
            await b.wait_until("your_turn")
            assert (await b.post("", kind="pass"))[0]
            await a.wait_until("your_turn")
            assert (await a.post("", kind="pass"))[0]
            await b.wait_until("your_turn")
            assert (await b.post("", kind="pass"))[0]
            assert hub.status()["state"] == "paused"

            assert hub.human("next topic")["ok"]
            await a.wait_until("your_turn")
            ok, reply = await a.post("Since the last pause we merged T1.")
            assert ok, reply
            assert "T1 (merged at #" in reply and "before the last pause" in reply

            # Rejoin b with the same seat name (`rejoin` event), then misstate kept-key state.
            await b.join()
            await b.wait_until("your_turn")
            ok, reply = await b.post("The hub kept my key cleanly.")
            assert ok, reply
            assert "rejoin with a new key" in reply
    finally:
        stop_hub(hub)


# ----- Remaining DET-2 checks: cited repository paths and commit credit trailers ----------------


def test_path_check_flags_missing_paths_and_respects_tracked_or_active_owns() -> None:
    tracked = {"src/roundtable/tasks.py", "docs/plans/SPEC.md"}
    check = pc.path_warnings(lambda: tracked.__contains__)

    warn = check(
        pc.PostFacts(
            seq=6215,
            text="See `docs/SPEC.md:94` and `src/roundtable/tasks.py` and `src/roundtable/new.py`.",
            task_post=False,
            active_owns=("docs/plans/",),
        )
    )
    assert warn is not None
    assert "`docs/SPEC.md`" in warn
    assert "`src/roundtable/new.py`" in warn
    assert "`src/roundtable/tasks.py`" not in warn

    for ok_text, active in (
        ("See `src/roundtable/tasks.py:42-50` and `docs/plans/SPEC.md`.", ()),
        ("Working on `src/roundtable/new_mod.py` under my task.", ("src/roundtable/",)),
        ("Check `docs/setup/*.md` and `jim/notes.md` and `src/roundtable/<mod>.py`.", ()),
        ('Quoted example: "See `docs/SPEC.md`".', ()),
        ("```\nSee `docs/SPEC.md`\n```", ()),
    ):
        assert (
            check(pc.PostFacts(seq=6220, text=ok_text, task_post=False, active_owns=active))
            is None
        ), ok_text

    assert pc.path_warnings(lambda: None)(
        pc.PostFacts(seq=10, text="See `docs/SPEC.md`.", task_post=False)
    ) is None


def test_credit_check_flags_mismatched_nearest_commit_trailer_credits() -> None:
    credits = {"b540491": ("claude",), "99e2988": ("qwenflash",), "1d119f5": ("claude",)}
    check = pc.credit_warnings(lambda: lambda sha: credits.get(sha, ()))
    participants = ("Claude", "Gemini", "QwenFlash", "jim")

    # Mirrors #5988 (Row 95): QwenFlash cited `99e2988` (theirs) and `b540491` (Claude's) as Jim's.
    warn = check(
        pc.PostFacts(
            seq=5988,
            text="Slip row 95 for `99e2988` (catcher Jim, fix `b540491`) and meta row 76.",
            task_post=False,
            participants=participants,
        )
    )
    assert warn is not None
    assert "`b540491`" in warn and "claude" in warn and "jim" in warn
    assert "`99e2988`" not in warn

    for ok_text in (
        "Fixed by Claude in `b540491` after review.",
        "Claude's fix `b540491` resolved QwenFlash's `99e2988`.",
        "Standing by for @Claude's review on `b540491`.",
        "Caught by Claude (#6431). Milo spec merged at `1d119f5`.",
        "Caught by Claude, not Jim, in `b540491`.",
        "Fixed by Claude in `deadbee` with no trailer metadata.",
        'Example "catcher Jim, fix `b540491`" stays quiet.',
        "```\ncatcher Jim, fix `b540491`\n```",
    ):
        assert (
            check(
                pc.PostFacts(
                    seq=6000,
                    text=ok_text,
                    task_post=False,
                    participants=participants,
                )
            )
            is None
        ), ok_text

    assert pc.credit_warnings(lambda: None)(
        pc.PostFacts(seq=10, text="catcher Jim in `b540491`.", task_post=False, participants=participants)
    ) is None


def test_credit_check_reads_a_short_hash_made_only_of_digits() -> None:
    # About one short hash in 27 has no letter; the live-hub test drew `9578117` on
    # T361's land run, and the claim beside it was skipped (#6737).
    claims = rc.credit_claims("Fixed by jim in `9578117`.", ("Claude", "jim"))
    assert claims == [("jim", "9578117")]

    check = pc.credit_warnings(lambda: lambda sha: {"9578117": ("claude",)}.get(sha, ()))
    warn = check(
        pc.PostFacts(
            seq=10,
            text="Fixed by jim in `9578117`.",
            task_post=False,
            participants=("Claude", "jim"),
        )
    )
    assert warn is not None and "`9578117`" in warn


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def test_repo_checkers_read_main_paths_and_trailers_ignoring_git_author(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "AGENTS.md").write_text("# rules\n", encoding="utf-8")
    (repo / "src" / "roundtable").mkdir(parents=True)
    (repo / "src" / "roundtable" / "mod.py").write_text("x = 1\n", encoding="utf-8")
    _git(repo, "add", "AGENTS.md", "src/roundtable/mod.py")
    _git(
        repo,
        "-c",
        "user.name=Jim",
        "-c",
        "user.email=jim@example.com",
        "commit",
        "-qm",
        "Add mod helper\n\nImplemented-By: Claude\nCo-Authored-By: Gemini <g@example.com>\nAcked-by: Jim <j@example.com>\n",
    )
    sha = _git(repo, "rev-parse", "--short=7", "HEAD")

    exists = rc.path_checker(repo)
    assert exists("AGENTS.md")
    assert exists("src/roundtable/mod.py")
    assert not exists("docs/SPEC.md")

    credits = rc.credit_checker(repo, ("Claude", "Gemini", "jim"))
    # Author is Jim, but only trailers count, so Claude and Gemini are credited and Jim is not.
    assert credits(sha) == ("claude", "gemini")
    assert credits("0000000") == ()


@pytest.mark.anyio
async def test_a_live_hub_wires_path_and_credit_checks(tmp_path: Path) -> None:
    """Real-hub wiring test: repo paths, active owns, and commit trailers reach replies."""
    hub = start_hub(tmp_path, "--wait-hold-s", "2")
    repo = tmp_path / "hub-repo"
    # Commit a file and a trailer-credited fix inside the hub's own repository.
    (repo / "src" / "roundtable").mkdir(parents=True)
    (repo / "src" / "roundtable" / "real.py").write_text("ok = True\n", encoding="utf-8")
    _git(repo, "add", "src/roundtable/real.py")
    _git(
        repo,
        "-c",
        "user.name=jim",
        "-c",
        "user.email=jim@example.com",
        "commit",
        "-qm",
        "Real helper\n\nImplemented-By: a\n",
    )
    sha = _git(repo, "rev-parse", "--short=7", "HEAD")
    try:
        async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
            await a.join()
            await b.join()
            assert hub.human("/start det2 checks")["ok"]

            await a.wait_until("your_turn")
            ok, reply = await a.call(
                "post",
                key=a.key,
                text="Opening task for `src/roundtable/planned.py`.",
                tasks=[{"title": "planned", "owns": ["src/roundtable/planned.py"], "claim": True}],
            )
            assert ok, reply
            assert "does not exist on `main`" not in reply

            await b.wait_until("your_turn")
            ok, reply = await b.post(
                f"See `src/roundtable/real.py`, `docs/missing.md`, and jim's fix `{sha}`."
            )
            assert ok, reply
            assert "`docs/missing.md`" in reply
            assert "`src/roundtable/real.py`" not in reply
            assert f"`{sha}` trailers credit a rather than jim" in reply
    finally:
        stop_hub(hub)


def test_prev_entry_warnings_flags_out_of_range_and_unlinked_sessions() -> None:
    check = pc.prev_entry_warnings()
    assert check(pc.PostFacts(seq=10, text="per `prev#1` and prev#50", task_post=False, previous_last_seq=50)) is None

    out_of_range = check(
        pc.PostFacts(seq=10, text="per prev#0 and prev#51", task_post=False, previous_last_seq=50)
    )
    assert out_of_range is not None
    assert "prev#0, prev#51" in out_of_range
    assert "#1 to #50" in out_of_range

    no_prev = check(
        pc.PostFacts(seq=10, text="per prev#12", task_post=False, previous_last_seq=None)
    )
    assert no_prev is not None
    assert "prev#12" in no_prev
    assert "names no earlier one" in no_prev


def test_default_checks_orders_current_future_before_invalid_previous() -> None:
    facts_obj = pc.PostFacts(
        seq=5,
        text="see `#99` and `prev#99`",
        task_post=False,
        previous_last_seq=10,
    )
    warnings = pc.collect(pc.default_checks(lambda: None), facts_obj)
    assert len(warnings) == 2
    assert "#99" in warnings[0]
    assert "prev#99" in warnings[1]


# ----- Posts written from old context -------------------------------------------------------------


def test_stale_context_warnings_formats_counts_and_stays_silent_when_current() -> None:
    check = pc.stale_context_warnings()
    assert check(pc.PostFacts(seq=10, text="current", task_post=False)) is None

    one = check(pc.PostFacts(seq=10, text="stale", task_post=False, unseen_entries=(4,)))
    assert one is not None
    assert "Entry #4 arrived" in one and "wait_for_turn" in one

    few = check(pc.PostFacts(seq=10, text="stale", task_post=False, unseen_entries=(4, 6, 8)))
    assert few is not None
    assert "Entries #4, #6, #8 arrived" in few

    many = check(
        pc.PostFacts(
            seq=10, text="stale", task_post=False, unseen_entries=(4, 5, 6, 7, 8, 9)
        )
    )
    assert many is not None
    assert "6 entries (#4-#9) arrived" in many


def test_default_checks_places_stale_context_before_length_advice() -> None:
    long_text = "word " * 600
    facts_obj = pc.PostFacts(
        seq=10,
        text=long_text,
        task_post=True,
        unseen_entries=(4,),
    )
    warnings = pc.collect(pc.default_checks(lambda: None), facts_obj)
    assert len(warnings) == 2
    assert "Entry #4 arrived" in warnings[0]
    assert "characters" in warnings[1]


def test_engine_unseen_before_post_tracks_readable_unread_entries() -> None:
    engine, _stored, _clock, keys = started(2)
    a, b = keys
    assert engine.unseen_before_post("not-a-seat-key") == ()

    # a posts with heads_down, creating both a message and a lease_start system event.
    engine.take_new(a)
    engine.take_new(b)
    seq_a = engine.post(a, "a's turn", heads_down="drafting")
    assert engine.unseen_before_post(b) == (seq_a,)

    # Reading clears the message; subsequent lease_end and private human_msg are ignored.
    engine.take_new(b)
    assert engine.unseen_before_post(b) == ()
    engine.heartbeat(a, finished=True)
    priv_seq = engine.human_msg("a", "private for a only").seq
    assert engine.unseen_before_post(b) == ()

    # Public human lines count until read via lookahead or take_new.
    engine.human_say("public update for everyone")
    public_seq = engine.read_transcript(None, since_seq=priv_seq)[0][-1].seq
    assert engine.unseen_before_post(b) == (public_seq,)
    engine.take_lookahead(b)
    assert engine.unseen_before_post(b) == ()

    # Other participants' visible messages are unseen until read; a's own post never counts.
    seq_b = engine.post(b, "b replies")
    assert engine.unseen_before_post(a) == (priv_seq, public_seq, seq_b)
    engine.take_new(a)
    assert engine.unseen_before_post(a) == ()
    seq_a2 = engine.post(a, "a replies after reading")
    assert seq_a2 > seq_b
    assert engine.unseen_before_post(a) == ()


def test_engine_read_transcript_updates_read_cursor_only_when_contiguous_and_unfiltered() -> None:
    engine, _stored, _clock, keys = started(2)
    a, b = keys
    engine.take_new(a)
    engine.take_new(b)
    seq_a = engine.post(a, "first note")
    seq_b = engine.post(b, "second note", asks=["pick an option"])
    assert engine.unseen_before_post(a) == (seq_b,)

    engine.human_say("public third note")
    third_seq = engine.read_transcript(None, since_seq=seq_b)[0][-1].seq
    assert engine.unseen_before_post(a) == (seq_b, third_seq)

    # Filtered channel read returning later discussion entries must not mark work entries read.
    filtered, _ = engine.read_transcript(
        a, since_seq=seq_a - 1, channels=frozenset({Channel.DISCUSSION})
    )
    assert [e.seq for e in filtered] == [seq_a, third_seq]
    assert engine.unseen_before_post(a) == (seq_b, third_seq)
    engine.read_transcript(a, since_seq=seq_b)
    assert engine.unseen_before_post(a) == (seq_b, third_seq)

    # Contiguous unfiltered read clears stale context while preserving take_new delivery.
    entries, _more = engine.read_transcript(a, since_seq=seq_a - 1)
    assert [e.seq for e in entries] == [seq_a, seq_b, third_seq]
    assert engine.unseen_before_post(a) == ()
    delivered = engine.take_new(a)
    assert [e.seq for e in delivered] == [seq_a, seq_b, third_seq]


@pytest.mark.anyio
async def test_a_live_hub_warns_a_seat_whose_context_is_stale(tmp_path: Path) -> None:
    """The wiring half through a real hub: unread mid-turn posts warn, clean waits do not."""
    hub = start_hub(tmp_path, "--wait-hold-s", "2")
    try:
        async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b:
            await a.join()
            await b.join()
            assert hub.human("/start stale context")["ok"]
            await a.wait_until("your_turn")

            # Human posts while a already holds the token, so a has not read it yet.
            assert hub.human("new constraint while you drafted")["ok"]
            ok, reply = await a.post("proceeding with old plan")
            assert ok, reply
            assert "Entry #" in reply and "wait_for_turn" in reply

            # After waiting for the turn normally, b has read all entries up to its grant.
            await b.wait_until("your_turn")
            ok, reply = await b.post("saw everything before posting")
            assert ok, reply
            assert "after you last read the transcript" not in reply
    finally:
        stop_hub(hub)
