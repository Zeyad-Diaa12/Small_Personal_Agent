"""Sites with sign-ins in SPA's own browser profile (ADR-0050): listed and signed out of,
never read for their values."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from spa_core.integrations.browser import cookies


def _profile(tmp_path: Path, rows: list[tuple[str, str]]) -> Path:
    db = tmp_path / "profile" / "Default" / "Network" / "Cookies"
    db.parent.mkdir(parents=True)
    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE cookies (host_key TEXT, name TEXT, encrypted_value BLOB)")
        con.executemany("INSERT INTO cookies VALUES (?, ?, x'00')", rows)
    return tmp_path / "profile"


def test_sites_are_listed_by_site_with_a_count(tmp_path: Path) -> None:
    profile = _profile(tmp_path, [
        (".mail.example.com", "SID"), ("accounts.example.com", "LSID"),
        (".news.example.co.uk", "s"), ("127.0.0.1", "x"),
    ])  # fmt: skip
    assert cookies.sites_in_profile(profile) == {
        "example.com": 2, "example.co.uk": 1, "127.0.0.1": 1,
    }  # fmt: skip


def test_a_profile_never_used_has_no_sites(tmp_path: Path) -> None:
    assert cookies.sites_in_profile(tmp_path / "nothing") == {}


def test_signing_out_of_a_site_removes_only_its_cookies(tmp_path: Path) -> None:
    profile = _profile(tmp_path, [
        (".mail.example.com", "SID"), ("example.com", "a"), ("notexample.com", "b"),
        (".other.org", "c"),
    ])  # fmt: skip
    assert cookies.forget_site(profile, "example.com") == 2
    assert cookies.sites_in_profile(profile) == {"notexample.com": 1, "other.org": 1}


@pytest.mark.parametrize("bad", ["", "com", "a b.com", "%.com", "example.com'--"])
def test_a_site_name_that_is_not_a_site_is_refused(tmp_path: Path, bad: str) -> None:
    profile = _profile(tmp_path, [("example.com", "a")])
    with pytest.raises(ValueError):
        cookies.forget_site(profile, bad)


@pytest.mark.browser
def test_an_open_browser_is_asked_and_signed_out_of_one_site(
    tmp_path: Path, local_site: str
) -> None:
    from spa_core.integrations.browser.session import BrowserSession

    s = BrowserSession(tmp_path / "profile", headless=True)
    try:
        s.call(lambda ctx: ctx.add_cookies([
            {"name": "sid", "value": "v", "domain": ".mail.example.org", "path": "/"},
            {"name": "a", "value": "v", "domain": "example.org", "path": "/"},
            {"name": "b", "value": "v", "domain": ".other.net", "path": "/"},
        ]))  # fmt: skip
        name, sites = s.signed_in_sites()
        assert name and sites == {"example.org": 2, "other.net": 1}
        assert s.sign_out_of("example.org") == 2
        assert s.signed_in_sites()[1] == {"other.net": 1}
    finally:
        s.close()
