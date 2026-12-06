"""Buttons on a web page that pay or delete (ADR-0041 §2).

A click is a payment when the clicked element's name, or its form's submit button, holds a
payment phrase, or when the page has payment fields; a deletion when the name holds a delete
phrase. Phrases match whole words, in English and Arabic. A false alarm only asks once.
"""

from __future__ import annotations

import re
from typing import Literal
from urllib.parse import urlparse


def host_of(url: str) -> str:
    """The host a task grant names (ADR-0041 note): ``mail.google.com``, not ``google.com``,
    so allowing one site never covers others on the same domain where anyone can publish."""
    return (urlparse(url).hostname or "").lower().rstrip(".").removeprefix("www.")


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
