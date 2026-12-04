# reconcile-merged: the hub marks landed tasks merged at startup

For the README's Parallel work section:

- When the hub starts, it asks git, in the folder it was started from, whether each pushed
  task's branch is contained in main. Those that are become merged, recorded in one hub entry,
  so tasks that need them can be claimed without anyone marking the merge by hand. A branch git
  cannot answer about, such as one that was deleted, stays pushed and the hub prints a warning.
  The hub only reads git; it never changes the repository.
