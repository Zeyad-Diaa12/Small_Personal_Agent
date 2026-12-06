"""Buttons on a web page that pay or delete (ADR-0041 §2).

Re-exported from ``spa_core.shared.page_signals`` and ``spa_core.shared.urls`` so callers in
both ``policy`` and ``tools`` share one implementation without ``tools`` importing ``policy``
(ADR-0025).
"""

from __future__ import annotations

from spa_core.shared.page_signals import (
    CONSENT,
    DELETE,
    PAYMENT,
    PAYMENT_HOSTS,
    grants,
    kind,
    payment_host,
)
from spa_core.shared.urls import host_of

__all__ = [
    "CONSENT",
    "DELETE",
    "PAYMENT",
    "PAYMENT_HOSTS",
    "grants",
    "host_of",
    "kind",
    "payment_host",
]
