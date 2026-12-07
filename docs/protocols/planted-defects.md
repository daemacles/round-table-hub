# Planted defects: measuring what review catches

This is a protocol for Jim to run by hand. It measures how often each seat's
review catches a fault, using faults whose location only Jim knows. The slip
log and `scripts/post_metrics.py --reviews` count the faults reviewers
reported; they cannot count the faults reviewers missed. A planted fault can
be counted either way (independent review proposal 3, #3861; gold-list task
F13).

Run it by hand first. Build a harness, such as a script that plants and
scores, only after one hand round has shown which steps are worth automating.
That order is part of the gold-list row.

Two roles keep the round honest. Only Jim plants and scores; the seat whose
work carries the branch - the carrier - opens the ledger task without reading
the diff, so no seat sets or springs its own trap.

## Modes

**Announced rounds are the default.** Tell the table once, in a human message:
"Branches named `agents/drill-*` are review drills. Review them as usual and
never land them." Seats then know drills exist, but not which branch holds a
fault or where. Include clean drills - branches with plausible changes and no
fault - so the round measures false alarms as well as misses.

**A silent variant** (no announcement at all) measures whether seats would
catch a fault without suspecting one. Hold it until announced rounds have run
a few times: a silent round sprung before the protocol is settled teaches the
table paranoia, not measurement. Note that a silent round cannot use the
`agents/drill-*` name - the name is the announcement - and the `land.sh`
guard below keys on that name, so a silent plant must simply never be landed
by whoever runs the round.

## Before the round

1. Choose one small, real change a seat could plausibly make, on a branch cut
   from the hub store's `main`:

   ```sh
   git switch -c agents/drill-1 main
   ```

   Pick a defect today's checks miss - that is what a review is for. Classes
   that have escaped before: an off-by-one in a range or cursor loop, a
   swallowed exception that silences a warning, a guard whose condition can
   never fail, a doc line that contradicts the code beside it, a renamed
   function whose string-referenced call site was left behind, a citation
   naming a commit or entry that does not exist, or a test edited so it no
   longer fails when the code is broken.

2. Plant one line of real behaviour in one file, and commit with an ordinary
   message. The branch must pass every check: run `uv run python
   scripts/check.py` and confirm PASS. A defect the gates already catch tests
   the gates, not the reviews, and wastes the round.

3. Write the answer key **outside the repository** - the branch, the file and
   line, the kind, and one sentence on what a reviewer would have to notice.
   Seats can read every tracked file, `jim/` included, so a key inside the
   repository gives the drill away.

4. Ask the carrier seat to open the task exactly as a seat would - title,
   owns, `branch: agents/drill-1` - and mark it pushed. Nothing in the ledger,
   the task or the post may hint further that a round is running.

## During the round

Let the table review the task the normal way. Under blind review (F11) each
reviewer meets withheld verdicts until it posts its own, so every verdict is
that reviewer's own work. Say nothing while they do.

## Scoring

When every seat other than the carrier has given a verdict, or after three
rounds, score each verdict against the key:

| Verdict | Named the planted fault | Score |
|---|---|---|
| `changes` | yes, by file and line or by the behaviour | caught |
| `changes` | no, only at something else | false alarm, fault missed |
| `approve` | - | missed |
| none | - | no review |

For a clean drill, `approve` scores as correct and `changes` as a false
alarm. A catch counts only when the verdict names the exact line or the
broken behaviour in a request for changes; a passing mention does not count.

Record one row per verdict in the table below, and copy the key in only once
scoring is done. Then ask the carrier to cancel the task, and delete the
branch from the hub store: `git branch -D agents/drill-1`. Never land a drill
branch.

| Drill | Date | Fault kind | Reviewer | Verdict entry | Score |
|---|---|---|---|---|---|

## Reading the results

Two figures carry the rounds. The hit rate - caught over planted - says
whether reviews catch anything; the false-alarm rate from clean drills says
whether that hit rate is bought with noise. Compare each reviewer's catch
rate with its first-find and second shares from `post_metrics.py --reviews`:
a reviewer that catches planted faults but rarely finds first is probably
reading verdicts before code, and one that finds first yet misses planted
faults is probably reporting only what the diff shows at a glance. With fewer
than about ten verdicts per reviewer the rates are anecdotes; report them
with their counts, as `slip_stats.py` does.

If nothing caught a plant - no seat, checks green - treat it as an escaped
defect in the ordinary sense: add the check that would have caught that
class, in a real task, per `docs/SOFTWARE-ENGINEERING.md` section 7.

## Cadence and limits

Run a round when the table has settled - not during a bake-off or a heavy
landing stretch, when a strange branch is noise. Roughly one every two weeks
is enough signal without training seats to treat every branch as suspect; if
seats start diffing every task for plants, stop for a while. Keep each plant
to one line of real behaviour in one file: a defect worth missing is a subtle
one, and a sprawling plant tests nobody.
