/**
 * Message composer input controller, completion menu, history navigation, and line dispatch.
 *
 * Owns input auto-resizing, slash-command and `@mention` completions, up/down input history,
 * reply banner rendering, `/human/line` delivery with offline outbox fallback, and image
 * attachment: a picked image is uploaded to the hub's `/media/` route and its Markdown link
 * inserted into the message (Jim, transcript entry 3713; `docs/plans/SPEC.md`, "Images in posts").
 */

import { el } from "./dom.js";
import { parseHumanLineResponse } from "./outbox.js";

// Extensions the hub's media route stores; `src/roundtable/media.py` holds the same list.
const MEDIA_EXTENSIONS = ["png", "jpg", "jpeg", "gif", "webp"];

/**
 * Chooses the name an attached image is stored under, so each upload gets a name of its own.
 *
 * The hub never replaces a stored name, so the same file attached twice must not reuse one.
 *
 * @param {string} fileName The picked file's own name, as the browser reports it.
 * @param {string} stamp A short lowercase letters-and-digits string unique to this upload.
 * @returns {string | null} A bare name the media route accepts, or `null` when the file's
 *     extension is not an image type the hub stores.
 */
export function mediaUploadName(fileName, stamp) {
  const dot = fileName.lastIndexOf(".");
  const ext = dot >= 0 ? fileName.slice(dot + 1).toLowerCase() : "";
  if (!MEDIA_EXTENSIONS.includes(ext)) return null;
  // Keep the readable part of the name in the media route's alphabet, capped well under its
  // length limit with room for the stamp.
  const base =
    fileName
      .slice(0, dot)
      .replace(/[^A-Za-z0-9_-]+/g, "-")
      .replace(/^[^A-Za-z0-9]+/, "")
      .replace(/-+$/, "")
      .slice(0, 60) || "image";
  return `${base}-${stamp}.${ext}`;
}

/**
 * Builds candidate mention completion items from the active seat roster and human moderator.
 *
 * @param {Array<object> | null | undefined} roster Active seat descriptors from `/status`.
 * @param {string | null | undefined} human Human moderator name shown alongside seats.
 * @param {number} replaceStart Inclusive character index in the input where `@` begins.
 * @param {number} replaceEnd Exclusive character index in the input at the cursor.
 * @param {string} query Text typed after `@`, or empty string for all candidates.
 * @returns {Array<{ kind: string, label: string, detail: string, insert: string, search: string, replaceStart: number, replaceEnd: number }>}
 *     Filtered mention items ordered by seat position then moderator.
 */
export function buildMentionCandidates(roster, human, replaceStart, replaceEnd, query) {
  const items = [];
  const entries = roster || [];
  entries.forEach((seat, idx) => {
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
  const moderator = human || "jim";
  items.push({
    kind: "mention",
    label: `@${moderator}`,
    detail: "human moderator",
    insert: `@${moderator}`,
    search: moderator.toLowerCase(),
    replaceStart,
    replaceEnd,
  });
  const q = (query || "").toLowerCase();
  if (!q) return items;
  return items.filter(
    (item) => item.label.slice(1).toLowerCase().startsWith(q) || item.search.includes(q)
  );
}

/**
 * Builds recipient completion items for the seat named after `/msg`, without `@`.
 *
 * `/msg` takes a bare seat name, so these items insert the name alone; the human
 * moderator is not offered because a private line goes to a seat, not to the table.
 *
 * @param {Array<object> | null | undefined} roster Active seat descriptors from `/status`.
 * @param {number} replaceStart Inclusive character index where the recipient token begins.
 * @param {number} replaceEnd Exclusive character index in the input at the cursor.
 * @param {string} query Text typed after `/msg `, or empty string for all candidates.
 * @returns {Array<{ kind: string, label: string, detail: string, insert: string, search: string, replaceStart: number, replaceEnd: number }>}
 *     Filtered recipient items ordered by seat position.
 */
export function buildMsgRecipientCandidates(roster, replaceStart, replaceEnd, query) {
  const items = (roster || []).map((seat, idx) => ({
    kind: "mention",
    label: seat.name,
    detail: `seat ${idx + 1}${seat.description ? ` — ${seat.description}` : ""}`,
    insert: seat.name,
    search: `${seat.name} ${idx + 1}`.toLowerCase(),
    replaceStart,
    replaceEnd,
  }));
  const q = (query || "").toLowerCase();
  if (!q) return items;
  return items.filter(
    (item) => item.label.toLowerCase().startsWith(q) || item.search.includes(q)
  );
}

/**
 * Resolves slash-command, `/msg` recipient, or mention completion candidates for the
 * current cursor state.
 *
 * @param {string} val Full text currently inside the composer textarea.
 * @param {number | null | undefined} cursor Caret offset within the textarea, or null for end.
 * @param {Array<object> | null | undefined} commands Command metadata list from `/ui/api/meta`.
 * @param {Array<object> | null | undefined} roster Active seat descriptors from `/status`.
 * @param {string | null | undefined} human Human moderator name for mention lookup.
 * @returns {{ typedToken: string, matches: Array<object>, shouldHide: boolean }}
 *     Matched candidates and whether the completion popup should stay hidden.
 */
export function findCompletionCandidates(val, cursor, commands, roster, human) {
  const pos = cursor ?? val.length;
  const beforeCursor = val.slice(0, pos);
  let matches = [];
  let typedToken = "";

  const msgMatch = /^\/msg\s+(\S*)$/.exec(beforeCursor);
  if (msgMatch) {
    typedToken = msgMatch[1];
    matches = buildMsgRecipientCandidates(roster, pos - msgMatch[1].length, pos, msgMatch[1]);
  } else if (val.startsWith("/") && !val.includes(" ") && !val.includes("\n")) {
    typedToken = val;
    const commandList = commands || [];
    const prefix = val.toLowerCase();
    matches = commandList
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
      const replaceStart = pos - tokenWithAt.length;
      matches = buildMentionCandidates(roster, human, replaceStart, pos, query);
    }
  }

  const shouldHide =
    !matches.length || (matches.length === 1 && matches[0].insert === typedToken);
  return { typedToken, matches, shouldHide };
}

/**
 * Creates the composer controller managing input resizing, completions, history, and line sending.
 *
 * @param {object} deps Collaborators supplied by the main browser client coordinator.
 * @param {object} deps.els DOM elements for `lineInput`, `composerForm`, `slashMenu`, and `repliesBar`.
 * @param {() => object | null} deps.getStatus Returns the latest status snapshot.
 * @param {() => object | null} deps.getMeta Returns cached hub metadata.
 * @param {() => string} deps.getHumanName Returns the resolved human moderator name.
 * @param {() => boolean} deps.isConnected Reports whether the hub event loop is connected.
 * @param {object} deps.outbox Offline message queue controller.
 * @param {() => Promise<void>} deps.refreshStatus Fetches fresh session status after line dispatch.
 * @returns {{ autoResize: () => void, showReply: (ok: boolean, text: string, sourceLine: string) => void, sendLine: (line: string) => Promise<boolean>, bindEvents: () => void }}
 *     Composer lifecycle and submission entry points. `sendLine` resolves to true when the hub
 *     accepted the line or a plain message was queued to send later, and false when the hub
 *     refused it, the line was blank, or a slash command could not reach the hub.
 */
export function createComposerController({
  els,
  getStatus,
  getMeta,
  getHumanName,
  isConnected,
  outbox,
  refreshStatus,
}) {
  const history = [];
  let historyIndex = -1;
  let historyDraft = "";
  let slashMatches = [];
  let slashIndex = 0;

  function autoResize() {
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

  /** Inserts text at the input's cursor, replacing any selection, and keeps focus there. */
  function insertAtCursor(text) {
    const ta = els.lineInput;
    const start = ta.selectionStart ?? ta.value.length;
    const end = ta.selectionEnd ?? start;
    ta.value = ta.value.slice(0, start) + text + ta.value.slice(end);
    ta.selectionStart = ta.selectionEnd = start + text.length;
    ta.focus();
    autoResize();
  }

  /**
   * Uploads a picked image to the hub and puts its Markdown link into the message.
   *
   * @param {File} file The image the human picked.
   * Side effects: shows the hub's refusal, or a network failure, in the replies bar; the
   *     message text is left untouched when the upload fails.
   */
  async function attachImage(file) {
    const name = mediaUploadName(file.name, Date.now().toString(36));
    if (name === null) {
      showReply(false, `Pick a PNG, JPEG, GIF or WebP image; ${file.name} is not one.`, "attach");
      return;
    }
    try {
      const resp = await fetch(`/media/${name}`, { method: "PUT", body: file });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        showReply(false, data.text || `Upload refused (${resp.status}).`, "attach");
        return;
      }
      insertAtCursor(data.markdown);
      showReply(true, `Attached ${file.name}.`, "attach");
    } catch (_err) {
      showReply(false, "Hub unreachable; the image was not attached.", "attach");
    }
  }

  async function sendLine(line) {
    const trimmed = line.trim();
    if (!trimmed) return false;
    const isSlash = trimmed.startsWith("/");
    const isRestart = trimmed.toLowerCase() === "/restart";
    const connected = isConnected();
    if (!isSlash) {
      outbox.load();
    }
    if (!isSlash && (!connected || outbox.hasItems() || outbox.isFlushing())) {
      outbox.enqueue(trimmed);
      if (!connected) {
        showReply(true, "Offline — queued message to send after reconnect.", "queued");
        return true;
      }
      await outbox.flush(true);
      return true;
    }
    if (isSlash && !isRestart && !connected) {
      showReply(
        false,
        "Hub unreachable; slash commands are not queued — retry once reconnected.",
        trimmed.split(" ")[0]
      );
      if (els.lineInput.value === "") {
        els.lineInput.value = trimmed;
        autoResize();
      }
      return false;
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
      return Boolean(data.ok);
    } catch (_err) {
      if (isRestart) {
        showReply(true, "Restart requested; reconnecting...", "/restart");
        return true;
      }
      if (isSlash) {
        showReply(
          false,
          "Hub unreachable; slash commands are not queued — retry once reconnected.",
          trimmed.split(" ")[0]
        );
        if (els.lineInput.value === "") {
          els.lineInput.value = trimmed;
          autoResize();
        }
        return false;
      }
      outbox.enqueue(trimmed);
      outbox.backoff();
      showReply(true, "Hub unreachable — queued message to send after reconnect.", "queued");
      return true;
    }
  }

  function hideSlashMenu() {
    slashMatches = [];
    slashIndex = 0;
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
    autoResize();
    els.lineInput.focus();
  }

  function updateSlashMenu() {
    const val = els.lineInput.value;
    const cursor = els.lineInput.selectionStart ?? val.length;
    const meta = getMeta();
    const status = getStatus();
    const { matches, shouldHide } = findCompletionCandidates(
      val,
      cursor,
      (meta && meta.commands) || [],
      (status && status.roster) || [],
      getHumanName()
    );

    if (shouldHide) {
      hideSlashMenu();
      return;
    }
    slashMatches = matches;
    if (slashIndex >= matches.length) slashIndex = 0;

    els.slashMenu.replaceChildren();
    matches.forEach((item, idx) => {
      const btn = el(
        "button",
        `w-full text-left px-3 py-2 flex items-baseline gap-3 text-xs cursor-pointer ${
          idx === slashIndex ? "bg-indigo-950/80 text-indigo-100" : "hover:bg-slate-800/80 text-slate-200"
        }`
      );
      btn.type = "button";
      btn.setAttribute("role", "option");
      btn.setAttribute("aria-selected", idx === slashIndex ? "true" : "false");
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

  function bindEvents() {
    els.lineInput.addEventListener("input", () => {
      if (historyIndex !== -1) {
        historyIndex = -1;
        historyDraft = "";
      }
      autoResize();
      updateSlashMenu();
    });

    els.lineInput.addEventListener("keydown", (e) => {
      if (!els.slashMenu.classList.contains("hidden") && slashMatches.length) {
        if (e.key === "ArrowDown") {
          e.preventDefault();
          slashIndex = (slashIndex + 1) % slashMatches.length;
          updateSlashMenu();
          return;
        }
        if (e.key === "ArrowUp") {
          e.preventDefault();
          slashIndex = (slashIndex - 1 + slashMatches.length) % slashMatches.length;
          updateSlashMenu();
          return;
        }
        if (e.key === "Tab" || (e.key === "Enter" && !e.shiftKey && !e.isComposing)) {
          e.preventDefault();
          applySlashCompletion(slashMatches[slashIndex]);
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
          history.length &&
          (historyIndex >= 0 || els.lineInput.value === "" || atStart)
        ) {
          e.preventDefault();
          if (historyIndex === -1) {
            historyDraft = els.lineInput.value;
            historyIndex = 0;
          } else if (historyIndex < history.length - 1) {
            historyIndex += 1;
          }
          els.lineInput.value = history[history.length - 1 - historyIndex];
          autoResize();
          return;
        }
        if (e.key === "ArrowDown" && historyIndex >= 0) {
          e.preventDefault();
          if (historyIndex > 0) {
            historyIndex -= 1;
            els.lineInput.value = history[history.length - 1 - historyIndex];
          } else {
            historyIndex = -1;
            els.lineInput.value = historyDraft;
            historyDraft = "";
          }
          autoResize();
        }
      }
    });

    // Looked up here rather than passed in, so a page without the attach control still works.
    const attachBtn = document.getElementById("attach-btn");
    const attachInput = document.getElementById("attach-input");
    if (attachBtn && attachInput) {
      attachBtn.addEventListener("click", () => attachInput.click());
      attachInput.addEventListener("change", async () => {
        const [file] = attachInput.files;
        // Cleared first, so picking the same file again still fires `change`.
        attachInput.value = "";
        if (file) await attachImage(file);
      });
    }

    els.composerForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const line = els.lineInput.value.trim();
      if (!line) return;
      history.push(line);
      if (history.length > 50) history.shift();
      historyIndex = -1;
      historyDraft = "";
      els.lineInput.value = "";
      autoResize();
      hideSlashMenu();
      await sendLine(line);
    });
  }

  return {
    autoResize,
    showReply,
    sendLine,
    attachImage,
    bindEvents,
  };
}
