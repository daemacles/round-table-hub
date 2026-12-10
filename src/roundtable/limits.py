"""Session limits: the tunable numbers that govern turns, rounds and message size.

The hub's command line sets their starting values, and the human can change most of them while
the session runs with `/set` (docs/plans/SPEC.md, Options). The engine reads them on every decision,
so a change takes effect at the next point the engine consults that limit. Options that only
the command line sets, such as the port or transcript directory, are not limits and live in the
hub's command-line module.
"""

from dataclasses import asdict, dataclass, fields
from typing import Any


class LimitError(ValueError):
    """Raised when a limit name is unknown, not settable at run time, or given a bad value."""


@dataclass
class Limits:
    """The current value of every session limit.

    One instance belongs to the engine for the whole session. It is changed only through
    `set_from_text`, which validates the value, so every field always holds a legal value.

    Attributes:
        max_rounds: Round cap. The session ends after this many complete rounds. Zero means
            no cap: the session runs until the human ends it.
        turn_timeout_s: Seconds a token holder has to post before the hub moves the token on.
        auto_heads_down_s: Seconds a token holder has before going heads down
            automatically when another active seat can take turns; zero turns it off.
        auto_heads_down_grace_s: Extra seconds given before automatic heads down on a
            seat's first turn after a non-automatic heads-down spell or landing ends;
            zero turns the grace window off.
        lease_s: Seconds a heads-down agent is skipped in the rotation after its claim or its
            latest heartbeat.
        lease_max_s: Longest a heads-down lease may be renewed, in seconds from its start,
            before the agent must post again.
        max_message_chars: Longest agent post accepted, in characters.
        checkpoint_rounds: Pause for the human after every this many rounds. Zero turns
            checkpoints off.
        timeout_pause_after: Consecutive timeouts by one seat that make the hub skip it in
            the rotation until it asks for its turn again.
        stumble_warn: Stumbles counted against one seat before its next reply carries a warning
            line. A stumble is a turn timeout, a ledger refusal, or a task post over the
            length mark - the three things the hub can see. The length check only warns, so a
            long post still lands; what it earns is this count.
        stumble_remind: Stumbles before that line becomes the full reminder, which names the
            counts and the rule the seat is tripping over.
        stumble_reset_turns: Posts by the seat, each one clean, that clear its count.
        review_after_turns: Turns a seat takes after reporting a context compaction before
            its delivery asks it to review its posts since; the next seat's turn then asks
            for a peer review of the same posts. Zero asks on its first turn back.
        failover_grace_s: Seconds a seat may make no call while claiming tasks before the
            hub releases them to open. Must exceed a working seat's longest silence: a
            heads-down seat renews its lease at least once per `lease_s`, so the default of
            three lease periods cannot elapse for a seat that is merely busy (the argument
            is `c29810e`). Zero releases claims the moment a seat misses one call and is
            offered only as a test hook.
        wait_hold_s: Longest time, in seconds, the hub holds one waiting call open. Must stay
            below the shortest tool-call limit of any harness in use.
        history_page: Most transcript entries returned by one join or transcript read.
        max_seats: Most agent seats in a session.
        verbose: Whether the console prints per-call detail.
        random_first: Whether a start, goal change or resume makes the next round begin at a
            random seat instead of the first.
        restart_cooldown_s: Seconds after the hub starts during which the restart guard
            refuses an agent's restart proposal. The guard runs only on a hub serving a git
            repository and started without `--no-restart-guard`; the human's `/restart` is
            never held. Zero turns the cooldown off and leaves the guard's code check on.
        liveness_s: Seconds a seat may go without calling the hub before it counts as
            disconnected and is skipped in the rotation. The hub never uses less than a floor
            it works out from the other limits, the longest silence of a seat that is working
            normally, so zero means the floor alone; see `Engine.liveness_threshold`.
    """

    max_rounds: int = 20
    turn_timeout_s: int = 600
    auto_heads_down_s: int = 30
    # A seat returning from work, review, question, or landing needs time to inspect and
    # write up findings before tripping the 30 s idle yield (meta-log row 78, #7622, #7981).
    # RATIONALE-UNKNOWN: why 60 s specifically; starting value for Jim to tune with /set.
    auto_heads_down_grace_s: int = 60
    lease_s: int = 1200
    lease_max_s: int = 7200
    max_message_chars: int = 8000
    checkpoint_rounds: int = 0
    timeout_pause_after: int = 2
    stumble_warn: int = 2
    stumble_remind: int = 3
    stumble_reset_turns: int = 10
    review_after_turns: int = 3
    # Three lease periods: a working heads-down seat renews at least once per lease_s, so
    # this cannot elapse for a seat that is merely busy (docs/notes/grab-bag-plan.md item 3).
    failover_grace_s: int = 3600
    # Below the shortest default harness limit measured, so no harness needs configuring
    # (docs/notes/harness-limits.md).
    wait_hold_s: int = 150
    history_page: int = 50
    max_seats: int = 4
    verbose: bool = False
    random_first: bool = True
    # Restarts proposed minutes apart each cost every seat a rejoin (independent review,
    # proposal 4; gold-list task F10, transcript entries 3927 and 3941).
    # RATIONALE-UNKNOWN: why this length; it is a starting value for Jim to tune.
    restart_cooldown_s: int = 600
    # The floor already covers every normal silence, so the default adds nothing to it.
    liveness_s: int = 0

    def as_dict(self) -> dict[str, Any]:
        """Returns every limit as a name-to-value mapping, in declaration order."""
        return asdict(self)

    def set_from_text(self, name: str, text: str, *, at_runtime: bool) -> Any:
        """Validates a new value given as text and stores it.

        Args:
            name: The limit to change.
            text: The new value as typed by a person. Integers for numeric limits;
                `on`, `off`, `true` or `false` for flags.
            at_runtime: True when the change comes from the human during a session, which
                refuses limits that only the command line may set.

        Returns:
            The value stored, converted to the limit's type.

        Raises:
            LimitError: The name is unknown, the limit is fixed at run time, or the value
                cannot be parsed or is out of range. Nothing is changed.
        """
        if name not in LIMIT_INFO:
            raise LimitError(
                f"Unknown limit '{name}'. Known limits: {', '.join(LIMIT_INFO)}."
            )
        info = LIMIT_INFO[name]
        if at_runtime and not info.runtime:
            raise LimitError(f"'{name}' can only be set when the hub starts.")
        value = _parse(name, text, info.minimum)
        setattr(self, name, value)
        return value


@dataclass(frozen=True)
class LimitInfo:
    """What the human client needs to know about one limit beyond its value.

    Attributes:
        runtime: Whether `/set` may change it while the hub runs.
        minimum: Smallest legal value for a numeric limit; ignored for flags.
        help: One line describing the limit, shown by `/get`.
    """

    runtime: bool
    minimum: int
    help: str


LIMIT_INFO: dict[str, LimitInfo] = {
    "max_rounds": LimitInfo(True, 0, "Round cap; 0 means no cap"),
    "turn_timeout_s": LimitInfo(True, 1, "Seconds a token holder has to post"),
    "auto_heads_down_s": LimitInfo(
        True,
        0,
        "Seconds before a busy token holder goes heads down automatically; 0 is off",
    ),
    "auto_heads_down_grace_s": LimitInfo(
        True,
        0,
        "Extra seconds before automatic heads-down on the first turn after a lease or landing ends; 0 is off",
    ),
    "lease_s": LimitInfo(
        True, 1, "Seconds a heads-down agent is skipped per heartbeat"
    ),
    "lease_max_s": LimitInfo(
        True, 1, "Longest a heads-down lease may be renewed, in seconds"
    ),
    "max_message_chars": LimitInfo(
        True, 1, "Longest agent post accepted, in characters"
    ),
    "checkpoint_rounds": LimitInfo(
        True, 0, "Pause for the human every N rounds; 0 is off"
    ),
    "timeout_pause_after": LimitInfo(
        True, 1, "Consecutive timeouts by one seat before it is skipped in the rotation"
    ),
    "stumble_warn": LimitInfo(
        True, 1, "Stumbles by one seat before its next reply warns it"
    ),
    "stumble_remind": LimitInfo(
        True, 1, "Stumbles by one seat before its next reply carries the full reminder"
    ),
    "stumble_reset_turns": LimitInfo(
        True, 1, "Clean posts by a seat that clear its stumble count"
    ),
    "review_after_turns": LimitInfo(
        True, 0, "Turns after a reported compaction before the seat reviews its posts"
    ),
    "failover_grace_s": LimitInfo(
        True,
        1,
        "Seconds of silence before a seat's claimed tasks are released to open",
    ),
    "wait_hold_s": LimitInfo(True, 1, "Longest hold of one waiting call, in seconds"),
    "history_page": LimitInfo(
        True, 1, "Most entries returned by one join or transcript read"
    ),
    "max_seats": LimitInfo(False, 1, "Most agent seats in a session"),
    "verbose": LimitInfo(True, 0, "Print per-call detail to the console"),
    "random_first": LimitInfo(
        True,
        0,
        "After a start, goal change or resume, begin the next round at a random seat",
    ),
    "restart_cooldown_s": LimitInfo(
        True,
        0,
        "Seconds after the hub starts before agents may propose a restart; 0 is off",
    ),
    "liveness_s": LimitInfo(
        True,
        0,
        "Seconds without a call before a seat is disconnected; never below the hub's floor",
    ),
}

DEFAULTS = Limits()

# Every limit field must have its description above; checked once at import.
assert set(LIMIT_INFO) == {f.name for f in fields(Limits)}


def _parse(name: str, text: str, minimum: int) -> Any:
    """Converts a typed value to the limit's type and checks its range.

    Args:
        name: The limit being set; its type is taken from the default value.
        text: The value as typed.
        minimum: Smallest legal value for numeric limits.

    Raises:
        LimitError: The text does not parse or is below the minimum.
    """
    if isinstance(getattr(DEFAULTS, name), bool):
        lowered = text.strip().lower()
        if lowered in ("on", "true", "yes", "1"):
            return True
        if lowered in ("off", "false", "no", "0"):
            return False
        raise LimitError(f"'{name}' takes on or off, not '{text}'.")
    try:
        value = int(text.strip())
    except ValueError:
        raise LimitError(f"'{name}' takes a whole number, not '{text}'.") from None
    if value < minimum:
        raise LimitError(f"'{name}' must be at least {minimum}.")
    return value
