"""Tests for pure alert preference and notification formatting helpers in `alerts.js`.

Exercises `parseAlertPrefs`, `notificationNoteText`, and `formatNewAskAlert` under Node ESM
without requiring browser Web Audio or Notification APIs.
"""

import json
import subprocess
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_ALERTS_JS = _ROOT / "src" / "roundtable" / "web" / "static" / "alerts.js"


def _call_alerts_helper(expr: str) -> object:
    """Evaluates an expression against `alerts.js` under Node ESM."""
    script = (
        'import { pathToFileURL } from "node:url";'
        f"const mod = await import(pathToFileURL({json.dumps(str(_ALERTS_JS))}).href);"
        f"process.stdout.write(JSON.stringify({expr}));"
    )
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(out.stdout)


def test_parse_alert_prefs_applies_defaults_and_recovers_from_bad_json() -> None:
    cases = _call_alerts_helper(
        "["
        "mod.parseAlertPrefs(null),"
        "mod.parseAlertPrefs('{bad'),"
        "mod.parseAlertPrefs('[]'),"
        "mod.parseAlertPrefs('{\"chime\":false}'),"
        "mod.parseAlertPrefs('{\"notify\":true}')"
        "]"
    )
    assert cases == [
        {"chime": True, "notify": False},
        {"chime": True, "notify": False},
        {"chime": True, "notify": False},
        {"chime": False, "notify": False},
        {"chime": True, "notify": True},
    ]


def test_notification_note_text_covers_all_permission_branches() -> None:
    notes = _call_alerts_helper(
        "["
        "mod.notificationNoteText('unsupported', false),"
        "mod.notificationNoteText('granted', true),"
        "mod.notificationNoteText('denied', false),"
        "mod.notificationNoteText('default', false)"
        "]"
    )
    assert notes == [
        "This browser has no desktop notifications.",
        "The browser allows notifications from this page.",
        "Blocked in the browser's site settings for this page.",
        "Turns on once you answer the browser's permission prompt.",
    ]


def test_format_new_ask_alert_handles_single_and_multiple_asks() -> None:
    single = _call_alerts_helper(
        "mod.formatNewAskAlert([{ id: 'A7', text: 'check queue' }])"
    )
    multi = _call_alerts_helper(
        "mod.formatNewAskAlert([{ id: 'A7', text: 'first' }, { id: 'A8', text: 'second' }])"
    )
    assert single == {"title": "New ask A7", "body": "A7: check queue"}
    assert multi == {"title": "2 new asks", "body": "A7: first\nA8: second"}
