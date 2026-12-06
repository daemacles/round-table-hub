#!/usr/bin/env python3
"""Antigravity pre-invocation hook that reports context compaction to the hub.

Reads the Antigravity hook JSON payload from stdin and scans `transcriptPath`
for system compaction checkpoints. Posts once per new checkpoint to
`/compacted`, always printing an empty JSON object and exiting zero so the
harness never blocks.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_HUB_URL = "http://127.0.0.1:8765"
COMPACTION_PREFIX = "# Resuming from a compaction"
POST_TIMEOUT_S = 3.0


def latest_compaction_checkpoint(transcript_path: Path) -> str | None:
    """Return a fingerprint for the newest compaction checkpoint in a log.

    Args:
        transcript_path: Path to the session JSONL transcript file.

    Returns:
        Stable fingerprint string for the latest compaction checkpoint, or
        `None` when the file is missing or holds no compaction checkpoint.
    """
    if not transcript_path.is_file():
        return None
    latest: str | None = None
    try:
        lines = transcript_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        if obj.get("type") != "CHECKPOINT" or obj.get("source") != "SYSTEM":
            continue
        content = str(obj.get("content", "")).lstrip()
        if not content.startswith(COMPACTION_PREFIX):
            continue
        latest = f"{obj.get('step_index')}:{obj.get('created_at', '')}"
    return latest


def state_file_path(state_dir: Path, conversation_id: str) -> Path:
    """Build a filesystem-safe state path for one conversation.

    Args:
        state_dir: Directory storing per-conversation checkpoint markers.
        conversation_id: Conversation identifier from the hook payload, or an
            empty string when omitted.

    Returns:
        Path to the state file holding the last reported checkpoint key.
    """
    safe_id = re.sub(r"[^A-Za-z0-9._-]", "_", conversation_id or "default")
    return state_dir / f"antigravity-{safe_id}.state"


def post_compacted(
    hub_url: str, seat: str, timeout_s: float = POST_TIMEOUT_S
) -> bool:
    """Send a compaction notification for one seat to the hub.

    Args:
        hub_url: Base HTTP URL of the roundtable hub.
        seat: Registered seat name to report.
        timeout_s: Request timeout in seconds, strictly positive.

    Returns:
        `True` when the hub answered with a 2xx–4xx status so the checkpoint
        should not retry, or `False` on transport failures or 5xx responses.
    """
    url = f"{hub_url.rstrip('/')}/compacted"
    body = json.dumps({"seat": seat}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return 200 <= resp.status < 500
    except urllib.error.HTTPError as exc:
        return 400 <= exc.code < 500
    except (urllib.error.URLError, OSError, TimeoutError):
        return False


def handle_payload(
    payload: dict[str, object],
    seat: str,
    hub_url: str,
    state_dir: Path,
) -> bool:
    """Check one hook payload and report a new compaction checkpoint at most once.

    Args:
        payload: Parsed JSON object supplied to the hook on stdin.
        seat: Seat name to include in the hub request; empty disables sending.
        hub_url: Base HTTP URL of the roundtable hub.
        state_dir: Directory where sent checkpoint fingerprints are persisted.

    Returns:
        `True` if `/compacted` was notified cleanly for a new checkpoint.
    """
    if not seat:
        return False
    raw_path = payload.get("transcriptPath")
    if not isinstance(raw_path, str) or not raw_path:
        return False
    checkpoint = latest_compaction_checkpoint(Path(raw_path))
    if checkpoint is None:
        return False

    conv_id = str(payload.get("conversationId") or "default")
    marker = state_file_path(state_dir, conv_id)
    try:
        last_sent = marker.read_text(encoding="utf-8").strip()
    except OSError:
        last_sent = ""
    if checkpoint == last_sent:
        return False

    if not post_compacted(hub_url, seat):
        return False
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        marker.write_text(checkpoint, encoding="utf-8")
    except OSError:
        pass
    return True


def main(argv: list[str] | None = None) -> int:
    """Run the Antigravity hook command and always report success to the harness.

    Args:
        argv: Optional CLI argument list; defaults to process arguments.

    Returns:
        Always `0`, after writing an empty JSON object to stdout, so hook
        invocations never block the agent turn.
    """
    parser = argparse.ArgumentParser(
        description="Report Antigravity compaction checkpoints to the roundtable hub."
    )
    parser.add_argument(
        "--seat",
        default=os.environ.get("ROUNDTABLE_SEAT", ""),
        help="Seat name passed to POST /compacted.",
    )
    parser.add_argument(
        "--hub",
        default=os.environ.get("ROUNDTABLE_HUB_URL", DEFAULT_HUB_URL),
        help="Base URL of the roundtable hub.",
    )
    parser.add_argument(
        "--state-dir",
        default=os.environ.get("ROUNDTABLE_HOOK_STATE_DIR", ""),
        help="Directory holding per-conversation sent-checkpoint markers.",
    )
    args = parser.parse_args(argv)

    raw_stdin = sys.stdin.read()
    try:
        parsed = json.loads(raw_stdin) if raw_stdin.strip() else {}
    except json.JSONDecodeError:
        parsed = {}
    payload: dict[str, object] = parsed if isinstance(parsed, dict) else {}

    state_dir = (
        Path(args.state_dir)
        if args.state_dir
        else Path(tempfile.gettempdir()) / "roundtable-hooks"
    )
    handle_payload(payload, args.seat, args.hub, state_dir)
    sys.stdout.write("{}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
