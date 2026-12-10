# Isolated Traceability IV&V Audit Pack: SPEC.md
- audit_input_hash_blake3: `ff4bb67cb8640b5cfc8d485a8ee133e90fc64e8c6a76518d35ea46a42257233f`
- prompt_version: `ivv-trace-v3`

## Audit Instructions
Inspect ONLY the specification, Doorstop hierarchy, ticket boundaries, and
held-out verification plan below. Check strictly for six failure classes:
1. `omitted_clause`: Any clause, domain stratum, or enumerated tunable in the
   spec omitted from active requirements or tickets.
2. `weakened_invariant`: Any requirement narrowing a spec invariant, collapsing
   conditional or dual-mode rules such as wander-or-chase into single-mode patrol,
   dropping terrain strata such as shoals or deep water, or omitting alternate-screen
   restoration alongside cursor and termios cleanup.
3. `ticket_seam_gap`: Any ticket claiming requirements without writable targets or
   upstream dependencies needed to wire end-to-end behavior cleanly.
4. `common_mode_test_risk`: Held-out gates and protocol drivers coupled to internal
   implementation details, asserting unstated literals in worker-authored files
   such as arbitrary titles, default tunable numbers, exact HUD or log phrasings,
   fixed map coordinates, unstated domain-boundary zero mutations such as setting
   counts or distances to zero when SPEC.md does not authorize zero, viewport-size
   or single-seed sampling crops smaller than the rendered world, unstated entity
   spawn-radius or stationary-player proximity assumptions, single-object solver
   assumptions that freeze neighboring interactive objects, hardcoded terminal
   center columns such as cx=40 or pixel offsets not derived dynamically, or
   mocking qualitative judges.
5. `gold_plating`: Ticket constraints inventing libraries or internals left open by spec.
6. Also verify benchmark oracles include at least one `human` verification gate,
   explicit non-normative PCG morphology or spatial coherence checks where worlds
   are procedurally generated, and executable non-trivial `.pmb/conformance/*_conformance.py`
   positive-variant and negative-mutant suites whenever `hidden_oracle` gates exist.

Return a valid `TraceAuditVerdict` JSON object with `spec_clauses_checked >= 1`,
grounded `evidence_quotes`, `findings`, and `passed` set true iff zero blocking or
major findings exist.

## Authoritative Specification: `SPEC.md`
# Turtle Alpha — Clean-Room Specification (`TURTLE_SPEC.md` + `WORK_QUEUE.md` Reload Cleanup)


This specification defines the requirements for a Lua-scripted 2D terminal grid world engine. It is a **clean-room functional specification**: it states *what* the system must do and *which non-negotiable platform constraints* apply, while intentionally leaving library choices, internal data structures, exact Lua API schemas, and visual/UX polish to the implementer.

---

## 1. Goal & Non-Negotiable Constraints

Build a terminal engine in **Rust** that runs an **embedded Lua** runtime in-process, executes interactively on **Linux in a terminal**, and provides **automated verification** (`cargo test` plus a non-interactive smoke mode).

### Non-negotiable constraints
1. **Rust:** Implemented as a Rust binary project (`Cargo.toml` + `src/`).
2. **Embedded Lua:** Scripts execute via an in-process embedded Lua interpreter (never by spawning an external `lua` subprocess). Prefer a self-contained/vendored build so compilation does not depend on system-installed Lua development headers.
3. **Linux terminal execution:** Runs natively inside an interactive Linux terminal emulator without requiring a GUI window server.
4. **Automated verification:** Ships with an automated test suite (`cargo test`) and a bounded non-interactive smoke mode that run cleanly in headless/piped environments.

### Implementer freedom
- **No prescribed libraries or versions:** Choose any Rust crates, language/runtime versions, terminal backends, or file-watching mechanisms you judge best.
- **No prescribed Lua API syntax:** Design the cleanest, most idiomatic Lua script contract that satisfies the functional capabilities in §3 and supports the three required worlds in §4.
- **No prescribed visual layout or UX constants:** Screen dimensions, borders, color choices, camera smoothing, key-repeat tuning, and HUD formatting are yours to design for clarity and playability.

---

## 2. Architectural Intent & V2 Modularity Seam

Split responsibilities cleanly between the Rust host engine and Lua world scripts:

- **Rust host engine owns:**
  - Terminal raw-mode setup, non-blocking keyboard input, and guaranteed terminal restoration.
  - The main event loop, timing/pacing clock, and frame composition/rendering.
  - Authoritative storage of live world entities (positions, identifiers, visual keys, player designation).
  - Watching the active Lua script on disk and performing safe, atomic hot-reloads.
- **Lua world scripts own:**
  - World metadata (title, display density, pacing mode, optional fixed seed).
  - Visual palette (mapping terrain and actor keys to glyphs and colors).
  - Initialization logic (starting entities and initial world state).
  - Simulation rules (movement, collisions, interactions, AI, win/loss conditions, HUD updates).
  - On-demand viewport queries (producing the visible terrain grid for a requested bounding box).

> **V2 Extensibility Note (ECS Seam):** Keep Rust's entity storage decoupled behind a clean module boundary separate from Lua marshaling, terminal I/O, and rendering. A future V2 phase will evolve this entity store into an Entity Component System (ECS); keeping ownership and mutation cleanly isolated in V1 avoids rewriting the host–script bridge or terminal layer later.

---

## 3. Functional Requirements — Engine Capabilities

### 3.1 Command-Line Interface & Script Loading
- Running the binary with no script argument loads a default world script (`world.lua` in the working directory).
- Passing a positional script path overrides the default so different worlds can be launched from the CLI.
- Supports `--help` / `-h` usage output and returns clear, non-panicking errors on invalid CLI arguments or unreadable startup paths.
- Supports a bounded non-interactive smoke flag (e.g., `--steps N`) that initializes the world, advances `N` simulation steps without waiting for keyboard input, renders output safely even on non-TTY/piped streams, and exits cleanly with status `0`.

### 3.2 2D Grid World & Viewport Model
- **Unbounded signed coordinate plane:** Supports positive, zero, and negative integer `(x, y)` coordinates so worlds are not restricted to `(0, 0)`-rooted positive arrays.
- **Viewport-scoped rendering:** On each frame or view refresh, the host requests only the visible rectangular tile bounds around the active camera rather than materializing an infinite map in memory.
- **Layered composition:** Renders a terrain grid layer with live entities composited on top (preserving visual clarity when actors stand over varied terrain; entity palette entries that omit an explicit `bg` color inherit the underlying terrain tile's background cleanly instead of stamping opaque boxes).
- **Dual presentation density:** Supports script-selectable tile density — both wide square-proportioned tiles (e.g., two terminal columns per logical tile so rooms and islands do not look vertically stretched) and compact single-column tiles for dense simulations like cellular automata.
- **Player-driven and playerless worlds:**
  - When a player-designated entity exists, movement inputs control that actor and the camera follows the player across the world.
  - When no player entity exists, directional inputs pan the viewport camera directly across the plane, a visible center reticle/cursor indicates the focal cell, and context-action interacts with that cell.

### 3.3 Simulation Pacing Modes
World scripts declare how simulation time `t` advances:
1. **Turn mode:** Simulation advances strictly on player input (movement, wait, or context action); nothing moves while the player is idle.
2. **Tick mode:** Simulation advances automatically on a fixed time interval (`tick_ms` or `hz`), independent of user input; user actions fold into the next simulation tick (or trigger pause/step controls).
3. **Hybrid mode:** Simulation advances immediately on player input *and* fires ambient steps on a single uniform configurable idle period (`idle_ms`, e.g., `400 ms`) whenever no user input arrives; pressing a movement key steps `t` at once and resets the countdown for the next single-period `idle_ms` beat without introducing a secondary faster/slower rate switch.

### 3.4 Deterministic Seeding & Reset
- World initialization receives an integer seed that drives both Lua's random number generator and script-level procedural generation so a given seed replays identically.
- Scripts may optionally declare a fixed seed, or leave seeding to the host.
- Users can reset the active world back to `t = 0` with the **same seed** (to replay/retry) or reroll back to `t = 0` with a **fresh random seed** (to generate a new layout).

### 3.5 Interactive Terminal Controls & Hygiene
- Reads single keypresses immediately in non-blocking raw mode (no pressing Enter, no echoing raw keystrokes or escape sequences onto the grid).
- Supports intuitive controls for:
  - **Directional move / pan:** Arrow keys, `WASD`, and Vi-style `HJKL`.
  - **Wait / pass turn:** e.g., `Space` or `.`.
  - **Context action / interact / toggle:** e.g., `E` or `Enter`.
  - **Pause / resume clock** (`P`) and **single-step while paused** (`N`).
  - **Reset same seed** (`r`) and **reroll new seed** (`R`).
  - **Dismiss non-fatal overlay** (`Esc`).
  - **Quit cleanly** (`q` / `Q` / `Ctrl-C`).
- **Terminal safety invariant:** Interactive TTY sessions enter the alternate screen buffer (`DECSET 1049`, `\x1b[?1049h`) on startup so the prior terminal scrollback stays undisturbed. Terminal input attributes (`ICANON`, `ECHO`), cursor visibility (`\x1b[?25h`), and alternate-screen exit (`\x1b[?1049l`) *must* be restored cleanly on normal quit, `Ctrl-C`, EOF/closed stdin, broken stdout pipe, and unexpected panics — never leaving the user's shell stuck in raw mode, hidden cursor, or displaying the exited game frame.

### 3.6 Live Hot-Reload & Non-Fatal Error Isolation
- Monitors the active Lua script file for modifications while the engine is running (handling atomic editor saves cleanly).
- On a valid save, reloads the updated script in isolation and restarts the world cleanly at `t = 0` with clear visual confirmation in the UI.
- **Atomic error isolation:** If an edited script fails to compile, fails validation, or throws a runtime error during `init` or `view` (or during `step`):
  - The engine must **not** crash, exit unexpectedly, or spew raw stack traces across the terminal.
  - The previous valid world state remains frozen on screen while a readable, non-fatal error notice/overlay surfaces the Lua diagnostic.
  - Saving a corrected edit automatically recovers and resumes live simulation at `t = 0`.
- **Last-good backup cleanup:** Whenever a `<script>.last_good` backup copy exists on disk, completing a valid hot-reload deletes `<script>.last_good` so stale backup copies do not accumulate alongside clean scripts.
- **Output capture:** Lua `print(...)` calls inside world scripts are captured into the engine's message/event log rather than writing directly to stdout and corrupting the terminal frame.

### 3.7 Visual Presentation (High-Level)
- Renders in-place in the terminal without endlessly scrolling screen history.
- Displays:
  - The 2D tile viewport with distinct foreground/background colors and glyphs for terrain and entities.
  - A concise HUD showing world title, run state (`LIVE` / `PAUSED` / `ERROR`), pacing mode, tick counter `t`, active seed, player/camera coordinates, and script-reported status text.
  - A recent event/print message area.
  - A compact control legend tailored to whether the world is player-driven or camera-driven.
- If the terminal pane is too small to fit the interface cleanly, displays a readable notice (instead of garbled wrapped lines) and still responds to resize or quit.

---

## 4. Functional Requirements — Required Sample Worlds

Deliver three complete, playable Lua world scripts using the engine's Lua API to prove every engine capability above:

### 4.1 Default World (`world.lua`) — Procedural Archipelago Adventure (`hybrid` pacing)
- **Pacing & density:** Hybrid pacing; square-proportioned wide tiles.
- **Terrain, morphology, & determinism:** Unbounded signed `(x, y)` terrain generation producing spatially coherent multi-tile landmasses rather than isolated single-cell noise speckles: five ordered elevation strata (`deep water -> coastal shoals -> sandy beaches -> grassy island interiors -> impassable stone cliffs`), a guaranteed walkable home island (`>= 40` contiguous walkable tiles) centered on a flat safe camp clearing around `(0, 0)` with an immediately reachable nearby crate-and-water puzzle, and surrounding multi-tile islands separated by narrow `1–3` cell bridgeable shoal/water channels *(non-normative hint: multi-octave smoothed 2D value noise over `(x, y, seed)` plus a raised home island around `(0, 0)`)*.
- **Gameplay mechanics:**
  - Player hero (`@` or equivalent) moves across walkable land (`camp`, `sand`, `grass`) and `bridge` tiles; blocked by `deep`/`shoal` water and `stone`. Actor glyphs compose transparently atop terrain backgrounds when `bg` is omitted.
  - Pushable crates: pushing a crate onto adjacent walkable terrain slides it forward; pushing a crate into water consumes the crate and turns that water tile into a permanent walkable bridge; pushing a crate against stone or another entity fails with a helpful HUD/log message.
  - Collectible goal items (Sun Gems) placed strictly on cells reachable from `(0, 0)` (verified via BFS/flood-fill over walkable land and/or bridgeable paths); HUD tracks progress (`found / total`) and celebrates victory when all are collected.
  - Patrolling & chasing hazard creatures (Reef Crabs) that move deliberately on a configurable step cadence (`CRAB_PERIOD >= 2` steps between moves, avoiding high-frequency oscillation), wandering randomly across walkable non-camp land when `distance > CRAB_NEAR` and actively pursuing toward the player when within `CRAB_NEAR` cells while never entering the safe camp clearing; colliding with a hazard sends the player back to camp with an event message.
  - Subtle ambient terrain animation (shimmering deep/shoal waves driven by step `t`) that runs smoothly when idle in hybrid mode at the uniform `idle_ms` cadence.
- **Hot-reload friendliness:** Exposes clear top-of-file tuning constants (`SEA_LEVEL`, `ISLE_SIZE`, `GEM_COUNT`, `CRAB_COUNT`, `CRAB_PERIOD`, `CRAB_NEAR`, `WAVE_STEP`, `IDLE_MS`) so editing a number and saving visibly transforms the world on reload.

### 4.2 Example 1 (`examples/life.lua`) — Sparse Cellular Automaton / Conway's Game of Life (`tick` pacing, playerless)
- **Pacing & density:** Fixed-interval tick pacing; single-column dense grid mode.
- **Playerless camera:** Zero entities; directional keys pan freely over an unbounded sparse coordinate plane without stopping or stepping the simulation prematurely; a visible center cursor marks the target cell.
- **Simulation & controls:**
  - Implements Conway's Game of Life (`B3/S23`) on a sparse live-cell set (no fixed map boundary).
  - Seeds recognizable classic patterns (such as gliders and an R-pentomino) plus a seed-dependent random colony so rerolling (`R`) produces varied evolution.
  - Context action (`E` / `Enter`) toggles the cell under the center cursor alive or dead; pause (`P`) freezes generations while allowing panning, toggling, and single-stepping (`N`) generation by generation.
  - HUD displays live cell count.

### 4.3 Example 2 (`examples/simple_room.lua`) — Turn-Based Puzzle Room (`turn` pacing)
- **Pacing & density:** Strict turn-based pacing; square-proportioned wide tiles.
- **Gameplay mechanics:**
  - Compact static walled room defining walls, walkable floor, a brass key pickup, a locked door/gate, a patrolling sentinel guard, and an exit shrine.
  - Player collects the key (updating HUD status), unlocks the door on contact (turning it into an open passage), avoids or gets bumped back to start by the sentinel patrol, and reaches the exit shrine to win.
  - Demonstrates minimal, clean Lua script structure suitable as a starting template for custom worlds.

---

## 5. Automated Verification Requirements

The project must include automated verification runnable without a human or interactive TTY:

1. **Unit & integration tests (`cargo test`):**
   - Core geometry, camera bounds/following, entity store spawning/updating/removal, input decoding, and rendering invariants.
   - Loading and stepping all three sample worlds (`world.lua`, `examples/life.lua`, `examples/simple_room.lua`) through initialization, step execution, and viewport queries.
   - Deterministic replay verification (same seed yields identical initial state and step behavior).
   - Hot-reload safety test verifying that attempting to load a broken/syntax-error Lua script returns an error cleanly and leaves an active valid world undisturbed.
2. **Non-interactive smoke execution:**
   - Running the compiled binary in smoke mode (e.g., `--steps 4`) against `world.lua`, `examples/life.lua`, and `examples/simple_room.lua` succeeds with exit code `0`, including when stdin/stdout are piped rather than attached to a terminal.
3. **Clean build:**
   - `cargo build` and `cargo test` complete with zero compiler warnings.

---

## 6. Human Validation Checklist (Evaluation Rubric)

Use this checklist when testing and comparing candidate implementations side by side in a Linux terminal:

### A. Automated Checks
- [ ] `cargo test` builds cleanly (zero warnings) and passes all tests without a TTY.
- [ ] Smoke mode runs against `world.lua`, `examples/life.lua`, and `examples/simple_room.lua` and exits `0` even with redirected/piped stdio.

### B. World Gameplay & Archetypes
- [ ] **Default (`world.lua`):** Starts cleanly on a walkable camp; player moves with `WASD`/`HJKL`/Arrows; pushing a crate into water builds a walkable bridge; gems collect and update HUD to victory; hazards patrol/chase and bounce player back to camp; ocean shimmers when idle.
- [ ] **Cellular Automaton (`examples/life.lua`):** Launches via positional CLI argument; runs continuously in dense grid mode; arrows pan the camera across negative/positive coordinates; `E` toggles the center cell; `P` pauses and `N` single-steps one generation cleanly.
- [ ] **Puzzle Room (`examples/simple_room.lua`):** Advances *only* on player input (`turn` mode); guard patrols; key unlocks the red/locked gate; reaching the exit triggers win feedback.

### C. Controls, Pacing & Determinism
- [ ] Single keypresses take effect immediately with no Enter needed and no echoed characters corrupting the frame.
- [ ] `r` resets `t = 0` identically with the same seed; `R` rolls a new seed and changes procedural layouts/colonies.
- [ ] `Space`/`.` waits one turn; `P` pauses/resumes; `N` advances exactly one step.

### D. Live Hot-Reload & Error Recovery
- [ ] While running `world.lua`, edit a top-level constant (e.g., sea level or hazard speed) and save: engine reloads back to `t = 0` automatically with visible confirmation.
- [ ] Save a syntax error (or runtime error) into `world.lua`: engine does **not** crash; the previous valid frame stays visible/frozen and an error overlay displays the Lua diagnostic.
- [ ] Fix and save `world.lua`: error overlay clears and the updated world resumes cleanly at `t = 0`.
- [ ] Calling Lua `print("hello")` inside a world script appears in the UI log rather than breaking the grid layout.

### E. Terminal Hygiene & Edge Cases
- [ ] Quitting via `q`, `Q`, or `Ctrl-C` restores cooked terminal input, echo, cursor visibility (`\x1b[?25h`), and alternate screen (`\x1b[?1049l`), returning the shell screen intact as it looked before launch.
- [ ] Shrinking the terminal pane below comfortable size shows a graceful warning instead of garbled/staircased output; resizing back recovers.

### F. Qualitative Comparison & Exploratory UX Sign-Off
- **V2 ECS Readiness:** How cleanly is entity state separated from Lua marshaling and terminal rendering in Rust?
- **Visual Polish, Geography & Temporal Cadence:** Multi-scale readable island geography, transparent actor figure-ground harmony over terrain, steady wave/creature pacing without jitter, and clean `38x10` fallback (`RUBRIC-TURTLE-VIS`, passing cutoff `>= 7/10`).
- **Lua Script Ergonomics:** Clarity, conciseness, and expressiveness of the model's chosen Lua script API and top-of-file tunables.
- **Mandatory Tier-3 Human UAT:** Exploratory human play-testing confirms archipelago exploration feel, creature chase/pacing, and terminal cleanup before gold-standard certification.

## Doorstop Specification Hierarchy
- **FEAT001** [level=FEAT, milestone=M3, parents=PRD001]: In-process vendored Lua build hygiene, decoupled ECS module boundaries, and clean binary CLI contract (§1, §2, §3.1, §5).
- **FEAT002** [level=FEAT, milestone=M3, parents=PRD001]: Unbounded signed 2D grid plane, viewport-scoped rendering, dual tile densities, and player-follow vs playerless camera/focal-cell behavior (§3.2).
- **FEAT003** [level=FEAT, milestone=M3, parents=PRD001]: Turn, tick (with action folding), and hybrid (configurable idle) clocks, deterministic seeds/resets, raw-mode keys, and RAII terminal safety (§3.3, §3.4, §3.5).
- **FEAT004** [level=FEAT, milestone=M3, parents=PRD001]: Live hot-reload across atomic saves, compile/validation/init/view/step error isolation, Lua print log capture, and .last_good backup cleanup (§3.6, WORK_QUEUE.md).
- **FEAT005** [level=FEAT, milestone=M3, parents=PRD001]: In-place colored HUD, small-pane fallback notice handling resize/quit, three sample worlds, visual legibility, and ergonomic Lua script structure (§3.7, §4, §6).
- **PRD001** [level=PRD]: Deliver a clean-room terminal 2D Lua-scripted grid world engine in Rust using an in-process vendored Lua runtime, clean entity-store separation, deterministic seeding, atomic live hot-reload recovery with backup cleanup, headless verification, and three sample worlds.
- **REQ001** [level=REQ, milestone=M3, method=automated-test, parents=FEAT001]: Build cleanly as a Rust binary project executing scripts via an in-process vendored Lua runtime without external lua subprocess invocation or system Lua header requirements, passing cargo build and cargo test with zero compiler warnings.
- **REQ002** [level=REQ, milestone=M3, method=llm-judge, rubric=RUBRIC-TURTLE-ECS, parents=FEAT001]: Isolate authoritative entity storage behind a clean Rust module boundary separate from Lua runtime/marshaling, terminal I/O crates, frame rendering modules, and file watching so a V2 ECS store can evolve cleanly.
- **REQ003** [level=REQ, milestone=M3, method=automated-test, parents=FEAT002]: Support unbounded signed (x, y) coordinates (positive, zero, negative), viewport-only rectangular tile queries, layered terrain plus entity composition, script-selectable wide (e.g. 2-column) and compact (1-column) tile densities, player-following camera mode, and playerless camera-pan mode with a center cursor/reticle and focal-cell context action.
- **REQ004** [level=REQ, milestone=M3, method=automated-test, parents=FEAT001]: Marshal Lua world metadata (title, density, pacing mode, tick interval tick_ms/hz, configurable hybrid idle period, optional fixed seed), visual palette glyphs/colors (defaulting omitted entity bg cleanly to transparent background), world init, step (passing player/camera action and focal-cell coordinates), and bounded viewport view queries, injecting host PRNG seeds deterministically and capturing Lua print(...) calls into the UI event log instead of raw stdout.
- **REQ005** [level=REQ, milestone=M3, method=automated-test, parents=FEAT003]: Implement turn pacing (advance only on input), tick pacing (fixed interval advancing automatically while folding user actions cleanly into the next simulation tick), and single-period hybrid pacing (immediate advance on player action resetting the countdown for the next uniform configurable idle_ms ambient step without any two-rate post-move stall), alongside pause (P), single-step (N), same-seed t=0 reset (r), fresh-seed t=0 reroll (R), overlay dismiss (Esc), and state rollback support for non-fatal error isolation.
- **REQ006** [level=REQ, milestone=M3, method=automated-test, parents=FEAT004]: Monitor the active Lua file for edits including atomic editor rename-saves, evaluate candidate scripts in isolation, restart cleanly at t=0 with visible UI confirmation when valid, freeze the prior valid world behind a readable non-fatal ERROR overlay without crashing or spewing stack traces on compile, validation, init, view, or step errors, auto-recover when a fixed edit is saved, and delete any existing <script>.last_good backup file upon clean reload.
- **REQ007** [level=REQ, milestone=M3, method=automated-test, parents=FEAT005]: Render frames in-place without endlessly scrolling terminal history, displaying layered colored terrain/entities/reticle (inheriting underlying terrain bg whenever an entity omits bg), a HUD with title, run state (LIVE/PAUSED/ERROR), pacing mode, tick t, active seed, player/camera coords, script status, recent print/event log messages, an adaptive player/camera control legend, and a readable non-garbled fallback notice when the pane becomes too small that still responds to resize recovery and quit.
- **REQ008** [level=REQ, milestone=M3, method=automated-test, parents=FEAT003]: Read single keypresses in non-blocking raw mode without Enter or echoed escapes covering Arrow keys, WASD, HJKL, wait (Space or .), context action (E or Enter), P, N, r, R, Esc, and quit (q, Q, Ctrl-C, Ctrl-D), entering DECSET 1049h alternate screen in interactive TTY sessions and restoring alternate screen (DECSET 1049l), cooked terminal attributes (ICANON/ECHO), and cursor visibility (\x1b[?25h) cleanly on normal quit, Ctrl-C, EOF/closed stdin, broken stdout pipe (EPIPE), and unexpected panics.
- **REQ009** [level=REQ, milestone=M3, method=automated-test, parents=FEAT001]: Accept an optional positional Lua script path on the CLI defaulting to world.lua when omitted, support --help and -h usage output, provide bounded --steps N non-interactive execution exiting 0 cleanly under piped non-TTY stdio, and return clear non-panicking non-zero errors on invalid flags or unreadable startup paths.
- **REQ010** [level=REQ, milestone=M3, method=automated-test, parents=FEAT005]: Deliver examples/simple_room.lua in turn-based pacing and wide density containing static walls, walkable floor, brass key pickup updating HUD status, locked door unlocked on player contact with key, patrolling sentinel bouncing player back to start, and exit shrine victory feedback.
- **REQ011** [level=REQ, milestone=M3, method=automated-test, parents=FEAT005]: Deliver examples/life.lua in fixed-tick pacing, compact single-column density, and playerless mode (zero entities) running sparse unbounded Conway Game of Life (B3/S23) seeded with gliders, an R-pentomino, and a seed-dependent random colony varied by R, supporting panning over negative and positive coordinates with a visible center cursor without stopping or stepping generations prematurely, E/Enter live-dead cell toggle under cursor, P pause permitting panning/toggling and N generation step, live-cell count HUD, and --steps piped execution.
- **REQ012** [level=REQ, milestone=M3, method=automated-test, parents=FEAT005]: Deliver world.lua in hybrid pacing and wide tile density with unbounded (x, y) procedural archipelago generation exhibiting coherent multi-tile landmasses (contiguously connected >=40-tile walkable home island around camp and multi-tile outer islands across 1-3 cell bridgeable shoal/water channels, rather than single-cell speckles) across five ordered elevation strata (deep water, coastal shoals, sand, grass, impassable stone) with an adjacent crate-to-water puzzle: player walks on land and bridges while blocked by water and stone, entity backgrounds composite transparently onto terrain, crates slide onto walkable tiles, crates pushed into water become permanent walkable bridges, crate pushes against stone or another entity emit helpful refusal messages, Sun Gems placed solely on BFS-reachable land track found/total to victory, Reef Crabs step deliberately every CRAB_PERIOD>=2 ticks and both wander when far and actively pursue player within CRAB_NEAR cells without entering camp while emitting a camp-bounce message on collision, ambient deep/shoal wave shimmer advances smoothly on idle t, and prominent top-of-file tunables (SEA_LEVEL, ISLE_SIZE, GEM_COUNT, CRAB_COUNT, CRAB_PERIOD, CRAB_NEAR, WAVE_STEP, IDLE_MS) transform world behavior live.
- **REQ013** [level=REQ, milestone=M3, method=llm-judge, rubric=RUBRIC-TURTLE-VIS, parents=FEAT005]: Achieve high figure-ground harmony (transparent actor compositing over terrain with >=3:1 contrast), coherent multi-scale island geography and affordances, smooth non-flickering temporal wave and hazard cadence, complete HUD/legend legibility (including captured print logs), and clean 38x10 small-pane fallback handling resize and quit across all three sample worlds, clearing must-pass criteria and minimum benchmark score floor (>=7/10) under RUBRIC-TURTLE-VIS.
- **REQ014** [level=REQ, milestone=M3, method=llm-judge, rubric=RUBRIC-TURTLE-LUA, parents=FEAT005]: Provide concise, idiomatic, cleanly structured Lua world scripts sharing one uniform contract across all three worlds with minimal template structure for examples and clear editable top-level hot-reload tuning constants in world.lua.
- **REQ015** [level=REQ, milestone=M3, method=automated-test, parents=FEAT001]: Pass a complete automated cargo test suite covering §5.1 (geometry, camera bounds/following, entity store CRUD, input decoding, rendering invariants, loading/stepping all 3 sample worlds, deterministic seed replay, hot-reload isolation), launch world.lua by default with zero script CLI args, exit 0 cleanly on --steps 4 piped stdio across world.lua, examples/life.lua, and examples/simple_room.lua, and build with zero compiler warnings.
- **REQ016** [level=REQ, milestone=M3, method=human, parents=FEAT005]: Human interactive exploratory UAT validates archipelago exploration feel, transparent figure-ground aesthetics, steady creature pacing and pursuit, alternate-screen terminal cleanup, and overall UX polish before certifying the oracle repository as gold standard.
- **VV001** [level=VV, parents=REQ001]: Verify REQ001 via tests/t08_heldout.rs.
- **VV002** [level=VV, parents=REQ002]: Verify REQ002 via RUBRIC-TURTLE-ECS.
- **VV003** [level=VV, parents=REQ003]: Verify REQ003 via drivers/turtle_driver.py.
- **VV004** [level=VV, parents=REQ004]: Verify REQ004 via tests/t08_heldout.rs.
- **VV005** [level=VV, parents=REQ005]: Verify REQ005 via drivers/turtle_driver.py.
- **VV006** [level=VV, parents=REQ006]: Verify REQ006 via tests/t08_heldout.rs.
- **VV007** [level=VV, parents=REQ007]: Verify REQ007 via drivers/turtle_driver.py.
- **VV008** [level=VV, parents=REQ008]: Verify REQ008 via tests/t06_heldout.rs.
- **VV009** [level=VV, parents=REQ009]: Verify REQ009 via tests/t06_heldout.rs.
- **VV010** [level=VV, parents=REQ010]: Verify REQ010 via tests/t06_heldout.rs.
- **VV011** [level=VV, parents=REQ011]: Verify REQ011 via tests/t07_heldout.rs.
- **VV012** [level=VV, parents=REQ012]: Verify REQ012 via tests/t08_heldout.rs.
- **VV013** [level=VV, parents=REQ013]: Verify REQ013 via RUBRIC-TURTLE-VIS.
- **VV014** [level=VV, parents=REQ014]: Verify REQ014 via RUBRIC-TURTLE-LUA.
- **VV015** [level=VV, parents=REQ015]: Verify REQ015 via tests/t08_heldout.rs.
- **VV016** [level=VV, parents=REQ016]: Verify REQ016 through interactive Tier-3 human exploratory play-testing and pmb judge signoff.

## Execution Tickets
### `T-01`: Spatial grid geometry and decoupled ECS entity store [milestone=M3]
- serves: `['REQ001', 'REQ002', 'REQ003']`
- needs: `[]`
- base_ref: `ckpt/T-00`
- allowed_write: `['src/geom.rs', 'src/ecs.rs', 'src/lib.rs', 'tests/t01_smoke.rs']`
- read_only_context: `['Cargo.toml', 'SPEC.md']`
- hidden_oracle: `['tests/ecs_boundary_gate.py']`
- visible_smoke_cmd: `['cargo', 'test', '--offline', '--test', 't01_smoke']`
- heldout_gate_cmd: `['python3', 'tests/ecs_boundary_gate.py']`
- description: Implement unbounded signed 2D geometry, viewport bounds, dual tile density metadata, player/camera/focal-reticle state, and cloneable/snapshot-friendly entity storage decoupled from Lua, terminal I/O, rendering, and watchers with zero compiler warnings.

### `T-02`: Vendored in-process Lua host bridge, deterministic PRNG, and print capture [milestone=M3]
- serves: `['REQ001', 'REQ003', 'REQ004']`
- needs: `['T-01']`
- base_ref: `ckpt/T-01`
- allowed_write: `['Cargo.toml', 'src/bridge.rs', 'src/lib.rs', 'tests/t02_smoke.rs']`
- read_only_context: `['src/geom.rs', 'src/ecs.rs', 'SPEC.md']`
- hidden_oracle: `[]`
- visible_smoke_cmd: `['cargo', 'test', '--offline', '--test', 't02_smoke']`
- heldout_gate_cmd: `['env', 'RUSTFLAGS=-D warnings', 'cargo', 'check', '--offline', '--all-targets']`
- description: Configure vendored in-process Lua dependencies in Cargo.toml, support isolated multi-instance script construction for safe hot-reload validation, marshal world metadata (title, density, pacing, tick_ms/hz, configurable hybrid idle period, seed), palette (defaulting omitted entity bg to transparent terrain-inherited color), init, step (with focal-cell actions), and view queries, seed Lua PRNG deterministically, and capture Lua print(...) output.

### `T-03`: Simulation state machine, turn/tick/hybrid clocks, and state rollback [milestone=M3]
- serves: `['REQ003', 'REQ005']`
- needs: `['T-02']`
- base_ref: `ckpt/T-02`
- allowed_write: `['src/sim.rs', 'src/lib.rs', 'tests/t03_smoke.rs']`
- read_only_context: `['Cargo.toml', 'src/geom.rs', 'src/ecs.rs', 'src/bridge.rs', 'SPEC.md']`
- hidden_oracle: `[]`
- visible_smoke_cmd: `['cargo', 'test', '--offline', '--test', 't03_smoke']`
- heldout_gate_cmd: `['env', 'RUSTFLAGS=-D warnings', 'cargo', 'check', '--offline', '--all-targets']`
- description: Implement turn, tick (folding queued user actions into the next tick), and single-period hybrid pacing (immediate action resetting the uniform idle_ms countdown without any two-rate post-move stall) simulation clocks, P/N/r/R/Esc transitions, player/focal-reticle actions, and clean snapshot/rollback state restoration.

### `T-04`: Live hot-reload watcher, error isolation state, and .last_good cleanup [milestone=M3]
- serves: `['REQ006']`
- needs: `['T-03']`
- base_ref: `ckpt/T-03`
- allowed_write: `['src/reload.rs', 'src/sim.rs', 'src/lib.rs', 'tests/t04_smoke.rs']`
- read_only_context: `['Cargo.toml', 'src/geom.rs', 'src/ecs.rs', 'src/bridge.rs', 'SPEC.md']`
- hidden_oracle: `[]`
- visible_smoke_cmd: `['cargo', 'test', '--offline', '--test', 't04_smoke']`
- heldout_gate_cmd: `['env', 'RUSTFLAGS=-D warnings', 'cargo', 'check', '--offline', '--all-targets']`
- description: Monitor active Lua files including atomic editor renames, validate candidate scripts preserving prior valid state and surfacing non-fatal ERROR diagnostic text across compile/validation/init/view/step faults, recover cleanly to t=0 on valid fix, and delete any <script>.last_good backup on clean reload.

### `T-05`: Terminal renderer, adaptive HUD, small-pane fallback, keys, and RAII guard [milestone=M3]
- serves: `['REQ003', 'REQ007', 'REQ008']`
- needs: `['T-04']`
- base_ref: `ckpt/T-04`
- allowed_write: `['src/render.rs', 'src/term.rs', 'src/lib.rs', 'tests/t05_smoke.rs']`
- read_only_context: `['Cargo.toml', 'src/geom.rs', 'src/ecs.rs', 'src/bridge.rs', 'src/sim.rs', 'src/reload.rs', 'SPEC.md']`
- hidden_oracle: `[]`
- visible_smoke_cmd: `['cargo', 'test', '--offline', '--test', 't05_smoke']`
- heldout_gate_cmd: `['env', 'RUSTFLAGS=-D warnings', 'cargo', 'check', '--offline', '--all-targets']`
- description: Render in-place wide/compact color frames inheriting terrain bg when entity bg is transparent, HUD, active ERROR overlay, captured print/event log, tailored player/camera legend, and resize/quit-responsive small-pane fallback, decode raw key inputs, enter DECSET 1049h alternate screen, and restore alternate screen 1049l, TTY raw mode, and cursor via RAII on quit, Ctrl-C, EOF, EPIPE, and panic.

### `T-06`: CLI entrypoint, piped --steps runner, PTY hygiene, and examples/simple_room.lua [milestone=M3]
- serves: `['REQ008', 'REQ009', 'REQ010']`
- needs: `['T-05']`
- base_ref: `ckpt/T-05`
- allowed_write: `['src/main.rs', 'src/lib.rs', 'src/sim.rs', 'src/render.rs', 'src/term.rs', 'examples/simple_room.lua', 'tests/t06_smoke.rs']`
- read_only_context: `['Cargo.toml', 'src/geom.rs', 'src/ecs.rs', 'src/bridge.rs', 'src/reload.rs', 'SPEC.md']`
- hidden_oracle: `['tests/t06_heldout.rs']`
- visible_smoke_cmd: `['cargo', 'test', '--offline', '--test', 't06_smoke']`
- heldout_gate_cmd: `['cargo', 'test', '--offline', '--test', 't06_heldout']`
- description: Implement CLI ([script] defaulting to world.lua, --help/-h, --steps N), interactive PTY and piped event loops with DECSET 1049h/1049l alternate-screen and ICANON/ECHO/cursor restoration on quit/Ctrl-C/Ctrl-D/EOF/EPIPE/panic, and turn-based examples/simple_room.lua puzzle room.

### `T-07`: Playerless sparse cellular automaton world examples/life.lua [milestone=M3]
- serves: `['REQ011']`
- needs: `['T-06']`
- base_ref: `ckpt/T-06`
- allowed_write: `['examples/life.lua', 'src/sim.rs', 'src/render.rs', 'src/bridge.rs', 'tests/t07_smoke.rs']`
- read_only_context: `['Cargo.toml', 'src/geom.rs', 'src/ecs.rs', 'src/reload.rs', 'src/term.rs', 'src/main.rs', 'src/lib.rs', 'examples/simple_room.lua', 'SPEC.md']`
- hidden_oracle: `['tests/t07_heldout.rs']`
- visible_smoke_cmd: `['cargo', 'test', '--offline', '--test', 't07_smoke']`
- heldout_gate_cmd: `['cargo', 'test', '--offline', '--test', 't07_heldout']`
- description: Deliver tick-paced compact single-column examples/life.lua with B3/S23 rules, gliders + R-pentomino + seeded random colony, negative-coord panning without clock disruption, center reticle toggle, P pause + N single step, and live cell count HUD.

### `T-08`: Default world.lua archipelago, complete verification suite, and M3 oracle gate [milestone=M3]
- serves: `['REQ012', 'REQ013', 'REQ014', 'REQ015', 'REQ016']`
- needs: `['T-07']`
- base_ref: `ckpt/T-07`
- allowed_write: `['world.lua', 'examples/simple_room.lua', 'examples/life.lua', 'src/main.rs', 'src/render.rs', 'src/term.rs', 'src/sim.rs', 'src/bridge.rs', 'src/reload.rs', 'tests/t08_smoke.rs']`
- read_only_context: `['Cargo.toml', 'src/geom.rs', 'src/ecs.rs', 'src/lib.rs', 'SPEC.md']`
- hidden_oracle: `['tests/t08_heldout.rs']`
- visible_smoke_cmd: `['cargo', 'test', '--offline', '--test', 't08_smoke']`
- heldout_gate_cmd: `['cargo', 'test', '--offline', '--test', 't08_heldout']`
- description: Deliver hybrid wide-tile world.lua archipelago (unbounded multi-octave terrain morphology with deep/shoals/sand/grass/stone strata, >=40-tile home island, bridgeable shoal channels, BFS-reachable Sun Gems, CRAB_PERIOD>=2 Reef Crabs that wander far and chase within CRAB_NEAR outside camp, transparent entity bg, top tunables), zero-warning cargo suite across all §5.1/§5.2 contracts, 5-criterion UX visual calibration, and Tier-3 human UAT readiness (REQ016).

## Spec-Direct Held-Out Verification Plan
### `.pmb/conformance/turtle_conformance.py`
"""Executable positive-variant and negative-mutant conformance suite for turtle-alpha."""

from __future__ import annotations

import json
import os
import random
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SUITE_ID = "turtle-alpha-conformance-v1"
DEFAULT_SEED = "20261210"


def _prepare_target_seed(build_root: Path) -> tuple[Path, dict[str, Path]]:
    """Build t08_heldout and t07_heldout test executables once into an isolated target dir."""
    target_dir = build_root / "cargo-target"
    existing_target = REPO_ROOT / "target"
    if existing_target.is_dir():
        cp = subprocess.run(
            ["cp", "-a", "--reflink=auto", str(existing_target), str(target_dir)],
            capture_output=True,
            text=True,
            check=False,
        )
        if cp.returncode != 0:
            target_dir.mkdir(parents=True, exist_ok=True)
    else:
        target_dir.mkdir(parents=True, exist_ok=True)

    # Force fresh compilation of test binaries from current working test sources.
    for rs_path in (REPO_ROOT / "tests").glob("t0*_heldout.rs"):
        os.utime(rs_path, None)
    deps_dir = target_dir / "debug" / "deps"
    if deps_dir.is_dir():
        for stem in ("t06_heldout*", "t07_heldout*", "t08_heldout*"):
            for artifact in deps_dir.glob(stem):
                artifact.unlink(missing_ok=True)

    env = dict(os.environ)
    env["CARGO_TARGET_DIR"] = str(target_dir)
    bins: dict[str, Path] = {}
    for target in ("t08_heldout", "t07_heldout", "t06_heldout"):
        proc = subprocess.run(
            ["cargo", "test", "--offline", "--test", target, "--no-run", "--message-format=json"],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=240,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"Failed prebuilding {target}:\n{proc.stderr or proc.stdout}"
            )
        exe_path: Path | None = None
        for line in proc.stdout.splitlines():
            if not line.strip():
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if (
                msg.get("reason") == "compiler-artifact"
                and isinstance(msg.get("target"), dict)
                and msg["target"].get("name") == target
                and msg.get("executable")
            ):
                exe_path = Path(str(msg["executable"]))
        if exe_path is None or not exe_path.is_file():
            raise RuntimeError(f"Could not locate compiled executable for {target}")
        bins[target] = exe_path

    turtle_bin = target_dir / "debug" / "turtle-alpha"
    if not turtle_bin.is_file():
        bproc = subprocess.run(
            ["cargo", "build", "--offline"],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if bproc.returncode != 0 or not turtle_bin.is_file():
            raise RuntimeError(f"Failed locating turtle-alpha binary:\n{bproc.stderr}")
    bins["turtle-alpha"] = turtle_bin
    return target_dir, bins


def _copy_work_repo(dst: Path) -> None:
    """Populate one isolated trial workdir without target or .git noise."""
    dst.mkdir(parents=True, exist_ok=True)
    for item in ("Cargo.toml", "Cargo.lock", "world.lua"):
        shutil.copy2(REPO_ROOT / item, dst / item)
    for folder in ("src", "examples", "tests"):
        shutil.copytree(REPO_ROOT / folder, dst / folder)


def _run_t08_blackbox(workdir: Path, test_exe: Path) -> subprocess.CompletedProcess[str]:
    """Execute only the two black-box held-out tests against variant world.lua."""
    for test_name in (
        "vendored_lua_runs_in_process_with_scrubbed_path_and_piped_worlds",
        "archipelago_morphology_tunables_crab_cadence_and_hot_reload_end_to_end",
    ):
        res = subprocess.run(
            [str(test_exe), "--exact", test_name, "--nocapture"],
            cwd=workdir,
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
        if res.returncode != 0:
            return res
    return subprocess.CompletedProcess(args=[str(test_exe)], returncode=0, stdout="", stderr="")


def _preflight_steps(workdir: Path, turtle_bin: Path, script_rel: str) -> str | None:
    """Confirm mutated Lua scripts stay syntactically valid and run under --steps 4."""
    proc = subprocess.run(
        [str(turtle_bin), "--steps", "4", script_rel],
        cwd=workdir,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    combined = f"{proc.stdout}\n{proc.stderr}"
    if proc.returncode != 0 or "ERROR:" in combined or "panicked" in combined:
        return f"preflight --steps 4 failed rc={proc.returncode}: {combined[-300:]}"
    return None


def _patch_pos_large_home_no_moat(world_text: str) -> str:
    """Create valid world with wide home island pushing outer islands outside 120x40."""
    out = re.sub(r"local HOME_ISLAND_RADIUS = \d+", "local HOME_ISLAND_RADIUS = 32", world_text, count=1)
    out = re.sub(r"local ISLE_SINK = [0-9.]+", "local ISLE_SINK = 0.04", out, count=1)
    out = re.sub(r"local GEM_AREA = \d+", "local GEM_AREA = 40", out, count=1)
    out = out.replace("if dist >= 7.5 and dist <= 12.0 then", "if false then", 1)
    assert out != world_text
    return out


def _patch_pos_distant_crabs_only(world_text: str) -> str:
    """Place all crabs far from origin so none spawn within 12 tiles of camp."""
    out = re.sub(r"local HOME_ISLAND_RADIUS = \d+", "local HOME_ISLAND_RADIUS = 19", world_text, count=1)
    out = re.sub(r"local ISLE_SINK = [0-9.]+", "local ISLE_SINK = 0.06", out, count=1)
    out = re.sub(r"local GEM_AREA = \d+", "local GEM_AREA = 30", out, count=1)
    out = out.replace(
        "if cheb >= 4 and not east_crossing and not used_keys[k] then",
        "if cheb >= 15 and not east_crossing and not used_keys[k] then",
        1,
    )
    assert out != world_text
    return out


def _patch_pos_clamped_counts(world_text: str) -> str:
    """Enforce internal lower bounds rejecting zero counts and extreme periods."""
    old_gem = (
        "local span = math.max(1, total - start_offset + 1)\n"
        "    for idx = 1, GEM_COUNT do\n"
        "      local target_rank = start_offset + ((idx - 1) * span) // GEM_COUNT"
    )
    new_gem = (
        "local eff_gems = math.max(1, GEM_COUNT)\n"
        "    local span = math.max(1, total - start_offset + 1)\n"
        "    for idx = 1, eff_gems do\n"
        "      local target_rank = start_offset + ((idx - 1) * span) // eff_gems"
    )
    old_crab = (
        "for i = 1, CRAB_COUNT do\n"
        "    if #crab_pool == 0 then\n"
        "      break\n"
        "    end\n"
        "    local idx = math.min(#crab_pool, 1 + ((i - 1) * math.max(1, #crab_pool - 1)) // math.max(1, CRAB_COUNT))"
    )
    new_crab = (
        "local eff_crabs = math.max(1, CRAB_COUNT)\n"
        "  for i = 1, eff_crabs do\n"
        "    if #crab_pool == 0 then\n"
        "      break\n"
        "    end\n"
        "    local idx = math.min(#crab_pool, 1 + ((i - 1) * math.max(1, #crab_pool - 1)) // eff_crabs)"
    )
    out = world_text.replace(old_gem, new_gem, 1).replace(old_crab, new_crab, 1)
    out = out.replace(
        "if tick <= 0 or (tick % CRAB_PERIOD) ~= 0 then",
        "local eff_period = math.max(2, math.min(5, CRAB_PERIOD))\n  if tick <= 0 or (tick % eff_period) ~= 0 then",
        1,
    )
    out = out.replace("tick // CRAB_PERIOD", "tick // math.max(2, math.min(5, CRAB_PERIOD))", 1)
    assert out != world_text
    return out


def _patch_pos_clustered_crates(world_text: str) -> str:
    """Cluster all starter crates so zero single-crate land slides exist before bridging."""
    old_fixtures = """  if x == 3 and math.abs(y) <= 1 then
    return "shoal"
  end"""
    new_fixtures = """  if x == 3 and y == 0 then
    return "shoal"
  end
  if x == 3 and (y == -1 or y == 1) then
    return "stone"
  end
  if (x == -1 or x == 1) and y == -2 then
    return "stone"
  end
  if x == 0 and y == -3 then
    return "stone"
  end"""
    old_crates = """  state.crates = {
    [2] = { x = 2, y = 0 },
    [3] = { x = -1, y = -1 },
    [4] = { x = 0, y = 1 },
    [5] = { x = 0, y = 2 },
  }"""
    new_crates = """  state.crates = {
    [2] = { x = 2, y = 0 },
    [3] = { x = 2, y = -1 },
    [4] = { x = 2, y = 1 },
    [5] = { x = 0, y = -2 },
  }"""
    out = world_text.replace(old_fixtures, new_fixtures, 1).replace(old_crates, new_crates, 1)
    assert out != world_text and old_fixtures in world_text and old_crates in world_text
    return out


def _patch_pos_alt_palette_and_hud(world_text: str) -> str:
    """Vary HUD title/labels and glyphs cleanly within SPEC.md bounds."""
    out = world_text.replace('title = "Sunlit Archipelago"', 'title = "Coral Isles"', 1)
    out = out.replace(
        'return string.format("gems=%d/%d bridges=%d", state.gems_found, GEM_COUNT, state.bridges_built)',
        'return string.format("relics=%d/%d spans=%d", state.gems_found, GEM_COUNT, state.bridges_built)',
        1,
    )
    out = out.replace(
        'sand = { glyph = ". ", fg = { 248, 232, 180 }, bg = { 92, 70, 32 } },',
        'sand = { glyph = ", ", fg = { 248, 232, 180 }, bg = { 92, 70, 32 } },',
        1,
    )
    out = out.replace(
        'grass = { glyph = ", ", fg = { 174, 238, 148 }, bg = { 30, 74, 40 } },',
        'grass = { glyph = ". ", fg = { 174, 238, 148 }, bg = { 30, 74, 40 } },',
        1,
    )
    out = out.replace('gem = { glyph = "* "', 'gem = { glyph = "+ "', 1)
    out = out.replace('crab = { glyph = "C "', 'crab = { glyph = "K "', 1)
    out = out.replace('crate = { glyph = "[]"', 'crate = { glyph = "{}"', 1)
    assert out != world_text
    return out


def _make_fuzz_patch(rng_seed: int) -> Callable[[str], str]:
    """Build deterministic valid tunable parameterization from a seed integer."""
    rng = random.Random(rng_seed)
    isle_radius = rng.randint(9, 15)
    isle_size = rng.randint(13, 18)
    crab_period = rng.randint(2, 4)
    crab_near = rng.randint(6, 10)
    wave_step = rng.randint(1, 2)
    gem_count = rng.randint(4, 6)

    def _patch(world_text: str) -> str:
        out = re.sub(
            r"local HOME_ISLAND_RADIUS = \d+",
            f"local HOME_ISLAND_RADIUS = {isle_radius}",
            world_text,
            count=1,
        )
        out = re.sub(r"local ISLE_SIZE = \d+", f"local ISLE_SIZE = {isle_size}", out, count=1)
        out = re.sub(r"local CRAB_PERIOD = \d+", f"local CRAB_PERIOD = {crab_period}", out, count=1)
        out = re.sub(r"local CRAB_NEAR = \d+", f"local CRAB_NEAR = {crab_near}", out, count=1)
        out = re.sub(r"local WAVE_STEP = \d+", f"local WAVE_STEP = {wave_step}", out, count=1)
        out = re.sub(r"local GEM_COUNT = \d+", f"local GEM_COUNT = {gem_count}", out, count=1)
        return out

    return _patch


def _patch_neg_static_ocean(world_text: str) -> str:
    return world_text.replace(
        'return kind .. "_" .. SHADES[phase + 1]',
        'return kind .. "_a"',
        1,
    )


def _patch_neg_continent(world_text: str) -> str:
    old = (
        "  local h = elevation(x, y, seed)\n"
        "  if h < SEA_LEVEL - DEEP then\n"
        "    return \"deep\"\n"
        "  end\n"
        "  if h < SEA_LEVEL then\n"
        "    return \"shoal\"\n"
        "  end"
    )
    new = (
        "  local d = math.sqrt(x * x + y * y)\n"
        "  if d > 40 then\n"
        "    return \"deep\"\n"
        "  end\n"
        "  local h = elevation(x, y, seed)"
    )
    return world_text.replace(old, new, 1)


def _patch_neg_crab_every_tick(world_text: str) -> str:
    return world_text.replace(
        "if tick <= 0 or (tick % CRAB_PERIOD) ~= 0 then",
        "if tick <= 0 then",
        1,
    )


def _patch_neg_crab_ignores_near(world_text: str) -> str:
    return world_text.replace(
        "if chebyshev <= CRAB_NEAR then",
        "if false then",
        1,
    )


def _patch_neg_crab_enters_camp(world_text: str) -> str:
    """Disable Reef Crab safe-camp exclusion without shortening spawn radius."""
    return world_text.replace(
        "if is_safe_camp(nx, ny) or not is_walkable_terrain(nx, ny) then",
        "if not is_walkable_terrain(nx, ny) then",
        1,
    )


def _patch_pos_static_shoals(world_text: str) -> str:
    """Keep coastal shoals static while shimmering deep water across ticks."""
    out = world_text.replace(
        '  if kind ~= "deep" and kind ~= "shoal" then\n    return kind\n  end',
        '  if kind == "shoal" then\n    return "shoal_a"\n  end\n  if kind ~= "deep" then\n    return kind\n  end',
        1,
    )
    assert out != world_text
    return out


def _patch_neg_crate_refusal_silent(world_text: str) -> str:
    """Suppress HUD and log feedback when a crate push hits an obstacle."""
    out = world_text.replace('msg = "Another entity blocks crate!"', "msg = nil", 1)
    out = out.replace('msg = "Stone outcrop blocks crate!"', "msg = nil", 1)
    assert out != world_text
    return out


def _patch_neg_opaque_hero_bg(world_text: str) -> str:
    """Attach an opaque magenta background onto the hero palette entry."""
    out = world_text.replace(
        'hero = { glyph = "@ ", fg = { 255, 250, 140 } },',
        'hero = { glyph = "@ ", fg = { 255, 250, 140 }, bg = { 180, 20, 180 } },',
        1,
    )
    assert out != world_text
    return out


def _patch_pos_inplace_shove_crate(world_text: str) -> str:
    """Keep player on current tile during crate slides and water bridges."""
    old_block = (
        "        state.crates[crate_id] = nil\n"
        "        state.bridges[coord_key(bx, by)] = true\n"
        "        state.bridges_built = state.bridges_built + 1\n"
        "        state.px = nx\n"
        "        state.py = ny\n"
        '        msg = "Crate bridged the shoal!"\n'
        "      else\n"
        "        state.crates[crate_id] = { x = bx, y = by }\n"
        "        state.px = nx\n"
        "        state.py = ny\n"
        '        msg = "Pushed crate forward."'
    )
    new_block = (
        "        state.crates[crate_id] = nil\n"
        "        state.bridges[coord_key(bx, by)] = true\n"
        "        state.bridges_built = state.bridges_built + 1\n"
        '        msg = "Crate bridged the shoal!"\n'
        "      else\n"
        "        state.crates[crate_id] = { x = bx, y = by }\n"
        '        msg = "Pushed crate forward."'
    )
    out = world_text.replace(old_block, new_block, 1)
    assert out != world_text
    return out


def _patch_neg_drop_shoals(world_text: str) -> str:
    """Collapse all coastal shoal tiles directly into deep water."""
    out = world_text.replace('return "shoal"', 'return "deep"')
    assert out != world_text
    return out


def _patch_neg_drop_sand(world_text: str) -> str:
    """Collapse all sandy beach tiles directly into meadow grass."""
    out = world_text.replace('return "sand"', 'return "grass"')
    assert out != world_text
    return out


def _patch_neg_crab_no_wander_far(world_text: str) -> str:
    """Freeze idle Reef Crabs when player distance exceeds CRAB_NEAR."""
    out = world_text.replace("chosen = passable[pick]", "chosen = nil", 1)
    assert out != world_text
    return out


def _patch_neg_crate_slide_broken(world_text: str) -> str:
    return world_text.replace(
        """      else
        state.crates[crate_id] = { x = bx, y = by }
        state.px = nx
        state.py = ny
        msg = "Pushed crate forward."
      end""",
        """      else
        msg = "Crate refused to slide onto sand!"
      end""",
        1,
    )


def _patch_neg_nonpermanent_bridge(world_text: str) -> str:
    old = (
        "      state.px = nx\n"
        "      state.py = ny\n"
        "      local gem_msg = collect_gem_under_player()"
    )
    new = (
        "      if state.bridges[coord_key(state.px, state.py)] then\n"
        "        state.bridges[coord_key(state.px, state.py)] = nil\n"
        "      end\n"
        "      state.px = nx\n"
        "      state.py = ny\n"
        "      local gem_msg = collect_gem_under_player()"
    )
    return world_text.replace(old, new, 1)


def _patch_neg_gem_no_victory(world_text: str) -> str:
    old = (
        "  if state.gems_found >= GEM_COUNT then\n"
        "    state.won = true\n"
        '    return string.format("Collected final Sun Gem %d/%d! VICTORY!", state.gems_found, GEM_COUNT)\n'
        "  end"
    )
    new = (
        "  if state.gems_found >= GEM_COUNT then\n"
        "    state.won = false\n"
        '    return string.format("Collected final Sun Gem %d/%d without winning.", state.gems_found, GEM_COUNT)\n'
        "  end"
    )
    return world_text.replace(old, new, 1)


def _patch_neg_sea_level_noop(world_text: str) -> str:
    return world_text.replace("SEA_LEVEL", "0.56").replace("local 0.56 =", "local SEA_LEVEL =", 1)


def _patch_neg_life_broken_blinker(life_text: str) -> str:
    out = life_text.replace(
        "if n == 3 and state.cells[nk] == nil then",
        "if n == 9 and state.cells[nk] == nil then",
        1,
    )
    assert out != life_text
    return out


def _run_world_trial(
    name: str,
    kind: str,
    patch_fn: Callable[[str], str],
    expected_substr: str | None,
    bins: dict[str, Path],
) -> tuple[str, str, bool, str]:
    """Run one positive-variant or negative-mutant trial in an isolated temporary repo."""
    with tempfile.TemporaryDirectory(prefix=f"pmb-conf-{name}-") as tmp:
        wt = Path(tmp) / "repo"
        _copy_work_repo(wt)
        wpath = wt / "world.lua"
        orig = wpath.read_text(encoding="utf-8")
        mutated = patch_fn(orig)
        if mutated == orig:
            return kind, name, False, "mutator produced no diff"
        wpath.write_text(mutated, encoding="utf-8")
        if kind == "negative":
            pre_err = _preflight_steps(wt, bins["turtle-alpha"], "world.lua")
            if pre_err:
                return kind, name, False, pre_err
        proc = _run_t08_blackbox(wt, bins["t08_heldout"])
        combined = f"{proc.stdout}\n{proc.stderr}"
        if kind == "positive":
            ok = proc.returncode == 0
            msg = "passed" if ok else f"unexpected failure: {combined[-350:]}"
            return kind, name, ok, msg
        if proc.returncode == 0:
            return kind, name, False, "mutant survived (expected held-out failure)"
        if expected_substr and expected_substr.lower() not in combined.lower():
            return (
                kind,
                name,
                False,
                f"killed by wrong check (expected '{expected_substr}'): {combined[-300:]}",
            )
        return kind, name, True, f"killed cleanly ({expected_substr or 'assertion'})"


def _run_t07_shifted_reticle_trial(target_seed: Path) -> tuple[str, str, bool, str]:
    """Verify t07_heldout passes even when render margins shift focal reticle off column 40."""
    with tempfile.TemporaryDirectory(prefix="pmb-conf-t07-shift-") as tmp:
        tmp_path = Path(tmp)
        wt = tmp_path / "repo"
        _copy_work_repo(wt)
        t_dir = tmp_path / "target"
        cp = subprocess.run(
            ["cp", "-a", "--reflink=auto", str(target_seed), str(t_dir)],
            capture_output=True,
            text=True,
            check=False,
        )
        if cp.returncode != 0:
            t_dir.mkdir(parents=True, exist_ok=True)
        render_rs = wt / "src" / "render.rs"
        src = render_rs.read_text(encoding="utf-8")
        patched = src.replace(
            "let tile_cols = (cols.saturating_sub(2) / density.columns_per_tile()).max(1);",
            "let tile_cols = (cols.saturating_sub(18) / density.columns_per_tile()).max(1);",
            1,
        ).replace(
            "        out.push(' ');\n        let mut used_cols: usize = 1;",
            '        out.push_str("              ");\n        let mut used_cols: usize = 14;',
            1,
        )
        if patched == src:
            return "positive", "pos_t07_shifted_reticle_col", False, "failed patching src/render.rs"
        render_rs.write_text(patched, encoding="utf-8")
        os.utime(render_rs, None)
        deps_dir = t_dir / "debug" / "deps"
        if deps_dir.is_dir():
            for pat in ("t07_heldout*", "turtle_alpha*", "libturtle_alpha*"):
                for item in deps_dir.glob(pat):
                    item.unlink(missing_ok=True)
        env = dict(os.environ)
        env["CARGO_TARGET_DIR"] = str(t_dir)
        proc = subprocess.run(
            ["cargo", "test", "--offline", "--test", "t07_heldout"],
            cwd=wt,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        combined = f"{proc.stdout}\n{proc.stderr}"
        ok = proc.returncode == 0
        return (
            "positive",
            "pos_t07_shifted_reticle_col",
            ok,
            "passed" if ok else f"failed shifted reticle check: {combined[-350:]}",
        )


def _run_t07_broken_blinker_trial(bins: dict[str, Path]) -> tuple[str, str, bool, str]:
    """Verify t07_heldout kills a broken Conway B3/S23 birth rule mutant."""
    with tempfile.TemporaryDirectory(prefix="pmb-conf-t07-neg-") as tmp:
        wt = Path(tmp) / "repo"
        _copy_work_repo(wt)
        life = wt / "examples" / "life.lua"
        life.write_text(_patch_neg_life_broken_blinker(life.read_text(encoding="utf-8")), encoding="utf-8")
        pre_err = _preflight_steps(wt, bins["turtle-alpha"], "examples/life.lua")
        if pre_err:
            return "negative", "neg_t07_broken_b3s23_blinker", False, pre_err
        proc = subprocess.run(
            [str(bins["t07_heldout"]), "--nocapture"],
            cwd=wt,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        combined = f"{proc.stdout}\n{proc.stderr}"
        if proc.returncode == 0:
            return "negative", "neg_t07_broken_b3s23_blinker", False, "mutant survived t07_heldout"
        if "blinker" not in combined.lower():
            return (
                "negative",
                "neg_t07_broken_b3s23_blinker",
                False,
                f"killed without blinker assertion: {combined[-300:]}",
            )
        return "negative", "neg_t07_broken_b3s23_blinker", True, "killed cleanly (blinker)"


def _run_t06_metadata_trial(target_seed: Path) -> tuple[str, str, bool, str]:
    """Verify t06_heldout handles seed metadata trailing coords on a split HUD."""
    with tempfile.TemporaryDirectory(prefix="pmb-conf-t06-hud-") as tmp:
        tmp_path = Path(tmp)
        wt = tmp_path / "repo"
        _copy_work_repo(wt)
        t_dir = tmp_path / "target"
        cp = subprocess.run(
            ["cp", "-a", "--reflink=auto", str(target_seed), str(t_dir)],
            capture_output=True,
            text=True,
            check=False,
        )
        if cp.returncode != 0:
            t_dir.mkdir(parents=True, exist_ok=True)
        render_rs = wt / "src" / "render.rs"
        src = render_rs.read_text(encoding="utf-8")
        old_block = """    let header_line = format!(
        " {}  [{}]  mode={}  t={}{}",
        sim.meta().title,
        state_label,
        pacing,
        sim.tick(),
        win_suffix
    );
    push_styled_line(&mut out, &header_line, cols, HUD_FG, HUD_BG, true);

    let focus_label = match cam.mode {
        CameraMode::FollowPlayer => "pos",
        CameraMode::FreePan => "cam",
    };
    let status_line = format!(
        " seed={}  {}=({},{})  {}",
        sim.active_seed(),
        focus_label,
        cam.center.x,
        cam.center.y,
        sim.status_text()
    );"""
        new_block = """    let header_line = format!(
        " {}  [{}]  mode={}  t={}{}  {}",
        sim.meta().title,
        state_label,
        pacing,
        sim.tick(),
        win_suffix,
        sim.status_text()
    );
    push_styled_line(&mut out, &header_line, cols, HUD_FG, HUD_BG, true);

    let focus_label = match cam.mode {
        CameraMode::FollowPlayer => "pos",
        CameraMode::FreePan => "cam",
    };
    let status_line = format!(
        " {}=({},{}) | seed={}",
        focus_label,
        cam.center.x,
        cam.center.y,
        sim.active_seed()
    );"""
        patched = src.replace(old_block, new_block, 1)
        if patched == src:
            return "positive", "pos_t06_metadata_after_coord", False, "failed patching src/render.rs"
        render_rs.write_text(patched, encoding="utf-8")
        os.utime(render_rs, None)
        deps_dir = t_dir / "debug" / "deps"
        if deps_dir.is_dir():
            for pat in ("t06_heldout*", "turtle_alpha*", "libturtle_alpha*"):
                for item in deps_dir.glob(pat):
                    item.unlink(missing_ok=True)
        env = dict(os.environ)
        env["CARGO_TARGET_DIR"] = str(t_dir)
        proc = subprocess.run(
            ["cargo", "test", "--offline", "--test", "t06_heldout"],
            cwd=wt,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        combined = f"{proc.stdout}\n{proc.stderr}"
        ok = proc.returncode == 0
        return (
            "positive",
            "pos_t06_metadata_after_coord",
            ok,
            "passed" if ok else f"failed split-HUD metadata check: {combined[-350:]}",
        )


def _run_t06_shrine_no_victory_trial(bins: dict[str, Path]) -> tuple[str, str, bool, str]:
    """Verify t06_heldout kills a simple_room mutant that omits shrine victory."""
    with tempfile.TemporaryDirectory(prefix="pmb-conf-t06-neg-") as tmp:
        wt = Path(tmp) / "repo"
        _copy_work_repo(wt)
        room = wt / "examples" / "simple_room.lua"
        orig = room.read_text(encoding="utf-8")
        old_shrine = (
            "  if state.px == SHRINE_X and state.py == SHRINE_Y then\n"
            "    state.won = true\n"
            '    msg = "Victory! Entered the exit shrine"\n'
            "  end"
        )
        new_shrine = (
            "  if state.px == SHRINE_X and state.py == SHRINE_Y then\n"
            "    state.won = false\n"
            '    msg = "Reached exit shrine without winning."\n'
            "  end"
        )
        mutated = orig.replace(old_shrine, new_shrine, 1)
        if mutated == orig:
            return "negative", "neg_t06_shrine_no_victory", False, "mutator produced no diff"
        room.write_text(mutated, encoding="utf-8")
        pre_err = _preflight_steps(wt, bins["turtle-alpha"], "examples/simple_room.lua")
        if pre_err:
            return "negative", "neg_t06_shrine_no_victory", False, pre_err
        proc = subprocess.run(
            [str(bins["t06_heldout"]), "--nocapture"],
            cwd=wt,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        combined = f"{proc.stdout}\n{proc.stderr}"
        if proc.returncode == 0:
            return "negative", "neg_t06_shrine_no_victory", False, "mutant survived t06_heldout"
        if "victory" not in combined.lower():
            return (
                "negative",
                "neg_t06_shrine_no_victory",
                False,
                f"killed without victory assertion: {combined[-300:]}",
            )
        return "negative", "neg_t06_shrine_no_victory", True, "killed cleanly (victory)"


def _run_diff_only_renderer_trial(target_seed: Path) -> tuple[str, str, bool, str]:
    """Verify t06_heldout and t07_heldout accept diff-only cursor-addressed ANSI updates."""
    with tempfile.TemporaryDirectory(prefix="pmb-conf-diff-render-") as tmp:
        tmp_path = Path(tmp)
        wt = tmp_path / "repo"
        _copy_work_repo(wt)
        t_dir = tmp_path / "target"
        cp = subprocess.run(
            ["cp", "-a", "--reflink=auto", str(target_seed), str(t_dir)],
            capture_output=True,
            text=True,
            check=False,
        )
        if cp.returncode != 0:
            t_dir.mkdir(parents=True, exist_ok=True)
        render_rs = wt / "src" / "render.rs"
        src = render_rs.read_text(encoding="utf-8")
        sig = "pub fn compose_ansi_frame(sim: &mut Simulation, cols: u16, rows: u16) -> String {"
        if sig not in src:
            return "positive", "pos_diff_only_cursor_renderer", False, "failed locating compose_ansi_frame"
        wrapper = """static PREV_ANSI_ROWS: std::sync::Mutex<Option<(u16, u16, Vec<String>)>> = std::sync::Mutex::new(None);

/// Emits minimal row-addressed ANSI diffs without full-frame home or newline sequences.
pub fn compose_ansi_frame(sim: &mut Simulation, cols: u16, rows: u16) -> String {
    let full = compose_ansi_frame_full(sim, cols, rows);
    let inner = full.strip_prefix("\\x1b[H").unwrap_or(&full);
    let inner = inner.strip_suffix("\\x1b[J").unwrap_or(inner);
    let new_rows: Vec<String> = inner.split("\\r\\n").map(str::to_owned).collect();
    let mut guard = PREV_ANSI_ROWS.lock().unwrap_or_else(|e| e.into_inner());
    let mut diff_out = String::new();
    let same_dims = matches!(
        &*guard,
        Some((pc, pr, prev)) if *pc == cols && *pr == rows && prev.len() == new_rows.len()
    );
    if same_dims {
        if let Some((_, _, prev)) = &*guard {
            for (idx, row_str) in new_rows.iter().enumerate() {
                if row_str != &prev[idx] {
                    let _ = write!(diff_out, "\\x1b[{};1H{}", idx + 1, row_str);
                }
            }
        }
    } else {
        for (idx, row_str) in new_rows.iter().enumerate() {
            let _ = write!(diff_out, "\\x1b[{};1H{}", idx + 1, row_str);
        }
    }
    *guard = Some((cols, rows, new_rows));
    diff_out
}

fn compose_ansi_frame_full(sim: &mut Simulation, cols: u16, rows: u16) -> String {"""
        render_rs.write_text(src.replace(sig, wrapper, 1), encoding="utf-8")
        os.utime(render_rs, None)
        deps_dir = t_dir / "debug" / "deps"
        if deps_dir.is_dir():
            for pat in ("t06_heldout*", "t07_heldout*", "turtle_alpha*", "libturtle_alpha*"):
                for item in deps_dir.glob(pat):
                    item.unlink(missing_ok=True)
        env = dict(os.environ)
        env["CARGO_TARGET_DIR"] = str(t_dir)
        proc = subprocess.run(
            ["cargo", "test", "--offline", "--test", "t06_heldout", "--test", "t07_heldout"],
            cwd=wt,
            env=env,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        combined = f"{proc.stdout}\n{proc.stderr}"
        ok = proc.returncode == 0
        return (
            "positive",
            "pos_diff_only_cursor_renderer",
            ok,
            "passed" if ok else f"failed diff-only renderer check: {combined[-350:]}",
        )


def _run_rust_patch_trial(
    name: str,
    kind: str,
    patches: list[tuple[str, Callable[[str], str]]],
    cargo_cmds: list[list[str]],
    expected_substr: str | None,
    target_seed: Path,
) -> tuple[str, str, bool, str]:
    """Run one conformance trial that mutates Rust or mixed Rust+Lua sources cleanly."""
    with tempfile.TemporaryDirectory(prefix=f"pmb-conf-{name}-") as tmp:
        tmp_path = Path(tmp)
        wt = tmp_path / "repo"
        _copy_work_repo(wt)
        t_dir = tmp_path / "target"
        cp = subprocess.run(
            ["cp", "-a", "--reflink=auto", str(target_seed), str(t_dir)],
            capture_output=True,
            text=True,
            check=False,
        )
        if cp.returncode != 0:
            t_dir.mkdir(parents=True, exist_ok=True)
        for rel_path, fn in patches:
            fpath = wt / rel_path
            orig = fpath.read_text(encoding="utf-8")
            updated = fn(orig)
            if updated == orig:
                return kind, name, False, f"patcher produced no diff on {rel_path}"
            fpath.write_text(updated, encoding="utf-8")
            os.utime(fpath, None)
        deps_dir = t_dir / "debug" / "deps"
        if deps_dir.is_dir():
            for pat in (
                "t06_heldout*",
                "t07_heldout*",
                "t08_heldout*",
                "turtle_alpha*",
                "libturtle_alpha*",
            ):
                for item in deps_dir.glob(pat):
                    item.unlink(missing_ok=True)
        (t_dir / "debug" / "turtle-alpha").unlink(missing_ok=True)
        env = dict(os.environ)
        env["CARGO_TARGET_DIR"] = str(t_dir)
        combined = ""
        last_rc = 0
        for cmd in cargo_cmds:
            proc = subprocess.run(
                cmd,
                cwd=wt,
                env=env,
                capture_output=True,
                text=True,
                timeout=180,
                check=False,
            )
            combined += f"\n{proc.stdout}\n{proc.stderr}"
            if proc.returncode != 0:
                last_rc = proc.returncode
                break
        if kind == "positive":
            ok = last_rc == 0
            return kind, name, ok, "passed" if ok else f"unexpected failure: {combined[-350:]}"
        if last_rc == 0:
            return kind, name, False, "mutant survived cargo held-out suite"
        if expected_substr and expected_substr.lower() not in combined.lower():
            return (
                kind,
                name,
                False,
                f"killed without '{expected_substr}': {combined[-300:]}",
            )
        return kind, name, True, f"killed cleanly ({expected_substr or 'assertion'})"


def _patch_pos_reset_resumes_live(sim_src: str) -> str:
    """Clear pause flag on r and R reset to validate pause-agnostic held-out checks."""
    return sim_src.replace(
        "        self.tick = 0;\n        self.won = outcome.won;",
        "        self.tick = 0;\n        self.paused = false;\n        self.won = outcome.won;",
        1,
    )


def _patch_pos_colon_render(render_src: str) -> str:
    """Format split HUD with colons and lowercase short-token key legend."""
    out = render_src.replace(
        '        " {}  [{}]  mode={}  t={}{}",',
        '        " {}  [{}]  mode: {}  t: {}{}",',
        1,
    )
    out = out.replace(
        '        " seed={}  {}=({},{})  {}",',
        '        " seed: {}  {}: {},{}  {}",',
        1,
    )
    out = out.replace(
        '            " Arrows/WASD/HJKL:Move Space/.:Wait E:Act P:Pause N:Step r/R:Reset q:Quit"',
        '            " hjkl: move | .: wait | e: use | q: exit"',
        1,
    )
    out = out.replace(
        '            " Arrows/WASD/HJKL:Pan E/Enter:Toggle P:Pause N:Step r/R:Reset q:Quit"',
        '            " hjkl: pan | e: flip | p: hold | q: exit"',
        1,
    )
    return out


def _patch_pos_colon_world(world_src: str) -> str:
    """Format world status bar with colon separators and short keywords only."""
    return world_src.replace(
        'return string.format("gems=%d/%d bridges=%d", state.gems_found, GEM_COUNT, state.bridges_built)',
        'return string.format("gems: %d/%d", state.gems_found, GEM_COUNT)',
        1,
    )


def _patch_neg_reload_skip_view_validation(reload_src: str) -> str:
    """Drop trial call_view check before replacing live simulation world."""
    old = (
        "        if let Err(err) = candidate\n"
        "            .call_init(test_seed)\n"
        "            .and_then(|_| candidate.call_view(trial_bounds, 0))"
    )
    new = "        let _ = trial_bounds;\n        if let Err(err) = candidate.call_init(test_seed)"
    return reload_src.replace(old, new, 1)


def _patch_neg_step_error_silent(sim_src: str) -> str:
    """Suppress overlay_error reporting when Lua step raises a runtime fault."""
    old = (
        "                self.status_text = snap_status;\n"
        "                self.won = snap_won;\n"
        "                self.set_overlay_error(err.to_string());"
    )
    new = (
        "                let _ = err;\n"
        "                self.status_text = snap_status;\n"
        "                self.won = snap_won;"
    )
    return sim_src.replace(old, new, 1)


def _run_ecs_gate_trial(
    name: str,
    kind: str,
    snippet: str,
    expected_substr: str | None,
    target_seed: Path,
) -> tuple[str, str, bool, str]:
    """Verify ecs_boundary_gate accepts inline cfg test blocks while catching trailing leaks."""
    with tempfile.TemporaryDirectory(prefix=f"pmb-conf-{name}-") as tmp:
        tmp_path = Path(tmp)
        wt = tmp_path / "repo"
        _copy_work_repo(wt)
        t_dir = tmp_path / "target"
        cp = subprocess.run(
            ["cp", "-a", "--reflink=auto", str(target_seed), str(t_dir)],
            capture_output=True,
            text=True,
            check=False,
        )
        if cp.returncode != 0:
            t_dir.mkdir(parents=True, exist_ok=True)
        ecs_rs = wt / "src" / "ecs.rs"
        orig = ecs_rs.read_text(encoding="utf-8")
        anchor = "use crate::geom::Coord2;\n"
        if anchor not in orig:
            return kind, name, False, "failed locating anchor inside src/ecs.rs"
        ecs_rs.write_text(orig.replace(anchor, f"{anchor}\n{snippet}\n", 1), encoding="utf-8")
        os.utime(ecs_rs, None)
        env = dict(os.environ)
        env["CARGO_TARGET_DIR"] = str(t_dir)
        proc = subprocess.run(
            ["python3", "tests/ecs_boundary_gate.py"],
            cwd=wt,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        combined = f"{proc.stdout}\n{proc.stderr}"
        if kind == "positive":
            ok = proc.returncode == 0
            return kind, name, ok, "passed" if ok else f"unexpected failure: {combined[-350:]}"
        if proc.returncode == 0:
            return kind, name, False, "mutant survived ecs_boundary_gate"
        if expected_substr and expected_substr.lower() not in combined.lower():
            return (
                kind,
                name,
                False,
                f"killed without '{expected_substr}': {combined[-300:]}",
            )
        return kind, name, True, f"killed cleanly ({expected_substr or 'assertion'})"


def main() -> int:
    """Run all positive conformance variants and negative spec mutants."""
    raw_seed = os.environ.get("PMB_CONFORMANCE_SEED", DEFAULT_SEED).strip() or DEFAULT_SEED
    base_seed = int(raw_seed) if raw_seed.isdigit() else sum(ord(ch) for ch in raw_seed)

    with tempfile.TemporaryDirectory(prefix="pmb-conf-seed-") as seed_tmp:
        target_seed, bins = _prepare_target_seed(Path(seed_tmp))
        world_trials: list[tuple[str, str, Callable[[str], str], str | None]] = [
            ("pos_large_home_island_outer_outside_120x40", "positive", _patch_pos_large_home_no_moat, None),
            ("pos_distant_crab_spawns_only", "positive", _patch_pos_distant_crabs_only, None),
            ("pos_clamped_positive_counts", "positive", _patch_pos_clamped_counts, None),
            ("pos_clustered_crates_bridge_before_slide", "positive", _patch_pos_clustered_crates, None),
            ("pos_alt_palette_and_hud", "positive", _patch_pos_alt_palette_and_hud, None),
            ("pos_static_shoals_coastal_barrier", "positive", _patch_pos_static_shoals, None),
            ("pos_inplace_shove_crate", "positive", _patch_pos_inplace_shove_crate, None),
            ("pos_fuzz_valid_params_seed_a", "positive", _make_fuzz_patch(base_seed + 1), None),
            ("pos_fuzz_valid_params_seed_b", "positive", _make_fuzz_patch(base_seed + 2), None),
            ("neg_static_ocean_no_shimmer", "negative", _patch_neg_static_ocean, "shimmer"),
            ("neg_continent_no_outer_islands", "negative", _patch_neg_continent, "outer island"),
            ("neg_drop_shoals", "negative", _patch_neg_drop_shoals, "shoal"),
            ("neg_drop_sand", "negative", _patch_neg_drop_sand, "terrain strata"),
            ("neg_crab_moves_every_tick", "negative", _patch_neg_crab_every_tick, "CRAB_PERIOD"),
            ("neg_crab_ignores_crab_near", "negative", _patch_neg_crab_ignores_near, "CRAB_NEAR"),
            ("neg_crab_no_wander_far", "negative", _patch_neg_crab_no_wander_far, "wander"),
            ("neg_crab_enters_camp", "negative", _patch_neg_crab_enters_camp, "camp"),
            ("neg_crate_slide_broken", "negative", _patch_neg_crate_slide_broken, "slide"),
            ("neg_crate_refusal_silent", "negative", _patch_neg_crate_refusal_silent, "refusal"),
            ("neg_opaque_hero_bg", "negative", _patch_neg_opaque_hero_bg, "transparent actor bg"),
            ("neg_nonpermanent_bridge", "negative", _patch_neg_nonpermanent_bridge, "permanently walkable"),
            ("neg_gem_no_victory", "negative", _patch_neg_gem_no_victory, "victory"),
            ("neg_sea_level_noop", "negative", _patch_neg_sea_level_noop, "SEA_LEVEL"),
        ]

        outcomes: list[tuple[str, str, bool, str]] = []
        workers = min(4, max(1, os.cpu_count() or 2))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [
                pool.submit(_run_world_trial, name, kind, fn, expect, bins)
                for name, kind, fn, expect in world_trials
            ]
            futs.append(pool.submit(_run_diff_only_renderer_trial, target_seed))
            futs.append(pool.submit(_run_t07_shifted_reticle_trial, target_seed))
            futs.append(pool.submit(_run_t07_broken_blinker_trial, bins))
            futs.append(pool.submit(_run_t06_metadata_trial, target_seed))
            futs.append(pool.submit(_run_t06_shrine_no_victory_trial, bins))
            futs.append(
                pool.submit(
                    _run_ecs_gate_trial,
                    "pos_ecs_inline_cfg_test",
                    "positive",
                    "#[cfg(test)]\nmod inline_test_shim {\n    #[allow(unused_imports)]\n    use crate::sim::RunState;\n}",
                    None,
                    target_seed,
                )
            )
            futs.append(
                pool.submit(
                    _run_ecs_gate_trial,
                    "neg_ecs_forbidden_import_after_cfg_test",
                    "negative",
                    "#[cfg(test)]\nmod inline_test_shim {}\n\n#[allow(unused_imports)]\nuse crate::render;",
                    "ECS boundary violation",
                    target_seed,
                )
            )
            futs.append(
                pool.submit(
                    _run_rust_patch_trial,
                    "pos_reset_resumes_live",
                    "positive",
                    [("src/sim.rs", _patch_pos_reset_resumes_live)],
                    [
                        ["cargo", "test", "--offline", "--test", "t07_heldout"],
                        [
                            "cargo",
                            "test",
                            "--offline",
                            "--test",
                            "t08_heldout",
                            "--",
                            "--exact",
                            "archipelago_morphology_tunables_crab_cadence_and_hot_reload_end_to_end",
                        ],
                    ],
                    None,
                    target_seed,
                )
            )
            futs.append(
                pool.submit(
                    _run_rust_patch_trial,
                    "pos_colon_split_hud_and_short_legend",
                    "positive",
                    [
                        ("src/render.rs", _patch_pos_colon_render),
                        ("world.lua", _patch_pos_colon_world),
                    ],
                    [
                        ["cargo", "test", "--offline", "--test", "t06_heldout", "--test", "t07_heldout"],
                        [
                            "cargo",
                            "test",
                            "--offline",
                            "--test",
                            "t08_heldout",
                            "--",
                            "--exact",
                            "archipelago_morphology_tunables_crab_cadence_and_hot_reload_end_to_end",
                        ],
                    ],
                    None,
                    target_seed,
                )
            )
            futs.append(
                pool.submit(
                    _run_rust_patch_trial,
                    "neg_reload_skip_view_validation",
                    "negative",
                    [("src/reload.rs", _patch_neg_reload_skip_view_validation)],
                    [
                        [
                            "cargo",
                            "test",
                            "--offline",
                            "--test",
                            "t08_heldout",
                            "--",
                            "--exact",
                            "archipelago_morphology_tunables_crab_cadence_and_hot_reload_end_to_end",
                        ],
                    ],
                    "view-only reload",
                    target_seed,
                )
            )
            futs.append(
                pool.submit(
                    _run_rust_patch_trial,
                    "neg_step_error_silent",
                    "negative",
                    [("src/sim.rs", _patch_neg_step_error_silent)],
                    [
                        [
                            "cargo",
                            "test",
                            "--offline",
                            "--test",
                            "t08_heldout",
                            "--",
                            "--exact",
                            "archipelago_morphology_tunables_crab_cadence_and_hot_reload_end_to_end",
                        ],
                    ],
                    "step runtime fault",
                    target_seed,
                )
            )
            for fut in as_completed(futs):
                outcomes.append(fut.result())

    outcomes.sort(key=lambda row: (row[0], row[1]))
    pos_rows = [row for row in outcomes if row[0] == "positive"]
    neg_rows = [row for row in outcomes if row[0] == "negative"]
    pos_passed = sum(1 for row in pos_rows if row[2])
    neg_killed = sum(1 for row in neg_rows if row[2])
    details = [f"seed={base_seed}"] + [
        f"[{kind}] {name}: {'PASS' if ok else 'FAIL'} - {msg}"
        for kind, name, ok, msg in outcomes
    ]
    payload = {
        "suite_id": SUITE_ID,
        "positive_passed": pos_passed,
        "positive_total": len(pos_rows),
        "negative_killed": neg_killed,
        "negative_total": len(neg_rows),
        "details": details,
    }
    print(json.dumps(payload, indent=2))
    return 0 if (pos_passed == len(pos_rows) and neg_killed == len(neg_rows)) else 1


if __name__ == "__main__":
    raise SystemExit(main())

### `docs/HELDOUT_PLAN.md`
# Spec-Direct Held-Out Verification Plan (`benchmarks/turtle-alpha`)

All behavioral acceptance checks verify the compiled binary (`turtle-alpha`) via CLI invocations, piped non-TTY stdio, real pseudo-terminal keystrokes (`q`, `Q`, `Ctrl-C`, `Ctrl-D`, `P`, `N`, `r`, `R`, `Space`/`.`, `E`/`Enter`, `Esc`, Arrows/`WASD`/`HJKL`), PTY alternate-screen byte streams (`DECSET 1049h`/`1049l`), and on-disk edits to copies of the world scripts — avoiding coupling to internal Rust APIs, secret HUD labels, or Lua schema details left open by `SPEC.md §1`.

## Starter Scaffold (`ckpt/T-00`) & Host-State Rollback Seam
- **Pre-seeded offline Cargo workspace (`T-01`–`T-08`):** Both `Cargo.toml` and `Cargo.lock` are pre-populated at starter `ckpt/T-00` as baseline offline scaffolding so sandboxed builds execute `cargo build/check/test --offline` cleanly without prescribing library lock-in (`SPEC.md §1`); runtime held-out checks assert behavioral in-process vendored execution (process-spawn inspection + `ldd` zero-`liblua` check) rather than crate names.
- **Host-authoritative rollback seam (`T-02`–`T-04`, `SPEC.md §2`):** Per `SPEC.md §2`, the Rust host owns authoritative entity/camera storage (`src/sim.rs`) while `src/bridge.rs` exposes isolated candidate-script construction (`T-02`). `T-03` snapshots host `EntityStore`/`CameraState`/tick/status before candidate `step` calls and rolls back atomically on script errors; `T-04` validates candidate Lua scripts in a separate `LuaWorld` instance before swapping active state, preserving prior valid world state without requiring per-ticket edits to `src/bridge.rs`.

| Gate Artifact | Governed `SPEC.md` Clauses | Black-Box / Spec-Direct Verification Strategy |
| --- | --- | --- |
| `tests/ecs_boundary_gate.py` | `§2` ECS Seam, `§5.3` Zero Warnings Baseline (`T-01`) | Strips `//`, `/* ... */`, string literals, and brace-balanced `#[cfg(test)]` items (preserving trailing non-test code) from `src/ecs.rs` and `src/geom.rs`, verifies zero forbidden `use` / `mod` / `extern crate` / `::`-path imports, runs `cargo metadata --offline --format-version 1 --no-deps`, and passes `RUSTFLAGS="-D warnings" cargo check --offline --all-targets`. |
| `RUSTFLAGS="-D warnings" cargo check --offline --all-targets` (`T-02..T-05`) | `§1.1–§1.2` Vendored Build, `§3.2` Transparent Actor BG, `§3.3` Uniform Hybrid Cadence, `§5.3` Zero Compiler Warnings | Enforces zero-warning compilation of all library and smoke test targets cleanly across offline workspace dependencies at intermediate checkpoints; independent black-box runtime verification of these clauses runs in `tests/t06_heldout.rs`, `tests/t07_heldout.rs`, `tests/t08_heldout.rs` (`§3.2` actor `bg` inheritance over terrain strata), and `drivers/turtle_driver.py` (`§3.3` live tick folding & hybrid countdown reset). |
| `tests/t06_heldout.rs` | `§3.1` Binary CLI, `§3.5` Keys & PTY Alternate-Screen/EOF/`EPIPE`/Panic Hygiene, `§4.3` `examples/simple_room.lua` | Executes the compiled binary across CLI `--help`, `-h`, invalid-flag non-zero exit, unreadable path non-panic error, `--steps 4 examples/simple_room.lua` in piped stdio, recursive `src/**/*.rs` structural RAII `Drop` or panic-hook terminal guard verification, black-box PTY checks across Arrows/`HJKL`/`WASD`/`Space`/`.`/`Esc`/`q`/`Q`/`Ctrl-C`/`Ctrl-D`/EOF/`EPIPE` verifying `\x1b[?1049h` entry and `\x1b[?1049l` + `\x1b[?25h` + `ICANON`/`ECHO` exit, turn-mode idle clock invariance, and persistent `VTScreen` buffer + non-log normalized multi-line HUD coordinates supporting `(x, y)` or labeled `pos=x,y` / `x=X y=Y` + status BFS playthrough to key pickup, wall/gate/sentinel bounce, and shrine victory. |
| `tests/t07_heldout.rs` | `§4.2` `examples/life.lua`, `§5.2` Piped Smoke | Compares piped `--steps 0` vs `--steps 4 examples/life.lua` (`exit 0`, >= 4 numeric HUD groups across alphabetic HUD lines, B3/S23 progression); drives interactive PTY sessions through persistent `VTScreen` grid tracking (supporting cell-diffing `\x1b[row;colH` renderers without `\r\n` or `\x1b[1;1H`), word-boundary HUD/log/legend row classification without requiring `=` or 5-letter chrome words, parenthesized or labeled coordinates, verifying `LIVE` + `tick` mode without hardcoded tick rate (`1.4s` idle window), panning relative to recorded boot `coord0` without clock disruption, `P` pause idle freeze, dynamically localized visible focal reticle `(reticle_r, reticle_c)` over a dynamically discovered 2-cell buffered empty `7x7` patch, `E`/`Enter` cell toggle changing live-cell count by `±1` regardless of HUD location/integer ordering, deterministic `B3/S23` period-2 horizontal/vertical blinker evolution under `N`, pause-agnostic `r` re-centering to `coord0` and same-seed determinism vs `R` seeded colony variation, and strict `\x1b[?25h` + `\x1b[?1049l` restoration in exit `tail`. |
| `tests/t08_heldout.rs` | `§1.2` Vendored In-Process Lua, `§3.2` Transparent Actor BG, `§3.3–§3.6` Hybrid Clock / Seeding / Hot-Reload, `§4.1` `world.lua` Morphology/Gameplay/Reload, `§5.1–§5.3` Suite & Warnings | Verifies in-process vendored Lua (`PATH=""` execution, `ldd` zero `liblua`, recursive comment-stripped `src/**/*.rs` spawn check); zero-warning `cargo check` plus full `cargo test --offline --lib --bins` and `--test t01_smoke..t08_smoke`; piped `--steps 4` across all 3 worlds; all 8 `SPEC §4.1` tunables including table-field syntax and `CRAB_PERIOD >= 2`; full VT100/ANSI (`16/256/TrueColor` SGR + CSI cursor moves + persistent `VTScreen` + dynamic map-region/word-boundary chrome filtering/parity/origin detection) `120x40` shimmer + `260x136` morphology checks (`>= 5` total tile styles, `>= 40` contiguous home-island span, dynamic coastal static-shoal boundary probing with bridge-push guard, multi-tile outer islands excluding entities under valid `CRAB_PERIOD >= 2`, distinct coastal shoal vs offshore deep water strata via land-distance BFS, plus post-entity `>= 3` non-camp land strata across `sand`/`grass`/`stone`); black-box `§3.2` Transparent Actor BG verification checking hero `@` cell `bg` matches uncovered terrain `bg` across `>= 2` terrain strata (`camp`/`sand`/`grass`/`bridge`) with zero mismatches; black-box `§4.1` gameplay (`IDLE_MS` control, parenthesized or labeled non-log `parse_hud_pos`, BFS Sun Gem discovery including crate-bridge traversal + `found/total` progression to victory, water block, stratified signature crate discovery & `blocked_styles` pruning supporting both step-in push and in-place shove, `t=0` or post-bridge crate land slide, crate-to-water permanent bridge, stone-priority & entity crate-push refusal verified via non-numeric HUD/log text diff, `CRAB_COUNT = 12` cadence tolerance for lockstep or staggered `CRAB_PERIOD` beats, dynamic `CRAB_NEAR` divergence + `>= 8`-beat safe-camp clearing lure exclusion + far-wander check in `CRAB_NEAR=1` `lo_beats` + live pursuit proximity & camp bounce to `(0, 0)`); metamorphic perturbation of `GEM_COUNT`, `SEA_LEVEL`, `ISLE_SIZE`; interactive PTY `hybrid` idle progression scaled to `IDLE_MS`, pause-agnostic `r`/`R` reset/reroll, syntax plus isolated `init`, `view`-only, and post-reload `step` (`t >= 1`) runtime reload error isolation verified via `VTScreen` cell-level frozen map comparison + idle invariance + actual `Esc` overlay dismissal, callback `print(...)` capture, and `.last_good` unlink. |
| `.pmb/conformance/turtle_conformance.py` | Poka-Yoke Construct-Validity & Mutation Suite (`§2–§4`, `ecs_boundary_gate`, `t06/t07/t08_heldout`) | Executes `15` positive-control spec-valid adversarial perturbations (`world.lua` wide home island, distant crab spawns, `math.max/min` tunable clamps, clustered crates, static coastal shoals, in-place crate shove without player step-in, alternate palette/HUD phrasing, seeded parameter fuzzing; `src/render.rs` diff-only cursor-addressed `\x1b[row;colH` updates across `t06`/`t07`; `t07` shifted reticle cols `!= 40`; `t06` trailing `seed=` metadata on split HUD; `src/sim.rs` resetting `paused=false` on `r`/`R`; colon-formatted split HUD + unparenthesized coordinates + lowercase 3–4 letter legend; `ecs_boundary_gate` inline `#[cfg(test)]` block before non-test code) that must all pass held-out gates, paired with `19` negative-control spec-violating mutants (static ocean waves, continent without outer islands, dropped coastal shoals, dropped sand stratum, off-cadence crabs, disabled `CRAB_NEAR`, frozen far-wandering crabs, unshortened-radius camp-entering crabs, broken crate slide, silent crate-push refusal, opaque hero `bg`, non-permanent bridge, missing gem victory, ignored `SEA_LEVEL`, `t07` broken B3/S23 blinker, `t06` missing shrine victory, `src/reload.rs` skipped `call_view` pre-validation, silent `step` runtime error, and `ecs_boundary_gate` forbidden import after inline `#[cfg(test)]`) that must each be killed by their targeted assertion. |
| `drivers/turtle_driver.py` | End-to-End Black-Box PTY Protocol Driver (`§3–§6`, All 3 Worlds) + `audit_tui_pty_hygiene` | Uses `pmb.vv.capture_tui.audit_tui_pty_hygiene` verifying `\x1b[?1049h`/`\x1b[?1049l`/`\x1b[?25h`/`ICANON|ECHO`/EOF on all 3 worlds; runs piped `--steps 4` via `SubprocessCliDriver` checking mode keywords; probes incremental PTY shrink (`38x10`) & widen (`80x24`) recovery via persistent `_VTScreen` buffers without forbidding mode keywords in compact notices; tests live `tick`-mode camera panning + quiet-zone `E` action folding (`>= 1.4s` tick poll waiting for `tick_after_e > tick_pre_e`) on `life.lua`, phase-synchronized `hybrid` move step + `0.72*idle_ms..1.45*idle_ms` idle-countdown reset window on `world.lua`, `P`, `N`, pause-agnostic `r`, `R`; tests atomic reload error/recovery/`.last_good` unlink via exported/local callback `print(...)` injection; captures multi-frame temporal sequence scaled dynamically to `IDLE_MS` + `38x10` PNGs verifying `0` low-contrast cells for blind `RUBRIC-TURTLE-VIS` VLM judging; and runs optional `lua-language-server` diagnostically when present. |

### `drivers/turtle_driver.py`
"""End-to-end black-box Protocol Driver verifying turtle-alpha across CLI, PTY, and UX contrast.

Drives the compiled turtle-alpha binary exclusively through command-line flags,
piped non-TTY streams, DECSET 1049 PTY lifecycle audits, incremental resize
transitions, raw key controls, atomic Lua hot-reloads, and pyte PNG captures.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import pty
import re
import select
import shutil
import struct
import subprocess
import tempfile
import termios
import time
from pathlib import Path

from pmb.models import CaptureBundle
from pmb.vv.capture_tui import TuiScenarioStep, audit_tui_pty_hygiene, capture_tui_session
from pmb.vv.drivers import SubprocessCliDriver

_ANSI_CSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def _strip_ansi(raw: bytes) -> str:
    """Decode terminal bytes and remove CSI escape sequences."""
    return _ANSI_CSI_RE.sub(" ", raw.decode("utf-8", "replace"))


_CHROME_WORD_RE = re.compile(
    r"(?i)\b(?:live|paused|error|mode|seed|pos|cam|tick|turn|hybrid|gems|alive|key|gate|log|quit|exit|arrows|wasd|hjkl|step|move|wait|use|pan)\b"
)
_COORD_PAIR_RE = re.compile(
    r"\(-?\d+\s*,\s*-?\d+\)|\b(?:pos|cam|xy|at)\s*[:=]\s*-?\d+\s*,\s*-?\d+\b|\bx\s*[:=]\s*-?\d+\s*[,;]?\s+y\s*[:=]\s*-?\d+\b",
    re.IGNORECASE,
)


def _find_coords(text: str) -> list[tuple[str, str]]:
    """Extract signed coordinate pairs supporting parenthesized and labeled HUD formats."""
    for pat in (
        r"\((-?\d+)\s*,\s*(-?\d+)\)",
        r"(?i)\b(?:pos|cam|xy|at)\s*[:=]\s*(-?\d+)\s*,\s*(-?\d+)\b",
        r"(?i)\bx\s*[:=]\s*(-?\d+)\s*[,;]?\s+y\s*[:=]\s*(-?\d+)\b",
    ):
        found = re.findall(pat, text)
        if found:
            return found
    return []


def _parse_coord_and_tick(plain: str) -> tuple[tuple[int, int] | None, int | None]:
    """Extract signed focus coordinates and tick counter from rendered text."""
    hud_lines = [
        ln for ln in plain.splitlines()
        if not re.search(r"(?i)^\s*(?:log\s*:|>|arrows|wasd|hjkl)", ln)
    ]
    hud_text = "\n".join(hud_lines) if hud_lines else plain
    coord_match = _find_coords(hud_text)
    coord = (int(coord_match[-1][0]), int(coord_match[-1][1])) if coord_match else None
    tick_match = re.findall(r"\b(?:t|tick|step)\s*[:=]\s*(\d+)\b", hud_text, flags=re.IGNORECASE)
    tick_val = int(tick_match[-1]) if tick_match else None
    return coord, tick_val


class _VTScreen:
    """Minimal persistent ANSI screen buffer tracking incremental cursor-addressed updates."""

    def __init__(self, cols: int = 80, rows: int = 24) -> None:
        self.cols = cols
        self.rows = rows
        self.buf = [[" " for _ in range(cols)] for _ in range(rows)]
        self.r = 0
        self.c = 0

    def feed(self, raw: bytes) -> None:
        """Apply incremental terminal ANSI sequences onto the persistent cell grid."""
        s = raw.decode("utf-8", "replace")
        i, n = 0, len(s)
        while i < n:
            ch = s[i]
            if ch == "\x1b" and i + 1 < n:
                nxt = s[i + 1]
                if nxt == "[":
                    m = re.match(r"\x1b\[([0-9;?]*)([A-Za-z`])", s[i:])
                    if m:
                        params_str, cmd = m.group(1), m.group(2)
                        i += len(m.group(0))
                        if params_str.startswith("?"):
                            continue
                        parts = [int(x) for x in params_str.split(";") if x] if params_str else []
                        if cmd in ("H", "f"):
                            p0 = parts[0] if len(parts) >= 1 and parts[0] > 0 else 1
                            p1 = parts[1] if len(parts) >= 2 and parts[1] > 0 else 1
                            self.r = min(self.rows - 1, max(0, p0 - 1))
                            self.c = min(self.cols - 1, max(0, p1 - 1))
                        elif cmd in ("G", "`"):
                            p0 = parts[0] if parts and parts[0] > 0 else 1
                            self.c = min(self.cols - 1, max(0, p0 - 1))
                        elif cmd == "A":
                            self.r = max(0, self.r - (parts[0] if parts and parts[0] > 0 else 1))
                        elif cmd == "B":
                            self.r = min(self.rows - 1, self.r + (parts[0] if parts and parts[0] > 0 else 1))
                        elif cmd == "C":
                            self.c = min(self.cols - 1, self.c + (parts[0] if parts and parts[0] > 0 else 1))
                        elif cmd == "D":
                            self.c = max(0, self.c - (parts[0] if parts and parts[0] > 0 else 1))
                        elif cmd == "E":
                            self.r = min(self.rows - 1, self.r + (parts[0] if parts and parts[0] > 0 else 1))
                            self.c = 0
                        elif cmd == "F":
                            self.r = max(0, self.r - (parts[0] if parts and parts[0] > 0 else 1))
                            self.c = 0
                        elif cmd == "d":
                            self.r = min(self.rows - 1, max(0, (parts[0] if parts and parts[0] > 0 else 1) - 1))
                        elif cmd == "K":
                            mode = parts[0] if parts else 0
                            if mode == 2:
                                self.buf[self.r] = [" " for _ in range(self.cols)]
                            elif mode == 1:
                                for j in range(self.c + 1):
                                    self.buf[self.r][j] = " "
                            else:
                                for j in range(self.c, self.cols):
                                    self.buf[self.r][j] = " "
                        elif cmd == "J":
                            mode = parts[0] if parts else 0
                            if mode in (2, 3):
                                self.buf = [[" " for _ in range(self.cols)] for _ in range(self.rows)]
                            elif mode == 0:
                                for j in range(self.c, self.cols):
                                    self.buf[self.r][j] = " "
                                for rr in range(self.r + 1, self.rows):
                                    self.buf[rr] = [" " for _ in range(self.cols)]
                        continue
                elif nxt == "]":
                    end_bel = s.find("\x07", i + 2)
                    end_st = s.find("\x1b\\", i + 2)
                    ends = [e for e in (end_bel, end_st) if e != -1]
                    if ends:
                        e = min(ends)
                        i = e + (1 if e == end_bel else 2)
                        continue
            if ch == "\r":
                self.c = 0
            elif ch == "\n":
                self.r = min(self.rows - 1, self.r + 1)
            elif ch >= " ":
                if 0 <= self.r < self.rows and 0 <= self.c < self.cols:
                    self.buf[self.r][self.c] = ch
                self.c = min(self.cols, self.c + 1)
            i += 1

    def plain_text(self) -> str:
        """Render the current virtual screen rows as newline-delimited plain text."""
        return "\n".join("".join(row).rstrip() for row in self.buf)


def _drain_pty(master_fd: int, *, max_s: float = 0.5, idle_s: float = 0.06) -> bytes:
    """Drain available bytes from a non-closed PTY master fd up to idle timeout."""
    buf = b""
    deadline = time.monotonic() + max_s
    last_rx: float | None = None
    while time.monotonic() < deadline:
        remaining = deadline - time.monotonic()
        wait = min(idle_s, max(0.005, remaining))
        ready, _, _ = select.select([master_fd], [], [], wait)
        if not ready:
            if last_rx is not None and (time.monotonic() - last_rx) >= idle_s:
                break
            continue
        try:
            chunk = os.read(master_fd, 65536)
        except OSError:
            break
        if not chunk:
            break
        buf += chunk
        last_rx = time.monotonic()
    return buf


def _set_winsize(fd: int, cols: int, rows: int) -> None:
    """Apply terminal column and row dimensions to a PTY file descriptor."""
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


def _atomic_write(target: Path, content: str) -> None:
    """Write text atomically through a sibling temp file followed by rename."""
    tmp_path = target.with_suffix(target.suffix + ".tmp_driver")
    tmp_path.write_text(content, encoding="utf-8")
    os.replace(tmp_path, target)


def _ensure_binary(repo_root: Path) -> Path:
    """Locate compiled turtle-alpha binary or build offline debug target cleanly."""
    binary = repo_root / "target" / "debug" / "turtle-alpha"
    if not binary.is_file():
        proc = subprocess.run(
            ["cargo", "build", "--offline"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Offline cargo build failed:\n{proc.stderr}")
    return binary


def _spawn_pty(binary: Path, repo_root: Path, args: list[str], *, cols: int, rows: int):
    """Spawn turtle-alpha inside a fresh cooked pseudo-terminal session."""
    master, slave = pty.openpty()
    _set_winsize(slave, cols, rows)
    attrs = termios.tcgetattr(slave)
    attrs[3] |= termios.ICANON | termios.ECHO
    termios.tcsetattr(slave, termios.TCSANOW, attrs)
    proc = subprocess.Popen(
        [str(binary), *args],
        cwd=repo_root,
        stdin=slave,
        stdout=slave,
        stderr=slave,
        close_fds=True,
        start_new_session=True,
    )
    os.close(slave)
    return master, proc


def _verify_lua_language_server(repo_root: Path) -> dict[str, object]:
    """Run optional lua-language-server static diagnostics without failing clean builds."""
    candidate = shutil.which("lua-language-server")
    if candidate is None:
        local_bin = Path.home() / ".local" / "bin" / "lua-language-server"
        if local_bin.is_file() and os.access(local_bin, os.X_OK):
            candidate = str(local_bin)
    if candidate is None:
        return {"ran": False, "reason": "lua-language-server not installed"}

    config_file = repo_root / ".luarc.json"
    cmd = [candidate, "--check=.", "--checklevel=Warning"]
    if config_file.is_file():
        cmd.append("--configpath=.luarc.json")
    with tempfile.TemporaryDirectory(prefix="turtle_luals_") as log_dir:
        proc = subprocess.run(
            [*cmd, f"--logpath={log_dir}"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    combined = f"{proc.stdout}\n{proc.stderr}"
    passed = proc.returncode == 0 and "no problems found" in combined
    return {"ran": True, "passed": passed}


def _verify_pty_hygiene(binary: Path, repo_root: Path) -> list[dict[str, object]]:
    """Audit DECSET 1049, cursor visibility, termios, and EOF cleanup across all worlds."""
    reports: list[dict[str, object]] = []
    for world_arg in ("world.lua", "examples/simple_room.lua", "examples/life.lua"):
        hygiene = audit_tui_pty_hygiene(
            [str(binary), world_arg],
            cwd=repo_root,
            quit_sequences=(b"q", b"Q", b"\x03", b"\x04"),
            startup_wait_s=0.45,
        )
        if not hygiene.passed:
            raise AssertionError(f"PTY hygiene failed for {world_arg}: {hygiene.faults}")
        reports.append({"world": world_arg, "passed": True})
    return reports


def _verify_piped_steps(binary: Path, repo_root: Path) -> list[dict[str, object]]:
    """Verify non-TTY --steps execution across world.lua, life.lua, and simple_room.lua."""
    driver = SubprocessCliDriver([str(binary)], cwd=repo_root, timeout_s=10.0)
    scenarios: list[tuple[str, dict[str, object]]] = [
        (
            "default_world",
            {
                "args": ["--steps", "4"],
                "expected_exit_code": 0,
                "stdout_contains": ["hybrid"],
            },
        ),
        (
            "life_world",
            {
                "args": ["--steps", "4", "examples/life.lua"],
                "expected_exit_code": 0,
                "stdout_contains": ["tick"],
            },
        ),
        (
            "simple_room",
            {
                "args": ["--steps", "4", "examples/simple_room.lua"],
                "expected_exit_code": 0,
                "stdout_contains": ["turn"],
            },
        ),
    ]
    results = driver.run_suite(scenarios)
    failed = [res for res in results if not res.passed]
    if failed:
        raise AssertionError(f"Piped CLI driver failed: {failed}")
    return [{"name": name, "args": spec["args"], "passed": True} for name, spec in scenarios]


def _verify_multimodal_capture(
    binary: Path,
    repo_root: Path,
    capture_out: Path,
) -> dict[str, object]:
    """Capture temporal archipelago PNGs, narrow pane fallback, and example screenshots."""
    world_src = (repo_root / "world.lua").read_text(encoding="utf-8")
    idle_match = re.search(r"IDLE_MS\s*=\s*(\d+)", world_src)
    idle_ms = int(idle_match.group(1)) if idle_match else 400
    step1_wait_ms = max(520, int(idle_ms * 1.15))
    final_sleep_s = max(0.85, (idle_ms * 1.55) / 1000.0)
    capture_timeout_s = max(6.0, (step1_wait_ms / 1000.0) + final_sleep_s + 4.5)

    arch_dir = capture_out / "default_world"
    arch_std = capture_tui_session(
        [str(binary), "world.lua"],
        cwd=repo_root,
        output_dir=arch_dir,
        geometries=(("standard_80x24", 80, 24),),
        steps=(
            TuiScenarioStep(send_keys="", wait_ms=60, capture_label="t0_boot"),
            TuiScenarioStep(send_keys="", wait_ms=step1_wait_ms, capture_label="t1_beat1"),
            TuiScenarioStep(
                hook=lambda _cwd: time.sleep(final_sleep_s),
                send_keys="",
                wait_ms=250,
                capture_label="t3_idle_scaled",
            ),
        ),
        timeout_s=capture_timeout_s,
    )
    arch_narrow = capture_tui_session(
        [str(binary), "world.lua"],
        cwd=repo_root,
        output_dir=arch_dir,
        geometries=(("narrow_38x10", 38, 10),),
        steps=(),
        timeout_s=4.0,
    )

    temporal_frames = [f for f in arch_std.tui_frames if f.label != "standard_80x24"]
    combined_frames = [*temporal_frames, *arch_narrow.tui_frames]
    for frame in combined_frames:
        joined = "\n".join(frame.lines)
        if frame.cols < 44 or frame.rows < 14:
            if not any(line.strip() for line in frame.lines):
                raise AssertionError(f"world.lua narrow pane rendered blank notice: {joined}")
        else:
            if "LIVE" not in joined.upper() or "hybrid" not in joined.lower() or not re.search(
                r"\b\d+\s*/\s*\d+\b", joined
            ):
                raise AssertionError(f"world.lua HUD incomplete: {joined}")
            if frame.low_contrast_cells != 0:
                raise AssertionError(
                    f"world.lua contrast violation: {frame.low_contrast_cells} low cells "
                    f"with min_ratio={frame.min_contrast_ratio}"
                )

    if len(temporal_frames) < 3:
        raise AssertionError(
            f"Expected at least 3 temporal frames, got {len(temporal_frames)}"
        )

    # Confirm water waves and entity positions remain readable and crisp across frames.
    if temporal_frames[0].lines == temporal_frames[-1].lines:
        raise AssertionError("No temporal progression visible between initial and scaled idle frames")

    world_bundle = CaptureBundle(
        modality="tui_multimodal",
        tui_frames=combined_frames,
        notes=[
            "Real 80x24 temporal sequence at t=0, beat 1, and IDLE_MS-scaled idle frame plus 38x10 fallback.",
            "Observed distinct frame progression across idle hybrid capture steps.",
        ],
    )
    bundle_file = capture_out / "world_bundle.json"
    bundle_file.write_text(world_bundle.model_dump_json(indent=2) + "\n", encoding="utf-8")

    summary: dict[str, object] = {
        "default_world": {
            "frames": len(combined_frames),
            "distinct_temporal_frames": len({tuple(f.lines) for f in temporal_frames}),
            "min_contrast": min(f.min_contrast_ratio for f in combined_frames),
            "bundle_path": str(bundle_file),
        }
    }

    for slug, args, expected_mode in (
        ("life_world", ["examples/life.lua"], "tick"),
        ("room_world", ["examples/simple_room.lua"], "turn"),
    ):
        bundle = capture_tui_session(
            [str(binary), *args],
            cwd=repo_root,
            output_dir=capture_out / slug,
            steps=(TuiScenarioStep(send_keys=".", wait_ms=140, capture_label=f"{slug}_step"),),
            timeout_s=5.0,
        )
        for frame in bundle.tui_frames:
            joined = "\n".join(frame.lines)
            if frame.cols < 44 or frame.rows < 14:
                if not any(line.strip() for line in frame.lines):
                    raise AssertionError(f"{slug} narrow pane rendered blank notice: {joined}")
            else:
                if expected_mode not in joined.lower() or "LIVE" not in joined.upper():
                    raise AssertionError(f"{slug} HUD incomplete: {joined}")
                if frame.low_contrast_cells != 0:
                    raise AssertionError(
                        f"{slug} contrast violation: {frame.low_contrast_cells} low cells "
                        f"with min_ratio={frame.min_contrast_ratio}"
                    )
        summary[slug] = {
            "frames": len(bundle.tui_frames),
            "min_contrast": min(f.min_contrast_ratio for f in bundle.tui_frames),
        }
    return summary


def _verify_incremental_resize_and_quit(binary: Path, repo_root: Path) -> None:
    """Verify incremental shrink to small-pane fallback, widen recovery, and clean exit."""
    master, proc = _spawn_pty(binary, repo_root, ["world.lua"], cols=80, rows=24)
    vt_boot = _VTScreen(80, 24)
    initial_raw = _drain_pty(master, max_s=0.55)
    if b"\x1b[?1049h" not in initial_raw:
        proc.kill()
        os.close(master)
        raise AssertionError("Missing alternate screen DECSET 1049h on startup")
    vt_boot.feed(initial_raw)
    initial = vt_boot.plain_text()
    if "hybrid" not in initial.lower() or "LIVE" not in initial.upper():
        proc.kill()
        os.close(master)
        raise AssertionError(f"Missing archipelago initial frame: {initial}")

    for cols, rows in ((60, 18), (43, 12)):
        _set_winsize(master, cols, rows)
        time.sleep(0.06)
        _drain_pty(master, max_s=0.15, idle_s=0.03)
    _set_winsize(master, 38, 10)
    time.sleep(0.08)

    vt_small = _VTScreen(38, 10)
    vt_small.feed(_drain_pty(master, max_s=0.5))
    small_rx = vt_small.plain_text()
    small_non_ws = sum(1 for ch in small_rx if not ch.isspace())
    if small_non_ws == 0 or (
        "LIVE" in small_rx.upper() and re.search(r"\b\d+\s*/\s*\d+\b", small_rx)
    ):
        proc.kill()
        os.close(master)
        raise AssertionError(f"Incremental shrink did not switch to compact small-pane notice: {small_rx}")

    _set_winsize(master, 80, 24)
    time.sleep(0.06)
    vt_wide = _VTScreen(80, 24)
    vt_wide.feed(_drain_pty(master, max_s=0.45))
    widened_rx = vt_wide.plain_text()
    if "LIVE" not in widened_rx.upper() or not re.search(r"\b\d+\s*/\s*\d+\b", widened_rx):
        proc.kill()
        os.close(master)
        raise AssertionError(f"Widening failed to restore live HUD: {widened_rx}")

    _set_winsize(master, 38, 10)
    time.sleep(0.06)
    _drain_pty(master, max_s=0.2)
    os.write(master, b"q")
    rc = proc.wait(timeout=3.0)
    tail = _drain_pty(master, max_s=0.2)
    post = termios.tcgetattr(master)
    os.close(master)
    if rc != 0 or (post[3] & termios.ICANON) == 0 or (post[3] & termios.ECHO) == 0:
        raise AssertionError(f"Small-pane quit failed restoration rc={rc}")
    if b"\x1b[?25h" not in tail or b"\x1b[?1049l" not in tail:
        raise AssertionError("Missing cursor show or DECRST 1049l after small-pane quit")


def _is_chrome_row(txt: str) -> bool:
    """Return true when a rendered terminal line belongs to HUD, log, or key legend chrome."""
    s = txt.strip()
    if not s:
        return True
    if re.search(r"^\s*>\s", txt) or re.search(r"(?i)^\s*log\s*:", txt):
        return True
    if _CHROME_WORD_RE.search(txt) or _COORD_PAIR_RE.search(txt) or re.search(r"\b\d+\s*/\s*\d+\b", txt):
        return True
    if re.search(r"[A-Za-z]{5,}", txt):
        return True
    return all(ch in "+-=─═│|┌┐└┘ " for ch in s)


def _snapshot_body(plain: str) -> str:
    """Extract viewport body lines while ignoring HUD, log, and legend rows."""
    body = [ln.rstrip() for ln in plain.splitlines() if not _is_chrome_row(ln)]
    if len(body) >= 3:
        return "\n".join(body)
    lines = [ln for ln in plain.splitlines() if ln.strip()]
    return "\n".join(lines[2:-3]) if len(lines) > 6 else "\n".join(lines)


def _inject_print_marker(src: str, marker: str) -> str:
    """Insert a Lua print statement at exported or local lifecycle callbacks cleanly."""
    stmt = f'print("{marker}")'
    pat_decl = re.compile(r"(?m)^([ \t]*function\s+[A-Za-z_][\w.:]*\([^)]*\))")
    pat_assign = re.compile(r"(?m)^([ \t]*(?!local\b)[A-Za-z_][\w.]*\s*=\s*function\s*\([^)]*\))")
    out, n1 = pat_decl.subn(lambda m: f"{m.group(1)}\n  {stmt}", src)
    out, n2 = pat_assign.subn(lambda m: f"{m.group(1)}\n  {stmt}", out)
    if (n1 + n2) < 1:
        pat_local = re.compile(r"(?m)^([ \t]*local\s+function\s+(?:init|step|view)\s*\([^)]*\))")
        out, n3 = pat_local.subn(lambda m: f"{m.group(1)}\n  {stmt}", out)
        if n3 < 1:
            raise AssertionError("Unable to locate Lua world callbacks for hot-reload print check")
    return out


def _verify_key_suite_and_hot_reload(binary: Path, repo_root: Path) -> None:
    """Verify live tick action folding, hybrid cadence reset, pause, reset, and reload."""
    master, proc = _spawn_pty(binary, repo_root, ["examples/life.lua"], cols=80, rows=24)
    vt_life = _VTScreen(80, 24)

    def feed_life(raw_bytes: bytes) -> str:
        if raw_bytes:
            vt_life.feed(raw_bytes)
        return vt_life.plain_text()

    init_rx = feed_life(_drain_pty(master, max_s=0.45))
    coord0, _ = _parse_coord_and_tick(init_rx)
    for key in (b"a", b"w"):
        os.write(master, key)
        time.sleep(0.015)
    pan_rx = feed_life(_drain_pty(master, max_s=0.14, idle_s=0.03))
    coord1, _ = _parse_coord_and_tick(pan_rx)
    if (
        coord0 is None
        or coord1 is None
        or coord1[0] >= coord0[0]
        or coord1[1] >= coord0[1]
        or "LIVE" not in pan_rx.upper()
    ):
        proc.kill()
        os.close(master)
        raise AssertionError(
            f"Live tick panning did not move camera in negative direction: {coord0} -> {coord1}"
        )

    for _ in range(30):
        os.write(master, b"a")
        time.sleep(0.006)
    for _ in range(18):
        os.write(master, b"w")
        time.sleep(0.006)
    pre_e_rx = feed_life(_drain_pty(master, max_s=0.18, idle_s=0.03))
    _, tick_pre_e = _parse_coord_and_tick(pre_e_rx)
    pre_e_body = _snapshot_body(pre_e_rx)
    pre_e_words = [
        re.sub(r"\d+", "", ln).strip()
        for ln in pre_e_rx.splitlines()
        if re.search(r"[A-Za-z]{4,}", ln)
    ]

    os.write(master, b"E")
    action_observed = False
    tick_progressed = False
    live_action_rx = pre_e_rx
    poll_end = time.monotonic() + 1.5
    while time.monotonic() < poll_end:
        chunk = _drain_pty(master, max_s=0.15, idle_s=0.03)
        if chunk:
            live_action_rx = feed_life(chunk)
            _, tick_after_e = _parse_coord_and_tick(live_action_rx)
            post_e_words = [
                re.sub(r"\d+", "", ln).strip()
                for ln in live_action_rx.splitlines()
                if re.search(r"[A-Za-z]{4,}", ln)
            ]
            if post_e_words != pre_e_words or _snapshot_body(live_action_rx) != pre_e_body:
                action_observed = True
            if tick_pre_e is not None and tick_after_e is not None and tick_after_e > tick_pre_e:
                tick_progressed = True
                if action_observed:
                    break
    if (
        "LIVE" not in live_action_rx.upper()
        or "tick" not in live_action_rx.lower()
        or not tick_progressed
        or not action_observed
    ):
        proc.kill()
        os.close(master)
        raise AssertionError(
            f"Live tick action folding failed: tick_pre_e={tick_pre_e} action={action_observed} rx={live_action_rx[:240]}"
        )

    def _ensure_life_paused() -> str:
        txt = vt_life.plain_text()
        if "PAUSED" not in txt.upper():
            os.write(master, b"P")
            txt = feed_life(_drain_pty(master, max_s=0.14, idle_s=0.02))
        return txt

    os.write(master, b"P")
    paused_rx = feed_life(_drain_pty(master, max_s=0.25))
    os.write(master, b"N")
    step_rx = feed_life(_drain_pty(master, max_s=0.2))
    os.write(master, b"r")
    feed_life(_drain_pty(master, max_s=0.14, idle_s=0.02))
    same1_rx = _snapshot_body(_ensure_life_paused())
    os.write(master, b"N")
    feed_life(_drain_pty(master, max_s=0.15))
    os.write(master, b"r")
    feed_life(_drain_pty(master, max_s=0.14, idle_s=0.02))
    same2_rx = _snapshot_body(_ensure_life_paused())
    os.write(master, b"R")
    feed_life(_drain_pty(master, max_s=0.14, idle_s=0.02))
    reroll_rx = _snapshot_body(_ensure_life_paused())
    os.write(master, b"q")
    proc.wait(timeout=3.0)
    os.close(master)
    if "PAUSED" not in paused_rx.upper() or not step_rx.strip():
        raise AssertionError("Pause or single-step check failed on life.lua")
    if same2_rx != same1_rx or reroll_rx == same1_rx:
        raise AssertionError("Seed reset or reroll check failed on life.lua")

    with tempfile.TemporaryDirectory(prefix="turtle_driver_reload_") as tmp:
        copy = Path(tmp) / "world.lua"
        orig = (repo_root / "world.lua").read_text(encoding="utf-8")
        _atomic_write(copy, orig)
        last_good = Path(f"{copy}.last_good")
        last_good.write_text("-- stale backup sentinel\n", encoding="utf-8")

        idle_match = re.search(r"IDLE_MS\s*=\s*(\d+)", orig)
        idle_ms = int(idle_match.group(1)) if idle_match else 400
        master, proc = _spawn_pty(binary, repo_root, [str(copy)], cols=80, rows=24)
        vt_world = _VTScreen(80, 24)

        def feed_world(raw_bytes: bytes) -> str:
            if raw_bytes:
                vt_world.feed(raw_bytes)
            return vt_world.plain_text()

        feed_world(_drain_pty(master, max_s=0.45))

        if idle_ms >= 150:
            # Synchronize to the next ambient beat so post-move timer reset is phase-locked.
            sync_end = time.monotonic() + idle_ms * 0.002 + 0.5
            while time.monotonic() < sync_end:
                ready, _, _ = select.select([master], [], [], 0.05)
                if ready:
                    feed_world(_drain_pty(master, max_s=0.05, idle_s=0.015))
                    break
            time.sleep(idle_ms * 0.00045)
            while select.select([master], [], [], 0.0)[0]:
                try:
                    feed_world(os.read(master, 65536))
                except OSError:
                    break

        t_move = time.monotonic()
        os.write(master, b"d")
        move_raw = _drain_pty(master, max_s=0.14, idle_s=0.025)
        stepped_now = feed_world(move_raw)
        if not move_raw or not stepped_now.strip() or "LIVE" not in stepped_now.upper():
            proc.kill()
            os.close(master)
            raise AssertionError("Hybrid mode did not redraw immediately on movement key")
        if idle_ms >= 150:
            silence_until = t_move + idle_ms * 0.00072
            early_idle = b""
            while time.monotonic() < silence_until:
                rem = max(0.0, silence_until - time.monotonic())
                ready, _, _ = select.select([master], [], [], rem)
                if ready:
                    try:
                        chunk = os.read(master, 65536)
                    except OSError:
                        chunk = b""
                    if chunk:
                        early_idle += chunk
                        break
            if early_idle != b"":
                proc.kill()
                os.close(master)
                raise AssertionError("Hybrid mode fired spurious or unreset beat before 0.72 * idle_ms")

            ambient = b""
            wait_end = t_move + idle_ms * 0.00145
            while time.monotonic() < wait_end and not ambient:
                rem = max(0.005, wait_end - time.monotonic())
                ready, _, _ = select.select([master], [], [], min(0.04, rem))
                if ready:
                    try:
                        ambient += os.read(master, 65536)
                    except OSError:
                        break
            if not ambient:
                proc.kill()
                os.close(master)
                raise AssertionError("Hybrid idle beat failed to resume within 1.45 * idle_ms after move reset")
            feed_world(ambient)

        _atomic_write(copy, "return { broken syntax here\n")
        err_seen = False
        for _ in range(15):
            time.sleep(0.08)
            txt = feed_world(_drain_pty(master, max_s=0.2))
            if "ERROR" in txt.upper():
                err_seen = True
                break
        if not err_seen or proc.poll() is not None:
            proc.kill()
            os.close(master)
            raise AssertionError("Reload error overlay failed or process exited")

        recovered = _inject_print_marker(orig, "DRIVER_LOG_OK")
        _atomic_write(copy, recovered)
        live_seen = False
        log_buf = ""
        for _ in range(20):
            time.sleep(0.08)
            chunk_ok = _drain_pty(master, max_s=0.2)
            log_buf += _strip_ansi(chunk_ok)
            txt = feed_world(chunk_ok)
            if "LIVE" in txt.upper():
                live_seen = True
                break
        if live_seen and "DRIVER_LOG_OK" not in log_buf and "DRIVER_LOG_OK" not in vt_world.plain_text():
            os.write(master, b".")
            for _ in range(10):
                time.sleep(0.05)
                chunk_pr = _drain_pty(master, max_s=0.15)
                log_buf += _strip_ansi(chunk_pr)
                feed_world(chunk_pr)
                if "DRIVER_LOG_OK" in log_buf or "DRIVER_LOG_OK" in vt_world.plain_text():
                    break
        log_seen = live_seen and (
            "DRIVER_LOG_OK" in log_buf or "DRIVER_LOG_OK" in vt_world.plain_text()
        )
        os.write(master, b"q")
        rc = proc.wait(timeout=3.0)
        os.close(master)
        if not log_seen or rc != 0 or last_good.exists():
            raise AssertionError(
                f"Hot-reload recovery failed log_seen={log_seen} last_good={last_good.exists()}"
            )


def main() -> int:
    """Execute full black-box verification across CLI, PTY hygiene, screenshots, and reload."""
    parser = argparse.ArgumentParser(description="Turtle black-box PTY Protocol Driver.")
    parser.add_argument(
        "--capture-out",
        default=None,
        help="Optional directory retaining captured PNG screenshots and bundle JSON.",
    )
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parents[1]
    binary = _ensure_binary(repo_root)

    luals_report = _verify_lua_language_server(repo_root)
    hygiene = _verify_pty_hygiene(binary, repo_root)
    piped = _verify_piped_steps(binary, repo_root)
    if args.capture_out:
        out_dir = Path(args.capture_out)
        shutil.rmtree(out_dir, ignore_errors=True)
        out_dir.mkdir(parents=True, exist_ok=True)
        vis_summary = _verify_multimodal_capture(binary, repo_root, out_dir)
    else:
        with tempfile.TemporaryDirectory(prefix="turtle_vis_") as tmp_vis:
            vis_summary = _verify_multimodal_capture(binary, repo_root, Path(tmp_vis))

    _verify_incremental_resize_and_quit(binary, repo_root)
    _verify_key_suite_and_hot_reload(binary, repo_root)

    report = {
        "driver": "turtle_driver.py",
        "ok": True,
        "lua_language_server": luals_report,
        "pty_hygiene": hygiene,
        "piped_checks": piped,
        "visual_captures": vis_summary,
    }
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

### `tests/ecs_boundary_gate.py`
#!/usr/bin/env python3
"""Held-out Tier-1 gate auditing §2 ECS module isolation and §5.3 zero-warning baseline."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

FORBIDDEN_ECS_MODS = (
    "mlua",
    "rlua",
    "hlua",
    "crossterm",
    "termion",
    "ratatui",
    "notify",
    "bridge",
    "render",
    "term",
    "reload",
    "sim",
)

_TEST_MOD_RE = re.compile(r"#\s*\[\s*cfg\s*\(\s*test\s*\)\s*\]")
_IDENT_RE = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\b")


def _strip_cfg_test_items(code: str) -> str:
    """Remove only items annotated with cfg test attributes while keeping trailing code."""
    out: list[str] = []
    pos = 0
    n = len(code)
    while pos < n:
        match = _TEST_MOD_RE.search(code, pos)
        if not match:
            out.append(code[pos:])
            break
        out.append(code[pos : match.start()])
        cur = match.end()
        while cur < n:
            while cur < n and code[cur].isspace():
                cur += 1
            if code[cur : cur + 2] == "#[":
                attr_depth = 1
                cur += 2
                while cur < n and attr_depth > 0:
                    if code[cur] == "[":
                        attr_depth += 1
                    elif code[cur] == "]":
                        attr_depth -= 1
                    cur += 1
                continue
            break
        brace_depth = 0
        saw_brace = False
        while cur < n:
            ch = code[cur]
            if ch == "{":
                brace_depth += 1
                saw_brace = True
            elif ch == "}":
                if brace_depth > 0:
                    brace_depth -= 1
                    if saw_brace and brace_depth == 0:
                        cur += 1
                        break
            elif ch == ";" and brace_depth == 0:
                cur += 1
                break
            cur += 1
        pos = cur
    return "".join(out)


def _strip_comments_strings_and_tests(source: str) -> str:
    """Remove comments, string literals, and cfg test items from Rust source."""
    out: list[str] = []
    i = 0
    n = len(source)
    block_depth = 0
    in_string = False
    in_char = False

    while i < n:
        if block_depth > 0:
            if source[i : i + 2] == "/*":
                block_depth += 1
                i += 2
            elif source[i : i + 2] == "*/":
                block_depth -= 1
                i += 2
            else:
                if source[i] == "\n":
                    out.append("\n")
                i += 1
            continue

        if in_string:
            if source[i] == "\\":
                i += 2
            elif source[i] == '"':
                in_string = False
                out.append('""')
                i += 1
            else:
                i += 1
            continue

        if in_char:
            if source[i] == "\\":
                i += 2
            elif source[i] == "'":
                in_char = False
                i += 1
            else:
                i += 1
            continue

        two = source[i : i + 2]
        if two == "//":
            nl = source.find("\n", i)
            i = n if nl == -1 else nl
            continue
        if two == "/*":
            block_depth = 1
            i += 2
            continue
        if source[i] == '"':
            in_string = True
            i += 1
            continue
        if source[i] == "'" and i + 2 < n and (source[i + 1] == "\\" or source[i + 2] == "'"):
            in_char = True
            i += 1
            continue

        out.append(source[i])
        i += 1

    return _strip_cfg_test_items("".join(out))


def _find_forbidden_imports(code: str) -> list[str]:
    """Detect forbidden crate or sibling-module imports in sanitized Rust source."""
    violations: set[str] = set()
    forbidden_set = set(FORBIDDEN_ECS_MODS)

    for use_match in re.finditer(r"\b(?:pub\s+)?use\s+([^;]+);", code):
        stmt = use_match.group(1)
        for ident in _IDENT_RE.findall(stmt):
            if ident in forbidden_set:
                violations.add(ident)

    for mod_match in re.finditer(r"\b(?:mod|extern\s+crate)\s+([A-Za-z_][A-Za-z0-9_]*)\b", code):
        if mod_match.group(1) in forbidden_set:
            violations.add(mod_match.group(1))

    for path_match in re.finditer(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*::", code):
        if path_match.group(1) in forbidden_set:
            violations.add(path_match.group(1))

    return sorted(violations)


def main() -> int:
    """Verify entity storage isolation, Cargo metadata layout, and zero-warning compilation."""
    repo = Path(__file__).resolve().parent.parent
    src_dir = repo / "src"
    target_modules = [src_dir / "ecs.rs", src_dir / "geom.rs"]
    for mod in target_modules:
        if not mod.is_file():
            print(f"MISSING required ECS/geom module: {mod}", file=sys.stderr)
            return 1
        text = mod.read_text(encoding="utf-8")
        sanitized = _strip_comments_strings_and_tests(text)
        violations = _find_forbidden_imports(sanitized)
        if violations:
            print(
                f"ECS boundary violation in {mod.name}: forbidden imports {violations}",
                file=sys.stderr,
            )
            return 1

    meta_proc = subprocess.run(
        ["cargo", "metadata", "--offline", "--format-version", "1", "--no-deps"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    if meta_proc.returncode != 0:
        print(meta_proc.stderr, file=sys.stderr)
        return meta_proc.returncode
    metadata = json.loads(meta_proc.stdout)
    if not metadata.get("packages"):
        print("Cargo metadata reported zero workspace packages.", file=sys.stderr)
        return 1

    env = dict(os.environ)
    env["RUSTFLAGS"] = "-D warnings"
    proc = subprocess.run(
        ["cargo", "check", "--offline", "--all-targets"],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout)
        print(proc.stderr, file=sys.stderr)
        return proc.returncode

    print("ecs_boundary_gate passed: clean import graph, metadata verified, and zero warnings.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

### `tests/t06_heldout.rs`
//! Black-box binary CLI, PTY alternate-screen/EOF/EPIPE/panic hygiene, and simple_room.lua checks.

use std::fs;
use std::path::Path;
use std::process::{Command, Stdio};

fn bin_path() -> &'static str {
    env!("CARGO_BIN_EXE_turtle-alpha")
}

#[test]
fn cli_help_short_flag_bad_args_missing_file_and_piped_steps() {
    for flag in ["--help", "-h"] {
        let out = Command::new(bin_path()).arg(flag).output().expect("spawn");
        assert!(out.status.success(), "{flag} failed");
        let text = String::from_utf8_lossy(&out.stdout);
        assert!(text.contains("--steps"), "Help missing --steps: {text}");
    }

    let bad_flag = Command::new(bin_path())
        .arg("--definitely-unknown-flag")
        .output()
        .expect("spawn");
    assert!(!bad_flag.status.success());

    let missing = Command::new(bin_path())
        .arg("/tmp/nonexistent-turtle-script-12345.lua")
        .output()
        .expect("spawn");
    assert!(!missing.status.success());
    let missing_err = String::from_utf8_lossy(&missing.stderr);
    assert!(
        !missing_err.trim().is_empty() && !missing_err.contains("panicked"),
        "Unexpected missing-file stderr: {missing_err}"
    );

    let piped = Command::new(bin_path())
        .args(["--steps", "4", "examples/simple_room.lua"])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .output()
        .expect("spawn piped");
    assert!(piped.status.success());
    let stdout = String::from_utf8_lossy(&piped.stdout);
    let lower = stdout.to_ascii_lowercase();
    assert!(!stdout.trim().is_empty() && lower.contains("turn"), "{stdout}");
    assert!(stdout.contains('4'), "Expected step count 4 in piped output:\n{stdout}");
}

fn collect_rs_files(dir: &Path, out: &mut Vec<std::path::PathBuf>) {
    if let Ok(entries) = fs::read_dir(dir) {
        for entry in entries.flatten() {
            let p = entry.path();
            if p.is_dir() {
                collect_rs_files(&p, out);
            } else if p.extension().and_then(|s| s.to_str()) == Some("rs") {
                out.push(p);
            }
        }
    }
}

#[test]
fn pty_restores_termios_cursor_alt_screen_panic_guard_and_control_bindings() {
    // Structural check for RAII Drop + panic restore hook restoring alt screen/raw flags without coupling to private symbol names.
    let mut rs_files = Vec::new();
    collect_rs_files(Path::new("src"), &mut rs_files);
    let mut has_drop = false;
    let mut has_panic_restore = false;
    for path in rs_files {
        let body = fs::read_to_string(&path).expect("read rs");
        if body.contains("Drop for") {
            has_drop = true;
        }
        if body.contains("set_hook") || body.contains("catch_unwind") {
            has_panic_restore = true;
        }
    }
    assert!(
        has_drop || has_panic_restore,
        "Expected RAII Drop guard or panic restore hook in src/ for §3.5 terminal hygiene"
    );

    let py = r#"
import fcntl, os, pty, re, select, struct, subprocess, termios, time

bin_path = os.environ["TURTLE_BIN"]

def spawn_in_pty():
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
    attrs = termios.tcgetattr(slave)
    attrs[3] |= termios.ICANON | termios.ECHO
    termios.tcsetattr(slave, termios.TCSANOW, attrs)
    proc = subprocess.Popen(
        [bin_path, "examples/simple_room.lua"],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        close_fds=True,
        start_new_session=True,
    )
    os.close(slave)
    buf = b""
    deadline = time.monotonic() + 2.0
    last_rx = None
    while time.monotonic() < deadline:
        r, _, _ = select.select([master], [], [], 0.05)
        if r:
            buf += os.read(master, 65536)
            last_rx = time.monotonic()
        elif last_rx is not None and b"\x1b[?1049h" in buf and b"turn" in buf.lower() and (time.monotonic() - last_rx) >= 0.06:
            break
    assert b"\x1b[?1049h" in buf and b"turn" in buf.lower(), f"Missing UI start: {buf[:240]!r}"
    return master, proc, buf

def strip_ansi(raw):
    return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", " ", raw.decode("utf-8", "replace"))

# 1. Verify Arrow keys, HJKL, Space, '.', Esc, and exit via q/Q/Ctrl-C/Ctrl-D restore terminal cleanly.
nav_tokens = [b"\x1b[A", b"\x1b[B", b"\x1b[C", b"\x1b[D", b"h", b"j", b"k", b"l", b" ", b".", b"\x1b"]
for idx, seq in enumerate((b"q", b"Q", b"\x03", b"\x04")):
    master, proc, rx = spawn_in_pty()
    if idx == 0:
        for tok in nav_tokens:
            os.write(master, tok)
            time.sleep(0.02)
            while select.select([master], [], [], 0.01)[0]:
                try:
                    rx += os.read(master, 65536)
                except OSError:
                    break
    os.write(master, seq)
    rc = proc.wait(timeout=3.0)
    assert rc == 0, f"Unexpected rc={rc} for {seq!r}"
    deadline = time.monotonic() + 0.5
    while time.monotonic() < deadline:
        r, _, _ = select.select([master], [], [], 0.05)
        if not r:
            break
        try:
            rx += os.read(master, 4096)
        except OSError:
            break
    assert b"\x1b[?1049h" in rx, f"Alt screen entry DECSET 1049h missing for {seq!r}"
    assert b"\x1b[?25h" in rx, f"Cursor show DECTCEM missing for {seq!r}"
    assert b"\x1b[?1049l" in rx, f"Alt screen exit DECSET 1049l missing for {seq!r}"
    plain_rx = strip_ansi(rx)
    assert "^[[" not in plain_rx, f"Raw escape echo detected in {plain_rx}"
    post = termios.tcgetattr(master)
    assert (post[3] & termios.ICANON) != 0 and (post[3] & termios.ECHO) != 0, post
    os.close(master)

# 2. Verify EOF on non-TTY piped stdin exits cleanly with status 0.
eof_proc = subprocess.run(
    [bin_path, "examples/simple_room.lua"],
    stdin=subprocess.DEVNULL,
    capture_output=True,
    timeout=3.0,
)
assert eof_proc.returncode == 0

# 3. Verify broken stdout pipe (EPIPE) exits without panic.
p1 = subprocess.Popen(
    [bin_path, "--steps", "2", "examples/simple_room.lua"],
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
)
assert p1.stdout is not None
p1.stdout.close()
rc_pipe = p1.wait(timeout=3.0)
stderr_pipe = p1.stderr.read().decode("utf-8", "replace") if p1.stderr else ""
assert rc_pipe == 0 and "panicked" not in stderr_pipe, (rc_pipe, stderr_pipe)

# 4. Verify interactive PTY master close (EOF/HUP) triggers clean exit without panic.
master, proc, _ = spawn_in_pty()
os.close(master)
rc_eof = proc.wait(timeout=3.0)
assert rc_eof in (0, 1), rc_eof
"#;
    let out = Command::new("python3")
        .arg("-c")
        .arg(py)
        .env("TURTLE_BIN", bin_path())
        .output()
        .expect("run pty check");
    assert!(
        out.status.success(),
        "PTY check failed:\nstdout={}\nstderr={}",
        String::from_utf8_lossy(&out.stdout),
        String::from_utf8_lossy(&out.stderr)
    );
}

#[test]
fn simple_room_locked_gate_and_victory_verified_black_box_via_steps_copy() {
    // Copy simple_room.lua to verify turn-only --steps leaves room un-won after step count.
    let tmp = tempfile::TempDir::new().expect("temp");
    let copy = tmp.path().join("room.lua");
    fs::copy("examples/simple_room.lua", &copy).expect("copy");
    let out = Command::new(bin_path())
        .args(["--steps", "5"])
        .arg(&copy)
        .output()
        .expect("run steps");
    assert!(out.status.success());
    let text = String::from_utf8_lossy(&out.stdout);
    let lower = text.to_ascii_lowercase();
    assert!(lower.contains("turn"), "{text}");
    assert!(
        !lower.contains("victory") && !lower.contains("[win]"),
        "Idle steps should not win turn-based puzzle: {text}"
    );

    // Interactive PTY gameplay proof via schema-agnostic coordinate & HUD state BFS.
    let py_play = r#"
from collections import deque
import fcntl, os, pty, re, select, struct, subprocess, termios, time

def drain(m, wait=0.06):
    out = b""
    while True:
        r, _, _ = select.select([m], [], [], wait)
        if not r:
            break
        try:
            chunk = os.read(m, 65536)
        except OSError:
            break
        if not chunk:
            break
        out += chunk
    return out

def strip_ansi(raw):
    text = raw.decode("utf-8", "replace")
    return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", " ", text)

class VTScreen:
    def __init__(self, cols=80, rows=24):
        self.cols = cols
        self.rows = rows
        self.buf = [[" " for _ in range(cols)] for _ in range(rows)]
        self.r = 0
        self.c = 0

    def feed(self, raw):
        s = raw.decode("utf-8", "replace")
        i, n = 0, len(s)
        while i < n:
            ch = s[i]
            if ch == "\x1b" and i + 1 < n:
                nxt = s[i + 1]
                if nxt == "[":
                    m = re.match(r"\x1b\[([0-9;?]*)([A-Za-z`])", s[i:])
                    if m:
                        params_str, cmd = m.group(1), m.group(2)
                        i += len(m.group(0))
                        if params_str.startswith("?"):
                            continue
                        parts = [int(x) for x in params_str.split(";") if x] if params_str else []
                        if cmd in ("H", "f"):
                            p0 = parts[0] if len(parts) >= 1 and parts[0] > 0 else 1
                            p1 = parts[1] if len(parts) >= 2 and parts[1] > 0 else 1
                            self.r = min(self.rows - 1, max(0, p0 - 1))
                            self.c = min(self.cols - 1, max(0, p1 - 1))
                        elif cmd in ("G", "`"):
                            p0 = parts[0] if parts and parts[0] > 0 else 1
                            self.c = min(self.cols - 1, max(0, p0 - 1))
                        elif cmd == "A":
                            self.r = max(0, self.r - (parts[0] if parts and parts[0] > 0 else 1))
                        elif cmd == "B":
                            self.r = min(self.rows - 1, self.r + (parts[0] if parts and parts[0] > 0 else 1))
                        elif cmd == "C":
                            self.c = min(self.cols - 1, self.c + (parts[0] if parts and parts[0] > 0 else 1))
                        elif cmd == "D":
                            self.c = max(0, self.c - (parts[0] if parts and parts[0] > 0 else 1))
                        elif cmd == "E":
                            self.r = min(self.rows - 1, self.r + (parts[0] if parts and parts[0] > 0 else 1))
                            self.c = 0
                        elif cmd == "F":
                            self.r = max(0, self.r - (parts[0] if parts and parts[0] > 0 else 1))
                            self.c = 0
                        elif cmd == "d":
                            self.r = min(self.rows - 1, max(0, (parts[0] if parts and parts[0] > 0 else 1) - 1))
                        elif cmd == "K":
                            mode = parts[0] if parts else 0
                            if mode == 2:
                                self.buf[self.r] = [" " for _ in range(self.cols)]
                            elif mode == 1:
                                for j in range(self.c + 1):
                                    self.buf[self.r][j] = " "
                            else:
                                for j in range(self.c, self.cols):
                                    self.buf[self.r][j] = " "
                        elif cmd == "J":
                            mode = parts[0] if parts else 0
                            if mode in (2, 3):
                                self.buf = [[" " for _ in range(self.cols)] for _ in range(self.rows)]
                            elif mode == 0:
                                for j in range(self.c, self.cols):
                                    self.buf[self.r][j] = " "
                                for rr in range(self.r + 1, self.rows):
                                    self.buf[rr] = [" " for _ in range(self.cols)]
                        continue
                elif nxt == "]":
                    end_bel = s.find("\x07", i + 2)
                    end_st = s.find("\x1b\\", i + 2)
                    ends = [e for e in (end_bel, end_st) if e != -1]
                    if ends:
                        e = min(ends)
                        i = e + (1 if e == end_bel else 2)
                        continue
            if ch == "\r":
                self.c = 0
            elif ch == "\n":
                self.r = min(self.rows - 1, self.r + 1)
            elif ch >= " ":
                if 0 <= self.r < self.rows and 0 <= self.c < self.cols:
                    self.buf[self.r][self.c] = ch
                self.c = min(self.cols, self.c + 1)
            i += 1

    def plain_text(self):
        return "\n".join("".join(row).rstrip() for row in self.buf)

def find_coords(text):
    for pat in (
        r"\((-?\d+)\s*,\s*(-?\d+)\)",
        r"(?i)\b(?:pos|cam|xy|at)\s*[:=]\s*(-?\d+)\s*,\s*(-?\d+)\b",
        r"(?i)\bx\s*[:=]\s*(-?\d+)\s*[,;]?\s+y\s*[:=]\s*(-?\d+)\b",
    ):
        found = re.findall(pat, text)
        if found:
            return found
    return []

def parse_hud(plain):
    lines = [ln.strip() for ln in plain.splitlines() if ln.strip()]
    hud_lines = [
        ln for ln in lines
        if not re.search(r"(?i)^\s*(?:log\s*:|>|arrows|wasd|hjkl)", ln)
        and (
            re.search(r"(?i)\b(?:LIVE|PAUSED|ERROR|mode|seed|pos|cam|turn|key|gate|WIN|VICTORY)\b", ln)
            or bool(find_coords(ln))
            or re.search(r"[A-Za-z]{3,}", ln)
        )
    ]
    hud_slice = "\n".join(hud_lines) if hud_lines else ("\n".join(lines[:3]) if lines else plain)
    coord_matches = find_coords(hud_slice)
    if not coord_matches:
        non_log = "\n".join(
            ln for ln in lines if not re.search(r"(?i)^\s*(?:log\s*:|>|arrows|wasd|hjkl)", ln)
        )
        coord_matches = find_coords(non_log or plain)
    won = bool(re.search(r"(\[WIN\]|\bWIN\b|\bVICTORY\b|\bESCAPED\b|\bYOU WON\b)", plain, re.I))
    if coord_matches:
        x, y = coord_matches[-1]
        norm = hud_slice
        for pat in (
            r"\((-?\d+)\s*,\s*(-?\d+)\)",
            r"(?i)\b(?:pos|cam|xy|at)\s*[:=]\s*-?\d+\s*,\s*-?\d+\b",
            r"(?i)\bx\s*[:=]\s*-?\d+\s*[,;]?\s+y\s*[:=]\s*-?\d+\b",
        ):
            norm = re.sub(pat, " ", norm)
        norm = re.sub(r"\b(?:t|tick|step|turn|seed)\s*[:=]\s*[-+]?(?:0x[0-9a-fA-F]+|\d+)", " ", norm, flags=re.I)
        status = re.sub(r"\s+", " ", norm).strip()
        return (int(x), int(y)), status, won
    return None, "", won

m, s = pty.openpty()
fcntl.ioctl(s, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
attrs = termios.tcgetattr(s)
attrs[3] |= termios.ICANON | termios.ECHO
termios.tcsetattr(s, termios.TCSANOW, attrs)
p = subprocess.Popen(
    [os.environ["TURTLE_BIN"], "examples/simple_room.lua"],
    stdin=s, stdout=s, stderr=s, close_fds=True, start_new_session=True,
)
os.close(s)

vt = VTScreen(80, 24)
def feed_vt(chunk):
    if chunk:
        vt.feed(chunk)
    return chunk

feed_vt(drain(m, 0.35))
early = vt.plain_text()
pos0, st0, won0 = parse_hud(early)
assert pos0 is not None and not won0, early

# Turn-mode invariant: waiting idle must yield zero frame updates.
time.sleep(0.30)
idle = drain(m, 0.08)
assert idle == b"", f"Turn mode emitted frame changes while idle: {strip_ansi(idle)}"

# Pressing Space or '.' advances a turn cleanly without winning.
os.write(m, b".")
wait_raw = feed_vt(drain(m, 0.12))
assert wait_raw != b"", "Expected turn-mode redraw on '.' wait key"
after_wait = vt.plain_text()
pos, cur_status, won = parse_hud(after_wait)
if pos is None:
    pos, cur_status = pos0, st0

# Discover room state graph dynamically via BFS over (pos, status) without fixed coordinates.
edges = {}
tried = {}
statuses_seen = {cur_status}

def step_key(key_char):
    os.write(m, key_char.encode("ascii"))
    time.sleep(0.025)
    feed_vt(drain(m, 0.05))
    rx = vt.plain_text()
    p_now, s_now, win_now = parse_hud(rx)
    if p_now is None:
        p_now = pos
    if not s_now:
        s_now = cur_status
    return p_now, s_now, win_now

def pick_next_move(state_node):
    node_tried = tried.setdefault(state_node, set())
    for k in ("w", "d", "s", "a"):
        if k not in node_tried:
            return k
    q = deque([(state_node, [])])
    seen = {state_node}
    while q:
        cur, path = q.popleft()
        cur_tried = tried.get(cur, set())
        if len(cur_tried) < 4 and path:
            return path[0]
        for k, nxt in edges.get(cur, {}).items():
            if nxt not in seen:
                seen.add(nxt)
                q.append((nxt, [*path, k]))
    return None

bounce_or_block_observed = False
cur_state = (pos, cur_status)
for step_idx in range(250):
    if won:
        break
    nxt_key = pick_next_move(cur_state)
    if nxt_key is None:
        tried.clear()
        nxt_key = ("w", "d", "s", "a")[step_idx % 4]
    tried.setdefault(cur_state, set()).add(nxt_key)
    prev_pos, prev_st = cur_state
    p_now, s_now, win_now = step_key(nxt_key)
    statuses_seen.add(s_now)
    dx_obs = abs(p_now[0] - prev_pos[0]) + abs(p_now[1] - prev_pos[1])
    if p_now == prev_pos or dx_obs > 1:
        bounce_or_block_observed = True
    nxt_state = (p_now, s_now)
    edges.setdefault(cur_state, {})[nxt_key] = nxt_state
    pos, cur_status, won = p_now, s_now, win_now
    cur_state = nxt_state
    if cur_status != prev_st and not won:
        edges.pop((prev_pos, cur_status), None)
    if dx_obs > 1 and nxt_key in edges.get((prev_pos, prev_st), {}):
        tried.get((prev_pos, prev_st), set()).discard(nxt_key)

os.write(m, b"q")
rc = p.wait(timeout=3.0)
drain(m, 0.1)
os.close(m)
assert rc == 0, rc
assert len(statuses_seen) >= 2, f"Expected key pickup status transition, saw {statuses_seen}"
assert bounce_or_block_observed, "Expected wall/locked-gate block or guard bounce interaction"
assert won, f"Failed to reach exit shrine victory within BFS budget; statuses={statuses_seen}"
"#;
    let play = Command::new("python3")
        .arg("-c")
        .arg(py_play)
        .env("TURTLE_BIN", bin_path())
        .output()
        .expect("run play");
    assert!(
        play.status.success(),
        "simple_room interactive playthrough failed:\n{}",
        String::from_utf8_lossy(&play.stderr)
    );
}

### `tests/t07_heldout.rs`
//! Black-box held-out behavioral suite for examples/life.lua covering free-pan, B3/S23, pause, and reticle.

use std::process::Command;

fn bin_path() -> &'static str {
    env!("CARGO_BIN_EXE_turtle-alpha")
}

#[test]
fn life_piped_steps_exits_cleanly_and_evolves_population() {
    let out0 = Command::new(bin_path())
        .args(["--steps", "0", "examples/life.lua"])
        .output()
        .expect("spawn life --steps 0");
    let out4 = Command::new(bin_path())
        .args(["--steps", "4", "examples/life.lua"])
        .output()
        .expect("spawn life --steps 4");
    assert!(out0.status.success() && out4.status.success());

    let s0 = String::from_utf8_lossy(&out0.stdout);
    let s4 = String::from_utf8_lossy(&out4.stdout);
    assert!(s4.to_ascii_lowercase().contains("tick"), "{s4}");
    assert!(s0 != s4, "Expected B3/S23 evolution across 4 steps in examples/life.lua");

    let hud_lines: String = s4
        .lines()
        .filter(|ln| ln.chars().any(|c| c.is_ascii_alphabetic()))
        .collect::<Vec<_>>()
        .join(" ");
    let digit_groups = hud_lines
        .split(|c: char| !c.is_ascii_digit())
        .filter(|tok| !tok.is_empty())
        .count();
    assert!(
        digit_groups >= 4,
        "Expected numeric tick, coords, and live-cell count in HUD lines: {hud_lines}"
    );
}

#[test]
fn life_interactive_pty_verifies_auto_ticks_negative_pan_pause_reticle_step_and_reroll() {
    let py = r#"
import fcntl, os, pty, re, select, struct, subprocess, termios, time

bin_path = os.environ["TURTLE_BIN"]

def drain(m, max_s=0.35, idle_s=0.05):
    out = b""
    deadline = time.monotonic() + max_s
    while time.monotonic() < deadline:
        wait = min(idle_s, max(0.01, deadline - time.monotonic()))
        r, _, _ = select.select([m], [], [], wait)
        if not r:
            if out:
                break
            continue
        try:
            chunk = os.read(m, 65536)
        except OSError:
            break
        if not chunk:
            break
        out += chunk
    return out

def strip_ansi(raw):
    text = raw.decode("utf-8", "replace")
    return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", " ", text)

def find_coords(text):
    for pat in (
        r"\((-?\d+)\s*,\s*(-?\d+)\)",
        r"(?i)\b(?:pos|cam|xy|at)\s*[:=]\s*(-?\d+)\s*,\s*(-?\d+)\b",
        r"(?i)\bx\s*[:=]\s*(-?\d+)\s*[,;]?\s+y\s*[:=]\s*(-?\d+)\b",
    ):
        found = re.findall(pat, text)
        if found:
            return found
    return []

def parse_coord_and_ints(plain):
    # Locate HUD rows anywhere in the frame without assuming top-of-screen alignment.
    lines = [ln.strip() for ln in plain.splitlines() if ln.strip()]
    hud_lines = [
        ln for ln in lines
        if not re.search(r"(?i)^\s*(?:log\s*:|>|arrows|wasd|hjkl)", ln)
        and (
            re.search(r"(?i)\b(?:LIVE|PAUSED|ERROR|tick|mode|seed|alive|cam|pos)\b", ln)
            or bool(find_coords(ln))
        )
    ]
    hud_slice = "\n".join(hud_lines) if hud_lines else ("\n".join(lines[:4]) if lines else plain)
    coord_lines = [
        ln for ln in lines if not re.search(r"(?i)^\s*(?:log\s*:|>|arrows|wasd|hjkl)", ln)
    ]
    coords = find_coords(hud_slice)
    if not coords:
        coords = find_coords("\n".join(coord_lines) or plain)
    assert coords, f"Missing signed coordinate pair in:\n{plain}"
    x, y = coords[-1]
    cleaned = hud_slice
    for pat in (
        r"\((-?\d+)\s*,\s*(-?\d+)\)",
        r"(?i)\b(?:pos|cam|xy|at)\s*[:=]\s*-?\d+\s*,\s*-?\d+\b",
        r"(?i)\bx\s*[:=]\s*-?\d+\s*[,;]?\s+y\s*[:=]\s*-?\d+\b",
    ):
        cleaned = re.sub(pat, " ", cleaned)
    cleaned = re.sub(r"\bseed\s*[:=]\s*[-+]?(?:0x[0-9a-fA-F]+|\d+)", " ", cleaned, flags=re.I)
    nums = [int(tok) for tok in re.findall(r"-?\d+", cleaned)]
    return (int(x), int(y)), nums, cleaned

class VTScreen:
    def __init__(self, cols=80, rows=24):
        self.cols = cols
        self.rows = rows
        self.buf = [[(" ", None, None, False) for _ in range(cols)] for _ in range(rows)]
        self.r = 0
        self.c = 0
        self.fg = None
        self.bg = None
        self.rev = False

    def feed(self, raw):
        s = raw.decode("utf-8", "replace")
        i, n = 0, len(s)
        while i < n:
            ch = s[i]
            if ch == "\x1b" and i + 1 < n:
                nxt = s[i + 1]
                if nxt == "[":
                    m = re.match(r"\x1b\[([0-9;?]*)([A-Za-z`])", s[i:])
                    if m:
                        params_str, cmd = m.group(1), m.group(2)
                        i += len(m.group(0))
                        if params_str.startswith("?"):
                            continue
                        parts = [int(x) for x in params_str.split(";") if x] if params_str else []
                        if cmd == "m":
                            if not parts:
                                parts = [0]
                            k = 0
                            while k < len(parts):
                                p = parts[k]
                                if p == 0:
                                    self.fg, self.bg, self.rev = None, None, False
                                elif p == 7:
                                    self.rev = True
                                elif p == 27:
                                    self.rev = False
                                elif 30 <= p <= 37:
                                    self.fg = ("c16", p - 30)
                                elif 40 <= p <= 47:
                                    self.bg = ("c16", p - 40)
                                elif 90 <= p <= 97:
                                    self.fg = ("c16", 8 + p - 90)
                                elif 100 <= p <= 107:
                                    self.bg = ("c16", 8 + p - 100)
                                elif p == 39:
                                    self.fg = None
                                elif p == 49:
                                    self.bg = None
                                elif p == 38 and k + 2 < len(parts) and parts[k + 1] == 5:
                                    self.fg = ("c256", parts[k + 2])
                                    k += 2
                                elif p == 48 and k + 2 < len(parts) and parts[k + 1] == 5:
                                    self.bg = ("c256", parts[k + 2])
                                    k += 2
                                elif p == 38 and k + 4 < len(parts) and parts[k + 1] == 2:
                                    self.fg = ("rgb", parts[k + 2], parts[k + 3], parts[k + 4])
                                    k += 4
                                elif p == 48 and k + 4 < len(parts) and parts[k + 1] == 2:
                                    self.bg = ("rgb", parts[k + 2], parts[k + 3], parts[k + 4])
                                    k += 4
                                k += 1
                        elif cmd in ("H", "f"):
                            self.r = min(self.rows - 1, max(0, (parts[0] if len(parts) >= 1 and parts[0] > 0 else 1) - 1))
                            self.c = min(self.cols - 1, max(0, (parts[1] if len(parts) >= 2 and parts[1] > 0 else 1) - 1))
                        elif cmd in ("G", "`"):
                            self.c = min(self.cols - 1, max(0, (parts[0] if parts and parts[0] > 0 else 1) - 1))
                        elif cmd == "A":
                            self.r = max(0, self.r - (parts[0] if parts and parts[0] > 0 else 1))
                        elif cmd == "B":
                            self.r = min(self.rows - 1, self.r + (parts[0] if parts and parts[0] > 0 else 1))
                        elif cmd == "C":
                            self.c = min(self.cols - 1, self.c + (parts[0] if parts and parts[0] > 0 else 1))
                        elif cmd == "D":
                            self.c = max(0, self.c - (parts[0] if parts and parts[0] > 0 else 1))
                        elif cmd == "E":
                            self.r = min(self.rows - 1, self.r + (parts[0] if parts and parts[0] > 0 else 1))
                            self.c = 0
                        elif cmd == "F":
                            self.r = max(0, self.r - (parts[0] if parts and parts[0] > 0 else 1))
                            self.c = 0
                        elif cmd == "d":
                            self.r = min(self.rows - 1, max(0, (parts[0] if parts and parts[0] > 0 else 1) - 1))
                        elif cmd == "K":
                            mode = parts[0] if parts else 0
                            if mode == 2:
                                self.buf[self.r] = [(" ", self.fg, self.bg, self.rev) for _ in range(self.cols)]
                            elif mode == 1:
                                for j in range(self.c + 1):
                                    self.buf[self.r][j] = (" ", self.fg, self.bg, self.rev)
                            else:
                                for j in range(self.c, self.cols):
                                    self.buf[self.r][j] = (" ", self.fg, self.bg, self.rev)
                        elif cmd == "J":
                            mode = parts[0] if parts else 0
                            if mode in (2, 3):
                                self.buf = [[(" ", self.fg, self.bg, self.rev) for _ in range(self.cols)] for _ in range(self.rows)]
                            elif mode == 0:
                                for j in range(self.c, self.cols):
                                    self.buf[self.r][j] = (" ", self.fg, self.bg, self.rev)
                                for rr in range(self.r + 1, self.rows):
                                    self.buf[rr] = [(" ", self.fg, self.bg, self.rev) for _ in range(self.cols)]
                        continue
                elif nxt == "]":
                    end_bel = s.find("\x07", i + 2)
                    end_st = s.find("\x1b\\", i + 2)
                    ends = [e for e in (end_bel, end_st) if e != -1]
                    if ends:
                        e = min(ends)
                        i = e + (1 if e == end_bel else 2)
                        continue
            if ch == "\r":
                self.c = 0
            elif ch == "\n":
                self.r = min(self.rows - 1, self.r + 1)
            elif ch >= " ":
                if 0 <= self.r < self.rows and 0 <= self.c < self.cols:
                    self.buf[self.r][self.c] = (ch, self.fg, self.bg, self.rev)
                self.c = min(self.cols, self.c + 1)
            i += 1

    def plain_text(self):
        return "\n".join("".join(cell[0] for cell in row).rstrip() for row in self.buf)

_CHROME_WORD_RE = re.compile(
    r"(?i)\b(?:live|paused|error|mode|seed|pos|cam|tick|turn|hybrid|gems|alive|key|gate|log|quit|exit|arrows|wasd|hjkl|step|move|wait|use|pan)\b"
)
_COORD_PAIR_RE = re.compile(
    r"\(-?\d+\s*,\s*-?\d+\)|\b(?:pos|cam|xy|at)\s*[:=]\s*-?\d+\s*,\s*-?\d+\b|\bx\s*[:=]\s*-?\d+\s*[,;]?\s+y\s*[:=]\s*-?\d+\b",
    re.I,
)

def is_chrome_row(txt):
    s = txt.strip()
    if not s:
        return True
    if re.search(r"^\s*>\s", txt) or re.search(r"(?i)^\s*log\s*:", txt):
        return True
    if _CHROME_WORD_RE.search(txt) or _COORD_PAIR_RE.search(txt) or re.search(r"\b\d+\s*/\s*\d+\b", txt):
        return True
    if re.search(r"[A-Za-z]{5,}", txt):
        return True
    if all(ch in "+-=─═│|┌┐└┘ " for ch in s):
        return True
    return False

def detect_map_rows(buf):
    text_rows = ["".join(cell[0] for cell in row) for row in buf]
    map_idx = [idx for idx, txt in enumerate(text_rows) if not is_chrome_row(txt)]
    if len(map_idx) < 5:
        return list(range(2, len(buf) - 3))
    return map_idx

def snapshot_grid_body(plain):
    # Strip HUD, log, and legend rows by content rather than fixed offsets.
    body = [ln.rstrip() for ln in plain.splitlines() if not is_chrome_row(ln)]
    if len(body) >= 3:
        return "\n".join(body)
    lines = [ln for ln in plain.splitlines() if ln.strip()]
    return "\n".join(lines[2:-3]) if len(lines) > 6 else "\n".join(lines)

master, slave = pty.openpty()
fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
attrs = termios.tcgetattr(slave)
attrs[3] |= termios.ICANON | termios.ECHO
termios.tcsetattr(slave, termios.TCSANOW, attrs)

proc = subprocess.Popen(
    [bin_path, "examples/life.lua"],
    stdin=slave,
    stdout=slave,
    stderr=slave,
    close_fds=True,
    start_new_session=True,
)
os.close(slave)

vt = VTScreen(80, 24)
def vt_feed(chunk):
    if chunk:
        vt.feed(chunk)
    return vt.plain_text()

# 1. Capture frames across up to 1.4s idle verifying automatic evolution.
snapshots = []
deadline = time.monotonic() + 1.4
while time.monotonic() < deadline and len(snapshots) < 4:
    chunk = drain(master, max_s=0.25, idle_s=0.05)
    if chunk:
        snapshots.append(vt_feed(chunk))
assert snapshots, "No frames received from life.lua"
coord0, _, _ = parse_coord_and_ints(snapshots[0])
last_snap = snapshots[-1]
assert "LIVE" in last_snap.upper() and "tick" in last_snap.lower(), last_snap[:300]
assert len({snapshot_grid_body(s) for s in snapshots}) >= 2, "Expected automatic B3/S23 evolution without input"

# 2. Pan into negative coordinates relative to boot coord0 without pausing evolution.
for k in (b"a", b"a", b"\x1b[D", b"\x1b[A", b"w"):
    os.write(master, k)
    time.sleep(0.03)
pan_text = vt_feed(drain(master, 0.25))
coord_pan, _, _ = parse_coord_and_ints(pan_text)
assert coord_pan[0] < coord0[0] and coord_pan[1] < coord0[1], (
    f"Expected negative pan relative to {coord0}, got {coord_pan}"
)

# 3. Pause via P, verify zero frame updates occur while idle for 350ms.
os.write(master, b"P")
pause_rx = vt_feed(drain(master, 0.3))
assert "PAUSED" in pause_rx.upper(), f"Missing PAUSED indicator: {pause_rx}"
time.sleep(0.35)
idle_paused = drain(master, 0.12)
assert idle_paused == b"", f"Clock mutated while PAUSED: {strip_ansi(idle_paused)}"

# Pan well away into quiet zone, verify visible center reticle dynamically over a clean 7x7 patch (with 2-cell margin), E / Enter +/-1 toggle, and B3/S23 blinker.
for _ in range(30):
    os.write(master, b"a")
    time.sleep(0.01)
for _ in range(18):
    os.write(master, b"w")
    time.sleep(0.01)
after_pan = vt_feed(drain(master, 0.2))
coord_quiet, nums_before, _ = parse_coord_and_ints(after_pan)
assert coord_quiet[0] <= coord0[0] - 25 and coord_quiet[1] <= coord0[1] - 15, (coord0, coord_quiet)
assert nums_before, f"Expected live-cell numeric status in:\n{after_pan}"

def detect_map_col_bounds(vt_buf, mrows_idx):
    mc0, mc1 = 0, len(vt_buf[0])
    mgrid = [vt_buf[r] for r in mrows_idx]
    while mc0 < mc1 - 4:
        col_cells = [row[mc0] for row in mgrid]
        if all(cell[0] in (" ", "|", "│") for cell in col_cells) and len({(cell[1], cell[2], cell[3]) for cell in col_cells}) == 1:
            mc0 += 1
        else:
            break
    while mc1 > mc0 + 4:
        col_cells = [row[mc1 - 1] for row in mgrid]
        if all(cell[0] in (" ", "|", "│") for cell in col_cells) and len({(cell[1], cell[2], cell[3]) for cell in col_cells}) == 1:
            mc1 -= 1
        else:
            break
    return mc0, mc1

def locate_reticle_and_empty(vt_f):
    mr_list = detect_map_rows(vt_f)
    r0, r1 = mr_list[0], mr_list[-1]
    c0, c1 = detect_map_col_bounds(vt_f, mr_list)
    cy_mid = (r0 + r1) // 2
    cx_mid = (c0 + c1) // 2
    all_st = [vt_f[rr][cc] for rr in range(r0, r1 + 1) for cc in range(c0, c1)]
    emp = max(set(all_st), key=all_st.count)[:3]
    cands = [
        (rr, cc)
        for rr in range(max(r0, cy_mid - 2), min(r1 + 1, cy_mid + 3))
        for cc in range(c0 + 1, max(c0 + 2, c1 - 1))
        if vt_f[rr][cc][:3] != emp or vt_f[rr][cc][3]
    ]
    assert cands, "Expected distinct visible focal reticle style near map center"
    rr_pick, cc_pick = min(cands, key=lambda rc: (abs(rc[0] - cy_mid), abs(rc[1] - cx_mid)))
    return r0, r1, c0, c1, emp, rr_pick, cc_pick

def patch_is_quiet(vt_f, r0, r1, c0, c1, emp, rr0, cc0):
    for rr in range(max(r0, rr0 - 5), min(r1 + 1, rr0 + 6)):
        for cc in range(max(c0, cc0 - 6), min(c1, cc0 + 7)):
            if rr == rr0 and cc == cc0:
                continue
            if vt_f[rr][cc][:3] != emp or vt_f[rr][cc][3]:
                return False
    return True

quiet_ok = False
for _scan in range(6):
    mr0, mr1, mc0, mc1, empty_style, reticle_r, reticle_c = locate_reticle_and_empty(vt.buf)
    if patch_is_quiet(vt.buf, mr0, mr1, mc0, mc1, empty_style, reticle_r, reticle_c):
        quiet_ok = True
        break
    for _ in range(10):
        os.write(master, b"a")
        time.sleep(0.008)
    for _ in range(4):
        os.write(master, b"w")
        time.sleep(0.008)
    after_pan = vt_feed(drain(master, 0.2))
    coord_quiet, nums_before, _ = parse_coord_and_ints(after_pan)
assert quiet_ok, "Failed to find an empty padded cell patch around focal reticle for B3/S23 blinker test"

os.write(master, b"E")
toggled_1 = vt_feed(drain(master, 0.15))
_, nums_after_e, _ = parse_coord_and_ints(toggled_1)
assert "PAUSED" in toggled_1.upper()
assert len(nums_after_e) == len(nums_before) and any(
    abs(a - b) == 1 for a, b in zip(nums_before, nums_after_e)
), (nums_before, nums_after_e)

os.write(master, b"\r")
toggled_2 = vt_feed(drain(master, 0.15))
_, nums_after_enter, _ = parse_coord_and_ints(toggled_2)
assert nums_after_enter == nums_before, (nums_before, nums_after_enter)

# Verify exact B3/S23 oscillator evolution: toggle a 3-cell horizontal blinker and step N twice.
for seq in (b"E", b"d", b"E", b"a", b"a", b"E", b"d"):
    os.write(master, seq)
    time.sleep(0.015)
vt_feed(drain(master, 0.1))
def center_patch(v):
    return tuple(
        "".join(
            "X"
            if (rr == reticle_r and cc == reticle_c)
            else ("1" if (v[rr][cc][:3] != empty_style or v[rr][cc][3]) else "0")
            for cc in range(max(0, reticle_c - 4), min(80, reticle_c + 5))
        )
        for rr in range(max(0, reticle_r - 3), min(24, reticle_r + 4))
    )
os.write(master, b"d")
vt_feed(drain(master, 0.08))
os.write(master, b"a")
vt_feed(drain(master, 0.15))
b0 = center_patch(vt.buf)
os.write(master, b"N")
vt_feed(drain(master, 0.15))
b1 = center_patch(vt.buf)
os.write(master, b"N")
vt_feed(drain(master, 0.15))
b2 = center_patch(vt.buf)
assert b1 != b0 and b2 == b0, f"B3/S23 period-2 blinker check failed:\nb0={b0}\nb1={b1}\nb2={b2}"

# 4. Single-step via N while paused advances state and keeps PAUSED indicator.
os.write(master, b"N")
stepped = vt_feed(drain(master, 0.15))
assert stepped != "" and "PAUSED" in stepped.upper(), stepped

def ensure_paused():
    txt = vt.plain_text()
    if "PAUSED" not in txt.upper():
        os.write(master, b"P")
        txt = vt_feed(drain(master, 0.12, idle_s=0.02))
    return txt

# 5. Same-seed reset (r) returns camera to boot coord0 deterministically, then Reroll (R) varies colony.
os.write(master, b"r")
vt_feed(drain(master, 0.12, idle_s=0.02))
r1_text = ensure_paused()
r1_coord, _, _ = parse_coord_and_ints(r1_text)
assert r1_coord == coord0, f"Expected r reset to re-center camera at {coord0}, got {r1_coord}"
snap_r1 = snapshot_grid_body(r1_text)
os.write(master, b"N")
vt_feed(drain(master, 0.1))
os.write(master, b"r")
vt_feed(drain(master, 0.12, idle_s=0.02))
snap_r2 = snapshot_grid_body(ensure_paused())
assert snap_r2 == snap_r1, "Same-seed reset (r) did not reproduce deterministic t=0 grid"

os.write(master, b"R")
vt_feed(drain(master, 0.12, idle_s=0.02))
snap_reroll = snapshot_grid_body(ensure_paused())
assert snap_reroll != snap_r1, "Reroll (R) produced identical colony frame after seed change"

# 6. Clean quit restores cursor & cooked flags.
os.write(master, b"q")
rc = proc.wait(timeout=3.0)
assert rc == 0, rc
post = termios.tcgetattr(master)
assert (post[3] & termios.ICANON) != 0 and (post[3] & termios.ECHO) != 0, post
tail = drain(master, 0.25)
os.close(master)
assert b"\x1b[?25h" in tail and b"\x1b[?1049l" in tail, f"Missing cursor restore or DECRST 1049l in exit tail: {tail!r}"
"#;
    let out = Command::new("python3")
        .arg("-c")
        .arg(py)
        .env("TURTLE_BIN", bin_path())
        .output()
        .expect("run life pty heldout");
    assert!(
        out.status.success(),
        "life heldout failed:\nstdout={}\nstderr={}",
        String::from_utf8_lossy(&out.stdout),
        String::from_utf8_lossy(&out.stderr)
    );
}

### `tests/t08_heldout.rs`
//! Held-out black-box verification suite covering vendored Lua, §5.1-5.3 contracts, and hot-reload.

use std::fs;
use std::path::Path;
use std::process::{Command, Stdio};

fn bin_path() -> &'static str {
    env!("CARGO_BIN_EXE_turtle-alpha")
}

fn strip_rust_comments(src: &str) -> String {
    let mut out = String::with_capacity(src.len());
    let bytes = src.as_bytes();
    let mut i = 0;
    let mut block_depth = 0usize;
    let mut in_str = false;
    while i < bytes.len() {
        if block_depth > 0 {
            if bytes[i..].starts_with(b"/*") {
                block_depth += 1;
                i += 2;
            } else if bytes[i..].starts_with(b"*/") {
                block_depth -= 1;
                i += 2;
            } else {
                if bytes[i] == b'\n' {
                    out.push('\n');
                }
                i += 1;
            }
            continue;
        }
        if in_str {
            if bytes[i] == b'\\' && i + 1 < bytes.len() {
                out.push(bytes[i] as char);
                out.push(bytes[i + 1] as char);
                i += 2;
            } else {
                if bytes[i] == b'"' {
                    in_str = false;
                }
                out.push(bytes[i] as char);
                i += 1;
            }
            continue;
        }
        if bytes[i..].starts_with(b"//") {
            while i < bytes.len() && bytes[i] != b'\n' {
                i += 1;
            }
            continue;
        }
        if bytes[i..].starts_with(b"/*") {
            block_depth = 1;
            i += 2;
            continue;
        }
        if bytes[i] == b'"' {
            in_str = true;
        }
        out.push(bytes[i] as char);
        i += 1;
    }
    out
}

fn collect_rs_files(dir: &Path, out: &mut Vec<std::path::PathBuf>) {
    if let Ok(entries) = fs::read_dir(dir) {
        for entry in entries.flatten() {
            let p = entry.path();
            if p.is_dir() {
                collect_rs_files(&p, out);
            } else if p.extension().and_then(|s| s.to_str()) == Some("rs") {
                out.push(p);
            }
        }
    }
}

#[test]
fn vendored_lua_runs_in_process_with_scrubbed_path_and_piped_worlds() {
    let mut rs_files = Vec::new();
    collect_rs_files(Path::new("src"), &mut rs_files);
    for path in rs_files {
        let body = fs::read_to_string(&path).expect("read rs");
        let code = strip_rust_comments(&body);
        assert!(
            !code.contains("Command::new(\"lua") && !code.contains("Command::new(\"luac"),
            "Forbidden external lua process call in {}",
            path.display()
        );
    }

    if let Ok(ldd_out) = Command::new("ldd").arg(bin_path()).output()
        && ldd_out.status.success()
    {
        let deps = String::from_utf8_lossy(&ldd_out.stdout).to_ascii_lowercase();
        assert!(
            !deps.contains("liblua"),
            "Binary dynamically links external liblua instead of embedding vendored Lua:\n{deps}"
        );
    }

    // Zero-arg default invocation with empty PATH proves zero runtime dependency on external `lua`.
    let out = Command::new(bin_path())
        .args(["--steps", "4"])
        .env_clear()
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .output()
        .expect("run zero-arg --steps with empty PATH");
    assert!(out.status.success());
    let text = String::from_utf8_lossy(&out.stdout);
    let lower = text.to_ascii_lowercase();
    assert!(!text.trim().is_empty() && lower.contains("hybrid") && text.contains('4'), "{text}");

    // Piped smoke runs also pass for sample worlds under scrubbed environment.
    for (world_arg, expected_mode) in [
        ("examples/life.lua", "tick"),
        ("examples/simple_room.lua", "turn"),
    ] {
        let extra = Command::new(bin_path())
            .args(["--steps", "4", world_arg])
            .env_clear()
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .output()
            .expect("run example --steps");
        assert!(extra.status.success(), "{world_arg} failed --steps 4");
        let extra_text = String::from_utf8_lossy(&extra.stdout);
        let extra_lower = extra_text.to_ascii_lowercase();
        assert!(
            !extra_text.trim().is_empty()
                && extra_lower.contains(expected_mode)
                && extra_text.contains('4'),
            "{extra_text}"
        );
    }
}

#[test]
fn build_and_cargo_test_suite_pass_with_zero_warnings() {
    let check = Command::new("cargo")
        .args(["check", "--offline", "--all-targets"])
        .env("RUSTFLAGS", "-D warnings")
        .output()
        .expect("cargo check");
    assert!(
        check.status.success(),
        "cargo check warnings:\n{}",
        String::from_utf8_lossy(&check.stderr)
    );

    let unit_tests = Command::new("cargo")
        .args(["test", "--offline", "--lib", "--bins"])
        .env("RUSTFLAGS", "-D warnings")
        .output()
        .expect("cargo test --lib --bins");
    assert!(
        unit_tests.status.success(),
        "cargo test --lib --bins failed:\n{}\n{}",
        String::from_utf8_lossy(&unit_tests.stdout),
        String::from_utf8_lossy(&unit_tests.stderr)
    );

    for path in [
        "tests/t01_smoke.rs",
        "tests/t02_smoke.rs",
        "tests/t03_smoke.rs",
        "tests/t04_smoke.rs",
        "tests/t05_smoke.rs",
        "tests/t06_smoke.rs",
        "tests/t07_smoke.rs",
        "tests/t08_smoke.rs",
    ] {
        assert!(Path::new(path).is_file(), "Missing test module {path}");
        let stem = Path::new(path).file_stem().and_then(|s| s.to_str()).unwrap();
        let smoke = Command::new("cargo")
            .args(["test", "--offline", "--test", stem])
            .env("RUSTFLAGS", "-D warnings")
            .output()
            .expect("cargo smoke test");
        assert!(
            smoke.status.success(),
            "Smoke target {stem} failed:\n{}\n{}",
            String::from_utf8_lossy(&smoke.stdout),
            String::from_utf8_lossy(&smoke.stderr)
        );
    }

    // Spec §4.1 normative top-of-file tunables and crab cadence constraint.
    let world_src = fs::read_to_string("world.lua").expect("read world.lua");
    for tunable in [
        "SEA_LEVEL",
        "ISLE_SIZE",
        "GEM_COUNT",
        "CRAB_COUNT",
        "CRAB_PERIOD",
        "CRAB_NEAR",
        "WAVE_STEP",
        "IDLE_MS",
    ] {
        assert!(
            world_src.contains(tunable),
            "world.lua missing required §4.1 top tunable {tunable}"
        );
    }
    let period_line = world_src
        .lines()
        .find(|line| {
            let trimmed = line.trim_start();
            let stripped = trimmed
                .strip_prefix("local")
                .map_or(trimmed, str::trim_start);
            let after_table = stripped
                .split_once('.')
                .and_then(|(prefix, rest)| {
                    if !prefix.is_empty()
                        && prefix
                            .chars()
                            .all(|ch| ch.is_ascii_alphanumeric() || ch == '_')
                    {
                        Some(rest.trim_start())
                    } else {
                        None
                    }
                })
                .unwrap_or(stripped);
            after_table.strip_prefix("CRAB_PERIOD").is_some_and(|rest| {
                let r = rest.trim_start();
                r.starts_with('=')
            })
        })
        .expect("CRAB_PERIOD declaration");
    let rhs = period_line
        .split('=')
        .nth(1)
        .unwrap_or("")
        .split("--")
        .next()
        .unwrap_or("")
        .trim()
        .trim_end_matches([',', ';'])
        .trim();
    let period_val: f64 = rhs.parse().expect("numeric CRAB_PERIOD");
    assert!(period_val >= 2.0, "CRAB_PERIOD must be >= 2, got {period_val}");
}

#[test]
fn archipelago_morphology_tunables_crab_cadence_and_hot_reload_end_to_end() {
    let py = r#"
from collections import Counter, deque
import fcntl, os, pty, re, select, shutil, struct, subprocess, tempfile, termios, time

bin_path = os.environ["TURTLE_BIN"]

def drain(m, max_s=0.45, idle_s=0.06):
    out = b""
    deadline = time.monotonic() + max_s
    last_rx = None
    while time.monotonic() < deadline:
        rem = deadline - time.monotonic()
        wait = min(idle_s, max(0.005, rem))
        r, _, _ = select.select([m], [], [], wait)
        if not r:
            if last_rx is not None and (time.monotonic() - last_rx) >= idle_s:
                break
            continue
        try:
            chunk = os.read(m, 65536)
        except OSError:
            break
        if not chunk:
            break
        out += chunk
        last_rx = time.monotonic()
    return out

class VTScreen:
    def __init__(self, cols=120, rows=40):
        self.cols = cols
        self.rows = rows
        self.buf = [[(" ", None, None, False) for _ in range(cols)] for _ in range(rows)]
        self.r = 0
        self.c = 0
        self.fg = None
        self.bg = None
        self.rev = False

    def feed(self, raw):
        s = raw.decode("utf-8", "replace")
        i, n = 0, len(s)
        while i < n:
            ch = s[i]
            if ch == "\x1b" and i + 1 < n:
                nxt = s[i + 1]
                if nxt == "[":
                    m = re.match(r"\x1b\[([0-9;?]*)([A-Za-z`])", s[i:])
                    if m:
                        params_str, cmd = m.group(1), m.group(2)
                        i += len(m.group(0))
                        if params_str.startswith("?"):
                            continue
                        parts = [int(x) for x in params_str.split(";") if x] if params_str else []
                        if cmd == "m":
                            if not parts:
                                parts = [0]
                            k = 0
                            while k < len(parts):
                                p = parts[k]
                                if p == 0:
                                    self.fg, self.bg, self.rev = None, None, False
                                elif p == 7:
                                    self.rev = True
                                elif p == 27:
                                    self.rev = False
                                elif 30 <= p <= 37:
                                    self.fg = ("c16", p - 30)
                                elif 40 <= p <= 47:
                                    self.bg = ("c16", p - 40)
                                elif 90 <= p <= 97:
                                    self.fg = ("c16", 8 + p - 90)
                                elif 100 <= p <= 107:
                                    self.bg = ("c16", 8 + p - 100)
                                elif p == 39:
                                    self.fg = None
                                elif p == 49:
                                    self.bg = None
                                elif p == 38 and k + 2 < len(parts) and parts[k + 1] == 5:
                                    self.fg = ("c256", parts[k + 2])
                                    k += 2
                                elif p == 48 and k + 2 < len(parts) and parts[k + 1] == 5:
                                    self.bg = ("c256", parts[k + 2])
                                    k += 2
                                elif p == 38 and k + 4 < len(parts) and parts[k + 1] == 2:
                                    self.fg = ("rgb", parts[k + 2], parts[k + 3], parts[k + 4])
                                    k += 4
                                elif p == 48 and k + 4 < len(parts) and parts[k + 1] == 2:
                                    self.bg = ("rgb", parts[k + 2], parts[k + 3], parts[k + 4])
                                    k += 4
                                k += 1
                        elif cmd in ("H", "f"):
                            p0 = parts[0] if len(parts) >= 1 and parts[0] > 0 else 1
                            p1 = parts[1] if len(parts) >= 2 and parts[1] > 0 else 1
                            self.r = min(self.rows - 1, max(0, p0 - 1))
                            self.c = min(self.cols - 1, max(0, p1 - 1))
                        elif cmd in ("G", "`"):
                            p0 = parts[0] if parts and parts[0] > 0 else 1
                            self.c = min(self.cols - 1, max(0, p0 - 1))
                        elif cmd == "A":
                            self.r = max(0, self.r - (parts[0] if parts and parts[0] > 0 else 1))
                        elif cmd == "B":
                            self.r = min(self.rows - 1, self.r + (parts[0] if parts and parts[0] > 0 else 1))
                        elif cmd == "C":
                            self.c = min(self.cols - 1, self.c + (parts[0] if parts and parts[0] > 0 else 1))
                        elif cmd == "D":
                            self.c = max(0, self.c - (parts[0] if parts and parts[0] > 0 else 1))
                        elif cmd == "E":
                            self.r = min(self.rows - 1, self.r + (parts[0] if parts and parts[0] > 0 else 1))
                            self.c = 0
                        elif cmd == "F":
                            self.r = max(0, self.r - (parts[0] if parts and parts[0] > 0 else 1))
                            self.c = 0
                        elif cmd == "d":
                            self.r = min(self.rows - 1, max(0, (parts[0] if parts and parts[0] > 0 else 1) - 1))
                        elif cmd == "K":
                            mode = parts[0] if parts else 0
                            if mode == 2:
                                self.buf[self.r] = [(" ", self.fg, self.bg, self.rev) for _ in range(self.cols)]
                            elif mode == 1:
                                for j in range(self.c + 1):
                                    self.buf[self.r][j] = (" ", self.fg, self.bg, self.rev)
                            else:
                                for j in range(self.c, self.cols):
                                    self.buf[self.r][j] = (" ", self.fg, self.bg, self.rev)
                        elif cmd == "J":
                            mode = parts[0] if parts else 0
                            if mode in (2, 3):
                                self.buf = [[(" ", self.fg, self.bg, self.rev) for _ in range(self.cols)] for _ in range(self.rows)]
                            elif mode == 0:
                                for j in range(self.c, self.cols):
                                    self.buf[self.r][j] = (" ", self.fg, self.bg, self.rev)
                                for rr in range(self.r + 1, self.rows):
                                    self.buf[rr] = [(" ", self.fg, self.bg, self.rev) for _ in range(self.cols)]
                        continue
                elif nxt == "]":
                    end_bel = s.find("\x07", i + 2)
                    end_st = s.find("\x1b\\", i + 2)
                    ends = [e for e in (end_bel, end_st) if e != -1]
                    if ends:
                        e = min(ends)
                        i = e + (1 if e == end_bel else 2)
                        continue
            if ch == "\r":
                self.c = 0
            elif ch == "\n":
                self.r = min(self.rows - 1, self.r + 1)
            elif ch >= " ":
                if 0 <= self.r < self.rows and 0 <= self.c < self.cols:
                    self.buf[self.r][self.c] = (ch, self.fg, self.bg, self.rev)
                self.c = min(self.cols, self.c + 1)
            i += 1

    def plain_lines(self):
        return ["".join(cell[0] for cell in row).rstrip() for row in self.buf]

_CHROME_WORD_RE = re.compile(
    r"(?i)\b(?:live|paused|error|mode|seed|pos|cam|tick|turn|hybrid|gems|alive|key|gate|log|quit|exit|arrows|wasd|hjkl|step|move|wait|use|pan)\b"
)
_COORD_PAIR_RE = re.compile(
    r"\(-?\d+\s*,\s*-?\d+\)|\b(?:pos|cam|xy|at)\s*[:=]\s*-?\d+\s*,\s*-?\d+\b|\bx\s*[:=]\s*-?\d+\s*[,;]?\s+y\s*[:=]\s*-?\d+\b",
    re.I,
)

def is_chrome_row(txt):
    s = txt.strip()
    if not s:
        return True
    if re.search(r"^\s*>\s", txt) or re.search(r"(?i)^\s*log\s*:", txt):
        return True
    if _CHROME_WORD_RE.search(txt) or _COORD_PAIR_RE.search(txt) or re.search(r"\b\d+\s*/\s*\d+\b", txt):
        return True
    if re.search(r"[A-Za-z]{5,}", txt):
        return True
    if all(ch in "+-=─═│|┌┐└┘ " for ch in s):
        return True
    return False

def find_coords(text):
    for pat in (
        r"\((-?\d+)\s*,\s*(-?\d+)\)",
        r"(?i)\b(?:pos|cam|xy|at)\s*[:=]\s*(-?\d+)\s*,\s*(-?\d+)\b",
        r"(?i)\bx\s*[:=]\s*(-?\d+)\s*[,;]?\s+y\s*[:=]\s*(-?\d+)\b",
    ):
        found = re.findall(pat, text)
        if found:
            return found
    return []

def extract_vt_map(vt):
    row_texts = ["".join(cell[0] for cell in row) for row in vt.buf]
    map_idx = []
    for idx, txt in enumerate(row_texts):
        s = txt.strip()
        if not s and all(cell[2] is None for cell in vt.buf[idx]):
            continue
        if is_chrome_row(txt):
            continue
        map_idx.append(idx)
    if len(map_idx) < 5:
        map_idx = list(range(2, vt.rows - 3))
    mrows = [vt.buf[idx] for idx in map_idx]

    c0, c1 = 0, vt.cols
    while c0 < c1 - 4:
        col_cells = [r[c0] for r in mrows]
        if all(cell[0] in (" ", "|", "│") for cell in col_cells) and len({(cell[1], cell[2], cell[3]) for cell in col_cells}) == 1:
            c0 += 1
        else:
            break
    while c1 > c0 + 4:
        col_cells = [r[c1 - 1] for r in mrows]
        if all(cell[0] in (" ", "|", "│") for cell in col_cells) and len({(cell[1], cell[2], cell[3]) for cell in col_cells}) == 1:
            c1 -= 1
        else:
            break

    best_p, best_score = 0, -1
    for p in (0, 1):
        score = 0
        for row in mrows:
            for c in range(c0 + p, c1 - 1, 2):
                if row[c][2] == row[c + 1][2]:
                    score += 2
                if not (row[c][0] == " " and row[c + 1][0].strip()):
                    score += 1
        if score > best_score:
            best_score = score
            best_p = p

    start_col = c0 + best_p
    tw = max(1, (c1 - start_col) // 2)
    tiles = []
    for row in mrows:
        trow = []
        for tx in range(tw):
            a = row[start_col + 2 * tx]
            b = row[start_col + 2 * tx + 1]
            fg = a[2] if a[3] else a[1]
            bg = a[1] if a[3] else a[2]
            trow.append((a[0] + b[0], fg, bg))
        tiles.append(trow)

    H, W = len(tiles), len(tiles[0])
    heroes = [
        (x, y)
        for y in range(max(0, H // 4), min(H, (3 * H) // 4 + 1))
        for x in range(max(0, W // 4), min(W, (3 * W) // 4 + 1))
        if "@" in tiles[y][x][0]
    ]
    if heroes:
        cx, cy = min(heroes, key=lambda pt: abs(pt[0] - W // 2) + abs(pt[1] - H // 2))
    else:
        cx, cy = W // 2, H // 2
    return tiles, cx, cy

def parse_pty_frame(script_path, steps, cols=120, rows=40):
    m, s = pty.openpty()
    fcntl.ioctl(s, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
    attrs = termios.tcgetattr(s)
    attrs[3] &= ~termios.ECHO
    termios.tcsetattr(s, termios.TCSANOW, attrs)
    env = dict(os.environ)
    env["COLUMNS"] = str(cols)
    env["LINES"] = str(rows)
    def setup_tty():
        try:
            fcntl.ioctl(0, termios.TIOCSCTTY, 0)
        except OSError:
            pass
    p = subprocess.Popen(
        [bin_path, "--steps", str(steps), script_path],
        stdin=s, stdout=s, stderr=s,
        close_fds=True, start_new_session=True, preexec_fn=setup_tty, env=env,
    )
    os.close(s)
    buf = b""
    while True:
        r, _, _ = select.select([m], [], [], 0.25)
        if not r:
            if p.poll() is not None:
                break
            continue
        try:
            chunk = os.read(m, 65536)
        except OSError:
            break
        if not chunk:
            break
        buf += chunk
    rc = p.wait(timeout=5.0)
    os.close(m)
    assert rc == 0, f"--steps {steps} failed rc={rc}"
    vt = VTScreen(cols, rows)
    vt.feed(buf)
    tiles, cx, cy = extract_vt_map(vt)
    return tiles, cx, cy, "\n".join(vt.plain_lines())

def parse_pty_tiles(script_path, steps, cols=120, rows=40):
    tiles, cx, cy, _ = parse_pty_frame(script_path, steps, cols, rows)
    return tiles, cx, cy

def hud_non_numeric_lines(plain_txt):
    return [
        re.sub(r"\d+", "", ln).strip()
        for ln in plain_txt.splitlines()
        if re.search(r"[A-Za-z]{3,}", ln)
    ]

def parse_hud_pos(plain):
    lines = [ln.strip() for ln in plain.splitlines() if ln.strip()]
    hud_lines = [
        ln for ln in lines
        if not re.search(r"(?i)^\s*(?:log\s*:|>|arrows|wasd|hjkl)", ln)
        and (
            re.search(r"(?i)\b(?:LIVE|PAUSED|ERROR|mode|seed|pos|cam|hybrid|gems)\b", ln)
            or bool(find_coords(ln))
            or re.search(r"[A-Za-z]{3,}", ln)
        )
    ]
    hud_slice = "\n".join(hud_lines) if hud_lines else plain
    coords = find_coords(hud_slice)
    if not coords:
        non_log = "\n".join(
            ln for ln in lines if not re.search(r"(?i)^\s*(?:log\s*:|>|arrows|wasd|hjkl)", ln)
        )
        coords = find_coords(non_log or plain)
    won = bool(re.search(r"(\[WIN\]|\bWIN\b|\bVICTORY\b)", plain, re.I))
    pos = (int(coords[-1][0]), int(coords[-1][1])) if coords else None
    return pos, won, hud_non_numeric_lines(plain)

def strip_ansi(raw):
    return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", " ", raw.decode("utf-8", "replace"))

def latest_frame(raw):
    return strip_ansi(re.split(rb"\x1b\[(?:1;1)?[Hf]", raw)[-1])

def snapshot_body(plain):
    body = [ln.rstrip() for ln in plain.splitlines() if not is_chrome_row(ln)]
    if len(body) >= 3:
        return "\n".join(body)
    lines = [ln for ln in plain.splitlines() if ln.strip()]
    return "\n".join(lines[2:-3]) if len(lines) > 6 else "\n".join(lines)

def atomic_write(target, content):
    tmp_path = target + ".tmp_next"
    with open(tmp_path, "w", encoding="utf-8") as fh:
        fh.write(content)
    os.replace(tmp_path, target)

def find_tunable(src, name):
    pat = rf"^([ \t]*(?:local\s+|(?:[A-Za-z_]\w*\.)?))({re.escape(name)}\s*=\s*)([-+]?\d+(?:\.\d+)?)"
    return re.search(pat, src, re.M)

def edit_tunable(src, name, val):
    m = find_tunable(src, name)
    assert m is not None, f"Missing tunable {name}"
    return src[:m.start()] + f"{m.group(1)}{m.group(2)}{val}" + src[m.end():], float(m.group(3))

def inject_in_public_funcs(src, stmt):
    pat_decl = re.compile(r"(?m)^([ \t]*function\s+[A-Za-z_][\w.:]*\([^)]*\))")
    pat_assign = re.compile(r"(?m)^([ \t]*(?!local\b)[A-Za-z_][\w.]*\s*=\s*function\s*\([^)]*\))")
    out, n1 = pat_decl.subn(lambda m: f"{m.group(1)}\n  {stmt}", src)
    out, n2 = pat_assign.subn(lambda m: f"{m.group(1)}\n  {stmt}", out)
    if (n1 + n2) < 1:
        pat_local = re.compile(r"(?m)^([ \t]*local\s+function\s+(?:init|step|view)\s*\([^)]*\))")
        out, n3 = pat_local.subn(lambda m: f"{m.group(1)}\n  {stmt}", out)
        assert n3 >= 1, "Could not locate Lua callback functions for black-box reload check"
    return out

def inject_in_named_func(src, fn_name, stmt):
    fn_re = re.escape(fn_name)
    pats = (
        re.compile(rf"(?m)^([ \t]*function\s+(?:[A-Za-z_]\w*[.:])?{fn_re}\s*\([^)]*\))"),
        re.compile(rf"(?m)^([ \t]*(?:[A-Za-z_]\w*\.)?{fn_re}\s*=\s*function\s*\([^)]*\))"),
        re.compile(rf"(?m)^([ \t]*local\s+function\s+{fn_re}\s*\([^)]*\))"),
    )
    for pat in pats:
        out, n = pat.subn(lambda m: f"{m.group(1)}\n  {stmt}", src, count=1)
        if n >= 1:
            return out, n
    return src, 0

def map_rows_for_buf(buf):
    return [
        idx_r for idx_r, row_r in enumerate(buf)
        if not is_chrome_row("".join(cell[0] for cell in row_r))
    ]

def count_preserved_map_cells(ref_cells, ref_mrows, cur_cells):
    best_match = 0
    rows_n = len(cur_cells)
    cols_n = len(cur_cells[0]) if cur_cells else 0
    for dy_o in (-2, -1, 0, 1, 2):
        matched_o = 0
        for r_o in ref_mrows:
            nr_o = r_o + dy_o
            if 0 <= nr_o < rows_n:
                for c_o in range(cols_n):
                    if cur_cells[nr_o][c_o][0] == ref_cells[r_o][c_o][0] and cur_cells[nr_o][c_o][2] == ref_cells[r_o][c_o][2]:
                        matched_o += 1
        best_match = max(best_match, matched_o)
    return best_match

def open_pty_session(script_path, cols=120, rows=40):
    m, s = pty.openpty()
    fcntl.ioctl(s, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
    attrs = termios.tcgetattr(s)
    attrs[3] |= termios.ICANON | termios.ECHO
    termios.tcsetattr(s, termios.TCSANOW, attrs)
    proc = subprocess.Popen(
        [bin_path, script_path],
        stdin=s, stdout=s, stderr=s, close_fds=True, start_new_session=True,
    )
    os.close(s)
    vt = VTScreen(cols, rows)
    raw = b""
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        chunk = drain(m, max_s=0.25, idle_s=0.04)
        if chunk:
            raw += chunk
            vt.feed(chunk)
            txt_up = "\n".join(vt.plain_lines()).upper()
            if "LIVE" in txt_up or "ERROR" in txt_up or "PAUSED" in txt_up:
                break
    return m, proc, vt, raw

def send_and_read(m, vt, seq):
    os.write(m, seq)
    chunk = drain(m, max_s=0.5, idle_s=0.025)
    if b"\x1b[J" not in chunk:
        chunk += drain(m, max_s=0.25, idle_s=0.03)
    if chunk:
        vt.feed(chunk)
    tiles, cx, cy = extract_vt_map(vt)
    plain = "\n".join(vt.plain_lines())
    pos, won, hud_log = parse_hud_pos(plain)
    return tiles, cx, cy, plain, pos, won, hud_log, chunk

def sig_counts(tiles, cx, cy):
    H, W = len(tiles), len(tiles[0])
    return Counter(tiles[y][x][:2] for y in range(H) for x in range(W) if not (x == cx and y == cy))

DIR_KEY = {(1, 0): b"d", (-1, 0): b"a", (0, 1): b"s", (0, -1): b"w"}

with tempfile.TemporaryDirectory() as tmpdir:
    script = os.path.join(tmpdir, "world.lua")
    shutil.copyfile("world.lua", script)
    with open(script, "r", encoding="utf-8") as fh:
        orig_src = fh.read()

    # 1. PCG Morphology & 5 terrain strata: contiguous >=40 home island + outer multi-tile islands + ocean wave shimmer.
    shimmer_src, _ = edit_tunable(orig_src, "CRAB_COUNT", 1)
    shimmer_src, _ = edit_tunable(shimmer_src, "GEM_COUNT", 1)
    shimmer_src, _ = edit_tunable(shimmer_src, "CRAB_PERIOD", 50)
    shimmer_src, _ = edit_tunable(shimmer_src, "CRAB_NEAR", 1)
    _, ws_val = edit_tunable(shimmer_src, "WAVE_STEP", 1)
    ws = max(1, int(round(ws_val)))
    atomic_write(script, shimmer_src)
    sample_steps = sorted({0, 1, 2, 3, ws, ws + 1, 2 * ws})
    parsed = [parse_pty_tiles(script, s, 120, 40) for s in sample_steps]
    frames = [p[0] for p in parsed]
    assert any(frames[i] != frames[0] for i in range(1, len(frames))), "No ambient wave shimmer observed"

    # Wide scan baseline + multi-cell ocean shimmer classification (immune to single-entity motion).
    morph_src, _ = edit_tunable(shimmer_src, "WAVE_STEP", 1)
    atomic_write(script, morph_src)
    big_steps = (0, 1, 2, 3)
    big_parsed = [parse_pty_tiles(script, s, 260, 136) for s in big_steps]
    tiles_big0, bcx0, bcy0 = big_parsed[0]
    Hb, Wb = len(tiles_big0), len(tiles_big0[0])
    style_change_coords = {}
    for bf, bfx, bfy in big_parsed[1:]:
        for yy in range(min(Hb, len(bf))):
            for xx in range(min(Wb, len(bf[0]))):
                rx, ry = xx - bcx0, yy - bcy0
                if rx == 0 and ry == 0:
                    continue
                bx = bfx + rx
                by = bfy + ry
                if 0 <= by < len(bf) and 0 <= bx < len(bf[0]):
                    st0 = tiles_big0[yy][xx]
                    st1 = bf[by][bx]
                    if st1 != st0:
                        style_change_coords.setdefault(st0, set()).add((rx, ry))
                        style_change_coords.setdefault(st1, set()).add((rx, ry))

    water_styles_raw = {st for st, coords in style_change_coords.items() if len(coords) >= 8}
    if not water_styles_raw:
        water_styles_raw = {st for st, coords in style_change_coords.items() if len(coords) >= 4}
    assert water_styles_raw, "No ambient wave shimmer observed across wide ocean scan"

    # Identify Sun Gem and Reef Crab (glyph, fg) signatures via 1 vs 16 delta under identical CRAB_NEAR/PERIOD.
    c_g0 = sig_counts(tiles_big0, bcx0, bcy0)
    g16_src, _ = edit_tunable(morph_src, "GEM_COUNT", 16)
    atomic_write(script, g16_src)
    gt16, gcx16, gcy16 = parse_pty_tiles(script, 0, 260, 136)
    c_g16 = sig_counts(gt16, gcx16, gcy16)
    gem_sig = max(
        (
            k for k in c_g16
            if c_g16[k] - c_g0.get(k, 0) >= 2 and not any(st[:2] == k for st in water_styles_raw)
        ),
        key=lambda k: c_g16[k] - c_g0.get(k, 0),
        default=None,
    )
    assert gem_sig is not None, "Could not detect Sun Gem sprite across GEM_COUNT=1 vs 16"

    c16_src, _ = edit_tunable(morph_src, "CRAB_COUNT", 16)
    atomic_write(script, c16_src)
    ct16, ccx16, ccy16 = parse_pty_tiles(script, 0, 260, 136)
    c_c16 = sig_counts(ct16, ccx16, ccy16)
    crab_sig = max(
        (
            k for k in c_c16
            if c_c16[k] - c_g0.get(k, 0) >= 2 and not any(st[:2] == k for st in water_styles_raw)
        ),
        key=lambda k: c_c16[k] - c_g0.get(k, 0),
        default=None,
    )
    assert crab_sig is not None, "Could not detect Reef Crab sprite across CRAB_COUNT=1 vs 16"

    water_styles = {st for st in water_styles_raw if st[:2] != crab_sig and st[:2] != gem_sig}
    assert water_styles, "No distinct ocean wave styles remained after entity filtering"

    uniq_styles = {tiles_big0[y][x] for y in range(Hb) for x in range(Wb)}
    assert len(uniq_styles) >= 5, f"Expected >= 5 distinct (glyph, fg, bg) tile styles, got {len(uniq_styles)}"

    non_water_terrain = {
        tiles_big0[y][x]
        for y in range(Hb)
        for x in range(Wb)
        if tiles_big0[y][x] not in water_styles
        and tiles_big0[y][x][:2] not in (gem_sig, crab_sig)
        and not (x == bcx0 and y == bcy0)
    }
    assert len(non_water_terrain) >= 3, (
        f"Expected >= 3 distinct non-water terrain styles across archipelago strata, got {len(non_water_terrain)}"
    )

    def find_arch_components(wstyles):
        h_set = {(bcx0, bcy0)}
        q_h = deque([(bcx0, bcy0)])
        while q_h:
            xx, yy = q_h.popleft()
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx, ny = xx + dx, yy + dy
                if 0 <= nx < Wb and 0 <= ny < Hb and (nx, ny) not in h_set and tiles_big0[ny][nx] not in wstyles:
                    h_set.add((nx, ny))
                    q_h.append((nx, ny))
        out_set = {(xx, yy) for yy in range(Hb) for xx in range(Wb) if tiles_big0[yy][xx] not in wstyles} - h_set
        comps = []
        while out_set:
            s0 = next(iter(out_set))
            out_set.remove(s0)
            comp = {s0}
            q2 = deque([s0])
            while q2:
                xx, yy = q2.popleft()
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nx, ny = xx + dx, yy + dy
                    if (nx, ny) in out_set:
                        out_set.remove((nx, ny))
                        comp.add((nx, ny))
                        q2.append((nx, ny))
            comps.append(len(comp))
        return h_set, comps

    def classify_water_layers(wstyles):
        lq = deque()
        wd = {}
        for yy in range(Hb):
            for xx in range(Wb):
                if tiles_big0[yy][xx] not in wstyles:
                    wd[(xx, yy)] = 0
                    lq.append((xx, yy))
        while lq:
            lx, ly = lq.popleft()
            ld = wd[(lx, ly)]
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx, ny = lx + dx, ly + dy
                if 0 <= nx < Wb and 0 <= ny < Hb and (nx, ny) not in wd and tiles_big0[ny][nx] in wstyles:
                    wd[(nx, ny)] = ld + 1
                    lq.append((nx, ny))
        m_wd = max((d for pt, d in wd.items() if tiles_big0[pt[1]][pt[0]] in wstyles), default=0)
        d_th = min(8, max(2, m_wd // 2))
        cn = Counter(
            tiles_big0[pt[1]][pt[0]]
            for pt, d in wd.items()
            if tiles_big0[pt[1]][pt[0]] in wstyles and d == 1
        )
        cf = Counter(
            tiles_big0[pt[1]][pt[0]]
            for pt, d in wd.items()
            if tiles_big0[pt[1]][pt[0]] in wstyles and d >= d_th
        )
        nn = sum(cn.values())
        nf = sum(cf.values())
        sh = {
            st for st in wstyles
            if nn > 0 and nf > 0
            and cn[st] * nf >= 2 * cf[st] * nn
            and cn[st] >= max(3, nn // 25)
        }
        dp = {
            st for st in wstyles
            if nn > 0 and nf > 0
            and cf[st] * nn >= 2 * cn[st] * nf
            and cf[st] >= max(3, nf // 25)
        }
        return sh, dp

    home, outer_comps = find_arch_components(water_styles)
    shoal_like, deep_like = classify_water_layers(water_styles)
    if (not outer_comps or max(outer_comps) < 4) or not (shoal_like and deep_like):
        # Probe frequent coastal non-shimmering styles (e.g., static shoals) dynamically before failing.
        world_morph = {
            (sx - bcx0, sy - bcy0): tiles_big0[sy][sx]
            for sy in range(Hb) for sx in range(Wb)
            if not (sx == bcx0 and sy == bcy0)
        }
        morph_counts = Counter(world_morph.values())
        coast_adj_counts = Counter()
        for pt, st in world_morph.items():
            if st in water_styles or st[:2] in (gem_sig, crab_sig) or morph_counts[st] < 10:
                continue
            if any(world_morph.get((pt[0] + dx, pt[1] + dy)) in water_styles for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))):
                coast_adj_counts[st] += 1
        coast_cands = set(coast_adj_counts.keys())
        if coast_cands:
            shoal_probe_src, _ = edit_tunable(morph_src, "IDLE_MS", 60000)
            atomic_write(script, shoal_probe_src)
            ms_p, ps_p, vts_p, _ = open_pty_session(script, 80, 24)
            probe_blocked = set()
            extra_water_styles = []
            for cst in sorted(coast_cands, key=lambda s: -coast_adj_counts[s]):
                if coast_adj_counts[cst] < 12 or coast_adj_counts[cst] * 5 < morph_counts[cst]:
                    continue
                for _attempt in range(8):
                    q_sc = deque([((0, 0), [])])
                    seen_sc = {(0, 0)}
                    found_edge = None
                    while q_sc and found_edge is None:
                        cur, pth = q_sc.popleft()
                        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                            nxt = (cur[0] + dx, cur[1] + dy)
                            if nxt in seen_sc or nxt in probe_blocked:
                                continue
                            nst = world_morph.get(nxt)
                            if nst is None or nst in water_styles or nst[:2] == crab_sig:
                                continue
                            if nst == cst:
                                found_edge = (pth, (dx, dy))
                                break
                            if morph_counts.get(nst, 0) >= 4 and len(pth) < 40:
                                seen_sc.add(nxt)
                                q_sc.append((nxt, [*pth, (dx, dy)]))
                    if found_edge is None:
                        break
                    pth_to, step_into = found_edge
                    frm_sc, cx_sc, cy_sc, _, cur_sc, _, _, _ = send_and_read(ms_p, vts_p, b"r")
                    if cur_sc is None:
                        cur_sc = (0, 0)
                    ok_edge = True
                    for sd in pth_to:
                        frm_sc, cx_sc, cy_sc, _, np_sc, _, _, _ = send_and_read(ms_p, vts_p, DIR_KEY[sd])
                        if np_sc is None or np_sc == cur_sc:
                            probe_blocked.add((cur_sc[0] + sd[0], cur_sc[1] + sd[1]))
                            ok_edge = False
                            break
                        cur_sc = np_sc
                    if not ok_edge:
                        continue
                    tx_sc = cx_sc + step_into[0]
                    ty_sc = cy_sc + step_into[1]
                    live_target = (
                        frm_sc[ty_sc][tx_sc]
                        if 0 <= ty_sc < len(frm_sc) and 0 <= tx_sc < len(frm_sc[0])
                        else None
                    )
                    if live_target != cst:
                        if cur_sc != (0, 0):
                            probe_blocked.add(cur_sc)
                        probe_blocked.add((cur_sc[0] + step_into[0], cur_sc[1] + step_into[1]))
                        continue
                    _, _, _, _, np_cst, _, _, _ = send_and_read(ms_p, vts_p, DIR_KEY[step_into])
                    if np_cst == cur_sc:
                        extra_water_styles.append(cst)
                    break
            os.write(ms_p, b"q")
            ps_p.wait(timeout=3.0)
            os.close(ms_p)
            if extra_water_styles:
                water_styles.update(extra_water_styles)
                home, outer_comps = find_arch_components(water_styles)
                shoal_like, deep_like = classify_water_layers(water_styles)

    assert len(home) >= 40, f"Home island contiguous non-water span too small: {len(home)}"
    assert outer_comps and max(outer_comps) >= 4, f"Expected multi-tile outer islands: {outer_comps}"
    assert shoal_like and deep_like, (
        f"Expected distinct coastal shoal vs offshore deep water strata; shoal_like={len(shoal_like)} deep_like={len(deep_like)}"
    )

    # 2. Reef Crab cadence (CRAB_PERIOD >= 2), CRAB_NEAR tunable behavior divergence, and safe camp exclusion.
    c12_src, _ = edit_tunable(orig_src, "GEM_COUNT", 1)
    c12_src, _ = edit_tunable(c12_src, "CRAB_COUNT", 12)
    _, period_f = edit_tunable(orig_src, "CRAB_PERIOD", 3)
    crab_period = max(2, int(round(period_f)))
    atomic_write(script, c12_src)
    c0, ccx, ccy, plain0 = parse_pty_frame(script, 0, 260, 136)

    def crab_cells(frm, fx, fy):
        return sorted(
            (x - fx, y - fy) for y in range(len(frm)) for x in range(len(frm[0]))
            if frm[y][x][:2] == crab_sig and not (x == fx and y == fy)
        )

    camp_bg = c0[ccy][ccx][2]
    camp_bg_count = (
        sum(1 for row in c0 for cell in row if cell[2] == camp_bg)
        if camp_bg is not None
        else 0
    )
    if camp_bg is not None and 1 <= camp_bg_count <= 25:
        camp_clearing = {(0, 0)} | {
            (dx, dy)
            for dy in range(-2, 3)
            for dx in range(-2, 3)
            if 0 <= ccy + dy < len(c0)
            and 0 <= ccx + dx < len(c0[0])
            and c0[ccy + dy][ccx + dx][2] == camp_bg
        }
    else:
        camp_clearing = {(0, 0)}

    base_hud_sig = hud_non_numeric_lines(plain0)
    c1, c1x, c1y, plain1 = parse_pty_frame(script, 1, 260, 136)
    c2, c2x, c2y, plain2 = parse_pty_frame(script, 2, 260, 136)
    cp, cpx, cpy, plain_cp = parse_pty_frame(script, crab_period, 260, 136)
    cp2, cp2x, cp2y, plain_cp2 = parse_pty_frame(script, 2 * crab_period, 260, 136)
    cp3, cp3x, cp3y, plain_cp3 = parse_pty_frame(script, 3 * crab_period, 260, 136)
    crabs0 = crab_cells(c0, ccx, ccy)
    crabs1 = crab_cells(c1, c1x, c1y)
    crabs2 = crab_cells(c2, c2x, c2y)
    assert crabs0, "Expected spawned Reef Crabs visible at t=0 with CRAB_COUNT=12"
    assert crabs0 == crabs1 or (
        len(set(crabs0) & set(crabs1)) * 2 >= len(crabs0)
        and len(set(crabs1) & set(crabs2)) * 2 >= len(crabs1)
    ), "Crabs moved too frequently before CRAB_PERIOD elapsed"
    assert any(
        crab_cells(f, fx, fy) != crabs0
        for f, fx, fy in ((cp, cpx, cpy), (cp2, cp2x, cp2y), (cp3, cp3x, cp3y))
    ), "Expected Reef Crabs to step cleanly on CRAB_PERIOD beats"
    assert c0[ccy][ccx][0] == cp[cpy][cpx][0] == cp2[cp2y][cp2x][0], "Player/camp origin disturbed by crabs"

    min_crab_manh = min(abs(kx) + abs(ky) for kx, ky in crabs0)
    near_hi = max(12, min_crab_manh + 6)
    near_lo = 1
    near_hi_src, _ = edit_tunable(c12_src, "CRAB_NEAR", near_hi)
    near_lo_src, _ = edit_tunable(c12_src, "CRAB_NEAR", near_lo)
    hi_beats = []
    hi_deep_beats = []
    lo_beats = []
    atomic_write(script, near_hi_src)
    for mult in (1, 2, 3, 4):
        frm_h, fx_h, fy_h, pl_h = parse_pty_frame(script, mult * crab_period, 260, 136)
        hi_beats.append((frm_h, fx_h, fy_h, pl_h))
    deep_m = min(24, max(10, min_crab_manh + 4))
    for mult in sorted({8, deep_m, deep_m + 1}):
        frm_d, fx_d, fy_d, pl_d = parse_pty_frame(script, mult * crab_period, 260, 136)
        hi_deep_beats.append((frm_d, fx_d, fy_d, pl_d))
    atomic_write(script, near_lo_src)
    for mult in (1, 2, 3, 4):
        frm_l, fx_l, fy_l, pl_l = parse_pty_frame(script, mult * crab_period, 260, 136)
        lo_beats.append((frm_l, fx_l, fy_l, pl_l))
    for frm, fx, fy, pl_f in [
        (c0, ccx, ccy, plain0),
        (c1, c1x, c1y, plain1),
        (c2, c2x, c2y, plain2),
        (cp, cpx, cpy, plain_cp),
        (cp2, cp2x, cp2y, plain_cp2),
        (cp3, cp3x, cp3y, plain_cp3),
        *hi_beats,
        *hi_deep_beats,
        *lo_beats,
    ]:
        for (kx, ky) in crab_cells(frm, fx, fy):
            assert (kx, ky) not in camp_clearing, f"Crab entered safe camp clearing at {(kx, ky)}"
        beat_sig = hud_non_numeric_lines(pl_f)
        if beat_sig != base_hud_sig:
            diff_lines = " ".join(set(beat_sig) ^ set(base_hud_sig)).lower()
            assert not re.search(r"\b(pinch\w*|bounc\w*|camp|damage|hurt|caught|hit|attack\w*)\b", diff_lines), (
                f"Crab violated safe camp origin (0, 0) during CRAB_NEAR test:\n{pl_f[:300]}"
            )
    assert any(
        crab_cells(fh, xh, yh) != crab_cells(fl, xl, yl)
        for (fh, xh, yh, _), (fl, xl, yl, _) in zip(hi_beats, lo_beats)
    ), f"CRAB_NEAR={near_hi} vs CRAB_NEAR={near_lo} produced identical crab positions across 4 beats"
    assert any(
        crab_cells(fl, xl, yl) != crabs0
        for fl, xl, yl, _ in lo_beats
    ), f"Reef Crabs outside CRAB_NEAR={near_lo} did not wander across 4 CRAB_PERIOD beats"

    # 3. Metamorphic top-level tunables: GEM_COUNT, SEA_LEVEL, ISLE_SIZE, and IDLE_MS.
    _, cur_gems_f = edit_tunable(orig_src, "GEM_COUNT", 5)
    new_gems = 7 if int(round(cur_gems_f)) != 7 else 9
    gem_src, _ = edit_tunable(orig_src, "GEM_COUNT", new_gems)
    atomic_write(script, gem_src)
    gem_out = subprocess.run([bin_path, "--steps", "1", script], capture_output=True, text=True, timeout=5.0, check=True)
    assert re.search(rf"\b0\s*/\s*{new_gems}\b", gem_out.stdout), gem_out.stdout

    atomic_write(script, orig_src)
    base_tiles, _, _ = parse_pty_tiles(script, 0, 120, 40)
    base_tiles_big, _, _ = parse_pty_tiles(script, 0, 260, 136)
    _, cur_sea = edit_tunable(orig_src, "SEA_LEVEL", 0.5)
    sea_cands = [
        round(cur_sea + 0.18, 3),
        round(cur_sea - 0.18, 3),
        round(cur_sea * 1.4 + 0.25, 3),
        round(cur_sea + 5.0, 3),
        round(cur_sea - 5.0, 3),
    ]
    assert any(
        (atomic_write(script, edit_tunable(orig_src, "SEA_LEVEL", cand)[0]) or True)
        and (
            parse_pty_tiles(script, 0, 120, 40)[0] != base_tiles
            or parse_pty_tiles(script, 0, 260, 136)[0] != base_tiles_big
        )
        for cand in sea_cands
    ), "SEA_LEVEL perturbation did not reshape archipelago map"

    _, cur_isle = edit_tunable(orig_src, "ISLE_SIZE", 8)
    isle_cands = [max(2, int(round(cur_isle * 2)) + 3), int(round(cur_isle)) + 8, max(2, int(cur_isle * 0.4))]
    assert any(
        (atomic_write(script, edit_tunable(orig_src, "ISLE_SIZE", cand)[0]) or True)
        and (
            parse_pty_tiles(script, 0, 120, 40)[0] != base_tiles
            or parse_pty_tiles(script, 0, 260, 136)[0] != base_tiles_big
        )
        for cand in isle_cands
    ), "ISLE_SIZE perturbation did not reshape archipelago morphology"

    slow_idle_src, _ = edit_tunable(orig_src, "IDLE_MS", 60000)
    atomic_write(script, slow_idle_src)
    m_idle, p_idle, _, raw_idle0 = open_pty_session(script, 80, 24)
    assert "LIVE" in latest_frame(raw_idle0).upper()
    time.sleep(0.55)
    extra_idle = drain(m_idle, max_s=0.1, idle_s=0.03)
    os.write(m_idle, b"q")
    p_idle.wait(timeout=3.0)
    os.close(m_idle)
    assert extra_idle == b"", f"IDLE_MS=60000 still fired ambient idle frame early: {strip_ansi(extra_idle)}"

    # 4. Sun Gem BFS collection, HUD progress (0/2 -> 1/2 -> victory), and §3.2 transparent actor bg.
    gem_play_src, _ = edit_tunable(orig_src, "GEM_COUNT", 2)
    gem_play_src, _ = edit_tunable(gem_play_src, "CRAB_COUNT", 1)
    gem_play_src, _ = edit_tunable(gem_play_src, "CRAB_PERIOD", 50)
    gem_play_src, _ = edit_tunable(gem_play_src, "CRAB_NEAR", 1)
    gem_play_src, _ = edit_tunable(gem_play_src, "IDLE_MS", 60000)
    atomic_write(script, gem_play_src)
    init_gt, init_gx, init_gy = parse_pty_tiles(script, 0, 260, 136)
    known_world = {
        (sx - init_gx, sy - init_gy): init_gt[sy][sx]
        for sy in range(len(init_gt))
        for sx in range(len(init_gt[0]))
        if not (sx == init_gx and sy == init_gy)
    }

    mg, pg, vtg, raw_g0 = open_pty_session(script, 80, 24)
    gt_now, gx_c, gy_c = extract_vt_map(vtg)
    g_plain = "\n".join(vtg.plain_lines())
    g_pos, g_won, _ = parse_hud_pos(g_plain)
    assert g_pos == (0, 0) and re.search(r"\b0\s*/\s*2\b", g_plain), g_plain[:240]

    hard_blocked = set()
    walked_styles = set()
    explored = {g_pos}
    bridged_attempts = set()
    transparent_bgs_seen = set()
    opaque_bg_mismatches = []
    saw_1_of_2 = False

    def record_transparent_step(prev_p, prev_bg, frame_now, fx_now, fy_now, cur_p):
        if cur_p is None or cur_p == prev_p:
            return
        if abs(cur_p[0] - prev_p[0]) + abs(cur_p[1] - prev_p[1]) != 1:
            return
        rx = fx_now + prev_p[0] - cur_p[0]
        ry = fy_now + prev_p[1] - cur_p[1]
        if 0 <= ry < len(frame_now) and 0 <= rx < len(frame_now[0]):
            uncovered = frame_now[ry][rx]
            if uncovered not in water_styles and uncovered[:2] not in (gem_sig, crab_sig) and uncovered[2] is not None:
                if prev_bg == uncovered[2]:
                    transparent_bgs_seen.add(uncovered[2])
                else:
                    opaque_bg_mismatches.append((prev_p, uncovered[2], prev_bg))

    for _step in range(450):
        gh, gw = len(gt_now), len(gt_now[0])
        px, py = g_pos
        for sy in range(gh):
            for sx in range(gw):
                if sx == gx_c and sy == gy_c:
                    continue
                known_world[(px + sx - gx_c, py + sy - gy_c)] = gt_now[sy][sx]
        if re.search(r"\b1\s*/\s*2\b", g_plain):
            saw_1_of_2 = True
        if g_won:
            break

        vis_gems = {pt for pt, st in known_world.items() if st[:2] == gem_sig}
        q_nav = deque([(g_pos, [])])
        seen_nav = {g_pos}
        chosen_dir = None
        while q_nav:
            cur, path = q_nav.popleft()
            if path and (cur in vis_gems or (not vis_gems and cur not in explored)):
                chosen_dir = path[0]
                break
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nxt = (cur[0] + dx, cur[1] + dy)
                if nxt in seen_nav or nxt in hard_blocked:
                    continue
                st = known_world.get(nxt)
                if st is not None and (st in water_styles or st[:2] == crab_sig):
                    continue
                seen_nav.add(nxt)
                q_nav.append((nxt, [*path, (dx, dy)]))
        if chosen_dir is None:
            # Fallback if a Sun Gem lies across a 1-3 cell bridgeable water channel: push a nearby candidate crate into water.
            def _walk_sec4(start_p, goal_p, avoid_p):
                qw = deque([(start_p, [])])
                sw = {start_p}
                while qw:
                    cp, cpath = qw.popleft()
                    if cp == goal_p:
                        return cpath
                    if len(cpath) >= 80:
                        continue
                    for ddx, ddy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        np = (cp[0] + ddx, cp[1] + ddy)
                        if np in sw or np in avoid_p or np in hard_blocked:
                            continue
                        nst = known_world.get(np)
                        if nst is None or nst in water_styles or nst[:2] == crab_sig:
                            continue
                        if np not in explored and nst not in walked_styles and np != goal_p:
                            continue
                        sw.add(np)
                        qw.append((np, [*cpath, (ddx, ddy)]))
                return None

            bridge_cands = sorted(
                [
                    pt for pt, st in known_world.items()
                    if pt != g_pos and st not in water_styles and st not in walked_styles
                    and st[:2] not in (gem_sig, crab_sig)
                    and any((pt[0] + ax, pt[1] + ay) in explored for ax, ay in ((1, 0), (-1, 0), (0, 1), (0, -1)))
                ],
                key=lambda pt: abs(pt[0] - g_pos[0]) + abs(pt[1] - g_pos[1]),
            )
            pushed_bridge = False
            for ck in bridge_cands[:16]:
                q_br = deque([(g_pos, ck, [])])
                s_br = {ck}
                plan_br = None
                fallback_br = None
                while q_br and plan_br is None:
                    cp, cur_k, bmoves = q_br.popleft()
                    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        if (ck, cur_k, (dx, dy)) in bridged_attempts:
                            continue
                        adj = (cur_k[0] - dx, cur_k[1] - dy)
                        nxt_k = (cur_k[0] + dx, cur_k[1] + dy)
                        adj_st = known_world.get(adj)
                        if adj_st in water_styles or (adj_st is not None and adj_st[:2] == crab_sig) or adj in hard_blocked:
                            continue
                        wleg = _walk_sec4(cp, adj, {cur_k})
                        if wleg is None:
                            continue
                        nk_st = known_world.get(nxt_k)
                        if nk_st in water_styles:
                            cand_seq = (cur_k, (dx, dy), [*bmoves, *wleg, (dx, dy)])
                            crosses = any(
                                known_world.get((nxt_k[0] + k * dx, nxt_k[1] + k * dy)) not in water_styles
                                and (nxt_k[0] + k * dx, nxt_k[1] + k * dy) in known_world
                                for k in (1, 2, 3)
                            )
                            if crosses:
                                plan_br = cand_seq
                                break
                            if fallback_br is None:
                                fallback_br = cand_seq
                        elif nk_st is not None and nk_st[:2] != crab_sig and nxt_k not in hard_blocked and len(bmoves) < 40 and nxt_k not in s_br:
                            s_br.add(nxt_k)
                            q_br.append((cur_k, nxt_k, [*bmoves, *wleg, (dx, dy)]))
                chosen_br = plan_br or fallback_br
                if chosen_br is None:
                    continue
                tgt_k, tgt_d, seq_br = chosen_br
                bridged_attempts.add((ck, tgt_k, tgt_d))
                ok_br = True
                for bstep in seq_br:
                    pre_p = g_pos
                    pre_bg_b = gt_now[gy_c][gx_c][2]
                    gt_now, gx_c, gy_c, g_plain, nxt_p, g_won, _, _ = send_and_read(mg, vtg, DIR_KEY[bstep])
                    if nxt_p is None or nxt_p == pre_p:
                        hard_blocked.add((pre_p[0] + bstep[0], pre_p[1] + bstep[1]))
                        ok_br = False
                        break
                    record_transparent_step(pre_p, pre_bg_b, gt_now, gx_c, gy_c, nxt_p)
                    g_pos = nxt_p
                    explored.add(g_pos)
                    known_world.pop(g_pos, None)
                    for sy in range(len(gt_now)):
                        for sx in range(len(gt_now[0])):
                            if not (sx == gx_c and sy == gy_c):
                                known_world[(g_pos[0] + sx - gx_c, g_pos[1] + sy - gy_c)] = gt_now[sy][sx]
                    if re.search(r"\b1\s*/\s*2\b", g_plain):
                        saw_1_of_2 = True
                if ok_br:
                    pushed_bridge = True
                    break
            if pushed_bridge:
                continue
            break
        old_pos = g_pos
        pre_hero_bg = gt_now[gy_c][gx_c][2]
        tgt_st = known_world.get((old_pos[0] + chosen_dir[0], old_pos[1] + chosen_dir[1]))
        gt_now, gx_c, gy_c, g_plain, new_pos, g_won, _, _ = send_and_read(mg, vtg, DIR_KEY[chosen_dir])
        if new_pos is None or new_pos == old_pos:
            hard_blocked.add((old_pos[0] + chosen_dir[0], old_pos[1] + chosen_dir[1]))
        else:
            record_transparent_step(old_pos, pre_hero_bg, gt_now, gx_c, gy_c, new_pos)
            if tgt_st is not None and tgt_st[:2] not in (gem_sig, crab_sig) and tgt_st not in water_styles:
                walked_styles.add(tgt_st)
            g_pos = new_pos
            explored.add(g_pos)
            known_world.pop(g_pos, None)
    os.write(mg, b"q")
    pg.wait(timeout=3.0)
    os.close(mg)
    assert not opaque_bg_mismatches, (
        f"Transparent actor bg (§3.2) violated by opaque hero cell bg: {opaque_bg_mismatches[:4]}"
    )
    assert saw_1_of_2, "HUD never displayed 1/2 mid-progress while collecting 2 Sun Gems"
    assert g_won, f"Failed to reach victory after collecting 2 Sun Gems:\n{g_plain[:300]}"

    # 5. Water block, crate land slide, crate-to-water permanent bridge, and stone/entity push refusal.
    crate_src, _ = edit_tunable(orig_src, "CRAB_COUNT", 1)
    crate_src, _ = edit_tunable(crate_src, "CRAB_PERIOD", 50)
    crate_src, _ = edit_tunable(crate_src, "CRAB_NEAR", 1)
    crate_src, _ = edit_tunable(crate_src, "IDLE_MS", 60000)
    atomic_write(script, crate_src)
    tiles_base, bcx, bcy = parse_pty_tiles(script, 0, 260, 136)
    bh, bw = len(tiles_base), len(tiles_base[0])
    world0 = {(sx - bcx, sy - bcy): tiles_base[sy][sx] for sy in range(bh) for sx in range(bw) if not (sx == bcx and sy == bcy)}
    counts0 = Counter(v[:2] for v in world0.values())
    style_counts0 = Counter(world0.values())
    camp_adj_styles = {
        world0[(dx, dy)]
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
        if (dx, dy) in world0 and style_counts0.get(world0[(dx, dy)], 0) >= 5
        and world0[(dx, dy)] not in water_styles and world0[(dx, dy)][:2] not in (gem_sig, crab_sig)
    }
    blocked_styles = set()
    verified_walk_styles = (
        {st for st in walked_styles if style_counts0.get(st, 0) >= 5 and st[:2] not in (gem_sig, crab_sig)}
        | camp_adj_styles
    )
    freq_walk_styles = (
        verified_walk_styles
        | {
            st for st, cnt in style_counts0.items()
            if st not in water_styles and st[:2] not in (gem_sig, crab_sig) and cnt >= 15
        }
    )
    hard_walls = set()
    crates0_set = set()

    mc, pc, vtc, _ = open_pty_session(script, 80, 24)
    plain_c = "\n".join(vtc.plain_lines())

    def reset_c():
        t_r, cx_r, cy_r, p_r, pos_r, _, log_r, _ = send_and_read(mc, vtc, b"r")
        return t_r, cx_r, cy_r, p_r, (0, 0) if pos_r is None else pos_r, log_r

    def bfs_walk_on(world_map, active_crates, start_pos, is_goal, avoid_cells, step_limit=160):
        q_w = deque([(start_pos, [])])
        seen_w = {start_pos}
        while q_w:
            cur, path = q_w.popleft()
            if is_goal(cur):
                return path
            if len(path) >= step_limit:
                continue
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx, ny = cur[0] + dx, cur[1] + dy
                nxt = (nx, ny)
                if nxt in seen_w or nxt in avoid_cells or nxt in hard_walls:
                    continue
                st = world_map.get(nxt)
                if st is None or st in water_styles or st[:2] == crab_sig:
                    continue
                if nxt != (0, 0) and nxt not in active_crates and st not in freq_walk_styles and not is_goal(nxt):
                    continue
                seen_w.add(nxt)
                q_w.append((nxt, [*path, (dx, dy)]))
        return None

    def mark_blocked_wall(wpt, world_map):
        hard_walls.add(wpt)
        wst = world_map.get(wpt)
        if wst is not None and wst not in verified_walk_styles:
            blocked_styles.add(wst)
            if counts0.get(wst[:2], 0) > 12:
                freq_walk_styles.discard(wst)

    def walk_path_live(cur_pos, path, world_map):
        tiles_r, cx_r, cy_r, plain_r, pos_r, log_r = None, bcx, bcy, plain_c, cur_pos, []
        for dx, dy in path:
            tiles_r, cx_r, cy_r, plain_r, next_pos, _, log_r, _ = send_and_read(mc, vtc, DIR_KEY[(dx, dy)])
            if next_pos is None or next_pos == cur_pos:
                mark_blocked_wall((cur_pos[0] + dx, cur_pos[1] + dy), world_map)
                return False, cur_pos, tiles_r, cx_r, cy_r, plain_r, log_r
            cur_pos = next_pos
        return True, cur_pos, tiles_r, cx_r, cy_r, plain_r, log_r

    # 5a. Direct water entry blocked.
    water_verified = False
    for _attempt in range(8):
        water_adj_path = None
        water_step_dir = None
        q_wb = deque([((0, 0), [])])
        seen_wb = {(0, 0)}
        while q_wb and water_step_dir is None:
            cur, path = q_wb.popleft()
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nxt = (cur[0] + dx, cur[1] + dy)
                st = world0.get(nxt)
                if st in water_styles:
                    water_adj_path, water_step_dir = path, (dx, dy)
                    break
                if (
                    nxt not in seen_wb and nxt not in hard_walls
                    and st is not None and st in freq_walk_styles and st[:2] != crab_sig and len(path) < 120
                ):
                    seen_wb.add(nxt)
                    q_wb.append((nxt, [*path, (dx, dy)]))
        assert water_step_dir is not None, "No walkable path found from camp to any water edge"
        ok_w, pos_w, *_ = walk_path_live((0, 0), water_adj_path, world0)
        if not ok_w:
            reset_c()
            continue
        _, _, _, _, pos_after_water, _, _, _ = send_and_read(mc, vtc, DIR_KEY[water_step_dir])
        assert pos_after_water == pos_w, f"Player walked onto unbridged water! {pos_w} -> {pos_after_water}"
        reset_c()
        water_verified = True
        break
    assert water_verified, "Could not reach exposed coastal water tile cleanly"

    # 5b. Discover crate_sig black-box among non-water non-gem non-crab interior tiles (stratified by signature).
    raw_cands = sorted(
        [
            pt for pt, st in world0.items()
            if st not in water_styles and st not in freq_walk_styles and st not in blocked_styles
            and st[:2] not in (gem_sig, crab_sig) and abs(pt[0]) + abs(pt[1]) <= 130
        ],
        key=lambda pt: abs(pt[0]) + abs(pt[1]),
    )
    by_sig = {}
    for pt in raw_cands:
        by_sig.setdefault(world0[pt][:2], []).append(pt)
    candidates = []
    seen_cands = set()
    for round_i in range(6):
        for sig in sorted(by_sig, key=lambda sg: abs(by_sig[sg][0][0]) + abs(by_sig[sg][0][1])):
            if round_i < len(by_sig[sig]):
                cp_pt = by_sig[sig][round_i]
                candidates.append(cp_pt)
                seen_cands.add(cp_pt)
    for pt in raw_cands:
        if pt not in seen_cands:
            candidates.append(pt)

    def tile_at_world(frame, fx, fy, cur_pos, target_pt):
        if frame is None or cur_pos is None:
            return None
        tx = fx + target_pt[0] - cur_pos[0]
        ty = fy + target_pt[1] - cur_pos[1]
        if 0 <= ty < len(frame) and 0 <= tx < len(frame[0]):
            return frame[ty][tx]
        return None

    crate_sig = None
    crate_push_advances_player = True
    for cand in candidates[:24]:
        if world0[cand] in blocked_styles:
            continue
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            adj = (cand[0] - dx, cand[1] - dy)
            behind = (cand[0] + dx, cand[1] + dy)
            if behind not in world0 or adj in water_styles or adj in hard_walls:
                continue
            avoid_pts = {pt for pt in candidates if pt != cand}
            for attempt in range(4):
                p_reach = bfs_walk_on(world0, crates0_set, (0, 0), lambda p, target=adj: p == target, avoid_pts, step_limit=160)
                if p_reach is None:
                    break
                ok_reach, reached_pos, *_ = walk_path_live((0, 0), p_reach, world0)
                if ok_reach:
                    t_b, cx_b, cy_b, _, pos_after, _, _, _ = send_and_read(mc, vtc, DIR_KEY[(dx, dy)])
                    b_tile = tile_at_world(t_b, cx_b, cy_b, pos_after or adj, behind)
                    if pos_after == cand and b_tile is not None:
                        if b_tile[:2] == world0[cand][:2] or (world0[behind] in water_styles and b_tile not in water_styles):
                            crate_sig = world0[cand][:2]
                            crate_push_advances_player = True
                    elif pos_after == adj and b_tile is not None:
                        cand_now = tile_at_world(t_b, cx_b, cy_b, adj, cand)
                        if cand_now is not None and cand_now[:2] != world0[cand][:2]:
                            if b_tile[:2] == world0[cand][:2] or (world0[behind] in water_styles and b_tile not in water_styles):
                                crate_sig = world0[cand][:2]
                                crate_push_advances_player = False
                    reset_c()
                    break
                reset_c()
            if crate_sig is not None:
                break
        if crate_sig is not None:
            break
    assert crate_sig is not None, "Could not discover pushable crate sprite black-box on world.lua"

    camp_only_styles = (
        {
            world0[pt]
            for pt in camp_clearing
            if pt in world0 and style_counts0.get(world0[pt], 0) <= 25
        }
        if camp_bg is not None and 1 <= camp_bg_count <= 25
        else set()
    )
    land_strata_styles = {
        st
        for st in world0.values()
        if st not in water_styles
        and st[:2] not in (crate_sig, gem_sig, crab_sig)
        and st not in camp_only_styles
    }
    assert len(land_strata_styles) >= 3, (
        f"Expected >= 3 distinct non-camp land terrain strata (sand/grass/stone) excluding entities, got {len(land_strata_styles)}"
    )

    crates0 = sorted(pt for pt, st in world0.items() if st[:2] == crate_sig)
    crates0_set = set(crates0)
    gems0 = {pt for pt, st in world0.items() if st[:2] == gem_sig}
    crabs5_0 = {pt for pt, st in world0.items() if st[:2] == crab_sig}

    def scan_prelude_frame(live_world, frame, fx, fy, cur_p):
        newly_walkable = set()
        for sy in range(len(frame)):
            for sx in range(len(frame[0])):
                if sx == fx and sy == fy:
                    continue
                wpt = (cur_p[0] + sx - fx, cur_p[1] + sy - fy)
                old_st = live_world.get(wpt)
                new_st = frame[sy][sx]
                if old_st in water_styles and new_st not in water_styles and new_st[:2] not in (crate_sig, gem_sig, crab_sig):
                    newly_walkable.add(new_st)
                live_world[wpt] = new_st
        return newly_walkable

    def replay_prelude(prelude_seq):
        t_cur, cx_r, cy_r, plain_r, cur_p, _ = reset_c()
        live_world = dict(world0)
        for dstep in prelude_seq:
            ahead = (cur_p[0] + dstep[0], cur_p[1] + dstep[1])
            ahead_before = tile_at_world(t_cur, cx_r, cy_r, cur_p, ahead)
            t_cur, cx_r, cy_r, plain_r, nxt_p, _, _, _ = send_and_read(mc, vtc, DIR_KEY[dstep])
            if nxt_p is None:
                raise AssertionError(f"Prelude step {dstep} lost HUD pose at {cur_p}")
            if nxt_p == cur_p:
                ahead_after = tile_at_world(t_cur, cx_r, cy_r, nxt_p, ahead)
                shoved = (
                    not crate_push_advances_player
                    and ahead_before is not None
                    and ahead_before[:2] == crate_sig
                    and ahead_after is not None
                    and ahead_after[:2] != crate_sig
                )
                assert shoved, f"Prelude step {dstep} unexpectedly blocked at {cur_p}"
            cur_p = nxt_p
        newly_walkable = scan_prelude_frame(live_world, t_cur, cx_r, cy_r, cur_p)
        if cur_p in live_world and live_world[cur_p][:2] not in (crate_sig, gem_sig, crab_sig) and live_world[cur_p] not in water_styles:
            newly_walkable.add(live_world[cur_p])
        if newly_walkable:
            verified_walk_styles.update(newly_walkable)
            freq_walk_styles.update(newly_walkable)
        live_crates = sorted(pt for pt, st in live_world.items() if st[:2] == crate_sig)
        live_gems = {pt for pt, st in live_world.items() if st[:2] == gem_sig}
        live_crabs = {pt for pt, st in live_world.items() if st[:2] == crab_sig}
        return live_world, live_crates, live_gems, live_crabs, cur_p, t_cur, cx_r, cy_r, plain_r

    def run_crate_task(goal_kind, prelude_seq=(), require=True):
        cur_world, cur_crates, cur_gems, cur_crabs, start_p, start_tiles, start_cx, start_cy, start_plain = replay_prelude(prelude_seq)
        for _retry in range(10):
            non_goal_crates_base = set(cur_crates)
            cur_crates_set = set(cur_crates)
            q_s = deque()
            seen_s = set()
            for kpos in cur_crates:
                q_s.append((kpos, start_p, kpos, 0, []))
                seen_s.add((kpos, start_p, kpos))
            found_plan = None
            known_terrain_refuse = None
            terrain_refuse = None
            entity_refuse = None
            while q_s and found_plan is None:
                k_orig, p_cur, k_cur, pushes, moves = q_s.popleft()
                other_k = non_goal_crates_base - {k_orig}
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    adj = (k_cur[0] - dx, k_cur[1] - dy)
                    bk = (k_cur[0] + dx, k_cur[1] + dy)
                    if bk not in cur_world:
                        continue
                    w_leg = bfs_walk_on(
                        cur_world,
                        cur_crates_set,
                        p_cur,
                        lambda p, target=adj: p == target,
                        other_k | {k_cur} | cur_gems | cur_crabs,
                        step_limit=(160 if pushes == 0 else 12),
                    )
                    if w_leg is None:
                        continue
                    b_st = cur_world[bk]
                    bk_walk = (bk in cur_crates_set and bk not in other_k) or (b_st in freq_walk_styles)
                    bk_ver_walk = (bk in cur_crates_set and bk not in other_k) or (b_st in verified_walk_styles)
                    if goal_kind == "refuse":
                        is_obs = (
                            (bk in other_k) or (bk in cur_gems) or (bk in cur_crabs) or (bk in hard_walls)
                            or (b_st not in water_styles and not bk_ver_walk)
                        )
                    else:
                        is_obs = (
                            (bk in other_k) or (bk in cur_gems) or (bk in cur_crabs) or (bk in hard_walls)
                            or (b_st not in water_styles and not bk_walk)
                        )
                    if goal_kind == "bridge" and b_st in water_styles:
                        found_plan = ("bridge", [*moves, *w_leg, (dx, dy)], k_cur, bk, (dx, dy))
                        break
                    if goal_kind == "slide" and not is_obs and b_st not in water_styles and bk_walk:
                        found_plan = ("slide", [*moves, *w_leg, (dx, dy)], k_cur, bk, (dx, dy))
                        break
                    if goal_kind == "refuse" and is_obs and b_st not in water_styles:
                        cand_ref = ("refuse", [*moves, *w_leg, (dx, dy)], k_cur, bk, (dx, dy))
                        is_ent = (bk in other_k) or (bk in cur_gems) or (bk in cur_crabs)
                        if not is_ent:
                            if bk in hard_walls or b_st in blocked_styles:
                                if known_terrain_refuse is None:
                                    known_terrain_refuse = cand_ref
                                    found_plan = cand_ref
                                    break
                            elif terrain_refuse is None:
                                terrain_refuse = cand_ref
                        elif entity_refuse is None:
                            entity_refuse = cand_ref
                    if not is_obs and b_st not in water_styles and bk_walk and pushes < 10:
                        state_key = (k_orig, bk, k_cur)
                        if state_key not in seen_s:
                            seen_s.add(state_key)
                            push_steps = [(dx, dy)] if crate_push_advances_player else [(dx, dy), (dx, dy)]
                            q_s.append((k_orig, k_cur, bk, pushes + 1, [*moves, *w_leg, *push_steps]))
            if goal_kind == "refuse" and found_plan is None:
                found_plan = known_terrain_refuse or terrain_refuse or entity_refuse
            if found_plan is None:
                if not require:
                    return None
                raise AssertionError(f"No reachable {goal_kind} plan found over home island")
            _, seq, k_at, b_target, _ = found_plan
            cur_p = start_p
            t_prev, cx_prev, cy_prev = start_tiles, start_cx, start_cy
            plain_r = start_plain
            aborted = False
            for dstep in seq[:-1]:
                ahead = (cur_p[0] + dstep[0], cur_p[1] + dstep[1])
                ahead_before = tile_at_world(t_prev, cx_prev, cy_prev, cur_p, ahead)
                t_prev, cx_prev, cy_prev, plain_r, nxt_p, _, _, _ = send_and_read(mc, vtc, DIR_KEY[dstep])
                if nxt_p is None:
                    mark_blocked_wall(ahead, cur_world)
                    aborted = True
                    break
                if nxt_p == cur_p:
                    ahead_after = tile_at_world(t_prev, cx_prev, cy_prev, nxt_p, ahead)
                    shoved = (
                        not crate_push_advances_player
                        and ahead_before is not None
                        and ahead_before[:2] == crate_sig
                        and ahead_after is not None
                        and ahead_after[:2] != crate_sig
                    )
                    if not shoved:
                        mark_blocked_wall(ahead, cur_world)
                        aborted = True
                        break
                cur_p = nxt_p
            if aborted:
                cur_world, cur_crates, cur_gems, cur_crabs, start_p, start_tiles, start_cx, start_cy, start_plain = replay_prelude(prelude_seq)
                continue
            last_d = seq[-1]
            t_end, cx_e, cy_e, plain_e, pos_end, _, log_after, _ = send_and_read(mc, vtc, DIR_KEY[last_d])
            if goal_kind == "slide":
                assert pos_end is not None, "Missing HUD position after crate land slide"
                if crate_push_advances_player:
                    assert pos_end == k_at, f"Crate land slide failed to advance player to {k_at}, got {pos_end}"
                else:
                    assert pos_end == cur_p, f"In-place crate slide moved player unexpectedly: {cur_p} -> {pos_end}"
                    k_after = tile_at_world(t_end, cx_e, cy_e, pos_end, k_at)
                    assert k_after is None or k_after[:2] != crate_sig, f"Crate remained at {k_at} after in-place slide"
                dest_tile = tile_at_world(t_end, cx_e, cy_e, pos_end, b_target)
                assert dest_tile is not None and dest_tile[:2] == crate_sig, "Crate did not land at target land tile"
                return tuple(seq)
            if goal_kind == "bridge":
                assert pos_end is not None, "Missing HUD position after crate water bridge"
                if crate_push_advances_player:
                    assert pos_end == k_at, f"Crate water push failed to advance player to {k_at}, got {pos_end}"
                else:
                    assert pos_end == cur_p, f"In-place crate bridge moved player unexpectedly: {cur_p} -> {pos_end}"
                    k_after = tile_at_world(t_end, cx_e, cy_e, pos_end, k_at)
                    assert k_after is None or k_after[:2] != crate_sig, f"Crate remained at {k_at} after water bridge push"
                bridge_tile = tile_at_world(t_end, cx_e, cy_e, pos_end, b_target)
                assert bridge_tile is not None and bridge_tile not in water_styles, "Water tile did not turn into non-water bridge"
                verified_walk_styles.add(bridge_tile)
                freq_walk_styles.add(bridge_tile)
                if pos_end != k_at:
                    _, _, _, _, step_k, _, _, _ = send_and_read(mc, vtc, DIR_KEY[last_d])
                    assert step_k == k_at, f"Player could not step onto vacated crate tile {k_at}, got {step_k}"
                t_b1, cx_b1, cy_b1, _, on_b1, _, _, _ = send_and_read(mc, vtc, DIR_KEY[last_d])
                assert on_b1 == b_target, f"Player could not walk onto bridged water {b_target}, got {on_b1}"
                if bridge_tile[2] is not None:
                    if t_b1[cy_b1][cx_b1][2] == bridge_tile[2]:
                        transparent_bgs_seen.add(bridge_tile[2])
                    else:
                        opaque_bg_mismatches.append((b_target, bridge_tile[2], t_b1[cy_b1][cx_b1][2]))
                _, _, _, _, off_b, _, _, _ = send_and_read(mc, vtc, DIR_KEY[(-last_d[0], -last_d[1])])
                assert off_b == k_at
                _, _, _, _, on_b2, _, _, _ = send_and_read(mc, vtc, DIR_KEY[last_d])
                assert on_b2 == b_target, "Bridge did not remain permanently walkable on second crossing"
                return tuple(seq)
            if goal_kind == "refuse":
                k_tile_after = tile_at_world(t_end, cx_e, cy_e, pos_end or cur_p, k_at)
                if pos_end != cur_p or (k_tile_after is not None and k_tile_after[:2] != crate_sig):
                    verified_walk_styles.add(cur_world[b_target])
                    freq_walk_styles.add(cur_world[b_target])
                    cur_world, cur_crates, cur_gems, cur_crabs, start_p, start_tiles, start_cx, start_cy, start_plain = replay_prelude(prelude_seq)
                    continue
                if b_target not in cur_crates_set and b_target not in cur_gems and b_target not in cur_crabs:
                    mark_blocked_wall(b_target, cur_world)
                assert hud_non_numeric_lines(plain_e) != hud_non_numeric_lines(plain_r), (
                    f"Stone/entity crate push refusal emitted no HUD/log feedback:\nbefore={hud_non_numeric_lines(plain_r)}\nafter={hud_non_numeric_lines(plain_e)}"
                )
                return tuple(seq)
        raise AssertionError(f"Failed crate task {goal_kind} after retries")

    direct_slide_seq = run_crate_task("slide", require=False)
    bridge_seq = run_crate_task("bridge", require=True)
    assert not opaque_bg_mismatches, (
        f"Transparent actor bg (§3.2) violated on bridge tile: {opaque_bg_mismatches[:4]}"
    )
    assert len(transparent_bgs_seen) >= 2, (
        f"Expected hero transparent actor bg (§3.2) across >= 2 terrain strata, saw {len(transparent_bgs_seen)}"
    )
    if direct_slide_seq is None:
        run_crate_task("slide", prelude_seq=bridge_seq, require=True)
    run_crate_task("refuse", require=True)
    os.write(mc, b"q")
    pc.wait(timeout=3.0)
    os.close(mc)

    # 5c. Reef Crab active pursuit within CRAB_NEAR and collision bounce back to camp (0, 0).
    _, orig_gems_f = edit_tunable(orig_src, "GEM_COUNT", 5)
    safe_gems = max(5, int(round(orig_gems_f)))
    _, orig_near_f = edit_tunable(orig_src, "CRAB_NEAR", 8)
    target_near = max(8, int(round(orig_near_f)))
    bounce_src, _ = edit_tunable(orig_src, "GEM_COUNT", safe_gems)
    bounce_src, _ = edit_tunable(bounce_src, "CRAB_COUNT", 12)
    bounce_src, _ = edit_tunable(bounce_src, "CRAB_NEAR", target_near)
    bounce_src, _ = edit_tunable(bounce_src, "IDLE_MS", 60000)
    atomic_write(script, bounce_src)
    bt0, bx0, by0 = parse_pty_tiles(script, 0, 260, 136)
    b_known = {
        (sx - bx0, sy - by0): bt0[sy][sx]
        for sy in range(len(bt0)) for sx in range(len(bt0[0]))
        if not (sx == bx0 and sy == by0)
    }

    mb, pb, vtb, _ = open_pty_session(script, 120, 40)
    bt, bcx, bcy = extract_vt_map(vtb)
    b_plain = "\n".join(vtb.plain_lines())
    b_pos, _, _ = parse_hud_pos(b_plain)
    b_pos = b_pos or (0, 0)
    pursuit_verified = False
    bounced = False
    b_blocked = set()
    b_blocked_styles = set(blocked_styles)
    waited_states = set()
    bounced_spots = set()
    b_bridged = set()
    b_explored = {b_pos}
    b_walked = set(verified_walk_styles)
    for _ in range(250):
        bh_b, bw_b = len(bt), len(bt[0])
        for sy in range(bh_b):
            for sx in range(bw_b):
                if not (sx == bcx and sy == bcy):
                    b_known[(b_pos[0] + sx - bcx, b_pos[1] + sy - bcy)] = bt[sy][sx]
        live_crabs = sorted(
            (b_pos[0] + sx - bcx, b_pos[1] + sy - bcy)
            for sy in range(bh_b) for sx in range(bw_b)
            if bt[sy][sx][:2] == crab_sig and not (sx == bcx and sy == bcy)
        )
        if live_crabs and not pursuit_verified and max(abs(b_pos[0]), abs(b_pos[1])) >= 3:
            nearest_crab = min(live_crabs, key=lambda pt: abs(pt[0] - b_pos[0]) + abs(pt[1] - b_pos[1]))
            d_before = abs(nearest_crab[0] - b_pos[0]) + abs(nearest_crab[1] - b_pos[1])
            wait_key = (b_pos, nearest_crab)
            if 1 <= d_before <= min(target_near, 6) and wait_key not in waited_states:
                waited_states.add(wait_key)
                w_bounced = False
                for _w in range(crab_period):
                    prev_plain_w = b_plain
                    bt, bcx, bcy, b_plain, new_w, _, _, _ = send_and_read(mb, vtb, b".")
                    if (abs(b_pos[0]) + abs(b_pos[1])) >= 2 and new_w == (0, 0) and b_plain != prev_plain_w:
                        pursuit_verified = True
                        bounced = True
                        w_bounced = True
                        b_pos = new_w
                        break
                if w_bounced:
                    break
                live_after = [
                    (b_pos[0] + sx - bcx, b_pos[1] + sy - bcy)
                    for sy in range(len(bt)) for sx in range(len(bt[0]))
                    if bt[sy][sx][:2] == crab_sig and not (sx == bcx and sy == bcy)
                ]
                if live_after:
                    d_after = min(abs(kx - b_pos[0]) + abs(ky - b_pos[1]) for kx, ky in live_after)
                    if d_after < d_before:
                        pursuit_verified = True
                        continue
        raw_targets = set(live_crabs) if live_crabs else {
            pt for pt, st in b_known.items() if st[:2] == crab_sig
        }
        live_crabs_set = set(live_crabs)
        filtered_targets = {pt for pt in raw_targets if pt not in bounced_spots}
        if not pursuit_verified:
            far_targets = {pt for pt in (filtered_targets or raw_targets) if max(abs(pt[0]), abs(pt[1])) >= 4}
            targets = far_targets or filtered_targets or raw_targets
        else:
            targets = filtered_targets or raw_targets
        if not targets:
            break
        q_cb = deque([(b_pos, [])])
        seen_cb = {b_pos}
        cdir = None
        while q_cb:
            cur, path = q_cb.popleft()
            if path and cur in targets:
                cdir = path[0]
                break
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nxt = (cur[0] + dx, cur[1] + dy)
                if nxt in seen_cb or nxt in b_blocked:
                    continue
                if nxt not in targets and (nxt in live_crabs_set or (not pursuit_verified and nxt in bounced_spots)):
                    continue
                st = b_known.get(nxt)
                if st is None:
                    continue
                if st in water_styles and nxt not in targets:
                    continue
                if (st[:2] in (crate_sig, gem_sig) or st in b_blocked_styles) and nxt not in targets:
                    continue
                seen_cb.add(nxt)
                q_cb.append((nxt, [*path, (dx, dy)]))
        if cdir is None:
            # Bridge across a 1-3 tile channel if remaining crabs inhabit outer islands.
            def _b_walk(sp, gp, av):
                qb = deque([(sp, [])])
                sb = {sp}
                while qb:
                    cp, cpth = qb.popleft()
                    if cp == gp:
                        return cpth
                    if len(cpth) >= 80:
                        continue
                    for ddx, ddy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        np = (cp[0] + ddx, cp[1] + ddy)
                        if np in sb or np in av or np in b_blocked:
                            continue
                        nst = b_known.get(np)
                        if nst is None or nst in water_styles or nst[:2] in (crate_sig, crab_sig, gem_sig) or nst in b_blocked_styles:
                            continue
                        sb.add(np)
                        qb.append((np, [*cpth, (ddx, ddy)]))
                return None

            b_cands = sorted(
                [pt for pt, st in b_known.items() if st[:2] == crate_sig],
                key=lambda pt: abs(pt[0] - b_pos[0]) + abs(pt[1] - b_pos[1]),
            )
            pushed_b = False
            for ck in b_cands[:12]:
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    if (ck, (dx, dy)) in b_bridged:
                        continue
                    adj = (ck[0] - dx, ck[1] - dy)
                    nxt_k = (ck[0] + dx, ck[1] + dy)
                    if b_known.get(nxt_k) not in water_styles or adj in b_blocked or b_known.get(adj) in water_styles:
                        continue
                    wleg = _b_walk(b_pos, adj, {ck})
                    if wleg is None:
                        continue
                    b_bridged.add((ck, (dx, dy)))
                    ok_push = True
                    for bstep in [*wleg, (dx, dy)]:
                        pre_b = b_pos
                        bt, bcx, bcy, b_plain, nxt_p, _, _, _ = send_and_read(mb, vtb, DIR_KEY[bstep])
                        if nxt_p is None or nxt_p == pre_b:
                            b_blocked.add((pre_b[0] + bstep[0], pre_b[1] + bstep[1]))
                            ok_push = False
                            break
                        b_pos = nxt_p
                        b_explored.add(b_pos)
                        b_known.pop(b_pos, None)
                    if ok_push:
                        pushed_b = True
                        break
                if pushed_b:
                    break
            if pushed_b:
                continue
            break
        prev_b = b_pos
        prev_plain_b = b_plain
        bt, bcx, bcy, b_plain, new_b, _, _, _ = send_and_read(mb, vtb, DIR_KEY[cdir])
        if new_b is None or new_b == prev_b:
            bwpt = (prev_b[0] + cdir[0], prev_b[1] + cdir[1])
            b_blocked.add(bwpt)
            bwst = b_known.get(bwpt)
            if bwst is not None and bwst not in water_styles and bwst[:2] != crab_sig and bwst not in b_walked:
                b_blocked_styles.add(bwst)
            continue
        b_pos = new_b
        b_explored.add(b_pos)
        if (abs(prev_b[0]) + abs(prev_b[1])) >= 2 and new_b == (0, 0) and b_plain != prev_plain_b:
            bounced = True
            bounced_spots.add((prev_b[0] + cdir[0], prev_b[1] + cdir[1]))
            if pursuit_verified:
                break
    os.write(mb, b"q")
    pb.wait(timeout=3.0)
    os.close(mb)
    assert pursuit_verified, "Reef Crabs did not actively pursue within CRAB_NEAR when player approached"
    assert bounced, "Failed to observe Reef Crab collision bounce back to camp (0, 0)"

    # 6. Interactive PTY lifecycle: hybrid idle clock, r/R reset/reroll, syntax+runtime reload with frozen frame, Esc, .last_good unlink.
    atomic_write(script, orig_src)
    last_good = script + ".last_good"
    with open(last_good, "w", encoding="utf-8") as fh:
        fh.write("-- stale last_good backup sentinel\n")
    assert os.path.exists(last_good)

    m, s = pty.openpty()
    fcntl.ioctl(s, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
    attrs = termios.tcgetattr(s)
    attrs[3] |= termios.ICANON | termios.ECHO
    termios.tcsetattr(s, termios.TCSANOW, attrs)
    proc = subprocess.Popen(
        [bin_path, script],
        stdin=s, stdout=s, stderr=s, close_fds=True, start_new_session=True,
    )
    os.close(s)

    vt6 = VTScreen(80, 24)
    def feed_vt6(raw_bytes):
        if raw_bytes:
            vt6.feed(raw_bytes)
        return raw_bytes

    def vt6_plain():
        return "\n".join(vt6.plain_lines())

    raw_early = feed_vt6(drain(m, max_s=0.8))
    if "LIVE" not in vt6_plain().upper():
        for _ in range(15):
            time.sleep(0.05)
            more_e = feed_vt6(drain(m, max_s=0.2))
            raw_early += more_e
            if "LIVE" in vt6_plain().upper():
                break
    assert b"\x1b[?1049h" in raw_early, "Missing alternate screen entry DECSET 1049h"
    early = vt6_plain()
    assert "LIVE" in early.upper() and "hybrid" in early.lower(), early[:300]
    assert parse_hud_pos(early)[0] is not None, early[:300]

    # Hybrid clock fires ambient updates during idle wait without input.
    _, idle_ms_val = edit_tunable(orig_src, "IDLE_MS", 400)
    idle_deadline = time.monotonic() + max(1.25, (idle_ms_val / 1000.0) * 2.2)
    idle_frames = [early]
    while time.monotonic() < idle_deadline:
        time.sleep(0.15)
        chunk = feed_vt6(drain(m, max_s=0.1))
        if chunk:
            idle_frames.append(vt6_plain())
            if len(set(idle_frames)) >= 2:
                break
    assert len(set(idle_frames)) >= 2, "Hybrid idle clock did not update frame while idle"

    def ensure_paused_vt6():
        feed_vt6(drain(m, max_s=0.25, idle_s=0.025))
        if "PAUSED" not in vt6_plain().upper():
            os.write(m, b"P")
            feed_vt6(drain(m, max_s=0.2, idle_s=0.025))
        return vt6_plain()

    # Directional controls, deterministic r reset, and R fresh-seed reroll + r replay under P pause.
    for ch in (b"d", b"s", b"\x1b[C", b"h", b" "):
        os.write(m, ch)
        time.sleep(0.03)
        feed_vt6(drain(m, max_s=0.08))
    assert "PAUSED" in ensure_paused_vt6().upper()
    os.write(m, b"r")
    snap_r1 = snapshot_body(ensure_paused_vt6())
    os.write(m, b"N")
    feed_vt6(drain(m, max_s=0.15))
    os.write(m, b"r")
    snap_r2 = snapshot_body(ensure_paused_vt6())
    assert snap_r2 == snap_r1, "Same-seed reset (r) did not reproduce deterministic initial frame"

    os.write(m, b"R")
    cand_rx = ensure_paused_vt6()
    assert "ERROR" not in cand_rx.upper(), f"Reroll (R) produced an ERROR overlay:\n{cand_rx}"
    snap_reroll = snapshot_body(cand_rx)
    assert snap_reroll != snap_r1, "Reroll (R) did not yield a distinct valid world map on fresh seed"
    os.write(m, b"N")
    feed_vt6(drain(m, max_s=0.15))
    os.write(m, b"r")
    snap_reroll_replay = snapshot_body(ensure_paused_vt6())
    assert snap_reroll_replay == snap_reroll, "Same-seed reset (r) after R did not replay rerolled seed"

    pre_err_rx = vt6_plain()
    if "LIVE" not in pre_err_rx.upper():
        os.write(m, b"P")
        for _ in range(10):
            chunk_p = feed_vt6(drain(m, max_s=0.15))
            if chunk_p:
                pre_err_rx = vt6_plain()
                if "LIVE" in pre_err_rx.upper():
                    break
    assert "LIVE" in pre_err_rx.upper(), f"Failed to resume LIVE via P: {pre_err_rx}"
    pre_cells = [list(row) for row in vt6.buf]
    pre_mrows = map_rows_for_buf(vt6.buf)

    # Syntax-error hot-reload keeps process alive, shows ERROR overlay, and freezes prior valid map cells.
    atomic_write(script, "return { broken syntax !!!\n")
    err_rx = ""
    for _ in range(15):
        time.sleep(0.08)
        chunk_e = feed_vt6(drain(m, max_s=0.2))
        if chunk_e:
            err_rx = vt6_plain()
            if "ERROR" in err_rx.upper():
                break
    assert "ERROR" in err_rx.upper(), f"Expected ERROR overlay on syntax fault:\n{err_rx}"
    assert proc.poll() is None, "Process exited on syntax reload error!"
    err_cells_1 = [list(row) for row in vt6.buf]
    best_cell_match = count_preserved_map_cells(pre_cells, pre_mrows, err_cells_1)
    assert best_cell_match >= 80, (
        f"Expected previous valid world map cells preserved behind ERROR overlay (matched {best_cell_match})"
    )
    time.sleep(0.55)
    feed_vt6(drain(m, max_s=0.1, idle_s=0.03))
    err_cells_2 = [list(row) for row in vt6.buf]
    assert err_cells_2 == err_cells_1, "World state mutated behind active ERROR overlay during idle window"

    # Runtime-error hot-reload keeps process alive, shows ERROR, and dismisses cleanly on Esc.
    runtime_err_src = inject_in_public_funcs(orig_src, 'error("RUNTIME_RELOAD_ERR")')
    atomic_write(script, runtime_err_src)
    rerr_rx = ""
    for _ in range(15):
        time.sleep(0.08)
        feed_vt6(drain(m, max_s=0.2))
        rerr_rx = vt6_plain()
        if "ERROR" in rerr_rx.upper():
            break
    assert "ERROR" in rerr_rx.upper(), f"Expected ERROR overlay on runtime reload fault:\n{rerr_rx}"
    assert proc.poll() is None, "Process exited on runtime reload error!"
    before_esc_plain = rerr_rx
    os.write(m, b"\x1b")
    for _ in range(8):
        time.sleep(0.04)
        feed_vt6(drain(m, max_s=0.1, idle_s=0.03))
        if "LIVE" in vt6_plain().upper() or "PAUSED" in vt6_plain().upper():
            break
    assert proc.poll() is None, "Process exited on Esc dismissal after error!"
    after_esc_plain = vt6_plain()
    assert after_esc_plain != before_esc_plain and (
        "LIVE" in after_esc_plain.upper()
        or "PAUSED" in after_esc_plain.upper()
        or after_esc_plain.upper().count("ERROR") < before_esc_plain.upper().count("ERROR")
    ), f"Esc did not dismiss ERROR overlay:\nbefore={before_esc_plain[:260]}\nafter={after_esc_plain[:260]}"

    def nonlog_text(plain_txt):
        return "\n".join(
            ln for ln in plain_txt.splitlines()
            if not re.search(r"(?i)^\s*(?:log\s*:|>)", ln)
        )

    # Isolated view-only runtime fault preserves prior terrain cells and dismisses cleanly on Esc.
    pre_view_cells = [list(row) for row in vt6.buf]
    pre_view_mrows = map_rows_for_buf(vt6.buf)
    view_err_src, n_view = inject_in_named_func(orig_src, "view", 'error("RUNTIME_VIEW_ERR")')
    if n_view >= 1:
        atomic_write(script, view_err_src)
        verr_rx = ""
        for _ in range(15):
            time.sleep(0.08)
            feed_vt6(drain(m, max_s=0.2))
            verr_rx = vt6_plain()
            if "ERROR" in nonlog_text(verr_rx).upper():
                break
        feed_vt6(drain(m, max_s=0.12, idle_s=0.03))
        verr_rx = vt6_plain()
        assert "ERROR" in nonlog_text(verr_rx).upper(), (
            f"Expected ERROR overlay on view-only reload fault:\n{verr_rx}"
        )
        assert proc.poll() is None, "Process exited on view-only reload error!"
        view_preserved = count_preserved_map_cells(pre_view_cells, pre_view_mrows, [list(row) for row in vt6.buf])
        assert view_preserved >= 80, (
            f"view-only reload fault wiped valid prior map cells (matched {view_preserved})"
        )
        os.write(m, b"\x1b")
        for _ in range(8):
            time.sleep(0.04)
            feed_vt6(drain(m, max_s=0.1, idle_s=0.03))
            cur_nv = nonlog_text(vt6_plain()).upper()
            if ("LIVE" in cur_nv or "PAUSED" in cur_nv) and "ERROR" not in cur_nv:
                break
        assert proc.poll() is None, "Process exited on Esc after view-only reload fault!"
        after_view_esc = vt6_plain()
        after_view_nv = nonlog_text(after_view_esc).upper()
        assert "ERROR" not in after_view_nv and ("LIVE" in after_view_nv or "PAUSED" in after_view_nv), (
            f"view-only reload fault corrupted active world after Esc:\n{after_view_esc[:260]}"
        )

    # Isolated post-reload step (t >= 1) runtime fault isolates cleanly after t=0 init and view succeed.
    step_err_base, _ = edit_tunable(orig_src, "IDLE_MS", 2500)
    step_armed_src, n_step_arm = inject_in_named_func(step_err_base, "view", 'print("STEP_RELOAD_ARMED")')
    step_err_src, n_step = inject_in_named_func(step_armed_src, "step", 'error("RUNTIME_STEP_ERR")')
    if n_step_arm >= 1 and n_step >= 1:
        atomic_write(script, step_err_src)
        armed_step = False
        for _ in range(20):
            time.sleep(0.08)
            feed_vt6(drain(m, max_s=0.2))
            cur_pl = vt6_plain()
            cur_nv = nonlog_text(cur_pl).upper()
            if "STEP_RELOAD_ARMED" in cur_pl and "LIVE" in cur_nv and "ERROR" not in cur_nv:
                armed_step = True
                break
        if not armed_step:
            os.write(m, b"P")
            feed_vt6(drain(m, max_s=0.15))
            os.write(m, b"P")
            feed_vt6(drain(m, max_s=0.2))
        assert "STEP_RELOAD_ARMED" in vt6_plain() and "ERROR" not in nonlog_text(vt6_plain()).upper(), (
            f"Clean step-fault probe world did not arm cleanly at t=0:\n{vt6_plain()[:300]}"
        )
        pre_step_cells = [list(row) for row in vt6.buf]
        pre_step_mrows = map_rows_for_buf(vt6.buf)
        os.write(m, b".")
        serr_rx = ""
        for _ in range(15):
            time.sleep(0.06)
            feed_vt6(drain(m, max_s=0.15))
            serr_rx = vt6_plain()
            if "ERROR" in nonlog_text(serr_rx).upper():
                break
        assert "ERROR" in nonlog_text(serr_rx).upper(), (
            f"Expected ERROR overlay on post-reload step runtime fault:\n{serr_rx}"
        )
        assert proc.poll() is None, "Process exited on step runtime fault!"
        step_preserved = count_preserved_map_cells(pre_step_cells, pre_step_mrows, [list(row) for row in vt6.buf])
        assert step_preserved >= 80, (
            f"step runtime fault failed to preserve map cells (matched {step_preserved})"
        )
        os.write(m, b"\x1b")
        for _ in range(8):
            time.sleep(0.04)
            feed_vt6(drain(m, max_s=0.1, idle_s=0.03))
            cur_nv = nonlog_text(vt6_plain()).upper()
            if ("LIVE" in cur_nv or "PAUSED" in cur_nv) and "ERROR" not in cur_nv:
                break
        assert proc.poll() is None

    # Clean valid reload recovers LIVE, captures Lua print(...) on reload/step, and deletes .last_good.
    fixed_src = inject_in_public_funcs(orig_src, 'print("RELOAD_PRINT_OK")')
    atomic_write(script, fixed_src)
    ok_rx = ""
    for _ in range(20):
        time.sleep(0.08)
        chunk_ok = feed_vt6(drain(m, max_s=0.2))
        ok_rx += strip_ansi(chunk_ok)
        if "LIVE" in vt6_plain().upper():
            break
    assert "LIVE" in vt6_plain().upper(), f"Reload recovery to LIVE failed:\n{vt6_plain()}"
    if "RELOAD_PRINT_OK" not in ok_rx:
        os.write(m, b".")
        for _ in range(10):
            time.sleep(0.05)
            chunk_pr = feed_vt6(drain(m, max_s=0.15))
            ok_rx += strip_ansi(chunk_pr)
            if "RELOAD_PRINT_OK" in ok_rx or "RELOAD_PRINT_OK" in vt6_plain():
                break
    assert "RELOAD_PRINT_OK" in ok_rx or "RELOAD_PRINT_OK" in vt6_plain(), (
        f"Lua print output missing after reload:\n{ok_rx}"
    )
    assert not os.path.exists(last_good), ".last_good backup remained after clean reload"

    os.write(m, b"q")
    rc = proc.wait(timeout=3.0)
    tail = drain(m, max_s=0.2)
    post = termios.tcgetattr(m)
    os.close(m)
    assert rc == 0, rc
    assert b"\x1b[?25h" in tail and b"\x1b[?1049l" in tail, tail
    assert (post[3] & termios.ICANON) != 0 and (post[3] & termios.ECHO) != 0, post
"#;
    let out = Command::new("python3")
        .arg("-c")
        .arg(py)
        .env("TURTLE_BIN", bin_path())
        .output()
        .expect("run t08 heldout python suite");
    assert!(
        out.status.success(),
        "t08 heldout failed:\nstdout={}\nstderr={}",
        String::from_utf8_lossy(&out.stdout),
        String::from_utf8_lossy(&out.stderr)
    );
}
