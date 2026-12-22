"""The permission policy (ADR-0012)."""

from __future__ import annotations

from pathlib import Path

from spa_core.policy import Grants


def test_read_only_runs_and_reversible_needs_allowed_folder(check, tools, tmp_path: Path) -> None:
    listing = {"path": str(tmp_path)}
    assert check(tools["list_files"], listing, allowed=[tmp_path]).action == "allow"
    target = {"path": str(tmp_path / "a.txt"), "content": "x"}
    said = f"write a.txt in {tmp_path.name}"
    assert check(tools["write_file"], target, allowed=[tmp_path], user_words=said).action == "allow"
    asked = check(tools["write_file"], target, allowed=[tmp_path / "other"], user_words=said)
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


def test_memory_changes_run_with_undo_until_the_chat_read_outside_text(check, tools) -> None:
    """ADR-0036: no card in a clean chat (the chat shows Undo); once the chat read text written
    by others, every memory change asks once, in both modes and even with a grant."""
    for name, args in (("remember", {"text": "x"}), ("forget", {"id": 1}),
                       ("set_profile", {"field": "preferred_name", "value": "Z"})):  # fmt: skip
        for mode in ("manual", "auto"):
            assert check(tools[name], args, mode=mode).action == "allow"
            d = check(tools[name], args, mode=mode, tainted=True,
                      grants=Grants(always={name}, task={name}))  # fmt: skip
            assert (d.action, d.scopes) == ("ask", ("once",)), (name, mode)
    assert check(tools["recall"], {"query": "x"}, tainted=True).action == "allow"


def test_the_user_can_still_make_memory_changes_ask(check, tools) -> None:
    d = check(tools["remember"], {"text": "x"}, overrides={"remember": "sensitive"})
    assert d.action == "ask"


def test_a_raised_risk_never_skips_the_outside_text_check(check, tools) -> None:
    raised = {"remember": "sensitive"}
    d = check(tools["remember"], {"text": "x"}, overrides=raised, mode="auto", tainted=True)
    assert (d.action, d.scopes) == ("ask", ("once",))
    d = check(tools["remember"], {"text": "x"}, overrides=raised, tainted=True,
              grants=Grants(always={"remember"}))  # fmt: skip
    assert (d.action, d.scopes) == ("ask", ("once",))
