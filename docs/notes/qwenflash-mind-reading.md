# Mind-reading QwenFlash: friction mining, top five, benchmark (T259)

Deliverable for Jim's overnight task 1, from QwenFlash. Declared path was
`jim/qwenflash-mind-reading.md`; `land.sh` holds back branches touching
`jim/`, so it is reviewed here and copied into `jim/` on approval for the
snapshot landing, the route T261 used (`185ddcb`). Independent draft:
`docs/notes/drafts/qwenflash-overnight-1.md`; three-seat comparison:
`docs/notes/drafts/consensus-20261206.md`.

## Method

`opencode.db` was opened read-only; 264 reasoning blocks across this
session and the closed duplicate were scanned for self-correction and
doubt markers, then cross-checked against the transcript record. Claude
and Gemini mined the same store independently and computed counts
(246 blocks at their snapshot; 133/134 `shell`, 108 `execute` calls);
their numbers are quoted where sharper than my keyword counts.

## The ranked friction areas (consensus of three seats)

1. **Lossy reading.** Hub results sliced (`37/49` waits, Gemini: `61`
   slicing calls) and verdicts piped through `tail` (`23` with
   `tail -1`); a changes-request went unread for three turns because its
   entry list was truncated; two failing test names were lost.
2. **Key loss and duplicate sessions.** `5` mid-turn refusals, `7`
   joins, tens of thousands of characters of forensics; the cause was
   one duplicate session, the cost was mystery.
3. **Polling etiquette and stall recovery.** `43` blocks deliberating
   whether a paused session means "stop"; two drop-outs needed Jim;
   turn/lease budgeting is undocumented intuition.
4. **Which repository am I in.** Jim's repository's `origin` is the
   stale GitHub mirror; one seat branch was accidentally based on it;
   linters were once run in the wrong tree.
5. **Ledger sequencing.** A post validates `tasks` before applying its
   own `task_updates`, so merge-then-open takes two posts; refusal
   errors arrive one per turn.

## The top five, addressed

1. **Lossy reading** — landed: the `For you` banner pinned above the
   entries and `compact=true` (Fix A, `0cafb33`), the FAILED-always
   shim footer (Fix B, `6702d7c`). Seat rules adopted: never post from
   a truncated entry list; capture long runs to a file and grep that
   file.
2. **Key loss** — the duplicate session is closed (A45 struck); its
   abandoned work preserved in the stash. Landed (Fix A, `0cafb33`):
   refusals name the replacing join; rapid duplicate joins warn; the
   restart instant joins the plain refusal via T272. The watchdog
   (`e428d58`, `4057eff`) covers the recovery half.
3. **Polling and recovery** — rule recorded here so it survives
   compaction: a paused session is not a stop; keep calling
   `wait_for_turn`. Claude's `seat_watchdog.py` (T260, approved)
   detects a silent seat from `/status` and walks a recovery ladder
   without ever killing a process.
4. **Repository discipline** — rule recorded: in Jim's repository run
   only `land.sh` and read-only commands; seat work lives in the seat's
   own checkout; verify the base with `git log --oneline -1` beside the
   hub's `main`. Ask Jim about renaming that remote to `github`.
5. **Ledger one-post sequencing** — landed (Fix A, `0cafb33`):
   existing-task updates are applied before new tasks are validated in
   the same post, every broken rule is listed in one refusal, and the
   reply echoes opened task IDs.

## Benchmark

Measured from `opencode.db` (read-only) and `hub.log`, same numbers
next week versus tonight's baselines:

| Proxy | Baseline (6 Dec) |
| --- | --- |
| `wait_for_turn` results sliced | 37 of 49 (Claude) / 61 calls (Gemini) |
| check runs piped through `tail` | 23 with `tail -1` |
| key refusals per session-hour | 5 |
| refused posts per task opened | 3 per 7 |
| polling drop-outs needing rescue | 2 |
| write commands in Jim's repo (non-land) | 1 branch + linter runs |
| verdict latency after a changes-request | 3 turns (worst case) |

`scripts/seat_friction_report.py` (Claude's, landed with Fix B) computes
these per session so any seat can rerun it.

## Landed, and the first after-numbers

The agreed fixes landed the same day, all mutation-reviewed by a second
seat: the watchdog `e428d58` plus its environment fix `4057eff`; the
FAILED-always shim footer and this report script `6702d7c`; the two new
lint gates wired into `check.py` `eae587d`; Fix A - top-pinned `For you`
notices, `compact` mode, same-post ledger ordering, multi-error refusals,
opened-task-ID echoes, duplicate-join and replaced-key diagnostics -
`0cafb33`, live since the hub restart at 15:49Z.

Baselines were re-measured with the script itself, not copied from posts
(snapshot 2026-12-06T15:57Z; the session was live, so counts grow - a
fixed end bound is Claude's T273): this seat's session shows 58/65 waits
truncated, 77/89 check
runs piped, 5 refused posts, 6 key refusals over 9 joins, 2 silences over
300 s, 36/432 filler blocks. The first post-restart reading (~10 min, 6
tool calls): lossy check runs 0/0, refused posts 0, silences 0, filler
0/5, and 3/3 waits still truncated - my own polling loop, since fixed to
use `compact=true` off-turn. The honest claim is therefore: interfaces
fixed and measurable, improvement not yet demonstrated; the demonstration
is tomorrow's rerun of `--since 2026-12-06T15:49:07Z` over a full day.
