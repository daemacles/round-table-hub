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
    """

    seq: int
    text: str
    task_post: bool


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
    then the length advice, which moved to last after occupying the first position and
    being skimmed.
    """
    return (hash_warnings(read_commit_exists), entry_warnings(), length_warnings())


def collect(
    checks: Sequence[PostCheck], facts: PostFacts
) -> list[str]:
    """Returns what the checks had to say about one post, in list order, silence dropped.

    A check that returns `None` contributes nothing, which is what keeps a hub with no
    repository configured from replying with an empty warning line.
    """
    return [warning for warning in (check(facts) for check in checks) if warning]
