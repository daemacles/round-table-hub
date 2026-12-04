#!/usr/bin/env bash
# Merges every agent branch that main does not yet contain, then runs the tests.
#
# Agents push their work to agents/* branches in this repository and Jim merges them
# (transcript of 2026-12-03, entry 194). This does that in one step. Usage:
#
#   ./fast-forward.sh            merge all outstanding agents/* branches into main
#   ./fast-forward.sh -n         list what would be merged and change nothing
#   ./fast-forward.sh --no-test  skip the test run after merging
#   ./fast-forward.sh --prune    also delete agents/* branches main now contains, except wip
#   ./fast-forward.sh --check-owns
#                                also hold back a branch whose task changed files it did not claim
#   ./fast-forward.sh --tasks PATH
#                                the hub's task ledger to order merges by (see scripts/task_order.py)
#
# Branches under agents/wip/ are never merged, so an agent can share unfinished work there.
# A branch that fast-forwards is fast-forwarded; one that has diverged from main gets a merge
# commit. A branch that conflicts is skipped and named at the end, with main left as it was
# before that branch. Requires being on main with no uncommitted changes to tracked files.
#
# When the hub's task ledger is present, it decides the order: a task lands after the tasks it
# needs, and a task that is still open or in progress is held back rather than merged on the
# strength of a push alone. Without the ledger, branches merge oldest tip first, as before.
#
# After a merge it prints the `task_updates=[...]` an agent should post, because the hub never runs
# git: without that line the ledger keeps calling merged work `pushed`, and any task needing it
# stays blocked there even though it is on main. It also keeps `merged.json` beside the ledger, the
# record the hub reads when it starts, which still holds after `--prune` deletes the branches.

set -euo pipefail

main() {
    local dry_run=0 run_tests=1 prune=0 check_owns=0
    local tasks_file=transcripts/tasks.json
    # How to run Python. Overridable so tests/test_fast_forward.py can run this script with the
    # interpreter pytest is already using instead of reaching for uv.
    local -a py=(${FAST_FORWARD_PYTHON:-uv run python})
    while (($#)); do
        case "$1" in
            -n | --dry-run) dry_run=1 ;;
            --no-test) run_tests=0 ;;
            --prune) prune=1 ;;
            --check-owns) check_owns=1 ;;
            --tasks)
                shift
                [[ $# -ge 1 ]] || { echo "--tasks needs a path (try --help)" >&2; return 2; }
                tasks_file="$1"
                ;;
            --tasks=*) tasks_file="${1#--tasks=}" ;;
            -h | --help)
                awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$0"
                return 0
                ;;
            *)
                echo "Unknown option: $1 (try --help)" >&2
                return 2
                ;;
        esac
        shift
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

    # Oldest tip first, so branches merge in the order the work was done unless the ledger says so.
    # Each row is `<branch>\t<committer-date>`; the date is the tie-break the ledger leaves open.
    local -a rows=()
    mapfile -t rows < <(
        git for-each-ref --sort=committerdate --format='%(refname:short)%09%(committerdate:unix)' \
            --no-merged=main 'refs/heads/agents/' | grep -v '^agents/wip/' || true
    )
    if ((${#rows[@]} == 0)); then
        echo "Nothing to merge: main contains every agents/* branch."
        return 0
    fi

    # One pass over the ledger decides what to merge, in what order, and what to hold back.
    local -a plan=()
    local -a order_args=()
    ((check_owns)) && order_args+=(--check-owns)
    mapfile -t plan < <(
        printf '%s\n' "${rows[@]}" |
            "${py[@]}" scripts/task_order.py order --tasks "$tasks_file" --main main \
                --repo "$PWD" "${order_args[@]+"${order_args[@]}"}"
    )

    local -a order=() held=()
    local line kind name reason
    for line in "${plan[@]}"; do
        IFS=$'\t' read -r kind name reason <<<"$line"
        case "$kind" in
            merge) order+=("$name") ;;
            skip) held+=("$name") ;;
            note) echo "Note: $name" ;;
            *) echo "Note: $line" ;;
        esac
    done

    echo "Outstanding branches, in merge order:"
    local b
    for b in "${order[@]+"${order[@]}"}"; do
        echo "  $b  $(git log -1 --format='%h %s' "$b")"
    done
    if ((${#held[@]})); then
        echo "Held back by the task ledger:"
        for line in "${plan[@]}"; do
            IFS=$'\t' read -r kind name reason <<<"$line"
            [[ "$kind" == skip ]] && echo "  $name  ($reason)"
        done
    fi
    if ((dry_run)); then
        return 0
    fi

    local start merged=() skipped=()
    start="$(git rev-parse --short HEAD)"
    for b in "${order[@]+"${order[@]}"}"; do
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
        # The hub cannot see git, so these tasks still read `pushed` there, and anything needing one
        # stays blocked in the ledger. Two ways to say otherwise: the record the hub reads when it
        # starts, which survives `--prune` deleting the branches, and the line to post by hand when
        # no restart is coming (transcript of 2026-12-03, entries 321, 325 and 347).
        printf '%s\n' "${merged[@]}" |
            "${py[@]}" scripts/task_order.py record --tasks "$tasks_file" || true
        local hint
        hint="$(
            printf '%s\n' "${merged[@]}" |
                "${py[@]}" scripts/task_order.py merged-note --tasks "$tasks_file" --repo "$PWD" \
                    2>/dev/null || true
        )"
        if [[ -n "$hint" ]]; then
            echo
            echo "The ledger still calls these unmerged: restart the hub and it will mark them"
            echo "merged from the record it keeps beside the ledger."
            echo "If no restart is coming, have an agent post instead:"
            echo "  $hint"
        fi
    fi
    if ((${#skipped[@]})); then
        echo "Skipped because of conflicts, merge by hand: ${skipped[*]}"
    fi
    if ((${#held[@]})); then
        echo "Held back by the task ledger: ${held[*]}"
    fi

    if ((prune)); then
        local -a done_branches=()
        mapfile -t done_branches < <(
            git for-each-ref --format='%(refname:short)' --merged=main 'refs/heads/agents/' |
                grep -v '^agents/wip/' || true
        )
        for b in "${done_branches[@]+"${done_branches[@]}"}"; do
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
    if ((${#skipped[@]} || ${#held[@]})); then
        return 1
    fi
}

# Everything runs inside main, which bash reads in full before starting, so a merge that
# changes this file cannot change the copy that is running.
main "$@"
exit $?
