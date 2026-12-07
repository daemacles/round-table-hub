r"""Reports markdown table rows that will not render as the table they mean to be.

A pipe table is only as good as its cell counts: GitHub closes a cell at every unescaped `|`,
including one inside a code span, and a row with the wrong number of cells silently shifts or
drops a column. Both failures are invisible in the source and visible to every reader - a seat
added a meta-log row with five cells in a six-column table and nobody noticed until the file was
opened for another reason (transcript entry 1752). `scripts/check_md_wrap.py` measures how wide a
line is and passes table rows untouched, so nothing measured the rows themselves.

Two kinds of finding:

  - a row with a different number of cells than its header, counted after unescaping so `\|`
    inside a cell is a character and not a boundary;
  - a bare `|` inside a code span in a table row, which is what turned `README.md:169` into a
    three-cell row while it read as a two-cell row. This is reported on its own because the cell
    counts can agree by accident - a lost cell and an unescaped pipe cancel out - and then only
    the pipe is wrong.

Rows inside fenced code blocks, HTML comments and `dexiotites` managed blocks are not tables, so a
documented example of a table is never a finding, and a row that is correct as written takes
`md-table: allow` on it.

Usage:
    python3 scripts/check_md_tables.py [PATH ...]
    python3 scripts/check_md_tables.py --diff BASE [PATH ...]

With no `PATH`, checks every markdown file under the repository, skipping vendored and hidden
directories and `jim/` (see `_SKIP_DIRS`) so a virtualenv's files never slow a gate and Jim's notes
never fail a seat's merge. `--diff BASE` narrows the report to rows the working tree adds against `BASE`, which
is what a finish gate runs so a branch is not asked to repair tables it did not write; the header
and the other rows are still read, since they decide whether an added row is wrong. `PATH` may be
a file or a directory.

Prints findings as `path:line: reason`, then a summary. Exit codes: 0 clean, 1 with findings, 2
for bad arguments, a missing path, or a git failure that `--diff` cannot work around.
"""

from __future__ import annotations

import argparse
import importlib.util
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

# The separator row, `|---|---|`, requiring dashes and a pipe with optional outer pipes.
_SEPARATOR = re.compile(r"^\s*\|?(?=.*-)[\s:|-]+\|[\s:|-]*$")

# An unescaped pipe character that opens or separates pipe-table cells.
_UNESCAPED_PIPE = re.compile(r"(?<!\\)\|")

# Line prefixes starting a new block such as headings, quotes, lists, or HTML, ending a table.
_BLOCK_START = re.compile(r"^\s{0,3}(#{1,6}\s|>|[-*+]\s|\d+[.)]\s|<)")

# A line that opens or closes a fenced block: the same shape the width checker uses, so the two
# scripts agree about what counts as code.
_FENCE = re.compile(r"^\s*(```|~~~)")

# Managed blocks are the harness's own text, rewritten by `dexiotites install.py`; a seat cannot
# fix a row inside one.
_MANAGED_BEGIN = "<!-- dexiotites:begin"
_MANAGED_END = "<!-- dexiotites:end"

# A row that is right as it stands: the mark opts the line out, the same convention as the width
# checker's `md-wrap: allow`.
ALLOW_MARK = "md-table: allow"

# Inline code within a line, matched per backtick run so a doubled run nests correctly.
_CODE = re.compile(r"(`+)(?:(?!\1).)*?\1")

# Directories whose markdown is not this repository's prose to police. `.agents` and `.claude`
# hold tooling another project writes, and `jim/` holds notes `land.sh` commits for Jim, so his
# prose must not fail a seat's merge - the same scope the width checker uses, for its reasons.
_SKIP_DIRS = {
    ".git",
    ".venv",
    "node_modules",
    ".agents",
    ".claude",
    "__pycache__",
    "jim",
}


@dataclass(frozen=True)
class Finding:
    """One row that will not render as intended.

    Fields: `path` as given on the command line, `line` one-based, and `reason` naming which of
    the two kinds this is and what to change.
    """

    path: str
    line: int
    reason: str


def cell_count(line: str) -> int:
    r"""Returns how many cells a table row will render as.

    Args:
        line: The row's text, with or without the leading and trailing pipe.

    Returns:
        One more than the number of unescaped `|` inside the row. A trailing pipe is a terminator,
        not a boundary, and `\\|` is a literal character: that is how GitHub reads a cell, and the
        point of this script is to read a row the way the renderer does.
    """
    body = line.strip().removeprefix("|")
    if body.endswith("|") and not body.endswith("\\|"):
        body = body[:-1]
    return len(re.split(r"(?<!\\)\|", body))


def bare_pipes_in_code(line: str) -> list[int]:
    r"""Returns the columns of unescaped pipes inside inline code, which end a cell anyway.

    Args:
        line: The row's text.

    Returns:
        Zero-based columns, empty when every code span is pipe-free. A pipe written `\\|` is the
        correct spelling and is not reported.
    """
    columns: list[int] = []
    for span in _CODE.finditer(line):
        text = span.group(0)
        for offset, char in enumerate(text):
            if char == "|" and text[offset - 1] != "\\":
                columns.append(span.start() + offset)
    return columns


def _iter_rows(
    text: str, only: set[int] | None = None
) -> Iterator[tuple[int, str, bool, bool]]:
    """Yields each line with whether it is a table row, and whether it may be reported.

    Tracks fenced blocks, HTML comments and managed blocks across lines outside `only`, so a
    partial `--diff` pass sees the same context a whole-file pass would: a table inside a fence
    three lines earlier must not make the next row look like a header.

    Args:
        text: Complete markdown file content.
        only: One-based line numbers to report; None reports every line.

    Yields:
        Tuples of line number, right-stripped text, whether table rules apply to it, and whether
        findings may name it. The two differ for a row the diff did not add and for one marked
        `md-table: allow`: both still shape the table around them.
    """
    fenced = False
    in_comment = False
    managed = False
    # Tracks whether a separator line has started a table since the last blank or block line.
    in_table = False
    for number, raw_line in enumerate(text.splitlines(), start=1):
        stripped = raw_line.rstrip()
        if _FENCE.match(stripped):
            fenced = not fenced
            in_table = False
            yield number, stripped, False, False
            continue
        if stripped.startswith(_MANAGED_BEGIN):
            managed = True
        elif stripped.startswith(_MANAGED_END):
            managed = False
        report = only is None or number in only
        if fenced or managed or not stripped.strip():
            in_table = False
            yield number, stripped, False, False
            continue
        if in_comment or stripped.lstrip().startswith("<!--"):
            in_comment = not stripped.lstrip().endswith("-->")
            in_table = False
            yield number, stripped, False, False
            continue
        has_pipe = bool(_UNESCAPED_PIPE.search(stripped))
        if _BLOCK_START.match(stripped):
            in_table = False
            is_row = False
        elif in_table:
            is_row = True
        else:
            is_row = has_pipe
        if is_row and not in_table and _SEPARATOR.match(stripped):
            in_table = True
        yield number, stripped, is_row, is_row and report and ALLOW_MARK not in stripped


def check_text(path: str, text: str, only: set[int] | None = None) -> list[Finding]:
    """Reports the rows of `text` that will not render as their table.

    Args:
        path: Name to report findings against; nothing is read from it.
        text: Complete markdown file content.
        only: One-based line numbers to report, from `--diff`; None checks the whole file. A row
            outside the set still shapes the table it belongs to, and so does a header - the
            header is what decides whether an added row is wrong.

    Returns:
        Findings in line order. A line of pipes only becomes a table at its separator row, which
        is also when its header is known: the same rule the renderer uses.
    """
    findings: list[Finding] = []
    previous: tuple[int, str] | None = None
    header: tuple[int, int] | None = None
    for number, line, is_row, reportable in _iter_rows(text, only):
        if not is_row:
            previous = None
            header = None
            continue
        if header is None:
            if _SEPARATOR.match(line) and previous is not None:
                header_line = previous[0]
                header_cells = cell_count(previous[1])
                header = (header_line, header_cells)
                if reportable:
                    sep_cells = cell_count(line)
                    if sep_cells != header_cells:
                        findings.append(
                            Finding(
                                path=path,
                                line=number,
                                reason=(
                                    f"separator has {sep_cells} cells, its header on line "
                                    f"{header_line} has {header_cells} - match the separator "
                                    "columns to the header"
                                ),
                            )
                        )
            previous = (number, line)
            continue
        header_line, header_cells = header
        if reportable:
            cells = cell_count(line)
            if cells != header_cells:
                findings.append(
                    Finding(
                        path=path,
                        line=number,
                        reason=(
                            f"{cells} cells, its header on line {header_line} has {header_cells}"
                            " - split or merge a cell so the row matches"
                        ),
                    )
                )
            for column in bare_pipes_in_code(line):
                findings.append(
                    Finding(
                        path=path,
                        line=number,
                        reason=(
                            f"unescaped | at column {column + 1} inside code ends the cell there"
                            f" - write \\| (the row reads as {cells} cells)"
                        ),
                    )
                )
        previous = (number, line)
    return findings


def markdown_files(root: Path) -> list[Path]:
    """Returns the markdown files under `root` that belong to this repository's prose.

    Args:
        root: Directory to walk.

    Returns:
        Sorted `.md` paths, skipping `_SKIP_DIRS` and hidden directories other than `.github`, so
        a virtualenv or a vendored checkout never slows a gate.
    """
    found: list[Path] = []
    for path in sorted(root.rglob("*.md")):
        parts = path.relative_to(root).parts if path.is_absolute() else path.parts
        if any(
            part in _SKIP_DIRS or (part.startswith(".") and part != ".github")
            for part in parts
        ):
            continue
        found.append(path)
    return found


def _wrap_added_lines():
    """Returns `added_lines` from `scripts/check_md_wrap.py`, the repository's one diff parser.

    Sharing it is the point: a row is added when the width checker says it is added, or the two
    gates would disagree about what a branch wrote.

    Raises:
        SystemExit: The width checker is not there to read, which means this script is running
            outside the repository and would otherwise scope itself by a rule of its own.
    """
    module_path = Path(__file__).resolve().parent / "check_md_wrap.py"
    spec = importlib.util.spec_from_file_location("check_md_wrap", module_path)
    try:
        if spec is None or spec.loader is None:
            raise OSError("no import spec for the file")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except OSError as exc:
        raise SystemExit(
            f"markdown tables: cannot read the diff parser from {module_path}: {exc}"
        )
    return module.added_lines


def _read(path: Path) -> str:
    """Returns the file's text.

    Args:
        path: The markdown file to read.

    Returns:
        Its content, undecodable bytes replaced rather than dropped.

    Raises:
        SystemExit: The path cannot be read, which is not the same as a clean file.
    """
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise SystemExit(f"markdown tables: cannot read {path}: {exc}")


def main(argv: list[str]) -> int:
    """Checks the markdown named on the command line. Returns the exit code.

    Args:
        argv: Options and paths as the file header describes.

    Returns:
        0 when every row matches its header, 1 with findings, 2 on bad arguments, a missing path,
        or a `--diff` git cannot answer.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--diff", metavar="BASE", help="only rows this tree adds against BASE"
    )
    parser.add_argument("paths", nargs="*", type=Path)
    try:
        opts = parser.parse_args(argv)
    except SystemExit as exit_:
        if exit_.code in (0, None):
            raise
        return 2

    targets = opts.paths or [Path(".")]
    for path in targets:
        if not path.exists():
            print(f"markdown tables: no such path: {path}", file=sys.stderr)
            return 2

    files: list[Path] = []
    for path in targets:
        files.extend([path] if path.is_file() else markdown_files(path))
    files = [f for f in files if f.is_file() and f.suffix == ".md"]

    scope: dict[str, dict[int, str]] | None = None
    if opts.diff:
        scope = _wrap_added_lines()(opts.diff, ["*.md"], cwd=None)

    findings: list[Finding] = []
    checked = 0
    for path in files:
        name = path.as_posix()
        only: set[int] | None = None
        if scope is not None:
            added = scope.get(name) or scope.get(_relative(name))
            if not added:
                continue
            only = set(added)
        checked += 1
        findings.extend(check_text(name, _read(path), only))

    # A clean run and an empty one are different news, and only one of them should read as a pass
    # (docs/notes/meta-log.md, row 44): `--diff` that matched no file checked nothing.
    scope_note = (
        f"{checked} changed files of {len(files)}"
        if scope is not None
        else f"{len(files)} files"
    )

    for finding in findings:
        print(f"{finding.path}:{finding.line}: {finding.reason}")
    if findings:
        print(
            f"{len(findings)} finding(s) ({scope_note}). Match each row's cell count to its"
            " header, and escape a"
            " pipe inside a cell as \\|. A row that is correct as written takes `md-table: allow`."
        )
        return 1
    print(f"markdown tables: no findings ({scope_note})")
    return 0


def _relative(name: str) -> str:
    """Returns `name` without a leading `./`, which is how `git diff` spells the same file."""
    return name.removeprefix("./")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
