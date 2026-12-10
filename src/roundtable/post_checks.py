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
from roundtable import repo_check as rc
from roundtable import tasks as tasks_mod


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
        unnamed_reviews: Pairs of task identifier and claimant whose verdict in this post
            was written without naming the claimant, as the engine found them.
        human: Configured participant name of the human moderator.
        speaker: Participant name of the seat that authored this post.
        last_pause_seq: Sequence number of the latest settled pause before this post,
            or zero when none precedes it.
        merged_tasks: Task identifier and merge entry number pairs for every merged task.
        latest_return: Event type and entry number of the speaker's newest return event,
            or empty when no return precedes this post.
        stretch_returns: Distinct return event types recorded for the speaker since the
            latest settled pause before this post.
        task_statuses: Task identifier and current status pairs across the full ledger.
        active_owns: Repository paths declared on unmerged and uncancelled ledger tasks.
        participants: Seat names and human moderator name recognized in credit clauses.
        previous_last_seq: Highest entry number in the linked earlier session, or
            `None` when this session follows no earlier one.
        unseen_entries: Unread message and pass sequence numbers visible to the speaker
            right before the post was applied, in transcript order.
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
    speaker: str = ""
    last_pause_seq: int = 0
    merged_tasks: tuple[tuple[str, int], ...] = ()
    latest_return: tuple[str, int] | None = None
    stretch_returns: tuple[str, ...] = ()
    task_statuses: tuple[tuple[str, str], ...] = ()
    active_owns: tuple[str, ...] = ()
    participants: tuple[str, ...] = ()
    previous_last_seq: int | None = None
    unseen_entries: tuple[int, ...] = ()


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


def prev_entry_warnings() -> PostCheck:
    """Returns the check that flags earlier-session citations outside range."""

    def check(facts: PostFacts) -> str | None:
        bad = ec.invalid_previous_entries(facts.text, facts.previous_last_seq)
        return (
            messages.warn_invalid_previous(bad, facts.previous_last_seq)
            if bad
            else None
        )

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


# Fenced code blocks and single-line double-quoted spans are masked so quoted examples stay quiet.
_CODE_FENCE = re.compile(r"^ {0,3}(```|~~~).*?(?:^ {0,3}\1[ \t]*$|\Z)", re.MULTILINE | re.DOTALL)
_DOUBLE_QUOTED = re.compile(r'"[^"\n]*"')
_CLAUSE_SPLIT = re.compile(r"[\n.!?]+")
_TASK_ID = re.compile(r"(?<![A-Za-z0-9_])T(\d+)(?![A-Za-z0-9_])")
_PAUSE_WINDOW = re.compile(r"\bsince\s+(?:the\s+)?last\s+pause\b", re.IGNORECASE)
_PAUSE_NEGATION = re.compile(
    r"\b(?:not\s+since|before\s+(?:the\s+)?(?:last\s+)?pause|"
    r"prior\s+to\s+(?:the\s+)?(?:last\s+)?pause)\b",
    re.IGNORECASE,
)
_MERGE_VERB = re.compile(r"\b(?:merged|landed)\b", re.IGNORECASE)
_CLAIMED_NEW_KEY_SUFFIX = (
    r"\b[^.\n,;:]{0,30}\b(?:rejoined|reclaimed|back|returned)\b[^.\n]{0,45}\b(?:new|fresh)\s+key\b"
)
_CLAIMED_KEPT_KEY_SUFFIX = (
    r"\b[^.\n,;:]{0,30}\b(?:kept\s+(?:its|the|our)\s+key|back\s+with\s+the\s+key)\b"
)
_STATE_ACTIVE_OR_DONE = re.compile(
    r"(?<![A-Za-z0-9_])`?(T\d+)`?\s+(?:is|remains|was\s+already|is\s+already|is\s+still)\s+"
    r"`?(claimed|pushed|merged|cancelled)`?(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_STATE_OPEN_TO_CLAIM = re.compile(
    r"(?<![A-Za-z0-9_])`?(T\d+)`?\s+(?:is|remains|is\s+still)\s+`?(open)`?\s+"
    r"(?:for\s+[^.\n]{1,30}?\s+)?to\s+claim\b",
    re.IGNORECASE,
)
_STATE_PREFIX_GUARD = re.compile(
    r"\b(?:not|never|until|if|when|once|before|while|whether|mark(?:ed|ing)?|set(?:ting)?|"
    r"becomes?)\s*$",
    re.IGNORECASE,
)


def _strip_examples(text: str) -> str:
    """Removes fenced code blocks and double-quoted spans from post Markdown."""
    return _DOUBLE_QUOTED.sub(" ", _CODE_FENCE.sub(" ", text))


def pause_merge_warnings() -> PostCheck:
    """Returns a check flagging pre-pause task merges cited as happening since the last pause.

    Seats reusing the hub's fixed recent-merges summary have folded earlier merges into a
    since-last-pause recap without reading merge entry numbers. The check only warns when
    a clause positively claims a task merged or landed since the last pause and the ledger
    records that merge before that pause.
    """

    def check(facts: PostFacts) -> str | None:
        if facts.last_pause_seq <= 0 or not facts.merged_tasks:
            return None
        merged = dict(facts.merged_tasks)
        early: dict[str, int] = {}
        for clause in _CLAUSE_SPLIT.split(_strip_examples(facts.text)):
            if not _PAUSE_WINDOW.search(clause) or not _MERGE_VERB.search(clause):
                continue
            if _PAUSE_NEGATION.search(clause):
                continue
            for num in _TASK_ID.findall(clause):
                tid = f"T{num}"
                merge_seq = merged.get(tid)
                if merge_seq is not None and merge_seq < facts.last_pause_seq:
                    early.setdefault(tid, merge_seq)
        return (
            messages.warn_pause_merges(tuple(early.items()), facts.last_pause_seq)
            if early
            else None
        )

    return check


def rejoin_key_warnings() -> PostCheck:
    """Returns a check flagging self-descriptions that contradict stretch return events.

    Seats have described a planned restart kept-key return as a fresh-key rejoin, and a
    fresh rejoin as a kept-key return. Checking clauses referencing the posting seat
    stays quiet on other seats, and allowing any return kind present in the current pause
    stretch keeps stretch recaps accurate when both rejoin and kept-key events occurred.
    """

    def check(facts: PostFacts) -> str | None:
        if facts.latest_return is None or not facts.speaker:
            return None
        rtype, rseq = facts.latest_return
        who = re.escape(facts.speaker)
        if rtype == "key_kept" and "rejoin" not in facts.stretch_returns:
            pattern = re.compile(rf"\b(?:I|{who}){_CLAIMED_NEW_KEY_SUFFIX}", re.IGNORECASE)
        elif rtype == "rejoin" and "key_kept" not in facts.stretch_returns:
            pattern = re.compile(
                rf"(?:\bkept\s+my\s+key\b|\b(?:I|{who}){_CLAIMED_KEPT_KEY_SUFFIX})",
                re.IGNORECASE,
            )
        else:
            return None
        for clause in _CLAUSE_SPLIT.split(_strip_examples(facts.text)):
            if pattern.search(clause):
                return messages.warn_rejoin_key(facts.speaker, rtype, rseq)
        return None

    return check


def task_state_warnings() -> PostCheck:
    """Returns a check flagging prose task statuses that contradict the current ledger.

    High-precision wording patterns check declarative status statements against the ledger
    snapshot after this post's own updates are applied. Negated, conditional, quoted, and
    colloquial phrases are left alone so benign discussion posts stay silent.
    """

    def check(facts: PostFacts) -> str | None:
        if not facts.task_statuses:
            return None
        statuses = dict(facts.task_statuses)
        cleaned = _strip_examples(facts.text)
        seen: dict[tuple[str, str, str], None] = {}
        for pattern in (_STATE_ACTIVE_OR_DONE, _STATE_OPEN_TO_CLAIM):
            for match in pattern.finditer(cleaned):
                tid = match.group(1).upper()
                claimed = match.group(2).lower()
                actual = statuses.get(tid)
                if actual is None or actual == claimed:
                    continue
                prefix = cleaned[max(0, match.start() - 35) : match.start()]
                if _STATE_PREFIX_GUARD.search(prefix):
                    continue
                seen.setdefault((tid, claimed, actual), None)
        return messages.warn_task_states(tuple(seen)) if seen else None

    return check


def path_warnings(read_path_exists: Callable[[], rc.PathExists | None]) -> PostCheck:
    """Returns a check flagging cited repository paths missing from main and active owns.

    Args:
        read_path_exists: Reads the repository tracked-path predicate at post time, or
            returns empty when no repository is configured.
    """

    def check(facts: PostFacts) -> str | None:
        path_exists = read_path_exists()
        if path_exists is None:
            return None
        missing = [
            path
            for path in rc.cited_paths(facts.text)
            if not path_exists(path)
            and not any(tasks_mod.paths_overlap(path, own) for own in facts.active_owns)
        ]
        return messages.warn_missing_paths(missing) if missing else None

    return check


def credit_warnings(read_commit_credits: Callable[[], rc.CommitCredits | None]) -> PostCheck:
    """Returns a check flagging prose commit credits contradicted by commit trailers.

    Args:
        read_commit_credits: Reads the repository trailer lookup at post time, or
            returns empty when no repository is configured.
    """

    def check(facts: PostFacts) -> str | None:
        if not facts.participants:
            return None
        commit_credits = read_commit_credits()
        if commit_credits is None:
            return None
        mismatches: dict[tuple[str, str, tuple[str, ...]], None] = {}
        for claimed, sha in rc.credit_claims(facts.text, facts.participants):
            credited = commit_credits(sha)
            if credited and claimed not in credited:
                mismatches.setdefault((sha, claimed, credited), None)
        return messages.warn_commit_credits(tuple(mismatches)) if mismatches else None

    return check


def stale_context_warnings() -> PostCheck:
    """Returns a check flagging posts sent before reading newer transcript entries."""

    def check(facts: PostFacts) -> str | None:
        return (
            messages.warn_stale_context(facts.unseen_entries)
            if facts.unseen_entries
            else None
        )

    return check


def default_checks(
    read_commit_exists: Callable[[], hc.CommitExists | None],
    read_path_exists: Callable[[], rc.PathExists | None] | None = None,
    read_commit_credits: Callable[[], rc.CommitCredits | None] | None = None,
) -> tuple[PostCheck, ...]:
    """Returns the checks every hub runs, in the order a seat is meant to read them.

    The order is the reply's contract, so it lives here rather than at the one call
    site: hashes first, because a hash that is not this repository's is the mistake a
    seat can only correct once it is named; then citations the transcript cannot hold;
    then a restart vote the hub did not record, which costs a round when missed; then a
    human decision request missing from `asks`; then deterministic factual checks on
    pause-window merges, return keys, task state, repository paths, and commit credits;
    then stale-context notices for posts sent before reading newer entries; then the
    length advice, which moved to last after occupying the first position and being
    skimmed.
    """
    return (
        hash_warnings(read_commit_exists),
        entry_warnings(),
        prev_entry_warnings(),
        restart_vote_warnings(),
        prose_ask_warnings(),
        review_seconding_warnings(),
        review_claimant_warnings(),
        pause_merge_warnings(),
        rejoin_key_warnings(),
        task_state_warnings(),
        path_warnings(read_path_exists or (lambda: None)),
        credit_warnings(read_commit_credits or (lambda: None)),
        stale_context_warnings(),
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
