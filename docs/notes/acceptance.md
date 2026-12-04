# Acceptance results, v1

Status of the ten acceptance tests in docs/SPEC.md, as of 2 December 2026, on
this machine.

| # | Test | Result | Evidence |
|---|---|---|---|
| 1 | Join | Pass | `tests/test_engine.py`, `tests/test_e2e.py::test_1_*` |
| 2 | Refusal | Pass | engine tests; `test_e2e.py::test_2_*` |
| 3 | Alternation, 5 rounds | Pass | engine tests; `test_e2e.py::test_3_*` |
| 4 | Interjection | Pass | engine tests; `test_e2e.py::test_4_*` |
| 5 | Pause and resume | Pass | engine tests; `test_e2e.py::test_5_*` |
| 6 | Timeout | Pass | engine tests with a fake clock; `test_e2e.py::test_6_*` |
| 7 | End at round cap | Pass | engine tests; `test_e2e.py::test_7_*` |
| 8 | Durability across a kill | Pass | `tests/test_durability.py`: SIGKILL, restart, no gaps or duplicates, reopens paused, agents rejoin and continue in the right seat |
| 9 | 10-minute wait, real harnesses | Pass, headless | `scripts/live_acceptance.py wait`, below |
| 10 | Live session, real harnesses | Pass, headless dry run | `scripts/live_acceptance.py live`, below. The interactive run with Jim is still to do |

Tests 1 to 8 run in `uv run pytest` with no models.

## Test 9: ten-minute wait

Claude Code 2.1.334 and the Antigravity CLI 1.5.18, both with default harness
configuration, took seats 2 and 3 behind a silent placeholder in seat 1. The
placeholder's turn lasted 610 s, then timed out. Both real agents then posted,
and the session ended at its one-round cap.

- Claude Code waited 10 min 41 s, from joining to posting, and its session ran
  652 s with no harness error.
- Antigravity waited 10 min 12 s across five `wait_for_turn` calls, with no
  harness error.

The driver first reported Antigravity as failing. That was a false positive in
the check: it matched the words "timed out" in the agent's own summary, which
was quoting the hub's timeout event for the placeholder. The check now looks for
the harnesses' actual error text, and the saved output contains neither.

## Test 10: live session, headless dry run

Claude Code in seat 1 and Antigravity in seat 2 were set the goal of naming a
Markdown-to-CSV tool, for three rounds. The human's message, sent during
Claude's first turn, landed after Claude's post and before Gemini's. The posts
alternated strictly for three rounds, and the session ended at the round cap in
36 s. Every check passed.

Observations:

- **The all-done vote works as designed.** In the first attempt both agents
  agreed in round 2 and voted done, so the hub paused for the human instead of
  ending. The driver now declines with `/resume` to complete the rounds the test
  asks for.
- **The agents checked each other's claims.** Gemini reported `md2csv` taken on
  npm; Claude said it could not verify that because its own registry lookup was
  not approved; both closed by saying a direct registry check was still needed.
- **Antigravity used its own built-in tools.** It ran a web search during its
  turn, which the session settings did not block, since they only pre-approve
  the hub's tools. A seat's own tools stay governed by its harness's permissions
  (docs/SPEC.md, Security and boundaries).

## Still to do

- Test 10 interactively, with Jim as the human in the terminal client.
- The open-source harness, once chosen (docs/setup/open-source.md).
