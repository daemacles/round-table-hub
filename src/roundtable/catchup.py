"""The record of what happened since the session last paused, behind the human's catch-up.

The human skims the transcript to keep up with several seats and asked for a summary at each
pause (transcript of 2026-12-06, entry 2438). The first one was built from the record alone
(entries 2441 to 2444), but a list of ticket lifetimes is bookkeeping, and the human asked
for content (entry 2549). So the seat whose pass would bring on the pause now writes the
catch-up, given this record to work from; the engine posts the record itself only when that
seat passes without writing one. The human can ask for the record at any time with
`/catchup`.

Everything here is a pure function of the transcript, the task ledger and the asks list.
"""

import re
from collections import Counter
from collections.abc import Mapping, Sequence

from roundtable import messages
from roundtable import tasks as tasks_mod
from roundtable.asks import Ask
from roundtable.entry import Entry, Kind
from roundtable.tasks import Task

# The hub event type of a pause and of a turn timeout, as the engine records them.
_PAUSE = "pause"
_TIMEOUT = "timeout"

# One quoted post in the address list, as `addressed` writes it: its entry number.
_ADDRESS_LINE = re.compile(r"^- #(\d+) ", re.MULTILINE)

# How much of a human line the summary quotes before cutting it short, in characters.
_QUOTE_CHARS = 140

# Task states that are finished and so no longer listed as open.
_FINISHED = (tasks_mod.MERGED, tasks_mod.CANCELLED)

# Transient heads-down pause reasons that do not end a catch-up stretch.
_TRANSIENT_PAUSES = (
    messages.reason_all_heads_down(),
    messages.reason_waiting_for_auto_heads_down(),
    messages.reason_waiting_for_heads_down(),
)


def _is_settled_pause(entry: Entry) -> bool:
    """Reports whether one transcript entry marks a settled session pause."""
    event = entry.event or {}
    return (
        entry.kind is Kind.SYSTEM
        and event.get("type") == _PAUSE
        and event.get("reason") not in _TRANSIENT_PAUSES
    )


def last_pause_seq(entries: Sequence[Entry], before_seq: int | None = None) -> int:
    """Returns the sequence number of the latest settled pause, or zero when none exists.

    Args:
        entries: The whole transcript, oldest first.
        before_seq: Exclusive upper bound on entry numbers, or empty for the full list.

    Returns:
        The sequence number of the matching pause, or zero when none matches.
    """
    for entry in reversed(entries):
        if before_seq is not None and entry.seq >= before_seq:
            continue
        if _is_settled_pause(entry):
            return entry.seq
    return 0


def span(entries: Sequence[Entry]) -> Sequence[Entry]:
    """Returns the entries the next catch-up covers: those since the last non-transient pause.

    Transient heads-down pauses resume work once a seat finishes, so they stay inside the
    running stretch. The span starts after the last pause of another kind that came before
    the latest post or pass, so a catch-up made right after a settled pause covers the
    stretch that pause closed, and one asked for mid-session covers the stretch still running.

    Args:
        entries: The whole transcript, oldest first.

    Returns:
        A slice of `entries`; empty when no seat or human has spoken.
    """
    last_spoken = next(
        (
            i
            for i in range(len(entries) - 1, -1, -1)
            if entries[i].kind is not Kind.SYSTEM
        ),
        None,
    )
    if last_spoken is None:
        return entries[:0]
    start = 0
    for i in range(last_spoken - 1, -1, -1):
        if _is_settled_pause(entries[i]):
            start = i + 1
            break
    return entries[start:]


def render(
    entries: Sequence[Entry], tasks: Sequence[Task], asks: Sequence[Ask], human: str
) -> str | None:
    """Writes the catch-up for one span of the transcript.

    Args:
        entries: The span to summarise, as `span` returns it.
        tasks: Every task in the ledger, finished ones included.
        asks: Every request to the human, struck ones included.
        human: The human's speaker name, whose lines are quoted.

    Returns:
        The summary text, or `None` when the span holds no message and no ledger or ask
        change: a stretch of bare passes has nothing to report, and an empty summary teaches
        readers to skip it. A pass can carry a merge mark, so ledger changes count
        (transcript of 2026-12-06, entry 2554).
    """
    if not any(_eventful(e) for e in entries):
        return None
    first, last = entries[0].seq, entries[-1].seq

    def inside(seq: int | None) -> bool:
        return seq is not None and first <= seq <= last

    lines = [f"Since the last pause (#{first}-#{last}):"]
    merged = [
        t for t in tasks if t.status == tasks_mod.MERGED and inside(t.updated_seq)
    ]
    if merged:
        lines.append("- Merged: " + "; ".join(_task(t) for t in merged))
    # A task opened and merged in the same stretch is listed once, as merged (#2528).
    opened = [t for t in tasks if inside(t.seq) and t not in merged]
    if opened:
        lines.append("- Opened: " + "; ".join(_task(t) for t in opened))
    still_open = [t for t in tasks if t.status not in _FINISHED]
    lines.append(
        "- Open now: " + ("; ".join(_open_task(t) for t in still_open) or "none")
    )
    timeouts = Counter(
        (e.event or {}).get("name")
        for e in entries
        if e.kind is Kind.SYSTEM and (e.event or {}).get("type") == _TIMEOUT
    )
    if timeouts:
        lines.append(
            "- Turn timeouts: "
            + ", ".join(f"{name} x{count}" for name, count in sorted(timeouts.items()))
        )
    struck = [a for a in asks if inside(a.closed_seq)]
    if struck:
        lines.append("- Asks struck: " + ", ".join(a.id for a in struck))
    # The human reads the asks themselves in their own list, so the summary only says
    # whether any wait, without their texts or names (transcript of 2026-12-06, entry 2742).
    if any(a.closed_seq is None for a in asks):
        lines.append("- You have open asks")
    said = [e for e in entries if e.speaker == human and e.kind is Kind.MESSAGE]
    for e in said:
        lines.append(f"- You at #{e.seq}: {_quote(e.text)}")
    section = addressed(entries, human)
    if section is not None:
        lines.append(section)
    return "\n".join(lines)


def addressed(entries: Sequence[Entry], human: str) -> str | None:
    """Lists the posts in a span that call on the human by name.

    The human missed a request made in prose because nothing surfaced it (transcript of
    2026-12-06, entries 2622 and 2630). This list is built from the mentions the hub records,
    so no seat has to remember to file an ask for it to be seen.

    Args:
        entries: The span, as `span` returns it.
        human: The human's speaker name.

    Returns:
        A heading line and one line per post, or `None` when no post in the span mentions
        the human.
    """
    calls = [
        e
        for e in entries
        if e.kind is not Kind.SYSTEM
        and e.speaker != human
        and any(m.get("name") == human for m in e.mentions)
    ]
    if not calls:
        return None
    return "Addressed to you:\n" + "\n".join(
        f"- #{e.seq} {e.speaker}: {_quote(e.text)}" for e in calls
    )


def quoted_seqs(text: str) -> set[int]:
    """Returns the entry numbers a rendered record quotes in its address lines.

    Args:
        text: A record as `render` or `addressed` wrote it.
    """
    return {int(seq) for seq in _ADDRESS_LINE.findall(text)}


def withhold(
    text: str, pointers: Mapping[int, str], titles: Sequence[tuple[Task, str]]
) -> str:
    """Rewrites a rendered record for a reader who must not see some of what it holds.

    Args:
        text: A record as `render` or `addressed` wrote it.
        pointers: For each quoted entry number to withhold, the stand-in text the
            reader's delivery shows for that entry; it is quoted in the original's place.
        titles: Each task whose title is withheld, with the stand-in title to show.

    Returns:
        The record with each withheld address line quoting its stand-in and each
        withheld task named by its stand-in title; everything else as written.
    """
    lines = []
    for line in text.split("\n"):
        match = _ADDRESS_LINE.match(line)
        if match and int(match.group(1)) in pointers:
            head = line[: match.end()]
            speaker = line[match.end() :].split(":", 1)[0]
            line = f"{head}{speaker}: {_quote(pointers[int(match.group(1))])}"
        lines.append(line)
    out = "\n".join(lines)
    for task, stand_in in titles:
        out = out.replace(_task(task), f"{task.id} {stand_in} ({task.by})")
    return out


def _eventful(entry: Entry) -> bool:
    """Says whether an entry is worth a catch-up: speech, or a ledger or ask change."""
    if entry.kind is Kind.MESSAGE:
        return True
    return bool(entry.asks or entry.closes or entry.tasks or entry.task_updates)


def _task(task: Task) -> str:
    """Names a task by id, title and the seat that opened it."""
    return f"{task.id} {task.title} ({task.by})"


def _open_task(task: Task) -> str:
    """Names an unfinished task by id, state and who holds it."""
    holder = f" by {task.claimed_by}" if task.claimed_by else ""
    return f"{task.id} {task.status}{holder}"


def _quote(text: str) -> str:
    """Returns the first line of a human message, cut to the quoting length."""
    line = text.strip().splitlines()[0] if text.strip() else ""
    return line if len(line) <= _QUOTE_CHARS else line[: _QUOTE_CHARS - 3] + "..."
