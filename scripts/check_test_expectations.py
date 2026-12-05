r"""Reports what a change takes away from the checks, for whoever reviews it.

A seat proves its code by breaking it and watching a test fail. That proof is worth nothing when
the branch also edits the test that would have objected: the mutation then passes, and a reviewer
reading "373 passed" sees a green suite that was quietly asked a different question
(`docs/notes/meta-log.md`, row 42). This script names what a change took away from the tests, so
the reviewer sees the deletions and rewrites before merging and can ask for the reason. It decides
nothing, which is why it exits 0: whether a removed assertion was a mistake or the point of the
task is a judgement about the task, not about the diff.

Four kinds of finding:

  - a test function a file had and no longer has, whether it was deleted or renamed;
  - an assertion the file had and no longer has, outside a test function already reported;
  - a check `land.sh` used to run and no longer runs;
  - a gate switch `land.sh` can no longer turn on, or an argument it no longer passes on.

The first two are read from the syntax tree rather than from diff lines, so a re-wrapped or
re-indented assertion is not a finding while one whose text changed is. Assertions are compared as
their source with every space removed, so `assert a == b` and `assert a==b` are the same expectation
and a changed literal or message is not. A head version that does not parse is skipped: the compiler
will report that file, and every one of its tests would read as removed beside a syntax error.

The last two kinds exist because `land.sh` runs the copy of itself bash read before the merge, so a
branch that weakens it still faces the old gates on its own landing and only the next landing loses
them: this print is the only moment anyone sees it (entries 1115, 1124). It reads the shell script
line by line. A line runs a check when it names a program under `scripts/`, `pytest`, `ruff`,
`node --check` or `bash -n`, or expands an array assigned one of those, and the lines that are gone
are reported: a commented-out gate is gone, and a gate given `|| true` reads as one removal and one
addition, which is how a reviewer comes to ask about it.

A gate can also be turned off with every line that runs a check left where it was, which is the
fourth kind. `land.sh` keeps each gate in a variable holding 0 or 1 and reaches `task_order.py`
through arguments appended to an array, so a branch that flips a default to 0 or deletes an append
disables a gate without removing a check line, which a reader looking only for check lines cannot see
at all (entries 1170, 1171). The script therefore records which variables each version assigns `1`,
meaning the gate can be turned on, and which argument appends it makes, and reports a gate that can
no longer be turned on and an append that is gone. A switch losing only its `0` is left alone: that
means the gate can no longer be switched off, which is not a check being taken away.

Usage:
    python3 scripts/check_test_expectations.py --against main [PATH ...]
    python3 scripts/check_test_expectations.py --against main --head agents/fix [PATH ...]
    python3 scripts/check_test_expectations.py --diff BASE [PATH ...]

`--against REF` compares `HEAD`, or `--head REV`, with `git merge-base REF REV`: work that landed
on `REF` after the branch was cut is not this branch's doing, so it is not reported. `--diff BASE`
takes the base revision directly, which is what a test of this script uses. `PATH` narrows the
files, defaulting to `tests/`, `scripts/ui_check.py` and `land.sh`: the web check holds assertions
about the page as a test file does, and `land.sh` holds the gates that decide whether anything is
merged at all, so a branch that edits either out is worth seeing.

Prints the findings, grouped by file, and a summary. Exit codes: 0 always, or 1 with findings when
`--strict` is given; 2 for bad arguments or a git failure. Requires Python 3.9 or newer, and git.
"""

from __future__ import annotations

import argparse
import ast
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path, PurePosixPath

DEFAULT_SCOPE = ("tests/", "scripts/ui_check.py", "land.sh")
# The merge gate, named so its findings come from the shell reader rather than the Python one.
GATE_FILE = "land.sh"

# A line runs a check when it names one of these, or expands an array assigned one.
_CHECK_WORD = re.compile(r"\bpytest\b|\bruff\b|\bnode --check\b|\bbash -n\b")
_CHECK_SCRIPT = re.compile(r"\bscripts/[A-Za-z0-9_-]+\.py\b")
_ASSIGNMENT = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=\(")
_ARRAY_USE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\[@\]\}")
# How `land.sh` turns a gate off without touching a line that runs a check: a switch assigned
# 0 or 1, and the arguments appended to the options handed to `task_order.py`.
_SWITCH = re.compile(r"\b([a-z_][a-z0-9_]*)=(0|1)\b")
_APPEND = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\+=\(")


class GitError(Exception):
    """git refused the revision or the file, so the comparison cannot be made."""


def git(*args: str) -> str:
    """Runs git in the current directory and returns its output, or raises `GitError`."""
    done = subprocess.run(
        ["git", *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        raise GitError(f"git {' '.join(args)}: {done.stderr.strip()}")
    return done.stdout


def merge_base(left: str, right: str) -> str:
    """Returns the commit where `left` and `right` diverged."""
    return git("merge-base", left, right).strip()


def file_at(revision: str, path: str) -> str:
    """Returns `path` as of `revision`, or an empty string when that revision has no such file."""
    done = subprocess.run(
        ["git", "show", f"{revision}:{path}"],
        capture_output=True,
        text=True,
        check=False,
    )
    return done.stdout if done.returncode == 0 else ""


def in_scope(path: str, scope: tuple[str, ...]) -> bool:
    """Whether `path` holds test expectations this script reads."""
    return any(
        path.startswith(prefix) or PurePosixPath(path).name == prefix for prefix in scope
    )


def changed_files(
    base: str, head: str, scope: tuple[str, ...], keep: Callable[[str], bool]
) -> list[str]:
    """Returns the files `head` changed against `base` that are in `scope` and `keep`.

    Added and deleted files are included, since a file that appears or vanishes changes what the
    branch asks the tests. `keep` chooses the reader: Python files hold test expectations, the merge
    gate holds its checks as shell lines, and reading one as the other could only invent findings.
    """
    out = git("diff", "--name-only", base, head, "--", *scope)
    return sorted(
        line for line in out.splitlines() if line and in_scope(line, scope) and keep(line)
    )


def _holds_expectations(path: str) -> bool:
    """Whether the file holds test expectations, which for this script means it is Python."""
    return path.endswith(".py")


def _is_merge_gate(path: str) -> bool:
    """Whether the file is the script that decides whether anything merges."""
    return PurePosixPath(path).name == GATE_FILE


class Expectations:
    """What one file's source promises: its test functions and the assertions inside each.

    Built from a single parse. `every_function` decides what counts as a holder of expectations: a
    test module's `test_*` functions, or all of a check script's functions, since `ui_check.py`
    names its steps `check_*`. A file that does not parse yields nothing and `parses` is false: a
    syntax error is reported by the compiler, and guessing at the contents of a broken file would
    invent findings.
    """

    def __init__(self, source: str, every_function: bool = False) -> None:
        """Reads `source`; `every_function` is set for a check script rather than a test module."""
        self.parses = True
        self.every_function = every_function
        self.tests: dict[str, int] = {}
        self.assertions: dict[str, list[tuple[int, str]]] = {}
        try:
            tree = ast.parse(source)
        except SyntaxError:
            self.parses = False
            return
        for node in _holders(tree, every_function):
            name = node.name
            self.tests[name] = node.lineno
            self.assertions[name] = [
                (child.lineno, _key(source, child), _shown(source, child))
                for child in _assertions(node)
            ]

    def keys(self) -> set[str]:
        """Returns every assertion's comparison key, wherever it sits in the file."""
        return {key for found in self.assertions.values() for _, key, _ in found if key}


def _holders(tree: ast.AST, every_function: bool) -> list[ast.AST]:
    """Returns the functions whose body holds expectations, including methods of a test class."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and (
            every_function or node.name.startswith("test_")
        ):
            found.append(node)
    return found


def _assertions(node: ast.AST) -> list[ast.AST]:
    """Returns the nodes holding an expectation inside `node`: `assert`, and `pytest.raises`."""
    found = []
    for child in ast.walk(node):
        if isinstance(child, ast.Assert):
            found.append(child)
        elif isinstance(child, ast.Call):
            text = ast.unparse(child.func)
            if text in {"pytest.raises", "pytest.fail", "pytest.xfail", "raises"}:
                found.append(child)
    return sorted(found, key=lambda child: child.lineno)


def _segment(source: str, node: ast.AST) -> str:
    """Returns the statement's own source text, or its first line when the tree cannot say.

    The whole statement is taken, not just its first line, because an assertion split over lines is
    one expectation and its text may change below the line it starts on.
    """
    segment = ast.get_source_segment(source, node)
    if segment is None:
        lines = source.splitlines()
        segment = lines[node.lineno - 1] if node.lineno - 1 < len(lines) else ""
    return segment


def _key(source: str, node: ast.AST) -> str:
    """Returns an expectation's source with the spaces removed, so layout is not a finding."""
    return "".join(_segment(source, node).split())


def _shown(source: str, node: ast.AST) -> str:
    """Returns an expectation as a reviewer can read it: one line, its spaces left alone.

    The comparison throws spaces away so a re-wrap is not a finding; quoting that would turn
    `assert "held" in refused` into `assert"held"inrefused`, which a reviewer cannot check against
    the file (#1109).
    """
    return " ".join(_segment(source, node).split())


def report(base: str, head: str, scope: tuple[str, ...]) -> list[str]:
    """Returns the findings for `head` against `base`, one readable line each, grouped by file."""
    findings: list[str] = []
    for path in changed_files(base, head, scope, _holds_expectations):
        # A check script holds its expectations in functions named for their steps; a test module
        # holds them only in `test_*` functions, so a helper's assertion is not mistaken for a gate.
        every = not Path(path).name.startswith("test_")
        before = Expectations(file_at(base, path), every)
        after = Expectations(file_at(head, path), every)
        if not after.parses:
            continue
        gone = sorted(set(before.tests) - set(after.tests))
        added = sorted(set(after.tests) - set(before.tests))
        for name in gone:
            findings.append(f"{path}: test function {name} is gone")
        if gone and added:
            note = ", ".join(added)
            findings.append(
                f"{path}: this file adds {note}, so a removal above may be a rename"
            )
        kept_keys = after.keys()
        for name in sorted(set(before.tests) & set(after.tests)):
            for line, key, shown in before.assertions[name]:
                if key and key not in kept_keys:
                    findings.append(
                        f"{path}:{line}: assertion in {name} is gone: {shown[:110]}"
                    )
    return findings


def gate_steps(source: str) -> set[str]:
    """Returns the checks a shell script runs, one comparable string per line that runs one.

    A line counts when it names a program the table treats as a check, or expands an array assigned
    one: `land.sh` builds its test and lint commands into arrays and runs `"${test_cmd[@]}"`, so the
    line that runs the suite holds no check word of its own. An assignment is read to learn those
    array names and is not itself a step, so retuning a flag list is not a finding.
    """
    assigned: set[str] = set()
    steps: set[str] = set()
    for raw in source.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        made = _ASSIGNMENT.match(line)
        if made:
            if _CHECK_WORD.search(line) or _CHECK_SCRIPT.search(line):
                assigned.add(made.group(1))
            continue
        if (
            _CHECK_WORD.search(line)
            or _CHECK_SCRIPT.search(line)
            or {m.group(1) for m in _ARRAY_USE.finditer(line)} & assigned
        ):
            steps.add(_step_key(line))
    return steps


def gate_switches(source: str) -> tuple[dict[str, set[str]], set[str]]:
    """Returns the values each switch takes, and the argument appends the script makes.

    A switch is any variable assigned `0` or `1`, which is how `land.sh` spells a gate being on or
    off: `local … review_check=1` is the default and a case arm such as `--no-reviews)
    review_check=0 ;;` is the flag that turns it off, so both halves read the same way. An append
    counts when its array holds command arguments - `order_args+=(--check-owns)` - because dropping
    one changes what a check enforces while leaving every line that runs a check in place. It is found
    anywhere in the line, since a guard often precedes it: `((check_owns)) && order_args+=(...)`.
    Arrays that collect names for printing are not switches, and counting them would bury the finding.
    """
    values: dict[str, set[str]] = {}
    appends: set[str] = set()
    for raw in source.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        for name, value in _SWITCH.findall(line):
            values.setdefault(name, set()).add(value)
        made = _APPEND.search(line)
        if made and made.group(1).endswith("_args"):
            appends.add(_step_key(line))
    return values, appends


def switch_findings(
    path: str, before: dict[str, set[str]], after: dict[str, set[str]]
) -> list[str]:
    """Returns one line per gate that was switchable on and no longer is, named in order.

    A gate counts as lost when the base assigned it `1` somewhere and the head never does, so both
    weakenings read the same: the default flipped to `0`, and the flag that set it to `1` deleted.
    """
    findings: list[str] = []
    for name in sorted(before):
        if "1" not in before[name] or "1" in after.get(name, set()):
            continue
        now = after.get(name, set())
        state = " or ".join(sorted(now)) if now else "nothing"
        findings.append(
            f"{path}: gate switch {name} can no longer be turned on, "
            f"it is now assigned {state}"
        )
    return findings


def _step_key(line: str) -> str:
    """Returns a check line as one comparable string, dropping only bash's block punctuation.

    Everything else stays, including a `|| true`: a gate given one runs and reports success, which is
    a removal of the gate and an addition of a no-op, and the reviewer reads both and asks.
    """
    text = " ".join(line.split())
    for affix in ("; then", "; do", ";"):
        if text.endswith(affix):
            return text[: -len(affix)].rstrip()
    return text


def gate_report(base: str, head: str, scope: tuple[str, ...]) -> list[str]:
    """Returns the findings for the merge gate itself, one readable line each.

    `land.sh` runs the copy of itself bash read before the merge, so the branch that weakens it is
    still gated by the older copy and only the next landing loses the check. This report is therefore
    the only look anyone gets at it, which is why it prints what is gone rather than judging it.
    """
    findings: list[str] = []
    for path in changed_files(base, head, scope, _is_merge_gate):
        before = gate_steps(file_at(base, path))
        after = gate_steps(file_at(head, path))
        gone = sorted(before - after)
        added = sorted(after - before)
        for step in gone:
            findings.append(f"{path}: this check no longer runs: {step[:120]}")
        if gone and added:
            joined = "; ".join(added)[:220]
            findings.append(
                f"{path}: this file adds {len(added)} check line(s), so a removal above may be "
                f"a rewrite: {joined}"
            )
        # The switch findings come after the note above, so that note still reads as the last word
        # on the check lines it describes rather than on a flag further down.
        before_values, before_appends = gate_switches(file_at(base, path))
        after_values, after_appends = gate_switches(file_at(head, path))
        findings += switch_findings(path, before_values, after_values)
        for line in sorted(before_appends - after_appends):
            findings.append(f"{path}: this argument is no longer passed on: {line[:120]}")
    return findings


def main(argv: list[str] | None = None) -> int:
    """Prints the findings for a branch and exits 0, or 1 with `--strict` when there are any."""
    parser = argparse.ArgumentParser(prog="check_test_expectations.py")
    base = parser.add_mutually_exclusive_group(required=True)
    base.add_argument("--against", metavar="REF", help="compare with where REF and HEAD diverged")
    base.add_argument("--diff", metavar="BASE", help="compare with BASE as given")
    parser.add_argument("--head", default="HEAD", metavar="REV", help="defaults to HEAD")
    parser.add_argument("--strict", action="store_true", help="exit 1 when there are findings")
    parser.add_argument("paths", nargs="*", metavar="PATH")
    args = parser.parse_args(argv)
    scope = tuple(args.paths) if args.paths else DEFAULT_SCOPE
    try:
        base_rev = (
            merge_base(args.against, args.head) if args.against else args.diff
        )
        found = report(base_rev, args.head, scope)
        gates = gate_report(base_rev, args.head, scope)
    except GitError as error:
        print(f"check_test_expectations: {error}", file=sys.stderr)
        return 2
    if not found and not gates:
        print("checks: nothing removed")
        return 0
    if found:
        print(
            f"Test expectations {args.head} removes, against {base_rev} "
            "(a report for the reviewer; the reason is the reviewer's to ask for):"
        )
        for line in found:
            print(f"  {line}")
        print(f"test expectations: {len(found)} findings")
    if gates:
        print(
            f"Merge gates {args.head} removes or disables, against {base_rev} "
            "(the only look: land.sh runs the copy of itself it read before the merge):"
        )
        for line in gates:
            print(f"  {line}")
        print(f"merge gates: {len(gates)} findings")
    return 1 if args.strict else 0


if __name__ == "__main__":
    sys.exit(main())
