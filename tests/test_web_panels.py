"""Tests for pure sidebar, roster badge, and limits helpers in `sidebar.js`, `roster.js`, and `limits.js`.

Exercises `parseCollapsedSidebarSections`, `seatBadge` precedence across all eight badge states,
and `resolveLimitMetadata` under Node ESM without requiring a browser DOM.
"""

import json
import subprocess
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_SIDEBAR_JS = _ROOT / "src" / "roundtable" / "web" / "static" / "sidebar.js"
_ROSTER_JS = _ROOT / "src" / "roundtable" / "web" / "static" / "roster.js"
_LIMITS_JS = _ROOT / "src" / "roundtable" / "web" / "static" / "limits.js"
_TRANSCRIPT_JS = _ROOT / "src" / "roundtable" / "web" / "static" / "transcript.js"


def _call_panel_helpers(expr: str) -> object:
    """Evaluates an expression against `sidebar.js`, `roster.js`, `limits.js`, and `transcript.js` under Node ESM."""
    script = (
        'import { pathToFileURL } from "node:url";'
        f"const sidebar = await import(pathToFileURL({json.dumps(str(_SIDEBAR_JS))}).href);"
        f"const roster = await import(pathToFileURL({json.dumps(str(_ROSTER_JS))}).href);"
        f"const limits = await import(pathToFileURL({json.dumps(str(_LIMITS_JS))}).href);"
        f"const transcript = await import(pathToFileURL({json.dumps(str(_TRANSCRIPT_JS))}).href);"
        f"process.stdout.write(JSON.stringify({expr}));"
    )
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(out.stdout)


def test_parse_collapsed_sidebar_sections_filters_unknown_names() -> None:
    valid = _call_panel_helpers(
        'sidebar.parseCollapsedSidebarSections(\'["tasks", "unknown", "limits", 42]\')'
    )
    empty = _call_panel_helpers("sidebar.parseCollapsedSidebarSections(null)")
    corrupt = _call_panel_helpers(
        "(() => {"
        "const origWarn = console.warn; console.warn = () => {};"
        "try { return sidebar.parseCollapsedSidebarSections('{bad'); }"
        "finally { console.warn = origWarn; }"
        "})()"
    )
    assert valid == ["tasks", "limits"]
    assert empty == []
    assert corrupt == []


def test_sidebar_sections_puts_roster_first() -> None:
    sections = _call_panel_helpers("sidebar.SIDEBAR_SECTIONS")
    assert sections == ["roster", "tasks", "asks", "requests", "controls", "alerts", "limits"]


def test_seat_badge_covers_all_seven_states_in_precedence_order() -> None:
    now_iso = "2026-12-05T12:00:00Z"
    future_iso = "2026-12-05T12:10:00Z"
    stale_seen = "2026-12-05T11:50:00Z"
    fresh_seen = "2026-12-05T11:59:00Z"
    labels = _call_panel_helpers(
        f"((now) => {{"
        f"const status = {{ holder: 'Claude' }};"
        f"const q = 300000;"
        f"return ["
        f"roster.seatBadge({{ name: 'Vacant', claimed: false }}, status, now, q).label,"
        f"roster.seatBadge({{ name: 'Claude', claimed: true, leaving: true }}, status, now, q).label,"
        f"roster.seatBadge({{ name: 'Gemini', claimed: true, leaving: true, heads_down_until: {json.dumps(future_iso)} }}, status, now, q).label,"
        f"roster.seatBadge({{ name: 'Gemini', claimed: true, heads_down_until: {json.dumps(future_iso)}, timed_out: true }}, status, now, q).label,"
        f"roster.seatBadge({{ name: 'Gemini', claimed: true, timed_out: true, last_seen: {json.dumps(stale_seen)} }}, status, now, q).label,"
        f"roster.seatBadge({{ name: 'Gemini', claimed: true, last_seen: {json.dumps(stale_seen)} }}, status, now, q).label,"
        f"roster.seatBadge({{ name: 'Gemini', claimed: true, last_seen: {json.dumps(fresh_seen)} }}, status, now, q).label"
        f"];"
        f"}})(Date.parse({json.dumps(now_iso)}))"
    )
    assert labels == [
        "vacant",
        "your turn",
        "leaving",
        "heads down",
        "skipped",
        "quiet",
        "waiting",
    ]


def test_seat_badge_shows_waiting_passed_below_higher_precedence_states() -> None:
    now_iso = "2026-12-05T12:00:00Z"
    future_iso = "2026-12-05T12:10:00Z"
    stale_seen = "2026-12-05T11:50:00Z"
    fresh_seen = "2026-12-05T11:59:00Z"
    labels = _call_panel_helpers(
        f"((now) => {{"
        f"const status = {{ holder: 'Claude' }};"
        f"const q = 300000;"
        f"return ["
        f"roster.seatBadge({{ name: 'Vacant', claimed: false, passed: true }}, status, now, q).label,"
        f"roster.seatBadge({{ name: 'Claude', claimed: true, passed: true }}, status, now, q).label,"
        f"roster.seatBadge({{ name: 'Gemini', claimed: true, leaving: true, passed: true }}, status, now, q).label,"
        f"roster.seatBadge({{ name: 'Gemini', claimed: true, heads_down_until: {json.dumps(future_iso)}, passed: true }}, status, now, q).label,"
        f"roster.seatBadge({{ name: 'Gemini', claimed: true, timed_out: true, passed: true }}, status, now, q).label,"
        f"roster.seatBadge({{ name: 'Gemini', claimed: true, last_seen: {json.dumps(stale_seen)}, passed: true }}, status, now, q).label,"
        f"roster.seatBadge({{ name: 'Gemini', claimed: true, last_seen: {json.dumps(fresh_seen)}, passed: true }}, status, now, q).label,"
        f"roster.seatBadge({{ name: 'Gemini', claimed: true, last_seen: {json.dumps(fresh_seen)}, passed: false }}, status, now, q).label"
        f"];"
        f"}})(Date.parse({json.dumps(now_iso)}))"
    )
    assert labels == [
        "vacant",
        "your turn",
        "leaving",
        "heads down",
        "skipped",
        "quiet",
        "waiting - passed",
        "waiting",
    ]


def test_resolve_limit_metadata_handles_meta_and_fallbacks() -> None:
    res = _call_panel_helpers(
        "["
        "limits.resolveLimitMetadata({ max_rounds: { value: 10, default: 20, help: 'cap', runtime: true, type: 'int', minimum: 0 } }, 'max_rounds', 15),"
        "limits.resolveLimitMetadata(null, 'max_seats', 4),"
        "limits.resolveLimitMetadata(null, 'verbose', true)"
        "]"
    )
    assert res == [
        {
            "value": 10,
            "default": 20,
            "help": "cap",
            "runtime": True,
            "type": "int",
            "minimum": 0,
        },
        {
            "value": 4,
            "default": 4,
            "help": "",
            "runtime": False,
            "type": "int",
            "minimum": 0,
        },
        {
            "value": True,
            "default": True,
            "help": "",
            "runtime": True,
            "type": "bool",
            "minimum": 0,
        },
    ]


def test_seat_badge_surfaces_heads_down_reason_and_transcript_flags_lapses() -> None:
    now_iso = "2026-12-10T02:00:00Z"
    future_iso = "2026-12-10T02:10:00Z"
    res = _call_panel_helpers(
        f"((now) => ({{"
        f"reasonTitle: roster.seatBadge({{ name: 'Claude', claimed: true, heads_down_until: {json.dumps(future_iso)}, heads_down_reason: 'answer #7769' }}, {{}}, now, 300000).title,"
        f"defaultTitle: roster.seatBadge({{ name: 'Claude', claimed: true, heads_down_until: {json.dumps(future_iso)} }}, {{}}, now, 300000).title,"
        f"reasonLapse: transcript.isLeaseLapseEntry({{ event: {{ type: 'lease_expired', name: 'Claude', task: null, reason: 'answer #7769' }} }}),"
        f"taskLapse: transcript.isLeaseLapseEntry({{ event: {{ type: 'lease_expired', name: 'Gemini', task: 'T382', reason: null }} }}),"
        f"autoLapse: transcript.isLeaseLapseEntry({{ event: {{ type: 'lease_expired', name: 'Gemini', task: null, reason: null }} }}),"
        f"otherSys: transcript.isLeaseLapseEntry({{ event: {{ type: 'catchup' }} }})"
        f"}}))(Date.parse({json.dumps(now_iso)}))"
    )
    assert 'Heads down on "answer #7769"' in res["reasonTitle"]
    assert res["defaultTitle"].startswith("Working elsewhere")
    assert res["reasonLapse"] is True
    assert res["taskLapse"] is True
    assert res["autoLapse"] is False
    assert res["otherSys"] is False


def test_roster_panel_renders_reason_chip_when_no_task_lease_matches() -> None:
    future_iso = "2099-12-10T02:10:00Z"
    script = (
        'import { pathToFileURL } from "node:url";'
        f"const roster = await import(pathToFileURL({json.dumps(str(_ROSTER_JS))}).href);"
        f"""
        function makeNode(tag) {{
          return {{
            tag,
            className: "",
            textContent: "",
            title: "",
            dataset: {{}},
            children: [],
            appendChild(child) {{ this.children.push(child); return child; }},
            replaceChildren(...nodes) {{ this.children = [...nodes]; }},
          }};
        }}
        globalThis.document = {{ createElement: makeNode }};
        const els = {{
          rosterCount: makeNode("span"),
          rosterList: makeNode("ul"),
        }};
        const panel = roster.createRosterPanel({{
          els,
          findActiveLease(name) {{
            if (name === "Codex") {{
              return {{ id: "T382", heads_down_until: {json.dumps(future_iso)} }};
            }}
            return undefined;
          }},
        }});
        panel.render({{
          holder: null,
          limits: {{ wait_hold_s: 150 }},
          roster: [
            {{
              name: "Claude",
              claimed: true,
              in_rotation: false,
              heads_down_until: {json.dumps(future_iso)},
              heads_down_reason: "answer #7769",
              heads_down_auto: false,
            }},
            {{
              name: "Gemini",
              claimed: true,
              in_rotation: false,
              heads_down_until: {json.dumps(future_iso)},
              heads_down_reason: "auto yield",
              heads_down_auto: true,
            }},
            {{
              name: "Codex",
              claimed: true,
              in_rotation: false,
              heads_down_until: {json.dumps(future_iso)},
              heads_down_reason: "T382",
              heads_down_auto: false,
            }},
          ],
        }});
        function collectSpans(node) {{
          const out = [];
          if (node.tag === "span") {{
            out.push({{ text: node.textContent, reason: node.dataset.headsDownReason || null }});
          }}
          for (const child of node.children) {{
            out.push(...collectSpans(child));
          }}
          return out;
        }}
        const bySeat = els.rosterList.children.map((li) => ({{
          spans: collectSpans(li),
        }}));
        process.stdout.write(JSON.stringify({{ count: els.rosterCount.textContent, bySeat }}));
        """
    )
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=True,
    )
    res = json.loads(out.stdout)
    assert res["count"] == "3"
    claude_spans, gemini_spans, codex_spans = [s["spans"] for s in res["bySeat"]]
    reason_chips = [s for s in claude_spans if s["reason"] is not None]
    assert len(reason_chips) == 1
    assert reason_chips[0]["reason"] == "answer #7769"
    assert reason_chips[0]["text"].startswith("heads-down: answer #7769 · ")
    assert [s for s in gemini_spans if s["reason"] is not None] == []
    assert [s for s in codex_spans if s["reason"] is not None] == []
    assert any(s["text"].startswith("heads-down T382 · ") for s in codex_spans)
