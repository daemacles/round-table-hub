---
name: "annotate-code"
description: "Retrofit existing source files with purpose-focused comments that follow the project's COMMENTING.md, changing comments only and verifying that the diff is comment-only. Use when asked to annotate, document, comment, or \"add comments to\" existing code, or to bring older generated code up to the commenting guide."
---

<!-- dexiotites:managed. The dexiotites installer owns this file and replaces it
on update. An edit made here is reported as a conflict and stops the update.
To change this skill for this project alone, copy its folder under another
name and edit the copy; the installer's --no-skill option leaves this one
out. To change this file for every project, report it: see section 12 of
docs/SOFTWARE-ENGINEERING.md. -->

# Annotate existing code (comment-only retrofit)

Goal: after this pass, a reader can understand each file by reading only its
comments and signatures (the "skim test" in COMMENTING.md). No behavior changes.

The skill's two scripts, `comment_diff_check.py` and `comment_load.py`, are in
`scripts/` next to this file, in a project install and in the account skill
alike. Run them with `python3`; do not read them into the conversation.

## Steps

1. **Find and read the standard.** Look for the project's commenting guide at
   `docs/COMMENTING.md`, then `COMMENTING.md` in the repo root, or wherever the
   project's `AGENTS.md` or `CLAUDE.md` points. Read it in full. If the project
   has none, **stop** and ask the user to install one. The master copy is
   `instructions/COMMENTING.md` in the dexiotites repo
   (`github.com/daemacles/dexiotites`). Never comment against a remembered or
   improvised standard.

2. **Scope.** Work only on the files or directories the user named. If none were
   named, ask. Do one file at a time and finish it before starting the next.

3. **Check the starting point.** The checker compares files against git `HEAD`,
   so target files must be tracked and have no uncommitted code changes. Run
   `python3 <checker> --strict <files>` (step 9) on them *before* editing:
   - If any file reports `FAIL` or `NEW`, stop and ask the user to commit a
     baseline first.
   - If any file reports `SKIP` (unsupported language: the checker supports
     Kotlin `.kt`/`.kts`, Rust `.rs`, Python `.py`, Lua `.lua`, C++ `.cpp`,
     `.cc`, `.cxx`, `.hpp`, `.hh`, `.hxx`, `.ipp`, `.h`, JavaScript `.js`,
     `.mjs`, `.cjs`, and TypeScript `.ts`, `.mts`, `.cts`; files with JSX,
     `.jsx` and `.tsx`, are not supported), tell the user automated
     comment-only verification does not support that file type, and ask whether
     to proceed using manual `git diff` inspection + build verification
     instead.
   - If the project isn't a git repository, tell the user the change can't be
     verified and ask whether to proceed.

4. **Understand before writing.** For each file:
   - Read the whole file, plus the types it uses and its callers (search for the
     type/function names). Comments about units, frames, call frequency and
     threading must come from how the code is actually used, not from names.
   - Read the parts of the project's `AGENTS.md`, rules files and `docs/` that
     bear on the file, so you can *cite* design decisions instead of guessing
     them.

5. **Write the comments** required by section 2 of the guide: file header, every
   non-trivial type, every non-trivial function (summary, each parameter,
   return, plus side effects, failure behavior, and calling contract where
   present/non-obvious), fields where units or invariants aren't obvious, and
   map/why comments inside long bodies. Respect the guide's rules on
   `override`/trait-impl inheritance and test files, and never pad pure
   functions with `"None"` boilerplate.

   Write in the guide's voice (section 10): the doc comment holds the contract,
   in the caller's terms; how the code works goes inline beside the line it
   describes. Detail you move out of a doc comment is moved, never dropped.

6. **Rewrite existing comments that break section 3.** Remove copied constant
   values (link the constant instead), restated code, and spec slogans. Correct
   any comment the code contradicts.

7. **Never invent rationale (section 4).** Cite a source, derive the reason from
   code, or write a `RATIONALE-UNKNOWN: <question>` comment (in the file's
   comment syntax). Before saving, re-check every factual claim you wrote (who
   calls this, where a value is displayed, what a flag means) against the code.

8. **Do not change code.** No renames, import changes, or "small fixes".
   Splitting a parameter or argument list across lines inside its `(...)` to
   attach per-parameter comments is fine and accepted by the checker; in Kotlin
   it rejects any other new line break, because a break outside brackets can end
   a statement. If you find a likely bug, dead code, or a mismatch between code
   and spec, **report it to the user in your summary** and leave the code
   untouched.

9. **Verify.** The checker is `scripts/comment_diff_check.py` next to this
   file. From the project root, run:
   ```
   python3 <checker> --strict <the files you edited>
   ```
   Every supported file must report `OK (comment-only)` (exit code 0). If any
   report `FAIL`, undo the code change and rerun. Then confirm the build still
   compiles, because a comment can break compilation (a stray `/*` inside a
   Kotlin comment, a doctest in Rust, a `]]` inside a Lua `--[[ ]]` comment).
   Use the project's build command, e.g. `./gradlew compileDebugKotlin` or
   `cargo test --doc`. If you can't run the build, say so.

   Then run the project's **doc linter** if it has one (the commenting guide's
   section 8 lists the standard commands: detekt, `cargo clippy`/`cargo doc`,
   `ruff check --select D`, `lua-language-server --check`). Fix every finding in
   the files you edited, using comment changes only, and rerun the checker
   afterwards. Findings in files you didn't touch are not yours to fix; mention
   their count in the summary.

10. **Check the voice (guide section 10), in two passes.**
    - **Count.** Run `python3 <comment_load.py> <the files you edited>`
      (`scripts/comment_load.py`, next to the checker). It prints
      one warning per sentence that breaks a sentence rule, and a score per
      file. Fix each warning, or leave it when the guide allows it (a file name
      or data format kept in a doc comment). The report is advisory: do not make
      a comment worse to silence it.
    - **Read.** With that report beside you, reread each type's doc comment
      once, top to bottom, as an engineer who has never seen the project and has
      only that comment. Ask: can I say in one sentence what this is for? Do I
      know how to use it correctly (call order, threads, ownership and cleanup,
      what failure looks like)? Did I have to look anywhere else to answer
      either? Does it name anything private, or anything about one developer's
      machine? Rewrite until the answers are yes, yes, no, no. A low score from
      the count does not answer these; a high score tells you where to look
      first.
    Rerun the comment-only checker after any rewrite.

11. **Summarize for the user:** files annotated, comments corrected because the
    code contradicted them, every `RATIONALE-UNKNOWN` you added (these are
    questions for the user), suspected bugs you noticed but did not fix, and the
    voice score per file with any warnings you chose to leave and why.
