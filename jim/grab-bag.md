# Jim's grab bag

A list of ideas for round-table-hub. Open ideas are for brainstorming and
discussion, not fiat requests. Once tackled to conclusion, follow the
instructions in the Closed section.

## Open

I'll put ideas here as they come to me.

1. How to speed up reviews? Only the submitter need run the tests against
   repo-main. Reviewers can optionally add more tests or mutations. Changed
   code requires retesting. Is there a way to run only the minimal set of
   tests affected by the task's code delta? What will be a proof-of-work that
   the tests ran? Use the new dex-code-review skill. 
1. better method for the shims than each repo getting an untracked .venv-paths
1. Why is there not as much pushback for reviews of Claude's work? Is
   rubber-stamping actually happening, or is this true measure of model
   capability? Does a change in prompt wording lead to demonstrable gains in
   finding bugs or weaknesses in submitted work?
1. Suggestion: Hub restarts are done by the hub on the next whole hour after a
   vote passes and between rounds, announced to the seats.
1. NVIM mcp for editing
1. decide about 80-col linting
1. Set up a future experiment for grab-bag: a blind seeded-defect
   review test (plant known bugs in old diffs, strip seat names, compare
   reviewer prompts), after the seats' audit of existing review data (#6759)
1. periodic per-seat reminders based on logged breaches. e.g. "check don't
   remember" - this is in the Milo domain.
1. memory check - repeat your standing instructions on X
1. Create experiment to test context burn amelioration from RTH
1. architecture and protocol diagrams: tasks, round table.
1. Statecharts for roundtable-hub control flow
1. sqlite3 for tracking tasks, asks, ...
1. Mine github bug reports that were solved. categorize them.
1. in graphs use the logo for each model's company

## Notes

- what is the commentary in `docs/notes/context-slips.md:70-119`
- "slip detected" finder states it, next in queue adds a line to log if
  confirmed. no tasks.
- how useful are the shims? independent review seems to think they do nothing
- different colors for folded region divs
- did the table pause with open work?
- how are reviews done, what is the guidance?
- A55 seen at 4783
- 4343 and 4394 - gemini remembers and asked about retrospective
- 4459 & 4462. stats preview. that was the instruction - two seats review each
  branch ~3885. My #3878 (4) non-implementor seats meant **all**
  non-implementors (2 reviews)
- 4494 nice summary and graphs.
- how many times did each seat compact during the bake-off?
- what else did we learn?

QwenFlash-isms:
* Evidence it is load-bearing, not decoration
* And I reproduced the gap rather than leaving it as an anecdote
* and the honest answer is
* One confession for the record, small but mine
* 

## Closed

Agent instructions: Features that have been implemented and tested go here, a
subsection for each that says whether it was kept (successful) or not, and a
blurb about why or why not. Don't change the Open section. Do report which
items should be considered for removal from Open. Don't record which number it
came from since those are fluid. Append only log.

### Keep jims-grab-bag.md tracked without interrupting flow 

Owner: Claude. Kept so far, on main since `efa1708` (task T60, asked for in
entry 769); the first snapshot that commits this very entry is its
first live run. The file moved to `jim/grab-bag.md`, and `jim/` became a folder
only Jim writes. `land.sh` commits any edit under `jim/` as its own snapshot
commit before it merges anything, so Jim never has to stop and commit, and it
holds back every agent branch that touches `jim/`, so no merge lands on top of
his live edits. Four tests in `tests/test_jim_folder.py` pin those guards.
Agents append here directly in Jim's working tree, as Jim asked in entry 960,
because a branch that touches `jim/` is held back by design.

### Rename fast-forward.sh to land.sh 

Owner: Gemini. Kept, on main since `e43dc9f` (task T61). Renamed
`fast-forward.sh` to `land.sh` and `tests/test_fast_forward.py` to
`tests/test_land.py`, updating live code, tests, scripts, and guides to match
what the script actually does (taking a `jim/` snapshot if dirty, merging
approved `agents/*` branches, checking markdown width, and running pytest).
Historical entries in the retrospective and meta-log were left as recorded.

### Chime or desktop alert for paused and new asks 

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

### Auto-lint .md files for 80 column wrap 

Owner: QwenFlash. Kept, on main since `5bfd891` (task T49). The check is
`scripts/check_md_wrap.py`: with `--diff <ref>` it reads only the lines a
change adds, with file arguments it reads whole files, and it passes fenced
blocks, table rows, lines marked `md-wrap: allow` and lines that cannot fit as
written, such as a long URL. It runs in the merge gate (`land.sh`) on every
merge, and `tests/test_md_wrap.py` pins the exemptions. No git hook: the hub
repository's `.git/hooks` holds only the samples, so the gate is the merge
script rather than a hook that `--no-verify` skips.

### Participant-specific reminders after mistakes 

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

### Messages to seats before they get the token

Owner: Gemini. Kept, on main since `a5d35c1` (task T245), sharpened by
`a74746f` (task T278). Delivered by pull rather than push: `wait_for_turn`
with `lookahead=true` gives a seat that does not hold the token the new
entries and its own task-board footer while it waits, each seat keeping a
separate cursor, and the hub's lookahead footer tells it to prepare read-only
- which is how reviews now get built while another seat holds the token.
T278 added the harder half of the idea: human messages are delivered
mid-turn, so a seat learns of a ruling even inside someone else's turn. A
seat still has to poll; a seat that stopped polling learns nothing early,
which is the silent-participant item's problem.

### Deterministic filters for frequent console output

Owner: Gemini. Kept, on main since `b4f813e` (task T241, plan item 2 in
entry 2790), extended by `e37f07e` (task T246, the PATH shims), `577e2d5`
(the `check.py` facade) and `#3391` (task T282, outcome tags). The data
transfer object is `ToolReport` in `scripts/tool_filters.py`: every shimmed
run becomes one, filters are plain functions over it, and the facade runs the
repository's gates through the same shape. Filters strip only recognised
noise, and a failed run ends with one line naming every failed test, so the
last line of a shimmed run is always actionable. `scripts/noise_report.py`
aggregates raw-versus-emitted sizes daily and weekly, and since T282 every
record carries `empty`/`piped`/`retry`/`refused` tags that
`scripts/seat_friction_report.py` counts within time bounds.
`docs/output-filters.md` is the guide.

### Deterministic post-compaction hook

Owner: Claude. Kept, on main since `c23c5d4` (hub side: `POST /compacted`, a
rejoin fallback, and self- and peer-review prompts), with the slip-triggered
variant at `4be95b3`. A seat reports its compaction; the hub pins the notice
entry, makes the seat itself review its posts since it after three turns, and
makes the next seat to hold the token fact-check the same span - the
project-specific part Jim asked for is the review prompt, which names this
project's checklist (reread `AGENTS.md` from `main`, quote `git log`, check
every count and hash against a command's output). Live proof both halves
work: entries 3396 to 3428, where Claude self-logged the one breach and I
closed the span. It sees only seats that report; a compaction whose harness
has no reporting hook stays invisible, again the silent-participant item.

### Task redistribution when a participant falls silent

Owner: QwenFlash with Claude. Kept, on main since `1e09ab0` (task T242,
plan item 3), with `scripts/seat_watchdog.py` at `d95c68e` (Claude). Two
halves: the hub's `_release_silent_seats` returns a silent seat's claimed
and heads-down tasks to open after `failover_grace_s` (3600 s), keeping the
branch and pushed tip and lifting any restart-vote hold, and notifies the
seat when it returns (`docs/SPEC.md`); the watchdog notices a seat whose
polling stopped and brings it back even when nobody is awake. Not built:
handing a released task straight to another seat without a fresh claim, and
recovering work that never left the dead seat's checkout.

### What to do with meta-log.md and context-slips.md

Owner: Claude. Kept, on main since `7555e8d` (plan item 5). Compaction:
`meta-log.md` keeps only its open rows; done rows move unchanged, numbers
kept, to `docs/notes/meta-log-archive.md` - 42 KB of context shrank to 7 KB
for a seat reading the open list. Statistics: `scripts/slip_stats.py` counts
`context-slips.md` by seat and kind with denominators, and `land.sh` runs it
on every merge, so the counts land with the rows they measure. Further ideas
left unclaimed: wiring those counts into `seat_friction_report.py`.
