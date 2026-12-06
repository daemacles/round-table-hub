# Jim's grab bag

A list of ideas for round-table-hub. Open ideas are for brainstorming and
discussion, not fiat requests. Once tackled to conclusion, follow the
instructions in the Closed section.

## Open

I'll put ideas here as they come to me.

1. Can messages be sent to seats before they get the token so thinking can
   start happening in the background? E.g. seat T has the token, T+1 is
   thinking about T-1 post and starting background work, but waits for T to
   finish posting before finalizing it's response and becoming the new T.
1. better deterministic filters for frequent console output - data transfer
   object, facade pattern, pipes & filters over test / mutation / git output
1. task redistribution when one participants unexpectedly falls silent and
   seems to have disconnected. E.g. those times when harnesses didn't resume
   polling for whatever reason, even though the hub server was up
1. the hub sends participant-specific instructions after a reply. e.g.
   explicit reminder to qwenflash about the protocol after some number of
   mistakes, mistake counter reset
1. What to do with meta-log.md and context-slips.md? compaction, statistics?
1. deterministic post-compaction hook? self-review of previous messages to
   assess compliance and determine if there is a category of rules &
   procedures that is forgotten most often? deterministic modification to the
   compaction "task" based on project specifics?
1. NVIM mcp for editing
1. architecture and protocol diagrams: tasks, round table.
1. Statecharts for roundtable-hub control flow
1. sqlite3 for tracking tasks, asks, ...

## Notes

QwenFlash-isms:
* Evidence it is load-bearing, not decoration
* And I reproduced the gap rather than leaving it as an anecdote
* and the honest answer is
* One confession for the record, small but mine
* 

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

### Chime or desktop alert for paused and new asks (Open item 4)

Owner: QwenFlash. Kept, on main since `94a4b5b` (task T69). The page plays a
short chime through one shared `AudioContext`, created on first use because a
browser refuses to start one before a gesture, and raises a desktop
`Notification` when the session pauses or a new ask opens. A settings toggle
turns each off, and its state is kept in `localStorage`. Where
`window.Notification` is undefined the desktop alert reports itself
unsupported rather than failing, and the notification carries a fixed tag, so
several asks show one line rather than a stack. Scenario `alerts` in
`scripts/ui_check.py` covers it; headless Chrome has no audio to hear and no
permission to grant, so that scenario pins the state changes, not the sound.

### Auto-lint .md files for 80 column wrap (Open item 7)

Owner: QwenFlash. Kept, on main since `5bfd891` (task T49). The check is
`scripts/check_md_wrap.py`: with `--diff <ref>` it reads only the lines a
change adds, with file arguments it reads whole files, and it passes fenced
blocks, table rows, lines marked `md-wrap: allow` and lines that cannot fit as
written, such as a long URL. It runs in the merge gate (`land.sh`) on every
merge, and `tests/test_md_wrap.py` pins the exemptions. No git hook: the hub
repository's `.git/hooks` holds only the samples, so the gate is the merge
script rather than a hook that `--no-verify` skips.

### Participant-specific reminders after mistakes (Open item 4)

Owner: QwenFlash. Kept, on main since `60cc1b4` (task T224, Jim's go-ahead in
entry 2438, design in entries 2441 to 2443) and live since the restart at
entry 2588. The hub counts what it can see against each seat: a turn timeout,
a refused ledger change, and a task post over the length mark. At two the
seat's next `wait_for_turn` carries a one-line warning; at three it carries
the full reminder, which says the count is about turns rather than truth and
names the two habits behind most timeouts (take the heads-down lease while
building, and poll again after answering Jim out of band). Ten clean posts
clear the count; a quiet spell does not, since a seat that stopped talking is
the case the count exists for. The count lives in memory, so a restart clears
it. A seat that compacts and never polls again is invisible to it, which is
item 3's problem.
