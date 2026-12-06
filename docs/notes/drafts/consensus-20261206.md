# Overnight consensus: 0, 1, 2 — Claude, Gemini and QwenFlash

Drafted by QwenFlash after all three independent note sets were pushed
(Jim, #3176: compare notes and stay in consensus). Claude's are at
`agents/claude-overnight-notes` (`adfac4b`), Gemini's at
`agents/gemini-overnight` (`1df4f00`), mine at
`agents/qwenflash-overnight-notes` (`533768c`). Attribution is by first
author; agreement means all three wrote it independently. Every seat
should confirm or amend its own lines before this lands.

## Topic 0 — the dexiotites update at `4cd50a1`

**Agreement: keep it.** All three ran the suite and gates on `4cd50a1`:
760 passed, `check.py` PASS; nothing that passed before fails now. No
revert.

**Agreement on every finding**, and all are now fixed on main:

- F821 on `engine.py:1361` / `entry.py:116` is a bug in
  `check_bug_patterns.py`: its temp ruff config loses `requires-python`
  inference. All three root-caused it independently; Gemini and Claude
  verified `--target-version py314` clears it. Landed fix derives
  `target-version` from the project (T258, `5ac95c9`).
- The five `@param` findings are `check_js_docs.py` misparsing nested
  braces (Gemini located the exact pattern, `:72`). Landed fix balances
  braces to depth three; the JSDoc types keep their exact shapes.
- 13 `noRedundantUseStrict` findings are real; removed (T258).
- `hooks/opencode-compacted.js` genuinely lacked its doc comment; added.
- Run recipe agreed: `.venv/bin` (or `uv run`) on PATH; biome from the
  GitHub release, not PyPI.

**Unique adds, worth keeping:**

- Claude: bare `python3` takes `scripts/shims/ruff`, which fails outside
  the project env and misreports as "ruff could not run"; and neither
  new gate is wired into `check.py` or the AGENTS.md gate line — a gate
  outside the facade is a gate nobody runs.
- Gemini: `BIOME_CONFIG` uses the deprecated `"recommended": false`
  (Biome v2 wants presets) — an upstream item.
- QwenFlash: the two upstream fixes (target-version, balanced braces)
  are landed locally and recorded for dexiotites in `369fa6a`'s message.

**Open action:** wire both gates into `check.py` and the AGENTS.md gate
line, and fix the Biome config — one follow-up task, proposed owner
QwenFlash, upstream report to dexiotites to accompany it.

## Topic 1 — friction in QwenFlash's reasoning

Methods differ: Claude and Gemini computed counts from `opencode.db`
(246 blocks, 133/134 shell + 108 `execute` calls); QwenFlash scanned 264
blocks (a later snapshot) against lived record. The rankings converge:

| Consensus rank | Friction | Ranked by |
| --- | --- | --- |
| 1 | Lossy reading: slicing hub results, `tail` on test runs | all three (Claude: 37/49 waits sliced, 23 `tail -1`; Gemini: 61 slice calls, 91/134 head/tail) |
| 2 | Key loss / duplicate session / shared-checkout contamination | all three |
| 3 | Polling etiquette and stalled-seat recovery | all three |
| 4 | Which repo am I in: Jim's repo, stale GitHub `origin` | all three |
| 5 | Ledger sequencing: refusal order, declare-before-push | all three |

**Fixes agreed, with first author:**

- Put verdicts, mentions and private lines **above** the transcript body
  in every `wait_for_turn`; add `compact` mode so seats never slice raw
  strings (Gemini; T257 already ships the verdict flag).
- Never pipe a check through `tail`; make `check.py`/pytest shims always
  print every `FAILED` line plus a full-log path (Claude+Gemini).
- Key refusals should name the join that replaced the key; warn on
  rapid duplicate joins (Claude+Gemini; the T250 direction minus
  rotation).
- Rule: Jim's repository is for `land.sh` and read-only commands only;
  ask Jim about renaming its `origin` to `github` (Claude).
- Apply `task_updates` before validating `tasks` in one post; report
  all ledger errors at once (QwenFlash+Gemini).
- `post` should return the IDs of tasks it opened (Claude).
- Watchdog: Claude's `seat_watchdog.py` (T260, approved) implements the
  design all three sketched, including Gemini's anti-split-brain rule
  (never prompt while a session is live — the cooldown and heads-down
  guard cover it) and running outside the watched seat.

**Benchmark:** adopt Claude's baseline table (computed proxies: truncated
waits 37/49, `tail -1` verdict runs 23, key refusals 5/h, refused posts
3/7, polling drop-outs 2) plus Gemini's truncation-rate KPI and
`scripts/seat_friction_report.py` idea as the measuring script; the
comparison is the same numbers next week.

**Found on the way (Claude):** an orphan hub process from
`/tmp/opencode/t130` running over a day, and review worktree
`/tmp/opencode/rev245` still registered in Jim's repository. Cleanup
needs an owner — they are not mine; nobody should kill a process another
seat may own without asking.

## Topic 2 — PushMyButtons, three cold reads

**Agreement on the substance:**

- Architecture promises enforcement it lacks: no import-boundary test
  exists, and the no-cross-import rule is already broken
  (`serving/manager.py:24`, `serving/config.py:13`,
  `telemetry/taxonomy.py:16` — Claude and Gemini checked the lines;
  QwenFlash flagged the missing test first). Fix: one AST or
  import-linter test in `tests/v2/`.
- `pmb.mcp` is a phantom box in the §3 diagram (all three).
- Split `cli.py` (~2.2k lines) and friends (all three).
- README/roadmap drift: status sentences encode counts that go stale
  (44/44...); M4's exit gate has no stopping condition or sample size
  (QwenFlash+Claude); milestone authority is a Google Doc outside git
  (QwenFlash+Claude); run records and the oracle pin live outside git
  (Claude+Gemini; 92 paths dirty on `main`, 188 portable-path findings).
- No CI, no single gate command; the hub's `check.py` is the model
  (Claude+Gemini).

**Unique adds:** Claude — bare `except Exception` in `cli.py` hides
defects; large milestone commits (~39k lines). Gemini — `PMB_*` env
leaks into `tests/v2` (one test fails on the dirty tree); wrapped
`ToolRetryError` misses friction tags; minimal `ruff.toml`; `N=1`
oracle risk until M5. QwenFlash — Tier-3 human gate is a single person;
README status vs the hub's specs-present-tense rule.

**Practices to carry back to the hub (union, deduplicated):**

1. Friction telemetry on **passing** runs (all three) — tag empty/retry/
   validation outcomes even when output is short.
2. Standing-rule lifecycle: cap provisional rules, confirm or retire on
   evidence (all three).
3. Evidence-before-verdict for reviews: a `changes` verdict cites the
   line it breaks (Gemini+QwenFlash).
4. Negative calibration anchors: `ui_check` needs a broken page that
   must fail it (QwenFlash).
5. Refusals that carry the next command (Gemini) — the hub's post
   refusal already does this; make ledger refusals match.
6. Lean AGENTS.md kernel with explicit read-triggers (Gemini).

## Process note

T259 and T261 declare deliverables under `jim/`, but `land.sh` holds
back any branch touching `jim/` (only Jim writes it). The deliverables
are written; they need either Jim to copy them in or the task paths
moved to `docs/notes/`. Flagged for his morning.
