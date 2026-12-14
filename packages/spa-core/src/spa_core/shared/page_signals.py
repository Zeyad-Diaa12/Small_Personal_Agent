"""Pure classifiers for web-page actions that pay, delete, or grant access (ADR-0041 §2).

A click is a payment when the clicked element's name, or its form's submit button, holds a
payment phrase, or when the page has payment fields; a deletion when the name holds a delete
phrase. Phrases match whole words, in English and Arabic. A false alarm only asks once.
"""

from __future__ import annotations

import re
from typing import Literal
from urllib.parse import urlparse

PAYMENT = (
    "pay", "pay now", "buy", "buy now", "place order", "place your order", "purchase",
    # Not "checkout": it opens the page whose own Pay or Place order button asks.
    "subscribe", "donate", "complete order", "complete purchase", "submit order", "order now",
    "book now",
    "confirm payment", "confirm order",
    "ادفع", "الدفع", "دفع", "شراء", "اشتري", "اشتر", "تأكيد الطلب", "إتمام الشراء",
    "إتمام الطلب", "اشترك", "تبرع",
)  # fmt: skip
DELETE = (
    "delete", "remove", "erase", "trash", "discard", "delete forever", "empty trash",
    "حذف", "احذف", "إزالة", "ازالة", "مسح", "امسح",
)  # fmt: skip

# Buttons that send or publish what the user wrote, in an app's window (ADR-0066).
SEND = (
    "send", "send now", "post", "publish", "submit", "share", "transfer",
    "إرسال", "ارسال", "أرسل", "ارسل", "نشر", "انشر", "تقديم", "مشاركة", "تحويل",
)  # fmt: skip


_ARABIC = re.compile(r"[؀-ۿ]")
_ALEF = str.maketrans("أإآ", "ااا")  # noqa: RUF001 (alef with hamza or madda -> alef)


def _stem(word: str) -> str:
    """An Arabic word without a joined "and" (و، ف), preposition (ب، ل، ك) or article (ال),
    so "والحذف" matches "حذف". Other words are unchanged."""
    if not _ARABIC.search(word):
        return word
    word = word.translate(_ALEF)
    for prefixes in (("و", "ف"), ("ب", "ل", "ك"), ("ال",)):
        for p in prefixes:
            if word.startswith(p) and len(word) - len(p) >= 2:
                word = word[len(p) :]
                break
    return word


def _words(text: str) -> list[str]:
    return [_stem(w) for w in re.findall(r"\w+", text.casefold())]


def _has(text: str, phrases: tuple[str, ...]) -> bool:
    words = _words(text)
    for phrase in phrases:
        want = _words(phrase)
        n = len(want)
        if any(words[i : i + n] == want for i in range(len(words) - n + 1)):
            return True
    return False


def kind(
    name: str, form_submit: str = "", payment_fields: bool = False
) -> Literal["payment", "delete"] | None:
    """Whether clicking an element named ``name`` pays or deletes."""
    if payment_fields or _has(name, PAYMENT) or _has(form_submit, PAYMENT):
        return "payment"
    if _has(name, DELETE):
        return "delete"
    return None


def mentions(text: str, phrases: tuple[str, ...]) -> bool:
    """Whether ``text`` holds one of ``phrases`` as whole words."""
    return _has(text, phrases)


def sends(name: str) -> bool:
    """Whether pressing a control named ``name`` sends or publishes something."""
    return _has(name, SEND)


# Sites whose frames are card or wallet forms embedded in shops (ADR-0041 §2): the hosted
# payment fields of common providers, from their developer documentation (checked
# 2026-12-05). A page holding one of these frames is a payment page. A name matches the host
# itself or any host under it.
PAYMENT_HOSTS = (
    "stripe.com", "paypal.com", "braintreegateway.com", "braintree-api.com", "adyen.com",
    "checkout.com", "squareup.com", "squarecdn.com", "klarna.com", "pay.google.com",
    "paymob.com", "paytabs.com", "hyperpay.com", "fawry.com",
)  # fmt: skip


def payment_host(url: str) -> bool:
    """Whether ``url`` is a payment provider's page, by its host."""
    host = (urlparse(url).hostname or "").lower().rstrip(".")
    return bool(host) and any(host == h or host.endswith(f".{h}") for h in PAYMENT_HOSTS)


# Buttons that grant access to the user's account or share it (AGENTS.md principle 3): on a
# sign-in consent page, Allow hands account data to an app. They count as sending (ADR-0041
# note), so they ask only after outside text and the user's own data, once per site.
CONSENT = (
    "allow", "authorize", "authorise", "grant access", "give access", "share",
    "اسمح", "سماح", "منح الوصول", "شارك", "مشاركة",
)  # fmt: skip


def grants(name: str) -> bool:
    """Whether clicking an element named ``name`` grants access or shares."""
    return _has(name, CONSENT)


# General post-commit UI state cues (English and Arabic), used only together with structural
# UI transitions (button state, form fields, dialog closure) — never app-specific (ADR-0070).
_VALIDATION_ERROR = re.compile(
    r"(?i)(?:\b(?:not valid|invalid|required|is missing|cannot be empty|must be|please enter|"
    r"please provide|please select|please specify|could not|couldn't|unable to|failed to|"
    r"cannot send|can't send|rejected|enter a valid|valid email|valid address)\b|"
    r"غير صالح|غير صحيح|مطلوب|لا يمكن|خطأ|فشل|تعذر)"
)
_NO_ERROR = re.compile(r"(?i)\b(?:0|no)\s+errors?\b")
_IN_PROGRESS = re.compile(
    r"(?i)(?:\b(?:sending|submitting|saving|processing|deleting|uploading|posting|loading|"
    r"please wait|working)\b(?:\s*\.{2,}|\s*…)?|جاري\s+(?:الإرسال|الارسال|الحفظ|الحذف|التحميل)|"
    r"يرجى الانتظار)"
)
_CONFIRMED_DONE = re.compile(
    r"(?i)(?:\b(?:sent|message sent|submitted|saved|deleted|removed|posted|published|"
    r"confirmed|completed|order placed|successfully|thank you for your)\b|"
    r"تم\s+(?:الإرسال|الارسال|الحفظ|الحذف|النشر|التأكيد|التقديم))"
)


def validation_error(lines: list[str] | tuple[str, ...]) -> str | None:
    """First newly-appeared line indicating a form validation or rejection error, or None."""
    for raw in lines:
        text = " ".join(raw.split()).strip()
        if not text or len(text) > 220 or _NO_ERROR.search(text):
            continue
        if _VALIDATION_ERROR.search(text):
            return text
    return None


def in_progress(lines: list[str] | tuple[str, ...]) -> str | None:
    """First newly-appeared line indicating a transient in-progress state, or None."""
    for raw in lines:
        text = " ".join(raw.split()).strip()
        if not text or len(text) > 120:
            continue
        if _IN_PROGRESS.search(text):
            return text
    return None


def confirmed_done(lines: list[str] | tuple[str, ...]) -> str | None:
    """First newly-appeared line indicating completion/confirmation, or None."""
    for raw in lines:
        text = " ".join(raw.split()).strip()
        if not text or len(text) > 160:
            continue
        if _CONFIRMED_DONE.search(text) and not _VALIDATION_ERROR.search(text):
            return text
    return None
