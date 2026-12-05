r"""Checks that no function walks an `Iterable` parameter more than once.

A generator yields once: the second pass sees an exhausted object and no items, and the code
reads as though it had checked everything. This is the bug that kept `Recently merged:` from
naming any commit after `T130` went live (transcript of 2026-12-05, entries 1552 to 1564):
`Hub._landed_commits` looped over `ids` to verify them, then built its answer from `ids` again,
so every turn answered with nothing while every test - which passed a list - stayed green.

What counts as a finding: a parameter annotated `Iterable`, `Iterator` or `Generator`, bare or
subscripted, that its own body consumes in more than one place. A consumption is a `for` or a
comprehension that walks it, or passing it as the first positional argument of a call, since
`list(x)`, `sum(x)` and `any(x)` each walk it once. A parameter annotated `Sequence` or
`Collection` is re-iterable by contract, and an unannotated one is nobody's contract; both stay
quiet, as does a parameter consumed once however it is used.

Two limits, stated because a guard that hides them reports clean code that is not:

- the annotation is the whole trigger, so an unannotated parameter is never checked, and a
  union like `Iterable[str] | None` is not recognised;
- dataflow is not followed. Handing the parameter to a function counts as one consumption
  whether or not that function walks it, and materialising it into a new name clears the check,
  because the copies carry the later passes - which is the fix, so it is not a false pass.

Usage:
    python3 scripts/check_single_pass.py [PATH ...]   (default: src)

A PATH may be a file or a folder; folders are searched for `*.py` recursively.

Prints one line per finding, as `path:line: func: parameter 'x' is walked twice (:a, :b)`.
Exit codes: 0 no findings; 1 findings; 2 a path is missing or a file does not parse.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

# Annotations that promise a one-shot iterable. `Sequence` and `Collection` are absent on
# purpose: a list or a set may be walked as often as the body likes.
ONE_SHOT = {"Iterable", "Iterator", "Generator"}


def find_reuse(tree: ast.Module, name: str) -> list[str]:
    """Returns one line per parameter of `tree` that its own function walks more than once.

    Args:
        tree: A parsed module, from `ast.parse`.
        name: Where the tree came from, used to label findings.

    Returns:
        Findings as `name:line: func: parameter 'x' is walked twice (:a, :b)`, the first
        consumption's line, listing every line that consumes it.
    """
    findings: list[str] = []
    for fn in [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)
    ]:
        walked = _consumptions(fn)
        for param in _one_shot_params(fn):
            lines = sorted({line for line, used in walked if used == param})
            if len(lines) > 1:
                where = ", ".join(f":{line}" for line in lines)
                findings.append(
                    f"{name}:{lines[0]}: {fn.name}: parameter '{param}' is walked twice ({where})"
                )
    return findings


def _one_shot_params(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    """Returns the parameters annotated as a one-shot iterable, bare or subscripted."""
    params = [*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs]
    out = []
    for arg in params:
        annotation = arg.annotation
        names: set[str] = set()
        while isinstance(annotation, ast.Subscript):
            if isinstance(annotation.value, ast.Name):
                names.add(annotation.value.id)
            annotation = annotation.slice
        if isinstance(annotation, ast.Name):
            names.add(annotation.id)
        if names & ONE_SHOT:
            out.append(arg.arg)
    return out


def _consumptions(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[tuple[int, str]]:
    """Returns `(line, parameter)` for each place the body walks a name.

    Loops, comprehensions and generator expressions walk it directly; a call that takes it as
    its first positional argument walks it too, which is where `list(...)`, `set(...)` and
    `sorted(...)` - the fix for this defect - show up as the one consumption they are.
    """
    out: list[tuple[int, str]] = []
    for node in ast.walk(fn):
        if isinstance(node, (ast.For, ast.AsyncFor)) and isinstance(
            node.iter, ast.Name
        ):
            out.append((node.iter.lineno, node.iter.id))
        elif isinstance(
            node, ast.ListComp | ast.GeneratorExp | ast.SetComp | ast.DictComp
        ):
            for gen in node.generators:
                if isinstance(gen.iter, ast.Name):
                    out.append((gen.iter.lineno, gen.iter.id))
        elif (
            isinstance(node, ast.Call)
            and node.args
            and isinstance(node.args[0], ast.Name)
        ):
            out.append((node.args[0].lineno, node.args[0].id))
    return out


def check_file(path: Path) -> list[str]:
    """Returns the findings in one file, empty when it parses cleanly.

    Args:
        path: A Python file to check.

    Raises:
        SyntaxError: The file is not valid Python; `main` reports it as a usage error.
        OSError: The file cannot be read.
    """
    return find_reuse(ast.parse(path.read_text(encoding="utf-8")), path.as_posix())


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
            print(f"single pass: no such path: {path}", file=sys.stderr)
            return 2

    findings: list[str] = []
    for file in files:
        try:
            findings += check_file(file)
        except (OSError, SyntaxError, UnicodeDecodeError) as exc:
            print(f"single pass: cannot check {file}: {exc}", file=sys.stderr)
            return 2

    if findings:
        print("\n".join(findings))
        print(
            f"{len(findings)} finding(s). Walk the parameter once, or materialise it into a "
            f"local first and let the copies carry the later passes."
        )
        return 1
    print(f"single pass: no findings ({len(files)} files)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
