<!-- dexiotites:managed. The dexiotites installer owns this file and replaces it
on update. An edit made here is reported as a conflict and stops the update.
To add a rule for this project, or make one stricter, write it in AGENTS.md,
outside the dexiotites markers. To change this file for every project,
report it: see section 12 of docs/SOFTWARE-ENGINEERING.md. -->

# Engineering Practice for AI Coding Agents

This guide holds the working rules that apply to any project an AI coding agent
changes, whatever the language. It is installed at
`docs/SOFTWARE-ENGINEERING.md`. The rules for code comments are a separate
guide, `docs/COMMENTING.md`.

Two further guides cover projects that are built or evaluated by agents working
from written specs. They are installed only on request and are listed at the
end.

## 1. Who this is for, and why these rules

The reader is an agent about to change a project, and the engineer who directs
and reviews that work.

An agent differs from a human engineer in three ways that matter here:

- **It forgets.** What an agent learned in one session is gone in the next, and
  may be lost earlier when a long session is compacted. A person on a team
  carries that knowledge for months.
- **It judges its own work leniently.** An agent that reports "done" is
  describing its intent, not a measurement.
- **Bookkeeping costs it almost nothing.** Rerunning every check, or keeping a
  file in step with the code, is cheap for an agent and tedious for a person.

The rules below follow from those three facts. State that matters goes in files.
A check decides whether work is finished. Steps a person would skip as tedious
are done every time.

**Acceptance test, the "cold checkout".** A new agent with no conversation
history clones the project, runs its checks, and can say correctly what the
project is meant to do and what is verified. If that takes knowledge from an
earlier chat, something is missing from the files.

## 2. Checks decide when work is done

A project's checks are its tests, its build and its linters: the commands named
in its `AGENTS.md` or README.

- **Run the checks after your last edit.** Report which commands you ran and
  what they showed. A check that passed before your final change says nothing
  about the result.
- **Run them often.** Do not make a long run of edits with no check between
  them. The default limit is 8 file edits; section 10 says where that number
  comes from.
- **Stop when they pass.** Once the checks are green and the task is met,
  finish. Do not start refactoring that nobody asked for.
- **Say so when there is no check.** If the project has no command that
  exercises your change, report that the change is unverified. Do not describe
  it as tested.
- **Read each run whole.** Do not cut a check's output down to its last line:
  the line that names the failure is then lost. When a run fails, report that
  run. Do not run it again in the hope of a pass.
- **State facts from the source.** Before you report a commit hash, a file's
  contents, the state of a branch or the result of a command, read it again in
  this session. A fact recalled from earlier in the work is often wrong in a
  detail, and the reader cannot tell which detail.

**Before:** *"I've updated the parser and the tests should pass now."*

**After:** *"Ran `cargo test` after the last edit: 41 passed, 0 failed.
`cargo clippy` is clean."*

## 3. Fix the cause, not the check

A failing check is information about the code. Changing the check until it
passes throws the information away.

- Never weaken an assertion, delete or skip a test, raise a timeout or add a
  retry in order to get a pass. Find out why the check fails and fix that.
- If the check itself is wrong, say so and say why, then change it as a
  separate, stated step. Do not fold the change into the fix.
- Treat test code as production code. It is linted, reviewed and kept true like
  any other code.
- A new test is seen to fail before it is trusted. Run it without the change it
  guards, or break the guarded line and run it again. A test that still passes
  was passing for some other reason.
- A test asserts behaviour that the spec or the public interface states. It does
  not depend on a private helper's name, an internal constant or the exact text
  of a message that nothing promises. Such a test fails correct code and passes
  wrong code.

## 4. Stay inside the task

- Change only the files the task needs. An improvement you notice elsewhere goes
  in your report, not in your diff.
- Format only the files you changed. Never run a formatter over the whole
  project: it buries your change among unrelated lines and collides with other
  people's work.
- When a task names the files you may write, treat every other file as
  read-only.
- When two parts of the task pull against each other, say so before you choose.
  Name the conflict and either ask, or state which part you followed and why.
  Settling it silently hides a decision that belonged to the person who set the
  task.

## 5. Keep the truth in files

- **Nothing lives only in the chat.** A decision, a constraint or a measured
  fact that a later session will need goes into a tracked file in the same piece
  of work.
- **A spec describes the present.** It states what the software does now or must
  do: the behaviour, the units, the limits, the failure cases. History goes
  elsewhere: benchmark runs, post-mortems and dated notes belong in a separate
  log, such as `docs/RETROSPECTIVE.md`. A spec that has turned into a diary
  cannot be read as a contract.
- **Write down what a competent reader would get wrong.** For each sentence of a
  spec or an instruction file, ask whether a capable engineer starting cold
  would choose differently without it. If not, the sentence is noise that hides
  the real constraints. Measured facts about the environment and hard limits
  always stay.
- **A number keeps its source.** A threshold, limit or measurement written into
  a spec or an instruction file says where it came from and under what
  conditions it was measured. A number without them reads as a law, and nobody
  can tell when it has stopped being true. State the principle as the rule, and
  give the number as a default.
- **A general rule is tested on an unlike case.** Before you write a lesson from
  this project as a rule for other projects, apply it to a project unlike this
  one: a different language, a different size, none of this project's tooling.
  Removing this project's names from a rule does not make it general. A rule
  that needs this project's machinery to follow is a local rule, and is labelled
  as one. To pass lessons back to dexiotites, use the `dex-baseline-findings`
  skill: it reports what the project learned and leaves the generalizing to a
  reader outside the project.
- **State outcomes, not mechanisms.** A spec says what must be observable from
  outside. It leaves the choice of modules, libraries and private names to the
  implementation, so that a refactoring never makes the spec false.

## 6. Keep tracked files portable

A tracked file must work on any machine and must not describe one.

- No home-directory paths, absolute mount points, hostnames, hardware model
  names or local addresses in tracked code, docs, tasks or configs.
- No credentials or tokens, in files or in commit messages.
- Settings that belong to one machine go in a local config file that git
  ignores. Check in an example of it, with placeholder values, beside it.
- In prose and examples, write a placeholder: `~/data`, `/home/<name>/data`,
  `<host>`.

Section 9 gives the check for the first rule.

## 7. When a defect escapes

A defect has escaped when a review or a user finds a bug that the project's
checks passed. Fixing only the bug leaves the gap it came through.

1. **Find the gap.** Work out where the defect was introduced and which check
   should have caught it.
2. **Close the gap first.** Add the test, lint rule or assertion that catches
   this kind of defect, not only this instance. Confirm that it fails on the
   unfixed code.
3. **Then fix the defect**, and confirm that the new check passes.

If the cause was an unclear or missing requirement, correct the spec before the
code.

The `fix-escaped-defect` skill has the full procedure, when the project has it
installed.

## 8. Human acceptance

Some results only a person can judge: how an interface feels, whether output is
good enough, whether a milestone is met.

- Never record a person's approval yourself, and never mark as accepted
  something a person was meant to judge.
- When your checks pass, report the work as ready for review. List what a person
  should look at and what your checks could not cover.
- A person may hand a decision to you, such as landing work that another
  reviewer has approved. Act on it only when they have said so, and only for
  what they named. Say in your report that you acted on that delegation.

## 9. Enforcement

| Rule | Tool | Finish-gate command |
|---|---|---|
| No home-directory paths in tracked files (section 6) | `check_portable_paths.py` | `python3 scripts/check_portable_paths.py .` |
| Markdown prose wrapped at 80 columns (section 11) | `check_markdown_width.py` | `python3 scripts/check_markdown_width.py .` |

- Both commands must pass before you finish any change.
- A path that is correct as written, such as a container's own home folder,
  takes the comment `portable-paths: allow` on its line. A file that cannot hold
  a comment is listed in `.portable-paths-ignore`. Use neither to silence a real
  finding.
- The script does not look for hostnames, hardware names or secrets. No pattern
  finds them reliably, so those rules rest on review. A project that wants a
  secret scan should add a maintained scanner.

- The Markdown check skips files listed in `.markdown-width-ignore`. With
  `--fix` it rewraps the lines it reports. A prose line it cannot shorten, such
  as one long link, passes and is named in the output.
- Neither script checks a file the dexiotites installer owns. Each prints how
  many files it read, or `no files to check` when it read none.

**Bug patterns.** `python3 scripts/check_bug_patterns.py .` must also pass
before you finish any change.

- It runs one linter per language the project has, for bug patterns only: code
  that is almost certainly a mistake whatever the project's style. The tools
  are ruff (Python), clippy (Rust), clang-tidy (C++), detekt (Kotlin) and Biome
  (TypeScript, JavaScript). The script holds each tool's rule selection, so the
  project's own linter settings neither change the result nor are changed.
- Fix the code. A finding that is intended is silenced where it occurs, with the
  tool's own marker and the reason on the same line. Never widen the script's
  ignore file, `.bug-lint-ignore`, to hide a finding: it is for code the project
  did not write.
- Exit status 2 means a tool is not installed or could not run. That is not a
  pass: say so in your report, with the script's message.
- clang-tidy needs the project's compile flags, from `compile_commands.json` or
  `compile_flags.txt`. Errors about missing headers mean it did not get them.

The other sections have no mechanical gate. The project's own checks enforce
section 2, and review enforces the rest.

## 10. Where the numbers come from

The limit of 8 edits in section 2 is a default taken from one project, in which
an orchestrating model directed local coding models. This guide does not hold
the measurements behind it. Treat it as a starting value. A project may set its
own limit in its `AGENTS.md`, outside the dexiotites block. A second project,
reporting back after three days of work by three agents, said the limit was
neither observed nor measured there.

## 11. Keep Markdown readable as plain text

Markdown is read as plain text more often than it is rendered: in a diff, in a
terminal, in a review, in an agent's context.

- Wrap prose at 80 columns. A diff then shows the sentence that changed, not a
  paragraph on one line.
- Leave alone what wrapping would break: table rows, fenced code, headings, link
  definitions, lines of HTML and frontmatter. A line with no space to break at,
  such as a long link, stays long.
- Write each table row on one line, with a cell for every column. A row split
  across lines, or text that follows a table with no blank line between, is
  read as rows with the wrong number of cells, and the gate reports it.
- When you edit a paragraph, rewrap that paragraph. Do not rewrap the rest of
  the file in passing; section 4 gives the reason.
- Adopting the rule in a project that has long lines is one commit of its own,
  made with `python3 scripts/check_markdown_width.py --fix .` and holding
  nothing else.

Section 9 gives the check.

## 12. Report faults in the installed standards upstream

The dexiotites installer owns the guides in `docs/`, the scripts in `scripts/`
it installed, the skills, and the marked block in `AGENTS.md`. Do not edit
those copies: the next install replaces them. When one of them is wrong, or
could be better, report it to the repository they come from.

- **What to report:** a fault in an installed file, such as wrong output, a
  finding from the project's own linters, or a rule that contradicts another;
  and a suggestion that came out of the work. Lessons from a longer span of work
  go in a findings report first (the `dex-baseline-findings` skill); the issue
  then points to that file.
- **Report what you saw, not a patch.** Give the `commit` value from
  `.dexiotites.json`, the file, the exact command and its exact output, what
  you expected, and how often it happened. A suggestion is welcome and is kept
  apart from the observation. The maintainer decides what changes, because the
  same files serve other projects.
- **Ask before filing.** The repository is public. Show the user the report
  and file it when they agree, unless the project's own rules in `AGENTS.md`
  say reports may be filed without asking.
- **Keep private things out:** no home-directory paths, hostnames,
  credentials or hardware names (section 6), and no text from the project's
  own files. Quote dexiotites' files and their output only.
- **How to file:** write the report to a file outside the repository, then run
  `gh issue create -R daemacles/dexiotites --title "<one line>" --body-file <file>`.
  Where that command is refused, as in some cloud sessions, run
  `gh api repos/daemacles/dexiotites/issues -f title="<one line>" -F body=@<file>`.
- **When `gh` is missing or not signed in:** give the user the report text and
  say that it was not filed. Do not work around the fault by editing the
  installed copy.
- **Until the fault is fixed:** say in your report to the user which check or
  rule is affected. A gate that fails because of an installed file is reported,
  not silenced.

## Further guides (installed on request)

`install.py --with-agentic` adds two guides for projects in which agents work
from written specs, or which build the tooling that runs agents:

- `docs/AGENTIC-ENGINEERING.md`: specs with traceable requirements,
  fresh-context audits, task slicing, held-out tests, judged criteria and the
  project layout that supports them.
- `docs/AGENT-HARNESSES.md`: agent tool design, run telemetry, standing prompt
  rules and benchmark discipline.

## Sources

The sources this guide cites by number, and further reading for the human
reader, are in its master copy:
https://github.com/daemacles/dexiotites/blob/main/instructions/SOFTWARE-ENGINEERING.md
