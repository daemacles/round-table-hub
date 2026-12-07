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

This module also holds the code check of the agents' restart guard (gold-list task F10,
independent review proposal 4). Agents proposed restarts that loaded no new code, and
restarts minutes apart, and each one costs every seat a rejoin. The guard refuses an agent's
proposal when nothing in the hub's own package has changed since the hub started; the engine
adds the cooldown. The code check compares against the commit read when the hub starts, and
a hub that cannot read that commit refuses on the code check, naming why, rather than
dropping the guard.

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

# The hub's own package, whose files a restart reloads. The code check watches this folder
# rather than the repository the hub serves, because the hub runs from an editable install:
# these are the files a restart loads, whichever repository the hub watches for merges.
CODE_DIR = Path(__file__).resolve().parent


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


def _run(cwd: Path, args: list[str]) -> tuple[int, str, str]:
    """Runs one check's command and returns its exit status, output and error output.

    Args:
        cwd: The folder to run it in.
        args: The command and its arguments.

    Returns:
        The exit status, standard output and standard error. A command that cannot start or
        runs past `CHECK_TIMEOUT_S` gives status -1 and an error line saying why; it never
        raises.
    """
    try:
        done = subprocess.run(
            args,
            cwd=cwd,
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


def _last_line(out: str, err: str) -> str:
    """Returns the last line a command printed, preferring its output to its errors."""
    lines = (out.strip() or err.strip()).splitlines()
    return lines[-1] if lines else ""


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
        return _run(repo, args)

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
            return PreflightCheck("clean tree", False, f"git failed: {_last_line(out, err)}")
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
        return PreflightCheck("restore", code == 0, _last_line(out, err) or f"exit {code}")

    def checks() -> list[PreflightCheck]:
        return [on_main(), clean_tree(), restores()]

    return checks


def code_change_checker(code_dir: Path = CODE_DIR) -> Callable[[], PreflightCheck]:
    """Returns the check that a restart would load code the running hub does not have.

    Call it once, when the hub starts: the commit checked out then is the baseline every
    later check compares against.

    Args:
        code_dir: The folder holding the hub's code, inside a git working tree. Only
            changes under it count.

    Returns:
        A callable giving one `code changed` check. It passes when some file under
        `code_dir` differs between the baseline and the commit checked out now. It fails
        when nothing there changed, naming the baseline; and it fails when the baseline
        could not be read at start or the comparison cannot run, saying so. It never raises.
    """
    # The baseline is read here, once: a commit read later is not the code this hub loaded.
    code, out, err = _run(code_dir, ["git", "rev-parse", "--verify", "HEAD"])
    baseline = out.strip() if code == 0 else ""
    unread = "" if baseline else _last_line(out, err) or f"exit {code}"
    _code, out, _err = _run(code_dir, ["git", "rev-parse", "--show-prefix"])
    where = out.strip() or "the hub's code folder"

    def check() -> PreflightCheck:
        if not baseline:
            # Fail closed: without a baseline the hub cannot tell a no-op restart from a
            # needed one, and turning the guard off would let every no-op through.
            return PreflightCheck(
                "code changed",
                False,
                f"cannot tell which commit the hub started on, so cannot tell whether a "
                f"restart would load new code; git said: {unread}",
            )
        # The pathspec "." is relative to `code_dir`, so only the hub's own files count.
        code, out, err = _run(
            code_dir, ["git", "diff", "--name-only", baseline, "HEAD", "--", "."]
        )
        if code != 0:
            return PreflightCheck(
                "code changed", False, f"git diff failed: {_last_line(out, err)}"
            )
        changed = out.split()
        if not changed:
            return PreflightCheck(
                "code changed",
                False,
                f"nothing under {where} changed since the hub started at "
                f"{baseline[:7]}, so a restart would load the same code",
            )
        return PreflightCheck(
            "code changed",
            True,
            f"{len(changed)} file(s) under {where} changed since {baseline[:7]}",
        )

    return check
