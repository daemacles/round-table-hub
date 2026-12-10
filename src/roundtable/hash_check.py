"""Finds commit hashes quoted in a post that no ref of the hub's repository reaches.

Seats posted hashes before reading them back: a tip quoted before its commit
existed and a merge commit that was never made (docs/notes/meta-log.md, row 33).
The hub cannot know what a seat meant to quote, but it can tell a seat that a
hash it quoted names no commit it can reach, so the seat corrects it on its next
turn.

The check only warns. A hash from another repository, or one not yet fetched,
is a false positive, and a warning in the poster's own reply costs nothing more
than one line (transcript entries 863 and 895).

A citation qualified by repository is not a false positive but never read as a
hash at all. The span pattern takes a code span that is nothing but hex, so
`dexiotites@75fa8a8` is left alone: the claim is about a repository the hub
cannot reach, and the seat has said so already. The reply names that spelling,
because a warning that leaves the remedy to be guessed sends a seat off to
change the checker instead (entries 1848 and 1851, where both happened).

A hash that names a tree is not a false claim either. A test receipt is keyed by
a tree, not a commit (`scripts/receipts.py`), and seats quote it when they report
what a landing skipped (entries 6928 and 6945). Nobody fetches or checks out a
tree by itself, so the reachability rule for commits does not apply to it.

Negating a hash immediately after `not` or `not commit` is ignored when scanning
claims, so correcting a mistaken hash does not draw a second warning.
"""

import re
import subprocess
from collections.abc import Callable
from pathlib import Path

# Longest one git call may take, in seconds, before that token is let through unchecked.
GIT_TIMEOUT_S = 10

# A fenced code block, from its opening fence to the matching closing fence or the end. CommonMark
# lets a fence sit up to three spaces in, and posts indent examples inside list items and under
# headings, so an anchored fence let a hash inside an indented example read as a claim (entry 1851).
# A four-space indented block is code too, and is deliberately not masked: telling a code block from
# a list continuation needs a markdown parser, and a guard that silently skipped real claims inside
# list items would fail the one way nobody notices.
_FENCE = re.compile(r"^ {0,3}(```|~~~).*?(?:^ {0,3}\1[ \t]*$|\Z)", re.MULTILINE | re.DOTALL)
# An inline code span that holds nothing but 7 to 40 lowercase hex digits.
_HEX_SPAN = re.compile(r"`([0-9a-f]{7,40})`")
# Immediate negation phrasing before a quoted hash, used when correcting a wrong citation.
_CORRECTION_PREFIX = re.compile(r"\bnot(?:\s+commit)?\s+$", re.IGNORECASE)

# Reports whether a ref reaches a token as a commit; injected so the scan is free of git.
CommitExists = Callable[[str], bool]


def quoted_hashes(text: str) -> list[str]:
    """Returns the hex tokens quoted affirmatively as inline code outside fenced blocks.

    Only spans with at least one letter count, so a quoted number such as a date
    or a count is not taken for a hash; that skips the few short hashes that are
    all digits, which the warning can afford to miss. A span immediately preceded
    by `not` or `not commit` is ignored so correcting a wrong hash does not trigger a
    repeat warning.

    Args:
        text: The post's Markdown.

    Returns:
        Each distinct affirmatively quoted token once, in first-seen order.
    """
    outside = _FENCE.sub("", text)
    seen: dict[str, None] = {}
    for match in _HEX_SPAN.finditer(outside):
        token = match.group(1)
        if _CORRECTION_PREFIX.search(outside[: match.start()]):
            continue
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
    """Returns a check that some ref of a git repository reaches a token as a commit.

    Existing is not enough. A rebase or an amended branch leaves its old tip as a
    perfectly good commit object that no ref reaches, and a reader cannot fetch
    such a hash or read it in `git log` (transcript entry 934, where the phantom
    review of entry 845 quoted exactly one). So the check asks for a branch or a
    tag that contains the commit, which is what makes a quoted hash useful.

    Args:
        repo: The repository to look in, normally the one land.sh merges into.

    Returns:
        A check that is true when a branch, remote branch or tag holds the commit, or
        when the token names a tree, such as a receipt's key. It is also true when git cannot be run, does not answer in time, or refuses the
        ref walk, so a broken check never produces a warning.
    """

    def exists(token: str) -> bool:
        try:
            held = subprocess.run(
                ["git", "-C", str(repo), "cat-file", "-e", f"{token}^{{commit}}"],
                capture_output=True,
                timeout=GIT_TIMEOUT_S,
                check=False,
            )
            if held.returncode != 0:
                return _is_tree(repo, token)
            # One ref is enough to answer, hence --count=1, and the three namespaces
            # cover what a seat can fetch: a branch, a remote branch, or a tag, which
            # is how a release commit stays reachable with no branch on it.
            reaching = subprocess.run(
                [
                    "git",
                    "-C",
                    str(repo),
                    "for-each-ref",
                    f"--contains={token}",
                    "--count=1",
                    "refs/heads",
                    "refs/remotes",
                    "refs/tags",
                ],
                capture_output=True,
                text=True,
                timeout=GIT_TIMEOUT_S,
                check=False,
            )
        except OSError, subprocess.TimeoutExpired:
            return True
        # git refuses a token it cannot read with an empty answer and a non-zero exit,
        # which is no evidence at all, so it is treated like a git that cannot run.
        if reaching.returncode != 0:
            return True
        return bool(reaching.stdout.strip())

    return exists


def _is_tree(repo: Path, token: str) -> bool:
    """Says whether a token names a tree object in a repository.

    Args:
        repo: The repository to look in.
        token: A quoted hex token, 7 to 40 digits.

    Returns:
        True when git reads the token as a tree. False when it reads it as anything
        else or not at all; true as well when git cannot be run or does not answer in
        time, matching `commit_checker`, so a broken check never produces a warning.
    """
    try:
        kind = subprocess.run(
            ["git", "-C", str(repo), "cat-file", "-t", token],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_S,
            check=False,
        )
    except OSError, subprocess.TimeoutExpired:
        return True
    return kind.returncode == 0 and kind.stdout.strip() == "tree"
