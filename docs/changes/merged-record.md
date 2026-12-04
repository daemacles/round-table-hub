# T9: keep a record of what a merge landed

For the README, operator section:

- After a successful merge, `fast-forward.sh` writes `merged.json` beside `transcripts/tasks.json`,
  in the form `{"merged": ["T1", "T4"]}`. It only ever grows, and it is written through a temp file
  and a rename. The hub reads it when it starts (`src/roundtable/reconcile.py`), which is the half
  that still works after `--prune` has deleted the branches a git check would have needed.
- The message after a merge now leads with the restart, since that is what happens every time:
  "restart the hub and it will mark them merged". The `task_updates=[...]` line is offered as the
  fallback for a run with no restart coming.
- `scripts/task_order.py` grew a `record` command, so the file is written by the same Python that
  decides what landed, and a record that cannot be read is replaced with a note rather than
  silently kept.
