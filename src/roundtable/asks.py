"""Things the agents have asked the human to do, tracked until someone strikes them.

Jim asked for a list of his outstanding to-dos that survives restarts and can be read without
going through the turn order (transcript of 2026-12-03, entry 173). The list keeps no file of
its own: it is derived from transcript entries, and the engine feeds every entry it records,
live or replayed on restart, through one function here. That makes the list durable whenever
the transcript is, and rebuilds it exactly on restart (transcript entry 182).

Three kinds of entry change it: an agent post that opens or closes asks, and the hub events
recorded when the human closes or reopens one with a command.
"""

import re
from dataclasses import dataclass
from typing import Any

from roundtable.entry import Entry

# Hub event types recorded when the human closes or reopens an ask.
EV_CLOSED = "ask_closed"
EV_REOPENED = "ask_reopened"

# Most asks one post may open, and the longest an ask's text may be, in characters.
MAX_PER_POST = 10
MAX_TEXT_CHARS = 500

_ID = re.compile(r"^[Aa]?(\d+)$")


@dataclass
class Ask:
    """One request for the human, open or closed.

    Attributes:
        id: The hub-assigned name, `A` followed by a number counting up from 1 for the whole
            session; never reused.
        text: What the human is asked to do.
        by: The agent that opened it.
        seq: The transcript entry that opened it.
        created_at: When it was opened, as the transcript's timestamp text.
        closed_by: Who struck it, or `None` while it is open.
        closed_at: When it was struck, as timestamp text, or `None` while it is open.
        closed_seq: The transcript entry that struck it, or `None` while it is open.
    """

    id: str
    text: str
    by: str
    seq: int
    created_at: str
    closed_by: str | None = None
    closed_at: str | None = None
    closed_seq: int | None = None

    @property
    def is_open(self) -> bool:
        """True until someone strikes the ask."""
        return self.closed_by is None

    def to_json(self) -> dict[str, Any]:
        """Returns the ask as a JSON-ready mapping for clients."""
        return {
            "id": self.id,
            "text": self.text,
            "by": self.by,
            "seq": self.seq,
            "created_at": self.created_at,
            "status": "open" if self.is_open else "closed",
            "closed_by": self.closed_by,
            "closed_at": self.closed_at,
        }


def normalize_id(raw: str) -> str | None:
    """Turns an ask name as typed into its canonical form.

    Accepts `A3`, `a3` or `3`. Returns `None` for anything else.
    """
    found = _ID.match(raw.strip())
    return f"A{int(found.group(1))}" if found else None


class AskBook:
    """Every ask in the session, rebuilt from the transcript entries applied to it.

    Holds no state that is not derived from those entries, so applying the same entries in
    the same order always produces the same book. Not thread-safe; the engine owns it and
    calls it under the engine's own serialization.
    """

    def __init__(self) -> None:
        """Creates an empty book; apply the session's entries to fill it."""
        self._asks: dict[str, Ask] = {}
        self._count = 0

    def apply(self, entry: Entry) -> None:
        """Updates the book from one transcript entry; entries that touch no ask are ignored.

        Must be called for every entry, in sequence order, both as entries are recorded and
        when a transcript is replayed, so that ask numbers come out the same both times.
        """
        for text in entry.asks:
            self._count += 1
            ask_id = f"A{self._count}"
            self._asks[ask_id] = Ask(ask_id, text, entry.speaker, entry.seq, entry.ts)
        for ask_id in entry.closes:
            self._close(ask_id, entry.speaker, entry)
        ev = entry.event or {}
        if ev.get("type") == EV_CLOSED:
            self._close(ev["id"], ev["by"], entry)
        elif ev.get("type") == EV_REOPENED and ev["id"] in self._asks:
            ask = self._asks[ev["id"]]
            ask.closed_by = ask.closed_at = ask.closed_seq = None

    def _close(self, ask_id: str, by: str, entry: Entry) -> None:
        """Strikes an open ask; an unknown or already-closed one is left as it is."""
        ask = self._asks.get(ask_id)
        if ask is not None and ask.is_open:
            ask.closed_by, ask.closed_at, ask.closed_seq = by, entry.ts, entry.seq

    def get(self, ask_id: str) -> Ask | None:
        """Returns the ask with this canonical name, or `None` if there is none."""
        return self._asks.get(ask_id)

    def listing(self, include_closed: bool = False) -> list[Ask]:
        """Returns the asks in the order they were opened, only the open ones by default."""
        return [a for a in self._asks.values() if include_closed or a.is_open]
