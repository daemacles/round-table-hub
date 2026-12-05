"""Tests for `scripts/post_metrics.py`, the post-length count of the A18 follow-up.

The script decides what counts as a post, where a post stops being short, and which characters are
check output - three judgements that would otherwise live in a seat's recollection and drift with
it. Each is tested against a transcript written here, so a change to the script's definition shows
up as a failing test rather than a changed number in a post.

The mark and the classifier are the hub's own, read from `src/roundtable/length_check.py`; the
test that pins that reads is the one that matters most, because a metric that disagrees with the
warning it follows measures nothing.

The script is a standalone program, not an installed module, so it is imported by path.
"""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent


def _load():
    """Imports `scripts/post_metrics.py` by path and returns the module."""
    spec = importlib.util.spec_from_file_location(
        "post_metrics", _ROOT / "scripts" / "post_metrics.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    # Registered before execution because the script's dataclasses resolve their annotations
    # through `sys.modules`, and an unregistered module answers with None.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_PM = _load()


def transcript(tmp_path: Path, entries: list[dict]) -> Path:
    """Writes entries as the hub writes its transcript: one JSON object per line."""
    path = tmp_path / "session.jsonl"
    path.write_text("\n".join(json.dumps(e) for e in entries), encoding="utf-8")
    return path


def post(seq: int, speaker: str, text: str = "x") -> dict:
    """A seat's post, as the transcript holds it."""
    return {"seq": seq, "kind": "message", "speaker": speaker, "text": text}


# ----- What a post is -------------------------------------------------------------------------


def test_a_post_is_a_message_by_a_seat_and_nothing_else(tmp_path: Path) -> None:
    """Passes, system entries and the human's lines are excluded, and the range is honoured."""
    path = transcript(
        tmp_path,
        [
            post(10, "Claude", "a post"),
            {"seq": 11, "kind": "pass", "speaker": "Claude", "text": "Pass."},
            {"seq": 12, "kind": "system", "speaker": "hub", "text": "Round starts"},
            {"seq": 13, "kind": "message", "speaker": "jim", "text": "a human line"},
            post(14, "Gemini", "another post"),
            "not json at all",
            json.dumps("a line that is JSON but not an entry"),
        ],
    )
    found = _PM.load_posts(path, 0, 1 << 62)
    assert [(seq, seat) for seq, seat, _text in found] == [
        (10, "Claude"),
        (14, "Gemini"),
    ]


def test_the_range_excludes_entries_outside_it(tmp_path: Path) -> None:
    """`--since` is inclusive and `--until` exclusive, so windows do not double-count."""
    path = transcript(tmp_path, [post(n, "Claude") for n in (100, 200, 300)])
    assert [seq for seq, _s, _t in _PM.load_posts(path, 200, 300)] == [200]


# ----- What the counts mean --------------------------------------------------------------------


def test_only_posts_above_the_mark_count_as_long(tmp_path: Path) -> None:
    """`over` uses the hub's mark, and the mark itself is not over it.

    `length_check` warns above the mark and not at it, and the count draws the same line.
    """
    path = transcript(
        tmp_path,
        [
            post(1, "Claude", "a" * 10),
            post(2, "Claude", "a" * 50),
            post(3, "Claude", "a" * 51),
        ],
    )
    (stats,) = _PM.measure(_PM.load_posts(path, 0, 1 << 62), 50, lambda text: 0)
    assert (stats.n, stats.over) == (3, 1)


def test_check_output_share_is_a_share_of_characters(tmp_path: Path) -> None:
    """Half the characters classified as check output reads as 50%.

    That share is what separates pasted output from narration, the two causes A18 asks to tell
    apart.
    """

    def half_as_check(text: str) -> int:
        return len(text) // 2

    path = transcript(tmp_path, [post(1, "Gemini", "a" * 200)])
    (stats,) = _PM.measure(_PM.load_posts(path, 0, 1 << 62), 50, half_as_check)
    assert stats.check_pct == 50


def test_a_seat_that_never_posted_is_not_reported(tmp_path: Path) -> None:
    """A zero would read as a seat that went quiet on purpose; absence reads as no data."""
    path = transcript(tmp_path, [post(1, "Claude")])
    assert [
        s.seat for s in _PM.measure(_PM.load_posts(path, 0, 1 << 62), 50, lambda t: 0)
    ] == ["Claude"]


# ----- One source of truth with the warning ----------------------------------------------------


def test_the_mark_and_the_classifier_are_the_hub_s_ones() -> None:
    """Reads the same module the hub warns from, so the metric cannot drift from the warning."""
    from roundtable import length_check

    warn, check_chars = _PM._rules(_ROOT)
    assert warn == length_check.WARN_CHARS
    long_post = "479 passed in 21.47s\n" + "finding: the loop reads ids twice\n"
    assert check_chars(long_post) == length_check.check_output_chars(long_post) > 0


def test_a_missing_module_refuses_rather_than_guessing(tmp_path: Path) -> None:
    """Outside a repository there is no mark to count against, and an invented one would lie."""
    with pytest.raises(SystemExit):
        _PM._rules(tmp_path)


# ----- The baseline file -----------------------------------------------------------------------


def test_a_recorded_baseline_reads_back_identically(tmp_path: Path) -> None:
    """`--record` and the comparison have to agree, or the delta line is invented."""
    path = transcript(tmp_path, [post(n, "Claude", "a" * 3000) for n in (1, 2)])
    stats = _PM.measure(_PM.load_posts(path, 0, 1 << 62), 2500, lambda text: 0)
    out = tmp_path / "baseline.md"
    _PM.write_baseline(out, (1, 3), 2500, stats)
    assert _PM.read_baseline(out) == {
        "Claude": {
            "n": 2,
            "mean": 3000,
            "median": 3000,
            "p90": 3000,
            "over": 2,
            "check_pct": 0,
        }
    }


def test_a_baseline_without_numbers_compares_against_nothing(tmp_path: Path) -> None:
    """Prose alone is not numbers: an unreadable block means no delta, not a delta of zero."""
    prose = tmp_path / "baseline.md"
    prose.write_text(
        "# Verbosity baseline\n\nNothing recorded yet.\n", encoding="utf-8"
    )
    assert _PM.read_baseline(prose) == {}
    assert _PM.read_baseline(tmp_path / "absent.md") == {}


def test_the_compared_line_names_the_mark_and_the_change(tmp_path: Path) -> None:
    """One line per seat, readable on its own in a post, is the whole point of the script."""
    path = transcript(tmp_path, [post(1, "Claude", "a" * 4000)])
    stats = _PM.measure(_PM.load_posts(path, 0, 1 << 62), 2500, lambda text: 0)
    lines = _PM.format_lines(stats, {"Claude": {"mean": 3800, "over": 9}}, 2500)
    assert lines[0] == "posts mark=2500 | 1 seats"
    assert "Claude n=1 mean=4000" in lines[1] and "over2500=1" in lines[1]
    assert "baseline mean=3800 over=9 (delta +200)" in lines[1]


# ----- Running it ------------------------------------------------------------------------------


def test_a_missing_transcript_is_a_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    """Exit 2 means the run measured nothing, which is different from measuring nothing."""
    assert _PM.main(["--transcript", str(tmp_path / "absent.jsonl")]) == 2
    assert "no transcript" in capsys.readouterr().err


def test_the_repository_has_a_baseline_the_script_can_read(tmp_path: Path) -> None:
    """The committed baseline names all three seats, so a first run compares rather than reports."""
    baseline = _PM.read_baseline(_ROOT / "docs" / "notes" / "verbosity-baseline.md")
    assert set(baseline) == {"QwenFlash", "Claude", "Gemini"}
    assert all(baseline[s]["n"] > 0 for s in baseline)
