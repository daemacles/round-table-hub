"""When a mutation run counts as killing its mutant, and when it only broke the test run.

A mutant that breaks collection makes pytest exit 2; `scripts/check.py` once read that as a
kill, so a review could report `mut killed` for a mutant no test ever judged (transcript
entries 1989 and 2072). These tests pin the broken-run exit codes and run a real mutant
that breaks collection.
"""

from pathlib import Path

from test_check import _MOD, _init_sample_repo


def test_the_broken_run_codes_are_exactly_the_ones_that_judge_nothing() -> None:
    # 0 survived, 2 interrupted or collection error, 3 internal, 4 usage, 5 nothing
    # collected, 127 no pytest; 1, tests failed, is the only kill.
    assert frozenset({0, 2, 3, 4, 5, 127}) == _MOD.BROKEN_RUN_CODES
    assert 1 not in _MOD.BROKEN_RUN_CODES


def test_a_mutant_that_breaks_collection_is_not_reported_killed(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_sample_repo(repo)
    before = (repo / "app.py").read_bytes()

    result = _MOD.run_mutation(
        repo, "app.py", "left + right", "left +", tests=["test_app.py"], jobs=1
    )

    assert result.code == 2
    assert not result.killed
    assert result.restored
    assert (repo / "app.py").read_bytes() == before


def test_a_mutant_that_fails_a_test_is_still_reported_killed(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_sample_repo(repo)

    result = _MOD.run_mutation(
        repo, "app.py", "left + right", "left - right", tests=["test_app.py"], jobs=1
    )

    assert result.code == 1
    assert result.killed
