#!/usr/bin/env bash
# Merges every agent branch that main does not yet contain, oldest first, then runs the tests.
#
# Agents push their work to agents/* branches in this repository and Jim merges them
# (transcript of 2026-12-03, entry 194). This does that in one step. Usage:
#
#   ./fast-forward.sh            merge all outstanding agents/* branches into main
#   ./fast-forward.sh -n         list what would be merged and change nothing
#   ./fast-forward.sh --no-test  skip the test run after merging
#   ./fast-forward.sh --prune    also delete agents/* branches main now contains, except wip
#
# Branches under agents/wip/ are never merged, so an agent can share unfinished work there.
# A branch that fast-forwards is fast-forwarded; one that has diverged from main gets a merge
# commit. A branch that conflicts is skipped and named at the end, with main left as it was
# before that branch. Requires being on main with no uncommitted changes to tracked files.

set -euo pipefail

main() {
    local dry_run=0 run_tests=1 prune=0
    for arg in "$@"; do
        case "$arg" in
            -n | --dry-run) dry_run=1 ;;
            --no-test) run_tests=0 ;;
            --prune) prune=1 ;;
            -h | --help)
                sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'
                return 0
                ;;
            *)
                echo "Unknown option: $arg (try --help)" >&2
                return 2
                ;;
        esac
    done

    cd "$(git rev-parse --show-toplevel)"
    if [[ "$(git branch --show-current)" != main ]]; then
        echo "Check out main first; you are on '$(git branch --show-current)'." >&2
        return 1
    fi
    if ! git diff --quiet HEAD --; then
        echo "Commit or stash your changes to tracked files first." >&2
        return 1
    fi

    # Oldest tip first, so branches merge in the order the work was done.
    local -a branches=()
    mapfile -t branches < <(
        git for-each-ref --sort=committerdate --format='%(refname:short)' \
            --no-merged=main 'refs/heads/agents/' | grep -v '^agents/wip/' || true
    )
    if ((${#branches[@]} == 0)); then
        echo "Nothing to merge: main contains every agents/* branch."
    else
        echo "Outstanding branches, oldest first:"
        local b
        for b in "${branches[@]}"; do
            echo "  $b  $(git log -1 --format='%h %s' "$b")"
        done
    fi
    if ((dry_run)); then
        return 0
    fi

    local start merged=() skipped=()
    start="$(git rev-parse --short HEAD)"
    for b in "${branches[@]}"; do
        if git merge --ff --no-edit "$b" >/dev/null 2>&1; then
            merged+=("$b")
        else
            git merge --abort 2>/dev/null || true
            skipped+=("$b")
        fi
    done

    echo
    if ((${#merged[@]})); then
        echo "Merged: ${merged[*]}"
        echo "To undo every merge: git reset --hard $start"
    fi
    if ((${#skipped[@]})); then
        echo "Skipped because of conflicts, merge by hand: ${skipped[*]}"
    fi

    if ((prune)); then
        local -a done_branches=()
        mapfile -t done_branches < <(
            git for-each-ref --format='%(refname:short)' --merged=main 'refs/heads/agents/' |
                grep -v '^agents/wip/' || true
        )
        for b in "${done_branches[@]}"; do
            git branch -d "$b" >/dev/null && echo "Deleted merged branch $b"
        done
    fi

    if ((run_tests)) && ((${#merged[@]})); then
        echo
        echo "Running the tests on the merged main..."
        if ! uv run pytest -q; then
            echo "Tests failed. To undo every merge: git reset --hard $start" >&2
            return 1
        fi
    fi
    if ((${#skipped[@]})); then
        return 1
    fi
}

# Everything runs inside main, which bash reads in full before starting, so a merge that
# changes this file cannot change the copy that is running.
main "$@"
exit $?
