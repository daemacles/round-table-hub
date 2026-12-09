"""Test receipts: a git-stored record that a tree's finish gates already passed.

Each check run is repeated by the submitter, each reviewer and `land.sh`, so a run
that passed is recorded once and the later runs skip the gates it covers (Jim,
transcript entry 6759; design agreed in entries 6774 and 6780). A receipt guards
against forgetting, not malice: anyone can write one, and nothing signs it.

A receipt is a JSON blob in the object store, named by the ref
`refs/receipts/<tree>`. The tree is the git tree of the checked content with
`jim/` removed, because `land.sh` commits Jim's sandbox as a snapshot of its own
before merging and no gate judges it, so his edits must not change the key. One
ref per tree means seats never write the same ref for different content. An exact
tree match is the only way a receipt applies, so a receipt never vouches for
content its run did not test.

`scripts/check.py --receipt` writes receipts and `check.py <branch>` reads them;
`land.sh` reads them through this module's command line, and prunes them for the
tips it merged.

Usage:
    python3 scripts/receipts.py tree REV
    python3 scripts/receipts.py lookup REV
    python3 scripts/receipts.py covers REV GATE [GATE ...]
    python3 scripts/receipts.py prune REV [REV ...]

`covers` exits 0 and prints `<short tree> (<summaries>, <time>)` when a receipt
for REV's tree records every named gate as passing, and exits 1 otherwise.
`prune` deletes the receipts for the trees of the given revisions, never fails,
and prints one line per deleted ref.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

# The namespace every receipt ref lives under.
REF_PREFIX = "refs/receipts/"
# The folder left out of every receipt key; see the module docstring.
EXCLUDED = "jim"


def _git(
    repo: Path,
    *args: str,
    env: Mapping[str, str] | None = None,
    stdin: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Runs one git command in `repo` and returns the finished process unchecked.

    Args:
        repo: Directory git runs in; any worktree of the repository.
        *args: Arguments after `git`.
        env: Full environment for the child, or `None` for this process's own.
        stdin: Text fed to the command's standard input, or `None` for none.

    Returns:
        The completed process, with text stdout and stderr captured.
    """
    return subprocess.run(
        ["git", *args],
        cwd=str(repo),
        env=None if env is None else dict(env),
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
    )


def _checked(proc: subprocess.CompletedProcess[str], what: str) -> str:
    """Returns a git command's stripped stdout, raising when it failed.

    Raises:
        ValueError: The command exited non-zero; the message names `what`.
    """
    if proc.returncode != 0:
        raise ValueError(f"{what} failed: {proc.stderr.strip() or proc.stdout.strip()}")
    return proc.stdout.strip()


def _tree_from_index(repo: Path, fill: Sequence[Sequence[str]]) -> str:
    """Builds a tree in a throwaway index, drops `jim/`, and returns its hash.

    Args:
        repo: Any worktree of the repository.
        fill: Git argument lists run in order against the throwaway index to load it.

    Returns:
        The full hash of the written tree; its objects are stored in the repository.

    Side effects:
        Writes tree and blob objects to the object store; the real index is untouched.

    Raises:
        ValueError: A git step failed.
    """
    tmp = Path(tempfile.mkdtemp(prefix="rt-receipt-"))
    try:
        # The index starts empty, never as a copy of the real one: a copied index carries
        # cached file stats, and a same-size edit inside the same second matches them, so
        # git would reuse the old content's hash and the key would name a tree nobody
        # tested (the failed landing at transcript entry 7569). Hashing every file costs
        # tens of milliseconds.
        index = tmp / "index"
        env = {**os.environ, "GIT_INDEX_FILE": str(index)}
        for args in fill:
            _checked(_git(repo, *args, env=env), f"git {args[0]}")
        _checked(
            _git(repo, "rm", "-r", "--cached", "-q", "--ignore-unmatch", "--", EXCLUDED, env=env),
            "git rm jim",
        )
        return _checked(_git(repo, "write-tree", env=env), "git write-tree")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def tree_without_jim(repo: Path, rev: str) -> str:
    """Returns the receipt key of a commit: its tree with `jim/` removed.

    Two commits that differ only under `jim/` get the same key.

    Args:
        repo: Any worktree of the repository.
        rev: Any revision that names a commit, such as a branch, `HEAD` or a hash.

    Returns:
        The full tree hash.

    Side effects:
        Writes the resulting tree object to the object store.

    Raises:
        ValueError: `rev` names no commit, or a git step failed.
    """
    commit = _checked(
        _git(repo, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}"), f"resolve {rev}"
    )
    return _tree_from_index(repo, [["read-tree", commit]])


def worktree_tree_without_jim(repo: Path) -> str:
    """Returns the receipt key of a working tree's current content, committed or not.

    Takes tracked edits and untracked files that are not ignored, so the key names
    exactly what a check run in `repo` tested; committing that content unchanged
    gives a commit whose `tree_without_jim` is the same key.

    Args:
        repo: The worktree whose files were checked.

    Returns:
        The full tree hash.

    Side effects:
        Writes blob and tree objects for the working files to the object store.

    Raises:
        ValueError: A git step failed.
    """
    return _tree_from_index(repo, [["add", "-A", "--", "."]])


def write(repo: Path, tree: str, receipt: Mapping[str, Any]) -> str:
    """Stores a receipt and points `refs/receipts/<tree>` at it.

    Args:
        repo: Any worktree of the repository.
        tree: The receipt key, as `tree_without_jim` or `worktree_tree_without_jim` gave it.
        receipt: JSON-serializable record; its `tree` field is set to `tree`.

    Returns:
        The ref name written.

    Side effects:
        Writes one blob and replaces the ref if it already existed.

    Raises:
        ValueError: A git step failed.
    """
    body = json.dumps({**receipt, "tree": tree}, indent=1, sort_keys=True) + "\n"
    blob = _checked(_git(repo, "hash-object", "-w", "--stdin", stdin=body), "git hash-object")
    ref = REF_PREFIX + tree
    _checked(_git(repo, "update-ref", ref, blob), "git update-ref")
    return ref


def lookup_tree(repo: Path, tree: str) -> dict[str, Any] | None:
    """Returns the receipt stored for a tree, or `None` when there is none.

    A receipt whose own `tree` field names a different tree, or that is not a JSON
    object, is treated as absent, so a mislabelled ref can never vouch for content.

    Args:
        repo: Any worktree of the repository.
        tree: The receipt key to look up.
    """
    proc = _git(repo, "cat-file", "blob", REF_PREFIX + tree)
    if proc.returncode != 0:
        return None
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict) or data.get("tree") != tree:
        return None
    return data


def lookup(repo: Path, rev: str) -> dict[str, Any] | None:
    """Returns the receipt for a commit's tree minus `jim/`, or `None` when there is none.

    Raises:
        ValueError: `rev` names no commit.
    """
    return lookup_tree(repo, tree_without_jim(repo, rev))


def fetch(repo: Path, tree: str, remote: str = "origin") -> bool:
    """Fetches one receipt ref from a remote, for a reviewer whose clone lacks it.

    Args:
        repo: Any worktree of the repository.
        tree: The receipt key to fetch.
        remote: Remote name; seats' clones point `origin` at the hub store.

    Returns:
        True when the ref was fetched. A missing remote or ref returns False.

    Side effects:
        Creates or updates the local `refs/receipts/<tree>`.
    """
    ref = REF_PREFIX + tree
    if _git(repo, "remote", "get-url", remote).returncode != 0:
        return False
    return _git(repo, "fetch", "--quiet", remote, f"+{ref}:{ref}").returncode == 0


def passing_gates(receipt: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Returns the gates a receipt records as passing, keyed by gate name.

    Args:
        receipt: A receipt as `lookup` returns it.

    Returns:
        Each passing gate's record, holding at least `name`, `ok` and `summary`;
        malformed entries are left out.
    """
    out: dict[str, dict[str, Any]] = {}
    for gate in receipt.get("gates", []):
        if isinstance(gate, dict) and gate.get("ok") is True and isinstance(gate.get("name"), str):
            out[gate["name"]] = gate
    return out


def covers(receipt: Mapping[str, Any], gates: Sequence[str]) -> str | None:
    """Says whether a receipt vouches for every named gate, and how to report it.

    Args:
        receipt: A receipt as `lookup` returns it.
        gates: Gate names as `check.py` names them, such as `pytest` or `ruff`.

    Returns:
        `<short tree> (<summaries>, <time>)` when every gate is recorded passing,
        or `None` when any is missing or failed, or `gates` is empty.
    """
    passed = passing_gates(receipt)
    if not gates or any(name not in passed for name in gates):
        return None
    if len(gates) == 1:
        summary = str(passed[gates[0]].get("summary", "passed"))
    else:
        summary = "; ".join(f"{n} {passed[n].get('summary', 'passed')}" for n in gates)
    return f"{str(receipt['tree'])[:7]} ({summary}, {receipt.get('time', 'unknown time')})"


def prune(repo: Path, revs: Sequence[str]) -> list[str]:
    """Deletes the receipts for the trees of the given commits, best effort.

    Args:
        repo: Any worktree of the repository.
        revs: Revisions naming commits, typically the branch tips a landing merged.

    Returns:
        The refs deleted; a revision that names nothing, or has no receipt, is skipped.

    Side effects:
        Deletes local refs under `refs/receipts/`.
    """
    deleted: list[str] = []
    for rev in revs:
        try:
            tree = tree_without_jim(repo, rev)
        except ValueError:
            continue
        ref = REF_PREFIX + tree
        if _git(repo, "rev-parse", "--verify", "--quiet", ref).returncode != 0:
            continue
        if _git(repo, "update-ref", "-d", ref).returncode == 0:
            deleted.append(ref)
    return deleted


def main(argv: Sequence[str] | None = None) -> int:
    """Runs the command line described in the module docstring.

    Args:
        argv: Arguments after the script name, or `None` for the process's own.

    Returns:
        0 on success; 1 when `lookup` or `covers` finds no applicable receipt or a
        revision is unknown; 2 for a usage error.
    """
    args = list(sys.argv[1:] if argv is None else argv)
    repo = Path.cwd()
    usage = "usage: receipts.py {tree REV | lookup REV | covers REV GATE... | prune REV...}"
    if not args:
        print(usage, file=sys.stderr)
        return 2
    cmd, rest = args[0], args[1:]
    if cmd == "prune":
        for ref in prune(repo, rest):
            print(f"Deleted receipt {ref}")
        return 0
    if cmd not in ("tree", "lookup", "covers") or not rest or (cmd == "covers" and len(rest) < 2):
        print(usage, file=sys.stderr)
        return 2
    try:
        if cmd == "tree":
            print(tree_without_jim(repo, rest[0]))
            return 0
        receipt = lookup(repo, rest[0])
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if receipt is None:
        return 1
    if cmd == "lookup":
        print(json.dumps(receipt, indent=1, sort_keys=True))
        return 0
    note = covers(receipt, rest[1:])
    if note is None:
        return 1
    print(note)
    return 0


if __name__ == "__main__":
    sys.exit(main())
