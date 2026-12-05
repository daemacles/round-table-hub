"""Tests for browser-side local time formatting in `src/roundtable/web/static/time.js`.

Jim asked for timestamps and deadlines to display in local time (PST for him)
while keeping the hub backend in UTC/GMT (transcript entry 849). These tests
drive `formatTime` under Node with explicit `TZ` environments to pin winter PST,
summer PDT, 24-hour midnight (`00:` not `24:`), turn-deadline UTC midnight
rollover, auto-detection of non-PST zones, and `holderBadge` wiring.
"""

import json
import os
import subprocess
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_APP_JS = _ROOT / "src" / "roundtable" / "web" / "static" / "app.js"
_TIME_JS = _ROOT / "src" / "roundtable" / "web" / "static" / "time.js"


def _run_format_time(tz: str, iso_ts: str, now_iso: str | None = None) -> str:
    """Invokes `formatTime` from `time.js` under Node ESM with `TZ` set."""
    script = (
        'import { pathToFileURL } from "node:url";'
        f"const {{ formatTime }} = await import(pathToFileURL({json.dumps(str(_TIME_JS))}).href);"
        f"const nowMs = {json.dumps(now_iso)} ? Date.parse({json.dumps(now_iso)}) : Date.now();"
        f"process.stdout.write(JSON.stringify(formatTime({json.dumps(iso_ts)}, nowMs)));"
    )
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        env={**os.environ, "TZ": tz},
        capture_output=True,
        text=True,
        check=True,
    )
    return str(json.loads(out.stdout))


def test_iso_timestamp_formats_in_pst_and_pdt() -> None:
    # Winter standard time (UTC-8) and summer daylight time (UTC-7).
    assert _run_format_time("America/Los_Angeles", "2026-12-05T01:17:15.123Z") == "17:17:15 PST"
    assert _run_format_time("America/Los_Angeles", "2026-07-05T01:17:15Z") == "18:17:15 PDT"


def test_midnight_uses_zero_hour_not_24() -> None:
    # `hourCycle: "h23"` keeps midnight as 00:xx:xx rather than 24:xx:xx.
    assert _run_format_time("America/Los_Angeles", "2026-12-05T08:05:10Z") == "00:05:10 PST"


def test_turn_deadline_converts_utc_clock_and_rolls_over_midnight() -> None:
    # Same UTC day: 01:17:15Z (in 600 s) -> 17:17:15 PST (in 600 s).
    assert (
        _run_format_time(
            "America/Los_Angeles",
            "01:17:15Z (in 600 s)",
            now_iso="2026-12-05T01:07:15Z",
        )
        == "17:17:15 PST (in 600 s)"
    )
    # Cross-midnight UTC rollover: at 23:55Z, 00:05Z is the next UTC day (16:05 PST, or
    # across a DST transition if applicable); on 2026-12-05 it is 16:05:00 PST.
    assert (
        _run_format_time(
            "America/Los_Angeles",
            "00:05:00Z (in 600 s)",
            now_iso="2026-12-05T23:55:00Z",
        )
        == "16:05:00 PST (in 600 s)"
    )


def test_timezone_is_autodetected_not_hardcoded_to_pst() -> None:
    assert _run_format_time("UTC", "2026-12-05T01:17:15Z") == "01:17:15 UTC"


def test_empty_and_non_timestamp_values_pass_through() -> None:
    assert _run_format_time("America/Los_Angeles", "") == ""
    assert _run_format_time("America/Los_Angeles", "never") == "never"


def test_holder_badge_passes_deadline_through_format_time() -> None:
    src = _APP_JS.read_text(encoding="utf-8")
    assert "formatTime(s.deadline)" in src
    assert "until ${s.deadline}" not in src
