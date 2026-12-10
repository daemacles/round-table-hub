"""Builds a self-contained static HTML replay page from a transcript file.

Reads a JSON Lines session transcript without modifying it, optionally slices
entries by sequence range, attaches computed channel names, and embeds the
entries alongside the browser client's formatting stylesheets and scripts.
The resulting single HTML file opens directly over ``file://`` with no server,
no network requests, and no sidebar or live-session controls.

Usage:
    uv run python scripts/replay_html.py TRANSCRIPT [SEQ_START] [SEQ_END] [-o FILE]
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from roundtable import channels
from roundtable.engine import HUMAN
from roundtable.entry import Entry
from roundtable.web import STATIC_DIR

_IMPORT_LINE_RE = re.compile(
    r"^import\s+(?:(?:\{[\s\S]*?\}|[^;\n]+?)\s+from\s+)?['\"][^'\n]+['\"];?\s*$",
    re.MULTILINE,
)
_EXPORT_PREFIX_RE = re.compile(
    r"^export\s+(?=(?:async\s+)?function\b|const\b|let\b|var\b|class\b)",
    re.MULTILINE,
)
_SCRIPT_CLOSE_RE = re.compile(r"</script", re.IGNORECASE)
_STYLE_CLOSE_RE = re.compile(r"</style", re.IGNORECASE)
_MATH_RE = re.compile(r"\$\$[\s\S]+?\$\$|(?<!\\)\$(?!\s)[^$\n]+?(?<!\s)\$")
_MERMAID_RE = re.compile(r"^[ \t]*(?:`{3,}|~{3,})[ \t]*mermaid\b", re.IGNORECASE | re.MULTILINE)
_KATEX_FONT_URL_RE = re.compile(r"url\((fonts/[^)]+\.woff2)\)")


def load_entries_readonly(path: Path) -> list[Entry]:
    """Read all complete transcript entries from disk without altering the file.

    Tolerates an incomplete trailing line left by an unacknowledged crash by
    warning on standard error and skipping that partial tail, unlike the hub's
    startup loader which truncates damaged tails on disk.

    Args:
        path: Path to the session transcript file.

    Returns:
        Parsed entries in file order.

    Raises:
        OSError: The transcript file cannot be read.
        ValueError: A complete line contains invalid JSON or missing fields.
    """
    raw = path.read_bytes()
    lines = raw.split(b"\n")
    tail = lines.pop()
    entries: list[Entry] = []
    for line_no, line in enumerate(lines, start=1):
        try:
            entries.append(Entry.from_json(json.loads(line)))
        except (ValueError, KeyError) as exc:
            raise ValueError(f"{path}: line {line_no} is unreadable: {exc}") from exc
    if tail:
        try:
            entries.append(Entry.from_json(json.loads(tail)))
        except (ValueError, KeyError):
            print(
                f"warning: {path}: ignoring incomplete trailing line in read-only mode",
                file=sys.stderr,
            )
    return entries


def slice_entries(
    entries: Sequence[Entry],
    seq_start: int | None = None,
    seq_end: int | None = None,
) -> list[Entry]:
    """Filter transcript entries to an inclusive sequence range.

    Args:
        entries: Ordered transcript entries to filter.
        seq_start: Optional inclusive lower sequence bound.
        seq_end: Optional inclusive upper sequence bound.

    Returns:
        Matching entries preserving original order.
    """
    return [
        entry
        for entry in entries
        if (seq_start is None or entry.seq >= seq_start)
        and (seq_end is None or entry.seq <= seq_end)
    ]


def serialize_entry(entry: Entry) -> dict[str, Any]:
    """Convert one entry into the JSON shape expected by the browser transcript view.

    Attaches the derived ``channel`` label used by the channel filter tabs
    because on-disk lines omit computed channel names.

    Args:
        entry: Transcript entry to serialize.

    Returns:
        JSON-serializable dictionary matching the live events payload.
    """
    return {**entry.to_json(), "channel": channels.classify(entry).value}


def escape_inline_json(data: Any) -> str:
    """Serialize data as JSON safe to embed inside an HTML script tag.

    Args:
        data: JSON-serializable object or list.

    Returns:
        Compact JSON text with closing script prefixes and line separators escaped.
    """
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return (
        raw.replace("</", "<\\/")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def escape_inline_script(source: str) -> str:
    """Neutralize closing script tags inside inlined JavaScript code.

    Args:
        source: Raw JavaScript source text.

    Returns:
        Script text safe for embedding in an HTML script element.
    """
    return _SCRIPT_CLOSE_RE.sub(r"<\\/script", source)


def escape_inline_style(source: str) -> str:
    """Neutralize closing style tags inside inlined CSS code.

    Args:
        source: Raw stylesheet text.

    Returns:
        Stylesheet text safe for embedding in an HTML style element.
    """
    return _STYLE_CLOSE_RE.sub(r"<\\/style", source)


def flatten_es_module(source: str) -> str:
    """Strip module imports and exports so browser files share one non-module scope.

    Allows the existing client modules to run inside a single inline script over
    ``file://`` where browsers block ES module imports across origin rules.

    Args:
        source: Contents of one client ES module file.

    Returns:
        Plain script body with top-level imports removed and declarations unexported.
    """
    stripped = _IMPORT_LINE_RE.sub("", source)
    return _EXPORT_PREFIX_RE.sub("", stripped).strip()


def _inline_katex_css(vendor_katex_dir: Path) -> str:
    """Read KaTeX CSS and embed referenced ``woff2`` fonts as data URIs when present."""
    css = (vendor_katex_dir / "katex.min.css").read_text(encoding="utf-8")

    def _replace_font(match: re.Match[str]) -> str:
        rel_path = match.group(1)
        font_file = vendor_katex_dir / rel_path
        if not font_file.is_file():
            return match.group(0)
        encoded = base64.b64encode(font_file.read_bytes()).decode("ascii")
        return f"url(data:font/woff2;base64,{encoded})"

    return _KATEX_FONT_URL_RE.sub(_replace_font, css)


def _needs_katex(entries: Sequence[Entry]) -> bool:
    """Return whether any entry in the slice contains inline or display math markers."""
    return any(_MATH_RE.search(entry.text) for entry in entries)


def _needs_mermaid(entries: Sequence[Entry]) -> bool:
    """Return whether any entry in the slice contains a fenced Mermaid code block."""
    return any(_MERMAID_RE.search(entry.text) for entry in entries)


def _format_slice_badge(
    source_name: str,
    entries: Sequence[Entry],
    seq_start: int | None,
    seq_end: int | None,
) -> str:
    """Format a concise summary badge describing the file name and sequence span."""
    if seq_start is not None or seq_end is not None:
        lo = str(seq_start) if seq_start is not None else "1"
        hi = str(seq_end) if seq_end is not None else "end"
        span = f"#{lo}..#{hi}"
    elif entries:
        span = f"#{entries[0].seq}..#{entries[-1].seq}"
    else:
        span = "empty"
    noun = "entry" if len(entries) == 1 else "entries"
    return f"{source_name} · {span} · {len(entries)} {noun}"


def render_replay_html(
    entries: Sequence[Entry],
    *,
    source_name: str = "transcript.jsonl",
    human_name: str = HUMAN,
    seq_start: int | None = None,
    seq_end: int | None = None,
    static_dir: Path = STATIC_DIR,
) -> str:
    """Render a sliced sequence of entries into one standalone HTML document.

    Reuses the browser client's compiled stylesheet and formatting modules
    without any sidebar, composer, or live server polling. Vendor bundles for
    KaTeX and Mermaid are included only when the slice actually uses them.

    Args:
        entries: Transcript entries to render, already sliced to the target range.
        source_name: Display label for the source transcript filename.
        human_name: Participant name treated as the human speaker in cards and mentions.
        seq_start: Optional inclusive lower sequence bound for the header badge.
        seq_end: Optional inclusive upper sequence bound for the header badge.
        static_dir: Directory containing compiled CSS and client JS assets.

    Returns:
        Complete UTF-8 HTML document string ready for writing to disk or stdout.
    """
    app_css = escape_inline_style((static_dir / "app.css").read_text(encoding="utf-8"))
    marked_js = escape_inline_script(
        (static_dir / "vendor" / "marked.min.js").read_text(encoding="utf-8")
    )
    purify_js = escape_inline_script(
        (static_dir / "vendor" / "purify.min.js").read_text(encoding="utf-8")
    )

    katex_style_block = ""
    katex_script_block = ""
    if _needs_katex(entries):
        katex_dir = static_dir / "vendor" / "katex"
        katex_css = escape_inline_style(_inline_katex_css(katex_dir))
        katex_js = escape_inline_script(
            (katex_dir / "katex.min.js").read_text(encoding="utf-8")
        )
        katex_style_block = f"  <style>\n{katex_css}\n  </style>\n"
        katex_script_block = f"  <script>\n{katex_js}\n  </script>\n"

    mermaid_script_block = ""
    if _needs_mermaid(entries):
        mermaid_js = escape_inline_script(
            (static_dir / "vendor" / "mermaid.min.js").read_text(encoding="utf-8")
        )
        mermaid_script_block = f"  <script>\n{mermaid_js}\n  </script>\n"

    client_modules = "\n\n".join(
        flatten_es_module((static_dir / name).read_text(encoding="utf-8"))
        for name in ("dom.js", "time.js", "render.js", "transcript.js")
    )

    replay_payload = escape_inline_json(
        {
            "human": human_name,
            "entries": [serialize_entry(entry) for entry in entries],
        }
    )

    bootstrap = """
const SPEAKER_STYLES = [
  { badge: "bg-cyan-950 text-cyan-300 border-cyan-800", border: "border-l-cyan-500" },
  { badge: "bg-fuchsia-950 text-fuchsia-300 border-fuchsia-800", border: "border-l-fuchsia-500" },
  { badge: "bg-amber-950 text-amber-300 border-amber-800", border: "border-l-amber-500" },
  { badge: "bg-sky-950 text-sky-300 border-sky-800", border: "border-l-sky-500" },
  { badge: "bg-rose-950 text-rose-300 border-rose-800", border: "border-l-rose-500" },
];

const rawData = document.getElementById("replay-data").textContent || "{}";
const payload = JSON.parse(rawData);
const entries = Array.isArray(payload.entries) ? payload.entries : [];
const human = typeof payload.human === "string" && payload.human ? payload.human : "jim";
const seenSeqs = new Set();
const speakerColors = new Map();
let maxKnownSeq = 0;
for (const entry of entries) {
  if (typeof entry.seq === "number" && entry.seq > maxKnownSeq) {
    maxKnownSeq = entry.seq;
  }
}

const els = {
  toggleAllSectionsBtn: document.getElementById("toggle-all-sections-btn"),
  transcript: document.getElementById("transcript"),
  transcriptFilterInput: document.getElementById("transcript-filter-input"),
  transcriptFilterCount: document.getElementById("transcript-filter-count"),
  transcriptFilterError: document.getElementById("transcript-filter-error"),
  transcriptFilterClear: document.getElementById("transcript-filter-clear"),
  channelTabs: Array.from(document.querySelectorAll("[data-channel-tab]")),
  emptyState: document.getElementById("empty-state"),
  jumpLatestBtn: document.getElementById("jump-latest-btn"),
};

function styleForSpeaker(speaker) {
  if (!speakerColors.has(speaker)) {
    const idx = speakerColors.size % SPEAKER_STYLES.length;
    speakerColors.set(speaker, SPEAKER_STYLES[idx]);
  }
  return speakerColors.get(speaker);
}

if (window.mermaid && typeof window.mermaid.initialize === "function") {
  window.mermaid.initialize({
    startOnLoad: false,
    theme: "dark",
    securityLevel: "strict",
  });
}

const renderer = createMessageRenderer({
  uiBase: "",
  getHumanName: () => human,
  getMaxKnownSeq: () => maxKnownSeq,
  hasSeenSeq: (seq) => seenSeqs.has(seq),
  onMermaidSettled: () => {},
});

const transcript = createTranscriptView({
  els,
  getSessionKey: () => null,
  initSessionForEntry: () => {},
  getHumanName: () => human,
  getSpeakerStyle: styleForSpeaker,
  isSeenSeq: (seq) => seenSeqs.has(seq),
  markSeenSeq: (seq) => {
    seenSeqs.add(seq);
    if (seq > maxKnownSeq) maxKnownSeq = seq;
  },
  renderMentionsInDom: renderer.renderMentionsInDom,
  renderSeqLinksInDom: renderer.renderSeqLinksInDom,
  renderMessageBody: renderer.renderMessageBody,
  makeSeqMetaSpan,
});

transcript.bindEvents();
for (const entry of entries) {
  transcript.appendEntry(entry);
}
transcript.restoreReadingPosition();
if (!parseHashSeq() && els.transcript) {
  els.transcript.scrollTop = 0;
}
"""

    combined_script = escape_inline_script(
        f'(() => {{\n"use strict";\n\n{client_modules}\n\n{bootstrap.strip()}\n}})();'
    )
    badge_text = html.escape(_format_slice_badge(source_name, entries, seq_start, seq_end))
    title_text = html.escape(f"Round Table Hub — Replay ({source_name})")

    return (
        "<!DOCTYPE html>\n"
        '<html lang="en" class="dark">\n'
        "<head>\n"
        '  <meta charset="utf-8">\n'
        '  <meta name="viewport" content="width=device-width, initial-scale=1.0">\n'
        f"  <title>{title_text}</title>\n"
        f"{katex_style_block}"
        f"  <style>\n{app_css}\n  </style>\n"
        "</head>\n"
        '<body class="h-screen bg-slate-950 text-slate-100 antialiased flex flex-col overflow-hidden">\n'
        '  <header class="shrink-0 border-b border-slate-800 bg-slate-900/95 px-4 py-2.5">\n'
        '    <div class="flex flex-wrap items-center justify-between gap-3">\n'
        '      <div class="flex flex-wrap items-center gap-2.5 min-w-0">\n'
        '        <h1 class="text-sm font-semibold tracking-tight text-slate-100">Round Table Hub</h1>\n'
        '        <span class="inline-flex items-center rounded-md bg-slate-800 px-2 py-0.5 text-xs font-medium uppercase tracking-wide text-slate-300 border border-slate-700">replay</span>\n'
        f'        <span id="replay-summary" class="text-xs font-mono text-slate-400">{badge_text}</span>\n'
        "      </div>\n"
        '      <div class="flex items-center gap-2">\n'
        '        <button id="toggle-all-sections-btn" type="button" class="hidden items-center gap-1 rounded-md border border-slate-700 bg-slate-800 px-2.5 py-1 text-xs font-medium text-slate-200 hover:bg-slate-700 transition-colors cursor-pointer">Collapse all</button>\n'
        "      </div>\n"
        "    </div>\n"
        "  </header>\n\n"
        '  <main class="flex-1 flex flex-col min-w-0 min-h-0">\n'
        '    <div class="shrink-0 border-b border-slate-800 bg-slate-900/95 px-4 py-1.5 flex items-center gap-2">\n'
        '      <div role="group" aria-label="Show one channel" class="flex shrink-0 rounded-md border border-slate-700 overflow-hidden text-xs">\n'
        '        <button type="button" data-channel-tab="all" aria-pressed="true" class="px-2 py-1 text-slate-300 hover:bg-slate-800 aria-pressed:bg-indigo-600 aria-pressed:text-white cursor-pointer">All</button>\n'
        '        <button type="button" data-channel-tab="work" aria-pressed="false" title="Tasks, reviews, merges and asks" class="px-2 py-1 border-l border-slate-700 text-slate-300 hover:bg-slate-800 aria-pressed:bg-indigo-600 aria-pressed:text-white cursor-pointer">Work</button>\n'
        '        <button type="button" data-channel-tab="ops" aria-pressed="false" title="Restarts, pauses, timeouts and other hub events" class="px-2 py-1 border-l border-slate-700 text-slate-300 hover:bg-slate-800 aria-pressed:bg-indigo-600 aria-pressed:text-white cursor-pointer">Ops</button>\n'
        '        <button type="button" data-channel-tab="discussion" aria-pressed="false" title="Design, analysis and questions" class="px-2 py-1 border-l border-slate-700 text-slate-300 hover:bg-slate-800 aria-pressed:bg-indigo-600 aria-pressed:text-white cursor-pointer">Discussion</button>\n'
        "      </div>\n"
        '      <label for="transcript-filter-input" class="sr-only">Filter transcript entries by regex</label>\n'
        '      <input id="transcript-filter-input" type="search" autocomplete="off" spellcheck="false" placeholder="Filter posts by regex (e.g. T255, r619, #2542, {error,fail})..." class="flex-1 min-w-0 rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500">\n'
        '      <span id="transcript-filter-count" class="hidden text-xs font-mono text-slate-400 shrink-0"></span>\n'
        '      <span id="transcript-filter-error" class="hidden text-xs text-rose-400 shrink-0"></span>\n'
        '      <button id="transcript-filter-clear" type="button" class="hidden rounded-md border border-slate-700 bg-slate-800 hover:bg-slate-700 px-2.5 py-1 text-xs font-medium text-slate-200 cursor-pointer shrink-0">Clear</button>\n'
        "    </div>\n"
        '    <div class="relative flex-1 min-h-0">\n'
        '      <div id="transcript" class="h-full overflow-y-auto px-4 py-4 space-y-2.5" role="log">\n'
        '        <div id="empty-state" class="text-center text-sm text-slate-500 py-12">\n'
        "          No entries in this slice.\n"
        "        </div>\n"
        "      </div>\n"
        '      <button id="jump-latest-btn" type="button" class="hidden absolute bottom-3 right-5 rounded-full bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-medium px-3 py-1.5 shadow-lg border border-indigo-400/30 cursor-pointer">\n'
        "        Jump to latest\n"
        "      </button>\n"
        "    </div>\n"
        "  </main>\n\n"
        f'  <script id="replay-data" type="application/json">{replay_payload}</script>\n'
        f"  <script>\n{marked_js}\n  </script>\n"
        f"  <script>\n{purify_js}\n  </script>\n"
        f"{katex_script_block}"
        f"{mermaid_script_block}"
        f"  <script>\n{combined_script}\n  </script>\n"
        "</body>\n"
        "</html>\n"
    )


def build_parser() -> argparse.ArgumentParser:
    """Create the command-line argument parser for transcript HTML replay.

    Returns:
        Configured argument parser instance.
    """
    parser = argparse.ArgumentParser(
        prog="replay_html.py",
        description="Render a session transcript slice to a standalone static HTML file.",
    )
    parser.add_argument("transcript", type=Path, help="Path to the .jsonl transcript file.")
    parser.add_argument(
        "seq_start",
        nargs="?",
        type=int,
        default=None,
        help="Optional first sequence number to include.",
    )
    parser.add_argument(
        "seq_end",
        nargs="?",
        type=int,
        default=None,
        help="Optional last sequence number to include.",
    )
    parser.add_argument(
        "--output",
        "-o",
        default=None,
        help="Destination HTML file path, or '-' to write to stdout.",
    )
    parser.add_argument(
        "--human",
        default=HUMAN,
        help="Participant name highlighted as the human speaker.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Parse arguments, render the replay HTML, and write it to disk or stdout.

    Args:
        argv: Optional command-line argument list without program name.

    Returns:
        Exit status zero on success, two on bad arguments, or one on read errors.
    """
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    if args.seq_start is not None and args.seq_start < 1:
        print("error: seq_start must be at least 1", file=sys.stderr)
        return 2
    if args.seq_end is not None and args.seq_end < 1:
        print("error: seq_end must be at least 1", file=sys.stderr)
        return 2
    if (
        args.seq_start is not None
        and args.seq_end is not None
        and args.seq_start > args.seq_end
    ):
        print("error: seq_start cannot exceed seq_end", file=sys.stderr)
        return 2
    if not args.transcript.is_file():
        print(f"error: transcript not found: {args.transcript}", file=sys.stderr)
        return 2

    try:
        entries = load_entries_readonly(args.transcript)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    sliced = slice_entries(entries, args.seq_start, args.seq_end)
    output_html = render_replay_html(
        sliced,
        source_name=args.transcript.name,
        human_name=args.human,
        seq_start=args.seq_start,
        seq_end=args.seq_end,
    )

    if args.output is None or args.output == "-":
        sys.stdout.write(output_html)
    else:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(output_html, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
