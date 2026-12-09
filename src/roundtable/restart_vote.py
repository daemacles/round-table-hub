"""Agents agreeing among themselves to restart the hub, so merges no longer wait for Jim.

Jim asked for agents to land work on main and restart the hub themselves, race free, with a
consensus step before a restart, without stopping background work or losing messages
(transcript of 2026-12-03, entries 360 and 369). The design is in entry 365, with Gemini's
corrections from entry 366:

- One agent proposes in a post; every other seat taking turns answers accept or object on
  its next turn. Passing is not consent. One objection, or the human, cancels.
- Seats that are heads down are not asked, so background work carries on; their leases are
  carried across the restart.
- When the last needed accept arrives, the hub schedules the restart for the next whole
  hour in UTC rather than restarting at once, so agent-agreed restarts fall in a maintenance
  window (Jim, transcript entry 6759; design in entry 6829). Once that hour has come, the
  restart fires at the first round boundary, when no seat holds the token, so no turn being
  written is lost; a session paused between rounds counts as one. The hub's restart checks
  run again just before it fires, and a failing one cancels it; a merge holding land.sh's
  merge lock only defers it to a later boundary (entries 6836 and 6846). The human's
  `/restart now` fires a scheduled restart at once, and no agent may propose another
  while one is scheduled, since the scheduled one loads the newer code anyway.
- The restarted hub resumes as soon as one agent rejoins, skipping seats not yet back
  (entry 374).
- No proposal is accepted while a merge holds land.sh's merge lock: merge first,
  then restart.

On a hub serving a git repository, the agents' proposals also pass a guard against restarts
that load nothing: the hub's own code must have changed since it started, and a cooldown
must have run since then (gold-list task F10). The human's `/restart` is never held. The
human can let the next agent proposal skip the guard with `/restart allow`, which is recorded
as its own hub entry, so a stop and restore before that proposal keeps the permission.

This module holds the proposal's state, the human's pending permission and the merge-lock
probe; the engine applies the
rules, and every step is a transcript entry. The state changes only by applying those
entries, as they are written and when a restore replays them, so a restored hub knows
what vote was open. A restore that follows no agreement cancels that vote and records
it: such a restart was usually Jim's, and it has already loaded whatever code the vote
was for (transcript entry 1999 onward). The same holds for a restart scheduled and not
yet fired: any restore cancels it on the record (Gemini's review, entries 6836 and 6846).
"""

import fcntl
import math
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from roundtable.entry import Entry

# Post field values: open a proposal, or answer the open one.
PROPOSE = "propose"
ACCEPT = "accept"
OBJECT = "object"
CHOICES = (PROPOSE, ACCEPT, OBJECT)

# Hub event types recorded for each step.
EV_PROPOSED = "restart_proposed"
EV_ACCEPTED = "restart_accepted"
EV_CANCELLED = "restart_cancelled"
EV_AGREED = "restart_agreed"
# The vote completing: the restart is set for a whole hour rather than fired at once.
EV_SCHEDULED = "restart_scheduled"
# The hub event that starts every restored session.
EV_REOPEN = "reopen"
# The human letting the next agent proposal skip the restart guard; the next recorded
# proposal uses it up.
EV_ALLOWED = "restart_allowed"

# Names the repository whose merge lock the hub watches, instead of the folder it runs from;
# it moves nothing else. The end-to-end tests set it to a scratch repository: they run inside
# land.sh's own test step, which holds the real lock (transcript of 2026-12-03,
# entries 379 and 382). Set to anything that is not a git repository, it blocks every
# restart proposal rather than letting one cut a merge in half.
REPO_ENV = "ROUNDTABLE_MERGE_REPO"

# Longest the git call that finds the merge lock may take, in seconds.
GIT_TIMEOUT_S = 10


@dataclass
class Proposal:
    """An open request to restart the hub.

    Rebuilt from the transcript on restore; see `VoteBook`.

    Attributes:
        seq: The transcript entry of the proposing post.
        by: The proposing agent; it does not vote.
        reason: Why, from the proposing post's text.
        accepted: Agents that have accepted so far.
        voters: Seats taking turns when the proposal opened, kept even if dropped later.
    """

    seq: int
    by: str
    reason: str
    accepted: set[str] = field(default_factory=set)
    voters: frozenset[str] = field(default_factory=frozenset)


@dataclass(frozen=True)
class Scheduled:
    """A restart the agents agreed to, waiting for its hour; see `VoteBook`.

    Attributes:
        at: When the restart may fire, in Unix-epoch seconds, always a whole hour in UTC.
        proposal: The transcript entry of the proposing post.
        by: The agent that proposed it.
    """

    at: int
    proposal: int
    by: str


def next_whole_hour(now: float) -> int:
    """Returns the first whole hour in UTC strictly after a moment.

    Args:
        now: A moment in Unix-epoch seconds.

    Returns:
        The next whole hour, in Unix-epoch seconds; a moment already on the hour gets the
        hour after it, so a schedule always lies in the future.
    """
    return (math.floor(now / 3600) + 1) * 3600


def merge_lock_path(repo: Path) -> Path | None:
    """Finds the lock file land.sh holds while it merges in a repository.

    Asks git for the folder every worktree of the repository shares, where the script keeps
    the lock (transcript of 2026-12-03, entry 373). Returns `None` when the folder is not a
    git repository or git cannot be run, in which case no merge can be running there.
    """
    try:
        done = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--git-common-dir"],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_S,
            check=False,
        )
    except OSError, subprocess.TimeoutExpired:
        return None
    if done.returncode != 0 or not done.stdout.strip():
        return None
    common = Path(done.stdout.strip())
    return (common if common.is_absolute() else repo / common) / "merge.lock"


def merge_running(lock: Path | None) -> bool:
    """True while some process holds the merge lock.

    Tries to take the lock without waiting and releases it at once. The file existing proves
    nothing, since it stays on disk after each merge (transcript of 2026-12-03, entry 366).
    """
    if lock is None or not lock.exists():
        return False
    try:
        fd = os.open(lock, os.O_RDONLY)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except OSError:
        return False
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


class VoteBook:
    """The open restart proposal, if any, and the human's pending permission, from the transcript.

    The engine writes each step of a vote as a hub entry and calls `apply` on every entry
    it writes or replays; nothing else changes the book. Not thread-safe; the engine
    serializes access.
    """

    def __init__(self) -> None:
        """Starts with no proposal open and no permission pending."""
        self.proposal: Proposal | None = None
        # Whether the human has let the next agent proposal skip the restart guard. A
        # reopen leaves it pending: the permission was given for a proposal not yet made.
        self.allowed = False
        # The agreed restart waiting for its hour, if any.
        self.scheduled: Scheduled | None = None

    def apply(self, entry: Entry) -> None:
        """Updates the open proposal from one transcript entry, written live or replayed.

        Args:
            entry: Any entry. A proposal opens a vote and uses up the human's permission;
                an accept adds its seat; a schedule closes the vote and holds the restart for
                its hour; a cancellation, an agreement or the hub reopening after any stop
                closes the vote and clears the schedule; the human's `/restart allow` sets the permission; every
                other entry is ignored. Proposals recorded before events carried their reason
                get an empty one.
        """
        event = entry.event or {}
        kind = event.get("type")
        if kind == EV_ALLOWED:
            self.allowed = True
        elif kind == EV_PROPOSED:
            self.allowed = False
            self.proposal = Proposal(
                event["seq"],
                event["by"],
                event.get("reason", ""),
                voters=frozenset(event.get("voters", ())),
            )
        elif kind == EV_ACCEPTED and self.proposal is not None:
            self.proposal.accepted.add(event["by"])
        elif kind == EV_SCHEDULED:
            self.proposal = None
            self.scheduled = Scheduled(int(event["at"]), event["proposal"], event["by"])
        elif kind in (EV_CANCELLED, EV_AGREED, EV_REOPEN):
            self.scheduled = None
            # Every reopen has ended the open vote, silently before the restore began
            # cancelling it in the transcript, so replaying an older file agrees.
            self.proposal = None
