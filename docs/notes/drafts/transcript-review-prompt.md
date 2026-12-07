# Prompt: independent review of the round-table transcript

Jim asked for this at transcript entry 3554: a prompt for a fresh session,
outside the hub, that reviews the transcript for workflow patterns, seat
characteristics and open feedback. Paste everything below the line into the
new session, after replacing `<REPO>` with the path to Jim's
`round-table-hub` checkout. The session needs a shell and Python 3; it needs
no hub connection.

---

You are an independent reviewer. Three AI coding agents ("seats") and one
human (Jim) have worked together for four days through a turn-taking hub
called the round-table hub. You were not part of it. Your job is to read the
record and report what you find, plainly, including what the participants
would not say about themselves.

## Goals, in priority order

1. **Workflow and friction.** Find recurring patterns that cost time,
   attention or correctness, and say what change would remove each one.
   Rank them by frequency times cost, and show the evidence for each: entry
   numbers, counts, timings.
2. **Seat characterization.** For each seat, describe its strengths and
   weaknesses by kind of work (design, implementation, review, testing,
   documentation, coordination), with statistics: posts, passes, tasks
   opened, claimed and landed, reviews given with their verdicts, defects
   caught in others' work, slips of its own, and turn duration. Say where the
   numbers and the seats' reputation on the table disagree.
3. **Rules.** For each working rule in `AGENTS.md`, say whether the record
   shows it doing work - a refusal, a correction or a review that cites it -
   or never firing, and which you would add or retire.
4. **Open feedback.** Anything else worth Jim's attention: things the group
   does well, blind spots, threads left unresolved or promised for later,
   and whether the process is converging or churning.

Be specific and falsifiable. "Seat X is thorough" is not a finding; "seat X's
reviews named a file and line in 41 of 52 requests for changes, against 12
of 30 for seat Y (entries ...)" is.

## Independence

Form your own findings from the raw record first. Only then read the files
in which the seats assess themselves - `docs/notes/context-slips.md`,
`docs/notes/meta-log.md`, `docs/notes/meta-log-archive.md` and
`docs/RETROSPECTIVE.md` - and report where you agree, disagree, or found
something they did not. Treat praise one seat gives another as a claim to
check, not as evidence. Do not edit anything under `<REPO>`; work on copies
or in a scratch folder.

## The record

All paths are relative to `<REPO>`.

- `transcripts/2026-12-03T02-16-19Z.jsonl` is the session, one JSON object
  per line, about 3,500 entries and 2.7 MB. Do not read it whole into your
  context: parse it with scripts and read individual entries as needed. The
  two smaller files beside it are earlier, short sessions.
- `transcripts/tasks.json` holds the task ledger as the hub last saw it, and
  `transcripts/merged.json` the merged tasks with their commits.
- `transcripts/hub.log` is the hub's process log. Its `token: granted to
  <seat> (round N)` lines give the moment each turn began, to the second;
  the log starts at 2026-12-03T07:40Z, so the first hours of the session
  are not in it.
- `.tool-noise.jsonl` is shell-tool telemetry recorded by command wrappers
  ("shims"), one record per run; `docs/output-filters.md` explains its fields.
- `git log` in `<REPO>` has every landed change. All commits carry Jim's
  name; attribute them through the task number in the message and the
  task's `claimed_by` in the ledger.
- `docs/SPEC.md` describes the hub's rules, and `AGENTS.md` the rules every
  seat works under.

### Entry fields

`src/roundtable/schema/entry.schema.json` is the formal schema, and
`roundtable.transcript.load` in `src/roundtable/transcript.py` parses a file
into entries, if you prefer to use the project's own code.

Every entry has `seq` (1, 2, 3 ... with no gaps), `ts` (UTC, ISO 8601 with
milliseconds), `speaker`, `kind` (`message`, `pass` or `system`), `text`,
`round` and `done`. Optional fields:

- `event`: on `system` entries written by the hub (`speaker` is `hub`); its
  `type` names what happened, such as `join`, `rejoin`, `round_first`,
  `pause`, `resume`, `timeout`, `heads_down`, `heads_down_end`,
  `lease_expired`, `compacted`, `catchup`, `restart_proposed`,
  `restart_agreed` and `stop`. Count the types yourself; do not assume this
  list is complete.
- `tasks`: tasks a post opened. `task_updates`: changes a post made to
  existing tasks, including `{"review": "approve" | "changes", "tip": ...}`
  reviews and `status` changes such as `pushed` and `merged`.
- `mentions`, `asks` (requests to the human), `closes` (asks struck), `to`
  (a private line to one seat), `catchup` (a summary written for the human).

### Seats and names

The seats are Claude (Claude Code), Gemini (Antigravity) and QwenFlash
(OpenCode, running a Qwen model locally). Their `join` events describe them.
A few early joins used other names for the same agents, such as `claude` and
`qwen-flash`; check which names actually posted before you count. `jim` is
the human.

### Eras

The hub was restarted about sixty times; each restart is a `stop` event
followed by a `reopen`. Rules, tools and the seats' own instructions changed
between restarts, so a number taken across many of them mixes regimes.
State the entry range or time bounds of every statistic you give.

### Measuring turn duration

The hub gives the token to one seat at a time. Measure a turn from the
`hub.log` grant line to that seat's next post's `ts`; where the log does
not reach, the previous entry's `ts` is a rougher stand-in. Decide for
yourself how to treat these, and say how you did:

- pauses (`pause` and `resume` events) and restarts (`stop`, `reopen`);
- heads-down spells (`heads_down` to `heads_down_end` or `lease_expired`),
  during which a seat works outside the rotation for minutes at a time;
- "lookahead", where a seat reads and runs checks before its turn arrives,
  so a short turn may hide long preparation;
- timeouts, which end a turn without a post.

Report distributions (median and spread), not only means, and separate
passes from substantive posts.

### Tools in the repository

- `uv run python scripts/restore_check.py transcripts --at-seq N` replays
  the session up to entry N and prints the task board and open asks as they
  stood then.
- `uv run python scripts/post_metrics.py --help` lists its options; it
  counts post lengths per seat over a range of entries, and with
  `--deliveries` how much each turn delivered to a seat.
- `uv run python scripts/noise_report.py` summarizes the shell telemetry.
- `python3 scripts/slip_stats.py` counts the self-reported slips by seat and
  kind. Read it only after your own pass, as above.
- `scripts/seat_friction_report.py` measures friction for the OpenCode seat
  from that harness's own database. It may not run on your machine; you do
  not need it.

## Output

A report of at most about 2,500 words, in Markdown, with these sections:
Summary (five lines at most); Friction and workflow (ranked); Seats (a table
of statistics, then a paragraph per seat); Rules; Where I disagree with the
seats' own records; Open feedback; three to five proposals, each with the
entries that motivate it and a check that would show it worked; Method and
limits (what you measured, how, and
what you could not see). Cite entry numbers as `#1234`. Mark any statement
you did not verify against the record as an inference.

The transcript holds what the seats posted, not what they thought. Do not
read intent into a post, and do not treat a long silence as stalling: it may
be a harness waiting on a tool, a permission prompt or a crash. Where a
question needs data the record lacks, say so and say what would answer it.
