"""Compares the commit a joining seat's checkout stands on with the hub repository's `main`.

A seat's harness loads `AGENTS.md` from its own checkout, so a checkout behind `main` works
to rules that have since changed. The rule asked each seat to pull and quote its HEAD in its
first post after a rejoin, and seats kept skipping it (independent review, proposal 5;
gold-list task F4, transcript entries 3927 and 3941). Here the hub does the comparing: a seat
gives its HEAD to `join`, and the join is recorded with where that commit stands.

The engine checks that the HEAD is written as a hash and turns a report into words and event
fields; this module only asks git. The engine sees a plain callable and a `HeadReport`, so it
stays free of git and a test can hand it any answer.
"""

import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

# Longest one git call may take, in seconds, before the answer is "cannot tell".
GIT_TIMEOUT_S = 10

# Where a seat's HEAD stands against `main`.
CURRENT = "current"  # The same commit as main.
BEHIND = "behind"  # An ancestor of main: main has commits the seat lacks.
AHEAD = "ahead"  # A descendant of main: unlanded local work on top of current rules.
DIVERGED = "diverged"  # Each has commits the other lacks.
UNKNOWN = "unknown"  # The hub's repository has no such commit, or git could not answer.
# Not a report status: what a join event records when the seat gave no HEAD at all.
UNREPORTED = "unreported"


@dataclass(frozen=True)
class HeadReport:
    """Where a seat's checkout stands against the hub repository's `main`.

    Attributes:
        head: The commit the seat reported, as it gave it.
        status: One of `CURRENT`, `BEHIND`, `AHEAD`, `DIVERGED` or `UNKNOWN`.
        main: The abbreviated commit `main` was at, or empty when git could not say.
        behind: Commits on `main` the seat lacks; 0 unless behind or diverged.
        ahead: Commits the seat has that `main` lacks; 0 unless ahead or diverged.
    """

    head: str
    status: str
    main: str = ""
    behind: int = 0
    ahead: int = 0


# Callback that places a reported HEAD against main; injected so the engine needs no git.
HeadCheck = Callable[[str], HeadReport]


def classify(head: str, main: str, ahead: int, behind: int) -> HeadReport:
    """Returns where a HEAD stands, given the commit counts each side has that the other lacks.

    Args:
        head: The commit the seat reported.
        main: The abbreviated commit `main` was at.
        ahead: Commits reachable from `head` but not from `main`; zero or more.
        behind: Commits reachable from `main` but not from `head`; zero or more.
    """
    if ahead and behind:
        status = DIVERGED
    elif behind:
        status = BEHIND
    elif ahead:
        status = AHEAD
    else:
        status = CURRENT
    return HeadReport(head, status, main, behind, ahead)


def head_checker(repo: Path, branch: str = "main") -> HeadCheck:
    """Returns a check placing a reported HEAD against `branch` in `repo`.

    Args:
        repo: The hub's git repository.
        branch: The branch the seat should stand on.

    Returns:
        A check that never raises. A HEAD the repository has no commit for, a git call that
        fails or times out, all come back as `UNKNOWN`, since a join must not fail on a slow
        repository.
    """

    def git(*args: str) -> str | None:
        try:
            done = subprocess.run(
                ["git", *args],
                cwd=repo,
                capture_output=True,
                text=True,
                timeout=GIT_TIMEOUT_S,
                check=False,
            )
        except OSError, subprocess.TimeoutExpired:
            return None
        return done.stdout.strip() if done.returncode == 0 else None

    def check(head: str) -> HeadReport:
        main = git("rev-parse", "--short", branch) or ""
        resolved = git("rev-parse", "--verify", "--quiet", f"{head}^{{commit}}")
        # git prefers a ref to an abbreviated hash, so a branch or tag whose name is all hex
        # digits would resolve to its own tip. Only a commit whose hash starts with the
        # digits the seat gave counts as that commit.
        if not main or not resolved or not resolved.startswith(head.lower()):
            return HeadReport(head, UNKNOWN, main)
        counts = git("rev-list", "--left-right", "--count", f"{resolved}...{branch}")
        parts = counts.split() if counts else []
        if len(parts) != 2 or not all(p.isdigit() for p in parts):
            return HeadReport(head, UNKNOWN, main)
        return classify(head, main, ahead=int(parts[0]), behind=int(parts[1]))

    return check
