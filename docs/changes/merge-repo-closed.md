# merge-repo-closed: the merge-lock override is named for what it does, and fails closed

For the README's restart section:

- `ROUNDTABLE_MERGE_REPO` names the repository whose `fast-forward.sh` merge lock the hub
  watches before accepting a restart proposal; unset, it is the folder the hub runs from.
  It replaces `ROUNDTABLE_REPO`, which promised more than it moved.
- Set to anything that is not a git repository, every restart proposal is refused with a
  message naming the variable, and the hub warns at startup. A typo can no longer remove
  the guard against restarting in the middle of a merge.
