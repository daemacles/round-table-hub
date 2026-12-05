/**
 * Pause and new-ask audio chimes, desktop notifications, and alert preferences.
 *
 * Manages Web Audio tone synthesis, browser Notification permissions, edge-triggered status alerts,
 * and preference persistence behind `createAlertsController`.
 */

"use strict";

import { storageGet, storageSet } from "./dom.js";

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
 * Creates the alerts controller managing audio chimes, desktop notifications, and baselines.
 *
 * Tracks the previous session state and open ask set privately so initial catch-up statuses never
 * trigger spurious alerts.
 *
 * @param {object} deps Collaborators supplied by the main browser client coordinator.
 * @param {object} deps.els DOM references for `alertsChime`, `alertsNotify`, and `alertsNotifyNote`.
 * @returns {object} Methods to load preferences, apply UI state, sync status, and bind events.
 */
export function createAlertsController({ els }) {
  let prefs = { chime: true, notify: false };
  let lastStateName = null;
  let seenAskIds = null;
  let alertAudioCtx = null;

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
    if (previous !== null && previous !== "paused" && stateName === "paused") {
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
  }

  return {
    loadPrefs,
    applyPrefs,
    resetBaselines,
    syncFromStatus,
    bindEvents,
  };
}
