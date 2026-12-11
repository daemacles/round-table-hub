---
name: distill-learnings
description: Distill transferable, project- and model-agnostic practices, failure modes, patterns, terms of art, and references from the current project into a shared evergreen LEARNINGS.md, updated in place and written by the rules of the project's docs/WRITING.md guide. Use when asked to extract general cross-project LLM or engineering learnings, update a global LEARNINGS.md file, or integrate new lessons without append-only history. Not for a chronological project retrospective (write-retrospective), a findings report for the dexiotites maintainer (dex-baseline-findings), or a functional specification (distill-spec).
---

<!-- dexiotites:managed. The dexiotites installer owns this file and replaces it
on update. An edit made here is reported as a conflict and stops the update.
To change this skill for this project alone, copy its folder under another
name and edit the copy; the installer's --no-skill option leaves this one
out. To change this file for every project, report it: see section 12 of
docs/SOFTWARE-ENGINEERING.md. -->

# distill-learnings

This skill creates or updates a shared, project- and model-agnostic
`LEARNINGS.md` in a required destination directory `<dest_dir>`. Unlike a
chronological retrospective, `LEARNINGS.md` is a curated living field guide:
new insights integrate **in-place** into existing sections rather than appending
dated entries.

Requirement IDs (`PROC-n`, `SCOPE-n`, `MERGE-n`, `VOICE-n`, `CHECK-n`) let any
update be checked against this skill. When requirements conflict, follow this
order: workflow control (`PROC`) > generalization scope (`SCOPE`) > in-place
integration (`MERGE`) > prose quality (`VOICE`) > verification (`CHECK`).

## Arguments and destination

- **Required parameter (`<dest_dir>`):** The directory holding (or to hold)
  `LEARNINGS.md`. If the user passes a full path ending in `LEARNINGS.md`,
  treat its parent directory as `<dest_dir>`.
- **Optional directives:** The user may instruct you not to wait for plan
  approval (for example, `"no plan"` or `"apply directly"`), name specific
  source files to read, or request new top-level sections.
- **Upward-only discovery when `<dest_dir>` is omitted:** Inspect the current
  working directory and each ancestor directory straight up to the filesystem
  root (`cwd`, parent, grandparent, ..., root) checking **only** for a direct
  `LEARNINGS.md` file in each directory. **Never** descend into child or sibling
  directories on other filesystem branches. If pre-existing `LEARNINGS.md` files
  are found along that upward chain, suggest them; otherwise say none was found.
  Ask the user to confirm or name `<dest_dir>`, then **stop and wait for the
  user's reply** before reading further or writing.

## When to write

- `PROC-1`: Run only when the user asks to distill learnings or create or update
  a shared `LEARNINGS.md`.
- `PROC-2`: Require `<dest_dir>` before writing. When omitted, use upward-only
  discovery solely to suggest candidates, then stop and wait for confirmation.
- `PROC-3`: By default, present a concise proposed outline (new file) or
  in-place merge plan (existing file) — listing additions, merges, tightening,
  applicability scoping, and explicit justification for any new section or
  restructuring — then **stop and wait for the user's reply**. Skip this pause
  only when the user explicitly instructed not to wait for approval.
- `PROC-4`: Keep the current project repository unmodified unless the user asks.
  If `<dest_dir>` sits inside a git repository, commit `<dest_dir>/LEARNINGS.md`
  only if the user asks.

## Procedure

1. **Resolve destination and tools.** Confirm `<dest_dir>` (or suggest via
   upward-only search and stop). Check whether `<dest_dir>/LEARNINGS.md` already
   exists, and check whether `docs/WRITING.md` and `./scripts/check_*.py` exist
   in the current workspace.
2. **Read target and project sources in full.** Read all of existing
   `<dest_dir>/LEARNINGS.md` (if present) and read `docs/WRITING.md` (if
   present). Read the current project's durable synthesis documents from disk —
   for example `docs/RETROSPECTIVE.md`, `docs/BACKGROUND.md`,
   `docs/BASELINE-FINDINGS.md`, `docs/DECISIONS.md`, or user-named files —
   never relying on compacted chat memory alone.
3. **Extract, filter, and generalize (`SCOPE-n`).** Pull out transferable
   engineering practices, failure modes, helping/hindering patterns, distilled
   principles, terms of art, and enduring references. Strip all project names,
   model/vendor names, bake-off tables, dates/timelines, git commits, file
   paths, code snippets, and stack-only jargon.
4. **Plan in-place integration (`MERGE-n`).** Fit new lessons into existing
   sections, merge overlapping bullets, generalize existing prose, add table
   rows or glossary entries cleanly, and tighten stale wording. Add new sections
   or propose document-level restructuring only when requested by the user or
   when cogency breaks, and write out the justification explicitly.
5. **Propose and pause (unless waived by `PROC-3`).** Present the merge plan
   or outline — highlighting applicability levels, what gets stripped, and any
   justification for new sections or restructuring — then **stop and wait for
   the user's reply**.
6. **Write `<dest_dir>/LEARNINGS.md`, following `docs/WRITING.md` (`VOICE-n`).**
   Edit or create `<dest_dir>/LEARNINGS.md` cleanly using short active
   sentences, zero parenthetical asides in prose, plain words before terms of
   art, `<= 80`-column wrapping, and stable principle IDs.
7. **Verify and report (`CHECK-n`).** Run all checks on
   `<dest_dir>/LEARNINGS.md`, scan for leaked project/model/code strings,
   confirm the current workspace repository was untouched, and report concisely
   to the user.

## Requirements

### Generalization scope (`SCOPE`)

- `SCOPE-1`: Exclude project timelines, dates, model bake-off comparisons,
  commit hashes, repository file paths, and code snippets.
- `SCOPE-2`: Remove project, tool-stack, model, vendor, host, and hardware names
  that only apply to one system.
- `SCOPE-3`: Apply the **counter-anchor test** before promoting any practice:
  verify it still holds on an unlike project lacking the current project's
  custom harness or workflow (**infrastructure precondition**, not regex-only
  name substitution, avoiding **identifier laundering**).
- `SCOPE-4`: Tag or scope sections by **applicability level** (for example:
  every LLM workflow, agents and tool builders, evaluation and local serving) so
  tool-specific advice never impersonates universal rules.
- `SCOPE-5`: Never dogmatize project-measured thresholds into universal laws.
  State qualitative principles unconditionally; label any illustrative number
  explicitly as a starting default.

### In-place integration (`MERGE`)

- `MERGE-1`: Update `<dest_dir>/LEARNINGS.md` **in-place**. Merge overlapping
  items, refine existing paragraphs, and keep tables and the glossary unified.
  Never append chronological parts, changelogs, or per-project headings.
- `MERGE-2`: Keep identifiers (`L1`, `L2`, ...) stable across updates
  (`docs/WRITING.md` section 6). Never renumber existing items; add new
  principles sequentially and mark retired items removed.
- `MERGE-3`: New top-level sections are allowed when the user requests them or
  when new material genuinely does not fit existing sections cogently.
- `MERGE-4`: Document-level restructuring is allowed when incremental merges no
  longer read cleanly from top to bottom.
- `MERGE-5`: Every new section (`MERGE-3`) or restructuring (`MERGE-4`) MUST
  carry an explicit justification in both the proposal and final summary: what
  broke cogency and why in-place edits were insufficient.

### Prose quality (`VOICE`, from `docs/WRITING.md`)

- `VOICE-1`: Organize for linear read-through (`Conclusion first`). Define every
  term of art in plain words before naming it; keep multi-section terms in the
  glossary and cite sources in a `## References` section.
- `VOICE-2`: Aim for `15–20` words per sentence on average and keep every
  sentence at `30` words or fewer (`P1`). Keep paragraphs at `5` sentences or
  fewer (`P4`), and at most `2` backticked spans per sentence (`P2`).
- `VOICE-3`: Use zero bracketed asides `(...)` inside prose or list sentences
  (`P3`); split important points into their own sentences. Eliminate filler
  phrases such as `"in order to"`, `"prior to"`, or `"utilize"` (`P5`). Use
  `must`, `must not`, and `may` for rules, avoiding `should`.
- `VOICE-4`: Wrap prose and list lines at `80` columns. Keep table rows on one
  line with matching cell counts and blank lines before and after every table.

### Verification and reporting (`CHECK`)

- `CHECK-1`: When installed in the current project, run the three single-file
  checks directly on `<dest_dir>/LEARNINGS.md` and read outputs whole:
  - `python3 ./scripts/check_portable_paths.py <dest_dir>/LEARNINGS.md` (must
    exit `0` with `0` findings)
  - `python3 ./scripts/check_markdown_width.py <dest_dir>/LEARNINGS.md` (must
    exit `0` with `0` findings; `--fix` may be used on that single file)
  - `python3 ./scripts/check_prose_load.py <dest_dir>/LEARNINGS.md` (aim for
    `0` `P1–P5` findings and `15–20` average sentence length)
  If those `./scripts/check_*.py` scripts are missing or older directory-only
  versions without single-file support, check width, prose load, and portable
  paths directly and report what ran.
- `CHECK-2`: Run a strict leakage scan on `<dest_dir>/LEARNINGS.md` confirming
  zero occurrences of current project names, model/vendor names, host/hardware
  names, fenced code blocks, commit hashes, milestone dates, and `should`. Fix
  any finding and re-run checks after the final edit.
- `CHECK-3`: Re-read `<dest_dir>/LEARNINGS.md` (or confirm clean line/word
  metrics) and verify `git status` shows no unintended edits in the project.
- `CHECK-4`: Report concisely: target path, summary of items added, merged,
  tightened, or retired, justification for any new section or restructuring, and
  verified check counts.

## Not in `LEARNINGS.md`

- Dated narratives, project milestones, or `"What happened next"` logs.
- Specific model comparisons, benchmark tables, hardware specs, or commit SHAs.
- File paths, function symbols, code blocks, or stack-specific rules.
- Unsourced numbers presented as universal engineering law.

## Checklist before saving

- [ ] `<dest_dir>` confirmed explicitly (upward-only search only suggested).
- [ ] Existing `<dest_dir>/LEARNINGS.md` read in full and merged in-place.
- [ ] Approval pause honored before writing (unless user waived it).
- [ ] New sections or restructuring include explicit justification.
- [ ] Counter-anchor test and applicability levels applied (`SCOPE-3`,
      `SCOPE-4`).
- [ ] Stable principle IDs preserved (`MERGE-2`).
- [ ] Zero `P1–P5` prose-load findings, `<= 80`-col wrapping, zero `should`.
- [ ] Zero project, model, host, code, commit, or date leakage (`CHECK-2`).
