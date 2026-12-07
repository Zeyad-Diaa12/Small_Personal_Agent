"""Sites with sign-ins in SPA's own browser profile (ADR-0050).

Only which sites have cookies, and how many, is ever read; never a cookie's name or value.
While SPA's browser is closed this reads the profile's cookie store (a SQLite file that
Chromium-based browsers keep in the profile); while it runs, the browser itself is asked.
"""

from __future__ import annotations

import re
import shutil
import sqlite3
import tempfile
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

from spa_core.shared.urls import registrable_domain

# Where Chromium-based browsers keep cookies in a profile, newest layout first.
_STORES = (Path("Default") / "Network" / "Cookies", Path("Default") / "Cookies")
_SITE = re.compile(r"^(?=.{1,253}$)([a-z0-9-]{1,63}\.)+[a-z0-9-]{2,63}$|^\d{1,3}(\.\d{1,3}){3}$")


def site_of(host: str) -> str:
    """The site a cookie's host belongs to: ``.mail.example.com`` -> ``example.com``."""
    return registrable_domain(f"https://{host.strip().lstrip('.')}/")


def count_sites(hosts: Iterable[str]) -> dict[str, int]:
    """How many cookies each site has, from the cookies' hosts."""
    return dict(Counter(s for s in map(site_of, hosts) if s))


def _store(profile: Path) -> Path | None:
    return next((profile / p for p in _STORES if (profile / p).is_file()), None)


def sites_in_profile(profile: Path) -> dict[str, int]:
    """The sites with cookies in a closed profile. The store is copied first, so a browser that
    still holds it open is never written to by this read."""
    store = _store(profile)
    if store is None:
        return {}
    with tempfile.TemporaryDirectory(prefix="spa-cookies-") as scratch:
        copy = Path(scratch) / "Cookies"
        shutil.copyfile(store, copy)
        con = sqlite3.connect(copy)
        try:
            hosts = [str(r[0]) for r in con.execute("SELECT host_key FROM cookies")]
        finally:
            con.close()
    return count_sites(hosts)


def check_site(domain: str) -> str:
    """``domain`` if it names a site (``example.com``, an IP address); ValueError otherwise."""
    site = domain.strip().lower()
    if not _SITE.match(site) or "." not in site or site != site_of(site):
        raise ValueError("That is not a site name.")
    return site


def forget_site(profile: Path, domain: str) -> int:
    """Delete a site's cookies from a closed profile; returns how many there were."""
    site = check_site(domain)
    store = _store(profile)
    if store is None:
        return 0
    con = sqlite3.connect(store)
    try:
        hosts = [str(r[0]) for r in con.execute("SELECT DISTINCT host_key FROM cookies")]
        gone = [h for h in hosts if site_of(h) == site]
        removed = 0
        for host in gone:
            removed += con.execute("DELETE FROM cookies WHERE host_key = ?", (host,)).rowcount
        con.commit()
    finally:
        con.close()
    return removed
