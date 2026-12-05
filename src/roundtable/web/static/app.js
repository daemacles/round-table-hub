/**
 * Browser client controller for rendering the live session transcript, composer, and sidebar.
 *
 * Connects to the hub status, event, and line endpoints using native ES modules.
 */

import { createAlertsController } from "./alerts.js";
import { createAsksDrawer } from "./asks.js";
import { el } from "./dom.js";
import { createLimitsPanel } from "./limits.js";
import { createOutboxController, parseHumanLineResponse } from "./outbox.js";
import { createMessageRenderer, makeSeqMetaSpan } from "./render.js";
import { createRosterPanel } from "./roster.js";
import { createSidebarController } from "./sidebar.js";
import { createTasksDrawer } from "./tasks.js";
import { formatTime } from "./time.js";
import { createTranscriptView } from "./transcript.js";

(() => {
  "use strict";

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

  const state = {
    lastSeq: 0,
    seenSeqs: new Set(),
    connected: false,
    status: null,
    meta: null,
    speakerColors: new Map(),
    history: [],
    historyIndex: -1,
    historyDraft: "",
    slashMatches: [],
    slashIndex: 0,
    sessionKey: null,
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

  const alerts = createAlertsController({ els });

  const sidebar = createSidebarController({
    els,
    onSectionExpanded: (name) => {
      if (name === "tasks") {
        tasksDrawer.refreshIfShowingFinished();
      } else if (name === "asks") {
        asksDrawer.refreshIfShowingClosed();
      }
    },
  });

  const tasksDrawer = createTasksDrawer({
    els,
    isExpanded: () => sidebar.isSectionExpanded("tasks"),
  });

  const asksDrawer = createAsksDrawer({
    els,
    isExpanded: () => sidebar.isSectionExpanded("asks"),
    isEnded: () => Boolean(state.status && state.status.state === "ended"),
    sendLine,
  });

  const rosterPanel = createRosterPanel({
    els,
    findActiveLease: tasksDrawer.findActiveLease,
  });

  const limitsPanel = createLimitsPanel({
    els,
    getStatus: () => state.status,
    getMeta: () => state.meta,
    sendLine,
  });

  const outbox = createOutboxController({
    els,
    getSessionKey: () => state.sessionKey,
    ensureSessionKey: () => {
      if (!state.sessionKey) {
        state.sessionKey = (state.status && state.status.session) || "default";
      }
      return state.sessionKey;
    },
    isConnected: () => state.connected,
    isEnded: () => Boolean(state.status && state.status.state === "ended"),
    showReply,
    refreshStatus,
  });

  function initSessionStorage(firstEntryTs) {
    const prevKey = state.sessionKey;
    const nextKey = firstEntryTs || "default";
    state.sessionKey = nextKey;
    transcript.loadCollapsedSections();
    outbox.onSessionKeyChanged(prevKey, nextKey);
  }

  function maxKnownSeq() {
    const serverLast =
      state.status && typeof state.status.last_seq === "number" ? state.status.last_seq : 0;
    return Math.max(state.lastSeq, serverLast);
  }

  const renderer = createMessageRenderer({
    uiBase,
    getHumanName: humanName,
    getMaxKnownSeq: maxKnownSeq,
    hasSeenSeq: (seq) => state.seenSeqs.has(seq),
    onMermaidSettled: () => transcript.scrollIfAutoScroll(),
  });

  const transcript = createTranscriptView({
    els,
    getSessionKey: () => state.sessionKey,
    initSessionForEntry: (entry) => {
      if (!state.sessionKey && (entry.seq === 1 || entry.ts)) {
        initSessionStorage(
          (state.status && state.status.session) || entry.ts || `seq-${entry.seq}`
        );
      }
    },
    getHumanName: humanName,
    getSpeakerStyle: styleForSpeaker,
    isSeenSeq: (seq) => state.seenSeqs.has(seq),
    markSeenSeq: (seq) => {
      state.seenSeqs.add(seq);
      if (seq > state.lastSeq) state.lastSeq = seq;
    },
    renderMentionsInDom: renderer.renderMentionsInDom,
    renderSeqLinksInDom: renderer.renderSeqLinksInDom,
    renderMessageBody: renderer.renderMessageBody,
    makeSeqMetaSpan,
  });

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
      alerts.resetBaselines();
    } else if (outbox.hasItems()) {
      outbox.render();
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

    tasksDrawer.syncFromStatus(s);
    rosterPanel.render(s);
    asksDrawer.syncFromStatus(s);
    alerts.syncFromStatus(s, stateName);
    limitsPanel.sync(s.limits || {});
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
      outbox.load();
    }
    if (!isSlash && (!state.connected || outbox.hasItems() || outbox.isFlushing())) {
      outbox.enqueue(trimmed);
      if (!state.connected) {
        showReply(true, "Offline — queued message to send after reconnect.", "queued");
        return;
      }
      await outbox.flush(true);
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
        outbox.enqueue(trimmed);
        outbox.backoff();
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
      limitsPanel.resetAndRender();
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
          transcript.reset();
          renderStatus(data.status);
          continue;
        }
        if (data.status) renderStatus(data.status);
        if (wasDisconnected) {
          outbox.clearBackoff();
        }
        if (outbox.hasItems()) {
          await outbox.flush(false);
        }
        let sawAskEvent = false;
        let sawTaskEvent = false;
        const batch = data.entries || [];
        for (const entry of batch) {
          transcript.appendEntry(entry);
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
        if (!transcript.isCatchupDone()) {
          const serverLast =
            data.status && typeof data.status.last_seq === "number"
              ? data.status.last_seq
              : 0;
          if (state.lastSeq >= serverLast || batch.length === 0) {
            transcript.restoreReadingPosition();
          }
        } else if (transcript.isAutoScroll() && batch.length > 0) {
          transcript.saveReadingPositionNow();
        }
        if (sawAskEvent && sidebar.isSectionExpanded("asks")) {
          await asksDrawer.refreshIfShowingClosed();
        }
        if (sawTaskEvent && sidebar.isSectionExpanded("tasks")) {
          await tasksDrawer.refreshIfShowingFinished();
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
    transcript.bindEvents();
    sidebar.bindEvents();
    tasksDrawer.bindEvents();
    asksDrawer.bindEvents();
    alerts.bindEvents();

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
        outbox.flush(true);
      });
    }
    if (els.outboxClearBtn) {
      els.outboxClearBtn.addEventListener("click", () => {
        outbox.clear();
      });
    }
    window.addEventListener("storage", (e) => {
      outbox.handleStorageEvent(e);
    });
  }

  async function init() {
    document.documentElement.dataset.rtMermaidPending = "0";
    document.documentElement.dataset.rtCatchupDone = "false";
    sidebar.loadPrefs();
    alerts.loadPrefs();
    bindEvents();
    sidebar.applyState();
    alerts.applyPrefs();
    autoResizeComposer();
    setInterval(() => {
      if (state.status) {
        rosterPanel.render(state.status);
        tasksDrawer.render();
      }
    }, 30000);
    await Promise.all([loadMeta(), refreshStatus()]);
    followLoop();
  }

  init();
})();
