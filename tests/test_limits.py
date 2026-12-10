"""Limit parsing and its refusals, tested on Limits alone.

The human's /limit command and the hub's --limit flag both funnel into set_from_text; the
engine tests change numeric limits through it, so this file pins what those calls avoid:
flag words, out-of-range and unparseable values, unknown names, and limits the running
hub may not touch.
"""

import pytest

from roundtable.limits import DEFAULTS, LimitError, Limits


def make() -> Limits:
    """A fresh copy of the defaults, so refusals cannot leak between tests."""
    return Limits()


def test_flag_words_all_set_a_bool_limit() -> None:
    for word, want in [
        ("on", True), ("TRUE", True), (" yes ", True), ("1", True),
        ("off", False), ("False", False), ("no", False), ("0", False),
    ]:
        limits = make()
        assert limits.set_from_text("verbose", word, at_runtime=True) is want
        assert limits.verbose is want


def test_a_word_that_is_neither_on_nor_off_is_refused() -> None:
    with pytest.raises(LimitError, match="takes on or off, not 'maybe'"):
        make().set_from_text("verbose", "maybe", at_runtime=True)


def test_a_number_below_the_minimum_is_refused_and_nothing_changes() -> None:
    limits = make()
    with pytest.raises(LimitError, match="turn_timeout_s.*at least 1"):
        limits.set_from_text("turn_timeout_s", "0", at_runtime=True)
    assert limits.turn_timeout_s == DEFAULTS.turn_timeout_s


def test_text_that_is_not_a_whole_number_is_refused() -> None:
    with pytest.raises(LimitError, match="takes a whole number, not '5.5'"):
        make().set_from_text("max_rounds", "5.5", at_runtime=True)


def test_a_zero_round_cap_is_legal_and_means_no_cap() -> None:
    assert make().set_from_text("max_rounds", "0", at_runtime=True) == 0


def test_an_unknown_limit_names_the_known_ones() -> None:
    with pytest.raises(LimitError, match="Unknown limit 'nope'"):
        make().set_from_text("nope", "1", at_runtime=True)


def test_a_startup_only_limit_is_refused_at_runtime_but_not_at_startup() -> None:
    limits = make()
    with pytest.raises(LimitError, match="max_seats.*only be set when the hub starts"):
        limits.set_from_text("max_seats", "6", at_runtime=True)
    assert limits.max_seats == DEFAULTS.max_seats
    assert limits.set_from_text("max_seats", "6", at_runtime=False) == 6


def test_auto_heads_down_limit_allows_zero_and_runtime_updates() -> None:
    limits = make()
    assert limits.auto_heads_down_s == 30
    assert limits.set_from_text("auto_heads_down_s", "0", at_runtime=True) == 0
    assert limits.set_from_text("auto_heads_down_s", "45", at_runtime=True) == 45
    with pytest.raises(LimitError, match="auto_heads_down_s.*at least 0"):
        limits.set_from_text("auto_heads_down_s", "-1", at_runtime=True)


def test_auto_heads_down_grace_limit_allows_zero_and_runtime_updates() -> None:
    limits = make()
    assert limits.auto_heads_down_grace_s == 60
    assert limits.set_from_text("auto_heads_down_grace_s", "0", at_runtime=True) == 0
    assert limits.set_from_text("auto_heads_down_grace_s", "90", at_runtime=True) == 90
    with pytest.raises(LimitError, match="auto_heads_down_grace_s.*at least 0"):
        limits.set_from_text("auto_heads_down_grace_s", "-1", at_runtime=True)
