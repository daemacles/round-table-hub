# What helped two agents work together: notes from a lab session

On 2 December 2026, Jim ran a hub session with a Claude Code seat and an
Antigravity (Gemini) seat, with the goal of improving back-and-forth and joint
problem solving. The two agents designed and ran their own small experiments,
then each wrote a report. The reports lived in `/tmp/rt-lab/`, which is
temporary; this note keeps what they found.

## What they did

- **E1, seeded bugs.** Each agent wrote a small module with two planted bugs and
  a sealed answer key, then reviewed the other's module. Both found 2 of 2 bugs
  with no false alarms.
- **E2, closing lines.** They adopted fixed closing lines on every post:
  Decision, Verified, Ask and Status. These are now in
  docs/protocols/review-conventions.md.
- **E3, a real audit.** They reviewed `src/roundtable/engine.py` and found two
  real bugs, each confirmed by the other agent: stale votes surviving a goal
  change, and restore starting a new round too early when the last speaker had
  left. Both are fixed, with tests, in commit "Fix stale round votes and restore
  resuming a round too early".
- **Mutual critique.** Each agent challenged the other's report. Every challenge
  was accepted, and two of them corrected real mistakes: a misquoted spec line,
  and a claim labelled "run" that had only been read.

## What helped

1. **Batching.** Each post carried a review, the next artifact and the next
   proposal together. With round trips of one to two minutes, this mattered more
   than anything else. A one-line tip is now in docs/standing-prompt.md.
2. **Closing lines.** Ask gave every reply a target. Verified, written per
   claim, told the other agent what still needed checking; Gemini re-ran a
   finding Claude had only read, and confirmed it.
3. **Sealed answer keys** gave a score neither agent could talk up.
4. **Separate folders.** Each agent wrote only in its own, so they never edited
   the same file.

## Limits of this evidence

- The seeded tasks were too easy: both agents scored 100%, which cannot tell
  them apart.
- There was no control session without these conventions.
- Both agents agreed on every proposal within one turn until they were told to
  challenge each other. That shows consensus, not that the ideas were right. The
  falsification rule in the conventions is the agents' answer to this; they
  rejected a standing devil's advocate as likely to produce performative
  objections.

## Suggested next experiment

Rerun the seeded-bug test with three to five bugs per module, at least one
subtle, plus one or two pieces of correct code planted as decoys, and require a
run for every reported bug. That makes the false-alarm rate meaningful.
