"""Tests for `scripts/check_portable_paths.py`, the home-directory path gate.

Clean runs report how many files they read, or state explicitly that there were no files to
check, so an empty run cannot be quoted as a clean sweep (`docs/notes/meta-log.md`, row 44).
"""

import importlib.util
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent


def _load_module():
    """Imports `scripts/check_portable_paths.py` by path and returns the module."""
    spec = importlib.util.spec_from_file_location(
        "check_portable_paths", _ROOT / "scripts" / "check_portable_paths.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_portable_paths"] = module
    spec.loader.exec_module(module)
    return module


portable_paths = _load_module()


def test_empty_directory_reports_no_files_to_check(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    assert portable_paths.main([str(empty)]) == 0
    assert capsys.readouterr().out == "portable paths: no files to check\n"


def test_clean_files_report_checked_count_and_skip_binary(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "proj"
    folder.mkdir()
    (folder / "a.txt").write_text("relative/path\n", encoding="utf-8")
    (folder / "blob.bin").write_bytes(b"\xff\xfe\x00")
    assert portable_paths.main([str(folder)]) == 0
    assert capsys.readouterr().out == "portable paths: no findings (1 file)\n"

    (folder / "b.txt").write_text("/home/user/placeholder\n", encoding="utf-8")
    assert portable_paths.main([str(folder)]) == 0
    assert capsys.readouterr().out == "portable paths: no findings (2 files)\n"


def test_home_path_reports_finding_and_exits_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "bad"
    folder.mkdir()
    (folder / "leak.txt").write_text("root = /home/" + "alice/work\n", encoding="utf-8")
    assert portable_paths.main([str(folder)]) == 1
    assert "1 finding(s)." in capsys.readouterr().out


def test_missing_directory_exits_two(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # The exit status and the named path on stderr are the contract; the
    # wording belongs to the vendored dexiotites checker and changes with it.
    missing = tmp_path / "missing"
    assert portable_paths.main([str(missing)]) == 2
    assert str(missing) in capsys.readouterr().err
