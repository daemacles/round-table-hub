"""End-to-end headless Chrome verification script for the Round Table web UI.

Starts a temporary `roundtable-hub` process on a port from this script's own band, opens
`/ui/` in headless Chrome over the Chrome DevTools Protocol, waits deterministically for
hydration and lazy Mermaid rendering to finish, verifies Markdown, KaTeX, Mermaid node
labels, XSS sanitization,
lazy Mermaid loading, the roster badge for every seat state and the order those badges win
in, the chime and desktop notification for a pause and a new ask, and 1-20 line composer
resizing, and optionally saves a PNG screenshot.

Run via:
    uv run python scripts/ui_check.py [--screenshot PATH] [--calibrate]
"""

import argparse
import asyncio
import base64
import json
import random
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Self
from urllib.parse import urljoin, urlparse

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_child import start_hub, stop_hub

VENDOR_ASSETS = (
    "/ui/static/vendor/marked.min.js",
    "/ui/static/vendor/purify.min.js",
    "/ui/static/vendor/katex/katex.min.js",
    "/ui/static/vendor/katex/katex.min.css",
    "/ui/static/vendor/mermaid.min.js",
)

EXPECTED_ROSTER_BADGES: dict[str, str] = {
    "Vacant-Seat": "vacant",
    "Token-Holder": "your turn",
    "Leaving-Seat": "leaving",
    "Heads-Down-Seat": "heads down",
    "Skipped-Seat": "skipped",
    "Quiet-Seat": "quiet",
    "Waiting-Seat": "waiting",
}

MARKDOWN_DOM_PROBE_JS = """(() => {
  const svg = document.querySelector('#transcript .rt-mermaid-box svg');
  const links = Array.from(document.querySelectorAll('#transcript a'));
  return {
    xss: window.__xss ?? null,
    scripts: document.querySelectorAll('#transcript script').length,
    onerrorAttrs: document.querySelectorAll('#transcript [onerror]').length,
    jsLinks: links.filter(a => (a.getAttribute('href') || '').startsWith('javascript:')).length,
    headings: document.querySelectorAll('#transcript h3').length,
    tables: document.querySelectorAll('#transcript table').length,
    katexCount: document.querySelectorAll('#transcript .katex').length,
    mermaidLoaded: Boolean(window.mermaid),
    mermaidText: svg ? svg.textContent : '',
  };
})()"""

ROSTER_BADGES_PROBE_JS = """(() => {
  const badges = {};
  document.querySelectorAll('#roster-list li').forEach((row) => {
    const name = row.querySelector('.font-semibold')?.textContent || '?';
    const chip = row.querySelector('[data-seat-state]');
    badges[name] = chip ? chip.dataset.seatState : null;
  });
  return badges;
})()"""

HUB_ENTRY_PROBE_JS = """(() => {
  const span = Array.from(document.querySelectorAll('#transcript span.italic')).find(
    (s) => /^Round \\d+ starts with /.test(s.textContent),
  );
  return span ? {text: span.textContent, ws: getComputedStyle(span).whiteSpace} : null;
})()"""


def assert_markdown_xss_dom(dom: dict[str, Any]) -> None:
    """Verify rendered markdown, KaTeX, Mermaid labels, and XSS stripping.

    Args:
        dom: Summary dictionary returned by `MARKDOWN_DOM_PROBE_JS`.

    Raises:
        AssertionError: Any script survived or expected rendered output is missing.
    """
    assert dom["xss"] is None, f"XSS executed: {dom}"
    assert dom["scripts"] == 0, f"script tag survived: {dom}"
    assert dom["onerrorAttrs"] == 0, f"onerror survived: {dom}"
    assert dom["jsLinks"] == 0, f"javascript: link survived: {dom}"
    assert dom["headings"] >= 1 and dom["tables"] >= 1, dom
    assert dom["katexCount"] >= 2, dom
    assert dom["mermaidLoaded"] is True, dom
    assert "Alpha" in dom["mermaidText"] and "Beta" in dom["mermaidText"], (
        f"mermaid labels stripped from SVG: {dom['mermaidText'][:200]}"
    )


def assert_roster_badges(
    actual: dict[str, str | None],
    expected: dict[str, str] = EXPECTED_ROSTER_BADGES,
    wait_hold_s: Any = None,
) -> None:
    """Verify every seat state badge matches the expected state map.

    Args:
        actual: Observed seat-to-badge mapping collected from the roster DOM.
        expected: Expected seat-to-badge mapping; defaults to `EXPECTED_ROSTER_BADGES`.
        wait_hold_s: Optional hold timeout reported in failure diagnostics.

    Raises:
        AssertionError: Observed badges differ from `expected`.
    """
    assert actual == expected, {
        "expected": expected,
        "actual": actual,
        "wait_hold_s": wait_hold_s,
    }


def assert_auto_yield_badge(actual: dict[str, str | None], holder: str) -> None:
    """Verify the yielded seat's roster badge reads as an automatic yield.

    Args:
        actual: Observed seat-to-badge mapping collected from the roster DOM.
        holder: The seat name the hub reports as the holder that yielded.

    Raises:
        AssertionError: The badge is missing or reads as an ordinary heads-down lease.
    """
    assert actual.get(holder) == "heads-down auto", {
        "expected": f"heads-down auto for {holder}",
        "actual": actual,
    }


def assert_hub_entry_whitespace(hub_entry: dict[str, Any] | None) -> None:
    """Verify a hub transcript entry keeps line breaks via `pre-wrap`.

    Args:
        hub_entry: Observed span summary with text and whitespace style, or `None`.

    Raises:
        AssertionError: Entry was absent or did not compute `pre-wrap`.
    """
    assert hub_entry is not None, "no hub entry found in the transcript"
    assert hub_entry["ws"] == "pre-wrap", hub_entry


def check_http_assets(base: str) -> None:
    """Verify `/ui/`, every vendor asset, and every script MIME header.

    Args:
        base: Base HTTP URL of the running server, without a trailing slash.

    Raises:
        AssertionError: An asset returned non-200 or an invalid JS MIME header.
    """
    for asset in VENDOR_ASSETS:
        resp = httpx.get(f"{base}{asset}", timeout=5.0)
        assert resp.status_code == 200, (
            f"missing vendor asset {asset}: {resp.status_code}"
        )

    page_resp = httpx.get(f"{base}/ui/", timeout=5.0)
    assert page_resp.status_code == 200, (
        f"missing UI page /ui/: {page_resp.status_code}"
    )
    script_urls = list(
        dict.fromkeys(
            [
                *extract_script_urls(page_resp.text, f"{base}/ui/"),
                *(f"{base}{asset}" for asset in VENDOR_ASSETS if asset.endswith(".js")),
            ]
        )
    )
    for script_url in script_urls:
        sresp = httpx.get(script_url, timeout=5.0)
        assert sresp.status_code == 200, (
            f"missing script asset {script_url}: {sresp.status_code}"
        )
        content_type = sresp.headers.get("content-type")
        assert is_valid_js_mime(content_type), (
            f"invalid JS MIME type for {script_url}: {content_type!r}"
        )

JS_MIME_TYPES: frozenset[str] = frozenset({"application/javascript", "text/javascript"})


def is_valid_js_mime(content_type: str | None) -> bool:
    """Checks whether an HTTP content type header declares JavaScript.

    Args:
        content_type: Raw response content type header or CDP MIME string, or `None` when absent.

    Returns:
        `True` when the media type matches an accepted JavaScript type.
    """
    if not content_type:
        return False
    media = content_type.split(";", 1)[0].strip().lower()
    return media in JS_MIME_TYPES


class _ScriptSrcParser(HTMLParser):
    """Collects `src` attribute values from `<script>` tags in HTML order."""

    def __init__(self) -> None:
        super().__init__()
        self.sources: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "script":
            return
        for key, value in attrs:
            if key.lower() == "src" and value:
                self.sources.append(value)


def extract_script_urls(html: str, page_url: str) -> list[str]:
    """Resolves unique script URLs referenced by `<script src>` elements in HTML.

    Args:
        html: Page HTML markup served for the web client.
        page_url: Base URL used to resolve relative script paths.

    Returns:
        Deduplicated absolute URLs in document order.
    """
    parser = _ScriptSrcParser()
    parser.feed(html)
    seen: set[str] = set()
    urls: list[str] = []
    for raw in parser.sources:
        resolved = urljoin(page_url, raw)
        if resolved not in seen:
            seen.add(resolved)
            urls.append(resolved)
    return urls


def _header_ci(headers: dict[str, Any], target: str) -> str | None:
    for key, value in headers.items():
        if key.lower() == target:
            return str(value)
    return None


def _format_console_args(args: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for arg in args:
        if "value" in arg:
            parts.append(str(arg["value"]))
        elif "description" in arg:
            parts.append(str(arg["description"]))
        else:
            parts.append(str(arg.get("type", "")))
    return " ".join(part for part in parts if part)


class BrowserGuard:
    """Collects runtime exceptions, console errors, and invalid script responses from CDP events.

    Records events received between CDP commands on a single page session so every load and
    interaction can fail cleanly when Chrome hits a JS error or serves scripts with the wrong MIME.
    """

    def __init__(self) -> None:
        """Initializes empty error buckets for one Chrome session."""
        self.page_errors: list[str] = []
        self.console_errors: list[str] = []
        self.script_mime_errors: list[str] = []
        self.script_urls: set[str] = set()

    def record(self, msg: dict[str, Any]) -> None:
        """Inspects one CDP event frame and records any browser failure it carries.

        Args:
            msg: Decoded JSON object received on the Chrome DevTools WebSocket.
        """
        method = msg.get("method")
        params = msg.get("params") or {}
        if method == "Runtime.exceptionThrown":
            details = params.get("exceptionDetails") or {}
            exc = details.get("exception") or {}
            desc = exc.get("description") or details.get("text") or "uncaught page exception"
            self.page_errors.append(str(desc))
        elif method == "Runtime.consoleAPICalled" and params.get("type") == "error":
            text = _format_console_args(params.get("args") or []) or "console.error"
            self.console_errors.append(text)
        elif method == "Network.responseReceived":
            response = params.get("response") or {}
            url = str(response.get("url") or "")
            is_script = params.get("type") == "Script" or urlparse(url).path.endswith(".js")
            if not is_script:
                return
            self.script_urls.add(url)
            status = response.get("status")
            headers = response.get("headers") or {}
            mime = response.get("mimeType") or _header_ci(headers, "content-type")
            if status not in (200, 304) or not is_valid_js_mime(mime):
                self.script_mime_errors.append(
                    f"{url} status={status!r} mime={mime!r}"
                )
        elif method == "Network.loadingFailed" and params.get("type") == "Script":
            reason = params.get("errorText") or "script load failed"
            self.script_mime_errors.append(str(reason))

    def errors(self) -> list[str]:
        """Returns all recorded browser errors prefixed by guard category."""
        return [
            *(f"page error: {item}" for item in self.page_errors),
            *(f"console error: {item}" for item in self.console_errors),
            *(f"script load/MIME error: {item}" for item in self.script_mime_errors),
        ]

    def assert_clean(self) -> None:
        """Raises `AssertionError` if any page, console, or script MIME error was observed."""
        found = self.errors()
        assert not found, "browser guards failed:\n" + "\n".join(found)

# Headless Chrome has no audio to hear and no notification permission to grant, so the alert
# scenario counts oscillator nodes and Notification constructions instead. `requestPermission`
# moves `permission` to granted the way a browser does, because the page re-reads it rather
# than trusting the click. A page reload clears these stubs along with every other value.
ALERT_STUB_JS = """(() => {
  window.__audioNodes = 0;
  window.__desktopNotes = [];
  window.__notifAsked = false;
  class FakeAudioContext {
    constructor() { this.state = 'running'; this.destination = {}; }
    get currentTime() { return 0; }
    resume() { return Promise.resolve(); }
    createOscillator() {
      window.__audioNodes += 1;
      return {
        type: 'sine',
        frequency: {},
        connect() { return this; },
        start() {},
        stop() {},
      };
    }
    createGain() {
      return {
        gain: { setValueAtTime() {}, exponentialRampToValueAtTime() {} },
        connect() { return this; },
      };
    }
  }
  window.AudioContext = FakeAudioContext;
  window.webkitAudioContext = FakeAudioContext;
  class FakeNotification {
    constructor(title, options) {
      window.__desktopNotes.push({ title, body: (options || {}).body });
    }
    static requestPermission() {
      window.__notifAsked = true;
      this.permission = 'granted';
      return Promise.resolve('granted');
    }
  }
  FakeNotification.permission = 'default';
  window.Notification = FakeNotification;
})()"""

ALERT_COUNT_JS = (
    "({nodes: window.__audioNodes, notes: window.__desktopNotes.length,"
    " last: window.__desktopNotes[window.__desktopNotes.length - 1]})"
)

TEST_PAYLOAD = """### Rendered Heading
| Key | Value |
|---|---|
| mode | offline |

<script>window.__xss=1</script>
<img src=x onerror="window.__xss=2">
[badlink](javascript:window.__xss=3)

Inline math $E=mc^2$ and display math:
$$\\sum_{i=1}^n i$$

```mermaid
graph LR
  Alpha --> Beta
```"""


# The hubs and browsers this script starts take ports from a fixed band below the
# kernel's ephemeral range. A port the kernel picks for `bind(0)` comes from that range,
# so it could be handed to another socket in the second between this script closing its
# probe and the hub binding it, the race T383 removed for test hubs (transcript entry
# #7884). The band also sits below the test hubs' band in `tests/conftest.py`, so a UI
# check run beside the test suite never takes a test hub's port.
_PORT_BAND = range(19000, 20000)
# Where the next search starts. It begins at a random point so that two UI checks run at
# once do not walk the band in step, and moves on past each port handed out.
_port_cursor = random.randrange(len(_PORT_BAND))


def ephemeral_range() -> tuple[int, int]:
    """Returns the first and last port the kernel picks from for sockets that name none.

    Linux publishes its range; elsewhere this assumes the IANA dynamic range, 49152 to
    65535, which macOS and Windows use.
    """
    try:
        low, high = Path("/proc/sys/net/ipv4/ip_local_port_range").read_text().split()
        return int(low), int(high)
    except (OSError, ValueError):
        return 49152, 65535


def free_port() -> int:
    """Returns a TCP port on 127.0.0.1 that nothing is listening on right now.

    The port comes from this script's band, so the kernel will not hand it to another
    socket before the hub or browser it is meant for binds it, and a port is handed out
    again only after the search has gone round the whole band.

    Raises:
        RuntimeError: Every port in the band is in use, or the kernel's ephemeral range
            reaches down into the band, where the race this band avoids would return.
    """
    global _port_cursor
    if ephemeral_range()[0] < _PORT_BAND.stop:
        raise RuntimeError(
            f"the kernel's ephemeral range starts at {ephemeral_range()[0]}, inside the "
            f"UI check's port band {_PORT_BAND.start} to {_PORT_BAND.stop - 1}"
        )
    for step in range(len(_PORT_BAND)):
        port = _PORT_BAND[(_port_cursor + step) % len(_PORT_BAND)]
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                continue
        _port_cursor = (_port_cursor + step + 1) % len(_PORT_BAND)
        return port
    raise RuntimeError(
        f"every port from {_PORT_BAND.start} to {_PORT_BAND.stop - 1} is in use"
    )


class CdpClient:
    """Minimal Chrome DevTools Protocol client over one page WebSocket."""

    def __init__(self, ws: Any, guard: BrowserGuard | None = None) -> None:
        """Bind to an open CDP WebSocket connection.

        Args:
            ws: Connected `websockets` client pointing at a Chrome page target.
            guard: Optional `BrowserGuard` capturing asynchronous CDP error events.
        """
        self._ws = ws
        self._next_id = 0
        self.guard = guard if guard is not None else BrowserGuard()

    async def call(
        self, method: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Send one CDP JSON-RPC command and return its result payload.

        Args:
            method: CDP method name, such as `Runtime.evaluate`.
            params: Optional CDP parameter mapping.

        Returns:
            The `result` dict from the matching CDP response.

        Raises:
            RuntimeError: CDP returned a protocol error.
        """
        self._next_id += 1
        cmd_id = self._next_id
        await self._ws.send(
            json.dumps({"id": cmd_id, "method": method, "params": params or {}})
        )
        while True:
            msg = json.loads(await self._ws.recv())
            if msg.get("id") != cmd_id:
                self.guard.record(msg)
                continue
            if "error" in msg:
                raise RuntimeError(f"CDP error on {method}: {msg['error']}")
            return msg["result"]

    async def assert_no_browser_errors(self) -> None:
        """Flushes pending CDP events via a round-trip eval and asserts no browser errors."""
        await self.eval("true")
        self.guard.assert_clean()

    async def eval(self, expression: str) -> Any:
        """Evaluate a JavaScript expression in the page and return its JSON value.

        Args:
            expression: JavaScript source to evaluate, supporting promises.

        Returns:
            The resolved `value` returned by Chrome, or `None` when undefined.

        Raises:
            RuntimeError: Evaluation threw an uncaught JavaScript exception.
        """
        res = await self.call(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": True,
            },
        )
        if "exceptionDetails" in res:
            raise RuntimeError(f"JS exception: {res['exceptionDetails']}")
        return res.get("result", {}).get("value")

    async def wait_until(
        self, expression: str, *, timeout_s: float = 15.0, interval_s: float = 0.1
    ) -> Any:
        """Poll a JavaScript condition until truthy or until `timeout_s` elapses.

        Args:
            expression: JavaScript expression that becomes truthy when ready.
            timeout_s: Maximum seconds to wait before raising.
            interval_s: Seconds between polls.

        Returns:
            The truthy value returned by `expression`.

        Raises:
            TimeoutError: The condition did not become truthy within `timeout_s`.
        """
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_s
        while loop.time() < deadline:
            val = await self.eval(expression)
            if val:
                return val
            await asyncio.sleep(interval_s)
        raise TimeoutError(f"timed out waiting for: {expression}")


async def pause_session_and_wait(client: httpx.AsyncClient, base: str, cdp: CdpClient) -> None:
    """Pause the temporary hub and wait for the page to show it, forcing a turn boundary.

    A pause asked for while a seat holds the token takes effect only at the next boundary,
    so a human skip follows it; with no holder the pause is already in effect and a skip
    would be refused.

    Args:
        client: HTTP client pointed at the temporary hub.
        base: Base HTTP URL of the temporary hub, without a trailing slash.
        cdp: Chrome DevTools Protocol client for the page under test.

    Raises:
        AssertionError: The hub refused the pause or the forced boundary.
        TimeoutError: The page did not show the paused state.
    """
    paused = (await client.post(f"{base}/human/line", json={"line": "/pause"})).json()
    assert paused["ok"], paused
    if (await client.get(f"{base}/status")).json().get("pause_pending"):
        forced = (await client.post(f"{base}/human/line", json={"line": "/skip"})).json()
        assert forced["ok"], forced
    await cdp.wait_until("document.getElementById('state-badge')?.textContent === 'paused'")


async def resume_session_and_wait(client: httpx.AsyncClient, base: str, cdp: CdpClient) -> None:
    """Resume the paused temporary hub with a human line and wait for the page to show it.

    Args:
        client: HTTP client pointed at the temporary hub.
        base: Base HTTP URL of the temporary hub, without a trailing slash.
        cdp: Chrome DevTools Protocol client for the page under test.

    Raises:
        AssertionError: The hub refused the line.
        TimeoutError: The page did not show the running state.
    """
    resumed = (
        await client.post(
            f"{base}/human/line", json={"line": "resume after the alert test"}
        )
    ).json()
    assert resumed["ok"], resumed
    await cdp.wait_until("document.getElementById('state-badge')?.textContent === 'running'")


async def reload_page_and_wait(cdp: CdpClient) -> None:
    """Reload the page and wait for the app that boots afterwards, not the one left behind.

    For a moment after `Page.reload` the previous document is still in place, so the markers
    the boot sets read as ready and a wait on them alone can pass against a page that has not
    reloaded yet. A value set on the outgoing `window` goes away with it, which marks the swap.

    Args:
        cdp: Chrome DevTools Protocol client for the page under test.

    Raises:
        TimeoutError: The page did not reload and hydrate within 30 seconds.
    """
    await cdp.eval("window.__uiCheckBeforeReload = true")
    await cdp.call("Page.reload", {"ignoreCache": True})
    await cdp.wait_until("window.__uiCheckBeforeReload === undefined", timeout_s=30.0)
    await cdp.wait_until(
        "document.documentElement?.dataset?.rtReady === 'true' && "
        "document.getElementById('conn-label')?.textContent === 'connected'",
        timeout_s=30.0,
    )


def wait_for_http(url: str, timeout_s: float = 10.0) -> None:
    """Wait until an HTTP endpoint responds with status 200.

    Args:
        url: Full URL to poll.
        timeout_s: Maximum seconds to wait before failing.

    Raises:
        TimeoutError: The endpoint did not return 200 within `timeout_s`.
    """
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            if httpx.get(url, timeout=1.0).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.1)
    raise TimeoutError(f"timed out waiting for {url}")


def find_page_ws(cdp_port: int, timeout_s: float = 10.0) -> str:
    """Return the WebSocket debugger URL for the first Chrome page target.

    Args:
        cdp_port: Localhost port where Chrome serves `/json/list`.
        timeout_s: Maximum seconds to wait for a page target.

    Returns:
        WebSocket URL string for connecting via CDP.

    Raises:
        TimeoutError: No page target appeared within `timeout_s`.
    """
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            targets = httpx.get(
                f"http://127.0.0.1:{cdp_port}/json/list", timeout=1.0
            ).json()
            for target in targets:
                if target.get("type") == "page" and "webSocketDebuggerUrl" in target:
                    return str(target["webSocketDebuggerUrl"])
        except (httpx.HTTPError, ValueError):
            pass
        time.sleep(0.1)
    raise TimeoutError("Chrome CDP page target did not appear")


async def run_cdp_assertions(
    base: str, ws_url: str, screenshot_path: Path | None
) -> None:
    """Connect to Chrome over CDP and run DOM, XSS, rendering, and resize assertions.

    Args:
        base: Base HTTP URL of the temporary hub, without a trailing slash.
        ws_url: WebSocket URL of the Chrome page target.
        screenshot_path: Optional PNG path to save after rendering completes.

    Raises:
        AssertionError: Any DOM, XSS, rendering, or resizing check failed.
        TimeoutError: Page hydration or Mermaid rendering did not settle in time.
    """
    # Imported here rather than at module import so unit tests can load the pure browser-guard
    # helpers without passing `--with websockets`.
    import websockets

    async with (
        httpx.AsyncClient(timeout=5.0) as client,
        websockets.connect(ws_url, max_size=8_000_000) as ws,
    ):
        cdp = CdpClient(ws)
        await cdp.call("Page.enable")
        await cdp.call("Runtime.enable")
        await cdp.call("Network.enable")
        await cdp.call("Page.navigate", {"url": f"{base}/ui/"})
        await cdp.wait_until(
            "document.documentElement?.dataset?.rtReady === 'true' && "
            "document.getElementById('conn-label')?.textContent === 'connected'"
        )
        await cdp.assert_no_browser_errors()
        assert any(url.endswith("/app.js") for url in cdp.guard.script_urls), (
            f"app.js response not recorded by browser guard: {sorted(cdp.guard.script_urls)}"
        )
        assert any(url.endswith("/time.js") for url in cdp.guard.script_urls), (
            f"time.js module response not recorded by browser guard: {sorted(cdp.guard.script_urls)}"
        )
        assert any(url.endswith("/dom.js") for url in cdp.guard.script_urls), (
            f"dom.js module response not recorded by browser guard: {sorted(cdp.guard.script_urls)}"
        )
        assert any(url.endswith("/render.js") for url in cdp.guard.script_urls), (
            f"render.js module response not recorded by browser guard: {sorted(cdp.guard.script_urls)}"
        )
        assert any(url.endswith("/outbox.js") for url in cdp.guard.script_urls), (
            f"outbox.js module response not recorded by browser guard: {sorted(cdp.guard.script_urls)}"
        )
        assert any(url.endswith("/transcript.js") for url in cdp.guard.script_urls), (
            f"transcript.js module response not recorded by browser guard: {sorted(cdp.guard.script_urls)}"
        )
        assert any(url.endswith("/alerts.js") for url in cdp.guard.script_urls), (
            f"alerts.js module response not recorded by browser guard: {sorted(cdp.guard.script_urls)}"
        )
        assert any(url.endswith("/tasks.js") for url in cdp.guard.script_urls), (
            f"tasks.js module response not recorded by browser guard: {sorted(cdp.guard.script_urls)}"
        )
        assert any(url.endswith("/asks.js") for url in cdp.guard.script_urls), (
            f"asks.js module response not recorded by browser guard: {sorted(cdp.guard.script_urls)}"
        )
        assert any(url.endswith("/sidebar.js") for url in cdp.guard.script_urls), (
            f"sidebar.js module response not recorded by browser guard: {sorted(cdp.guard.script_urls)}"
        )
        assert any(url.endswith("/roster.js") for url in cdp.guard.script_urls), (
            f"roster.js module response not recorded by browser guard: {sorted(cdp.guard.script_urls)}"
        )
        assert any(url.endswith("/limits.js") for url in cdp.guard.script_urls), (
            f"limits.js module response not recorded by browser guard: {sorted(cdp.guard.script_urls)}"
        )
        assert any(url.endswith("/composer.js") for url in cdp.guard.script_urls), (
            f"composer.js module response not recorded by browser guard: {sorted(cdp.guard.script_urls)}"
        )
        assert any(url.endswith("/requests.js") for url in cdp.guard.script_urls), (
            f"requests.js module response not recorded by browser guard: {sorted(cdp.guard.script_urls)}"
        )
        assert await cdp.eval("Boolean(window.mermaid)") is False, (
            "mermaid.min.js loaded eagerly without any mermaid block"
        )
        controls_check = await cdp.eval(
            """(() => ({
              goalTextGone: document.getElementById('goal-text') === null,
              goalFormGone: document.getElementById('goal-form') === null,
              resumeBtnGone: document.getElementById('btn-resume') === null,
              drawersGone: (
                document.getElementById('tasks-drawer') === null &&
                document.getElementById('asks-drawer') === null
              ),
              sidebarSections: Array.from(
                document.querySelectorAll('#settings-panel [data-sidebar-toggle]')
              ).map((b) => b.dataset.sidebarToggle),
              hasControls: Boolean(
                document.getElementById('btn-pause') &&
                document.getElementById('btn-skip') &&
                document.getElementById('btn-end') &&
                document.getElementById('btn-restart')
              ),
              lobbyPlaceholder: document.getElementById('line-input')?.placeholder || '',
            }))()"""
        )
        assert controls_check["goalTextGone"] is True, controls_check
        assert controls_check["goalFormGone"] is True, controls_check
        assert controls_check["resumeBtnGone"] is True, controls_check
        assert controls_check["drawersGone"] is True, controls_check
        assert controls_check["sidebarSections"] == [
            "roster",
            "tasks",
            "asks",
            "requests",
            "controls",
            "alerts",
            "limits",
        ], controls_check
        assert controls_check["hasControls"] is True, controls_check
        assert "start the session" in controls_check["lobbyPlaceholder"], controls_check
        print("PASS lazy-load, unified sidebar sections, and human-driven controls check")

        posted = (
            await client.post(f"{base}/human/line", json={"line": TEST_PAYLOAD})
        ).json()
        assert posted["ok"], posted

        await cdp.wait_until(
            "document.querySelectorAll('#transcript article').length >= 1 && "
            "document.documentElement.dataset.rtMermaidPending === '0' && "
            "document.querySelectorAll('#transcript .rt-mermaid-box svg').length >= 1"
        )

        dom = await cdp.eval(MARKDOWN_DOM_PROBE_JS)
        assert_markdown_xss_dom(dom)
        print("PASS markdown, KaTeX, Mermaid labels (Alpha/Beta), and XSS sanitization")

        resize = await cdp.eval(
            """(() => {
              const ta = document.getElementById('line-input');
              ta.value = 'line1';
              ta.dispatchEvent(new Event('input'));
              const h1 = ta.getBoundingClientRect().height;
              ta.value = Array.from({length: 5}, (_, i) => 'line' + i).join('\\n');
              ta.dispatchEvent(new Event('input'));
              const h5 = ta.getBoundingClientRect().height;
              const overflow5 = ta.style.overflowY;
              ta.value = Array.from({length: 25}, (_, i) => 'line' + i).join('\\n');
              ta.dispatchEvent(new Event('input'));
              const h25 = ta.getBoundingClientRect().height;
              const overflow25 = ta.style.overflowY;
              ta.value = '';
              ta.dispatchEvent(new Event('input'));
              return {h1, h5, h25, overflow5, overflow25};
            })()"""
        )
        assert resize["h5"] > resize["h1"], resize
        assert resize["overflow5"] == "hidden", resize
        assert resize["h25"] > resize["h5"], resize
        assert resize["overflow25"] == "auto", resize
        print(f"PASS multi-line composer resize: {resize}")

        # The Image button's file picker uploads to the hub's /media/ route and inserts the
        # link; the sent post must then show the image itself, not alt text (Jim, entries
        # 3671 and 3713). A browser cannot be made to pick a file, so the scenario hands the
        # hidden input a PNG drawn in the page and fires the `change` a pick would.
        await cdp.eval(
            """(async () => {
              const canvas = document.createElement('canvas');
              canvas.width = 24;
              canvas.height = 16;
              const ctx = canvas.getContext('2d');
              ctx.fillStyle = '#2f6fdf';
              ctx.fillRect(0, 0, 24, 16);
              const blob = await new Promise((done) => canvas.toBlob(done, 'image/png'));
              const picked = new DataTransfer();
              picked.items.add(new File([blob], 'ui check chart.png', {type: 'image/png'}));
              const input = document.getElementById('attach-input');
              input.files = picked.files;
              input.dispatchEvent(new Event('change'));
              return true;
            })()"""
        )
        attached = await cdp.wait_until(
            "(() => { const v = document.getElementById('line-input').value;"
            " return /!\\[[^\\]]*\\]\\(\\/media\\/ui-check-chart-[a-z0-9]+\\.png\\)/.test(v)"
            " && v; })()"
        )
        await cdp.eval("document.getElementById('composer-form').requestSubmit()")
        image = await cdp.wait_until(
            """(() => {
              const img = [...document.querySelectorAll('#transcript article img')]
                .find((i) => (i.getAttribute('src') || '').startsWith('/media/ui-check-chart-'));
              return img && img.complete && img.naturalWidth > 0
                && {src: img.getAttribute('src'), w: img.naturalWidth, h: img.naturalHeight};
            })()""",
            timeout_s=30.0,
        )
        assert (image["w"], image["h"]) == (24, 16), image
        await cdp.assert_no_browser_errors()
        print(f"PASS attach image uploads, links and renders: {attached!r} -> {image}")

        mention_menu = await cdp.eval(
            """(() => {
              const ta = document.getElementById('line-input');
              ta.value = 'hi @j';
              ta.setSelectionRange(5, 5);
              ta.dispatchEvent(new Event('input'));
              const menu = document.getElementById('slash-menu');
              const visible = !menu.classList.contains('hidden');
              const labels = Array.from(menu.querySelectorAll('button')).map(b => b.firstChild?.textContent);
              ta.value = '';
              ta.dispatchEvent(new Event('input'));
              return {visible, labels};
            })()"""
        )
        assert mention_menu["visible"] and "@jim" in mention_menu["labels"], mention_menu
        print(f"PASS @-mention autocomplete: {mention_menu}")

        arrow_draft = await cdp.eval(
            """(() => {
              const ta = document.getElementById('line-input');
              const form = document.getElementById('composer-form');
              ta.value = 'prior prompt';
              form.dispatchEvent(new Event('submit', {cancelable: true}));
              const draft = 'long single-line draft that must not vanish';
              ta.value = draft;
              ta.setSelectionRange(draft.length, draft.length);
              ta.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowDown', bubbles: true, cancelable: true}));
              const afterDownAtEnd = ta.value;
              ta.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowUp', bubbles: true, cancelable: true}));
              const afterUpAtEnd = ta.value;
              ta.value = 'my unsent draft';
              ta.setSelectionRange(0, 0);
              ta.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowUp', bubbles: true, cancelable: true}));
              const recalled = ta.value;
              ta.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowDown', bubbles: true, cancelable: true}));
              const restored = ta.value;
              ta.value = '';
              ta.dispatchEvent(new Event('input'));
              return {afterDownAtEnd, afterUpAtEnd, recalled, restored};
            })()"""
        )
        assert arrow_draft["afterDownAtEnd"] == "long single-line draft that must not vanish", arrow_draft
        assert arrow_draft["afterUpAtEnd"] == "long single-line draft that must not vanish", arrow_draft
        assert arrow_draft["recalled"] == "prior prompt", arrow_draft
        assert arrow_draft["restored"] == "my unsent draft", arrow_draft
        print(f"PASS composer ArrowDown/ArrowUp preserves drafts: {arrow_draft}")

        menu_keys = await cdp.eval(
            """(() => {
              const ta = document.getElementById('line-input');
              const menu = document.getElementById('slash-menu');
              const form = document.getElementById('composer-form');
              let submits = 0;
              const onSubmit = (ev) => { submits += 1; ev.preventDefault(); ev.stopImmediatePropagation(); };
              form.addEventListener('submit', onSubmit, true);

              ta.value = 'hi @j';
              ta.setSelectionRange(5, 5);
              ta.dispatchEvent(new Event('input'));
              ta.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true, cancelable: true}));
              const afterMentionEnter = ta.value;
              const hiddenAfterMentionEnter = menu.classList.contains('hidden');
              const submitsAfterMentionEnter = submits;

              ta.value = '/pau';
              ta.setSelectionRange(4, 4);
              ta.dispatchEvent(new Event('input'));
              const slashVisible = !menu.classList.contains('hidden');
              ta.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true, cancelable: true}));
              const afterSlashEnter = ta.value;
              const hiddenAfterSlashEnter = menu.classList.contains('hidden');
              const submitsAfterSlashEnter = submits;

              ta.value = 'hi @j';
              ta.setSelectionRange(5, 5);
              ta.dispatchEvent(new Event('input'));
              ta.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true, cancelable: true}));
              const afterEsc = ta.value;
              const hiddenAfterEsc = menu.classList.contains('hidden');
              ta.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true, cancelable: true}));
              const submitsAfterClosedEnter = submits;

              ta.value = '/end';
              ta.setSelectionRange(4, 4);
              ta.dispatchEvent(new Event('input'));
              const hiddenOnExactSlash = menu.classList.contains('hidden');
              ta.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true, cancelable: true}));
              const submitsOnExactSlashEnter = submits;

              ta.value = 'hi @jim';
              ta.setSelectionRange(7, 7);
              ta.dispatchEvent(new Event('input'));
              const hiddenOnExactMention = menu.classList.contains('hidden');
              ta.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true, cancelable: true}));
              const submitsOnExactMentionEnter = submits;

              form.removeEventListener('submit', onSubmit, true);
              ta.value = '';
              ta.dispatchEvent(new Event('input'));
              return {
                afterMentionEnter,
                hiddenAfterMentionEnter,
                submitsAfterMentionEnter,
                slashVisible,
                afterSlashEnter,
                hiddenAfterSlashEnter,
                submitsAfterSlashEnter,
                afterEsc,
                hiddenAfterEsc,
                submitsAfterClosedEnter,
                hiddenOnExactSlash,
                submitsOnExactSlashEnter,
                hiddenOnExactMention,
                submitsOnExactMentionEnter,
              };
            })()"""
        )
        assert menu_keys["afterMentionEnter"] == "hi @jim ", menu_keys
        assert menu_keys["hiddenAfterMentionEnter"] is True, menu_keys
        assert menu_keys["submitsAfterMentionEnter"] == 0, menu_keys
        assert menu_keys["slashVisible"] is True, menu_keys
        assert menu_keys["afterSlashEnter"] == "/pause", menu_keys
        assert menu_keys["hiddenAfterSlashEnter"] is True, menu_keys
        assert menu_keys["submitsAfterSlashEnter"] == 0, menu_keys
        assert menu_keys["afterEsc"] == "hi @j", menu_keys
        assert menu_keys["hiddenAfterEsc"] is True, menu_keys
        assert menu_keys["submitsAfterClosedEnter"] == 1, menu_keys
        assert menu_keys["hiddenOnExactSlash"] is True, menu_keys
        assert menu_keys["submitsOnExactSlashEnter"] == 2, menu_keys
        assert menu_keys["hiddenOnExactMention"] is True, menu_keys
        assert menu_keys["submitsOnExactMentionEnter"] == 3, menu_keys
        print(f"PASS menu Enter/Esc completion behavior: {menu_keys}")

        initial_badge_display = await cdp.eval(
            "window.getComputedStyle(document.getElementById('asks-badge')).display"
        )
        assert initial_badge_display == "none", initial_badge_display

        async with (
            streamable_http_client(f"{base}/mcp") as (r1, w1),
            ClientSession(r1, w1) as agent_a,
            streamable_http_client(f"{base}/mcp") as (r2, w2),
            ClientSession(r2, w2) as agent_b,
        ):
            await agent_a.initialize()
            await agent_b.initialize()
            join_a = await agent_a.call_tool("join", {"name": "a", "description": "a"})
            join_b = await agent_b.call_tool("join", {"name": "b", "description": "b"})
            key_a = join_a.content[0].text.split("Your key is ")[1].split()[0]
            key_b = join_b.content[0].text.split("Your key is ")[1].split()[0]

            started = (
                await client.post(f"{base}/human/line", json={"line": "/start asks ui test"})
            ).json()
            assert started["ok"], started
            await cdp.wait_until(
                "document.getElementById('line-input')?.placeholder.includes('Type a message or /command')"
            )

            status = (await client.get(f"{base}/status")).json()
            holder = status["holder"]
            first_agent, first_key = (
                (agent_a, key_a) if holder == "a" else (agent_b, key_b)
            )
            await first_agent.call_tool("wait_for_turn", {"key": first_key})
            await first_agent.call_tool(
                "post",
                {
                    "key": first_key,
                    "text": "checking asks drawer",
                    "asks": ["Verify drawer <img src=x onerror=window.__askXss=1>"],
                },
            )

        msg_menu = await cdp.wait_until(
            """(() => {
              const ta = document.getElementById('line-input');
              const menu = document.getElementById('slash-menu');
              ta.value = '/msg ';
              ta.setSelectionRange(5, 5);
              ta.dispatchEvent(new Event('input'));
              if (menu.classList.contains('hidden')) return null;
              return Array.from(menu.querySelectorAll('button')).map(
                (b) => b.firstChild?.textContent || ''
              );
            })()"""
        )
        assert "a" in msg_menu and "b" in msg_menu, msg_menu
        assert "jim" not in msg_menu, msg_menu
        picked = await cdp.eval(
            """(() => {
              const ta = document.getElementById('line-input');
              const menu = document.getElementById('slash-menu');
              menu.querySelector('button').dispatchEvent(
                new MouseEvent('mousedown', {bubbles: true, cancelable: true})
              );
              const afterPick = ta.value;
              const menuHidden = menu.classList.contains('hidden');
              ta.value = '';
              ta.dispatchEvent(new Event('input'));
              return {afterPick, menuHidden};
            })()"""
        )
        assert picked["afterPick"] == "/msg a ", picked
        assert picked["menuHidden"] is True, picked
        print(f"PASS /msg recipient autocomplete: {msg_menu} -> {picked}")

        await cdp.wait_until(
            "document.getElementById('asks-badge')?.textContent === '1' && "
            "!document.getElementById('asks-badge')?.classList.contains('hidden') && "
            "window.getComputedStyle(document.getElementById('asks-badge')).display !== 'none'"
        )
        opened_drawer = await cdp.eval(
            """(() => {
              // Collapse Asks & Roster directly inside the sidebar, close sidebar, then click header Asks.
              document.querySelector('[data-sidebar-toggle="asks"]').click();
              const collapsedDirectly = document
                .querySelector('[data-sidebar-body="asks"]')
                .classList.contains('hidden');
              document.querySelector('[data-sidebar-toggle="roster"]').click();
              const rosterCollapsed = document
                .querySelector('[data-sidebar-body="roster"]')
                .classList.contains('hidden');
              document.getElementById('toggle-settings-btn').click();
              const sidebarWasHidden = document.getElementById('settings-panel').classList.contains('hidden');
              document.getElementById('toggle-asks-btn').click();
              const drawerVisible =
                !document.getElementById('settings-panel').classList.contains('hidden') &&
                !document.querySelector('[data-sidebar-body="asks"]').classList.contains('hidden');
              const row = document.querySelector('#asks-open-list [data-ask-id="A1"]');
              const text = row ? row.textContent : '';
              document.getElementById('asks-show-closed').click();
              return {
                collapsedDirectly,
                rosterCollapsed,
                sidebarWasHidden,
                drawerVisible,
                hasRow: Boolean(row),
                text,
                askXss: Boolean(window.__askXss),
              };
            })()"""
        )
        assert opened_drawer["collapsedDirectly"] is True, opened_drawer
        assert opened_drawer["rosterCollapsed"] is True, opened_drawer
        assert opened_drawer["sidebarWasHidden"] is True, opened_drawer
        assert opened_drawer["drawerVisible"] is True, opened_drawer
        assert opened_drawer["hasRow"] is True, opened_drawer
        assert "<img src=x onerror=window.__askXss=1>" in opened_drawer["text"], opened_drawer
        assert opened_drawer["askXss"] is False, opened_drawer

        await cdp.eval(
            "document.querySelector('#asks-open-list [data-ask-id=\"A1\"] input[type=\"checkbox\"]').click()"
        )
        await cdp.wait_until(
            "window.getComputedStyle(document.getElementById('asks-badge')).display === 'none' && "
            "Boolean(document.querySelector('#asks-closed-list [data-ask-id=\"A1\"] .line-through'))"
        )

        await cdp.eval(
            "document.querySelector('#asks-closed-list [data-ask-id=\"A1\"] input[type=\"checkbox\"]').click()"
        )
        await cdp.wait_until(
            "!document.getElementById('asks-badge')?.classList.contains('hidden') && "
            "window.getComputedStyle(document.getElementById('asks-badge')).display !== 'none' && "
            "document.getElementById('asks-badge')?.textContent === '1' && "
            "Boolean(document.querySelector('#asks-open-list [data-ask-id=\"A1\"]'))"
        )

        # An ask row used to be one <label>, so reaching for an entry reference inside the text
        # struck the ask instead (entry 2438), and no reference was a link to reach for.
        ask_row_clicks = await cdp.eval(
            """(() => {
              const row = document.querySelector('#asks-open-list [data-ask-id="A1"]');
              const box = row.querySelector('input[type="checkbox"]');
              const textSpan = Array.from(row.querySelectorAll('span')).find(
                (s) => s.textContent.indexOf('Verify drawer') >= 0,
              );
              const link = row.querySelector('a[data-seq-link]');
              const clicked = {
                hasText: Boolean(textSpan),
                hasLink: Boolean(link),
                boxCheckedBefore: box.checked,
              };
              if (link) {
                clicked.href = link.getAttribute('href');
                clicked.seq = link.dataset.seqLink;
              }
              // A label toggles its control synchronously, so this reads the strike or its absence
              // without racing the `/done` line the old row sent.
              textSpan.click();
              clicked.boxCheckedAfterTextClick = box.checked;
              return clicked;
            })()"""
        )
        assert ask_row_clicks["hasText"] is True, ask_row_clicks
        assert ask_row_clicks["hasLink"] is True, ask_row_clicks
        assert ask_row_clicks["href"] == f"#{ask_row_clicks['seq']}", ask_row_clicks
        assert ask_row_clicks["boxCheckedBefore"] is False, ask_row_clicks
        assert ask_row_clicks["boxCheckedAfterTextClick"] is False, ask_row_clicks
        await cdp.eval(
            """(() => {
              document.querySelector('#asks-open-list [data-ask-id="A1"] a[data-seq-link]').click();
              return true;
            })()"""
        )
        await cdp.wait_until(
            f"window.location.hash === '#{ask_row_clicks['seq']}'",
            timeout_s=5.0,
        )
        await cdp.eval(
            """(() => {
              // Put the page back as it was found: a reload with `#8` in the URL jumps to that
              // entry and would override the reading-position restore checked later in this run.
              window.history.replaceState(null, '', window.location.pathname + window.location.search);
              return true;
            })()"""
        )
        print(f"PASS ask row text does not strike, and its entry reference jumps: {ask_row_clicks}")

        closed_drawer = await cdp.eval(
            """(() => {
              document.querySelector('[data-sidebar-toggle="asks"]').click();
              return document.querySelector('[data-sidebar-body="asks"]').classList.contains('hidden');
            })()"""
        )
        assert closed_drawer is True, closed_drawer
        print("PASS asks sidebar section, header collapse/expand, /done, /reopen, and XSS check")

        # Requests drawer: select blind-designs, confirm default n=3, fill required topic, and
        # verify the live preview updates before Send posts the expanded message.
        await cdp.wait_until(
            "document.querySelectorAll('#requests-select option').length >= 3",
            timeout_s=5.0,
        )
        req_before = await cdp.eval(
            """(() => {
              const sel = document.getElementById('requests-select');
              sel.value = 'blind-designs';
              sel.dispatchEvent(new Event('change'));
              const nInput = document.querySelector('#requests-params [data-request-param="n"]');
              const topicInput = document.querySelector('#requests-params [data-request-param="topic"]');
              const sendBtn = document.getElementById('requests-send-btn');
              const disabledBeforeTopic = sendBtn.disabled;
              topicInput.value = 'channel filtering';
              topicInput.dispatchEvent(new Event('input', { bubbles: true }));
              return {
                nDefault: nInput ? nInput.value : null,
                disabledBeforeTopic,
                disabledAfterTopic: sendBtn.disabled,
                preview: document.getElementById('requests-preview')?.value || '',
              };
            })()"""
        )
        assert req_before["nDefault"] == "3", req_before
        assert req_before["disabledBeforeTopic"] is True, req_before
        assert req_before["disabledAfterTopic"] is False, req_before
        assert "Propose `3` independent design approaches for **channel filtering**." in req_before["preview"], req_before

        await cdp.eval("document.getElementById('requests-send-btn').click()")
        await cdp.wait_until(
            "Array.from(document.querySelectorAll('#transcript article')).some("
            "  (a) => a.textContent.includes('channel filtering') && a.textContent.includes('Propose')"
            ")",
            timeout_s=10.0,
        )
        print("PASS requests sidebar drawer template selection, preview, and Send")

        # Roster badges come from hub state in one fixed order, and only `quiet` is
        # inferred. The states are injected by rewriting `/status` rather than driven
        # for real, because a real heads-down-and-timed-out seat would take two turn
        # holds to produce. Each fixture seat carries two states so the row also pins
        # which one wins.
        roster_setup = await cdp.eval(
            """(async () => {
              const real = await (await fetch("/status")).json();
              const waitHoldS = Number(real.limits && real.limits.wait_hold_s) || 150;
              const now = Date.now();
              const iso = (ms) => new Date(ms).toISOString();
              const seat = (name, extra) => Object.assign({
                name,
                claimed: true,
                in_rotation: true,
                leaving: false,
                timed_out: false,
                heads_down_until: null,
                last_seen: iso(now),
              }, extra);
              const silentMs = (2 * waitHoldS + 120) * 1000;
              window.__rosterFixture = [
                seat("Vacant-Seat", { claimed: false, last_seen: null }),
                seat("Token-Holder", {}),
                seat("Leaving-Seat", { leaving: true, heads_down_until: iso(now + 600000) }),
                seat("Heads-Down-Seat", {
                  heads_down_until: iso(now + 600000),
                  timed_out: true,
                }),
                seat("Skipped-Seat", { timed_out: true, last_seen: iso(now - silentMs) }),
                seat("Quiet-Seat", { last_seen: iso(now - silentMs) }),
                seat("Waiting-Seat", {}),
              ];
              window.__realFetch = window.fetch.bind(window);
              // The page reads the roster from `/status` on load and from the
              // `/human/events` long-poll after that, so both carry the fixture.
              window.fetch = async (input, init) => {
                const res = await window.__realFetch(input, init);
                const url = typeof input === "string" ? input : (input && input.url) || "";
                if (!/\\/(status|human\\/events)($|\\?)/.test(url)) return res;
                if (!window.__rosterFixture) return res;
                const body = await res.json();
                const status = body.roster ? body : body.status;
                if (status && status.roster) {
                  status.roster = window.__rosterFixture;
                  status.holder = "Token-Holder";
                }
                return new Response(JSON.stringify(body), {
                  status: res.status,
                  headers: { "content-type": "application/json" },
                });
              };
              return { waitHoldS, realSeats: (real.roster || []).length };
            })()"""
        )
        assert roster_setup["realSeats"] >= 1, roster_setup
        # The page keeps one long-poll open, so the first line only resolves the request
        # issued before the shim existed; the second answer is the fixture.
        for note in ("roster badge fixture 1", "roster badge fixture 2"):
            nudged = (await client.post(f"{base}/human/line", json={"line": note})).json()
            assert nudged["ok"], nudged
            await asyncio.sleep(1.0)
        await cdp.wait_until(
            "document.querySelectorAll('#roster-list [data-seat-state]').length === 7 && "
            "document.getElementById('roster-count').textContent === '7'",
            timeout_s=60.0,
        )
        roster_badges = await cdp.eval(ROSTER_BADGES_PROBE_JS)
        assert_roster_badges(roster_badges, wait_hold_s=roster_setup["waitHoldS"])
        await cdp.eval(
            "(() => {"
            "window.__rosterFixture = null;"
            "window.fetch = window.__realFetch;"
            "delete window.__rosterFixture;"
            "delete window.__realFetch;"
            "})()"
        )
        for note in ("roster badge restored 1", "roster badge restored 2"):
            restored = (await client.post(f"{base}/human/line", json={"line": note})).json()
            assert restored["ok"], restored
            await asyncio.sleep(1.0)
        await cdp.wait_until(
            "document.getElementById('roster-count').textContent === "
            f"'{roster_setup['realSeats']}'",
            timeout_s=60.0,
        )
        print(f"PASS roster badge states and precedence: {roster_badges}")

        # Automatic heads down (T290, Jim entry 3476): a seat that thinks past the
        # threshold must read differently from one that asked for a lease. The main hub
        # runs with the yield switched off, because mock seats idle for minutes between
        # scenarios; this scenario's own hub runs a 2 s threshold so the yield happens
        # for real, then the page is pointed back at the main hub for what follows.
        yield_port = free_port()
        yield_base = f"http://127.0.0.1:{yield_port}"
        with tempfile.TemporaryDirectory() as ytd:
            yield_hub = start_hub(
                [
                    "--port",
                    str(yield_port),
                    "--transcript-dir",
                    ytd,
                    "--auto-heads-down-s",
                    "2",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                wait_for_http(f"{yield_base}/status")
                async with (
                    streamable_http_client(f"{yield_base}/mcp") as (yr1, yw1),
                    ClientSession(yr1, yw1) as slow_agent,
                    streamable_http_client(f"{yield_base}/mcp") as (yr2, yw2),
                    ClientSession(yr2, yw2) as quick_agent,
                ):
                    await slow_agent.initialize()
                    await quick_agent.initialize()
                    await slow_agent.call_tool(
                        "join", {"name": "slow", "description": "thinks long"}
                    )
                    await quick_agent.call_tool(
                        "join", {"name": "quick", "description": "waits"}
                    )
                    started_yield = (
                        await client.post(
                            f"{yield_base}/human/line",
                            json={"line": "/start auto yield ui test"},
                        )
                    ).json()
                    assert started_yield["ok"], started_yield
                    holder = (await client.get(f"{yield_base}/status")).json()["holder"]
                    # Nobody posts, so the hub must put the holder heads down by itself.
                    yielded = False
                    for _ in range(50):
                        rows = (await client.get(f"{yield_base}/status")).json()["roster"]
                        if any(
                            s["name"] == holder and s.get("heads_down_auto") for s in rows
                        ):
                            yielded = True
                            break
                        await asyncio.sleep(0.2)
                    assert yielded, f"{holder} never went automatically heads down"
                    await cdp.call("Page.navigate", {"url": f"{yield_base}/ui/"})
                    badges = await cdp.wait_until(
                        """(() => {
                          const b = {};
                          document.querySelectorAll('#roster-list li').forEach((r) => {
                            const n = r.querySelector('.font-semibold')?.textContent || '?';
                            const c = r.querySelector('[data-seat-state]');
                            b[n] = c ? c.dataset.seatState : null;
                          });
                          return b.slow && b.quick ? b : null;
                        })()"""
                    )
                    assert_auto_yield_badge(badges, holder)
                    event_line = await cdp.wait_until(
                        r"""(() => {
                          const m = document.body.innerText.match(
                            /took more than 2s to reply[^\n]*/
                          );
                          return m ? m[0] : null;
                        })()"""
                    )
                    assert event_line, "the transcript never showed the automatic yield"
                    print(
                        "PASS automatic heads-down chip and transcript line: "
                        f"{badges} / {event_line!r}"
                    )
            finally:
                stop_hub(yield_hub, wait_s=5)
        await cdp.call("Page.navigate", {"url": f"{base}/ui/"})
        # Wait for the main hub's page, not merely for any hydrated page: hub2's
        # placeholder text is identical, and a wait that passes there lets the next
        # scenario click Pause on the wrong page. Seat `a` exists only on the main
        # hub, and a roster that has rendered implies the button handlers are bound.
        await cdp.wait_until(
            """(() => Array.from(
              document.querySelectorAll('#roster-list .font-semibold')
            ).some((n) => n.textContent === 'a'))()"""
        )

        # The control buttons are how a human pauses without typing, and no scenario had
        # clicked one: replacing the Pause handler with a no-op still passed the run
        # (transcript entry 2201). The hub is asked over HTTP rather than trusting the page's
        # own reply, because a handler that rendered a reply without sending anything would
        # satisfy a DOM-only check.
        before_pause = (await client.get(f"{base}/status")).json()
        assert before_pause["state"] == "running", before_pause
        await cdp.eval("document.getElementById('btn-pause').click()")
        after_pause = before_pause
        for _ in range(50):
            after_pause = (await client.get(f"{base}/status")).json()
            if after_pause["state"] == "paused" or after_pause.get("pause_pending"):
                break
            await asyncio.sleep(0.2)
        assert (
            after_pause["state"] == "paused" or after_pause.get("pause_pending")
        ), f"the Pause button never reached the hub: {after_pause}"

        # A pause not yet in effect is cancelled by resuming, which also leaves the session
        # running for the scenarios that follow this one.
        resumed = (await client.post(f"{base}/human/line", json={"line": "/resume"})).json()
        assert resumed["ok"], resumed
        holder_before = (await client.get(f"{base}/status")).json().get("holder")
        await cdp.eval("document.getElementById('btn-skip').click()")
        after_skip = {}
        for _ in range(50):
            after_skip = (await client.get(f"{base}/status")).json()
            if after_skip.get("holder") != holder_before:
                break
            await asyncio.sleep(0.2)
        assert after_skip.get("holder") != holder_before, (
            f"the Skip button never moved the token: {holder_before} -> {after_skip}"
        )
        print(
            "PASS control buttons reach the hub: Pause took the floor, Skip moved the "
            f"token from {holder_before} to {after_skip.get('holder')}"
        )

        # A line typed before the page has ever seen a status is queued under the default
        # outbox key, and was dropped unsent when the first status arrived, because the
        # follow loop cleared the key to null and the migration ran only from "default"
        # (docs/notes/coverage-audit.md, "A message typed before the page has a session is
        # lost"). The page has to boot offline, so the stub goes in before any script runs:
        # every other stub here is installed after load, too late for the first fetch.
        offline_line = "typed before the first status"
        stub = await cdp.call(
            "Page.addScriptToEvaluateOnNewDocument",
            {
                "source": """(() => {
                  const realFetch = window.fetch.bind(window);
                  window.fetch = (input, init) => {
                    const url = typeof input === 'string' ? input : input.url;
                    if (localStorage.getItem('uiCheckOffline') === '1' &&
                        (url.startsWith('/status') || url.startsWith('/human/events'))) {
                      return Promise.reject(new TypeError('ui check: offline'));
                    }
                    return realFetch(input, init);
                  };
                })()"""
            },
        )
        # The line endpoint stays live, so a queued line is the composer's choice, not a
        # failed send.
        await cdp.eval(
            """(() => {
              for (const k of Object.keys(localStorage)) {
                if (k.startsWith('rt:outbox:')) localStorage.removeItem(k);
              }
              localStorage.setItem('uiCheckOffline', '1');
            })()"""
        )
        # A human line reaches the transcript right away once sent, so check both
        # `last_seq` and `queued` before and after reconnecting.
        hub_offline = (await client.get(f"{base}/status")).json()
        seq_offline = (hub_offline["last_seq"], hub_offline.get("queued"))
        await cdp.eval("window.__uiCheckBeforeReload = true")
        await cdp.call("Page.reload", {"ignoreCache": True})
        await cdp.wait_until("window.__uiCheckBeforeReload === undefined", timeout_s=30.0)
        # `rtReady` is written only after a successful poll, so an offline boot is ready
        # once the composer exists and the page says it is reconnecting.
        await cdp.wait_until(
            "document.getElementById('conn-label')?.textContent === 'reconnecting...' && "
            "Boolean(document.getElementById('line-input'))",
            timeout_s=30.0,
        )
        await cdp.eval(
            f"""(() => {{
              document.getElementById('line-input').value = {json.dumps(offline_line)};
              document.getElementById('composer-form').requestSubmit();
            }})()"""
        )
        await cdp.wait_until(
            "document.querySelectorAll('#outbox-list [data-outbox-item]').length === 1",
            timeout_s=10.0,
        )
        await asyncio.sleep(2.0)
        hub_queued = (await client.get(f"{base}/status")).json()
        queued_offline = (hub_queued["last_seq"], hub_queued.get("queued"))
        assert queued_offline == seq_offline, (
            f"a line typed offline reached the hub before the page reconnected: "
            f"{seq_offline} -> {queued_offline}"
        )
        await cdp.eval("localStorage.removeItem('uiCheckOffline')")
        await cdp.wait_until(
            "document.getElementById('conn-label')?.textContent === 'connected' && "
            "document.querySelectorAll('#outbox-list [data-outbox-item]').length === 0",
            timeout_s=30.0,
        )
        delivered = await cdp.wait_until(
            f"""(() => {{
              const n = [...document.querySelectorAll('#transcript [data-seq]')]
                .filter((e) => e.textContent.includes({json.dumps(offline_line)})).length;
              return n > 0 ? n : 0;
            }})()""",
            timeout_s=30.0,
        )
        leftover = await cdp.eval("localStorage.getItem('rt:outbox:default')")
        assert delivered == 1, f"the offline line was delivered {delivered} times"
        assert leftover is None, f"the default outbox still holds a line: {leftover}"
        await cdp.call(
            "Page.removeScriptToEvaluateOnNewDocument", {"identifier": stub["identifier"]}
        )
        print(
            "PASS a line typed before the first status is sent once the page reconnects, "
            "exactly once, and the default outbox is left empty"
        )

        # The outbox controller's own connection check, which sits behind the composer's and
        # so had no path to it (docs/notes/coverage-audit.md, "Still open"). Two user paths
        # reach it:
        #
        # 1. The retry button calls `outbox.flush(true)`, and unlike the restart button it is
        #    not disabled while the page is reconnecting, so a human can force a flush with no
        #    connection. `force` bypasses the backoff, so the controller guard is all that
        #    stops it.
        # 2. The flush loop re-checks the connection between items (`while (isConnected())`).
        #    Holding the first item's response open lets the event poll fail in between, so
        #    the second item has to stay queued.
        #
        # Stubbing the controller's `isConnected` to always-true passes both, which is the
        # reason to have them. This stub goes on the live document rather than at document
        # start, because here the page has to boot connected and lose the network after.
        retry_line = "retry while reconnecting"
        first_line = "first of two, sent"
        second_line = "second of two, held back"
        await cdp.eval(
            """(() => {
              window.__realFetch = window.fetch.bind(window);
              window.__uiOffline = false;
              window.__lineMode = 'live';
              window.fetch = (input, init) => {
                const url = typeof input === 'string' ? input : input?.url || '';
                if (window.__uiOffline
                    && (url.startsWith('/status') || url.startsWith('/human/events'))) {
                  return Promise.reject(new TypeError('ui check: offline'));
                }
                if (url.startsWith('/human/line') && window.__lineMode === 'dead') {
                  return Promise.reject(new TypeError('ui check: line down'));
                }
                if (url.startsWith('/human/line') && window.__lineMode === 'delay') {
                  window.__lineMode = 'live';
                  // The request goes out now; only its response is held open, so the hub
                  // records the line and wakes the held event poll while the page still
                  // believes it is mid-send.
                  const sent = window.__realFetch(input, init);
                  return new Promise((resolve) => {
                    setTimeout(() => sent.then(resolve), 1500);
                  });
                }
                return window.__realFetch(input, init);
              };
            })()"""
        )

        async def type_line(text: str) -> None:
            """Types one line into the composer and submits the form, as a person would.

            Args:
                text: The line to send, with no leading slash.
            """
            await cdp.eval(
                "(() => {"
                "  document.getElementById('line-input').value = " + json.dumps(text) + ";"
                "  document.getElementById('composer-form').requestSubmit();"
                "})()"
            )

        async def queued_count() -> int:
            """Returns how many lines the outbox list is showing."""
            return int(
                await cdp.eval(
                    "document.querySelectorAll('#outbox-list [data-outbox-item]').length"
                )
            )

        async def wait_for_record(text: str) -> int:
            """Waits for `text` to appear in the transcript, then counts its entries.

            The count is read a second after the first appearance rather than at it, so a
            line that was sent twice cannot slip past as a single entry.

            Args:
                text: The line a transcript entry should carry.

            Returns:
                How many entries carry the line.

            Raises:
                TimeoutError: No entry carried the line within 30 seconds.
            """
            await cdp.wait_until(
                "(() => [...document.querySelectorAll('#transcript [data-seq]')]"
                f".filter((e) => e.textContent.includes({json.dumps(text)})).length >= 1)()",
                timeout_s=30.0,
            )
            await asyncio.sleep(1.0)
            return await transcript_count(text)

        async def transcript_count(text: str) -> int:
            """Returns how many transcript entries carry `text`, to catch a double send."""
            return int(
                await cdp.eval(
                    "(() => [...document.querySelectorAll('#transcript [data-seq]')]"
                    f".filter((e) => e.textContent.includes({json.dumps(text)})).length)()"
                )
            )

        # Case 1: reconnecting, one line queued, retry forced.
        await cdp.eval("window.__uiOffline = true")
        # The event poll only notices on its next request, and it holds for up to
        # HUMAN_HOLD_S, so an event is made for it to return on.
        nudged = (await client.post(f"{base}/human/line", json={"line": "/skip"})).json()
        assert nudged["ok"], nudged
        await cdp.wait_until(
            "document.getElementById('conn-label')?.textContent === 'reconnecting...'",
            timeout_s=30.0,
        )
        await type_line(retry_line)
        await cdp.wait_until(
            "document.querySelectorAll('#outbox-list [data-outbox-item]').length === 1",
            timeout_s=15.0,
        )
        held = (await client.get(f"{base}/status")).json()
        seq_held = (held["last_seq"], held.get("queued"))
        await cdp.eval("document.getElementById('outbox-retry-btn')?.click()")
        await asyncio.sleep(2.0)
        after_retry = (await client.get(f"{base}/status")).json()
        assert (after_retry["last_seq"], after_retry.get("queued")) == seq_held, (
            "forcing a flush while reconnecting posted the line anyway: "
            f"{seq_held} -> {(after_retry['last_seq'], after_retry.get('queued'))}"
        )
        assert await queued_count() == 1, (
            "the retry dropped the queued line instead of leaving it for later"
        )
        print(
            "PASS retrying the outbox while reconnecting sends nothing and keeps the line "
            "queued"
        )

        # Reconnecting must still deliver it immediately, so `last_seq` advances and
        # `queued` stays 0 without needing a turn boundary.
        await cdp.eval("window.__uiOffline = false")
        await cdp.wait_until(
            "document.getElementById('conn-label')?.textContent === 'connected' && "
            "document.querySelectorAll('#outbox-list [data-outbox-item]').length === 0",
            timeout_s=45.0,
        )
        delivered = (await client.get(f"{base}/status")).json()
        assert delivered["last_seq"] > seq_held[0] and delivered.get("queued", 0) == 0, (
            f"the outbox emptied without delivering the line: {seq_held} -> "
            f"{(delivered['last_seq'], delivered.get('queued'))}"
        )
        retried = await wait_for_record(retry_line)
        assert retried == 1, f"the retried line reached the record {retried} times"

        # Case 2: two lines queued while the line endpoint is dead, then one forced flush
        # whose first response is held open long enough for the poll to fail in between.
        await cdp.eval("window.__lineMode = 'dead'")
        await type_line(first_line)
        await cdp.wait_until(
            "document.querySelectorAll('#outbox-list [data-outbox-item]').length === 1",
            timeout_s=15.0,
        )
        await type_line(second_line)
        await cdp.wait_until(
            "document.querySelectorAll('#outbox-list [data-outbox-item]').length === 2",
            timeout_s=15.0,
        )
        # `state.connected` is still true - only a failed poll changes it - so the retry gets
        # past the entry guard and into the loop, which is where this check belongs.
        await cdp.eval("window.__uiOffline = true; window.__lineMode = 'delay'")
        await cdp.eval("document.getElementById('outbox-retry-btn')?.click()")
        # The delayed first line records immediately on arrival and wakes the held event
        # poll, so the next poll hits `__uiOffline = true` inside the 1.5 s delay.
        await asyncio.sleep(2.5)
        assert await queued_count() == 1, (
            "the flush kept sending after the connection dropped mid-queue"
        )
        still_queued = await cdp.eval(
            "document.querySelector('#outbox-list [data-outbox-item]')?.textContent || ''"
        )
        assert second_line in still_queued, still_queued

        # And the held-back line is not lost: the next successful poll sends it.
        await cdp.eval("window.__uiOffline = false; window.__lineMode = 'live'")
        await cdp.wait_until(
            "document.getElementById('conn-label')?.textContent === 'connected' && "
            "document.querySelectorAll('#outbox-list [data-outbox-item]').length === 0",
            timeout_s=45.0,
        )
        for line in (first_line, second_line):
            records = await wait_for_record(line)
            assert records == 1, f"{line!r} reached the record {records} times"
        await cdp.eval("window.fetch = window.__realFetch")
        print(
            "PASS the outbox flush stops between items when the connection drops, and "
            "sends the rest after it returns"
        )

        for idx in range(14):
            line = "Bookmark two" if idx == 6 else f"Filler update {idx}"
            posted_extra = (
                await client.post(f"{base}/human/line", json={"line": line})
            ).json()
            assert posted_extra["ok"], posted_extra
            if idx % 3 == 0 or idx == 13:
                skipped = (
                    await client.post(f"{base}/human/line", json={"line": "/skip"})
                ).json()
                assert skipped["ok"], skipped

        await cdp.wait_until(
            "document.documentElement.dataset.rtCatchupDone === 'true' && "
            "document.querySelectorAll('[data-bookmark=\"true\"]').length >= 2 && "
            "document.querySelectorAll('[data-section-toggle]').length >= 1"
        )

        collapsed_check = await cdp.eval(
            """(() => {
              const toggle = document.querySelector('[data-section-toggle]');
              const secId = toggle.dataset.sectionToggle;
              toggle.click();
              const body = document.querySelector(`[data-section-id="${secId}"] .rt-section-body`);
              const bookmarkCount = document.querySelectorAll('[data-bookmark="true"]').length;
              return {
                secId,
                bodyDisplay: getComputedStyle(body).display,
                bookmarkCount,
                allBtnText: document.getElementById('toggle-all-sections-btn')?.textContent,
              };
            })()"""
        )
        assert collapsed_check["bodyDisplay"] == "none", collapsed_check
        assert collapsed_check["bookmarkCount"] >= 2, collapsed_check

        async def reload_and_wait() -> None:
            await cdp.eval("window.__rtBeforeReload = true")
            await cdp.call("Page.reload", {"ignoreCache": True})
            await cdp.wait_until(
                "!window.__rtBeforeReload && "
                "document.documentElement?.dataset?.rtReady === 'true' && "
                "document.documentElement.dataset.rtCatchupDone === 'true' && "
                "document.querySelectorAll('[data-section-toggle]').length >= 1"
            )

        await reload_and_wait()
        reloaded_collapsed = await cdp.eval(
            f"""(() => {{
              const body = document.querySelector('[data-section-id="{collapsed_check["secId"]}"] .rt-section-body');
              return {{
                bodyDisplay: body ? getComputedStyle(body).display : null,
                allBtnDisp: getComputedStyle(document.getElementById('toggle-all-sections-btn')).display,
              }};
            }})()"""
        )
        assert reloaded_collapsed["bodyDisplay"] == "none", reloaded_collapsed
        assert reloaded_collapsed["allBtnDisp"] != "none", reloaded_collapsed

        await cdp.eval(
            """(() => {
              const btn = document.getElementById('toggle-all-sections-btn');
              if (btn.textContent === 'Expand all') btn.click();
              const t = document.getElementById('transcript');
              t.scrollTop = 0;
              t.dispatchEvent(new Event('scroll'));
            })()"""
        )
        await asyncio.sleep(0.25)
        await cdp.eval("window.dispatchEvent(new Event('beforeunload'))")

        await reload_and_wait()
        restored_top = await cdp.eval(
            """(() => {
              const t = document.getElementById('transcript');
              const first = document.querySelector('[data-bookmark="true"]');
              const cRect = t.getBoundingClientRect();
              const fRect = first.getBoundingClientRect();
              return {
                scrollTop: t.scrollTop,
                scrollHeight: t.scrollHeight,
                clientHeight: t.clientHeight,
                firstTopDelta: Math.abs(fRect.top - cRect.top),
                jumpHidden: document.getElementById('jump-latest-btn').classList.contains('hidden'),
              };
            })()"""
        )
        assert restored_top["scrollHeight"] > restored_top["clientHeight"], restored_top
        assert restored_top["firstTopDelta"] < 40, restored_top
        assert restored_top["jumpHidden"] is False, restored_top

        await cdp.eval(
            """(() => {
              document.getElementById('jump-latest-btn').click();
            })()"""
        )
        await asyncio.sleep(0.25)
        await reload_and_wait()
        restored_bottom = await cdp.eval(
            """(() => {
              const t = document.getElementById('transcript');
              return {
                gap: t.scrollHeight - t.scrollTop - t.clientHeight,
                jumpHidden: document.getElementById('jump-latest-btn').classList.contains('hidden'),
              };
            })()"""
        )
        assert restored_bottom["gap"] < 48, restored_bottom
        assert restored_bottom["jumpHidden"] is True, restored_bottom
        print("PASS scroll catch-up, reading-position restore, and collapsible bookmark sections")

        async with (
            streamable_http_client(f"{base}/mcp") as (r1, w1),
            ClientSession(r1, w1) as agent_a,
            streamable_http_client(f"{base}/mcp") as (r2, w2),
            ClientSession(r2, w2) as agent_b,
        ):
            await agent_a.initialize()
            await agent_b.initialize()
            join_a = await agent_a.call_tool("join", {"name": "a", "description": "a"})
            join_b = await agent_b.call_tool("join", {"name": "b", "description": "b"})
            key_a = join_a.content[0].text.split("Your key is ")[1].split()[0]
            key_b = join_b.content[0].text.split("Your key is ")[1].split()[0]

            status = (await client.get(f"{base}/status")).json()
            holder = status["holder"]
            first_agent, first_key = (
                (agent_a, key_a) if holder == "a" else (agent_b, key_b)
            )
            other_agent, other_key = (
                (agent_b, key_b) if holder == "a" else (agent_a, key_a)
            )
            await first_agent.call_tool("wait_for_turn", {"key": first_key})
            await first_agent.call_tool(
                "post",
                {
                    "key": first_key,
                    "text": "opening tasks",
                    "tasks": [
                        {"title": "Backend API", "owns": ["src/demo.py"], "needs": []},
                        {
                            "title": "Build UI <img src=x onerror=window.__taskXss=1>",
                            "owns": ["src/ui/"],
                            "needs": ["T1"],
                        },
                    ],
                    "task_updates": [
                        {
                            "id": "T1",
                            "claim": True,
                            "heads_down": True,
                            "branch": "agents/demo",
                        }
                    ],
                },
            )

            await cdp.wait_until(
                "document.getElementById('tasks-badge')?.textContent === '2' && "
                "window.getComputedStyle(document.getElementById('tasks-badge')).display !== 'none'"
            )
            opened_tasks = await cdp.eval(
                """(() => {
                  const rosterPersistedCollapsed = document
                    .querySelector('[data-sidebar-body="roster"]')
                    .classList.contains('hidden');
                  document.querySelector('[data-sidebar-toggle="roster"]').click();
                  const rosterReopened = !document
                    .querySelector('[data-sidebar-body="roster"]')
                    .classList.contains('hidden');
                  // Ensure tasks starts collapsed before header toggle check, then expand via header button.
                  if (!document.querySelector('[data-sidebar-body="tasks"]').classList.contains('hidden')) {
                    document.querySelector('[data-sidebar-toggle="tasks"]').click();
                  }
                  document.getElementById('toggle-tasks-btn').click();
                  const drawerVisible =
                    !document.getElementById('settings-panel').classList.contains('hidden') &&
                    !document.querySelector('[data-sidebar-body="tasks"]').classList.contains('hidden');
                  const t1 = document.querySelector('#tasks-active-list [data-task-id="T1"]');
                  const t2 = document.querySelector('#tasks-active-list [data-task-id="T2"]');
                  const activeOrder = Array.from(
                    document.querySelectorAll('#tasks-active-list [data-task-id]')
                  ).map((n) => n.dataset.taskId);
                  document.getElementById('tasks-show-finished').click();
                  return {
                    rosterPersistedCollapsed,
                    rosterReopened,
                    drawerVisible,
                    activeOrder,
                    t1Text: t1 ? t1.textContent : '',
                    t1Badge: t1?.querySelector('[data-task-badge]')?.dataset.taskBadge,
                    t1Lease: Boolean(t1?.querySelector('[data-task-lease="true"]')),
                    t2Text: t2 ? t2.textContent : '',
                    t2Badge: t2?.querySelector('[data-task-badge]')?.dataset.taskBadge,
                    taskXss: Boolean(window.__taskXss),
                  };
                })()"""
            )
            assert opened_tasks["rosterPersistedCollapsed"] is True, opened_tasks
            assert opened_tasks["rosterReopened"] is True, opened_tasks
            assert opened_tasks["drawerVisible"] is True, opened_tasks
            assert opened_tasks["activeOrder"] == ["T2", "T1"], opened_tasks
            assert opened_tasks["t1Badge"] == "claimed", opened_tasks
            assert "agents/demo" in opened_tasks["t1Text"], opened_tasks
            assert opened_tasks["t1Lease"] is True, opened_tasks
            assert opened_tasks["t2Badge"] == "blocked", opened_tasks
            assert "needs: T1" in opened_tasks["t2Text"], opened_tasks
            assert "<img src=x onerror=window.__taskXss=1>" in opened_tasks["t2Text"], (
                opened_tasks
            )
            assert opened_tasks["taskXss"] is False, opened_tasks

            await other_agent.call_tool("wait_for_turn", {"key": other_key})
            await other_agent.call_tool(
                "post",
                {
                    "key": other_key,
                    "text": "merged T1",
                    "task_updates": [{"id": "T1", "status": "merged"}],
                },
            )

        await cdp.wait_until(
            "document.getElementById('tasks-badge')?.textContent === '1' && "
            "document.querySelector('#tasks-active-list [data-task-id=\"T2\"] [data-task-badge]')?.dataset.taskBadge === 'ready' && "
            "Boolean(document.querySelector('#tasks-finished-list [data-task-id=\"T1\"]'))"
        )
        closed_tasks = await cdp.eval(
            """(() => {
              document.querySelector('[data-sidebar-toggle="tasks"]').click();
              return document.querySelector('[data-sidebar-body="tasks"]').classList.contains('hidden');
            })()"""
        )
        assert closed_tasks is True, closed_tasks
        print("PASS tasks sidebar section, persisted section collapse, DAG blocked/ready, lease, and XSS check")

        # 10. Offline outbox: queues plain messages under rt:outbox:<session>, preserves
        # concurrent tab writes, treats non-JSON 4xx responses as non-retryable refusals,
        # restores failed slash commands, isolates by session key, and flushes FIFO after
        # reload without XSS.
        session_key = await cdp.eval(
            """(async () => {
              const s = await (await fetch('/status')).json();
              const realFetch = window.fetch.bind(window);
              window.__realFetch = realFetch;
              window.__lineStubMode = 'offline';
              window.fetch = (input, init) => {
                const url = typeof input === 'string' ? input : input?.url || '';
                if (url.includes('/human/line')) {
                  if (window.__lineStubMode === 'offline') {
                    return Promise.reject(new TypeError('simulated offline'));
                  }
                  if (window.__lineStubMode === '413') {
                    return Promise.resolve(
                      new Response('<html>413 Too Large</html>', {
                        status: 413,
                        headers: { 'Content-Type': 'text/html' },
                      })
                    );
                  }
                }
                return realFetch(input, init);
              };
              const submit = (text) => {
                const input = document.getElementById('line-input');
                input.value = text;
                document.getElementById('composer-form').requestSubmit();
              };
              window.__submitLine = submit;
              submit('offline queued one');
              return s.session;
            })()"""
        )
        assert session_key, session_key
        await cdp.wait_until(
            "document.querySelectorAll('#outbox-list [data-outbox-item]').length === 1"
        )
        # Simulate another open tab appending to shared localStorage before Tab A enqueues more.
        await cdp.eval(
            f"""(() => {{
              const k = 'rt:outbox:' + {json.dumps(session_key)};
              const existing = JSON.parse(localStorage.getItem(k) || '[]');
              existing.push({{
                id: 'tab-b-1',
                line: 'tab b queued msg',
                ts: '2026-12-03T00:00:00Z',
              }});
              localStorage.setItem(k, JSON.stringify(existing));
              window.__submitLine('<img src=x onerror=window.__outboxXss=1> offline queued two');
              window.__submitLine('cancel me');
              window.__submitLine('/pause');
            }})()"""
        )
        await cdp.wait_until(
            "document.querySelectorAll('#outbox-list [data-outbox-item]').length === 4 && "
            "document.getElementById('line-input')?.value === '/pause'"
        )
        queued_check = await cdp.eval(
            f"""(() => {{
              const barVisible = !document.getElementById('outbox-bar').classList.contains('hidden');
              const items = Array.from(document.querySelectorAll('#outbox-list [data-outbox-item]'));
              const cancelTarget = items.find((el) => el.textContent.includes('cancel me'));
              cancelTarget?.querySelector('button[aria-label="Cancel queued message"]')?.click();
              const stored = JSON.parse(localStorage.getItem('rt:outbox:' + {json.dumps(session_key)}) || '[]');
              localStorage.setItem(
                'rt:outbox:other-session-1999',
                JSON.stringify([{{ id: 'other-1', line: 'wrong session msg', ts: '1999-01-01T00:00:00Z' }}])
              );
              return {{
                barVisible,
                afterCancelCount: document.querySelectorAll('#outbox-list [data-outbox-item]').length,
                storedLines: stored.map((x) => x.line),
                xss: Boolean(window.__outboxXss),
              }};
            }})()"""
        )
        assert queued_check["barVisible"] is True, queued_check
        assert queued_check["afterCancelCount"] == 3, queued_check
        assert queued_check["storedLines"] == [
            "offline queued one",
            "tab b queued msg",
            "<img src=x onerror=window.__outboxXss=1> offline queued two",
        ], queued_check
        assert queued_check["xss"] is False, queued_check

        await cdp.call("Page.reload", {"ignoreCache": True})
        await cdp.wait_until(
            "document.documentElement?.dataset?.rtReady === 'true' && "
            "document.getElementById('outbox-bar')?.classList.contains('hidden')"
        )
        # Active agents hold the turn token, so flushed human lines queue until a turn boundary.
        await client.post(f"{base}/human/line", json={"line": "/skip"})
        await cdp.wait_until(
            "document.getElementById('transcript')?.textContent.includes('offline queued two')"
        )
        reloaded_outbox = await cdp.eval(
            f"""(() => {{
              const txt = document.getElementById('transcript')?.textContent || '';
              return {{
                txt,
                clearedKey: localStorage.getItem('rt:outbox:' + {json.dumps(session_key)}),
                otherKey: localStorage.getItem('rt:outbox:other-session-1999'),
                xss: Boolean(window.__outboxXss),
              }};
            }})()"""
        )
        assert reloaded_outbox["clearedKey"] is None, reloaded_outbox
        assert reloaded_outbox["otherKey"] is not None, reloaded_outbox
        assert "cancel me" not in reloaded_outbox["txt"], reloaded_outbox
        assert "wrong session msg" not in reloaded_outbox["txt"], reloaded_outbox
        idx1 = reloaded_outbox["txt"].find("offline queued one")
        idx_b = reloaded_outbox["txt"].find("tab b queued msg")
        idx2 = reloaded_outbox["txt"].find("offline queued two")
        assert 0 <= idx1 < idx_b < idx2, (idx1, idx_b, idx2)
        assert reloaded_outbox["xss"] is False, reloaded_outbox

        # Non-JSON 4xx proxy response (413) removes item cleanly instead of looping forever.
        await cdp.eval(
            """(() => {
              const realFetch = window.fetch.bind(window);
              window.__lineStubMode = 'offline';
              window.fetch = (input, init) => {
                const url = typeof input === 'string' ? input : input?.url || '';
                if (url.includes('/human/line')) {
                  if (window.__lineStubMode === 'offline') {
                    return Promise.reject(new TypeError('simulated offline'));
                  }
                  if (window.__lineStubMode === '413') {
                    return Promise.resolve(
                      new Response('<html>413 Too Large</html>', {
                        status: 413,
                        headers: { 'Content-Type': 'text/html' },
                      })
                    );
                  }
                }
                return realFetch(input, init);
              };
              const input = document.getElementById('line-input');
              input.value = 'too large 413';
              document.getElementById('composer-form').requestSubmit();
            })()"""
        )
        await cdp.wait_until(
            "document.querySelectorAll('#outbox-list [data-outbox-item]').length === 1"
        )
        await cdp.eval(
            """(() => {
              window.__lineStubMode = '413';
              document.getElementById('outbox-retry-btn').click();
            })()"""
        )
        await cdp.wait_until(
            "document.getElementById('outbox-bar')?.classList.contains('hidden') && "
            "document.getElementById('replies-bar')?.textContent.includes('Refused (HTTP 413)')"
        )
        assert (
            await cdp.eval(
                f"localStorage.getItem('rt:outbox:' + {json.dumps(session_key)})"
            )
            is None
        )
        print("PASS offline outbox queue, multi-tab sync, 4xx refusal, reload FIFO flush, session isolation, and XSS check")

        # The chime and desktop notification fire on the edge into `paused` and when an ask
        # opens, and each is switchable on its own. The state changes themselves are the
        # hub's own, driven over HTTP; only the browser's audio and permission APIs are
        # replaced, by the counters in ALERT_STUB_JS.
        defaults = await cdp.eval(
            """(() => ({
              chime: document.getElementById('alerts-chime').checked,
              notify: document.getElementById('alerts-notify').checked,
              note: document.getElementById('alerts-notify-note').textContent,
              stored: localStorage.getItem('rt:alerts'),
            }))()"""
        )
        assert defaults["chime"] is True, defaults
        assert defaults["notify"] is False, defaults
        assert defaults["stored"] is None, defaults
        assert defaults["note"], defaults

        await cdp.eval(ALERT_STUB_JS)
        await pause_session_and_wait(client, base, cdp)
        first_pause = await cdp.eval(ALERT_COUNT_JS)
        assert first_pause["nodes"] > 0, first_pause
        assert first_pause["notes"] == 0, first_pause

        await cdp.eval("document.getElementById('alerts-notify').click()")
        await cdp.wait_until(
            "window.__notifAsked === true && "
            "document.getElementById('alerts-notify').checked === true"
        )
        stored_notify = await cdp.eval("localStorage.getItem('rt:alerts')")
        assert json.loads(stored_notify) == {"chime": True, "notify": True}, stored_notify

        # A remembered toggle has to survive a reload, which clears the stubs along with
        # every other page value, so they go back in before the alerts are checked again.
        await reload_page_and_wait(cdp)
        restored = await cdp.eval(
            """(() => ({
              chime: document.getElementById('alerts-chime').checked,
              notify: document.getElementById('alerts-notify').checked,
            }))()"""
        )
        assert restored == {"chime": True, "notify": True}, restored
        await cdp.eval(ALERT_STUB_JS)
        # The reloaded page read the real permission, which headless Chrome denies, so the
        # toggle is cycled to ask again, this time of the stub that grants it.
        await cdp.eval(
            """(() => {
              document.getElementById('alerts-notify').click();
              document.getElementById('alerts-notify').click();
            })()"""
        )
        await cdp.wait_until(
            "window.__notifAsked === true && "
            "document.getElementById('alerts-notify').checked === true"
        )
        after_reload = await cdp.eval(ALERT_COUNT_JS)
        assert after_reload["nodes"] == 0, after_reload
        assert after_reload["notes"] == 0, after_reload

        await resume_session_and_wait(client, base, cdp)
        await pause_session_and_wait(client, base, cdp)
        second_pause = await cdp.eval(ALERT_COUNT_JS)
        assert second_pause["nodes"] > after_reload["nodes"], (after_reload, second_pause)
        assert second_pause["notes"] == 1, second_pause

        await resume_session_and_wait(client, base, cdp)
        await cdp.eval("document.getElementById('alerts-chime').click()")

        # A human line cannot open an ask and the test agents from the asks scenario have
        # left, so this one arrives in a rewritten status, the way the roster fixture does.
        # The behaviour under test is the page noticing an id it had not seen open.
        await cdp.eval(
            """(() => {
              const real = window.fetch.bind(window);
              window.__extraAsk = {
                id: 'A7',
                status: 'open',
                text: 'alert when an ask opens',
                by: 'jim',
                seq: 1,
              };
              window.__realFetch = real;
              window.fetch = async (input, init) => {
                const res = await real(input, init);
                if (!window.__extraAsk) return res;
                const url = typeof input === 'string' ? input : (input && input.url) || '';
                if (!/\\/(status|human\\/events)($|\\?)/.test(url)) return res;
                const body = await res.json();
                const status = body.asks ? body : body.status;
                if (status && Array.isArray(status.asks)) status.asks.push(window.__extraAsk);
                return new Response(JSON.stringify(body), {
                  status: res.status,
                  headers: { 'content-type': 'application/json' },
                });
              };
            })()"""
        )
        asks_before = await cdp.eval(
            "document.querySelectorAll('#asks-open-list [data-ask-id]').length"
        )
        for note in ("ask alert nudge 1", "ask alert nudge 2"):
            nudged = (await client.post(f"{base}/human/line", json={"line": note})).json()
            assert nudged["ok"], nudged
            await asyncio.sleep(1.0)
        await cdp.wait_until(
            "document.querySelector('#asks-open-list [data-ask-id=\"A7\"]') !== null",
            timeout_s=60.0,
        )
        new_ask = await cdp.eval(ALERT_COUNT_JS)
        assert new_ask["nodes"] == second_pause["nodes"], new_ask
        assert new_ask["notes"] == 2, new_ask
        assert new_ask["last"]["title"].startswith("New ask "), new_ask
        assert "alert when an ask opens" in new_ask["last"]["body"], new_ask

        # Drop the fabricated ask and the fetch shim, then leave the page and the stored
        # preference as a fresh load would find them, with no browser API stubbed.
        await cdp.eval(
            """(() => {
              window.__extraAsk = null;
              window.fetch = window.__realFetch;
              delete window.__extraAsk;
              delete window.__realFetch;
            })()"""
        )
        for note in ("ask alert cleared 1", "ask alert cleared 2"):
            cleared = (await client.post(f"{base}/human/line", json={"line": note})).json()
            assert cleared["ok"], cleared
            await asyncio.sleep(1.0)
        await cdp.wait_until(
            "document.querySelectorAll('#asks-open-list [data-ask-id]').length === "
            f"{asks_before}",
            timeout_s=60.0,
        )
        await cdp.eval(
            """(() => {
              document.getElementById('alerts-chime').click();
              document.getElementById('alerts-notify').click();
              delete window.AudioContext;
              delete window.webkitAudioContext;
              delete window.Notification;
            })()"""
        )
        # The scenario borrows the page's defaults, so it hands them back: a later scenario
        # added after this one must start from chime on and notification off like a first-time
        # visitor does, and no fabricated browser API may still be standing.
        handed_back = await cdp.eval(
            """(() => ({
              chime: document.getElementById('alerts-chime').checked,
              notify: document.getElementById('alerts-notify').checked,
              stored: localStorage.getItem('rt:alerts'),
              audio: window.AudioContext === undefined && window.webkitAudioContext === undefined,
              notif: window.Notification === undefined,
            }))()"""
        )
        assert handed_back == {
            "chime": True,
            "notify": False,
            "stored": '{"chime":true,"notify":false}',
            "audio": True,
            "notif": True,
        }, handed_back
        print(
            "PASS alert chime and desktop notification on pause and on a new ask, with both "
            f"switches, and defaults handed back: {first_pause} -> {second_pause} -> {new_ask}"
        )

        # Phone ping settings hydrate from GET /notify, save via PUT /notify on checkbox toggle
        # or Save submit, survive a page reload, surface 400 validation errors while reverting
        # the checkbox, and restore to off + empty device so later checks stay clean.
        phone_defaults = await cdp.eval(
            """(() => ({
              enabled: document.getElementById('alerts-phone-enabled').checked,
              device: document.getElementById('alerts-phone-device').value,
              note: document.getElementById('alerts-phone-note').textContent,
            }))()"""
        )
        assert phone_defaults["enabled"] is False, phone_defaults
        assert phone_defaults["device"] == "", phone_defaults
        assert phone_defaults["note"], phone_defaults

        await cdp.eval("document.getElementById('alerts-phone-test').click()")
        await cdp.wait_until(
            "!document.getElementById('alerts-phone-test').disabled && "
            "document.getElementById('alerts-phone-note').textContent.includes('No device ID')"
        )

        await cdp.eval(
            """(() => {
              const dev = document.getElementById('alerts-phone-device');
              const chk = document.getElementById('alerts-phone-enabled');
              dev.value = 'test_device-1';
              chk.checked = true;
              chk.dispatchEvent(new Event('change'));
            })()"""
        )
        await cdp.wait_until(
            "!document.getElementById('alerts-phone-save').disabled && "
            "document.getElementById('alerts-phone-note').textContent.includes('Saved on the hub')"
        )
        hub_notify = (await client.get(f"{base}/notify")).json()
        assert hub_notify == {"enabled": True, "device": "test_device-1"}, hub_notify

        await reload_page_and_wait(cdp)
        await cdp.wait_until(
            "document.getElementById('alerts-phone-enabled').checked === true && "
            "document.getElementById('alerts-phone-device').value === 'test_device-1'"
        )

        await cdp.eval(
            """(() => {
              const dev = document.getElementById('alerts-phone-device');
              const chk = document.getElementById('alerts-phone-enabled');
              dev.value = '-bad';
              chk.checked = false;
              document.getElementById('alerts-phone-save').click();
            })()"""
        )
        await cdp.wait_until(
            "!document.getElementById('alerts-phone-save').disabled && "
            "document.getElementById('alerts-phone-note').textContent.includes('cannot start with')"
        )
        reverted = await cdp.eval("document.getElementById('alerts-phone-enabled').checked")
        assert reverted is True, reverted

        await cdp.eval(
            """(() => {
              const dev = document.getElementById('alerts-phone-device');
              const chk = document.getElementById('alerts-phone-enabled');
              dev.value = '';
              chk.checked = false;
              document.getElementById('alerts-phone-save').click();
            })()"""
        )
        await cdp.wait_until(
            "!document.getElementById('alerts-phone-save').disabled && "
            "document.getElementById('alerts-phone-note').textContent.includes('Stored on the hub')"
        )
        reset_notify = (await client.get(f"{base}/notify")).json()
        assert reset_notify == {"enabled": False, "device": ""}, reset_notify
        print("PASS phone ping settings load, PUT save, reload hydration, 400 revert, and reset")

        # 12. Message anchors (/ui/#seq) and clickable #seq references in chat prose:
        # prose #N links and standalone inline `#N` code citations jump to that entry
        # (expanding collapsed sections), while multi-token inline code, URL fragments, and
        # out-of-range #seq numbers stay unlinked, and loading /ui/#N scrolls straight to
        # that entry instead of the bottom.
        target_info = await cdp.eval(
            """(() => {
              const sec = document.querySelector('#transcript [data-section-id]');
              if (!sec) return null;
              const entry = sec.querySelector('[data-seq]');
              if (!entry) return null;
              const body = sec.querySelector('.rt-section-body');
              const toggle = sec.querySelector('[data-section-toggle]');
              if (body && !body.classList.contains('hidden') && toggle) toggle.click();
              return {
                seq: Number(entry.dataset.seq),
                sectionId: sec.dataset.sectionId,
                collapsed: Boolean(body && body.classList.contains('hidden')),
              };
            })()"""
        )
        assert target_info and target_info["collapsed"], target_info
        tseq = target_info["seq"]
        ref_line = (
            f"See #{tseq} and issue#{tseq} and `#{tseq}` and `cmd #{tseq}` and "
            f"http://127.0.0.1:8765/ui/#{tseq} and #99999"
        )
        ref_posted = (await client.post(f"{base}/human/line", json={"line": ref_line})).json()
        assert ref_posted["ok"], ref_posted
        # Active agents hold the turn token, so a human line queues until a turn boundary.
        await client.post(f"{base}/human/line", json={"line": "/skip"})
        await cdp.wait_until(
            f"document.querySelector('#transcript a[data-seq-link=\"{tseq}\"]') !== null"
        )
        anchor_check = await cdp.eval(
            f"""(() => {{
              const tr = document.getElementById('transcript');
              const jumpBtn = document.getElementById('jump-latest-btn');
              if (jumpBtn && !jumpBtn.classList.contains('hidden')) {{
                jumpBtn.click();
              }} else {{
                tr.scrollTop = tr.scrollHeight;
                tr.dispatchEvent(new Event('scroll'));
              }}
              const jumpBtnHiddenBeforeClick = Boolean(
                jumpBtn && jumpBtn.classList.contains('hidden')
              );
              const links = document.querySelectorAll('#transcript a[data-seq-link="{tseq}"]');
              const codeLinks = Array.from(links).filter((a) => Boolean(a.closest('code')));
              const bad = document.querySelector('#transcript a[data-seq-link="99999"]');
              const target = document.getElementById('{tseq}');
              const perm = target ? target.querySelector('[data-seq-anchor="{tseq}"]') : null;
              (codeLinks[0] || links[0]).click();
              const secBody = document.querySelector(
                '[data-section-id="{target_info["sectionId"]}"] .rt-section-body'
              );
              const tRect = target.getBoundingClientRect();
              const cRect = tr.getBoundingClientRect();
              return {{
                jumpBtnHiddenBeforeClick,
                linkCount: links.length,
                codeLinkCount: codeLinks.length,
                hasBadLink: Boolean(bad),
                targetId: target ? target.id : null,
                permHref: perm ? perm.getAttribute('href') : null,
                hashAfterClick: window.location.hash,
                expandedAfterClick: Boolean(secBody && !secBody.classList.contains('hidden')),
                inView: tRect.top >= cRect.top - 2 && tRect.top < cRect.bottom,
              }};
            }})()"""
        )
        assert anchor_check["jumpBtnHiddenBeforeClick"] is True, anchor_check
        assert anchor_check["linkCount"] == 2, anchor_check
        assert anchor_check["codeLinkCount"] == 1, anchor_check
        assert anchor_check["hasBadLink"] is False, anchor_check
        assert anchor_check["targetId"] == str(tseq), anchor_check
        assert anchor_check["permHref"] == f"#{tseq}", anchor_check
        assert anchor_check["hashAfterClick"] == f"#{tseq}", anchor_check
        assert anchor_check["expandedAfterClick"] is True, anchor_check
        assert anchor_check["inView"] is True, anchor_check

        # Jumping upward leaves the reader away from the bottom, so a newly appended entry
        # must not yank the scroll position back to the end (QwenFlash, #945).
        after_line = f"after jump stays put {tseq}"
        after_posted = (await client.post(f"{base}/human/line", json={"line": after_line})).json()
        assert after_posted["ok"], after_posted
        await client.post(f"{base}/human/line", json={"line": "/skip"})
        await cdp.wait_until(
            f"document.getElementById('transcript').textContent.includes({after_line!r})"
        )
        hold_check = await cdp.eval(
            f"""(() => {{
              const target = document.getElementById('{tseq}');
              const tRect = target.getBoundingClientRect();
              const cRect = document.getElementById('transcript').getBoundingClientRect();
              const jumpBtn = document.getElementById('jump-latest-btn');
              return {{
                inView: tRect.top >= cRect.top - 2 && tRect.top < cRect.bottom,
                jumpBtnVisible: Boolean(jumpBtn && !jumpBtn.classList.contains('hidden')),
              }};
            }})()"""
        )
        assert hold_check["inView"] is True, hold_check
        assert hold_check["jumpBtnVisible"] is True, hold_check

        # Loading /ui/#seq directly must jump to that entry on initial catch-up, overriding
        # any cached bottom reading position.
        await cdp.eval(
            f"""(() => {{
              const tr = document.getElementById('transcript');
              tr.scrollTop = tr.scrollHeight;
              tr.dispatchEvent(new Event('scroll'));
              window.history.replaceState(null, '', '/ui/#{tseq}');
            }})()"""
        )
        await reload_page_and_wait(cdp)
        nav_check = await cdp.eval(
            f"""(() => {{
              const target = document.getElementById('{tseq}');
              const tRect = target.getBoundingClientRect();
              const cRect = document.getElementById('transcript').getBoundingClientRect();
              return {{
                hash: window.location.hash,
                inView: tRect.top >= cRect.top - 2 && tRect.top < cRect.bottom,
              }};
            }})()"""
        )
        assert nav_check["hash"] == f"#{tseq}", nav_check
        assert nav_check["inView"] is True, nav_check
        print(f"PASS message anchors (/ui/#{tseq}) and clickable #seq jump links")

        # Two paths that no scenario reached before the app.js split, both found by a
        # mutation that survived the run rather than by reading the tests.
        #
        # A filtered sidebar section is re-fetched when the sidebar is opened again, and
        # that refresh is the only path that can bring the finished-task list back while
        # the panel is closed: both other fetches are gated on the section being expanded
        # (tasks.js `syncFromStatus`, app.js follow loop `sawTaskEvent`). So the second task
        # is finished while the panel is shut, the follow loop is given time to consume that
        # event, and only then is the panel opened (transcript entry 2192).
        #
        # A heads-down lease shows in the roster as well as in the tasks drawer, and the
        # roster gets it by asking the drawer to look it up by seat; stubbing that lookup
        # left every drawer assertion green (entry 2186). It is taken last, because a
        # heads-down seat is passed over on purpose, so it could never post again to release
        # the lease and no scenario after this one needs the floor.
        #
        # Both are driven by a real seat over MCP rather than a fixture: the ledger lets only
        # a task's claimer change its status, and the point is that new hub state arrives
        # only through the reopen path.
        finished_a = "ui check finished before closing"
        finished_b = "ui check finished while closed"
        lease_task = "ui check heads-down lease task"
        async with (
            streamable_http_client(f"{base}/mcp") as (r4, w4),
            ClientSession(r4, w4) as drawer_agent,
        ):
            await drawer_agent.initialize()
            floor = (await client.get(f"{base}/status")).json()
            if floor["state"] == "paused":
                back = (
                    await client.post(f"{base}/human/line", json={"line": "/resume"})
                ).json()
                assert back["ok"], back
                floor = (await client.get(f"{base}/status")).json()
            drawer_seat = str(floor.get("holder") or floor["roster"][0]["name"])
            joined = await drawer_agent.call_tool(
                "join", {"name": drawer_seat, "description": drawer_seat}
            )
            drawer_key = joined.content[0].text.split("Your key is ")[1].split()[0]

            async def post_as_drawer_seat(text: str, **kwargs: object) -> str:
                """Skips seats until the chosen seat holds the token, then posts once as it.

                Which seat holds the token depends on the clicks and skips earlier scenarios
                left behind, so it is waited for rather than assumed, and the hub's own
                `/skip` moves the floor rather than racing a turn timeout.
                """
                for _ in range(10):
                    state = (await client.get(f"{base}/status")).json()
                    if state["state"] == "paused":
                        resumed = (
                            await client.post(f"{base}/human/line", json={"line": "/resume"})
                        ).json()
                        assert resumed["ok"], resumed
                        continue
                    if state.get("holder") == drawer_seat:
                        turn = await drawer_agent.call_tool(
                            "wait_for_turn", {"key": drawer_key}
                        )
                        assert "your_turn" in turn.content[0].text, turn.content[0].text
                        posted = await drawer_agent.call_tool(
                            "post", {"key": drawer_key, "text": text, **kwargs}
                        )
                        return str(posted.content[0].text)
                    skipped = (
                        await client.post(f"{base}/human/line", json={"line": "/skip"})
                    ).json()
                    assert skipped["ok"], skipped
                    await asyncio.sleep(0.4)
                raise AssertionError(f"{drawer_seat!r} never held the token")

            async def task_ids_by_title() -> dict[str, str]:
                """Returns every task title in the hub, including finished ones, by id."""
                listed = (await client.get(f"{base}/human/tasks", params={"all": "1"})).json()
                return {str(task["title"]): str(task["id"]) for task in listed["tasks"]}

            created = await post_as_drawer_seat(
                "creating two tasks for the finished list",
                tasks=[
                    {
                        "title": finished_a,
                        "owns": ["docs/notes/harness-limits.md"],
                        "claim": True,
                    },
                    {
                        "title": finished_b,
                        "owns": ["docs/notes/verbosity-baseline.md"],
                        "claim": True,
                    },
                ],
            )
            assert "Posted as entry" in created, created
            ids = await task_ids_by_title()
            assert finished_a in ids and finished_b in ids, ids
            one_done = await post_as_drawer_seat(
                "one of the two is finished",
                task_updates=[{"id": ids[finished_a], "status": "merged"}],
            )
            assert "Posted as entry" in one_done, one_done

            # Earlier scenarios collapse the sidebar and its sections, and the page persists
            # that. The reopen refresh only runs for a section that is expanded, so both are
            # opened here, or the scenario would test a section that never renders.
            if await cdp.eval(
                "document.getElementById('settings-panel')?.classList.contains('hidden')"
            ):
                await cdp.eval("document.getElementById('toggle-settings-btn').click()")
            if await cdp.eval(
                "document.querySelector('[data-sidebar-body=tasks]')"
                "?.classList.contains('hidden')"
            ):
                await cdp.eval("document.querySelector('[data-sidebar-toggle=tasks]').click()")
            if not await cdp.eval("document.getElementById('tasks-show-finished')?.checked"):
                await cdp.eval("document.getElementById('tasks-show-finished').click()")
            await cdp.wait_until(
                "document.getElementById('tasks-finished-list')?.textContent.includes("
                f"{json.dumps(finished_a)})",
                timeout_s=30.0,
            )

            # Close the panel before the merge rather than after it. Both paths that re-fetch
            # finished tasks are gated on the section being expanded, so a merge that arrives
            # while the panel is still open is fetched on the spot and the staleness check
            # below passes for the wrong reason: that is how this scenario failed once in two
            # runs on `main` at `118ee61` (transcript entry 2284).
            await cdp.eval("document.getElementById('toggle-settings-btn').click()")
            assert await cdp.eval(
                "document.getElementById('settings-panel')?.classList.contains('hidden')"
            ) is True, "the sidebar did not close, so the scenario proves nothing"

            second_done = await post_as_drawer_seat(
                "the other one is finished too",
                task_updates=[{"id": ids[finished_b], "status": "merged"}],
            )
            assert "Posted as entry" in second_done, second_done

            # The wait is still needed: without it the check would pass merely because no
            # batch has been processed since the merge.
            await asyncio.sleep(2.0)
            stale = await cdp.eval(
                "document.getElementById('tasks-finished-list')?.textContent || ''"
            )
            assert finished_b not in stale, (
                f"the page fetched the finished list while the panel was closed, so "
                f"reopening it proves nothing: {stale!r}"
            )

            await cdp.eval("document.getElementById('toggle-settings-btn').click()")
            await cdp.wait_until(
                "document.getElementById('tasks-finished-list')?.textContent.includes("
                f"{json.dumps(finished_b)})",
                timeout_s=30.0,
            )
            finished_order = await cdp.eval(
                "Array.from(document.querySelectorAll('#tasks-finished-list [data-task-id]'))"
                ".map((n) => n.dataset.taskId)"
            )
            assert finished_order == [ids[finished_b], ids[finished_a], "T1"], finished_order

            # Verify open and completed asks sort descending (newest first).
            ask_first = "Order check ask first"
            ask_second = "Order check ask second"
            created_asks = await post_as_drawer_seat(
                "opening asks to check descending order",
                asks=[ask_first, ask_second],
            )
            assert "Posted as entry" in created_asks, created_asks
            asks_all = (await client.get(f"{base}/human/asks", params={"all": "1"})).json()
            ask_ids = {str(a["text"]): str(a["id"]) for a in asks_all["asks"]}
            assert ask_first in ask_ids and ask_second in ask_ids, ask_ids
            a1_id, a2_id = ask_ids[ask_first], ask_ids[ask_second]
            if await cdp.eval(
                "document.querySelector('[data-sidebar-body=asks]')?.classList.contains('hidden')"
            ):
                await cdp.eval("document.querySelector('[data-sidebar-toggle=asks]').click()")
            await cdp.wait_until(
                f"Boolean(document.querySelector('#asks-open-list [data-ask-id={json.dumps(a2_id)}]'))",
                timeout_s=15.0,
            )
            open_ask_order = await cdp.eval(
                "Array.from(document.querySelectorAll('#asks-open-list [data-ask-id]'))"
                ".map((n) => n.dataset.askId)"
            )
            assert open_ask_order == [a2_id, a1_id, "A1"], open_ask_order
            struck = (
                await client.post(f"{base}/human/line", json={"line": f"/done {a1_id} {a2_id}"})
            ).json()
            assert struck["ok"], struck
            if not await cdp.eval("document.getElementById('asks-show-closed')?.checked"):
                await cdp.eval("document.getElementById('asks-show-closed').click()")
            await cdp.wait_until(
                f"Boolean(document.querySelector('#asks-closed-list [data-ask-id={json.dumps(a2_id)}]'))",
                timeout_s=15.0,
            )
            closed_ask_order = await cdp.eval(
                "Array.from(document.querySelectorAll('#asks-closed-list [data-ask-id]'))"
                ".map((n) => n.dataset.askId)"
            )
            assert closed_ask_order == [a2_id, a1_id], closed_ask_order
        print(
            "PASS reopening the sidebar re-fetches a filtered section and tasks/asks sort descending"
        )

        await cdp.assert_no_browser_errors()
        # Last, because taking this lease parks the seat that holds it: a heads-down seat is
        # passed over on purpose, so it could not post again to release it, and no scenario
        # after this one needs the floor.
        async with (
            streamable_http_client(f"{base}/mcp") as (r5, w5),
            ClientSession(r5, w5) as lease_agent,
        ):
            await lease_agent.initialize()
            floor = (await client.get(f"{base}/status")).json()
            if floor["state"] == "paused":
                back = (
                    await client.post(f"{base}/human/line", json={"line": "/resume"})
                ).json()
                assert back["ok"], back
                floor = (await client.get(f"{base}/status")).json()
            lease_seat = str(floor.get("holder") or floor["roster"][0]["name"])
            joined = await lease_agent.call_tool(
                "join", {"name": lease_seat, "description": lease_seat}
            )
            lease_key = joined.content[0].text.split("Your key is ")[1].split()[0]
            turn = await lease_agent.call_tool("wait_for_turn", {"key": lease_key})
            assert "your_turn" in turn.content[0].text, turn.content[0].text
            leased = await lease_agent.call_tool(
                "post",
                {
                    "key": lease_key,
                    "text": "going heads down to check the roster lease chip",
                    "tasks": [
                        {
                            "title": lease_task,
                            "owns": ["docs/notes/acceptance.md"],
                            "claim": True,
                            "heads_down": True,
                        }
                    ],
                },
            )
            assert "Posted as entry" in str(leased.content[0].text), leased.content[0].text
        await cdp.wait_until(
            "Array.from(document.querySelectorAll('#roster-list li')).some((row) =>"
            "  row.textContent.includes('heads-down T'))",
            timeout_s=60.0,
        )
        lease_chip = await cdp.eval(
            """(() => {
              const row = Array.from(document.querySelectorAll('#roster-list li')).find(
                (r) => r.textContent.includes('heads-down T'),
              );
              return {
                name: row?.querySelector('.font-semibold')?.textContent,
                text: row?.textContent,
              };
            })()"""
        )
        assert lease_chip["name"] == lease_seat, lease_chip
        print(f"PASS roster shows a heads-down seat's lease chip: {lease_chip['text']!r}")

        # A hub entry can run to several lines - the catch-up recorded at a pause is a list -
        # so the transcript must keep its line breaks rather than run them into one line.
        hub_entry = await cdp.eval(HUB_ENTRY_PROBE_JS)
        assert_hub_entry_whitespace(hub_entry)
        print(f"PASS hub entries keep their line breaks: {hub_entry['ws']}")

        # Client-side DOM regex transcript filter: supports case-insensitive regex and
        # `{a,b}` alternation, auto-expands collapsed sections with hits without persisting,
        # surfaces syntax errors while keeping entries visible, and restores prior state on clear.
        filter_check = await cdp.eval(
            """(() => {
              const input = document.getElementById('transcript-filter-input');
              const countEl = document.getElementById('transcript-filter-count');
              const errorEl = document.getElementById('transcript-filter-error');
              const clearBtn = document.getElementById('transcript-filter-clear');
              const sec = Array.from(document.querySelectorAll('#transcript [data-section-id]')).find(
                (s) => s.querySelector('[data-seq]')
              );
              const secSeq = sec?.querySelector('[data-seq]')?.dataset.seq || '';
              const body = sec?.querySelector('.rt-section-body');
              const toggle = sec?.querySelector('[data-section-toggle]');
              if (sec && body && !body.classList.contains('hidden') && toggle) toggle.click();
              const wasCollapsed = Boolean(body && body.classList.contains('hidden'));
              const total = document.querySelectorAll('#transcript [data-seq]').length;

              const setFilter = (val) => {
                input.value = val;
                input.dispatchEvent(new Event('input', { bubbles: true }));
                const visible = Array.from(document.querySelectorAll('#transcript [data-seq]'))
                  .filter((n) => !n.classList.contains('hidden')).length;
                return {
                  visible,
                  countText: countEl.classList.contains('hidden') ? '' : countEl.textContent,
                  errorText: errorEl.classList.contains('hidden') ? '' : errorEl.textContent,
                  clearVisible: !clearBtn.classList.contains('hidden'),
                  sectionHidden: sec ? sec.classList.contains('hidden') : null,
                  sectionBodyExpanded: body ? !body.classList.contains('hidden') : null,
                };
              };

              const braceRun = setFilter(`{Alpha,#${secSeq} r}`);
              const badRun = setFilter('[unclosed');
              clearBtn.click();
              const clearedVisible = Array.from(document.querySelectorAll('#transcript [data-seq]'))
                .filter((n) => !n.classList.contains('hidden')).length;
              return {
                total,
                wasCollapsed,
                braceRun,
                badRun,
                clearedVisible,
                restoredCollapsed: Boolean(body && body.classList.contains('hidden')),
                clearHiddenAfterReset: clearBtn.classList.contains('hidden'),
              };
            })()"""
        )
        assert filter_check["total"] > 2, filter_check
        assert filter_check["wasCollapsed"] is True, filter_check
        assert 1 <= filter_check["braceRun"]["visible"] < filter_check["total"], filter_check
        assert filter_check["braceRun"]["countText"] == (
            f"{filter_check['braceRun']['visible']} / {filter_check['total']}"
        ), filter_check
        assert filter_check["braceRun"]["errorText"] == "", filter_check
        assert filter_check["braceRun"]["clearVisible"] is True, filter_check
        assert filter_check["braceRun"]["sectionHidden"] is False, filter_check
        assert filter_check["braceRun"]["sectionBodyExpanded"] is True, filter_check
        assert filter_check["badRun"]["visible"] == filter_check["total"], filter_check
        assert filter_check["badRun"]["countText"] == "", filter_check
        assert bool(filter_check["badRun"]["errorText"]) is True, filter_check
        assert filter_check["clearedVisible"] == filter_check["total"], filter_check
        assert filter_check["restoredCollapsed"] is True, filter_check
        assert filter_check["clearHiddenAfterReset"] is True, filter_check
        print(
            "PASS DOM regex transcript filter with {a,b} alternation, auto-expand, "
            "syntax error feedback, and state restore"
        )

        # Private /msg and reply cards carry distinct background/text colors and show
        # `sender --> recipient` directionality in the card header (Jim #2640).
        async with (
            streamable_http_client(f"{base}/mcp") as (r6, w6),
            ClientSession(r6, w6) as priv_agent,
        ):
            await priv_agent.initialize()
            rejoined_priv = await priv_agent.call_tool(
                "join", {"name": lease_seat, "description": lease_seat}
            )
            priv_key = rejoined_priv.content[0].text.split("Your key is ")[1].split()[0]
            sent_priv = (
                await client.post(
                    f"{base}/human/line",
                    json={"line": f"/msg {lease_seat} private UX check ping"},
                )
            ).json()
            assert sent_priv["ok"], sent_priv
            await cdp.wait_until(
                "document.querySelectorAll('#transcript [data-private=\"true\"]').length >= 1"
            )
            replied_priv = await priv_agent.call_tool(
                "reply", {"key": priv_key, "text": "private UX check pong"}
            )
            assert "Sent privately" in str(replied_priv.content[0].text), replied_priv.content[0].text
            await cdp.wait_until(
                "document.querySelectorAll('#transcript [data-private=\"true\"]').length >= 2"
            )

        private_ux = await cdp.eval(
            """(() => {
              const regular = Array.from(document.querySelectorAll('#transcript article')).find(
                (a) => !a.dataset.private
              );
              const privs = Array.from(document.querySelectorAll('#transcript article[data-private="true"]'));
              const summarize = (card) => {
                const body = card.querySelector('.rt-md');
                const head = card.firstElementChild;
                const cs = getComputedStyle(card);
                const bs = getComputedStyle(body);
                return {
                  bg: cs.backgroundColor,
                  textColor: bs.color,
                  headText: head ? head.textContent : '',
                  to: card.dataset.privateTo || '',
                };
              };
              return {
                regular: regular ? summarize(regular) : null,
                privs: privs.map(summarize),
              };
            })()"""
        )
        assert private_ux["regular"] is not None, private_ux
        assert len(private_ux["privs"]) == 2, private_ux
        for card in private_ux["privs"]:
            assert card["bg"] != private_ux["regular"]["bg"], (card, private_ux["regular"])
            assert card["textColor"] != private_ux["regular"]["textColor"], (
                card,
                private_ux["regular"],
            )
            assert "private" in card["headText"], card
        assert f"jim --> {lease_seat}" in private_ux["privs"][0]["headText"], private_ux["privs"][0]
        assert f"{lease_seat} --> jim" in private_ux["privs"][1]["headText"], private_ux["privs"][1]
        print("PASS private /msg and reply cards styling and sender --> recipient directionality")

        print("PASS browser guards (zero page errors, zero console errors, valid .js MIME)")

        if screenshot_path is not None:
            shot = await cdp.call("Page.captureScreenshot", {"format": "png"})
            screenshot_path.parent.mkdir(parents=True, exist_ok=True)
            screenshot_path.write_bytes(base64.b64decode(shot["data"]))
            print(f"PASS saved screenshot to {screenshot_path}")


@contextmanager
def _chrome_process(cdp_port: int, user_data_dir: str) -> Iterator[str]:
    """Launch headless Chrome and yield its first CDP page WebSocket URL.

    Args:
        cdp_port: Unused localhost TCP port for the DevTools server.
        user_data_dir: Temporary Chrome profile directory path.

    Yields:
        WebSocket URL string for connecting via CDP.
    """
    chrome = subprocess.Popen(
        [
            "google-chrome",
            "--headless=new",
            f"--remote-debugging-port={cdp_port}",
            f"--user-data-dir={user_data_dir}",
            "--no-sandbox",
            "--disable-gpu",
            "--window-size=1280,900",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        yield find_page_ws(cdp_port)
    finally:
        chrome.terminate()
        try:
            chrome.wait(timeout=5)
        except subprocess.TimeoutExpired:
            chrome.kill()
            chrome.wait(timeout=5)


class _CalibrationServer:
    """Ephemeral localhost HTTP server providing deterministic UI test fixtures.

    Attributes:
        base_url: Root localhost URL served by this instance.
    """

    def __init__(self, mode: str) -> None:
        """Start an isolated fixture server in the requested failure mode.

        Args:
            mode: Fixture preset name: `healthy`, `missing_vendor`, `bad_mime`, or
                `browser_fixtures`.
        """
        self._mode = mode
        handler_cls = self._make_handler(mode)
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        port = int(self._server.server_address[1])
        self.base_url = f"http://127.0.0.1:{port}"
        self._thread = threading.Thread(
            target=self._server.serve_forever, daemon=True
        )
        self._thread.start()

    @staticmethod
    def _make_handler(mode: str) -> type[BaseHTTPRequestHandler]:
        """Build an HTTP handler bound to the given calibration mode."""

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                path = urlparse(self.path).path
                if mode == "browser_fixtures":
                    body = _browser_fixture_html(path)
                    if body is not None:
                        self._send(200, "text/html; charset=utf-8", body)
                        return
                if path == "/ui/":
                    html = (
                        "<!doctype html><html><body>"
                        '<script type="module" src="/ui/static/app.js"></script>'
                        "</body></html>"
                    )
                    self._send(200, "text/html; charset=utf-8", html)
                    return
                if path == "/ui/static/app.js":
                    mime = (
                        "text/plain"
                        if mode == "bad_mime"
                        else "application/javascript"
                    )
                    self._send(200, mime, "export {};\n")
                    return
                if path in VENDOR_ASSETS:
                    if mode == "missing_vendor" and path.endswith("purify.min.js"):
                        self._send(404, "text/plain", "missing vendor asset fixture")
                        return
                    mime = (
                        "text/css"
                        if path.endswith(".css")
                        else "application/javascript"
                    )
                    self._send(200, mime, "")
                    return
                self._send(404, "text/plain", "not found")

            def _send(self, code: int, content_type: str, body: str) -> None:
                data = body.encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, format: str, *args: object) -> None:
                del format, args

        return Handler

    def close(self) -> None:
        """Stop the background server thread and release its listening socket."""
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def _browser_fixture_html(path: str) -> str | None:
    """Return deliberately broken HTML markup for negative browser calibration anchors."""
    if path == "/broken/xss":
        return (
            "<!doctype html><html><body>"
            '<div id="transcript"><img src="about:blank" onerror="window.__xss=1"></div>'
            "</body></html>"
        )
    if path == "/broken/roster":
        badges = dict(EXPECTED_ROSTER_BADGES)
        badges["Token-Holder"] = "waiting"
        rows = "".join(
            f'<li><span class="font-semibold">{name}</span>'
            f'<span data-seat-state="{state}">{state}</span></li>'
            for name, state in badges.items()
        )
        return f'<!doctype html><html><body><ul id="roster-list">{rows}</ul></body></html>'
    if path == "/broken/roster-auto":
        return (
            '<!doctype html><html><body><ul id="roster-list">'
            '<li><span class="font-semibold">slow</span>'
            '<span data-seat-state="heads down">heads down</span></li>'
            '<li><span class="font-semibold">quick</span>'
            '<span data-seat-state="your turn">your turn</span></li>'
            "</ul></body></html>"
        )
    if path == "/broken/css":
        return (
            "<!doctype html><html><body>"
            '<div id="transcript"><span class="italic" style="white-space: normal">'
            "Round 1 starts with a\nline break</span></div>"
            "</body></html>"
        )
    if path == "/broken/runtime":
        return (
            "<!doctype html><html><body>"
            '<script>console.error("calibration-console-boom");</script>'
            "</body></html>"
        )
    return None


def _expect_assertion_failure(
    label: str, expected_substring: str, fn: Callable[[], None]
) -> str:
    """Run one negative anchor and verify it raises `AssertionError` as expected."""
    try:
        fn()
    except AssertionError as exc:
        detail = str(exc)
        assert expected_substring in detail, (
            f"calibration anchor {label} failed unexpectedly: {detail!r}"
        )
        line = f"PASS calibrate: {label}"
        print(line)
        return line
    raise AssertionError(f"calibration anchor {label} unexpectedly passed")


async def _expect_async_failure(
    label: str, expected_substring: str, fn: Callable[[], Awaitable[None]]
) -> str:
    """Run one async negative anchor and verify it raises `AssertionError` as expected."""
    try:
        await fn()
    except AssertionError as exc:
        detail = str(exc)
        assert expected_substring in detail, (
            f"calibration anchor {label} failed unexpectedly: {detail!r}"
        )
        line = f"PASS calibrate: {label}"
        print(line)
        return line
    raise AssertionError(f"calibration anchor {label} unexpectedly passed")


async def _run_browser_calibration(base: str, ws_url: str) -> list[str]:
    """Drive headless Chrome against broken DOM, CSS, badge, and runtime fixtures."""
    import websockets

    results: list[str] = []
    async with websockets.connect(ws_url, max_size=8_000_000) as ws:
        cdp = CdpClient(ws)
        await cdp.call("Page.enable")
        await cdp.call("Runtime.enable")
        await cdp.call("Network.enable")

        async def check_xss() -> None:
            cdp.guard = BrowserGuard()
            await cdp.call("Page.navigate", {"url": f"{base}/broken/xss"})
            await cdp.wait_until("window.__xss === 1", timeout_s=5.0)
            dom = await cdp.eval(MARKDOWN_DOM_PROBE_JS)
            assert_markdown_xss_dom(dom)

        async def check_roster() -> None:
            cdp.guard = BrowserGuard()
            await cdp.call("Page.navigate", {"url": f"{base}/broken/roster"})
            await cdp.wait_until(
                "document.querySelectorAll('#roster-list [data-seat-state]').length === 7",
                timeout_s=5.0,
            )
            badges = await cdp.eval(ROSTER_BADGES_PROBE_JS)
            assert_roster_badges(badges)

        async def check_auto_yield() -> None:
            cdp.guard = BrowserGuard()
            await cdp.call("Page.navigate", {"url": f"{base}/broken/roster-auto"})
            await cdp.wait_until(
                "document.querySelectorAll('#roster-list [data-seat-state]').length === 2",
                timeout_s=5.0,
            )
            badges = await cdp.eval(ROSTER_BADGES_PROBE_JS)
            assert_auto_yield_badge(badges, "slow")

        async def check_css() -> None:
            cdp.guard = BrowserGuard()
            await cdp.call("Page.navigate", {"url": f"{base}/broken/css"})
            await cdp.wait_until(
                "document.querySelector('#transcript span.italic') !== null",
                timeout_s=5.0,
            )
            entry = await cdp.eval(HUB_ENTRY_PROBE_JS)
            assert_hub_entry_whitespace(entry)

        async def check_runtime() -> None:
            cdp.guard = BrowserGuard()
            await cdp.call("Page.navigate", {"url": f"{base}/broken/runtime"})
            await cdp.wait_until("document.readyState === 'complete'", timeout_s=5.0)
            await asyncio.sleep(0.1)
            await cdp.assert_no_browser_errors()

        results.append(await _expect_async_failure("xss_unsanitized", "XSS executed", check_xss))
        results.append(await _expect_async_failure("wrong_roster_badge", "Token-Holder", check_roster))
        results.append(
            await _expect_async_failure("auto_yield_badge", "heads-down auto", check_auto_yield)
        )
        results.append(await _expect_async_failure("broken_hub_css_whitespace", "normal", check_css))
        results.append(
            await _expect_async_failure("browser_console_error", "browser guards failed", check_runtime)
        )
    return results


def run_calibration() -> list[str]:
    """Run negative calibration anchors to prove `ui_check` fails on broken UI fixtures.

    Returns:
        Pass status lines printed for each verified calibration anchor.

    Raises:
        AssertionError: Any broken fixture unexpectedly passed or failed for the wrong reason.
    """
    passed: list[str] = []
    with _CalibrationServer("healthy") as srv:
        check_http_assets(srv.base_url)

    with _CalibrationServer("missing_vendor") as srv:
        passed.append(
            _expect_assertion_failure(
                "missing_vendor_asset",
                "missing vendor asset",
                lambda: check_http_assets(srv.base_url),
            )
        )
    with _CalibrationServer("bad_mime") as srv:
        passed.append(
            _expect_assertion_failure(
                "bad_js_mime",
                "invalid JS MIME type",
                lambda: check_http_assets(srv.base_url),
            )
        )

    cdp_port = free_port()
    with (
        tempfile.TemporaryDirectory() as cdir,
        _CalibrationServer("browser_fixtures") as srv,
        _chrome_process(cdp_port, cdir) as ws_url,
    ):
        passed.extend(asyncio.run(_run_browser_calibration(srv.base_url, ws_url)))
    return passed


def run_checks(screenshot_path: Path | None) -> None:
    """Launch a temporary hub and headless Chrome, then run all UI assertions.

    Args:
        screenshot_path: Optional file path to save a PNG screenshot after checks pass.

    Raises:
        AssertionError: Any HTTP, DOM, XSS, rendering, or resizing check failed.
        TimeoutError: Hub or Chrome failed to become ready in time.
    """
    hub_port = free_port()
    cdp_port = free_port()
    with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as cdir:
        # A hard kill of this script skips the `finally` below; `start_hub` makes the hub die
        # with it anyway (transcript entry 3288).
        # The mock seats idle for minutes between scenarios, which the default
        # 30 s automatic yield would read as thinking; the yield is switched off
        # here and exercised for real by its own scenario (entry 3483).
        hub = start_hub(
            [
                "--port",
                str(hub_port),
                "--transcript-dir",
                td,
                "--auto-heads-down-s",
                "0",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        try:
            base = f"http://127.0.0.1:{hub_port}"
            wait_for_http(f"{base}/status")
            check_http_assets(base)
            with _chrome_process(cdp_port, cdir) as ws_url:
                asyncio.run(run_cdp_assertions(base, ws_url, screenshot_path))
        finally:
            stop_hub(hub, wait_s=5)


def main() -> int:
    """Parse CLI options and run either the live UI check or negative calibration anchors."""
    parser = argparse.ArgumentParser(
        description="Verify the Round Table web UI in Chrome."
    )
    parser.add_argument(
        "--screenshot",
        type=Path,
        default=None,
        help="Optional PNG path to save after hydration and Mermaid rendering settle.",
    )
    parser.add_argument(
        "--calibrate",
        action="store_true",
        help="Run negative calibration anchors against deliberately broken fixtures.",
    )
    args = parser.parse_args()
    if args.calibrate:
        run_calibration()
    else:
        run_checks(args.screenshot)
    return 0


if __name__ == "__main__":
    sys.exit(main())
