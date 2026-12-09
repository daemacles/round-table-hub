"""Speaker selection: decides which seat holds the token next.

v1 uses round-robin only. The rule is kept in this one function so a later version can replace
it with a moderator, addressing or bidding without touching the engine (docs/plans/SPEC.md, Reference
systems and Deferred to v2).
"""

from collections.abc import Collection, Sequence


def next_seat(
    rotation: Sequence[str], current: str | None, skip: Collection[str] = ()
) -> str | None:
    """Chooses the next speaker within the current round.

    Args:
        rotation: The seats taking part in this round, in seat order.
        current: The seat whose turn just ended, or `None` at the start of a round.
        skip: Seats to pass over, such as seats that are leaving.

    Returns:
        The next seat's name, or `None` when every remaining seat has had its turn and the
        round is complete.
    """
    start = 0 if current is None else rotation.index(current) + 1
    for name in rotation[start:]:
        if name not in skip:
            return name
    return None
