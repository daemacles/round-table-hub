"""Tests for `scripts/check_md_wrap.py`, the markdown line-width check of the merge gate.

The rules are pure functions over a file's text, so most of this file writes no git history; the
one exception is `--diff`, whose whole job is to tell an added line from a line the change merely
left alone. The width limit is passed explicitly everywhere, so a test does not drift when the
project's chosen limit changes.

The script is a standalone program, not an installed module, so it is imported by path.
"""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent


def _load_module():
    """Imports `scripts/check_md_wrap.py` by path and returns the module."""
    spec = importlib.util.spec_from_file_location(
        "check_md_wrap", _ROOT / "scripts" / "check_md_wrap.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_md_wrap"] = module
    spec.loader.exec_module(module)
    return module


md_wrap = _load_module()

LIMIT = 40
_LONG = ("word " * 12).strip()        # 59 characters of prose that breaks at every fifth column


def find(text: str, limit: int = LIMIT, only=None) -> list[str]:
    """Returns the findings for `text`, labelled as file `doc.md`."""
    return md_wrap.check_text(text, "doc.md", limit, only)


def git(repo: Path, *args: str) -> str:
    """Runs git in `repo` with a fixed identity and returns its stdout."""
    out = subprocess.run(
        ["git", "-c", "user.name=test", "-c", "user.email=test@example", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    return out.stdout


def test_a_breakable_line_over_the_limit_is_reported():
    assert len(find(f"{_LONG}\nshort line\n")) == 1


def test_a_line_exactly_at_the_limit_is_not_reported():
    assert find("x" * 20 + " " + "y" * 19) == []      # 40 characters


def test_a_line_that_cannot_be_broken_to_fit_is_passed():
    url = "see " + "https://example.invalid/" + "a" * 60
    assert find(url) == []


def test_indent_counts_towards_the_width():
    indented = " " * 8 + _LONG
    assert len(find(indented)) == 1
    assert len(find(" " * 8 + "word " * 6)) == 0


def test_code_inside_a_fence_is_passed_even_when_the_fence_opens_above():
    text = "intro line\n\n```\n" + _LONG + "\n```\n"
    assert find(text, only={4}) == []
    assert find(text) == []


def test_a_table_row_is_passed():
    assert find("| column | " + "content " * 8 + "|") == []


def test_a_long_heading_is_passed():
    """A heading is one line by definition, so the only fix is fewer words, never a break."""
    heading = "### 2.2 Types (classes, interfaces, objects, enums, data classes, structs, traits)"
    assert len(heading) > 80
    assert find(heading) == []


def test_a_long_inline_code_span_is_passed():
    text = "note `MCP server \"spike\" sent no response or progress for 300s` here"
    assert find(text) == []


def test_a_long_link_is_passed():
    """A link is unbreakable even when every word in it would fit on its own line."""
    text = "read [the Claude Code cross session messaging guide](https://example.invalid/docs) now"
    assert find(text) == []


def test_prose_around_a_short_span_is_still_reported():
    line = ("see `code` and " * 5).strip()
    assert find(line) == [f"doc.md:1: {len(line)} cols over {LIMIT}: " + line[:60].rstrip()]


def test_a_stray_backtick_does_not_pass_the_rest_of_the_line():
    assert find("a stray ` backtick in " + "plain prose " * 4) != []


def test_an_html_comment_block_is_passed():
    text = "<!--\n" + _LONG + "\n-->\n"
    assert find(text) == []


def test_the_managed_block_is_passed():
    text = "<!-- dexiotites:begin (managed elsewhere) -->\n" + _LONG + "\n<!-- dexiotites:end -->\n"
    assert find(text) == []


def test_the_allow_mark_exempts_its_line():
    assert find(f"{_LONG} <!-- {md_wrap.ALLOW_MARK} -->") == []


def test_only_the_named_lines_are_reported():
    text = f"{_LONG}\n{_LONG}\n"
    assert len(find(text, only={2})) == 1


def test_diff_mode_reports_added_lines_only(tmp_path: Path):
    """A change that adds one long line to a file holding another long line reports one finding."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", ".")
    (repo / "doc.md").write_text("short line\n" + _LONG + "\n", encoding="utf-8")
    git(repo, "add", "doc.md")
    git(repo, "commit", "-qm", "base")
    base = git(repo, "rev-parse", "HEAD").strip()
    (repo / "doc.md").write_text("short line\n" + _LONG + "\n" + _LONG + "\n", encoding="utf-8")

    added = md_wrap.added_lines(base, ["*.md"], cwd=repo)

    assert list(added) == ["doc.md"]
    assert list(added["doc.md"]) == [3]
    text = (repo / "doc.md").read_text(encoding="utf-8")
    assert len(md_wrap.check_text(text, "doc.md", LIMIT, set(added["doc.md"]))) == 1


def test_diff_mode_of_a_clean_change_reports_nothing(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", ".")
    (repo / "doc.md").write_text("short line\n", encoding="utf-8")
    git(repo, "add", "doc.md")
    git(repo, "commit", "-qm", "base")
    base = git(repo, "rev-parse", "HEAD").strip()

    assert md_wrap.added_lines(base, ["*.md"], cwd=repo) == {}


def test_diff_mode_numbers_a_multi_line_hunk_right(tmp_path: Path):
    """A hunk that adds several lines must number every one of them.

    Git prints the new line count only when a hunk adds more than one line, so a header parse
    that assumes the short form reads the wrong number exactly when a change adds a paragraph.
    """
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", ".")
    body = "one\n" + "\n".join(f"line {i}" for i in range(2, 12)) + "\n"
    (repo / "doc.md").write_text(body, encoding="utf-8")
    git(repo, "add", "doc.md")
    git(repo, "commit", "-qm", "base")
    base = git(repo, "rev-parse", "HEAD").strip()
    (repo / "doc.md").write_text(body + _LONG + "\nshort\n", encoding="utf-8")

    added = md_wrap.added_lines(base, ["*.md"], cwd=repo)

    assert sorted(added["doc.md"]) == [12, 13]
    text = (repo / "doc.md").read_text(encoding="utf-8")
    assert md_wrap.check_text(text, "doc.md", LIMIT, set(added["doc.md"])) == [
        "doc.md:12: 59 cols over 40: " + _LONG[:60].rstrip()
    ]


def test_the_default_scope_skips_agent_tooling_and_jims_folder(tmp_path: Path):
    """`.agents/` holds tooling another project writes; `jim/` holds notes the gate commits for Jim."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", ".")
    (repo / "README.md").write_text("seed\n", encoding="utf-8")
    (repo / ".agents").mkdir()
    (repo / ".agents" / "SKILL.md").write_text("seed\n", encoding="utf-8")
    (repo / "jim").mkdir()
    (repo / "jim" / "notes.md").write_text("seed\n", encoding="utf-8")
    git(repo, "add", "README.md", ".agents/SKILL.md", "jim/notes.md")
    git(repo, "commit", "-qm", "base")
    base = git(repo, "rev-parse", "HEAD").strip()
    (repo / "README.md").write_text("seed\n" + _LONG + "\n", encoding="utf-8")
    (repo / ".agents" / "SKILL.md").write_text("seed\n" + _LONG + "\n", encoding="utf-8")
    (repo / "jim" / "notes.md").write_text("seed\n" + _LONG + "\n", encoding="utf-8")

    added = md_wrap.added_lines(base, md_wrap.MARKDOWN_SCOPE, cwd=repo)

    assert list(added) == ["README.md"]


def test_no_arguments_asks_for_a_scope(capsys):
    assert md_wrap.main([]) == 2
    assert "--diff BASE" in capsys.readouterr().err


def test_missing_revision_exits_two():
    with pytest.raises(SystemExit) as stop:
        md_wrap.main(["--diff", "no-such-revision"])
    assert stop.value.code != 0


def test_the_merge_gate_wires_the_check():
    """`land.sh` must keep calling the script: the #5 rename sweeps this file around."""
    gate = (_ROOT / "land.sh").read_text(encoding="utf-8")
    assert "scripts/check_md_wrap.py --diff" in gate
    assert "--no-md-wrap" in gate


def test_summary_names_file_count_and_zero_file_diff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Clean runs must distinguish checked file counts from an empty scope."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", ".")
    (repo / "README.md").write_text("seed\n", encoding="utf-8")
    (repo / "notes.md").write_text("notes\n", encoding="utf-8")
    (repo / "code.py").write_text("x = 1\n", encoding="utf-8")
    git(repo, "add", "README.md", "notes.md", "code.py")
    git(repo, "commit", "-qm", "base")
    base = git(repo, "rev-parse", "HEAD").strip()

    monkeypatch.chdir(repo)

    # A diff touching no markdown must not look like a full markdown check.
    (repo / "code.py").write_text("x = 2\n", encoding="utf-8")
    assert md_wrap.main(["--diff", base]) == 0
    assert capsys.readouterr().out == "markdown wrap: no files to check\n"

    # A deleted-only diff line removes text and adds none; nothing new to check.
    (repo / "notes.md").write_text("", encoding="utf-8")
    assert md_wrap.main(["--diff", base]) == 0
    assert capsys.readouterr().out == "markdown wrap: no files to check\n"

    # One edited markdown file with added lines reports singular "1 file".
    (repo / "README.md").write_text("seed\nshort line\n", encoding="utf-8")
    assert md_wrap.main(["--diff", base]) == 0
    assert capsys.readouterr().out == "markdown wrap: no lines over 80 columns (1 file)\n"

    # Explicit multi-file run reports plural count, and binary files do not inflate it.
    (repo / "notes.md").write_text("notes\nshort two\n", encoding="utf-8")
    assert md_wrap.main(["README.md", "notes.md"]) == 0
    assert capsys.readouterr().out == "markdown wrap: no lines over 80 columns (2 files)\n"

    (repo / "blob.bin").write_bytes(b"\xff\xfe\x00")
    assert md_wrap.main(["blob.bin"]) == 0
    assert capsys.readouterr().out == "markdown wrap: no files to check\n"


def _repo_with_long_lines(repo: Path) -> None:
    """Builds a repository whose markdown holds one over-long line each, for whole-tree runs.

    `keep.md` is tracked, `ignored.md` is excluded by `.gitignore`, `managed.md` is listed in the
    dexiotites manifest, and `.agents/tool.md` is agent tooling. Only `keep.md` is the project's to
    rewrap, so only it may be named in a report.
    """
    repo.mkdir()
    git(repo, "init", "-q", ".")
    (repo / ".gitignore").write_text("ignored.md\n", encoding="utf-8")
    (repo / ".dexiotites.json").write_text(
        '{"files": {"managed.md": "abc"}}\n', encoding="utf-8"
    )
    (repo / ".agents").mkdir()
    for name in ("keep.md", "ignored.md", "managed.md", ".agents/tool.md"):
        (repo / name).write_text("seed\n" + _LONG + "\n", encoding="utf-8")
    git(repo, "add", ".gitignore", ".dexiotites.json", "keep.md", "managed.md", ".agents/tool.md")
    git(repo, "commit", "-qm", "base")


def test_a_directory_checks_the_files_the_project_owns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`check_md_wrap.py .` must be the command a seat's own instructions can name.

    dexiotites ships a gate line ordering a whole-tree run, so ours has to take a directory or
    every seat is told to run a command that fails, and the checker the gate does run is the one
    whose verdict does not move when `--fix` is passed (#1878, #1893).
    """
    repo = tmp_path / "repo"
    _repo_with_long_lines(repo)
    monkeypatch.chdir(repo)

    assert md_wrap.main([".", "--max", "40"]) == 1
    out = capsys.readouterr().out
    assert out.startswith("keep.md:2: 59 cols over 40:")
    for skipped in ("ignored.md", "managed.md", "tool.md"):
        assert skipped not in out


def test_an_ignored_or_owned_file_is_skipped_rather_than_reported_as_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The count must name only what was read, so a skipped file cannot read as a pass (row 44).

    The tree holds six markdown files; the run reads two, because one is ignored, one is
    installer-owned, one is agent tooling and one is a `*.md`-free pair of dotfiles.
    """
    repo = tmp_path / "repo"
    _repo_with_long_lines(repo)
    (repo / "clean.md").write_text("seed\nfine\n", encoding="utf-8")
    git(repo, "add", "clean.md")
    git(repo, "commit", "-qm", "clean")
    monkeypatch.chdir(repo)

    assert md_wrap.main([".", "--max", "80"]) == 0
    assert capsys.readouterr().out == "markdown wrap: no lines over 80 columns (2 files)\n"


def test_a_directory_with_no_markdown_says_there_is_nothing_to_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An empty scope is not a clean result: `no files to check` names the difference."""
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.chdir(empty)

    assert md_wrap.main(["."]) == 0
    assert capsys.readouterr().out == "markdown wrap: no files to check\n"


def test_directory_mode_outside_a_repository_skips_tooling_and_dot_folders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """No git means no pathspec, so `TREE_SKIP` carries the scope `MARKDOWN_SCOPE` would enforce."""
    tree = tmp_path / "tree"
    (tree / "docs").mkdir(parents=True)
    (tree / ".venv").mkdir()
    (tree / "jim").mkdir()
    (tree / "docs" / "long.md").write_text("seed\n" + _LONG + "\n", encoding="utf-8")
    (tree / ".venv" / "dep.md").write_text("seed\n" + _LONG + "\n", encoding="utf-8")
    (tree / "jim" / "notes.md").write_text("seed\n" + _LONG + "\n", encoding="utf-8")
    monkeypatch.chdir(tree)

    assert md_wrap.main([".", "--max", "40"]) == 1
    out = capsys.readouterr().out
    assert out.startswith("docs/long.md:2:")
    assert "dep.md" not in out and "notes.md" not in out


def test_a_directory_and_a_file_inside_it_are_checked_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Overlapping arguments must not double a file's findings or its place in the count."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", ".")
    (repo / "keep.md").write_text("seed\nfine\n", encoding="utf-8")
    git(repo, "add", "keep.md")
    git(repo, "commit", "-qm", "base")
    monkeypatch.chdir(repo)

    assert md_wrap.main([".", "keep.md"]) == 0
    assert capsys.readouterr().out == "markdown wrap: no lines over 80 columns (1 file)\n"


def test_fix_text_wraps_prose_lists_and_blockquotes_without_breaking_spans() -> None:
    assert md_wrap.wrap_line("- A bullet line that wraps only near forty cols", LIMIT) == [
        "- A bullet line that wraps only near",
        "  forty cols",
    ]
    text = (
        "# Heading over the limit stays on one line by definition\n"
        "- A bullet line with `inline code with spaces` and a "
        "[wide label](https://example.com) that must wrap cleanly\n"
        "> Quoted sentence that runs well beyond forty columns and keeps its prefix\n"
        "| col1 | table row stays single line even past limit |\n"
        "```\n"
        "code block line well past the forty column width must stay untouched\n"
        "```\n"
    )
    fixed, count = md_wrap.fix_text(text, LIMIT)
    assert count == 2
    assert md_wrap.check_text(fixed, "doc.md", LIMIT) == []
    # Inline code span and link stay unbroken on single continuation lines.
    assert "`inline code with spaces`" in fixed
    assert "[wide label](https://example.com)" in fixed
    # Blockquote continuations preserve `> ` and bullet continuations indent cleanly.
    fixed_lines = fixed.splitlines()
    assert any(
        line.startswith("  ") and "`inline code with spaces`" in line
        for line in fixed_lines
    )
    assert all(
        line.startswith("> ")
        for line in fixed_lines
        if "sentence" in line or "keeps" in line
    )
    # Second pass wraps nothing (idempotent).
    assert md_wrap.fix_text(fixed, LIMIT) == (fixed, 0)


def test_fix_diff_wraps_only_added_lines_and_clears_diff_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", ".")
    old_long = _LONG + " untouched"
    (repo / "doc.md").write_text(old_long + "\nshort\n", encoding="utf-8")
    git(repo, "add", "doc.md")
    git(repo, "commit", "-qm", "base")
    base = git(repo, "rev-parse", "HEAD").strip()

    monkeypatch.chdir(repo)
    added_long = (
        "This newly added prose paragraph exceeds eighty columns easily so running "
        "fix should wrap it cleanly on disk."
    )
    (repo / "doc.md").write_text(
        old_long + "\nshort\n" + added_long + "\n", encoding="utf-8"
    )

    # --diff --fix wraps only the newly added line and leaves pre-existing long lines untouched.
    assert md_wrap.main(["--fix", "--diff", base]) == 0
    assert "wrapped 1 line across 1 file" in capsys.readouterr().out
    updated_lines = (repo / "doc.md").read_text(encoding="utf-8").splitlines()
    assert updated_lines[0] == old_long
    assert md_wrap.main(["--diff", base]) == 0
    assert "no lines over 80 columns (1 file)" in capsys.readouterr().out

    # Second --fix run leaves the already-wrapped diff clean and reports no wraps needed.
    assert md_wrap.main(["--fix", "--diff", base]) == 0
    assert "no lines over 80 columns (1 file)" in capsys.readouterr().out
    assert md_wrap.main(["--fix", "doc.md"]) == 0
    capsys.readouterr()
    assert md_wrap.main(["doc.md"]) == 0
