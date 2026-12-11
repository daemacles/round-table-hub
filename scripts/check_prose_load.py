# dexiotites:managed. The dexiotites installer owns this file and replaces it
#   on update. An edit made here is reported as a conflict and stops the update.
#   To leave files out of this check, name them in its ignore file,
#   .prose-load-ignore. To change this file for every project, report it: see
#   section 12 of docs/SOFTWARE-ENGINEERING.md.
"""Count the sentence rules of docs/WRITING.md in the documents a person reads. Advice only.

docs/WRITING.md asks for short sentences that carry few code names and no asides. This
script counts the rules a script can count, so a writer knows where to look:

    P1  a sentence of more than 30 words
    P2  more than two code names in a sentence; a code name is text between backticks
    P3  an aside in brackets inside a sentence
    P4  a paragraph of more than 5 sentences
    P5  a filler phrase, such as "in order to"; one inside emphasis or quotation marks is
        being talked about, and is not counted

It also prints each file's number of sentences and their average length in words.

Usage:
    python3 scripts/check_prose_load.py [PATH]           # default: the current directory

Files read: when given a directory, `README.md` in PATH and the `.md` files directly in its
`docs` folder. Left out: the files the dexiotites installer owns (the paths in the `files`
table of `.dexiotites.json`), as every check script the installer ships leaves them out; and
files matching a pattern in `.prose-load-ignore`, one pattern per line. A pattern ending in
`/` names a folder; any other is a shell pattern matched against the whole relative path.
When given a single file path, that file is read whatever those two say, because the caller
chose it.

Text left out of the count: frontmatter, fenced and indented code, tables, headings,
quotations, HTML lines, and every section headed Records or References. Those hold code
names and long entries for good reason. A sentence ends at a full stop, question mark or
exclamation mark followed by a space and a capital letter, at the end of a paragraph, and
at the end of a list item.

Prints one line per finding, then one line per file, then how many files it read, or
`prose load: no files to check` when it read none. The score is advice: a text can pass
every count and be unclear, and a finding can be right to leave. Exit codes: 0 whenever the
directory could be read, with or without findings; 2 the directory does not exist.
Requires Python 3.9 or newer.

Installed by the dexiotites installer and replaced on update: do not edit this copy. To report
a fault in it, see docs/SOFTWARE-ENGINEERING.md section 12.
"""

from __future__ import annotations

import fnmatch
import json
import re
import sys
from pathlib import Path

IGNORE_FILE = ".prose-load-ignore"
MANIFEST = ".dexiotites.json"
MAX_WORDS = 30
MAX_CODE_NAMES = 2
MAX_SENTENCES = 5
FILLER = ("in order to", "due to the fact that", "in the event that", "at this point in time",
          "prior to", "utilise", "utilize", "commence")
RULES = {
    "P1": f"sentence of more than {MAX_WORDS} words",
    "P2": f"more than {MAX_CODE_NAMES} code names in a sentence",
    "P3": "aside in brackets inside a sentence",
    "P4": f"paragraph of more than {MAX_SENTENCES} sentences",
    "P5": "filler phrase",
}
_FENCE = re.compile(r"^\s*(```|~~~)")
_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
_SKIPPED_SECTION = re.compile(r"^(records|references)\b", re.IGNORECASE)
_CODE_NAME = re.compile(r"`[^`\n]+`")
_SENTENCE_END = re.compile(r"(?<=[.!?])[\"')\]*_]*\s+(?=[\"'(\[*_`]*[A-Z])")
_LINK = re.compile(r"\]\([^)\s]*\)")
_ASIDE = re.compile(r"(?<!\w)\([^)]+\)")
_MENTIONED = re.compile(r"\*[^*\n]+\*|\"[^\"\n]+\"|_[^_\n]+_")


def paragraphs(text: str) -> list[tuple[int, str, bool]]:
    """Splits a Markdown text into the paragraphs the count applies to.

    Args:
        text: The file's full text.

    Returns:
        One entry per paragraph or list item: the line it starts on, counted from one; its
        text with line breaks kept; and whether it is a list item. The text named in the
        file header as left out is not returned.
    """
    lines = text.split("\n")
    out: list[tuple[int, str, bool]] = []
    current: list[str] = []
    start, is_item, fenced, skipping, skip_level = 0, False, False, False, 0
    i = 0
    if lines and lines[0].strip() == "---":
        i = next((k + 1 for k in range(1, len(lines)) if lines[k].strip() == "---"), 0)

    def close() -> None:
        if current:
            out.append((start + 1, "\n".join(current), is_item))
            current.clear()

    for number in range(i, len(lines)):
        line = lines[number]
        if _FENCE.match(line):
            close()
            fenced = not fenced
            continue
        heading = None if fenced else _HEADING.match(line)
        if heading:
            close()
            level = len(heading.group(1))
            if skipping and level <= skip_level:
                skipping = False
            if not skipping and _SKIPPED_SECTION.match(heading.group(2)):
                skipping, skip_level = True, level
            continue
        stripped = line.strip()
        if (fenced or skipping or not stripped or stripped.startswith(("|", ">", "<"))
                or (line.startswith("    ") and not current)):
            close()
            continue
        if _LIST_ITEM.match(line):
            close()
            start, is_item = number, True
            current.append(_LIST_ITEM.sub("", line, count=1))
            continue
        if not current:
            start, is_item = number, False
        current.append(stripped)
    close()
    return out


def sentences(paragraph: str) -> list[tuple[int, str]]:
    """Splits one paragraph into sentences.

    Args:
        paragraph: The paragraph's text, with its line breaks.

    Returns:
        For each sentence of three words or more, the number of line breaks before it in
        the paragraph and its text on one line.
    """
    out, at = [], 0
    for part in _SENTENCE_END.split(paragraph):
        offset = paragraph.count("\n", 0, paragraph.find(part, at))
        at = paragraph.find(part, at) + len(part)
        flat = " ".join(part.split())
        if len(flat.split()) >= 3:
            out.append((offset, flat))
    return out


def check_text(text: str, label: str) -> tuple[list[str], int, int]:
    """Counts the rules in one file's text.

    Args:
        text: The file's full text.
        label: The file's path as it should appear in the messages.

    Returns:
        The findings as `label:line: code text`, the number of sentences counted, and the
        number of words in them.
    """
    found: list[str] = []
    count = words = 0
    for start, paragraph, is_item in paragraphs(text):
        parts = sentences(paragraph)
        if not is_item and len(parts) > MAX_SENTENCES:
            found.append(f"{label}:{start}: P4 paragraph of {len(parts)} sentences")
        for offset, sentence in parts:
            line = start + offset
            bare = _LINK.sub("]", _CODE_NAME.sub("x", sentence))
            length = len([w for w in bare.split() if re.search(r"\w", w)])
            count, words = count + 1, words + length
            if length > MAX_WORDS:
                found.append(f"{label}:{line}: P1 sentence of {length} words")
            names = len(_CODE_NAME.findall(sentence))
            if names > MAX_CODE_NAMES:
                found.append(f"{label}:{line}: P2 {names} code names in one sentence")
            if _ASIDE.search(bare):
                found.append(f"{label}:{line}: P3 aside in brackets")
            used = _MENTIONED.sub(" ", bare)
            for phrase in FILLER:
                if re.search(rf"\b{re.escape(phrase)}\b", used, re.IGNORECASE):
                    found.append(f'{label}:{line}: P5 filler phrase "{phrase}"')
    return found, count, words


def ignore_patterns(root: Path) -> list[str]:
    """Reads the patterns of files this script leaves out.

    Args:
        root: The checked directory, which may hold a `.prose-load-ignore` file.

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


def prose_files(root: Path) -> list[Path]:
    """Lists the documents to count below a directory, in a stable order.

    Args:
        root: The directory to search.

    Returns:
        Paths relative to `root`: `README.md` and the `.md` files directly in `docs`. Files
        from `installed_files` and files matching a pattern from `ignore_patterns` are left
        out.
    """
    skip, owned = ignore_patterns(root), installed_files(root)
    candidates = [Path("README.md"), *sorted(p.relative_to(root) for p in (root / "docs").glob("*.md"))]

    def wanted(path: Path) -> bool:
        name = path.as_posix()
        if name in owned or not (root / path).is_file():
            return False
        for pattern in skip:
            if pattern.endswith("/") and name.startswith(pattern):
                return False
            if fnmatch.fnmatchcase(name, pattern):
                return False
        return True

    return [p for p in candidates if wanted(p)]


def main(argv: list[str]) -> int:
    """Counts the rules in one file or in the documents below the named directory.

    Args:
        argv: The command-line arguments after the script name: at most one file or directory.

    Returns:
        The process exit status described in the file header.
    """
    target = Path(argv[0] if argv else ".")
    if target.is_file():
        targets = [(target, target.as_posix())]
    elif target.is_dir():
        targets = [(target / rel, rel.as_posix()) for rel in prose_files(target)]
    else:
        print(f"check_prose_load: not a file or directory: {target}", file=sys.stderr)
        return 2
    total = 0
    summaries = []
    for path, label in targets:
        text = path.read_text(encoding="utf-8", errors="replace")
        found, count, words = check_text(text, label)
        if found:
            print("\n".join(found))
        total += len(found)
        codes = [finding.split(": ", 1)[1][:2] for finding in found]
        tally = ", ".join(f"{code} {codes.count(code)}" for code in RULES if code in codes) or "no findings"
        average = f"{words / count:.1f}" if count else "0"
        summaries.append(f"{label}: {count} sentences, average {average} words; {tally}")
    if summaries:
        print("\n".join(summaries))
    if not targets:
        print("prose load: no files to check")
    elif total:
        print(f"prose load: {total} finding(s) in {len(targets)} file{'' if len(targets) == 1 else 's'}. "
              "Advice only: see docs/WRITING.md section 10.")
    else:
        print(f"prose load: no findings ({len(targets)} file{'' if len(targets) == 1 else 's'})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
