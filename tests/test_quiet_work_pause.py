"""Tests that a pause waiting only on heads-down work does not call the human back.

Jim asked for no desktop notification or chime when the table pauses because seats are
working heads down, since that work resumes the session by itself (transcript entry 7604).
The hub marks such a pause in its status, and the web client's pause alert reads the mark.
"""

import json
import subprocess
from pathlib import Path

from conftest import start_hub, stop_hub
from test_catchup import all_pass, say
from test_engine import seated

from roundtable import messages

_ALERTS_JS = (
    Path(__file__).resolve().parent.parent / "src" / "roundtable" / "web" / "static" / "alerts.js"
)


def test_a_pause_waiting_on_heads_down_work_is_marked_and_an_idle_one_is_not() -> None:
    engine, _stored, clock, keys = seated(3)
    engine.start("goal")
    by_name = dict(zip(("a", "b", "c"), keys, strict=True))
    say(engine, by_name, "opened task work", tasks=[{"title": "fix it", "owns": ["w/"]}])
    say(
        engine,
        by_name,
        "taking it heads down",
        task_updates=[{"id": "T1", "claim": True, "heads_down": True}],
    )
    all_pass(engine, by_name)
    status = engine.status()
    assert status.pause_reason == messages.reason_waiting_for_heads_down()
    assert status.pause_for_work

    # Once the lease lapses and every seat passes, the pause is idle and calls the human.
    clock.advance(engine.limits.lease_s)
    engine.tick()
    engine.status_for(by_name["b"])
    while engine.status().state != "paused":
        holder = engine.status().holder
        assert holder is not None
        engine.post(by_name[holder], "", kind="pass")
    status = engine.status()
    assert status.pause_reason == messages.reason_all_passed()
    assert not status.pause_for_work


def test_the_web_client_alerts_only_on_a_pause_the_human_must_act_on() -> None:
    cases = [
        ("running", "paused", {"pause_for_work": False}, True),
        ("running", "paused", {}, True),
        ("running", "paused", {"pause_for_work": True}, False),
        ("paused", "paused", {"pause_for_work": False}, False),
        (None, "paused", {"pause_for_work": False}, False),
        ("running", "running", {}, False),
    ]
    script = (
        'import { pathToFileURL } from "node:url";'
        f"const mod = await import(pathToFileURL({json.dumps(str(_ALERTS_JS))}).href);"
        f"const cases = {json.dumps([c[:3] for c in cases])};"
        "process.stdout.write(JSON.stringify(cases.map((c) => mod.shouldAlertPause(...c))));"
    )
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=True
    )
    assert json.loads(out.stdout) == [c[3] for c in cases]


def test_the_hub_status_carries_the_mark(tmp_path: Path) -> None:
    hub = start_hub(tmp_path)
    try:
        assert hub.status()["pause_for_work"] is False
    finally:
        stop_hub(hub)
