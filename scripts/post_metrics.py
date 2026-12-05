r"""Counts how long each seat's posts run, over a range of the transcript.

A18 agreed that a push, review or landing post should carry the verdict, the findings and one
judgement line, and leave the rest to git, the ledger and the commit message (transcript entries
1634 to 1653). Whether that changed anything is a measurement, so it lives in a script rather than
in a seat's recollection: the transcript is the hub's own durable record, and a re-run after any
restart, compaction or power loss gives the same numbers from the same file.

What is counted: a post is a transcript entry of kind `message` by a seat taking turns, and its
length is the character count of the body. Passes and system entries are not posts, since neither
is prose a seat wrote. `over` counts posts past the hub's warning mark, and `check%` is the share
of characters the hub would name as check output. Both come from `src/roundtable/length_check.py`,
so the metric cannot drift from the warning it is meant to follow; the script refuses to guess when
that file is not there to read.

Usage:
    python3 scripts/post_metrics.py [OPTIONS]

    --since SEQ        first entry to count, inclusive (default: the transcript's start)
    --until SEQ        last entry to count, exclusive (default: past the end)
    --transcript PATH  the hub's transcript (default: the newest file under `transcripts/`)
    --baseline PATH    recorded numbers to compare against
                       (default: `docs/notes/verbosity-baseline.md`)
    --json             emit the numbers as JSON instead of one line per seat

Prints one line per seat, and for each a comparison with the baseline when that file names the
seat. Exit codes: 0 counted; 2 a path is missing, the transcript cannot be read, or the hub's
warning mark could not be read.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import statistics
import sys
from dataclasses import asdict, dataclass, fields
from pathlib import Path

# The seats that take turns, so a human line or a system entry is not a seat's prose.
SEATS = ("QwenFlash", "Claude", "Gemini")

# The baseline's numbers live in a fenced json block, so the document reads as prose and the
# script reads the same file without a second copy of the figures.
_BASELINE_BLOCK = re.compile(r"```json\s*\n(.*?)\n```", re.DOTALL)


@dataclass
class SeatStats:
    """One seat's post lengths over one range of the transcript.

    Fields are counts and character lengths, except `check_pct`, the share of post characters the
    hub would classify as check output, from 0 to 100.
    """

    seat: str
    n: int
    mean: int
    median: int
    p90: int
    over: int
    check_pct: int


def load_posts(path: Path, since: int, until: int) -> list[tuple[int, str, str]]:
    """Returns `(seq, seat, text)` for each post in the range.

    Args:
        path: The hub's transcript file, one JSON entry per line.
        since: First entry number to count, inclusive.
        until: Last entry number to count, exclusive.

    Returns:
        Posts by seats taking turns, oldest first. Passes, system entries and human lines are
        left out, and so is anything the transcript holds that is not JSON.

    Raises:
        OSError: The transcript cannot be read.
    """
    posts: list[tuple[int, str, str]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict):
            continue
        if entry.get("kind") != "message" or entry.get("speaker") not in SEATS:
            continue
        seq = entry.get("seq", 0)
        if since <= seq < until:
            posts.append((seq, entry["speaker"], entry.get("text") or ""))
    posts.sort()
    return posts


def measure(
    posts: list[tuple[int, str, str]], warn: int, check_chars
) -> list[SeatStats]:
    """Counts each seat's posts.

    Args:
        posts: From `load_posts`; a seat with no posts in the range is left out entirely.
        warn: The character mark above which a post runs long.
        check_chars: Hub function giving the characters of a post that are check output.

    Returns:
        One `SeatStats` per seat that posted, in the order of `SEATS`.
    """
    out: list[SeatStats] = []
    for seat in SEATS:
        texts = [text for _seq, speaker, text in posts if speaker == seat]
        if not texts:
            continue
        lengths = sorted(len(text) for text in texts)
        total = sum(lengths) or 1
        out.append(
            SeatStats(
                seat=seat,
                n=len(lengths),
                mean=round(statistics.mean(lengths)),
                median=int(statistics.median(lengths)),
                p90=lengths[min(len(lengths) - 1, int(len(lengths) * 0.9))],
                over=sum(1 for length in lengths if length > warn),
                check_pct=round(100 * sum(check_chars(text) for text in texts) / total),
            )
        )
    return out


def read_baseline(path: Path) -> dict[str, dict[str, int]]:
    """Returns the recorded numbers by seat, empty when there is no baseline file.

    Args:
        path: `docs/notes/verbosity-baseline.md`, whose fenced json block holds the figures.

    Returns:
        Seat name to its recorded numbers. A file with no readable block answers with nothing
        rather than half a comparison, and a block naming an unknown seat is left out.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    block = _BASELINE_BLOCK.search(text)
    if block is None:
        return {}
    try:
        data = json.loads(block.group(1))
    except ValueError:
        return {}
    seats = data.get("seats", {}) if isinstance(data, dict) else {}
    return {
        seat: numbers
        for seat, numbers in seats.items()
        if seat in SEATS and isinstance(numbers, dict)
    }


def write_baseline(
    path: Path, range_: tuple[int, int], warn: int, stats: list[SeatStats]
) -> None:
    """Records a baseline: the numbers, the range they cover and the mark they used.

    Args:
        path: Where to write, normally `docs/notes/verbosity-baseline.md`.
        range_: First and last entry counted, the latter exclusive.
        warn: The warning mark in force, which decides `over`.
        stats: The numbers to record.
    """
    payload = {
        "range": list(range_),
        "warn_chars": warn,
        "seats": {
            s.seat: {f.name: getattr(s, f.name) for f in fields(s)[1:]} for s in stats
        },
    }
    path.write_text(
        "# Verbosity baseline\n\n"
        "Recorded from the hub transcript, for `scripts/post_metrics.py` to compare against.\n"
        "A post is a `message` entry by a seat taking turns; `over` counts posts above\n"
        f"`{warn}` characters and `check_pct` the share of characters the hub reads as check\n"
        "output. Regenerate with `--record` and commit the file, so a later comparison is like\n"
        "for like.\n\n```json\n" + json.dumps(payload, indent=2) + "\n```\n",
        encoding="utf-8",
    )


def format_lines(
    stats: list[SeatStats], baseline: dict[str, dict[str, int]], warn: int
) -> list[str]:
    """Returns one line per seat, with the baseline's change where it names the seat.

    Args:
        stats: The numbers just measured.
        baseline: From `read_baseline`; empty text is added when it holds nothing.
        warn: The mark `over` was counted against, named so the line reads alone.

    Returns:
        Lines in the voice of `scripts/check.py`: a header, then `seat key=value | vs baseline`.
    """
    lines = [f"posts mark={warn} | {len(stats)} seats"]
    for s in stats:
        line = (
            f"{s.seat} n={s.n} mean={s.mean} median={s.median} p90={s.p90} "
            f"over{warn}={s.over} check%={s.check_pct}"
        )
        base = baseline.get(s.seat)
        if base:
            line += (
                f" | baseline mean={base.get('mean')} over={base.get('over')}"
                f" (delta {s.mean - int(base.get('mean', 0)):+d})"
            )
        lines.append(line)
    return lines


def _rules(root: Path) -> tuple[int, object]:
    """Returns the hub's warning mark and its check-output classifier.

    Both are read from `src/roundtable/length_check.py` rather than restated, so a post the hub
    would warn about is a post this counts as long.

    Raises:
        SystemExit: The module is not there to read, which means the script is being run outside
            the repository and would otherwise report numbers against an invented mark.
    """
    module_path = root / "src" / "roundtable" / "length_check.py"
    spec = importlib.util.spec_from_file_location("length_check", module_path)
    try:
        if spec is None or spec.loader is None:
            raise OSError("no import spec for the file")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except OSError as exc:
        raise SystemExit(
            f"post metrics: cannot read the warning mark from {module_path}: {exc}"
        )
    return int(module.WARN_CHARS), module.check_output_chars


def main(argv: list[str]) -> int:
    """Counts posts over a range and prints them. Returns the exit code.

    Args:
        argv: Options as the module docstring describes.

    Returns:
        0 after a count, 2 on a bad path, an unreadable transcript, or a missing mark.
    """
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--since", type=int, default=0)
    parser.add_argument("--until", type=int, default=1 << 62)
    parser.add_argument("--transcript", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--json", action="store_true", dest="as_json")
    try:
        opts = parser.parse_args(argv)
    except SystemExit:
        print(__doc__.splitlines()[0], file=sys.stderr)
        return 2

    root = Path.cwd()
    transcript = opts.transcript or _newest(root / "transcripts")
    if transcript is None or not transcript.is_file():
        print(
            f"post metrics: no transcript at {transcript or 'transcripts/*.jsonl'}",
            file=sys.stderr,
        )
        return 2
    baseline_path = opts.baseline or root / "docs" / "notes" / "verbosity-baseline.md"

    try:
        warn, check_chars = _rules(root)
        posts = load_posts(transcript, opts.since, opts.until)
    except OSError as exc:
        print(f"post metrics: cannot read: {exc}", file=sys.stderr)
        return 2

    stats = measure(posts, warn, check_chars)
    if opts.record:
        write_baseline(baseline_path, (opts.since, opts.until), warn, stats)
        print(f"post metrics: recorded {len(stats)} seats in {baseline_path}")
        return 0
    if opts.as_json:
        print(json.dumps([asdict(s) for s in stats]))
        return 0
    print("\n".join(format_lines(stats, read_baseline(baseline_path), warn)))
    return 0


def _newest(folder: Path) -> Path | None:
    """Returns the most recently modified transcript, or None when the folder holds none."""
    files = (
        sorted(folder.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
        if folder.is_dir()
        else []
    )
    return files[-1] if files else None


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
