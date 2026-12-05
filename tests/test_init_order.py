"""Tests for `scripts/check_init_order.py`, the `__init__` ordering check.

The check exists because of a defect the suite could not see: `Hub.__init__` called
`_watch_merges()`, which sets `self.repo`, and then wrote `self.repo: Path | None = None`
below it, so every production hub lost the repository the merged tail reads commits from
(transcript of 2026-12-05, entries 1521 to 1534). A test of that code could never fail,
because every test built the hub by hand - so the guard here is static, and these tests
concentrate on proving it finds the defect rather than only that it stays quiet.

The script is a standalone program, not an installed module, so it is imported by path.
"""

import ast
import importlib.util
import textwrap
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent


def _load():
    """Imports `scripts/check_init_order.py` by path and returns the module."""
    spec = importlib.util.spec_from_file_location(
        "check_init_order", _ROOT / "scripts" / "check_init_order.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


_CHECK = _load()


def findings(source: str) -> list[str]:
    """Returns the check's findings for a source string, labelled `t.py`.

    Args:
        source: A module's text, written here indented for readability and dedented before
            it is parsed.

    Returns:
        One line per attribute an `__init__` resets after a helper set it.
    """
    return _CHECK.find_resets(ast.parse(textwrap.dedent(source)), "t.py")


# ----- The defect, in miniature ---------------------------------------------------------------


def test_a_default_below_the_call_that_set_the_attribute_is_a_finding() -> None:
    """The shape from `Hub.__init__`: helper, then a plain assignment that discards its work."""
    out = findings(
        """
        class Hub:
            def __init__(self, repo):
                self._watch_merges()
                self.repo = None

            def _watch_merges(self):
                self.repo = find_repo()
        """
    )
    assert out == [
        "t.py:5: Hub.__init__ sets self.repo after self._watch_merges() at :4"
    ]


def test_the_annotated_form_is_a_finding_too() -> None:
    """`self.repo: Path | None = None` is the exact line that caused the live defect."""
    out = findings(
        """
        class Hub:
            def __init__(self):
                self._watch_merges()
                self.repo: Path | None = None

            def _watch_merges(self):
                self.repo = find_repo()
        """
    )
    assert len(out) == 1 and "self.repo" in out[0]


def test_every_call_counts_not_only_the_first_one() -> None:
    """A reset below the second helper is found by that helper, which is who it overwrites."""
    out = findings(
        """
        class Hub:
            def __init__(self):
                self._a()
                self._b()
                self.port = 0

            def _a(self):
                self.other = 1

            def _b(self):
                self.port = 1
        """
    )
    assert out == ["t.py:6: Hub.__init__ sets self.port after self._b() at :5"]


# ----- Shapes that are correct, so the check stays usable -------------------------------------


def test_a_default_above_the_call_is_the_correct_order() -> None:
    """Declaring first and letting the helper win is what the fixed `Hub.__init__` does."""
    assert (
        findings(
            """
        class Hub:
            def __init__(self):
                self.repo = None
                self._watch_merges()

            def _watch_merges(self):
                self.repo = find_repo()
        """
        )
        == []
    )


def test_an_annotation_with_no_value_is_only_a_declaration() -> None:
    """`self.repo: Path | None` assigns nothing, so it cannot overwrite anything."""
    assert (
        findings(
            """
        class Hub:
            def __init__(self):
                self._watch_merges()
                self.repo: Path | None

            def _watch_merges(self):
                self.repo = find_repo()
        """
        )
        == []
    )


def test_an_attribute_the_helper_never_touched_is_no_finding() -> None:
    """The check compares against what the helper writes, not against every attribute."""
    assert (
        findings(
            """
        class Hub:
            def __init__(self):
                self._watch_merges()
                self.port = 0

            def _watch_merges(self):
                self.repo = find_repo()
        """
        )
        == []
    )


def test_only_init_is_checked() -> None:
    """Another method may be called twice, so it may re-set what its own helper set."""
    assert (
        findings(
            """
        class Hub:
            def refresh(self):
                self._watch_merges()
                self.repo = None

            def _watch_merges(self):
                self.repo = find_repo()
        """
        )
        == []
    )


def test_a_helper_outside_the_class_is_not_guessed_at() -> None:
    """Without the helper's body there is no way to know what it writes, so nothing is said."""
    assert (
        findings(
            """
        class Hub:
            def __init__(self):
                self.base_setup()
                self.repo = None
        """
        )
        == []
    )


# ----- The repository's own sources -----------------------------------------------------------


def test_the_hub_sources_pass_the_check() -> None:
    """Nothing in `src/` resets what a helper it called had set.

    The live defect was in `src/roundtable/server.py`, so this is the assertion that keeps the
    guard honest in day-to-day runs; the miniature cases above are what prove it can fail.
    """
    found = [_CHECK.check_file(p) for p in sorted((_ROOT / "src").rglob("*.py"))]
    assert [f for file in found for f in file] == []


def test_the_script_exits_one_on_a_file_with_the_defect(tmp_path: Path) -> None:
    """The command line is what a person runs, so its exit codes are part of the contract."""
    bad = tmp_path / "bad.py"
    bad.write_text(
        "class Hub:\n"
        "    def __init__(self):\n"
        "        self._watch_merges()\n"
        "        self.repo = None\n"
        "\n"
        "    def _watch_merges(self):\n"
        "        self.repo = find_repo()\n",
        encoding="utf-8",
    )
    assert _CHECK.main([str(bad)]) == 1
    assert _CHECK.main([str(_ROOT / "src")]) == 0
    assert _CHECK.main([str(tmp_path / "absent.py")]) == 2
