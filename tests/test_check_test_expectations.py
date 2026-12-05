"""Tests for `scripts/check_test_expectations.py`, the report of checks a change removes.

Two kinds are covered: the expectations a branch takes out of the test files, and the gates it takes
out of `land.sh`. Both are read from a real repository, because both are a claim about a branch's own
diff rather than about the tree it sits in.

Every case is a real repository: the script's job is to tell what a branch took away from the tests
against what the branch point held, and only git history decides that. The base is taken as the
merge base in the one case that tests `--against`, and as a named revision elsewhere, so a test
does not depend on how the repository's default branch happens to be named.

The script is a standalone program, not an installed module, so it is imported by path.
"""

import importlib.util
import sys
from pathlib import Path

import pytest
from test_task_order import git

_ROOT = Path(__file__).resolve().parent.parent


def _load_module():
    """Imports `scripts/check_test_expectations.py` by path and returns the module."""
    spec = importlib.util.spec_from_file_location(
        "check_test_expectations", _ROOT / "scripts" / "check_test_expectations.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_test_expectations"] = module
    spec.loader.exec_module(module)
    return module


checks = _load_module()

SCOPE = ("tests/", "scripts/ui_check.py")

_KEEP = """
def test_stays():
    assert other == 1
"""


def _one(name: str, body: str) -> str:
    """Returns a test module holding one test function called `name` with `body` as its lines."""
    return f"def {name}():\n{body}\n" + _KEEP


def _repo(tmp_path: Path, tests: str) -> Path:
    """Makes a repository whose first commit holds `tests` as `tests/test_a.py`."""
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    (repo / "tests" / "test_a.py").write_text(tests)
    (repo / "src").mkdir()
    (repo / "src" / "code.py").write_text("VALUE = 1\n")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    return repo


def _work(repo: Path, files: dict[str, str], name: str = "work") -> str:
    """Branches `name` from the checked-out commit, writes `files`, commits, and names the branch."""
    git(repo, "checkout", "-q", "-b", name)
    for path, text in files.items():
        (repo / path).write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "work")
    return name


def _findings(repo: Path, head: str) -> list[str]:
    """Returns the findings for `head` against the commit `head` was cut from."""
    base = git(repo, "merge-base", "main", head).strip()
    return checks.report(base, head, SCOPE)


@pytest.fixture
def in_repo(tmp_path, monkeypatch):
    """Chdirs into a repository, because the script's git calls run in the current directory."""

    def build(tests: str) -> Path:
        repo = _repo(tmp_path, tests)
        monkeypatch.chdir(repo)
        return repo

    return build


def test_a_deleted_test_function_is_reported(in_repo) -> None:
    repo = in_repo(_one("test_gone", "    assert value == 1"))
    head = _work(repo, {"tests/test_a.py": _KEEP})
    (finding,) = [f for f in _findings(repo, head) if "test function" in f]
    assert "test_gone" in finding


def test_a_renamed_test_function_says_the_new_name_may_be_its_replacement(in_repo) -> None:
    repo = in_repo(_one("test_before", "    assert value == 1"))
    head = _work(repo, {"tests/test_a.py": _one("test_after", "    assert value == 1")})
    joined = "\n".join(_findings(repo, head))
    assert "test_before" in joined and "test_after" in joined and "rename" in joined


def test_a_changed_assertion_is_reported(in_repo) -> None:
    repo = in_repo(_one("test_gate", '    assert not ok and "held" in refused'))
    head = _work(
        repo, {"tests/test_a.py": _one("test_gate", '    assert ok or "held" in refused')}
    )
    (finding,) = [f for f in _findings(repo, head) if "assertion" in f]
    assert finding.startswith("tests/test_a.py:")
    assert "test_gate" in finding and 'assertokor"held"inrefused' not in finding


def test_an_assertion_that_only_moved_or_rewrapped_is_not_reported(in_repo) -> None:
    repo = in_repo(_one("test_wrap", "    assert value == 1"))
    head = _work(
        repo,
        {
            "tests/test_a.py": _one(
                "test_wrap", "        # a note added beside it\n        assert value==1"
            )
        },
    )
    assert _findings(repo, head) == []


def test_a_branch_that_only_adds_tests_has_no_findings(in_repo) -> None:
    repo = in_repo(_one("test_keeps", "    assert value == 1"))
    kept = _one("test_keeps", "    assert value == 1")
    head = _work(repo, {"tests/test_a.py": kept + _one("test_new", "    assert 2 == 2")})
    assert _findings(repo, head) == []


def test_an_assertion_inside_a_removed_test_is_reported_once(in_repo) -> None:
    repo = in_repo(_one("test_whole", "    assert value == 1\n    assert other == 2"))
    head = _work(repo, {"tests/test_a.py": _KEEP})
    findings = _findings(repo, head)
    assert len([f for f in findings if "test_whole" in f]) == 1


def test_pytest_raises_counts_as_an_expectation(in_repo) -> None:
    repo = in_repo(
        _one("test_raise", "    with pytest.raises(ValueError):\n        run()")
    )
    head = _work(repo, {"tests/test_a.py": _one("test_raise", "    run()")})
    (finding,) = [f for f in _findings(repo, head) if "assertion" in f]
    assert "test_raise" in finding


def test_work_that_landed_on_main_after_the_branch_point_is_not_reported(
    in_repo, capsys
) -> None:
    # The branch is asked about its own diff: a test someone else deleted on main since the branch
    # was cut is not this branch's doing, and naming it would train a reviewer to ignore the report.
    repo = in_repo(_one("test_mine", "    assert value == 1"))
    head = _work(repo, {"src/other.py": "OTHER = 2\n"})
    git(repo, "checkout", "-q", "main")
    (repo / "tests" / "test_a.py").write_text(
        _one("test_mine", "    assert value == 1") + _one("test_theirs", "    assert 2 == 2")
    )
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "main gained a test after the branch was cut")
    assert checks.main(["--against", "main", "--head", head, "--strict"]) == 0
    assert "nothing removed" in capsys.readouterr().out


def test_a_file_outside_the_scope_is_not_read(in_repo) -> None:
    # The report reads the places tests live. An assertion removed from production code is the
    # opposite of a hidden expectation, and reporting it would bury the findings that matter.
    repo = in_repo(_KEEP)
    (repo / "src" / "code.py").write_text("def f():\n    assert VALUE == 1\n    return VALUE\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "an assert in the code itself")
    head = _work(repo, {"src/code.py": "def f():\n    return VALUE\n"})
    assert _findings(repo, head) == []


def test_the_report_exits_zero_and_strict_does_not(in_repo) -> None:
    repo = in_repo(_one("test_gone", "    assert value == 1"))
    head = _work(repo, {"tests/test_a.py": _KEEP})
    assert checks.main(["--diff", "main", "--head", head]) == 0
    assert checks.main(["--diff", "main", "--head", head, "--strict"]) == 1


def test_a_repository_with_no_such_revision_exits_two(in_repo, capsys) -> None:
    in_repo(_one("test_a", "    assert value == 1"))
    assert checks.main(["--diff", "no-such-rev"]) == 2
    assert "check_test_expectations:" in capsys.readouterr().err


def test_the_web_check_is_in_scope(in_repo) -> None:
    # `scripts/ui_check.py` asserts things about the page, so a branch that edits one out is worth
    # the same sight as a branch that edits out a test's assertion.
    repo = in_repo(_KEEP)
    (repo / "scripts").mkdir()
    (repo / "scripts" / "ui_check.py").write_text(
        "def check_page():\n    assert await cdp.evaluate('1') == 1\n"
    )
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "web check")
    head = _work(
        repo, {"scripts/ui_check.py": "def check_page():\n    await cdp.evaluate('1')\n"}
    )
    joined = "\n".join(_findings(repo, head))
    assert "ui_check.py" in joined and "check_page" in joined


def test_against_reports_what_the_branch_itself_removed(in_repo, capsys) -> None:
    # The other half of `--against`: reading only where the branch diverged must still see what the
    # branch did, or a report that stays quiet about everything would look like a clean branch.
    repo = in_repo(_one("test_gate", '    assert not ok and "held" in refused'))
    head = _work(repo, {"tests/test_a.py": _one("test_gate", "    assert ok")})
    assert checks.main(["--against", "main", "--head", head, "--strict"]) == 1
    assert "test_gate" in capsys.readouterr().out


def test_a_quoted_assertion_keeps_the_spaces_a_reviewer_reads_it_by(in_repo, capsys) -> None:
    # The comparison throws spaces away so a re-wrap is not a finding; the quote must not, or the
    # reviewer cannot match the line against the file (entry 1109).
    repo = in_repo(_one("test_line", '    assert "\\n[opens task: fix]" in text'))
    head = _work(repo, {"tests/test_a.py": _one("test_line", "    assert True")})
    assert checks.main(["--diff", "main", "--head", head]) == 0
    assert 'assert "\\n[opens task: fix]" in text' in capsys.readouterr().out


def test_the_report_names_the_branch_it_is_about(in_repo, capsys) -> None:
    # `land.sh` prints this for every outstanding branch in one run, so a finding without a branch
    # name on it cannot be traced back to the work it came from.
    repo = in_repo(_one("test_gone", "    assert value == 1"))
    head = _work(repo, {"tests/test_a.py": _KEEP})
    checks.main(["--diff", "main", "--head", head])
    out = capsys.readouterr().out
    assert head in out and "against" in out


def test_the_default_scope_reaches_the_web_check(in_repo, capsys) -> None:
    # `land.sh` names no paths, so what the report covers is decided here: a run with no PATH
    # argument still reads the web check, without being told to.
    repo = in_repo(_KEEP)
    (repo / "scripts").mkdir()
    (repo / "scripts" / "ui_check.py").write_text(
        "def check_page():\n    assert await read() == 1\n"
    )
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "web check")
    head = _work(
        repo, {"scripts/ui_check.py": "def check_page():\n    await read()\n"}
    )
    assert checks.main(["--diff", "main", "--head", head, "--strict"]) == 1
    assert "check_page" in capsys.readouterr().out


def test_a_new_test_file_is_not_a_removal(in_repo) -> None:
    repo = in_repo(_KEEP)
    head = _work(repo, {"tests/test_b.py": _one("test_fresh", "    assert 1 == 1")})
    assert _findings(repo, head) == []


def test_a_deleted_test_file_is_reported(in_repo) -> None:
    repo = in_repo(_one("test_module", "    assert value == 1"))
    git(repo, "checkout", "-q", "-b", "work")
    (repo / "tests" / "test_a.py").unlink()
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "delete the file")
    joined = "\n".join(_findings(repo, "work"))
    assert "test_module" in joined


def test_a_test_file_that_does_not_parse_yields_nothing(in_repo) -> None:
    repo = in_repo(_one("test_fine", "    assert value == 1"))
    head = _work(repo, {"tests/test_a.py": "def broken(:\n    pass\n"})
    assert _findings(repo, head) == []


_LAND = """#!/usr/bin/env bash
ruff=(uv run python -m ruff check)
test_cmd=("${py[@]}" -m pytest -q -n 12)
if ! "${py[@]}" scripts/check_md_wrap.py --diff "$start"; then
    exit 1
fi
if ! "${ruff[@]}" .; then
    exit 1
fi
if ! "${ruff[@]}" --select D .; then
    exit 1
fi
if ! "${test_cmd[@]}"; then
    exit 1
fi
echo "Done."
"""


# Each block of the fixture gate, named so a test can delete or weaken one the way a branch would.
_MD_WRAP = 'if ! "${py[@]}" scripts/check_md_wrap.py --diff "$start"; then\n    exit 1\nfi\n'
_TEST_RUN = 'if ! "${test_cmd[@]}"; then\n    exit 1\nfi\n'
_LINT = 'if ! "${ruff[@]}" .; then\n    exit 1\nfi\n'
_DOC_LINT = 'if ! "${ruff[@]}" --select D .; then\n    exit 1\nfi\n'
# The weakenings a reviewer would ask about, written as the branch would write them: still valid
# bash, because a fixture that does not parse would pass a test for the wrong reason.
_COMMENTED_LINT = '# if ! "${ruff[@]}" --select D .; then\n#     exit 1\n# fi\n'
_WEAKENED_LINT = 'if ! "${ruff[@]}" . || true; then\n    exit 1\nfi\n'
# A gate shaped like the real one: the suite command is built in an indented branch and run from a
# nested `if`, where a reader that only understood column 0 would lose sight of both lines.
_NESTED_ASSIGN = '    test_cmd=("${py[@]}" -m pytest -q -n 12)\n'
_NESTED_RUN = 'if ((run_tests)); then\n    if ! "${test_cmd[@]}"; then\n        exit 1\n    fi\nfi\n'
_NESTED = _LAND.replace(
    'test_cmd=("${py[@]}" -m pytest -q -n 12)\n', _NESTED_ASSIGN
).replace(_TEST_RUN, _NESTED_RUN)


def _without(land: str, gate: str) -> str:
    """Returns `land` with the whole `gate` block deleted, which is how a branch removes a check."""
    assert gate in land
    return land.replace(gate, "")


def _gate_repo(tmp_path: Path, land: str) -> Path:
    """Makes a repository whose first commit holds `land` as `land.sh` beside one test."""
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    (repo / "tests" / "test_a.py").write_text(_KEEP)
    (repo / "land.sh").write_text(land)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    return repo


@pytest.fixture
def in_gate_repo(tmp_path, monkeypatch):
    """Chdirs into a repository holding a merge gate, because the script's git calls need one."""

    def build(land: str = _LAND) -> Path:
        repo = _gate_repo(tmp_path, land)
        monkeypatch.chdir(repo)
        return repo

    return build


def _gate_findings(repo: Path, head: str) -> list[str]:
    """Returns the merge-gate findings for `head` against the commit it was cut from."""
    base = git(repo, "merge-base", "main", head).strip()
    return checks.gate_report(base, head, checks.DEFAULT_SCOPE)


def test_a_check_deleted_from_the_merge_gate_is_reported(in_gate_repo) -> None:
    # The gate is the file whose weakening disables the checks that would catch it, and `land.sh`
    # runs the copy bash read before the merge, so this print is the only look anyone gets.
    repo = in_gate_repo()
    head = _work(repo, {"land.sh": _without(_LAND, _MD_WRAP)})
    (finding,) = _gate_findings(repo, head)
    assert finding.startswith("land.sh: this check no longer runs:")
    assert "scripts/check_md_wrap.py" in finding


def test_a_gate_commented_out_is_reported(in_gate_repo) -> None:
    repo = in_gate_repo()
    head = _work(repo, {"land.sh": _LAND.replace(_DOC_LINT, _COMMENTED_LINT)})
    (finding,) = _gate_findings(repo, head)
    assert "--select D" in finding


def test_the_test_run_is_found_through_the_array_it_is_built_in(in_gate_repo) -> None:
    # The suite is run as `"${test_cmd[@]}"`, a line with no check word in it, so reading only for
    # `pytest` would let a branch delete the run and say nothing.
    repo = in_gate_repo()
    head = _work(repo, {"land.sh": _without(_LAND, _TEST_RUN)})
    (finding,) = _gate_findings(repo, head)
    assert "test_cmd" in finding


def test_a_gate_told_to_ignore_failure_reads_as_removed_and_replaced(in_gate_repo) -> None:
    repo = in_gate_repo()
    head = _work(repo, {"land.sh": _LAND.replace(_LINT, _WEAKENED_LINT)})
    findings = _gate_findings(repo, head)
    joined = "\n".join(findings)
    assert "this check no longer runs: if ! \"${ruff[@]}\" ." in joined
    assert "may be a rewrite" in joined and "|| true" in joined


def test_a_gate_that_was_only_re_spaced_is_not_reported(in_gate_repo) -> None:
    # A reviewer asks what stopped running, so a gate that merely gained spaces is not an answer.
    repo = in_gate_repo()
    respaced = _LAND.replace(_LINT, _LINT.replace('"${ruff[@]}" .', '"${ruff[@]}"    .'))
    head = _work(repo, {"land.sh": respaced})
    assert _gate_findings(repo, head) == []


def test_a_gate_that_only_moved_or_was_reindented_is_not_reported(in_gate_repo) -> None:
    repo = in_gate_repo()
    moved = _LAND.replace(_LINT, _LINT.replace("\n", "\n    ").rstrip() + "\n")
    head = _work(repo, {"land.sh": moved})
    assert _gate_findings(repo, head) == []


def test_a_gate_nested_in_an_if_is_still_counted(in_gate_repo) -> None:
    # `land.sh` builds the suite command inside an indented branch and runs it from a nested `if`, so
    # a reader that only recognised column 0 would let a branch delete the run without a word.
    repo = in_gate_repo(_NESTED)
    head = _work(repo, {"land.sh": _without(_NESTED, _NESTED_RUN)})
    (finding,) = _gate_findings(repo, head)
    assert "test_cmd" in finding


def test_re_tuning_a_command_is_not_a_finding(in_gate_repo) -> None:
    # The arrays that hold a command are read to learn which lines run a check, not counted as
    # checks: a branch that retunes `-n 12` changes how the suite runs, not whether it runs.
    repo = in_gate_repo()
    head = _work(repo, {"land.sh": _LAND.replace("-m pytest -q -n 12", "-m pytest -q -n 4")})
    assert _gate_findings(repo, head) == []


def test_a_change_to_the_gate_that_touches_no_check_is_quiet(in_gate_repo) -> None:
    repo = in_gate_repo()
    head = _work(repo, {"land.sh": _LAND.replace('echo "Done."', 'echo "Merged."')})
    assert _gate_findings(repo, head) == []


def test_the_default_scope_reaches_the_merge_gate(in_gate_repo, capsys) -> None:
    # `land.sh` names no paths when it calls this script, so what the report covers is decided here.
    repo = in_gate_repo()
    head = _work(repo, {"land.sh": _without(_LAND, _MD_WRAP)})
    assert checks.main(["--diff", "main", "--head", head, "--strict"]) == 1
    out = capsys.readouterr().out
    assert "merge gates: 1 finding" in out and "Merge gates" in out


def test_both_kinds_of_removal_print_their_own_report(in_repo, capsys) -> None:
    # A reviewer reads one run's output for a whole branch, so the two kinds have to be told apart
    # there rather than guessed from the order of the lines.
    repo = in_repo(_one("test_gone", "    assert value == 1"))
    (repo / "land.sh").write_text(_LAND)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "a merge gate")
    head = _work(
        repo,
        {"tests/test_a.py": _KEEP, "land.sh": _without(_LAND, _TEST_RUN)},
    )
    assert checks.main(["--against", "main", "--head", head, "--strict"]) == 1
    out = capsys.readouterr().out
    assert "test expectations: 1 finding" in out and "merge gates: 1 finding" in out


def test_a_gate_removed_on_main_is_not_blamed_on_the_branch(in_gate_repo, capsys) -> None:
    repo = in_gate_repo()
    head = _work(repo, {"tests/test_a.py": _KEEP + "\n# a note\n"})
    git(repo, "checkout", "-q", "main")
    (repo / "land.sh").write_text(_without(_LAND, _MD_WRAP))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "main dropped a gate")
    assert checks.main(["--against", "main", "--head", head, "--strict"]) == 0
    assert "checks: nothing removed" in capsys.readouterr().out
