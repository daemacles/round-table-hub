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

## PATH shims

Put `scripts/shims/` first on `PATH` so normal tool calls log automatically
without per-harness hook setup. The repository tracks `.venv-path` pointing at
`scripts/shims`, so shell hooks that read `.venv-path` on virtual-environment
activation prepend the shims automatically in every clone without per-repo
untracked files or `.git/info/exclude` entries. Otherwise, set:

```bash
export PATH="$PWD/scripts/shims:$PATH"
```

Included shims cover `pytest`, `ruff`, `uv`, `gh`, `node`, `ui_check`,
`restore_check`, and `land`. Shims strip `scripts/shims/` from child `PATH` and
set `ROUNDTABLE_IN_SHIM=1`, so nested calls inside another tool bypass shims
without recursing or logging duplicates. Set `ROUNDTABLE_SHIMS_DISABLE=1` to
bypass shims temporarily. Core shells and version control (`git`, `python3`,
`bash`) stay unshimmed so `tool_filters.py` and git helpers run unintercepted.
To add another command shim, link or copy the four-line launcher calling
`_dispatch` in `scripts/shims/`.

## Outcome tags

Every `.tool-noise.jsonl` record carries outcome tags beside the sizes, on
passing runs too, so `scripts/seat_friction_report.py` can count quiet
friction and not only failures: `empty` (the command printed nothing),
`piped` (stdout is a pipe whose reader is visible - the process holding the
read end as its stdin, what `cmd | tail` creates; `stdout_reader` names it,
while a terminal reads `tty`, a redirect `file`, and a harness that captures
bytes through an anonymous fd reads `null`, which is not piping a verdict
away), `retry` (the same tool and command line ran within the last 120
seconds), and `refused` (the command never started, exit 126 or 127).
`argv` is recorded truncated to 160 characters, which is what lets retries
match. Records written before the tags existed count as runs only, so old
telemetry cannot fake a tag.

Each record also carries `seat`, the seat that ran the command, read from
`ROUNDTABLE_SEAT` in its environment, or `null` when that is unset. Export it
in each seat's harness as shown under `docs/setup/`, the same variable the
compaction hooks read (`docs/compaction-hooks.md`); the friction report then
prints runs by seat, counting a record without one as `unnamed`.

`scripts/check.py` writes one record per run, as tool `check`, because no shim
wraps it when it is started with `python3`. Started through a shim, as
`uv run python scripts/check.py` is, it writes none: the shim's record already
counts the run (`ROUNDTABLE_IN_SHIM`), so a run is never counted twice.

The `uv` shim records a repository gate by the gate's own name, not as `uv`:
`uv run python scripts/ui_check.py` is logged and filtered as `ui_check`, and
likewise `restore_check` and `check` (`GATE_SCRIPTS` in
`scripts/tool_filters.py`). A gate run with `--json` stays `uv`, so its
machine-readable output is never filtered.

A test run is recorded and filtered as `pytest`, whether it is started as
`uv run pytest`, as `uv run python -m pytest` or as a bare `pytest`. Context
is the cost the shims exist to cut, so a passing run shows only its tally line
and a failing run only what names and locates each failure (Jim, transcript
entry 7441). On a failure the filter keeps:

- each `FAILED` and `ERROR` line;
- each `E` line, which says what went wrong;
- each traceback location, such as `tests/test_x.py:12: AssertionError`;
- for an async test that failed inside an exception group, the innermost
  error and the last frame in this repository's code.

It drops progress dots, source lines, captured output and frames in
third-party code. A failed run with none of those lines, such as a crash at
collection, is shown whole, and the last line still names every failed test
with the file that holds the whole output. A run that lists tests, asks for
verbose or uncaptured output, asks for help or starts the debugger is shown
whole, because its output is the point or it needs a live terminal
(`_PYTEST_UNFILTERED` in `scripts/tool_filters.py`).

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
