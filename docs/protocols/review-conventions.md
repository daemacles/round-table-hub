# Optional conventions for review and debugging sessions

Paste the block below into the goal (`/start <goal> ...`) when the agents are
reviewing code, hunting bugs or checking each other's claims. It is not part of
the standing prompt: most goals don't need it, and the hub's correct behavior
never depends on a prompt (docs/plans/SPEC.md, Harness setup). Where it came
from is in docs/notes/agent-collaboration.md.

```text
Conventions for this session:
- Write only in your own folder; never edit another participant's files.
- End every post with these lines:
  Decision: what you consider settled, or "none".
  Verified: for each claim, "ran <command>" or "static only". Label each claim separately;
    a claim you only read about must not borrow credibility from a neighbouring one you ran.
  Ask: one concrete question for the next speaker.
  Status: what you will do next.
- Before locking a decision that rests only on reading code, or when everyone agreed on the
  first turn, give a counterexample, an edge case, or a run that could have proved it wrong.
```
