<!-- dexiotites:managed. The dexiotites installer owns this file and replaces it
on update. An edit made here is reported as a conflict and stops the update.
To add a rule for this project, or make one stricter, write it in AGENTS.md,
outside the dexiotites markers. To change this file for every project,
report it: see section 12 of docs/SOFTWARE-ENGINEERING.md. -->

# Code Commenting Guide

This guide is for AI coding agents and the humans who review their work. It
applies to all source in the project it is installed in (conventionally at
`docs/COMMENTING.md`). Rules for each language the project uses are in section
6; the linters that enforce the mechanical part of this guide are in section 8.

## 1. Who the comments are for

The reader is an experienced engineer who can read the project's languages well
enough to follow any line. What they lack is time. **Comments exist so the
reader can understand what a file, type or function is *for*, and how to call
it, without reading its body.**

- Do **not** explain language features, syntax, or the standard library.
- Do **not** draw analogies to other languages ("like a C++ `unique_ptr`", "like
  a Python generator"). Describe the code on its own terms.
- **Do** explain purpose, inputs, outputs, units, coordinate frames, state,
  threading, failure behavior, and design decisions a careful reader could not
  deduce from the code.

**Acceptance test (the "skim test"):** a reader who reads only the comments and
signatures, skipping every function body, can say what the file does, where it
sits in the pipeline, what each function takes and returns (with units), and
which calls have side effects.

## 2. Required comments

### 2.1 File / module header
At the top of each source file: what the file is for and its place in the
system: what feeds it, what consumes its output, and the main types it defines.
A few sentences, not an essay.

- Python: a module docstring.
- JavaScript: a `/** ... */` block at the top with `@file`.
- Other languages: a comment block at the top of the file, in the form section
  6 gives.

### 2.2 Types (classes, interfaces, objects, enums, data classes, structs, traits)
Every non-trivial type, **including private ones**, gets a doc comment stating:
1. **Purpose**: one sentence: what problem this type solves or what it
   represents.
2. **Responsibility and state**: what it owns or remembers between calls.
3. **Lifecycle**: how it is created, reset, and released, if that is not
   obvious.
4. **Threading**: which threads may call it and what synchronization it
   provides.
5. **Properties / constructor parameters**: as in 2.4.

### 2.3 Functions and methods
Every public or internal function, and every private function that is longer
than a few lines or has side effects, gets a doc comment with:
1. **Summary**: one sentence in terms of the *caller's* goal ("Turns X into Y",
   "Decides whether Z").
2. **Each parameter**: its role, plus **units**, **coordinate frame**, valid
   range, and what `null` / `None` / `Option::None` means, wherever any of those
   apply.
3. **Return value**: what it means and its units. Say what "empty" or "zero"
   means if that is ambiguous (for example, "0 means either stationary or
   unknown").
4. **Side effects**: state mutated, I/O, allocation in hot paths.
5. **Failure behavior**: exceptions thrown, `Result` errors, panics, or silent
   fallbacks.
6. **Calling contract**: required call order or frequency ("call exactly once
   per sweep").

Omit items 4–6 when a function is pure, infallible, and has no
ordering/threading constraints; do not pad doc comments with
`"Side effects: none"` boilerplate.

- **`override` and trait-implementation methods:** inherit the interface or
  trait's contract. Do not copy it (copies go stale when the interface changes).
  Add a doc comment only when this implementation narrows the contract, adds
  side effects or synchronization, or fails in a concrete way the interface left
  open.
- **Test files:** include a file header stating what subsystem or invariants the
  suite covers, and comment non-obvious fixtures, tolerances, or scenario
  setups. Self-explanatory test functions (`@Test`, `#[test]`, `test_*`) do not
  need the six-part contract above.

### 2.4 Properties and fields
Units, coordinate frame, invariants, and who mutates it. Skip it only if the
name and type already say all of that.

### 2.5 Implementation comments (inside bodies)
- **Map comments:** in a function with distinct phases, a one-line comment
  before each phase so the reader can navigate it (e.g.
  `// 2. Drop votes older than the rolling window.`).
- **Why comments:** before any non-obvious choice: an algorithmic shortcut, a
  magic number, an ordering dependence, a workaround.
- **Behavior a reader would get wrong:** e.g. "Greedy and order-dependent: an
  earlier candidate can claim a track a later one was closer to."

## 3. Prohibited comments

- **Restating the code.** `// increment counter` above `count++`. A comment that
  says what code does is fine when it is cheaper to read than the code (section
  10.6).
- **Copying constant values into prose.** Write "within [clusterRadiusMeters]",
  not "within 40 mm". The prose copy goes stale when the constant changes, which
  is the most common source of comments that contradict the code. Link the
  symbol instead. Exception: citing the spec that *set* the value (see 4).
- **Implementation details in interface docs.** The doc comment says what a
  function does for its caller. How it does it belongs in implementation
  comments.
- **Change history** ("added in v2", "fixed the bug where…"). That belongs in
  git.
- **Spec slogans and marketing** ("world-locked ultra-fast voter"). Use plain
  descriptive language.
- **Cross-language analogies** (see 1).

## 4. Rationale must be sourced, never invented

A "why" comment is a factual claim about someone's intent. Agents must not make
one up.

- If the reason is recorded somewhere, **cite it**: `(AGENTS.md §5)`,
  `(docs/ROADMAP.md, M2)`,
  `(see GpuDetector: its GPU context is bound to one thread)`.
- If the reason can be **derived from the code** (e.g. "y is vertical, so
  horizontal speed uses x and z"), state it plainly.
- If a reader would naturally ask "why?" and no source answers it, write a
  greppable marker instead of a guess:
  `// RATIONALE-UNKNOWN: <the question a reader would ask>`
- Never write "probably", "likely" or "presumably" about intent.

## 5. Keeping comments true

- Any change to code updates the comments that describe it **in the same edit**.
  A stale comment is a bug.
- When a comment and the code disagree, the code defines what happens. Fix the
  comment, and mention the disagreement in your summary to the user, because it
  may mean the code is what's wrong.
- When you review a change, read the lines a comment cites and check that the
  reason it gives is true of the code. The doc linters check a comment's form,
  never its truth.

## 6. Language specifics

### Python
- Docstrings (Google style: `Args:`, `Returns:`, `Raises:`, `Attributes:`). Type
  hints don't replace units: write `distance_m: float` or state "meters" in the
  docstring. Document class or dataclass fields in the class docstring's
  `Attributes:` section, `#` comments, or attribute docstrings immediately below
  the field.

### JavaScript
- Doc comments are JSDoc: `/** ... */` directly above the declaration.
- Use `@param {type} name description` for each parameter, with `[name]` when
  it is optional; `@returns {type} description`; and `@throws {type}` for each
  error a caller should handle. The type belongs in the comment, because the
  signature has none. Describe an object's shape once with `@typedef` and
  `@property`, and refer to it by name.
- State what a returned promise resolves to and when it rejects. Say whether a
  function changes an argument it was given.
- **Block comments do not nest.** The first `*/` ends the comment, also inside
  a path, a pattern such as `src/*/index.js`, or a regular expression. Write
  such text in a `//` comment, or reword it.
- A `//` comment is never documentation. Tools read only `/** ... */`.

### Other languages
These rules are for a language that has no part of its own in this section.
- Write doc comments in the form the language's standard documentation tool
  reads, directly above the declaration. If the language has no such tool, use
  its ordinary comment syntax in the same place.
- Sections 1 to 5 and section 10 apply unchanged: a file header, a contract for
  every non-trivial type and function, units, and reasons that come from a
  source.
- Name each parameter and the return value with the tags that tool defines. If
  it defines none, write one line per parameter: its name, then its meaning.
- Before saving, check that the comment's text does not contain the sequence
  that ends a comment in that language.
- No doc linter is installed for these languages, and the `annotate-code`
  checker reports their files as `SKIP`. Say in your report that their comments
  were not checked mechanically.

## 7. Example

A worked before-and-after example is installed for the languages that have one.
So far that is Kotlin.

## 8. Enforcement with doc linters (Tier 1)

Linters check the mechanical part of this guide, so agents don't have to
remember it: public declarations have doc comments, documented parameters match
the signature, and `unsafe` blocks have `SAFETY:` comments. Whether a comment is
*useful* (purpose, units, sourced rationale) remains a matter for this guide and
for review. The dexiotites installer adds the configuration for each language a
project uses (the masters are in that repo's `instructions/lint/`). Each gate
fails on documentation findings only:

| Language | Tool and config | Finish-gate command (must pass) |
|---|---|---|
| Python | ruff (pydocstyle, Google convention), `ruff-docstrings.toml` | `ruff check --select D .` |
| JavaScript | `check_js_docs.py` | `python3 scripts/check_js_docs.py .` |

A language with no row here has no doc linter; review is its only check.

`check_js_docs.py` requires a header comment on every file, and a `/** ... */`
comment with one `@param` line per plain parameter on every top-level function
and class, every function assigned to a top-level variable, every exported
TypeScript type, and every method that is not private. It does not check
functions declared inside other functions. Code the project did not write is
listed in `.js-docs-ignore`. In a file with JSX, a quote or `//` in the text
between tags can hide the rest of that line from the check.

- **New projects:** the gate must pass before you finish any change.
- **Projects that adopted the linter after code existed:** fix every finding in
  the files you changed; pre-existing findings elsewhere are not part of your
  change.
- Fix findings by writing real documentation. Never satisfy a linter with
  placeholder text, and never suppress a finding unless the user agrees.

## 9. Retrofitting existing code

Use the `annotate-code` skill. In short: **change comments only**, verify the
change with the skill's `comment_diff_check.py` script, and report, rather than
fix, any suspected bugs you notice.

---

## 10. Voice: write for a reader with a small working memory

A comment exists to lower the reader's effort. A reader can hold about four
unfamiliar things at once. Every identifier, number, file path, unexplained term
and parenthetical in a sentence takes one of those places. When a sentence needs
more, the reader starts again or gives up. The rules below keep each sentence
inside that budget without dropping technical content: the content moves to
where the reader needs it.

### 10.1 Two layers, two places

| Layer | Answers | Lives in | Survives a rewrite of the body? |
|---|---|---|---|
| Contract | What is this for? How do I use it correctly? | The doc comment | Yes |
| Mechanism | How does it do it? Why this way? | Inline, beside the code | No |

Test each sentence of a doc comment: *would it still be true if the body were
reimplemented?* If not, it is mechanism. Move it inline, next to the line it
describes.

The contract is written in the caller's terms:
- **Call order and lifecycle:** what must be called first, what must be called
  last, what is safe to call twice.
- **Threads:** which thread may call what, and what the caller must not do
  concurrently. Say "safe to call from any thread", not that a method is
  `synchronized`. Say why it matters.
- **Ownership and cleanup:** who releases what, and what stays valid for how
  long.
- **Failure:** what the caller sees when it goes wrong.

Never name a private member in a doc comment. If the contract cannot be stated
without one, the sentence is mechanism.

### 10.2 Sentence rules

1. **Purpose first, in plain words.** The first sentence of a doc comment has no
   identifiers, numbers or paths. A reader who stops there knows what the thing
   is for.
2. **Say what a thing is before you name it.** "Scan state lives in the view
   model, [ScannerViewModel]", not the name alone. Link a name once per comment.
3. **At most two code names in a sentence.** If a sentence needs more, it is a
   list or it is mechanism.
4. **No parentheticals inside a sentence.** If the aside matters, give it its
   own sentence. If it does not, delete it.
5. **Numbers live at their definition.** Do not copy a constant's value, a range
   or a unit into prose elsewhere. State it once, on the parameter or the
   constant. Exception: anything visible outside the code is contract and stays
   in the doc comment. That covers file names, folder layout on disk, wire and
   file formats, and the shape of the data a caller passes in or gets back.
6. **Do not restate the signature.** Modifiers, types and default values are
   already visible.
7. **Explain a project term once per file,** in the file header or the first
   comment that uses it. Expand an acronym the first time.

### 10.3 Do not make the reader jump

- The purpose of a thing must be readable where the thing is. A pointer to
  another file or another comment is for detail only, and says in a few words
  what is there.
- Define each fact in one place. Other places give the gist in a clause and
  point to it. This is the balance between repeating yourself and sending the
  reader away: repeat the gist, not the detail.
- The file header and the type comment do different jobs and do not repeat each
  other. The header (section 2) says how the file fits into the system: what
  feeds it, what consumes it, and the design. The type comment says what the
  type is for and how to use it.
- Before a call whose effect the reader needs, say in a few words what the call
  does, so the reader does not have to open the callee to follow the caller.

### 10.4 Show how to use it

A type with a required call sequence shows it in its doc comment: a usage
example of at most ten lines, or a small lifecycle sketch. Use only the public
API in it. Where the language compiles examples without a code change (Rust doc
tests), use that so the example cannot rot. Elsewhere an uncompiled sketch is
allowed, for these types only: every uncompiled example is a second place to
update, so a type with no required order gets none.

### 10.5 What does not belong

- **Facts about one developer's setup:** machine names, people, local paths. A
  comment states what the code requires, not where it happened to be built.
- **Requirement citations in a summary.** When a line of code exists because a
  project requirement says so, cite the requirement inline beside that line. The
  doc comment states the behaviour, not the paperwork.
- **References to this guide.** Comments follow it; they do not cite it.

### 10.6 Kinds of comment, and where each goes

The kinds are antirez's (reference 18). Each has one job. A comment that tries
to do two is usually in the wrong place.

| Kind | Job | Place |
|---|---|---|
| Function | Lets the reader treat a type or function as a black box that obeys stated rules, without reading its body. | Doc comment |
| Design | How the file's parts fit together and why this design, including the alternative that was rejected when the chosen one looks too simple. | File header |
| Why | The reason for a line whose effect is clear but whose purpose is not. It also tells the next editor what must be preserved. | Inline, at the line |
| Teacher | The domain the code works in: the math, the protocol, the data structure. | Above the function that needs it, or the file header if the whole file does. For a long algorithm, number the steps in the explanation and repeat the numbers at the code. |
| Checklist | "If you change this, also change that", or "this must happen after that". | Inline, at the place that must change |
| Guide | Divides a long function into steps and says what each step does, so the reader keeps their place. | Inline |

A guide comment may say *what* the code does. That is allowed when it saves
effort: annotating each line of a stack-machine sequence with the stack's
contents is a good comment. The test is cost. If reading the comment takes as
much effort as reading the code it sits on, it is a trivial comment: delete it.
This test replaces a blanket rule against restating the code.

Unfinished work does not go in a TODO at the line. Put it in the file's design
comment: what is not done, why it is acceptable for now, and where the change
would go. Never keep old code in a comment; version control holds it.

### 10.7 Before and after

Before:

```kotlin
/**
 * Single-activity entry point for the GneissFind geological tricorder.
 *
 * Responsibilities:
 * - Enforces [ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE] and registers a [DisplayManager.DisplayListener]
 *   so 180-degree flips between [Surface.ROTATION_90] and [Surface.ROTATION_270] update [ScannerViewModel]
 *   even when Android suppresses Activity recreation.
 */
```

After:

```kotlin
/**
 * Single-activity entry point for the GneissFind geological tricorder.
 *
 * Responsibilities:
 * - Enforces landscape mode and keeps the display oriented correctly whether the phone is
 *   held rotated left or right, even when Android suppresses Activity recreation.
 */
```

The listener, the two rotation constants and the reason Android skips recreation
move inline, beside the code that registers the listener.

Before: "`startSession` and `stopSession` are `@Synchronized`." After: "Sessions
may be started and stopped from any thread. Frames offered while the writer is
busy are dropped, not queued, so the camera thread never waits on disk."

### 10.8 Checking the voice

`annotate-code` ships `comment_load.py`, which counts the sentence rules above
per doc comment and prints a score. It judges form only, so its report is
advisory. Whether the purpose is plain and the caller's contract complete is
judged by reading, with that report as input.

## Sources

The sources this guide cites by number, and further reading for the human
reader, are in its master copy:
https://github.com/daemacles/dexiotites/blob/main/instructions/COMMENTING.md
