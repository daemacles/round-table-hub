"""Checks post citations of repository paths and commit credit claims against git.

Seats have cited file paths that no longer exist on the main branch and credited a
commit to the git author instead of the contributor named in its commit trailers. This
module parses cited paths and credit clauses outside fenced blocks and double-quoted
examples, then answers both questions read-only against the hub repository.

Both checks stay silent when no repository is configured or when git cannot answer in
time, so an unavailable check never warns on a clean post.
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

# Longest one git call may take, in seconds, before that question falls back open.
GIT_TIMEOUT_S = 10

# Trailer keys naming who opened, wrote, or reviewed a commit; git Author is ignored.
TRAILER_KEYS = frozenset({"implemented-by", "co-authored-by", "reviewed-by", "task-opened-by"})

_CODE_FENCE = re.compile(r"^ {0,3}(```|~~~).*?(?:^ {0,3}\1[ \t]*$|\Z)", re.MULTILINE | re.DOTALL)
_DOUBLE_QUOTED = re.compile(r'"[^"\n]*"')
_CLAUSE_SPLIT = re.compile(r"[\n.!?;]+")

_PATH_SPAN = re.compile(
    r"`((?:src|tests|scripts|docs|requests)/[A-Za-z0-9_./-]+\.[A-Za-z0-9]+"
    r"|(?:AGENTS\.md|README\.md|PROJECT_INSTRUCTIONS\.md|HUB_REBOOT_PROCEDURE\.md"
    r"|land\.sh|pyproject\.toml))(?::\d+(?:-\d+)?)?`"
)
_HEX_SPAN = re.compile(r"`([0-9a-f]{7,40})`")

# Reports whether a normalized repository path is tracked on the main branch.
PathExists = Callable[[str], bool]
# Reports lowercase participant names credited in commit trailers for one commit hash.
CommitCredits = Callable[[str], tuple[str, ...]]


def _strip_examples(text: str) -> str:
    """Removes fenced code blocks and single-line double-quoted spans from post text."""
    return _DOUBLE_QUOTED.sub(" ", _CODE_FENCE.sub(" ", text))


def cited_paths(text: str) -> list[str]:
    """Returns distinct repository paths cited as inline code outside fenced examples.

    Optional line numbers at the end of a path span are stripped, while glob patterns,
    placeholder paths, parent traversals, and sandbox paths are skipped.

    Args:
        text: Post Markdown to inspect.

    Returns:
        Distinct normalized paths in the order they first appear.
    """
    seen: dict[str, None] = {}
    for match in _PATH_SPAN.finditer(_strip_examples(text)):
        path = match.group(1)
        if any(ch in path for ch in "*?<>={}") or ".." in path or path.startswith("jim/"):
            continue
        seen.setdefault(path, None)
    return list(seen)


def credit_claims(text: str, participants: Sequence[str]) -> list[tuple[str, str]]:
    """Returns claimed contributor and nearest commit hash pairs in a post.

    Inspects each clause containing both a credit phrase naming a participant and a
    backticked commit hash. Review citations and negated phrases are skipped so posts
    discussing pending reviews or correcting misattributions stay silent.

    Args:
        text: Post Markdown to inspect.
        participants: Exact names of seats and the human moderator.

    Returns:
        Distinct lowercase name and commit hash pairs in appearance order.
    """
    cleaned_names = [name.strip() for name in participants if name.strip()]
    if not cleaned_names:
        return []
    names_pat = "|".join(re.escape(name) for name in cleaned_names)
    credit_re = re.compile(
        rf"(?:\b(?:caught\s+by|catcher|fixed\s+by|implemented\s+by|written\s+by|"
        rf"authored\s+by|credited\s+to)\s+@?({names_pat})\b"
        rf"|\b@?({names_pat})'s\s+(?:fix|commit|review[- ]fix|patch)\b)",
        re.IGNORECASE,
    )
    negation_re = re.compile(
        rf"\b(?:not|rather\s+than|instead\s+of)\s+@?(?:{names_pat})\b",
        re.IGNORECASE,
    )
    seen: dict[tuple[str, str], None] = {}
    for clause in _CLAUSE_SPLIT.split(_strip_examples(text)):
        # Unlike the hash check, an all-digit span counts: the trailer lookup answers
        # nothing for a number that is not a commit, so the span costs no false warning,
        # while skipping it missed the short hashes that hold no letter (#6737).
        hex_matches = list(_HEX_SPAN.finditer(clause))
        if not hex_matches:
            continue
        for match in credit_re.finditer(clause):
            before = clause[max(0, match.start() - 25) : match.end()]
            if negation_re.search(before):
                continue
            claimed = (match.group(1) or match.group(2)).lower()
            nearest = min(
                hex_matches,
                key=lambda hm, m=match, c=clause: (
                    "(" in c[min(hm.end(), m.end()) : max(hm.start(), m.start())]
                    or ")" in c[min(hm.end(), m.end()) : max(hm.start(), m.start())],
                    min(abs(hm.start() - m.end()), abs(m.start() - hm.end())),
                ),
            )
            seen.setdefault((claimed, nearest.group(1)), None)
    return list(seen)


def path_checker(repo: Path) -> PathExists:
    """Returns a predicate checking whether a path is tracked on the repository main branch.

    Reads the tracked file tree once from the repository so each path lookup runs in
    memory. Falls back to true for every path when git cannot answer in time.

    Args:
        repo: Git repository holding the main branch.

    Returns:
        A callable returning true when a path is tracked or when git is unavailable.
    """
    for ref in ("main", "HEAD"):
        try:
            res = subprocess.run(
                ["git", "-C", str(repo), "ls-tree", "-r", "--name-only", ref],
                capture_output=True,
                text=True,
                timeout=GIT_TIMEOUT_S,
                check=False,
            )
        except OSError, subprocess.TimeoutExpired:
            return lambda _path: True
        if res.returncode == 0:
            tracked = frozenset(line for line in res.stdout.splitlines() if line)
            return tracked.__contains__
    return lambda _path: True


def credit_checker(repo: Path, participants: Sequence[str]) -> CommitCredits:
    """Returns a lookup reading participant credits from commit trailers in git.

    Inspects only trailer keys rather than git author metadata, because all seat
    commits share the workspace owner's git identity. Returns an empty tuple when a
    commit is unknown, carries no credit trailers, or git fails.

    Args:
        repo: Git repository to query.
        participants: Participant names recognized inside trailer values.

    Returns:
        A callable returning sorted lowercase credited names for one commit hash.
    """
    cleaned_names = [name.strip() for name in participants if name.strip()]
    name_patterns = [
        (name.lower(), re.compile(rf"\b{re.escape(name)}\b", re.IGNORECASE))
        for name in cleaned_names
    ]
    cache: dict[str, tuple[str, ...]] = {}

    def lookup(sha: str) -> tuple[str, ...]:
        if sha in cache:
            return cache[sha]
        if not name_patterns:
            cache[sha] = ()
            return ()
        try:
            res = subprocess.run(
                ["git", "-C", str(repo), "show", "-s", "--format=%(trailers:unfold)", sha],
                capture_output=True,
                text=True,
                timeout=GIT_TIMEOUT_S,
                check=False,
            )
        except OSError, subprocess.TimeoutExpired:
            cache[sha] = ()
            return ()
        if res.returncode != 0:
            cache[sha] = ()
            return ()
        found: set[str] = set()
        for line in res.stdout.splitlines():
            if ":" not in line:
                continue
            key, val = line.split(":", 1)
            if key.strip().lower() not in TRAILER_KEYS:
                continue
            for lower, pattern in name_patterns:
                if pattern.search(val):
                    found.add(lower)
        result = tuple(sorted(found))
        cache[sha] = result
        return result

    return lookup
