<!-- dexiotites:begin (managed by dexiotites install.py: rerun it to update; edits inside this block are overwritten) -->
## Code Comments (Purpose-First Documentation)
Full standard with examples: **`docs/COMMENTING.md`**. Read it before writing or editing comments. Core rules:
- **Reader:** an experienced engineer who can read any language but should not have to read function bodies to understand purpose. No explanations of language features; no analogies to other languages.
- **Required:** a header on every file; a doc comment on every non-trivial type (purpose, state, lifecycle, threading); a doc comment on every non-trivial function (one-line purpose, each parameter with units/coordinate frame/valid range/meaning of `null`, return value, plus side effects, failure behavior, and calling contract where present/non-obvious). Omit `"None"` boilerplate on pure, infallible, unrestricted helpers. `override` and trait-impl methods inherit interface docs; add only implementation-specific behavior or constraints. Test files need a file header and scenario/invariant comments, not full function contracts on self-explanatory `@Test`s.
- **Prohibited:** restating the code; copying constant values into prose (link the constant instead); change history; spec slogans.
- **Voice:** the doc comment holds the contract (what it is for, how to use it correctly); how it works goes inline beside the code. First sentence in plain words, no code names; at most two code names per sentence; no parentheticals (`docs/COMMENTING.md` §10).
- **Never invent rationale:** cite the source (`AGENTS.md §N`, `docs/…`), derive it from the code, or write `RATIONALE-UNKNOWN: <question>`.
- **Keep comments true:** any code change updates the comments describing it in the same edit.
- **Doc linter gate:** before finishing, run this project's doc linter (`docs/COMMENTING.md` §8) and fix every finding in the files you changed with real documentation, not placeholders or suppressions.
- **Retrofitting existing code:** use the `annotate-code` skill (`.agents/skills/annotate-code/`). Change comments only, and verify with its `comment_diff_check.py`.

## Engineering Practice (Checks Decide)
Full guide with reasons and examples: **`docs/SOFTWARE-ENGINEERING.md`**. Read it before changing code, tests or specs. Core rules:
- **Checks decide:** run the project's tests, build and linters after your last edit, and report the commands and their results. Check at least every 8 file edits. When the checks pass and the task is met, stop: no refactoring that nobody asked for. If no check covers your change, say it is unverified (`docs/SOFTWARE-ENGINEERING.md` §2).
- **Fix the cause:** never weaken an assertion, skip or delete a test, raise a timeout or add a retry to get a pass. Tests assert behaviour the spec or public interface states, not private names or unpromised strings (§3).
- **Stay inside the task:** change and format only the files the task needs. Never run a formatter over the whole project. Report other problems instead of fixing them (§4).
- **Truth lives in files:** a decision or fact that a later session needs goes in a tracked file, not only in the chat. Specs describe the present; history goes in a separate log (§5).
- **Portable files:** no home-directory paths, hostnames, hardware names or secrets in tracked files. Machine-specific settings go in a git-ignored local config with a checked-in example (§6).
- **Escaped defects:** when a bug got past the checks, first add the check that catches that kind of bug and see it fail, then fix the bug. The `fix-escaped-defect` skill has the steps (§7).
- **Human acceptance:** never record a person's approval yourself. Report the work as ready for review (§8).
- **Gate:** before finishing, run `python3 scripts/check_portable_paths.py .` and fix every finding (§9).
<!-- dexiotites:end -->
