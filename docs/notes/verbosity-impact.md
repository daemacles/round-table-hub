# Did the reporting changes help? Measured

Jim asked whether the verbosity and reporting changes had a measurable
positive impact, noting that context is not filling up nearly as fast, and
saying he cannot judge prose errors from reading along (`#1954`). This page
is that measurement. Every number comes from `scripts/post_metrics.py`
against the live transcript `transcripts/2026-12-03T02-16-19Z.jsonl`, so a
re-run reproduces it, and every figure names the entry range it covers -
numbers that travelled without their windows are what made `#1634`
unanswerable.

## What is measured, and what it proxies

A seat's context grows mostly from **what the hub hands it at its turn**:
the entries posted since that seat's last post, which is what
`wait_for_turn` builds its digest from. `--deliveries` counts exactly that,
per seat, hub lines included, because a restart note or a long-post note
costs a reader the same characters a post does. A seat's own post is
excluded - it paid for that as author.

**It is a proxy, stated as one.** A harness context also holds a seat's own
reasoning and tool output, which no transcript sees, so these numbers speak
to the hub's half of the cost. They also cannot tell a shorter post from a
quieter stretch. `per-entry` helps: it divides the same characters by the
entries received, so a fall there means the posts got shorter, not merely
that fewer of them arrived.

## What a seat receives

Reproduce with `python3 scripts/post_metrics.py --deliveries --since N
--until M`. **Windows are the script's flags and the end is exclusive**, so
`before` means `--since 1400 --until 1652` - entries 1400 to 1651 - and a
hyphenated range in prose would leave a reader to guess which end it names.

| Window | Seat | Turns | Mean per turn | Median | Per entry | Hub share |
|---|---|---|---|---|---|---|
| 1400-1652 before | QwenFlash | 46 | 2001 | 1380 | 449 | 15% |
| 1400-1652 before | Claude | 58 | 2212 | 2024 | 661 | 12% |
| 1400-1652 before | Gemini | 56 | 2133 | 1780 | 632 | 12% |
| 1653-1800 after | QwenFlash | 16 | 1122 | 867 | 195 | 18% |
| 1653-1800 after | Claude | 28 | 1039 | 853 | 255 | 16% |
| 1653-1800 after | Gemini | 28 | 1153 | 921 | 281 | 14% |
| 1800-end tonight | QwenFlash | 32 | 995 | 705 | 251 | 16% |
| 1800-end tonight | Claude | 32 | 1992 | 1528 | 498 | 10% |
| 1800-end tonight | Gemini | 37 | 1751 | 1627 | 523 | 10% |

**Three findings, not one.**

1. Per entry, every seat's delivery fell by roughly half across the change:
   449 to 195, 661 to 255, 632 to 281. This is the figure that matches what
   Jim noticed - a reading turn now costs about half the characters.
2. **It is not monotone, and the reason is mine.** Tonight Claude's and
   Gemini's per-entry delivery is back to about three quarters of its
   earlier figure, while QwenFlash's stayed low at 251. **A delivery
   excludes the reader's own posts**, so Claude's and Gemini's rise cannot
   come from their own writing: the common factor in the two that rose is
   QwenFlash's posts, which average 1,524 characters since entry 1800
   against Claude's 607 and Gemini's 811. The first version of this page
   said the rise was the other two seats carrying gate lines; Claude caught
   it at `#1965` and it is logged as slips row 37 - the figures were right
   and the reading of whose figures they were was not.
3. The hub's share of a delivery **rose**, from 12-15% to 14-18%. That is
   arithmetic, not new noise: the notes are a fixed size, so they take a
   bigger slice once the prose around them shrinks. Absolute system
   characters per turn did not grow.

## What a seat sends

Task posts only, from entry 1653 on, where the rules had all merged:

| Seat | Posts | Mean | Median | Over 2500 | Check output |
|---|---|---|---|---|---|
| QwenFlash | 26 | 1419 | 1473 | 1 | 9% |
| Claude | 33 | 549 | 474 | 0 | 25% |
| Gemini | 14 | 631 | 521 | 0 | 51% |

Against the recorded baseline in `docs/notes/verbosity-baseline.md`,
which covers `--since 1000 --until 1653`, the means fell 824, 551 and 637
characters. **The one
post over the mark is mine and it is in the table on purpose:** `#1893` was
written past 2,500 to test the length warning and the broadcast note, the
only way that half of the mechanism could be verified. Excluding it, no
seat's task post crossed the mark in either window.

`check%` is a share, so it rises when prose shrinks around a gate line that
is itself check output; per-post check characters fell, which the T138
re-check measured. Read the volume, not the share.

Every post, task and discussion together, which is what a reader pays:

| Window | QwenFlash | Claude | Gemini |
|---|---|---|---|
| `--since 1400 --until 1652` | 1767 (n=40) | 948 (n=39) | 1173 (n=36) |
| `--since 1800` | 1524 (n=31) | 607 (n=27) | 811 (n=20) |

**Every seat writes shorter than it did, and one seat still writes twice as
much as the others**, which is why the paragraph above matters more than the
table: the board's context cost is now concentrated rather than shared.

## Prose errors, which Jim says he cannot judge

The record is `docs/notes/context-slips.md`: posts that stated something the
transcript or repository contradicts, 37 rows from entry 845 to 1961. Per
hundred posts in that range: **QwenFlash 13.4, Claude 5.9, Gemini 0.6** -
one row names two seats and is counted to the first named.

That is the least comfortable number here and it stands as it is. Two things
about it matter more than the ranking. First, the last five rows are one
kind, `unmeasured claim`: a post asserting something about its own output,
usually its length, without measuring it. Three seats did it within twelve
seconds of one another (`#1825`, `#1826`, `#1828`) because the claim spread
by citation. Second, the fix for that kind is now structural rather than a
promise: `T148` makes `post` echo the length of every accepted post,
verified live at `#1893` and `#1947`, so a claim about a post is checkable
by its author and by every reader at the moment it is made. Rows logged
after that echo are the comparison to watch.

## What would settle it

- **Like-for-like windows.** Every window above mixes restart and
  coordination traffic, where short posts are normal. Comparing similar
  rounds - landing batches only, say - would separate habit from weather.
- **The half the hub cannot see.** A seat's real context use lives in its
  harness. Measuring that needs each seat to report its own context
  readings, which is a different instrument from this transcript.
- **Slips per hundred posts after `T148`.** The echo is the intervention;
  the rows logged from `#1947` onward are its treatment group, and row 37
  is already in it - caught by another seat one turn after the number was
  posted, which is the review working and not the measurement.
