"""Tests for pure alert preference and notification formatting helpers in `alerts.js`.

Exercises `parseAlertPrefs`, `notificationNoteText`, and `formatNewAskAlert` under Node ESM
without requiring browser Web Audio or Notification APIs.
"""

import json
import subprocess
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_ALERTS_JS = _ROOT / "src" / "roundtable" / "web" / "static" / "alerts.js"
_APP_JS = _ROOT / "src" / "roundtable" / "web" / "static" / "app.js"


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


def test_parse_phone_notify_normalizes_missing_and_invalid_inputs() -> None:
    cases = _call_alerts_helper(
        "["
        "mod.parsePhoneNotify(null),"
        "mod.parsePhoneNotify('bad'),"
        "mod.parsePhoneNotify({ enabled: 1, device: 'abc' }),"
        "mod.parsePhoneNotify({ enabled: true, device: '  dev_123  ' }),"
        "mod.parsePhoneNotify({ enabled: false, device: 42 })"
        "]"
    )
    assert cases == [
        {"enabled": False, "device": ""},
        {"enabled": False, "device": ""},
        {"enabled": False, "device": "abc"},
        {"enabled": True, "device": "dev_123"},
        {"enabled": False, "device": ""},
    ]


def test_phone_notify_note_text_covers_all_states() -> None:
    notes = _call_alerts_helper(
        "["
        "mod.phoneNotifyNoteText({ enabled: false, device: '' }, { error: 'bad id' }),"
        "mod.phoneNotifyNoteText({ enabled: false, device: '' }, { unavailable: true }),"
        "mod.phoneNotifyNoteText({ enabled: false, device: '' }, { testing: true }),"
        "mod.phoneNotifyNoteText({ enabled: false, device: '' }, { saving: true }),"
        "mod.phoneNotifyNoteText({ enabled: false, device: '' }, { loading: true }),"
        "mod.phoneNotifyNoteText({ enabled: false, device: 'abc' }, { info: 'Test ping delivered.' }),"
        "mod.phoneNotifyNoteText({ enabled: true, device: '' }),"
        "mod.phoneNotifyNoteText({ enabled: true, device: 'abc' }),"
        "mod.phoneNotifyNoteText({ enabled: false, device: 'abc' }),"
        "mod.phoneNotifyNoteText({ enabled: false, device: '' })"
        "]"
    )
    assert notes[0] == "bad id"
    assert "turned off" in notes[1].lower()
    assert "sending test ping" in notes[2].lower()
    assert "saving" in notes[3].lower()
    assert "loading" in notes[4].lower()
    assert notes[5] == "Test ping delivered."
    assert "enter a kde connect device id" in notes[6].lower()
    assert "no heads-down work" in notes[7].lower()
    assert "outside git" in notes[8].lower()
    assert "never committed" in notes[9].lower()


def test_phone_notify_controller_loads_saves_and_reverts_on_400() -> None:
    script = (
        'import { pathToFileURL } from "node:url";'
        f"const mod = await import(pathToFileURL({json.dumps(str(_ALERTS_JS))}).href);"
        """
        const makeInput = () => ({
          checked: false,
          disabled: false,
          value: '',
          listeners: {},
          addEventListener(ev, fn) { this.listeners[ev] = fn; },
        });
        const makeEl = () => ({
          disabled: false,
          textContent: '',
          listeners: {},
          classList: {
            classes: new Set(),
            toggle(cls, on) { if (on) this.classes.add(cls); else this.classes.delete(cls); },
          },
          addEventListener(ev, fn) { this.listeners[ev] = fn; },
        });
        const els = {
          alertsChime: makeInput(),
          alertsNotify: makeInput(),
          alertsNotifyNote: makeEl(),
          alertsPhoneEnabled: makeInput(),
          alertsPhoneForm: makeEl(),
          alertsPhoneDevice: makeInput(),
          alertsPhoneSave: makeEl(),
          alertsPhoneTest: makeEl(),
          alertsPhoneNote: makeEl(),
        };
        const requests = [];
        let nextResp = { status: 200, ok: true, json: async () => ({ enabled: true, device: 'phone_1' }) };
        globalThis.window = {
          addEventListener() {},
          removeEventListener() {},
        };
        globalThis.document = { activeElement: null };
        const ctrl = mod.createAlertsController({
          els,
          fetchImpl: async (url, init) => {
            requests.push({ url, init: init || null });
            return nextResp;
          },
        });
        ctrl.bindEvents();
        await ctrl.loadPhoneNotify();
        const afterLoad = {
          checked: els.alertsPhoneEnabled.checked,
          device: els.alertsPhoneDevice.value,
          disabled: els.alertsPhoneEnabled.disabled,
        };
        els.alertsPhoneDevice.value = '  phone_2  ';
        els.alertsPhoneEnabled.checked = false;
        nextResp = { status: 200, ok: true, json: async () => ({ enabled: false, device: 'phone_2' }) };
        await els.alertsPhoneEnabled.listeners.change();
        const afterSave = {
          checked: els.alertsPhoneEnabled.checked,
          device: els.alertsPhoneDevice.value,
          reqBody: JSON.parse(requests[1].init.body),
          reqMethod: requests[1].init.method,
        };
        els.alertsPhoneDevice.value = '-bad';
        els.alertsPhoneEnabled.checked = true;
        nextResp = { status: 400, ok: false, json: async () => ({ ok: false, text: "A device ID cannot start with `-`." }) };
        let prevented = false;
        await els.alertsPhoneForm.listeners.submit({ preventDefault() { prevented = true; } });
        const afterErr = {
          prevented,
          revertedChecked: els.alertsPhoneEnabled.checked,
          keptTypedDevice: els.alertsPhoneDevice.value,
          note: els.alertsPhoneNote.textContent,
          errorStyled: els.alertsPhoneNote.classList.classes.has('text-rose-400'),
        };
        nextResp = { status: 200, ok: true, json: async () => ({ ok: true, code: 0, detail: '' }) };
        await els.alertsPhoneTest.listeners.click();
        const afterTestOk = {
          url: requests[requests.length - 1].url,
          method: requests[requests.length - 1].init.method,
          note: els.alertsPhoneNote.textContent,
          errorStyled: els.alertsPhoneNote.classList.classes.has('text-rose-400'),
        };
        nextResp = { status: 502, ok: false, json: async () => ({ ok: false, code: 1, detail: 'device unreachable' }) };
        await els.alertsPhoneTest.listeners.click();
        const afterTestFail = {
          note: els.alertsPhoneNote.textContent,
          errorStyled: els.alertsPhoneNote.classList.classes.has('text-rose-400'),
        };
        nextResp = { status: 404, ok: false, json: async () => ({ ok: false, text: 'missing' }) };
        await ctrl.loadPhoneNotify();
        const after404 = {
          disabled: els.alertsPhoneEnabled.disabled && els.alertsPhoneDevice.disabled && els.alertsPhoneSave.disabled && els.alertsPhoneTest.disabled,
          note: els.alertsPhoneNote.textContent,
        };
        process.stdout.write(JSON.stringify({ afterLoad, afterSave, afterErr, afterTestOk, afterTestFail, after404 }));
        """
    )
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(out.stdout)
    assert data["afterLoad"] == {"checked": True, "device": "phone_1", "disabled": False}
    assert data["afterSave"] == {
        "checked": False,
        "device": "phone_2",
        "reqBody": {"enabled": False, "device": "phone_2"},
        "reqMethod": "PUT",
    }
    assert data["afterErr"] == {
        "prevented": True,
        "revertedChecked": False,
        "keptTypedDevice": "-bad",
        "note": "A device ID cannot start with `-`.",
        "errorStyled": True,
    }
    assert data["afterTestOk"] == {
        "url": "/notify/test",
        "method": "POST",
        "note": "Test ping delivered.",
        "errorStyled": False,
    }
    assert data["afterTestFail"] == {
        "note": "device unreachable",
        "errorStyled": True,
    }
    assert data["after404"]["disabled"] is True
    assert "turned off" in data["after404"]["note"].lower()


def test_lease_lapse_alert_helpers_distinguish_work_and_auto_leases() -> None:
    cases = _call_alerts_helper(
        "["
        "mod.isLeaseLapseAlert({ event: { type: 'lease_expired', name: 'Claude', task: null, reason: 'answer #7769' } }),"
        "mod.isLeaseLapseAlert({ event: { type: 'lease_expired', name: 'Gemini', task: 'T380', reason: null } }),"
        "mod.isLeaseLapseAlert({ event: { type: 'lease_expired', name: 'Gemini', task: null, reason: null } }),"
        "mod.isLeaseLapseAlert({ event: { type: 'heads_down', name: 'Gemini', task: 'T380' } }),"
        "mod.isLeaseLapseAlert(null)"
        "]"
    )
    assert cases == [True, True, False, False, False]

    formatted = _call_alerts_helper(
        "["
        "mod.formatLeaseLapseAlert({ text: \"Claude's heads-down lease on \\\"answer #7769\\\" lapsed\", event: { type: 'lease_expired', name: 'Claude', task: null, reason: 'answer #7769' } }),"
        "mod.formatLeaseLapseAlert({ text: '', event: { type: 'lease_expired', name: 'Gemini', task: 'T380', reason: null } })"
        "]"
    )
    assert formatted == [
        {
            "title": "Claude heads-down lease lapsed",
            "body": 'Claude\'s heads-down lease on "answer #7769" lapsed',
        },
        {
            "title": "Gemini heads-down lease lapsed",
            "body": "Gemini's lease on T380 lapsed without a heartbeat.",
        },
    ]


def test_notify_lease_lapse_fires_desktop_notification_only_for_work_or_reason_lapses() -> None:
    script = (
        'import { pathToFileURL } from "node:url";'
        f"const mod = await import(pathToFileURL({json.dumps(str(_ALERTS_JS))}).href);"
        """
        const notices = [];
        globalThis.window = {
          localStorage: {
            getItem: () => JSON.stringify({ chime: false, notify: true }),
            setItem: () => {},
          },
          Notification: class {
            static permission = 'granted';
            constructor(title, opts) { notices.push({ title, body: opts.body }); }
          },
        };
        const ctrl = mod.createAlertsController({ els: {} });
        ctrl.loadPrefs();
        ctrl.notifyLeaseLapse({ event: { type: 'lease_expired', name: 'Gemini', task: null, reason: null }, text: 'auto lapsed' });
        ctrl.notifyLeaseLapse({ event: { type: 'lease_expired', name: 'Claude', task: null, reason: 'answer #7769' }, text: 'answer #7769 lapsed without a heartbeat' });
        ctrl.notifyLeaseLapse({ event: { type: 'lease_expired', name: 'Gemini', task: 'T382', reason: null }, text: '' });
        process.stdout.write(JSON.stringify(notices));
        """
    )
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=True,
    )
    notices = json.loads(out.stdout)
    assert notices == [
        {
            "title": "Claude heads-down lease lapsed",
            "body": "answer #7769 lapsed without a heartbeat",
        },
        {
            "title": "Gemini heads-down lease lapsed",
            "body": "Gemini's lease on T382 lapsed without a heartbeat.",
        },
    ]


def test_lapses_to_alert_and_notify_batch_gate_on_catchup_done() -> None:
    script = (
        'import { pathToFileURL } from "node:url";'
        f"const mod = await import(pathToFileURL({json.dumps(str(_ALERTS_JS))}).href);"
        """
        const batch = [
          { event: { type: 'lease_expired', name: 'Gemini', task: null, reason: null }, text: 'auto' },
          { event: { type: 'lease_expired', name: 'Claude', task: null, reason: 'answer #7769' }, text: 'reason lapse' },
          { event: { type: 'heads_down', name: 'Claude', task: 'T382' }, text: 'ignored' },
          { event: { type: 'lease_expired', name: 'Gemini', task: 'T382', reason: null }, text: '' },
        ];
        const notices = [];
        globalThis.window = {
          localStorage: {
            getItem: () => JSON.stringify({ chime: false, notify: true }),
            setItem: () => {},
          },
          Notification: class {
            static permission = 'granted';
            constructor(title, opts) { notices.push({ title, body: opts.body }); }
          },
        };
        const ctrl = mod.createAlertsController({ els: {} });
        ctrl.loadPrefs();
        ctrl.notifyBatchLapses(batch, false);
        const duringCatchupCount = notices.length;
        ctrl.notifyBatchLapses(batch, true);
        process.stdout.write(JSON.stringify({
          filteredDuringCatchup: mod.lapsesToAlert(batch, false).length,
          filteredLive: mod.lapsesToAlert(batch, true).map((e) => e.event.name),
          filteredNonArray: mod.lapsesToAlert(null, true).length,
          duringCatchupCount,
          notices,
        }));
        """
    )
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=True,
    )
    res = json.loads(out.stdout)
    assert res["filteredDuringCatchup"] == 0
    assert res["filteredLive"] == ["Claude", "Gemini"]
    assert res["filteredNonArray"] == 0
    assert res["duringCatchupCount"] == 0
    assert res["notices"] == [
        {
            "title": "Claude heads-down lease lapsed",
            "body": "reason lapse",
        },
        {
            "title": "Gemini heads-down lease lapsed",
            "body": "Gemini's lease on T382 lapsed without a heartbeat.",
        },
    ]


def test_app_follow_loop_wires_notify_batch_lapses_with_catchup_flag() -> None:
    app_src = _APP_JS.read_text(encoding="utf-8")
    catchup_pos = app_src.index("const wasCatchupDone = transcript.isCatchupDone();")
    loop_pos = app_src.index("for (const entry of batch)")
    notify_pos = app_src.index("alerts.notifyBatchLapses(batch, wasCatchupDone);")
    assert catchup_pos < loop_pos < notify_pos
