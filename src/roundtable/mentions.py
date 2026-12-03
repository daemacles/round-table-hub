"""Finding `@` mentions of participants in a post, so readers can be pointed at what concerns them.

A mention is `@` followed by a handle: a seat number such as `@1`, counted in roster order, or a
participant name such as `@Claude`, matched without regard to case. The human counts as a
participant. Handles that name nobody are not mentions and stay plain text.

Mentions are resolved when an entry is created and stored with it, because seat numbers change
when an agent leaves (docs/WEB_UI.md, Mentions).
"""

import re

# `@` at the start of the text or after a character that cannot be part of a word or address,
# so `a@b.com` is not a mention.
_MENTION = re.compile(r"(?<![\w@.])@([A-Za-z0-9_-]+)")

# Fenced blocks first, then inline spans: text quoted as code is an example, not a call-out.
_CODE = re.compile(r"```.*?(?:```|$)|`[^`\n]*`", re.DOTALL)

# A seat number counts from 1 with no leading zero, so `@0` and `@01` stay plain text.
_SEAT_NUMBER = re.compile(r"[1-9][0-9]*")


def resolve(text: str, seats: list[str], human: str) -> list[dict[str, str]]:
    """Lists the mentions in a text that name a participant.

    Args:
        text: The post to scan. Handles inside Markdown code, fenced or inline, are ignored.
        seats: Agent names in roster order; `@1` is the first.
        human: The human's name, which may also be mentioned.

    Returns:
        One `{"token", "name"}` mapping per distinct handle that names someone, in order of first
        appearance. `token` is the text exactly as written, `@` included; `name` is the
        participant's name as the roster spells it. Empty when nothing resolves.
    """
    by_name = {name.lower(): name for name in [*seats, human]}
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    prose = _CODE.sub(" ", text)
    for match in _MENTION.finditer(prose):
        handle = match.group(1)
        if handle.isdigit():
            if not _SEAT_NUMBER.fullmatch(handle):
                continue
            index = int(handle)
            name = seats[index - 1] if 1 <= index <= len(seats) else None
        else:
            name = by_name.get(handle.lower())
        token = match.group(0)
        if name is not None and token not in seen:
            seen.add(token)
            found.append({"token": token, "name": name})
    return found
