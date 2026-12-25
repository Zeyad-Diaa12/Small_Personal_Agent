"""What the user's own message asks for, from a short list of verbs (ADR-0036 note, 2026-12-07).

These are ways of asking, not tasks: words for "remember this", for the clipboard and for the
browser, and the ways a model says it cannot do something, in English and in Arabic, the
languages SPA has been used in so far. Add a language by adding its words.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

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


# "my browser", "my own browser", also with a slip of the keys ("my broswer", 2026-12-14).
_OWN_BROWSER_EN = re.compile(
    r"\b(?:my|our)\s+(?:own\s+|usual\s+|normal\s+|default\s+|regular\s+|everyday\s+)?"
    r"(?:web\s+)?(br\w{4,6})\b",
    re.IGNORECASE,
)
_OWN_BROWSER_AR = ("متصفحي", "المتصفح بتاعي", "المتصفح الخاص بي")


def asks_own_browser(text: str) -> bool:
    """Whether the user's words ask for their own browser, not SPA's."""
    said = str(text or "")
    if any(phrase in said for phrase in _OWN_BROWSER_AR):
        return True
    return any(
        SequenceMatcher(None, m.group(1).lower(), "browser").ratio() >= 0.7
        for m in _OWN_BROWSER_EN.finditer(said)
    )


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


# An answer that says something left the device or was committed: sent, paid, booked (English and
# Arabic). A model claimed an email was sent after it pressed the button that opens a new one
# (2026-12-14). Not "saved" or "created": those are often drafts and files.
_DONE_EN = re.compile(
    r"\b(sent|submitted|posted|paid|purchased|ordered|booked|published|emailed|delivered)\b",
    re.IGNORECASE,
)
_NOT_YET_EN = re.compile(
    r"(n['\u2019]t|\b(not|never|no|yet|will|would|to|can|could|should|before|until|unless|if|"
    r"ready|once|when|after)\b)[\w\s,'\u2019-]{0,24}$",
    re.IGNORECASE,
)
_DONE_AR = re.compile(r"تم (?:ال)?(?:إرسال|ارسال|دفع|شراء|طلب|حجز|نشر)|أرسلت|ارسلت|أرسلتُ")
_NOT_YET_AR = re.compile(r"(?:لم|لن|ما|لا|قبل|عندما|بعد)\s+\S*\s*\S*$")


def claims_done(text: str) -> bool:
    """Whether an answer says something was sent, paid, ordered or the like, not that it was
    not or will be."""
    said = str(text or "")
    for pattern, negated in ((_DONE_EN, _NOT_YET_EN), (_DONE_AR, _NOT_YET_AR)):
        for found in pattern.finditer(said):
            before = said[max(0, found.start() - 40) : found.start()]
            sentence = re.split(r"[.!?؟\n]", before)[-1]
            if not negated.search(sentence):
                return True
    return False


# A question that only offers more help (English and Arabic, formal and spoken): it closes an answer
# and waits for nothing.
_MORE = re.compile(
    r"\W*(?:(?:and|so|ok(?:ay)?|now)\W+)?(?:(?:is|was) there )?anything (?:else|more)"
    r"(?: (?:that )?(?:i can (?:do|help|assist)\b.*|you(?:['\u2019]d)? (?:need|want|like)|"
    r"for you|today))?\W*"
    r"|\W*(?:(?:do you|would you) (?:need|want|like)|can i (?:help|assist)(?: you)? with)"
    r" anything else(?: today)?\W*"
    r"|\W*(?:هل )?(?:هناك |تحتاج |تريد |تحب |عايز |محتاج )?(?:إلى |الى )?(?:أي |اي )?"
    r"(?:شيء|شيئا|شيئًا|شي|حاجة) (?:آخر|اخر|أخرى|اخرى|تانية|ثانية)\W*",
    re.IGNORECASE,
)


def only_offers_more(text: str) -> bool:
    """Whether the only thing an answer asks is whether the user wants anything else."""
    questions = re.findall(r"([^.!?؟\n]*)[?؟]", str(text or ""))
    return bool(questions) and all(_MORE.fullmatch(q) for q in questions)


# A request to send, pay, order or publish something, not a question about it (English and
# Arabic). Only then can an answer that says it was done be checked against the steps.
_COMMIT_EN = re.compile(
    r"\b(send|e-?mail|mail|reply|respond|forward|submit|pay|buy|purchase|order|book|post|"
    r"publish|share|message|text)\b",
    re.IGNORECASE,
)
_COMMIT_AR = ("ارسل", "أرسل", "إرسل", "ابعت", "ادفع", "اشتر", "اطلب", "احجز", "انشر", "رد على")
_QUESTION_EN = re.compile(
    r"^\s*(what|when|who|whom|which|why|how|did|does|do|was|were|is|are|has|have|had|can you "
    r"tell|tell me|show me|find|check|read|list|summari[sz]e)\b",
    re.IGNORECASE,
)


def asks_to_commit(text: str) -> bool:
    """Whether the user's message asks SPA to send, pay, order, book or post something."""
    said = str(text or "").strip()
    if not said or said.endswith(("?", "؟")) or _QUESTION_EN.search(said):
        return False
    return bool(_COMMIT_EN.search(said)) or any(stem in said for stem in _COMMIT_AR)
