/**
 * Runtime session limits sidebar panel rendering, live value sync, and `/set` submission.
 *
 * Resolves limit field schemas from `/ui/api/meta` metadata with safe fallbacks before metadata
 * arrives, keeping initial render state private inside `createLimitsPanel`.
 */

"use strict";

import { el } from "./dom.js";

/**
 * Resolves display metadata for one named limit, combining server schemas and status fallbacks.
 *
 * @param {object | null | undefined} metaLimits Limit metadata map returned by `/ui/api/meta`.
 * @param {string} name Limit identifier such as `max_seats` or `verbose`.
 * @param {*} fallbackVal Current value from `/status` used if metadata is absent.
 * @returns {{ value: *, default: *, help: string, runtime: boolean, type: string, minimum: number }}
 *     Normalized field descriptor for rendering and input validation.
 */
export function resolveLimitMetadata(metaLimits, name, fallbackVal) {
  const raw = metaLimits ? metaLimits[name] : null;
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

/**
 * Creates the limits settings panel controller for rendering and synchronizing runtime controls.
 *
 * @param {object} deps Collaborators supplied by the main browser client coordinator.
 * @param {object} deps.els DOM references containing `limitsList`.
 * @param {() => object | null} deps.getStatus Returns the latest session status payload.
 * @param {() => object | null} deps.getMeta Returns cached hub metadata from `/ui/api/meta`.
 * @param {(cmd: string) => Promise<void>} deps.sendLine Dispatches `/set` updates to the hub.
 * @returns {{ render: () => void, resetAndRender: () => void, sync: (statusLimits: object) => void }}
 *     Panel rendering and synchronization entry points.
 */
export function createLimitsPanel({ els, getStatus, getMeta, sendLine }) {
  let rendered = false;

  function render() {
    const status = getStatus();
    const meta = getMeta();
    const statusLimits = (status && status.limits) || {};
    const metaLimits = (meta && meta.limits) || {};
    const names = Object.keys(metaLimits).length ? Object.keys(metaLimits) : Object.keys(statusLimits);
    els.limitsList.replaceChildren();
    if (!names.length) {
      els.limitsList.appendChild(el("p", "text-slate-500 italic", "No limit metadata available."));
      return;
    }
    rendered = true;

    for (const name of names) {
      const info = resolveLimitMetadata(metaLimits, name, statusLimits[name]);
      const currentVal = statusLimits[name] !== undefined ? statusLimits[name] : info.value;
      const isEnded = status && status.state === "ended";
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

  function resetAndRender() {
    rendered = false;
    render();
  }

  function sync(statusLimits) {
    if (!rendered) {
      render();
      return;
    }
    const status = getStatus();
    const meta = getMeta();
    const metaLimits = (meta && meta.limits) || {};
    const isEnded = status && status.state === "ended";
    for (const [name, value] of Object.entries(statusLimits)) {
      const input = els.limitsList.querySelector(`[data-limit-input="${CSS.escape(name)}"]`);
      if (!input) continue;
      const info = resolveLimitMetadata(metaLimits, name, value);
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

  return { render, resetAndRender, sync };
}
