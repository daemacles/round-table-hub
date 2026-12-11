"""Tests for the reading that judges whether the #8032 hub changes help.

Jim approved one script so every reading uses the same method (entries 8274 and 8303).
These tests pin what each count means on a small transcript: which automatic yields fall
in the grace window, which posts count as prose decision requests or passes over the
human, that only a settled pause stops the running clock, and that refusals come from
the hub's log within the span.
"""

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import meta_metrics

from roundtable import messages

T0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def stamp(seconds: float) -> str:
    """The transcript time `seconds` after the test's start."""
    return (T0 + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


class Script:
    """Builds a transcript one entry at a time, numbering and timing each."""

    def __init__(self) -> None:
        self.entries: list[dict] = []

    def add(self, at: float, speaker: str, kind: str, text: str = "", **extra) -> None:
        self.entries.append(
            {
                "seq": len(self.entries) + 1,
                "ts": stamp(at),
                "speaker": speaker,
                "kind": kind,
                "text": text,
                "round": 1,
                **extra,
            }
        )

    def event(self, at: float, text: str = "hub", **event) -> None:
        self.add(at, "hub", "system", text, event=event)

    def write(self, path: Path) -> Path:
        path.write_text("".join(json.dumps(e) + "\n" for e in self.entries))
        return path


def counts_of(script: Script) -> dict[str, int]:
    return meta_metrics.measure(script.entries, "jim", 60).counts


def test_an_automatic_yield_counts_in_grace_only_after_the_seats_own_work_ended() -> (
    None
):
    s = Script()
    s.event(0, type="heads_down", name="a", task="T1")
    s.event(100, type="heads_down_end", name="a", task="T1")
    # Within 60 s of a's own lease ending: the case the grace window removes.
    s.event(130, type="heads_down", name="a", task=None, auto=True)
    s.event(160, type="heads_down_end", name="a", task=None)
    # Right after returning from that yield, which opens no window.
    s.event(170, type="heads_down", name="a", task=None, auto=True)
    s.event(200, type="heads_down_end", name="a", task=None)
    # Long after its own work ended, and another seat's yield with no lease before it.
    s.event(400, type="heads_down", name="a", task=None, auto=True)
    s.event(410, type="heads_down", name="b", task=None, auto=True)
    counts = counts_of(s)
    assert counts["auto_yields"] == 4
    assert counts["auto_yields_in_grace"] == 1


def test_a_landing_end_opens_the_grace_window_too() -> None:
    s = Script()
    s.event(0, type="heads_down", name="a", task=None, landing=True)
    s.event(50, type="heads_down_end", name="a", task=None)
    s.event(80, type="heads_down", name="a", task=None, auto=True)
    assert counts_of(s)["auto_yields_in_grace"] == 1


def test_posts_are_sorted_into_asks_prose_requests_and_passes_over_the_human() -> None:
    s = Script()
    s.add(0, "a", "message", "@jim, should we ship A or B? Please decide.")
    s.add(10, "a", "message", "@jim, should we ship A or B?", asks=["Pick A or B"])
    s.add(20, "b", "message", "The suite passed.")
    s.add(30, "jim", "message", "ship A")
    s.event(31, type="round_first")
    s.add(40, "a", "pass")
    s.add(50, "b", "pass", "summary", catchup=True)
    # A private line to one seat is not a line the table answers.
    s.add(60, "jim", "message", "psst", to="b")
    s.add(70, "b", "pass")
    counts = counts_of(s)
    assert counts["seat_messages"] == 3
    assert counts["messages_with_asks"] == 1
    assert counts["prose_asks_without_asks"] == 1
    assert counts["seat_passes"] == 3
    assert counts["passes_after_human_line"] == 1
    assert counts["seat_catchups"] == 1


def test_waits_pauses_and_late_catch_ups_are_counted() -> None:
    s = Script()
    s.event(0, type="wait_for_message", name="a")
    s.event(1, type="pause", reason=messages.reason_all_passed())
    s.event(2, "Earlier catch-up (written at #7 by a):\n* x", type="catchup")
    s.event(3, "Since the last pause", type="catchup")
    counts = counts_of(s)
    assert counts["waits_for_message"] == 1
    assert counts["pauses"] == 1
    assert counts["hub_catchups"] == 2
    assert counts["late_catchups_kept"] == 1


def test_only_a_settled_pause_stops_the_running_clock() -> None:
    s = Script()
    s.add(0, "a", "message", "start")
    # A pause while a seat works heads down: the table is still busy.
    s.event(1800, type="pause", reason=messages.reason_all_heads_down())
    s.event(3600, type="resume")
    # A pause for the human: an hour of waiting that is not counted.
    s.event(5400, type="pause", reason=messages.reason_all_passed())
    s.event(9000, type="resume")
    s.add(10800, "a", "pass")
    report = meta_metrics.measure(s.entries, "jim", 60)
    assert report.running_hours == 2.0
    assert report.per_hour()["seat_messages"] == 0.5


def test_refusals_are_counted_from_the_log_within_the_span(tmp_path: Path) -> None:
    s = Script()
    s.add(0, "a", "message", "start")
    s.add(600, "a", "pass")
    log = tmp_path / "hub.log"
    log.write_text(
        f"{stamp(-60)[:19]}Z refused: No catch-up is due: before the span\n"
        f"{stamp(60)[:19]}Z refused: No catch-up is due: it is written only when\n"
        f"{stamp(120)[:19]}Z refused: Nothing was posted: this reads as a decision\n"
        f"{stamp(180)[:19]}Z refused: Nothing was posted: the human wrote during your turn\n"
        f"{stamp(240)[:19]}Z event: an unrelated line\n"
        "not a timestamped line\n"
    )
    report = meta_metrics.measure(s.entries, "jim", 60, log)
    assert report.refusals == {
        "prose_ask": 1,
        "pass_over_human": 1,
        "catchup_not_due": 1,
        "after_auto_heads_down": 0,
    }


def test_the_command_line_reads_a_span_and_reports_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    s = Script()
    s.add(0, "a", "message", "one")
    s.add(1800, "b", "pass")
    s.add(3600, "a", "message", "three")
    path = s.write(tmp_path / "t.jsonl")
    assert meta_metrics.main(["--transcript", str(path), "--from", "2", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert (out["first_seq"], out["last_seq"]) == (2, 3)
    assert out["counts"]["seat_messages"] == 1
    assert out["per_hour"]["seat_messages"] == 2.0
    assert out["refusals"] is None


def test_the_command_line_text_names_the_span_and_a_missing_log(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    s = Script()
    s.add(0, "a", "message", "one")
    s.add(3600, "a", "pass")
    path = s.write(tmp_path / "t.jsonl")
    assert meta_metrics.main(["--transcript", str(path)]) == 0
    out = capsys.readouterr().out
    assert "Entries #1-#2" in out and "1.0 running hours" in out
    assert "no hub log given" in out


def test_an_empty_span_or_unreadable_transcript_exits_2(tmp_path: Path) -> None:
    s = Script()
    s.add(0, "a", "message", "one")
    path = s.write(tmp_path / "t.jsonl")
    assert meta_metrics.main(["--transcript", str(path), "--from", "5"]) == 2
    assert meta_metrics.main(["--transcript", str(tmp_path / "missing.jsonl")]) == 2
