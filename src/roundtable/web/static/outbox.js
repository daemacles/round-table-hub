/**
 * Offline outbox queue, cross-tab flush locking, and line response parser for the browser client.
 *
 * Persists unsent messages in local storage per session and drains them in order upon reconnect.
 */

"use strict";

import { el, storageGet, storageSet, storageRemove } from "./dom.js";
import { formatTime } from "./time.js";

export const OUTBOX_LOCK_TTL_MS = 15000;

/** Storage key for lines queued before the page knows which session it belongs to. */
const DEFAULT_OUTBOX_KEY = "rt:outbox:default";

/**
 * Parses a raw JSON outbox payload from storage, keeping valid trimmed message entries.
 *
 * Invalid JSON or empty text items are discarded safely so one corrupt entry never blocks sending.
 *
 * @param {string | null} raw Stored JSON text read from local storage.
 * @returns {Array<{ id: string, line: string, ts: string }>} Normalized queued message items.
 */
export function parseOutboxItems(raw) {
  if (!raw) return [];
  const items = [];
  try {
    const parsed = JSON.parse(raw);
    if (Array.isArray(parsed)) {
      for (const item of parsed) {
        if (item && typeof item.line === "string" && item.line.trim()) {
          items.push({
            id:
              typeof item.id === "string" && item.id
                ? item.id
                : `ob-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
            line: item.line.trim(),
            ts: typeof item.ts === "string" && item.ts ? item.ts : new Date().toISOString(),
          });
        }
      }
    }
  } catch (err) {
    console.warn("Ignoring unreadable outbox cache", err);
  }
  return items;
}

/**
 * Parses a `/human/line` HTTP response, throwing on 5xx errors and surfacing 4xx refusals.
 *
 * @param {Response} resp Fetch response returned by the hub server.
 * @returns {Promise<{ ok: boolean, text?: string }>} Parsed reply payload for `showReply`.
 */
export async function parseHumanLineResponse(resp) {
  if (!resp.ok && resp.status >= 500) {
    throw new Error(`HTTP ${resp.status}`);
  }
  const rawBody = await resp.text();
  try {
    return JSON.parse(rawBody);
  } catch (_err) {
    if (!resp.ok) {
      const snippet = rawBody.trim().replace(/\s+/g, " ").slice(0, 120);
      return {
        ok: false,
        text: `Refused (HTTP ${resp.status}): ${snippet || resp.statusText || "non-JSON response"}`,
      };
    }
    throw new Error("Invalid JSON response from hub");
  }
}

/**
 * Creates the per-tab outbox queue controller bound to session state and UI callbacks.
 *
 * Owns pending queue items, retry backoff timestamps, and cross-tab local storage lock ownership.
 *
 * @param {object} deps Collaborators supplied by the main client coordinator.
 * @param {object} deps.els DOM element references for the outbox bar, controls, and list.
 * @param {() => string | null} deps.getSessionKey Returns the current session storage suffix.
 * @param {() => string} deps.ensureSessionKey Initializes and returns a session storage suffix.
 * @param {() => boolean} deps.isConnected Reports whether the client is connected to the hub.
 * @param {() => boolean} deps.isEnded Reports whether the active session has ended.
 * @param {(ok: boolean, text: string, tag: string) => void} deps.showReply Displays hub replies.
 * @param {() => Promise<void>} deps.refreshStatus Fetches updated hub status after a flush.
 * @returns {object} Controller methods for loading, rendering, enqueuing, flushing, and clearing.
 */
export function createOutboxController({
  els,
  getSessionKey,
  ensureSessionKey,
  isConnected,
  isEnded,
  showReply,
  refreshStatus,
}) {
  const tabId = `tab-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  let outbox = [];
  let flushingOutbox = false;
  let outboxRetryAfter = 0;

  function outboxKey() {
    return getSessionKey() ? `rt:outbox:${getSessionKey()}` : DEFAULT_OUTBOX_KEY;
  }

  function outboxLockKey() {
    return `rt:outbox:lock:${getSessionKey() || "default"}`;
  }

  function readOutboxFromStorage(key) {
    if (!key) return [];
    return parseOutboxItems(storageGet(key));
  }

  function writeOutboxToStorage(key, items) {
    if (!key) return;
    if (!items.length) {
      storageRemove(key);
      return;
    }
    storageSet(key, JSON.stringify(items));
  }

  function saveOutbox() {
    if (!getSessionKey()) return;
    writeOutboxToStorage(outboxKey(), outbox);
  }

  function loadOutbox() {
    if (!getSessionKey()) {
      outbox = [];
      return;
    }
    outbox = readOutboxFromStorage(outboxKey());
  }

  function removeOutboxItem(id) {
    if (!getSessionKey()) {
      outbox = outbox.filter((queued) => queued.id !== id);
      return;
    }
    const key = outboxKey();
    const updated = readOutboxFromStorage(key).filter((queued) => queued.id !== id);
    writeOutboxToStorage(key, updated);
    outbox = updated;
  }

  function tryAcquireOutboxLock() {
    const key = outboxLockKey();
    const now = Date.now();
    const raw = storageGet(key);
    if (raw) {
      try {
        const parsed = JSON.parse(raw);
        if (parsed && parsed.owner && parsed.owner !== tabId && Number(parsed.until) > now) {
          return false;
        }
      } catch (_err) {
        // Ignore corrupt lock entry and allow takeover.
      }
    }
    storageSet(key, JSON.stringify({ owner: tabId, until: now + OUTBOX_LOCK_TTL_MS }));
    const verify = storageGet(key);
    if (!verify) return true;
    try {
      const winner = JSON.parse(verify);
      return !winner || winner.owner === tabId;
    } catch (_err) {
      return true;
    }
  }

  function releaseOutboxLock() {
    const key = outboxLockKey();
    const raw = storageGet(key);
    if (!raw) return;
    try {
      const parsed = JSON.parse(raw);
      if (parsed && parsed.owner && parsed.owner !== tabId) return;
    } catch (_err) {
      // Remove corrupt lock entry.
    }
    storageRemove(key);
  }

  function renderOutbox() {
    if (!els.outboxBar || !els.outboxList) return;
    const count = outbox.length;
    if (!count) {
      els.outboxBar.classList.add("hidden");
      els.outboxList.replaceChildren();
      return;
    }
    els.outboxBar.classList.remove("hidden");
    const plural = count === 1 ? "" : "s";
    const ended = isEnded();
    const connected = isConnected();
    if (ended) {
      els.outboxSummary.textContent = `Session ended — ${count} unsent message${plural} kept locally`;
    } else if (flushingOutbox) {
      els.outboxSummary.textContent = `Sending ${count} queued message${plural}...`;
    } else if (!connected) {
      els.outboxSummary.textContent = `Offline — ${count} message${plural} queued to send on reconnect`;
    } else {
      els.outboxSummary.textContent = `${count} queued message${plural} waiting to send`;
    }
    if (els.outboxRetryBtn) {
      els.outboxRetryBtn.disabled = flushingOutbox || !connected || ended;
    }
    const items = [];
    for (const item of outbox) {
      const li = el(
        "li",
        "flex items-center justify-between gap-2 rounded border border-amber-900/50 bg-slate-950/70 px-2.5 py-1 text-slate-200"
      );
      li.dataset.outboxItem = "true";
      li.dataset.outboxId = item.id;
      const lineSpan = el("span", "min-w-0 flex-1 truncate font-mono text-[11px]", item.line);
      lineSpan.title = item.line;
      li.appendChild(lineSpan);
      const right = el("span", "flex items-center gap-1.5 shrink-0");
      right.appendChild(el("span", "text-[10px] text-slate-500", formatTime(item.ts)));
      const cancelBtn = el(
        "button",
        "rounded px-1 text-slate-400 hover:text-rose-300 hover:bg-slate-800 cursor-pointer",
        "×"
      );
      cancelBtn.type = "button";
      cancelBtn.setAttribute("aria-label", "Cancel queued message");
      cancelBtn.addEventListener("click", () => {
        removeOutboxItem(item.id);
        renderOutbox();
      });
      right.appendChild(cancelBtn);
      li.appendChild(right);
      items.push(li);
    }
    els.outboxList.replaceChildren(...items);
  }

  function enqueueOutbox(line) {
    ensureSessionKey();
    const key = outboxKey();
    const current = readOutboxFromStorage(key);
    current.push({
      id: `ob-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      line,
      ts: new Date().toISOString(),
    });
    writeOutboxToStorage(key, current);
    outbox = current;
    renderOutbox();
  }

  async function flushOutbox(force = false) {
    loadOutbox();
    if (flushingOutbox || !outbox.length || !isConnected()) return;
    if (isEnded()) {
      renderOutbox();
      return;
    }
    if (!force && Date.now() < outboxRetryAfter) return;
    if (!tryAcquireOutboxLock()) return;
    flushingOutbox = true;
    renderOutbox();
    let sentAny = false;
    try {
      while (isConnected()) {
        if (isEnded()) break;
        if (!tryAcquireOutboxLock()) break;
        loadOutbox();
        if (!outbox.length) break;
        const head = outbox[0];
        const resp = await fetch("/human/line", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ line: head.line }),
        });
        const data = await parseHumanLineResponse(resp);
        removeOutboxItem(head.id);
        renderOutbox();
        showReply(Boolean(data.ok), data.text || "", "queued");
        sentAny = true;
      }
    } catch (_err) {
      outboxRetryAfter = Date.now() + 5000;
    } finally {
      releaseOutboxLock();
      flushingOutbox = false;
      renderOutbox();
      if (sentAny) {
        await refreshStatus();
      }
    }
  }

  return {
    hasItems: () => outbox.length > 0,
    isFlushing: () => flushingOutbox,
    backoff: (ms = 5000) => {
      outboxRetryAfter = Date.now() + ms;
    },
    clearBackoff: () => {
      outboxRetryAfter = 0;
    },
    load: loadOutbox,
    render: renderOutbox,
    enqueue: enqueueOutbox,
    flush: flushOutbox,
    clear: () => {
      if (getSessionKey()) {
        writeOutboxToStorage(outboxKey(), []);
      }
      outbox = [];
      renderOutbox();
    },
    onSessionKeyChanged: (prevKey, nextKey) => {
      // Lines queued before the page knew its session sit under the default key. They move
      // to the real session whenever any are stored there, not only when the previous key
      // was the default: the follow loop clears the key to null when the first status after
      // an offline boot arrives, and a migration gated on the previous key dropped the line
      // (docs/notes/coverage-audit.md, "A message typed before the page has a session is
      // lost"). The default key is emptied once moved, so a later session cannot send the
      // same line again.
      if (nextKey && nextKey !== "default") {
        const pending = readOutboxFromStorage(DEFAULT_OUTBOX_KEY);
        if (prevKey === "default") pending.push(...outbox);
        if (pending.length) {
          const stored = readOutboxFromStorage(outboxKey());
          const ids = new Set(stored.map((queued) => queued.id));
          for (const queued of pending) {
            if (!ids.has(queued.id)) {
              ids.add(queued.id);
              stored.push(queued);
            }
          }
          outbox = stored;
          storageRemove(DEFAULT_OUTBOX_KEY);
          saveOutbox();
          renderOutbox();
          return;
        }
      }
      loadOutbox();
      renderOutbox();
    },
    handleStorageEvent: (e) => {
      if (getSessionKey() && e.key === outboxKey()) {
        loadOutbox();
        renderOutbox();
      }
    },
  };
}
