"""Text the hub returns, tested as pure functions.

messages.py holds every string an agent or the human reads; the engine tests exercise the
happy paths through calls, so this file pins the branches the calls rarely reach: join notes
about paged-over entries, the ledger-change annotations on a rendered post, the empty and
filled forms of the asks and tasks blocks, and the task-line state words.
"""

from typing import Any

from roundtable import messages
from roundtable.asks import Ask
from roundtable.entry import Entry, Kind


def entry(**overrides: Any) -> Entry:
    """One agent message with neutral defaults, overridden per test."""
    fields: dict[str, Any] = {
        "seq": 7,
        "ts": "2026-12-04T00:00:00Z",
        "speaker": "claude",
        "kind": Kind.MESSAGE,
        "text": "hello",
        "round": 3,
    }
    fields.update(overrides)
    return Entry(**fields)


def task(**overrides: Any) -> dict[str, Any]:
    """One task mapping in the engine's JSON-ready shape, overridden per test."""
    fields: dict[str, Any] = {
        "id": "T1",
        "status": "open",
        "claimed_by": None,
        "title": "do it",
        "needs": [],
        "owns": ["src/x.py"],
    }
    fields.update(overrides)
    return fields


# ----- entries_header ------------------------------------------------------------------------


def test_delivery_header_names_the_count_and_the_range_it_covers() -> None:
    """A delivery says how many entries follow and which numbers, so a cut read shows it."""
    page = [entry(seq=1208), entry(seq=1209), entry(seq=1210)]
    assert messages.entries_header(page) == "New entries: 3 (#1208-#1210)"


def test_delivery_header_names_the_blocks_that_follow_the_entries() -> None:
    """A turn's asks and tasks sit below the entries, so the first line says they are there.

    A seat that stops reading mid-delivery loses the ledger state it plans from as easily
    as it loses an entry, and the blocks are empty text when there is nothing to list.
    """
    page = [entry(seq=1208), entry(seq=1209)]
    assert (
        messages.entries_header(page, follows="asks and tasks")
        == "New entries: 2 (#1208-#1209); asks and tasks below"
    )  # the order is the reading order: asks prints first
    assert (
        messages.entries_header(page, follows="tasks") == "New entries: 2 (#1208-#1209); tasks below"
    )
    assert messages.entries_header([], follows="tasks") == "New entries: 0; tasks below"


def test_delivery_header_of_one_gives_no_range_and_of_none_gives_zero() -> None:
    """One entry needs no span, and none still needs its count: zero is the finding."""
    assert messages.entries_header([entry(seq=9)]) == "New entries: 1 (#9)"
    assert messages.entries_header([]) == "New entries: 0"
    assert messages.entries_header([entry(seq=9)], label="Entries") == "Entries: 1 (#9)"


# ----- next_after_join -------------------------------------------------------------------------


def test_join_note_points_at_nothing_when_the_page_reached_the_end() -> None:
    text = messages.next_after_join(None)
    assert text.startswith("You have joined.")
    assert "came before" not in text and "continue from" not in text


def test_join_note_names_both_ranges_the_page_left_out() -> None:
    text = messages.next_after_join(more_from=60, skipped=(10, 20))
    assert "Entries 10 to 20 came before" in text
    assert "since_seq=9" in text
    assert "continue from entry 60" in text
    assert "since_seq=59" in text


# ----- render_entry ----------------------------------------------------------------------------


def test_system_entry_renders_as_a_hub_line() -> None:
    text = messages.render_entry(entry(kind=Kind.SYSTEM, text="Round 3 starts."))
    assert text == "#7 [round 3] hub: Round 3 starts."


def test_pass_with_a_done_vote_and_text_renders_marked() -> None:
    text = messages.render_entry(
        entry(kind=Kind.PASS, text="", done=True, round=4)
    )
    assert text == "#7 [round 4] claude passed (votes the work is finished)."
    text = messages.render_entry(entry(kind=Kind.PASS, text="tired", done=True))
    assert "passed (votes the work is finished). tired" in text


def test_ledger_changes_render_as_annotation_lines() -> None:
    text = messages.render_entry(
        entry(
            asks=["restart the hub"],
            closes=["A1", "A2"],
            tasks=[
                {
                    "id": "T3",
                    "title": "fix",
                    "owns": ["src/a.py"],
                    "needs": ["T1"],
                    "claim": True,
                },
                {"title": "bare"},
            ],
            task_updates=[
                {
                    "id": "T2",
                    "claim": True,
                    "add_owns": ["src/b.py"],
                    "status": "pushed",
                    "branch": "agents/fix",
                    "review": "approve",
                    "tip": "abc1234",
                }
            ],
        )
    )
    assert "\n[asks the human: restart the hub]" in text
    assert "\n[strikes: A1, A2]" in text
    assert "\n[opens T3: fix (owns src/a.py; needs T1; claimed)]" in text
    # A post recorded before opens carried their id still renders, named by its title.
    assert "\n[opens a task: bare (owns nothing)]" in text
    assert (
        "\n[T2: claim, add_owns src/b.py, status pushed, branch agents/fix, "
        "review approve at abc1234]" in text
    )


def test_message_with_no_changes_renders_plain() -> None:
    assert messages.render_entry(entry()) == "#7 [round 3] claude:\nhello"


# ----- asks and tasks blocks -------------------------------------------------------------------


def test_asks_block_is_empty_text_when_nothing_is_open() -> None:
    assert messages.render_open_asks([]) == ""


def test_asks_block_lists_id_text_by_and_seq() -> None:
    ask = Ask(id="A1", text="push the branch", by="claude", seq=5, created_at="ts")
    text = messages.render_open_asks([ask])
    assert "  A1: push the branch (claude, #5)" in text
    assert text.endswith("\n\n")


def test_tasks_block_is_empty_text_when_none_are_open() -> None:
    assert messages.render_tasks([]) == ""
    assert messages.render_entries([]) == "(no new entries)"


def test_task_line_carries_state_words_and_edges() -> None:
    line = messages._task_line(
        task(
            status="claimed",
            claimed_by="qwen",
            heads_down_until="2026-12-04T09:00:00Z",
            needs=["T0"],
            branch="agents/fix",
        )
    )
    assert line == (
        "T1 [claimed by qwen, heads down until 2026-12-04T09:00:00Z] do it "
        "(owns src/x.py; needs T0; branch agents/fix)"
    )


def test_open_task_line_marks_runnable_or_blocked() -> None:
    assert ", runnable]" in messages._task_line(task(runnable=True))
    assert ", blocked]" in messages._task_line(task(runnable=False))


def test_task_with_no_owns_says_nothing() -> None:
    assert "(owns nothing)" in messages._task_line(task(owns=[]))


# ----- human listings --------------------------------------------------------------------------


def test_empty_listings_say_which_views_were_asked_for() -> None:
    assert messages.human_tasks([], include_finished=False) == "No unfinished tasks."
    assert messages.human_tasks([], include_finished=True) == "No tasks."
    assert messages.human_asks([], include_closed=False) == "No open asks."
    assert messages.human_asks([], include_closed=True) == "No asks."


def test_ask_listing_marks_struck_ones_and_names_who_struck_them() -> None:
    open_ask = Ask(id="A1", text="do it", by="claude", seq=2, created_at="ts")
    struck = Ask(
        id="A2", text="shipped", by="gemini", seq=3, created_at="ts",
        closed_by="jim", closed_at="ts2", closed_seq=9,
    )
    text = messages.human_asks([open_ask, struck], include_closed=True)
    assert "[ ] A1: do it (claude, #2)" in text
    assert "[x] A2: shipped (gemini, #3, struck by jim)" in text


# ----- mentioned_hint --------------------------------------------------------------------------


def test_mention_hint_points_at_other_speakers_only() -> None:
    theirs = entry(speaker="gemini", mentions=({"token": "@qwen", "name": "qwen"},))
    mine = entry(speaker="qwen", mentions=({"token": "@qwen", "name": "qwen"},))
    quiet = entry(speaker="gemini")
    hint = messages.mentioned_hint([theirs, mine, quiet], "qwen")
    assert hint == "You were mentioned in #7 by gemini.\n"


def test_the_stumble_note_is_silent_then_warns_then_reminds() -> None:
    """One line at the warning mark, the reminder from the reminder mark up."""
    assert messages.stumble_note(0, 2, 3, 10) == ""
    assert messages.stumble_note(1, 2, 3, 10) == ""
    note = messages.stumble_note(2, 2, 3, 10)
    assert "2 stumbles recorded against your seat" in note
    assert "Reminder" not in note
    assert "10 clean posts clear" in note
    reminder = messages.stumble_note(3, 2, 3, 10)
    assert reminder.startswith("Reminder: 3 stumbles recorded against your seat")
    assert "`wait_for_turn` is still the last call of a turn" in reminder
    assert "counts only what it can see" in reminder
