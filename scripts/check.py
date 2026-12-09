"""Runs the repository's finish gates, git scope checks, and optional mutations through one facade.

Each raw tool emits verbose progress, warnings, or multi-line chatter. This module wraps those
commands behind deterministic pipes and filters that emit compact Data Transfer Objects (`CheckReport`,
`GateResult`, `GitSummary`, `MutationResult`) as a one-line post summary or structured JSON.

Usage:
    uv run python scripts/check.py [BRANCH] [OPTIONS]
    uv run python scripts/check.py --receipt        # submitter: record a receipt on a pass
    uv run python scripts/check.py BRANCH           # reviewer: reuse the tip's receipt
    uv run python scripts/check.py BRANCH --no-receipt

Run inside an author's worktree without `BRANCH` to check local work against `--base`, or pass
`BRANCH` to detach its tip into a temporary worktree, check it, and clean up the worktree before
returning. Exit codes: 0 all checks passed and any mutation was killed; 1 a gate, scope check, or
mutation check failed; 2 invalid arguments, missing repository target, or unmatched mutation pattern.

Test receipts (`scripts/receipts.py`) spare reviewers and `land.sh` a repeat of a run the
submitter already made (transcript entries 6759, 6774 and 6780). The submitter runs
`check.py --receipt`; when every gate passed, that records each gate's result under
`refs/receipts/<tree>` and prints the `git push` that shares it. A reviewer's `check.py BRANCH`
then finds the receipt for the tip's exact tree, `jim/` left out, reports
`receipt: <summary> at <time>`, and runs only the gates it does not record as passing; gates
that compare against `--base` are reused only when the base is still the commit the receipt
was taken against. `--no-receipt` forces every gate to run.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import importlib.util
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

# Matches xdist node startup banners and pytest percentage progress bars.
_PYTEST_PROGRESS_RE = re.compile(r"^(?:bringing up nodes\.\.\.|[.\s]*\[\s*\d+%\])\s*$")
# Matches pytest's final tally line, with optional framing equals signs.
_PYTEST_SUMMARY_RE = re.compile(
    r"^(?:=+\s*)?\d+\s+(?:passed|failed|error|errors|skipped|xfailed|xpassed)\b"
)
# Matches uv environment setup and hardlink warning chatter.
_ENV_NOISE_RE = re.compile(
    r"^(?:"
    r"Using CPython\b|"
    r"Creating virtual environment\b|"
    r"Building\b|"
    r"Built\b|"
    r"Installed\s+\d+\s+packages\b|"
    r"warning:\s+Failed to hardlink\b|"
    r"If the cache and target directories\b|"
    r"If this is intentional,\s+set\b|"
    r"\s+\*\s+Building\b"
    r")"
)
_SCRIPTS_DIR = Path(__file__).resolve().parent


@dataclass(frozen=True)
class GateResult:
    """Filtered outcome of one finish gate or linter run.

    Attributes:
        name: Short gate identifier such as `pytest` or `ruff`.
        ok: Whether the command exited with zero status.
        code: Process exit status returned by the underlying tool.
        summary: Single-line filtered verdict suitable for compact reporting.
        details: Offending output lines, or removed expectations reported at exit zero.
        from_receipt: Whether the result was taken from a test receipt instead of run.
    """

    name: str
    ok: bool
    code: int
    summary: str
    details: tuple[str, ...] = ()
    from_receipt: bool = False


@dataclass(frozen=True)
class GitSummary:
    """Filtered repository scope, tip, and worktree state against a base revision.

    Attributes:
        target: Ref or worktree checked, either `HEAD` or a branch name.
        base: Comparison base revision, typically `main` or `origin/main`.
        tip: Short commit hash of the checked commit, or `unknown` when unavailable.
        clean: Whether the checked tree has no uncommitted changes.
        changed: Sorted repository-relative paths changed relative to `base`.
        owns: Declared scope entries passed by the caller; empty disables scope checking.
        unexpected: Changed paths outside `owns`.
        worktree_leaked: Whether a named branch is still checked out in another worktree.
        ok: Whether scope has no unexpected paths and no worktree holds the branch.
        dirty: Paths with uncommitted or untracked changes in the checked tree, in
            `git status` order; empty exactly when `clean` is true.
    """

    target: str
    base: str
    tip: str
    clean: bool
    changed: tuple[str, ...]
    owns: tuple[str, ...]
    unexpected: tuple[str, ...]
    worktree_leaked: bool
    ok: bool
    dirty: tuple[str, ...] = ()


# Pytest exit codes that mean a mutation run never judged the mutant, so it is not killed:
# 0 tests passed (the mutant survived), 2 interrupted, which is what a collection error
# returns, 3 internal error, 4 usage error, 5 no tests collected, and 127 no pytest. A
# mutant that breaks collection used to count as killed under exit 2, a false proof a
# reviewer read as a verdict (transcript entries 1989 and 2072; LESSONS.md, report 2).
BROKEN_RUN_CODES = frozenset({0, 2, 3, 4, 5, 127})


@dataclass(frozen=True)
class MutationResult:
    """Filtered outcome of a copy-aside mutation run against tests.

    Attributes:
        path: Repository-relative path of the mutated file.
        killed: Whether tests ran and failed under the mutation; a run that never judged
            it, with an exit code in `BROKEN_RUN_CODES`, is not a kill.
        code: Pytest exit code produced while the mutation was active.
        failed: Filtered test failure lines identifying which tests caught the change.
        summary: Single-line pytest verdict for the mutation run.
        restored: Whether post-run SHA-256 bytes matched the original file bytes.
    """

    path: str
    killed: bool
    code: int
    failed: tuple[str, ...]
    summary: str
    restored: bool


@dataclass(frozen=True)
class CheckReport:
    """Top-level Data Transfer Object combining git state, gates, and optional mutation.

    Attributes:
        tip: Short commit hash of the checked revision.
        base: Comparison base revision used for diff checks.
        ok: True only when all gates pass, git scope holds, and any mutation was killed and restored.
        gates: Ordered outcomes of every executed gate.
        git: Filtered git diff, ownership, and worktree summary.
        mutation: Copy-aside mutation outcome when requested; `None` otherwise.
        receipt: `<summary> at <time>` of the receipt whose gates were reused, or `None`
            when no receipt applied.
        receipt_ref: The receipt ref this run wrote, or `None` when it wrote none.
        receipt_error: Why a requested receipt was not written, or `None`.
    """

    tip: str
    base: str
    ok: bool
    gates: tuple[GateResult, ...]
    git: GitSummary
    mutation: MutationResult | None = None
    receipt: str | None = None
    receipt_ref: str | None = None
    receipt_error: str | None = None


def _clean_lines(text: str) -> list[str]:
    """Splits output lines while dropping terminal progress updates and uv setup chatter."""
    lines: list[str] = []
    for raw_line in text.replace("\r", "\n").splitlines():
        line = raw_line.rstrip()
        if not line or _ENV_NOISE_RE.match(line):
            continue
        lines.append(line)
    return lines


def filter_pytest_output(text: str, code: int) -> tuple[str, tuple[str, ...]]:
    """Distills pytest stdout and stderr into a one-line tally and failure lines.

    Args:
        text: Combined pytest stdout and stderr output.
        code: Pytest exit status code.

    Returns:
        Summary verdict string and a tuple of failure/error lines, empty when passing.
    """
    summary = ""
    failures: list[str] = []
    non_progress: list[str] = []
    for line in _clean_lines(text):
        if _PYTEST_PROGRESS_RE.match(line):
            continue
        non_progress.append(line)
        stripped = line.lstrip("= ").rstrip("= ")
        if _PYTEST_SUMMARY_RE.match(line):
            summary = stripped
        if line.startswith(("FAILED ", "ERROR ", "E       ")):
            failures.append(line)
    if code != 0 and not failures:
        failures = non_progress
    if not summary:
        summary = "passed" if code == 0 else f"failed (exit {code})"
    return summary, tuple(failures)


# Matches ruff source-context gutter frames such as ` 4 | code` and `   | ^^^^`.
_RUFF_FRAME_RE = re.compile(r"^\s*(?:\d+\s*)?\|")


def filter_ruff_output(text: str, code: int) -> tuple[str, tuple[str, ...]]:
    """Distills ruff linter output into a concise status and diagnostic lines.

    Args:
        text: Combined ruff stdout and stderr output.
        code: Ruff exit status code.

    Returns:
        Summary verdict string and offending diagnostic lines, empty on exit zero.
    """
    if code == 0:
        return "clean", ()
    lines = _clean_lines(text)
    findings: list[str] = []
    summary = ""
    for line in lines:
        if line.startswith("Found ") and "error" in line:
            summary = line
        elif _RUFF_FRAME_RE.match(line) or line.startswith(
            ("   =", "help:", "[*]", "warning: `")
        ):
            continue
        else:
            findings.append(line)
    if not summary:
        summary = findings[-1] if findings else f"failed (exit {code})"
    return summary, tuple(findings)


def filter_script_output(
    name: str, text: str, code: int
) -> tuple[str, tuple[str, ...]]:
    """Distills repository helper script output into a summary and any finding lines.

    Args:
        name: Gate identifier; `test-expectations` keeps removed assertions at exit zero.
        text: Combined script stdout and stderr output.
        code: Script exit status code.

    Returns:
        Summary string and relevant finding lines.
    """
    lines = _clean_lines(text)
    if name == "test-expectations":
        if len(lines) == 1 and lines[0] == "checks: nothing removed":
            return lines[0], ()
        if lines:
            return "expectations changed", tuple(lines)
        return "checks: nothing removed", ()
    if code == 0:
        summary = lines[-1] if lines else "clean"
        return summary, ()
    summary = f"failed ({len(lines)} lines)" if lines else f"failed (exit {code})"
    return summary, tuple(lines)


def path_in_owns(changed: str, owns: Sequence[str]) -> bool:
    """Checks whether a changed path falls inside declared task ownership entries.

    Matches `scripts/task_order.py`: exact path match or directory prefix ending with `/`.

    Args:
        changed: Repository-relative changed file path.
        owns: Declared file and folder paths.

    Returns:
        True when at least one ownership entry covers the changed path.
    """
    norm_target = changed.removeprefix("./")
    for raw_entry in owns:
        entry = raw_entry.removeprefix("./")
        if norm_target == entry or (
            entry.endswith("/") and norm_target.startswith(entry)
        ):
            return True
    return False


def filter_git_state(
    target: str,
    base: str,
    tip: str,
    committed_diff_out: str,
    working_diff_out: str,
    untracked_out: str,
    status_out: str,
    owns: Sequence[str],
    worktree_leaked: bool,
) -> GitSummary:
    """Builds a structured git summary from raw diff, untracked, and status output.

    Args:
        target: Ref or worktree checked.
        base: Base revision used for the three-dot diff.
        tip: Short commit hash of the target revision.
        committed_diff_out: Output of `git diff --name-only <base>...HEAD`.
        working_diff_out: Output of `git diff --name-only HEAD` for local tracked edits.
        untracked_out: Output of `git ls-files --others --exclude-standard`.
        status_out: Output of `git status --short`.
        owns: Declared file and directory scope entries; empty skips ownership enforcement.
        worktree_leaked: True when a named branch remains checked out in another worktree.

    Returns:
        Filtered `GitSummary` capturing changed paths, unexpected files, and overall validity.
    """
    paths = sorted(
        {
            line.strip()
            for line in [
                *committed_diff_out.splitlines(),
                *working_diff_out.splitlines(),
                *untracked_out.splitlines(),
            ]
            if line.strip()
        }
    )
    owns_tuple = tuple(owns)
    unexpected = (
        tuple(path for path in paths if not path_in_owns(path, owns_tuple))
        if owns_tuple
        else ()
    )
    # `git status --short` lines are a two-letter code, a space, then the path;
    # a rename shows `old -> new`, and the new path is the one in the tree.
    dirty = tuple(
        line[3:].split(" -> ")[-1].strip()
        for line in status_out.splitlines()
        if line.strip()
    )
    clean = not dirty
    ok = not unexpected and not worktree_leaked
    return GitSummary(
        target=target,
        base=base,
        tip=tip,
        clean=clean,
        changed=tuple(paths),
        owns=owns_tuple,
        unexpected=unexpected,
        worktree_leaked=worktree_leaked,
        ok=ok,
        dirty=dirty,
    )


# How many uncommitted paths the text report names before it summarises the rest.
_DIRTY_SHOWN = 5


def format_report_text(report: CheckReport) -> str:
    """Formats a check report as a one-line headline plus exception-only details.

    Args:
        report: Completed check report DTO.

    Returns:
        Compact text suitable for terminal scanning or direct quoting in a post.
    """
    passed = sum(1 for g in report.gates if g.ok)
    total = len(report.gates)
    pytest_gate = next((g for g in report.gates if g.name == "pytest"), None)
    gate_note = pytest_gate.summary if pytest_gate else f"{passed}/{total} ok"
    scope_note = (
        f"scope=ok ({len(report.git.owns)} owns)"
        if report.git.owns and not report.git.unexpected
        else ("scope=FAIL" if report.git.unexpected else "unscoped")
    )
    verdict = "PASS" if report.ok else "FAIL"
    parts = [
        f"checks {report.tip} ({report.git.target} vs {report.base}): {verdict}",
        f"{passed}/{total} gates ({gate_note})",
        f"git {len(report.git.changed)} files ({scope_note})",
    ]
    if report.git.worktree_leaked:
        parts.append("worktree=LEAKED")
    if report.receipt is not None:
        parts.append(f"receipt: {report.receipt}")
    # A dirty tree goes on the headline, the line seats quote, so a count taken
    # with uncommitted work in place never reads as a count of the commit.
    if not report.git.clean:
        parts.append(f"tree=DIRTY ({len(report.git.dirty)} paths)")
    if report.mutation is not None:
        mut = report.mutation
        mut_verdict = "killed" if mut.killed else "SURVIVED"
        restore_tag = "cmp=ok" if mut.restored else "cmp=MISMATCH"
        parts.append(f"mut {mut_verdict} ({mut.summary}, {restore_tag})")

    lines = [" | ".join(parts)]
    reused = [g.name for g in report.gates if g.from_receipt]
    if reused:
        lines.append(f"- taken from the receipt, not run: {', '.join(reused)}")
    for gate in report.gates:
        if not gate.ok or gate.details:
            header = f"- {gate.name} (exit {gate.code}): {gate.summary}"
            lines.append(header)
            lines.extend(f"  {detail}" for detail in gate.details)
    if report.git.unexpected:
        lines.append(
            f"- unexpected files outside owns: {', '.join(report.git.unexpected)}"
        )
    if report.git.worktree_leaked:
        lines.append(f"- worktree still holds branch {report.git.target}")
    if not report.git.clean:
        shown = ", ".join(report.git.dirty[:_DIRTY_SHOWN])
        rest = len(report.git.dirty) - _DIRTY_SHOWN
        more = f" (+{rest} more)" if rest > 0 else ""
        lines.append(
            "- uncommitted or untracked, so the results above include work no "
            f"commit holds: {shown}{more}"
        )
    if report.mutation is not None:
        mut = report.mutation
        if not mut.killed or not mut.restored or mut.failed:
            lines.append(
                f"- mutation {mut.path}: killed={mut.killed} restored={mut.restored} "
                f"({mut.summary})"
            )
            lines.extend(f"  {line}" for line in mut.failed)
    if report.receipt_ref is not None:
        lines.append(
            f"- receipt written: {report.receipt_ref}; share it with: "
            f"git push origin {report.receipt_ref}"
        )
    if report.receipt_error is not None:
        lines.append(f"- receipt not written: {report.receipt_error}")
    return "\n".join(lines)


def format_report_json(report: CheckReport) -> str:
    """Serializes a check report DTO as formatted JSON."""
    return json.dumps(dataclasses.asdict(report), indent=2)


def _run_cmd(
    cmd: Sequence[str], cwd: Path, env: dict[str, str] | None = None
) -> tuple[int, str]:
    """Runs a command in a working directory and returns exit status and combined output."""
    try:
        done = subprocess.run(
            list(cmd),
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        return 127, f"{cmd[0]}: not found"
    except OSError as exc:
        return 127, f"{cmd[0]}: {exc}"
    combined = "\n".join(part for part in (done.stdout, done.stderr) if part)
    return done.returncode, combined


def _child_env(repo: Path) -> dict[str, str]:
    """Builds a subprocess environment that prefers the checked repository's `src/` package."""
    env = os.environ.copy()
    src = str(repo / "src")
    prior = env.get("PYTHONPATH")
    env["PYTHONPATH"] = f"{src}{os.pathsep}{prior}" if prior else src
    return env


def _tool_script(repo: Path, name: str) -> Path:
    """Resolves a check script inside `repo/scripts/`, falling back to this package's copy."""
    candidate = repo / "scripts" / name
    return candidate if candidate.is_file() else _SCRIPTS_DIR / name


def _ruff_cmd(repo: Path) -> list[str]:
    """Finds the `ruff` executable beside Python, inside `repo/.venv`, or on PATH."""
    candidates = (
        Path(sys.executable).with_name("ruff"),
        repo / ".venv" / "bin" / "ruff",
    )
    for candidate in candidates:
        if candidate.is_file():
            return [str(candidate)]
    found = shutil.which("ruff")
    return [found] if found else ["ruff"]


def _pytest_cmd(jobs: int) -> list[str]:
    """Builds the pytest command, adding xdist flags when `jobs > 1` and xdist is available."""
    cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    if jobs > 1 and importlib.util.find_spec("xdist") is not None:
        cmd.extend(["-n", str(jobs), "--dist", "worksteal"])
    return cmd


def _branch_checked_out(repo: Path, branch: str) -> bool:
    """Returns True when any active git worktree checks out `branch`."""
    code, out = _run_cmd(["git", "worktree", "list", "--porcelain"], cwd=repo)
    if code != 0:
        return False
    want = f"refs/heads/{branch}"
    return any(line == f"branch {want}" for line in out.splitlines())


def _git_summary(
    repo: Path, target: str, base: str, owns: Sequence[str], worktree_leaked: bool
) -> GitSummary:
    """Queries git for tip, changed paths against `base`, untracked files, and working tree status."""
    tip_code, tip_out = _run_cmd(["git", "rev-parse", "--short", "HEAD"], cwd=repo)
    tip = tip_out.strip() if tip_code == 0 and tip_out.strip() else "unknown"
    diff_code, committed_diff_out = _run_cmd(
        ["git", "diff", "--name-only", f"{base}...HEAD"], cwd=repo
    )
    if diff_code != 0:
        raise ValueError(
            f"git diff against base '{base}' failed: {committed_diff_out.strip()}"
        )
    _, working_diff_out = _run_cmd(["git", "diff", "--name-only", "HEAD"], cwd=repo)
    _, untracked_out = _run_cmd(
        ["git", "ls-files", "--others", "--exclude-standard"], cwd=repo
    )
    _, status_out = _run_cmd(["git", "status", "--short"], cwd=repo)
    return filter_git_state(
        target=target,
        base=base,
        tip=tip,
        committed_diff_out=committed_diff_out,
        working_diff_out=working_diff_out,
        untracked_out=untracked_out,
        status_out=status_out,
        owns=owns,
        worktree_leaked=worktree_leaked,
    )


def run_mutation(
    repo: Path,
    rel_path: str,
    find: str,
    replace: str,
    tests: Sequence[str] = (),
    jobs: int = 12,
) -> MutationResult:
    """Applies one text mutation, runs pytest, restores the original bytes, and verifies restoration.

    Uses byte-exact backup in memory with `finally` restoration and SHA-256 comparison rather than
    `git checkout --`, so uncommitted work under review is never discarded.

    Args:
        repo: Root directory containing the target file and tests.
        rel_path: Repository-relative path of the file to mutate.
        find: Exact substring to replace once inside the target file.
        replace: Replacement text forming the mutant.
        tests: Specific test files or node IDs to execute; empty runs the full suite.
        jobs: Maximum xdist worker count passed to pytest.

    Returns:
        Filtered `MutationResult` recording kill status, failing tests, and byte-exact restoration.

    Raises:
        ValueError: Target file does not exist or `find` does not match inside it.
    """
    target = repo / rel_path
    if not target.is_file():
        raise ValueError(f"mutation target does not exist: {rel_path}")
    original_bytes = target.read_bytes()
    original_sha = hashlib.sha256(original_bytes).hexdigest()
    original_text = original_bytes.decode("utf-8")
    if find not in original_text:
        raise ValueError(f"mutation pattern not found in {rel_path}")
    mutated_text = original_text.replace(find, replace, 1)

    cmd = [*_pytest_cmd(jobs), *tests]
    env = _child_env(repo)
    code = 0
    out = ""
    try:
        target.write_bytes(mutated_text.encode("utf-8"))
        code, out = _run_cmd(cmd, cwd=repo, env=env)
    finally:
        target.write_bytes(original_bytes)

    after_sha = hashlib.sha256(target.read_bytes()).hexdigest()
    restored = after_sha == original_sha
    summary, failed = filter_pytest_output(out, code)
    killed = code not in BROKEN_RUN_CODES and "No module named pytest" not in out
    return MutationResult(
        path=rel_path,
        killed=killed,
        code=code,
        failed=failed,
        summary=summary,
        restored=restored,
    )


def _run_gates(
    repo: Path,
    base: str,
    skip_pytest: bool,
    jobs: int,
    transcript: Path | None = None,
    reuse: Mapping[str, GateResult] | None = None,
) -> tuple[GateResult, ...]:
    """Executes the ten project finish gates in a target repository directory.

    Args:
        repo: Git repository root directory.
        base: Comparison base revision for diff gates.
        skip_pytest: Whether to omit the pytest gate.
        jobs: Maximum pytest xdist workers.
        transcript: Optional hub transcript path passed to `check_citations.py`.
        reuse: Results taken from a test receipt, by gate name; a gate named here is
            reported from it in its usual place and not run. `None` runs every gate.

    Returns:
        One result per gate, in the fixed gate order.
    """
    env = _child_env(repo)
    ruff = _ruff_cmd(repo)
    # `check_bug_patterns.py` resolves ruff from PATH, so give it the same ruff the
    # ruff gates use; a bare launcher otherwise finds a shim that cannot run (row 62).
    lint_env = dict(env)
    extra_bins = [Path(ruff[0]).parent] if "/" in ruff[0] else []
    user_bin = Path.home() / ".local" / "bin"  # where a standalone biome release binary lands
    if user_bin.is_dir():
        extra_bins.append(user_bin)
    if extra_bins:
        lint_env["PATH"] = os.pathsep.join(str(p) for p in extra_bins) + os.pathsep + env.get("PATH", "")
    specs: list[tuple[str, list[str]]] = [
        (
            "portable-paths",
            [sys.executable, str(_tool_script(repo, "check_portable_paths.py")), "."],
        ),
        (
            "md-wrap",
            [
                sys.executable,
                str(_tool_script(repo, "check_md_wrap.py")),
                "--diff",
                base,
            ],
        ),
        (
            "md-tables",
            [
                sys.executable,
                str(_tool_script(repo, "check_md_tables.py")),
                "--diff",
                base,
            ],
        ),
        (
            "citations",
            [
                sys.executable,
                str(_tool_script(repo, "check_citations.py")),
                "--diff",
                base,
                *(["--transcript", str(transcript)] if transcript is not None else []),
            ],
        ),
        (
            "test-expectations",
            [
                sys.executable,
                str(_tool_script(repo, "check_test_expectations.py")),
                "--against",
                base,
            ],
        ),
        ("ruff", [*ruff, "check", "."]),
        ("ruff-doc", [*ruff, "check", "--select", "D", "."]),
        (
            "js-docs",
            [sys.executable, str(_tool_script(repo, "check_js_docs.py")), "."],
        ),
        (
            "bug-patterns",
            [sys.executable, str(_tool_script(repo, "check_bug_patterns.py")), "."],
        ),
    ]
    if not skip_pytest:
        specs.append(("pytest", _pytest_cmd(jobs)))

    results: list[GateResult] = []
    for name, cmd in specs:
        if reuse is not None and name in reuse:
            results.append(reuse[name])
            continue
        gate_env = lint_env if name == "bug-patterns" else env
        code, out = _run_cmd(cmd, cwd=repo, env=gate_env)
        if name == "pytest":
            summary, details = filter_pytest_output(out, code)
        elif name in ("ruff", "ruff-doc"):
            summary, details = filter_ruff_output(out, code)
        else:
            summary, details = filter_script_output(name, out, code)
        results.append(
            GateResult(
                name=name, ok=code == 0, code=code, summary=summary, details=details
            )
        )
    return tuple(results)


# Gates whose verdict depends on the base revision as well as the tree, because they
# judge the diff against it; a receipt answers for them only at the same base commit.
_BASE_GATES = frozenset({"md-wrap", "md-tables", "citations", "test-expectations"})

# Gates a receipt never answers for. The test-expectations gate passes at exit zero and
# reports removed assertions only in its details, which a receipt does not keep, so
# reusing it would hide them from the reviewer (Gemini, transcript entry 6811).
_NEVER_REUSED = frozenset({"test-expectations"})


def receipt_reuse(
    receipt: Mapping[str, object],
    base_commit: str | None,
    transcript: Path | None,
) -> dict[str, GateResult]:
    """Chooses the gate results a review run may take from a receipt instead of running.

    A gate is reused only when the receipt records it passing and its inputs match the
    review's: a gate in `_BASE_GATES` also needs the same base commit, and the citations
    gate is never reused when the review passes a transcript the receipt run did not see.
    A gate in `_NEVER_REUSED` always runs again.

    Args:
        receipt: A receipt as `receipts.lookup_tree` returns it, already matched to the
            tip's tree.
        base_commit: Full hash the review's `--base` resolves to, or `None` if it does
            not resolve, which reuses no base-dependent gate.
        transcript: The review's `--transcript`, or `None`.

    Returns:
        Reusable results by gate name, each marked `from_receipt`.
    """
    passed = _load_receipts().passing_gates(receipt)
    same_base = base_commit is not None and receipt.get("base_commit") == base_commit
    reuse: dict[str, GateResult] = {}
    for name, gate in passed.items():
        if name in _NEVER_REUSED:
            continue
        if name in _BASE_GATES and not same_base:
            continue
        if name == "citations" and transcript is not None:
            continue
        reuse[name] = GateResult(
            name=name,
            ok=True,
            code=0,
            summary=str(gate.get("summary", "passed")),
            from_receipt=True,
        )
    return reuse


def build_receipt(
    gates: Sequence[GateResult],
    commit: str,
    dirty: bool,
    base: str,
    base_commit: str | None,
) -> dict[str, object]:
    """Builds the record a passing run stores as its receipt.

    Args:
        gates: Every gate result of the run, all of them run rather than reused.
        commit: Full hash of the commit checked out when the run started.
        dirty: Whether the checked tree held uncommitted work under `jim/`, the only
            place a receipt run allows it, since the receipt's tree leaves `jim/` out.
        base: The `--base` revision as given.
        base_commit: Full hash `base` resolved to, or `None`.

    Returns:
        A JSON-serializable mapping; `receipts.write` adds the tree.
    """
    return {
        "commit": commit,
        "dirty": dirty,
        "base": base,
        "base_commit": base_commit,
        "gates": [{"name": g.name, "ok": g.ok, "summary": g.summary} for g in gates],
        "python": platform.python_version(),
        "time": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def _in_jim(path: str) -> bool:
    """Reports whether a repository path lies in Jim's sandbox folder, which receipts leave out."""
    return path == "jim" or path.startswith("jim/")


def _receipt_note(receipt: Mapping[str, object], reuse: Mapping[str, GateResult]) -> str:
    """Formats `<summary> at <time>` for the report headline of a reused receipt."""
    if "pytest" in reuse:
        summary = reuse["pytest"].summary
    else:
        summary = f"{len(reuse)} gates"
    return f"{summary} at {receipt.get('time', 'unknown time')}"


def _rev(repo: Path, rev: str) -> str | None:
    """Returns the full commit hash `rev` names in `repo`, or `None` when it names none."""
    code, out = _run_cmd(["git", "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}"], cwd=repo)
    return out.strip() if code == 0 and out.strip() else None


def run_checks(
    repo: Path,
    branch: str | None = None,
    base: str = "main",
    owns: Sequence[str] = (),
    skip_pytest: bool = False,
    jobs: int = 12,
    mutate: tuple[str, str, str] | None = None,
    mutate_tests: Sequence[str] = (),
    transcript: Path | None = None,
    use_receipt: bool = True,
    write_receipt: bool = False,
) -> CheckReport:
    """Runs gates, git scope checks, and optional copy-aside mutation against a tree or branch.

    When `branch` is provided, checks out its tip in a temporary detached worktree, runs all checks
    there with `PYTHONPATH` pointed at that worktree's `src/`, and removes the detached worktree in
    `finally` before returning. A branch check reuses the gates a test receipt for the tip's tree
    records as passing, as `receipt_reuse` allows, fetching the receipt from `origin` when the
    local repository lacks it.

    Args:
        repo: Git repository root directory.
        branch: Optional branch ref to detach and inspect; `None` inspects `repo` in place.
        base: Comparison base revision for diff, wrap, and expectation checks.
        owns: Declared ownership entries checked against changed paths when non-empty.
        skip_pytest: Whether to omit the full pytest gate (`mutation` still runs pytest if given).
        jobs: Maximum pytest xdist workers.
        mutate: Optional `(rel_path, find, replace)` mutation specification.
        mutate_tests: Optional test files or node IDs scoping the mutation pytest run.
        transcript: Optional hub transcript file passed to `check_citations.py`.
        use_receipt: Whether a branch check may reuse a receipt's gates; ignored without
            `branch`, because the submitter's own run is the one that writes receipts.
        write_receipt: Whether to store a receipt when the run passes with every gate run.

    Returns:
        Completed `CheckReport` DTO aggregating all gates, git checks, mutation outcome, and
        any receipt reused or written.

    Side effects:
        With `write_receipt`, stores a receipt blob and ref; a branch check may fetch one.

    Raises:
        ValueError: Invalid repository path, unknown branch/base ref, or invalid mutation target.
    """
    root = repo.resolve()
    if not root.is_dir():
        raise ValueError(f"repository directory does not exist: {repo}")
    receipts = _load_receipts()
    base_commit = _rev(root, base)
    receipt_note: str | None = None
    tree_before: str | None = None
    tree_after: str | None = None

    if branch is None:
        git = _git_summary(
            root, target="HEAD", base=base, owns=owns, worktree_leaked=False
        )
        commit = _rev(root, "HEAD") or ""
        # The key is taken before and after the gates, so a file that changed while
        # they ran cannot leave a receipt for content no gate saw.
        if write_receipt:
            tree_before = receipts.worktree_tree_without_jim(root)
        gates = _run_gates(
            root, base=base, skip_pytest=skip_pytest, jobs=jobs, transcript=transcript
        )
        if write_receipt:
            tree_after = receipts.worktree_tree_without_jim(root)
        mutation = (
            run_mutation(root, mutate[0], mutate[1], mutate[2], mutate_tests, jobs)
            if mutate is not None
            else None
        )
    else:
        commit = _rev(root, branch) or ""
        if not commit:
            raise ValueError(f"branch or revision does not exist: {branch}")
        tree_before = tree_after = receipts.tree_without_jim(root, commit)
        reuse: dict[str, GateResult] = {}
        if use_receipt:
            receipt = receipts.lookup_tree(root, tree_before)
            if receipt is None and receipts.fetch(root, tree_before):
                receipt = receipts.lookup_tree(root, tree_before)
            if receipt is not None:
                reuse = receipt_reuse(receipt, base_commit, transcript)
                if reuse:
                    receipt_note = _receipt_note(receipt, reuse)
        leaked = _branch_checked_out(root, branch)
        tmp_dir = Path(tempfile.mkdtemp(prefix="rt-check-"))
        wt = tmp_dir / "wt"
        add_code, add_out = _run_cmd(
            ["git", "worktree", "add", "--detach", str(wt), commit], cwd=root
        )
        if add_code != 0:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            raise ValueError(
                f"could not create detached worktree for {branch}: {add_out.strip()}"
            )
        try:
            git = _git_summary(
                wt, target=branch, base=base, owns=owns, worktree_leaked=leaked
            )
            gates = _run_gates(
                wt,
                base=base,
                skip_pytest=skip_pytest,
                jobs=jobs,
                transcript=transcript,
                reuse=reuse,
            )
            mutation = (
                run_mutation(wt, mutate[0], mutate[1], mutate[2], mutate_tests, jobs)
                if mutate is not None
                else None
            )
        finally:
            _run_cmd(["git", "worktree", "remove", "--force", str(wt)], cwd=root)
            shutil.rmtree(tmp_dir, ignore_errors=True)

    mut_ok = mutation is None or (mutation.killed and mutation.restored)
    overall_ok = all(g.ok for g in gates) and git.ok and mut_ok
    receipt_ref: str | None = None
    receipt_error: str | None = None
    if write_receipt:
        if not overall_ok:
            receipt_error = "the run did not pass"
        elif any(g.from_receipt for g in gates):
            receipt_error = "some gates were taken from a receipt rather than run"
        elif any(not _in_jim(path) for path in git.dirty):
            # The gates that judge the diff against the base read only committed work,
            # so a receipt for a dirty tree would vouch for files they never saw
            # (Gemini, transcript entry 6811).
            receipt_error = "uncommitted or untracked files outside jim/; commit them first"
        elif tree_before is None or tree_before != tree_after:
            receipt_error = "files changed while the gates ran"
        else:
            receipt_ref = receipts.write(
                root,
                tree_before,
                build_receipt(gates, commit, not git.clean, base, base_commit),
            )
    return CheckReport(
        tip=git.tip,
        base=base,
        ok=overall_ok,
        gates=gates,
        git=git,
        mutation=mutation,
        receipt=receipt_note,
        receipt_ref=receipt_ref,
        receipt_error=receipt_error,
    )


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parses CLI options for the check facade."""
    parser = argparse.ArgumentParser(
        description="Run gates, git scope checks, and optional copy-aside mutation behind one DTO facade."
    )
    parser.add_argument(
        "branch",
        nargs="?",
        default=None,
        help="Optional branch/ref to check in a temporary detached worktree (default: current tree).",
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path("."),
        help="Repository root directory (default: current directory).",
    )
    parser.add_argument(
        "--base",
        default="main",
        help="Base revision to compare against (default: main).",
    )
    parser.add_argument(
        "--owns",
        nargs="*",
        default=[],
        help="Declared file/folder scope to enforce against changed paths.",
    )
    parser.add_argument(
        "--no-pytest",
        action="store_true",
        help="Skip the full pytest gate (optional mutation still runs pytest).",
    )
    parser.add_argument(
        "--jobs",
        type=int,
        default=12,
        help="Maximum pytest xdist workers when xdist is installed (default: 12).",
    )
    parser.add_argument(
        "--receipt",
        action="store_true",
        help="When every gate passes, record a test receipt for the checked tree and print "
        "the push that shares it.",
    )
    parser.add_argument(
        "--no-receipt",
        action="store_true",
        help="Run every gate on a BRANCH check even when a test receipt covers its tip.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit the full CheckReport DTO as JSON instead of the compact text summary.",
    )
    parser.add_argument(
        "--transcript",
        type=Path,
        default=None,
        help="Optional hub transcript file so citations gate also checks entry numbers.",
    )
    parser.add_argument(
        "--mutate-file",
        default=None,
        help="Repository-relative file path for optional copy-aside mutation check.",
    )
    parser.add_argument(
        "--mutate-find",
        default=None,
        help="Exact substring to replace inside --mutate-file.",
    )
    parser.add_argument(
        "--mutate-replace",
        default=None,
        help="Replacement text substituted for the first match of --mutate-find.",
    )
    parser.add_argument(
        "--mutate-test",
        nargs="*",
        default=[],
        help="Optional pytest target paths/nodeids for the mutation run.",
    )
    return parser.parse_args(list(argv) if argv is not None else None)


def main(argv: Sequence[str] | None = None) -> int:
    """Runs the check CLI and prints either a compact summary or structured JSON DTO."""
    args = _parse_args(argv)
    mut_parts = (args.mutate_file, args.mutate_find, args.mutate_replace)
    mutate: tuple[str, str, str] | None = None
    if any(part is not None for part in mut_parts):
        if any(part is None for part in mut_parts):
            print(
                "error: --mutate-file, --mutate-find, and --mutate-replace must all be set together",
                file=sys.stderr,
            )
            return 2
        assert args.mutate_file is not None
        assert args.mutate_find is not None
        assert args.mutate_replace is not None
        mutate = (args.mutate_file, args.mutate_find, args.mutate_replace)

    try:
        report = run_checks(
            repo=args.repo,
            branch=args.branch,
            base=args.base,
            owns=args.owns,
            skip_pytest=args.no_pytest,
            jobs=args.jobs,
            mutate=mutate,
            mutate_tests=args.mutate_test,
            transcript=args.transcript.resolve() if args.transcript else None,
            use_receipt=not args.no_receipt,
            write_receipt=args.receipt,
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    shown = format_report_json(report) if args.json else format_report_text(report)
    print(shown)
    code = 0 if report.ok else 1
    log_own_run(args.repo.resolve(), code, shown, argv)
    return code


def log_own_run(
    repo: Path, code: int, shown: str, argv: Sequence[str] | None, env: dict | None = None
) -> bool:
    """Writes one telemetry record for this run, unless a shim already writes one.

    Seats ran the gates through `check.py`, which no shim wrapped, so the telemetry log
    held a handful of the runs seats reported (independent review, proposal 5; gold-list
    task F6, transcript entries 3927 and 3941). Under a shim, `ROUNDTABLE_IN_SHIM` is set
    and the shim's record already counts this run, so a second would count it twice.

    Args:
        repo: Repository whose telemetry log, or `ROUNDTABLE_NOISE_LOG`, takes the record.
        code: This run's exit status.
        shown: The text this run printed, measured as both raw and emitted output.
        argv: The arguments the run was given, or `None` for the process's own.
        env: The environment to read, or `None` for the process's own.

    Returns:
        True when a record was written. Writing fails open, as the shims' does.
    """
    env = os.environ if env is None else env
    if env.get("ROUNDTABLE_IN_SHIM") == "1":
        return False
    filters = _load_tool_filters()
    lines = len(shown.splitlines())
    size = len(shown.encode("utf-8"))
    args = list(argv) if argv is not None else sys.argv[1:]
    report = filters.ToolReport(
        tool="check",
        ok=code == 0,
        code=code,
        summary="",
        details=(),
        raw_lines=lines,
        raw_bytes=size,
        emitted_lines=lines,
        emitted_bytes=size,
        filtered=True,
        argv=" ".join(["check.py", *args])[:200],
    )
    filters.append_noise_log(filters.default_log_path(repo), report)
    return True


def _load_receipts():
    """Returns `scripts/receipts.py`, loaded from beside this script."""
    path = Path(__file__).resolve().parent / "receipts.py"
    spec = importlib.util.spec_from_file_location("receipts", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("receipts", module)
    spec.loader.exec_module(module)
    return module


def _load_tool_filters():
    """Returns `scripts/tool_filters.py`, loaded from beside this script."""
    path = Path(__file__).resolve().parent / "tool_filters.py"
    spec = importlib.util.spec_from_file_location("tool_filters", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("tool_filters", module)
    spec.loader.exec_module(module)
    return module


if __name__ == "__main__":
    sys.exit(main())
