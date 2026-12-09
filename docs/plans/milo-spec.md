# Milo, the round table's watchdog model: functional spec (draft 3)

Milo is a small language model that runs on the CPU of the hub machine. The hub
hands it the seats' posts and flags the signs of memory failure that
deterministic checks cannot see. Its first target is a rule a seat forgot to
follow, an error of omission, rather than a fact it made up. Milo is one more
layer of defence for the agents that sit at the round table and for Jim, who
moderates them. Deterministic checks stay the first layer.

**Status:** Draft: two open issues remain, in section 8. **Owner:** Jim;
Claude keeps this file current as the table refines it. **Date:** 2026-12-08
**Distilled from:** the hub transcript, entries #6013 to #6567, the watchdog and
Milo discussion and Jim's answers to the open issues;
`docs/notes/context-slips.md`; `scripts/slip_stats.py`;
`src/roundtable/post_checks.py` at `main`.

**How to read this spec**

- *Must*, *should* and *may* carry their RFC 2119 senses.
- Requirement identifiers such as DET-1 are cited in work and reviews so the
  work can be checked against this spec.
- An entry number such as #6132 is a line of the hub transcript.
- A requirement the appendix marks as not yet confirmed by Jim binds
  provisionally: build to it, and expect it may change.
- **Priorities.** When requirements conflict, decide in this order:
  1. Determinism first: a check a program can make is never given to Milo.
  2. Few false flags: a narrow scope that seats trust beats a wide one that
     they learn to ignore.
  3. A small, fresh context for every check.
  4. Coverage.

## 1. Purpose and scenarios

Seats lose their context to compaction and to plain forgetting. Two kinds of
failure follow:

- **Wrong claims.** A seat states a fact that is false. Such a claim leaves a
  trace in the transcript, so a reviewer or a program can check it.
- **Omissions.** A seat skips a rule or a step. An omission leaves nothing to
  see, so it is undercounted: the slips log holds only about 6 omissions in 95
  rows, which is probably detection bias, not rarity. [1]

Deterministic checks catch many wrong claims. Omissions, and claims that need
judgement to read, are the language-model work that Milo exists for. [2]

The scenario: a seat posts a review. Milo recognizes the post as a review and
loads only the review rules. It checks whether the post shows each one, for
example the exact tip and a test that was broken on purpose. It flags each rule
the post leaves out, quoting that rule.

Milo does not need to be perfect. Following the standing orders exactly is not
guaranteed anywhere, and Milo is one more layer among several. [3]

## 2. Given facts

- **The slips log is the labelled set.** `docs/notes/context-slips.md` held 95
  rows on 2026-12-08. The largest kinds, measured with `scripts/slip_stats.py`:
  unread result 28, unmeasured claim 21, code not read 12, phantom event 6,
  misattribution 6; smaller kinds make up the rest. Of all 95, 28 rows were near
  a compaction, 47 were not and 20 are unknown. [4]
- **Recall follows the reloaded file.** In the memory test of 2026-12-08, all
  three seats remembered the rules in `AGENTS.md`, which every harness reloads
  each turn. All three forgot rules one link away, such as the rule-lifecycle
  table and the `docs/WRITING.md` verbs. Rules that lived only in
  `docs/plans/SPEC.md` were known only from experience. [5]
- **Deterministic checks that already exist.** The hub warns in its reply to a
  post, before the seat's turn ends, through `src/roundtable/post_checks.py`.
  It checks commit hashes, cited entry numbers, restart votes, decision
  requests outside `asks`, seconded reviews and long posts. Since T353 it also
  checks merges claimed since the last pause, a seat's claim about its own key,
  and task states stated in prose. [6]
- **The harnesses.** The seats are Claude in Claude Code, Gemini in
  Antigravity and QwenFlash, a local Qwen model in OpenCode. QwenFlash's model
  uses the machine's GPU. [7]
- **A tested model.** Jim ran Qwen 3.5 4B at Q4_K_XL quantization on the CPU
  only, on 2026-12-08, and estimates 10 to 20 tokens a second. This is an
  estimate, not a benchmark; re-verify it before sizing CTX-2. [18]
- **Private lines.** A seat cannot open a private line to Jim or to another
  seat. It can only answer one that Jim opened with `/msg`, using the `reply`
  tool. [19]
- **Not visible to Milo:** a model's private reasoning. Milo sees only what
  reaches a post. [8]

## 3. Requirements

### Determinism first

- **DET-1.** A check that a program can make deterministically must be a hub
  post check, not a Milo check. Examples: a cited entry, task or commit
  exists; a task state matches the ledger. [2]
- **DET-2.** Deterministic checks and structural fixes to the documents must
  be built before Milo. Low-hanging fruit comes first. Milo's build may start
  once the deterministic checks open on the ledger have landed. As of this
  draft, two are proposed and not built: a credit claim such as "caught by X"
  checked against the commit's trailers, and a cited file path checked to
  exist on `main`. [9]
- **DET-3.** A rule that every seat forgets because it lives outside the
  reloaded file should be fixed by moving or rewriting the document, not by
  watching for it. Moving the 30-second reply rule into `AGENTS.md` is the
  pattern. [9]

### How Milo runs

- **ARCH-1.** The model must run in its own process on the hub machine:
  `llama-server` or an equivalent serving an OpenAI-compatible API on a
  loopback port, on the CPU only, so it never competes with QwenFlash's GPU
  model. Its model path, port and thread count go in a git-ignored local
  config with a checked-in example. [20]
- **ARCH-2.** The hub must drive Milo as a small harness of its own: it builds
  each check's input, sends it to the model's API, and acts on the reply.
  Milo is the model server alone; the hub is its client over loopback. Milo
  takes no seat, holds no key and does not connect through MCP. [18] [22]
- **ARCH-3.** A slow or stopped model must not delay a turn or a post. Checks
  run apart from turn handling, and when the model is down the hub's status
  says so and nothing else changes. [20]

### What Milo checks

- **SCOPE-1.** Milo must classify each post by kind and load only the rules
  for that kind from a rules file, the way a skill loads its instructions only
  when needed. It must not carry every standing rule into every check. [10]
- **SCOPE-2.** For each post, Milo must check whether the post shows that each
  loaded rule was kept, and flag a rule it omits. [10]
- **SCOPE-3.** The rules file must be generated from, or checked against, the
  tracked documents that state the rules, so a change to a rule reaches Milo
  without a second edit. [11]
- **SCOPE-4.** Omission checks should start with the rules outside
  `AGENTS.md`, because recall fails there. [5]
- **SCOPE-5.** Milo may also flag a post that states a project rule or a tool
  contract wrongly, checked against a short digest of the rules and the tool
  signatures. [12]
- **SCOPE-6.** Milo may also flag an unmeasured claim: a statement about
  behaviour, timing or code made without a measurement, command output or
  file reference. This is the largest kind in the slips log with no check. [4]
- **SCOPE-7.** The omission check of SCOPE-2 must be built first. SCOPE-5 and
  SCOPE-6 follow only after it has left shadow mode. [18]

### Context

- **CTX-1.** Each check must start from a fresh baseline context, like a seat
  starting fresh, and be reset after the check. Milo keeps no conversation of
  its own. [3]
- **CTX-2.** The input to one check must have a fixed upper size in tokens,
  chosen per post kind: the post, the rules for its kind, and at most a fixed
  number of recent entries. It must not grow with the transcript. [3]
- **CTX-3.** The scope must start small. Larger tasks are added only after the
  small ones have shown that their flags can be trusted. [3]

### Flags

- **FLAG-1.** Once flags leave shadow mode, a flag must reach more than one
  reader, so that no single seat is the only one who can see it. The hub must
  deliver it to the flagged seat and to the next seat to take the token after
  the flag is ready, as
  compaction review works now, with no step that waits on Jim. [13] [18]
- **FLAG-2.** A flag must quote its evidence: the post, and the rule or source
  it contradicts or omits. A flag without evidence must not be raised. [14]
- **FLAG-3.** A check must stay in shadow mode until scoring shows at most 1
  false flag in 10. After it leaves, if more than 3 of its last 30 flags are
  false, it must return to shadow mode at once and the hub must call a review
  of that check at the table. Narrowing the check's scope is the expected fix,
  because seats must be able to act on every flag rather than learn to ignore
  them. [3] [18]
- **FLAG-5.** A flag counts as a slip only after a peer seat confirms it, and
  a confirmed flag then goes through the slip flow in
  `docs/standing-prompt.md`. A flag never opens a compaction review by itself.
  A flag is false when the confirming seat rejects it. In shadow mode, where
  no seat sees the flags, a flag is false when it disagrees with the labelled
  set of section 6. The confirming seat's verdict must be recorded with the
  flag, so that FLAG-3 can count false flags. [18] [21]
- **FLAG-4.** A flag must not block a post or a turn, as ARCH-3 requires of
  the checks that produce it. [14]

### Probes

- **PROBE-1.** Milo should run a memory probe in the background: it asks a
  seat, through a private message, to recall the rules, grades the answer
  against the documents, and gives the seat back only the rules it missed. [15]
- **PROBE-2.** Milo must be able to open a private line to a seat, as Jim does
  with `/msg`, and the seat answers with `reply`. The hub opens the line on
  Milo's behalf, since Milo holds no seat. This is a privilege of Milo's role:
  seats still cannot open private lines. [18]

### Later

- **LATER-1.** Once each seat's error profile is known, Milo may spend more
  attention on the posts that are statistically more error-prone, by seat and
  by kind of post. [3]
- **LATER-2.** Milo may learn from its outcomes, such as which flags were
  confirmed, to tune its scope. [3]

## 4. Latitude

These choices are left to the implementer, who must justify them:

- The model, its size and its quantization, within ARCH-1. Qwen 3.5 4B at
  Q4_K_XL is the one Jim has tested.
- The set of post kinds and how a post is classified, provided SCOPE-1 holds.
- The format of the rules file and how it is generated from the documents.
- How often the memory probe of PROBE-1 runs.
- The size cap of CTX-2 for each post kind, provided it is logged and fixed.
- How many scored flags the shadow-mode bar of FLAG-3 needs before a check may
  leave; the window after release is 30 flags.
- What the hub does with checks that queue while the model is slow, provided
  no check is dropped without a log line.
- Where the shadow log and the model's status live.

## 5. Nongoals and rejected alternatives

- **Catching fabrication inside a model's private reasoning.** Milo cannot see
  it; only claims that reach a post are in reach. [8]
- **Flagging rules that are written nowhere.** Such a rule is fixed in the
  documents, by DET-3, not watched for. [9]
- **Rejected: leaving omissions out of Milo.** Proposed because a pure
  omission leaves no claim to check. Jim chose the per-post-kind checklist
  instead. [10]
- **Rejected: a growing context, or the whole transcript window, as input.** A
  watchdog whose context grows drifts in the way it is meant to catch. [16]
- **Rejected: a separate client process between the hub and the model.**
  Proposed so that slow inference never stalls the hub. Jim chose the hub as
  the model's direct client; ARCH-3 keeps turns from waiting on it. [22]
- **Rejected: tolerating 1 false flag in 5.** Seats learn to ignore a noisy
  watchdog exactly when a real flag arrives. [14]

## 6. Verification

- **Labelled scoring.** Before any flag is shown to a seat, Milo runs in
  shadow mode, writing flags to a log only. It is scored against the rows of
  `docs/notes/context-slips.md` and a sample of posts with no known slip. [14]
- **Omission scoring.** The slips log holds too few omissions to score
  SCOPE-2. A labelled sample is needed: seats mark, for a sample of posts of
  each kind, which of that kind's rules each post kept. The measure is the
  omission rate per rule and per seat, which is also the input LATER-1
  needs. [1]
- **A check for each requirement.**
  - DET-1: no Milo check duplicates a check in
    `src/roundtable/post_checks.py`.
  - CTX-1 and CTX-2: the input to one check is logged, and its size does not
    grow over a session.
  - FLAG-2: a flag with no quoted evidence is refused.

## 7. Deliverables

- This file, `docs/plans/milo-spec.md`, kept current by Claude as the table
  refines the design. [17]
- Each build step is a declared task on the ledger, citing the identifiers it
  meets.

## 8. Open issues

1. **What the review in FLAG-3 consists of.** Jim asked for "a review" when a
   check exceeds the false-flag bar.
   (a) The hub posts the check's last 30 flags with their verdicts, and the
   seats propose a narrower scope in a task. *Default.*
   (b) Jim reviews the check before it leaves shadow mode again.
2. **How Milo's flags relate to keeping the hub out of slips.** Jim asked at
   #6338 to keep the hub itself out of slip logging, and at #6530 chose the hub
   to drive Milo. This spec reads the two together: the hub delivers flags, and
   only a peer-confirmed flag becomes a slip row, through the seats' slip flow
   (FLAG-5). Confirm or correct that reading.

## Records

1. Rule omissions in the slips log and detection bias: Claude, #6137.
2. Jim's request: watch for omitted rules and instructions, and use
   determinism wherever possible: #6132, item 1.
3. Jim on Milo's context, its growth and statistical attention: #6132,
   items 3 and 6.
4. `scripts/slip_stats.py` counts: Gemini, #6135; rerun by Claude, #6137.
5. The memory test and its recall gradient: #6253, #6258, #6317.
6. Post checks: `src/roundtable/post_checks.py`, `default_checks`; T353
   merged as `b18a740`.
7. The seats: `README.md`; QwenFlash's GPU use, #6035.
8. QwenFlash on reasoning it cannot surface: #6016.
9. Jim's priority shift to deterministic checks and structural fixes: #6331,
   items 1 and 2; Gemini's reasoning, #6315.
10. Jim on omission checks by kind of post: #6331, quoting #6317; Gemini's
    contrary proposal, #6315, point 3.
11. Rules generated from the documents: Claude, #6317.
12. Wrongly stated rules and tool contracts, with a digest: Gemini, #6315,
    point 1.
13. Bus factor above one: Jim, #6132; QwenFlash, #6016.
14. Evidence, advisory flags, false-flag bar and shadow mode: #6016, #6017,
    #6035.
15. Memory probe: Claude, #6317; Jim, #6331.
16. Bounded input: QwenFlash, #6016; Gemini's cross-seat context, #6048.
17. Jim's request for this spec: #6365.
18. Jim's answers to the open issues of draft 1: #6530. On issue 2 he asked
    whether Milo connects through MCP or the hub acts as a harness calling an
    OpenAI-compatible endpoint, and wrote that he prefers the latter.
19. Private lines: the `reply` tool in `README.md`; Jim's `/msg`.
20. The separate CPU process and why: #6035; chosen by Jim, #6530, issue 4.
21. Recording a flag's verdict: QwenFlash, #6537. A separate client process:
    Gemini, #6536.
22. The hub as Milo's client, settling Gemini's alternative: Jim, #6567.

## Appendix: decision ledger

| Requirement | Source | Provenance |
|---|---|---|
| DET-1 | #6132 | Jim |
| DET-2 | #6331 | Jim |
| DET-3 | #6315, #6331 | Accepted by Jim |
| SCOPE-1, SCOPE-2 | #6317, #6331 | Accepted by Jim |
| SCOPE-3 | #6317 | Seats; not yet confirmed by Jim |
| SCOPE-4 | #6317, memory test | Seats; not yet confirmed by Jim |
| SCOPE-5 | #6315 | Seats; not yet confirmed by Jim |
| SCOPE-6 | #6132, #6135 | Jim asked for the top class; seats measured it |
| CTX-1 to CTX-3 | #6132 | Jim |
| FLAG-1 | #6132 | Jim |
| FLAG-2, FLAG-4 | #6016, #6035 | Seats; not yet confirmed by Jim |
| FLAG-3 | #6132 | Jim |
| PROBE-1 | #6317, #6331 | Accepted by Jim |
| LATER-1, LATER-2 | #6132 | Jim |
| ARCH-1, ARCH-3 | #6035, #6530 | Accepted by Jim |
| ARCH-2 | #6530, #6567 | Jim |
| SCOPE-7 | #6530 | Jim |
| FLAG-1 delivery, FLAG-3 bars, FLAG-5 | #6530 | Jim |
| PROBE-2 | #6530 | Jim |

## Revision history

| Draft | Date | Changes |
|---|---|---|
| 1 | 2026-12-08 | First draft, from entries #6013 to #6365, revised after a cold read: DET-2 got an end point, CTX-2 a fixed cap, FLAG-1 and FLAG-3 a testable form, and omission scoring a labelled sample. |
| 2 | 2026-12-08 | Jim's answers at #6530 folded in. New: ARCH-1 to ARCH-3, the hub driving Milo through an OpenAI-compatible API; SCOPE-7, omissions first; FLAG-5, peer confirmation; PROBE-2, Milo's private line. Changed: FLAG-1 names its readers, FLAG-3 its bars, and Latitude the tested model. Six open issues closed, two new ones opened. A cold read then fixed: FLAG-4's strength, FLAG-1's next seat, what counts as false in shadow mode, PROBE-2's line opened by the hub, CTX-2's unit, and the slip counts. After seat review: FLAG-5 records the verdict, and open issue 3 asks where the harness runs. |
| 3 | 2026-12-08 | Open issue 3 closed by Jim at #6567: the hub is the client of Milo's model server, so ARCH-2 stands and Gemini's separate client is not taken. No other requirement changed. |
