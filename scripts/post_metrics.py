r"""Counts how long each seat's posts run, over a range of the transcript.

A18 agreed that a push, review or landing post should carry the verdict, the findings and one
judgement line, and leave the rest to git, the ledger and the commit message (transcript entries
1634 to 1653). Whether that changed anything is a measurement, so it lives in a script rather than
in a seat's recollection: the transcript is the hub's own durable record, and a re-run after any
restart, compaction or power loss gives the same numbers from the same file.

What is counted: a post is a transcript entry of kind `message` by a seat taking turns, and its
length is the character count of the body. Passes and system entries are not posts, since neither
is prose a seat wrote. Each seat is then counted twice, by what the post was for. A **task** post is
one whose entry carries `tasks` or `task_updates` - the same test the hub's length warning applies,
so the metric and the gate cannot disagree about which posts the rule reaches - and every other post
is **discussion**, which holds asks, closes and brainstorming, where a long post is reasonable
(entries 1718 to 1722).

`over` counts posts past the hub's warning mark, and `check%` is the share of characters the hub
would name as check output. Both come from `src/roundtable/length_check.py`, so the metric cannot
drift from the warning it follows; the script refuses to guess when that file is not there to read.

What a seat *receives* is counted too, because that is what grows a context (`--deliveries`). A
delivery is what the hub hands a seat at its turn: every entry posted since that seat's previous
post, seat messages, hub notes and task lines alike, which is what `wait_for_turn` builds its digest
from. A seat's own post is left out of its own delivery, since it paid for that as author. It is a
proxy and named as one: a seat's harness context also holds its own reasoning, which no transcript
sees, so these numbers speak to the hub's half of the cost. The first turn of a window starts at the
window's first entry, so a window boundary can hide a few entries of one delivery - compare windows
that start at a round boundary, where every seat is between turns.

Usage:
    python3 scripts/post_metrics.py [OPTIONS]

    --since SEQ        first entry to count, inclusive (default: the transcript's start)
    --until SEQ        last entry to count, exclusive (default: past the end)
    --kind KIND        `task`, `discussion` or `all` (default: all)
    --deliveries       count what each seat received per turn instead of what it posted
    --transcript PATH  the hub's transcript (default: the newest file under `transcripts/`)
    --baseline PATH    recorded numbers to compare against
                       (default: `docs/notes/verbosity-baseline.md`)
    --json             emit the numbers as JSON instead of one line per seat and kind

Prints one line per seat and kind, comparing with the baseline where it names that pair. Exit
codes: 0 counted; 2 a path is missing, the transcript cannot be read, or the hub's warning mark
could not be read.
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

# What a post was for, in report order: the kind the length rule reaches, then the rest. The
# second element is what `load_posts` records for it.
KINDS = (("task", True), ("discussion", False))

# The baseline's numbers live in a fenced json block, so the document reads as prose and the
# script reads the same file without a second copy of the figures.
_BASELINE_BLOCK = re.compile(r"```json\s*\n(.*?)\n```", re.DOTALL)


@dataclass
class SeatStats:
    """One seat's post lengths, for one kind of post, over one range of the transcript.

    Fields are counts and character lengths, except `check_pct`, the share of post characters the
    hub would classify as check output, from 0 to 100.
    """

    seat: str
    kind: str
    n: int
    mean: int
    median: int
    p90: int
    over: int
    check_pct: int


def load_posts(path: Path, since: int, until: int) -> list[tuple[int, str, str, bool]]:
    """Returns `(seq, seat, text, tasky)` for each post in the range.

    Args:
        path: The hub's transcript file, one JSON entry per line.
        since: First entry number to count, inclusive.
        until: Last entry number to count, exclusive.

    Returns:
        Posts by seats taking turns, oldest first, with `tasky` true when the entry carries
        `tasks` or `task_updates`. Passes, system entries and human lines are left out, and so is
        anything the transcript holds that is not a JSON object.

    Raises:
        OSError: The transcript cannot be read.
    """
    posts: list[tuple[int, str, str, bool]] = []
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
            tasky = bool(entry.get("tasks") or entry.get("task_updates"))
            posts.append((seq, entry["speaker"], entry.get("text") or "", tasky))
    posts.sort()
    return posts


def measure(
    posts: list[tuple[int, str, str, bool]], warn: int, check_chars
) -> list[SeatStats]:
    """Counts each seat's posts, once per kind.

    Args:
        posts: From `load_posts`.
        warn: The character mark above which a post runs long.
        check_chars: Hub function giving the characters of a post that are check output.

    Returns:
        One `SeatStats` per seat and kind that posted, in the order of `SEATS` then `KINDS`, so
        two runs line up without matching them by hand. A seat or kind with no posts in the range
        is left out rather than reported as zero, which would read as silence rather than absence.
    """
    out: list[SeatStats] = []
    for seat in SEATS:
        for kind, is_task in KINDS:
            texts = [
                text
                for _seq, speaker, text, tasky in posts
                if speaker == seat and tasky == is_task
            ]
            if not texts:
                continue
            lengths = sorted(len(text) for text in texts)
            total = sum(lengths) or 1
            out.append(
                SeatStats(
                    seat=seat,
                    kind=kind,
                    n=len(lengths),
                    mean=round(statistics.mean(lengths)),
                    median=int(statistics.median(lengths)),
                    p90=lengths[min(len(lengths) - 1, int(len(lengths) * 0.9))],
                    over=sum(1 for length in lengths if length > warn),
                    check_pct=round(
                        100 * sum(check_chars(text) for text in texts) / total
                    ),
                )
            )
    return out


@dataclass
class DeliveryStats:
    """One seat's delivery load: the characters the hub handed it at each of its turns.

    Fields are character counts of whole deliveries. `system_pct` is the share of them that came
    from the hub rather than from a seat - restart notes, task lines and the long-post note - so a
    board that shortens its prose can see whether the delivery still did not shrink. `entry_mean`
    divides the same characters by the entries received, which separates a table that got shorter
    from a quiet stretch where fewer posts arrived to read: only the first says anything about how
    a seat writes.
    """

    seat: str
    turns: int
    mean: int
    median: int
    p90: int
    total: int
    entry_mean: int
    system_pct: int


def load_entries(path: Path, since: int, until: int) -> list[tuple[int, str, str, str]]:
    """Returns `(seq, speaker, kind, text)` for every entry in the range.

    Args:
        path: The hub's transcript file, one JSON entry per line.
        since: First entry number to read, inclusive.
        until: Last entry number to read, exclusive.

    Returns:
        Entries oldest first, including hub and human lines, since a delivery carries those too.
        A line the transcript holds that is not a JSON object is left out, as in `load_posts`.

    Raises:
        OSError: The transcript cannot be read.
    """
    rows: list[tuple[int, str, str, str]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict):
            continue
        seq = entry.get("seq", 0)
        if since <= seq < until:
            rows.append((seq, entry.get("speaker") or "", entry.get("kind") or "",
                         entry.get("text") or ""))
    rows.sort()
    return rows


def measure_deliveries(entries: list[tuple[int, str, str, str]]) -> list[DeliveryStats]:
    """Counts what each seat received at its turns, from `load_entries`.

    Args:
        entries: From `load_entries`, any order.

    Returns:
        One `DeliveryStats` per seat that posted in the range, in `SEATS` order. A seat that never
        posted has no turns and is left out rather than reported as zero, which would read as an
        empty delivery rather than an absent seat.
    """
    entries = sorted(entries)
    out: list[DeliveryStats] = []
    for seat in SEATS:
        mine = [seq for seq, speaker, _kind, _text in entries if speaker == seat]
        if not mine:
            continue
        turns: list[tuple[int, int, int]] = []
        for index, seq in enumerate(mine):
            start = entries[0][0] if index == 0 else mine[index - 1] + 1
            chars = 0
            system = 0
            received = 0
            for eseq, speaker, kind, text in entries:
                if not start <= eseq < seq:
                    continue
                chars += len(text)
                received += 1
                if speaker not in SEATS or kind != "message":
                    system += len(text)
            turns.append((chars, system, received))
        lengths = sorted(chars for chars, _system, _n in turns)
        received_chars = sum(lengths)
        received = sum(n for _c, _s, n in turns)
        out.append(
            DeliveryStats(
                seat=seat,
                turns=len(turns),
                mean=round(statistics.mean(lengths)),
                median=int(statistics.median(lengths)),
                p90=lengths[min(len(lengths) - 1, int(len(lengths) * 0.9))],
                total=received_chars,
                # A seat that read nothing gets zero, not a division guarded to one: a run of
                # back-to-back turns is real, and `1` would report a character nobody wrote.
                entry_mean=round(received_chars / received) if received else 0,
                system_pct=(
                    round(100 * sum(s for _c, s, _n in turns) / received_chars)
                    if received_chars
                    else 0
                ),
            )
        )
    return out


def format_delivery_lines(stats: list[DeliveryStats]) -> list[str]:
    """Returns one line per seat in the voice of `scripts/check.py`, deliveries per turn.

    Args:
        stats: From `measure_deliveries`.

    Returns:
        A header naming what a delivery is, then `seat key=value | key=value` lines; a single line
        saying nothing was received when the range holds no turns, so an empty window cannot read
        as a seat that received nothing.
    """
    if not stats:
        return ["deliveries: no turns to report"]
    lines = ["deliveries: characters handed a seat at each turn, since its previous post"]
    for s in stats:
        lines.append(
            f"  {s.seat:10} turns={s.turns} mean={s.mean} median={s.median} p90={s.p90}"
            f" total={s.total} per-entry={s.entry_mean} system={s.system_pct}%"
        )
    return lines


def read_baseline(path: Path) -> dict[str, dict[str, dict[str, int]]]:
    """Returns the recorded numbers by seat and kind, empty when there is no baseline file.

    Args:
        path: `docs/notes/verbosity-baseline.md`, whose fenced json block holds the figures.

    Returns:
        Seat name to kind name to its recorded numbers. A file with no readable block answers
        with nothing rather than half a comparison, and unknown seats or kinds are left out.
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
    known = {kind for kind, _flag in KINDS}
    out: dict[str, dict[str, dict[str, int]]] = {}
    for seat, by_kind in seats.items() if isinstance(seats, dict) else []:
        if seat not in SEATS or not isinstance(by_kind, dict):
            continue
        kept = {
            kind: numbers
            for kind, numbers in by_kind.items()
            if kind in known and isinstance(numbers, dict)
        }
        if kept:
            out[seat] = kept
    return out


def write_baseline(
    path: Path, range_: tuple[int, int], warn: int, stats: list[SeatStats]
) -> None:
    """Records a baseline: the numbers, the range they cover and the mark they used.

    Args:
        path: Where to write, normally `docs/notes/verbosity-baseline.md`.
        range_: First and last entry counted, the latter exclusive.
        warn: The warning mark in force, which decides `over`.
        stats: The numbers to record, per seat and kind.
    """
    seats: dict[str, dict[str, dict[str, int]]] = {}
    for s in stats:
        seats.setdefault(s.seat, {})[s.kind] = {
            f.name: getattr(s, f.name) for f in fields(s)[2:]
        }
    payload = {"range": list(range_), "warn_chars": warn, "seats": seats}
    path.write_text(
        "# Verbosity baseline\n\n"
        "Recorded from the hub transcript for `scripts/post_metrics.py` to compare against.\n"
        "A post is a `message` entry by a seat taking turns; `task` rows are posts whose entry\n"
        f"carries `tasks` or `task_updates`, the ones the length rule reaches. `over` counts\n"
        f"posts above `{warn}` characters, and `check_pct` the share of characters the hub\n"
        "reads as check output. Regenerate with `--record` and commit the file, noting the\n"
        "window in the prose, so a later comparison is like for like.\n\n```json\n"
        + json.dumps(payload, indent=2)
        + "\n```\n",
        encoding="utf-8",
    )


def format_lines(
    stats: list[SeatStats],
    baseline: dict[str, dict[str, dict[str, int]]],
    warn: int,
) -> list[str]:
    """Returns one line per seat and kind, with the baseline's change where it names the pair.

    Args:
        stats: The numbers just measured.
        baseline: From `read_baseline`; no comparison text is added when it holds nothing.
        warn: The mark `over` was counted against, named so each line reads on its own.

    Returns:
        Lines in the voice of `scripts/check.py`: a header, then `seat kind key=value | vs base`.
    """
    lines = [f"posts mark={warn} | {len(stats)} rows"]
    for s in stats:
        line = (
            f"{s.seat} {s.kind} n={s.n} mean={s.mean} median={s.median} p90={s.p90} "
            f"over{warn}={s.over} check%={s.check_pct}"
        )
        base = baseline.get(s.seat, {}).get(s.kind)
        if base and "mean" in base:
            line += (
                f" | baseline mean={base['mean']} over={base.get('over')}"
                f" (delta {s.mean - int(base['mean']):+d})"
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
        0 after a count, 2 on a bad path, an unreadable transcript, an unknown kind, or a
        missing warning mark.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--since", type=int, default=0)
    parser.add_argument("--until", type=int, default=1 << 62)
    parser.add_argument("--kind", default="all", choices=["task", "discussion", "all"])
    parser.add_argument("--deliveries", action="store_true")
    parser.add_argument("--transcript", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--json", action="store_true", dest="as_json")
    try:
        opts = parser.parse_args(argv)
    except SystemExit as exit_:
        if exit_.code in (0, None):
            raise  # `--help` asked for usage and a clean stop: pass both through to the caller.
        print(
            "usage: post_metrics.py [--since N] [--until N] [--kind task|discussion|all]"
            " [--deliveries]",
            file=sys.stderr,
        )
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

    if opts.record and opts.kind != "all":
        print(
            "post metrics: --record writes the whole record; --kind would drop a kind from it",
            file=sys.stderr,
        )
        return 2

    if opts.deliveries and opts.record:
        print(
            "post metrics: --record writes post lengths; deliveries are not part of that record",
            file=sys.stderr,
        )
        return 2
    if opts.deliveries:
        # Deliberately before `_rules`: what a seat received is counted from the transcript alone,
        # so a broken or absent `length_check` cannot stop this half of the measurement.
        try:
            entries = load_entries(transcript, opts.since, opts.until)
        except OSError as exc:
            print(f"post metrics: cannot read: {exc}", file=sys.stderr)
            return 2
        stats = measure_deliveries(entries)
        if opts.as_json:
            print(json.dumps([asdict(s) for s in stats]))
            return 0
        print("\n".join(format_delivery_lines(stats)))
        return 0

    try:
        warn, check_chars = _rules(root)
        posts = load_posts(transcript, opts.since, opts.until)
    except OSError as exc:
        print(f"post metrics: cannot read: {exc}", file=sys.stderr)
        return 2

    stats = measure(posts, warn, check_chars)
    if opts.kind != "all":
        stats = [s for s in stats if s.kind == opts.kind]
    if opts.record:
        write_baseline(baseline_path, (opts.since, opts.until), warn, stats)
        print(f"post metrics: recorded {len(stats)} rows in {baseline_path}")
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
