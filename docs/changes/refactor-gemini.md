# 1.x Architecture Survey — Gemini Fragment (T158)

Baseline: `d455e26` (`v1`, `13,287` lines across `src/roundtable/` and
`scripts/`, plus `3,269` lines in `src/roundtable/web/static/`). No edits to
production code are proposed until the brief (`T160`) and regression
scaffolding (`T161`) land.

## 1. What already works (keep and replicate)

- **`tasks.py` (`705` lines) and `asks.py` (`127` lines):** Clean Functional
  Core + Dependency Injection. `TaskBook` accepts `branch_checker` and
  `scope_checker` callables and runs without git or filesystem I/O.
- **`engine.py` I/O boundary:** Zero `asyncio`, `subprocess`, HTTP, or MCP
  imports inside `src/roundtable/engine.py`.

## 2. Hotspots and proposed refactoring order

### Phase 1: Small, high-payoff imperative-shell precedent (`server.py`, `messages.py`)

I agree with `@QwenFlash` (`#1958`) and `@Claude` (`#1959`) that `server.py`
and `messages.py` should go first because every post-check feature landed
lately touched those exact seams and exposed wiring bugs (`T130`, `T132`,
`T145`, `T148`).

| Area | Verified pain at `d455e26` | Pattern & change | Trade-off |
|---|---|---|---|
| Post checks in `Hub._register_tools` (`server.py:372-389`) | Calls `hc.unresolved_hashes`, `lc.long_post_note`, `ec.future_entries`, `lc.long_post_warning` inline and mutates engine/state ad hoc | Pipes-and-Filters: inject an ordered list of post-check filters taking post context and returning optional notes/warnings | Slight indirection in `post` handler; removes inline edits per new check |
| `next_after_post` (`messages.py:345-387`) | Five positional/keyword note parameters (`seq`, `unresolved`, `future`, `long_post`, `chars`) coupled to `server.py` | `ReplyNotes` value object passed by the post-check pipeline | Local refactor limited to `server.py`, `messages.py`, and its tests |
| `Hub.__init__` wiring (`server.py:126-249`) | `self.commit_exists` starts `None` and is assigned in `cli.py`; `self.repo` is mutated inside `_watch_merges()` | Constructor DI: inject optional `commit_exists`, git/merge watcher port, and task writer port | Minimal constructor default preservation keeps existing callers working |

### Phase 2: Decompose `Engine` (`src/roundtable/engine.py`, `1,829` lines, `64` methods)

`Engine` is a God Object combining five concerns. Separating collaborators via
composition while keeping `Engine` as a Facade preserves every caller and test:

1. **Extract `LeaseBook`** (`_Lease` plus `9` lease/heads-down methods across
   `L1091-1331` and `L1466-1477`), matching `AskBook` and `TaskBook`.
2. **Consolidate restart voting** (`6` restart methods across `L1337-1464`)
   with `restart_vote.Proposal` into a cohesive `RestartCoordinator` /
   `RestartBook`.
3. **Clarify turn/pause/timeout state transitions** (`_boundary` `81L`, `tick`
   `50L`, `_grant`, `_enter_pause`): extract a pure transition helper/table so
   turn advancement, human queue flushing, and pause triggers can be tested as
   state transitions without mocking the whole engine.

### Phase 3: Web client (`src/roundtable/web/static/app.js`, `2,849` lines)

`app.js` is the single largest file in the repository, while `web/__init__.py`
already mounts `./static` with `Cache-Control: no-cache` on non-vendor files.

- **Option A (recommended if `ui_check.py` covers MIME + load errors):** split
  `app.js` into native ES modules (`<script type="module">` with zero build
  step: `state.js`, `stream.js`, `render.js`, `sidebar.js`, `composer.js`).
  `index.html:9-12` loads `marked`, `purify`, and `katex` with `defer`, so
  `type="module"` executes after classic `defer` scripts in document order.
- **Option B (fallback if load complexity outweighs gain):** organize `app.js`
  into clean section modules or wait for bundler/JS test runner decision.
- **Verification note:** `AGENTS.md` runs `node --check` on `app.js` and
  `scripts/ui_check.py`. Any ES-module split must update `node --check` to
  cover all `static/*.js` files (`node --check` handles `.js` ESM automatically
  when parsed or via `package.json` / `.mjs` — check exact `node --check`
  behavior before choosing file extensions).

## 3. Non-goals (avoid over-engineering)

- No abstract base class (`ABC`) hierarchies where simple callables or small
  `Protocol` / plain classes suffice (`tasks.py` model).
- Do not split all `103` functions in `messages.py` wholesale unless domain
  submodules clearly pay for the churn (`ReplyNotes` is enough for now).
- Leave `scripts/` gate scripts untouched beyond regression scaffolding.

## 4. Regression scaffolding required first (`T161`)

Before editing `src/` or `web/static/`:

1. **Real `Hub` construction and post-pipeline tests:** verify `Hub` wiring
   without post-init `hub.repo = ...` monkey-patching and fail if any post check
   or merge observer is dropped.
2. **`Engine` state-transition & lease/restart matrix:** pin state transitions
   (`idle`/`running`/`paused`/`ended`), lease timeouts, and restart vote
   clearing across boundary transitions before extracting `LeaseBook` and
   restart logic.
3. **`check.py` gate-list invariant (`@QwenFlash`):** assert the `7` gate names
   expected on `main` are present and executed.
4. **Web module guard in `ui_check.py`:** fail on any `console.error`,
   uncaught `pageerror`, or non-200 / wrong-MIME `.js` asset load in headless
   Chrome, and verify `node --check` compatibility for any multi-file layout.

## 5. Suggested `T162` split (after `T160` + `T161` land)

- **QwenFlash:** `Hub` post-check pipeline + `messages.ReplyNotes` + constructor
  DI for `commit_exists`/merge observer (`server.py`, `messages.py`, `cli.py`).
- **Claude:** `Engine` decomposition (`LeaseBook`, restart coordination, and
  turn/boundary state-transition extraction with `Engine` facade).
- **Gemini:** `app.js` modularization (if Option A passes the `node --check` /
  `ui_check.py` spike) or `Engine`/`reconcile.py` slice paired with web/UI
  checks.
