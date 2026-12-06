# Deterministic output filters and tool wrappers

Noisy repository scripts run through thin wrappers in `scripts/wrap/` so agents
receive short DTO summaries while failures preserve every diagnostic line. Each
wrapped run appends raw versus emitted byte and line counts to the git-ignored
`.tool-noise.jsonl` telemetry file.

## Wrappers

- `./scripts/wrap/ui_check [args...]`: collapses passing `PASS ...` browser
  checks into a single count while keeping saved screenshot lines and all
  non-`PASS` failure lines whole.
- `./scripts/wrap/restore_check [args...]`: strips `uv` environment setup noise
  from `scripts/restore_check.py` while keeping the `restore ...` line and any
  replay error trace whole.
- `./scripts/wrap/land [args...]`: strips `uv` and `pytest` progress chatter
  from `./land.sh` while keeping merge, snapshot, hold, slip, and failure lines.
- `./scripts/wrap/run <tool> [--] <command...>`: generic wrapper for any other
  command. It prints the raw output unchanged while logging raw line and byte
  counts so newly noisy commands surface automatically.

Override the log file location with `ROUNDTABLE_NOISE_LOG` if needed, or pass
`--json` to `scripts/tool_filters.py <tool> --json -- <command...>` to read the
structured `ToolReport` DTO directly.

## Daily and weekly noise report

Inspect `.tool-noise.jsonl` with:

```bash
python3 scripts/noise_report.py --mode auto
```

- **Daily new-command watch:** shows every wrapped tool not yet in
  `KNOWN_FILTERS` until either a filter is added for it or seven full days pass
  without a noisy run (`>= 40` lines or `>= 4096` bytes).
- **Weekly baseline:** summarizes trailing seven-day run count `n`, median and
  maximum raw lines, raw bytes, and bytes saved for every wrapped command.

## Adding a filter and upstreaming

Add new deterministic filters in `scripts/tool_filters.py` under `KNOWN_FILTERS`
and verify passing and failing outputs preserve every diagnostic line. Once
proven in live sessions, the DTO shapes in `scripts/check.py` and
`scripts/tool_filters.py` follow `docs/SOFTWARE-ENGINEERING.md` section 12 for
upstreaming to dexiotites.
