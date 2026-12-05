r"""Checks that no `__init__` resets an attribute a helper it called had already set.

An `__init__` that calls a helper before its own attribute defaults are written hands the
helper's work to the default: the later assignment wins and the helper's value is discarded.
This found the bug that made `Recently merged:` drop every commit hash once `T129` went live
(transcript of 2026-12-05, entries 1521 to 1534): `Hub.__init__` called `_watch_merges()`,
which sets `self.repo`, and two lines later wrote `self.repo: Path | None = None`. The suite
passed because every test that reached the code built the object by hand.

What counts as a finding: in an `__init__`, an assignment to `self.X` that comes after a call
to `self.H()` in the same `__init__`, where `H` assigns `self.X`. Plain and annotated
assignments both count - the defect named above was annotated - and an annotation with no
value is only a declaration, so it is not a finding. A helper defined outside the class is
invisible here, and so is a base class's attribute; neither is reported.

Only `__init__` is checked. Any other method can be called twice, so re-setting an attribute
it set earlier is that method's business.

Usage:
    python3 scripts/check_init_order.py [PATH ...]   (default: src)

A PATH may be a file or a folder; folders are searched for `*.py` recursively.

Prints one line per finding, as `path:line: Class.__init__ sets self.x after self.h() at
:line`. Exit codes: 0 no findings; 1 findings; 2 a path is missing or a file does not parse.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path


def find_resets(tree: ast.Module, name: str) -> list[str]:
    """Returns one line per attribute an `__init__` resets after a helper set it.

    Args:
        tree: A parsed module, from `ast.parse`.
        name: Where the tree came from, used to label findings.

    Returns:
        Findings as `name:line: Class.__init__ sets self.x after self.h() at :line`, in the
        order the resets appear in the file.
    """
    findings: list[str] = []
    for cls in [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]:
        methods = [fn for fn in cls.body if isinstance(fn, ast.FunctionDef)]
        written = {fn.name: _assigned(fn) for fn in methods}
        init = next((fn for fn in methods if fn.name == "__init__"), None)
        if init is None:
            continue
        steps = _steps(init)
        for i, step in enumerate(steps):
            if step[0] != "call":
                continue
            _, helper, call_line = step
            helper_attrs = written.get(helper, frozenset())
            for kind, attr, line in steps[i + 1 :]:
                if kind == "set" and attr in helper_attrs:
                    findings.append(
                        f"{name}:{line}: {cls.name}.__init__ sets self.{attr} "
                        f"after self.{helper}() at :{call_line}"
                    )
    return findings


def _assigned(node: ast.FunctionDef) -> frozenset[str]:
    """Returns the `self` attributes a function assigns, annotations included."""
    out = set()
    for inner in ast.walk(node):
        if not isinstance(inner, (ast.Assign, ast.AnnAssign)) or inner.value is None:
            continue
        targets = inner.targets if isinstance(inner, ast.Assign) else [inner.target]
        for target in targets:
            if (
                isinstance(target, ast.Attribute)
                and isinstance(target.ctx, ast.Store)
                and isinstance(target.value, ast.Name)
                and target.value.id == "self"
            ):
                out.add(target.attr)
    return frozenset(out)


def _steps(init: ast.FunctionDef) -> list[tuple[str, str, int]]:
    """Returns what an `__init__` does to `self`, in source order.

    Each step is `("call", helper, line)` for `self.helper()` or `("set", attr, line)` for an
    assignment to `self.attr`. A nested function counts as the `__init__`'s own work: it can
    only widen the set of attributes, and a reset found through it is worth reading.
    """
    steps: list[tuple[str, str, int]] = []
    for node in ast.walk(init):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "self"
        ):
            steps.append(("call", node.func.attr, node.lineno))
    for node in ast.walk(init):
        if not isinstance(node, (ast.Assign, ast.AnnAssign)) or node.value is None:
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:
            if (
                isinstance(target, ast.Attribute)
                and isinstance(target.ctx, ast.Store)
                and isinstance(target.value, ast.Name)
                and target.value.id == "self"
            ):
                steps.append(("set", target.attr, node.lineno))
    return sorted(steps, key=lambda s: s[2])


def check_file(path: Path) -> list[str]:
    """Returns the findings in one file, empty when it parses cleanly.

    Args:
        path: A Python file to check.

    Raises:
        SyntaxError: The file is not valid Python; `main` reports it as a usage error.
        OSError: The file cannot be read.
    """
    return find_resets(ast.parse(path.read_text(encoding="utf-8")), path.as_posix())


def main(argv: list[str]) -> int:
    """Checks each path given and prints what it finds. Returns the exit code.

    Args:
        argv: Files and folders to check; empty means `src`.

    Returns:
        0 with no findings, 1 with findings, 2 when a path is missing or a file does not parse.
    """
    paths = [Path(a) for a in argv] or [Path("src")]
    files: list[Path] = []
    for path in paths:
        if path.is_file():
            files.append(path)
        elif path.is_dir():
            files.extend(sorted(path.rglob("*.py")))
        else:
            print(f"init order: no such path: {path}", file=sys.stderr)
            return 2

    findings: list[str] = []
    for file in files:
        try:
            findings += check_file(file)
        except (OSError, SyntaxError, UnicodeDecodeError) as exc:
            print(f"init order: cannot check {file}: {exc}", file=sys.stderr)
            return 2

    if findings:
        print("\n".join(findings))
        print(
            f"{len(findings)} finding(s). Move the default above the call, or the call to "
            f"the end of __init__."
        )
        return 1
    print(f"init order: no findings ({len(files)} files)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
