/**
 * Requests sidebar drawer for picking, parameterizing, previewing, and sending versioned prompt templates.
 *
 * Fetches template metadata from `/human/requests`, keeps parameter values and edited-preview state
 * isolated behind `createRequestsDrawer`, and dispatches `/request` commands when the generated
 * preview is unmodified or posts manually edited preview text directly as a human line.
 */

import { el } from "./dom.js";

/**
 * Expands named placeholders inside a template body once for live preview rendering.
 *
 * Literal braces written as double braces become single braces, and user values are never
 * re-scanned for additional placeholders. Unfilled parameters keep their braces visible.
 *
 * @param {string} body Raw Markdown template body with named placeholders.
 * @param {Record<string, string> | null | undefined} values Current form values keyed by parameter.
 * @returns {string} Preview text with supplied values substituted once.
 */
export function renderTemplatePreview(body, values) {
  const source = String(body ?? "");
  const map = values && typeof values === "object" ? values : {};
  return source.replace(/\{\{|\}\}|\{([a-zA-Z_][a-zA-Z0-9_-]*)\}/g, (match, name) => {
    if (match === "{{") return "{";
    if (match === "}}") return "}";
    if (Object.hasOwn(map, name)) {
      const val = String(map[name] ?? "").trim();
      if (val) return val;
    }
    return match;
  });
}

/**
 * Lists required parameter names whose trimmed form values are currently empty.
 *
 * @param {{ params?: Array<{ name: string, required?: boolean }> } | null | undefined} template Selected template descriptor.
 * @param {Record<string, string> | null | undefined} values Current form values keyed by parameter.
 * @returns {string[]} Missing required parameter names in template order.
 */
export function missingRequiredParams(template, values) {
  if (!template || !Array.isArray(template.params)) return [];
  const map = values && typeof values === "object" ? values : {};
  return template.params
    .filter((p) => p.required && !String(map[p.name] ?? "").trim())
    .map((p) => p.name);
}

/**
 * Wraps a command argument in double quotes when spaces, quotes, or backslashes are present.
 *
 * @param {string} raw Trimmed parameter value to serialize.
 * @returns {string} Shell-style token safe for `shlex.split` on the hub.
 */
function quoteArgValue(raw) {
  if (!raw || /[\s"'\\]/.test(raw)) {
    return `"${raw.replace(/\\/g, "\\\\").replace(/"/g, '\\"')}"`;
  }
  return raw;
}

/**
 * Builds a `/request` slash command line from a template and current form values.
 *
 * Parameters left equal to their frontmatter default are omitted so the dispatched command
 * stays concise.
 *
 * @param {{ name: string, params?: Array<{ name: string, default?: string | null, required?: boolean }> }} template Selected template descriptor.
 * @param {Record<string, string> | null | undefined} values Current form values keyed by parameter.
 * @returns {string} Full `/request` command line ready for `/human/line`.
 */
export function formatRequestCommand(template, values) {
  const map = values && typeof values === "object" ? values : {};
  const parts = ["/request", String(template.name)];
  for (const param of template.params || []) {
    const val = String(map[param.name] ?? "").trim();
    if (!val) continue;
    const defVal = param.default === null || param.default === undefined ? "" : String(param.default).trim();
    if (param.required || val !== defVal) {
      parts.push(`${param.name}=${quoteArgValue(val)}`);
    }
  }
  return parts.join(" ");
}

/**
 * Creates the requests sidebar drawer controller managing template loading, parameter fields, and preview state.
 *
 * @param {object} deps Collaborators supplied by the main browser client coordinator.
 * @param {object} deps.els DOM references for request picker, parameter container, preview box, and action buttons.
 * @param {() => boolean} [deps.isEnded] Reports whether the session has ended.
 * @param {(line: string) => Promise<boolean>} deps.sendLine Dispatches `/request` or edited text to `/human/line`.
 * @param {string} [deps.fetchUrl="/human/requests"] Endpoint serving template metadata.
 * @param {string} [deps.focusUrl="/human/focus"] Endpoint updating the session focus text.
 * @returns {object} Methods to load templates, sync session state, query selection, save focus, and bind events.
 */
export function createRequestsDrawer({
  els,
  isEnded,
  sendLine,
  fetchUrl = "/human/requests",
  focusUrl = "/human/focus",
}) {
  let templates = [];
  let loadErrors = [];
  let selectedName = "";
  let values = {};
  let previewEdited = false;
  let sending = false;
  let lastSavedFocus = "";
  let savingFocus = false;

  function focusInputHasFocus() {
    const active = typeof document !== "undefined" ? document.activeElement : null;
    return Boolean(els.focusInput && active === els.focusInput);
  }

  function setFocusStatus(text, isError = false) {
    if (!els.focusStatus) return;
    els.focusStatus.textContent = text || "";
    els.focusStatus.classList.remove("text-slate-500", "text-emerald-400", "text-rose-400");
    if (isError) {
      els.focusStatus.classList.add("text-rose-400");
    } else if (text === "Saved" || text === "Cleared") {
      els.focusStatus.classList.add("text-emerald-400");
    } else {
      els.focusStatus.classList.add("text-slate-500");
    }
  }

  function updateFocusControlsState() {
    if (!els.focusInput) return;
    const ended = Boolean(isEnded && isEnded());
    els.focusInput.disabled = ended || savingFocus;
  }

  function selectedTemplate() {
    return templates.find((t) => t.name === selectedName) || null;
  }

  function setNote(text, isError = false) {
    if (!els.requestsNote) return;
    if (!text) {
      els.requestsNote.textContent = "";
      els.requestsNote.classList.add("hidden");
      els.requestsNote.classList.remove("text-rose-300", "text-amber-300", "text-slate-400");
      return;
    }
    els.requestsNote.textContent = text;
    els.requestsNote.classList.remove("hidden", "text-rose-300", "text-amber-300", "text-slate-400");
    els.requestsNote.classList.add(isError ? "text-rose-300" : "text-slate-400");
  }

  function updateControlsState() {
    const ended = Boolean(isEnded && isEnded());
    const tpl = selectedTemplate();
    const missing = missingRequiredParams(tpl, values);
    const previewVal = els.requestsPreview ? els.requestsPreview.value.trim() : "";

    if (els.requestsSelect) {
      els.requestsSelect.disabled = ended || sending || templates.length === 0;
    }
    if (els.requestsParams) {
      for (const input of els.requestsParams.querySelectorAll("[data-request-param]")) {
        input.disabled = ended || sending;
      }
    }
    if (els.requestsPreview) {
      els.requestsPreview.disabled = ended || sending || !tpl;
    }
    if (els.requestsResetBtn) {
      els.requestsResetBtn.disabled = ended || sending || !tpl || !previewEdited;
    }
    if (els.requestsSendBtn) {
      els.requestsSendBtn.disabled =
        ended ||
        sending ||
        !tpl ||
        (previewEdited ? !previewVal : missing.length > 0);
    }
    updateFocusControlsState();
  }

  function updatePreviewFromParams() {
    const tpl = selectedTemplate();
    if (!els.requestsPreview) return;
    if (!tpl) {
      els.requestsPreview.value = "";
      updateControlsState();
      return;
    }
    if (!previewEdited) {
      els.requestsPreview.value = renderTemplatePreview(tpl.body, values);
    }
    updateControlsState();
  }

  function initValuesForTemplate(tpl) {
    values = {};
    if (!tpl) return;
    for (const param of tpl.params || []) {
      values[param.name] =
        param.default === null || param.default === undefined ? "" : String(param.default);
    }
  }

  function renderSelectedTemplate({ resetValues }) {
    const tpl = selectedTemplate();
    if (resetValues) {
      initValuesForTemplate(tpl);
      previewEdited = false;
    }
    if (els.requestsHelp) {
      els.requestsHelp.textContent = tpl ? tpl.help : "No request templates found in requests/.";
    }
    if (els.requestsParams) {
      els.requestsParams.textContent = "";
      if (tpl) {
        for (const param of tpl.params || []) {
          const row = el("label", "block space-y-1");
          const labelRow = el("span", "flex items-center justify-between text-[11px] text-slate-300");
          const title = el("span", "font-mono", param.required ? `${param.name} *` : param.name);
          labelRow.appendChild(title);
          if (!param.required && param.default !== null && param.default !== undefined) {
            labelRow.appendChild(el("span", "text-slate-500", `default: ${param.default}`));
          }
          row.appendChild(labelRow);

          const input = document.createElement("input");
          input.type = "text";
          input.dataset.requestParam = param.name;
          input.value = values[param.name] || "";
          input.placeholder = param.required ? `Enter ${param.name}...` : String(param.default || "");
          input.autocomplete = "off";
          input.className =
            "block w-full rounded-md border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500 disabled:opacity-50";
          row.appendChild(input);
          els.requestsParams.appendChild(row);
        }
      }
    }
    if (!previewEdited) {
      if (loadErrors.length) {
        setNote(`Template error: ${loadErrors[0]}`, true);
      } else {
        setNote("");
      }
    }
    updatePreviewFromParams();
  }

  function renderSelectOptions() {
    if (els.requestsCount) {
      els.requestsCount.textContent = String(templates.length);
    }
    if (!els.requestsSelect) return;
    els.requestsSelect.textContent = "";
    if (!templates.length) {
      const emptyOpt = document.createElement("option");
      emptyOpt.value = "";
      emptyOpt.textContent = "No templates";
      els.requestsSelect.appendChild(emptyOpt);
      selectedName = "";
      return;
    }
    for (const tpl of templates) {
      const opt = document.createElement("option");
      opt.value = tpl.name;
      opt.textContent = `${tpl.name} — ${tpl.title}`;
      els.requestsSelect.appendChild(opt);
    }
    if (!templates.some((t) => t.name === selectedName)) {
      selectedName = templates[0].name;
    }
    els.requestsSelect.value = selectedName;
  }

  async function load() {
    try {
      const resp = await fetch(fetchUrl);
      if (!resp.ok) return;
      const data = await resp.json();
      const prevName = selectedName;
      templates = Array.isArray(data.requests) ? data.requests : [];
      loadErrors = Array.isArray(data.errors) ? data.errors : [];
      renderSelectOptions();
      const changedTemplate = selectedName !== prevName;
      if (changedTemplate) {
        renderSelectedTemplate({ resetValues: true });
      } else {
        // Preserve in-progress form edits across background refreshes unless the selection changed.
        const tpl = selectedTemplate();
        if (tpl && Object.keys(values).length === 0) {
          initValuesForTemplate(tpl);
        }
        renderSelectedTemplate({ resetValues: false });
      }
    } catch (_err) {
      // Transient fetch failures are ignored until reconnect triggers load().
    }
  }

  async function submit() {
    const tpl = selectedTemplate();
    if (!tpl || sending) return false;
    if (isEnded && isEnded()) return false;

    let line = "";
    if (previewEdited) {
      line = els.requestsPreview ? els.requestsPreview.value.trim() : "";
      if (!line) {
        setNote("Edited preview cannot be empty.", true);
        updateControlsState();
        return false;
      }
    } else {
      const missing = missingRequiredParams(tpl, values);
      if (missing.length > 0) {
        setNote(`Fill required parameter(s): ${missing.join(", ")}.`, true);
        updateControlsState();
        return false;
      }
      line = formatRequestCommand(tpl, values);
    }

    sending = true;
    updateControlsState();
    try {
      const ok = await sendLine(line);
      if (ok) {
        previewEdited = false;
        initValuesForTemplate(tpl);
        renderSelectedTemplate({ resetValues: true });
      }
      return Boolean(ok);
    } finally {
      sending = false;
      updateControlsState();
    }
  }

  async function saveFocus() {
    if (!els.focusInput || savingFocus) return false;
    if (isEnded && isEnded()) return false;
    const next = els.focusInput.value.trim();
    if (next === lastSavedFocus) {
      els.focusInput.value = next;
      return true;
    }
    savingFocus = true;
    setFocusStatus("Saving...");
    updateFocusControlsState();
    try {
      const resp = await fetch(focusUrl, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ focus: next }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || !data.ok) {
        setFocusStatus(data.text || `Save failed (HTTP ${resp.status})`, true);
        return false;
      }
      lastSavedFocus = typeof data.focus === "string" ? data.focus : next;
      els.focusInput.value = lastSavedFocus;
      setFocusStatus(lastSavedFocus ? "Saved" : "Cleared");
      return true;
    } catch (_err) {
      setFocusStatus("Save failed", true);
      return false;
    } finally {
      savingFocus = false;
      updateFocusControlsState();
    }
  }

  function syncFromStatus(status) {
    updateControlsState();
    updateFocusControlsState();
    if (els.focusInput && status && typeof status.focus === "string") {
      lastSavedFocus = status.focus;
      if (!focusInputHasFocus() && !savingFocus) {
        els.focusInput.value = status.focus;
      }
    }
  }

  function bindEvents() {
    if (els.focusInput) {
      els.focusInput.addEventListener("blur", () => {
        saveFocus();
      });
      els.focusInput.addEventListener("input", () => {
        if (els.focusStatus && els.focusStatus.textContent) {
          setFocusStatus("");
        }
      });
      els.focusInput.addEventListener("keydown", (event) => {
        if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
          event.preventDefault();
          saveFocus();
        }
      });
    }
    if (els.requestsSelect) {
      els.requestsSelect.addEventListener("change", () => {
        selectedName = els.requestsSelect.value;
        renderSelectedTemplate({ resetValues: true });
      });
    }
    if (els.requestsParams) {
      els.requestsParams.addEventListener("input", (event) => {
        const target = event.target;
        if (!target || !target.dataset || !target.dataset.requestParam) return;
        values[target.dataset.requestParam] = target.value;
        if (previewEdited) {
          setNote("Preview edited manually; Reset applies parameter changes.", false);
          updateControlsState();
        } else {
          setNote(loadErrors.length ? `Template error: ${loadErrors[0]}` : "", Boolean(loadErrors.length));
          updatePreviewFromParams();
        }
      });
    }
    if (els.requestsPreview) {
      els.requestsPreview.addEventListener("input", () => {
        previewEdited = true;
        setNote("Preview edited manually — Send posts preview text directly.", false);
        updateControlsState();
      });
      els.requestsPreview.addEventListener("keydown", (event) => {
        if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
          event.preventDefault();
          submit();
        }
      });
    }
    if (els.requestsResetBtn) {
      els.requestsResetBtn.addEventListener("click", () => {
        previewEdited = false;
        setNote(loadErrors.length ? `Template error: ${loadErrors[0]}` : "", Boolean(loadErrors.length));
        updatePreviewFromParams();
      });
    }
    if (els.requestsSendBtn) {
      els.requestsSendBtn.addEventListener("click", () => {
        submit();
      });
    }
  }

  return {
    load,
    submit,
    saveFocus,
    syncFromStatus,
    bindEvents,
    isPreviewEdited: () => previewEdited,
  };
}
