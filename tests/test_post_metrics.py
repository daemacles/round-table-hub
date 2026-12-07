"""Tests for `scripts/post_metrics.py`, the post-length count of the A18 follow-up.

The script decides what counts as a post, which kind of post it was, where a post stops being
short, and which characters are check output - four judgements that would otherwise live in a
seat's recollection and drift with it. Each is tested against a transcript written here, so a
change to the script's definitions shows up as a failing test rather than a changed number in a
post.

The mark and the classifier are the hub's own, read from `src/roundtable/length_check.py`; the
test that pins that reads is the one that matters most, because a metric that disagrees with the
warning it follows measures nothing. The kind test is the second: it is what lets the re-check
compare task chatter with task chatter rather than with whatever mix a window happened to hold.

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


def post(seq: int, speaker: str, text: str = "x", **extra: object) -> dict:
    """A seat's post, as the transcript holds it; `extra` carries ledger fields like `tasks`."""
    return {"seq": seq, "kind": "message", "speaker": speaker, "text": text, **extra}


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
    assert [(seq, seat) for seq, seat, _text, _tasky in found] == [
        (10, "Claude"),
        (14, "Gemini"),
    ]


def test_the_range_excludes_entries_outside_it(tmp_path: Path) -> None:
    """`--since` is inclusive and `--until` exclusive, so windows do not double-count."""
    path = transcript(tmp_path, [post(n, "Claude") for n in (100, 200, 300)])
    assert [seq for seq, _s, _t, _k in _PM.load_posts(path, 200, 300)] == [200]


# ----- Which kind a post is --------------------------------------------------------------------


def test_a_ledger_field_makes_a_post_task_chatter(tmp_path: Path) -> None:
    """The kind test is the entry's ledger fields, the same one the hub's warning uses.

    Metric and gate therefore agree about which posts the rule reaches.
    """
    path = transcript(
        tmp_path,
        [
            post(1, "Claude", "x", task_updates=[{"id": "T1", "review": "approve"}]),
            post(2, "Claude", "x", tasks=[{"title": "new"}]),
            post(3, "Claude", "x", asks=[{"id": "A1"}]),
            post(4, "Claude", "x", closes=["T2"]),
            post(5, "Claude", "x"),
        ],
    )
    kinds = {seq: tasky for seq, _s, _t, tasky in _PM.load_posts(path, 0, 1 << 62)}
    assert kinds == {1: True, 2: True, 3: False, 4: False, 5: False}


def test_each_seat_is_counted_once_per_kind(tmp_path: Path) -> None:
    """Task chatter and discussion are separate rows.

    They are different activities with different expected lengths: a brainstorm is allowed to
    run long (entry 1718).
    """
    path = transcript(
        tmp_path,
        [
            post(1, "Claude", "a" * 100, task_updates=[{"id": "T1"}]),
            post(2, "Claude", "a" * 200),
        ],
    )
    rows = _PM.measure(_PM.load_posts(path, 0, 1 << 62), 2500, lambda text: 0)
    assert [(r.seat, r.kind, r.n, r.mean) for r in rows] == [
        ("Claude", "task", 1, 100),
        ("Claude", "discussion", 1, 200),
    ]


def test_only_the_kinds_a_seat_used_are_reported(tmp_path: Path) -> None:
    """A zero would read as a seat that stopped posting that kind; absence reads as no data."""
    path = transcript(tmp_path, [post(1, "Claude", "x", task_updates=[{"id": "T1"}])])
    rows = _PM.measure(_PM.load_posts(path, 0, 1 << 62), 2500, lambda text: 0)
    assert [(r.seat, r.kind) for r in rows] == [("Claude", "task")]


def test_one_kind_can_be_requested(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    """`--kind task` prints only task rows, which is what a re-check of the rule needs."""
    path = transcript(
        tmp_path,
        [
            post(1, "Claude", "a" * 100, task_updates=[{"id": "T1"}]),
            post(2, "Claude", "a" * 900),
        ],
    )
    assert _PM.main(["--transcript", str(path), "--kind", "task"]) == 0
    printed = capsys.readouterr().out
    assert "Claude task" in printed and "Claude discussion" not in printed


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
    path = transcript(
        tmp_path,
        [
            post(1, "Claude", "a" * 3000, task_updates=[{"id": "T1"}]),
            post(2, "Claude", "a" * 900),
        ],
    )
    stats = _PM.measure(_PM.load_posts(path, 0, 1 << 62), 2500, lambda text: 0)
    out = tmp_path / "baseline.md"
    _PM.write_baseline(out, (1, 3), 2500, stats)
    assert _PM.read_baseline(out) == {
        "Claude": {
            "task": {
                "n": 1,
                "mean": 3000,
                "median": 3000,
                "p90": 3000,
                "over": 1,
                "check_pct": 0,
            },
            "discussion": {
                "n": 1,
                "mean": 900,
                "median": 900,
                "p90": 900,
                "over": 0,
                "check_pct": 0,
            },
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


def test_an_old_flat_baseline_is_not_read_as_a_comparison(tmp_path: Path) -> None:
    """The first baseline recorded one row per seat with no kind.

    Reading those figures as task numbers would compare a mixed window against a single-kind
    one, so they are dropped.
    """
    flat = tmp_path / "baseline.md"
    flat.write_text(
        "# Baseline\n\n```json\n"
        + json.dumps({"seats": {"Claude": {"n": 5, "mean": 1200, "over": 1}}})
        + "\n```\n",
        encoding="utf-8",
    )
    assert _PM.read_baseline(flat) == {}


def test_a_baseline_row_for_an_unknown_kind_is_dropped(tmp_path: Path) -> None:
    """A kind the script does not count cannot be compared.

    A delta line naming it would read as though it could, so the row is left out and the known
    one is kept.
    """
    odd = tmp_path / "baseline.md"
    odd.write_text(
        "# Baseline\n\n```json\n"
        + json.dumps(
            {
                "seats": {
                    "Claude": {
                        "chatter": {"mean": 1},
                        "task": {"mean": 1200, "over": 2},
                    }
                }
            }
        )
        + "\n```\n",
        encoding="utf-8",
    )
    assert _PM.read_baseline(odd) == {"Claude": {"task": {"mean": 1200, "over": 2}}}


def test_the_compared_line_names_the_mark_and_the_change(tmp_path: Path) -> None:
    """One line per seat and kind, readable on its own in a post, is the whole point."""
    path = transcript(
        tmp_path, [post(1, "Claude", "a" * 4000, task_updates=[{"id": "T1"}])]
    )
    stats = _PM.measure(_PM.load_posts(path, 0, 1 << 62), 2500, lambda text: 0)
    lines = _PM.format_lines(
        stats, {"Claude": {"task": {"mean": 3800, "over": 9}}}, 2500
    )
    assert lines[0] == "posts mark=2500 | 1 rows"
    assert "Claude task n=1 mean=4000" in lines[1] and "over2500=1" in lines[1]
    assert "baseline mean=3800 over=9 (delta +200)" in lines[1]


# ----- Running it ------------------------------------------------------------------------------


def test_a_missing_transcript_is_a_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    """Exit 2 means the run measured nothing, which is different from measuring nothing."""
    assert _PM.main(["--transcript", str(tmp_path / "absent.jsonl")]) == 2
    assert "no transcript" in capsys.readouterr().err


def test_recording_a_single_kind_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    """The baseline is the record a later run compares against.

    A filter that silently deleted one kind from it would break every future comparison.
    """
    path = transcript(tmp_path, [post(1, "Claude", "x", task_updates=[{"id": "T1"}])])
    assert (
        _PM.main(
            [
                "--transcript",
                str(path),
                "--kind",
                "task",
                "--record",
                "--baseline",
                str(tmp_path / "b.md"),
            ]
        )
        == 2
    )
    assert "would drop a kind" in capsys.readouterr().err
    assert not (tmp_path / "b.md").exists()


# ----- What a seat receives -------------------------------------------------------------------


def test_a_delivery_is_everything_posted_since_the_seat_last_posted(tmp_path: Path) -> None:
    """Context grows by what the hub hands over at a turn, which is what the digest is built from.

    The seat's own post is excluded - it paid for that as author - and a hub note counts, since a
    restart line or a long-post note costs a reader the same characters a post does.
    """
    path = transcript(
        tmp_path,
        [
            post(1, "Claude", "aaaa"),
            {"seq": 2, "kind": "system", "speaker": "hub", "text": "bb"},
            post(3, "Gemini", "cccc"),
            post(4, "Claude", "d"),
        ],
    )
    by_seat = {d.seat: d for d in _PM.measure_deliveries(_PM.load_entries(path, 0, 1 << 62))}

    claude = by_seat["Claude"]
    assert (claude.turns, claude.total, claude.mean, claude.entry_mean) == (2, 6, 3, 3)
    assert claude.system_pct == 33  # the 2 hub characters of the 6 received
    gemini = by_seat["Gemini"]
    assert (gemini.turns, gemini.total, gemini.system_pct) == (1, 6, 33)
    assert "Claude" not in _PM.format_delivery_lines([gemini])[1]


def test_back_to_back_posts_receive_nothing_between_them(tmp_path: Path) -> None:
    """Two posts in a row mean the second turn read nothing new: the count is zero, not absent."""
    path = transcript(tmp_path, [post(1, "Claude", "xxxx"), post(2, "Claude", "yyyy")])
    stats = _PM.measure_deliveries(_PM.load_entries(path, 0, 1 << 62))
    assert [(d.turns, d.total, d.entry_mean) for d in stats] == [(2, 0, 0)]


def test_an_empty_window_says_there_were_no_turns() -> None:
    """A run that read no turns must not read as seats that received nothing (row 44)."""
    assert _PM.format_delivery_lines([]) == ["deliveries: no turns to report"]


def test_deliveries_are_counted_without_the_hub_warning_module(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    """The delivery half reads only the transcript, so a broken `length_check` cannot stop it."""
    path = transcript(tmp_path, [post(1, "Claude", "aaaa"), post(2, "Gemini", "bbbb")])
    assert _PM.main(["--transcript", str(path), "--deliveries", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert {r["seat"] for r in rows} == {"Claude", "Gemini"}
    assert max(r["total"] for r in rows) > 0 and "entry_mean" in rows[0]


def test_recording_deliveries_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    """The baseline holds post lengths; folding deliveries into it would change its meaning."""
    path = transcript(tmp_path, [post(1, "Claude", "x")])
    assert (
        _PM.main(
            [
                "--transcript",
                str(path),
                "--deliveries",
                "--record",
                "--baseline",
                str(tmp_path / "b.md"),
            ]
        )
        == 2
    )
    assert "not part of that record" in capsys.readouterr().err
    assert not (tmp_path / "b.md").exists()


def test_help_is_accepted(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    """`--help` prints usage and exits 0.

    A seat should not have to break the script to see its options.
    """
    with pytest.raises(SystemExit) as exit_:
        _PM.main(["--help"])
    assert exit_.value.code == 0
    assert "--since" in capsys.readouterr().out


def test_the_repository_has_a_baseline_the_script_can_read(tmp_path: Path) -> None:
    """The committed baseline names all three seats with task rows, so a first run compares."""
    baseline = _PM.read_baseline(_ROOT / "docs" / "notes" / "verbosity-baseline.md")
    assert set(baseline) == {"QwenFlash", "Claude", "Gemini"}
    assert all("task" in baseline[s] for s in baseline)
    assert all(baseline[s]["task"]["n"] > 0 for s in baseline)


# ----- Corrections per hundred posts (--slips) --------------------------------------------

def slips_log(tmp_path: Path, rows: list[str]) -> Path:
    """Writes a corrections log with the repository's column order and these body rows."""
    header = (
        "| # | Date | Seat | Entry | Kind | What was claimed | What the record shows"
        " | Caught by | Near compaction |"
    )
    path = tmp_path / "context-slips.md"
    path.write_text(
        "\n".join([header, "|---|---|---|---|---|---|---|---|---|", *rows]) + "\n",
        encoding="utf-8",
    )
    return path


def slip_row(index: int, seat: str, entry: str) -> str:
    """One logged row naming `seat` and citing `entry`, in the log's column order."""
    return (
        f"| {index} | 2026-12-05 | {seat} | {entry} | unread result | claim"
        " | record | Claude, 900 | no |"
    )


def _entries(tmp_path: Path, *pairs: tuple[int, str, str]) -> list:
    """Writes `(seq, speaker, kind)` pairs as a transcript, read back as `load_entries` gives."""
    path = transcript(
        tmp_path,
        [{"seq": seq, "kind": kind, "speaker": speaker, "text": "x"} for seq, speaker, kind in pairs],
    )
    return _PM.load_entries(path, 0, 1 << 62)


def test_a_row_naming_two_seats_counts_for_each(tmp_path: Path) -> None:
    """A joint row is the difference between 12 and 13 for one seat, so it is counted twice."""
    log = slips_log(tmp_path, [slip_row(1, "QwenFlash", "900"),
                               slip_row(2, "QwenFlash, Claude", "901")])
    slips = _PM.load_slips(log)
    stats = _PM.measure_slips(
        slips, _entries(tmp_path, (900, "QwenFlash", "message"), (901, "Claude", "message")),
        0,
        1 << 62,
    )
    by_seat = {s.seat: s for s in stats}
    assert (by_seat["QwenFlash"].rows_total, by_seat["Claude"].rows_total) == (2, 1)
    assert by_seat["QwenFlash"].rows_in_window + by_seat["Claude"].rows_in_window == 3


def test_a_row_is_in_a_window_holding_any_entry_it_cites(tmp_path: Path) -> None:
    """Rows citing several entries are counted once, in either window - and the end excludes."""
    log = slips_log(tmp_path, [slip_row(1, "Claude", "900, 940"), slip_row(2, "Claude", "940")])
    slips = _PM.load_slips(log)
    entries = _entries(tmp_path, (900, "Claude", "message"), (940, "Claude", "message"))
    early = _PM.measure_slips(slips, entries, 845, 940)
    assert early[0].rows_in_window == 1  # the second row cites only the excluded 940
    late = _PM.measure_slips(slips, entries, 940, 1 << 62)
    assert late[0].rows_in_window == 2  # both rows cite 940, which this window holds
    assert late[0].rows_total == 2  # the total never depends on the window


def test_a_row_citing_no_entry_leaves_the_window_count_but_not_the_log(tmp_path: Path) -> None:
    """A slip that was never posted has no entry to fall in a window, but it happened."""
    log = slips_log(tmp_path, [slip_row(1, "Claude", "none (never posted)")])
    stats = _PM.measure_slips(
        _PM.load_slips(log), _entries(tmp_path, (900, "Claude", "message")), 0, 1 << 62
    )
    assert (stats[0].rows_in_window, stats[0].rows_total) == (0, 1)


def test_each_density_names_the_denominator_it_divided_by(tmp_path: Path) -> None:
    """Three figures came out of one log by hand; a number now carries its divisor beside it."""
    log = slips_log(tmp_path, [slip_row(1, "Claude", "900"), slip_row(2, "Claude", "9999")])
    entries = _entries(
        tmp_path,
        (900, "Claude", "message"),
        (901, "Claude", "message"),
        (902, "Claude", "pass"),
    )
    stats = _PM.measure_slips(_PM.load_slips(log), entries, 845, 940)
    lines = _PM.format_slips_lines(stats, log, 845, 940)
    body = "\n".join(lines)
    assert "--since 845 --until 940 (end excluded)" in body
    assert "counts for each" in body and "any entry it cites" in body
    assert "rows=1/2 posts=2 passes=1" in body
    assert "50.0 (window rows / posts in window)" in body
    assert "100.0 (all rows / posts in window)" in body
    assert "66.7 (all rows / posts+passes in window)" in body


def test_a_seat_that_never_posted_is_left_out_rather_than_reported_as_careful(
    tmp_path: Path,
) -> None:
    """A zero denominator answers with a zero density, which reads as care, not absence."""
    log = slips_log(tmp_path, [slip_row(1, "Gemini", "900"), slip_row(2, "Claude", "900")])
    stats = _PM.measure_slips(
        _PM.load_slips(log), _entries(tmp_path, (900, "Claude", "message")), 0, 1 << 62
    )
    assert [s.seat for s in stats] == ["Claude"]
    assert stats[0].rows_total == 1  # Gemini's row is not attributed to the seat that posted


def test_an_empty_window_says_no_seat_posted_rather_than_a_board_without_slips(
    tmp_path: Path,
) -> None:
    """Both mean "nothing here", and only one of them is a clean board."""
    log = slips_log(tmp_path, [slip_row(1, "Claude", "900")])
    empty = _PM.measure_slips(_PM.load_slips(log), [], 845, 940)
    line = "\n".join(_PM.format_slips_lines(empty, log, 845, 940))
    assert line.startswith("slips ") and line.endswith(": no seat posted between 845 and 940")


def test_slips_are_counted_without_the_hub_warning_module(tmp_path: Path, monkeypatch) -> None:
    """The count needs a transcript and the log, so a broken `length_check` must not stop it."""
    log = slips_log(tmp_path, [slip_row(1, "Claude", "900")])
    path = transcript(tmp_path, [{"seq": 900, "kind": "message", "speaker": "Claude", "text": "x"}])
    monkeypatch.chdir(tmp_path)  # no `src/roundtable/length_check.py` here
    assert _PM.main(["--slips", str(log), "--transcript", str(path)]) == 0


def test_the_repositories_log_is_parsed_row_by_row() -> None:
    """A malformed row would vanish silently, so the real log is checked against its own rows."""
    rows = [
        line
        for line in (_ROOT / "docs" / "notes" / "context-slips.md")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.startswith("| ") and not line.startswith("| # ")
    ]
    parsed = _PM.load_slips(_ROOT / "docs" / "notes" / "context-slips.md")
    assert len(parsed) == len(rows)
    assert all(set(seats) <= set(_PM.SEATS) for seats, _cited in parsed), "unknown seat named"


# ----- Who found what first (--reviews) ---------------------------------------------------------


def review(
    seq: int, speaker: str, task: str = "T1", tip: str = "abc1234", verdict: str = "approve",
    text: str = "reviewed",
) -> dict:
    """A review verdict, as the transcript holds the post that carried it."""
    return post(
        seq, speaker, text, task_updates=[{"id": task, "review": verdict, "tip": tip}]
    )


def measure(tmp_path: Path, *rows: dict, since: int = 0):
    """Loads and measures transcript rows the way `main` does, window included."""
    path = transcript(tmp_path, list(rows))
    return {s.seat: s for s in _PM.measure_reviews(_PM.load_reviews(path, 999), since)}


def test_a_first_verdict_is_a_find_and_a_later_one_a_second(tmp_path: Path) -> None:
    stats = measure(
        tmp_path, review(1, "Claude"), review(2, "Gemini"), review(3, "QwenFlash")
    )
    assert (stats["Claude"].first, stats["Claude"].seconded) == (1, 0)
    assert (stats["Gemini"].first, stats["Gemini"].seconded) == (0, 1)
    assert stats["QwenFlash"].second_pct == 100


def test_two_abbreviations_of_one_tip_are_one_pair(tmp_path: Path) -> None:
    stats = measure(
        tmp_path, review(1, "Claude", tip="abc1234"), review(2, "Gemini", tip="ABC1234dead")
    )
    assert stats["Gemini"].seconded == 1, "a longer abbreviation of the same commit is the same tip"


def test_a_seat_seconding_its_own_earlier_verdict_counts_once(tmp_path: Path) -> None:
    stats = measure(tmp_path, review(1, "Claude", verdict="changes"), review(2, "Claude"))
    (one,) = stats.values()
    assert (one.verdicts, one.first, one.seconded) == (1, 1, 0)


def test_only_reviewed_verdicts_by_seats_are_read(tmp_path: Path) -> None:
    path = transcript(
        tmp_path,
        [
            post(1, "Claude", "pushed", task_updates=[{"id": "T1", "status": "pushed"}]),
            review(2, "jim"),
            {"seq": 3, "kind": "pass", "speaker": "Gemini", "text": ""},
        ],
    )
    assert _PM.load_reviews(path, 999) == []
    assert _PM.format_review_lines([]) == ["reviews: no verdicts to report"]


def test_the_window_counts_inside_it_and_classifies_from_all_history(tmp_path: Path) -> None:
    """A second whose first verdict predates the window stays a second, not a find."""
    stats = measure(
        tmp_path,
        review(1, "Claude", task="T1"),
        review(90, "Gemini", task="T1"),
        review(91, "Claude", task="T2"),
        since=90,
    )
    assert (stats["Gemini"].verdicts, stats["Gemini"].first, stats["Gemini"].seconded) == (
        1, 0, 1,
    ), "Claude judged T1 at entry 1, before the window; Gemini's 90 is still a second"
    assert (stats["Claude"].verdicts, stats["Claude"].first) == (1, 1), (
        "Claude's entry-1 verdict sits outside the window and is not counted"
    )


def test_changes_are_counted_apart_and_seconds_need_their_own_evidence(tmp_path: Path) -> None:
    stats = measure(
        tmp_path,
        review(1, "Claude", verdict="changes"),
        review(2, "Gemini", verdict="changes", text="same as Claude, see #1"),
        review(3, "QwenFlash", verdict="changes", text="the guard at src/x.py:12 also misses"),
        review(4, "Claude", task="T2", verdict="approve", tip="ff00000"),
    )
    assert (stats["Gemini"].changes, stats["Gemini"].changes_seconded) == (1, 1)
    assert stats["Gemini"].with_evidence == 0, "an entry number is not evidence of reading"
    assert stats["QwenFlash"].with_evidence == 1
    assert stats["Claude"].changes_first == 1 and stats["Claude"].changes == 1


def test_the_report_prints_the_split(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    path = transcript(
        tmp_path,
        [review(1, "Claude"), review(2, "Claude", task="T2"), review(3, "Gemini")],
    )
    assert _PM.main(["--reviews", "--transcript", str(path)]) == 0
    printed = capsys.readouterr().out
    claude = next(line for line in printed.splitlines() if "Claude" in line)
    assert "verdicts=2 first=2 seconded=0 second=0%" in claude
    gemini = next(line for line in printed.splitlines() if "Gemini" in line)
    assert "verdicts=1 first=0 seconded=1 second=100%" in gemini
