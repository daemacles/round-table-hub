"""A branch's markdown cites only commits and transcript entries that exist.

Gold-list task F3 (transcript entries 3927 and 3941), from the independent review's
proposal 2: citations were the error reviewers caught most, and the hub's hash warning
(`src/roundtable/hash_check.py`) reads posts, not files. `scripts/check_citations.py` reads
the markdown lines a branch adds: a quoted hash must name a commit, and when a transcript
is given or discovered, a cited entry must lie within 1..last_entry. Examples inside fences,
comments, managed blocks, repo-qualified hashes, and lines marked allowed are not claims.
"""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "check_citations.py"

_spec = importlib.util.spec_from_file_location("check_citations", SCRIPT)
assert _spec is not None and _spec.loader is not None
cite = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cite)


def known(*tokens: str):
    """Returns a commit lookup predicate matching only the given tokens."""
    return lambda token: token in tokens


def findings(
    lines: dict[int, str],
    skip: set[int] = frozenset(),
    commits: tuple[str, ...] = (),
    last_entry: int | None = 100,
) -> list[str]:
    """Runs the line check on `doc.md` and returns its findings."""
    return cite.check_lines("doc.md", lines, set(skip), known(*commits), last_entry)


def test_a_hash_that_names_a_commit_passes_and_one_that_does_not_is_reported() -> None:
    got = findings({3: "landed at `abc1234`, then `def5678`"}, commits=("abc1234",))
    assert len(got) == 1
    assert got[0].startswith("doc.md:3: `def5678` names no commit")


def test_a_hash_qualified_by_repository_or_inside_a_fence_is_not_a_claim() -> None:
    assert findings({1: "see `dexiotites@75fa8a8`"}) == []
    assert findings({4: "`deadbee` in an example"}, skip={4}) == []


def test_a_quoted_number_with_no_letter_is_not_a_hash() -> None:
    assert findings({1: "it took `1234567` ms"}) == []


def test_entries_past_the_transcript_are_reported_in_every_spelling() -> None:
    got = findings(
        {
            1: "as #99 said",
            2: "as #101 said",
            3: "transcript entry 150",
            4: "entries 90 and 120",
            5: "entries 95 to 99",
            6: "entries 517 to 521",
        },
        last_entry=100,
    )
    assert [g.split(":")[1] for g in got] == ["2", "3", "4", "6", "6"]
    assert "entry 120 is past the transcript's last entry 100" in got[2]
    assert "entry 517 is past the transcript's last entry 100" in got[3]


def test_entry_zero_is_refused_even_without_transcript() -> None:
    got = findings({1: "see entry 0"}, last_entry=None)
    assert len(got) == 1 and "at least 1" in got[0]


def test_entries_past_ceiling_are_not_judged_without_a_transcript() -> None:
    assert findings({1: "entry 99999"}, last_entry=None) == []


def test_a_line_marked_allowed_is_not_reported() -> None:
    line = "a future entry 500 and `cafe123` <!-- citations: allow -->"
    assert findings({1: line}) == []


def test_skipped_lines_cover_fences_comments_and_managed_blocks() -> None:
    text = (
        "prose\n"
        "```\ncode `abc1234`\n```\n"
        "<!-- comment `badbeef`\nend -->\n"
        "<!-- dexiotites:begin\n`badcafe`\n<!-- dexiotites:end\n"
        "after\n"
    )
    assert cite.skipped_lines(text) == {2, 3, 4, 5, 6, 7, 8, 9}


def git(repo: Path, *args: str) -> str:
    """Runs git in `repo` and returns its output."""
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()


def _init_repo(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.invalid")
    git(repo, "config", "user.name", "t")
    scripts = repo / "scripts"
    scripts.mkdir()
    for name in ("check_citations.py", "check_md_wrap.py"):
        (scripts / name).write_text((ROOT / "scripts" / name).read_text())
    (repo / "notes.md").write_text("old `0badf00` and entry 9000\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")
    real = git(repo, "rev-parse", "--short", "HEAD")
    return repo, real


def test_the_script_reports_only_what_the_branch_adds(tmp_path: Path) -> None:
    repo, real = _init_repo(tmp_path)
    (repo / "notes.md").write_text(
        "old `0badf00` and entry 9000\n"
        f"new `{real}` and `feedfac` and #7 and entry 12 and entries 9 to 15\n"
    )
    transcript = tmp_path / "t.jsonl"
    transcript.write_text(
        "\n".join(json.dumps({"seq": n}) for n in range(1, 11)) + "\n"
    )

    done = subprocess.run(
        [
            sys.executable,
            str(repo / "scripts" / "check_citations.py"),
            "--diff",
            "main",
            "--transcript",
            str(transcript),
        ],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 1
    reported = [
        line for line in done.stdout.splitlines() if line.startswith("notes.md")
    ]
    assert len(reported) == 3
    assert "`feedfac` names no commit" in reported[0]
    assert "entry 12 is past the transcript's last entry 10" in reported[1]
    assert "entry 15 is past the transcript's last entry 10" in reported[2]


def test_missing_transcript_explicitly_reports_entry_checks_skipped(tmp_path: Path) -> None:
    repo, real = _init_repo(tmp_path)
    (repo / "notes.md").write_text(f"ok `{real}` and future entry 9999\n")

    done = subprocess.run(
        [sys.executable, str(repo / "scripts" / "check_citations.py"), "--diff", "main"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0
    assert "no transcript found (entry checks skipped)" in done.stdout


def test_discovers_newest_transcript_in_repository(tmp_path: Path) -> None:
    repo, real = _init_repo(tmp_path)
    tdir = repo / "transcripts"
    tdir.mkdir()
    (tdir / "2026-12-07.jsonl").write_text('{"seq": 5}\n')
    (repo / "notes.md").write_text(f"ok `{real}` and bad entry 99\n")

    done = subprocess.run(
        [sys.executable, str(repo / "scripts" / "check_citations.py"), "--diff", "main"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 1
    assert "entry 99 is past the transcript's last entry 5" in done.stdout
