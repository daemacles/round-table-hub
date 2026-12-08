"""One transcript entry: the unit every participant sees and the transcript file stores.

The engine creates entries, the transcript writer stores one per line as JSON, and the MCP and
human interfaces hand them to participants. The file format is fixed by the JSON Schema shipped
beside this module, `schema/entry.schema.json`; a line written by `to_json` always conforms.

System entries carry an optional `event` object with the structured facts behind their text,
such as who joined or which limit changed, so a restarted hub can rebuild its state without
parsing prose.
"""

import datetime
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

# The speaker name the hub uses for its own system events.
HUB = "hub"


class Kind(StrEnum):
    """What an entry is: speech, a deliberate pass, or a hub event."""

    MESSAGE = "message"
    PASS = "pass"
    SYSTEM = "system"


@dataclass(frozen=True)
class Entry:
    """One immutable line of the transcript.

    Attributes:
        seq: Position in the transcript, from 1 with no gaps.
        ts: When the hub accepted the entry, as ISO 8601 UTC text.
        speaker: A participant's name, or the hub's name for system events.
        kind: Speech, pass, or system event.
        text: The content. May be empty only for a pass.
        round: The round the entry belongs to; zero before the session starts.
        done: The speaker's vote that the goal is met. Always false for system events.
        event: For system events only, the structured facts behind the text; `None` otherwise.
            Its `type` key names the event, for example `join` or `set`.
        mentions: For speech and passes, each `@` handle in the text that named a participant
            when the entry was made, as `{"token", "name"}` mappings; empty otherwise.
        asks: For speech and passes, the texts of requests to the human that the post opens,
            in order; the hub numbers them as it records them. Empty otherwise.
        closes: For speech and passes, the names of open requests to the human that the post
            strikes. Empty otherwise.
        tasks: For speech and passes, the units of work the post opens, each a mapping with
            `title`, `owns` and `needs`; the hub numbers them as it records them. Empty
            otherwise.
        task_updates: For speech and passes, the changes the post makes to tasks, each a
            mapping with `id` and the fields it changes. Empty otherwise.
        to: For a private line, the one participant it is for: a seat the human wrote to
            with `/msg`, or the human a seat answered with `reply`. Only that participant
            and the speaker are sent it, and it takes no part in turns, votes or the
            ledger. `None` for every entry the whole table sees.
        catchup: True for a pass that carries the catch-up a seat wrote for the human at
            the pause it brings on; false otherwise.
        review: True for a post or pass made on a turn the hub had asked to carry a
            compaction or slip review, of the speaker's own posts or another seat's;
            false otherwise, including for every entry written before the hub recorded it.
    """

    seq: int
    ts: str
    speaker: str
    kind: Kind
    text: str
    round: int
    done: bool = False
    event: dict[str, Any] | None = None
    mentions: tuple[dict[str, str], ...] = ()
    asks: tuple[str, ...] = ()
    closes: tuple[str, ...] = ()
    tasks: tuple[dict[str, Any], ...] = ()
    task_updates: tuple[dict[str, Any], ...] = ()
    to: str | None = None
    catchup: bool = False
    review: bool = False

    def visible_to(self, name: str) -> bool:
        """Says whether a participant is sent this entry.

        Args:
            name: A seat's name or the human's.
        """
        return self.to is None or name in (self.to, self.speaker)

    def to_json(self) -> dict[str, Any]:
        """Returns the entry as a JSON-ready mapping in the transcript file's format."""
        out: dict[str, Any] = {
            "seq": self.seq,
            "ts": self.ts,
            "speaker": self.speaker,
            "kind": str(self.kind),
            "text": self.text,
            "round": self.round,
            "done": self.done,
        }
        if self.event is not None:
            out["event"] = self.event
        if self.mentions:
            out["mentions"] = list(self.mentions)
        if self.asks:
            out["asks"] = list(self.asks)
        if self.closes:
            out["closes"] = list(self.closes)
        if self.tasks:
            out["tasks"] = list(self.tasks)
        if self.task_updates:
            out["task_updates"] = list(self.task_updates)
        if self.to is not None:
            out["to"] = self.to
        if self.catchup:
            out["catchup"] = True
        if self.review:
            out["review"] = True
        return out

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Entry:
        """Builds an entry from one parsed transcript line.

        Args:
            data: The mapping read from one line of a transcript file.

        Raises:
            KeyError: A required field is missing.
            ValueError: The kind is not one of the known kinds.
        """
        return cls(
            seq=int(data["seq"]),
            ts=str(data["ts"]),
            speaker=str(data["speaker"]),
            kind=Kind(data["kind"]),
            text=str(data["text"]),
            round=int(data["round"]),
            done=bool(data["done"]),
            event=data.get("event"),
            mentions=tuple(data.get("mentions", ())),
            asks=tuple(data.get("asks", ())),
            closes=tuple(data.get("closes", ())),
            tasks=tuple(data.get("tasks", ())),
            task_updates=tuple(data.get("task_updates", ())),
            to=data.get("to"),
            catchup=bool(data.get("catchup", False)),
            review=bool(data.get("review", False)),
        )


def format_ts(epoch_s: float) -> str:
    """Formats a time as the transcript's timestamp text.

    Args:
        epoch_s: Seconds since the Unix epoch.

    Returns:
        ISO 8601 UTC text with millisecond precision and a `Z` suffix.
    """
    moment = datetime.datetime.fromtimestamp(epoch_s, datetime.UTC)
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")
