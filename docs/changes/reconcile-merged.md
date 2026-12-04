# reconcile-merged: the hub marks landed tasks merged at startup

For the README's Parallel work section:

- When the hub starts, each pushed task becomes merged if `merged.json`, the record
  `fast-forward.sh` keeps beside `tasks.json` of every task it has landed, lists it, or if git,
  asked in the folder the hub was started from, shows its branch contained in main. The record
  still works after `--prune` deletes merged branches; git covers merges made by hand. The
  changes are recorded in one hub entry, so tasks that need them can be claimed without anyone
  marking the merge by hand.
- A pushed task neither source vouches for, whose branch git cannot answer about, stays pushed
  and the hub prints a warning. The hub only reads git and the record; it changes neither.
