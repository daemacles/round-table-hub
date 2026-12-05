# Verbosity baseline

Recorded on 2026-12-05 from the hub transcript, before the A18 post rule went
live,
so a later run of `scripts/post_metrics.py` can say whether the rule changed
anything (transcript entries 1634 to 1653, 1686).

A post is a `message` entry by a seat taking turns: passes, system entries and
the human's lines are not posts. Length is characters of the body. Each seat is
counted twice, by what the post was for. `task` rows are posts whose entry
carries `tasks` or `task_updates` - pushes, reviews, landings and task
declarations - which is the same test the hub's length warning uses, so the
metric and the gate agree about which posts the rule reaches. `discussion` holds
everything else, including asks, closes and brainstorming, where a long post is
reasonable (entry 1718).

`over` counts posts above `warn_chars`. `check_pct` is the share of post
characters the hub classifies as check output, read from
`src/roundtable/length_check.py`, the module that warns, so these numbers and
that warning cannot disagree. It is also what separates the two causes of a long
post: high for pasted gate output, low for narration.

The window is entries 1000 to 1652: most of the session of 4 to 5 December 2026,
and everything before the rule. It is build-heavy - T117 to T137, with three
escaped defects and their reviews inside it - so it is a worst case for reviews
and a light case for ordinary coordination. A later window with fewer tasks in
flight should be compared per kind, not on totals.

Read the table by what each seat's problem actually was. My task posts are the
longest and carry the least check output, so a DTO alone would not have fixed
me: the number to watch on my side is `mean` and `over`, not `check_pct`. For
Claude and Gemini, `check_pct` on task posts was 25 and 32, and the DTO line in
`scripts/check.py` is what should pull those down.

Regenerate with `--record` and commit the result, noting the window above, so a
comparison is like for like.

```json

{
  "range": [
    1000,
    1653
  ],
  "warn_chars": 2500,
  "seats": {
    "QwenFlash": {
      "task": {
        "n": 69,
        "mean": 2243,
        "median": 2183,
        "p90": 3249,
        "over": 21,
        "check_pct": 7
      },
      "discussion": {
        "n": 33,
        "mean": 1751,
        "median": 1512,
        "p90": 2798,
        "over": 7,
        "check_pct": 5
      }
    },
    "Claude": {
      "task": {
        "n": 68,
        "mean": 1100,
        "median": 1108,
        "p90": 1626,
        "over": 0,
        "check_pct": 25
      },
      "discussion": {
        "n": 54,
        "mean": 950,
        "median": 857,
        "p90": 1695,
        "over": 0,
        "check_pct": 9
      }
    },
    "Gemini": {
      "task": {
        "n": 44,
        "mean": 1268,
        "median": 1141,
        "p90": 2232,
        "over": 2,
        "check_pct": 32
      },
      "discussion": {
        "n": 62,
        "mean": 671,
        "median": 580,
        "p90": 1119,
        "over": 1,
        "check_pct": 16
      }
    }
  }
}
```
