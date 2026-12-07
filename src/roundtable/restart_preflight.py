"""Runs the checks a hub restart needs, in the hub, before a proposal and before the restart.

Before agreeing to restart the hub, each seat was asked to check by hand that the hub's
repository stood on `main` with a clean tree and that the live transcript restored under the
code about to run. The checks were prose, and seats skipped them (independent review,
proposal 5; gold-list task F5, transcript entries 3927 and 3941). The hub now runs them
itself: when a seat proposes a restart, where a failure refuses the proposal and a pass is
recorded with it, and again just before an agreed restart fires, where a failure cancels the
restart on the record.

A clean tree here means no tracked change and no untracked file, outside the human's own
folder `jim/`. That folder is the human's sandbox: `land.sh` commits his edits there itself,
so they never block a merge, and no gate judges them (AGENTS.md, working rules). An
untracked file elsewhere counts, because a restart would load it with the landed code.

`cli` wires the checks into the engine when the hub serves a git repository; the engine sees
a plain callable returning `PreflightCheck` values, so it stays free of git and of the
restore script, and a hub outside git proposes and restarts without checks.
"""

import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

# Longest one check may take, in seconds; a check that runs out of time fails.
CHECK_TIMEOUT_S = 60

# The branch the hub's repository must stand on for a restart to load the landed code.
MAIN = "main"

# The human's sandbox folder, whose changes never make the tree count as dirty.
SANDBOX = "jim"

# Most changed paths a failed clean-tree check names before it counts the rest.
SHOWN_PATHS = 5


@dataclass(frozen=True)
class PreflightCheck:
    """The outcome of one restart check.

    Attributes:
        name: What was checked, such as `on main`, `clean tree` or `restore`.
        ok: Whether it passed.
        detail: One line saying what was found, for the record or the refusal.
    """

    name: str
    ok: bool
    detail: str

    def to_json(self) -> dict[str, object]:
        """Returns the check as the fields a restart event records."""
        return {"name": self.name, "ok": self.ok, "detail": self.detail}


# Runs every restart check and returns the outcomes in order; injected into the engine.
Preflight = Callable[[], list[PreflightCheck]]


def dirty_paths(status: str) -> list[str]:
    """Returns the changed paths outside the human's sandbox, from git's status listing.

    Args:
        status: The whole, unstripped output of `git status --porcelain=v1 -z`. Each record
            is two status letters, a space and a path, ended by a NUL; a rename or copy
            record is followed by a second NUL-ended field holding the original path.

    Returns:
        Each changed path that lies outside `SANDBOX`, in git's order. A rename counts when
        either its new or its original path lies outside, and is named by its new path.
    """
    fields = status.split("\0")
    found: list[str] = []
    i = 0
    while i < len(fields):
        record = fields[i]
        i += 1
        if len(record) < 4:
            continue
        # The path starts after the two status letters and one space. Taking it from the
        # raw record matters: a modified file's record starts with a space, which a strip of
        # the whole output would remove and so cut the path's first letter.
        letters, path = record[:2], record[3:]
        paths = [path]
        if "R" in letters or "C" in letters:
            if i < len(fields):
                paths.append(fields[i])
            i += 1
        if any(not _in_sandbox(p) for p in paths):
            found.append(path)
    return found


def _in_sandbox(path: str) -> bool:
    """Says whether a repository-relative path lies inside the human's sandbox folder."""
    return path == SANDBOX or path.startswith(SANDBOX + "/")


def preflight_checker(repo: Path, transcript: Path) -> Preflight:
    """Returns the restart checks for a hub serving `transcript` from `repo`.

    Args:
        repo: The hub's git repository, whose working tree a restart loads.
        transcript: The live transcript file the restarted hub will restore.

    Returns:
        A callable running three checks in order: the repository is on `main`, which names
        the commit a restart will load; its tree is clean outside the human's sandbox,
        untracked files included; and the transcript restores read-only under the code the
        hub is installed from, as it stands on disk. It never raises; a command that cannot
        run or runs out of time is a failed check naming why. Each call runs git and the
        restore script afresh.
    """

    def run(args: list[str]) -> tuple[int, str, str]:
        try:
            done = subprocess.run(
                args,
                cwd=repo,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=CHECK_TIMEOUT_S,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return -1, "", f"could not run: {exc}"
        return done.returncode, done.stdout, done.stderr

    def last_line(out: str, err: str) -> str:
        lines = (out.strip() or err.strip()).splitlines()
        return lines[-1] if lines else ""

    def on_main() -> PreflightCheck:
        code, out, _err = run(["git", "symbolic-ref", "--quiet", "--short", "HEAD"])
        branch = out.strip()
        _code, out, _err = run(["git", "rev-parse", "--short", "HEAD"])
        tip = out.strip() or "no commit"
        if code == 0 and branch == MAIN:
            return PreflightCheck("on main", True, f"{MAIN} at {tip}")
        return PreflightCheck(
            "on main", False, f"checked out {branch or 'no branch'} at {tip}"
        )

    def clean_tree() -> PreflightCheck:
        code, out, err = run(
            ["git", "status", "--porcelain=v1", "-z", "--untracked-files=all"]
        )
        if code != 0:
            return PreflightCheck("clean tree", False, f"git failed: {last_line(out, err)}")
        changed = dirty_paths(out)
        if not changed:
            return PreflightCheck("clean tree", True, f"nothing changed outside {SANDBOX}/")
        shown = ", ".join(changed[:SHOWN_PATHS])
        more = len(changed) - SHOWN_PATHS
        rest = f" and {more} more" if more > 0 else ""
        return PreflightCheck("clean tree", False, f"changed: {shown}{rest}")

    def restores() -> PreflightCheck:
        # The script beside the installed package runs the code a restart would load: the
        # hub runs from an editable install, so those files are the ones on disk now. The
        # repository's own copy may not exist, as in a hub serving another repository.
        script = Path(__file__).resolve().parents[2] / "scripts" / "restore_check.py"
        code, out, err = run(
            [sys.executable, str(script), str(transcript), "--repo", str(repo)]
        )
        return PreflightCheck("restore", code == 0, last_line(out, err) or f"exit {code}")

    def checks() -> list[PreflightCheck]:
        return [on_main(), clean_tree(), restores()]

    return checks
