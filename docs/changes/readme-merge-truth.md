# readme-merge-truth: the Development section says what the tools do now

For the README's Development section:

- Timings updated after T26: the parallel suite is about 11 s, the serial one about 70 s.
- The `fast-forward.sh` paragraph now says the merges are `git merge --ff` — merge commits
  through a moved main are the normal path, the name only describes the clean case — and that a
  run in a clone prints the lock-respecting landing command for origin, the behavior T27 added.
