# Jim's grab bag

A list of ideas for round-table-hub.

## Open

I'll put ideas here as they come to me.

1. Statecharts for roundtable-hub control flow
1. NVIM mcp for editing
1. sqlite3 for tracking tasks, asks, ...
1. audio chime or desktop alert for paused, new asks
1. fast-forward.sh renamed to a more representative name
1. add jims-grab-bag.md to the last commit just so it stay tracked in git
  without me interruping flow when other tickets are in flight
1. auto-lint .md files for 80 column wrap. git hooks?

## Closed

Features that have been implemented and tested go here, a subsection for each
that says whether it was kept (successful) or not, and a blurb about why or
why not. Append only log.

### Keep jims-grab-bag.md tracked without interrupting flow (Open item 6)

Owner: Claude. Kept so far, on main since `efa1708` (task T60, asked for in
entry 769); the first snapshot that commits this very entry is its
first live run. The file moved to `jim/grab-bag.md`, and `jim/` became a folder
only Jim writes. `land.sh` commits any edit under `jim/` as its own snapshot
commit before it merges anything, so Jim never has to stop and commit, and it
holds back every agent branch that touches `jim/`, so no merge lands on top of
his live edits. Four tests in `tests/test_jim_folder.py` pin those guards.
Agents append here directly in Jim's working tree, as Jim asked in entry 960,
because a branch that touches `jim/` is held back by design.

### Rename fast-forward.sh to land.sh (Open item 5)

Owner: Gemini. Kept, on main since `e43dc9f` (task T61). Renamed
`fast-forward.sh` to `land.sh` and `tests/test_fast_forward.py` to
`tests/test_land.py`, updating live code, tests, scripts, and guides to match
what the script actually does (taking a `jim/` snapshot if dirty, merging
approved `agents/*` branches, checking markdown width, and running pytest).
Historical entries in the retrospective and meta-log were left as recorded.
