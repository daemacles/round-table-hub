r"""Checks that markdown prose a change adds stays within a line-width limit.

Long prose lines are hard to read in a terminal and in a side-by-side diff, and a diff that
rewraps a whole paragraph hides the one sentence that changed. So the width is checked on the
lines a change adds, not on every line of a file it touches: a change is never asked to rewrap
prose it did not write (`docs/SOFTWARE-ENGINEERING.md` section 4). `--diff` is the mode the merge
gate in `land.sh` uses; a named file is checked whole, which is what a rewrap task uses
to find what is left over.

A line counts as a finding when it is longer than the limit and could be shortened by breaking
it at a space it already holds. Lines that cannot be broken to fit are passed, because no edit
would satisfy the check: a long URL, a long path, or a table row. Spaces inside an inline code
span or inside a link are not break points, so a line quoting long text or carrying a long
address is passed for the same reason. Code inside a fenced block, and text inside an HTML
comment, are passed for the same reason as an unsplittable line — rewrapping them would change
what they say. So is the block between `<!-- dexiotites:begin` and `<!-- dexiotites:end -->`,
whose width another tool decides and rewrites. So is a heading: its text is one line by
definition, so the only fix there is to choose fewer words.

Two ways to accept a line that is correct as written:

    - put `md-wrap: allow` on the line, in a comment;
    - leave it unsplittable, which the rule above already passes.

The default limit is 80 columns: Jim's setting across his projects, whose terminals are sized for
it (transcript of 2026-12-04, entry 763). `--max` overrides it per run.

The default `--diff` scope skips `.agents/`, `.claude/` and `jim/`: the first two hold tooling
another project writes, and `jim/` holds notes the merge gate commits for Jim, so his prose must
not fail a seat's merge (transcript of 2026-12-04, entries 769 and 771).

Usage:
    python3 scripts/check_md_wrap.py --diff BASE [PATH ...]   the lines BASE..worktree adds
    python3 scripts/check_md_wrap.py DIR [DIR ...]           every markdown file a project owns
    python3 scripts/check_md_wrap.py FILE [FILE ...]          whole files
    python3 scripts/check_md_wrap.py --fix [--diff BASE] [PATH ...]
                                                              wrap eligible lines over the limit
    python3 scripts/check_md_wrap.py --diff BASE --max 100    a different limit (default 80)

A directory is expanded to the markdown files the project owns: those git tracks or would add,
so anything `.gitignore` ignores is left out, minus those the dexiotites installer owns as listed
in `.dexiotites.json`. A seat cannot durably fix an installer-owned file - it says *replaced on
update: do not edit this copy* - so naming one would order an edit the next install overwrites
(transcript entry 1893). The scope is the same `MARKDOWN_SCOPE` `--diff` uses, so a whole-tree run
and a merge run disagree about no file.

`--diff` reads `PATH`, default every `*.md` file, against `BASE` with `git diff`, so a rename or
a deleted file cannot confuse it. `BASE` may be any revision: a commit, a branch, or `HEAD` to
check uncommitted work. With `--fix`, breaks eligible over-long lines at `breakable_chunks`
boundaries while leaving unwrappable lines, headings, tables, fences, and comments untouched.

Prints one line per finding. Exit codes: 0 no findings; 1 findings; 2 bad arguments or git
failed. Requires Python 3.9 or newer, and git for `--diff`.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path

MAX_DEFAULT = 80
ALLOW_MARK = "md-wrap: allow"
# A diff hunk header; group 1 is the first line number in the new version.
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
# Opens or closes a fenced code block: up to three spaces of indent, then three fence characters.
_FENCE = re.compile(r"^ {0,3}(```|~~~)")
# A table row, or the `|---|---|` rule under a header row.
_TABLE_ROW = re.compile(r"^ {0,3}\|")
# A setext-less heading: `#` through `######` and a space. Its text is one line by definition.
_HEADING = re.compile(r"^ {0,3}#{1,6}(?:[ \t]|$)")
# Bound the block a dexiotites install rewrites, whose width is not this project's to set.
_MANAGED_BEGIN = "<!-- dexiotites:begin"
_MANAGED_END = "<!-- dexiotites:end"
# List markers (`- `, `* `, `+ `, `1. `) and blockquote prefix (`> `) kept aligned on wrap.
_LIST_PREFIX = re.compile(r"^((?:[-*+]|\d+\.)\s+|>\s+)")
# The default `--diff` scope in git's pathspec syntax: every markdown file, except the agent
# tooling installed in the project, whose prose is not this project's to set (ruff.toml agrees),
# and except `jim/`, which Jim writes and the merge gate commits on his behalf.
MARKDOWN_SCOPE = (
    "*.md",
    ":(exclude).agents/*",
    ":(exclude).claude/*",
    ":(exclude)jim/*",
)
# The manifest dexiotites writes of the files it installs, keyed by path. Its `files` table is the
# only list of those paths that stays correct across installs, and it is shipped by the installer.
MANIFEST = ".dexiotites.json"
# The top-level directories a whole-tree run leaves alone, matching MARKDOWN_SCOPE for the case
# where the tree is not a git repository and no pathspec can be applied.
TREE_SKIP = (".agents", ".claude", "jim")


def _span_end(line: str, start: int) -> int:
    """Returns the index just past an inline construct, or `start` if there is none.

    Args:
        line: One line of markdown, without its line ending.
        start: Index into `line` of the character that may open a construct: a backtick, `[`, or
            the `!` of an image.

    Returns:
        The index just past the closing backticks, or past the `)` of a link or image. `start`
        when the construct is not closed on this line, since an unclosed marker is ordinary text
        and the spaces after it stay breakable.
    """
    opener = line[start]
    if opener == "`":
        run = len(line[start:]) - len(line[start:].lstrip("`"))
        rest = start + run
        while True:
            hit = line.find("`" * run, rest)
            if hit == -1:
                return start
            if line[hit : hit + run + 1] == "`" * run + "`":
                rest = hit + run  # a longer run is text, not the close
                continue
            return hit + run
    if opener == "!":
        start += 1
        if start == len(line) or line[start] != "[":
            return start - 1
    depth = 0
    index = start
    while index < len(line):
        if line[index] == "[":
            depth += 1
        elif line[index] == "]":
            depth -= 1
            if depth == 0:
                break
        index += 1
    if index == len(line) or index + 1 >= len(line) or line[index + 1] != "(":
        return start
    index += 2
    depth = 1
    while index < len(line):
        if line[index] == "(":
            depth += 1
        elif line[index] == ")":
            depth -= 1
            if depth == 0:
                return index + 1
        index += 1
    return start


def breakable_chunks(line: str) -> list[str]:
    """Splits a markdown line at every space a rewrap could break it at.

    Spaces inside an inline code span, and inside a link or image, are not break points: moving
    them either changes what the line quotes or splits the link's address from its label. Spaces
    anywhere else are break points, so a chunk is the longest stretch a rewrap must keep whole.

    Args:
        line: One line of markdown, without its line ending, and without its indent.

    Returns:
        The pieces that must stay unbroken, in order, without the spaces between them.
    """
    chunks: list[str] = []
    current: list[str] = []
    index = 0
    while index < len(line):
        char = line[index]
        if char.isspace():
            if current:
                chunks.append("".join(current))
                current = []
            index += 1
            continue
        if char in "`[!":
            end = _span_end(line, index)
            if end > index:
                current.append(line[index:end])
                index = end
                continue
        current.append(char)
        index += 1
    if current:
        chunks.append("".join(current))
    return chunks


def wrap_possible(line: str, limit: int) -> bool:
    """Reports whether the line can be rewrapped so every part fits the limit.

    Args:
        line: One line of markdown, without its line ending. Leading spaces count towards the
            width, because a wrapped continuation line keeps its indent.
        limit: The longest allowed line, in characters.

    Returns:
        False when some part that must stay unbroken is too long for a line of its own, so no
        rewrap of this line would pass. True otherwise, including for a line that already fits.
    """
    indent = len(line) - len(line.lstrip(" "))
    if indent >= limit:
        return False
    body = line.strip()
    if not body:
        return True
    return max(len(chunk) for chunk in breakable_chunks(body)) <= limit - indent


def _iter_lines(
    text: str, only: set[int] | None = None
) -> Iterator[tuple[int, str, str, bool]]:
    """Yields each line with its original text and whether wrapping rules apply to it.

    Tracks fenced blocks, HTML comments, and managed blocks across lines outside `only` so a
    partial diff check sees the same context as a full-file pass.

    Args:
        text: Complete markdown file content.
        only: Optional set of one-based line numbers eligible for checking or wrapping.

    Yields:
        Four-tuples of line number, raw line without ending, right-stripped line, and whether
        wrapping rules apply to that line.
    """
    fenced = False
    in_comment = False
    managed = False
    for number, raw_line in enumerate(text.splitlines(), start=1):
        stripped = raw_line.rstrip()
        if _FENCE.match(stripped):
            fenced = not fenced
            yield number, raw_line, stripped, False
            continue
        if stripped.startswith(_MANAGED_BEGIN):
            managed = True
        elif stripped.startswith(_MANAGED_END):
            managed = False
        report = only is None or number in only
        if fenced or managed or not stripped.strip():
            yield number, raw_line, stripped, False
            continue
        if in_comment or stripped.lstrip().startswith("<!--"):
            in_comment = not stripped.lstrip().endswith("-->")
            yield number, raw_line, stripped, False
            continue
        exempt = (
            not report
            or _TABLE_ROW.match(stripped)
            or _HEADING.match(stripped)
            or ALLOW_MARK in stripped
        )
        yield number, raw_line, stripped, not exempt


def check_text(
    text: str, label: str, limit: int, only: set[int] | None = None
) -> list[str]:
    """Lists the over-long prose lines in one file's markdown.

    Args:
        text: The whole file, so that a fence or comment opened above the checked lines is known.
        label: The file's path as it should appear in the messages.
        limit: The longest allowed line, in characters.
        only: Line numbers to report, counted from one. `None` reports every line, which is what
            a whole-file check wants.

    Returns:
        One message per finding, in file order, each starting with `label` and the line number.
        A line holding `ALLOW_MARK` yields nothing.
    """
    findings: list[str] = []
    for number, _raw, stripped, eligible in _iter_lines(text, only):
        if not eligible:
            continue
        width = len(stripped)
        if width > limit and wrap_possible(stripped, limit):
            preview = stripped[:60].rstrip()
            findings.append(f"{label}:{number}: {width} cols over {limit}: {preview}")
    return findings


def wrap_line(line: str, limit: int) -> list[str]:
    """Wraps one eligible markdown line into pieces within `limit` columns.

    Keeps inline code spans and links intact via `breakable_chunks`, preserves leading
    indentation, and aligns list or blockquote continuation lines when chunks fit.

    Args:
        line: Single markdown line without trailing newline.
        limit: Target maximum line width, in characters.

    Returns:
        Wrapped lines in order; returns the original line untouched if empty.
    """
    leading = len(line) - len(line.lstrip(" "))
    indent = " " * leading
    body = line.strip()
    if not body:
        return [line]
    chunks = breakable_chunks(body)
    prefix_match = _LIST_PREFIX.match(body)
    cont_indent = indent
    if prefix_match:
        marker = prefix_match.group(1)
        candidate = indent + (marker if marker.startswith(">") else " " * len(marker))
        if len(chunks) <= 1 or max(len(c) for c in chunks[1:]) <= limit - len(
            candidate
        ):
            cont_indent = candidate

    out: list[str] = []
    current = indent + chunks[0]
    for chunk in chunks[1:]:
        if len(current) + 1 + len(chunk) <= limit:
            current += " " + chunk
        else:
            out.append(current)
            current = cont_indent + chunk
    out.append(current)
    return out


def fix_text(text: str, limit: int, only: set[int] | None = None) -> tuple[str, int]:
    """Rewraps every eligible over-long markdown line in `text` to at most `limit` columns.

    Args:
        text: Complete markdown file text.
        limit: Maximum allowed line width, in characters.
        only: Optional one-based line numbers to rewrite; `None` fixes every eligible line.

    Returns:
        Rewritten text preserving the original trailing newline state and the count of lines
        wrapped. Returns the input text verbatim when zero lines are wrapped.
    """
    out: list[str] = []
    wrapped = 0
    for _number, raw_line, stripped, eligible in _iter_lines(text, only):
        if eligible and len(stripped) > limit and wrap_possible(stripped, limit):
            out.extend(wrap_line(stripped, limit))
            wrapped += 1
        else:
            out.append(raw_line)
    if wrapped == 0:
        return text, 0
    suffix = "\n" if text.endswith("\n") else ""
    return "\n".join(out) + suffix, wrapped


def added_lines(
    base: str, pathspecs: Sequence[str], cwd: Path | None = None
) -> dict[str, dict[int, str]]:
    """Reads the lines a worktree adds against a revision.

    Args:
        base: The revision to compare against, as `git diff` accepts it.
        pathspecs: git pathspecs limiting the diff, such as `("*.md",)`.
        cwd: The repository to read, or `None` for the directory the script runs in.

    Returns:
        Per changed file, the added lines keyed by their number in the new version. Files that
        only lost lines do not appear. Paths are relative to `cwd`.

    Raises:
        SystemExit: If git is missing or the revision does not exist, since neither can be
            reported as a mere finding.
    """
    try:
        done = subprocess.run(
            [
                "git",
                "diff",
                "--no-ext-diff",
                "--no-color",
                "-U0",
                base,
                "--",
                *pathspecs,
            ],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        sys.exit("check_md_wrap: git not found, which --diff needs")
    if done.returncode != 0:
        sys.exit(f"check_md_wrap: git diff failed: {done.stderr.strip()}")
    added: dict[str, dict[int, str]] = {}
    path = None
    new_line = 0
    for raw in done.stdout.splitlines():
        if raw.startswith("+++ b/"):
            path = raw[len("+++ b/") :]
            added.setdefault(path, {})
        elif raw.startswith("@@"):
            hunk = _HUNK.match(raw)
            new_line = int(hunk.group(1)) if hunk else 0
        elif raw.startswith("+") and not raw.startswith("+++"):
            if path is not None and new_line:
                added[path][new_line] = raw[1:]
            new_line += 1
        elif raw.startswith("\\"):
            continue  # `\ No newline at end of file` says nothing about line numbers
        elif raw.startswith(" ") or not raw.startswith("-"):
            new_line += 1
    return added


def installer_owned(root: Path) -> set[str]:
    """Returns the paths the dexiotites installer owns, relative to `root`.

    Args:
        root: The project directory, which may hold a `.dexiotites.json` manifest.

    Returns:
        The paths in the manifest's `files` table, empty when there is no manifest or it cannot be
        read - a missing manifest is ordinary outside an installed project, not an error.
    """
    try:
        manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    files = manifest.get("files") if isinstance(manifest, dict) else None
    return set(files) if isinstance(files, dict) else set()


def tree_files(root: Path) -> list[str]:
    """Lists the markdown files below a directory that this project's seats can durably fix.

    Args:
        root: The directory to search.

    Returns:
        Paths relative to `root`, sorted: the markdown files git tracks or would add, so ignored
        files are excluded, minus the installer-owned ones. Outside a git repository, every
        markdown file under a path free of dot-directories and `TREE_SKIP` instead.
    """
    try:
        done = subprocess.run(
            ["git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard",
             "--", *MARKDOWN_SCOPE],
            capture_output=True,
            text=True,
            check=False,
        )
        names = done.stdout.splitlines() if done.returncode == 0 else None
    except OSError:
        names = None
    if names is None:
        names = [
            p.relative_to(root).as_posix()
            for p in root.rglob("*.md")
            if not any(
                part.startswith(".") or (i == 0 and part in TREE_SKIP)
                for i, part in enumerate(p.relative_to(root).parts[:-1])
            )
        ]
    owned = installer_owned(root)
    return sorted(name for name in names if name not in owned)


def expand_targets(paths: Sequence[str]) -> list[str]:
    """Expands directory arguments to the markdown files they hold; files pass through unchanged.

    Args:
        paths: Paths named on the command line, in any order.

    Returns:
        Sorted unique paths to read, so a directory and a file inside it are checked once.
    """
    out: set[str] = set()
    for name in paths:
        target = Path(name)
        if target.is_dir():
            out |= {str(target / rel) for rel in tree_files(target)}
        else:
            out.add(name)
    return sorted(out)


def main(argv: list[str]) -> int:
    """Checks the markdown named on the command line and reports the lines over the limit.

    Args:
        argv: The command-line arguments after the script name, as the file header describes.

    Returns:
        The process exit status described in the file header.
    """
    limit = MAX_DEFAULT
    base = None
    fix = False
    paths: list[str] = []
    args = list(argv)
    while args:
        arg = args.pop(0)
        if arg == "--diff":
            if not args:
                print("check_md_wrap: --diff needs a revision", file=sys.stderr)
                return 2
            base = args.pop(0)
        elif arg == "--max":
            if not args or not args[0].isdigit():
                print("check_md_wrap: --max needs a number", file=sys.stderr)
                return 2
            limit = int(args.pop(0))
        elif arg == "--fix":
            fix = True
        elif arg.startswith("-"):
            print(f"check_md_wrap: unknown option {arg}", file=sys.stderr)
            return 2
        else:
            paths.append(arg)
    if base is None and not paths:
        print(
            "usage: check_md_wrap.py [--fix] --diff BASE [PATH ...] "
            "| check_md_wrap.py [--fix] DIR [...] | check_md_wrap.py [--fix] FILE [...]",
            file=sys.stderr,
        )
        print(
            "check_md_wrap: name the files to check, or pass --diff BASE to check a change",
            file=sys.stderr,
        )
        return 2

    targets: list[tuple[str, str, set[int] | None]] = []
    if base is not None:
        scope = tuple(paths) if paths else MARKDOWN_SCOPE
        for path, lines in sorted(added_lines(base, scope).items()):
            # A deletion-only hunk adds zero lines to inspect, so skip it before counting.
            if not lines:
                continue
            try:
                text = Path(path).read_text(encoding="utf-8")
            except OSError, UnicodeDecodeError:
                continue
            targets.append((path, text, set(lines)))
    else:
        for path in expand_targets(paths):
            try:
                text = Path(path).read_text(encoding="utf-8")
            except OSError:
                print(f"check_md_wrap: cannot read {path}", file=sys.stderr)
                return 2
            except UnicodeDecodeError:
                continue
            targets.append((path, text, None))

    checked = len(targets)
    if fix:
        wrapped = 0
        files_fixed = 0
        for label, text, only in targets:
            fixed, count = fix_text(text, limit, only)
            if count > 0:
                Path(label).write_text(fixed, encoding="utf-8")
                wrapped += count
                files_fixed += 1
        if wrapped > 0:
            line_noun = "line" if wrapped == 1 else "lines"
            file_noun = "file" if files_fixed == 1 else "files"
            print(
                f"markdown wrap: wrapped {wrapped} {line_noun} across {files_fixed} {file_noun}"
            )
            return 0
    else:
        findings: list[str] = []
        for label, text, only in targets:
            findings += check_text(text, label, limit, only)
        if findings:
            print("\n".join(findings))
            print(
                f"{len(findings)} finding(s). Rewrap each line to {limit} columns or fewer. "
                "A line that cannot fit, such as a long URL or a table row, is already "
                f"passed; one that is correct as written takes `{ALLOW_MARK}` on it."
            )
            return 1

    if checked == 0:
        print("markdown wrap: no files to check")
    else:
        noun = "file" if checked == 1 else "files"
        print(f"markdown wrap: no lines over {limit} columns ({checked} {noun})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
