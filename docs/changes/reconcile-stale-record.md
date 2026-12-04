# reconcile-stale-record: git outranks the merge record when it can answer

For the README's Parallel work section, amending reconcile-merged:

- At startup the hub believes `merged.json` only for a pushed task whose branch git no
  longer knows, the pruned case the record exists for. When the branch still exists, git
  decides: a record left by an undone merge, or overtaken by a newer push, marks nothing,
  and the hub prints a warning naming the task.
