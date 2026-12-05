(() => {
  "use strict";

  // Format a Date as 24-hour local HH:MM:SS plus short timezone name (auto-detected from the
  // browser, keeping the backend in UTC; transcript entry 849).
  function formatLocalClock(date) {
    try {
      const fmt = new Intl.DateTimeFormat(undefined, {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        hourCycle: "h23",
        timeZoneName: "short",
      });
      const parts = {};
      for (const part of fmt.formatToParts(date)) {
        parts[part.type] = part.value;
      }
      if (parts.hour && parts.minute && parts.second) {
        return parts.timeZoneName
          ? `${parts.hour}:${parts.minute}:${parts.second} ${parts.timeZoneName}`
          : `${parts.hour}:${parts.minute}:${parts.second}`;
      }
    } catch (_err) {
      // Fall back to Date#toTimeString when Intl.DateTimeFormat is unavailable.
    }
    return date.toTimeString().replace(/\s*\(.*\)$/, "");
  }

  // Convert a UTC ISO-8601 timestamp or server deadline string ("HH:MM:SSZ (in N s)") to local
  // time. Exported only under CommonJS so Node unit tests can exercise it without a DOM.
  function formatTime(isoTs, nowMs = Date.now()) {
    if (!isoTs) return "";
    if (typeof isoTs === "string") {
      const deadlineMatch = /^(\d{2}):(\d{2}):(\d{2})Z(\s*\(.*\))?$/.exec(isoTs.trim());
      if (deadlineMatch) {
        const ref = new Date(nowMs);
        let utcMs = Date.UTC(
          ref.getUTCFullYear(),
          ref.getUTCMonth(),
          ref.getUTCDate(),
          Number(deadlineMatch[1]),
          Number(deadlineMatch[2]),
          Number(deadlineMatch[3])
        );
        // Handle UTC midnight rollover between the deadline clock and nowMs.
        if (utcMs < nowMs - 43200000) utcMs += 86400000;
        else if (utcMs > nowMs + 43200000) utcMs -= 86400000;
        return `${formatLocalClock(new Date(utcMs))}${deadlineMatch[4] || ""}`;
      }
    }
    const ms = Date.parse(isoTs);
    if (Number.isFinite(ms)) {
      return formatLocalClock(new Date(ms));
    }
    return String(isoTs);
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { formatTime };
    return;
  }

  const SPEAKER_STYLES = [
    { badge: "bg-cyan-950 text-cyan-300 border-cyan-800", border: "border-l-cyan-500" },
    { badge: "bg-fuchsia-950 text-fuchsia-300 border-fuchsia-800", border: "border-l-fuchsia-500" },
    { badge: "bg-amber-950 text-amber-300 border-amber-800", border: "border-l-amber-500" },
    { badge: "bg-sky-950 text-sky-300 border-sky-800", border: "border-l-sky-500" },
    { badge: "bg-rose-950 text-rose-300 border-rose-800", border: "border-l-rose-500" },
  ];

  const STATE_BADGE_CLASSES = {
    lobby: "bg-slate-800 text-slate-200 border-slate-600",
    running: "bg-emerald-950 text-emerald-300 border-emerald-700",
    paused: "bg-amber-950 text-amber-300 border-amber-700",
    ended: "bg-rose-950 text-rose-300 border-rose-700",
  };

  const uiBase = window.location.pathname.endsWith("/ui") ? "/ui/" : "./";
  const TAB_ID = `tab-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  const OUTBOX_LOCK_TTL_MS = 15000;
  const SIDEBAR_COLLAPSED_KEY = "rt:sidebar-collapsed";
  const SIDEBAR_OPEN_KEY = "rt:sidebar-open";
  const SIDEBAR_SECTIONS = ["tasks", "asks", "roster", "controls", "alerts", "limits"];
  const ALERT_PREF_KEY = "rt:alerts";
  const CHIME_GAP_S = 0.13;
  const CHIME_PAUSE = [
    { hz: 740, dur: 0.16 },
    { hz: 494, dur: 0.3 },
  ];
  const CHIME_ASK = [
    { hz: 659, dur: 0.14 },
    { hz: 988, dur: 0.24 },
  ];

  const state = {
    lastSeq: 0,
    seenSeqs: new Set(),
    connected: false,
    status: null,
    meta: null,
    speakerColors: new Map(),
    autoScroll: true,
    history: [],
    historyIndex: -1,
    historyDraft: "",
    slashMatches: [],
    slashIndex: 0,
    limitsRendered: false,
    mermaidPromise: null,
    mermaidCounter: 0,
    mermaidPending: 0,
    asksOpen: [],
    asksAll: [],
    asksOpenSig: "",
    asksShowClosed: false,
    tasksActive: [],
    tasksAll: [],
    tasksActiveSig: "",
    tasksShowFinished: false,
    sidebarOpen: true,
    collapsedSidebarSections: new Set(),
    alerts: { chime: true, notify: false },
    lastStateName: null,
    seenAskIds: null,
    outbox: [],
    flushingOutbox: false,
    outboxRetryAfter: 0,
    sessionKey: null,
    initialCatchupDone: false,
    suppressScrollCount: 0,
    saveScrollTimer: null,
    collapsedSections: new Set(),
    sections: new Map(),
    currentSectionId: null,
    highlightTarget: null,
    highlightTimer: null,
  };

  const els = {
    connDot: document.getElementById("conn-dot"),
    connLabel: document.getElementById("conn-label"),
    stateBadge: document.getElementById("state-badge"),
    roundBadge: document.getElementById("round-badge"),
    holderBadge: document.getElementById("holder-badge"),
    pausePendingBadge: document.getElementById("pause-pending-badge"),
    queuedBadge: document.getElementById("queued-badge"),
    restartVoteBadge: document.getElementById("restart-vote-badge"),
    pauseReasonText: document.getElementById("pause-reason-text"),
    toggleSettingsBtn: document.getElementById("toggle-settings-btn"),
    settingsPanel: document.getElementById("settings-panel"),
    toggleAllSectionsBtn: document.getElementById("toggle-all-sections-btn"),
    toggleTasksBtn: document.getElementById("toggle-tasks-btn"),
    tasksBadge: document.getElementById("tasks-badge"),
    tasksActiveCount: document.getElementById("tasks-active-count"),
    tasksShowFinished: document.getElementById("tasks-show-finished"),
    tasksActiveList: document.getElementById("tasks-active-list"),
    tasksFinishedSection: document.getElementById("tasks-finished-section"),
    tasksFinishedList: document.getElementById("tasks-finished-list"),
    toggleAsksBtn: document.getElementById("toggle-asks-btn"),
    asksBadge: document.getElementById("asks-badge"),
    asksOpenCount: document.getElementById("asks-open-count"),
    asksShowClosed: document.getElementById("asks-show-closed"),
    asksOpenList: document.getElementById("asks-open-list"),
    asksClosedSection: document.getElementById("asks-closed-section"),
    asksClosedList: document.getElementById("asks-closed-list"),
    transcript: document.getElementById("transcript"),
    emptyState: document.getElementById("empty-state"),
    jumpLatestBtn: document.getElementById("jump-latest-btn"),
    repliesBar: document.getElementById("replies-bar"),
    outboxBar: document.getElementById("outbox-bar"),
    outboxSummary: document.getElementById("outbox-summary"),
    outboxRetryBtn: document.getElementById("outbox-retry-btn"),
    outboxClearBtn: document.getElementById("outbox-clear-btn"),
    outboxList: document.getElementById("outbox-list"),
    slashMenu: document.getElementById("slash-menu"),
    composerForm: document.getElementById("composer-form"),
    lineInput: document.getElementById("line-input"),
    rosterCount: document.getElementById("roster-count"),
    rosterList: document.getElementById("roster-list"),
    btnPause: document.getElementById("btn-pause"),
    btnSkip: document.getElementById("btn-skip"),
    btnEnd: document.getElementById("btn-end"),
    endConfirmBox: document.getElementById("end-confirm-box"),
    btnEndCancel: document.getElementById("btn-end-cancel"),
    btnEndConfirm: document.getElementById("btn-end-confirm"),
    btnRestart: document.getElementById("btn-restart"),
    restartConfirmBox: document.getElementById("restart-confirm-box"),
    btnRestartCancel: document.getElementById("btn-restart-cancel"),
    btnRestartConfirm: document.getElementById("btn-restart-confirm"),
    alertsChime: document.getElementById("alerts-chime"),
    alertsNotify: document.getElementById("alerts-notify"),
    alertsNotifyNote: document.getElementById("alerts-notify-note"),
    limitsList: document.getElementById("limits-list"),
  };

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function humanName() {
    if (state.status && state.status.human) return state.status.human;
    if (state.meta && state.meta.human) return state.meta.human;
    return "jim";
  }

  function styleForSpeaker(speaker) {
    if (!state.speakerColors.has(speaker)) {
      const idx = state.speakerColors.size % SPEAKER_STYLES.length;
      state.speakerColors.set(speaker, SPEAKER_STYLES[idx]);
    }
    return state.speakerColors.get(speaker);
  }

  function setConnected(ok) {
    state.connected = ok;
    if (els.btnRestart) {
      els.btnRestart.disabled = !ok;
      if (!ok && els.restartConfirmBox) {
        els.restartConfirmBox.classList.add("hidden");
      }
    }
    if (ok) {
      els.connDot.className = "inline-block h-2.5 w-2.5 rounded-full bg-emerald-400 shrink-0";
      els.connDot.title = "Connected";
      els.connLabel.textContent = "connected";
    } else {
      els.connDot.className = "inline-block h-2.5 w-2.5 rounded-full bg-rose-500 shrink-0 animate-pulse";
      els.connDot.title = "Disconnected; retrying";
      els.connLabel.textContent = "reconnecting...";
    }
  }

  function readPosKey() {
    return `rt:readpos:${state.sessionKey || "default"}`;
  }

  function collapsedKey() {
    return `rt:collapsed:${state.sessionKey || "default"}`;
  }

  function outboxKey() {
    return `rt:outbox:${state.sessionKey || "default"}`;
  }

  function outboxLockKey() {
    return `rt:outbox:lock:${state.sessionKey || "default"}`;
  }

  function storageGet(key) {
    try {
      return window.localStorage.getItem(key);
    } catch (_err) {
      return null;
    }
  }

  function storageSet(key, value) {
    try {
      window.localStorage.setItem(key, value);
    } catch (_err) {
      // Ignore storage quota or disabled localStorage errors.
    }
  }

  function storageRemove(key) {
    try {
      window.localStorage.removeItem(key);
    } catch (_err) {
      // Ignore disabled localStorage errors.
    }
  }

  function readOutboxFromStorage(key) {
    if (!key) return [];
    const raw = storageGet(key);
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

  function writeOutboxToStorage(key, items) {
    if (!key) return;
    if (!items.length) {
      storageRemove(key);
      return;
    }
    storageSet(key, JSON.stringify(items));
  }

  function saveOutbox() {
    if (!state.sessionKey) return;
    writeOutboxToStorage(outboxKey(), state.outbox);
  }

  function loadOutbox() {
    if (!state.sessionKey) {
      state.outbox = [];
      return;
    }
    state.outbox = readOutboxFromStorage(outboxKey());
  }

  function removeOutboxItem(id) {
    if (!state.sessionKey) {
      state.outbox = state.outbox.filter((queued) => queued.id !== id);
      return;
    }
    const key = outboxKey();
    const updated = readOutboxFromStorage(key).filter((queued) => queued.id !== id);
    writeOutboxToStorage(key, updated);
    state.outbox = updated;
  }

  function tryAcquireOutboxLock() {
    const key = outboxLockKey();
    const now = Date.now();
    const raw = storageGet(key);
    if (raw) {
      try {
        const parsed = JSON.parse(raw);
        if (parsed && parsed.owner && parsed.owner !== TAB_ID && Number(parsed.until) > now) {
          return false;
        }
      } catch (_err) {
        // Ignore corrupt lock entry and allow takeover.
      }
    }
    storageSet(key, JSON.stringify({ owner: TAB_ID, until: now + OUTBOX_LOCK_TTL_MS }));
    const verify = storageGet(key);
    if (!verify) return true;
    try {
      const winner = JSON.parse(verify);
      return !winner || winner.owner === TAB_ID;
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
      if (parsed && parsed.owner && parsed.owner !== TAB_ID) return;
    } catch (_err) {
      // Remove corrupt lock entry.
    }
    storageRemove(key);
  }

  async function parseHumanLineResponse(resp) {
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

  function renderOutbox() {
    if (!els.outboxBar || !els.outboxList) return;
    const count = state.outbox.length;
    if (!count) {
      els.outboxBar.classList.add("hidden");
      els.outboxList.replaceChildren();
      return;
    }
    els.outboxBar.classList.remove("hidden");
    const plural = count === 1 ? "" : "s";
    const isEnded = Boolean(state.status && state.status.state === "ended");
    if (isEnded) {
      els.outboxSummary.textContent = `Session ended — ${count} unsent message${plural} kept locally`;
    } else if (state.flushingOutbox) {
      els.outboxSummary.textContent = `Sending ${count} queued message${plural}...`;
    } else if (!state.connected) {
      els.outboxSummary.textContent = `Offline — ${count} message${plural} queued to send on reconnect`;
    } else {
      els.outboxSummary.textContent = `${count} queued message${plural} waiting to send`;
    }
    if (els.outboxRetryBtn) {
      els.outboxRetryBtn.disabled = state.flushingOutbox || !state.connected || isEnded;
    }
    const items = [];
    for (const item of state.outbox) {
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
    if (!state.sessionKey) {
      state.sessionKey = (state.status && state.status.session) || "default";
    }
    const key = outboxKey();
    const current = readOutboxFromStorage(key);
    current.push({
      id: `ob-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      line,
      ts: new Date().toISOString(),
    });
    writeOutboxToStorage(key, current);
    state.outbox = current;
    renderOutbox();
  }

  async function flushOutbox(force = false) {
    loadOutbox();
    if (state.flushingOutbox || !state.outbox.length || !state.connected) return;
    if (state.status && state.status.state === "ended") {
      renderOutbox();
      return;
    }
    if (!force && Date.now() < state.outboxRetryAfter) return;
    if (!tryAcquireOutboxLock()) return;
    state.flushingOutbox = true;
    renderOutbox();
    let sentAny = false;
    try {
      while (state.connected) {
        if (state.status && state.status.state === "ended") break;
        if (!tryAcquireOutboxLock()) break;
        loadOutbox();
        if (!state.outbox.length) break;
        const head = state.outbox[0];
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
      state.outboxRetryAfter = Date.now() + 5000;
    } finally {
      releaseOutboxLock();
      state.flushingOutbox = false;
      renderOutbox();
      if (sentAny) {
        await refreshStatus();
      }
    }
  }

  function initSessionStorage(firstEntryTs) {
    const prevKey = state.sessionKey;
    const nextKey = firstEntryTs || "default";
    state.sessionKey = nextKey;
    state.collapsedSections.clear();
    const raw = storageGet(collapsedKey());
    if (raw) {
      try {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed)) {
          for (const id of parsed) {
            if (typeof id === "string") state.collapsedSections.add(id);
          }
        }
      } catch (err) {
        console.warn("Ignoring unreadable collapsed sections cache", err);
      }
    }
    if (prevKey === "default" && nextKey !== "default" && state.outbox.length) {
      storageRemove("rt:outbox:default");
      saveOutbox();
    } else {
      loadOutbox();
    }
    renderOutbox();
  }

  function saveCollapsedSections() {
    if (!state.sessionKey) return;
    storageSet(collapsedKey(), JSON.stringify(Array.from(state.collapsedSections)));
  }

  function withSuppressedScroll(fn) {
    state.suppressScrollCount += 1;
    let released = false;
    const release = () => {
      if (released) return;
      released = true;
      state.suppressScrollCount = Math.max(0, state.suppressScrollCount - 1);
    };
    try {
      fn();
    } finally {
      // Instant scrollTop mutations fire scroll asynchronously on the next frame; rAF + 60ms cover one paint cycle cleanly.
      window.requestAnimationFrame(release);
      window.setTimeout(release, 60);
    }
  }

  function isNearBottom() {
    const t = els.transcript;
    return t.scrollHeight - t.scrollTop - t.clientHeight < 48;
  }

  function scrollToBottom() {
    withSuppressedScroll(() => {
      els.transcript.scrollTop = els.transcript.scrollHeight;
    });
    state.autoScroll = true;
    els.jumpLatestBtn.classList.add("hidden");
  }

  function findTopVisibleEntry() {
    const cRect = els.transcript.getBoundingClientRect();
    for (const node of els.transcript.querySelectorAll("[data-seq]")) {
      if (node.offsetParent === null) continue;
      const rect = node.getBoundingClientRect();
      if (rect.bottom > cRect.top + 4) {
        return {
          seq: Number(node.dataset.seq),
          offset: Math.max(0, Math.round(cRect.top - rect.top)),
        };
      }
    }
    return null;
  }

  function saveReadingPositionNow() {
    if (!state.sessionKey || !state.initialCatchupDone) return;
    if (isNearBottom()) {
      storageSet(readPosKey(), JSON.stringify({ mode: "bottom" }));
      return;
    }
    const topVisible = findTopVisibleEntry();
    if (topVisible && Number.isFinite(topVisible.seq)) {
      storageSet(
        readPosKey(),
        JSON.stringify({ mode: "seq", seq: topVisible.seq, offset: topVisible.offset })
      );
    }
  }

  function scheduleSaveReadingPosition() {
    if (state.saveScrollTimer !== null) {
      window.clearTimeout(state.saveScrollTimer);
    }
    state.saveScrollTimer = window.setTimeout(() => {
      state.saveScrollTimer = null;
      saveReadingPositionNow();
    }, 120);
  }

  function applySectionCollapsed(section, collapsed) {
    section.body.classList.toggle("hidden", collapsed);
    section.toggleBtn.setAttribute("aria-expanded", String(!collapsed));
    const arrow = collapsed ? "▸" : "▾";
    const noun = section.count === 1 ? "entry" : "entries";
    if (section.prefix) {
      section.labelEl.textContent = `${arrow} ${section.prefix} (${section.count} ${noun})${collapsed ? " — collapsed" : ""}`;
    } else {
      section.labelEl.textContent = `${arrow} ${section.count} ${noun} between bookmarks${collapsed ? " — collapsed" : ""}`;
    }
  }

  function updateToggleAllSectionsBtn() {
    const nonEmpty = Array.from(state.sections.values()).filter((s) => s.count > 0);
    const hasAny = nonEmpty.length > 0;
    els.toggleAllSectionsBtn.classList.toggle("hidden", !hasAny);
    els.toggleAllSectionsBtn.classList.toggle("inline-flex", hasAny);
    if (!hasAny) return;
    const anyExpanded = nonEmpty.some((s) => !state.collapsedSections.has(s.id));
    els.toggleAllSectionsBtn.textContent = anyExpanded ? "Collapse all" : "Expand all";
  }

  function ensureSection(id, prefix) {
    if (state.sections.has(id)) return state.sections.get(id);
    const wrap = el("div", "space-y-2");
    wrap.dataset.sectionId = id;

    const toggleBtn = el(
      "button",
      "hidden w-full items-center gap-2 rounded border border-slate-800/80 bg-slate-900/60 hover:bg-slate-800/80 px-2.5 py-1 text-left text-[11px] font-mono text-slate-400 hover:text-slate-200 transition-colors cursor-pointer"
    );
    toggleBtn.type = "button";
    toggleBtn.dataset.sectionToggle = id;
    const labelEl = el("span", "truncate", "");
    toggleBtn.appendChild(labelEl);

    const body = el("div", "rt-section-body space-y-2.5");
    wrap.appendChild(toggleBtn);
    wrap.appendChild(body);
    els.transcript.appendChild(wrap);

    const section = { id, prefix: prefix || "", count: 0, wrap, toggleBtn, labelEl, body };
    state.sections.set(id, section);
    toggleBtn.addEventListener("click", () => {
      const nextCollapsed = !state.collapsedSections.has(id);
      if (nextCollapsed) {
        state.collapsedSections.add(id);
      } else {
        state.collapsedSections.delete(id);
      }
      applySectionCollapsed(section, nextCollapsed);
      saveCollapsedSections();
      updateToggleAllSectionsBtn();
    });
    return section;
  }

  function parseHashSeq(hashStr = window.location.hash) {
    if (typeof hashStr !== "string") return null;
    const match = /^#(\d+)$/.exec(hashStr.trim());
    if (!match) return null;
    const seq = Number(match[1]);
    return Number.isSafeInteger(seq) && seq >= 1 ? seq : null;
  }

  function expandSectionContaining(target) {
    const secEl = target.closest("[data-section-id]");
    if (!secEl) return;
    const sec = state.sections.get(secEl.dataset.sectionId);
    if (sec && state.collapsedSections.has(sec.id)) {
      state.collapsedSections.delete(sec.id);
      applySectionCollapsed(sec, false);
      saveCollapsedSections();
      updateToggleAllSectionsBtn();
    }
  }

  function flashJumpTarget(target) {
    if (state.highlightTimer) {
      clearTimeout(state.highlightTimer);
      state.highlightTimer = null;
    }
    if (state.highlightTarget && state.highlightTarget !== target) {
      state.highlightTarget.style.outline = "";
      state.highlightTarget.style.outlineOffset = "";
    }
    state.highlightTarget = target;
    target.style.outline = "2px solid rgb(129 140 248)";
    target.style.outlineOffset = "2px";
    state.highlightTimer = setTimeout(() => {
      if (state.highlightTarget) {
        state.highlightTarget.style.outline = "";
        state.highlightTarget.style.outlineOffset = "";
        state.highlightTarget = null;
      }
      state.highlightTimer = null;
    }, 1600);
  }

  // Bare numbers are valid HTML ids but invalid CSS selectors, so always query by
  // `[data-seq=...]` rather than `#<seq>`.
  function jumpToSeq(seq, { updateHash = false, highlight = true } = {}) {
    if (!Number.isSafeInteger(seq) || seq < 1) return false;
    const target = els.transcript.querySelector(`[data-seq="${seq}"]`);
    if (!target) return false;
    expandSectionContaining(target);
    withSuppressedScroll(() => {
      const cRect = els.transcript.getBoundingClientRect();
      const tRect = target.getBoundingClientRect();
      els.transcript.scrollTop += tRect.top - cRect.top - 12;
    });
    state.autoScroll = isNearBottom();
    els.jumpLatestBtn.classList.toggle("hidden", state.autoScroll);
    saveReadingPositionNow();
    if (highlight) flashJumpTarget(target);
    if (updateHash && window.location.hash !== `#${seq}`) {
      window.history.pushState(null, "", `#${seq}`);
    }
    return true;
  }

  function restoreReadingPosition() {
    state.initialCatchupDone = true;
    const hashSeq = parseHashSeq();
    if (hashSeq && jumpToSeq(hashSeq)) {
      document.documentElement.dataset.rtCatchupDone = "true";
      return;
    }
    const raw = state.sessionKey ? storageGet(readPosKey()) : null;
    if (raw) {
      try {
        const saved = JSON.parse(raw);
        if (saved && saved.mode === "seq" && Number.isFinite(saved.seq)) {
          const target = els.transcript.querySelector(`[data-seq="${saved.seq}"]`);
          if (target) {
            expandSectionContaining(target);
            withSuppressedScroll(() => {
              const cRect = els.transcript.getBoundingClientRect();
              const tRect = target.getBoundingClientRect();
              const offset = Number.isFinite(saved.offset) ? saved.offset : 0;
              els.transcript.scrollTop += tRect.top - cRect.top + offset;
            });
            state.autoScroll = isNearBottom();
            els.jumpLatestBtn.classList.toggle("hidden", state.autoScroll);
            document.documentElement.dataset.rtCatchupDone = "true";
            return;
          }
        }
      } catch (err) {
        console.warn("Ignoring unreadable reading position cache", err);
      }
    }
    scrollToBottom(false);
    document.documentElement.dataset.rtCatchupDone = "true";
  }

  function escapeRegExp(str) {
    return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }

  function extractMathAndIsolateAsk(rawText, isHuman) {
    const mathBlocks = [];
    const lines = String(rawText ?? "").split("\n");
    const chunks = [];
    let nonFence = [];
    let fenceBuf = [];
    let inFence = false;
    let fenceChar = "";
    let fenceLen = 0;

    const flushNonFence = () => {
      if (!nonFence.length) return;
      let text = nonFence.join("\n");
      nonFence = [];

      // Single-pass scan skips inline code spans so `$x$` inside backticks stays literal.
      text = text.replace(
        /(`+)([^`\n]+?)\1|\$\$([\s\S]+?)\$\$|(?<!\\)\$(?!\s)([^$\n]+?)(?<!\s)\$/g,
        (match, tick, _code, displayTex, inlineTex) => {
          if (tick) return match;
          const idx = mathBlocks.length;
          if (displayTex !== undefined) {
            mathBlocks.push({ display: true, tex: displayTex.trim() });
          } else {
            mathBlocks.push({ display: false, tex: inlineTex.trim() });
          }
          return `RTKMATH${idx}END`;
        }
      );

      if (!isHuman) {
        text = text.replace(
          /^[ \t]*((?:\*\*)?Ask:(?:\*\*)?(?:[ \t].*)?)$/gim,
          "\n\n$1\n\n"
        );
      }
      chunks.push(text);
    };

    for (const line of lines) {
      if (!inFence) {
        const open = /^[ \t]*(`{3,}|~{3,})/.exec(line);
        if (open) {
          flushNonFence();
          inFence = true;
          fenceChar = open[1][0];
          fenceLen = open[1].length;
          fenceBuf = [line];
        } else {
          nonFence.push(line);
        }
      } else {
        fenceBuf.push(line);
        const closeRe = new RegExp(`^[ \\t]*${fenceChar}{${fenceLen},}[ \\t]*$`);
        if (closeRe.test(line)) {
          chunks.push(fenceBuf.join("\n"));
          fenceBuf = [];
          inFence = false;
        }
      }
    }
    flushNonFence();
    if (fenceBuf.length) chunks.push(fenceBuf.join("\n"));
    return { prepared: chunks.join("\n"), mathBlocks };
  }

  function renderMathTokens(container, mathBlocks) {
    if (!mathBlocks.length) return;
    const tokenRe = /RTKMATH(\d+)END/g;
    const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT);
    const targets = [];
    let node = walker.nextNode();
    while (node) {
      const parentTag = node.parentElement ? node.parentElement.tagName : "";
      if (parentTag !== "CODE" && parentTag !== "PRE" && /RTKMATH\d+END/.test(node.nodeValue)) {
        targets.push(node);
      }
      node = walker.nextNode();
    }

    for (const textNode of targets) {
      const value = textNode.nodeValue;
      const frag = document.createDocumentFragment();
      let lastIdx = 0;
      tokenRe.lastIndex = 0;
      let match = tokenRe.exec(value);
      while (match) {
        if (match.index > lastIdx) {
          frag.appendChild(document.createTextNode(value.slice(lastIdx, match.index)));
        }
        const item = mathBlocks[Number(match[1])];
        if (item) {
          const span = document.createElement("span");
          if (item.display) span.className = "rt-math-display";
          if (window.katex && typeof window.katex.render === "function") {
            window.katex.render(item.tex, span, {
              displayMode: item.display,
              throwOnError: false,
              strict: false,
              trust: false,
            });
          } else {
            span.textContent = item.display ? `$$${item.tex}$$` : `$${item.tex}$`;
          }
          frag.appendChild(span);
        }
        lastIdx = match.index + match[0].length;
        match = tokenRe.exec(value);
      }
      if (lastIdx < value.length) {
        frag.appendChild(document.createTextNode(value.slice(lastIdx)));
      }
      textNode.parentNode.replaceChild(frag, textNode);
    }
  }

  function loadMermaid() {
    if (window.mermaid) return Promise.resolve(window.mermaid);
    if (state.mermaidPromise) return state.mermaidPromise;
    state.mermaidPromise = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = `${uiBase}static/vendor/mermaid.min.js`;
      script.async = true;
      script.onload = () => {
        if (!window.mermaid) {
          reject(new Error("mermaid did not initialize"));
          return;
        }
        window.mermaid.initialize({
          startOnLoad: false,
          theme: "dark",
          securityLevel: "strict",
        });
        resolve(window.mermaid);
      };
      script.onerror = () => reject(new Error("failed to load mermaid.min.js"));
      document.head.appendChild(script);
    });
    return state.mermaidPromise;
  }

  function hydrateMermaidBlocks(container, shouldScroll) {
    const codeNodes = container.querySelectorAll("pre > code.language-mermaid");
    if (!codeNodes.length) return;

    const jobs = [];
    for (const codeEl of codeNodes) {
      const pre = codeEl.parentElement;
      const source = codeEl.textContent || "";
      const box = el("div", "rt-mermaid-box");
      const fallback = document.createElement("pre");
      const fallbackCode = document.createElement("code");
      fallbackCode.textContent = source;
      fallback.appendChild(fallbackCode);
      box.appendChild(fallback);
      pre.replaceWith(box);
      jobs.push({ box, source });
    }

    state.mermaidPending += jobs.length;
    document.documentElement.dataset.rtMermaidPending = String(state.mermaidPending);

    loadMermaid()
      .then(async (mermaid) => {
        for (const job of jobs) {
          const id = `rt-mermaid-${++state.mermaidCounter}`;
          try {
            const rendered = await mermaid.render(id, job.source);
            const safeSvg = window.DOMPurify
              ? window.DOMPurify.sanitize(rendered.svg, {
                  USE_PROFILES: { svg: true, svgFilters: true, html: true },
                  ADD_TAGS: ["foreignObject"],
                  HTML_INTEGRATION_POINTS: { foreignobject: true },
                  FORBID_TAGS: ["script", "iframe", "object", "embed"],
                })
              : rendered.svg;
            job.box.innerHTML = safeSvg;
          } catch (err) {
            job.box.appendChild(
              el("p", "mt-1.5 text-[11px] text-rose-400", `Mermaid render error: ${err.message || err}`)
            );
          } finally {
            state.mermaidPending = Math.max(0, state.mermaidPending - 1);
            document.documentElement.dataset.rtMermaidPending = String(state.mermaidPending);
          }
        }
        if (state.initialCatchupDone && state.autoScroll) scrollToBottom(false);
      })
      .catch(() => {
        state.mermaidPending = Math.max(0, state.mermaidPending - jobs.length);
        document.documentElement.dataset.rtMermaidPending = String(state.mermaidPending);
      });
  }

  function renderMentionsInDom(container, mentions) {
    if (!Array.isArray(mentions) || !mentions.length) return;
    const tokenMap = new Map();
    for (const item of mentions) {
      if (!item || !item.token || !item.name) continue;
      const rawToken = String(item.token);
      const key = (rawToken.startsWith("@") ? rawToken : `@${rawToken}`).toLowerCase();
      if (!tokenMap.has(key)) tokenMap.set(key, String(item.name));
    }
    if (!tokenMap.size) return;

    const sortedTokens = Array.from(tokenMap.keys()).sort((a, b) => b.length - a.length);
    const mentionRe = new RegExp(
      `(?<![A-Za-z0-9_])(${sortedTokens.map(escapeRegExp).join("|")})(?![A-Za-z0-9_-])`,
      "gi"
    );
    const human = humanName();
    const humanLower = human.toLowerCase();

    const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT);
    const targets = [];
    let node = walker.nextNode();
    while (node) {
      const parent = node.parentElement;
      if (parent && !parent.closest("code, pre, a, .katex, .rt-mermaid-box, .rt-mention")) {
        mentionRe.lastIndex = 0;
        if (mentionRe.test(node.nodeValue)) {
          targets.push(node);
        }
      }
      node = walker.nextNode();
    }

    for (const textNode of targets) {
      const value = textNode.nodeValue;
      const frag = document.createDocumentFragment();
      let lastIdx = 0;
      mentionRe.lastIndex = 0;
      let match = mentionRe.exec(value);
      while (match) {
        if (match.index > lastIdx) {
          frag.appendChild(document.createTextNode(value.slice(lastIdx, match.index)));
        }
        const matchedText = match[1];
        const resolvedName = tokenMap.get(matchedText.toLowerCase());
        if (resolvedName) {
          const isHumanMention = resolvedName.toLowerCase() === humanLower;
          const badge = document.createElement("span");
          badge.className = isHumanMention ? "rt-mention rt-mention-human" : "rt-mention rt-mention-agent";
          badge.title = isHumanMention ? `${resolvedName} (human)` : resolvedName;
          badge.dataset.mentionName = resolvedName;
          badge.textContent = matchedText;
          frag.appendChild(badge);
        } else {
          frag.appendChild(document.createTextNode(matchedText));
        }
        lastIdx = match.index + matchedText.length;
        match = mentionRe.exec(value);
      }
      if (lastIdx < value.length) {
        frag.appendChild(document.createTextNode(value.slice(lastIdx)));
      }
      textNode.parentNode.replaceChild(frag, textNode);
    }
  }

  function maxKnownSeq() {
    const serverLast =
      state.status && typeof state.status.last_seq === "number" ? state.status.last_seq : 0;
    return Math.max(state.lastSeq, serverLast);
  }

  // Turn `#123` prose references into clickable in-page jump links, skipping code blocks,
  // existing links (including URLs like `.../ui/#851`), math, and out-of-range numbers.
  function renderSeqLinksInDom(container) {
    const seqRe = /(?<![A-Za-z0-9_/])#(\d+)(?![A-Za-z0-9_])/g;
    const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT);
    const targets = [];
    let node = walker.nextNode();
    while (node) {
      const parent = node.parentElement;
      if (
        parent &&
        !parent.closest("code, pre, a, .katex, .rt-mermaid-box, .rt-mention, .rt-seq-link")
      ) {
        seqRe.lastIndex = 0;
        if (seqRe.test(node.nodeValue)) {
          targets.push(node);
        }
      }
      node = walker.nextNode();
    }

    const upper = maxKnownSeq();
    for (const textNode of targets) {
      const value = textNode.nodeValue;
      const frag = document.createDocumentFragment();
      let lastIdx = 0;
      let changed = false;
      seqRe.lastIndex = 0;
      let match = seqRe.exec(value);
      while (match) {
        const seq = Number(match[1]);
        const valid = Number.isSafeInteger(seq) && seq >= 1 && (state.seenSeqs.has(seq) || seq <= upper);
        if (valid) {
          if (match.index > lastIdx) {
            frag.appendChild(document.createTextNode(value.slice(lastIdx, match.index)));
          }
          const link = el(
            "a",
            "rt-seq-link font-mono text-indigo-300 underline",
            match[0]
          );
          link.setAttribute("href", `#${seq}`);
          link.dataset.seqLink = String(seq);
          frag.appendChild(link);
          lastIdx = match.index + match[0].length;
          changed = true;
        }
        match = seqRe.exec(value);
      }
      if (!changed) continue;
      if (lastIdx < value.length) {
        frag.appendChild(document.createTextNode(value.slice(lastIdx)));
      }
      textNode.parentNode.replaceChild(frag, textNode);
    }
  }

  function makeSeqMetaSpan(seq, round, cls) {
    const span = el("span", cls);
    const anchor = el("a", "text-slate-400 underline", `#${seq}`);
    anchor.setAttribute("href", `#${seq}`);
    anchor.dataset.seqAnchor = String(seq);
    anchor.title = `Link to #${seq}`;
    span.appendChild(anchor);
    span.appendChild(document.createTextNode(` r${round}`));
    return span;
  }

  function highlightAgentCallouts(container) {
    const human = humanName();
    const escapedHuman = escapeRegExp(human);
    const askRe = /^\s*Ask:(?:\s|$)/i;
    const mentionRe = new RegExp(`\\b${escapedHuman}\\b`, "i");
    const addressRe = new RegExp(`^\\s*@?${escapedHuman}[:,]|@${escapedHuman}\\b`, "i");

    for (const child of Array.from(container.children)) {
      if (child.tagName !== "P") continue;
      const text = child.textContent || "";
      const hasHumanMentionPill = Boolean(child.querySelector(".rt-mention-human"));
      if (askRe.test(text)) {
        child.classList.add("rt-ask-callout");
        const badges = el("span", "inline-flex items-center gap-1 mr-1.5 align-baseline");
        badges.appendChild(
          el(
            "span",
            "px-1.5 py-0.5 rounded bg-amber-500/20 border border-amber-400/40 text-amber-200 text-[10px] font-semibold uppercase tracking-wide",
            "ASK"
          )
        );
        if (mentionRe.test(text) || hasHumanMentionPill) {
          badges.appendChild(
            el(
              "span",
              "px-1.5 py-0.5 rounded bg-emerald-500/20 border border-emerald-400/40 text-emerald-200 text-[10px] font-semibold",
              `for ${human}`
            )
          );
        }
        child.insertBefore(badges, child.firstChild);
      } else if (addressRe.test(text) || hasHumanMentionPill) {
        child.classList.add("rt-human-callout");
      }
    }
  }

  function renderMessageBody(rawText, isHuman, shouldScroll, mentions) {
    const container = el("div", "rt-md text-sm text-slate-100 leading-relaxed break-words");
    if (!window.marked || !window.DOMPurify) {
      container.classList.add("whitespace-pre-wrap");
      container.textContent = String(rawText ?? "");
      renderMentionsInDom(container, mentions);
      renderSeqLinksInDom(container);
      return container;
    }

    const { prepared, mathBlocks } = extractMathAndIsolateAsk(rawText, isHuman);
    const rawHtml = window.marked.parse(prepared, { gfm: true, breaks: true });
    const cleanHtml = window.DOMPurify.sanitize(rawHtml, {
      USE_PROFILES: { html: true },
      FORBID_TAGS: ["style", "iframe", "object", "embed", "form"],
      FORBID_ATTR: ["style"],
    });
    container.innerHTML = cleanHtml;

    for (const anchor of container.querySelectorAll("a")) {
      const href = anchor.getAttribute("href");
      if (!href) continue;
      try {
        const parsed = new URL(href, window.location.href);
        if (parsed.protocol === "http:" || parsed.protocol === "https:" || parsed.protocol === "mailto:") {
          anchor.setAttribute("target", "_blank");
          anchor.setAttribute("rel", "noopener noreferrer");
        } else {
          anchor.removeAttribute("href");
        }
      } catch (_err) {
        anchor.removeAttribute("href");
      }
    }

    renderMathTokens(container, mathBlocks);
    hydrateMermaidBlocks(container, shouldScroll);
    renderMentionsInDom(container, mentions);
    renderSeqLinksInDom(container);
    if (!isHuman) {
      highlightAgentCallouts(container);
    }
    return container;
  }

  function autoResizeComposer() {
    const ta = els.lineInput;
    ta.style.height = "auto";
    const cs = window.getComputedStyle(ta);
    const lineH = parseFloat(cs.lineHeight) || 20;
    const pad = (parseFloat(cs.paddingTop) || 0) + (parseFloat(cs.paddingBottom) || 0);
    const border = (parseFloat(cs.borderTopWidth) || 0) + (parseFloat(cs.borderBottomWidth) || 0);
    const maxH = Math.round(lineH * 20 + pad + border);
    ta.style.height = `${Math.min(ta.scrollHeight, maxH)}px`;
    ta.style.overflowY = ta.scrollHeight > maxH ? "auto" : "hidden";
  }

  function appendEntry(entry) {
    if (state.seenSeqs.has(entry.seq)) return;
    state.seenSeqs.add(entry.seq);
    if (entry.seq > state.lastSeq) state.lastSeq = entry.seq;

    if (!state.sessionKey && (entry.seq === 1 || entry.ts)) {
      initSessionStorage(
        (state.status && state.status.session) || entry.ts || `seq-${entry.seq}`
      );
    }

    if (els.emptyState) {
      els.emptyState.remove();
      els.emptyState = null;
    }

    const shouldScroll = state.initialCatchupDone && (state.autoScroll || isNearBottom());
    const timeText = formatTime(entry.ts);
    const makeTimeSpan = (cls) => {
      const span = el("span", cls, timeText);
      if (entry.ts) span.title = entry.ts;
      return span;
    };
    const isHumanMessage = entry.kind !== "system" && entry.kind !== "pass" && entry.speaker === humanName();
    let entryNode = null;

    if (entry.kind === "system") {
      const row = el(
        "div",
        "flex items-baseline gap-2 px-2.5 py-1 rounded text-xs text-slate-400 bg-slate-900/50 border border-slate-800/70"
      );
      row.appendChild(makeSeqMetaSpan(entry.seq, entry.round, "font-mono text-slate-500 shrink-0"));
      const sysText = el("span", "italic break-words min-w-0 flex-1", entry.text);
      renderSeqLinksInDom(sysText);
      row.appendChild(sysText);
      if (timeText) row.appendChild(makeTimeSpan("font-mono text-[11px] text-slate-600 shrink-0"));
      entryNode = row;
    } else if (entry.kind === "pass") {
      const isHuman = entry.speaker === humanName();
      const speakerCls = isHuman
        ? "bg-emerald-950 text-emerald-300 border-emerald-800"
        : styleForSpeaker(entry.speaker).badge;
      const row = el(
        "div",
        "flex flex-wrap items-center gap-2 px-3 py-1.5 rounded-md bg-slate-900/70 border border-slate-800 text-xs"
      );
      row.appendChild(makeSeqMetaSpan(entry.seq, entry.round, "font-mono text-slate-500"));
      row.appendChild(el("span", `px-1.5 py-0.5 rounded border font-semibold ${speakerCls}`, entry.speaker));
      row.appendChild(el("span", "italic text-slate-400", "passes"));
      if (entry.done) {
        row.appendChild(
          el("span", "px-1.5 py-0.5 rounded bg-emerald-950/80 border border-emerald-800 text-emerald-300 font-medium", "votes done")
        );
      }
      if (entry.text) {
        const passText = el("span", "text-slate-300 break-words", entry.text);
        renderMentionsInDom(passText, entry.mentions);
        renderSeqLinksInDom(passText);
        row.appendChild(passText);
      }
      if (timeText) row.appendChild(makeTimeSpan("ml-auto font-mono text-[11px] text-slate-600"));
      const askMeta = buildAskMetaStrip(entry);
      if (askMeta) {
        askMeta.classList.add("w-full", "mt-0.5");
        row.appendChild(askMeta);
      }
      entryNode = row;
    } else {
      const isHuman = entry.speaker === humanName();
      const style = isHuman
        ? { badge: "bg-emerald-950 text-emerald-300 border-emerald-800", border: "border-l-emerald-500" }
        : styleForSpeaker(entry.speaker);
      const card = el(
        "article",
        `rounded-lg border border-slate-800 border-l-4 ${style.border} bg-slate-900/90 px-3.5 py-2.5 shadow-sm`
      );
      const head = el("div", "flex flex-wrap items-center gap-2 mb-1.5 text-xs");
      head.appendChild(makeSeqMetaSpan(entry.seq, entry.round, "font-mono text-slate-500"));
      head.appendChild(el("span", `px-2 py-0.5 rounded border font-semibold ${style.badge}`, entry.speaker));
      if (entry.done) {
        head.appendChild(
          el("span", "px-1.5 py-0.5 rounded bg-emerald-950/80 border border-emerald-800 text-emerald-300 font-medium", "votes done")
        );
      }
      if (timeText) head.appendChild(makeTimeSpan("ml-auto font-mono text-[11px] text-slate-500"));
      const body = renderMessageBody(entry.text, isHuman, shouldScroll, entry.mentions);
      card.appendChild(head);
      card.appendChild(body);
      const askMeta = buildAskMetaStrip(entry);
      if (askMeta) {
        askMeta.classList.add("mt-2", "pt-1.5", "border-t", "border-slate-800/80");
        card.appendChild(askMeta);
      }
      entryNode = card;
    }

    entryNode.id = String(entry.seq);
    entryNode.dataset.seq = String(entry.seq);
    if (isHumanMessage) {
      entryNode.dataset.bookmark = "true";
      els.transcript.appendChild(entryNode);
      const nextId = `sec-${entry.seq}`;
      ensureSection(nextId, "");
      state.currentSectionId = nextId;
    } else {
      if (!state.currentSectionId) {
        ensureSection("sec-0", "Opening messages");
        state.currentSectionId = "sec-0";
      }
      const section = state.sections.get(state.currentSectionId);
      section.body.appendChild(entryNode);
      section.count += 1;
      section.toggleBtn.classList.remove("hidden");
      section.toggleBtn.classList.add("flex");
      applySectionCollapsed(section, state.collapsedSections.has(section.id));
      updateToggleAllSectionsBtn();
    }

    if (state.initialCatchupDone) {
      if (shouldScroll) {
        scrollToBottom(false);
        saveReadingPositionNow();
      } else {
        els.jumpLatestBtn.classList.remove("hidden");
      }
    }
  }

  function buildAskMetaStrip(entry) {
    const asks = Array.isArray(entry.asks) ? entry.asks : [];
    const closes = Array.isArray(entry.closes) ? entry.closes : [];
    const tasks = Array.isArray(entry.tasks) ? entry.tasks : [];
    const taskUpdates = Array.isArray(entry.task_updates) ? entry.task_updates : [];
    if (!asks.length && !closes.length && !tasks.length && !taskUpdates.length) return null;
    const strip = el("div", "flex flex-wrap items-center gap-2 text-[11px] text-slate-400");
    if (asks.length) {
      strip.appendChild(
        el(
          "span",
          "px-1.5 py-0.5 rounded bg-amber-950/70 border border-amber-700/70 text-amber-200 font-medium",
          `asks: ${asks.join(" · ")}`
        )
      );
    }
    if (closes.length) {
      strip.appendChild(
        el(
          "span",
          "px-1.5 py-0.5 rounded bg-emerald-950/60 border border-emerald-800/70 text-emerald-300 font-mono",
          `strikes: ${closes.join(", ")}`
        )
      );
    }
    for (const t of tasks) {
      if (!t || !t.title) continue;
      let taken = "";
      if (t.claim) taken = t.heads_down ? " (claimed heads-down)" : " (claimed)";
      strip.appendChild(
        el(
          "span",
          "px-1.5 py-0.5 rounded bg-indigo-950/70 border border-indigo-700/70 text-indigo-200 font-medium",
          `opens ${t.id ?? "task"}: ${t.title}${taken}`
        )
      );
    }
    for (const u of taskUpdates) {
      if (!u || !u.id) continue;
      const bits = [];
      if (u.claim) bits.push("claimed");
      if (u.release) bits.push("released");
      if (u.status) bits.push(u.status);
      if (u.heads_down) bits.push("heads-down");
      if (!bits.length) continue;
      strip.appendChild(
        el(
          "span",
          "px-1.5 py-0.5 rounded bg-sky-950/70 border border-sky-800/70 text-sky-200 font-mono",
          `${u.id}: ${bits.join(" ")}`
        )
      );
    }
    return strip;
  }

  function showReply(ok, text, sourceLine) {
    els.repliesBar.classList.remove("hidden");
    const row = el(
      "div",
      ok ? "text-emerald-300 flex items-baseline gap-2" : "text-rose-400 flex items-baseline gap-2"
    );
    if (sourceLine) {
      row.appendChild(el("span", "text-slate-500 shrink-0", sourceLine));
    }
    row.appendChild(el("span", "break-words whitespace-pre-wrap", `» ${text}`));
    els.repliesBar.appendChild(row);
    while (els.repliesBar.children.length > 8) {
      els.repliesBar.removeChild(els.repliesBar.firstChild);
    }
    els.repliesBar.scrollTop = els.repliesBar.scrollHeight;
  }

  function renderStatus(s) {
    if (!s) return;
    state.status = s;
    if (s.session && state.sessionKey !== s.session) {
      initSessionStorage(s.session);
      state.lastStateName = null;
      state.seenAskIds = null;
    } else if (state.outbox.length) {
      renderOutbox();
    }
    const stateName = s.state || "unknown";
    const badgeCls = STATE_BADGE_CLASSES[stateName] || STATE_BADGE_CLASSES.lobby;
    els.stateBadge.className = `inline-flex items-center rounded-md px-2 py-0.5 text-xs font-medium uppercase tracking-wide border ${badgeCls}`;
    els.stateBadge.textContent = stateName;
    els.roundBadge.textContent = `round ${s.round ?? 0}`;

    if (s.holder) {
      const until = s.deadline ? ` until ${formatTime(s.deadline)}` : "";
      els.holderBadge.textContent = `token: ${s.holder}${until}`;
      els.holderBadge.classList.remove("hidden");
    } else {
      els.holderBadge.classList.add("hidden");
    }

    els.pausePendingBadge.classList.toggle("hidden", !s.pause_pending);
    if (s.queued > 0) {
      els.queuedBadge.textContent = `${s.queued} queued`;
      els.queuedBadge.classList.remove("hidden");
    } else {
      els.queuedBadge.classList.add("hidden");
    }

    if (stateName === "paused" && s.pause_reason) {
      els.pauseReasonText.textContent = `(${s.pause_reason})`;
      els.pauseReasonText.classList.remove("hidden");
    } else {
      els.pauseReasonText.classList.add("hidden");
    }

    if (els.restartVoteBadge) {
      if (s.restart && typeof s.restart === "object") {
        const accepted = Array.isArray(s.restart.accepted) ? s.restart.accepted.length : 0;
        const waiting = Array.isArray(s.restart.waiting) ? s.restart.waiting.length : 0;
        const by = s.restart.by || "agent";
        els.restartVoteBadge.textContent = `restart vote: ${accepted}/${accepted + waiting} (by ${by})`;
        els.restartVoteBadge.classList.remove("hidden");
      } else {
        els.restartVoteBadge.classList.add("hidden");
      }
    }

    const isEnded = stateName === "ended";
    if (els.lineInput) {
      if (stateName === "lobby") {
        els.lineInput.placeholder =
          "Send a message to start the session (Enter to send, Shift+Enter for newline)...";
      } else if (stateName === "paused") {
        els.lineInput.placeholder =
          "Session paused — send a message to resume (Enter to send, Shift+Enter for newline)...";
      } else if (isEnded) {
        els.lineInput.placeholder = "Session ended.";
      } else {
        els.lineInput.placeholder =
          "Type a message or /command (Enter to send, Shift+Enter for newline)...";
      }
    }

    els.btnPause.disabled = stateName !== "running" || Boolean(s.pause_pending);
    els.btnSkip.disabled = !s.holder || isEnded;
    els.btnEnd.disabled = isEnded;
    if (isEnded) els.endConfirmBox.classList.add("hidden");
    els.btnRestart.disabled = !state.connected;

    syncTasksFromStatus(s);
    renderRoster(s);
    syncAsksFromStatus(s);
    syncAlertsFromStatus(s, stateName);
    syncLimits(s.limits || {});
  }

  function formatLeaseRemaining(isoTs) {
    if (!isoTs) return "";
    const untilMs = Date.parse(isoTs);
    if (!Number.isFinite(untilMs)) return "";
    const diffMs = untilMs - Date.now();
    if (diffMs <= 0) return "expired";
    const totalMin = Math.floor(diffMs / 60000);
    if (totalMin < 1) return "<1m left";
    const hours = Math.floor(totalMin / 60);
    const mins = totalMin % 60;
    return hours > 0 ? `${hours}h ${mins}m left` : `${totalMin}m left`;
  }

  function taskStatusDisplay(task) {
    const status = task.status || "open";
    if (status === "pushed") {
      return { label: "pushed", cls: "bg-emerald-950/80 border-emerald-700/70 text-emerald-200" };
    }
    if (status === "claimed") {
      return { label: "claimed", cls: "bg-indigo-950/80 border-indigo-700/70 text-indigo-200" };
    }
    if (status === "merged") {
      return { label: "merged", cls: "bg-emerald-950/40 border-emerald-800/60 text-emerald-300" };
    }
    if (status === "cancelled") {
      return { label: "cancelled", cls: "bg-slate-800 border-slate-700 text-slate-400" };
    }
    if (task.runnable) {
      return { label: "ready", cls: "bg-sky-950/80 border-sky-700/70 text-sky-200" };
    }
    return { label: "blocked", cls: "bg-amber-950/80 border-amber-700/70 text-amber-200" };
  }

  function createTaskListItem(task) {
    const isFinished = task.status === "merged" || task.status === "cancelled";
    const li = el(
      "li",
      isFinished
        ? "rounded-md border border-slate-800/80 bg-slate-950/40 px-2.5 py-2 space-y-1.5 opacity-75"
        : "rounded-md border border-slate-800 bg-slate-950/70 px-2.5 py-2 space-y-1.5"
    );
    li.dataset.taskId = task.id;
    li.dataset.taskStatus = task.status;

    const top = el("div", "flex flex-wrap items-center gap-1.5");
    top.appendChild(
      el(
        "span",
        "px-1.5 py-0.5 rounded bg-slate-800 border border-slate-700 text-slate-200 text-[10px] font-mono font-semibold shrink-0",
        task.id
      )
    );
    const badgeInfo = taskStatusDisplay(task);
    const statusBadge = el(
      "span",
      `px-1.5 py-0.5 rounded border text-[10px] font-medium shrink-0 ${badgeInfo.cls}`,
      badgeInfo.label
    );
    statusBadge.dataset.taskBadge = badgeInfo.label;
    top.appendChild(statusBadge);

    if (task.heads_down_until) {
      const rem = formatLeaseRemaining(task.heads_down_until);
      if (rem) {
        const leaseBadge = el(
          "span",
          "ml-auto px-1.5 py-0.5 rounded bg-cyan-950/80 border border-cyan-700/70 text-cyan-200 text-[10px] font-mono",
          `heads-down · ${rem}`
        );
        leaseBadge.dataset.taskLease = "true";
        leaseBadge.title = `Lease until ${formatTime(task.heads_down_until)}`;
        top.appendChild(leaseBadge);
      }
    }
    li.appendChild(top);

    const titleCls =
      task.status === "cancelled"
        ? "break-words line-through text-slate-400"
        : task.status === "merged"
          ? "break-words text-slate-300"
          : "break-words text-slate-100 font-medium";
    li.appendChild(el("p", titleCls, task.title));

    const metaParts = [];
    if (task.claimed_by) {
      metaParts.push(`claimed by ${task.claimed_by}`);
    } else if (task.by) {
      metaParts.push(`opened by ${task.by}`);
    }
    metaParts.push(`#${task.seq}`);
    const metaRow = el("div", "flex flex-wrap items-center gap-1.5 text-[11px] font-mono text-slate-400");
    metaRow.appendChild(el("span", "", metaParts.join(" · ")));
    if (task.branch) {
      metaRow.appendChild(
        el("span", "px-1.5 py-0.5 rounded bg-slate-900 border border-slate-700 text-slate-300", task.branch)
      );
    }
    li.appendChild(metaRow);

    if (Array.isArray(task.needs) && task.needs.length) {
      li.appendChild(
        el("div", "text-[11px] font-mono text-amber-300/90", `needs: ${task.needs.join(", ")}`)
      );
    }

    if (Array.isArray(task.owns) && task.owns.length) {
      const ownsWrap = el("div", "flex flex-wrap items-center gap-1 pt-0.5");
      ownsWrap.appendChild(el("span", "text-[10px] font-mono text-slate-500 mr-0.5", "owns:"));
      for (const path of task.owns) {
        ownsWrap.appendChild(
          el("span", "px-1 py-0.5 rounded bg-slate-900/90 border border-slate-800 text-slate-300 text-[10px] font-mono", path)
        );
      }
      li.appendChild(ownsWrap);
    }
    return li;
  }

  function renderTasksDrawer() {
    els.tasksActiveList.replaceChildren();
    if (!state.tasksActive.length) {
      els.tasksActiveList.appendChild(el("li", "text-slate-500 italic", "No active tasks."));
    } else {
      for (const task of state.tasksActive) {
        els.tasksActiveList.appendChild(createTaskListItem(task));
      }
    }

    if (!state.tasksShowFinished) {
      els.tasksFinishedSection.classList.add("hidden");
      return;
    }

    els.tasksFinishedSection.classList.remove("hidden");
    els.tasksFinishedList.replaceChildren();
    const finished = state.tasksAll.filter(
      (t) => t.status === "merged" || t.status === "cancelled"
    );
    if (!finished.length) {
      els.tasksFinishedList.appendChild(
        el("li", "text-slate-500 italic", "No finished tasks yet.")
      );
      return;
    }
    for (const task of finished) {
      els.tasksFinishedList.appendChild(createTaskListItem(task));
    }
  }

  async function fetchAllTasks() {
    try {
      const resp = await fetch("/human/tasks?all=1");
      if (!resp.ok) return;
      const data = await resp.json();
      state.tasksAll = Array.isArray(data.tasks) ? data.tasks : [];
      renderTasksDrawer();
    } catch (_err) {
      // Follow loop reports disconnects.
    }
  }

  function syncTasksFromStatus(s) {
    const active = Array.isArray(s.tasks) ? s.tasks : [];
    const sig = active
      .map((t) => `${t.id}:${t.status}:${t.claimed_by || ""}:${t.branch || ""}:${t.runnable}:${t.heads_down_until || ""}`)
      .join("|");
    state.tasksActive = active;
    const hasActive = active.length > 0;
    els.tasksBadge.textContent = String(active.length);
    els.tasksBadge.classList.toggle("hidden", !hasActive);
    els.tasksBadge.classList.toggle("inline-flex", hasActive);
    els.tasksActiveCount.textContent = `${active.length} active`;
    renderTasksDrawer();
    if (sig !== state.tasksActiveSig) {
      state.tasksActiveSig = sig;
      if (isSidebarSectionExpanded("tasks") && state.tasksShowFinished) {
        fetchAllTasks();
      }
    }
  }

  function loadSidebarPrefs() {
    const rawOpen = storageGet(SIDEBAR_OPEN_KEY);
    state.sidebarOpen = rawOpen !== "false";
    state.collapsedSidebarSections.clear();
    const rawCollapsed = storageGet(SIDEBAR_COLLAPSED_KEY);
    if (!rawCollapsed) return;
    try {
      const parsed = JSON.parse(rawCollapsed);
      if (Array.isArray(parsed)) {
        for (const name of parsed) {
          if (SIDEBAR_SECTIONS.includes(name)) {
            state.collapsedSidebarSections.add(name);
          }
        }
      }
    } catch (err) {
      console.warn("Ignoring unreadable sidebar sections cache", err);
    }
  }

  function saveSidebarPrefs() {
    storageSet(SIDEBAR_OPEN_KEY, state.sidebarOpen ? "true" : "false");
    storageSet(
      SIDEBAR_COLLAPSED_KEY,
      JSON.stringify(Array.from(state.collapsedSidebarSections))
    );
  }

  function isSidebarSectionExpanded(name) {
    return state.sidebarOpen && !state.collapsedSidebarSections.has(name);
  }

  function applySidebarState() {
    if (els.settingsPanel) {
      els.settingsPanel.classList.toggle("hidden", !state.sidebarOpen);
    }
    if (els.toggleSettingsBtn) {
      els.toggleSettingsBtn.setAttribute("aria-expanded", String(state.sidebarOpen));
    }
    for (const name of SIDEBAR_SECTIONS) {
      const collapsed = state.collapsedSidebarSections.has(name);
      const body = els.settingsPanel?.querySelector(`[data-sidebar-body="${name}"]`);
      const btn = els.settingsPanel?.querySelector(`[data-sidebar-toggle="${name}"]`);
      const chevron = els.settingsPanel?.querySelector(`[data-sidebar-chevron="${name}"]`);
      if (body) body.classList.toggle("hidden", collapsed);
      if (btn) btn.setAttribute("aria-expanded", collapsed ? "false" : "true");
      if (chevron) chevron.textContent = collapsed ? "▸" : "▾";
    }
    if (els.toggleTasksBtn) {
      els.toggleTasksBtn.setAttribute("aria-expanded", String(isSidebarSectionExpanded("tasks")));
    }
    if (els.toggleAsksBtn) {
      els.toggleAsksBtn.setAttribute("aria-expanded", String(isSidebarSectionExpanded("asks")));
    }
  }

  function setSidebarOpen(open) {
    state.sidebarOpen = Boolean(open);
    saveSidebarPrefs();
    applySidebarState();
    if (isSidebarSectionExpanded("tasks") && state.tasksShowFinished) {
      fetchAllTasks();
    }
    if (isSidebarSectionExpanded("asks") && state.asksShowClosed) {
      fetchAllAsks();
    }
  }

  function setSidebarSectionCollapsed(name, collapsed) {
    if (!SIDEBAR_SECTIONS.includes(name)) return;
    if (collapsed) {
      state.collapsedSidebarSections.add(name);
    } else {
      state.collapsedSidebarSections.delete(name);
    }
    saveSidebarPrefs();
    applySidebarState();
    if (!collapsed && state.sidebarOpen) {
      if (name === "tasks" && state.tasksShowFinished) {
        fetchAllTasks();
      } else if (name === "asks" && state.asksShowClosed) {
        fetchAllAsks();
      }
    }
  }

  function toggleSidebarSectionFromHeader(name) {
    if (!state.sidebarOpen || state.collapsedSidebarSections.has(name)) {
      state.sidebarOpen = true;
      state.collapsedSidebarSections.delete(name);
      saveSidebarPrefs();
      applySidebarState();
      if (name === "tasks" && state.tasksShowFinished) {
        fetchAllTasks();
      } else if (name === "asks" && state.asksShowClosed) {
        fetchAllAsks();
      }
      const sectionEl = document.getElementById(`sidebar-section-${name}`);
      if (sectionEl && typeof sectionEl.scrollIntoView === "function") {
        sectionEl.scrollIntoView({ block: "nearest" });
      }
    } else {
      setSidebarSectionCollapsed(name, true);
    }
  }

  function createAskListItem(ask, isClosed, isEnded) {
    const li = el(
      "li",
      isClosed
        ? "rounded-md border border-slate-800/80 bg-slate-950/40 px-2.5 py-2 opacity-75"
        : "rounded-md border border-slate-800 bg-slate-950/70 px-2.5 py-2"
    );
    li.dataset.askId = ask.id;
    li.dataset.askStatus = isClosed ? "closed" : "open";

    const row = el("label", "flex items-start gap-2 cursor-pointer");
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.checked = isClosed;
    checkbox.disabled = isEnded;
    checkbox.title = isClosed ? `Reopen ${ask.id}` : `Mark ${ask.id} done`;
    checkbox.className = "mt-0.5 rounded border-slate-600 bg-slate-950 text-indigo-500 cursor-pointer shrink-0";
    checkbox.addEventListener("change", async () => {
      checkbox.disabled = true;
      const cmd = isClosed ? `/reopen ${ask.id}` : `/done ${ask.id}`;
      await sendLine(cmd);
      if (state.asksShowClosed) {
        await fetchAllAsks();
      }
    });

    const content = el("div", "min-w-0 flex-1 space-y-1");
    const head = el("div", "flex items-baseline gap-1.5 flex-wrap");
    head.appendChild(
      el(
        "span",
        isClosed
          ? "px-1.5 py-0.5 rounded bg-slate-800 border border-slate-700 text-slate-400 text-[10px] font-mono font-semibold shrink-0"
          : "px-1.5 py-0.5 rounded bg-amber-950/80 border border-amber-700/70 text-amber-200 text-[10px] font-mono font-semibold shrink-0",
        ask.id
      )
    );
    head.appendChild(
      el(
        "span",
        isClosed ? "break-words line-through text-slate-400" : "break-words text-slate-100",
        ask.text
      )
    );

    const metaParts = [`by ${ask.by}`, `#${ask.seq}`];
    if (isClosed && ask.closed_by) {
      metaParts.push(`done by ${ask.closed_by}`);
      const closedTime = formatTime(ask.closed_at);
      if (closedTime) metaParts.push(closedTime);
    } else {
      const openTime = formatTime(ask.created_at);
      if (openTime) metaParts.push(openTime);
    }
    content.appendChild(head);
    content.appendChild(el("div", "text-[11px] font-mono text-slate-500", metaParts.join(" · ")));

    row.appendChild(checkbox);
    row.appendChild(content);
    li.appendChild(row);
    return li;
  }

  function renderAsksDrawer() {
    const isEnded = Boolean(state.status && state.status.state === "ended");
    els.asksOpenList.replaceChildren();
    if (!state.asksOpen.length) {
      els.asksOpenList.appendChild(el("li", "text-slate-500 italic", "No open asks."));
    } else {
      for (const ask of state.asksOpen) {
        els.asksOpenList.appendChild(createAskListItem(ask, false, isEnded));
      }
    }

    if (!state.asksShowClosed) {
      els.asksClosedSection.classList.add("hidden");
      return;
    }

    els.asksClosedSection.classList.remove("hidden");
    els.asksClosedList.replaceChildren();
    const closedAsks = state.asksAll.filter((a) => a.status !== "open");
    if (!closedAsks.length) {
      els.asksClosedList.appendChild(el("li", "text-slate-500 italic", "No completed asks yet."));
      return;
    }
    for (const ask of closedAsks) {
      els.asksClosedList.appendChild(createAskListItem(ask, true, isEnded));
    }
  }

  async function fetchAllAsks() {
    try {
      const resp = await fetch("/human/asks?all=1");
      if (!resp.ok) return;
      const data = await resp.json();
      state.asksAll = Array.isArray(data.asks) ? data.asks : [];
      renderAsksDrawer();
    } catch (_err) {
      // Follow loop reports disconnects.
    }
  }

  function syncAsksFromStatus(s) {
    const openAsks = Array.isArray(s.asks) ? s.asks : [];
    const sig = openAsks.map((a) => `${a.id}:${a.status}:${a.text}`).join("|");
    state.asksOpen = openAsks;
    const hasOpen = openAsks.length > 0;
    els.asksBadge.textContent = String(openAsks.length);
    els.asksBadge.classList.toggle("hidden", !hasOpen);
    els.asksBadge.classList.toggle("inline-flex", hasOpen);
    els.asksOpenCount.textContent = `${openAsks.length} open`;
    renderAsksDrawer();
    if (sig !== state.asksOpenSig) {
      state.asksOpenSig = sig;
      if (isSidebarSectionExpanded("asks") && state.asksShowClosed) {
        fetchAllAsks();
      }
    }
  }

  // The chime and desktop notification for the two moments the table waits on someone who
  // is not looking at the page: the session entering `paused`, and an ask opening. Jim asked
  // for it in his grab bag, and a lease that lapsed during an idle pause cost the table
  // hours on 2026-12-03 because no screen said the session had stopped.
  function loadAlertPrefs() {
    const raw = storageGet(ALERT_PREF_KEY);
    if (!raw) return;
    try {
      const saved = JSON.parse(raw);
      if (!saved || typeof saved !== "object") return;
      state.alerts.chime = saved.chime !== false;
      state.alerts.notify = saved.notify === true;
    } catch (_err) {
      // A corrupt preference falls back to the defaults.
    }
  }

  function saveAlertPrefs() {
    storageSet(ALERT_PREF_KEY, JSON.stringify(state.alerts));
  }

  function notifyPermission() {
    if (typeof window.Notification === "undefined") return "unsupported";
    return window.Notification.permission || "default";
  }

  function applyAlertPrefs() {
    if (!els.alertsChime || !els.alertsNotify) return;
    els.alertsChime.checked = state.alerts.chime;
    els.alertsNotify.checked = state.alerts.notify;
    if (!els.alertsNotifyNote) return;
    const permission = notifyPermission();
    if (permission === "unsupported") {
      els.alertsNotifyNote.textContent = "This browser has no desktop notifications.";
    } else if (state.alerts.notify) {
      els.alertsNotifyNote.textContent = "The browser allows notifications from this page.";
    } else if (permission === "denied") {
      els.alertsNotifyNote.textContent = "Blocked in the browser's site settings for this page.";
    } else {
      els.alertsNotifyNote.textContent = "Turns on once you answer the browser's permission prompt.";
    }
  }

  let alertAudioCtx = null;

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
    if (!state.alerts.chime) return;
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
    if (!state.alerts.notify || notifyPermission() !== "granted") return;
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

  // Raises an alert on the edge into `paused`, and for ask ids not seen open since the last
  // status. Both baselines start unset, so the first status after a load or a session change
  // records what is already true instead of chiming for it; an ask that is closed and then
  // reopened counts as new, because closing drops it from the baseline.
  function syncAlertsFromStatus(s, stateName) {
    const previous = state.lastStateName;
    state.lastStateName = stateName;
    if (previous !== null && previous !== "paused" && stateName === "paused") {
      raiseAlert("Round table paused", s.pause_reason || "The session is paused.", CHIME_PAUSE);
    }
    const openAsks = Array.isArray(s.asks) ? s.asks : [];
    const openIds = new Set(openAsks.map((a) => a.id));
    const seen = state.seenAskIds;
    if (seen) {
      const fresh = openAsks.filter((a) => !seen.has(a.id));
      if (fresh.length > 0) {
        const title = fresh.length === 1 ? `New ask ${fresh[0].id}` : `${fresh.length} new asks`;
        const body = fresh.map((a) => `${a.id}: ${a.text}`).join("\n");
        raiseAlert(title, body, CHIME_ASK);
      }
    }
    state.seenAskIds = openIds;
  }

  // A seat's badge is the first state the hub knows the seat is in, in the order a reader
  // would trust it. Only `quiet` is inferred, from how long the seat has been silent while
  // the rotation still expects it; every other label is a fact the hub holds. The page used
  // to infer `stale` from the call time alone, so a heads-down or skipped seat read as dead
  // (docs/notes/meta-log.md row 30).
  function seatBadge(seat, s, nowMs, quietAfterMs) {
    const lastSeen = typeof seat.last_seen === "string" ? formatTime(seat.last_seen) : "never";
    const lastSeenMs = typeof seat.last_seen === "string" ? Date.parse(seat.last_seen) : NaN;
    const headsDownMs =
      typeof seat.heads_down_until === "string" ? Date.parse(seat.heads_down_until) : NaN;
    if (seat.claimed !== true) {
      return {
        label: "vacant",
        cls: "bg-slate-800/90 border-slate-600 text-slate-400",
        title: "Seat is vacant — waiting for agent to join",
        dim: true,
      };
    }
    if (seat.name === s.holder) {
      return {
        label: "your turn",
        cls: "bg-indigo-950/70 border-indigo-700/70 text-indigo-200",
        title: `Holds the token${s.deadline ? `, turn ends ${formatTime(s.deadline)}` : ""}`,
        dim: false,
      };
    }
    if (seat.leaving) {
      return {
        label: "leaving",
        cls: "bg-amber-950/80 border-amber-700/70 text-amber-300",
        title: `Asked to leave; the seat is removed at the next boundary. Last call ${lastSeen}`,
        dim: true,
      };
    }
    if (Number.isFinite(headsDownMs) && headsDownMs > nowMs) {
      return {
        label: "heads down",
        cls: "bg-cyan-950/70 border-cyan-700/70 text-cyan-200",
        title: `Working elsewhere; back in rotation after ${formatTime(seat.heads_down_until)}`,
        dim: true,
      };
    }
    if (seat.timed_out) {
      return {
        label: "skipped",
        cls: "bg-amber-950/80 border-amber-700/70 text-amber-300",
        title: "Missed too many turns in a row; passed over until it asks for a turn",
        dim: true,
      };
    }
    if (Number.isFinite(lastSeenMs) && nowMs - lastSeenMs > quietAfterMs) {
      return {
        label: "quiet",
        cls: "bg-amber-950/80 border-amber-700/70 text-amber-300",
        title: `No call since ${lastSeen}, over 2x wait_hold_s ago; the rotation still expects it`,
        dim: true,
      };
    }
    return {
      label: "waiting",
      cls: "bg-emerald-950/70 border-emerald-800/80 text-emerald-300",
      title: `Last call ${lastSeen}`,
      dim: false,
    };
  }

  function renderRoster(s) {
    const roster = s.roster || [];
    const waitHoldS = Number(s.limits && s.limits.wait_hold_s) || 150;
    const quietAfterMs = waitHoldS * 2 * 1000;
    const nowMs = Date.now();
    els.rosterCount.textContent = String(roster.length);
    els.rosterList.replaceChildren();
    if (!roster.length) {
      els.rosterList.appendChild(el("li", "text-slate-500 italic", "No agents have joined."));
      return;
    }
    roster.forEach((seat, idx) => {
      const isHolder = seat.name === s.holder;
      const hasClaimInfo = typeof seat.claimed === "boolean";
      const badge = hasClaimInfo ? seatBadge(seat, s, nowMs, quietAfterMs) : null;
      let cardStyle = "border-slate-800 bg-slate-950/60";
      if (isHolder) {
        cardStyle = "border-indigo-500/70 bg-indigo-950/30";
      } else if (badge && badge.label === "vacant") {
        cardStyle = "border-dashed border-slate-700 bg-slate-950/35 opacity-75";
      } else if (badge && badge.dim) {
        cardStyle = "border-slate-800 bg-slate-950/40 opacity-65";
      }
      const item = el("li", `rounded-md border px-2.5 py-2 ${cardStyle}`);
      const top = el("div", "flex flex-wrap items-center gap-1.5");
      top.appendChild(el("span", "font-mono text-slate-500", `${idx + 1}.`));
      top.appendChild(el("span", "font-semibold text-slate-100", seat.name));

      if (badge) {
        const chip = el(
          "span",
          `${isHolder ? "" : "ml-auto "}px-1.5 py-0.5 rounded border text-[10px] font-medium ${badge.cls}`,
          badge.label
        );
        chip.dataset.seatState = badge.label;
        chip.title = badge.title;
        if (isHolder) {
          top.appendChild(
            el("span", "ml-auto px-1.5 py-0.5 rounded bg-indigo-600/30 border border-indigo-500/40 text-indigo-200 text-[10px] font-medium", "holds token")
          );
          top.appendChild(chip);
        } else {
          top.appendChild(chip);
        }
      } else if (isHolder) {
        top.appendChild(
          el("span", "ml-auto px-1.5 py-0.5 rounded bg-indigo-600/30 border border-indigo-500/40 text-indigo-200 text-[10px] font-medium", "holds token")
        );
      }

      const activeLease = state.tasksActive.find(
        (t) => t.claimed_by === seat.name && t.heads_down_until
      );
      if (activeLease) {
        const rem = formatLeaseRemaining(activeLease.heads_down_until);
        if (rem) {
          top.appendChild(
            el(
              "span",
              "px-1.5 py-0.5 rounded bg-cyan-950/80 border border-cyan-700/70 text-cyan-200 text-[10px] font-mono",
              `heads-down ${activeLease.id} · ${rem}`
            )
          );
        }
      }
      // A seat outside the rotation for a reason the badge already names needs no second chip;
      // the one left is a seat that has joined but waits for the next round to take turns.
      if (badge && badge.label === "waiting" && !seat.in_rotation) {
        top.appendChild(
          el("span", "px-1.5 py-0.5 rounded bg-slate-800 border border-slate-700 text-slate-300 text-[10px]", "joins next round")
        );
      }
      item.appendChild(top);
      if (seat.description) {
        item.appendChild(el("p", "mt-1 text-slate-400 break-words", seat.description));
      }
      els.rosterList.appendChild(item);
    });
  }

  function limitMetadata(name, fallbackVal) {
    const raw = state.meta && state.meta.limits ? state.meta.limits[name] : null;
    const defVal = raw && raw.default !== undefined ? raw.default : fallbackVal;
    const inferredType = typeof defVal === "boolean" ? "bool" : "int";
    return {
      value: raw && raw.value !== undefined ? raw.value : fallbackVal,
      default: defVal,
      help: raw && raw.help ? raw.help : "",
      runtime: raw && raw.runtime !== undefined ? Boolean(raw.runtime) : name !== "max_seats",
      type: raw && raw.type ? raw.type : inferredType,
      minimum: raw && raw.minimum !== undefined ? raw.minimum : 0,
    };
  }

  function renderLimits() {
    const statusLimits = (state.status && state.status.limits) || {};
    const metaLimits = (state.meta && state.meta.limits) || {};
    const names = Object.keys(metaLimits).length ? Object.keys(metaLimits) : Object.keys(statusLimits);
    els.limitsList.replaceChildren();
    if (!names.length) {
      els.limitsList.appendChild(el("p", "text-slate-500 italic", "No limit metadata available."));
      return;
    }
    state.limitsRendered = true;

    for (const name of names) {
      const info = limitMetadata(name, statusLimits[name]);
      const currentVal = statusLimits[name] !== undefined ? statusLimits[name] : info.value;
      const isEnded = state.status && state.status.state === "ended";
      const editable = info.runtime && !isEnded;

      const card = el("div", "rounded-md border border-slate-800 bg-slate-950/60 p-2.5 space-y-1.5");
      card.dataset.limitCard = name;

      const header = el("div", "flex items-center justify-between gap-2");
      header.appendChild(el("span", "font-mono font-medium text-slate-200", name));
      if (!info.runtime) {
        header.appendChild(
          el("span", "px-1.5 py-0.5 rounded bg-slate-800 border border-slate-700 text-[10px] text-slate-400", "fixed at start")
        );
      } else {
        header.appendChild(el("span", "text-[10px] text-slate-500", `default: ${info.default}`));
      }
      card.appendChild(header);

      if (info.help) {
        card.appendChild(el("p", "text-[11px] text-slate-400 leading-snug", info.help));
      }

      if (info.type === "bool") {
        const label = el("label", "inline-flex items-center gap-2 pt-0.5 cursor-pointer");
        const checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        checkbox.checked = Boolean(currentVal);
        checkbox.disabled = !editable;
        checkbox.dataset.limitInput = name;
        checkbox.className = "h-4 w-4 rounded border-slate-600 bg-slate-900 text-indigo-500 focus:ring-indigo-500 disabled:opacity-50";
        const statusSpan = el("span", "text-xs text-slate-300", checkbox.checked ? "on" : "off");
        statusSpan.dataset.limitBoolLabel = name;
        checkbox.addEventListener("change", async () => {
          const next = checkbox.checked ? "on" : "off";
          statusSpan.textContent = next;
          await sendLine(`/set ${name} ${next}`);
        });
        label.appendChild(checkbox);
        label.appendChild(statusSpan);
        card.appendChild(label);
      } else {
        const form = el("form", "flex items-center gap-1.5 pt-0.5");
        const input = document.createElement("input");
        input.type = "number";
        input.value = currentVal !== undefined ? String(currentVal) : "";
        input.min = String(info.minimum);
        input.step = "1";
        input.disabled = !editable;
        input.dataset.limitInput = name;
        input.className = "w-24 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-xs font-mono text-slate-100 focus:border-indigo-500 focus:outline-none disabled:opacity-50";
        const btn = el(
          "button",
          "rounded border border-slate-700 bg-slate-800 hover:bg-slate-700 disabled:opacity-40 px-2 py-1 text-xs text-slate-200 cursor-pointer",
          "Apply"
        );
        btn.type = "submit";
        btn.disabled = !editable;
        btn.dataset.limitApply = name;
        form.addEventListener("submit", async (e) => {
          e.preventDefault();
          await sendLine(`/set ${name} ${input.value}`);
        });
        form.appendChild(input);
        form.appendChild(btn);
        card.appendChild(form);
      }

      els.limitsList.appendChild(card);
    }
  }

  function syncLimits(statusLimits) {
    if (!state.limitsRendered) {
      renderLimits();
      return;
    }
    const isEnded = state.status && state.status.state === "ended";
    for (const [name, value] of Object.entries(statusLimits)) {
      const input = els.limitsList.querySelector(`[data-limit-input="${CSS.escape(name)}"]`);
      if (!input) continue;
      const info = limitMetadata(name, value);
      const editable = info.runtime && !isEnded;
      input.disabled = !editable;
      const applyBtn = els.limitsList.querySelector(`[data-limit-apply="${CSS.escape(name)}"]`);
      if (applyBtn) applyBtn.disabled = !editable;

      if (input.type === "checkbox") {
        input.checked = Boolean(value);
        const boolLabel = els.limitsList.querySelector(`[data-limit-bool-label="${CSS.escape(name)}"]`);
        if (boolLabel) boolLabel.textContent = input.checked ? "on" : "off";
      } else if (document.activeElement !== input) {
        input.value = String(value);
      }
    }
  }

  async function refreshStatus() {
    try {
      const resp = await fetch("/status");
      if (!resp.ok) return;
      renderStatus(await resp.json());
    } catch (_err) {
      // Follow loop handles disconnect reporting.
    }
  }

  async function sendLine(line) {
    const trimmed = line.trim();
    if (!trimmed) return;
    const isSlash = trimmed.startsWith("/");
    const isRestart = trimmed.toLowerCase() === "/restart";
    if (!isSlash) {
      loadOutbox();
    }
    if (!isSlash && (!state.connected || state.outbox.length > 0 || state.flushingOutbox)) {
      enqueueOutbox(trimmed);
      if (!state.connected) {
        showReply(true, "Offline — queued message to send after reconnect.", "queued");
        return;
      }
      await flushOutbox(true);
      return;
    }
    if (isSlash && !isRestart && !state.connected) {
      showReply(
        false,
        "Hub unreachable; slash commands are not queued — retry once reconnected.",
        trimmed.split(" ")[0]
      );
      if (els.lineInput.value === "") {
        els.lineInput.value = trimmed;
        autoResizeComposer();
      }
      return;
    }
    try {
      const resp = await fetch("/human/line", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ line: trimmed }),
      });
      const data = await parseHumanLineResponse(resp);
      showReply(Boolean(data.ok), data.text || "", isSlash ? trimmed.split(" ")[0] : "msg");
      if (!isRestart || !data.ok) {
        await refreshStatus();
      }
    } catch (_err) {
      if (isRestart) {
        showReply(true, "Restart requested; reconnecting...", "/restart");
      } else if (isSlash) {
        showReply(
          false,
          "Hub unreachable; slash commands are not queued — retry once reconnected.",
          trimmed.split(" ")[0]
        );
        if (els.lineInput.value === "") {
          els.lineInput.value = trimmed;
          autoResizeComposer();
        }
      } else {
        enqueueOutbox(trimmed);
        state.outboxRetryAfter = Date.now() + 5000;
        showReply(true, "Hub unreachable — queued message to send after reconnect.", "queued");
      }
    }
  }

  function mentionCandidates(replaceStart, replaceEnd, query) {
    const items = [];
    const roster = (state.status && state.status.roster) || [];
    roster.forEach((seat, idx) => {
      const seatNum = idx + 1;
      items.push({
        kind: "mention",
        label: `@${seat.name}`,
        detail: `seat ${seatNum}${seat.description ? ` — ${seat.description}` : ""}`,
        insert: `@${seat.name}`,
        search: `${seat.name} ${seatNum}`.toLowerCase(),
        replaceStart,
        replaceEnd,
      });
      items.push({
        kind: "mention",
        label: `@${seatNum}`,
        detail: `${seat.name} (seat ${seatNum})`,
        insert: `@${seatNum}`,
        search: `${seatNum} ${seat.name}`.toLowerCase(),
        replaceStart,
        replaceEnd,
      });
    });
    const human = humanName();
    items.push({
      kind: "mention",
      label: `@${human}`,
      detail: "human moderator",
      insert: `@${human}`,
      search: human.toLowerCase(),
      replaceStart,
      replaceEnd,
    });
    const q = query.toLowerCase();
    if (!q) return items;
    return items.filter(
      (item) => item.label.slice(1).toLowerCase().startsWith(q) || item.search.includes(q)
    );
  }

  function updateSlashMenu() {
    const val = els.lineInput.value;
    const cursor = els.lineInput.selectionStart ?? val.length;
    const beforeCursor = val.slice(0, cursor);
    let matches = [];
    let typedToken = "";

    if (val.startsWith("/") && !val.includes(" ") && !val.includes("\n")) {
      typedToken = val;
      const commands = (state.meta && state.meta.commands) || [];
      const prefix = val.toLowerCase();
      matches = commands
        .filter((c) => c.name.toLowerCase().startsWith(prefix))
        .map((c) => ({
          kind: "command",
          label: c.usage || c.name,
          detail: c.help || "",
          insert: Boolean(c.usage && c.usage.includes(" ")) ? `${c.name} ` : c.name,
        }));
    } else {
      const atMatch = /(?:^|[\s([{"'])(@([A-Za-z0-9_-]*))$/.exec(beforeCursor);
      if (atMatch) {
        const tokenWithAt = atMatch[1];
        typedToken = tokenWithAt;
        const query = atMatch[2];
        const replaceStart = cursor - tokenWithAt.length;
        matches = mentionCandidates(replaceStart, cursor, query);
      }
    }

    if (!matches.length || (matches.length === 1 && matches[0].insert === typedToken)) {
      hideSlashMenu();
      return;
    }
    state.slashMatches = matches;
    if (state.slashIndex >= matches.length) state.slashIndex = 0;

    els.slashMenu.replaceChildren();
    matches.forEach((item, idx) => {
      const btn = el(
        "button",
        `w-full text-left px-3 py-2 flex items-baseline gap-3 text-xs cursor-pointer ${
          idx === state.slashIndex ? "bg-indigo-950/80 text-indigo-100" : "hover:bg-slate-800/80 text-slate-200"
        }`
      );
      btn.type = "button";
      btn.setAttribute("role", "option");
      btn.setAttribute("aria-selected", idx === state.slashIndex ? "true" : "false");
      btn.appendChild(el("span", "font-mono font-semibold text-indigo-300 shrink-0", item.label));
      btn.appendChild(el("span", "text-slate-400 truncate", item.detail));
      btn.addEventListener("mousedown", (e) => {
        e.preventDefault();
        applySlashCompletion(item);
      });
      els.slashMenu.appendChild(btn);
    });
    els.slashMenu.classList.remove("hidden");
  }

  function hideSlashMenu() {
    state.slashMatches = [];
    state.slashIndex = 0;
    els.slashMenu.classList.add("hidden");
  }

  function applySlashCompletion(item) {
    if (item.kind === "mention") {
      const val = els.lineInput.value;
      const prefix = val.slice(0, item.replaceStart);
      const suffix = val.slice(item.replaceEnd);
      const inserted = `${item.insert} `;
      els.lineInput.value = `${prefix}${inserted}${suffix}`;
      const caret = prefix.length + inserted.length;
      els.lineInput.setSelectionRange(caret, caret);
    } else {
      els.lineInput.value = item.insert;
    }
    hideSlashMenu();
    autoResizeComposer();
    els.lineInput.focus();
  }

  async function loadMeta() {
    try {
      const resp = await fetch(`${uiBase}api/meta`);
      if (!resp.ok) return;
      state.meta = await resp.json();
      state.limitsRendered = false;
      renderLimits();
    } catch (_err) {
      // Fallback uses status.limits once fetched.
    }
  }

  async function followLoop() {
    let hadDisconnect = false;
    while (true) {
      try {
        const resp = await fetch(`/human/events?since_seq=${state.lastSeq}`);
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const data = await resp.json();
        setConnected(true);
        const wasDisconnected = hadDisconnect;
        if (hadDisconnect) {
          hadDisconnect = false;
          await loadMeta();
        }
        if (
          data.status &&
          ((typeof data.status.last_seq === "number" && data.status.last_seq < state.lastSeq) ||
            (data.status.session && state.sessionKey && data.status.session !== state.sessionKey))
        ) {
          state.lastSeq = 0;
          state.seenSeqs.clear();
          state.sessionKey = null;
          state.initialCatchupDone = false;
          state.sections.clear();
          state.currentSectionId = null;
          document.documentElement.dataset.rtCatchupDone = "false";
          els.transcript.replaceChildren();
          updateToggleAllSectionsBtn();
          renderStatus(data.status);
          continue;
        }
        if (data.status) renderStatus(data.status);
        if (wasDisconnected) {
          state.outboxRetryAfter = 0;
        }
        if (state.outbox.length > 0) {
          await flushOutbox(false);
        }
        let sawAskEvent = false;
        let sawTaskEvent = false;
        const batch = data.entries || [];
        for (const entry of batch) {
          appendEntry(entry);
          if (
            entry.event &&
            (entry.event.type === "ask_closed" || entry.event.type === "ask_reopened")
          ) {
            sawAskEvent = true;
          }
          if (
            (Array.isArray(entry.tasks) && entry.tasks.length) ||
            (Array.isArray(entry.task_updates) && entry.task_updates.length) ||
            (entry.event && entry.event.type === "lease_expired")
          ) {
            sawTaskEvent = true;
          }
        }
        if (!state.initialCatchupDone) {
          const serverLast =
            data.status && typeof data.status.last_seq === "number"
              ? data.status.last_seq
              : 0;
          if (state.lastSeq >= serverLast || batch.length === 0) {
            restoreReadingPosition();
          }
        } else if (state.autoScroll && batch.length > 0) {
          saveReadingPositionNow();
        }
        if (sawAskEvent && isSidebarSectionExpanded("asks") && state.asksShowClosed) {
          await fetchAllAsks();
        }
        if (sawTaskEvent && isSidebarSectionExpanded("tasks") && state.tasksShowFinished) {
          await fetchAllTasks();
        }
        document.documentElement.dataset.rtReady = "true";
      } catch (_err) {
        hadDisconnect = true;
        setConnected(false);
        await new Promise((resolve) => setTimeout(resolve, 2000));
      }
    }
  }

  function bindEvents() {
    els.transcript.addEventListener("scroll", () => {
      if (state.suppressScrollCount > 0 || !state.initialCatchupDone) return;
      state.autoScroll = isNearBottom();
      els.jumpLatestBtn.classList.toggle("hidden", state.autoScroll);
      scheduleSaveReadingPosition();
    });

    els.jumpLatestBtn.addEventListener("click", () => {
      if (state.saveScrollTimer !== null) {
        window.clearTimeout(state.saveScrollTimer);
        state.saveScrollTimer = null;
      }
      scrollToBottom();
      saveReadingPositionNow();
    });

    els.toggleAllSectionsBtn.addEventListener("click", () => {
      const nonEmpty = Array.from(state.sections.values()).filter((s) => s.count > 0);
      if (!nonEmpty.length) return;
      const shouldCollapse = nonEmpty.some((s) => !state.collapsedSections.has(s.id));
      for (const sec of nonEmpty) {
        if (shouldCollapse) {
          state.collapsedSections.add(sec.id);
        } else {
          state.collapsedSections.delete(sec.id);
        }
        applySectionCollapsed(sec, shouldCollapse);
      }
      saveCollapsedSections();
      updateToggleAllSectionsBtn();
    });

    window.addEventListener("beforeunload", saveReadingPositionNow);
    window.addEventListener("hashchange", () => {
      const seq = parseHashSeq();
      if (seq) jumpToSeq(seq);
    });
    els.transcript.addEventListener("click", (e) => {
      const link = e.target.closest("a[data-seq-link], a[data-seq-anchor]");
      if (!link) return;
      e.preventDefault();
      const seq = Number(link.dataset.seqLink || link.dataset.seqAnchor);
      jumpToSeq(seq, { updateHash: true });
    });

    els.toggleSettingsBtn.addEventListener("click", () => {
      setSidebarOpen(!state.sidebarOpen);
    });

    for (const btn of els.settingsPanel.querySelectorAll("[data-sidebar-toggle]")) {
      btn.addEventListener("click", () => {
        const name = btn.dataset.sidebarToggle;
        setSidebarSectionCollapsed(name, !state.collapsedSidebarSections.has(name));
      });
    }

    els.toggleTasksBtn.addEventListener("click", () => {
      toggleSidebarSectionFromHeader("tasks");
    });

    els.tasksShowFinished.addEventListener("change", () => {
      state.tasksShowFinished = els.tasksShowFinished.checked;
      if (state.tasksShowFinished) {
        fetchAllTasks();
      } else {
        renderTasksDrawer();
      }
    });

    els.toggleAsksBtn.addEventListener("click", () => {
      toggleSidebarSectionFromHeader("asks");
    });

    els.asksShowClosed.addEventListener("change", () => {
      state.asksShowClosed = els.asksShowClosed.checked;
      if (state.asksShowClosed) {
        fetchAllAsks();
      } else {
        renderAsksDrawer();
      }
    });

    els.alertsChime.addEventListener("change", () => {
      state.alerts.chime = els.alertsChime.checked;
      saveAlertPrefs();
    });

    // The request has to be made inside the click for the browser to show its prompt, and
    // the checkbox only reads on once the answer is known, so it never promises a
    // notification the permission would block.
    els.alertsNotify.addEventListener("change", async () => {
      if (!els.alertsNotify.checked) {
        state.alerts.notify = false;
        saveAlertPrefs();
        applyAlertPrefs();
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
      state.alerts.notify = permission === "granted";
      saveAlertPrefs();
      applyAlertPrefs();
    });

    // A browser starts no audio before a gesture, so the first click or key primes the
    // context the chime uses; without it, an alert that arrives before any interaction on
    // this page load is dropped even with the preference on.
    const unlockAlertAudio = () => {
      if (state.alerts.chime) {
        alertAudio();
      }
      window.removeEventListener("pointerdown", unlockAlertAudio);
      window.removeEventListener("keydown", unlockAlertAudio);
    };
    window.addEventListener("pointerdown", unlockAlertAudio);
    window.addEventListener("keydown", unlockAlertAudio);

    els.lineInput.addEventListener("input", () => {
      if (state.historyIndex !== -1) {
        state.historyIndex = -1;
        state.historyDraft = "";
      }
      autoResizeComposer();
      updateSlashMenu();
    });

    els.lineInput.addEventListener("keydown", (e) => {
      if (!els.slashMenu.classList.contains("hidden") && state.slashMatches.length) {
        if (e.key === "ArrowDown") {
          e.preventDefault();
          state.slashIndex = (state.slashIndex + 1) % state.slashMatches.length;
          updateSlashMenu();
          return;
        }
        if (e.key === "ArrowUp") {
          e.preventDefault();
          state.slashIndex = (state.slashIndex - 1 + state.slashMatches.length) % state.slashMatches.length;
          updateSlashMenu();
          return;
        }
        if (e.key === "Tab" || (e.key === "Enter" && !e.shiftKey && !e.isComposing)) {
          e.preventDefault();
          applySlashCompletion(state.slashMatches[state.slashIndex]);
          return;
        }
        if (e.key === "Escape") {
          e.preventDefault();
          hideSlashMenu();
          return;
        }
      }
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        els.composerForm.requestSubmit();
        return;
      }
      if (!els.lineInput.value.includes("\n")) {
        const atStart =
          els.lineInput.selectionStart === 0 && els.lineInput.selectionEnd === 0;
        if (
          e.key === "ArrowUp" &&
          state.history.length &&
          (state.historyIndex >= 0 || els.lineInput.value === "" || atStart)
        ) {
          e.preventDefault();
          if (state.historyIndex === -1) {
            state.historyDraft = els.lineInput.value;
            state.historyIndex = 0;
          } else if (state.historyIndex < state.history.length - 1) {
            state.historyIndex += 1;
          }
          els.lineInput.value =
            state.history[state.history.length - 1 - state.historyIndex];
          autoResizeComposer();
          return;
        }
        if (e.key === "ArrowDown" && state.historyIndex >= 0) {
          e.preventDefault();
          if (state.historyIndex > 0) {
            state.historyIndex -= 1;
            els.lineInput.value =
              state.history[state.history.length - 1 - state.historyIndex];
          } else {
            state.historyIndex = -1;
            els.lineInput.value = state.historyDraft;
            state.historyDraft = "";
          }
          autoResizeComposer();
        }
      }
    });

    els.composerForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const line = els.lineInput.value.trim();
      if (!line) return;
      state.history.push(line);
      if (state.history.length > 50) state.history.shift();
      state.historyIndex = -1;
      state.historyDraft = "";
      els.lineInput.value = "";
      autoResizeComposer();
      hideSlashMenu();
      await sendLine(line);
    });

    els.btnPause.addEventListener("click", () => sendLine("/pause"));
    els.btnSkip.addEventListener("click", () => sendLine("/skip"));
    els.btnEnd.addEventListener("click", () => {
      els.restartConfirmBox.classList.add("hidden");
      els.endConfirmBox.classList.remove("hidden");
    });
    els.btnEndCancel.addEventListener("click", () => {
      els.endConfirmBox.classList.add("hidden");
    });
    els.btnEndConfirm.addEventListener("click", async () => {
      els.endConfirmBox.classList.add("hidden");
      await sendLine("/end");
    });
    els.btnRestart.addEventListener("click", () => {
      els.endConfirmBox.classList.add("hidden");
      els.restartConfirmBox.classList.remove("hidden");
    });
    els.btnRestartCancel.addEventListener("click", () => {
      els.restartConfirmBox.classList.add("hidden");
    });
    els.btnRestartConfirm.addEventListener("click", async () => {
      els.restartConfirmBox.classList.add("hidden");
      await sendLine("/restart");
    });

    if (els.outboxRetryBtn) {
      els.outboxRetryBtn.addEventListener("click", () => {
        flushOutbox(true);
      });
    }
    if (els.outboxClearBtn) {
      els.outboxClearBtn.addEventListener("click", () => {
        if (state.sessionKey) {
          writeOutboxToStorage(outboxKey(), []);
        }
        state.outbox = [];
        renderOutbox();
      });
    }
    window.addEventListener("storage", (e) => {
      if (state.sessionKey && e.key === outboxKey()) {
        loadOutbox();
        renderOutbox();
      }
    });
  }

  async function init() {
    document.documentElement.dataset.rtMermaidPending = "0";
    document.documentElement.dataset.rtCatchupDone = "false";
    loadSidebarPrefs();
    loadAlertPrefs();
    bindEvents();
    applySidebarState();
    applyAlertPrefs();
    autoResizeComposer();
    setInterval(() => {
      if (state.status) {
        renderRoster(state.status);
        renderTasksDrawer();
      }
    }, 30000);
    await Promise.all([loadMeta(), refreshStatus()]);
    followLoop();
  }

  init();
})();
