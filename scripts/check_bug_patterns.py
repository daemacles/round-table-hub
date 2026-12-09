# dexiotites:managed. The dexiotites installer owns this file and replaces it
#   on update. An edit made here is reported as a conflict and stops the update.
#   To leave files out of this check, name them in its ignore file,
#   .bug-lint-ignore. To change this file for every project, report it: see
#   section 12 of docs/SOFTWARE-ENGINEERING.md.
"""Run each language's linter for bug patterns only. Fail on any finding.

A bug pattern is code that is almost certainly a mistake whatever the project's style: an
undefined name, a comparison that is always false, a mutable default argument, a stray
semicolon after `if`. This script runs one linter per language the project has, with a
rule selection of its own, so the result does not depend on the project's linter settings
and the project's settings are not changed.

    Language                 Tool            Rules
    Python                   ruff            F, E9, PLE and B, without B008, B904 and B905
    Rust                     cargo clippy    the `correctness` and `suspicious` groups, denied
    C++                      clang-tidy      bugprone-* and clang-analyzer-*
    Kotlin                   detekt          the `potential-bugs` rule set
    TypeScript, JavaScript   biome           recommended rules of `correctness` and `suspicious`

Each tool gets its settings from a file this script writes to a temporary folder and names
on the command line. One thing is taken from the project, because the rules depend on it:
the Python version ruff checks against, from `target-version` in `ruff.toml`, `.ruff.toml`
or `pyproject.toml`, else from `requires-python` in `pyproject.toml`.

A tool is looked for on the `PATH`, then in the project's `node_modules/.bin`, `.venv/bin`
and `venv/bin`, then in `~/.local/bin` and `~/.cargo/bin`. Biome in the project's
`node_modules` is preferred to one on the `PATH`. A finding that is intended is silenced where it occurs, with the
tool's own marker and the reason: `# noqa: B006`, `#[allow(clippy::...)]`, `// NOLINT(...)`,
`@Suppress("...")`, `// biome-ignore lint/...: reason`.

Usage:
    python3 scripts/check_bug_patterns.py [DIRECTORY]      # default: the current directory

Files read: source files of the languages above that git tracks or would add, below
DIRECTORY; outside a git repository, every such file outside dot-folders, `node_modules`,
`target` and `build`. Left out: minified files (`.min.js`); the files the dexiotites
installer owns (the paths in the `files` table of `.dexiotites.json`), as every check
script the installer ships leaves them out; and files matching a pattern in
`.bug-lint-ignore`, one pattern per line. A pattern ending in `/` names a folder; any other
is a shell pattern matched against the whole relative path. Two tools choose their own
files: clippy checks the crate whose `Cargo.toml` is in DIRECTORY, and clang-tidy is given
the source files, not the headers, and reports on the project's headers they include.

clang-tidy needs the flags the project is compiled with. It uses `compile_commands.json`
from DIRECTORY or its `build` folder, or `compile_flags.txt` from DIRECTORY. With neither,
this script passes `-std=c++17` and says so; findings may then be compile errors.

Prints each tool's findings. A run with no findings prints how many files it read, or
`bug patterns: no files to check` when it read none, so a check that read nothing cannot be
taken for one that passed. Exit codes: 0 no findings; 1 findings; 2 a tool the project's
languages need is not installed or could not run, or the directory does not exist. Status
2 is not a pass. Requires Python 3.9 or newer.

Installed by the dexiotites installer and replaced on update: do not edit this copy. To report
a fault in it, see docs/SOFTWARE-ENGINEERING.md section 12.
"""

from __future__ import annotations

import fnmatch
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

IGNORE_FILE = ".bug-lint-ignore"
MANIFEST = ".dexiotites.json"
SKIP_DIRS = {"node_modules", "target", "build"}
# The most file names handed to one run of a tool, to stay below the command-line limit.
CHUNK = 200

# `{target}` is a `target-version` line, or nothing. It must stand above `[lint]`.
RUFF_CONFIG = """\
{target}[lint]
select = ["F", "E9", "PLE", "B"]
# Left out: three rules about how an interface is designed, not about a mistake.
ignore = ["B008", "B904", "B905"]
"""

CLANG_TIDY_CONFIG = """\
Checks: '-*,bugprone-*,clang-analyzer-*,-bugprone-easily-swappable-parameters'
WarningsAsErrors: '*'
"""

# Every rule set but `potential-bugs` is off, so detekt's style and complexity policy is
# not imported. Used with --build-upon-default-config.
DETEKT_CONFIG = """\
potential-bugs:
  active: true
comments:
  active: false
complexity:
  active: false
coroutines:
  active: false
empty-blocks:
  active: false
exceptions:
  active: false
naming:
  active: false
performance:
  active: false
style:
  active: false
"""

# Biome 2.5 named the choice of recommended rules `preset` and reports the older
# `recommended` key as deprecated; versions before 2.5 know only the older key.
BIOME_CONFIG = """\
{{
  "linter": {{
    "enabled": true,
    "rules": {{
      {none},
      "correctness": {{ {recommended} }},
      "suspicious": {{ {recommended}, "noExplicitAny": "off" }}
    }}
  }},
  "formatter": {{ "enabled": false }},
  "vcs": {{ "enabled": false }}
}}
"""
BIOME_KEYS_OLD = {"none": '"recommended": false', "recommended": '"recommended": true'}
BIOME_KEYS_NEW = {"none": '"preset": "none"', "recommended": '"preset": "recommended"'}
BIOME_PRESET_SINCE = (2, 5)
TOOL_DIRS_PROJECT = ("node_modules/.bin", ".venv/bin", "venv/bin")
TOOL_DIRS_HOME = (".local/bin", ".cargo/bin")

PYTHON = (".py",)
RUST = (".rs",)
CPP_SOURCES = (".cpp", ".cc", ".cxx")
KOTLIN = (".kt", ".kts")
JS = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts", ".tsx")
INSTALL = {
    "ruff": "https://docs.astral.sh/ruff/installation/",
    "cargo clippy": "https://doc.rust-lang.org/clippy/installation.html",
    "clang-tidy": "https://clang.llvm.org/extra/clang-tidy/",
    "detekt": "https://detekt.dev/docs/gettingstarted/cli",
    "biome": "npm install --save-dev --save-exact @biomejs/biome, or without npm the standalone program from "
             "https://github.com/biomejs/biome/releases, on the PATH as `biome` (the PyPI package named biome "
             "is something else)",
}


def ignore_patterns(root: Path) -> list[str]:
    """Reads the patterns of files this check leaves out.

    Args:
        root: The checked directory, which may hold a `.bug-lint-ignore` file.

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


def source_files(root: Path) -> list[Path]:
    """Lists the source files to check below a directory, in a stable order.

    Args:
        root: The directory to search.

    Returns:
        Paths relative to `root`: the files in a language this script has a tool for that git
        tracks or would add, or every such file outside dot-folders and `SKIP_DIRS` when
        `root` is not in a git repository. Minified files, files from `installed_files` and
        files matching a pattern from `ignore_patterns` are left out.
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
                 if not any(part.startswith(".") or part in SKIP_DIRS
                            for part in p.relative_to(root).parts[:-1])]
    skip, owned = ignore_patterns(root), installed_files(root)

    def wanted(path: Path) -> bool:
        name = path.as_posix()
        if path.suffix not in (*PYTHON, *RUST, *CPP_SOURCES, *KOTLIN, *JS) or name.endswith(".min.js"):
            return False
        if name in owned or not (root / path).is_file():
            return False
        for pattern in skip:
            if pattern.endswith("/") and name.startswith(pattern):
                return False
            if fnmatch.fnmatchcase(name, pattern):
                return False
        return True

    return sorted(p for p in paths if wanted(p))


def _run(command: list[str], root: Path) -> tuple[int, str]:
    """Run a tool in `root`; return its exit status and its output, standard error last."""
    done = subprocess.run(command, cwd=root, capture_output=True, text=True, check=False)
    return done.returncode, done.stdout + done.stderr


def _in_chunks(command: list[str], files: list[Path], root: Path, tail: tuple[str, ...] = ()) -> tuple[int, str]:
    """Run a tool on the files, `CHUNK` at a time; return the highest status and all output."""
    worst, output = 0, ""
    for start in range(0, len(files), CHUNK):
        names = [p.as_posix() for p in files[start:start + CHUNK]]
        status, text = _run([*command, *names, *tail], root)
        worst, output = max(worst, status), output + text
    return worst, output


def python_target(root: Path) -> str:
    """Finds the Python version the project's code is written for, as ruff names it.

    Args:
        root: The project directory.

    Returns:
        A value for ruff's `target-version`, such as `py314`, or an empty string when the
        project states none. `target-version` in `ruff.toml`, `.ruff.toml` or
        `pyproject.toml` wins; otherwise the lowest version `requires-python` in
        `pyproject.toml` allows.

    Without it ruff assumes an older Python, and reports as undefined a name that newer
    versions resolve later, such as a class named in its own methods' annotations.
    """
    texts = []
    for name in ("ruff.toml", ".ruff.toml", "pyproject.toml"):
        try:
            texts.append((root / name).read_text(encoding="utf-8"))
        except OSError:
            continue
    for text in texts:
        stated = re.search(r"""^\s*target-version\s*=\s*["'](py3\d+)["']""", text, re.MULTILINE)
        if stated:
            return stated.group(1)
    for text in texts:
        required = re.search(r"""^\s*requires-python\s*=\s*["']([^"']*)["']""", text, re.MULTILINE)
        lowest = re.search(r"(?:>=|~=|==)\s*3\.(\d+)", required.group(1)) if required else None
        if lowest:
            return f"py3{lowest.group(1)}"
    return ""


def check_python(tool: str, files: list[Path], root: Path, work: Path) -> tuple[int, str]:
    """Runs ruff with this script's rule selection, for the project's Python version.

    Args:
        tool: Path of the ruff program.
        files: The Python files to check, relative to `root`.
        root: The project directory.
        work: A temporary folder for the settings file.

    Returns:
        0, 1 for findings or 2 when ruff could not run, and ruff's output.
    """
    config = work / "ruff-bugs.toml"
    target = python_target(root)
    config.write_text(RUFF_CONFIG.format(target=f'target-version = "{target}"\n\n' if target else ""),
                      encoding="utf-8")
    status, output = _in_chunks([tool, "check", "--no-cache", "--quiet", "--output-format", "concise",
                                 "--config", str(config), "--"], files, root)
    return min(status, 2), output


def check_rust(tool: str, files: list[Path], root: Path, work: Path) -> tuple[int, str]:
    """Runs clippy on the crate in `root`, denying its `correctness` and `suspicious` groups.

    Args:
        tool: Path of the cargo program.
        files: The crate's Rust files; only their presence matters, since clippy reads the crate.
        root: The project directory, which must hold `Cargo.toml`.
        work: Unused; every tool function takes the same arguments.

    Returns:
        0, or 1 when clippy reports an error or the crate does not compile, with its
        output. Warnings of a run that passes are not returned.
    """
    status, output = _run([tool, "clippy", "--all-targets", "--quiet", "--",
                           "-D", "clippy::correctness", "-D", "clippy::suspicious"], root)
    return (1 if status else 0), (output if status else "")


def check_cpp(tool: str, files: list[Path], root: Path, work: Path) -> tuple[int, str]:
    """Runs clang-tidy on the C++ source files with this script's checks.

    Args:
        tool: Path of the clang-tidy program.
        files: The source files to check, relative to `root`. Headers are not passed.
        root: The project directory.
        work: A temporary folder for the settings file.

    Returns:
        0 or 1 for findings, and clang-tidy's output without its count of warnings. When
        the project has no compile flags on file, the output starts with a note saying so.
    """
    config = work / "clang-tidy-bugs.yaml"
    config.write_text(CLANG_TIDY_CONFIG, encoding="utf-8")
    command, tail, note = [tool, "--quiet", f"--config-file={config}"], (), ""
    database = next((d for d in (root, root / "build") if (d / "compile_commands.json").is_file()), None)
    if database is not None:
        command.append(f"-p={database.resolve()}")
    elif not (root / "compile_flags.txt").is_file():
        tail = ("--", "-std=c++17")
        note = ("bug patterns: no compile_commands.json or compile_flags.txt, so clang-tidy ran with "
                "-std=c++17 alone; errors about missing headers mean it needs the project's flags\n")
    status, output = _in_chunks(command, files, root, tail)
    output = re.sub(r"^\d+ (?:warnings?|errors?)(?: and \d+ errors?)? generated\.\n", "", output, flags=re.MULTILINE)
    return (1 if status else 0), (note + output if status else "")


def check_kotlin(tool: str, files: list[Path], root: Path, work: Path) -> tuple[int, str]:
    """Runs the detekt command-line program with only its `potential-bugs` rule set on.

    Args:
        tool: Path of the detekt program.
        files: The Kotlin files to check, relative to `root`.
        root: The project directory.
        work: A temporary folder for the settings file.

    Returns:
        0, 1 for findings (detekt's status 2) or 2 when detekt could not run, and its output.
    """
    config = work / "detekt-bugs.yml"
    config.write_text(DETEKT_CONFIG, encoding="utf-8")
    status, output = _run([tool, "--build-upon-default-config", "--config", str(config),
                           "--input", ",".join(p.as_posix() for p in files)], root)
    return {0: 0, 2: 1}.get(status, 2), output


def check_js(tool: str, files: list[Path], root: Path, work: Path) -> tuple[int, str]:
    """Runs Biome's linter with the recommended rules of two groups.

    The settings name those rules with the key the installed Biome version knows.

    Args:
        tool: Path of the biome program.
        files: The JavaScript and TypeScript files to check, relative to `root`.
        root: The project directory.
        work: A temporary folder for the settings file.

    Returns:
        0 or 1 for findings, and Biome's output.
    """
    config = work / "biome-bugs.json"
    version = re.search(r"(\d+)\.(\d+)", _run([tool, "--version"], root)[1])
    modern = version is None or (int(version.group(1)), int(version.group(2))) >= BIOME_PRESET_SINCE
    config.write_text(BIOME_CONFIG.format(**(BIOME_KEYS_NEW if modern else BIOME_KEYS_OLD)), encoding="utf-8")
    status, output = _in_chunks([tool, "lint", "--error-on-warnings", f"--config-path={config}"], files, root)
    return (1 if status else 0), (output if status else "")


# (name printed, program, file suffixes, function). Rust is checked only where `Cargo.toml`
# is in the checked directory.
TOOLS = (
    ("ruff", "ruff", PYTHON, check_python),
    ("cargo clippy", "cargo", RUST, check_rust),
    ("clang-tidy", "clang-tidy", CPP_SOURCES, check_cpp),
    ("detekt", "detekt", KOTLIN, check_kotlin),
    ("biome", "biome", JS, check_js),
)


def find_tool(name: str, program: str, root: Path) -> str | None:
    """Finds the program that runs one of this script's tools.

    Args:
        name: The tool's name in `TOOLS`.
        program: The program's file name.
        root: The project directory.

    Returns:
        The program's path, or None when it is not installed. It is looked for on the
        `PATH`, then in the project's `TOOL_DIRS_PROJECT` folders, then in the home
        folder's `TOOL_DIRS_HOME`; Biome in the project's `node_modules` comes before the
        `PATH`. For clippy, None also when cargo is installed without the clippy component.
    """
    places = [*(root / d for d in TOOL_DIRS_PROJECT), *(Path.home() / d for d in TOOL_DIRS_HOME)]
    # Absolute, because the tools run with the project as their folder; a link is not
    # followed, so a program is run under the name it was found by.
    local = next((str((place / program).absolute()) for place in places if (place / program).is_file()), None)
    if name == "biome" and local and Path(local).parent == (root / TOOL_DIRS_PROJECT[0]).absolute():
        return local
    found = shutil.which(program) or local
    if found and name == "cargo clippy" and _run([found, "clippy", "--version"], root)[0] != 0:
        return None
    return found


def main(argv: list[str]) -> int:
    """Runs every tool the project's languages call for, below the directory on the command line.

    Args:
        argv: The command-line arguments after the script name: at most one directory.

    Returns:
        The process exit status described in the file header.
    """
    root = Path(argv[0] if argv else ".")
    if not root.is_dir():
        print(f"check_bug_patterns: not a directory: {root}", file=sys.stderr)
        return 2
    files = source_files(root)
    checked, failed, unavailable = 0, [], []
    with tempfile.TemporaryDirectory() as tmp:
        for name, program, suffixes, check in TOOLS:
            mine = [p for p in files if p.suffix in suffixes]
            if not mine or (check is check_rust and not (root / "Cargo.toml").is_file()):
                continue
            tool = find_tool(name, program, root)
            if tool is None:
                unavailable.append(
                    f"bug patterns: the program `{program}` ({name}) was not found, so {len(mine)} file(s) were "
                    f"not checked. Looked on the PATH, in this project's {', '.join(TOOL_DIRS_PROJECT)}, and in "
                    f"~/{' and ~/'.join(TOOL_DIRS_HOME)}. Install it: {INSTALL[name]}")
                continue
            status, output = check(tool, mine, root, Path(tmp))
            if output.strip():
                print(output.rstrip("\n"))
            if status == 2:
                unavailable.append(f"bug patterns: {name} could not run; its output is above")
            elif status:
                failed.append(name)
            checked += len(mine)
    if unavailable:
        print("\n".join(unavailable), file=sys.stderr)
    if failed:
        print(f"\nbug patterns: findings from {', '.join(failed)}. Fix the code. Silence a finding that is "
              "intended where it occurs, with the tool's marker and the reason.")
        return 1
    if unavailable:
        print("bug patterns: not passed, because a tool is missing or failed", file=sys.stderr)
        return 2
    if not checked:
        print("bug patterns: no files to check")
    else:
        print(f"bug patterns: no findings ({checked} file{'' if checked == 1 else 's'})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
