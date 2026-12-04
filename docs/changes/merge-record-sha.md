# Record which commit each merge landed

The merge record beside the ledger named tasks only, so after `--prune` deleted a branch the hub
had one thing left to believe: a line saying a task merged, with nothing checkable about it. A
record left behind by a merge that was later undone looked exactly like a true one
(`docs/changes/reconcile-stale-record.md` gave the hub a way to distrust it when git can still see
the branch; this gives it a way to check when git cannot).

- `fast-forward.sh` now writes `{"id": "T10", "sha": "<full commit>"}`, taking the commit from the
  branch just before `--prune` deletes it. That is the last moment the run can say what landed.
- The reader accepts both shapes. Entries written by an older run stay bare ids and still work, and
  an id recorded without a commit gains one on a later run rather than staying unexplained.
- An entry that is neither shape is dropped with a warning. The old reader stringified whatever it
  found, so an object became the text `{'id': 'T1', ...}`, a name matching no task, and the task
  silently stopped being marked merged.
- With a commit recorded, a pruned branch is checked rather than trusted: the hub asks git whether
  that commit is on `main`, and a record naming a commit `main` lacks leaves the task pushed.
