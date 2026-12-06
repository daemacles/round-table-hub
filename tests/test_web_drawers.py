"""Tests for pure tasks and asks drawer helpers in `tasks.js` and `asks.js`.

Exercises `formatLeaseRemaining`, `taskStatusDisplay`, `sortTasksDesc`, `asksSignature`, and
`sortAsksDesc` under Node ESM without requiring browser DOM APIs.
"""

import json
import subprocess
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_TASKS_JS = _ROOT / "src" / "roundtable" / "web" / "static" / "tasks.js"
_ASKS_JS = _ROOT / "src" / "roundtable" / "web" / "static" / "asks.js"


def _call_drawer_helpers(expr: str) -> object:
    """Evaluates an expression against `tasks.js` and `asks.js` under Node ESM."""
    script = (
        'import { pathToFileURL } from "node:url";'
        f"const tasks = await import(pathToFileURL({json.dumps(str(_TASKS_JS))}).href);"
        f"const asks = await import(pathToFileURL({json.dumps(str(_ASKS_JS))}).href);"
        f"process.stdout.write(JSON.stringify({expr}));"
    )
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(out.stdout)


def test_format_lease_remaining_covers_all_buckets() -> None:
    now_iso = "2026-12-05T10:00:00Z"
    res = _call_drawer_helpers(
        f"((now) => ["
        f"tasks.formatLeaseRemaining(null, now),"
        f"tasks.formatLeaseRemaining('bad-date', now),"
        f"tasks.formatLeaseRemaining('2026-12-05T09:59:00Z', now),"
        f"tasks.formatLeaseRemaining('2026-12-05T10:00:30Z', now),"
        f"tasks.formatLeaseRemaining('2026-12-05T10:15:00Z', now),"
        f"tasks.formatLeaseRemaining('2026-12-05T12:05:00Z', now)"
        f"])(Date.parse({json.dumps(now_iso)}))"
    )
    assert res == ["", "", "expired", "<1m left", "15m left", "2h 5m left"]


def test_task_status_display_covers_all_states() -> None:
    labels = _call_drawer_helpers(
        "["
        "tasks.taskStatusDisplay({ status: 'pushed' }).label,"
        "tasks.taskStatusDisplay({ status: 'claimed' }).label,"
        "tasks.taskStatusDisplay({ status: 'merged' }).label,"
        "tasks.taskStatusDisplay({ status: 'cancelled' }).label,"
        "tasks.taskStatusDisplay({ status: 'open', runnable: true }).label,"
        "tasks.taskStatusDisplay({ status: 'open', runnable: false }).label"
        "]"
    )
    assert labels == ["pushed", "claimed", "merged", "cancelled", "ready", "blocked"]


def test_asks_signature_joins_id_status_and_text() -> None:
    sig = _call_drawer_helpers(
        "asks.asksSignature(["
        "{ id: 'A1', status: 'open', text: 'first' },"
        "{ id: 'A2', status: 'open', text: 'second' }"
        "])"
    )
    assert sig == "A1:open:first|A2:open:second"


def test_sort_tasks_desc_orders_newest_first_without_mutating() -> None:
    res = _call_drawer_helpers(
        "(() => {"
        "const raw = ["
        "{ id: 'T1', seq: 10 },"
        "{ id: 'T10', seq: 40 },"
        "{ id: 'T2', seq: 20 },"
        "{ id: 'T9', seq: 30 },"
        "{ id: 'X', seq: 5 },"
        "{ id: 'Y', seq: 15 }"
        "];"
        "const sorted = tasks.sortTasksDesc(raw);"
        "return {"
        "sorted: sorted.map((t) => t.id),"
        "raw: raw.map((t) => t.id)"
        "};"
        "})()"
    )
    assert res == {
        "sorted": ["T10", "T9", "T2", "T1", "Y", "X"],
        "raw": ["T1", "T10", "T2", "T9", "X", "Y"],
    }


def test_sort_asks_desc_orders_newest_first_without_mutating() -> None:
    res = _call_drawer_helpers(
        "(() => {"
        "const raw = ["
        "{ id: 'A1', seq: 10 },"
        "{ id: 'A10', seq: 40 },"
        "{ id: 'A2', seq: 20 },"
        "{ id: 'X', seq: 5 },"
        "{ id: 'Y', seq: 15 }"
        "];"
        "const sorted = asks.sortAsksDesc(raw);"
        "return {"
        "sorted: sorted.map((a) => a.id),"
        "raw: raw.map((a) => a.id)"
        "};"
        "})()"
    )
    assert res == {
        "sorted": ["A10", "A2", "A1", "Y", "X"],
        "raw": ["A1", "A10", "A2", "X", "Y"],
    }
