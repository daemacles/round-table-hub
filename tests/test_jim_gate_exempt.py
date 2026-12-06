"""Tests that no whole-tree gate judges `jim/`, Jim's sandbox (transcript #3284).

The exemption is configuration - each checker's own ignore file lists `jim/`.
These tests pin that configuration per checker: the repository's ignore file
must hide a `jim/` probe from the checker's file selector, and removing that
file must let the probe back in, so the exemption - not an accidental
extension or directory skip - is what the test measures.
"""

import importlib.util
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent

_CASES = [
    ("check_markdown_width.py", ".markdown-width-ignore", "files_to_check",
     "jim/story.md", "text\n"),
    ("check_portable_paths.py", ".portable-paths-ignore", "files_to_check",
     "jim/note.md", "text\n"),
    ("check_js_docs.py", ".js-docs-ignore", "js_files",
     "jim/tool.js", "function f(a) { return a; }\n"),
    ("check_bug_patterns.py", ".bug-lint-ignore", "source_files",
     "jim/tool.js", "function f(a) { return a; }\n"),
]


def _load(script: str):
    """Imports one checker script by path and returns the module."""
    spec = importlib.util.spec_from_file_location(
        Path(script).stem, _ROOT / "scripts" / script
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    "script,ignore_file,selector,probe,probe_text", _CASES,
    ids=[case[0] for case in _CASES],
)
def test_repo_ignore_file_hides_jim_from_checker(
    tmp_path: Path, script: str, ignore_file: str, selector: str,
    probe: str, probe_text: str,
) -> None:
    """The repo's own ignore file excludes `jim/`; without it the probe is checked."""
    ignore_text = (_ROOT / ignore_file).read_text(encoding="utf-8")
    assert "jim/" in ignore_text.splitlines(), f"{ignore_file} must list jim/"
    probe_path = tmp_path / probe
    probe_path.parent.mkdir(parents=True)
    probe_path.write_text(probe_text, encoding="utf-8")
    (tmp_path / ignore_file).write_text(ignore_text, encoding="utf-8")
    module = _load(script)
    selected = lambda: {p.as_posix() for p in getattr(module, selector)(tmp_path)}
    assert probe not in selected()
    (tmp_path / ignore_file).unlink()
    assert probe in selected()
