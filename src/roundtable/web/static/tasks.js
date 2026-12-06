/**
 * Tasks sidebar drawer rendering, active lease formatting, and finished task fetching.
 *
 * Manages active and finished task lists behind `createTasksDrawer` and exports pure formatting
 * and badge helpers for unit tests and roster lease display.
 */

"use strict";

import { el } from "./dom.js";
import { formatTime } from "./time.js";

/**
 * Formats remaining lease time for a heads-down deadline timestamp against `nowMs`.
 *
 * @param {string | null | undefined} isoTs ISO-8601 UTC deadline timestamp.
 * @param {number} [nowMs=Date.now()] Reference epoch milliseconds used to compute remaining time.
 * @returns {string} Compact countdown label, `expired`, or empty string when `isoTs` is missing.
 */
export function formatLeaseRemaining(isoTs, nowMs = Date.now()) {
  if (!isoTs) return "";
  const untilMs = Date.parse(isoTs);
  if (!Number.isFinite(untilMs)) return "";
  const diffMs = untilMs - nowMs;
  if (diffMs <= 0) return "expired";
  const totalMin = Math.floor(diffMs / 60000);
  if (totalMin < 1) return "<1m left";
  const hours = Math.floor(totalMin / 60);
  const mins = totalMin % 60;
  return hours > 0 ? `${hours}h ${mins}m left` : `${totalMin}m left`;
}

/**
 * Resolves the display label and Tailwind CSS badge classes for a ledger task record.
 *
 * @param {object} task Task snapshot from `/status` or `/human/tasks`.
 * @returns {{ label: string, cls: string }} Badge label text and style classes.
 */
export function taskStatusDisplay(task) {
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

/**
 * Returns a copy of tasks sorted newest first by numeric ID then sequence number.
 *
 * @param {Array<{ id?: string, seq?: number }>} tasks Task snapshots from status or history.
 * @returns {Array<object>} Descending-ordered array without mutating `tasks`.
 */
export function sortTasksDesc(tasks) {
  return [...tasks].sort((a, b) => {
    const aNum = Number.parseInt(String(a.id || "").replace(/\D+/g, ""), 10) || 0;
    const bNum = Number.parseInt(String(b.id || "").replace(/\D+/g, ""), 10) || 0;
    if (bNum !== aNum) return bNum - aNum;
    return (b.seq || 0) - (a.seq || 0);
  });
}

/**
 * Creates the tasks sidebar drawer controller managing active and finished task views.
 *
 * Keeps active tasks, fetched finished tasks, change signature, and filter checkbox state private.
 *
 * @param {object} deps Collaborators supplied by the main browser client coordinator.
 * @param {object} deps.els DOM references for tasks drawer badges, lists, and filter toggle.
 * @param {() => boolean} deps.isExpanded Reports whether the tasks sidebar section is visible.
 * @returns {object} Methods to render, fetch, sync from status, query leases, and bind events.
 */
export function createTasksDrawer({ els, isExpanded }) {
  let tasksActive = [];
  let tasksAll = [];
  let tasksActiveSig = "";
  let showFinished = false;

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

  function render() {
    els.tasksActiveList.replaceChildren();
    if (!tasksActive.length) {
      els.tasksActiveList.appendChild(el("li", "text-slate-500 italic", "No active tasks."));
    } else {
      for (const task of sortTasksDesc(tasksActive)) {
        els.tasksActiveList.appendChild(createTaskListItem(task));
      }
    }

    if (!showFinished) {
      els.tasksFinishedSection.classList.add("hidden");
      return;
    }

    els.tasksFinishedSection.classList.remove("hidden");
    els.tasksFinishedList.replaceChildren();
    const finished = tasksAll.filter(
      (t) => t.status === "merged" || t.status === "cancelled"
    );
    if (!finished.length) {
      els.tasksFinishedList.appendChild(
        el("li", "text-slate-500 italic", "No finished tasks yet.")
      );
      return;
    }
    for (const task of sortTasksDesc(finished)) {
      els.tasksFinishedList.appendChild(createTaskListItem(task));
    }
  }

  async function fetchAll() {
    try {
      const resp = await fetch("/human/tasks?all=1");
      if (!resp.ok) return;
      const data = await resp.json();
      tasksAll = Array.isArray(data.tasks) ? data.tasks : [];
      render();
    } catch (_err) {
      // Follow loop reports disconnects.
    }
  }

  function syncFromStatus(s) {
    const active = Array.isArray(s.tasks) ? s.tasks : [];
    const sig = active
      .map((t) => `${t.id}:${t.status}:${t.claimed_by || ""}:${t.branch || ""}:${t.runnable}:${t.heads_down_until || ""}`)
      .join("|");
    tasksActive = active;
    const hasActive = active.length > 0;
    els.tasksBadge.textContent = String(active.length);
    els.tasksBadge.classList.toggle("hidden", !hasActive);
    els.tasksBadge.classList.toggle("inline-flex", hasActive);
    els.tasksActiveCount.textContent = `${active.length} active`;
    render();
    if (sig !== tasksActiveSig) {
      tasksActiveSig = sig;
      if (isExpanded() && showFinished) {
        fetchAll();
      }
    }
  }

  function refreshIfShowingFinished() {
    if (showFinished) {
      return fetchAll();
    }
    return undefined;
  }

  function findActiveLease(seatName) {
    return tasksActive.find((t) => t.claimed_by === seatName && t.heads_down_until);
  }

  function bindEvents() {
    els.tasksShowFinished.addEventListener("change", () => {
      showFinished = els.tasksShowFinished.checked;
      if (showFinished) {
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
    refreshIfShowingFinished,
    findActiveLease,
    bindEvents,
  };
}
