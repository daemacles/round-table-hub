"""Tests for the human Focus field, turn-prompt injection, and `/human/focus` drawer route.

Covers Jim's request in entry 7452:

- `Engine.set_focus` sets, clears, and enforces `MAX_FOCUS_CHARS` without waking a paused
  session or cancelling existing passes, and survives `Engine.restore` with replay equivalence;
- `/focus` in `human_commands.py` shows, updates, and clears Focus;
- `PUT /human/focus` and `GET /status` expose Focus for the web client, and `wait_for_turn`
  injects `Focus: ...` only into `status: your_turn` responses;
- `requests.js` syncs Focus from status when unfocused, preserves unsaved edits while focused,
  saves on blur only when changed, clears cleanly, and displays errors without wiping text.
"""

import json
import subprocess
from pathlib import Path

import anyio
import httpx
import pytest
from conftest import Agent, start_hub, stop_hub
from test_engine import events, seated
from test_replay_equivalence import durable, restored

from roundtable.engine import MAX_FOCUS_CHARS, Refusal, State
from roundtable.human_commands import COMMANDS, handle_line

_REQUESTS_JS = (
    Path(__file__).resolve().parent.parent
    / "src"
    / "roundtable"
    / "web"
    / "static"
    / "requests.js"
)


def _started(n: int = 2):
    engine, stored, clock, keys = seated(n, random_first=False, max_rounds=0, liveness_s=0)
    engine.start("opening")
    return engine, stored, clock, keys


def test_engine_focus_updates_restores_and_does_not_wake_pause() -> None:
    engine, stored, clock, (a, b) = _started()
    assert engine.focus == ""
    assert engine.status().focus == ""

    # Setting focus updates state, records a `focus` system event, and preserves restore parity.
    value, changed = engine.set_focus("  Keep PRs small  ")
    assert (value, changed) == ("Keep PRs small", True)
    assert engine.focus == "Keep PRs small"
    assert engine.status().focus == "Keep PRs small"
    assert len(events(stored, "focus")) == 1

    # Re-applying the same normalized value is a no-op with no duplicate system event.
    count_before = len(stored)
    assert engine.set_focus("Keep PRs small") == ("Keep PRs small", False)
    assert len(stored) == count_before

    # Replay equivalence holds across set and clear while paused without waking the table.
    engine.post(a, "", kind="pass")
    engine.post(b, "", kind="pass")
    assert engine.state is State.PAUSED
    again = restored(stored, clock)
    assert again.focus == "Keep PRs small"
    assert durable(again, ("a", "b")) == durable(engine, ("a", "b"))

    assert engine.set_focus("Stay concise on tests") == ("Stay concise on tests", True)
    assert engine.state is State.PAUSED
    assert engine.set_focus("   ") == ("", True)
    assert engine.state is State.PAUSED
    assert engine.focus == ""
    again_cleared = restored(stored, clock)
    assert again_cleared.focus == ""
    assert durable(again_cleared, ("a", "b")) == durable(engine, ("a", "b"))


def test_engine_focus_refuses_oversized_text_and_ended_session() -> None:
    engine, _stored, _clock, _keys = _started()
    assert engine.set_focus("x" * MAX_FOCUS_CHARS) == ("x" * MAX_FOCUS_CHARS, True)
    with pytest.raises(Refusal):
        engine.set_focus("x" * (MAX_FOCUS_CHARS + 1))

    engine.end()
    with pytest.raises(Refusal):
        engine.set_focus("too late")


def test_focus_slash_command_reads_sets_and_clears() -> None:
    engine, _stored, _clock, _keys = _started()
    assert "/focus" in {c.name for c in COMMANDS}

    empty_reply = handle_line(engine, "/focus")
    assert empty_reply.ok and "No focus set" in empty_reply.text

    set_reply = handle_line(engine, "/focus Focus on test isolation")
    assert set_reply.ok and "Focus on test isolation" in set_reply.text
    assert engine.focus == "Focus on test isolation"

    same_reply = handle_line(engine, "/focus Focus on test isolation")
    assert same_reply.ok and "unchanged" in same_reply.text

    show_reply = handle_line(engine, "/focus")
    assert show_reply.ok and "Focus on test isolation" in show_reply.text

    clear_reply = handle_line(engine, "/focus clear")
    assert clear_reply.ok and "cleared" in clear_reply.text.lower()
    assert engine.focus == ""


def test_live_hub_focus_route_and_turn_prompt_injection(tmp_path: Path) -> None:
    async def run() -> None:
        hub = start_hub(tmp_path, "--wait-hold-s", "1")
        try:
            async with (
                Agent(hub.url, "a") as a,
                Agent(hub.url, "b") as b,
                httpx.AsyncClient(base_url=hub.base) as client,
            ):
                await a.join()
                await b.join()

                meta = (await client.get("/ui/api/meta")).json()
                assert meta["max_task_title_chars"] == 500

                # Bad payloads and oversized text are rejected cleanly with 400.
                bad_type = await client.put("/human/focus", json={"focus": 123})
                assert bad_type.status_code == 400
                too_long = await client.put("/human/focus", json={"focus": "x" * 1001})
                assert too_long.status_code == 400

                res = await client.put("/human/focus", json={"focus": "Keep diffs tight"})
                assert res.status_code == 200
                assert res.json() == {"ok": True, "focus": "Keep diffs tight", "changed": True}
                status_payload = (await client.get("/status")).json()
                assert status_payload["focus"] == "Keep diffs tight"

                # Start session and check both seats: only the token holder receives `Focus:`.
                start = await client.post("/human/line", json={"line": "/start opening"})
                assert start.json()["ok"]
                holder = hub.status()["holder"]
                assert holder in ("a", "b")
                other = "b" if holder == "a" else "a"
                agents = {"a": a, "b": b}

                ok, holder_turn = await agents[holder].call(
                    "wait_for_turn", key=agents[holder].key, lookahead=True
                )
                assert ok and holder_turn.startswith("status: your_turn")
                assert "\n\nFocus: Keep diffs tight\n\n" in holder_turn

                ok, waiting_reply = await agents[other].call(
                    "wait_for_turn", key=agents[other].key, lookahead=True
                )
                assert ok and not waiting_reply.startswith("status: your_turn")
                assert "Focus: Keep diffs tight" not in waiting_reply

                # Clearing Focus removes the injection from subsequent turns.
                cleared = await client.put("/human/focus", json={"focus": "   "})
                assert cleared.status_code == 200
                assert cleared.json() == {"ok": True, "focus": "", "changed": True}
                ok, post_reply = await agents[holder].call(
                    "post", key=agents[holder].key, text="done"
                )
                assert ok, post_reply
                ok, other_turn = await agents[other].call(
                    "wait_for_turn", key=agents[other].key, lookahead=True
                )
                assert ok and other_turn.startswith("status: your_turn")
                assert "Focus:" not in other_turn
        finally:
            stop_hub(hub)

    anyio.run(run)


def _run_requests_js(body: str) -> dict[str, object]:
    script = (
        'import { pathToFileURL } from "node:url";\n'
        + f"const req = await import(pathToFileURL({json.dumps(str(_REQUESTS_JS))}).href);\n"
        + """
        function makeEl(tag) {
          const classes = new Set();
          const listeners = new Map();
          return {
            tagName: tag.toUpperCase(),
            value: "",
            textContent: "",
            disabled: false,
            dataset: {},
            children: [],
            classList: {
              add: (...xs) => xs.forEach((x) => classes.add(x)),
              remove: (...xs) => xs.forEach((x) => classes.delete(x)),
              contains: (x) => classes.has(x),
            },
            appendChild(child) { this.children.push(child); return child; },
            addEventListener(type, fn) {
              if (!listeners.has(type)) listeners.set(type, []);
              listeners.get(type).push(fn);
            },
            async dispatchEvent(ev) {
              const event = Object.assign({ target: this, preventDefault() {} }, ev);
              for (const fn of listeners.get(event.type) || []) await fn(event);
            },
            querySelectorAll() { return []; },
          };
        }
        globalThis.document = { activeElement: null, createElement: (t) => makeEl(t) };
        const flush = () => new Promise((r) => setTimeout(r, 0));
        """
        + body
    )
    done = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(done.stdout)


def test_requests_drawer_focus_syncs_saves_on_blur_and_handles_errors() -> None:
    out = _run_requests_js(
        """
        const putCalls = [];
        let failNext = false;
        globalThis.fetch = async (url, opts = {}) => {
          putCalls.push({ url, method: opts.method || "GET", body: opts.body ? JSON.parse(opts.body) : null });
          if (failNext) {
            return {
              ok: false,
              status: 400,
              json: async () => ({ ok: false, text: "Focus note may be at most 1000 characters." }),
            };
          }
          const parsed = JSON.parse(opts.body);
          return {
            ok: true,
            status: 200,
            json: async () => ({ ok: true, focus: parsed.focus, changed: true }),
          };
        };

        const els = {
          focusInput: makeEl("textarea"),
          focusStatus: makeEl("span"),
          requestsCount: makeEl("span"),
          requestsSelect: makeEl("select"),
          requestsHelp: makeEl("p"),
          requestsParams: makeEl("div"),
          requestsPreview: makeEl("textarea"),
          requestsNote: makeEl("p"),
          requestsResetBtn: makeEl("button"),
          requestsSendBtn: makeEl("button"),
        };
        let ended = false;
        const drawer = req.createRequestsDrawer({
          els,
          isEnded: () => ended,
          sendLine: async () => true,
        });
        drawer.bindEvents();

        // Status updates sync the box while unfocused, but preserve active user typing.
        drawer.syncFromStatus({ focus: "Initial goal" });
        const fromInitialSync = els.focusInput.value;

        globalThis.document.activeElement = els.focusInput;
        els.focusInput.value = "  Draft while focused  ";
        drawer.syncFromStatus({ focus: "Initial goal" });
        const keptWhileFocused = els.focusInput.value;

        // Blurring with unchanged trimmed text skips network PUT.
        els.focusInput.value = "  Initial goal  ";
        await els.focusInput.dispatchEvent({ type: "blur" });
        await flush();
        const callsAfterNoOp = putCalls.length;

        // Blurring with new text PUTs once, trims saved value, and displays Saved.
        els.focusInput.value = "  Keep prompts crisp  ";
        globalThis.document.activeElement = null;
        await els.focusInput.dispatchEvent({ type: "blur" });
        await flush();
        const afterSave = {
          value: els.focusInput.value,
          status: els.focusStatus.textContent,
          calls: [...putCalls],
        };

        // Typing clears the previous Saved indicator, and clearing saves empty text.
        await els.focusInput.dispatchEvent({ type: "input" });
        const clearedNoteOnInput = els.focusStatus.textContent;
        els.focusInput.value = "   ";
        await els.focusInput.dispatchEvent({ type: "blur" });
        await flush();
        const afterClear = {
          value: els.focusInput.value,
          status: els.focusStatus.textContent,
          lastBody: putCalls.at(-1).body,
        };

        // A server refusal surfaces its text and keeps the draft in place.
        failNext = true;
        els.focusInput.value = "Way too long";
        await els.focusInput.dispatchEvent({ type: "blur" });
        await flush();
        const afterError = {
          value: els.focusInput.value,
          status: els.focusStatus.textContent,
          errorClass: els.focusStatus.classList.contains("text-rose-400"),
        };

        ended = true;
        drawer.syncFromStatus({ focus: "" });
        const disabledWhenEnded = els.focusInput.disabled;

        process.stdout.write(JSON.stringify({
          fromInitialSync,
          keptWhileFocused,
          callsAfterNoOp,
          afterSave,
          clearedNoteOnInput,
          afterClear,
          afterError,
          disabledWhenEnded,
        }));
        """
    )
    assert out["fromInitialSync"] == "Initial goal"
    assert out["keptWhileFocused"] == "  Draft while focused  "
    assert out["callsAfterNoOp"] == 0
    assert out["afterSave"] == {
        "value": "Keep prompts crisp",
        "status": "Saved",
        "calls": [
            {
                "url": "/human/focus",
                "method": "PUT",
                "body": {"focus": "Keep prompts crisp"},
            }
        ],
    }
    assert out["clearedNoteOnInput"] == ""
    assert out["afterClear"] == {
        "value": "",
        "status": "Cleared",
        "lastBody": {"focus": ""},
    }
    assert out["afterError"] == {
        "value": "Way too long",
        "status": "Focus note may be at most 1000 characters.",
        "errorClass": True,
    }
    assert out["disabledWhenEnded"] is True
