"""What the user's own message asks for, from a short list of verbs (ADR-0036 note, 2026-12-07).

These are ways of asking, not tasks: words for "remember this", for the clipboard and for the
browser, and the ways a model says it cannot do something, in English and in Arabic, the
languages SPA has been used in so far. Add a language by adding its words.
"""

from __future__ import annotations

import re

# English: whole words or phrases.
_REMEMBER_EN = re.compile(
    r"\b(remember|memori[sz]e|keep in mind|don'?t forget|do not forget|never forget|"
    r"(make|take) a note|note (that|down|this)|please note|save (this|that|it) (to|in) "
    r"(your )?memory|to (your )?memory)\b",
    re.IGNORECASE,
)
# Arabic: stems, found inside words that carry a prefix (و، ف، ب) or a suffix. "تذكر" is not
# followed by ة or ت, so "تذكرة" (a ticket) and "تذكرتي" (my ticket) do not count.
_REMEMBER_AR = re.compile(
    r"تذكّ?ر(?![ةت])|افتكر|احفظ|في بالك|لا تنس|متنساش|ما تنساش|في الذاكرة|سجل عندك"
)


def asks_to_remember(text: str) -> bool:
    """Whether the user's message asks SPA to keep something in memory."""
    said = str(text or "")
    return bool(_REMEMBER_EN.search(said) or _REMEMBER_AR.search(said))


_CLIPBOARD_EN = re.compile(r"\b(cop(y|ied|ying)|paste[sd]?|pasting|clipboard)\b", re.IGNORECASE)
_CLIPBOARD_AR = ("انسخ", "نسخ", "الصق", "لصق", "الحافظة")


def mentions_clipboard(text: str) -> bool:
    """Whether the user's words are about copying, pasting or the clipboard."""
    said = str(text or "")
    return bool(_CLIPBOARD_EN.search(said)) or any(stem in said for stem in _CLIPBOARD_AR)


_BROWSER_EN = re.compile(r"\bbrowser\b", re.IGNORECASE)
_BROWSER_AR = "متصفح"  # a stem: "المتصفح", "بالمتصفح"


def mentions_browser(text: str) -> bool:
    """Whether the user's words ask for a web browser (ADR-0042 note, 2026-12-07)."""
    said = str(text or "")
    return bool(_BROWSER_EN.search(said)) or _BROWSER_AR in said


# A model's answer that it cannot do something (English and Arabic, formal and spoken).
_CANNOT_EN = re.compile(
    r"\bI(?:['\u2019]m| am)? *(?:can['\u2019]?t|cannot|can not|unable to|not able to|"
    r"(?:do not|don['\u2019]?t) have (?:the )?(?:ability|access))\b",
    re.IGNORECASE,
)
_CANNOT_AR = (
    "لا أستطيع", "لا استطيع", "لا يمكنني", "لا أقدر", "لا اقدر", "ليس بإمكاني", "ليس بامكاني",
    "ليس لدي القدرة", "لا أملك القدرة", "مش قادر", "مش هقدر", "ما أقدر", "ما اقدر", "مقدرش",
)  # fmt: skip


def says_cannot(text: str) -> bool:
    """Whether a model's answer says it cannot do what was asked."""
    said = str(text or "")
    return bool(_CANNOT_EN.search(said)) or any(p in said for p in _CANNOT_AR)
