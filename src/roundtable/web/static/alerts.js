/**
 * Pause and new-ask audio chimes, desktop notifications, and alert preferences.
 *
 * Manages Web Audio tone synthesis, browser Notification permissions, edge-triggered status alerts,
 * and preference persistence behind `createAlertsController`.
 */

import { storageGet, storageSet } from "./dom.js";
import { isLeaseLapseEntry } from "./transcript.js";

export const ALERT_PREF_KEY = "rt:alerts";

const CHIME_GAP_S = 0.13;
const CHIME_PAUSE = [
  { hz: 740, dur: 0.16 },
  { hz: 494, dur: 0.3 },
];
const CHIME_ASK = [
  { hz: 659, dur: 0.14 },
  { hz: 988, dur: 0.24 },
];
const CHIME_LAPSE = [
  { hz: 622, dur: 0.14 },
  { hz: 466, dur: 0.14 },
  { hz: 370, dur: 0.28 },
];

/**
 * Parses serialized alert preference JSON from storage with safe boolean defaults.
 *
 * @param {string | null} raw Stored JSON text read from local storage.
 * @returns {{ chime: boolean, notify: boolean }} Normalized chime and notification flags.
 */
export function parseAlertPrefs(raw) {
  const defaults = { chime: true, notify: false };
  if (!raw) return defaults;
  try {
    const saved = JSON.parse(raw);
    if (!saved || typeof saved !== "object") return defaults;
    return {
      chime: saved.chime !== false,
      notify: saved.notify === true,
    };
  } catch (_err) {
    return defaults;
  }
}

/**
 * Builds the explanatory caption beneath the desktop notification toggle.
 *
 * @param {string} permission Browser notification permission state or `unsupported`.
 * @param {boolean} notifyEnabled Whether the user currently has notifications enabled.
 * @returns {string} Human-readable status text describing notification availability.
 */
export function notificationNoteText(permission, notifyEnabled) {
  if (permission === "unsupported") {
    return "This browser has no desktop notifications.";
  }
  if (notifyEnabled) {
    return "The browser allows notifications from this page.";
  }
  if (permission === "denied") {
    return "Blocked in the browser's site settings for this page.";
  }
  return "Turns on once you answer the browser's permission prompt.";
}

/**
 * Formats the desktop notification title and body for newly opened human asks.
 *
 * @param {Array<{ id: string, text: string }>} fresh Newly opened ask records from status.
 * @returns {{ title: string, body: string }} Notification title and newline-joined summary.
 */
export function formatNewAskAlert(fresh) {
  const title = fresh.length === 1 ? `New ask ${fresh[0].id}` : `${fresh.length} new asks`;
  const body = fresh.map((a) => `${a.id}: ${a.text}`).join("\n");
  return { title, body };
}

/**
 * Checks whether a transcript entry represents a heads-down lease that lapsed without renewal.
 *
 * Ignores automatic timeout yields and landing runs where both the task identifier and the
 * stated reason are absent.
 *
 * @param {object | null | undefined} entry Transcript entry decoded from hub events.
 * @returns {boolean} True when the entry records a lapsed task, review, or question lease.
 */
export function isLeaseLapseAlert(entry) {
  return isLeaseLapseEntry(entry);
}

/**
 * Filters a transcript entry batch for lapsed leases that should fire live alerts.
 *
 * Returns nothing during initial transcript replay so old expirations never ring chimes.
 *
 * @param {Array<object> | null | undefined} batch Transcript entries received from a poll.
 * @param {boolean} catchupDone True once initial history replay has completed.
 * @returns {Array<object>} Subset of `batch` representing live work or reason lapses.
 */
export function lapsesToAlert(batch, catchupDone) {
  if (!catchupDone || !Array.isArray(batch)) {
    return [];
  }
  return batch.filter(isLeaseLapseAlert);
}

/**
 * Formats the desktop notification title and body for a lapsed heads-down lease.
 *
 * @param {object | null | undefined} entry Transcript entry for the expired lease event.
 * @returns {{ title: string, body: string }} Notification title and operator summary text.
 */
export function formatLeaseLapseAlert(entry) {
  const ev = (entry && entry.event) || {};
  const name = typeof ev.name === "string" && ev.name ? ev.name : "Agent";
  const subject = ev.reason ? `"${ev.reason}"` : ev.task || "work";
  const title = `${name} heads-down lease lapsed`;
  const body =
    entry && typeof entry.text === "string" && entry.text.trim()
      ? entry.text.trim()
      : `${name}'s lease on ${subject} lapsed without a heartbeat.`;
  return { title, body };
}

/**
 * Normalizes phone alert settings read from the hub JSON payload.
 *
 * @param {object | null | undefined} raw JSON object decoded from `/notify`.
 * @returns {{ enabled: boolean, device: string }} Validated toggle flag and trimmed device ID.
 */
export function parsePhoneNotify(raw) {
  if (!raw || typeof raw !== "object") {
    return { enabled: false, device: "" };
  }
  return {
    enabled: raw.enabled === true,
    device: typeof raw.device === "string" ? raw.device.trim() : "",
  };
}

/**
 * Formats the caption shown beneath the phone alert controls.
 *
 * @param {{ enabled: boolean, device: string }} settings Current phone notification settings.
 * @param {object} [status] Optional request state with `loading`, `saving`, `unavailable`, or
 *     `error` flags.
 * @returns {string} Concise operator-facing status line explaining storage and ping conditions.
 */
export function phoneNotifyNoteText(settings, status = {}) {
  if (status.error) {
    return String(status.error);
  }
  if (status.unavailable) {
    return "Phone alerts are turned off on this hub.";
  }
  if (status.testing) {
    return "Sending test ping to saved phone...";
  }
  if (status.saving) {
    return "Saving phone alert settings to hub...";
  }
  if (status.loading) {
    return "Loading phone alert settings from hub...";
  }
  if (status.info) {
    return String(status.info);
  }
  if (settings.enabled && !settings.device) {
    return "Enter a KDE Connect device ID and Save so pauses can ping your phone.";
  }
  if (settings.enabled) {
    return "Saved on the hub outside git. Pings only when all seats pass with no heads-down work.";
  }
  return settings.device
    ? "Phone ping off. Device ID stays stored on the hub outside git."
    : "Stored on the hub outside git so your device ID is never committed.";
}

/**
 * Decides whether a status change calls the human back with a pause chime and notification.
 *
 * Only the edge into a pause counts, and not a pause that waits only on heads-down work,
 * because that work resumes the session by itself (Jim, transcript entry 7604).
 *
 * @param {string|null} previous The state name the last status had, or `null` before the
 *     first status after a load.
 * @param {string} stateName The state name of the status just received.
 * @param {object} status The status just received; `pause_for_work` is read from it.
 * @returns {boolean} Whether to raise the pause alert.
 */
export function shouldAlertPause(previous, stateName, status) {
  if (previous === null || previous === "paused" || stateName !== "paused") return false;
  return !(status && status.pause_for_work);
}

/**
 * Creates the alerts controller managing audio chimes, desktop notifications, and phone pings.
 *
 * Tracks the previous session state and open ask set privately so initial catch-up statuses never
 * trigger spurious alerts.
 *
 * @param {object} deps Collaborators supplied by the main browser client coordinator.
 * @param {object} deps.els DOM references for alert controls and status captions.
 * @param {typeof fetch} [deps.fetchImpl] Optional HTTP client override for tests.
 * @returns {object} Methods to load preferences, apply UI state, sync status, manage phone
 *     notifications, and bind events.
 */
export function createAlertsController({ els, fetchImpl = null }) {
  let prefs = { chime: true, notify: false };
  let lastStateName = null;
  let seenAskIds = null;
  let alertAudioCtx = null;
  let phoneState = { enabled: false, device: "" };
  let phoneAvailable = true;
  let phoneBusy = false;
  let phoneStatus = {
    loading: false,
    saving: false,
    testing: false,
    unavailable: false,
    error: "",
    info: "",
  };

  // The chime and desktop notification for the two moments the table waits on someone who
  // is not looking at the page: the session entering `paused`, and an ask opening. Jim asked
  // for it in his grab bag, and a lease that lapsed during an idle pause cost the table
  // hours on 2026-12-03 because no screen said the session had stopped.
  function loadPrefs() {
    prefs = parseAlertPrefs(storageGet(ALERT_PREF_KEY));
  }

  function savePrefs() {
    storageSet(ALERT_PREF_KEY, JSON.stringify(prefs));
  }

  function notifyPermission() {
    if (typeof window.Notification === "undefined") return "unsupported";
    return window.Notification.permission || "default";
  }

  function applyPrefs() {
    if (!els.alertsChime || !els.alertsNotify) return;
    els.alertsChime.checked = prefs.chime;
    els.alertsNotify.checked = prefs.notify;
    if (!els.alertsNotifyNote) return;
    els.alertsNotifyNote.textContent = notificationNoteText(notifyPermission(), prefs.notify);
  }

  // One shared AudioContext, built on first use because a browser refuses to start one
  // before a user gesture; a context left suspended is resumed in case a gesture has
  // happened since it was made.
  function alertAudio() {
    const Ctor = window.AudioContext || window.webkitAudioContext;
    if (!Ctor) return null;
    if (!alertAudioCtx) {
      try {
        alertAudioCtx = new Ctor();
      } catch (_err) {
        return null;
      }
    }
    if (alertAudioCtx.state === "suspended" && alertAudioCtx.resume) {
      alertAudioCtx.resume().catch(() => {});
    }
    return alertAudioCtx;
  }

  function playChime(notes) {
    if (!prefs.chime) return;
    const ctx = alertAudio();
    if (!ctx) return;
    try {
      const start = ctx.currentTime + 0.02;
      notes.forEach((note, i) => {
        const t0 = start + i * CHIME_GAP_S;
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "sine";
        osc.frequency.value = note.hz;
        gain.gain.setValueAtTime(0.0001, t0);
        gain.gain.exponentialRampToValueAtTime(0.18, t0 + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.0001, t0 + note.dur);
        osc.connect(gain).connect(ctx.destination);
        osc.start(t0);
        osc.stop(t0 + note.dur + 0.02);
      });
    } catch (_err) {
      // A chime that cannot be built must not break the render that noticed the change.
    }
  }

  function notifyDesktop(title, body) {
    if (!prefs.notify || notifyPermission() !== "granted") return;
    try {
      new window.Notification(title, { body, tag: "round-table-hub" });
    } catch (_err) {
      // Some browsers only allow notifications from a service worker; the chime still fired.
    }
  }

  function raiseAlert(title, body, notes) {
    playChime(notes);
    notifyDesktop(title, body);
  }

  function httpFetch(url, init) {
    const fn = fetchImpl || window.fetch.bind(window);
    return fn(url, init);
  }

  function applyPhoneState({ preserveDeviceInput = false, preserveToggle = false } = {}) {
    if (!els.alertsPhoneEnabled) return;
    const disabled = !phoneAvailable || phoneBusy;
    if (!preserveToggle) {
      els.alertsPhoneEnabled.checked = phoneState.enabled;
    }
    els.alertsPhoneEnabled.disabled = disabled;
    if (els.alertsPhoneDevice) {
      els.alertsPhoneDevice.disabled = disabled;
      const focused =
        typeof document !== "undefined" && document.activeElement === els.alertsPhoneDevice;
      if (!preserveDeviceInput && !focused) {
        els.alertsPhoneDevice.value = phoneState.device;
      }
    }
    if (els.alertsPhoneSave) {
      els.alertsPhoneSave.disabled = disabled;
    }
    if (els.alertsPhoneTest) {
      els.alertsPhoneTest.disabled = disabled;
    }
    if (els.alertsPhoneNote) {
      els.alertsPhoneNote.textContent = phoneNotifyNoteText(phoneState, phoneStatus);
      if (els.alertsPhoneNote.classList) {
        els.alertsPhoneNote.classList.toggle("text-rose-400", Boolean(phoneStatus.error));
        els.alertsPhoneNote.classList.toggle("text-slate-500", !phoneStatus.error);
      }
    }
  }

  async function loadPhoneNotify() {
    if (!els.alertsPhoneEnabled) return;
    phoneStatus = { loading: true, saving: false, unavailable: false, error: "" };
    applyPhoneState({ preserveDeviceInput: true });
    try {
      const resp = await httpFetch("/notify");
      if (resp.status === 404) {
        phoneAvailable = false;
        phoneStatus = { loading: false, saving: false, unavailable: true, error: "" };
        applyPhoneState();
        return;
      }
      if (!resp.ok) {
        phoneAvailable = true;
        phoneStatus = {
          loading: false,
          saving: false,
          unavailable: false,
          error: `Could not load phone alert settings (HTTP ${resp.status}).`,
        };
        applyPhoneState({ preserveDeviceInput: true });
        return;
      }
      phoneState = parsePhoneNotify(await resp.json());
      phoneAvailable = true;
      phoneStatus = { loading: false, saving: false, unavailable: false, error: "" };
      applyPhoneState();
    } catch (_err) {
      phoneAvailable = true;
      phoneStatus = {
        loading: false,
        saving: false,
        unavailable: false,
        error: "Could not reach hub for phone alert settings.",
      };
      applyPhoneState({ preserveDeviceInput: true });
    }
  }

  async function savePhoneNotify(enabled, device) {
    if (!els.alertsPhoneEnabled) return;
    const payload = {
      enabled: Boolean(enabled),
      device: String(device || "").trim(),
    };
    phoneBusy = true;
    phoneStatus = { loading: false, saving: true, unavailable: false, error: "" };
    applyPhoneState({ preserveDeviceInput: true, preserveToggle: true });
    try {
      const resp = await httpFetch("/notify", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      let body = null;
      try {
        body = await resp.json();
      } catch (_err) {
        body = null;
      }
      if (!resp.ok) {
        const message =
          body && typeof body.text === "string"
            ? body.text
            : `Could not save phone alert settings (HTTP ${resp.status}).`;
        phoneAvailable = resp.status !== 404;
        phoneStatus = {
          loading: false,
          saving: false,
          unavailable: resp.status === 404,
          error: message,
        };
        // Keep the user's edited device text intact on failure so typos can be corrected
        // without retyping, while reverting the toggle back to the hub's saved flag.
        phoneBusy = false;
        applyPhoneState({ preserveDeviceInput: true });
        return;
      }
      phoneState = parsePhoneNotify(body);
      phoneAvailable = true;
      phoneBusy = false;
      phoneStatus = { loading: false, saving: false, unavailable: false, error: "" };
      applyPhoneState();
      if (els.alertsPhoneDevice) {
        els.alertsPhoneDevice.value = phoneState.device;
      }
    } catch (_err) {
      phoneBusy = false;
      phoneStatus = {
        loading: false,
        saving: false,
        unavailable: false,
        error: "Could not reach hub to save phone alert settings.",
      };
      applyPhoneState({ preserveDeviceInput: true });
    }
  }

  async function testPhoneNotify() {
    if (!els.alertsPhoneEnabled) return;
    phoneBusy = true;
    phoneStatus = {
      loading: false,
      saving: false,
      testing: true,
      unavailable: false,
      error: "",
      info: "",
    };
    applyPhoneState({ preserveDeviceInput: true, preserveToggle: true });
    try {
      const resp = await httpFetch("/notify/test", { method: "POST" });
      let body = null;
      try {
        body = await resp.json();
      } catch (_err) {
        body = null;
      }
      phoneBusy = false;
      if (resp.status === 404) {
        phoneAvailable = false;
        phoneStatus = {
          loading: false,
          saving: false,
          testing: false,
          unavailable: true,
          error: "",
          info: "",
        };
        applyPhoneState({ preserveDeviceInput: true, preserveToggle: true });
        return;
      }
      if (!resp.ok || !body || body.ok !== true) {
        const message =
          (body && typeof body.detail === "string" && body.detail) ||
          (body && typeof body.text === "string" && body.text) ||
          `Test ping failed (HTTP ${resp.status}).`;
        phoneAvailable = true;
        phoneStatus = {
          loading: false,
          saving: false,
          testing: false,
          unavailable: false,
          error: message,
          info: "",
        };
        applyPhoneState({ preserveDeviceInput: true, preserveToggle: true });
        return;
      }
      phoneAvailable = true;
      phoneStatus = {
        loading: false,
        saving: false,
        testing: false,
        unavailable: false,
        error: "",
        info: "Test ping delivered.",
      };
      applyPhoneState({ preserveDeviceInput: true, preserveToggle: true });
    } catch (_err) {
      phoneBusy = false;
      phoneStatus = {
        loading: false,
        saving: false,
        testing: false,
        unavailable: false,
        error: "Could not reach hub to send test ping.",
        info: "",
      };
      applyPhoneState({ preserveDeviceInput: true, preserveToggle: true });
    }
  }

  function resetBaselines() {
    lastStateName = null;
    seenAskIds = null;
  }

  // Raises an alert on the edge into `paused`, and for ask ids not seen open since the last
  // status. Both baselines start unset, so the first status after a load or a session change
  // records what is already true instead of chiming for it; an ask that is closed and then
  // reopened counts as new, because closing drops it from the baseline.
  function syncFromStatus(s, stateName) {
    const previous = lastStateName;
    lastStateName = stateName;
    if (shouldAlertPause(previous, stateName, s)) {
      raiseAlert("Round table paused", s.pause_reason || "The session is paused.", CHIME_PAUSE);
    }
    const openAsks = Array.isArray(s.asks) ? s.asks : [];
    const openIds = new Set(openAsks.map((a) => a.id));
    const seen = seenAskIds;
    if (seen) {
      const fresh = openAsks.filter((a) => !seen.has(a.id));
      if (fresh.length > 0) {
        const { title, body } = formatNewAskAlert(fresh);
        raiseAlert(title, body, CHIME_ASK);
      }
    }
    seenAskIds = openIds;
  }

  function notifyLeaseLapse(entry) {
    if (!isLeaseLapseAlert(entry)) return;
    const { title, body } = formatLeaseLapseAlert(entry);
    raiseAlert(title, body, CHIME_LAPSE);
  }

  function notifyBatchLapses(batch, catchupDone) {
    for (const entry of lapsesToAlert(batch, catchupDone)) {
      notifyLeaseLapse(entry);
    }
  }

  function bindEvents() {
    els.alertsChime.addEventListener("change", () => {
      prefs.chime = els.alertsChime.checked;
      savePrefs();
    });

    // The request has to be made inside the click for the browser to show its prompt, and
    // the checkbox only reads on once the answer is known, so it never promises a
    // notification the permission would block.
    els.alertsNotify.addEventListener("change", async () => {
      if (!els.alertsNotify.checked) {
        prefs.notify = false;
        savePrefs();
        applyPrefs();
        return;
      }
      let permission = notifyPermission();
      if (permission === "default") {
        try {
          permission = await window.Notification.requestPermission();
        } catch (_err) {
          permission = "denied";
        }
      }
      prefs.notify = permission === "granted";
      savePrefs();
      applyPrefs();
    });

    // A browser starts no audio before a gesture, so the first click or key primes the
    // context the chime uses; without it, an alert that arrives before any interaction on
    // this page load is dropped even with the preference on.
    const unlockAlertAudio = () => {
      if (prefs.chime) {
        alertAudio();
      }
      window.removeEventListener("pointerdown", unlockAlertAudio);
      window.removeEventListener("keydown", unlockAlertAudio);
    };
    window.addEventListener("pointerdown", unlockAlertAudio);
    window.addEventListener("keydown", unlockAlertAudio);

    if (els.alertsPhoneEnabled) {
      els.alertsPhoneEnabled.addEventListener("change", () => {
        const device = els.alertsPhoneDevice ? els.alertsPhoneDevice.value : phoneState.device;
        return savePhoneNotify(els.alertsPhoneEnabled.checked, device);
      });
    }
    if (els.alertsPhoneForm) {
      els.alertsPhoneForm.addEventListener("submit", (e) => {
        e.preventDefault();
        const enabled = els.alertsPhoneEnabled ? els.alertsPhoneEnabled.checked : phoneState.enabled;
        const device = els.alertsPhoneDevice ? els.alertsPhoneDevice.value : "";
        return savePhoneNotify(enabled, device);
      });
    }
    if (els.alertsPhoneTest) {
      els.alertsPhoneTest.addEventListener("click", () => {
        return testPhoneNotify();
      });
    }
  }

  return {
    loadPrefs,
    applyPrefs,
    loadPhoneNotify,
    savePhoneNotify,
    testPhoneNotify,
    resetBaselines,
    syncFromStatus,
    notifyLeaseLapse,
    notifyBatchLapses,
    bindEvents,
  };
}
