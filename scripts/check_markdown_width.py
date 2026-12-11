# dexiotites:managed. The dexiotites installer owns this file and replaces it
#   on update. An edit made here is reported as a conflict and stops the update.
#   To leave files out of this check, name them in its ignore file,
#   .markdown-width-ignore. To change this file for every project, report it:
#   see section 12 of docs/SOFTWARE-ENGINEERING.md.
r"""Checks that the prose in a project's Markdown files is wrapped at 80 columns.

The finish gate in `docs/SOFTWARE-ENGINEERING.md` section 9 runs this script, which enforces
that guide's section 11. With `--fix` it rewraps the lines it would report.

A finding is a line longer than the limit that could be made shorter by breaking it at a
space. These lines are never findings, because wrapping them would change what they mean:

    - a table row, and anything inside a fenced code block;
    - a heading, a link definition, a line of HTML, and the frontmatter at the top of a file;
    - a line with no space to break at: a long link or a long piece of inline code. A link
      too long for any line counts as one piece, label included, so it is never split.

A table row is exempt only if it is one. A table is a header line followed by a line of
dashes and pipes with as many cells. Every line after that, up to the first blank line or
the start of another block, is a row, as GitHub reads it. A row whose number of cells
differs from the header's is a finding whatever its length: it is a row split across lines,
text that runs on from the table, or a row with a cell missing. `--fix` never changes one.

Such a prose line is decided when the file is read, and `--fix` does not change the answer:
it passes, and the run names it as passed, so no line over the limit goes by without a word.

Which files are checked: `.md` files that git tracks, plus untracked ones git does not ignore.
In a directory that is not in a git repository, every `.md` file outside dot-folders. Three
kinds of file are left out:

    - files the dexiotites installer owns, as listed in `.dexiotites.json`;
    - files matching a pattern in `.markdown-width-ignore` in the checked directory, one
      pattern per line. A pattern may use `*`; one that ends in `/` covers a whole folder.
      `#` starts a comment;
    - symbolic links.

A file named on the command line is checked whatever those three say, because the caller
chose it. It must be a `.md` file: `--fix` would join the lines of any other text.

What `--fix` does: it joins each paragraph or list item that holds a finding and fills it
again to the limit, keeping its indentation and its list marker. It never breaks inside
inline code, a link's address, or a link too long for any line. It leaves a block alone, and still reports it, when the
block's indentation is irregular or a line ends with a forced line break. Fix those by hand.

Usage:
    python3 scripts/check_markdown_width.py [--fix] [--width N] [PATH]
        PATH defaults to the current directory (may be a directory or a file), N to 80.

Prints one line per finding. A run with no findings prints how many files it read, or
`markdown width: no files to check` when it read none, so a check that read nothing cannot be
taken for one that passed. Exit codes: 0 no findings; 1 findings, or findings that `--fix`
could not repair; 2 the path does not exist, or is a file that is not `.md`. Requires Python 3.9 or newer; git is used
when the directory is in a repository.

Installed by the dexiotites installer and replaced on update: do not edit this copy. To report
a fault in it, see docs/SOFTWARE-ENGINEERING.md section 12.
"""

from __future__ import annotations

import fnmatch
import json
import re
import subprocess
import sys
from pathlib import Path

DEFAULT_WIDTH = 80
IGNORE_FILE = ".markdown-width-ignore"
MANIFEST = ".dexiotites.json"

_FENCE = re.compile(r"^\s*(```|~~~)")
# The start of a list item or a quotation: indentation, then the marker and its space. A task
# box such as `[ ]` counts as part of the marker.
_MARKER = re.compile(r"^(\s*)((?:>\s?)*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?|(?:>\s?)+)")
# Lines that are a block of their own and are never wrapped or joined to a neighbour.
_STANDALONE = re.compile(r"^\s*(#{1,6}\s|\||<|\[[^\]]+\]:\s|(?:[-*_]\s*){3,}$|={3,}\s*$|-{3,}\s*$)")
# A word that would start a list, a heading or a quotation if it began a line.
# The line under a table's header: cells of dashes, each with an optional colon at either end.
_DELIMITER = re.compile(r"^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$")
_UNESCAPED_PIPE = re.compile(r"(?<!\\)\|")
_RISKY_START = re.compile(r"^([-*+>]|#{1,6}|\d+[.)])$")


def _unfittable_links(text: str, room: int) -> set[int]:
    """Finds the spaces inside the labels of links that are too long for any line.

    Args:
        text: One block's text on a single line.
        room: The columns a line has for text, after its indentation.

    Returns:
        The index of each space that lies in the label of a link `[label](address)` longer
        than `room`. Such a link stays over the limit however it is broken, so breaking its
        label would only split the link over two lines.
    """
    kept: set[int] = set()
    at = text.find("](")
    while at != -1:
        start, depth = at - 1, 1                    # walk back to the label's opening bracket
        while start >= 0:
            depth += {"]": 1, "[": -1}.get(text[start], 0)
            if not depth:
                break
            start -= 1
        end, depth = at + 2, 1                      # and forward to the address's closing bracket
        while end < len(text) and depth:
            depth += {"(": 1, ")": -1}.get(text[end], 0)
            end += 1
        if start >= 0 and not depth and end - start > room:
            kept.update(i for i in range(start, at) if text[i] == " ")
        at = text.find("](", at + 2)
    return kept


def _words(text: str, room: int) -> list[str]:
    """Splits text at the spaces where a line may be broken.

    Args:
        text: One block's text on a single line.
        room: The columns a line has for text, after its indentation.

    Returns:
        The pieces between breakable spaces. A space inside inline code, or inside the
        address of a link, is not breakable, so such a span stays in one piece. Neither is a
        space from `_unfittable_links`.
    """
    words, current, in_code, depth = [], "", False, 0
    kept = _unfittable_links(text, room)
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "`":
            in_code = not in_code
        elif not in_code and text.startswith("](", i):
            depth = 1
            current += "]("
            i += 2
            continue
        elif not in_code and depth and ch == "(":
            depth += 1
        elif not in_code and depth and ch == ")":
            depth -= 1
        if ch == " " and not in_code and not depth and i not in kept:
            if current:
                words.append(current)
            current = ""
        else:
            current += ch
        i += 1
    if current:
        words.append(current)
    return words


def _fill(words: list[str], first: str, rest: str, width: int) -> list[str]:
    """Lays words out in lines no longer than the limit, where a break allows it.

    Args:
        words: The pieces from `_words`.
        first: What the first line starts with: its indentation and any list marker.
        rest: What every later line starts with.
        width: The limit in columns.

    Returns:
        The lines. A word that Markdown would read as a list marker, a heading or a quotation
        at the start of a line is kept on the same line as the word before it.
    """
    pieces: list[str] = []
    for word in words:
        if pieces and _RISKY_START.match(word):
            pieces[-1] += " " + word
        else:
            pieces.append(word)
    lines: list[str] = []
    current, empty = first, True
    for piece in pieces:
        if empty:
            current, empty = current + piece, False
        elif len(current) + 1 + len(piece) <= width:
            current += " " + piece
        else:
            lines.append(current)
            current = rest + piece
    lines.append(current)
    return lines


def _lead(line: str) -> tuple[str, str]:
    """Works out what a block's first line and its later lines start with.

    Args:
        line: The first line of a prose block.

    Returns:
        Two strings. The first is the line's indentation plus any quotation and list marker.
        The second is what a continuation line starts with: the same quotation marker, and
        spaces in place of the list marker.
    """
    marker = _MARKER.match(line)
    if not marker:
        indent = line[: len(line) - len(line.lstrip())]
        return indent, indent
    first = marker.group(0)
    quote = re.match(r"(?:>\s?)+", marker.group(2))
    kept = marker.group(1) + (quote.group(0) if quote else "")
    return first, kept + " " * (len(first) - len(kept))


def _blocks(lines: list[str]) -> list[tuple[int, int, bool]]:
    """Divides a file's lines into blocks.

    Args:
        lines: The file's lines, without line endings.

    Returns:
        One `(start, end, prose)` triple per block, `end` exclusive. A prose block is a
        paragraph or one list item with its continuation lines; only prose may be wrapped.
        Frontmatter, fenced code, tables, headings, HTML and blank lines are not prose. Nor is
        an indented paragraph that does not line up under a list item: it may be code.
    """
    blocks: list[tuple[int, int, bool]] = []
    i, total = 0, len(lines)
    columns: set[int] = set()       # where the text of each open list item starts
    if lines and lines[0].strip() == "---":
        end = next((k for k in range(1, total) if lines[k].strip() == "---"), None)
        if end is not None:
            blocks.append((0, end + 1, False))
            i = end + 1
    while i < total:
        line = lines[i]
        fence = _FENCE.match(line)
        if fence:
            end = next((k for k in range(i + 1, total) if lines[k].strip().startswith(fence.group(1))), total - 1)
            blocks.append((i, end + 1, False))
            i = end + 1
            continue
        if not line.strip():
            blocks.append((i, i + 1, False))
            i += 1
            continue
        if _STANDALONE.match(line):
            if line.lstrip().startswith("#"):
                columns.clear()
            blocks.append((i, i + 1, False))
            i += 1
            continue
        end = i + 1
        while (end < total and lines[end].strip() and not _STANDALONE.match(lines[end])
               and not _FENCE.match(lines[end]) and not _MARKER.match(lines[end])
               and not lines[end - 1].endswith(("  ", "\\"))):
            end += 1
        _first, rest = _lead(line)
        indent = len(line) - len(line.lstrip())
        if _MARKER.match(line):
            columns.add(len(rest))
            prose = True
        elif indent == 0:
            columns.clear()
            prose = True
        else:
            prose = indent in columns
        blocks.append((i, end, prose))
        i = end
    return blocks


def _cells(line: str) -> int:
    """Count the cells of a table line: the parts between pipes that are not escaped.

    A pipe at the start or the end of the line bounds a cell and adds none.
    """
    text = line.strip()
    inner = len(_UNESCAPED_PIPE.findall(text))
    if text.startswith("|"):
        inner -= 1
    if len(text) > 1 and text.endswith("|") and not text.endswith("\\|"):
        inner -= 1
    return inner + 1


def _table_rows(lines: list[str]) -> dict[int, tuple[int, int]]:
    """Finds the body rows of every table in a file.

    Args:
        lines: The file's lines, without line endings.

    Returns:
        For the index of each body row, the number of cells it has and the number its
        table's header has. A table starts where a line holding a pipe is followed by a
        delimiter line with as many cells. Its rows run to the first blank line, fence,
        heading, quotation, list item or line of HTML. Lines in frontmatter and fenced code
        are never part of a table.
    """
    code: set[int] = set()
    for start, end, _prose in _blocks(lines):
        if _FENCE.match(lines[start]) or (start == 0 and end > 1 and lines[0].strip() == "---"):
            code.update(range(start, end))
    rows: dict[int, tuple[int, int]] = {}
    i = 0
    while i + 1 < len(lines):
        header, delimiter = lines[i], lines[i + 1]
        if (i in code or i + 1 in code or "|" not in header or "|" not in delimiter
                or not _DELIMITER.match(delimiter) or _cells(header) != _cells(delimiter)):
            i += 1
            continue
        expected, k = _cells(header), i + 2
        while (k < len(lines) and lines[k].strip() and k not in code and not _FENCE.match(lines[k])
               and not _MARKER.match(lines[k]) and not lines[k].lstrip().startswith(("#", "<"))):
            rows[k] = (_cells(lines[k]), expected)
            k += 1
        i = k
    return rows


def _wrappable(line: str, width: int) -> bool:
    """Says whether a line is over the limit and has a space it could be broken at."""
    if len(line) <= width:
        return False
    first, rest = _lead(line)
    return len(_words(line[len(first):], width - len(rest))) > 1


def passed_lines(text: str, label: str, width: int = DEFAULT_WIDTH) -> list[str]:
    """Lists the prose lines that are over the limit and pass because nothing can shorten them.

    Args:
        text: The whole file.
        label: The file's path as it should appear in the messages.
        width: The limit in columns.

    Returns:
        One message per line, in file order. These are not findings. They are named so that
        a line over the limit is never passed without a word. Lines outside prose, such as
        table rows and code, are not listed.
    """
    lines = text.split("\n")
    rows = _table_rows(lines)
    return [f"{label}:{k + 1}: line is {len(lines[k])} columns; passed, it has no place to break"
            for start, end, prose in _blocks(lines) if prose
            for k in range(start, end)
            if k not in rows and len(lines[k]) > width and not _wrappable(lines[k], width)]


def check_text(text: str, label: str, width: int = DEFAULT_WIDTH) -> list[str]:
    """Lists the lines of one Markdown file that are too long and could be wrapped.

    Args:
        text: The whole file.
        label: The file's path as it should appear in the messages.
        width: The limit in columns.

    Returns:
        One message per finding, in file order, each starting with `label` and the line number
        counted from one. A finding is a prose line over the limit that could be wrapped,
        or a table row whose number of cells differs from its header's.
    """
    lines = text.split("\n")
    rows = _table_rows(lines)
    found = [(k, (f"table row has {cells} cell{'' if cells == 1 else 's'}; its header has {expected}. "
                  "Write the row on one line, with a cell for each column"))
             for k, (cells, expected) in rows.items() if cells != expected]
    for start, end, prose in _blocks(lines):
        if not prose:
            continue
        for k in range(start, end):
            if k not in rows and _wrappable(lines[k], width):
                found.append((k, f"line is {len(lines[k])} columns; the limit is {width}"))
    return [f"{label}:{k + 1}: {message}" for k, message in sorted(found)]


def fix_text(text: str, width: int = DEFAULT_WIDTH) -> str:
    """Rewraps the prose blocks of one Markdown file that hold a line over the limit.

    Args:
        text: The whole file.
        width: The limit in columns.

    Returns:
        The file's new text. Blocks with no finding are returned unchanged. So is a block
        that cannot be refilled safely: one whose continuation lines are not indented alike,
        or one that ends a line with a forced break. A line that is a table row is never
        joined to others, also when it does not start with a pipe.
    """
    lines = text.split("\n")
    rows = _table_rows(lines)
    out: list[str] = []
    for start, end, prose in _blocks(lines):
        block = lines[start:end]
        if (not prose or any(k in rows for k in range(start, end))
                or not any(_wrappable(line, width) for line in block)):
            out += block
            continue
        first, rest = _lead(block[0])
        regular = all(len(line) - len(line.lstrip()) == len(rest) and line.startswith(rest)
                      for line in block[1:])
        forced = any(line.endswith(("  ", "\\")) for line in block)
        if not regular or forced:
            out += block
            continue
        body = " ".join([block[0][len(first):].strip(), *(line.strip() for line in block[1:])])
        out += _fill(_words(body, width - len(rest)), first, rest, width)
    return "\n".join(out)


def ignore_patterns(root: Path) -> list[str]:
    """Reads the patterns of files this check leaves out.

    Args:
        root: The checked directory, which may hold a `.markdown-width-ignore` file.

    Returns:
        The file's patterns, without comments and blank lines. Empty when there is no file.
    """
    try:
        lines = (root / IGNORE_FILE).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    return [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]


def installed_files(root: Path) -> set[str]:
    """Lists the files the dexiotites installer owns in a project.

    Args:
        root: The checked directory, which may hold a `.dexiotites.json` manifest.

    Returns:
        The paths in the manifest's `files` table, relative to `root`. Empty when there is no
        manifest or it cannot be read.
    """
    try:
        manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    files = manifest.get("files") if isinstance(manifest, dict) else None
    return set(files) if isinstance(files, dict) else set()


def files_to_check(root: Path) -> list[Path]:
    """Lists the Markdown files to check below a directory, in a stable order.

    Args:
        root: The directory to search.

    Returns:
        Paths relative to `root`: `.md` files git tracks or would add, or every `.md` file
        outside dot-folders when `root` is not in a git repository. Symbolic links, files from
        `installed_files` and files matching `ignore_patterns` are left out.
    """
    try:
        listed = subprocess.run(
            ["git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard"],
            capture_output=True, text=True, check=False)
        tracked = listed.returncode == 0
    except OSError:
        tracked = False
    if tracked:
        paths = [Path(line) for line in listed.stdout.splitlines() if line.endswith(".md")]
    else:
        paths = [p.relative_to(root) for p in root.rglob("*.md")
                 if not any(part.startswith(".") for part in p.relative_to(root).parts[:-1])]
    skip, owned = ignore_patterns(root), installed_files(root)

    def wanted(path: Path) -> bool:
        name = path.as_posix()
        if name in owned or not (root / path).is_file() or (root / path).is_symlink():
            return False
        for pattern in skip:
            if pattern.endswith("/") and name.startswith(pattern):
                return False
            if fnmatch.fnmatchcase(name, pattern):
                return False
        return True

    return sorted(p for p in paths if wanted(p))


def main(argv: list[str]) -> int:
    """Checks, or with `--fix` rewraps, one Markdown file or every Markdown file below a directory.

    Args:
        argv: The command-line arguments after the script name; see the file header.

    Returns:
        The process exit status described in the file header.
    """
    args = list(argv)
    fix = "--fix" in args
    if fix:
        args.remove("--fix")
    width = DEFAULT_WIDTH
    if "--width" in args:
        at = args.index("--width")
        try:
            width = int(args[at + 1])
        except (IndexError, ValueError):
            print("check_markdown_width: --width needs a number", file=sys.stderr)
            return 2
        del args[at:at + 2]
    target = Path(args[0] if args else ".")
    if target.is_file():
        if target.suffix != ".md":
            print(f"check_markdown_width: not a Markdown file: {target}", file=sys.stderr)
            return 2
        targets = [(target, target.as_posix())]
    elif target.is_dir():
        targets = [(target / rel, rel.as_posix()) for rel in files_to_check(target)]
    else:
        print(f"check_markdown_width: not a file or directory: {target}", file=sys.stderr)
        return 2
    findings: list[str] = []
    passed: list[str] = []          # lines over the limit that nothing can shorten; not findings
    fixed = 0
    checked = 0                     # files read as text; unreadable files do not count
    for path, label in targets:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        checked += 1
        if fix:
            new = fix_text(text, width)
            if new != text:
                path.write_text(new, encoding="utf-8")
                fixed += 1
                text = new
        findings += check_text(text, label, width)
        passed += passed_lines(text, label, width)
    if passed:
        print("\n".join(passed))
    if fix and fixed:
        print(f"rewrapped {fixed} file(s)")
    if findings:
        print("\n".join(findings))
        rows = sum(": table row has " in finding for finding in findings)
        if len(findings) > rows:
            hint = ("These could not be rewrapped safely; wrap them by hand." if fix
                    else "Run again with --fix to rewrap them.")
            print(f"{len(findings) - rows} line(s) over {width} columns. {hint}")
        if rows:
            print(f"{rows} table row(s) with the wrong number of cells. --fix does not change these; "
                  "repair them by hand.")
        return 1
    if not checked:
        print("markdown width: no files to check")
    else:
        over = f"; {len(passed)} line(s) over {width} columns passed" if passed else ""
        print(f"markdown width: no findings ({checked} file{'' if checked == 1 else 's'}{over})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
