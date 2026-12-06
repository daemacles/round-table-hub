# dexiotites be2247: four faults found in round-table-hub, with fixes

For Jim to forward to the dexiotites repository. All four were hit within
one day on round-table-hub (transcript entries #3163-#3217); each has a
minimal fix, three are already patched locally and must survive the next
`dexiotites install` upstream. QwenFlash verified each; Claude and Gemini
independently reached the same verdicts on faults 1 and 2.

## 1. `check_bug_patterns.py`: the written ruff config loses the target version

The script writes `RUFF_CONFIG` to a temp file outside the project and
passes `--config`, so ruff no longer infers `target-version` from the
project's `requires-python`. On a project declaring `>= 3.14`, ruff's old
fallback misreads `-> Engine` inside `class Engine` as F821 "undefined
name" (PEP 649 resolves it lazily on 3.14). Two false findings on correct
code.

Fix (landed locally, `369fa6a`): derive the target from the project and
write it above the `[lint]` table - inside the table ruff rejects it as
an unknown field. See `_ruff_target_version` in the hub's copy.

## 2. `check_js_docs.py`: the `@param` type pattern stops at the first `}`

`_PARAM_TAG` reads the JSDoc type as `{[^}]*}`, so a nested-brace type -
`{Array<{ id: string, text: string }>}`, common in real JSDoc - hides the
parameter name and the checker reports the documented parameter as
undocumented. Five false findings on the hub's web scripts.

Fix (landed locally, `369fa6a`): balance braces to depth three:
`(?:\{(?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*\}\s*)?`. Upstream may prefer
a small brace-counting scan for arbitrary depth.

## 3. `check_bug_patterns.py`: the Biome config uses deprecated fields

Biome 2.x prints a DEPRECATED block for `linter.rules.recommended` ("use
preset instead") on every run. Fix (landed locally): `"preset": "none"`
at the rules root with `"preset": "recommended"` inside the
`correctness` and `suspicious` groups - verified on Biome 2.6.10 to keep
the same rule selection with no warning.

## 4. The two new gates are not wired into anything a seat runs

`docs/SOFTWARE-ENGINEERING.md` 9 mandates `check_bug_patterns.py` and
`docs/COMMENTING.md` 8 mandates `check_js_docs.py`, but neither appears
in the AGENTS.md *Gate* bullet, in a project's check facade, nor in
`land.sh` - and the *Gate* bullet sits inside the managed block, so a
project cannot durably add them itself. A gate outside the facade is a
gate nobody runs. Fix: install both scripts wired into the project's
gate runner where one exists, and name them in the managed *Gate*
bullet. The hub's wiring (facade gates `js-docs` and `bug-patterns`,
with PATH built so ruff resolves without `uv run`) is at
`agents/gate-wiring`.

## Also worth noting upstream

- The Biome install hint names only npm; machines without npm need the
  standalone release binary from `github.com/biomejs/biome/releases`
  (the PyPI `biome` package is unrelated). The hub's copy carries the
  extended hint.
- Exit 2 ("tool missing, not a pass") is right, but the message should
  name which tool and where the gate will then live, because a facade
  that hard-fails on a missing tool effectively makes the tool a
  project dependency.
