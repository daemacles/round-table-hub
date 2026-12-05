"""Finds commit hashes quoted in a post that the hub's repository does not hold.

Seats posted hashes before reading them back: a tip quoted before its commit
existed and a merge commit that was never made (docs/notes/meta-log.md, row 33).
The hub cannot know what a seat meant to quote, but it can tell a seat that a
hash it quoted resolves to no commit, so the seat corrects it on its next turn.

The check only warns. A hash from another repository, or one not yet fetched,
is a false positive, and a warning in the poster's own reply costs nothing more
than one line (transcript entries 863 and 895).
"""

import re
import subprocess
from collections.abc import Callable
from pathlib import Path

# Longest one git call may take, in seconds, before that token is let through unchecked.
GIT_TIMEOUT_S = 10

# A fenced code block, from its opening fence to the matching closing fence or the end.
_FENCE = re.compile(r"^(```|~~~).*?(^\1[ \t]*$|\Z)", re.MULTILINE | re.DOTALL)
# An inline code span that holds nothing but 7 to 40 lowercase hex digits.
_HEX_SPAN = re.compile(r"`([0-9a-f]{7,40})`")

# Reports whether a token names a commit; injected so the scan stays free of git.
CommitExists = Callable[[str], bool]


def quoted_hashes(text: str) -> list[str]:
    """Returns the hex tokens a post quotes as inline code, outside fenced blocks.

    Only spans with at least one letter count, so a quoted number such as a date
    or a count is not taken for a hash; that skips the few short hashes that are
    all digits, which the warning can afford to miss.

    Args:
        text: The post's Markdown.

    Returns:
        Each distinct token once, in the order it first appears.
    """
    outside = _FENCE.sub("", text)
    seen: dict[str, None] = {}
    for token in _HEX_SPAN.findall(outside):
        if any(c in "abcdef" for c in token):
            seen.setdefault(token)
    return list(seen)


def unresolved_hashes(text: str, exists: CommitExists) -> list[str]:
    """Returns the hashes a post quotes that name no commit, in the order quoted.

    Args:
        text: The post's Markdown.
        exists: Says whether a token names a commit in the hub's repository.
    """
    return [token for token in quoted_hashes(text) if not exists(token)]


def commit_checker(repo: Path) -> CommitExists:
    """Returns a check that a token names a commit in a git repository.

    Args:
        repo: The repository to look in, normally the one land.sh merges into.

    Returns:
        A check that is true when the token resolves to a commit. It is also true
        when git cannot be run or does not answer in time, so a broken check never
        produces a warning.
    """

    def exists(token: str) -> bool:
        try:
            done = subprocess.run(
                ["git", "-C", str(repo), "cat-file", "-e", f"{token}^{{commit}}"],
                capture_output=True,
                timeout=GIT_TIMEOUT_S,
                check=False,
            )
        except OSError, subprocess.TimeoutExpired:
            return True
        return done.returncode == 0

    return exists
