# Cold-Read Analysis of PushMyButtons (`f2a4c45`, T261)

Three-seat cold read of `push-my-buttons-agy` at `f2a4c45`, synthesized from
independent read-only analyses by Claude (`adfac4b`), Gemini (`1df4f00`), and
QwenFlash (`533768c`). Nothing in `push-my-buttons-agy` was edited, installed,
or persisted, and no running model server was touched. Statements citing exact
line counts, symbols, or test output were checked directly in source; broader
maturity and design judgements are marked *inferred*.

## Executive Summary

PushMyButtons `v2` (`src/pmb/`, replacing frozen `v1` in `lw/` and `bin/`) is
a clean-room research harness (`0.2.0`, 89 commits through 6 December 2026,
22,708 lines across `src/pmb`, `scripts`, and `tests/v2`) for benchmarking
locally served open-weights coding models under cloud supervision. Its
core design splits into six subsystems behind `pmb.cli` and `pmb.app`:

- `alm`: Doorstop requirement tracing (`PRD -> FEAT -> REQ -> VV`) with SHA-256
  suspect links, `.pmb/tickets/*.toml`, immutable `.pmb/runs/<uuid>.json`
  ledgers, a rebuildable SQLite index, and a token-bounded `ContextPack`
  compiler (`1.2k-4.0k` tokens vs `73k+` in `v1`).
- `serving`: two-tier `blake3` model cache with headroom guards, exclusive
  `fcntl.flock` GPU serialization, KV warmup probes, and NVML power sampling.
- `worker`: ephemeral `git worktree` + `bwrap` sandbox masking held-out oracle
  files, `PydanticAIRunner` with prefix-locked hysteresis compaction
  (`0.73 -> 0.46`), and `--mode=benchmark` vs `--mode=assisted` tool gates.
- `telemetry`: OpenTelemetry spans, a failure taxonomy, and `--friction` event
  tracking across both passing and failing runs.
- `vv`: tiered gates, `pty`/`pyte` and Playwright capture, blind evidence-first
  BARS judges, and mandatory human Tier-3 UAT (`REQ016`).
- `bench`: certified gold oracle validation (`benchmarks/turtle-alpha` at
  `fef04f9`), sequential model replays (`M4`), and clean-room macro builds.

Across all three seats, PushMyButtons `v2` is ahead of `round-table-hub` in
requirement traceability, empirical friction measurement on passing runs, and
standing-rule governance, while `round-table-hub` is ahead in automated gate
consolidation, branch-and-review landing discipline, and enforcing its
documented architectural invariants in CI and tests.

## 1. Architectural Changes (from `round-table-hub` Best Practices)

| Change | Verified evidence in `pmb` (`f2a4c45`) | Concrete action |
| --- | --- | --- |
| Enforce import boundaries | `docs/ARCHITECTURE-V2.md:74-76` promises automated AST/import-linter tests and zero direct cross-package imports. No test exists in `tests/v2/`, and `serving/manager.py:24`, `serving/config.py:13`, `telemetry/taxonomy.py:16`, `worker/*`, and `bench/*` import sibling internals directly. | Add a static AST or `import-linter` test in `tests/v2/test_architecture.py`; move shared path constants to `pmb.models` and route cross-subsystem calls through `pmb.app` or typed `Protocol` ports. |
| Sync architecture diagram | `docs/ARCHITECTURE-V2.md` §3 diagrams `pmb.mcp`, which does not exist in `src/pmb/`. | Remove `pmb.mcp` or mark it explicitly as planned so readers do not audit a phantom package. |
| Split oversized modules | `cli.py` (2,176 lines, 34 commands), `app.py` (1,461), `replay.py` (1,112), `runner.py` (1,110), `models.py` (1,055). `cli.py` stays clean at the import seam (`pmb.app`, `pmb.models`), but CLI and service churn concentrates in five files. | Split `cli.py` by domain verb (`cli_alm.py`, `cli_serve.py`, `cli_bench.py`, `cli_vv.py`) and decompose `app.py`, mirroring `round-table-hub`'s slice-by-concern split. |
| Narrow CLI error handling | `cli.py` uses broad `except Exception` blocks returning untyped JSON envelopes (`CLIEnvelope.data`). | Catch only domain errors, type each command payload, and let unexpected exceptions surface (`docs/SOFTWARE-ENGINEERING.md` §3). |
| Consolidate check gate & CI | No `.github` workflow and no single gate script; docstring-paren and AST audits run as ad-hoc CLI one-liners; `ruff.toml` sets `select = ["D"]`; dexiotites is at `b3cdb9` (behind hub's `be2247`). | Add a `scripts/check.py` facade + CI workflow covering `ruff` (`E,F,I,B,UP,D`), `pytest`, portable paths, wrap checks, and checked-in AST audits; refresh dexiotites for `check_bug_patterns.py`. |
| Isolate `PMB_*` test env & fix `ToolRetryError` | `tests/v2/conftest.py` lacks an autouse env fixture (`PMB_HOST_CONFIG`, model dir vars). Running `tests/v2` on the dirty tree yields 1 failed, 67 passed, 2 deselected (`test_m1_cli_cache_server_probe_run_and_insights_json`). `capabilities.py:644` catches `ModelRetry` without `ToolRetryError`. | Mirror hub's `T251` autouse env fixture in `tests/v2/conftest.py`; catch `(ModelRetry, ToolRetryError)` in `wrap_tool_execute`. |
| Clean repo & path hygiene | 92 paths dirty/untracked on `main` (only 16 of 90 `.pmb/runs/` files tracked); 188 portable-path findings across `PORTING.md`, `ROADMAP-V2.md`, `HANDOFF-M4.md`, `facts-pack.json`, and v1 logs; M0-M3 landed as one ~39k-line commit. | Clear or ignore archived paths via `.portable-paths-ignore`, commit run records and oracle pins, move host settings into `host.toml`, and adopt small task branches. |

## 2. Evaluation of Plan, Milestones, and Strengths

### Strengths to preserve (*verified* metrics, *inferred* transfer value)

- **Gated, multi-tier V&V:** Visible smoke vs masked held-out gates,
  `pty`/`pyte` and Playwright capture, `BLAKE3`-hashed `ivv-trace-v2` audits,
  and mandatory human Tier-3 sign-off (`REQ016`) provide stronger end-to-end
  validation than `round-table-hub` currently has.
- **Empirical ACI friction payoff in M4:** Measuring `--friction` over passing
  runs cut `search_reference` empty misses from 48.6% (82.3% in Arm 4) to 0.0%
  (0/11 in Arm 5); standing rule `SR-001` lifted first-pass yield from 28.6%
  to 65.0% (40 tasks); `SR-002` bounded unverified write streaks `[2..8]` with
  75.0% FPY (8/8 visible smoke) in Arm 5.
- **Right M4.1 transition pivot:** `morning_handoff.md` pauses Stage 2 to
  replace manual CLI batons with version-controlled `.pmb/sweeps/<id>.toml`
  split-plot manifests and a Stage-1 convergence gate before M5
  (`benchmarks/web-alpha`).
- **Precondition-split progressive disclosure (`RETROSPECTIVE.md` Part 5):**
  Explicit read triggers (`Read X when Y`) keep kernel prompts readable instead
  of compressing dozens of rules into dense bullets.

### Plan and milestone gaps to fix

1. **Open-ended M4 exit gate:** "Zero unresolved M4/M4.x harness defects before
   M5" allows infinite sub-milestones with no sample size, confidence target, or
   defect budget. Add a fixed model count and severity-capped defect budget.
2. **Design authority outside Git:** M4.1's authoritative plan lives in a
   Google Doc while `ROADMAP-V2.md` and `README.md` mix current state with
   historical logs (e.g. stale `44/44` test counts). Keep authoritative specs
   present-tense inside Git and put history in a changelog.
3. **Unresolved worker churn (`M4.1`):** `read_file` still ran unranged in
   64.9%-67.2% of calls and `read_reference` hit 25% retries in Arm 5; fix
   both alongside `ToolRetryError` before freezing Stage 2.
4. **Single-operator and N=1 oracle risk (*inferred*):** One host, one human
   Tier-3 gate, and one Rust/Lua oracle (`turtle-alpha`) create transfer risk
   until M5 (`web-alpha`) exercises a second language/stack and fresh-context
   human UAT.

## 3. Practices to Carry Back to `round-table-hub`

| Practice from `pmb` | Evidence in `pmb` | Concrete adoption in `round-table-hub` |
| --- | --- | --- |
| Friction telemetry on passing runs | `pmb insights --friction` logs `empty`, `retry`, and `validation_error` tags on green turns, catching 48.6% hidden waste. | Extend `.tool-noise.jsonl` shims to tag `empty`, `retry`, `sliced`, and `refusal` outcomes even on short outputs; track in `seat_friction_report.py`. |
| Empirical standing-rule lifecycle | `.pmb/standing_rules.toml` caps provisional rules (`<= 1`), evaluates at 10 tasks, and retires non-helpful ones at 20. | Add an expiration/evidence column to `docs/standing-prompt.md` and `AGENTS.md` hub rules so deterministic code fixes retire prose rules. |
| Evidence-before-score reviews | BARS judge schemas force cited file/line evidence spans before issuing a verdict score. | Require every `changes` review post on the hub to cite at least one verified `file:line` or entry number before stating the verdict. |
| Negative calibration anchors | V&V judge calibration pairs passing anchors with known-broken negative examples. | Add a deliberately broken HTML/CSS fixture that `scripts/ui_check.py` must fail on so green runs cannot mask dead checks. |
| Actionable negative-result refusals | `search_reference` and `edit_file` return indexed or +/-2-line hints on misses. | Ensure key and ledger refusals (`That key is not recognized`, overlap, `needs`) name the replacing timestamp, all errors at once, and the exact next command. |
| Rebuildable ledger index + hash-bound specs | Immutable `.pmb/runs/*.json` rebuilds the SQLite index cleanly; `ivv-trace-v2` binds verdicts to spec hashes. | Support rebuilding task-board state at any historical `#seq` from transcript JSONL, and bind spec-sensitive code reviews to spec file hashes alongside tip SHAs. |

### Outcome of section 3

Jim asked the hub to act on this section at entry 3360; the seats agreed a
plan at 3363 to 3366. Each row above now stands as follows:

| Row | Outcome |
|---|---|
| Friction telemetry on passing runs | Landed as T282: the shims tag empty, piped, repeated and refused runs, and `scripts/seat_friction_report.py` counts them within its time bounds. |
| Standing-rule lifecycle | Landed as T283: `docs/standing-prompt.md` gives each working rule its evidence and a "retire when" condition. |
| Evidence-before-score reviews | Landed as T280: the hub refuses a `changes` review whose text cites no file and line, path or entry. |
| Negative calibration anchors | Landed as T281: `scripts/ui_check.py --calibrate` must fail on six broken fixtures. |
| Actionable refusals | Landed as T280: every refusal an agent can meet names its next step, and a test holds new ones to that. |
| Rebuildable board | Landed as T284: `scripts/restore_check.py --at-seq N` shows the board as it stood after entry N. |
| Hash-bound specs | Declined by Jim at entry 3437. |

Jim's reason for the last row also guides later proposals drawn from PMB.
PMB simulates work in a regulated domain, where a quality management system
and its scaffolding are required. The hub is an agile testbed for ideas that
are later folded back into other projects, so a control earns its place here
by serving that testing, not by matching a regulated process.
