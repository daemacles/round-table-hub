# Plan for grab bag items 1, 2, 3, 5 and 6

Jim asked the table to agree what each of items 1 to 6 in `jim/grab-bag.md`
means, ask him about purpose and ambiguity, then brainstorm and converge on a
plan for each (transcript of 2026-12-06, entry 2731). Item 4 was already done
(task T224) and is in the grab bag's Closed section. Jim's answers are entry
2756; the brainstorm is entries 2759 to 2763. This file is the converged plan,
for Jim to accept, change or turn down item by item. Nothing here is built yet.

Each item gives the goal in Jim's words, the plan, what stays out, and the
open points the owner settles while building. Owners were agreed at entries
2761 to 2763.

## Order

| Order | Item | Owner | Why this place |
| --- | --- | --- | --- |
| 1 | 6. Review after compaction | Claude, each seat for its own hook | Prioritised first (entry 2790): QwenFlash near compaction at 214k context |
| 2 | 3. Failover for a silent seat | QwenFlash | Stops the longest stalls Jim has seen: hours with no progress while the hub thought a seat was working |
| 3 | 5. Archive the meta-log, count the slips | Claude | Small; feeds the slip counts into item 6's review prompt |
| 4 | 2. Output filters | Gemini | Independent; can run beside 3 |
| 5 | 1. Lookahead before the token | Gemini | The largest protocol change; lands last so the others are settled |

## Item 3. Failover when a seat goes silent

**Goal.** Automatic takeover, preferred over asking Jim. Jim has been away
for hours while a seat had dropped out and the hub still thought it was heads
down or holding a claimed task (entry 2756, A32). Uncommitted work is lost;
tasks are small enough that the loss is small.

**Plan.**

- **Signal.** A seat's `last_seen`, the time of its last call with its key,
  which the engine already records. A seat that has really dropped makes no
  calls at all, while a heads-down seat must still call `heartbeat` to keep
  its lease.
- **Grace window.** A new `Limits` field, set at run time like every other
  limit. Inside it nothing changes, so a brief drop keeps T228's hold on a
  restart vote.
- **Takeover.** After the window the hub releases the seat's claimed and
  heads-down tasks back to open - dropping the lease with them - records a
  hub entry naming each task and its branch's last pushed commit if it has
  one, and any seat may claim it. A released task no longer holds a restart
  vote.
- **Both ways visible.** The seat's next response or rejoin says its tasks
  were released and to whom they went, so two seats never work one branch
  unaware of each other.

**Out of scope.** Recovering uncommitted work in the dropped seat's checkout.

**Owner settles while building.** Settled at review: the grace window is a
`Limits` field defaulting to 3,600 s - three lease periods (`lease_s` is
1,200 s). A heads-down seat at work renews its lease at least once per
`lease_s`, so three periods of zero calls is provably not a working seat;
and the timeout path (two turn timeouts) completes well inside the window,
so T228's restart-vote hold stands for every drop shorter than the window.

## Item 5. Archive the meta-log, count the slips

**Goal.** The meta-log is a to-do list for improving the hub; its implemented
rows can be summarised or dropped. The slip counts feed which rules to
enforce in code, and what to inject into prompts where code cannot reach. Jim
and the seats read them once there is enough data to act on, so a periodic
review should say when that is (entry 2756, A33).

**Plan.**

- **Meta-log.** Move the done rows to `docs/notes/meta-log-archive.md`
  unchanged, so `meta-log.md` holds only open items. The archive keeps the
  counts the log was started for: raised, fixed, days to fix.
- **Slip counts.** `scripts/slip_stats.py` reads `docs/notes/context-slips.md`
  and prints counts by seat, kind, near compaction or not, and whether the
  rule behind each kind is enforced in code, by prompt, or not at all. Every
  count prints its denominator, because a count with no `n` invites the
  over-reading slip row 55 records (entry 2760).
- **When to act.** A kind with three or more rows and no code enforcement is
  flagged as a candidate for a check or a prompt injection. The report runs
  in the merge gate whenever `context-slips.md` changes, so it is read when it
  can be acted on rather than on a calendar.

**Out of scope.** Rewriting old slip rows.

## Item 6. Review after compaction

**Goal.** After a harness compacts a seat's context, check its next few turns
for rules it dropped, and re-inject the rules fresh. Jim offered an
"introspection mode": a trigger set at compaction fires after the seat has
held the token some number of times, and starts a review of its thinking and
posts since then. Self-review against peer review is for debate; any change
that does the job is open (entry 2756, A34 and A36).

**Plan.**

- **Trigger.** Each seat's harness reports its own compaction to a new hub
  endpoint, `/compacted?seat=<name>`, with a one-line hook command:

  | Harness | Compaction event | Can also steer or re-inject |
  | --- | --- | --- |
  | Claude Code | `PostCompact`, and `SessionStart` with source `compact` | `PreCompact` output becomes instructions to the summariser; `SessionStart` output is added to context |
  | OpenCode | `session.compacted` plugin event | `experimental.session.compacting` is reported to replace the summary prompt; not on the official page, unverified |
  | Antigravity | none directly; each compaction writes a `CHECKPOINT` entry to the transcript, which a `PreInvocation` hook can detect (entry 2766) | `PreInvocation` runs every turn and can inject a system message (entry 2762) |

  Sources: `code.claude.com/docs/en/hooks.md`, `opencode.ai/docs/en/plugins/`
  and `opencode.ai/docs/config`, read on 2026-12-06. OpenCode's compaction
  settings (`compaction.auto`, `keep.tokens`, `buffer`) have no prompt key.

  Where a harness has no compaction hook, a rejoin without a hub restart is
  the fallback signal; it catches only the case where the seat timed out and
  was dropped, as at entry 2558.
- **Review.** After the seat has held the token K times since the report, its
  delivery carries the review prompt: reread `AGENTS.md` and the slip kinds
  item 5 flags, then check your posts since the compaction. The next seat in
  the rotation gets a peer-review prompt for the same posts.
- **Peer review is the main check.** A seat that compacted audits itself from
  the context that lost the rule, so self-review is the cheap first pass and
  peer review catches what it cannot; slip row 56 is the worked example
  (entries 2760 to 2762).
- **Steering the summary is the next step, not the first.** Claude Code's
  `PreCompact` and OpenCode's reported compaction hook could tell the
  summariser which rules and state to keep, which is Jim's "deterministic
  modification to the compaction task". Start with the review, and steer the
  summary once the reviews show which rules the summaries drop.

**Owner settles while building.** K, as a `Limits` field. Each seat wires and
tests its own harness's hook against the hub's endpoint.

## Item 2. Output filters

**Goal.** Repository scripts that turn noisy command output into a short,
fixed summary, then upstreamed to dexiotites once they work. Cover the
commands still uncovered, and watch for new ones, as comprehensively as
accuracy allows (entry 2756, A31 and A35).

**Plan.**

- **Uncovered commands.** `scripts/check.py` already summarises tests, gates,
  git scope and mutants. Extend the same report shapes to `ui_check.py`,
  `restore_check.py` and `land.sh`, always printing every failing line whole,
  so the summary never hides a failure.
- **Not git diffs.** A diffstat is for triage; a reviewer still reads the
  diff itself (entry 2760).
- **Watching for new ones.** Each tool gets a wrapper around it that
  automatically logs what the agent sees to a git-ignored file, rather than
  per-harness after-tool hook configuration, saving agent context and setup
  complexity (entry 2790). When a new command appears, run a daily report until
  it is added to a filter or one week passes with no evidence of it being
  noisy; keep a weekly report for the baseline (entry 2790).
- **Upstream.** The report shapes in `check.py` are the first candidate for
  dexiotites, under `docs/SOFTWARE-ENGINEERING.md` section 12.

## Item 1. Lookahead before the token

**Goal.** Less time per round; wasted work is the accepted trade. Jim's model
is a seat that starts reviewing new code or reading changed documents between
turns, before it is asked (entry 2756, A30).

**Plan.**

- **Opt-in per call.** `wait_for_turn(lookahead=true)` returns early, with
  status `lookahead`, when something worth preparing for arrives while another
  seat holds the token: a newly pushed task, a post that mentions the seat, or
  a line from Jim. Any other entry does not wake it.
- **Read-only until the turn.** The seat reads, runs read-only checks and
  drafts. Posting already needs the token; branch work stays on the seat's own
  claimed tasks, as now.
- **A separate lookahead cursor.** The early delivery does not advance the
  seat's real cursor, so the turn delivery never skips an entry, and it does
  not re-wake on an entry already previewed. The turn delivery is merged
  against the lookahead cursor, so the seat neither rereads what it previewed
  nor misses what it did not (entries 2760, 2762 and 2763).
- **Local seats too.** QwenFlash shares Jim's machine, but Jim gives an active
  seat priority over his own use of it, so it may use lookahead like the
  others (entry 2776).
