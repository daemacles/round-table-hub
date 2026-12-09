/**
 * Transcript message body and callout rendering helpers for the browser client.
 *
 * Handles Markdown parsing, KaTeX token extraction, lazy Mermaid hydration, participant mention
 * badges, sequence links, and Ask callout styling inside native ES modules.
 */

import { el } from "./dom.js";

/**
 * Escapes regular expression metacharacters in literal user or speaker strings.
 *
 * @param {string} str Raw literal text.
 * @returns {string} Pattern-safe escaped string.
 */
export function escapeRegExp(str) {
  return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

const LANG_INFO_RE = /^[ \t]*[A-Za-z][A-Za-z0-9_+#-]*[ \t]*$/;

/**
 * Finds the first backtick run of at least the requested length on a line.
 *
 * @param {string} line Single line of Markdown text.
 * @param {number} minLen Minimum consecutive backticks to match.
 * @param {number} startCol Zero-based character index to begin scanning.
 * @returns {{ start: number, len: number } | null} Match span, or `null` when absent.
 */
function findBacktickRun(line, minLen, startCol) {
  let i = startCol;
  while (i < line.length) {
    if (line[i] !== "`") {
      i += 1;
      continue;
    }
    const start = i;
    while (i < line.length && line[i] === "`") i += 1;
    const len = i - start;
    if (len >= minLen) return { start, len };
  }
  return null;
}

/**
 * Finds the next backtick run matching an exact length on the same line.
 *
 * @param {string} line Single line of Markdown text.
 * @param {number} exactLen Exact consecutive backticks to match.
 * @param {number} startCol Zero-based character index to begin scanning.
 * @returns {number} End index immediately past the match, or `-1` when absent.
 */
function findExactBacktickEnd(line, exactLen, startCol) {
  let i = startCol;
  while (i < line.length) {
    if (line[i] !== "`") {
      i += 1;
      continue;
    }
    const start = i;
    while (i < line.length && line[i] === "`") i += 1;
    if (i - start === exactLen) return i;
  }
  return -1;
}

/**
 * Emits a closing fence line, splitting inline prefix code and trailing prose onto separate lines.
 *
 * @param {string[]} out Destination array of normalized Markdown lines.
 * @param {string} before Text before the closing backticks on the line.
 * @param {string} fence Closing backtick delimiter string.
 * @param {string} after Text after the closing backticks on the line.
 */
function pushClosingSplit(out, before, fence, after) {
  const codePart = before.replace(/[ \t]+$/, "");
  if (codePart) out.push(codePart);
  out.push(fence);
  const prosePart = after.trimStart();
  if (prosePart) out.push(prosePart);
}

/**
 * Normalizes multi-line chat-style backtick blocks into standard CommonMark fenced blocks.
 *
 * @param {*} rawText Raw entry text, coerced to string when non-nullish.
 * @returns {string} Normalized Markdown with line-start opening and standalone closing fences.
 */
export function normalizeMultilineFences(rawText) {
  const lines = String(rawText ?? "").replace(/\r\n?/g, "\n").split("\n");
  const out = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const open = /^([ \t]*)(`{3,}|~{3,})(.*)$/.exec(line);
    if (open) {
      const indent = open[1];
      const marker = open[2];
      const fenceChar = marker[0];
      const fenceLen = marker.length;
      const rest = open[3];

      if (fenceChar === "~") {
        const tildeCloseRe = new RegExp(`^[ \\t]*~{${fenceLen},}[ \\t]*$`);
        out.push(line);
        i += 1;
        while (i < lines.length) {
          out.push(lines[i]);
          if (tildeCloseRe.test(lines[i])) {
            i += 1;
            break;
          }
          i += 1;
        }
        continue;
      }

      if (!findBacktickRun(rest, fenceLen, 0)) {
        const standaloneCloseRe = new RegExp(`^[ \\t]*\`{${fenceLen},}[ \\t]*$`);
        const isValidHeader = rest.trim() === "" || LANG_INFO_RE.test(rest);
        if (isValidHeader) {
          let stdClose = -1;
          for (let j = i + 1; j < lines.length; j += 1) {
            if (standaloneCloseRe.test(lines[j])) {
              stdClose = j;
              break;
            }
          }
          if (stdClose !== -1) {
            for (let j = i; j <= stdClose; j += 1) out.push(lines[j]);
            i = stdClose + 1;
            continue;
          }
        }

        const trailingCloseRe = new RegExp(`^(.*?)(\`{${fenceLen},})([ \\t]*)$`);
        let closeIdx = -1;
        let closeMatch = null;
        for (let k = i + 1; k < lines.length; k += 1) {
          if (standaloneCloseRe.test(lines[k])) {
            closeIdx = k;
            closeMatch = { standalone: true };
            break;
          }
          const trail = trailingCloseRe.exec(lines[k]);
          if (trail) {
            closeIdx = k;
            closeMatch = { before: trail[1], fence: trail[2], after: trail[3] };
            break;
          }
          if (!isValidHeader) {
            const mid = findBacktickRun(lines[k], fenceLen, 0);
            if (mid) {
              closeIdx = k;
              closeMatch = {
                before: lines[k].slice(0, mid.start),
                fence: lines[k].slice(mid.start, mid.start + mid.len),
                after: lines[k].slice(mid.start + mid.len),
              };
              break;
            }
          }
        }

        if (isValidHeader) {
          out.push(line);
        } else {
          out.push(`${indent}${marker}`);
          out.push(rest);
        }
        if (closeIdx === -1) {
          for (let k = i + 1; k < lines.length; k += 1) out.push(lines[k]);
          break;
        }
        for (let k = i + 1; k < closeIdx; k += 1) out.push(lines[k]);
        if (closeMatch.standalone) {
          out.push(lines[closeIdx]);
        } else {
          pushClosingSplit(out, closeMatch.before, closeMatch.fence, closeMatch.after);
        }
        i = closeIdx + 1;
        continue;
      }
    }

    if (/^[ \t]*>/.test(line)) {
      out.push(line);
      i += 1;
      continue;
    }

    let col = 0;
    let handledMid = false;
    while (col < line.length) {
      if (line[col] !== "`") {
        col += 1;
        continue;
      }
      const start = col;
      while (col < line.length && line[col] === "`") col += 1;
      const runLen = col - start;
      if (runLen < 3) {
        const exactEnd = findExactBacktickEnd(line, runLen, col);
        if (exactEnd !== -1) col = exactEnd;
        continue;
      }
      const sameEnd = findBacktickRun(line, runLen, col);
      if (sameEnd) {
        col = sameEnd.start + sameEnd.len;
        continue;
      }
      let closeIdx = -1;
      let closeRun = null;
      for (let k = i + 1; k < lines.length; k += 1) {
        const hit = findBacktickRun(lines[k], runLen, 0);
        if (hit) {
          closeIdx = k;
          closeRun = hit;
          break;
        }
      }
      if (closeIdx === -1) break;

      const prefix = line.slice(0, start).replace(/[ \t]+$/, "");
      if (prefix) out.push(prefix);
      const fence = "`".repeat(runLen);
      const rest = line.slice(start + runLen);
      if (rest.trim() === "" || LANG_INFO_RE.test(rest)) {
        out.push(`${fence}${rest}`);
      } else {
        out.push(fence);
        out.push(rest);
      }
      for (let k = i + 1; k < closeIdx; k += 1) out.push(lines[k]);
      pushClosingSplit(
        out,
        lines[closeIdx].slice(0, closeRun.start),
        fence,
        lines[closeIdx].slice(closeRun.start + closeRun.len)
      );
      i = closeIdx + 1;
      handledMid = true;
      break;
    }
    if (!handledMid) {
      out.push(line);
      i += 1;
    }
  }
  return out.join("\n");
}

/**
 * Splits fenced code blocks from prose, replaces TeX math spans with placeholders, and isolates
 * leading `Ask:` directives in agent posts so Markdown renders them as separate callouts.
 *
 * @param {*} rawText Raw entry text, coerced to string when non-nullish.
 * @param {boolean} isHuman True for human entries, which skip `Ask:` block isolation.
 * @returns {{ prepared: string, mathBlocks: Array<{ display: boolean, tex: string }> }} Prepared
 *     Markdown source and extracted math blocks in token order.
 */
export function extractMathAndIsolateAsk(rawText, isHuman) {
  const mathBlocks = [];
  const lines = normalizeMultilineFences(rawText).split("\n");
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

/**
 * Builds an entry header metadata span containing a permalink anchor and round badge.
 *
 * @param {number} seq Transcript entry sequence number.
 * @param {number} round Round number recorded on the entry.
 * @param {string} cls CSS classes applied to the wrapping span.
 * @returns {HTMLElement} Metadata span containing the sequence link and round label.
 */
export function makeSeqMetaSpan(seq, round, cls) {
  const span = el("span", cls);
  const anchor = el("a", "text-slate-400 underline", `#${seq}`);
  anchor.setAttribute("href", `#${seq}`);
  anchor.dataset.seqAnchor = String(seq);
  anchor.title = `Link to #${seq}`;
  span.appendChild(anchor);
  span.appendChild(document.createTextNode(` r${round}`));
  return span;
}

/**
 * Creates a message body renderer bound to session lookup and scroll callbacks.
 *
 * Encapsulates lazy Mermaid script loading state and pending diagram counters privately.
 *
 * @param {object} deps Collaborators supplied by the main client coordinator.
 * @param {string} deps.uiBase Base URL prefix used to lazy-load vendor assets.
 * @param {() => string} deps.getHumanName Returns the configured human participant name.
 * @param {() => number} deps.getMaxKnownSeq Returns the highest transcript sequence known.
 * @param {(seq: number) => boolean} deps.hasSeenSeq Reports whether a sequence has rendered.
 * @param {() => void} deps.onMermaidSettled Called after Mermaid hydration finishes rendering.
 * @returns {{ renderMentionsInDom: Function, renderSeqLinksInDom: Function, renderMessageBody: Function }}
 *     DOM rendering entry points for transcript messages and passes.
 */
export function createMessageRenderer({
  uiBase,
  getHumanName,
  getMaxKnownSeq,
  hasSeenSeq,
  onMermaidSettled,
}) {
  let mermaidPromise = null;
  let mermaidCounter = 0;
  let mermaidPending = 0;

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
    if (mermaidPromise) return mermaidPromise;
    mermaidPromise = new Promise((resolve, reject) => {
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
    return mermaidPromise;
  }

  function hydrateMermaidBlocks(container) {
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

    mermaidPending += jobs.length;
    document.documentElement.dataset.rtMermaidPending = String(mermaidPending);

    loadMermaid()
      .then(async (mermaid) => {
        for (const job of jobs) {
          const id = `rt-mermaid-${++mermaidCounter}`;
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
            mermaidPending = Math.max(0, mermaidPending - 1);
            document.documentElement.dataset.rtMermaidPending = String(mermaidPending);
          }
        }
        onMermaidSettled();
      })
      .catch(() => {
        mermaidPending = Math.max(0, mermaidPending - jobs.length);
        document.documentElement.dataset.rtMermaidPending = String(mermaidPending);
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
    const human = getHumanName();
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

  // Turn `#123` prose references and standalone inline `<code>#123</code>` citations into
  // clickable in-page jump links, skipping fenced `<pre>` blocks, multi-token code spans,
  // existing links (including URLs like `.../ui/#851`), math, and out-of-range numbers.
  function renderSeqLinksInDom(container) {
    const upper = getMaxKnownSeq();
    const isValidSeq = (seq) =>
      Number.isSafeInteger(seq) && seq >= 1 && (hasSeenSeq(seq) || seq <= upper);
    const makeSeqLink = (seq, label) => {
      const link = el("a", "rt-seq-link font-mono text-indigo-300 underline", label);
      link.setAttribute("href", `#${seq}`);
      link.dataset.seqLink = String(seq);
      return link;
    };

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

    for (const textNode of targets) {
      const value = textNode.nodeValue;
      const frag = document.createDocumentFragment();
      let lastIdx = 0;
      let changed = false;
      seqRe.lastIndex = 0;
      let match = seqRe.exec(value);
      while (match) {
        const seq = Number(match[1]);
        if (isValidSeq(seq)) {
          if (match.index > lastIdx) {
            frag.appendChild(document.createTextNode(value.slice(lastIdx, match.index)));
          }
          frag.appendChild(makeSeqLink(seq, match[0]));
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

    for (const codeEl of container.querySelectorAll("code")) {
      if (codeEl.closest("pre, a, .katex, .rt-mermaid-box, .rt-mention, .rt-seq-link")) {
        continue;
      }
      if (codeEl.childNodes.length !== 1 || codeEl.firstChild.nodeType !== Node.TEXT_NODE) {
        continue;
      }
      const value = codeEl.firstChild.nodeValue || "";
      const match = /^(\s*)#(\d+)(\s*)$/.exec(value);
      if (!match) continue;
      const seq = Number(match[2]);
      if (!isValidSeq(seq)) continue;
      const frag = document.createDocumentFragment();
      if (match[1]) frag.appendChild(document.createTextNode(match[1]));
      frag.appendChild(makeSeqLink(seq, `#${match[2]}`));
      if (match[3]) frag.appendChild(document.createTextNode(match[3]));
      codeEl.replaceChild(frag, codeEl.firstChild);
    }
  }

  function highlightAgentCallouts(container) {
    const human = getHumanName();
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

  function renderMessageBody(rawText, isHuman, _shouldScroll, mentions) {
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
    hydrateMermaidBlocks(container);
    renderMentionsInDom(container, mentions);
    renderSeqLinksInDom(container);
    if (!isHuman) {
      highlightAgentCallouts(container);
    }
    return container;
  }

  return { renderMentionsInDom, renderSeqLinksInDom, renderMessageBody };
}
