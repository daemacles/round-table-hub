"""Tests for pure outbox queue parsing and HTTP reply decoding in `outbox.js`.

Drives `parseOutboxItems` and `parseHumanLineResponse` under Node ESM without requiring browser
storage or DOM APIs.
"""

import json
import subprocess
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_OUTBOX_JS = _ROOT / "src" / "roundtable" / "web" / "static" / "outbox.js"


def _run_node_esm(body: str) -> object:
    """Runs an async snippet against `outbox.js` under Node ESM and decodes JSON stdout."""
    script = (
        'import { pathToFileURL } from "node:url";'
        f"const mod = await import(pathToFileURL({json.dumps(str(_OUTBOX_JS))}).href);"
        f"{body}"
    )
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(out.stdout)


def test_parse_outbox_items_normalizes_and_filters_entries() -> None:
    payload = json.dumps(
        [
            {"id": "k1", "line": "  hello hub  ", "ts": "2026-12-05T10:00:00Z"},
            {"line": "   "},
            {"line": 42},
            {"line": "second"},
        ]
    )
    items = _run_node_esm(
        f"process.stdout.write(JSON.stringify(mod.parseOutboxItems({json.dumps(payload)})));"
    )
    assert isinstance(items, list) and len(items) == 2
    assert items[0] == {"id": "k1", "line": "hello hub", "ts": "2026-12-05T10:00:00Z"}
    assert items[1]["line"] == "second"
    assert items[1]["id"].startswith("ob-")
    assert items[1]["ts"]


def test_parse_outbox_items_handles_empty_and_corrupt_json() -> None:
    empty = _run_node_esm("process.stdout.write(JSON.stringify(mod.parseOutboxItems(null)));")
    corrupt = _run_node_esm(
        "const origWarn = console.warn; console.warn = () => {};"
        "try { process.stdout.write(JSON.stringify(mod.parseOutboxItems('{bad'))); }"
        "finally { console.warn = origWarn; }"
    )
    assert empty == []
    assert corrupt == []


def test_parse_human_line_response_decodes_success_4xx_and_5xx() -> None:
    body = """
    const mk = (ok, status, statusText, text) => ({
      ok, status, statusText, async text() { return text; },
    });
    const okJson = await mod.parseHumanLineResponse(mk(true, 200, "OK", '{"ok":true,"text":"sent"}'));
    const refusal4xx = await mod.parseHumanLineResponse(mk(false, 413, "Too Large", "payload too big"));
    let threw503 = false;
    try {
      await mod.parseHumanLineResponse(mk(false, 503, "Unavailable", "down"));
    } catch (err) {
      threw503 = err.message === "HTTP 503";
    }
    let threwBad200 = false;
    try {
      await mod.parseHumanLineResponse(mk(true, 200, "OK", "not json"));
    } catch (err) {
      threwBad200 = err.message === "Invalid JSON response from hub";
    }
    process.stdout.write(JSON.stringify({ okJson, refusal4xx, threw503, threwBad200 }));
    """
    res = _run_node_esm(body)
    assert res == {
        "okJson": {"ok": True, "text": "sent"},
        "refusal4xx": {"ok": False, "text": "Refused (HTTP 413): payload too big"},
        "threw503": True,
        "threwBad200": True,
    }
