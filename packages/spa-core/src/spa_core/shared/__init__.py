"""Shared foundation utilities (ADR-0025 note, 2026-12-06).

Modules in this package sit at the bottom foundation layer and never import any other
``spa_core`` package, keeping the dependency graph strictly acyclic.
"""

from spa_core.shared.clock import utc_now
from spa_core.shared.paths import is_inside, normalize
from spa_core.shared.text import clip_strings, shield
from spa_core.shared.urls import host_of, is_loopback_url, registrable_domain, url_host

__all__ = [
    "clip_strings",
    "host_of",
    "is_inside",
    "is_loopback_url",
    "normalize",
    "registrable_domain",
    "shield",
    "url_host",
    "utc_now",
]
