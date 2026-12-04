"""Finding the user's About you values and saved facts in what a call would send (ADR-0041)."""

from __future__ import annotations

from spa_core.policy.private_text import mentions, own_words


def test_a_value_is_found_whatever_its_case() -> None:
    assert mentions("Meet in ALEXANDRIA", ("Alexandria",))


def test_short_and_empty_values_are_ignored() -> None:
    assert not mentions("I am Zed", ("Zed", "", "  "))


def test_a_value_is_matched_as_written_not_in_pieces() -> None:
    assert not mentions("Alex and Ria", ("Alexandria",))


def test_text_the_user_wrote_counts_as_their_own_words() -> None:
    assert own_words("see  you at 6", "Reply to Sam: See you at 6")
    assert not own_words("see you at 7", "Reply to Sam: see you at 6")
    assert not own_words("", "anything")
    assert not own_words(None, "anything")
