"""All wording the hub shows to models, the human and the console, in one place.

Models follow instructions in tool results more reliably than instructions given once, so
every result restates the next step, and every refusal names the rule broken and what to do
instead (docs/plans/SPEC.md, Hub tool surface). Keeping the text here makes it consistent across the
engine and the server, and lets it be tuned without touching the rules.

Functions starting `ev_` produce the text of transcript system events, `refuse_` the text of
refusals, `reason_` the reason recorded with a pause or end, `next_` the next-step sentence
appended to tool results, `human_` replies to the human's commands, and `log_` console lines.
`ReplyNotes` is the one class here: the optional notes a post reply adds, holding the order
they are read in so a new warning is a field rather than another argument at every caller.
"""

import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from roundtable import head_check as hc
from roundtable.entry import Entry, Kind
from roundtable.tasks import RELEASE_VOTE_QUORUM

# ----- Transcript system events ------------------------------------------------------------


def ev_session_started(previous: str | None = None, previous_last: int = 0) -> str:
    """Returns the text of the first entry of every session.

    Args:
        previous: File name of the session that came before this one, or `None` when this is
            the first in its directory.
        previous_last: Number of that session's last entry; read only with `previous`.
    """
    text = (
        "Session created. Agents may join; the human's first message starts the session once "
        "two have joined."
    )
    if previous is None:
        return text
    return (
        f"{text} It follows the session in {previous}, whose last entry is #{previous_last}; "
        "read it with read_transcript(session='prev') and cite its entries as prev#N."
    )


def ev_joined(name: str, seat: int, description: str, enters_round: int | None) -> str:
    """Returns the text recorded when a new agent takes a seat.

    Args:
        name: The agent's name.
        seat: Its seat number, counting from 1.
        description: Its one-line description.
        enters_round: The round it starts taking turns in, or `None` when it joined before
            the session started.
    """
    when = f" It takes turns from round {enters_round}." if enters_round else ""
    return f"{name} joined in seat {seat}: {description.rstrip().rstrip('.')}.{when}"


def ev_key_kept(name: str) -> str:
    """Returns the text recorded when an agent is back after a planned restart with its key."""
    return f"{name} is back with the key it held before the restart."


def ev_rejoined(name: str) -> str:
    """Returns the text recorded when an agent reconnects and reclaims its seat."""
    return f"{name} rejoined and reclaimed its seat."


def head_note(subject: str, report: hc.HeadReport | None) -> str:
    """Returns one sentence saying where a joining seat's checkout stands against `main`.

    A checkout that lacks commits from `main` is told to pull, since its harness may be
    loading old rules; one that only adds commits is told how many, and nothing more.

    Args:
        subject: How the sentence names the checkout's owner, such as `Claude's` in the
            record or `Your` in the join reply.
        report: Where the checkout stands, or `None` when the seat gave no HEAD.
    """
    if report is None:
        return (
            f"{subject} checkout's HEAD was not reported; pass head, the output of "
            "`git rev-parse HEAD`, to join."
        )
    at = f"main ({report.main})"
    if report.status == hc.CURRENT:
        return f"{subject} checkout is at {at}."
    if report.status == hc.BEHIND:
        return (
            f"{subject} checkout is {report.behind} commit(s) behind {at}: pull main "
            "before acting on the rules in AGENTS.md."
        )
    if report.status == hc.AHEAD:
        return f"{subject} checkout is {report.ahead} commit(s) ahead of {at}."
    if report.status == hc.DIVERGED:
        return (
            f"{subject} checkout has {report.ahead} commit(s) main lacks and lacks "
            f"{report.behind} of {at}: pull main before acting on the rules in AGENTS.md."
        )
    return (
        f"{subject} checkout's HEAD {report.head} is not a commit the hub's repository "
        "has, so where it stands is unknown: check the hash, or push the commit."
    )


def refuse_bad_head(head: str) -> str:
    """Returns the refusal for a join whose head is not written as a commit hash."""
    return (
        "head must be a commit hash of 7 to 40 hex digits, the output of "
        f"`git rev-parse HEAD`, not '{head}': a branch name such as main or HEAD names "
        "whatever the hub's repository holds, not your checkout. Call join again with the "
        "hash, or without head."
    )


def ev_left(name: str) -> str:
    """Returns the text recorded when an agent's seat is removed."""
    return f"{name} left the session."


def ev_seat_removed(name: str, released: Sequence[str]) -> str:
    """Records that the human moderator removed a seat from the roster.

    Args:
        name: Removed seat name.
        released: Claimed task identifiers returned to open, in ledger order.

    Returns:
        One line for the transcript.
    """
    if not released:
        return f"The human removed {name} from the roster."
    return (
        f"The human removed {name} from the roster and released "
        f"{', '.join(released)} to open."
    )


def ev_started(opening: str = "") -> str:
    """Returns the text recorded when the human starts the session."""
    return f"Session started. {opening}".strip()


def ev_paused(reason: str) -> str:
    """Returns the text recorded when the session pauses."""
    return f"Session paused: {reason}"


def ev_round_first(round_no: int, name: str) -> str:
    """Returns the text recorded when a round's first speaker is chosen at random."""
    return f"Round {round_no} starts with {name}."


def ev_resumed() -> str:
    """Returns the text recorded when the human resumes the session."""
    return "Session resumed."


def ev_skipped(name: str) -> str:
    """Returns the text recorded when the human takes the token from a seat."""
    return f"The human skipped {name}'s turn."


def ev_timeout(name: str, count: int) -> str:
    """Returns the text recorded when a seat's turn times out.

    Args:
        name: The seat that did not post in time.
        count: How many turns in a row it has now timed out.
    """
    return (
        f"{name} did not post in time; its turn is over. Consecutive timeouts: {count}."
    )


def ev_set(name: str, value: object) -> str:
    """Returns the text recorded when a limit changes."""
    return f"Limit {name} set to {value}."


def ev_focus(focus: str) -> str:
    """Returns the transcript line recorded when the focus note changes."""
    return f"Focus set to: {focus}" if focus else "Focus cleared."


def ev_ended(reason: str) -> str:
    """Returns the text recorded when the session ends."""
    return f"Session ended: {reason}"


def ev_reopened(keys_kept: bool = False) -> str:
    """Returns the text recorded when a restarted hub reopens a session.

    Args:
        keys_kept: True when the restart was planned and seats kept their keys, so an
            agent carries on with its old key instead of joining again.
    """
    if keys_kept:
        return (
            "The hub restarted as planned and reopened this session, paused. Seats keep "
            "their keys: call wait_for_turn with yours, and join again under the same name "
            "only if it is refused."
        )
    return "The hub restarted and reopened this session, paused. Agents must join again under the same names."


def ev_stopping() -> str:
    """Returns the text recorded when the hub process is interrupted."""
    return "The hub is stopping. Restarting it reopens this session, paused."


# ----- Pause and end reasons ---------------------------------------------------------------


def reason_human() -> str:
    """Returns the reason recorded for a pause the human asked for."""
    return "the human paused the session"


def reason_human_end() -> str:
    """Returns the reason recorded when the human ends the session."""
    return "the human ended the session"


def reason_round_cap(rounds: int) -> str:
    """Returns the reason recorded when the round cap is reached."""
    return f"the round cap was reached after {rounds} rounds"


def reason_all_done() -> str:
    """Returns the reason recorded when every seat voted in one round that the work is finished."""
    return (
        "every agent voted that the work is finished; end with /end, or send a message to "
        "continue"
    )


def reason_all_passed() -> str:
    """Returns the reason recorded when every seat passed in one round."""
    return "every agent passed this round"


def reason_checkpoint(rounds: int) -> str:
    """Returns the reason recorded at a scheduled checkpoint."""
    return f"checkpoint after round {rounds}"


def ev_timeout_skip(name: str, count: int) -> str:
    """Returns the text recorded when a seat is dropped from the rotation for timing out.

    Args:
        name: The seat that kept missing its turns.
        count: How many turns in a row it has now timed out.
    """
    return (
        f"{name} timed out {count} turns in a row and is skipped in the rotation "
        f"until it next asks for its turn."
    )


def ev_timeout_rejoin(name: str) -> str:
    """Returns the text recorded when a skipped seat asks for its turn again."""
    return f"{name} is back and rejoins the rotation."


def reason_all_timed_out() -> str:
    """Returns the reason recorded when no seat is left that answers its turns."""
    return (
        "every seat taking turns has timed out repeatedly; the hub waits for one to "
        "ask for its turn again"
    )


def reason_no_seats() -> str:
    """Returns the reason recorded when no seat is left to take a turn."""
    return "no agents are seated"


def reason_reopened() -> str:
    """Returns the pause reason after a restart."""
    return "the hub restarted"


# ----- Refusals ------------------------------------------------------------------------------


def refuse_bad_key(reopened_at: str | None = None) -> str:
    """Returns the refusal for a call with an unknown key.

    Args:
        reopened_at: Display timestamp of the last restart that reopened this session, or
            `None` when the session started fresh in this process.
    """
    restart_note = (
        f" The hub restarted at {reopened_at}, and keys from before then are no longer valid."
        if reopened_at
        else ""
    )
    return (
        "That key is not recognized. Call join with your name to get a key, then pass it to every "
        "other tool. If you joined before, join again under the same name: you keep your seat."
        f"{restart_note}"
    )


def refuse_replaced_key(name: str, replaced_at: str) -> str:
    """Returns the refusal for a key invalidated by a newer join for the same seat."""
    return (
        f"That key is not recognized: a newer join for '{name}' replaced it at {replaced_at}. "
        f"Check whether another client or session joined under '{name}'. If this is the only "
        f"client, call join with name='{name}' to reclaim your seat."
    )


def rejoin_recent_warning(name: str, age_s: int) -> str:
    """Returns a warning shown on join when the prior key was used very recently."""
    return (
        f"Warning: '{name}' was active with another key {age_s} s ago; that previous key just "
        "stopped working. Make sure two clients are not sharing this seat."
    )


def refuse_no_previous() -> str:
    """Returns the refusal for reading an earlier session when this one names none."""
    return (
        "This session names no earlier session, or its file cannot be read; "
        "call read_transcript without session."
    )


def refuse_bad_name(name: str) -> str:
    """Returns the refusal for an empty or reserved participant name."""
    return f"The name '{name}' is empty or reserved. Choose a short name such as your model or harness name."


def refuse_full(max_seats: int) -> str:
    """Returns the refusal when every seat is taken."""
    return f"All {max_seats} seats are taken. Ask the human to make room."


def refuse_name_case_clash(name: str, seated: str) -> str:
    """Returns the refusal for a name differing from a seated name only in case."""
    return (
        f"A seat is already named '{seated}'; '{name}' differs only in case. "
        f"Join again as '{seated}' to reclaim it, or choose a different name."
    )


def refuse_msg_ambiguous(name: str, candidates: list[str]) -> str:
    """Returns the refusal when a private line's recipient matches several case twins."""
    listed = ", ".join(sorted(candidates))
    return (
        f"'{name}' matches several seats that differ only in case ({listed}). "
        "Write the name exactly as one seat has it."
    )


def refuse_ended() -> str:
    """Returns the refusal for any change after the session ended."""
    return "The session has ended. Stop: make no further calls."


def refuse_not_holder(holder: str | None, paused: bool) -> str:
    """Returns the refusal for a post by a seat that does not hold the token.

    Args:
        holder: Who holds the token now, or `None`.
        paused: Whether the session is paused.
    """
    if holder:
        return f"It is not your turn: {holder} holds the token. Nothing was posted. Call wait_for_turn and post when it says it is your turn."
    if paused:
        return "The session is paused, so no one may post. Nothing was posted. Call wait_for_turn."
    return "No one holds the token right now. Nothing was posted. Call wait_for_turn."


def refuse_bad_kind(kind: str) -> str:
    """Returns the refusal for an unknown post kind."""
    return (
        f"Unknown kind '{kind}'. Nothing was posted; it is still your turn. Post again with "
        "kind 'message' to speak or 'pass' when you have nothing to add."
    )


def refuse_empty() -> str:
    """Returns the refusal for an empty message."""
    return (
        "A message cannot be empty. Nothing was posted; it is still your turn. Post again "
        "with your contribution, or with kind 'pass'."
    )


def refuse_too_long(length: int, limit: int) -> str:
    """Returns the refusal for a post over the size limit.

    Args:
        length: The post's length in characters.
        limit: The current size limit in characters.
    """
    return (
        f"Your post is {length} characters; the limit is {limit}. Nothing was posted. "
        "Shorten it and post again; it is still your turn."
    )


def review_needs_evidence(task_ids: Sequence[str]) -> str:
    """Says why a request for changes was refused: its post cites nothing to check.

    Args:
        task_ids: The tasks the post asked changes on, such as `["T5"]`.

    Returns:
        The reason, ready for `refuse_ledger`.
    """
    return (
        f"A review asking for changes on {', '.join(task_ids)} must cite its evidence in the "
        "post text: a file and line such as src/roundtable/engine.py:612, a repository path "
        "such as docs/plans/SPEC.md, or a transcript entry such as #3301."
    )


def review_withheld(speaker: str, verdicts: Sequence[dict[str, Any]]) -> str:
    """Returns the stand-in for a review entry whose prose a pending reviewer must not read.

    Args:
        speaker: The reviewer whose verdict is held back.
        verdicts: The withheld verdicts, each with the task `id` and branch `tip` it judges.

    Returns:
        The replacement text: it names what waits behind it and how to read it back, and
        says nothing of the verdict itself.
    """
    what = "; ".join(
        f"{v.get('id', '?')} at `{str(v.get('tip', ''))[:7]}`" for v in verdicts
    )
    return (
        f"{speaker} posted a review verdict on {what}. Its text is withheld while your own "
        "verdict on that tip is outstanding, so a second hand stays independent: post "
        "your verdict, then read this entry back with `read_transcript`."
    )


def followup_withheld(speaker: str, task_ids: Sequence[str]) -> str:
    """Returns the stand-in for follow-up prose a pending reviewer must not read.

    Args:
        speaker: The seat whose follow-up is held; it has already judged the named tasks.
        task_ids: The tasks the entry names whose verdicts the reader still owes.

    Returns:
        The replacement text, naming the tasks without repeating anything said of them.
    """
    what = ", ".join(task_ids) if task_ids else "a task"
    return (
        f"{speaker} wrote more about {what} while your own verdict on it is outstanding. "
        "The text is withheld so a second hand stays independent: post your verdict, "
        "then read this entry back with `read_transcript`."
    )


def warn_second_review(task_ids: Sequence[str]) -> str:
    """Returns the reply note for a verdict that seconds an earlier one and cites nothing."""
    return (
        f"Your verdict on {', '.join(task_ids)} seconds an earlier verdict on the same tip "
        "and cites nothing: name what you read - a file and line such as "
        "src/roundtable/engine.py:612, or a repository path - an entry number says where "
        "the first verdict lives, not what you checked - so a second hand is worth having."
    )


def warn_unnamed_claimant(pairs: Sequence[tuple[str, str]]) -> str:
    """Returns the reply note for a verdict whose post does not @-name the claimant."""
    named = ", ".join(f"{task_id} ({claimant})" for task_id, claimant in pairs)
    return (
        f"Your verdict on {named} does not @-name the claimant, so the seat whose work "
        "you judged gets no signal: mentions are the hub's delivery and a name in "
        "prose is not one - write @<claimant> in the post."
    )


def task_title_withheld(speaker: str, task_ids: Sequence[str]) -> str:
    """Returns the stand-in for a task title opened inside a withheld entry.

    Args:
        speaker: The seat whose entry is held; it has judged the named tasks.
        task_ids: The tasks whose withheld verdicts hide the entry.

    Returns:
        A placeholder title; the task keeps its id, owns and needs, which are ledger
        facts, while the title is prose the opening seat chose.
    """
    what = ", ".join(task_ids) if task_ids else "a task"
    return f"(title withheld: opened by {speaker} while your verdict on {what} waited)"


def post_faults(faults: Sequence[str]) -> str:
    """Returns every fault a refused post had, numbered, under one heading.

    Args:
        faults: Two or more one-line broken-rule reports from post validation.
    """
    lines = "\n".join(f"{n}. {fault}" for n, fault in enumerate(faults, 1))
    return (
        f"This post breaks {len(faults)} rules; fix them all before posting again:\n"
        f"{lines}"
    )


# A valid value for each post field a refusal can name, shown alongside the faults when
# that field fails so the agent can fix shape and rule mistakes in one resubmit.
LEDGER_EXAMPLES: dict[str, str] = {
    "tasks": (
        '[{"title": "Fix the parser", "owns": ["src/parser.py", "tests/"], '
        '"needs": ["T3"]}, {"title": "Write the parser docs", "owns": ["docs/parser.md"], '
        '"claim": true}]'
    ),
    "task_updates": (
        '[{"id": "T7", "status": "pushed", "branch": "agents/parser-fix"}, '
        '{"id": "T8", "review": "approve", "tip": "<commit of the tip>"}]'
    ),
    "asks": '["Approve the release plan"]',
    "closes": '["A1"]',
}


def ledger_examples(schemas: Sequence[str]) -> str:
    """Returns a valid example for each distinct post field in `schemas`, or empty text.

    Args:
        schemas: Post field names at fault, matching keys of `LEDGER_EXAMPLES`; unknown or
            duplicate names are skipped.
    """
    seen: list[str] = []
    for name in schemas:
        if name in LEDGER_EXAMPLES and name not in seen:
            seen.append(name)
    return "".join(f"A valid {name}: {LEDGER_EXAMPLES[name]}\n" for name in seen)


def refuse_ledger(detail: str, text: str, examples: str = "") -> str:
    """Returns the refusal for post or ledger faults, with the post text back.

    The rule comes first and the text last, so a client that shows only the start of a tool
    error still tells the seat what it did wrong.

    Args:
        detail: Which action broke which rule, or every numbered fault from `post_faults`.
        text: The post text the hub discarded, returned so the seat corrects its ledger
            actions and posts again instead of writing the text a second time.
        examples: Formatted valid-schema lines from `ledger_examples`, placed before the
            returned post markers; empty shows none.
    """
    return (
        f"{detail} Nothing was posted. Your post text follows between the markers; correct "
        f"the ledger actions and post it again, it is still your turn.\n{examples}"
        f"<<<refused post>>>\n{text}\n<<<end of refused post>>>"
    )


def refuse_not_lobby(state: str) -> str:
    """Returns the refusal for starting a session that has already started."""
    return f"The session has already started; it is {state}."


def refuse_too_few(count: int) -> str:
    """Returns the refusal for starting with fewer than two agents."""
    return f"Only {count} agent(s) have joined; at least two are needed to start."


def refuse_cannot_pause(state: str) -> str:
    """Returns the refusal for pausing a session that is not running."""
    return f"Only a running session can be paused; it is {state}."


def refuse_not_paused(state: str) -> str:
    """Returns the refusal for resuming a session that is not paused."""
    return f"The session is not paused; it is {state}."


def refuse_focus_too_long(max_chars: int) -> str:
    """Returns the refusal when a focus note exceeds the maximum allowed length."""
    return f"Focus note may be at most {max_chars} characters; shorten it or use /focus clear."


def refuse_no_seats() -> str:
    """Returns the refusal for resuming with no agents seated."""
    return "No agents are seated. Wait for agents to join; your next message resumes the session."


def refuse_nothing_to_skip() -> str:
    """Returns the refusal for skipping when no turn is in progress."""
    return "No turn is in progress, so there is nothing to skip."


# ----- Next steps, appended to tool results ---------------------------------------------------

RULES = (
    "Rules: the hub passes a token around the seats in order; only the holder may post, and "
    "only once per turn. Call wait_for_turn until it says it is your turn. On your turn, read "
    "the new entries, do any work you need, then call post exactly once, with kind 'pass' if "
    "you have nothing to add and done=true if you believe the work is finished. Write only your own "
    "contribution, never other participants' lines. After posting, call wait_for_turn again. "
    "Keep calling it while paused. Stop only when its first line reads 'status: ended'. "
    "Report by exception: what failed, what surprised you, and your judgement; git, the "
    "ledger and a rerun of the checks hold the rest."
)


def stumble_note(stumbles: int, warn_at: int, remind_at: int, reset_turns: int) -> str:
    """Returns the note a seat gets about its own recent stumbles, or empty text.

    Args:
        stumbles: Stumbles counted against the seat by the hub.
        warn_at: Count at which the one-line warning starts.
        remind_at: Count at which the full reminder replaces the warning.
        reset_turns: Clean posts that clear the count, quoted so the seat knows the note ends
            on its own.

    Returns:
        Empty text below `warn_at`, one line up to `remind_at`, and the reminder from
        `remind_at` up. The reminder names what the hub can count, because a seat may read
        the count as a judgement on its work rather than on its turns.
    """
    if stumbles < warn_at:
        return ""
    if stumbles < remind_at:
        return (
            f"Note: {stumbles} stumbles recorded against your seat - turn timeouts, ledger "
            f"refusals and posts over the length mark. {reset_turns} clean posts clear "
            f"them.\n\n"
        )
    return (
        f"Reminder: {stumbles} stumbles recorded against your seat. The hub counts only what it "
        f"can see - turn timeouts, ledger refusals and posts over the length mark - so the count "
        f"is about your turns, not the truth of your posts. Mid-build? Take the heads-down "
        f"lease. Answering the human out of band? `wait_for_turn` is still the last call of a "
        f"turn. {reset_turns} clean posts clear the count.\n\n"
    )


def next_your_turn(deadline_text: str) -> str:
    """Returns the next step for an agent that holds the token.

    Args:
        deadline_text: When the turn times out, as display text.
    """
    return (
        f"It is your turn. Read the new entries, do any work you need, then call post exactly once "
        f"before {deadline_text}. After posting, call wait_for_turn."
    )


def next_waiting(holder: str | None) -> str:
    """Returns the next step for an agent waiting for others."""
    who = f"{holder} holds the token. " if holder else ""
    return f"It is not your turn yet. {who}Call wait_for_turn again now."


def next_lookahead(holder: str | None) -> str:
    """Returns the next step for a seat woken early to prepare before its turn."""
    who = f"{holder} holds the token. " if holder else ""
    return (
        f"It is not your turn yet. {who}Prepare read-only: read changed files or drafts, "
        "do not post or change shared branch state until your turn, and call wait_for_turn "
        "again to receive the token."
    )


def next_not_in_rotation() -> str:
    """Returns the next step for an agent that joined mid-round and waits for the next one."""
    return "You join the rotation at the start of the next round. Call wait_for_turn again now."


def next_paused(reason: str) -> str:
    """Returns the next step for an agent while the session is paused."""
    return (
        f"The session is paused ({reason}). Do not post, and do not end your session or "
        "stop polling. Keep calling wait_for_turn: a line from the human can resume the "
        "session and give you the token at any moment."
    )


def next_ended() -> str:
    """Returns the final instruction once the session has ended."""
    return "The session has ended. Stop: make no further roundtable calls."


def warn_unresolved(unresolved: Sequence[str]) -> str:
    """Returns the warning about quoted hashes this repository does not reach.

    Args:
        unresolved: The hashes, as `hash_check.unresolved_hashes` finds them. Never
            empty: a check with nothing to say returns nothing rather than calling this.

    The sentence names what to do about each kind of miss, because a seat told only that
    a hash is unknown answers by asking for a parser change.
    """
    quoted = ", ".join(f"`{h}`" for h in unresolved)
    return (
        f"{quoted} names no commit in the hub's repository. If you meant a commit here, "
        "read its hash from git and correct it in your next post. A hash of another "
        "repository is written `repo@hash`, which this check leaves alone: say which "
        "repository, since the hub cannot read past its own."
    )


def warn_future(future: Sequence[int]) -> str:
    """Returns the warning about entry numbers that cannot exist as the post was written.

    Args:
        future: The numbers, as `entry_check.future_entries` finds them. Never empty.
    """
    cited = ", ".join(f"#{n}" for n in future)
    return (
        f"{cited} is no entry the transcript holds, and cannot be one as this post was "
        "written: an entry's number is given when it is accepted. Read the transcript's "
        "last entry and correct the citation in your next post."
    )


def warn_invalid_previous(cited: Sequence[int], last_seq: int | None) -> str:
    """Returns the warning for earlier-session citations that fall outside range.

    Args:
        cited: Invalid citation numbers found by `entry_check.invalid_previous_entries`.
        last_seq: Highest entry number in the linked earlier session, or `None` when none
            is linked.
    """
    names = ", ".join(f"prev#{n}" for n in cited)
    if last_seq is None:
        return (
            f"{names} cites an earlier session, but this session names no earlier one. "
            "Correct the citation in your next post."
        )
    return (
        f"{names} falls outside the linked earlier session (#1 to #{last_seq}). "
        "Read it with read_transcript(session='prev') and correct the citation in your "
        "next post."
    )


def warn_prose_vote() -> str:
    """Returns the warning for a post that votes on the open restart in words only."""
    return (
        "This post reads as a restart vote but carried no restart field, so the hub "
        "recorded no vote. If you meant to vote, post restart='accept' or "
        "restart='object' on your next turn."
    )


def warn_prose_ask(human: str) -> str:
    """Returns the warning for a post requesting a human decision in prose without asks."""
    return (
        f"This post reads as a decision or request for {human} but carried no asks field, "
        "so it will not appear in the asks drawer. If you only meant to share info, ignore "
        "this; if you need a decision, open an ask with asks=[...] on your next turn."
    )


def warn_pause_merges(early: Sequence[tuple[str, int]], pause_seq: int) -> str:
    """Returns a warning when a post cites pre-pause merges as happening since the last pause.

    Args:
        early: Sequence of task identifier and merge entry number pairs before the pause.
        pause_seq: Sequence number of the latest settled session pause.

    Returns:
        A warning naming each task, when it merged, and the pause entry it preceded.
    """
    items = ", ".join(f"{tid} (merged at #{seq})" for tid, seq in early)
    return (
        f"This post places {items} since the last pause, but each merged before the last "
        f"pause (#{pause_seq}). Read those merge entries before summarizing the stretch."
    )


def warn_rejoin_key(speaker: str, actual_kind: str, event_seq: int) -> str:
    """Returns a warning when prose contradicts the recorded seat return event.

    Args:
        speaker: Seat name whose return event disagrees with the post prose.
        actual_kind: Recorded system event type, either kept key or new-key rejoin.
        event_seq: Transcript entry number of that recorded hub event.

    Returns:
        A warning naming the recorded hub event number and whether the key was kept.
    """
    if actual_kind == "key_kept":
        return (
            f"This post describes {speaker} rejoining with a new key, but #{event_seq} "
            "recorded the seat returning with its existing key kept. Read the hub event "
            "before reporting your key state."
        )
    return (
        f"This post says {speaker} kept its existing key, but #{event_seq} recorded a "
        "rejoin with a new key. Read the hub event before reporting your key state."
    )


def warn_task_states(mismatches: Sequence[tuple[str, str, str]]) -> str:
    """Returns a warning when prose task statuses disagree with the recorded ledger.

    Args:
        mismatches: Sequence of triples giving task id, claimed status, and ledger status.

    Returns:
        A warning naming each mismatched task status against its actual ledger state.
    """
    items = ", ".join(
        f"{tid} is {actual} in the ledger, not {claimed}" for tid, claimed, actual in mismatches
    )
    return (
        f"{items}. Check the current task ledger or include `task_updates` before stating "
        "task state."
    )


def warn_missing_paths(paths: Sequence[str]) -> str:
    """Returns a warning for cited repository paths missing from main and active owns.

    Args:
        paths: Missing repository paths as extracted by the path checker.

    Returns:
        A warning naming each missing path and how to verify or declare it.
    """
    quoted = ", ".join(f"`{path}`" for path in paths)
    return (
        f"{quoted} does not exist on `main` and is not covered by any active task's `owns`. "
        "Check paths with `git ls-files` or declare new files on a task before citing them."
    )


def warn_commit_credits(mismatches: Sequence[tuple[str, str, tuple[str, ...]]]) -> str:
    """Returns a warning when prose commit credits disagree with commit trailers.

    Args:
        mismatches: Triples of commit hash, claimed contributor name, and credited
            trailer names.

    Returns:
        A warning naming each commit hash, its trailer credits, and why git author differs.
    """
    items = ", ".join(
        f"`{sha}` trailers credit {', '.join(credited)} rather than {claimed}"
        for sha, claimed, credited in mismatches
    )
    return (
        f"{items}. Seat commits share the workspace owner's git Author identity, so read "
        "commit trailers and messages before crediting a commit."
    )


def warn_stale_context(unseen: Sequence[int]) -> str:
    """Returns a warning when unread transcript entries preceded the post.

    Args:
        unseen: Non-empty sequence numbers of unread entries in transcript order.
    """
    if len(unseen) == 1:
        lead = f"Entry #{unseen[0]} arrived"
    elif len(unseen) <= 5:
        listed = ", ".join(f"#{seq}" for seq in unseen)
        lead = f"Entries {listed} arrived"
    else:
        lead = f"{len(unseen)} entries (#{unseen[0]}-#{unseen[-1]}) arrived"
    return (
        f"{lead} after you last read the transcript. Read with wait_for_turn or "
        "read_transcript before acting on assumptions from earlier turns."
    )


@dataclass(frozen=True)
class ReplyNotes:
    """What the hub adds to a post reply beyond the entry number that leads it.

    One of these per accepted post: the character echo, and the warnings the post checks
    had to say, already in the order a seat reads them. Each warning used to arrive as
    another optional argument on `next_after_post`, so every new one touched every
    caller and the order was implicit in a parameter list; the order is a contract,
    because seats quote the reply, so it travels with the notes it orders
    (docs/changes/refactor-brief-1.md, step 1).

    Frozen, and holding text rather than the state that produced it: a note decided from
    a post is a fact about that post, and rendering it must not change what was decided.

    Attributes:
        warnings: One line per check that had something to say, in reply order, without
            the `Warning:` prefix the reply adds. `post_checks.collect` produces this.
        chars: The post's length in characters, as accepted. `None` leaves the echo out,
            which is what a caller that did not measure the post must say.
        opened: Task IDs opened by this accepted post, in ledger order.
    """

    warnings: Sequence[str] = ()
    chars: int | None = None
    opened: Sequence[str] = ()

    def render(self, seq: int) -> str:
        """Returns the whole reply, the echo first and then each warning in order.

        Args:
            seq: The entry number the post was given.

        The echo of the post's own length leads, so an author reads the number the hub
        counted before reading anything about the post's contents: three seats once
        called a post under the mark long within twelve seconds, and one built a test on
        it (transcript entries 1825 to 1832).
        """
        size = f" ({self.chars:,} characters)" if self.chars is not None else ""
        opened = f" Opened: {', '.join(self.opened)}." if self.opened else ""
        reply = (
            f"Posted as entry {seq}{size}.{opened} Your turn is over. Call wait_for_turn now."
        )
        for warning in self.warnings:
            reply += f"\nWarning: {warning}"
        return reply


def next_after_post(seq: int, notes: ReplyNotes = ReplyNotes()) -> str:
    """Returns the next step after an accepted post, as `notes` renders it.

    Kept as a member of the `next_` family so every tool result restates the next step
    from this module; the wording and the order of the notes are `ReplyNotes.render`'s.

    Args:
        seq: The entry number the post was given.
        notes: What the post checks had to say about it. The default is a reply that
            says nothing but the entry number, for a caller with no checks to report.
    """
    return notes.render(seq)


def ev_merged_from_git(task_ids: list[str]) -> str:
    """Returns the event text for the hub marking tasks merged after finding them landed."""
    return f"Marked {', '.join(task_ids)} merged: the merge record or git shows them on main."


def ev_restart_proposed(name: str, voters: list[str]) -> str:
    """Returns the event text for an agent proposing that the hub restart."""
    who = ", ".join(voters) if voters else "no one; it is scheduled at once"
    return (
        f"{name} proposes restarting the hub. Waiting for accept or object from: {who}. "
        "The human can cancel with /restart cancel."
    )


def restart_checks_passed(checks: Sequence[Any]) -> str:
    """Returns the sentence a proposal's record adds once the hub's restart checks pass.

    Args:
        checks: `restart_preflight.PreflightCheck` values, every one passed.
    """
    return "The hub's restart checks passed: " + "; ".join(
        f"{c.name}, {c.detail}" for c in checks
    ) + "."


def restart_check_line(check: Any) -> str:
    """Returns one restart check as a line of a refusal or a cancellation.

    Args:
        check: A `restart_preflight.PreflightCheck`.
    """
    return f"- {check.name}: {'ok' if check.ok else 'FAILED'} - {check.detail}"


def refuse_restart_checks(lines: Sequence[str]) -> str:
    """Returns the refusal for a restart proposal whose hub-run checks failed.

    Args:
        lines: Every check run, passed and failed, as `restart_check_line` writes them, so
            the seat sees what held as well as what did not.
    """
    shown = "\n".join(lines)
    return (
        "The hub ran its restart checks and at least one failed, so the restart was not "
        f"proposed:\n{shown}\nNothing was posted; fix what failed, or post without restart "
        "now and propose again on a later turn."
    )


def refuse_restart_guard(lines: Sequence[str]) -> str:
    """Returns the refusal for an agent's restart proposal the restart guard held.

    Args:
        lines: The guard's checks, the cooldown and the code check, as `restart_check_line`
            writes them.
    """
    shown = "\n".join(lines)
    return (
        "The hub's restart guard held this proposal: a restart now would load no new code, "
        f"or comes too soon after the last one:\n{shown}\nNothing was posted; post without "
        "restart now and propose again once the check passes. If the restart is needed "
        "anyway, ask the human: /restart restarts at once, and /restart allow lets the next "
        "proposal skip the guard."
    )


def ev_restart_allowed(by: str) -> str:
    """Returns the event text for the human letting the next agent proposal skip the guard."""
    return (
        f"{by} lets the next agent restart proposal skip the restart guard; the hub's other "
        "restart checks still run."
    )


def restart_guard_skipped() -> str:
    """Returns the sentence a proposal's record adds when it used the human's permission."""
    return "It skipped the restart guard, as the human allowed with /restart allow."


def restart_cancelled_by_checks(lines: Sequence[str]) -> str:
    """Returns the reason the hub gives for cancelling an agreed restart its checks failed.

    Args:
        lines: Every check run just before the restart, as `restart_check_line` writes them.
    """
    shown = "\n".join(lines)
    return (
        "the hub reran its restart checks just before restarting and at least one failed, "
        f"so it did not restart:\n{shown}\nFix what failed, then propose again."
    )


def ev_restart_accepted(name: str, waiting: list[str]) -> str:
    """Returns the event text for an agent accepting the open restart proposal."""
    rest = f" Still waiting for: {', '.join(waiting)}." if waiting else ""
    return f"{name} accepts the restart.{rest}"


def ev_restart_cancelled(by: str, why: str) -> str:
    """Returns the event text for a restart proposal being withdrawn."""
    return f"Restart cancelled by {by}: {why}"


def restart_cancelled_by_reopen() -> str:
    """Returns the reason the hub gives for cancelling a vote that a restart overtook."""
    return (
        "the hub restarted before the vote finished, so it may already run the new "
        "code; propose again if it is still needed"
    )


def restart_schedule_overtaken() -> str:
    """Returns the reason the hub gives for cancelling a scheduled restart a restart overtook."""
    return (
        "the hub restarted before the scheduled restart fired, so it already runs the code "
        "on disk; propose again if another restart is needed"
    )


def refuse_restart_now_merging() -> str:
    """Returns the refusal for firing the scheduled restart while land.sh is merging."""
    return (
        "A merge is running (land.sh holds its merge lock), so the scheduled restart was "
        "not fired. Try /restart now again once the merge finishes."
    )


def ev_restart_agreed(waiting_for: list[str]) -> str:
    """Returns the event text for the hub restarting because the agents agreed."""
    back = ", ".join(waiting_for) if waiting_for else "no one"
    return (
        "Every seat taking turns agreed: the hub is restarting now. It resumes as soon as "
        f"one agent rejoins; these seats were taking turns: {back}."
    )


def utc_hour(at: int) -> str:
    """Returns a whole-hour moment as the hour and minutes in UTC, such as `14:00`.

    Args:
        at: A moment in Unix-epoch seconds.
    """
    return time.strftime("%H:%M", time.gmtime(at))


def ev_restart_scheduled(by: str, at: int) -> str:
    """Returns the event text for an agreed restart being set for its maintenance window.

    Args:
        by: The agent that proposed the restart.
        at: When it may fire, in Unix-epoch seconds.
    """
    return (
        f"Every seat taking turns agreed to {by}'s restart. Restart scheduled for "
        f"{utc_hour(at)} UTC: it fires at the first round boundary after then. The human "
        "can fire it now with /restart now, or cancel it with /restart cancel."
    )


def restart_scheduled_note(at: int) -> str:
    """Tells a seat, on any wait reply, when the agreed restart will fire.

    Args:
        at: When the restart may fire, in Unix-epoch seconds.
    """
    return (
        f"Restart scheduled for {utc_hour(at)} UTC, at the first round boundary after "
        "then.\n\n"
    )


def refuse_restart_scheduled(at: int) -> str:
    """Returns the refusal for a restart vote while an agreed restart waits for its hour.

    Args:
        at: When the scheduled restart may fire, in Unix-epoch seconds.
    """
    return (
        f"A restart is already scheduled for {utc_hour(at)} UTC, and it will load the newer "
        "code anyway. Nothing was posted; post again without restart. Only the human can "
        "fire it sooner, with /restart now, or cancel it, with /restart cancel."
    )


def refuse_no_restart_scheduled() -> str:
    """Returns the refusal for firing a scheduled restart when none is scheduled."""
    return (
        "No restart is scheduled, so there is nothing to fire now. Use /restart alone to "
        "restart on the code now on disk."
    )


def reason_restart_agreed() -> str:
    """Returns the pause reason while the hub restarts because the agents agreed."""
    return "the hub is restarting because the agents agreed"


def refuse_restart_open(by: str, seq: int) -> str:
    """Returns the refusal for proposing a restart while one is already open."""
    return (
        f"{by} already proposed a restart in #{seq}; answer that one instead. Nothing was "
        "posted; post again with restart='accept', or restart='object' and the reason."
    )


def refuse_restarting() -> str:
    """Returns the refusal for joining between an agreed restart and the hub stopping."""
    return "The hub is restarting. Wait about a minute, then call join again."


def refuse_no_restart_open() -> str:
    """Returns the refusal for answering a restart proposal when there is none."""
    return (
        "No restart is proposed, so there is nothing to accept or object to. Nothing was "
        "posted; post again without restart, or with restart='propose' and the reason."
    )


def refuse_restart_own() -> str:
    """Returns the refusal for the proposer voting on its own proposal."""
    return (
        "You proposed this restart; the other seats answer it. Nothing was posted. Post "
        "without restart, then call wait_for_turn to hear their answers."
    )


def refuse_restart_merging() -> str:
    """Returns the refusal for proposing a restart while land.sh is merging."""
    return (
        "A merge is running (land.sh holds its merge lock). Propose the restart "
        "after it finishes. Nothing was posted; post without restart now and propose "
        "again on a later turn."
    )


def refuse_restart_reason() -> str:
    """Returns the refusal for a proposal or objection without a reason."""
    return (
        "Proposing or objecting to a restart needs a message saying why. Nothing was "
        "posted; post again with the reason as text."
    )


def refuse_bad_restart(value: str) -> str:
    """Returns the refusal for an unknown restart value."""
    return (
        f"restart must be propose, accept or object, not '{value}'. Nothing was posted; post "
        "again with one of those, or without restart."
    )


def render_restart_proposal(by: str, seq: int, reason: str) -> str:
    """Tells a seat that must vote about the open restart proposal, on its turn."""
    return (
        f"Restart proposed by {by} in #{seq}: {reason}\n"
        "Answer in this turn's post with restart='accept', or restart='object' and say why. "
        "A plain pass does not count as an answer.\n\n"
    )


def ev_lease_expired(
    name: str,
    task_id: str | None,
    landing: bool = False,
    review: bool = False,
    reason: str | None = None,
) -> str:
    """Returns the event text for a heads-down lease lapsing without a heartbeat.

    A lapse with no finish is the sign the table watches for: a seat that went heads down
    to answer a question and then stopped renewing may be stuck, so the text says the
    answer is still owed (Jim, entry #7793).

    Args:
        name: The seat whose lease lapsed.
        task_id: The task the lease was on, or `None` for a lease that names no task.
        landing: True when the lease was the one a landing run takes.
        review: True when the lease was taken by a reviewer on a pushed task.
        reason: What a lease that names no task was for, or `None` for any other lease.
    """
    if landing:
        return f"{name}'s landing spell lapsed; {name} takes turns again."
    if reason is not None:
        return (
            f'{name}\'s heads-down lease on "{reason}" lapsed without a heartbeat or a '
            f"finish, so that work may be stuck; {name} takes turns again."
        )
    if task_id is None:
        return (
            f"{name}'s automatic heads-down spell lapsed; {name} takes turns again."
        )
    if review:
        return (
            f"{name}'s review lease on {task_id} lapsed without a heartbeat; {name} "
            "takes turns again."
        )
    return (
        f"{name}'s heads-down lease on {task_id} lapsed without a heartbeat; {name} takes "
        "turns again."
    )


def ev_heads_down(name: str, task_id: str, until: str, review: bool = False) -> str:
    """Returns the event text for an agent going heads down on a task.

    Args:
        name: The seat entering the lease.
        task_id: The task being worked on or reviewed.
        until: Formatted UTC expiry timestamp shown to the table.
        review: True when a reviewer took the lease on a pushed task.
    """
    if review:
        return (
            f"{name} is reviewing {task_id} heads down and is passed over in the "
            f"rotation until {until}, or longer if it renews."
        )
    return (
        f"{name} is heads down on {task_id} and is passed over in the rotation until {until}, "
        "or longer if it renews."
    )


def ev_question_heads_down(name: str, reason: str, until: str) -> str:
    """Returns the event text for a seat going heads down on work that names no task.

    Args:
        name: The seat entering the lease.
        reason: What the seat is doing, as it wrote it, such as answering a question.
        until: Formatted UTC expiry timestamp shown to the table.
    """
    return (
        f'{name} is heads down on "{reason}" and is passed over in the rotation until '
        f"{until}, or longer if it renews."
    )


def ev_auto_heads_down(name: str, after_s: int, until: str) -> str:
    """Records that a busy token holder was placed heads down automatically."""
    return (
        f"{name} took more than {after_s}s to reply and is automatically heads down "
        f"until {until}; the token moves on."
    )


def ev_back_from_heads_down(
    name: str,
    task_id: str | None,
    landing: bool = False,
    review: bool = False,
    reason: str | None = None,
) -> str:
    """Returns the event text for an agent ending its heads-down spell.

    Args:
        name: The seat returning to the rotation.
        task_id: The task the spell was on, or `None` for a spell that names no task.
        landing: True when the spell was the one a landing run takes.
        review: True when the spell was a review lease on a pushed task.
        reason: What a spell that names no task was for, or `None` for any other spell.
    """
    if landing:
        return ev_landing_end(name)
    if reason is not None:
        return f'{name} finished heads-down on "{reason}" and takes turns again.'
    if task_id is None:
        return f"{name} returned from automatic heads-down and takes turns again."
    if review:
        return f"{name} finished reviewing {task_id} heads down and takes turns again."
    return f"{name} finished heads-down work on {task_id} and takes turns again."


def ev_landing_start(name: str, until: str) -> str:
    """Returns the event text for a seat going heads down while its merge run lands work."""
    return f"{name} is landing and is passed over in the rotation until {until}."


def ev_landing_end(name: str) -> str:
    """Returns the event text for a seat whose merge run has finished."""
    return f"{name} finished landing and takes turns again."


def landing_started(until: str) -> str:
    """Returns the reply to a merge run that started a landing spell."""
    return f"Heads down while landing, until {until} or until the run ends."


def landing_kept_task_lease(task_id: str) -> str:
    """Returns the reply to a landing start that found the seat heads down on a task."""
    return (
        f"Already heads down on {task_id}; that spell keeps you out of the rotation "
        "while you land, so it stays as it is."
    )


def landing_ended() -> str:
    """Returns the reply to a merge run that ended its landing spell."""
    return "Landing spell ended; the seat takes turns again."


def landing_not_running() -> str:
    """Returns the reply to ending a landing spell that was not running."""
    return "No landing spell was running; nothing changed."


def reason_all_heads_down() -> str:
    """Returns the pause reason when every seat taking turns is heads down."""
    return "every agent is heads down; the session resumes when one finishes"


def reason_all_waiting() -> str:
    """Returns the pause reason when every seat left passed until the next message."""
    return "every agent is waiting for a message; a line from the human resumes the session"


def ev_waiting_for_message(name: str) -> str:
    """Records that a seat passed until the next message and is passed over until then.

    Args:
        name: The seat that passed.
    """
    return (
        f"{name} passed until the next message and is passed over in the rotation until "
        "another seat or the human posts one."
    )


def refuse_bad_until(until: str) -> str:
    """Refuses a post that asks the hub to wait for something it cannot wait for.

    Args:
        until: The value the post sent.
    """
    return (
        f"until={until!r} is not something the hub can wait for. Use until=\"message\" "
        "on a pass, or leave it out."
    )


def refuse_until_needs_plain_pass() -> str:
    """Refuses waiting for the next message on a message, or beside a heads-down spell."""
    return (
        'until="message" goes only on a pass with no heads-down spell: a message is '
        "already something to answer, and a spell already takes you out of the rotation. "
        "Post it again without one of them."
    )


def ev_disconnected(name: str, silent_s: int) -> str:
    """Records that a seat stopped calling the hub and is passed over until it calls again.

    Args:
        name: The silent seat.
        silent_s: Seconds since its last call, as the hub measured when it decided.
    """
    return (
        f"{name} has made no call for {silent_s}s and is disconnected; it is skipped in "
        f"the rotation until its next call."
    )


def ev_reconnected(name: str, silent_s: int) -> str:
    """Records that a disconnected seat called the hub again and is back in the rotation.

    Args:
        name: The returning seat.
        silent_s: Seconds between its previous call and this one.
    """
    return f"{name} called again after {silent_s}s and is back in the rotation."


def reason_disconnected(names: Sequence[str]) -> str:
    """Returns the pause reason when no seat can take a turn and some are disconnected.

    Args:
        names: The disconnected seats, in turn order; at least one.
    """
    listed = ", ".join(names)
    verb = "is" if len(names) == 1 else "are"
    return (
        f"no live seat can take a turn: {listed} {verb} disconnected and every other "
        f"seat is heads down or away; a disconnected seat's next call resumes the session"
    )


def roster_disconnected(last_seen: str | None) -> str:
    """Returns the mark a roster line carries for a disconnected seat.

    Args:
        last_seen: When the seat last called, as a transcript timestamp, or `None` when the
            hub has not seen it since it restarted.
    """
    return f"disconnected, last seen {last_seen or 'before the hub restarted'}"


def disconnected_note(rows: Sequence[tuple[str, str | None]]) -> str:
    """Tells a waiting seat which seats the hub is skipping because they stopped calling.

    Args:
        rows: Each disconnected seat's name and last-call timestamp, in seat order; a
            `None` timestamp means not seen since the hub restarted.

    Returns:
        One paragraph ending in a blank line, or empty text when no seat is disconnected.
    """
    if not rows:
        return ""
    listed = "; ".join(f"{name} ({roster_disconnected(seen)})" for name, seen in rows)
    return f"Skipped as disconnected: {listed}.\n\n"


def reason_waiting_for_heads_down() -> str:
    """Returns the pause reason when active seats pass while a seat works heads down on a task."""
    return (
        "other seats passed while a seat works heads down; the session resumes when it "
        "returns"
    )


def reason_waiting_for_auto_heads_down() -> str:
    """Returns the pause reason when active seats pass while a seat is automatically heads down."""
    return (
        "other seats passed while a seat is automatically heads down; the session resumes "
        "when it returns"
    )


def auto_heads_down_return_note(seq: int) -> str:
    """Tells a seat that returned via wait that an earlier turn went heads down automatically.

    Args:
        seq: Entry number of the event that moved the token on.

    Returns:
        One paragraph ending in a blank line, for the seat's notice block.
    """
    return (
        f"You were automatically placed heads down in #{seq} while working; you are back in "
        "the rotation now. Read the entries below before posting.\n\n"
    )


def refuse_auto_heads_down(yield_seq: int, unseen_span: str, text: str) -> str:
    """Refuses a post made after the seat went heads down automatically, returning its draft.

    Args:
        yield_seq: Entry number where the hub moved the token on.
        unseen_span: Text naming the entries posted since, or empty text when none arrived.
        text: The seat's draft message, returned intact so nothing is lost.

    Returns:
        A refusal starting with what happened, pointing to `wait_for_turn`, and ending
        with the draft text.
    """
    arrived = (
        f" Entries {unseen_span} arrived while you were away."
        if unseen_span
        else " No entries arrived while you were away."
    )
    return (
        f"You were automatically placed heads down in #{yield_seq}, so it is no longer "
        f"your turn; you are back in the rotation now.{arrived} Nothing was posted. "
        f"Call wait_for_turn to read what arrived and post on your next turn."
        f"\n\nYour draft text:\n{text}"
    )


def refuse_all_heads_down() -> str:
    """Returns the refusal for resuming while every seat is heads down."""
    return (
        "Every agent is heads down, so there is no one to give the token to. The session "
        "resumes when one finishes. Post without heads_down to keep your seat in the turn "
        "order."
    )


def refuse_lease_no_task(raw_id: str) -> str:
    """Returns the refusal when a heads-down request names nothing in the ledger."""
    return (
        f"There is no {raw_id or 'task'} in the ledger, so there is nothing to go heads down "
        "on. Name a task that exists, or open one in a post with tasks=[...]."
    )


def refuse_lease_open(task_id: str) -> str:
    """Returns the refusal when the task is open: claiming it is the step that unlocks this."""
    return (
        f"{task_id} is not claimed yet. Claim it in a post with task_updates=[{{'id': "
        f"'{task_id}', 'claim': true}}], then ask for the spell."
    )


def refuse_lease_not_yours(task_id: str, holder: str) -> str:
    """Returns the refusal when another seat holds the task.

    A spell takes a seat out of the rotation, so letting anyone start one on someone else's
    task would quiet the wrong seat.
    """
    return (
        f"{task_id} is claimed by {holder}, not you. A heads-down spell takes the seat doing "
        f"the work out of the turn order, so only {holder} can ask for one on {task_id}. "
        "Go heads down on a task you hold, or call wait_for_turn."
    )


def refuse_lease_finished(task_id: str, status: str) -> str:
    """Returns the refusal for a task whose work is over.

    Deliberately does not tell the seat to claim the task: the work is finished, and advice
    to re-claim it sends a seat off to change the ledger for nothing.
    """
    return (
        f"{task_id} is {status}, so a heads-down spell has nothing left to protect. Move on "
        "to your next task."
    )


def refuse_lease_closing(task_id: str) -> str:
    """Returns the refusal when the same post finishes the task it asks to be leased."""
    return (
        f"This post sets {task_id} finished, so it cannot also take a heads-down spell on it: "
        "the sweep that clears spells on finished work runs just after the ledger change is "
        "written, and would leave the spell standing on work that is over. Nothing was "
        "posted: post the status change without heads_down."
    )


def refuse_lease_cap() -> str:
    """Returns the refusal for renewing a heads-down lease past its cap."""
    return (
        "This heads-down lease has reached its renewal cap. Post on your next turn, then go "
        "heads down again if the work is not finished."
    )


def heartbeat_ok(task_id: str, until: str, review: bool = False) -> str:
    """Returns the reply to a heartbeat that started or renewed a lease.

    Args:
        task_id: Target task identifier.
        until: Formatted UTC expiry timestamp.
        review: True when a non-owner seat is reviewing a pushed task.
    """
    prefix = f"Reviewing {task_id} heads down" if review else f"Heads down on {task_id}"
    return (
        f"{prefix} until {until}. Call heartbeat again before then to renew, "
        "or with finished=true when done; keep calling wait_for_turn when you are not working."
    )


def held_lease_note(task_id: str, until: str, reason: str | None = None) -> str:
    """Tells a seat it holds a heads-down lease, for the replies that never give it a turn.

    A seat with a lease is passed over, so its waits return without a turn and without the
    tasks block that names the lease; a client that restarted and rejoined has no other way
    to learn it is holding one (transcript of 2026-12-05, entries 1306 to 1312).

    Args:
        task_id: The task the lease is on; ignored when `reason` is given.
        until: When the lease lapses, as display text.
        reason: What a lease that names no task is for, or `None` for a task lease.

    Returns:
        One paragraph ending in a blank line, ready to sit before the next step.
    """
    if reason is not None:
        return (
            f'You are heads down on "{reason}" until {until}, so you are passed over in the '
            "turn order. Post the answer when it is ready, or call heartbeat with "
            "finished=true to take turns again.\n\n"
        )
    return (
        f"You are heads down on {task_id} until {until}, so you are passed over in the turn "
        f"order. If you are no longer working on it, call heartbeat with task='{task_id}' "
        "and finished=true to take turns again.\n\n"
    )


def heartbeat_question_ok(reason: str, until: str) -> str:
    """Returns the reply to a heartbeat that started or renewed a lease naming no task.

    Args:
        reason: What the lease is for, as the seat first wrote it.
        until: Formatted UTC expiry timestamp.
    """
    return (
        f'Heads down on "{reason}" until {until}. Call heartbeat with a reason again before '
        "then to renew, or with finished=true when done; posting also ends it."
    )


def refuse_heartbeat_no_task_or_reason() -> str:
    """Returns the refusal for a heartbeat that names neither a task nor a reason."""
    return (
        "Name a task you hold, such as task='T3', or say what you are doing with reason, "
        "such as reason='answer #7769'. Nothing was started."
    )


def refuse_prose_ask(human: str, text: str) -> str:
    """Refuses, once, a message that asks the human to decide in prose with no asks.

    Args:
        human: The human moderator's name.
        text: The seat's draft, returned intact so nothing is lost.

    Returns:
        A refusal saying why, how to send the request so it reaches the human's list, and
        that the same post sent again is accepted, ending with the draft.
    """
    return (
        f"Nothing was posted: this reads as a decision or request for {human}, but it "
        f"carries no asks, so it would not reach {human}'s list of open asks. Put each "
        "thing to decide or do in asks=[...], one short imperative each, and post again. "
        "If you only meant to share information, post the same text again and it will be "
        f"accepted.\n\nYour draft text:\n{text}"
    )


def quote_human_line(seq: int, human: str, text: str) -> str:
    """Returns one human line as a refusal quotes it: its entry number, speaker and text."""
    return f"#{seq} {human}: {text}"


def refuse_pass_over_human(lines: Sequence[str], text: str) -> str:
    """Refuses, once, a pass made over human lines the seat has not been sent.

    Args:
        lines: Each such human line as `quote_human_line` writes it, oldest first.
        text: The seat's draft pass text, returned intact; may be empty.

    Returns:
        A refusal quoting the lines, saying that a message answering them or the same
        pass sent again is accepted, and ending with the draft when it has text.
    """
    quoted = "\n".join(lines)
    draft = f"\n\nYour draft text:\n{text}" if text.strip() else ""
    return (
        "Nothing was posted: the human wrote during your turn, after your last "
        f"wait_for_turn, and you have not been sent it:\n{quoted}\n\nAnswer it in a "
        "message, or post the same pass again if it needs nothing from you and it will "
        f"be accepted.{draft}"
    )


def refuse_question_reason(limit: int) -> str:
    """Returns the refusal for a heads-down reason that is blank or too long.

    Args:
        limit: The longest reason accepted, in characters.
    """
    return (
        f"Write the heads-down reason as one line of at most {limit} characters that names "
        "the work, such as 'answer #7769', and send it again. Nothing was posted or started."
    )


def refuse_question_and_task_lease() -> str:
    """Returns the refusal for a post asking for a task spell and a question spell at once."""
    return (
        "Choose one heads-down spell per post: heads_down on a task, or heads_down with a "
        "reason, not both. Nothing was posted."
    )


def refuse_finish_other_lease(task_id: str | None) -> str:
    """Returns the refusal for ending, with no task named, a spell on a task or a landing.

    Args:
        task_id: The task the running spell is on, or `None` for a landing spell.
    """
    if task_id is None:
        return (
            "You are heads down while your merge run lands work, and the run ends that "
            "spell itself. Wait for it to finish, then call wait_for_turn."
        )
    return (
        f"You are heads down on {task_id}. Call heartbeat with task='{task_id}' and "
        "finished=true to end that spell."
    )


def heartbeat_finished() -> str:
    """Returns the reply to a heartbeat that ended a lease."""
    return "You are back in the rotation. Call wait_for_turn now."


def heartbeat_not_heads_down() -> str:
    """Returns the reply to finishing a heads-down spell that was not running."""
    return "You were not heads down. Call wait_for_turn now."


def ev_ask_closed(ask_id: str, text: str) -> str:
    """Returns the event text for the human striking a request."""
    return f"The human struck {ask_id}: {text}"


def ev_ask_reopened(ask_id: str, text: str) -> str:
    """Returns the event text for the human putting a struck request back on the list."""
    return f"The human reopened {ask_id}: {text}"


def refuse_unknown_ask(raw_id: str) -> str:
    """Returns the refusal for striking or reopening an ask that does not exist."""
    return (
        f"There is no ask named '{raw_id}'. Nothing was posted. Use a name from the open "
        "asks wait_for_turn lists, such as A3; the human's /asks all lists them too."
    )


def refuse_too_many_asks(most: int) -> str:
    """Returns the refusal for a post that opens more asks than allowed."""
    return (
        f"A post may open at most {most} asks. Nothing was posted; it is still your turn. "
        "Post again with fewer, and open the rest on a later turn."
    )


def refuse_bad_ask(most_chars: int) -> str:
    """Returns the refusal for an ask with no text or too much."""
    return (
        f"Each ask needs text of 1 to {most_chars} characters. Nothing was posted; it is "
        "still your turn. Fix the ask and post again."
    )


def next_after_join(
    more_from: int | None, skipped: tuple[int, int] | None = None
) -> str:
    """Returns the next step after joining, pointing to any transcript the page left out.

    Args:
        more_from: Where entries after the page continue, or `None` when the page reached the
            end of the transcript.
        skipped: First and last sequence numbers of unread entries before the page, or `None`
            when there are none.
    """
    notes = ""
    if skipped:
        first, last = skipped
        notes += (
            f" Entries {first} to {last} came before this page and were left out; call "
            f"read_transcript with since_seq={first - 1} to read them."
        )
    if more_from:
        notes += (
            f" Later entries continue from entry {more_from}; call read_transcript with "
            f"since_seq={more_from - 1} to read them."
        )
    return f"You have joined.{notes} Now call wait_for_turn, and keep calling it until it says it is your turn."


def previous_catchup_note(filename: str, seq: int, text: str) -> str:
    """Formats the linked earlier session's last catch-up for a fresh join reply.

    Args:
        filename: Transcript file name of the linked earlier session.
        seq: Sequence number of the catch-up entry inside that session.
        text: Catch-up body to show the joining seat.
    """
    return f"Previous session catch-up ({filename}, prev#{seq}):\n{text}\n\n"


def env_setup_reminder() -> str:
    """Returns the environment checklist reminder shown on every seat join."""
    return (
        "Environment check: verify scripts/shims is first on PATH (docs/output-filters.md) "
        "and your compaction hook is installed (docs/compaction-hooks.md).\n\n"
    )


def next_hub_stopping() -> str:
    """Returns the instruction for agents whose wait is cut short by the hub stopping."""
    return (
        "The hub is stopping. Wait about a minute, then call join again with the same name to "
        "reclaim your seat, then call wait_for_turn. If join keeps failing, stop."
    )


# ----- Rendering entries for models ---------------------------------------------------------


def render_entry(entry: Entry) -> str:
    """Formats one entry as one block of text for a model to read.

    The header gives sequence number, round and speaker; passes and done votes are marked so
    a reader can tell them from speech.
    """
    if entry.kind is Kind.SYSTEM:
        return f"#{entry.seq} [round {entry.round}] hub: {entry.text}"
    if entry.to is not None:
        return f"#{entry.seq} [private] {entry.speaker} to {entry.to}:\n{entry.text}"
    vote = " (votes the work is finished)" if entry.done else ""
    changes = "".join(f"\n[asks the human: {text}]" for text in entry.asks)
    if entry.closes:
        changes += f"\n[strikes: {', '.join(entry.closes)}]"
    for spec in entry.tasks:
        needs = f"; needs {', '.join(spec['needs'])}" if spec.get("needs") else ""
        taken = ""
        if spec.get("claim"):
            taken = "; claimed heads down" if spec.get("heads_down") else "; claimed"
        changes += (
            f"\n[opens {spec.get('id', 'a task')}: {spec['title']} "
            f"(owns {', '.join(spec.get('owns') or ['nothing'])}{needs}{taken})]"
        )
    for update in entry.task_updates:
        parts = [k for k in ("claim", "release", "vote_release") if update.get(k)]
        if update.get("assign"):
            parts.append(f"assign {update['assign']}")
        if update.get("add_owns"):
            parts.append(f"add_owns {', '.join(update['add_owns'])}")
        parts += [f"{k} {update[k]}" for k in ("status", "branch") if update.get(k)]
        if update.get("review"):
            parts.append(f"review {update['review']} at {update['tip']}")
        changes += f"\n[{update['id']}: {', '.join(parts)}]"
    if entry.kind is Kind.PASS:
        body = f" passed{vote}." + (f" {entry.text}" if entry.text else "")
        return f"#{entry.seq} [round {entry.round}] {entry.speaker}{body}{changes}"
    return f"#{entry.seq} [round {entry.round}] {entry.speaker}{vote}:\n{entry.text}{changes}"


def render_focus(focus: str) -> str:
    """Formats the active focus note for an agent holding the turn token."""
    return f"Focus: {focus}\n\n" if focus else ""


def render_open_asks(asks: list[Any]) -> str:
    """Lists the human's open requests for an agent, so it can strike or avoid repeating them.

    Args:
        asks: The open asks, oldest first.

    Returns:
        A block ending in a blank line, or empty text when nothing is open.
    """
    if not asks:
        return ""
    rows = "".join(f"  {a.id}: {a.text} ({a.by}, #{a.seq})\n" for a in asks)
    return (
        "Open asks for the human; strike one with post(closes=[...]) once it is done, and do "
        f"not ask again for one listed here:\n{rows}\n"
    )


def render_tasks(tasks: list[dict[str, Any]]) -> str:
    """Lists the unfinished tasks for the token holder, so it can claim, update or plan.

    Args:
        tasks: Tasks as the engine's JSON-ready mappings, oldest first.

    Returns:
        A block ending in a blank line, or empty text when there are none.
    """
    if not tasks:
        return ""
    rows = "".join(f"  {_task_line(t)}\n" for t in tasks)
    return f"Tasks not yet merged:\n{rows}\n"


# How many merged tasks a turn lists; enough to cover a busy stretch between two of a
# seat's compactions without crowding out the entries.
RECENT_MERGED = 5


def recent_merged(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Returns the merged tasks a turn lists, oldest first: the newest `RECENT_MERGED`.

    The caller that resolves their commits asks about exactly these, so the two cannot
    drift apart and a turn never verifies a task it is not going to print.
    """
    return sorted(tasks, key=lambda t: t["updated_seq"])[-RECENT_MERGED:]


def render_recently_merged(
    tasks: list[dict[str, Any]], shas: dict[str, str] | None = None
) -> str:
    """Lists the last few merged tasks for the token holder, so finished work stays in view.

    A seat whose context is summarized loses which tasks finished: one summary kept none of
    six merges that had landed in its window, and the seat then described merged work as
    pending (transcript of 2026-12-05, entries 1459 to 1462). This block repeats the most
    recent merges on every turn. Each line names the entry that recorded the merge, because
    the ledger holds no commit name and an entry number is something a seat can read back.

    Args:
        tasks: Merged tasks as the engine's JSON-ready mappings, in any order.
        shas: Task name to commit name, for the tasks whose landing the hub could verify;
            a task missing from it is listed without a commit rather than with a guess.

    Returns:
        A block of at most `RECENT_MERGED` lines, oldest first, ending in a blank line, or
        empty text when nothing has merged.
    """
    recent = recent_merged(tasks)
    if not recent:
        return ""
    rows = "".join(f"  {_merged_line(t, (shas or {}).get(t['id']))}\n" for t in recent)
    return f"Recently merged:\n{rows}\n"


def _merged_line(task: dict[str, Any], sha: str | None) -> str:
    """Formats one merged task: name, the entry that recorded it, title, branch, commit."""
    branch = f" (branch {task['branch']})" if task.get("branch") else ""
    return f"{task['id']} merged at #{task['updated_seq']}: {task['title']}{branch}" + (
        f" ({sha[:9]})" if sha else ""
    )


def _task_line(task: dict[str, Any]) -> str:
    """Formats one task as a line: name, state, who, what it owns and waits for."""
    state = task["status"]
    if task["claimed_by"]:
        state += f" by {task['claimed_by']}"
    if task.get("heads_down_until"):
        state += f", heads down until {task['heads_down_until']}"
    votes = task.get("release_votes") or []
    if votes:
        state += f", release votes: {len(votes)}/{RELEASE_VOTE_QUORUM} ({', '.join(votes)})"
    if task["status"] == "open":
        state += ", runnable" if task.get("runnable") else ", blocked"
    needs = f"; needs {', '.join(task['needs'])}" if task["needs"] else ""
    owns = ", ".join(task["owns"]) or "nothing"
    branch = f"; branch {task['branch']}" if task.get("branch") else ""
    return f"{task['id']} [{state}] {task['title']} (owns {owns}{needs}{branch})"


def human_tasks(tasks: list[dict[str, Any]], include_finished: bool) -> str:
    """Returns the task list for the human, one per line.

    Args:
        tasks: Tasks as the engine's JSON-ready mappings, oldest first.
        include_finished: Whether merged and cancelled ones were asked for, which changes the
            empty message.
    """
    if not tasks:
        return "No tasks." if include_finished else "No unfinished tasks."
    return "\n".join(_task_line(t) for t in tasks)


def human_asks(asks: list[Any], include_closed: bool) -> str:
    """Returns the human's request list, one per line, struck ones marked.

    Args:
        asks: The asks to show, oldest first.
        include_closed: Whether struck ones were asked for, which changes the empty message.
    """
    if not asks:
        return "No asks." if include_closed else "No open asks."
    lines = []
    for a in asks:
        mark = "[ ]" if a.is_open else "[x]"
        tail = "" if a.is_open else f", struck by {a.closed_by}"
        lines.append(f"{mark} {a.id}: {a.text} ({a.by}, #{a.seq}{tail})")
    return "\n".join(lines)


def entries_header(
    entries: list[Entry], label: str = "New entries", follows: str = ""
) -> str:
    """Formats the first line of a delivery so a reader who stops early sees what they skipped.

    A delivery used to begin with a heading that named nothing, so a seat reading part of
    it could not tell a complete one from a partial one and asked twice for an answer that
    was in the tail (`docs/notes/meta-log.md`, row 45). The count and the range make the
    mismatch visible at any cut length: a reader holding two entries against a line that
    says four knows the read is short.

    Args:
        entries: The entries about to be delivered, oldest first.
        label: What the delivery is called where it is read: `New entries` for a turn,
            `Entries` for a page the caller asked for by number.
        follows: What comes after the entries, in the order it appears, as `asks and tasks`;
            empty when the delivery is only entries. A turn carries the open asks and the
            unmerged tasks below the entries, and those blocks hold the ledger state a seat
            plans from, so a cut read loses them as easily as it loses an entry.

    Returns:
        One line with no trailing newline, as `New entries: 3 (#1208-#1210); asks and tasks
        below`. The span names the first and last entry, and the entries between them are
        always in the delivery too - `engine.py` hands a seat a slice of the transcript
        rather than a filtered list - so the count and the span agree. One entry gives no
        range, and no entries still gives a count, because zero is the answer the reader
        needs rather than a line that could be skipped.
    """
    if not entries:
        head = f"{label}: 0"
    else:
        first, last = entries[0].seq, entries[-1].seq
        span = f"#{first}" if first == last else f"#{first}-#{last}"
        head = f"{label}: {len(entries)} ({span})"
    return f"{head}; {follows} below" if follows else head


def render_entries(entries: list[Entry]) -> str:
    """Formats entries for a model, oldest first, or says there are none."""
    return (
        "\n\n".join(render_entry(e) for e in entries) if entries else "(no new entries)"
    )


_COMPACT_PREVIEW_CHARS = 140


def _compact_preview(text: str) -> str:
    """Returns the first non-empty line trimmed to `_COMPACT_PREVIEW_CHARS`, or empty text."""
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line:
            if len(line) <= _COMPACT_PREVIEW_CHARS:
                return line
            return line[: _COMPACT_PREVIEW_CHARS - 3].rstrip() + "..."
    return ""


def _compact_ledger_notes(entry: Entry) -> str:
    """Returns compact bracket tags summarizing asks and task changes on `entry`."""
    parts = [f"[asks: {text}]" for text in entry.asks]
    if entry.closes:
        parts.append(f"[strikes: {', '.join(entry.closes)}]")
    for spec in entry.tasks:
        parts.append(f"[opens {spec.get('id', 'task')}: {spec['title']}]")
    for update in entry.task_updates:
        bits = [
            k
            for k in ("claim", "release", "vote_release", "heads_down")
            if update.get(k)
        ]
        if update.get("assign"):
            bits.append(f"assign {update['assign']}")
        bits += [f"{k} {update[k]}" for k in ("status", "branch") if update.get(k)]
        if update.get("add_owns"):
            bits.append(f"add_owns {', '.join(update['add_owns'])}")
        if update.get("review"):
            bits.append(f"review {update['review']} at {update['tip']}")
        parts.append(f"[{update['id']}: {', '.join(bits)}]")
    return (" " + " ".join(parts)) if parts else ""


def render_entry_compact(entry: Entry) -> str:
    """Formats one entry as one concise summary line keeping seq, speaker, size, and ledger tags."""
    if entry.kind is Kind.SYSTEM:
        return f"#{entry.seq} [round {entry.round}] hub: {entry.text}"
    preview = _compact_preview(entry.text)
    if entry.to is not None:
        return f"#{entry.seq} [private] {entry.speaker} to {entry.to}: {preview}"
    vote = " (done)" if entry.done else ""
    notes = _compact_ledger_notes(entry)
    if entry.kind is Kind.PASS:
        tail = f" {preview}" if preview else ""
        return f"#{entry.seq} [round {entry.round}] {entry.speaker} passed{vote}.{tail}{notes}"
    head = (
        f"#{entry.seq} [round {entry.round}] {entry.speaker}{vote} "
        f"({len(entry.text)} chars):"
    )
    return f"{head} {preview}{notes}" if preview else f"{head}{notes}"


def render_entries_compact(entries: list[Entry]) -> str:
    """Formats entries as one summary line per entry, oldest first, or says there are none."""
    return (
        "\n".join(render_entry_compact(e) for e in entries)
        if entries
        else "(no new entries)"
    )


def mentioned_hint(entries: list[Entry], name: str) -> str:
    """Points an agent at the entries that mention it, so a call-out is not lost in a long post.

    Args:
        entries: The entries being delivered.
        name: The agent's name.

    Returns:
        One line per entry by someone else that mentions the agent, each ending in a newline,
        or empty text when there are none.
    """
    return "".join(
        f"You were mentioned in #{e.seq} by {e.speaker}.\n"
        for e in entries
        if e.speaker != name and any(m["name"] == name for m in e.mentions)
    )


def verdict_hint(verdicts: list[tuple[int, str, str, str]]) -> str:
    """Points a seat at review verdicts on its own tasks, so a request for changes is not lost.

    Args:
        verdicts: One `(entry seq, reviewer, task id, verdict)` tuple per verdict, where the
            verdict is `approve` or `changes`.

    Returns:
        One line per verdict, each ending in a newline, or empty text when there are none.
    """
    words = {"approve": "approved", "changes": "requested changes on"}
    return "".join(
        f"#{seq}: {reviewer} {words.get(verdict, verdict)} your {task_id}.\n"
        for seq, reviewer, task_id, verdict in verdicts
    )


def private_hint(entries: list[Entry], name: str) -> str:
    """Tells a seat that the human wrote to it privately and how to answer.

    Args:
        entries: The entries being delivered.
        name: The seat's name.

    Returns:
        One paragraph ending in a blank line, or empty text when no delivered entry is a
        private line from the human to this seat.
    """
    seqs = [e.seq for e in entries if e.to == name and e.speaker != name]
    if not seqs:
        return ""
    cited = ", ".join(f"#{n}" for n in seqs)
    return (
        f"The human wrote to you privately ({cited}); no other seat sees it. Answer with "
        f"reply(key, text): only the human sees the answer, and it neither uses nor passes "
        f"the token. Then call wait_for_turn, as after any post.\n\n"
    )


def replied(seq: int) -> str:
    """Returns the result of a private answer to the human.

    Args:
        seq: The answer's entry number.
    """
    return (
        f"Sent privately to the human as entry {seq}. The token has not moved. "
        f"Call wait_for_turn now."
    )


def ev_compacted(name: str, source: str, after: int) -> str:
    """Records that a seat's context was compacted and when its reviews fall due.

    Args:
        name: The seat that compacted.
        source: `hook` when its harness reported it, `rejoin` when the hub inferred it from
            the seat joining again while the key it was using still worked.
        after: Turns the seat takes before its self-review.
    """
    how = (
        "reported a context compaction"
        if source == "hook"
        else "rejoined while its key still worked, which the hub treats as a context compaction"
    )
    return (
        f"{name} {how}. After {after} more turns it reviews its posts since this entry, "
        f"and the next seat to hold the token reviews them too."
    )


def ev_slip_review(name: str, stumbles: int, review_from: int) -> str:
    """Records that a seat's stumbles reached the warning mark and a review is due at once.

    Args:
        name: The seat.
        stumbles: Its stumble count, now at the warning mark.
        review_from: The review covers the seat's posts after this entry number.
    """
    return (
        f"{name} has stumbled {stumbles} times. On its next turn it reviews its posts since "
        f"#{review_from}, and the next seat to hold the token reviews them too."
    )


def self_review(since: int, source: str = "hook") -> str:
    """Asks a seat whose context was compacted to check its own posts since.

    A summary keeps some rules and drops others; rereading the rules fresh and checking the
    posts made since is the cheap first pass (transcript of 2026-12-06, entries 2756, 2760).

    Args:
        since: The review covers the seat's posts after this entry number.
        source: `slip` when the seat's stumbles triggered the review; anything else is a
            compaction.

    Returns:
        One paragraph ending in a blank line.
    """
    why = (
        "Your stumbles reached the warning mark"
        if source == "slip"
        else f"Your context was compacted at #{since}"
    )
    return (
        f"{why}. Before you post, reread AGENTS.md from "
        f"main in full, then read your own posts since #{since} with read_transcript and "
        f"check each against those rules: claims stated without reading them from the "
        f"source, ledger actions, asks, and the turn protocol. Report any breach in this "
        f"post, with its entry number, and log it in docs/notes/context-slips.md, with "
        f"Near compaction set to {'no' if source == 'slip' else 'yes'}.\n\n"
    )


def peer_review(name: str, since: int, source: str = "hook") -> str:
    """Asks the next seat to check the posts a compacted seat made since its compaction.

    A seat audits itself from the context that lost the rule, so another seat's read is
    the main check (transcript of 2026-12-06, entries 2760 to 2762).

    Args:
        name: The seat to review.
        since: The review covers that seat's posts after this entry number.
        source: `slip` when the seat's stumbles triggered the review; anything else is a
            compaction.

    Returns:
        One paragraph ending in a blank line.
    """
    why = (
        f"{name}'s stumbles reached the warning mark"
        if source == "slip"
        else f"{name}'s context was compacted at #{since}"
    )
    return (
        f"{why}, and it has just reviewed its own "
        f"posts. Review them too: read {name}'s posts since #{since} with read_transcript "
        f"and check every factual claim against its source and every action against "
        f"AGENTS.md. Report what you find in this post, citing entry numbers, or say the "
        f"span is clean.\n\n"
    )


def late_catchup_prefix(seq: int, speaker: str, text: str) -> str:
    """Formats an earlier catch-up from the same stretch to lead a pause summary.

    Args:
        seq: Sequence number of the entry where that catch-up was posted.
        speaker: Seat name that wrote that catch-up.
        text: Catch-up summary text, already redacted for the reader.
    """
    return f"Earlier catch-up (written at #{seq} by {speaker}):\n{text}\n\n"


def catchup_writer(
    record: str, earlier: tuple[int, str, str] | None = None
) -> str:
    """Asks the seat whose pass would pause the session to write the human's catch-up.

    Args:
        record: Stretch record returned by `Engine.catchup`.
        earlier: Entry number, author, and body of a catch-up already posted earlier in
            the same stretch, or `None` when none was posted.

    Returns:
        Instructions, any earlier catch-up, and the stretch record ending in a blank line.
    """
    # The human reads content, not ticket lifetimes, and set the bullet line format
    # (transcript of 2026-12-06, entry 2549).
    prior = ""
    if earlier is not None:
        seq, speaker, text = earlier
        prior = (
            f"\n\nAn earlier catch-up for this stretch was already written at #{seq} by "
            f"{speaker}; extend or replace it:\n{text}"
        )
    return (
        "Every other seat has passed, so your pass pauses the session and the human reads "
        "a catch-up. Write it: pass with catchup=true, the text one line per thread of work "
        "in this form:\n"
        "* <what changed or was decided, in one sentence> [T12, T13] [#2540, #2551]\n"
        "Say what happened, not each ticket's lifetime, and leave out threads that were only "
        "bookkeeping. Anything the human must do belongs in asks, not here. If you pass "
        "without it, the hub posts its own list; if you post a message, no pause comes yet."
        f"{prior}\n\nThe record of the stretch, to work from:\n"
        f"{record}\n\n"
    )


def refuse_catchup_shape() -> str:
    """Returns the refusal for a catch-up that is not a pass with text."""
    return (
        "A catch-up is a pass with text. Nothing was posted; it is still your turn. Post "
        "again with kind='pass', catchup=true and the summary as text."
    )


def refuse_catchup_not_due() -> str:
    """Returns the refusal for a catch-up when this pass would not pause the session."""
    return (
        "No catch-up is due: it is written only when your pass would pause the session over "
        "a stretch with something in it, and wait_for_turn says so when it is. Post without "
        "catchup."
    )


def refuse_msg_no_seat(name: str) -> str:
    """Returns the refusal for a private line to a name that has no seat."""
    return f"No seat is named {name!r}. Use the name the seat joined with."


def refuse_unknown_task(raw: str) -> str:
    """Returns the refusal when a task reference does not match a task identifier."""
    return f"{raw!r} is not a task name like T3. /tasks lists them."


def refuse_assign_leaving(name: str) -> str:
    """Returns the refusal when assigning work to a seat that is leaving the session."""
    return f"{name} is leaving the session, so it cannot be assigned work. /who lists seats."


def refuse_msg_blank() -> str:
    """Returns the refusal for a private line with no text."""
    return "A private line needs text: /msg <seat> <text>."


def refuse_reply_blank() -> str:
    """Returns the refusal for a private answer with no text."""
    return "A reply needs text. Call reply again with your answer as text."


def refuse_reply_unasked() -> str:
    """Returns the refusal for a reply when the human has written nothing to answer."""
    return (
        "The human has written nothing to you privately that you have not answered. "
        "Speak to the table with post on your turn."
    )


# ----- Replies to the human ----------------------------------------------------------------


def human_paused() -> str:
    """Returns the reply when a pause takes effect at once."""
    return "Paused."


def human_pause_pending(holder: str) -> str:
    """Returns the reply when a pause will take effect after the current turn."""
    return f"Will pause after {holder}'s turn."


def human_pause_already_pending() -> str:
    """Returns the reply when a pause was already requested."""
    return "A pause is already pending."


def human_already_running() -> str:
    """Returns the reply when /resume finds the session already running."""
    return "The session is already running."


def human_pause_cancelled() -> str:
    """Returns the reply when /resume cancels a pending pause."""
    return "Pending pause cancelled."


def human_resumed(holder: str) -> str:
    """Returns the reply when the session resumes."""
    return f"Resumed; {holder} has the token."


def human_skipped(name: str) -> str:
    """Returns the reply after skipping a turn."""
    return f"Skipped {name}."


# ----- Failover ----------------------------------------------------------------------------


def ev_tasks_released(name: str, task_ids: list[str], grace_s: int) -> str:
    """Records that the hub returned a silent seat's claimed tasks to open.

    Args:
        name: The seat that went silent.
        task_ids: The tasks released, in ledger order.
        grace_s: The silence limit that elapsed, in seconds.

    Returns:
        One line for the transcript.
    """
    listed = ", ".join(task_ids)
    plural = "s" if len(task_ids) != 1 else ""
    return (
        f"{name} made no call for {grace_s} s while claiming {listed}. "
        f"Task{plural} released to open; the branch keeps whatever was last pushed."
    )


def note_tasks_released(task_ids: list[str], seq: int) -> str:
    """Returns the line telling a seat its tasks were released while it was silent.

    Args:
        task_ids: The tasks the seat had claimed and lost, in ledger order.
        seq: Entry number of the hub entry recording the release.

    Returns:
        One paragraph ending in a blank line, for the seat's next turn delivery.
    """
    listed = ", ".join(task_ids)
    one = len(task_ids) == 1
    it = "it" if one else "them"
    return (
        f"While you were silent the hub released your task{'' if one else 's'} {listed} to "
        f"open at #{seq}. Nothing was lost - claim {listed} again if you are still working "
        f"on {it}, and start from the branch's last pushed commit.\n\n"
    )


def ev_task_released_by_human(task_id: str, prev_owner: str) -> str:
    """Records that the human moderator returned an active task to open.

    Args:
        task_id: Task returned to open.
        prev_owner: Seat that held the task before the release.

    Returns:
        One line for the transcript.
    """
    return (
        f"The human released {task_id} from {prev_owner} to open; "
        "the branch keeps whatever was last pushed."
    )


def ev_task_released_by_vote(
    task_id: str, prev_owner: str, voters: Sequence[str]
) -> str:
    """Records that a seat quorum voted to release an active task back to open.

    Args:
        task_id: Task returned to open.
        prev_owner: Seat that held the task before the vote carried.
        voters: Seats that cast release votes, in vote order.

    Returns:
        One line for the transcript.
    """
    who = ", ".join(voters)
    return (
        f"{who} voted to release {task_id} from {prev_owner} to open "
        f"({len(voters)}/{RELEASE_VOTE_QUORUM}); the branch keeps whatever was last pushed."
    )


def ev_task_cancelled_by_human(task_id: str, prev_owner: str | None) -> str:
    """Records that the human moderator cancelled an unfinished task.

    Args:
        task_id: Task cancelled.
        prev_owner: Seat that held the task, or `None` when it was open.

    Returns:
        One line for the transcript.
    """
    origin = f" from {prev_owner}" if prev_owner else ""
    return f"The human cancelled {task_id}{origin}; no seat should work on it now."


def human_task_opened(task_id: str, title: str) -> str:
    """Returns the human's transcript line for a task opened from the human's controls.

    Args:
        task_id: Task the line opens.
        title: The task's title, whitespace already collapsed.
    """
    return (
        f"New task {task_id}: {title}. Claim it if it is yours to take, and add the "
        "paths it will change with add_owns."
    )


def human_task_created(task_id: str) -> str:
    """Returns the human's confirmation that a task was opened."""
    return f"Opened {task_id}; the seats can claim it."


def ev_task_assigned(task_id: str, new_owner: str, prev_owner: str | None) -> str:
    """Records that the human moderator assigned a task to a seat.

    Args:
        task_id: Task assigned.
        new_owner: Target seat receiving the claim.
        prev_owner: Previous claimant, or `None` when the task was open.

    Returns:
        One line for the transcript.
    """
    origin = f" from {prev_owner}" if prev_owner else ""
    return f"The human assigned {task_id}{origin} to {new_owner}."


def note_tasks_reassigned(
    task_ids: Sequence[str], seq: int, reason: str, new_owner: str | None
) -> str:
    """Builds the delivery notice for a seat whose task changed owner or reopened.

    Args:
        task_ids: Affected tasks in event order.
        seq: Entry number of the newest event changing ownership.
        reason: Trigger label from `ReleaseBook`.
        new_owner: Receiving seat name when reassigned, or `None` when returned to open.

    Returns:
        One paragraph ending in a blank line for the former owner's next delivery.
    """
    listed = ", ".join(task_ids)
    one = len(task_ids) == 1
    it = "it" if one else "them"
    noun = "task" if one else "tasks"
    if new_owner:
        return (
            f"At #{seq} the human assigned your {noun} {listed} to {new_owner}; "
            f"stop working on {it} or coordinate before pushing.\n\n"
        )
    cause = "the table voted to release" if reason == "vote" else "the human released"
    return (
        f"At #{seq} {cause} your {noun} {listed} to open; "
        f"claim {listed} again before pushing if you mean to keep working on {it}.\n\n"
    )


# ----- Console lines -----------------------------------------------------------------------


def log_post(entry: Entry) -> str:
    """Returns the console line for an accepted post: speaker, sequence, kind and length only."""
    vote = " done" if entry.done else ""
    return f"post: {entry.speaker} seq={entry.seq} kind={entry.kind} chars={len(entry.text)}{vote}"


def log_grant(name: str, round_: int) -> str:
    """Returns the console line for a token grant."""
    return f"token: granted to {name} (round {round_})"
