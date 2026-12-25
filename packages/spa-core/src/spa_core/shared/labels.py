"""The words of a label, a name or a number in one form, so they can be compared (ADR-0077)."""

from __future__ import annotations

import re
import unicodedata

_ARABIC_MARKS = re.compile("[\u0610-\u061a\u0640\u064b-\u065f\u0670]")
_ARABIC_FORMS = str.maketrans("أإآٱىة", "اااايه")


def clean(text: str) -> str:
    """One line, without the marks nobody sees that come along when text is copied. The two
    joiners stay: some scripts need them."""
    seen = "".join(
        c for c in text if unicodedata.category(c) not in ("Cf", "Cs") or c in "\u200c\u200d"
    )
    return " ".join("".join(" " if unicodedata.category(c) == "Cc" else c for c in seen).split())


def plain(text: str) -> str:
    """Letters and digits in one form: full-width and Arabic digits are digits like others."""
    text = unicodedata.normalize("NFKC", text)
    return "".join(str(unicodedata.digit(c)) if c.isdecimal() else c for c in text)


def words_of(label: str) -> list[str]:
    """The words of a label in one form: small letters, no marks, and one way to write each
    Arabic letter. Single letters in a row are one word ("P.I.N.")."""
    text = _ARABIC_MARKS.sub("", plain(label)).casefold().translate(_ARABIC_FORMS)
    words: list[str] = []
    single = False
    for word in "".join(c if c.isalnum() else " " for c in text).split():
        alone = len(word) == 1 and word.isalpha()
        if alone and single:
            words[-1] += word
        else:
            words.append(word)
        single = alone
    return words


def squash(label: str) -> str:
    """A label without its spaces and marks, so "E-mail" and "email" are one."""
    return "".join(words_of(label))
