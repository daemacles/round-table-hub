# dexiotites:managed. The dexiotites installer owns this file and replaces it
#   on update. An edit made here is reported as a conflict and stops the update.
#   To leave files out of this check, name them in its ignore file,
#   .portable-paths-ignore. To change this file for every project, report it:
#   see section 12 of docs/SOFTWARE-ENGINEERING.md.
r"""Checks that a project's tracked files hold no path into someone's home directory.

A path into a home directory works on one machine and names its owner. The finish gate in
`docs/SOFTWARE-ENGINEERING.md` section 9 runs this script, which enforces the mechanical part
of that guide's section 6. Hostnames, hardware names and secrets are also forbidden there, but
no pattern finds them reliably, so this script does not look for them.

What counts as a finding: `/home/NAME`, `/Users/NAME` or `C:\Users\NAME` in a text file, where
NAME is a real-looking folder name. A placeholder is not a finding: `/home/user`, `/home/<name>`,
`/home/$USER` and the like pass.

Which files are checked: when given a directory, the files git tracks, plus untracked files git
does not ignore, or every file outside dot-folders outside git. When given a single file path,
that file directly (even outside a repository). Files that are not UTF-8 text are skipped. In
directory mode, files owned by dexiotites (the `files` table of `.dexiotites.json`) are skipped,
as every check script the installer ships skips them. A file named on the command line is
checked whatever that table and `.portable-paths-ignore` say, because the caller chose it.

The script also prints a note when a checked directory has files in a language that its
commenting guide was not compiled for; see `new_languages`. The note does not change the exit
status.

Two ways to accept a path that is correct as written, such as a container's own home folder:

    - put `portable-paths: allow` on the same line, in a comment;
    - list the file in `.portable-paths-ignore` in the checked directory, one pattern per line.
      A pattern may use `*`; one that ends in `/` covers a whole folder. `#` starts a comment.

Usage:
    python3 scripts/check_portable_paths.py [PATH]       (default: the current directory)

Prints one line per finding. A run with no findings prints how many files it read, or
`portable paths: no files to check` when it read none, so a check that read nothing cannot be taken
for one that passed. Exit codes: 0 no findings; 1 findings; 2 the path does not exist.
Requires Python 3.9 or newer; git is used when checking a directory in a repository.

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

# A home folder on Linux, macOS or Windows, then the owner's name. The path must start the
# word, so the `/home/` inside a web address or after a variable does not count.
_HOME_PATH = re.compile(r"(?<![\w.}\\-])(/home/|/Users/|[A-Za-z]:[\\/]+Users[\\/]+)([A-Za-z0-9._-]+)")
# Names that stand for "whoever you are" in documentation and examples.
_PLACEHOLDERS = {"user", "username", "users", "name", "you", "me", "example", "shared", "public"}
ALLOW_MARK = "portable-paths: allow"
IGNORE_FILE = ".portable-paths-ignore"
MANIFEST = ".dexiotites.json"
# Copies of the installer's tables of the same names; a test in dexiotites compares them.
LANGUAGES: dict[str, tuple[str, ...]] = {
    "Kotlin": (".kt", ".kts"),
    "Rust": (".rs",),
    "Python": (".py",),
    "Lua": (".lua",),
    "C++": (".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx", ".ipp", ".h"),
    "TypeScript": (".ts", ".mts", ".cts", ".tsx"),
    "JavaScript": (".js", ".mjs", ".cjs", ".jsx"),
}
OTHER_SUFFIXES = (
    ".c", ".go", ".java", ".cs", ".swift", ".m", ".mm", ".rb",
    ".php", ".pl", ".sh", ".bash", ".zsh", ".fish", ".ps1", ".r", ".jl", ".scala", ".dart",
    ".ex", ".exs", ".erl", ".hs", ".ml", ".fs", ".zig", ".nim", ".sql", ".vue", ".svelte",
)
SKIP_DIRS = {"target", "build", "node_modules", "dist", "venv", "__pycache__"}


def check_text(text: str, label: str) -> list[str]:
    """Lists the home-directory paths in one file's text.

    Args:
        text: The whole file.
        label: The file's path as it should appear in the messages.

    Returns:
        One message per finding, in file order, each starting with `label` and the line number
        counted from one. A line that holds the allow mark yields nothing.
    """
    found = []
    for number, line in enumerate(text.splitlines(), start=1):
        if ALLOW_MARK in line:
            continue
        for match in _HOME_PATH.finditer(line):
            if match.group(2).lower() not in _PLACEHOLDERS:
                found.append(f"{label}:{number}: home-directory path `{match.group(0)}`")
    return found


def ignore_patterns(root: Path) -> list[str]:
    """Reads the patterns of files this check leaves out.

    Args:
        root: The checked directory, which may hold a `.portable-paths-ignore` file.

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


def files_to_check(root: Path, use_ignore_file: bool = True) -> list[Path]:
    """Lists the files to check below a directory, in a stable order.

    Args:
        root: The directory to search.
        use_ignore_file: False to keep the files that `ignore_patterns` would leave out.

    Returns:
        Paths relative to `root`: the files git tracks or would add, or every file outside
        dot-folders when `root` is not in a git repository. Files from `installed_files`
        and files matching a pattern from `ignore_patterns` are left out, and so is the
        ignore file itself.
    """
    try:
        listed = subprocess.run(
            ["git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard"],
            capture_output=True, text=True, check=False)
        tracked = listed.returncode == 0
    except OSError:
        tracked = False
    if tracked:
        paths = [Path(line) for line in listed.stdout.splitlines() if line]
    else:
        paths = [p.relative_to(root) for p in root.rglob("*")
                 if not any(part.startswith(".") for part in p.relative_to(root).parts[:-1])]
    skip, owned = (ignore_patterns(root) if use_ignore_file else []), installed_files(root)

    def wanted(path: Path) -> bool:
        name = path.as_posix()
        if name == IGNORE_FILE or name in owned or not (root / path).is_file() or (root / path).is_symlink():
            return False
        for pattern in skip:
            if pattern.endswith("/") and name.startswith(pattern):
                return False
            if fnmatch.fnmatchcase(name, pattern):
                return False
        return True

    return sorted(p for p in paths if wanted(p))


def new_languages(root: Path) -> list[str]:
    """Names the languages the project has files in but was given no commenting rules for.

    The installer writes `docs/COMMENTING.md` with rules for the languages it found, and
    records them in its manifest. A language that appears later has no rules until the
    installer runs again.

    Args:
        root: The project's root directory.

    Returns:
        Names from `LANGUAGES`, and "other languages" for source in a language that table
        does not list. Empty when there is no manifest, or it records no languages. A
        language the manifest says was left out by choice is not named.
    """
    try:
        manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    have = manifest.get("languages") if isinstance(manifest, dict) else None
    if not isinstance(have, list):
        return []
    settled = {*have, *manifest.get("languages_excluded", [])}
    suffixes = {path.suffix.lower() for path in files_to_check(root, use_ignore_file=False)
                if not any(part.startswith(".") or part in SKIP_DIRS for part in path.parts[:-1])}
    new = [name for name, wanted in LANGUAGES.items() if suffixes.intersection(wanted) and name not in settled]
    if suffixes.intersection(OTHER_SUFFIXES) and "Other" not in settled:
        new.append("other languages")
    return new


def main(argv: list[str]) -> int:
    """Checks a single file or every tracked text file below the named directory.

    Args:
        argv: The command-line arguments after the script name: at most one file or directory.

    Returns:
        The process exit status described in the file header.
    """
    target = Path(argv[0] if argv else ".")
    if target.is_file():
        targets = [(target, target.as_posix())]
    elif target.is_dir():
        new = new_languages(target)
        if new:
            # A note, not a finding: the exit status is unchanged.
            print(f"note: this project now has files in {', '.join(new)}, and docs/COMMENTING.md holds no "
                  "rules for them. Rerun the dexiotites installer (install.py) to add them.")
        targets = [(target / rel, rel.as_posix()) for rel in files_to_check(target)]
    else:
        print(f"check_portable_paths: not a file or directory: {target}", file=sys.stderr)
        return 2
    findings: list[str] = []
    checked = 0                     # files read as text; binary and unreadable files do not count
    for path, label in targets:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        checked += 1
        findings += check_text(text, label)
    if findings:
        print("\n".join(findings))
        print(f"{len(findings)} finding(s). Replace each path with a relative path, `~`, or a "
              f"setting in a local config file. A path that is correct as written takes "
              f"`{ALLOW_MARK}` on its line.")
        return 1
    if not checked:
        print("portable paths: no files to check")
    else:
        print(f"portable paths: no findings ({checked} file{'' if checked == 1 else 's'})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
