/**
 * Browser client controller for rendering the live session transcript, composer, and sidebar.
 *
 * Connects to the hub status, event, and line endpoints using native ES modules.
 */

import { createAlertsController } from "./alerts.js";
import { createAsksDrawer } from "./asks.js";
import { createComposerController } from "./composer.js";
import { createLimitsPanel } from "./limits.js";
import { createOutboxController } from "./outbox.js";
import { createMessageRenderer, makeSeqMetaSpan } from "./render.js";
import { createRequestsDrawer } from "./requests.js";
import { createRosterPanel } from "./roster.js";
import { createSidebarController } from "./sidebar.js";
import { createTasksDrawer } from "./tasks.js";
import { formatTime } from "./time.js";
import { createTranscriptView } from "./transcript.js";

(() => {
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
    tasksCreateInput: document.getElementById("tasks-create-input"),
    tasksCreateCount: document.getElementById("tasks-create-count"),
    tasksCreateBtn: document.getElementById("tasks-create-btn"),
    tasksFinishedSection: document.getElementById("tasks-finished-section"),
    tasksFinishedList: document.getElementById("tasks-finished-list"),
    toggleAsksBtn: document.getElementById("toggle-asks-btn"),
    asksBadge: document.getElementById("asks-badge"),
    asksOpenCount: document.getElementById("asks-open-count"),
    asksShowClosed: document.getElementById("asks-show-closed"),
    asksOpenList: document.getElementById("asks-open-list"),
    asksClosedSection: document.getElementById("asks-closed-section"),
    asksClosedList: document.getElementById("asks-closed-list"),
    requestsCount: document.getElementById("requests-count"),
    focusInput: document.getElementById("focus-input"),
    focusStatus: document.getElementById("focus-status"),
    requestsSelect: document.getElementById("requests-select"),
    requestsHelp: document.getElementById("requests-help"),
    requestsParams: document.getElementById("requests-params"),
    requestsPreview: document.getElementById("requests-preview"),
    requestsNote: document.getElementById("requests-note"),
    requestsResetBtn: document.getElementById("requests-reset-btn"),
    requestsSendBtn: document.getElementById("requests-send-btn"),
    transcript: document.getElementById("transcript"),
    transcriptFilterInput: document.getElementById("transcript-filter-input"),
    transcriptFilterCount: document.getElementById("transcript-filter-count"),
    transcriptFilterError: document.getElementById("transcript-filter-error"),
    transcriptFilterClear: document.getElementById("transcript-filter-clear"),
    channelTabs: Array.from(document.querySelectorAll("[data-channel-tab]")),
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
    alertsPhoneEnabled: document.getElementById("alerts-phone-enabled"),
    alertsPhoneForm: document.getElementById("alerts-phone-form"),
    alertsPhoneDevice: document.getElementById("alerts-phone-device"),
    alertsPhoneSave: document.getElementById("alerts-phone-save"),
    alertsPhoneTest: document.getElementById("alerts-phone-test"),
    alertsPhoneNote: document.getElementById("alerts-phone-note"),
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
      } else if (name === "requests") {
        requestsDrawer.load();
      }
    },
  });

  const tasksDrawer = createTasksDrawer({
    els,
    isExpanded: () => sidebar.isSectionExpanded("tasks"),
    sendLine: (line) => composer.sendLine(line),
    getMaxTitleChars: () => (state.meta && state.meta.max_task_title_chars) || 500,
  });

  const asksDrawer = createAsksDrawer({
    els,
    isExpanded: () => sidebar.isSectionExpanded("asks"),
    isEnded: () => Boolean(state.status && state.status.state === "ended"),
    sendLine: (line) => composer.sendLine(line),
    // `renderer` is built below this drawer, so the link pass is read when an ask row renders
    // rather than captured at construction.
    renderSeqLinksInDom: (node) => renderer.renderSeqLinksInDom(node),
  });

  const requestsDrawer = createRequestsDrawer({
    els,
    isEnded: () => Boolean(state.status && state.status.state === "ended"),
    sendLine: (line) => composer.sendLine(line),
  });

  const rosterPanel = createRosterPanel({
    els,
    findActiveLease: tasksDrawer.findActiveLease,
  });

  const limitsPanel = createLimitsPanel({
    els,
    getStatus: () => state.status,
    getMeta: () => state.meta,
    sendLine: (line) => composer.sendLine(line),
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
    showReply: (...args) => composer.showReply(...args),
    refreshStatus,
  });

  const composer = createComposerController({
    els,
    getStatus: () => state.status,
    getMeta: () => state.meta,
    getHumanName: humanName,
    isConnected: () => state.connected,
    outbox,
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
    requestsDrawer.syncFromStatus(s);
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

  async function loadMeta() {
    try {
      const resp = await fetch(`${uiBase}api/meta`);
      if (!resp.ok) return;
      state.meta = await resp.json();
      limitsPanel.resetAndRender();
      tasksDrawer.updateCreateCounter();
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
          alerts.loadPhoneNotify();
          await Promise.all([loadMeta(), requestsDrawer.load()]);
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
        const wasCatchupDone = transcript.isCatchupDone();
        const batch = data.entries || [];
        for (const entry of batch) {
          transcript.appendEntry(entry);
          if (
            wasCatchupDone &&
            entry.event &&
            entry.event.type === "lease_expired"
          ) {
            alerts.notifyLeaseLapse(entry);
          }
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
    requestsDrawer.bindEvents();
    alerts.bindEvents();
    composer.bindEvents();

    els.btnPause.addEventListener("click", () => composer.sendLine("/pause"));
    els.btnSkip.addEventListener("click", () => composer.sendLine("/skip"));
    els.btnEnd.addEventListener("click", () => {
      els.restartConfirmBox.classList.add("hidden");
      els.endConfirmBox.classList.remove("hidden");
    });
    els.btnEndCancel.addEventListener("click", () => {
      els.endConfirmBox.classList.add("hidden");
    });
    els.btnEndConfirm.addEventListener("click", async () => {
      els.endConfirmBox.classList.add("hidden");
      await composer.sendLine("/end");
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
      await composer.sendLine("/restart");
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
    composer.autoResize();
    setInterval(() => {
      if (state.status) {
        rosterPanel.render(state.status);
        tasksDrawer.render();
      }
    }, 30000);
    alerts.loadPhoneNotify();
    await Promise.all([loadMeta(), refreshStatus(), requestsDrawer.load()]);
    followLoop();
  }

  init();
})();
