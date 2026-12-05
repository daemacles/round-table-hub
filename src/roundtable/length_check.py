"""Says when a post runs long, and which kind of text made it long.

Posts about tasks, reviews and landings grew through the night of 4 to 5 December
2026: seats pasted every check's output line and narrated reasoning that the
commit message and the ledger already carry (transcript entries 1634 to 1653).
The agreed remedy is to report by exception - what failed, what surprised you,
and your judgement - and this check is its just-in-time half: it costs nothing
until a post crosses the mark, and then it names the category to cut rather than
saying only that the post is long (entry 1650).

The check only warns, like the hash and entry checks beside it; a long post can
be the right post.
"""

import re

# Above this many characters a post draws the warning. It sat at the 90th
# percentile of the 774 non-pass posts before the rule (transcript entry 1642),
# so it fires on about one post in ten at the old rate.
WARN_CHARS = 2500

# A line that reports a gate's result rather than a finding: test counts, linter
# and guard summaries, and the scope and expectation checks. These are the lines
# that rerunning the checks reproduces, so a post need not carry them.
_CHECK_LINE = re.compile(
    r"\d+ (passed|failed)( in [\d.]+s)?"
    r"|All checks passed"
    r"|nothing removed"
    r"|no findings"
    r"|markdown wrap:"
    r"|no lines over \d+ columns"
    r"|ruff (check|format)"
    r"|check_\w+\.py"
    r"|git diff (--stat|--name-only)",
)


def check_output_chars(text: str) -> int:
    """Returns how many of a post's characters sit on lines that report a check result.

    Args:
        text: The post's Markdown.
    """
    return sum(len(line) for line in text.splitlines() if _CHECK_LINE.search(line))


def long_post_warning(text: str, task_post: bool) -> str | None:
    """Returns the warning for a long task post, or nothing for any other post.

    Only task posts are held to the mark. A post that pushes, reviews, lands or opens
    work is the kind that had grown, and git and the ledger already hold most of what
    it used to carry; a discussion post may need its length to think a problem through
    (transcript entries 1718 to 1721). The post's own ledger fields decide which it is,
    so no seat labels it.

    Args:
        text: The post's Markdown, as accepted.
        task_post: Whether the post carried tasks or task updates. A post with only
            asks, closes or a restart vote is discussion.

    Returns:
        One line naming the post's length and the larger of its two kinds of
        surplus: check output a rerun reproduces, or prose that belongs in the
        commit message. `None` for a discussion post, or one within `WARN_CHARS`.
    """
    total = len(text)
    if not task_post or total <= WARN_CHARS:
        return None
    if _mostly_check_output(text):
        cut = (
            f"{check_output_chars(text):,} of them are check-output lines a rerun "
            "reproduces; give failures only"
        )
    else:
        cut = (
            "most of it is prose; reasons and implementation detail belong in the "
            "commit message"
        )
    return (
        f"This post is {total:,} characters, over the {WARN_CHARS:,} mark, and {cut}. "
        "Report what failed, what surprised you, and your judgement."
    )


def long_post_note(name: str, seq: int, text: str, task_post: bool) -> str | None:
    """Returns the hub's note to every seat about a long task post, or nothing.

    The poster's own warning reaches only the poster, while every other seat reads
    the long post and can take it as the norm; one seat's long post tends to pull the
    others' up (Jim, transcript entry 1779). So the same trigger also puts one line
    in the transcript, which every seat's next delivery carries.

    Args:
        name: The seat that posted.
        seq: The entry number the post was given.
        text: The post's Markdown, as accepted.
        task_post: Whether the post carried tasks or task updates; see
            `long_post_warning`.

    Returns:
        One line naming the seat, the entry, its length and which kind of text made
        it long, or `None` whenever `long_post_warning` would give nothing.
    """
    if long_post_warning(text, task_post) is None:
        return None
    kind = "check output" if _mostly_check_output(text) else "prose"
    return (
        f"{name}'s task post #{seq} is {len(text):,} characters, over the "
        f"{WARN_CHARS:,} mark, mostly {kind}. A reminder to every seat: report by "
        "exception."
    )


def _mostly_check_output(text: str) -> bool:
    """Says whether dropping a post's check-output lines covers at least half its overshoot.

    When it does, the length came from pasted results a rerun reproduces; otherwise
    it is prose, which no check record can replace.
    """
    return check_output_chars(text) * 2 >= len(text) - WARN_CHARS
