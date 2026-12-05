"""Buttons on a web page that pay or delete (ADR-0041 §2).

A click is a payment when the clicked element's name, or its form's submit button, holds a
payment phrase, or when the page has payment fields; a deletion when the name holds a delete
phrase. Phrases match whole words, in English and Arabic. A false alarm only asks once.
"""

from __future__ import annotations

import re
from typing import Literal

PAYMENT = (
    "pay", "pay now", "buy", "buy now", "place order", "place your order", "purchase",
    # Not "checkout": it opens the page whose own Pay or Place order button asks.
    "subscribe", "donate", "complete order", "complete purchase",
    "confirm payment", "confirm order",
    "ادفع", "الدفع", "دفع", "شراء", "اشتري", "اشتر", "تأكيد الطلب", "اشترك", "تبرع",
)  # fmt: skip
DELETE = (
    "delete", "remove", "erase", "trash", "discard", "delete forever", "empty trash",
    "حذف", "احذف", "إزالة", "ازالة", "مسح", "امسح",
)  # fmt: skip


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.casefold())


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
