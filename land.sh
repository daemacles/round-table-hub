#!/usr/bin/env bash
# Merges every agent branch that main does not yet contain, then runs the tests.
#
# Agents push their work to agents/* branches in this repository and Jim merges them
# (transcript of 2026-12-03, entry 194). This does that in one step. Usage:
#
#   ./land.sh --seat NAME
#                                merge all outstanding agents/* branches into main. NAME is the
#                                hub seat running the merge, which the hub keeps heads down for
#                                the length of the run; every run but a dry run needs it, e.g.
#                                ./land.sh --seat Claude --only agents/x --prune
#   ./land.sh -n         list what would be merged and change nothing; needs no seat
#   ./land.sh --no-test  skip the test run after merging. A test receipt skips it too, for a
#                                merged tree some seat already tested: see below
#   ./land.sh --no-md-wrap
#                                skip the markdown line-width check on the lines the run merged
#   ./land.sh --no-lint
#                                skip the Python linters on the merged result. They run when the
#                                repository configures ruff, in ruff.toml, .ruff.toml or
#                                [tool.ruff] in pyproject.toml, because a check no seat has to
#                                remember is the only kind that holds (docs/notes/meta-log.md, row 40)
#   ./land.sh --prune    also delete agents/* branches main now contains, except wip, and the
#                                test receipts for the tips of the branches it deletes
#   ./land.sh --check-owns
#                                also hold back a branch whose task changed files it did not claim
#   ./land.sh --allow-unreviewed
#                                merge work the review checks would otherwise hold back: a pushed
#                                task with no approve review at its tip, a reviewer's last word on
#                                that tip being a request for changes, or a branch no task names.
#                                Record the approval in a post first, then run this script, then
#                                report the merge next turn: a review of an older tip does not
#                                license a newer commit.
#   ./land.sh --tasks PATH
#                                the hub's task ledger to order merges by (see scripts/task_order.py)
#
# Each outstanding branch is reported for the test expectations it removes - test functions deleted
# or renamed, and assertions that no longer hold - before anything merges, for whoever reviews to
# read (scripts/check_test_expectations.py). It holds nothing back and fails nothing.
# Branches under agents/wip/ are never merged, so an agent can share unfinished work there.
# Branches under agents/slips- merge with no task or review when their whole diff appends rows to
# docs/notes/context-slips.md; the table verified each row before it was written.
# `--only agents/<name>` merges just the named branches, which is how one agent lands its own task
# without landing someone else's unreviewed work; `--prune` then deletes only what that run merged.
# Only one merge runs at a time: the run holds a lock in the repository's git directory and a second
# one is refused, and main is re-checked before each merge so a base that moved mid-run stops the run
# rather than landing work on top of a diff nobody planned for.
# Run in a clone of a repository that keeps main checked out — the hub's directory is one — and the
# merge lands locally while the script prints the fetch-and-merge to run over there, under that
# repository's merge lock, because git refuses a push onto a checked-out branch.
# A branch that fast-forwards is fast-forwarded; one that has diverged from main gets a merge
# commit. A branch that conflicts is skipped and named at the end, with main left as it was
# before that branch. Requires being on main with no uncommitted changes to tracked files,
# except under jim/.
#
# jim/ is Jim's own folder (transcript entry 769): he edits it while agents land work, the run
# commits whatever he has there as a separate snapshot commit before it merges, and a branch that
# changes anything under jim/ is held back, so an agent's work never collides with his edits.
#
# When the hub's task ledger is present, it decides the order: a task lands after the tasks it
# needs, and a task that is still open or in progress is held back rather than merged on the
# strength of a push alone. Without the ledger, branches merge oldest tip first, as before.
#
# A run takes longer than the hub lets a token holder stay silent, so once it holds the merge lock
# it asks the hub at ROUNDTABLE_HUB_URL, by default http://127.0.0.1:8765, to keep its seat heads
# down, and ends that spell when it exits, whether it passed, failed or crashed (transcript
# entries 6596 and 6615). A hub that cannot be reached or refuses gets a one-line note and the
# run lands anyway: the spell only spares the seat from being moved aside.
#
# A test receipt (scripts/receipts.py) records that a seat ran `scripts/check.py --receipt` on a
# tree and every gate passed (transcript entries 6759, 6774 and 6780). When the merged main's tree,
# jim/ left out, is exactly a tree with a receipt, the run prints `Tests skipped: receipt for tree
# ...` instead of running the tests if the receipt records pytest passing, and likewise skips the
# linters if it records both ruff runs passing. The width and notes checks judge only what this
# run merged, which a receipt taken against another base cannot answer for, so they always run.
# A merge whose tree differs from every receipt, such as a merge commit onto a moved main, runs
# everything as before.
#
# After a merge it prints the `task_updates=[...]` an agent should post, because the hub never runs
# git: without that line the ledger keeps calling merged work `pushed`, and any task needing it
# stays blocked there even though it is on main. It also keeps `merged.json` beside the ledger, the
# record the hub reads when it starts, which still holds after `--prune` deletes the branches.

set -euo pipefail

# Reports whether the repository asks for ruff, which decides whether the lint step has anything to
# say. A repository with no ruff config is not asked to satisfy one.
ruff_is_configured() {
    [[ -f ruff.toml || -f .ruff.toml ]] && return 0
    [[ -f pyproject.toml ]] && grep -q '^\[tool\.ruff' pyproject.toml
}

# Prints the path of the worktree that has branch `$1` checked out, or returns 1.
# Reads porcelain output line by line so worktree paths containing spaces stay intact.
worktree_for_branch() {
    local want="refs/heads/$1"
    local wt="" line
    while IFS= read -r line; do
        case "$line" in
            "worktree "*) wt="${line#worktree }" ;;
            "branch "*)
                if [[ "${line#branch }" == "$want" && -n "$wt" ]]; then
                    printf '%s\n' "$wt"
                    return 0
                fi
                ;;
            "") wt="" ;;
        esac
    done < <(git worktree list --porcelain 2>/dev/null)
    return 1
}

# The seat and hub the landing spell belongs to. Global rather than local to main, because the
# EXIT trap that ends the spell runs after main has returned and its locals are gone.
landing_seat=""
landing_hub="${ROUNDTABLE_HUB_URL:-http://127.0.0.1:8765}"

# Tells the hub that `landing_seat` started (`$1` = start) or finished (`$1` = end) landing work.
# Fails open: an unreachable or refusing hub costs one line on stderr and nothing else, so the
# merge never waits on the hub (transcript entry 6615).
hub_landing() {
    local state="$1" payload err
    if ! payload="$(python3 -c 'import json, sys; print(json.dumps({"seat": sys.argv[1], "state": sys.argv[2]}))' \
        "$landing_seat" "$state" 2>&1)"; then
        echo "Note: could not build the landing $state report for the hub; landing goes on" >&2
        return 0
    fi
    if ! err="$(curl -fsS --max-time 3 -X POST -H 'Content-Type: application/json' \
        -d "$payload" -o /dev/null "${landing_hub%/}/landing" 2>&1)"; then
        echo "Note: the hub at $landing_hub did not record landing $state for $landing_seat (${err%%$'\n'*}); landing goes on" >&2
    fi
    return 0
}

main() {
    local dry_run=0 run_tests=1 prune=0 check_owns=0 run_md_wrap=1 review_check=1 run_lint=1
    local tasks_file=transcripts/tasks.json
    local -a only=()
    # How to run Python. Overridable so tests/test_land.py can run this script with the
    # interpreter pytest is already using instead of reaching for uv.
    local -a py=(${LAND_PYTHON:-uv run python})
    # How to run the tests. Overridable for the same reason, so tests can make the run fail on purpose.
    local -a test_cmd=(${LAND_TESTS:-})
    if ((!${#test_cmd[@]})); then
        # The tests run in parallel when their plugin is installed and one at a time when it is not:
        # this script waits on that run, and a plugin nobody asked to install must never be a reason
        # a merge stops (docs/notes/meta-log.md, item 24).
        if "${py[@]}" -c "import xdist" >/dev/null 2>&1; then
            # `worksteal` gives the long tests out first instead of finding at the end that one
            # worker still has most of a restart test left. The worker count is a ceiling, not a
            # request: past about a dozen the run is bound by its slowest single test, so more
            # workers would only add start-up cost.
            # `faulthandler_timeout` dumps every thread's stack when a test passes 60 s (the
            # whole suite takes 11 s), so a future hang reports where it waits instead of
            # eating the gate in silence (transcript of 2026-12-03, entry 540).
            test_cmd=("${py[@]}" -m pytest -q -n "${LAND_JOBS:-12}" --dist worksteal -o faulthandler_timeout=60)
        else
            test_cmd=("${py[@]}" -m pytest -q -o faulthandler_timeout=60)
        fi
    fi
    while (($#)); do
        case "$1" in
            -n | --dry-run) dry_run=1 ;;
            --no-test) run_tests=0 ;;
            --no-md-wrap) run_md_wrap=0 ;;
            --no-lint) run_lint=0 ;;
            --prune) prune=1 ;;
            --check-owns) check_owns=1 ;;
            --allow-unreviewed) review_check=0 ;;
            --seat)
                shift
                [[ $# -ge 1 && -n "$1" ]] || { echo "--seat needs your seat name (try --help)" >&2; return 2; }
                landing_seat="$1"
                ;;
            --seat=*) landing_seat="${1#--seat=}" ;;
            --only)
                shift
                [[ $# -ge 1 ]] || { echo "--only needs a branch name (try --help)" >&2; return 2; }
                only+=("$1")
                ;;
            --only=*) only+=("${1#--only=}") ;;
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
    # Checked before the lock or any change, so a forgotten flag costs nothing to retry.
    if ((!dry_run)) && [[ -z "$landing_seat" ]]; then
        echo "land.sh needs --seat <your seat name>, e.g. ./land.sh --seat Claude --only agents/x --prune" >&2
        return 2
    fi

    cd "$(git rev-parse --show-toplevel)"
    if [[ "$(git branch --show-current)" != main ]]; then
        echo "Check out main first; you are on '$(git branch --show-current)'." >&2
        return 1
    fi
    # Edits under jim/ are allowed: the run commits them itself, once it holds the merge lock.
    if ! git diff --quiet HEAD -- . ':(exclude)jim/'; then
        echo "Commit or stash your changes to tracked files outside jim/ first." >&2
        return 1
    fi

    # Two agents, or an agent and the operator, must not merge into main at the same time. The lock is
    # held on a file descriptor for the life of the process, so a crash releases it as surely as a
    # clean exit. A dry run takes no lock: reading the plan while someone else merges is how you find
    # out what they are doing. Where `flock` does not exist the run continues without it rather than
    # failing: the base check below still catches interleaving, just later. The lock sits in the
    # common git directory rather than `--git-path`, because a linked worktree would otherwise take a
    # lock of its own and two worktrees would merge at once (transcript entry 370).
    if ((!dry_run)) && command -v flock >/dev/null; then
        local lock
        lock="$(git rev-parse --git-common-dir)/merge.lock"
        if ! ( : >"$lock" ) 2>/dev/null; then
            echo "Cannot create the merge lock $lock." >&2
            return 1
        fi
        exec 9>"$lock"
        if ! flock -n 9; then
            echo "Another merge is running ($lock); try again once it finishes." >&2
            return 75
        fi
    elif ((!dry_run)); then
        echo "Note: no flock on this system; merging without the merge lock" >&2
    fi

    # The spell starts only once this run holds the lock, so a refused second run never parks
    # its seat. The end is added to any EXIT trap already set rather than replacing it.
    if ((!dry_run)); then
        # `trap -p` prints `trap -- 'command' EXIT`, quoted for the shell to read back, so
        # reading it into an array recovers the command exactly.
        local -a prior_exit=()
        eval "prior_exit=($(trap -p EXIT))"
        hub_landing start
        trap "hub_landing end${prior_exit[2]:+; ${prior_exit[2]}}" EXIT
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
    ((review_check)) && order_args+=(--check-reviews)
    mapfile -t plan < <(
        printf '%s\n' "${rows[@]}" |
            "${py[@]}" scripts/task_order.py order --tasks "$tasks_file" --main main \
                --repo "$PWD" "${order_args[@]+"${order_args[@]}"}"
    )

    local -a order=() held=() held_report=()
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

    held_report=("${held[@]+"${held[@]}"}")

    # An agent that runs the merge must not decide for the whole table: `--only` lands the named
    # branches and leaves the rest for their own reviews. The order the ledger chose is kept.
    if ((${#only[@]})); then
        local -a chosen=()
        local b want
        for b in "${order[@]+"${order[@]}"}"; do
            for want in "${only[@]}"; do
                [[ "$b" == "$want" ]] && chosen+=("$b")
            done
        done
        for want in "${only[@]}"; do
            local found=0
            for b in "${chosen[@]+"${chosen[@]}"}"; do
                [[ "$b" == "$want" ]] && found=1
            done
            if ((found == 0)); then
                # Which rule fired is the half the operator needs, and task_order.py already worked
                # it out: without it a held owner has to diff the declared paths by hand (#1014).
                local why=""
                for line in "${plan[@]}"; do
                    IFS=$'\t' read -r kind name reason <<<"$line"
                    [[ "$kind" == skip && "$name" == "$want" ]] && why="$reason"
                done
                if [[ -n "$why" ]]; then
                    echo "Nothing to merge for --only $want: the task ledger holds it back." >&2
                    echo "  $want  ($why)" >&2
                else
                    echo "Nothing to merge for --only $want: it is not outstanding." >&2
                fi
                return 1
            fi
        done
        order=("${chosen[@]+"${chosen[@]}"}")
        # A branch this run was not asked to touch cannot make the run a failure. It is still reported,
        # so the operator sees what else is waiting, but only a named branch decides the exit code.
        local -a blocking=()
        local h
        for h in "${held[@]+"${held[@]}"}"; do
            for want in "${only[@]}"; do
                [[ "$h" == "$want" ]] && blocking+=("$h")
            done
        done
        held=("${blocking[@]+"${blocking[@]}"}")
    fi

    echo "Outstanding branches, in merge order:"
    local b
    for b in "${order[@]+"${order[@]}"}"; do
        echo "  $b  $(git log -1 --format='%h %s' "$b")"
    done
    if ((${#held_report[@]})); then
        echo "Held back by the task ledger:"
        for line in "${plan[@]}"; do
            IFS=$'\t' read -r kind name reason <<<"$line"
            [[ "$kind" == skip ]] && echo "  $name  ($reason)"
        done
    fi
    # A branch that edits the very test that would object to its code leaves the next reviewer with
    # a green suite that was asked a different question, so what a branch takes away from the tests
    # is printed here, before anything merges (docs/notes/meta-log.md, row 42). It is a report: the
    # script exits 0 with findings, and whether a removed expectation was a mistake or the point of
    # the task is the reviewer's to judge and ask about.
    if [[ -f scripts/check_test_expectations.py ]] && git rev-parse --verify --quiet main >/dev/null; then
        for b in "${order[@]+"${order[@]}"}"; do
            "${py[@]}" scripts/check_test_expectations.py --against main --head "$b" || true
        done
    fi

    if ((dry_run)); then
        return 0
    fi

    # Jim's edits are committed before anything merges, as a commit of their own rather than an
    # amend, because the seats have already fetched main and a rewritten main makes each of them
    # rebase (transcript entry 753). Taking `start` after it means every undo hint below resets to
    # the snapshot, never past it, so undoing a failed run cannot lose what Jim wrote.
    # `git add -A` takes new and deleted files too; the path-limited commit takes nothing else,
    # even if something outside jim/ was staged after the check above.
    if [[ -n "$(git status --porcelain --untracked-files=all -- jim/)" ]]; then
        git add -A -- jim/
        git commit -q -m "jim: snapshot of jim/ taken by land.sh before merging" -- jim/
        echo "Committed the edits under jim/ as $(git rev-parse --short HEAD)."
    fi

    local start merged=() skipped=() guarded=()
    start="$(git rev-parse --short HEAD)"
    # Planning reads the repository, and another agent or a hand merge can move main while it does.
    # Merging into a base that has already moved would merge the wrong diff and report success, so the
    # base is re-checked before every merge and the run stops instead of guessing. `--prune` and the
    # ledger note below are skipped on purpose: an unfinished run should not tidy up after itself.
    local expect
    expect="$(git rev-parse main)"
    if [[ -n "${LAND_AFTER_PLAN:-}" ]]; then
        # Test seam: run this between planning and merging, to move main the way a rival would.
        ${LAND_AFTER_PLAN}
    fi
    for b in "${order[@]+"${order[@]}"}"; do
        local now
        now="$(git rev-parse main)"
        if [[ "$now" != "$expect" ]]; then
            echo "main moved from ${expect:0:7} to ${now:0:7} while merging; stopping." >&2
            echo "Nothing was merged onto the new base. Re-run to plan against it." >&2
            return 1
        fi
        # Only Jim writes jim/; a branch that changes it would merge over his live edits.
        if [[ -n "$(git diff --name-only "main...$b" -- jim/)" ]]; then
            guarded+=("$b")
            continue
        fi
        if git merge --ff --no-edit "$b" >/dev/null 2>&1; then
            merged+=("$b")
            expect="$(git rev-parse main)"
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
        # Agents run this in their own clone, whose origin is usually the checkout the hub runs
        # from, with main in place — and git refuses a push to a checked-out branch. Say what does
        # land it there, rather than leaving the operator to meet that refusal by surprise.
        local origin_path
        origin_path="$(git remote get-url origin 2>/dev/null || true)"
        if [[ -n "$origin_path" && "$origin_path" != *://* ]]; then
            # Resolve to the top level for the message: git records a cloned local path with a
            # trailing `/.`, and the line printed has to be one to read and paste as it stands.
            origin_path="$(git -C "$origin_path" rev-parse --show-toplevel 2>/dev/null || true)"
        fi
        if [[ -n "$origin_path" &&
            "$(git -C "$origin_path" rev-parse --is-bare-repository 2>/dev/null)" == false &&
            "$(git -C "$origin_path" symbolic-ref --quiet --short HEAD 2>/dev/null)" == main ]]; then
            # The landing belongs in origin, taken under that repository's own merge lock — the
            # one the hub watches to refuse restarts mid-merge — so the hint runs the script
            # there rather than a bare `git merge`, and fetches the branches from this clone so
            # origin sees exactly what this run merged (transcript entry 467).
            local fetch_refs="" only_flags=""
            for b in "${merged[@]}"; do
                fetch_refs+=" $b:$b"
                only_flags+=" --only $b"
            done
            echo
            echo "main here is ahead of origin, and origin has main checked out, so git would"
            echo "refuse a push of it. Land the same merge there, under its merge lock, with:"
            echo "  cd $origin_path && git fetch $PWD$fetch_refs && ./land.sh --seat $(printf '%q' "$landing_seat")$only_flags"
        fi
    fi
    if ((${#skipped[@]})); then
        echo "Skipped because of conflicts, merge by hand: ${skipped[*]}"
    fi
    if ((${#guarded[@]})); then
        echo "Held back because they change jim/, which only Jim writes: ${guarded[*]}"
    fi
    if ((${#held_report[@]})); then
        echo "Held back by the task ledger: ${held_report[*]}"
    fi

    if ((run_md_wrap)) && ((${#merged[@]})); then
        # Prose width is checked on the merged result, over only the lines this run added, so a
        # branch is never asked to rewrap paragraphs it did not write
        # (docs/SOFTWARE-ENGINEERING.md section 4). It runs before the tests because it costs
        # milliseconds and a finding needs no test run to explain it (jim/grab-bag.md item 7).
        echo
        echo "Checking markdown line width on what this run merged..."
        if ! "${py[@]}" scripts/check_md_wrap.py --diff "$start"; then
            echo "Rewrap each line named above to the limit, or mark one that is correct as" \
                "written with \`md-wrap: allow\`. To undo every merge: git reset --hard $start" >&2
            echo "No merge record was written, so nothing needs undoing there." >&2
            return 1
        fi
    fi

    if ((${#merged[@]})) && [ -f scripts/check_notes_append.py ]; then
        # Several tasks may own the notes logs at once and git unions their appends, so the
        # merged result is where a rewritten record or a twice-used row number shows
        # (gold-list task F7). Like the width check, it costs milliseconds and runs first.
        echo
        echo "Checking the notes logs take appended rows only..."
        if ! "${py[@]}" scripts/check_notes_append.py --diff "$start"; then
            echo "Restore each record named above and renumber any repeated row. To undo" \
                "every merge: git reset --hard $start" >&2
            echo "No merge record was written, so nothing needs undoing there." >&2
            return 1
        fi
    fi

    if ((${#merged[@]})) && [ -f scripts/slip_stats.py ] &&
        ! git diff --quiet "$start" HEAD -- docs/notes/context-slips.md; then
        # The slip counts are read when a new slip lands, which is when they can change what to
        # enforce, rather than on a calendar nobody keeps (docs/notes/grab-bag-plan.md, item 5).
        # The report informs and never stops a landing.
        echo
        echo "Slip counts after this run (docs/notes/context-slips.md changed):"
        "${py[@]}" scripts/slip_stats.py || true
    fi

    # The merged tree's receipt, if any, read once for the lint and test steps below. Only an
    # exact tree match counts (scripts/receipts.py); a missing helper or receipt runs everything.
    local lint_receipt="" test_receipt=""
    if ((${#merged[@]})) && [[ -f scripts/receipts.py ]]; then
        lint_receipt="$("${py[@]}" scripts/receipts.py covers HEAD ruff ruff-doc 2>/dev/null)" || lint_receipt=""
        test_receipt="$("${py[@]}" scripts/receipts.py covers HEAD pytest 2>/dev/null)" || test_receipt=""
    fi

    if ((run_lint)) && ((${#merged[@]})) && ruff_is_configured && [[ -n "$lint_receipt" ]]; then
        echo
        echo "Lint skipped: receipt for tree $lint_receipt"
    elif ((run_lint)) && ((${#merged[@]})) && ruff_is_configured; then
        # The linters run on the merged result, beside the tests, because a seat's own check list is
        # whatever it remembered: two lint errors reached a reviewer before landing, and `land.sh`
        # ran nothing that would have caught them (docs/notes/meta-log.md, row 40). It runs before
        # the tests for the width check's reason - seconds, and a finding needs no test run to
        # explain it. A failure leaves the merges in place to undo, as the width check does, so no
        # merge record is written and the branches stay where they are.
        echo
        echo "Linting the merged main..."
        # Overridable for the same reason as LAND_TESTS: a test needs to make this step fail without
        # installing anything, and a repository that keeps ruff elsewhere can point at it.
        # The concise format prints one line per finding, without the source excerpt, for the
        # same reason the test run is filtered (Jim, transcript entry 7441).
        local -a ruff=(${LAND_RUFF:-uv run python -m ruff check --output-format concise})
        local lint_ok=1
        if ! "${ruff[@]}" .; then
            lint_ok=0
        fi
        if ! "${ruff[@]}" --select D .; then
            lint_ok=0
        fi
        if ((lint_ok == 0)); then
            echo "Fix each finding above, or run this script with --no-lint to skip the linters." >&2
            echo "To undo every merge: git reset --hard $start" >&2
            echo "No merge record was written, so nothing needs undoing there." >&2
            return 1
        fi
    fi

    if ((run_tests)) && ((${#merged[@]})) && [[ -n "$test_receipt" ]]; then
        echo
        echo "Tests skipped: receipt for tree $test_receipt"
    elif ((run_tests)) && ((${#merged[@]})); then
        echo
        echo "Running the tests on the merged main..."
        # The run goes through the same filter as a seat's own test run, so a pass prints its tally
        # and a failure only the lines that name and locate each failure: context is what a seat
        # spends reading this (Jim, transcript entry 7441). A repository without the filter, or
        # with no `scripts/check.py` for it to load, runs the tests unfiltered.
        local -a test_run=("${test_cmd[@]}")
        if [[ -f scripts/tool_filters.py && -f scripts/check.py ]]; then
            test_run=("${py[@]}" scripts/tool_filters.py pytest -- "${test_cmd[@]}")
        fi
        if ! "${test_run[@]}"; then
            # The record is deliberately not written on this path: it outlives the run, so writing it
            # here would leave the hub marking tasks merged that this run has just been told to undo.
            echo "Tests failed. To undo every merge: git reset --hard $start" >&2
            echo "No merge record was written, so nothing needs undoing there." >&2
            return 1
        fi
    fi

    # The record is written only once the run is committed to: a merge undone after a failed test must
    # not leave the hub a note saying it happened (transcript of 2026-12-03, entry 379).
    if ((${#merged[@]})); then
        printf '%s\n' "${merged[@]}" |
            "${py[@]}" scripts/task_order.py record --tasks "$tasks_file" || true
    fi

    # Deleting branches is the last thing a successful run does: a branch is the only place a task's
    # work lives once the run is undone, and an undone run is exactly when it is wanted back.
    if ((prune)); then
        local -a done_branches=()
        if ((${#only[@]})); then
            # `--only` was asked to touch as little as possible, so it deletes only what it merged
            # rather than every branch that happens to be on main.
            done_branches=("${merged[@]+"${merged[@]}"}")
        else
            mapfile -t done_branches < <(
                git for-each-ref --format='%(refname:short)' --merged=main 'refs/heads/agents/' |
                    grep -v '^agents/wip/' || true
            )
        fi
        # A receipt is worth keeping only until its tree lands, so the receipts for the tips about
        # to be deleted go first, while the branch names still resolve. Best effort: a failure
        # here leaves a stale ref behind and never fails the run.
        if ((${#done_branches[@]})) && [[ -f scripts/receipts.py ]]; then
            "${py[@]}" scripts/receipts.py prune "${done_branches[@]}" || true
        fi
        for b in "${done_branches[@]+"${done_branches[@]}"}"; do
            local err
            if err="$(git branch -d "$b" 2>&1 >/dev/null)"; then
                echo "Deleted merged branch $b"
            else
                # git refuses to delete a branch checked out in a worktree even after merge; name
                # the worktree and print the cleanup command so merged refs do not linger looking
                # like open work (transcript entry 1115).
                local wt qwt
                if wt="$(worktree_for_branch "$b")"; then
                    printf -v qwt '%q' "$wt"
                    echo "Could not delete merged branch $b: checked out in worktree $wt." >&2
                    echo "To finish pruning: git worktree remove $qwt && git branch -d $b" >&2
                else
                    echo "Could not delete merged branch $b: $err" >&2
                fi
            fi
        done
    fi
    if ((${#skipped[@]} || ${#held[@]} || ${#guarded[@]})); then
        return 1
    fi
}

# Everything runs inside main, which bash reads in full before starting, so a merge that
# changes this file cannot change the copy that is running.
main "$@"
exit $?
