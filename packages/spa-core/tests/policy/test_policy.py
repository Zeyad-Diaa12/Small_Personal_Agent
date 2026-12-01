"""The permission policy (ADR-0012)."""

from __future__ import annotations

from pathlib import Path

from spa_core.policy import Grants


def test_read_only_runs_and_reversible_needs_allowed_folder(check, tools, tmp_path: Path) -> None:
    assert check(tools["list_files"], {"path": str(tmp_path)}).action == "allow"
    target = {"path": str(tmp_path / "a.txt"), "content": "x"}
    assert check(tools["write_file"], target, allowed=[tmp_path]).action == "allow"
    asked = check(tools["write_file"], target, allowed=[tmp_path / "other"])
    assert asked.action == "ask" and "always" not in asked.scopes


def test_overwriting_and_deleting_always_ask_without_always_allow(
    check, tools, tmp_path: Path
) -> None:
    existing = tmp_path / "a.txt"
    existing.write_text("old")
    d = check(tools["write_file"], {"path": str(existing), "content": "new"}, allowed=[tmp_path])
    assert (d.action, d.risk, d.scopes) == ("ask", "destructive", ("once",))
    grants = Grants(always={"delete_file"}, task={"delete_file"})
    d = check(tools["delete_file"], {"path": str(existing)}, allowed=[tmp_path], grants=grants)
    assert d.action == "ask"


def test_sensitive_asks_until_granted(check, tools) -> None:
    args = {"url": "https://example.com"}
    assert check(tools["fetch_url"], args).action == "ask"
    assert check(tools["fetch_url"], args, grants=Grants(task={"fetch_url"})).action == "allow"


def test_protected_and_secret_paths_are_denied(check, tools) -> None:
    d = check(tools["write_file"], {"path": "/sys-protected/x", "content": "x"}, allowed=["/"])
    assert d.action == "deny"
    d = check(tools["read_file"], {"path": str(Path.home() / ".ssh" / "id_rsa")})
    assert d.action == "deny"


def test_secret_folders_cannot_be_reached_by_odd_spellings(check, tools) -> None:
    home = Path.home()
    for raw in (home / ".ssh." / "id_rsa", home / "x" / ".." / ".SSH" / "config",
                home / ".config" / "gh" / "hosts.yml", home / ".netrc"):  # fmt: skip
        assert check(tools["read_file"], {"path": str(raw)}).action == "deny", raw


def test_memory_writes_always_ask_once(check, tools) -> None:
    d = check(tools["remember"], {"text": "x"}, grants=Grants(always={"remember"}))
    assert (d.action, d.scopes) == ("ask", ("once",))
