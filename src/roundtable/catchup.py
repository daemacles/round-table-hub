"""The catch-up: a fixed summary of what happened since the session last paused.

The human skims the transcript to keep up with several seats and asked for a summary at each
pause (transcript of 2026-12-06, entry 2438). The seats agreed it should be built from the
record, not written by a seat, so it costs no seat any context and cannot misreport (entries
2441 to 2444). The engine records one when every seat has passed, and the human can ask for
one at any time with `/catchup`.

Everything here is a pure function of the transcript, the task ledger and the asks list.
"""

from collections import Counter
from collections.abc import Sequence

from roundtable import tasks as tasks_mod
from roundtable.asks import Ask
from roundtable.entry import Entry, Kind
from roundtable.tasks import Task

# The hub event type of a pause and of a turn timeout, as the engine records them.
_PAUSE = "pause"
_TIMEOUT = "timeout"

# How much of a human line the summary quotes before cutting it short, in characters.
_QUOTE_CHARS = 140

# Task states that are finished and so no longer listed as open.
_FINISHED = (tasks_mod.MERGED, tasks_mod.CANCELLED)


def span(entries: Sequence[Entry]) -> Sequence[Entry]:
    """Returns the entries the next catch-up covers: those since the session last paused.

    The span starts after the last pause that came before the latest post or pass, so a
    catch-up made right after a pause covers the stretch that pause closed, and one asked for
    mid-session covers the stretch still running.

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
        event = entries[i].event or {}
        if entries[i].kind is Kind.SYSTEM and event.get("type") == _PAUSE:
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
        The summary text, or `None` when nobody posted a message in the span: a stretch of
        passes alone has nothing to report, and an empty summary teaches readers to skip it.
    """
    if not any(e.kind is Kind.MESSAGE for e in entries):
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
    asked = [a for a in asks if inside(a.seq)]
    if asked:
        lines.append("- New asks: " + "; ".join(f"{a.id} {a.text}" for a in asked))
    struck = [a for a in asks if inside(a.closed_seq)]
    if struck:
        lines.append("- Asks struck: " + ", ".join(a.id for a in struck))
    waiting = [a.id for a in asks if a.closed_seq is None]
    lines.append("- Asks waiting on you: " + (", ".join(waiting) or "none"))
    said = [e for e in entries if e.speaker == human and e.kind is Kind.MESSAGE]
    for e in said:
        lines.append(f"- You at #{e.seq}: {_quote(e.text)}")
    return "\n".join(lines)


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
