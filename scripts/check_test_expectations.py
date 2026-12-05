r"""Reports the test expectations a change deletes or rewrites, for whoever reviews it.

A seat proves its code by breaking it and watching a test fail. That proof is worth nothing when
the branch also edits the test that would have objected: the mutation then passes, and a reviewer
reading "373 passed" sees a green suite that was quietly asked a different question
(`docs/notes/meta-log.md`, row 42). This script names what a change took away from the tests, so
the reviewer sees the deletions and rewrites before merging and can ask for the reason. It decides
nothing, which is why it exits 0: whether a removed assertion was a mistake or the point of the
task is a judgement about the task, not about the diff.

Two kinds of finding, both read from the syntax tree rather than from diff lines, so a re-wrapped
or re-indented assertion is not a finding while one whose text changed is:

  - a test function the file had and no longer has, whether it was deleted or renamed;
  - an assertion the file had and no longer has, outside a test function already reported.

Assertions are compared as their source with every space removed, so `assert a == b` and
`assert a==b` are the same expectation and a changed literal or message is not. A head version that
does not parse is skipped: the compiler will report that file, and every one of its tests would read
as removed beside a syntax error.

Usage:
    python3 scripts/check_test_expectations.py --against main [PATH ...]
    python3 scripts/check_test_expectations.py --against main --head agents/fix [PATH ...]
    python3 scripts/check_test_expectations.py --diff BASE [PATH ...]

`--against REF` compares `HEAD`, or `--head REV`, with `git merge-base REF REV`: work that landed
on `REF` after the branch was cut is not this branch's doing, so it is not reported. `--diff BASE`
takes the base revision directly, which is what a test of this script uses. `PATH` narrows the
files, defaulting to `tests/` and `scripts/ui_check.py`; the web check holds assertions about the
page in the same way a test file does, so a branch that edits them out is worth seeing.

Prints the findings, grouped by file, and a summary. Exit codes: 0 always, or 1 with findings when
`--strict` is given; 2 for bad arguments or a git failure. Requires Python 3.9 or newer, and git.
"""

from __future__ import annotations

import argparse
import ast
import subprocess
import sys
from pathlib import Path, PurePosixPath

DEFAULT_SCOPE = ("tests/", "scripts/ui_check.py")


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


def changed_files(base: str, head: str, scope: tuple[str, ...]) -> list[str]:
    """Returns the files `head` changed against `base` that are in `scope`, added ones included."""
    out = git("diff", "--name-only", base, head, "--", *scope)
    return sorted(line for line in out.splitlines() if line and in_scope(line, scope))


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
    for path in changed_files(base, head, scope):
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
    except GitError as error:
        print(f"check_test_expectations: {error}", file=sys.stderr)
        return 2
    if found:
        print(
            f"Test expectations {args.head} removes, against {base_rev} "
            "(a report for the reviewer; the reason is the reviewer's to ask for):"
        )
        for line in found:
            print(f"  {line}")
        print(f"test expectations: {len(found)} findings")
        return 1 if args.strict else 0
    print("test expectations: nothing removed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
