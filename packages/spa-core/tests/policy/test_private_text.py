"""Finding the user's About you values and saved facts in what a call would send (ADR-0041)."""

from __future__ import annotations

from spa_core.policy.private_text import mentions, own_words


def test_a_value_is_found_whatever_its_case() -> None:
    assert mentions("Meet in ALEXANDRIA", ("Alexandria",))


def test_a_three_letter_name_is_found_as_a_whole_word() -> None:
    assert mentions("I am Zed.", ("Zed",))
    assert not mentions("Zedonk farm", ("Zed",))


def test_very_short_and_empty_values_are_ignored() -> None:
    assert not mentions("he is here", ("he", "", "  "))


def test_a_value_is_matched_as_written_not_in_pieces() -> None:
    assert not mentions("Alex and Ria", ("Alexandria",))
    assert mentions("he/him please", ("he/him",))


def test_text_the_user_wrote_counts_as_their_own_words() -> None:
    assert own_words("see  you at 6", "Reply to Sam: See you at 6")
    assert not own_words("see you at 7", "Reply to Sam: see you at 6")
    assert not own_words("", "anything")
    assert not own_words(None, "anything")


def test_only_whole_words_of_some_length_count_as_the_users_own() -> None:
    """A piece of a word, or a few letters, could spell out other data call by call."""
    words = "Reply to Sam: see you at 6 in room 4821"
    assert not own_words("4", words)  # one character from the user's text
    assert not own_words("ply to", words)  # starts inside a word
    assert not own_words("Sam", words)  # too short to be a message of the user's
    assert own_words("see you at 6", words)
