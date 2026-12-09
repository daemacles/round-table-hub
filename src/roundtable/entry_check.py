"""Finds entry numbers a post cites that the transcript could not hold yet.

A seat drafted a reply to entries nobody had posted - an approval, a landing and
a task, all phrased as the plausible next turn - and only a fresh read before
`post` stopped it (docs/notes/context-slips.md, row 15). The hub cannot tell a
seat its memory is wrong, but an entry's number is given when the entry is
accepted, so a citation at or above the citing post's own number names an entry
that did not exist as the post was written, and the hub can say so in the
poster's own reply (transcript entries 1032 and 1033).

The check only warns, like the hash check beside it: a warning costs the poster
one line, and a seat that cites a future number for a reason the check cannot
see - a planned entry it is about to open, say - is wrong in a way a refusal
would not settle either.
"""

import re

# A fenced code block, from its opening fence to the matching closing fence or the
# end. The scan mirrors hash_check's; the pattern lives twice because the two
# checks read inline code in opposite ways and sharing one mask would hide that.
_FENCE = re.compile(r"^(```|~~~).*?(^\1[ \t]*$|\Z)", re.MULTILINE | re.DOTALL)
# An inline code span whose whole content is a number introduced by a hash. This
# table cites entries in backticks - of citations posted since entry 900, all but a
# handful of each seat's are backticked (transcript entry 1041) - so a bare `#1032`
# is a citation, unwrapped to prose below, while a span holding anything else is
# code or an example and stays quiet. A lone `#99999` written as an example does
# cost one false warning line, which is the agreed price (entry 1041).
_ENTRY_SPAN = re.compile(r"`+(#\d+)`+")
# An inline code span whose whole content is an earlier-session citation (`prev#N`).
_PREV_SPAN = re.compile(r"`+(prev#\d+)`+", re.IGNORECASE)
# An inline code span: whatever sits between matching runs of backticks on a line.
_CODE_SPAN = re.compile(r"(`+).+?\1")
# A URL, whose trailing fragment such as example.com/page#12 is not a citation.
_URL = re.compile(r"https?://\S+")
# A citation: a number introduced by a hash, as `#1032` names entry 1032. The guards
# keep out `issue#1234` and a CSS colour like `#1234ab`, which mean other things
# (transcript entry 1042).
_CITATION = re.compile(r"(?<![A-Za-z0-9_])#(\d+)(?![A-Za-z0-9_])")
# A citation to the linked earlier session, as `prev#1032` names entry 1032 there.
_PREV_CITATION = re.compile(
    r"(?<![A-Za-z0-9_])prev#(\d+)(?![A-Za-z0-9_])", re.IGNORECASE
)


def _outside_code(text: str, span_re: re.Pattern[str]) -> str:
    """Strips fences, URLs, and multi-token code spans while unwrapping cited code spans.

    Args:
        text: Post Markdown source to scan.
        span_re: Pattern matching an inline code span that holds only a citation.

    Returns:
        Prose text safe to scan for citation tokens.
    """
    outside = _URL.sub(" ", _FENCE.sub(" ", text))
    return _CODE_SPAN.sub(" ", span_re.sub(r"\1", outside))


def cited_entries(text: str) -> list[int]:
    """Returns the entry numbers a post cites, in prose and in bare code spans.

    Args:
        text: The post's Markdown.

    Returns:
        Each distinct number once, in the order it first appears.
    """
    outside = _outside_code(text, _ENTRY_SPAN)
    seen: dict[int, None] = {}
    for token in _CITATION.findall(outside):
        seen.setdefault(int(token))
    return list(seen)


def future_entries(text: str, seq: int) -> list[int]:
    """Returns the entry numbers a post cites that cannot exist as it was written.

    Args:
        text: The post's Markdown.
        seq: The entry number the post was given. A citation of this number or a
            higher one is future: the post itself was not in the transcript while
            it was being drafted.

    Returns:
        Each distinct future number once, in the order it first appears.
    """
    return [n for n in cited_entries(text) if n >= seq]


def cited_previous_entries(text: str) -> list[int]:
    """Returns the earlier-session entry numbers a post cites as `prev#N`.

    Args:
        text: The post's Markdown.

    Returns:
        Each distinct number once, in the order it first appears.
    """
    outside = _outside_code(text, _PREV_SPAN)
    seen: dict[int, None] = {}
    for token in _PREV_CITATION.findall(outside):
        seen.setdefault(int(token))
    return list(seen)


def invalid_previous_entries(text: str, last_seq: int | None) -> list[int]:
    """Returns cited `prev#N` numbers that fall outside the linked earlier session.

    Args:
        text: The post's Markdown.
        last_seq: Highest entry number in the linked earlier session, or `None` when
            this session follows no earlier one.

    Returns:
        Each distinct out-of-range citation number once, in order of first appearance.
    """
    cited = cited_previous_entries(text)
    if last_seq is None:
        return cited
    return [n for n in cited if n < 1 or n > last_seq]
