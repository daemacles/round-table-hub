"""Unit tests for browser guard helpers in `scripts/ui_check.py`.

Verifies that page errors, console errors, invalid JavaScript MIME types, and script load
failures recorded over CDP raise failures rather than passing silently.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "ui_check.py"


def _load_ui_check():
    spec = importlib.util.spec_from_file_location("ui_check", _SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


ui_check = _load_ui_check()


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("text/javascript", True),
        ("application/javascript", True),
        ("text/javascript; charset=utf-8", True),
        ("APPLICATION/JAVASCRIPT; charset=utf-8", True),
        ("text/plain", False),
        ("text/html; charset=utf-8", False),
        ("", False),
        (None, False),
    ],
)
def test_is_valid_js_mime_accepts_only_javascript_media_types(
    header: str | None, expected: bool
) -> None:
    """Wrong script MIME types cause browsers to refuse classic or module scripts."""
    assert ui_check.is_valid_js_mime(header) is expected


def test_extract_script_urls_resolves_classic_and_module_scripts() -> None:
    """HTML script extraction must resolve both deferred and ES-module `<script src>` tags."""
    html = """
    <html><head>
      <script src="./static/vendor/marked.min.js" defer></script>
      <script type="module" src="./static/app.js"></script>
      <script src="./static/app.js"></script>
    </head></html>
    """
    urls = ui_check.extract_script_urls(html, "http://127.0.0.1:9999/ui/")
    assert urls == [
        "http://127.0.0.1:9999/ui/static/vendor/marked.min.js",
        "http://127.0.0.1:9999/ui/static/app.js",
    ]


def test_browser_guard_fails_on_page_error() -> None:
    """An uncaught page exception reported by `Runtime.exceptionThrown` must fail the run."""
    guard = ui_check.BrowserGuard()
    guard.record(
        {
            "method": "Runtime.exceptionThrown",
            "params": {
                "exceptionDetails": {
                    "text": "Uncaught",
                    "exception": {"description": "ReferenceError: boom is not defined"},
                }
            },
        }
    )
    with pytest.raises(AssertionError, match="page error: ReferenceError: boom"):
        guard.assert_clean()


def test_browser_guard_fails_only_on_console_error_level() -> None:
    """Non-error console output passes while `console.error` fails the run."""
    guard = ui_check.BrowserGuard()
    guard.record(
        {
            "method": "Runtime.consoleAPICalled",
            "params": {"type": "log", "args": [{"value": "ready"}]},
        }
    )
    guard.record(
        {
            "method": "Runtime.consoleAPICalled",
            "params": {"type": "warning", "args": [{"value": "minor"}]},
        }
    )
    guard.assert_clean()

    guard.record(
        {
            "method": "Runtime.consoleAPICalled",
            "params": {"type": "error", "args": [{"value": "failed to load"}]},
        }
    )
    with pytest.raises(AssertionError, match="console error: failed to load"):
        guard.assert_clean()


@pytest.mark.parametrize(
    ("status", "mime", "res_type", "url"),
    [
        (200, "text/plain", "Script", "http://127.0.0.1:9999/ui/static/app.js"),
        (404, "text/javascript", "Script", "http://127.0.0.1:9999/ui/static/missing.js"),
        (200, "text/html", "Other", "http://127.0.0.1:9999/ui/static/chunk.js"),
    ],
)
def test_browser_guard_fails_on_bad_script_status_or_mime(
    status: int, mime: str, res_type: str, url: str
) -> None:
    """Every `.js` or Script response must arrive HTTP 200 with a JavaScript MIME type."""
    guard = ui_check.BrowserGuard()
    guard.record(
        {
            "method": "Network.responseReceived",
            "params": {
                "type": res_type,
                "response": {"url": url, "status": status, "mimeType": mime},
            },
        }
    )
    with pytest.raises(AssertionError, match="script load/MIME error"):
        guard.assert_clean()


def test_browser_guard_fails_on_script_loading_failed() -> None:
    """Aborted or blocked script loads must fail `BrowserGuard.assert_clean`."""
    guard = ui_check.BrowserGuard()
    guard.record(
        {
            "method": "Network.loadingFailed",
            "params": {"type": "Script", "errorText": "net::ERR_ABORTED"},
        }
    )
    with pytest.raises(AssertionError, match="net::ERR_ABORTED"):
        guard.assert_clean()


def test_browser_guard_passes_valid_scripts_and_non_script_assets() -> None:
    """Valid `.js` 200/304 responses populate `script_urls` and non-JS assets are ignored."""
    guard = ui_check.BrowserGuard()
    guard.record(
        {
            "method": "Network.responseReceived",
            "params": {
                "type": "Stylesheet",
                "response": {
                    "url": "http://127.0.0.1:9999/ui/static/app.css",
                    "status": 200,
                    "mimeType": "text/css",
                },
            },
        }
    )
    guard.record(
        {
            "method": "Network.responseReceived",
            "params": {
                "type": "Script",
                "response": {
                    "url": "http://127.0.0.1:9999/ui/static/app.js",
                    "status": 200,
                    "mimeType": "text/javascript",
                },
            },
        }
    )
    guard.record(
        {
            "method": "Network.responseReceived",
            "params": {
                "type": "Script",
                "response": {
                    "url": "http://127.0.0.1:9999/ui/static/vendor/mermaid.min.js",
                    "status": 304,
                    "mimeType": "text/javascript",
                },
            },
        }
    )
    guard.assert_clean()
    assert guard.script_urls == {
        "http://127.0.0.1:9999/ui/static/app.js",
        "http://127.0.0.1:9999/ui/static/vendor/mermaid.min.js",
    }


class _FakeWs:
    """Stub CDP WebSocket yielding pre-canned events before the command response."""

    def __init__(self, frames: list[dict[str, Any]]) -> None:
        self._frames = iter(frames)
        self.sent: list[dict[str, Any]] = []

    async def send(self, raw: str) -> None:
        self.sent.append(json.loads(raw))

    async def recv(self) -> str:
        return json.dumps(next(self._frames))


def test_cdp_client_records_interleaved_events_in_guard() -> None:
    """Events arriving while awaiting a CDP command response must reach `cdp.guard`."""
    ws = _FakeWs(
        [
            {
                "method": "Runtime.consoleAPICalled",
                "params": {"type": "error", "args": [{"value": "async boom"}]},
            },
            {"id": 1, "result": {"result": {"value": True}}},
        ]
    )
    cdp = ui_check.CdpClient(ws)

    async def run() -> None:
        await cdp.assert_no_browser_errors()

    with pytest.raises(AssertionError, match="console error: async boom"):
        asyncio.run(run())
