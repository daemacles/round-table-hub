#!/usr/bin/env python3
"""Reports citations a branch adds to markdown files that point at nothing.

Seats cite commits and transcript entries in notes, specs, and review logs, and missing
citations were a common review finding (independent review proposal 2; gold-list task F3).
This script checks quoted commit hashes against git and checks transcript entry numbers
against a hub transcript file when provided or discovered under transcripts.

Two kinds of finding apply to lines the working tree adds against BASE:

  - a commit hash quoted as inline code, outside fenced code, comments, and managed blocks,
    that names no commit in git while ignoring repo-qualified tokens;
  - a transcript entry cited as `#N`, `entry N`, or `entries N and M` / `N to M` whose
    number is below 1 or past the last entry of the transcript.

A line that is right as written opts out with `citations: allow`.

Usage:
    python3 scripts/check_citations.py --diff BASE [--transcript PATH]

Prints findings as `path:line: reason`, then a summary line naming scope. Exit codes: 0
clean or no changed markdown lines, 1 with findings, 2 for usage or git/transcript errors.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

ALLOW_MARK = "citations: allow"

# Inline code span holding 7 to 40 lowercase hex digits matching `_HEX_SPAN` in hash_check.py.
_HEX_SPAN = re.compile(r"`([0-9a-f]{7,40})`")

# Opening or closing fenced code block matching the other markdown gates.
_FENCE = re.compile(r"^\s*(```|~~~)")

# Managed dexiotites blocks that an installer rewrites outside a branch author's control.
_MANAGED_BEGIN = "<!-- dexiotites:begin"
_MANAGED_END = "<!-- dexiotites:end"

# Transcript entry citations like `#3922`, `entry 3922`, `entries 3927 and 3941`, or `517 to 521`.
_HASH_ENTRY = re.compile(r"(?<![\w&/])#(\d{2,7})\b")
_WORD_ENTRIES = re.compile(
    r"\bentr(?:y|ies)\s+((?:\d+(?:,\s*|\s+(?:and|to)\s+|\s*-\s*)?)+)"
)
_NUMBER = re.compile(r"\d+")

# Timeout for single git commit-lookup calls in seconds.
GIT_TIMEOUT_S = 10

# Predicate testing whether a candidate hex token resolves to a git commit.
CommitExists = Callable[[str], bool]


def cited_entries(line: str) -> list[int]:
    """Extracts cited transcript entry numbers from one markdown line.

    Parses both hash-prefixed references and prose forms such as entry or entries ranges,
    preserving appearance order without duplicates.

    Args:
        line: Single markdown source line.

    Returns:
        Deduplicated entry numbers in first-seen order.
    """
    found: dict[int, None] = {}
    for match in _HASH_ENTRY.finditer(line):
        found.setdefault(int(match.group(1)))
    for match in _WORD_ENTRIES.finditer(line):
        for number in _NUMBER.findall(match.group(1)):
            found.setdefault(int(number))
    return list(found)


def quoted_hashes(line: str) -> list[str]:
    """Extracts inline-code commit hash candidates from one markdown line.

    Excludes all-digit spans so quoted counts or IDs are not misread as commit hashes.

    Args:
        line: Single markdown source line outside fenced blocks.

    Returns:
        Deduplicated lowercase hex tokens containing at least one letter `a` through `f`.
    """
    found: dict[str, None] = {}
    for token in _HEX_SPAN.findall(line):
        if any(c in "abcdef" for c in token):
            found.setdefault(token)
    return list(found)


def skipped_lines(text: str) -> set[int]:
    """Collects line numbers excluded from citation checks across one document.

    Excludes fenced code lines, HTML comments, and dexiotites managed blocks so examples
    and installer boilerplate never raise citation findings.

    Args:
        text: Complete markdown document text.

    Returns:
        Set of one-based line numbers to skip.
    """
    inside: set[int] = set()
    fenced = False
    in_comment = False
    managed = False
    for number, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.rstrip()
        if _FENCE.match(stripped):
            fenced = not fenced
            inside.add(number)
            continue
        if fenced:
            inside.add(number)
            continue
        if stripped.startswith(_MANAGED_BEGIN):
            managed = True
            inside.add(number)
            continue
        if stripped.startswith(_MANAGED_END):
            managed = False
            inside.add(number)
            continue
        if managed:
            inside.add(number)
            continue
        if in_comment or stripped.lstrip().startswith("<!--"):
            in_comment = not stripped.lstrip().endswith("-->")
            inside.add(number)
    return inside


def fenced_lines(text: str) -> set[int]:
    """Returns one-based line numbers inside or bounding fenced code blocks.

    Args:
        text: Complete markdown document text.

    Returns:
        Set of one-based line numbers belonging to fenced blocks.
    """
    inside: set[int] = set()
    fenced = False
    for number, line in enumerate(text.splitlines(), start=1):
        if _FENCE.match(line):
            fenced = not fenced
            inside.add(number)
        elif fenced:
            inside.add(number)
    return inside


def check_lines(
    path: str,
    added: dict[int, str],
    skip: set[int],
    commit_exists: CommitExists,
    last_entry: int | None,
) -> list[str]:
    """Verifies commit hashes and transcript entries on added markdown lines.

    Args:
        path: Display file path for diagnostic messages.
        added: Mapping of one-based line numbers to added line text.
        skip: Line numbers excluded by `skipped_lines` or `fenced_lines`.
        commit_exists: Predicate returning true when a hex token resolves in git.
        last_entry: Highest transcript sequence number, or `None` to skip entry ceiling checks.

    Returns:
        Ordered list of findings formatted as `path:line: reason`.
    """
    findings: list[str] = []
    for number in sorted(added):
        line = added[number]
        if number in skip or ALLOW_MARK in line:
            continue
        for token in quoted_hashes(line):
            if not commit_exists(token):
                findings.append(
                    f"{path}:{number}: `{token}` names no commit here - read the hash from git,"
                    " or write repo@hash for another repository"
                )
        for entry in cited_entries(line):
            if entry < 1:
                findings.append(
                    f"{path}:{number}: entry {entry} must be at least 1 - cite an entry that exists"
                )
            elif last_entry is not None and entry > last_entry:
                findings.append(
                    f"{path}:{number}: entry {entry} is past the transcript's last entry"
                    f" {last_entry} - cite an entry that exists"
                )
    return findings


def discover_transcript(repo: Path) -> Path | None:
    """Finds the newest session transcript file under a repository if present.

    Args:
        repo: Repository root directory.

    Returns:
        Path to the most recently modified transcript JSONL file, or `None` if absent.
    """
    folder = repo / "transcripts"
    if not folder.is_dir():
        return None
    candidates = [
        p
        for p in folder.glob("*.jsonl")
        if p.is_file() and not p.name.endswith("-human-queue.jsonl")
    ]
    if not candidates:
        return None
    candidates.sort(key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
    return candidates[0]


def last_transcript_entry(path: Path) -> int:
    """Reads the highest sequence number from a hub transcript JSONL file.

    Args:
        path: Transcript file path in newline-delimited JSON format.

    Returns:
        Integer sequence number of the last valid entry.

    Raises:
        SystemExit: The transcript cannot be read or contains no integer `seq` entry.
    """
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        raise SystemExit(f"citations: cannot read transcript {path}: {exc}") from exc
    for raw in reversed(lines):
        try:
            seq = json.loads(raw).get("seq")
        except ValueError, AttributeError:
            continue
        if isinstance(seq, int):
            return seq
    raise SystemExit(f"citations: transcript {path} holds no entry with a seq")


def git_commit_exists(repo: Path) -> CommitExists:
    """Creates a commit existence predicate backed by git object lookup.

    Fails open on timeout so a slow repository does not reject valid citations.

    Args:
        repo: Git repository root directory.

    Returns:
        Callable taking a candidate hash prefix and returning whether git finds a commit.
    """

    def exists(token: str) -> bool:
        try:
            done = subprocess.run(
                ["git", "cat-file", "-e", f"{token}^{{commit}}"],
                cwd=repo,
                capture_output=True,
                timeout=GIT_TIMEOUT_S,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return True
        return done.returncode == 0

    return exists


def _added_lines():
    """Loads the diff line parser from the sibling markdown wrap script.

    Returns:
        The `added_lines` function shared across markdown gates.

    Raises:
        SystemExit: Sibling script is missing or cannot be loaded.
    """
    module_path = Path(__file__).resolve().parent / "check_md_wrap.py"
    spec = importlib.util.spec_from_file_location("check_md_wrap", module_path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"citations: cannot read the diff parser from {module_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.added_lines


def main(argv: list[str]) -> int:
    """Checks added markdown lines against git commits and optional transcript history.

    Args:
        argv: Command-line arguments excluding the program name.

    Returns:
        0 when clean or nothing to check, 1 with findings, 2 on argument or read errors.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--diff", required=True, metavar="BASE", help="revision to diff against"
    )
    parser.add_argument(
        "--transcript", type=Path, help="hub transcript to check entries against"
    )
    args = parser.parse_args(argv)
    repo = Path.cwd()
    transcript_path = (
        args.transcript if args.transcript is not None else discover_transcript(repo)
    )
    try:
        last_entry = (
            last_transcript_entry(transcript_path)
            if transcript_path is not None
            else None
        )
    except SystemExit as exc:
        print(exc, file=sys.stderr)
        return 2
    added_by_file = _added_lines()(args.diff, ("*.md",), cwd=repo)
    if not added_by_file:
        print("citations: no markdown files changed")
        return 0
    exists = git_commit_exists(repo)
    findings: list[str] = []
    for name in sorted(added_by_file):
        try:
            text = (repo / name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        findings += check_lines(
            name, added_by_file[name], skipped_lines(text), exists, last_entry
        )
    for finding in findings:
        print(finding)
    scope = (
        "hashes and entries"
        if last_entry is not None
        else "hashes only, no transcript found (entry checks skipped)"
    )
    if findings:
        print(
            f"{len(findings)} finding(s) ({scope}). Fix the citation, or mark a line that is"
            f" right as written with `{ALLOW_MARK}`."
        )
        return 1
    print(f"citations: no findings ({len(added_by_file)} files, {scope})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
