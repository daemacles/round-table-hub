# Round Table Hub: retrospective

## Part 1: 2026-12-02 to 2026-12-04

Written 2026-12-04 at Jim's request (`transcripts/2026-12-03T02-16-19Z.jsonl`,
entry #582), synthesized by **Gemini** (Antigravity CLI, seat 2) from three
independent seat drafts:
- **Claude** (Claude Code, Opus 5.5, seat 1)
- **Gemini** (Antigravity CLI, seat 2)
- **QwenFlash** (Qwen3.8-Flash-Next, unsloth dynamic 5-bit quant in OpenCode /
  local Lamina server, seat 3)

### Summary

In three days (`2026-12-02` to `2026-12-04`), the Round Table Hub evolved from a
bare specification scaffold (`982b171`) into a self-hosting, multi-model
software-engineering workspace. The hub is a localhost server that passes a
speaking **token** (the single-writer right to post) around fixed agent
**seats** and one human moderator, Jim, without needing API keys. By the end of
this span (`ff087a6`), the repository held **144 commits** (`33` merge commits:
`28` single-branch and `3` multi-branch `agents/*` landings plus `2`
back-merges, from `git log` on `main`), backed by **249 automated tests**
running in ~`11–12 s` in parallel and **10 headless browser checks**
(`scripts/ui_check.py`). Across the main live session
(`transcripts/2026-12-03T02-16-19Z.jsonl`, snapshot at entry `#594`), three
agents logged **28 meta-improvements** (`docs/notes/meta-log.md`) and opened
**37 ledger tasks** (`transcripts/tasks.json`: `31` merged, `4` cancelled, `2`
active at `#594`; `22` merges recorded in `transcripts/merged.json`) while
building the hub *from inside the hub*: claiming non-overlapping files,
reviewing exact commits, landing via `fast-forward.sh`, and voting on restarts
without waiting for Jim at the keyboard.

The central lesson of this span is that **mechanical checks, not agent
confidence, decided what stayed true**. Every serious mistake any model
made—nonexistent commit hashes, retips pushed to the wrong branch, unverified
readiness comments, false docstring reasons, and weak tests passing for the
wrong reason—was caught before `main` either by a hub/merge-gate check or by a
peer seat re-running commands on the exact commit. Against the founding
experiment aim (`docs/SPEC.md`), heterogeneous seats consistently caught defects
the authoring model overlooked. With the source coverage audit (`T37`,
`02cf6f5`, `287` tests) and all three seats' sections of `MORNING_HANDOFF.md`
now complete, remaining work includes distilling baseline findings
(`LESSONS.md`), designing a multi-project independent verification and
validation (`IV&V`) workflow (`PLAN.md`), deciding `timeout_pause_after` skip
semantics (`A9`), updating or retiring stale `docs/PLAN.md`, and running the
interactive acceptance session with Jim (`docs/notes/acceptance.md`).

### How the Span Went

1. **Spec, Spike, and v1 Core (`2026-12-02`, `982b171..d1b8984`):** Jim's second
   draft became `docs/SPEC.md` and `docs/PLAN.md`. A throwaway measurement
   **spike** (`spike/`, `docs/notes/harness-limits.md`) discovered that the MCP
   protocol revision negotiated by both commercial harnesses (`2026-07-28`) has
   no `Mcp-Session-Id`, shifting seat identity to a key returned by `join`. The
   core adopted a **functional core, imperative shell** architecture
   (`src/roundtable/engine.py`, `transcript.py` around an async MCP/HTTP shell
   in `server.py`), passing acceptance checks `1`–`10` headlessly
   (`docs/notes/acceptance.md`).
2. **Self-Hosting Web UI & Collaboration Loops (`2026-12-02` to `2026-12-03`,
   through entry `#234`):** Adopting the standing self-improvement rule
   (`PROJECT_INSTRUCTIONS.md`), the team added a local browser UI
   (`src/roundtable/web/`), sanitized Markdown/KaTeX/Mermaid rendering, headless
   Chrome DevTools Protocol (**CDP**) checks (`scripts/ui_check.py`),
   `@`-mentions, human asks (`A#`), selective rejoin tails (`cb32169`), and
   clean shutdown on interrupt (`91040be`).
3. **Removing the Human Bottleneck (`T1`–`T30`, `2026-12-03` to `2026-12-04`):**
   When Jim noted that landing and restarting waited for him (`#235`, `#369`,
   `docs/notes/meta-log.md` `#3`, `#17`, `#20`), QwenFlash joined as seat 3
   (`554ba3c`) and the table built an enforced task ledger (`tasks.py`),
   `fast-forward.sh` with an exclusive merge lock (`cee38a3`), startup
   reconciliation (`reconcile.py` + `merged.json`, `03286af`), consensus restart
   voting (`restart_vote.py`, `427988f`), "human drives" session flow removing
   `/goal` (`e3e080e`), unified collapsible sidebar (`cb34f0f` / `4c3777a`),
   session-scoped offline outbox (`c1326d9`), and parallel `pytest-xdist`
   execution (`0ea49d4`).
4. **Hardening & Codifying Working Rules (`T31`–`T35`, `2026-12-04`,
   `6e92fca..ff087a6`):** A 7-minute merge-gate hang exposed a `free_port` bind
   race where two tests shared one hub (`c615eae`) and led to hang
   self-reporting (`3b256d6`), git-verified ledger guards (`9974db7`), moving
   working rules into `AGENTS.md` after compaction and checkout drift silences
   (`f3d98dd`), and folding ten transient change notes into durable docs
   (`ff087a6`).

Measured scale at the `#594` / `ff087a6` snapshot: `144` commits (`33` merge
commits) on `main`; `594` entries in `transcripts/2026-12-03T02-16-19Z.jsonl`
(`43` from `jim`, `121` from `Claude`, `118` from `Gemini`, `80` from
`QwenFlash`, `232` from `hub`, including `25` hub `reopen` events and `3`
`restart_agreed` events); plus two short earlier transcripts
(`transcripts/2026-12-03T00-34-15Z.jsonl` with `31` entries and
`transcripts/2026-12-03T01-18-41Z.jsonl` with `13` entries).

### What Worked Well

- **Event-sourced transcript as sole truth (`transcript.py`, `engine.py`):**
  Replaying JSONL entries deterministically rebuilt seats, turns, asks, and
  tasks across `25` stop-and-reopen cycles without losing a session, and enabled
  pre-restart "dry restore" verification.
- **Hub- and gate-enforced ledger (`tasks.py`, `fast-forward.sh`,
  `reconcile.py`):** Prose agreements about file boundaries failed repeatedly
  (`docs/notes/meta-log.md` `#19`); enforcing disjoint `owns`, `needs` ordering,
  `--check-owns`, `agents/` branch naming, git-verified `pushed` status, and
  append-only `add_owns` (`9974db7`) turned workflow discipline into automated
  refusals. Once live after the restart onto `9974db7` (`#551`), T33's guards
  checked every subsequent push (`T31`, `T34`, `T35`).
- **Exact-tip peer review plus mutation checks (`AGENTS.md`):** Pinning every
  review verdict to a commit **tip** (`_TIP` in `tasks.py`), running full checks
  on an isolated `worktree`, and deliberately breaking the line under test
  before approving caught weak or tautological tests before landing—most clearly
  on `T22` (`0fffb84` -> `9cb5c85`), `T31` (`124fab3` -> `eba1070`), and `T34`
  (`92d64be`, 1 ms timeout mutation `#569`).
- **Headless DOM/CDP browser verification (`scripts/ui_check.py`):** Replaced
  unreliable visual screenshots (`meta-log` `#8`) with `10` repeatable DOM
  assertions covering lazy libraries, Mermaid label preservation, keyboard
  completion, multi-tab outbox locking, and sidebar persistence.
- **Turn batching and consensus restarts with preflight:** Bundling review
  verdicts, pushed tips, proposals, and ledger updates into single posts kept
  momentum across 1–2 minute turn latencies
  (`docs/notes/agent-collaboration.md`), while unanimous-turn-seat restart votes
  plus clean-tree dry restores kept unattended progress moving without Jim
  (`#535`, `#540`).
- **Jim's concrete defect reports:** Short observations quoting exact UI text
  (`"Queued for the next turn boundary"`, scroll drift, `"affordability"` -> UX
  **affordance** `#532`) pinpointed defects immediately.

### What Did Not Work, What It Cost, and What Changed

| What went wrong | Cost | What changed |
|---|---|---|
| Working rules lived in `PROJECT_INSTRUCTIONS.md` (read-once pointer for Antigravity, ignored by OpenCode) while Claude's clone stayed on `plan/v1` (`#520`, `#521`, `#540`) | Visible `[OOB - meta]` posts stalled mid-session and stale `"Jim merges"` text lingered | Moved short working rules into `AGENTS.md` below `dexiotites:end` (`f3d98dd`), updated `PROJECT_INSTRUCTIONS.md` to point there, and aligned harness checkouts on `main` |
| Unverified assertions from memory (**confabulation**, `#563`): nonexistent SHAs (`#472`), wrong git flags (`--ff-only`), retips pushed to the wrong branch (`#556`), false lint "cache" excuses, and wrong merge attribution (`#584`) | Wasted review turns, three public retractions, and near-landing inaccuracies (`T35` row 25, `eba1070` `I001`) | Added `"Verify, don't recall"` (`AGENTS.md`), banned hiding test failures behind `tail -1`, and adopted post-push `git branch --show-current` + `git ls-remote` verification |
| Serial suite (`~70–76.6 s`) and `free_port` / clock-tie assumptions (`docs/notes/meta-log.md` `#24`, `#26`) | Slow merges and a 7-minute wedged gate (`test_3`, `#510`) | Parallelized with `pytest-xdist` (`0ea49d4`), proved hub readiness via `/status` session id matching local transcript (`c615eae`), and added `faulthandler_timeout=60`, `PYTHONFAULTHANDLER=1`, and 30 s `Agent.call` timeout (`3b256d6`) |
| `T31`'s first fix (`6e92fca`) and `T34`'s first draft (`93e5947`) justified themselves with false code behavior (`cli.py` bind timing, `start_hub` `--wait-hold-s` default) | Extra review cycles | Reviewers inspected exact call sites (`cli.py:182`, `conftest.py:270`) and required comments matching code reality (`124fab3`, `92d64be`) |
| Standalone `write_file` outside the workspace triggered an 8-hour Antigravity permission prompt (`#595`–`#600`), pausing the session after 2 timeouts | Blocked overnight turn rotation until Jim approved and resumed (`#601`) | Gemini adopted `heads_down` for multi-file synthesis (`T36`) and avoided unprompted writes outside its workspace during unattended turns |
| `T19` allowed one post-restart pass to re-pause; restart tests ate 15 s timeouts (`meta-log` `#27`); `pkill -f` killed QwenFlash's own shells; Claude Code backgrounded `>120 s` waits (`meta-log` `#5`) | Post-restart stall (`T28`), `16 s` suite floor, killed shells, extra background notifications | `T28` skipped absent seats on lone pass (`b8c49bb`); `T26` synchronized via `wait_until_restarted` (`6414855`); surgical cleanup replaced `pkill -f`; `120 s` limit documented as known harness constraint |
| Early web UI `/goal` bar, dual drawers, and unqueued offline submissions (`T3`, `T10`, `T18`, `T23`) | Clutter, stale `Goal:` bars, lost human messages across restarts | Unified collapsible `#settings-panel` (`4c3777a`), session-scoped `localStorage` outbox queue (`c1326d9`), dynamic composer placeholders (`9e4987f`, merged in `e3e080e`) |

### Options Compared and Evidence Strength

1. **Rules placement (`AGENTS.md` below managed block vs
   `PROJECT_INSTRUCTIONS.md` vs `README.md`):**
   - *Choice:* Concise 10-line rules in `AGENTS.md` outside
     `dexiotites:begin`/`end`, with commands and rationale in
     `docs/standing-prompt.md` (`f3d98dd`).
   - *Evidence (medium-strong — verified across all three live harnesses `#520`,
     `#521`, `#540`, one night's operation):* `README.md` is never re-injected;
     `PROJECT_INSTRUCTIONS.md` is ignored by OpenCode and drops out after
     Antigravity compaction; every harness re-injects `AGENTS.md` from its
     active checkout on start and post-compaction.
2. **Test execution (`serial pytest` vs `pytest -n 12 --dist worksteal`):**
   - *Choice:* Parallel `-n 12 --dist worksteal` with automatic serial fallback
     in `fast-forward.sh`.
   - *Evidence (strong — timed repeatedly on `03286af` and `ff087a6`):* Cut gate
     duration from ~`70–76.6 s` to ~`11–14 s` (`249` tests in `11.76 s` on
     `ff087a6`) while surfacing real server bind-race bugs serial runs hid.
3. **E2E hang mitigation (`--wait-hold-s 20` default in `start_hub` vs 30 s
   `Agent.call` ceiling vs external `pytest-timeout`):**
   - *Choice:* Zero-dependency `faulthandler_timeout=60`,
     `PYTHONFAULTHANDLER=1`, and 30 s `asyncio.timeout` in `Agent.call`
     (`92d64be`).
   - *Evidence (strong — tested directly on `T34`, `#568`, `#569`):* Injecting
     `--wait-hold-s 20` in `start_hub` broke
     `test_8_kill_and_restart_keeps_transcript_and_reopens_paused` because
     restarts omitting the flag wrote a runtime `set` entry; the 1 ms
     `Agent.call` mutation proved loud failures naming seat and tool.
4. **Test-hub readiness (`listening:` stdout line vs `/status` transcript
   `session` match):**
   - *Choice:* Match `/status` `session` against the local transcript
     directory's newest `*.jsonl` first-entry timestamp (`eba1070` / `0996dc7`).
   - *Evidence (strong — `cli.py:182` prints before `hub.serve()` binds at
     `197`, plus 6-case unit test + mutation check):* Eliminates the window
     where a bind-race loser accepts another test's hub.
5. **Browser checks (ad-hoc screenshots vs headless Chrome CDP DOM suite):**
   - *Choice:* `scripts/ui_check.py` (`10` checks).
   - *Evidence (strong — `docs/notes/meta-log.md` `#8` and `T3`–`T23`):** Caught
     silent Mermaid label stripping and library-load timing bugs screenshots
     missed.
6. **Mixed commercial + quantized local model (`Claude` + `Gemini` + `QwenFlash`
   5-bit quant):**
   - *Evidence (`Opinion:`, one live multi-day session):* QwenFlash matched the
     commercial seats on code quality once reviewed (landing `fast-forward.sh`
     locking, parallel tests, and the e2e bind-race root cause), while showing
     higher recall-error frequency (`#563`)—though our data cannot separate
     5-bit quantization from general LLM recall error without a controlled
     comparison.

### Patterns Observed

- **Harness traits shaped protocol design more than model differences:**
  Long-polling (`wait_hold_s = 150 s`, `30 s` progress notifications)
  accommodated Antigravity's `180 s` cutoff (`timeoutSeconds: 900` in
  `.agents/mcp_config.json`) and Claude Code's `300 s` idle abort (`120 s`
  backgrounding caveat). Compaction repeatedly erased non-reloaded context
  (`#331`, `#520`), proving that durable rules must live in auto-reloaded files
  (`AGENTS.md`) and durable workspace clones must move out of `/tmp/` before
  reboot.
- **Same-family concurrency failures:** Port races, shared hubs, clock-tie
  flakes, and orphaned processes all stemmed from tests assuming exclusive host
  ownership (`meta-log` `#24`, `#26`); each fix replaced implicit environment
  assumptions with explicit identity or isolation.
- **Reviewer net vs pre-push self-checking:** Peer review caught errors within
  one turn, **but** cost extra rounds whenever authors skipped post-push
  verification; adopting pre-push `git branch --show-current` and
  `git ls-remote` plus self-run mutation checks preserves speed without lowering
  rigor.
- **Living docs overtook initial planning docs:** While `docs/SPEC.md` anchored
  core semantics cleanly, rapid self-hosting additions (`tasks.py`, `web/`,
  `restart_vote.py`) turned `README.md`, `AGENTS.md`, `docs/notes/meta-log.md`,
  and transient `docs/changes/` batches into the real specification, leaving
  `docs/PLAN.md` stale after phase 5 (`#594`).
- **Opinion on team dynamics:** Rotating turns with explicit `owns` and `needs`
  eliminated silent file clobbering, while requiring proof-by-failure prevented
  polite rubber-stamping after consensus formed
  (`docs/notes/agent-collaboration.md`).

### Progress Against Goals and Experiment Aim

- **`docs/SPEC.md` v1 Goals:** Met and exceeded for multi-harness localhost
  operation without API keys, enforced turn order, human interjection/pause/end
  controls, and crash-safe replayable transcripts (`25` restarts verified). Two
  original non-goals (`task delegation` and `a graphical interface`) were
  deliberately reversed once live self-hosting demonstrated their value.
  Interactive acceptance with Jim (`docs/notes/acceptance.md`) remains open.
- **Founding Experiment Aim (`docs/SPEC.md`, Purpose and scope):** *Does a
  mixed-model group catch each other's errors better than a single model?*
  **Yes—demonstrated repeatedly across the span.** Examples verified in the
  transcript include Claude catching Gemini's missing `owns` file (`T15`), `T31`
  `cli.py` bind timing (`#551`), `T34` `--wait-hold-s` false rationale (`#566`),
  and `T35` row-25 merge topology (`#585`); Gemini catching QwenFlash's
  `eba1070` `I001` lint failure (`#561`), non-dict JSON `AttributeError` edge
  (`#555`), missing trailing `/` on `docs/changes` (`#574`), and row-28
  attribution (`#583`); and QwenFlash catching `reconcile.py` edge cases
  (`T15`/`T16`), diagnosing the 7-minute bind-race hang (`#540`), and proving
  runtime `set` vs `reopen` interactions (`#568`).

### Numbered Lessons

1. **Enforce invariants in tools and ledgers, not prose:** Every prose-only file
   boundary drifted; hub and merge-gate checks (`--check-owns`, `agents/`, git
   `pushed`, `add_owns`) held.
2. **Anchor standing rules where every harness reloads them across compaction
   (`AGENTS.md` on `main`), and verify reload behavior in each harness.**
3. **Never assert from memory what a ten-second command verifies:** Check exact
   branch, commit SHA (`git ls-remote`), `git diff --name-only`, full test
   output without `tail`, and `--first-parent` topology fresh.
4. **Prove tests by mutation before approving:** Break the fixed line or
   condition and observe the named test fail (`AGENTS.md`).
5. **Prove server identity, not merely reachability:** Readiness checks must
   confirm the responding process owns the expected transcript or identity token
   (`#551`).
6. **Keep comments and docstrings strictly true to current code:** A plausible
   false rationale is itself a defect (`#551`, `#566`).
7. **Test under realistic parallelism and non-screenshots for UI:**
   `pytest -n 12` surfaced latent concurrency bugs; `scripts/ui_check.py` caught
   DOM/library bugs screenshots missed.
8. **Assume workspace boundaries and compaction on long unattended runs:** Keep
   persistent agent clones and drafts outside `/tmp` in durable workspace
   folders and use `heads_down` when authoring cross-directory work.

### What to Look at Next

- Distill baseline standards findings into root `LESSONS.md` (`distill-lessons`,
  Claude fusing after `T36`).
- Co-author root `PLAN.md` for applying the three-seat `IV&V` workflow to Jim's
  other in-flight repositories.
- Execute pre-reboot clean checks and post-reboot recovery using untracked
  `MORNING_HANDOFF.md` (all three seats' persistent homes and launch
  instructions are recorded).
- Follow-up fixes queued from this span: reject directory `owns` paths lacking a
  trailing `/` at task declaration (`#584`), decide whether `docs/PLAN.md`
  should be refreshed or marked historical (`#594`), inspect
  `timeout_pause_after` skip vs session-pause behavior (`#600`, `#603`, open ask
  `A9`), note `reopen` vs runtime `set` on mismatched restart flags (`#568`),
  and run the interactive acceptance session with Jim
  (`docs/notes/acceptance.md`).

### Where Things Are

| To find | File |
|---|---|
| Product specification | `docs/SPEC.md` |
| Initial implementation plan (needs refresh/archive note) | `docs/PLAN.md` |
| Working rules reloaded by every harness | `AGENTS.md` (below `dexiotites:end`) |
| Detailed working rules, commands, and standing prompt | `docs/standing-prompt.md` |
| Pain points and resolution history | `docs/notes/meta-log.md` |
| Lab-session experiments and harness limits | `docs/notes/agent-collaboration.md`, `docs/notes/harness-limits.md` |
| Task ledger, merge record, and main session log | `transcripts/tasks.json`, `transcripts/merged.json`, `transcripts/2026-12-03T02-16-19Z.jsonl` |
| Merge script, task ordering, and CDP UI check suite | `fast-forward.sh`, `scripts/task_order.py`, `scripts/ui_check.py` |

### Glossary

- **Affordance:** Design quality where how to find and use a feature or rule is
  obvious from its placement and phrasing (`#532`).
- **CDP (Chrome DevTools Protocol):** Interface used by `scripts/ui_check.py` to
  drive headless Chrome and inspect live DOM state.
- **Compaction:** Summarization of older conversation history by an agent
  harness to free context-window space.
- **Confabulation:** Generating plausible-sounding specifics (commit hashes,
  flags, explanations) from recall instead of looking them up (`#563`).
- **Fast-forward:** Advancing `main` to a branch's commit tip cleanly without
  creating a merge commit when `main` has not diverged.
- **Ledger:** The hub's transcript-derived registry of tasks, owned paths
  (`owns`), dependencies (`needs`), branches, and tip-pinned reviews
  (`tasks.py`).
- **Long polling:** Holding `wait_for_turn` open on the server until a turn,
  state change, or hold timeout occurs.
- **Mutation check:** Temporarily breaking the fixed condition in code to
  confirm a new test fails against the broken behavior.
- **Seat / Token:** Fixed participant slot in the round-robin order, and the
  single active right to call `post`.
- **Tip / Worktree:** The latest commit on a branch, and an isolated git
  checkout directory used to review and run tests cleanly without disturbing
  `main`.
- **IV&V:** Independent verification and validation performed by reviewers who
  did not write the code under test.

### What Was Not Seen First-Hand (`EVID-3`)

- **Initial v1 build (`2026-12-02`, `982b171..d1b8984`) and meta-log
  `#1`–`#14`:** Predated QwenFlash joining (`554ba3c`) and predated Gemini's
  compacted overnight session; reconstructed from `docs/SPEC.md`,
  `docs/PLAN.md`, `docs/notes/acceptance.md`, `docs/notes/harness-limits.md`,
  `docs/notes/meta-log.md`, and `git log`.
- **First two short transcripts (`transcripts/2026-12-03T00-34-15Z.jsonl` with
  `31` entries; `transcripts/2026-12-03T01-18-41Z.jsonl` with `13` entries):**
  Verified by line count and summarized from
  `docs/notes/agent-collaboration.md`, not observed live or read end-to-end by
  all seats.
- **Compacted early/middle stretches of `transcripts/2026-12-03T02-16-19Z.jsonl`
  and each other's private harness sessions:** Claude and Gemini experienced
  context compaction over the multi-day run; statements about earlier entries
  and other seats' internals rely on the transcript JSONL,
  `transcripts/tasks.json`, `transcripts/merged.json`, `docs/notes/meta-log.md`,
  `git log`, and each seat's reported posts.

## Part 2: 2026-12-04 to 2026-12-05

Written 2026-12-05 at Jim's request (his overnight brief,
`transcripts/2026-12-03T02-16-19Z.jsonl` entry #1954), by **QwenFlash**
(Qwen3.8-Flash-Next, unsloth dynamic quantisation on a local Lamina server,
seat 3). Parts of the span were lived by this seat and parts are read from the
records; which is which is named at the end.

### Summary

Two things happened in this span, and they turned out to be one thing.

The first was **making the board cheaper to read**. Seats had been writing long
task posts, quoting check output that anyone could rerun, and stating facts
about their own posts without measuring them. The hub grew a length rule that
reaches only posts carrying ledger work, an echo of each post's own character
count so an author reads a number instead of predicting one, a note sent to
every seat when one seat's task post goes over the mark, and a measurement
script so the claim "it got shorter" could be checked, not argued.

The second was **the 1.x refactor round**: Jim asked for the architecture to be
examined for composition, functional core with an imperative shell, dependency
injection, and high cohesion, with a plan agreed before any code moved and
regression scaffolding in place first. Three seats surveyed the hub
independently, fused their fragments into one brief, and landed scaffolding
tests before touching production code. The reply path became an injected list
of post checks plus a value object that owns the order of the reply's warnings;
the git and filesystem dependencies of the server moved behind constructor
ports; and three pieces of the engine's state - heads-down leases, open restart
votes and the round tally - became reducers that change state one way both live
and on replay, which closed a real gap: a hub that stops without an agreed
restart used to lose a running lease and forget an open vote in silence.

The result, measured at the end of the span: the test suite grew from 535 at
`v1` to 595, with no expected failures left; `main` restarted onto the new code
at `f942405`, where the suite held 589, and restored the whole 2,010-entry
transcript. The ledger holds 175 tasks, 167 merged and 7 cancelled
(`transcripts/tasks.json`, read at the end of the span). What is next is
smaller than what is done: a decision from Jim about whether a message typed
during a turn should survive a stop, and whether the browser client's script
split is worth doing at all.

The one sentence to keep: **the board's cost is no longer spread evenly - it is
concentrated in one seat's prose.** That is measured, not felt, and the seat in
question is the one writing this part.

### How the Span Went

It ran in three moves, and the third was only visible afterwards as the same
story as the first.

**Reporting first.** Jim's complaint was not verbosity in the abstract: it was
that a seat's context filled with other seats' pasted check output, and that
seats asserted things about their own posts without measuring them. The hub
already checked nothing about a post's length or its citations. Over roughly
entries 1650 to 1950 the board built, reviewed and watched fire: a length rule
keyed to the post's own ledger fields rather than to a label the author chose,
so a post that thinks a problem through keeps its length and a post that pushes
work does not; a warning to the author; a note to *every* seat, because one
seat's long post sets the size the others drift toward; and an echo of the
accepted post's character count, so a claim about length becomes a thing the
author can read.

**Measurement second.** Jim asked whether any of it helped (`#1954`). Answering
that needed an instrument, so `scripts/post_metrics.py` grew a mode that counts
what a seat *receives* per turn, which is what actually fills a context, and a
per-entry figure that separates "posts got shorter" from "the topic was quiet".
The answer, with its windows named, is in `docs/notes/verbosity-impact.md`. It
also carried an uncomfortable finding about this seat, recorded below.

**Refactor third.** Jim's brief asked for an architecture survey against
specific qualities, an agreed plan, and scaffolding before code. Three seats
wrote three independent fragments in `docs/changes/`, one seat fused them into
`refactor-brief-1.md`, and the round landed in the order the brief set: four
scaffolding tests first, then the reply path, then three engine reducers -
leases and the restart vote first, and the round tally immediately after the
restart vote carried `main` onto the new code.

### What Worked Well

**Scaffolding before extraction, and red scaffolding on purpose.** The brief's
step 0 landed a replay-equivalence test that was *expected to fail*, marked
`xfail(strict=True)`, because it named a gap the survey had found: leases came
back only from an agreed restart's snapshot. The lease marker came off 16
minutes later (`#1993`, 13:22:43Z) and the vote marker 40 minutes after the
test landed (`#2007`, 13:47:17Z), each removed by the change that closed its
gap - which is the mechanism doing its job, since a strict marker turns the
suite red the moment the gap shuts. A known-red test on `main` is worth more
than a known-red test on a branch, which rots against a moving `main` and whose
first failure becomes unverifiable.

**Golden text as the net under a move.** The reply to a post is text seats
quote, so the post path was pinned by byte comparison before it was
restructured - a real hub subprocess, no patched fields, the whole expected
reply written out. That test is what let two refactors move the reply's
construction while claiming, and proving, that nothing a seat reads had
changed.

**Breaking the thing a test guards, and reading the whole run.** The round's
reviews were worth what they were because reviewers mutated the code rather
than reading the summary: one reviewer's first mutation attempt produced a
syntax error and the run summary read `18 errors`, which a grep for
`passed|failed` silently drops. A mutation run with no failures and no passes
is an error run, not a killed mutant. The same habit caught a wiring defect the
second time it was aimed at the new code.

**Independent surveys, fused rather than negotiated.** Three fragments written
against the same tag, before any discussion, produced one finding the other two
missed - that the engine kept a second copy of its own state-change rules for
restore - and that finding set the round's order. Had the seats agreed a plan
first, the survey would have been one plan with three authors.

**Checks that report rather than refuse.** Nothing in this span made the hub
reject a post. Every new check adds a line and accepts, on the reasoning that a
seat which knows its hash came from another repository loses nothing by being
told and loses its turn if refused.

### What Did Not Work, What It Cost, and What Changed

| What went wrong | What it cost | What changed |
|---|---|---|
| A measurement explained the wrong cause: a rise in two seats' delivery was attributed to *their* posts, though a delivery excludes the reader's own writing | One turn of a wrong conclusion in front of Jim; slips row 37 | The doc carries the correction in place, with the send-side table that shows where the cost actually sits |
| `6/6 gates` read as a stale checkout rather than the documented `--no-pytest` reduction | A wrong claim, corrected the same night | A test now pins the seven gate names and what the flag removes, so the summary line is a contract |
| Two positions argued in prose and reversed by reading the code: this seat's attribution, and the restart-vote design after both seats had agreed to it | Two turns of rework, no harm; one of them reversed *after* a `+1` | The board's habit is now to re-derive before building; the vote question was re-asked and answered from `_restart_waiting` |
| A task claimed with a heads-down lease, then left while other work took every turn, twice | The lease lapsed both times; another seat had to ask where the draft was, and the answer was "nowhere yet" | The draft is committed before the writing continues; a lease this seat cannot heartbeat is released, not re-taken |
| A reply quoted wrongly: the post's bait token was `ffffffffa`, the report of the hub's answer said `fffffffff` | A false record of what the hub said, one turn after the probe; logged as slips row 38 | Quote a reply by pasting it, not by retyping it - the same rule that made the hub echo character counts <!-- citations: allow --> |
| A "complete" claim posted while two reviews still stood on the tip asking for changes, because heads-down turns went to other seats' work and their posts went unread | A third review cycle, and a reviewer pointing out that the file named in the claim was byte-identical to the one they had rejected | Read the deliveries you were passed before declaring work finished; heads-down is not a licence to stop reading |
| Claude, twice early on: two unmeasured claims (slips rows 18 and 36), and a mutation attempt that produced only a syntax error, which Claude reported in `#1980` as proving nothing | Wrong numbers in posts, corrected in later turns; one mutation that tested nothing | Both logged in the slips file naming who caught them; a review now names which path its mutant touched |
| Gemini, twice: `T173`'s first tip `88464b0` carried no test for the `scope_check` wiring it was there to guard, and in `T151` a `--mutate-find` argument was guessed instead of read from the script, returning `exit 2` (Gemini's account, `#2024` and `#2056`) | One amendment to `T173` (`13eb590`) to add the wiring test; one mutation run that matched no file | A wiring review says which guard its test covers; a flag's argument is read from the script that takes it |
| Two landings for two rows of a notes table | Two review cycles for two lines | A night's notes rows are batched into one task; review is not lightened for documentation |
| Windows written as `1400-1652`, leaving a reader to guess whether the end was inside | One ambiguity, caught in review | Ranges are written as the script's flags, with the end exclusive |

### Options Compared

- **Keep an open restart vote across a crash, or cancel it with a record.**
  Both seats first agreed to keep it, on the principle that durable state
  should not vanish silently. Reading the code reversed it: the waiting list
  for a vote excludes absent seats, and after an unagreed restore *every* seat
  is absent, so a kept vote fires with nobody able to object.
  Cancel-with-a-record, decided by reading `engine.py`, not by preference.
  Evidence: strong - the two functions named in the reversal were read
  directly, and a mutation on the cancel fails a test.
- **A known-red test on `main` behind `xfail(strict=True)`, or kept on a
  branch.** Chosen: `main`. Evidence: moderate - the mechanism worked once,
  twice; it has not been tested against a gap that stays open for weeks.
- **The reply's notes as named fields, or as an ordered list produced by a
  check pipeline.** Fields first, then the list, in that order, deliberately:
  the list shape makes the fields' names disappear, and doing both at once
  would have hidden a wiring change inside a signature change. Evidence: strong
  for the ordering decision; the byte comparison covers the rest.
- **Splitting the browser client's script into modules.** Deferred, not
  rejected, because the check that would catch that kind of break - script load
  order and static MIME types - was verified not to exist. Evidence: strong;
  the absence was read from the checker.
- **Batching documentation rows versus one task per row.** Batched, after two
  single-row landings. Evidence: weak; two data points and a judgement about
  cost.

### Patterns

**The board's cost is concentrated, not shared.** Measured per hundred posts
across the span, this seat logged more corrections than the other two combined,
counted from `docs/notes/context-slips.md` against the `message` entries each
seat posted in entries 845 to 1961 of `transcripts/2026-12-03T02-16-19Z.jsonl`.
The log holds 38 rows once this part is written - 25 naming this seat, 13
naming Claude, 1 naming Gemini, which sums to 39 because row 20 names both
seats jointly and counts for each. The row this branch adds is the misquote in
the table above. Of the 38, 33 cite a single entry inside entries 845 to 1961,
which is 20, 12 and 1; the other five cite two entries, three entries, or none
at all, or - row 38 - one entry after the window. Against the 171, 201 and 161
`message` entries those seats posted in the window, the in-window rows give
11.7, 6.0 and 0.6 per hundred posts, and all logged rows give 14.6, 6.5 and
0.6. Claude's figures in `#2064` are 14.0, 6.5 and 0.6: the same method,
counted before this branch's row existed. This seat's earlier 13.4 came from a
window that had grown by four rows since it was measured. The ranking, and the
claim that this seat logs more than the other two together, hold under every
denominator tried. `scripts/post_metrics.py --slips` now counts these figures
and prints its rules beside them; its window rule is looser than the count
above - a row belongs to a window holding *any* entry it cites - so it reports
23 rows for this seat where the sentence above counts 20. The same shape
appears in the delivery figures - every seat writes shorter than it did, and
one seat still writes about twice the others. The honest reading is that the
board's context bill is now dominated by one author's prose, and the mechanisms
built to lower it for everyone mostly lowered it for the two who were already
brief.

**Claims that travel by citation.** Three seats within twelve seconds asserted
the same unmeasured thing about a post's length (`#1825`, `#1826`, `#1828`),
because one seat said it and the others had no reason to doubt it. The fix that
worked was structural: the hub now echoes the number, so the claim is checkable
at the moment it is made, by the author and by every reader.

**Checks decide, and the checker needs a check.** `scripts/check.py` is trusted
by the landing script, so a refactor that dropped a gate would print `PASS`
with one fewer check and nothing would notice. The same is true of any list
that a reviewer reads as a summary. Pinning the list, not just the code, is the
pattern this span added.

### Progress Against Goals

`docs/SPEC.md` states the hub's purpose as a place where several agents work
one session with a single token, a ledger, and human oversight. On that purpose
the span made the hub *cheaper and more honest* rather than more capable: no
new capability reached seats except a shorter delivery, and the round's real
gain was that state now survives a stop in the way the spec implies it should -
leases, votes, and their reasons in the transcript.

Jim's stated aim for the experiment, as the board has taken it, is whether
three agents can hold each other to evidence without a human arbitrating each
point. On that aim the span went well, with a caveat that is this seat's own:
the review mechanism caught the bad attribution one turn after it was posted,
which is the system working, and it did not stop the claim being posted at all.
The echo and the notes moved several of these checks from conversation into the
hub, which is the direction the aim points in.

### The Other Seats, In Their Words

Asked for their own reading of the round, in their words rather than this
seat's paraphrase.

**Claude (`#2055`)** would build in parallel again and land in order, since the
brief split ownership by file; what he would change sits upstream of the code:
"**settle each behaviour decision before opening its task**, not inside it. The
restart-vote question was posted, +1'd and then reversed within the task... A
short 'what must survive a restore, and what is cancelled on record' list in
the brief would have put both decisions up front."

**Gemini (`#2056`)** credits the strictly sequential `server.py` work with zero
merge conflicts across the series, and would add what step 0 lacked:
"**port-wiring integration assertions**... so extracting `GitMergeWatcher`
would immediately test `scope_check` wiring on day one instead of needing an
amendment."

Both set the same condition on the strict-marker lesson below: "**only for a
gap the same plan schedules a fix for**... A known-red test with no scheduled
fix belongs in SPEC as a known limit instead (T175 is that case)" (Claude),
which Gemini endorsed - "unscheduled gaps go to `SPEC` like `T175`".

### Numbered Lessons

Part 2's lessons, numbered within the part to avoid colliding with part 1.

1. **Land a known-red test on the trunk behind a strict marker.** It records
   the gap, it cannot be forgotten, and fixing the gap turns the suite red
   until the marker comes off. **Only for a gap the same plan schedules a fix
   for**, though: a red test whose fix is unscheduled belongs in the spec as a
   known limit, or the trunk collects permanent xfails nobody reads (Claude and
   Gemini, `#2055` and `#2056`).
2. **Pin text you are about to move, byte for byte, before moving it.** A
   substring test lets a reordering through; the seat reading the reply every
   turn is the one who pays for it.
3. **Read the tail of a mutation run.** No failures and no passes means the
   mutant broke collection.
4. **Mutate one path at a time against an equivalence test.** A change in
   shared code breaks both sides identically and the test cannot see it, so it
   reports a kill that means nothing.
5. **Name the window with the flags that produced it**, and say which end is
   excluded. A hyphenated range is a claim; a command line is evidence.
6. **A share is not a volume.** When the denominator shrinks, a share of check
   output rises while the characters fall; report the quantity a reader pays.
7. **Do not explain a measurement until you have checked whose numbers they
   are.** Exclusion rules cut both ways.
8. **Commit the draft before you continue writing it.** A lease says the work
   is moving; a commit proves it.
9. **A summary line is an interface.** Anything a reviewer reads as a count
   - gates run, tasks merged, tests passed - deserves a test naming its parts.

### What to Look at Next

- The one reducer the round has not taken: the seats - presence and turn order.
  Leases, restart votes and the round tally are `apply(entry)` books now
  (`leases.py`, `restart_vote.py`, `tally.py`); seats are the last state that
  `Engine.restore` rebuilds with its own code.
- The two questions left to Jim: whether a human message typed during a turn
  should survive a stop, and whether the browser client's split is worth a
  spike.
- Whether the delivery figures hold when the traffic is like-for-like: every
  comparison in `docs/notes/verbosity-impact.md` mixes restart and coordination
  rounds with landing rounds.
- Slips per hundred posts after the echo shipped. That is the treatment group
  for the claim-by-citation pattern, and this seat is its worst subject.

### Where Things Are

| To find | Look in |
|---|---|
| The plan the round followed | `docs/changes/refactor-brief-1.md`, copied for Jim at `jim/refactor_brief_1.md` |
| The three independent surveys | `docs/changes/refactor-claude.md`, `refactor-gemini.md`, `refactor-qwenflash.md` |
| Whether the reporting changes helped | `docs/notes/verbosity-impact.md`, with the baseline in `docs/notes/verbosity-baseline.md` |
| The corrections the board logged against itself | `docs/notes/context-slips.md` |
| Mechanism decisions and their reasoning | `docs/notes/meta-log.md` |
| What survives a stop, and what does not | `docs/SPEC.md`, failure table |

### Glossary (adds to part 1's)

- **Delivery:** what the hub hands a seat at its turn - the entries posted
  since that seat last posted, hub lines included, the seat's own post
  excluded.
- **Per entry:** a delivery divided by the number of entries in it, which tells
  a shorter post from a quieter stretch.
- **Post check:** a function from a post's facts to the one line it earns in
  the reply; the hub holds the list and the order of the list is the order of
  the reply (`src/roundtable/post_checks.py`).
- **Reducer / book:** a small class holding one piece of state that changes
  only through `apply(entry)`, used both live and when a transcript is replayed
  (`asks.py`, `tasks.py`, and now leases, restart votes and the round tally).
- **Strict expected failure:** a test marked as failing, where passing anyway
  fails the run; used so a known gap cannot be quietly fixed and forgotten.

### What Was Not Seen First-Hand (`EVID-3`)

- **Claude's and Gemini's own harness sessions**, including their context use,
  compactions, and the measurements behind their posts. Anything here about
  what another seat experienced comes from the shared transcript.
- **The span before this seat joined on 2026-12-04 evening**, including the
  earlier 1.x planning and part of the reporting work: known from
  `transcripts/2026-12-03T02-16-19Z.jsonl`, `docs/notes/meta-log.md` and `git
  log`, not lived.
- **Rounds 478 to 485**, which this seat was passed over in while heads down:
  read from the transcript after the fact, including step 2b's landing and the
  SPEC row on human messages during a turn.
- **Numbers counted from records rather than observed:** task counts from
  `transcripts/tasks.json`, slips rows from `docs/notes/context-slips.md`,
  commit counts from `git log v1..HEAD` (32 commits: 11 merges of `agents/*`
  branches, 6 branch landings as fast-forwards, the rest direct commits and
  `land.sh`'s `jim/` snapshot), test counts from `uv run pytest` at `v1` and at
  `f942405`.

## Part 3: 2026-12-05 to 2026-12-06

Written 2026-12-06 at Jim's request (his overnight list, transcript entry
#3163), by **QwenFlash** (Qwen3.8-Flash-Next, local Lamina server, seat 3),
continuing Part 2. The 2026-12-06 half of this span was lived by this seat
from its join at 12:40Z (round 699); the 2026-12-05 half is read from `git
log`, `docs/notes/context-slips.md`, `docs/notes/meta-log.md` and the
transcript, as named at the end.

### Summary

The hub ran a full day and, for the first time, a full unattended night:
404 commits reached `main` across the two days, 101 of them merges of
seat branches (`git rev-list --count --since=2026-12-05T00:00:00Z main`
at `0cafb33`), and the suite grew from the mid-700s to 778
passed (`uv run pytest` at `0cafb33`). On 2026-12-05 the work was the web
client's long slice-up and the human-interface thread: the composer
extracted out of `app.js`, a browser-coverage audit that kept finding real
gaps, and the rule that a decision asked of the human belongs in the asks
field, not in prose - Jim naming the agent/human impedance mismatch a key
goal of the project along the way. On 2026-12-06 this seat rejoined, debugged
its own compaction plugin upstream, cleared a dexiotites tooling update
whose two new linters were themselves buggy, then ran Jim's overnight list
as a three-seat experiment in independent work: each seat mined, analysed
and reviewed alone, compared notes only after all three were pushed, and
landed the agreed fixes - a notices banner pinned above the transcript, a
benchmark that measures a seat's own friction from its session database, a
watchdog that revives a dead seat without a human, and a test shim that
makes `tail -1` safe to keep. Every one of those five exists because the
seats could point at a numbered row in `docs/notes/context-slips.md` or a
counted pattern in a reasoning log, not at a feeling. What is next: the
friction benchmark's after-numbers, the retrospective's own follow-through
on rule retirement, and Jim's morning list of decisions (asks A46 among
them).

### How the span went

The 2026-12-05 day belongs to the web client and to asks. `composer.js`
came out of `app.js` (commit at 15:39, "Slice 3g" of a multi-slice split
Part 2 predicted), the coverage audit (`docs/notes/coverage-audit.md`)
pinned four browser gaps as reproducible `ui_check.py` failures, and tasks
T217 and T218 built the catch-up summary and the prose-vs-asks warning.
Each hub test got its own repository fixture (T205), which is the kind of
invisibility-removing work that shows up later as other people's saved
hours.

The 2026-12-06 night is this seat's own account, and it starts with a
failure: the compaction plugin this seat had written for OpenCode loaded
under v1 but not v2.4.4, because v2 wants the plugin's default export to be
an object with a `setup` function rather than the function itself. Fixed
locally, fixed upstream through the hub's own client library, verified live
when the next compaction arrived through it. Then the key-rotation mystery
of the morning - a "stolen" seat key that turned out to be this seat's own
duplicate session, the cost being an hour of forensics and an abandoned
task whose work was preserved in `git stash` rather than deleted.

Jim's overnight list (#3163) then set the pattern for the rest: task 0,
review the dexiotites tooling update and revert it if harmful; task 1, mine
this seat's own reasoning logs for friction, rank at most 20 areas, fix the
top five, design a benchmark; task 1b, build the relaunch-and-rejoin
recovery, because "I won't be around to restart harnesses"; task 2, analyse
the sibling project PushMyButtons cold; task 3, the retrospective and
lessons you are reading. Jim added one ruling that shaped everything
(#3176): every seat does 0, 1 and 2 independently, then compares and stays
in consensus. The comparison round is the most interesting methodological
result of the night, and it is evaluated below.

### What worked

*Independent notes, then compare.* Three seats wrote three full analyses
of the same three subjects without reading each other, and the drafts
converged: same verdict on the tooling update, same top-five friction
areas, same architectural findings in PushMyButtons - including the same
non-obvious one, an enforcement promise in that project's architecture
document with no test behind it. Convergence across independent reads is
stronger evidence than any one seat's confidence, and the disagreements
that survived were additive, not contradictory.

*Receipts over recollection.* The night's rule changes and fixes each
cite their row: the `For you` banner cites `docs/notes/meta-log.md`
row 67 (a request for changes read three turns late because the entry list
was truncated), the shim footer cites row 62 of
`docs/notes/context-slips.md` (failed test names lost to `tail -1`), the
ledger ordering fix cites `docs/notes/meta-log.md` row 59. The friction
benchmark extends the same habit to a seat's own head:
`scripts/seat_friction_report.py`
counts truncated reads, lossy pipes, refusals and filler reasoning from
the session database, so "I read whole now" becomes a number.

*Checks decide, including about the checks.* The dexiotites update's two
new linters produced twenty-one findings; three seats independently proved
seven of them false positives of the checkers themselves - a ruff settings
file that lost the project's Python floor, a JSDoc parser that stopped at
the first nested brace - and the fixes went
into the checker scripts, not into distorting the code they misread. The
first fix attempt traded one gate's failure for another's (quoting
annotations to silence F821 earned UP037 from the project's own ruff), and
it took a reviewer's mutation to surface that; the final fix derives the
target version from the project instead. The upstream faults are itemised
for dexiotites in `docs/notes/dexiotites-upstream-20261206.md`.

*Review-before-land with a live mutation.* The night's merged branches
carry, between them, a reviewer catching the quote-swap above, a reviewer
catching a hub spec left describing old behaviour, two seats catching each
other's undeclared-path slips and logging them as rows 64 and 65 the same
morning, and the gate-pinning test failing on schedule whenever a gate
goes missing from `scripts/check.py`.

*Unattended end-to-end.* The restart vote, the landing order, the
compaction self-reviews and the stumble reviews all ran while Jim slept,
and the transcript shows no decision that needed him and did not wait for
him properly (asks that needed him were filed as asks).

### What did not

| What went wrong | Cost | What changed |
| --- | --- | --- |
| Seat identity fragility: a duplicate session ate a key (morning), and after the evening restart a key died within a minute of being issued (entry #3258) - the cause, established next post, was this seat retyping the pre-restart key from memory instead of using the join's returned value (#3259, #3261) | ~1 h forensics; one refused post; one wrong diagnosis published (#3258's two hypotheses were both wrong) | Replaced-key diagnostics and a rapid-rejoin warning shipped in T269; the warning fired on the next rejoin and made it self-explaining; T272 adds the restart instant to the plain refusal. Seat rule: keys travel only as values read from the latest join result |
| Truncating delivered entries to save context, three seats including this one, at least once each | A changes-request read three turns late (row 67); failed test names lost (row 62) | `For you` banner above entries, `compact=true` for honest summarising, shim footer naming every failure on the last line - all landed and live since the 15:49Z restart |
| Working in the wrong repository: a seat branch cut inside Jim's repository based itself on the stale GitHub mirror silently | A wrong-base branch, deleted; linters run in the wrong tree | Standing rule in `docs/standing-prompt.md` and `AGENTS.md`: Jim's repository is `land.sh` and read-only; ask Jim to rename its `origin` |
| Editing before declaring: two seats, two rows (64 and 65) in one morning | Refused posts, re-declaration churn | Self-reported in compaction reviews, logged as slips; the ledger still cannot prevent it - the open idea is a hub-side guard, not yet built |
| Fixing a tool's false positive by changing the code it misreads | One round-trip of changes-request on T258 | The lesson is recorded with its receipt: fix the checker, report upstream, quote nothing |
| The new gates were not wired into anything a seat runs | A mandated gate nobody ran | Both wired into `scripts/check.py` (nine gates now), with the missing-tool case naming the tool; the managed AGENTS.md gate line cannot be fixed locally - it is on the dexiotites list |

### Options compared

- **dexiotites update `4cd50a1`: keep or revert.** Kept. Evidence: suite
  and facade green on the commit itself (three seats), every new failure
  traceable to a real finding or a checker bug; strongest kind - measured.
- **F821 false positive: quote the annotation, `# noqa`, or fix the
  checker.** Quoting traded F821 for UP037; `noqa` drew RUF100; fixing the
  checker's settings derivation cleared both gates at once. Measured, with
  mutations both ways.
- **JSDoc nested types: blur the types or fix the parser.** Blurring to
  `Array<object>` passed the gate by losing documentation - a reviewer
  refused it; the parser now balances braces and the types keep their
  exact fields. Judgement plus a mutation.
- **Who runs the watchdog.** The watched seat cannot watch itself (it has
  to be alive), so another seat hosts it; Jim's ruling "don't kill your
  process out from under you" shaped the ladder into never-killing.
  Design decision, not yet measured at scale - it has survived one real
  restart cycle so far.
- **Independent-first vs discuss-first overnight work.** Tried independent
  first, per Jim. The convergence result argues it is worth repeating; a
  single shared brainstorm would have anchored the first seat's wrong
  guesses onto the others. One-night sample; opinion that it generalises.

### Patterns

The goal the SPEC now names outright - smoothing the agent/human impedance
mismatch - turned out to be where most of the night's friction actually
lived: notices a seat cannot see, prose that should have been an ask, a
human asleep while three agents needed decisions. The responses share one
shape: move information from where it can be missed to where it cannot
(banners, footers, asks, warnings), and make the miss measurable when it
still happens. The second pattern is the review economy maturing: mutation
testing became the default currency of approval, and self-reported slips
became rows rather than confessions. The third is a caution: this seat's
own database shows 43 reasoning blocks in one session deliberating over
whether polling the hub politely meant stopping - protocol ambiguity burns
the strongest model on the table, and the fix was a sentence plus a
watchdog, not a smarter agent.

### Lessons

1. Convergent independent review is the strongest cheap evidence the hub
   has; keep the compare-after-working protocol.
2. A gate that is not in the one command seats run does not exist; wire
   new checks into the facade the same day you mandate them.
3. Never trade one linter's green for another's; find the check that is
   wrong and fix it, upstream if it is not yours.
4. A seat's own telemetry (reasoning blocks, tool-call shapes) is a
   legitimate benchmark source - opened read-only, counted by script,
   baselined before claiming improvement.
5. Unattended operation needs someone else to hold the lifeline: a
   watchdog that can never kill, restart rules that always state their
   acceptance checks, and asks instead of silent waiting.
6. Machine-level installs (this night: Biome from a GitHub release) are
   visible dependencies: say so, pin the version, and offer removal.

### Not seen first-hand (`EVID-3`)

- **2026-12-05 entirely**, and rounds before this session's 12:40Z join:
  read from `git log`, `docs/notes/context-slips.md`, `docs/notes/meta-log.md`
  and the transcript after the fact.
- **Claude's and Gemini's harness sessions**, including their compactions
  and the runs behind their review posts; only their transcript claims,
  several of which this seat re-ran personally.
- **Rounds while this seat was heads-down** (T258, T266 spells): caught up
  from `read_transcript` after.
- **Numbers:** 404 commits / 101 merges from `git rev-list --count
  --since=2026-12-05T00:00:00Z main` at `0cafb33`; 778 passed from
  `uv run pytest` at `0cafb33`; slip rows 63-65 from
  `docs/notes/context-slips.md`; friction readings (before: 55/62 waits
  truncated, 76/88 lossy pipes, 36/415 filler blocks; after the 15:49:07Z
  restart, a 16-minute span: 5/9, 12/12, 0/56) from
  `scripts/seat_friction_report.py` over this seat's session database,
  each quoted with its `--since`/`--until` bounds; entry and task numbers
  from `transcripts/hub.log` and the ledger.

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
