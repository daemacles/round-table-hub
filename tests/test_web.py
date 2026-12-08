"""End-to-end tests for the browser client mounted at /ui on a real hub process.

Each test talks plain HTTP to a fresh hub from the shared `hub` fixture. The invariants: the
page and its files are served beside MCP on the same port, the metadata matches the hub's own
command and limit tables, the bare path redirects so relative URLs resolve, and a browser and a
terminal client following one session see the same transcript.
"""

import anyio
import httpx
from conftest import Agent, HubProcess, start_hub, stop_hub
from test_engine import seated

from roundtable.human_commands import COMMANDS
from roundtable.limits import LIMIT_INFO


def test_page_and_files_are_served(hub: HubProcess) -> None:
    page = httpx.get(f"{hub.base}/ui/")
    assert page.status_code == 200
    assert "text/html" in page.headers["content-type"]
    assert page.headers.get("cache-control") == "no-cache"
    for name in ("app.js", "time.js", "dom.js", "render.js", "outbox.js", "transcript.js", "alerts.js", "tasks.js", "asks.js", "requests.js", "sidebar.js", "roster.js", "limits.js", "composer.js", "app.css"):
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


def test_roster_passed_flag_tracks_passes_and_survives_round_end_pause() -> None:
    """`/status` roster seats report `passed` mid-round, clear on human input, and stay set when paused on passes."""
    engine, _stored, _clock, keys = seated(3)
    engine.start("goal")
    by_name = dict(zip(("a", "b", "c"), keys, strict=True))

    def passed_map() -> dict[str, bool]:
        return {s["name"]: s["passed"] for s in engine.status().roster}

    assert passed_map() == {"a": False, "b": False, "c": False}

    # Seat a passes mid-round; b posts speech (does not pass); c holds the token.
    engine.post(by_name["a"], "", kind="pass")
    engine.post(by_name["b"], "working on it")
    assert passed_map() == {"a": True, "b": False, "c": False}

    # Human message cancels prior passes in the current round.
    engine.human_say("please check")
    assert passed_map() == {"a": False, "b": False, "c": False}
    engine.post(by_name["c"], "closing round 1")

    # All three pass -> round increments and engine pauses; passed stays True from the closed round.
    for _ in range(3):
        holder = engine.status().holder
        assert holder is not None
        engine.post(by_name[holder], "", kind="pass")
    assert engine.status().state == "paused"
    assert passed_map() == {"a": True, "b": True, "c": True}

    # Restoring a round-end pass pause preserves passed=True; a normal round advance does not.
    from test_engine import FakeClock

    from roundtable.engine import Engine
    from roundtable.limits import Limits

    restored_paused = Engine.restore(list(_stored), Limits(), sink=lambda _e: None, clock=FakeClock())
    assert {s["name"]: s["passed"] for s in restored_paused.status().roster} == {
        "a": True,
        "b": True,
        "c": True,
    }

    # Human line resumes and clears the closed-round passes.
    engine.human_say("resuming")
    assert passed_map() == {"a": False, "b": False, "c": False}

    # Normal round advance where a seat spoke after another passed restores with passed=False.
    engine.post(by_name[engine.status().holder or "a"], "", kind="pass")
    for _ in range(2):
        holder = engine.status().holder
        assert holder is not None
        engine.post(by_name[holder], "closing round normally")
    assert engine.status().state == "running"
    restored_normal = Engine.restore(list(_stored), Limits(), sink=lambda _e: None, clock=FakeClock())
    assert {s["name"]: s["passed"] for s in restored_normal.status().roster} == {
        "a": False,
        "b": False,
        "c": False,
    }

    # Waiting for a seat working heads down on a task keeps passing seats marked passed.
    holder = engine.status().holder
    assert holder == "a"
    engine.post(
        by_name["a"],
        "taking T1 heads down",
        tasks=[{"title": "work", "owns": ["w/"], "claim": True, "heads_down": True}],
    )
    for _ in range(2):
        h = engine.status().holder
        assert h is not None
        engine.post(by_name[h], "", kind="pass")
    assert engine.status().state == "paused"
    assert passed_map() == {"a": False, "b": True, "c": True}


def test_status_json_exposes_roster_passed_over_http(tmp_path) -> None:
    """Live `/status` endpoint carries `passed` for a seat that passed on a real hub."""
    hub = start_hub(tmp_path)
    try:

        async def run() -> None:
            async with Agent(hub.url, "a") as a, Agent(hub.url, "b") as b, httpx.AsyncClient() as client:
                await a.join()
                await b.join()
                await client.post(f"{hub.base}/human/line", json={"line": "/start"})
                await a.wait_until("your_turn")
                ok, reply = await a.post("", kind="pass")
                assert ok, reply
                status = (await client.get(f"{hub.base}/status")).json()
                by_name = {s["name"]: s for s in status["roster"]}
                assert by_name["a"]["passed"] is True
                assert by_name["b"]["passed"] is False

        anyio.run(run)
    finally:
        stop_hub(hub)


def test_human_requests_and_request_command_over_http(hub: HubProcess) -> None:
    """`GET /human/requests` and `/request` expand starter templates over HTTP."""
    listing = httpx.get(f"{hub.base}/human/requests")
    assert listing.status_code == 200
    payload = listing.json()
    assert payload["errors"] == []
    names = [item["name"] for item in payload["requests"]]
    assert {"blind-designs", "daily-retro", "n-version"} <= set(names)

    listed_cmd = httpx.post(f"{hub.base}/human/line", json={"line": "/requests"}).json()
    assert listed_cmd["ok"]
    assert "daily-retro" in listed_cmd["text"]

    sent = httpx.post(
        f"{hub.base}/human/line",
        json={"line": '/request daily-retro span="this week"'},
    ).json()
    assert sent["ok"], sent
    events = httpx.get(f"{hub.base}/human/events", params={"since_seq": 0}).json()
    assert any("covering `this week`" in e.get("text", "") for e in events["entries"])
