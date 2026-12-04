# ledger-guards: branch naming, checked pushed branches, and append-only owns

- Require task branches in `task_updates` to start with `agents/` so `fast-forward.sh` does not skip misnamed branches, while leaving `Engine.restore` replay (`trusted=True`) compatible with legacy transcripts.
- Wire `Hub` with `reconcile.pushed_branch_checker` (respecting `ROUNDTABLE_MERGE_REPO` and failing closed when the override is not a git repo) so marking a task `pushed` or retargeting a pushed branch fails unless `refs/heads/<branch>` exists with commits ahead of `main`.
- Add append-only `add_owns` to `task_updates` (refusing `owns` replacement, deduplicating paths, enforcing ownership/status/limit/active-overlap rules, rendering in entries, and surviving restore).
