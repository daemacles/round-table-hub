"""Replays the latest open transcript read-only through the engine to verify safe restart.

Before accepting a hub restart, operators run a replay check against the live transcript using the
code about to run. This standalone tool replaces ad-hoc inline snippets with a deterministic,
side-effect-free check that never truncates a live file and prints a single DTO summary line.

With `--at-seq N` it replays only entries 1 to N and also prints the task board and the
open asks as they stood after entry N, so a question such as "was T5 pushed before #3200?"
is settled from the transcript rather than from memory (transcript entries 3360 and 3363).

Usage:
    uv run python scripts/restore_check.py [PATH] [--repo DIR] [--allow-ended] [--json]
        [--at-seq N]

PATH defaults to `transcripts` in the current working directory and may be either a transcript
directory or a single `.jsonl` file. Exit codes: 0 replay succeeded; 1 transcript or engine replay
failed; 2 bad arguments, missing path, or no open session to check.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

_SCRIPTS_ROOT = Path(__file__).resolve().parent.parent


def _ensure_repo_src(root: Path) -> None:
    """Prepends `root/src` to module search paths when running outside an editable install."""
    src = str(root / "src")
    if Path(src).is_dir() and src not in sys.path:
        sys.path.insert(0, src)


_ensure_repo_src(_SCRIPTS_ROOT)

from roundtable import messages
from roundtable.engine import Engine, Refusal
from roundtable.entry import Entry
from roundtable.limits import Limits
from roundtable.transcript import TranscriptError


@dataclass(frozen=True)
class RestoreReport:
    """Filtered outcome of a read-only transcript restore check.

    Attributes:
        tip: Short commit hash of the checked repository, or `no-git` outside git.
        transcript: File name of the transcript inspected.
        ok: Whether loading and replaying the transcript succeeded without error.
        entries: Number of transcript entries replayed.
        tasks: Total ledger tasks restored including finished ones.
        state: Final session state after replay, such as `running` or `paused`.
        round: Final round number restored from the transcript.
        error: Failure message when `ok` is False; `None` otherwise.
        at_seq: The last entry replayed when the check stopped early on request; `None`
            when the whole transcript was replayed.
        board: The open asks and unfinished tasks after entry `at_seq`, in the hub's turn
            wording; `None` when `at_seq` is `None` or the replay failed.
    """

    tip: str
    transcript: str
    ok: bool
    entries: int
    tasks: int
    state: str
    round: int
    error: str | None = None
    at_seq: int | None = None
    board: str | None = None


class _BadArgument(ValueError):
    """A request the transcript cannot answer, such as an entry past its end; exit status 2."""


def load_readonly(path: Path) -> list[Entry]:
    """Reads and validates all transcript entries without truncating or modifying `path`.

    Args:
        path: Transcript `.jsonl` file to inspect.

    Returns:
        Validated list of transcript entries in sequence order.

    Raises:
        TranscriptError: The file has an incomplete final line, malformed JSON, invalid entry
            fields, or non-sequential `seq` numbers.
        OSError: The file cannot be opened or read.
    """
    raw = path.read_bytes()
    lines = raw.split(b"\n")
    tail = lines.pop()
    if tail:
        raise TranscriptError(
            f"{path}: incomplete final line ({len(tail)} trailing bytes)"
        )
    entries: list[Entry] = []
    for number, raw_line in enumerate(lines, start=1):
        try:
            entries.append(Entry.from_json(json.loads(raw_line)))
        except (ValueError, KeyError) as exc:
            raise TranscriptError(
                f"{path}: line {number} is unreadable: {exc}"
            ) from exc
    for expected, entry in enumerate(entries, start=1):
        if entry.seq != expected:
            raise TranscriptError(f"{path}: expected seq {expected}, found {entry.seq}")
    return entries


def _git_tip(repo: Path) -> str:
    """Returns the short commit hash at `HEAD`, or `no-git` when unavailable."""
    try:
        done = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return "no-git"
    return (
        done.stdout.strip()
        if done.returncode == 0 and done.stdout.strip()
        else "no-git"
    )


def check_restore(
    target: Path,
    repo: Path | None = None,
    *,
    allow_ended: bool = False,
    at_seq: int | None = None,
) -> RestoreReport:
    """Validates and replays the target session read-only through `Engine.restore`.

    Args:
        target: Transcript directory (picks newest `.jsonl`) or explicit `.jsonl` file.
        repo: Git repository root used for `tip` reporting and `src/` lookup; defaults to cwd.
        allow_ended: When False, refuses to treat an already-ended latest session as open.
        at_seq: Replay only entries 1 to this one and report the board as it stood then;
            `None` replays the whole transcript. Must lie between 1 and the entry count.

    Returns:
        Structured `RestoreReport` capturing the replay status and session summary.

    Raises:
        ValueError: `target` does not exist, holds no `.jsonl` files, or is an ended session when
            `allow_ended` is False, or `at_seq` lies outside the transcript.
    """
    repo_root = (repo or Path.cwd()).resolve()
    tip = _git_tip(repo_root)

    if not target.exists():
        raise ValueError(f"transcript path does not exist: {target}")
    if target.is_dir():
        files = sorted(target.glob("*.jsonl"))
        if not files:
            raise ValueError(f"no transcript files in {target}")
        path = files[-1]
    elif target.is_file():
        path = target
    else:
        raise ValueError(f"transcript path is neither file nor directory: {target}")

    try:
        entries = load_readonly(path)
        if (
            target.is_dir()
            and not allow_ended
            and any((entry.event or {}).get("type") == "end" for entry in entries)
        ):
            raise ValueError(f"latest transcript already ended: {path.name}")
        if at_seq is not None:
            if not 1 <= at_seq <= len(entries):
                raise _BadArgument(
                    f"--at-seq {at_seq} is outside {path.name}, which holds entries 1 to "
                    f"{len(entries)}"
                )
            # Entries are checked to run 1, 2, 3, ... above, so entry N is at index N - 1.
            entries = entries[:at_seq]
        engine = Engine.restore(
            entries, Limits(), sink=lambda _entry: None, clock=lambda: 0.0
        )
    except ValueError as exc:
        if isinstance(exc, _BadArgument) or "latest transcript already ended" in str(
            exc
        ):
            raise
        return RestoreReport(
            tip=tip,
            transcript=path.name,
            ok=False,
            entries=0,
            tasks=0,
            state="error",
            round=0,
            error=str(exc),
        )
    except (TranscriptError, Refusal, OSError) as exc:
        return RestoreReport(
            tip=tip,
            transcript=path.name,
            ok=False,
            entries=0,
            tasks=0,
            state="error",
            round=0,
            error=str(exc),
        )

    status = engine.status()
    task_count = len(engine.tasks(include_finished=True))
    board = None
    if at_seq is not None:
        # The same blocks a seat's turn shows, so the past board reads like a live one.
        board = messages.render_open_asks(engine.asks()) + messages.render_tasks(
            [engine.task_json(t) for t in engine.tasks()]
        )
    return RestoreReport(
        tip=tip,
        transcript=path.name,
        ok=True,
        entries=len(entries),
        tasks=task_count,
        state=status.state,
        round=status.round,
        at_seq=at_seq,
        board=board,
    )


def format_report_text(report: RestoreReport) -> str:
    """Formats a restore report as one scannable status line.

    A report from an early stop adds the board below that line, or a note that nothing
    was open then.
    """
    if report.ok:
        line = (
            f"restore {report.tip} ({report.transcript}): PASS | "
            f"{report.entries} entries | {report.state} round {report.round} | "
            f"{report.tasks} tasks"
        )
        if report.at_seq is None:
            return line
        board = (report.board or "").rstrip("\n") or "No open asks or unfinished tasks."
        return f"{line} | as of #{report.at_seq}\n{board}"
    return f"restore {report.tip} ({report.transcript}): FAIL | {report.error}"


def format_report_json(report: RestoreReport) -> str:
    """Serializes a restore report DTO as formatted JSON."""
    return json.dumps(dataclasses.asdict(report), indent=2)


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parses CLI options for the read-only restore check."""
    parser = argparse.ArgumentParser(
        description="Replay the latest open transcript read-only through Engine.restore."
    )
    parser.add_argument(
        "path",
        nargs="?",
        type=Path,
        default=None,
        help="Transcript directory or `.jsonl` file (default: `<repo>/transcripts`).",
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path("."),
        help="Repository root directory for commit tip reporting (default: current directory).",
    )
    parser.add_argument(
        "--allow-ended",
        action="store_true",
        help="Accept an ended session instead of requiring the latest file to still be open.",
    )
    parser.add_argument(
        "--at-seq",
        type=int,
        default=None,
        metavar="N",
        help="Replay entries 1 to N only and print the tasks and asks as they stood then.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit the full RestoreReport DTO as JSON.",
    )
    return parser.parse_args(list(argv) if argv is not None else None)


def main(argv: Sequence[str] | None = None) -> int:
    """Runs the restore check CLI and writes one line or JSON DTO to standard output."""
    args = _parse_args(argv)
    target = args.path if args.path is not None else args.repo / "transcripts"
    try:
        report = check_restore(
            target, repo=args.repo, allow_ended=args.allow_ended, at_seq=args.at_seq
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(format_report_json(report) if args.json else format_report_text(report))
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
