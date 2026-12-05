"""End-to-end tests for the browser client mounted at /ui on a real hub process.

Each test talks plain HTTP to a fresh hub from the shared `hub` fixture. The invariants: the
page and its files are served beside MCP on the same port, the metadata matches the hub's own
command and limit tables, the bare path redirects so relative URLs resolve, and a browser and a
terminal client following one session see the same transcript.
"""

import httpx
from conftest import HubProcess, start_hub, stop_hub

from roundtable.human_commands import COMMANDS
from roundtable.limits import LIMIT_INFO


def test_page_and_files_are_served(hub: HubProcess) -> None:
    page = httpx.get(f"{hub.base}/ui/")
    assert page.status_code == 200
    assert "text/html" in page.headers["content-type"]
    assert page.headers.get("cache-control") == "no-cache"
    for name in ("app.js", "time.js", "dom.js", "render.js", "outbox.js", "transcript.js", "alerts.js", "tasks.js", "asks.js", "sidebar.js", "roster.js", "limits.js", "composer.js", "app.css"):
        asset = httpx.get(f"{hub.base}/ui/static/{name}")
        assert asset.status_code == 200
        assert asset.headers.get("cache-control") == "no-cache"
        if name.endswith(".js"):
            assert "javascript" in asset.headers["content-type"].lower()


def test_bare_path_redirects_to_slash(hub: HubProcess) -> None:
    resp = httpx.get(f"{hub.base}/ui", follow_redirects=False)
    assert resp.status_code == 307
    assert resp.headers["location"].endswith("/ui/")


def test_meta_matches_command_and_limit_tables(hub: HubProcess) -> None:
    meta = httpx.get(f"{hub.base}/ui/api/meta").json()
    assert meta["human"] == "jim"
    assert [c["name"] for c in meta["commands"]] == [c.name for c in COMMANDS]
    assert set(meta["limits"]) == set(LIMIT_INFO)
    assert meta["limits"]["max_seats"]["runtime"] is False
    assert meta["limits"]["verbose"]["type"] == "bool"
    assert meta["limits"]["max_rounds"]["type"] == "int"


def test_meta_shows_a_limit_changed_by_another_client(hub: HubProcess) -> None:
    # The terminal client sets a limit; the browser's next metadata read must show it.
    reply = httpx.post(
        f"{hub.base}/human/line", json={"line": "/set max_rounds 7"}
    ).json()
    assert reply["ok"]
    meta = httpx.get(f"{hub.base}/ui/api/meta").json()
    assert meta["limits"]["max_rounds"]["value"] == 7


def test_two_clients_see_one_transcript(hub: HubProcess) -> None:
    # Two independent followers, each with its own since_seq, as a browser and a terminal are.
    httpx.post(f"{hub.base}/human/line", json={"line": "hello from the browser"})
    first = httpx.get(f"{hub.base}/human/events", params={"since_seq": 0}).json()
    second = httpx.get(f"{hub.base}/human/events", params={"since_seq": 0}).json()
    assert first["entries"] == second["entries"]
    assert any("hello from the browser" in e.get("text", "") for e in first["entries"])


def test_no_web_flag_turns_the_client_off(tmp_path) -> None:
    process = start_hub(tmp_path, "--no-web")
    try:
        assert httpx.get(f"{process.base}/ui/").status_code == 404
        assert httpx.get(f"{process.base}/status").status_code == 200
    finally:
        stop_hub(process)
