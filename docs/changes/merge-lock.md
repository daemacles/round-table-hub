# T11: let more than one agent run the merge script

For the README, operator section:

- Only one `fast-forward.sh` runs at a time. The run holds an exclusive `flock` on
  `.git/merge.lock` for its whole life; a second one prints "Another merge is running" and exits 75
  instead of interleaving merges. A dry run takes no lock, so you can read the plan while someone
  else is merging.
- `main` is re-checked before every merge. If it moved between planning and merging — a hand merge, or
  a rival that started before the lock existed — the run stops and says so rather than landing
  branches onto a base it never looked at.
- `FAST_FORWARD_AFTER_PLAN` is a test seam: a command run between planning and merging, used by the
  tests to move `main` the way a rival would.
