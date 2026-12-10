/**
 * Transcript message flow, scroll restoration, collapsible bookmark sections, and permalink jumping.
 *
 * Isolates scroll suppression, cached reading position, section state, and entry card creation
 * behind `createTranscriptView` and pure Node-testable helpers.
 */

import { el, storageGet, storageSet } from "./dom.js";
import { formatTime } from "./time.js";

/**
 * Extracts a valid positive transcript sequence integer from a URL location hash string.
 *
 * @param {string} [hashStr] Hash text such as `#42`, defaulting to `window.location.hash`.
 * @returns {number | null} Positive safe integer sequence number, or `null` when absent or invalid.
 */
export function parseHashSeq(hashStr = typeof window !== "undefined" ? window.location.hash : "") {
  if (typeof hashStr !== "string") return null;
  const match = /^#(\d+)$/.exec(hashStr.trim());
  if (!match) return null;
  const seq = Number(match[1]);
  return Number.isSafeInteger(seq) && seq >= 1 ? seq : null;
}

/**
 * Parses a JSON-encoded list of collapsed section identifiers from local storage.
 *
 * Drops non-string elements and returns an empty array if `raw` is missing or invalid JSON.
 *
 * @param {string | null} raw Stored JSON array text read from local storage.
 * @returns {string[]} Valid section identifier strings.
 */
export function parseCollapsedSectionIds(raw) {
  if (!raw) return [];
  try {
    const parsed = JSON.parse(raw);
    if (Array.isArray(parsed)) {
      return parsed.filter((id) => typeof id === "string");
    }
  } catch (err) {
    console.warn("Ignoring unreadable collapsed sections cache", err);
  }
  return [];
}

/**
 * Compiles a transcript filter pattern into a case-insensitive regular expression.
 *
 * Comma-separated brace groups such as `{error,fail}` expand into alternation unless the
 * braces form a numeric quantifier like `{2,4}`. Empty input produces a `null` regex.
 *
 * @param {string | null | undefined} raw User-entered filter pattern.
 * @returns {{ regex: RegExp | null, error: string }} Compiled regex or syntax error message.
 */
export function compileTranscriptFilter(raw) {
  const text = String(raw ?? "").trim();
  if (!text) return { regex: null, error: "" };
  const expanded = text.replace(/\{([^{}]+)\}/g, (match, inner) => {
    if (!inner.includes(",") || /^\d+,\d*$/.test(inner.trim())) return match;
    return `(?:${inner.split(",").map((part) => part.trim()).join("|")})`;
  });
  try {
    return { regex: new RegExp(expanded, "i"), error: "" };
  } catch (err) {
    return { regex: null, error: err && err.message ? err.message : "Invalid regex" };
  }
}

/** Channel tab names the page offers; `all` shows every channel. */
export const CHANNEL_TABS = ["all", "work", "ops", "discussion"];

/**
 * Says whether one transcript entry stays visible under the channel tab and regex filter.
 *
 * The hub sorts each entry into work, ops or discussion and sends that name with it; an
 * entry from a hub too old to send one counts as discussion.
 *
 * @param {string | undefined} channel The entry's channel as the hub sent it.
 * @param {string} tab The selected tab, one of `CHANNEL_TABS`.
 * @param {RegExp | null} regex The compiled text filter, or `null` for none.
 * @param {string} text The entry's visible text, matched against `regex`.
 * @returns {boolean} True when the entry is in the tab's channel and matches the filter.
 */
export function entryVisible(channel, tab, regex, text) {
  if (tab !== "all" && (channel || "discussion") !== tab) return false;
  if (!regex) return true;
  regex.lastIndex = 0;
  return regex.test(text || "");
}

/**
 * Formats the summary button text for a collapsible transcript section header.
 *
 * @param {{ prefix?: string, count: number }} section Section metadata with optional heading text.
 * @param {boolean} collapsed Whether the section body is currently hidden.
 * @returns {string} Rendered button label text including direction arrow, count, and state suffix.
 */
export function formatSectionLabel(section, collapsed) {
  const arrow = collapsed ? "▸" : "▾";
  const noun = section.count === 1 ? "entry" : "entries";
  const suffix = collapsed ? " — collapsed" : "";
  if (section.prefix) {
    return `${arrow} ${section.prefix} (${section.count} ${noun})${suffix}`;
  }
  return `${arrow} ${section.count} ${noun} between bookmarks${suffix}`;
}

/**
 * Checks whether a transcript entry records a heads-down lease that lapsed without renewal.
 *
 * Excludes automatic timeout yields and landing runs where both the task identifier and the
 * stated reason are absent.
 *
 * @param {object | null | undefined} entry Transcript entry decoded from hub events.
 * @returns {boolean} True when the entry marks an expired task, review, or question lease.
 */
export function isLeaseLapseEntry(entry) {
  const ev = entry && entry.event;
  return Boolean(ev && ev.type === "lease_expired" && (ev.task || ev.reason));
}

/**
 * Creates the transcript view controller managing entry DOM rendering, scrolling, and bookmarks.
 *
 * Owns cached scroll state, collapsible bookmark sections, and temporary jump highlights.
 *
 * @param {object} deps Collaborators supplied by the main browser client coordinator.
 * @param {object} deps.els DOM references for `transcript`, `emptyState`, `jumpLatestBtn`,
 *     `toggleAllSectionsBtn`, and transcript filter controls.
 * @param {() => string | null} deps.getSessionKey Returns the current session storage suffix.
 * @param {(entry: object) => void} deps.initSessionForEntry Ensures session storage keys are ready.
 * @param {() => string} deps.getHumanName Returns the configured human participant name.
 * @param {(speaker: string) => { badge: string, border: string }} deps.getSpeakerStyle Returns the
 *     style tokens for a speaker badge and card accent.
 * @param {(seq: number) => boolean} deps.isSeenSeq Reports whether a sequence entry is rendered.
 * @param {(seq: number) => void} deps.markSeenSeq Records a newly rendered sequence number.
 * @param {(container: HTMLElement, mentions: Array) => void} deps.renderMentionsInDom Decorates
 *     mention spans inside a rendered element.
 * @param {(container: HTMLElement) => void} deps.renderSeqLinksInDom Links `#seq` prose text.
 * @param {(text: string, isHuman: boolean, shouldScroll: boolean, mentions: Array) => HTMLElement}
 *     deps.renderMessageBody Renders Markdown, math, and diagrams for speech entries.
 * @param {(seq: number, round: number, cls: string) => HTMLElement} deps.makeSeqMetaSpan Builds the
 *     entry header permalink and round label span.
 * @returns {object} Transcript lifecycle, append, scroll restoration, and event-binding methods.
 */
export function createTranscriptView({
  els,
  getSessionKey,
  initSessionForEntry,
  getHumanName,
  getSpeakerStyle,
  isSeenSeq,
  markSeenSeq,
  renderMentionsInDom,
  renderSeqLinksInDom,
  renderMessageBody,
  makeSeqMetaSpan,
}) {
  let autoScroll = true;
  let initialCatchupDone = false;
  let suppressScrollCount = 0;
  let saveScrollTimer = null;
  const collapsedSections = new Set();
  const sections = new Map();
  let currentSectionId = null;
  let highlightTarget = null;
  let highlightTimer = null;
  let activeFilter = { regex: null, error: "" };
  // The selected channel tab; `all` hides nothing.
  let activeChannel = "all";

  function readPosKey() {
    return `rt:readpos:${getSessionKey() || "default"}`;
  }

  function collapsedKey() {
    return `rt:collapsed:${getSessionKey() || "default"}`;
  }

  function loadCollapsedSections() {
    collapsedSections.clear();
    for (const id of parseCollapsedSectionIds(storageGet(collapsedKey()))) {
      collapsedSections.add(id);
    }
  }

  function saveCollapsedSections() {
    if (!getSessionKey()) return;
    storageSet(collapsedKey(), JSON.stringify(Array.from(collapsedSections)));
  }

  function withSuppressedScroll(fn) {
    suppressScrollCount += 1;
    let released = false;
    const release = () => {
      if (released) return;
      released = true;
      suppressScrollCount = Math.max(0, suppressScrollCount - 1);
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
    autoScroll = true;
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
    if (!getSessionKey() || !initialCatchupDone) return;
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
    if (saveScrollTimer !== null) {
      window.clearTimeout(saveScrollTimer);
    }
    saveScrollTimer = window.setTimeout(() => {
      saveScrollTimer = null;
      saveReadingPositionNow();
    }, 120);
  }

  function applySectionCollapsed(section, collapsed) {
    section.body.classList.toggle("hidden", collapsed);
    section.toggleBtn.setAttribute("aria-expanded", String(!collapsed));
    section.labelEl.textContent = formatSectionLabel(section, collapsed);
  }

  function updateToggleAllSectionsBtn() {
    const nonEmpty = Array.from(sections.values()).filter((s) => s.count > 0);
    const hasAny = nonEmpty.length > 0;
    els.toggleAllSectionsBtn.classList.toggle("hidden", !hasAny);
    els.toggleAllSectionsBtn.classList.toggle("inline-flex", hasAny);
    if (!hasAny) return;
    const anyExpanded = nonEmpty.some((s) => !collapsedSections.has(s.id));
    els.toggleAllSectionsBtn.textContent = anyExpanded ? "Collapse all" : "Expand all";
  }

  function ensureSection(id, prefix) {
    if (sections.has(id)) return sections.get(id);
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
    sections.set(id, section);
    toggleBtn.addEventListener("click", () => {
      const nextCollapsed = !collapsedSections.has(id);
      if (nextCollapsed) {
        collapsedSections.add(id);
      } else {
        collapsedSections.delete(id);
      }
      applySectionCollapsed(section, nextCollapsed);
      saveCollapsedSections();
      updateToggleAllSectionsBtn();
    });
    return section;
  }

  function expandSectionContaining(target) {
    const secEl = target.closest("[data-section-id]");
    if (!secEl) return;
    const sec = sections.get(secEl.dataset.sectionId);
    if (sec && collapsedSections.has(sec.id)) {
      collapsedSections.delete(sec.id);
      applySectionCollapsed(sec, false);
      saveCollapsedSections();
      updateToggleAllSectionsBtn();
    }
  }

  function flashJumpTarget(target) {
    if (highlightTimer) {
      clearTimeout(highlightTimer);
      highlightTimer = null;
    }
    if (highlightTarget && highlightTarget !== target) {
      highlightTarget.style.outline = "";
      highlightTarget.style.outlineOffset = "";
    }
    highlightTarget = target;
    target.style.outline = "2px solid rgb(129 140 248)";
    target.style.outlineOffset = "2px";
    highlightTimer = setTimeout(() => {
      if (highlightTarget) {
        highlightTarget.style.outline = "";
        highlightTarget.style.outlineOffset = "";
        highlightTarget = null;
      }
      highlightTimer = null;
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
    autoScroll = isNearBottom();
    els.jumpLatestBtn.classList.toggle("hidden", autoScroll);
    saveReadingPositionNow();
    if (highlight) flashJumpTarget(target);
    if (updateHash && window.location.hash !== `#${seq}`) {
      window.history.pushState(null, "", `#${seq}`);
    }
    return true;
  }

  function restoreReadingPosition() {
    initialCatchupDone = true;
    const hashSeq = parseHashSeq();
    if (hashSeq && jumpToSeq(hashSeq)) {
      document.documentElement.dataset.rtCatchupDone = "true";
      return;
    }
    const raw = getSessionKey() ? storageGet(readPosKey()) : null;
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
            autoScroll = isNearBottom();
            els.jumpLatestBtn.classList.toggle("hidden", autoScroll);
            document.documentElement.dataset.rtCatchupDone = "true";
            return;
          }
        }
      } catch (err) {
        console.warn("Ignoring unreadable reading position cache", err);
      }
    }
    scrollToBottom();
    document.documentElement.dataset.rtCatchupDone = "true";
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

  function appendEntry(entry) {
    if (isSeenSeq(entry.seq)) return;
    markSeenSeq(entry.seq);
    initSessionForEntry(entry);

    if (els.emptyState) {
      els.emptyState.remove();
      els.emptyState = null;
    }

    const shouldScroll = initialCatchupDone && (autoScroll || isNearBottom());
    const timeText = formatTime(entry.ts);
    const makeTimeSpan = (cls) => {
      const span = el("span", cls, timeText);
      if (entry.ts) span.title = entry.ts;
      return span;
    };
    const human = getHumanName();
    const isHumanMessage =
      entry.kind !== "system" && entry.kind !== "pass" && entry.speaker === human;
    let entryNode = null;

    // The catch-up, whether a seat wrote it or the hub listed the record, is where the human
    // rejoins after a pause, so it stands apart from other entries: the hub entries' dim
    // value with a warm hue against their cool one (Jim, transcript entry 2549).
    const CATCHUP_BOX = "bg-amber-950/40 border border-amber-800/60";
    if (entry.kind === "pass" && entry.catchup) {
      const card = el("article", `rounded-lg ${CATCHUP_BOX} px-3.5 py-2.5`);
      const head = el("div", "flex flex-wrap items-center gap-2 mb-1.5 text-xs");
      head.appendChild(makeSeqMetaSpan(entry.seq, entry.round, "font-mono text-slate-500"));
      head.appendChild(
        el("span", `px-2 py-0.5 rounded border font-semibold ${getSpeakerStyle(entry.speaker).badge}`, entry.speaker)
      );
      head.appendChild(el("span", "font-medium text-amber-300", "catch-up"));
      if (timeText) head.appendChild(makeTimeSpan("ml-auto font-mono text-[11px] text-slate-500"));
      card.appendChild(head);
      card.appendChild(renderMessageBody(entry.text, false, shouldScroll, entry.mentions));
      entryNode = card;
    } else if (entry.kind === "system") {
      const isCatchup = (entry.event || {}).type === "catchup";
      const isLapse = isLeaseLapseEntry(entry);
      let rowSurface = "bg-slate-900/50 border border-slate-800/70";
      let textColor = "text-slate-400";
      if (isCatchup) {
        rowSurface = CATCHUP_BOX;
      } else if (isLapse) {
        rowSurface = "bg-rose-950/50 border border-rose-700/70";
        textColor = "text-rose-200";
      }
      const row = el(
        "div",
        `flex flex-wrap items-baseline gap-2 px-2.5 py-1 rounded text-xs ${textColor} ${rowSurface}`
      );
      if (isLapse) {
        row.dataset.leaseLapsed = "true";
      }
      row.appendChild(makeSeqMetaSpan(entry.seq, entry.round, "font-mono text-slate-500 shrink-0"));
      if (isLapse) {
        row.appendChild(
          el(
            "span",
            "px-1.5 py-0.5 rounded bg-rose-500/20 border border-rose-400/50 text-rose-200 text-[10px] font-semibold uppercase tracking-wide shrink-0",
            "lease lapsed"
          )
        );
      }
      // A hub entry can run to several lines, such as the catch-up recorded at a pause, so its
      // line breaks are kept.
      const sysText = el("span", "italic break-words whitespace-pre-wrap min-w-0 flex-1", entry.text);
      renderSeqLinksInDom(sysText);
      row.appendChild(sysText);
      if (timeText) row.appendChild(makeTimeSpan("font-mono text-[11px] text-slate-600 shrink-0"));
      entryNode = row;
    } else if (entry.kind === "pass") {
      const isHuman = entry.speaker === human;
      const speakerCls = isHuman
        ? "bg-emerald-950 text-emerald-300 border-emerald-800"
        : getSpeakerStyle(entry.speaker).badge;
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
      const isHuman = entry.speaker === human;
      const isPrivate = Boolean(entry.to);
      const style = isHuman
        ? { badge: "bg-emerald-950 text-emerald-300 border-emerald-800", border: "border-l-emerald-500" }
        : getSpeakerStyle(entry.speaker);
      // Private /msg and reply cards use a cool violet surface and text color so they stand
      // apart from both slate table posts and warm amber catch-up cards (Jim, entry 2640).
      const cardSurface = isPrivate
        ? "border-violet-700/70 border-l-violet-400 bg-violet-950/45"
        : `border-slate-800 ${style.border} bg-slate-900/90`;
      const card = el(
        "article",
        `rounded-lg border border-l-4 ${cardSurface} px-3.5 py-2.5 shadow-sm`
      );
      if (isPrivate) {
        card.dataset.private = "true";
        card.dataset.privateTo = entry.to;
      }
      const head = el("div", "flex flex-wrap items-center gap-2 mb-1.5 text-xs");
      head.appendChild(
        makeSeqMetaSpan(
          entry.seq,
          entry.round,
          isPrivate ? "font-mono text-violet-300/80" : "font-mono text-slate-500"
        )
      );
      head.appendChild(el("span", `px-2 py-0.5 rounded border font-semibold ${style.badge}`, entry.speaker));
      // Show explicit directionality (`sender --> recipient`) on private lines (entry 2640).
      if (isPrivate) {
        const toStyle =
          entry.to === human
            ? { badge: "bg-emerald-950 text-emerald-300 border-emerald-800" }
            : getSpeakerStyle(entry.to);
        head.appendChild(el("span", "font-mono text-violet-300 font-semibold", " --> "));
        head.appendChild(el("span", `px-2 py-0.5 rounded border font-semibold ${toStyle.badge}`, entry.to));
        head.appendChild(
          el("span", "px-1.5 py-0.5 rounded bg-violet-950 border border-violet-700 text-violet-200 font-medium", "private")
        );
      }
      if (entry.done) {
        head.appendChild(
          el("span", "px-1.5 py-0.5 rounded bg-emerald-950/80 border border-emerald-800 text-emerald-300 font-medium", "votes done")
        );
      }
      if (timeText) {
        head.appendChild(
          makeTimeSpan(isPrivate ? "ml-auto font-mono text-[11px] text-violet-300/80" : "ml-auto font-mono text-[11px] text-slate-500")
        );
      }
      const body = renderMessageBody(entry.text, isHuman, shouldScroll, entry.mentions);
      if (isPrivate) {
        body.classList.remove("text-slate-100");
        body.classList.add("text-violet-100");
      }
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
    entryNode.dataset.channel = entry.channel || "discussion";
    if (isHumanMessage) {
      entryNode.dataset.bookmark = "true";
      els.transcript.appendChild(entryNode);
      const nextId = `sec-${entry.seq}`;
      ensureSection(nextId, "");
      currentSectionId = nextId;
    } else {
      if (!currentSectionId) {
        ensureSection("sec-0", "Opening messages");
        currentSectionId = "sec-0";
      }
      const section = sections.get(currentSectionId);
      section.body.appendChild(entryNode);
      section.count += 1;
      section.toggleBtn.classList.remove("hidden");
      section.toggleBtn.classList.add("flex");
      applySectionCollapsed(section, collapsedSections.has(section.id));
      updateToggleAllSectionsBtn();
    }
    if (activeFilter.regex || activeChannel !== "all") applyFilter();

    if (initialCatchupDone) {
      if (shouldScroll) {
        scrollToBottom();
        saveReadingPositionNow();
      } else {
        els.jumpLatestBtn.classList.remove("hidden");
      }
    }
  }

  function applyFilter() {
    const entries = Array.from(els.transcript.querySelectorAll("[data-seq]"));
    const rawValue = els.transcriptFilterInput ? els.transcriptFilterInput.value : "";
    const hasInput = Boolean(rawValue.trim());

    if (!activeFilter.regex && activeChannel === "all") {
      for (const node of entries) node.classList.remove("hidden");
      for (const sec of sections.values()) {
        sec.wrap.classList.remove("hidden");
        applySectionCollapsed(sec, collapsedSections.has(sec.id));
      }
      if (els.transcriptFilterCount) {
        els.transcriptFilterCount.textContent = "";
        els.transcriptFilterCount.classList.add("hidden");
      }
      if (els.transcriptFilterError) {
        els.transcriptFilterError.textContent = activeFilter.error;
        els.transcriptFilterError.classList.toggle("hidden", !activeFilter.error);
      }
      if (els.transcriptFilterClear) {
        els.transcriptFilterClear.classList.toggle("hidden", !hasInput);
      }
      return;
    }

    let matched = 0;
    for (const node of entries) {
      const hit = entryVisible(
        node.dataset.channel,
        activeChannel,
        activeFilter.regex,
        node.textContent
      );
      node.classList.toggle("hidden", !hit);
      if (hit) matched += 1;
    }
    for (const sec of sections.values()) {
      const hasHit =
        sec.count > 0 &&
        Array.from(sec.body.querySelectorAll("[data-seq]")).some(
          (node) => !node.classList.contains("hidden")
        );
      sec.wrap.classList.toggle("hidden", !hasHit);
      if (hasHit) applySectionCollapsed(sec, false);
    }
    if (els.transcriptFilterCount) {
      els.transcriptFilterCount.textContent = `${matched} / ${entries.length}`;
      els.transcriptFilterCount.classList.remove("hidden");
    }
    if (els.transcriptFilterError) {
      els.transcriptFilterError.textContent = activeFilter.error;
      els.transcriptFilterError.classList.toggle("hidden", !activeFilter.error);
    }
    if (els.transcriptFilterClear) {
      els.transcriptFilterClear.classList.toggle("hidden", !hasInput);
    }
  }

  function reset() {
    initialCatchupDone = false;
    sections.clear();
    currentSectionId = null;
    document.documentElement.dataset.rtCatchupDone = "false";
    els.transcript.replaceChildren();
    updateToggleAllSectionsBtn();
    applyFilter();
  }

  function bindEvents() {
    els.transcript.addEventListener("scroll", () => {
      if (suppressScrollCount > 0 || !initialCatchupDone) return;
      autoScroll = isNearBottom();
      els.jumpLatestBtn.classList.toggle("hidden", autoScroll);
      scheduleSaveReadingPosition();
    });

    els.jumpLatestBtn.addEventListener("click", () => {
      if (saveScrollTimer !== null) {
        window.clearTimeout(saveScrollTimer);
        saveScrollTimer = null;
      }
      scrollToBottom();
      saveReadingPositionNow();
    });

    els.toggleAllSectionsBtn.addEventListener("click", () => {
      const nonEmpty = Array.from(sections.values()).filter((s) => s.count > 0);
      if (!nonEmpty.length) return;
      const shouldCollapse = nonEmpty.some((s) => !collapsedSections.has(s.id));
      for (const sec of nonEmpty) {
        if (shouldCollapse) {
          collapsedSections.add(sec.id);
        } else {
          collapsedSections.delete(sec.id);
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

    for (const tab of els.channelTabs || []) {
      tab.addEventListener("click", () => {
        activeChannel = tab.dataset.channelTab;
        for (const other of els.channelTabs) {
          other.setAttribute("aria-pressed", String(other === tab));
        }
        applyFilter();
      });
    }

    if (els.transcriptFilterInput) {
      const clearFilter = () => {
        els.transcriptFilterInput.value = "";
        activeFilter = { regex: null, error: "" };
        applyFilter();
      };
      els.transcriptFilterInput.addEventListener("input", () => {
        activeFilter = compileTranscriptFilter(els.transcriptFilterInput.value);
        applyFilter();
      });
      els.transcriptFilterInput.addEventListener("keydown", (e) => {
        if (e.key === "Escape" && els.transcriptFilterInput.value) {
          e.preventDefault();
          clearFilter();
        }
      });
      if (els.transcriptFilterClear) {
        els.transcriptFilterClear.addEventListener("click", () => {
          clearFilter();
          els.transcriptFilterInput.focus();
        });
      }
    }
  }

  return {
    loadCollapsedSections,
    reset,
    appendEntry,
    restoreReadingPosition,
    saveReadingPositionNow,
    isCatchupDone: () => initialCatchupDone,
    isAutoScroll: () => autoScroll,
    scrollIfAutoScroll: () => {
      if (initialCatchupDone && autoScroll) scrollToBottom();
    },
    bindEvents,
  };
}
