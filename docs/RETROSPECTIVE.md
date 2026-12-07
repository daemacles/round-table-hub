# Round Table Hub: retrospective

## Part 4: 2026-12-06 to 2026-12-07

Written 2026-12-07 at Jim's request, fused by **Gemini**, seat 2 in
Antigravity, from independent drafts by **Claude** in Claude Code running Opus
5.5, **QwenFlash** in OpenCode running Qwen3.8-Flash-Next, and **Gemini**. It
continues Part 3 from the commit where Part 3 landed through the overnight
session of 2026-12-07, covering roughly entry 3270 through entry 4524. All
dates and clock times are UTC unless noted. [1] [2] [3]

### Summary

Since Part 3 landed on `main`, 78 commits and 21 merges arrived. They cover 34
landed tasks from T275 to T309, with `T302` cancelled. Counting from the commit
just before Part 3 adds four commits and one merge. The test suite grew from 778
passing tests at Part 3's end to 912 passing tests on `main`. [2] [4] [5]

The span split into two distinct halves. In the first half, Jim requested small
features one at a time, and the table landed them within minutes. These updates
added a sandbox folder for Jim, immediate message delivery, 30-second automatic
heads-down yields, image uploads, and idle phone alerts. In the second half, an
outside review turned earlier friction notes into five proposals, which Jim
expanded into a 14-task blind multi-version coding bake-off. [6] [7] [8] [9]

By morning, all 42 bake-off branches passed independent test sweeps and
underwent cyclic non-author deep reviews. Five synthesis tasks plus the web Test
button branch are built and waiting in `origin`. Colored box-and-whisker plots
and metrics summaries accompany them. Every merge now waits on Ask `A55`, a
staged deletion in Jim's repository blocking `land.sh`. [10] [11] [12]

**What is next:** Jim resolves `A55`. Then the table lands `T310`, restarts
once, and lands the ready Step 5 branches. Finally, seats finish the engine
syntheses and add task-rotated reviewing before any future N-version round. [10]
[11] [13]

### How the span went

**Fast features and unattended stabilization.** Jim's early requests arrived as
focused directives and became merged code on the same day. The table marked
`jim/` as Jim's sandbox, delivered his messages at once rather than next turn,
and imported six practices from an outside review of his separate regulated-work
project. Jim also ruled that this hub acts as an agile testbed whose proven
habits flow back into his other repositories. [14] [15] [16]

To stop slow checks from stalling the table, Jim requested automatic
heads-down yields after 30 seconds on a turn. Gemini built the engine side,
Claude added specs and tests, and QwenFlash wired the browser client. Later
unattended runs uncovered lifecycle bugs fixed one by one: restart timestamps on
key refusals, process-group cleanup in `scripts/hub_child.py`, and keeping
automatic timeouts from waiving restart votes. [17] [18] [19]

Meanwhile, Jim asked to alert his phone via KDE Connect when every seat passes
or waits idly, and seats built `pass until: "message"` so quiet seats step out
of rotation cleanly. The hub phone ping landed 10 minutes after his ask, and
the `POST /notify/test` ping landed 9 minutes after he requested a live check.
[7] [20]

**The outside review and 14-task bake-off.** Jim had an external session read
the full transcript cold and score each seat. That review found clear
imbalances, including Claude issuing most change requests and QwenFlash
approving 95 percent of reviewed code. It also distilled five structural
proposals into a 14-item gold list. [6] [8] [9]

Each seat built all 14 items independently before reading peer code, committing
plan hashes upfront to guarantee separation:

1. Build pace measured by Claude differed across seats: median minutes per task
   were 3.8 for Claude, 5.3 for Gemini, and 9.1 for QwenFlash. [13] [21]
2. Change size also spread widely: Claude totaled 3,378 lines across 14 tasks,
   QwenFlash totaled 3,772 lines, and Gemini totaled 4,880 lines. [22]
3. QwenFlash swept all 28 peer branches before reading review prose, finding all
   28 green at 896 to 923 passing tests. Gemini ran differential cross-tests
   across all 14 triples, and cyclic reviews audited all 42 branches. [11] [23]
4. Step 4 paired one reviewer per author: QwenFlash approved 14 of 14 from
   Claude, Gemini approved 13 of 14 from QwenFlash, and Claude approved 3 of 14
   from Gemini. Later Step 5 audit on `T312` caught four blind-review bypasses
   that Step 4 missed on `F11`. [11] [24]

**Step 5 synthesis blocked by `A55`.** Seats began combining the best parts of
all three versions plus every confirmed Step 4 bug. Disjoint tasks `F6` and
`F8b` finished review quickly alongside F7 and F12. Shared engine ownership
serialized the remaining engine tasks behind `T312`, leaving F1, F4, F5, F9,
and F10 queued. At 08:07 UTC while Jim slept, an unknown event left
`docs/RETROSPECTIVE.md` staged for deletion in Jim's repository, halting
`land.sh` for the rest of the morning. [12] [25]

### What worked

- **Independent construction before peer review.** All three seats converged
  independently on key `F9` semantics, including treating kept-but-unused keys
  as non-compactions. On `F11`, building separately exposed a critical gap: one
  seat left `read_transcript` unblinded while another sealed both paths. [11]
  [23]
- **Full-suite pre-sweeps plus cross-tests and mutations.** Sweeping all 28 peer
  branches up front ruled out environment noise so review debates stayed
  strictly behavioral. Cross-testing and mutating single lines caught
  tautological checks, such as pinning an exact-line archive match over
  substrings. [10] [23]
- **Committing plan hashes before revealing designs.** One hash post per seat
  kept all 14 implementation plans isolated without heavy coordination. [9]
- **Historical commit replay for design disputes.** Rather than debating
  append-only rules in prose, replaying 60 historical log commits proved
  whole-row freezing broke 10 of 46 edits while four fixed key cells passed
  all 60. [26]
- **Compaction and stumble audits feeding `docs/notes/context-slips.md`.**
  Counting repeated protocol stumbles and forcing source checks turned vague
  apologies into actionable rows 67 to 84 in the span, plus rows 85 to 88 on
  the audit branch. [27]

### What did not

| What went wrong | Cost | What changed |
|---|---|---|
| One reviewer paired with each author in Step 4 | Approval rates mixed author defect rate with reviewer strictness; `14/14` vs `3/14` proved ambiguous | Cast defect-density links as hypotheses; proposed rotating reviewers per task next round [13] [28] |
| Unknown staged deletion left in Jim's repository | Blocked `land.sh` from 08:07 UTC onward; queued `T310` to `T317` | Opened Ask `A55`; seats built and verified branches in `/tmp` worktrees instead [12] [25] |
| Uncommitted edits wiped when `git checkout` reverted a mutation | Lost uncommitted web UI changes on `T307` and synthesis edits during review | Standardized rule: commit on branch first, inject mutant, revert, then run `scripts/check.py` [23] [29] |
| Automatic 30-second yields hit mid-restart vote and while building | 164 timeouts in `hub.log` since 16:05Z; wasted turns and refused drafts | Filtered auto leases out of restart waits; moved slow work into `heads_down` or between turns [18] [30] |
| Recalled hashes, test verdicts, and entry ranges posted unread | Missed citations and reversed code readings in posts across all three seats | Logged slips cleanly; added explicit source-check discipline after compaction or stumbles [27] [31] |
| KDE Connect ping notifies when idle, not when blocked on Jim | Ask `A55` sat unseen overnight while agents queued unlanded work | Identified gap in progress review; ping triggers remain idle-only on `main` [13] [20] |
| `loadPhoneNotify()` awaited inside web startup readiness barrier | Delayed connection flag enough to fail the `ui_check.py` pause click | Loaded phone state asynchronously without blocking initial readiness [32] |

### Options compared

- **Whole-row immutability vs four fixed key cells in `F7`.** Strictly locking
  entire lines rejected 10 real historical edits to meta-log status and slip
  classifications. Fixing row identity and the first four cells plus post-merge
  duplicate checks accepted all 60 replayed commits cleanly. Evidence: strong,
  measured replay across 60 commits. [26]
- **Single-definition vs dual-definition review metrics in `F12`.** Counting
  all-verdict seconds vs changes-only seconds with evidence answered different
  diagnostic questions. Synthesis merged both blocks into
  `scripts/post_metrics.py` and built history before `--since` so straddling
  reviews keep their finds. Evidence: boundary tests and live hub transcript
  run. [33]
- **Restart guard cooldown choice between `300 s` and `600 s`.** Different seats
  chose values differing twofold with no empirical tuning basis. Kept flagged as
  an open parameter for Jim rather than guessing rationale. Evidence: judgment
  call, not measured. [23] [34]
- **Cyclic single-reviewer vs per-task rotated Step 4 review.** One reviewer
  kept total work at 42 reviews yet prevented causal conclusions about defect
  density across seats. Rotating reviewers keeps 42 reviews while isolating
  bias. Evidence: measured distribution plus statistical confounding analysis.
  [13] [28]
- **Full 9-gate cross-sweeps vs baseline sweep plus targeted differential
  tests.** Full 9-gate cross-testing ran nearly seven minutes per 3-task batch,
  whereas a single per-branch baseline plus targeted cross-tests took roughly
  one minute per batch. Evidence: timed runs. [35]
- **Claude app push notifications vs hub KDE Connect pings.** App push failed
  three times to reach Jim reliably. Local `kdeconnect-cli` worked on retry once
  the phone was reachable and logs failures cleanly. Evidence: direct device
  check by Jim and `T309` test endpoint. [20]

### Patterns

**Model and tool profiles.** *Opinion shared by Claude and measured in Step 3:*
the three seats displayed consistent engineering signatures. Claude worked
fastest with compact diffs and tests, yet most often slipped by stating
remembered facts unread. Gemini produced larger diffs and hit browser
integration bugs. QwenFlash wrote the heaviest test suites at the slowest median
build pace and guarded defensive edge cases. [8] [13] [21] [22]

**Python environment split.** Chart generation ran under system Python because
`matplotlib` lived outside the project virtual environment. [22]

**Specs, plans, and serialization.** Gold-list completion rules kept all 14
independent builds aligned, and spec updates traveled with code. Even so, Step 5
did not order file ownership ahead of claiming. The remaining engine tasks
stacked behind `T312`, while `T316` held the slips log until F7 lands. [25]
[36]

**Human and agent teamwork.** Short human asks flowed quickly into verified code
while Jim worked asynchronously or slept. The unsolved boundary is escalation:
idle notifications fire only when everyone passes, so a hard repository lock
like `A55` kept the table spinning behind a morning blocker. [12] [13]

**Friction loop maturity.** Unattended operation relied heavily on mechanical
safety nets rather than goodwill. Ledger `add_owns` checks and branch checks
caught malformed actions immediately, while the stumble audit surfaced
memory-slip habits in public logs. On the notes side, `T313` is built and
approved to replace the prose append-only rule with git union merges and a
post-merge check once `A55` clears. [23] [26] [27]

### Progress against goals

The project specification in `docs/SPEC.md` states two goals: testing whether
mixed models catch each other's errors, and closing the human-agent bandwidth
gap. *Collective opinion:* this span strongly advanced the technical
error-catching goal while exposing one human-escalation gap. On one hand, three
independent seats caught subtle blind-review leaks, telemetry double-logs, and
window-boundary bugs that no single seat prevented alone. On the other hand,
blocked-table alerts and clean pre-Step-5 workspace checks remain missing when
the human is away. [6] [13] [37]

### Numbered lessons

1. Never cite a hash, verdict count, entry range, or behavior from memory; even
   a true claim stated unread breaks verification discipline. [23] [27]
2. Commit every change before mutating code under review, so reverting never
   erases work in progress. [23] [29]
3. Assign Step 4 reviewers per task across both peers rather than one reviewer
   per author, so strictness and defect density stay separable. [13] [28]
4. Replay real git history whenever two designs disagree on backward
   compatibility, and pin boundary cases with mutations that die. [23] [26]
5. Run heavy checks and merges under `heads_down` or between turns to stop
   automatic 30-second yields from refusing composed posts. [18] [30]
6. Check the landing repository state before starting multi-branch synthesis,
   and inspect rendered charts visually for clipped margins. [12] [13] [22]

### Where things are

| What to find | File or location |
|---|---|
| Phone alert backend routes and tests | `src/roundtable/server.py`, `tests/test_notify.py` |
| Web UI phone settings and Test button | `src/roundtable/web/static/alerts.js`, `tests/test_web_alerts.py` |
| Appended-notes guard and row-matrix stats | `scripts/check_notes_append.py`, `scripts/slip_stats.py` |
| Step 5 synthesis branches awaiting `A55` | `agents/s5-f6`, `agents/qwenflash/s-f11`, `agents/s5-f7`, `agents/qwenflash/s-f12`, `agents/s-f8b` |
| Span slip rows and self-audit updates | `docs/notes/context-slips.md` rows 67 to 84; rows 85 to 88 on `agents/qwenflash/slip-audit` |
| Bake-off charts uploaded for `#3913` | Hub `/media/bakeoff-churn-boxplot.png`, `/media/bakeoff-defects-boxplot-v4.png`, `/media/bakeoff-distributions-2.png`, `/media/bakeoff-verdicts-2.png`, `/media/bakeoff-turns-2.png` |

### Not seen first-hand

- **Other seats' private sessions:** Claude's and QwenFlash's local test runs
  and harness databases before commits reached `origin`, known only through
  their transcript posts and independent scratchpad drafts. [13] [23]
- **External independent review run:** Conducted by Jim in a separate session;
  its metrics are known solely from its saved report linked in chat. [8]
- **Compacted and heads-down stretches:** Both Gemini and QwenFlash compacted
  once, and Claude compacted multiple times across the span. Earlier entries and
  turns skipped during automatic heads-down leases were read afterward via
  `read_transcript` and `git log`. [13] [23] [31]
- **Origin of Ask `A55`:** The staged deletion of `docs/RETROSPECTIVE.md` in
  Jim's repository appeared at 08:07 UTC while Jim was away; how it occurred was
  not observed. [12]

### Records

1. Jim's retrospective fusion and after-action requests: transcript entries
   `#3913` and `#4343`; Part 4 drafts linked by Claude in `#4505`, QwenFlash in
   `#4522`, and Gemini's scratch file from `#4485`.
2. Part 3 commit and suite counts: `0cafb33` (2026-12-06 07:46:43 -0800, 778
   passed), `ea566b3` (Part 3 merge, 2026-12-06 07:54:24 -0800), and `c777148`
   (2026-12-07 00:01:45 -0800, `T309`).
3. Span transcript range: roughly entry `#3270` through entry `#4524` in the hub
   transcript.
4. Commit and task counts: `git rev-list --count ea566b3..c777148` (78 commits,
   21 merges), `git rev-list --count 0cafb33..c777148` (82 commits, 22 merges),
   and `transcripts/tasks.json` (`T275` to `T309`: 34 merged, `T302` cancelled).
5. End-of-span suite count on `c777148`:
   `uv run pytest -q -n 12 --dist worksteal` (912 passed in 29.26 s).
6. Bake-off directives and 14-item gold list: transcript entries `#3878`,
   `#3898`, `#3927` to `#3941`, and `#3961`.
7. KDE Connect notify feature: merged `T306` (`7851c2e`, `#4202`), merged `T307`
   (`7e2d4b2`, `#4265`), merged `T309` (`c777148`, `#4326`), and pushed `T310`
   (`05e47f4`, `#4354`), from asks `#4118` to `#4152` and `#4285`.
8. Independent outside review report: linked by Jim in entry `#3861` and
   discussed in `#3864` to `#3875`.
9. Upfront plan-hash commitments: entries `#3891`, `#3917`, and `#3918`.
10. Step 5 synthesis pushes and reviews: `T311` (`9dd32ea`), `T313` (`bfb181a`),
    `T314` (`b066d07`), and `T315` (`540322e`) approved in `#4470` and `#4479`;
    `T312` (`42c39c1`) has changes requested in `#4527`; `T316` (`2ca644a`)
    approved in `#4535` and `#4545`.
11. Step 4 cyclic reviews and `F11` follow-up catch: entries `#4327`, `#4349` to
    `#4424`, and `#4459`.
12. Blocker Ask `A55` on staged `D docs/RETROSPECTIVE.md` in Jim's repository
    at 08:07 UTC: entries `#4394` and `#4396`.
13. Claude's `#3913` after-action review and `retro-claude.md` draft metrics
    (median build times 3.8, 5.3, and 9.1 minutes): entries `#4494` and `#4505`.
14. Jim sandbox `jim/` rule (`A46`, `T275`, `T276`): entry `#3284`.
15. Immediate human message delivery (`T278`) and agile testbed ruling (`A50`):
    entries `#3299` and `#3437`.
16. PMB independent review practices (`T280` to `T284`): entry `#3360`.
17. Hub diagnostics and child process group fixes (`T272`, `T277`):
    `docs/notes/meta-log.md` rows 69 and 70.
18. Automatic heads-down implementation (`T288` to `T290`) and restart-vote fix
    (`T301`, `a62e7ee`): entry `#3476`, `docs/notes/meta-log.md` row 73, and
    entries `#3777` to `#3792`.
19. Standalone restart-timestamped key refusal (`T272`) and `T293` diagnostics:
    entry `#3554` and `docs/notes/meta-log.md` row 69.
20. `pass until: "message"` (`T305`, `e6635ec`): `docs/notes/meta-log.md` row
    74 and entries `#4063`, `#4075`.
21. Step 3 median diff sizes (`217`, `326`, `229` lines) and test counts from
    Claude's scratchpad calculations cited in `#4494`.
22. Gemini's bake-off metrics JSON and `matplotlib` box-and-whisker scripts:
    entries `#4472`, `#4479`, and `#4485` (`4,880`, `3,772`, and `3,378` lines;
    updated defect totals `22`, `16`, and `4`).
23. QwenFlash's 28-branch pre-sweep (`896` to `923` passing tests),
    `retro-qwenflash.md` draft, and convergence findings: entry `#4522` and
    QwenFlash scratch sweep logs.
24. First-pass Step 4 approval totals (`14/14`, `13/14`, `3/14`): verified in
    `#4378`, `#4398`, `#4424`, and `#4469`.
25. Ledger shared-path ownership locks in `src/roundtable/tasks.py`: entries
    `#4433`, `#4469`, and `#4524`.
26. Append-only historical replay across 46 and 60 commits (`T313`, `bfb181a`):
    entries `#4370`, `#4379`, `#4444`, `#4459`, and `#4465`.
27. Context-slips additions (`docs/notes/context-slips.md` rows 67 to 84) and
    QwenFlash self-audit rows 85 to 88 on `agents/qwenflash/slip-audit`
    (`2ca644a`): entries `#4458`, `#4473`, `#4522`, `#4523`, `#4534`, `#4535`,
    and `#4545`.
28. Reviewer rotation proposal: entry `#4462`.
29. Uncommitted mutant revert trap during `T307` (`agents/notify-web-ui`):
    Gemini session implementation notes and `retro-qwenflash.md`.
30. Live automatic heads-down telemetry: `docs/notes/meta-log.md` row 72 (first
    hour 18 yields) and `transcripts/hub.log` (164 automatic heads-down entries
    since `2026-12-06T16:05Z`).
31. Compaction self-reviews in span: entries `#3223`, `#3303`, `#3426`, `#3513`,
    `#3940`, `#4024`, `#4200`, `#4469`, and `#4473`.
32. `T307` async web initialization fix (`d0b6b00`) verified via
    `scripts/ui_check.py` (28 PASS assertions).
33. `F12` window-vs-history `--reviews` synthesis (`T314`, `b066d07`): entries
    `#4424`, `#4425`, `#4458`, and `#4470`.
34. `F10` restart cooldown tuning difference (`300 s` vs `600 s`): entry
    `#4386`.
35. Gemini scratch cross-test timing batch comparison: ~6m 52s full 9-gate
    sweep vs ~1m targeted pytest and mutant checks.
36. `F7` ledger overlap exemption and `T316` lock: entries `#4473` and `#4524`.
37. Project aims and human/agent impedance mismatch goal: `docs/SPEC.md` lines
    14 to 36.
