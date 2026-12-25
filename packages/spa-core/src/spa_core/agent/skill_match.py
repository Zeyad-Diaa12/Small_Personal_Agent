"""Which of the turned-on skills a message is clearly about (ADR-0079): pure functions.

Code picks, because a small model given a long list often reads none of it. A whole trigger
phrase counts most, then the words of a skill's name, then the words of its description, and a
word counts less the more skills use it. A suggestion needs a clear score and two words that
agree, or a whole phrase: when in doubt, there is none. No list of words for any topic.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from spa_core.storage.skills import Skill

PHRASE, LOOSE, IN_NAME, IN_PART, IN_TEXT = 3.5, 2.0, 1.5, 1.2, 1.0
LONGER = 0.5  # a phrase of more words says more
BAR = 2.0  # below this nothing is suggested
CLOSE = 0.75  # a second suggestion scores at least this share of the first
HEAD, TAIL = 60, 30  # a request sits at the start or end of a long paste; the middle is skipped

# Arabic marks and the stretching line, which are part of no word.
_MARKS = re.compile("[\u0610-\u061a\u0640\u064b-\u065f\u0670\u06d6-\u06ed]")
_SPELLINGS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه"})  # noqa: RUF001
_ARTICLES = ("وال", "بال", "فال", "كال", "لل", "ال")
_WORD = re.compile(r"[^\W_]+")


def _arabic(word: str) -> bool:
    return "\u0621" <= word[0] <= "\u064a"


def _stem(word: str) -> str:
    """Without the Arabic article and simple plural endings, alike on both sides."""
    if _arabic(word):
        for article in _ARTICLES:
            if word.startswith(article) and len(word) - len(article) >= 3:
                word = word[len(article) :]
                break
        if len(word) >= 5 and word.endswith(("ات", "ون", "ين")):
            return word[:-2]
        return word[:-1] if len(word) >= 4 and word.endswith("ه") else word  # noqa: RUF001
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith(("sses", "xes", "zes", "ches", "shes")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        word = word[:-1]
    return word[:-2] + "y" if len(word) > 3 and word.endswith("ie") else word


def tokens(text: str) -> list[str]:
    """The text as stemmed words: lower case, no punctuation or numbers."""
    plain = _MARKS.sub("", text.lower()).translate(_SPELLINGS)
    return [_stem(w) for w in _WORD.findall(plain) if len(w) > 1 and not w.isdigit()]


def _set(words: str) -> frozenset[str]:
    return frozenset(tokens(words))


# Words that carry a sentence, not a subject.
_SMALL = _set(
    "a an the and or but if so to of in on at by for from with without into onto over under "
    "about as than then that this these those it its is am are was were be been being do does "
    "did done can could will would shall should may might must have has had me my we us our "
    "you your he him his she her they them their what which who whom whose when where why how "
    "not no yes please just also too very more most some any all each every both there here up "
    "down out off again new one two three four five six seven eight nine ten first second next "
    "من في على عن إلى مع بدون هذا هذه ذلك تلك التي الذي أن إن كان كانت هل ما ماذا كيف متى أين "
    "لماذا كم لي لك له لها لنا لهم هو هي هم أنا أنت أو ثم قد لا نعم لو إذا كل بعض عند بعد قبل "
    "حتى فيه فيها منه منها به بها أيضا جدا فقط"
)
# Words that ask for something without saying what. A trigger phrase may use them.
_ASKING = _set(
    "make write create find get show give help need want use add let look turn open see tell "
    "send read thing اعمل اكتب أريد ساعد أعطني هات ضع أرني"
)


@dataclass(frozen=True)
class _Profile:
    skill: Skill
    name: frozenset[str]
    text: frozenset[str]  # the description and the triggers
    phrases: tuple[tuple[str, ...], ...]

    @property
    def words(self) -> frozenset[str]:
        return self.name | self.text


def _profile(skill: Skill) -> _Profile:
    phrases = tuple(p for p in (tuple(tokens(t)) for t in skill.triggers) if p)
    name = frozenset(tokens(skill.name))
    text = frozenset(tokens(skill.description)).union(*phrases)
    return _Profile(skill, name - _SMALL, text - _SMALL, phrases)


def _holds(said: list[str], phrase: tuple[str, ...]) -> bool:
    n = len(phrase)
    return any(tuple(said[i : i + n]) == phrase for i in range(len(said) - n + 1))


def _score(
    profile: _Profile, said: list[str], heard: frozenset[str], rare: dict[str, float]
) -> float:
    """How clearly ``said`` is about the skill; 0 when nothing but one word agrees."""
    phrase_score, hint, whole = 0.0, 0.0, False
    for phrase in profile.phrases:
        key = [w for w in phrase if w not in _SMALL]
        if not key:
            continue
        weight = max(rare.get(w, 1.0) for w in key)
        longer = LONGER * (len(key) - 1) * weight
        if _holds(said, phrase):
            phrase_score, whole = max(phrase_score, PHRASE * weight + longer), True
        elif len(key) > 1 and heard.issuperset(key):
            phrase_score, whole = max(phrase_score, LOOSE * weight + longer), True
        else:
            # "Make an invoice" still says something of "I need an invoice", when what is left of
            # the phrase is what the skill is named for.
            subject = [w for w in key if w not in _ASKING]
            if (
                0 < len(subject) < len(key)
                and profile.name.issuperset(subject)
                and (heard.issuperset(subject))
            ):
                hint = max(hint, LONGER * max(rare.get(w, 1.0) for w in subject))
    agreed = (heard & profile.words) - _ASKING
    if not whole and len(agreed) < 2:
        return 0.0
    # One word of a two-word name says less than the whole name.
    named = IN_NAME if profile.name <= heard else IN_PART
    words = sum((named if w in profile.name else IN_TEXT) * rare[w] for w in agreed)
    return phrase_score + (words if whole else words + hint)


def suggest(message: str, skills: Sequence[Skill]) -> list[Skill]:
    """The one or two of ``skills`` that clearly fit ``message``, best first, or none."""
    said = tokens(message)
    if len(said) > HEAD + TAIL:
        said = said[:HEAD] + said[-TAIL:]
    heard = frozenset(said) - _SMALL
    if not heard:
        return []
    profiles = [_profile(s) for s in skills]
    used = Counter(w for p in profiles for w in p.words)
    rare = {w: 1 / math.sqrt(n) for w, n in used.items()}
    ranked = sorted(
        ((_score(p, said, heard, rare), p.skill) for p in profiles),
        key=lambda pair: (-pair[0], pair[1].name),
    )
    best = [pair for pair in ranked[:2] if pair[0] >= BAR]
    return [skill for score, skill in best if score >= CLOSE * best[0][0]]
