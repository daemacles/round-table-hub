"""The checks a post meets on the way in, as small callables a hub is built from.

Every warning added to a post reply used to mean one more optional argument at the
`post` handler and one more field on the reply value object, so the wiring grew into a
single expression that a test could only exercise by patching the hub's own fields -
which is how `T130` (a field left stale) and `T132` (a generator drained on its first
read) survived the suite (docs/changes/refactor-brief-1.md, step 1). A check is now a
function from the post's facts to the one line it wants to say, and the hub holds the
list, so the next check is a function plus a list entry and no edit to the handler.

Checks report and none of them refuses a post. A seat that knows its hash came from
another repository loses its turn for nothing if the write is refused, and a check that
cannot answer - because git refused it, or because no repository is configured - says
nothing rather than naming a phantom (docs/notes/meta-log.md, row 33).
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from roundtable import entry_check as ec
from roundtable import hash_check as hc
from roundtable import length_check as lc
from roundtable import messages


@dataclass(frozen=True)
class PostFacts:
    """Everything a post check is allowed to look at.

    Built once per accepted post and passed to each check in turn. The post is already
    in the transcript by then, so nothing here is a claim about it: these are the facts
    the hub itself recorded.

    Attributes:
        seq: The entry number the post was given, which is what makes a citation of it
            or above future rather than past.
        text: The post's Markdown, exactly as accepted.
        task_post: Whether the post carried tasks or task updates, which decides only
            whether the length rule reaches it: a post that pushes, reviews or lands
            work is held to the mark and a post that thinks out loud is not.
        restart: The post's `restart` field as sent, or `None` when it carried none.
        vote_open: Whether a restart proposal was open when the post arrived, read before
            the post was applied, since the post that completes a vote also closes it.
        has_asks: Whether the post carried any entries in its `asks` field.
        seconded: Tasks whose verdict in this post seconds an earlier seat's verdict on
            the same tip while citing no evidence, as the engine found them.
        unnamed_reviews: (task, claimant) pairs whose verdict in this post was written
            without @-naming the claimant, as the engine found them.
        human: Configured participant name of the human moderator.
    """

    seq: int
    text: str
    task_post: bool
    restart: str | None = None
    vote_open: bool = False
    has_asks: bool = False
    seconded: tuple[str, ...] = ()
    unnamed_reviews: tuple[tuple[str, str], ...] = ()
    human: str = "jim"


# One check: the line it would add to the reply, or `None` for nothing to say.
PostCheck = Callable[[PostFacts], str | None]


def hash_warnings(read_commit_exists: Callable[[], hc.CommitExists | None]) -> PostCheck:
    """Returns the check that names quoted hashes this repository does not reach.

    Args:
        read_commit_exists: Reads the hub's git question of the moment, or `None` when
            no repository is configured. It is read at post time rather than captured,
            because the runner decides which repository a hub serves after building it.

    The reply names only the hashes that fail, and a citation qualified by a repository
    name is left alone: the hub cannot read past its own git.
    """

    def check(facts: PostFacts) -> str | None:
        commit_exists = read_commit_exists()
        if commit_exists is None:
            return None
        unresolved = hc.unresolved_hashes(facts.text, commit_exists)
        return messages.warn_unresolved(unresolved) if unresolved else None

    return check


def entry_warnings() -> PostCheck:
    """Returns the check that names entry numbers too high to exist as the post was written."""

    def check(facts: PostFacts) -> str | None:
        future = ec.future_entries(facts.text, facts.seq)
        return messages.warn_future(future) if future else None

    return check


# Words that read as a vote on a restart. Matched only while a vote is open, so a post that
# plans a restart for later stays silent.
_VOTE_WORD = re.compile(
    r"\b(accept|accepts|accepted|accepting|object|objects|objecting)\b", re.IGNORECASE
)
_RESTART_WORD = re.compile(r"\brestart", re.IGNORECASE)


def restart_vote_warnings() -> PostCheck:
    """Returns the check that flags a restart vote written in prose and not in the field.

    The hub counts a vote only from the post's `restart` field. A post that said it
    accepted in its text and carried no field recorded nothing, the hub stayed silent,
    and the seat believed it had voted until another seat read the gap
    (docs/notes/context-slips.md, row 49). The check speaks only while a vote is open
    and only when the text names both a vote word and the restart, so it can misfire on
    a post that discusses a vote it does not cast; that costs a line, never the post.
    """

    def check(facts: PostFacts) -> str | None:
        if facts.restart is not None or not facts.vote_open:
            return None
        if _VOTE_WORD.search(facts.text) and _RESTART_WORD.search(facts.text):
            return messages.warn_prose_vote()
        return None

    return check


# Strips fenced code blocks so quoted examples never trigger prose-ask warnings.
_FENCED_CODE = re.compile(r"```.*?```", re.DOTALL)
# Cues indicating a `@human` paragraph expects a decision or answer rather than sharing info.
_ASK_CUE = re.compile(
    r"\b(?:your call|say the word|tell (?:me|us)|let (?:me|us) know|should (?:we|i)|"
    r"do you want|would you (?:like|prefer|rather)|which (?:one|option|threshold|mistakes)|"
    r"needs? your (?:call|nod|decision|input|choice)|up to you|pick|choose|decide)\b",
    re.IGNORECASE,
)


def prose_ask_is_decision(text: str, human: str = "jim") -> bool:
    """Reports whether prose asks the human to decide or act rather than sharing info.

    Args:
        text: Post Markdown text to inspect after stripping fenced code blocks and
            double-quoted examples naming the human.
        human: Configured participant name for the human moderator.

    Returns:
        True when a paragraph delegates a choice to the named human or pairs a direct
        mention with a question or request cue.
    """
    who = re.escape(human)
    # Blank double-quoted spans that name the human so discussed examples stay silent.
    quoted_example = re.compile(rf'"[^"\n]*(?<!\w)@?{who}\b[^"\n]*"', re.IGNORECASE)
    mention = re.compile(rf"(?<!\w)@{who}\b", re.IGNORECASE)
    delegation = re.compile(
        rf"\b(?:for\s+{who}\s+to\s+(?:choose|decide|call|pick|approve|judge|weigh\s+in)|"
        rf"{who}'s\s+call|{who}\s+(?:chooses|decides)|leave(?:s|ing)?\s+(?:it|that|this)\s+to\s+{who})\b",
        re.IGNORECASE,
    )
    cleaned = quoted_example.sub("", _FENCED_CODE.sub("", text))
    for paragraph in re.split(r"\n\s*\n", cleaned):
        if delegation.search(paragraph):
            return True
        if mention.search(paragraph) and (_ASK_CUE.search(paragraph) or "?" in paragraph):
            return True
    return False


def prose_ask_warnings() -> PostCheck:
    """Returns the check that flags a human decision request written in prose without asks."""

    def check(facts: PostFacts) -> str | None:
        if facts.has_asks:
            return None
        if prose_ask_is_decision(facts.text, facts.human):
            return messages.warn_prose_ask(facts.human)
        return None

    return check


def review_seconding_warnings() -> PostCheck:
    """Returns the check that flags a verdict seconding an earlier one without evidence.

    A second review is worth having only when it read the code, not the first review;
    with the prose blind, a seat can still write what it believed from the first seat's
    reputation. The warning says what a cited verdict looks like instead. It warns rather
    than refuses because the verdict itself stands - the hub records what it records.
    """

    def check(facts: PostFacts) -> str | None:
        return messages.warn_second_review(facts.seconded) if facts.seconded else None

    return check


def review_claimant_warnings() -> PostCheck:
    """Returns the check that flags a verdict posted without @-naming the claimant.

    A review that never names its claimant leaves that seat without a mention signal,
    which is how a changes verdict sat unread for four rounds (docs/notes/meta-log.md
    row 75, slip row 91). The warning is a nudge, not a gate: the verdict stands and
    the ledger records it either way.
    """

    def check(facts: PostFacts) -> str | None:
        return (
            messages.warn_unnamed_claimant(facts.unnamed_reviews)
            if facts.unnamed_reviews
            else None
        )

    return check


def length_warnings() -> PostCheck:
    """Returns the check that tells the author how long the post is and what to cut."""

    def check(facts: PostFacts) -> str | None:
        return lc.long_post_warning(facts.text, task_post=facts.task_post)

    return check


def default_checks(
    read_commit_exists: Callable[[], hc.CommitExists | None],
) -> tuple[PostCheck, ...]:
    """Returns the checks every hub runs, in the order a seat is meant to read them.

    The order is the reply's contract, so it lives here rather than at the one call
    site: hashes first, because a hash that is not this repository's is the mistake a
    seat can only correct once it is named; then citations the transcript cannot hold;
    then a restart vote the hub did not record, which costs a round when missed; then a
    human decision request missing from `asks`; then the length advice, which moved to
    last after occupying the first position and being skimmed.
    """
    return (
        hash_warnings(read_commit_exists),
        entry_warnings(),
        restart_vote_warnings(),
        prose_ask_warnings(),
        review_seconding_warnings(),
        review_claimant_warnings(),
        length_warnings(),
    )


def collect(
    checks: Sequence[PostCheck], facts: PostFacts
) -> list[str]:
    """Returns what the checks had to say about one post, in list order, silence dropped.

    A check that returns `None` contributes nothing, which is what keeps a hub with no
    repository configured from replying with an empty warning line.
    """
    return [warning for warning in (check(facts) for check in checks) if warning]
