"""Tests for `scripts/check_single_pass.py`, the one-shot-parameter check.

The check exists because a generator yields once and a second pass silently sees nothing:
`Hub._landed_commits` verified the tasks it was given by looping over `ids`, then built its
answer from `ids` again, so every turn's merged tail lost its commits while every test stayed
green by passing a list (transcript of 2026-12-05, entries 1552 to 1564). A test of that method
could not fail, so the guard is static, and these cases concentrate on proving it finds the
defect rather than only that it stays quiet.

The script is a standalone program, not an installed module, so it is imported by path.
"""

import ast
import importlib.util
import re
import textwrap
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent


def _load():
    """Imports `scripts/check_single_pass.py` by path and returns the module."""
    spec = importlib.util.spec_from_file_location(
        "check_single_pass", _ROOT / "scripts" / "check_single_pass.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


_CHECK = _load()


def findings(source: str) -> list[str]:
    """Returns the check's findings for a source string, labelled `t.py`.

    Args:
        source: A module's text, written indented for readability here and dedented to parse.

    Returns:
        One line per parameter its own function walks more than once.
    """
    return _CHECK.find_reuse(ast.parse(textwrap.dedent(source)), "t.py")


# ----- The defect, in miniature ---------------------------------------------------------------


def test_a_loop_and_a_comprehension_over_the_same_parameter_is_a_finding() -> None:
    """Exactly `Hub._landed_commits`: verify in a loop, then answer from the same `ids`."""
    out = findings(
        """
        def landed(ids: Iterable[str]) -> dict[str, str]:
            for one in ids:
                verify(one)
            return {one: store[one] for one in ids if one in store}
        """
    )
    assert len(out) == 1 and "'ids'" in out[0]


def test_the_finding_lists_every_line_that_walks_it() -> None:
    """A reader has to see both passes, since the second one is the bug and the first is fine."""
    out = findings(
        """
        def landed(ids: Iterable[str]) -> int:
            seen = 0
            for one in ids:
                seen += 1
            total = 0
            for one in ids:
                total += 1
            return seen + total
        """
    )
    assert len(out) == 1
    lines = re.search(r"\(:([0-9]+), :([0-9]+)\)", out[0])
    assert lines is not None and int(lines.group(1)) < int(lines.group(2))


def test_a_bare_annotation_is_the_same_promise() -> None:
    """`Iterable` without a subscript promises just as much, and is checked the same."""
    assert (
        len(
            findings(
                """
        def landed(ids: Iterable) -> list:
            first = list(ids)
            return [one for one in ids]
        """
            )
        )
        == 1
    )


# ----- Shapes that are correct, so the check stays usable -------------------------------------


def test_one_walk_is_no_finding() -> None:
    """The whole point is a second pass; one pass is fine however the body then uses the copy."""
    assert (
        findings(
            """
        def landed(ids: Iterable[str]) -> list[str]:
            wanted = list(ids)
            return [one.upper() for one in wanted]
        """
        )
        == []
    )


def test_a_sequence_may_be_walked_as_often_as_it_likes() -> None:
    """`Sequence` is re-iterable by contract, which is the fix `Sequence[str]` would buy."""
    assert (
        findings(
            """
        def landed(ids: Sequence[str]) -> int:
            return len([one for one in ids]) + sum(1 for one in ids)
        """
        )
        == []
    )


def test_an_unannotated_parameter_is_nobody_s_contract() -> None:
    """Without the annotation there is no promise of one-shot behaviour to enforce."""
    assert (
        findings(
            """
        def landed(ids) -> int:
            return sum(1 for one in ids) + len([one for one in ids])
        """
        )
        == []
    )


def test_a_local_variable_walked_twice_is_no_finding() -> None:
    """Only parameters are one-shot; a list the function made itself may be walked again."""
    assert (
        findings(
            """
        def landed(ids: Iterable[str]) -> int:
            names = [one for one in ids]
            return len(names) + sum(1 for one in names)
        """
        )
        == []
    )


def test_a_union_annotation_is_not_recognised() -> None:
    """A stated limit, pinned so a future reader knows the check is silent here by design."""
    assert (
        findings(
            """
        def landed(ids: Iterable[str] | None) -> int:
            return sum(1 for one in ids) + len([one for one in ids])
        """
        )
        == []
    )


# ----- The repository's own sources -----------------------------------------------------------


def test_the_hub_sources_pass_the_check() -> None:
    """Nothing in `src/` or `scripts/` walks a one-shot parameter twice.

    `reconcile.landed_commits` is the sibling worth naming: it takes `only: Iterable` and
    materialises `wanted = set(only)` first, so it is one walk and passes for the right reason.
    """
    found = []
    for folder in ("src", "scripts"):
        found += [_CHECK.check_file(p) for p in sorted((_ROOT / folder).rglob("*.py"))]
    assert [line for file in found for line in file] == []


def test_the_script_exits_one_on_a_file_with_the_defect(tmp_path: Path) -> None:
    """The command line is what a person runs, so its exit codes are part of the contract."""
    bad = tmp_path / "bad.py"
    bad.write_text(
        "def landed(ids: Iterable[str]) -> dict:\n"
        "    for one in ids:\n"
        "        verify(one)\n"
        "    return {one: 1 for one in ids}\n",
        encoding="utf-8",
    )
    assert _CHECK.main([str(bad)]) == 1
    assert _CHECK.main([str(_ROOT / "src")]) == 0
    assert _CHECK.main([str(tmp_path / "absent.py")]) == 2
