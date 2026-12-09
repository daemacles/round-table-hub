/**
 * Tasks sidebar drawer rendering, active lease formatting, finished task fetching, and the
 * human's task controls.
 *
 * Manages active and finished task lists behind `createTasksDrawer` and exports pure formatting,
 * badge and command helpers for unit tests and roster lease display. The controls send the same
 * slash commands the human could type: a create box above the list sends `/create-task`, and
 * each unfinished card offers a reassign menu and a cancel button (Jim, entry 5620). The active
 * list is rebuilt on every status poll, so it is left alone while focus is inside it, which keeps
 * an open menu from vanishing under the pointer.
 */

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
 * Reports whether a task is still in play, so the human may reassign or cancel it.
 *
 * @param {{ status?: string }} task Task snapshot; a missing status counts as open.
 * @returns {boolean} True for open, claimed and pushed tasks.
 */
export function isUnfinishedTask(task) {
  const status = task.status || "open";
  return status === "open" || status === "claimed" || status === "pushed";
}

export const DEFAULT_MAX_TITLE_CHARS = 500;

/**
 * Computes the length of a task title after collapsing outer and internal whitespace.
 *
 * Mirrors how the hub normalizes multi-line task input before enforcing the character cap.
 *
 * @param {string} text Raw text from the task creation input.
 * @returns {number} Character count of the whitespace-collapsed title.
 */
export function normalizedTitleLength(text) {
  return String(text || "").split(/\s+/).filter(Boolean).join(" ").length;
}

/**
 * Builds the command that opens a task from text typed in the create box.
 *
 * @param {string} text Title as typed; may span lines.
 * @returns {string | null} The `/create-task` line with whitespace runs collapsed to single
 *     spaces, or `null` when the text is blank.
 */
export function createTaskCommand(text) {
  const title = String(text || "").split(/\s+/).filter(Boolean).join(" ");
  return title ? `/create-task ${title}` : null;
}

/**
 * Builds the command that hands a task to a seat.
 *
 * @param {string} taskId Ledger task name, such as `T3`.
 * @param {string} seat Seat name exactly as the roster lists it.
 * @returns {string} The `/assign` line.
 */
export function assignCommand(taskId, seat) {
  return `/assign ${taskId} ${seat}`;
}

/**
 * Builds the command that cancels a task.
 *
 * @param {string} taskId Ledger task name, such as `T3`.
 * @returns {string} The `/cancel` line.
 */
export function cancelCommand(taskId) {
  return `/cancel ${taskId}`;
}

/**
 * Lists the seats a task can be reassigned to.
 *
 * The current owner and seats that are leaving are left out, because the hub refuses both.
 *
 * @param {Array<{ name?: string, leaving?: boolean }> | null | undefined} roster Seats from the
 *     status payload, in seat order.
 * @param {{ claimed_by?: string | null }} task Task snapshot whose owner to leave out.
 * @returns {Array<string>} Seat names in roster order.
 */
export function assignChoices(roster, task) {
  return (Array.isArray(roster) ? roster : [])
    .filter((seat) => seat && seat.name && !seat.leaving && seat.name !== task.claimed_by)
    .map((seat) => seat.name);
}

/**
 * Creates the tasks sidebar drawer controller managing active and finished task views.
 *
 * Keeps active tasks, fetched finished tasks, change signature, and filter checkbox state private.
 *
 * @param {object} deps Collaborators supplied by the main browser client coordinator.
 * @param {object} deps.els DOM references for tasks drawer badges, lists, and filter toggle.
 *     The create controls `tasksCreateInput` and `tasksCreateBtn` are optional; without them
 *     the drawer only lists tasks.
 * @param {() => boolean} deps.isExpanded Reports whether the tasks sidebar section is visible.
 * @param {(line: string) => Promise<boolean>} [deps.sendLine] Sends a slash command to the hub
 *     and resolves to whether the hub accepted it. Without it, cards show no controls.
 * @param {() => number} [deps.getMaxTitleChars] Reads the maximum task title length reported by hub metadata.
 * @param {(question: string) => boolean} [deps.confirm] Asks the human to confirm a cancel;
 *     defaults to `window.confirm`.
 * @returns {object} Methods to render, fetch, sync from status, query leases, update counters, and bind events.
 */
export function createTasksDrawer({ els, isExpanded, sendLine, getMaxTitleChars, confirm }) {
  let tasksActive = [];
  let tasksAll = [];
  let tasksActiveSig = "";
  let showFinished = false;
  let roster = [];
  // Set when a poll skipped rebuilding the active list because the human was using it.
  let activeRenderHeld = false;
  const ask = confirm || ((question) => window.confirm(question));

  function createTaskControls(task) {
    const row = el("div", "flex flex-wrap items-center gap-1.5 pt-1");
    row.dataset.taskControls = task.id;

    const select = el(
      "select",
      "min-w-0 flex-1 rounded border border-slate-700 bg-slate-900 px-1.5 py-1 text-[11px] text-slate-200 focus:border-indigo-500 focus:outline-none cursor-pointer"
    );
    select.dataset.taskAssign = task.id;
    select.title = `Reassign ${task.id} to another seat`;
    const placeholder = el("option", "", task.claimed_by ? `Reassign from ${task.claimed_by}…` : "Assign to…");
    placeholder.value = "";
    select.appendChild(placeholder);
    for (const name of assignChoices(roster, task)) {
      const option = el("option", "", name);
      option.value = name;
      select.appendChild(option);
    }
    select.value = "";
    select.disabled = select.options.length <= 1;
    select.addEventListener("change", async () => {
      const seat = select.value;
      if (!seat) return;
      // Leaving the list lets the next poll rebuild it with the new owner.
      select.blur();
      select.disabled = true;
      await sendLine(assignCommand(task.id, seat));
      render();
    });

    const cancel = el(
      "button",
      "rounded border border-rose-800/70 bg-rose-950/60 hover:bg-rose-900/60 px-2 py-1 text-[11px] text-rose-200 cursor-pointer disabled:opacity-40",
      "Cancel"
    );
    cancel.type = "button";
    cancel.dataset.taskCancel = task.id;
    cancel.title = `Cancel ${task.id}`;
    cancel.addEventListener("click", async () => {
      cancel.blur();
      if (!ask(`Cancel ${task.id}: ${task.title}?`)) return;
      cancel.disabled = true;
      await sendLine(cancelCommand(task.id));
      render();
    });

    row.appendChild(select);
    row.appendChild(cancel);
    return row;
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

    if (sendLine && isUnfinishedTask(task)) {
      li.appendChild(createTaskControls(task));
    }
    return li;
  }

  function activeListHasFocus() {
    const active = typeof document !== "undefined" ? document.activeElement : null;
    return Boolean(active && els.tasksActiveList.contains(active));
  }

  function renderActive() {
    // Rebuilding would close a menu the human has open, so wait until focus leaves the list.
    if (activeListHasFocus()) {
      activeRenderHeld = true;
      return;
    }
    activeRenderHeld = false;
    els.tasksActiveList.replaceChildren();
    if (!tasksActive.length) {
      els.tasksActiveList.appendChild(el("li", "text-slate-500 italic", "No active tasks."));
    } else {
      for (const task of sortTasksDesc(tasksActive)) {
        els.tasksActiveList.appendChild(createTaskListItem(task));
      }
    }
  }

  function render() {
    renderActive();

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
    roster = Array.isArray(s.roster) ? s.roster : [];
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

  function updateCreateCounter() {
    if (!els.tasksCreateInput) return;
    const len = normalizedTitleLength(els.tasksCreateInput.value);
    const max = (getMaxTitleChars && getMaxTitleChars()) || DEFAULT_MAX_TITLE_CHARS;
    if (els.tasksCreateCount) {
      els.tasksCreateCount.textContent = `${len}/${max}`;
      els.tasksCreateCount.classList.remove("text-slate-500", "text-amber-300", "text-rose-400");
      if (len > max) {
        els.tasksCreateCount.classList.add("text-rose-400");
      } else if (len >= max - 50) {
        els.tasksCreateCount.classList.add("text-amber-300");
      } else {
        els.tasksCreateCount.classList.add("text-slate-500");
      }
    }
    if (els.tasksCreateBtn) {
      els.tasksCreateBtn.disabled = len === 0 || len > max;
    }
  }

  async function submitCreate() {
    const len = normalizedTitleLength(els.tasksCreateInput.value);
    const max = (getMaxTitleChars && getMaxTitleChars()) || DEFAULT_MAX_TITLE_CHARS;
    if (len === 0 || len > max) {
      updateCreateCounter();
      return;
    }
    const line = createTaskCommand(els.tasksCreateInput.value);
    if (!line || !sendLine) return;
    els.tasksCreateBtn.disabled = true;
    try {
      // A refused title stays in the box so the human can fix it.
      if (await sendLine(line)) {
        els.tasksCreateInput.value = "";
      }
    } finally {
      els.tasksCreateBtn.disabled = false;
      updateCreateCounter();
    }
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
    els.tasksActiveList.addEventListener("focusout", () => {
      // Focus has not moved yet while this event runs, so look again once it has.
      setTimeout(() => {
        if (activeRenderHeld) renderActive();
      }, 0);
    });
    if (els.tasksCreateInput && els.tasksCreateBtn) {
      els.tasksCreateInput.addEventListener("input", () => updateCreateCounter());
      els.tasksCreateBtn.addEventListener("click", () => submitCreate());
      els.tasksCreateInput.addEventListener("keydown", (e) => {
        if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
          e.preventDefault();
          submitCreate();
        }
      });
      updateCreateCounter();
    }
  }

  return {
    render,
    fetchAll,
    syncFromStatus,
    refreshIfShowingFinished,
    findActiveLease,
    updateCreateCounter,
    bindEvents,
  };
}
