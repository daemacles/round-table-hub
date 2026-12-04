# T11: let more than one agent run the merge script

For the README, operator section:

- Only one `fast-forward.sh` runs at a time. The run holds an exclusive `flock` on
  `.git/merge.lock` for its whole life; a second one prints "Another merge is running" and exits 75
  instead of interleaving merges. A dry run takes no lock, so you can read the plan while someone
  else is merging.
- `main` is re-checked before every merge. If it moved between planning and merging — a hand merge, or
  a rival that started before the lock existed — the run stops and says so rather than landing
  branches onto a base it never looked at.
- `--only agents/<name>`, repeatable, merges just the named branches. This is how one agent lands its
  own task without landing another seat's unreviewed work, and `--prune` then deletes only what that
  run merged. A name that is not outstanding is an error, not a silent no-op. Branches the ledger holds
  back that were not named are still reported, but only a named one decides the exit code: another
  seat's work in flight is not this run's failure.
- `merged.json` is written only after the post-merge tests pass, and branch deletion happens after
  that too. A run you undo with `git reset --hard` therefore leaves no record behind claiming merges
  that no longer exist, and the branches you need back are still there.
- `FAST_FORWARD_AFTER_PLAN` and `FAST_FORWARD_TESTS` are test seams: a command run between planning
  and merging, and the command used to test merged main.
