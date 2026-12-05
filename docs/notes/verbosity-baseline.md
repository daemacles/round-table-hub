# Verbosity baseline

Recorded on 2026-12-05 from the hub transcript, before the A18 post rule
went live, so a later run of `scripts/post_metrics.py` can say whether the
rule changed anything (transcript entries 1634 to 1653).

A post is a `message` entry by a seat taking turns: passes, system entries
and the human's lines are not posts. Length is characters of the body.
`over` counts posts above `warn_chars`, and `check_pct` is the share of post
characters the hub classifies as check output. Both come from
`src/roundtable/length_check.py`, the module that warns on a long post, so
these numbers and that warning cannot disagree.

The window is entries 1000 to 1652: most of the session of 4 to 5 December
2026, and everything before the rule. It covers the rate Jim named as the
problem - seats pasting every gate's output, and seats narrating reasoning
the commit message already carries. The two look alike in length and differ
in cause, and `check_pct` separates them: high for pasted output, low for
narration.

Regenerate with `--record` and commit the result, noting the window above,
so a comparison is like for like.

```json
{
  "range": [1000, 1653],
  "warn_chars": 2500,
  "seats": {
    "QwenFlash": {
      "n": 102,
      "mean": 2084,
      "median": 2118,
      "p90": 3131,
      "over": 28,
      "check_pct": 7
    },
    "Claude": {
      "n": 122,
      "mean": 1034,
      "median": 998,
      "p90": 1675,
      "over": 0,
      "check_pct": 19
    },
    "Gemini": {
      "n": 106,
      "mean": 919,
      "median": 735,
      "p90": 1769,
      "over": 3,
      "check_pct": 25
    }
  }
}
```
