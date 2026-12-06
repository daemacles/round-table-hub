/**
 * Asks sidebar drawer rendering, `/done` or `/reopen` checkbox actions, and closed ask fetching.
 *
 * Isolates open and closed ask state, change signature detection, and DOM list construction
 * behind `createAsksDrawer`.
 */

"use strict";

import { el } from "./dom.js";
import { formatTime } from "./time.js";

/**
 * Computes a compact change-detection signature across open human asks from status.
 *
 * @param {Array<{ id?: string, status?: string, text?: string }>} openAsks Open ask entries.
 * @returns {string} Pipe-delimited signature string for detecting ask changes across polls.
 */
export function asksSignature(openAsks) {
  return openAsks.map((a) => `${a.id}:${a.status}:${a.text}`).join("|");
}

/**
 * Returns a copy of asks sorted newest first by numeric ID then sequence number.
 *
 * @param {Array<{ id?: string, seq?: number }>} asks Ask entries from status or history.
 * @returns {Array<object>} Descending-ordered array without mutating `asks`.
 */
export function sortAsksDesc(asks) {
  return [...asks].sort((a, b) => {
    const aNum = Number.parseInt(String(a.id || "").replace(/\D+/g, ""), 10) || 0;
    const bNum = Number.parseInt(String(b.id || "").replace(/\D+/g, ""), 10) || 0;
    if (bNum !== aNum) return bNum - aNum;
    return (b.seq || 0) - (a.seq || 0);
  });
}

/**
 * Creates the asks sidebar drawer controller managing open and completed human requests.
 *
 * Keeps open asks, fetched closed asks, change signature, and closed-visibility state private.
 *
 * @param {object} deps Collaborators supplied by the main browser client coordinator.
 * @param {object} deps.els DOM references for asks drawer badges, lists, and filter toggle.
 * @param {() => boolean} deps.isExpanded Reports whether the asks sidebar section is visible.
 * @param {() => boolean} deps.isEnded Reports whether the session has ended.
 * @param {(cmd: string) => Promise<void>} deps.sendLine Dispatches `/done` or `/reopen` commands.
 * @param {(node: HTMLElement) => void} deps.renderSeqLinksInDom Turns `#123` references inside an
 *     ask into in-page jump links, sharing the transcript's range check so a stale number is left
 *     as plain text.
 * @returns {object} Methods to render, fetch, sync from status, refresh, and bind events.
 */
export function createAsksDrawer({ els, isExpanded, isEnded, sendLine, renderSeqLinksInDom }) {
  let asksOpen = [];
  let asksAll = [];
  let asksOpenSig = "";
  let showClosed = false;

  function createAskListItem(ask, isClosed, ended) {
    const li = el(
      "li",
      isClosed
        ? "rounded-md border border-slate-800/80 bg-slate-950/40 px-2.5 py-2 opacity-75"
        : "rounded-md border border-slate-800 bg-slate-950/70 px-2.5 py-2"
    );
    li.dataset.askId = ask.id;
    li.dataset.askStatus = isClosed ? "closed" : "open";

    // Only the checkbox toggles the ask. This row used to be a <label>, so a click anywhere in
    // the text struck it: Jim reached for an entry reference inside an ask and closed it
    // (entry 2438). A plain div leaves the box as the single control.
    const row = el("div", "flex items-start gap-2");
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.checked = isClosed;
    checkbox.disabled = ended;
    checkbox.title = isClosed ? `Reopen ${ask.id}` : `Mark ${ask.id} done`;
    checkbox.className = "mt-0.5 rounded border-slate-600 bg-slate-950 text-indigo-500 cursor-pointer shrink-0";
    checkbox.addEventListener("change", async () => {
      checkbox.disabled = true;
      const cmd = isClosed ? `/reopen ${ask.id}` : `/done ${ask.id}`;
      await sendLine(cmd);
      if (showClosed) {
        await fetchAll();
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
    // Ask text and this `#seq` are plain text until here; linking them is what the click that
    // struck the ask was reaching for.
    renderSeqLinksInDom(content);

    row.appendChild(checkbox);
    row.appendChild(content);
    li.appendChild(row);
    return li;
  }

  function render() {
    const ended = isEnded();
    els.asksOpenList.replaceChildren();
    if (!asksOpen.length) {
      els.asksOpenList.appendChild(el("li", "text-slate-500 italic", "No open asks."));
    } else {
      for (const ask of sortAsksDesc(asksOpen)) {
        els.asksOpenList.appendChild(createAskListItem(ask, false, ended));
      }
    }

    if (!showClosed) {
      els.asksClosedSection.classList.add("hidden");
      return;
    }

    els.asksClosedSection.classList.remove("hidden");
    els.asksClosedList.replaceChildren();
    const closedAsks = asksAll.filter((a) => a.status !== "open");
    if (!closedAsks.length) {
      els.asksClosedList.appendChild(el("li", "text-slate-500 italic", "No completed asks yet."));
      return;
    }
    for (const ask of sortAsksDesc(closedAsks)) {
      els.asksClosedList.appendChild(createAskListItem(ask, true, ended));
    }
  }

  async function fetchAll() {
    try {
      const resp = await fetch("/human/asks?all=1");
      if (!resp.ok) return;
      const data = await resp.json();
      asksAll = Array.isArray(data.asks) ? data.asks : [];
      render();
    } catch (_err) {
      // Follow loop reports disconnects.
    }
  }

  function syncFromStatus(s) {
    const openAsks = Array.isArray(s.asks) ? s.asks : [];
    const sig = asksSignature(openAsks);
    asksOpen = openAsks;
    const hasOpen = openAsks.length > 0;
    els.asksBadge.textContent = String(openAsks.length);
    els.asksBadge.classList.toggle("hidden", !hasOpen);
    els.asksBadge.classList.toggle("inline-flex", hasOpen);
    els.asksOpenCount.textContent = `${openAsks.length} open`;
    render();
    if (sig !== asksOpenSig) {
      asksOpenSig = sig;
      if (isExpanded() && showClosed) {
        fetchAll();
      }
    }
  }

  function refreshIfShowingClosed() {
    if (showClosed) {
      return fetchAll();
    }
    return undefined;
  }

  function bindEvents() {
    els.asksShowClosed.addEventListener("change", () => {
      showClosed = els.asksShowClosed.checked;
      if (showClosed) {
        fetchAll();
      } else {
        render();
      }
    });
  }

  return {
    render,
    fetchAll,
    syncFromStatus,
    refreshIfShowingClosed,
    bindEvents,
  };
}
