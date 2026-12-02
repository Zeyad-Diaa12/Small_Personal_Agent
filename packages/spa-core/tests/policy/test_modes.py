"""Manual and Auto approvals (ADR-0027), and SPA's own data folder (protected in both)."""

from __future__ import annotations

from pathlib import Path

from spa_core.policy import Grants, decide
from spa_core.policy.paths import off_limits_folders
from spa_core.tools.base import Tool
from spa_model import ToolSpec


def _external(risk: str = "unknown", source: str = "notes") -> Tool:
    spec = ToolSpec(f"{source}__do", "", {"type": "object", "properties": {}})
    return Tool(spec=spec, risk=risk, run=lambda a: "", source=source, untrusted=True)


def test_auto_runs_what_manual_asks_for(tools, check, tmp_path: Path) -> None:
    target = str(tmp_path / "elsewhere" / "old.txt")
    for name, args in [
        ("delete_file", {"path": target}),
        ("write_file", {"path": target, "content": "x"}),
        ("fetch_url", {"url": "https://example.com"}),
        ("clipboard_read", {}),
    ]:
        assert check(tools[name], args, allowed=[tmp_path / "ok"]).action == "ask", name
        d = check(tools[name], args, allowed=[tmp_path / "ok"], mode="auto")
        assert (d.action, d.reason) == ("allow", "auto mode"), name


def test_auto_still_asks_for_code_and_money(tools, check, tmp_path: Path) -> None:
    d = check(tools["run_command"], {"command": "dir"}, allowed=[tmp_path], mode="auto")
    assert (d.action, d.scopes) == ("ask", ("once",))
    for name in ("setup.exe", "run.ps1", "setup.exe.", "macro.xlsm"):
        args = {"path": str(tmp_path / name)}
        d = check(tools["open_path"], args, allowed=[tmp_path], mode="auto")
        assert (d.action, d.scopes) == ("ask", ("once",)), name
    deck = {"path": str(tmp_path / "rec_sys.pptx")}
    assert check(tools["open_path"], deck, allowed=[tmp_path], mode="auto").action == "allow"
    pay = Tool(
        spec=ToolSpec("pay", "", {}), risk="sensitive", run=lambda a: "", side_effects=("money",)
    )
    assert check(pay, {}, mode="auto").action == "ask"


def test_auto_never_lifts_a_deny(tools, check, tmp_path: Path) -> None:
    d = check(tools["write_file"], {"path": "/sys-protected/x", "content": ""}, mode="auto")
    assert d.action == "deny"
    d = check(tools["read_file"], {"path": str(Path.home() / ".ssh" / "id_rsa")}, mode="auto")
    assert d.action == "deny"


def test_after_reading_others_text_auto_asks_before_what_cannot_be_undone(
    tools, check, tmp_path: Path
) -> None:
    target = {"path": str(tmp_path / "ok" / "a.txt")}
    d = check(tools["delete_file"], target, allowed=[tmp_path / "ok"], mode="auto", tainted=True)
    assert (d.action, d.scopes) == ("ask", ("once",))
    assert "outside SPA" in d.reason
    d = check(tools["remember"], {"text": "x"}, mode="auto", tainted=True)
    assert d.action == "ask"
    write = {"path": str(tmp_path / "ok" / "a.txt"), "content": "x"}
    allowed = [tmp_path / "ok"]
    assert (
        check(tools["write_file"], write, allowed=allowed, mode="auto", tainted=True).action
        == "allow"
    )
    away = {"path": str(tmp_path / "elsewhere" / "a.txt"), "content": "x"}
    d = check(tools["write_file"], away, allowed=allowed, mode="auto", tainted=True)
    assert d.action == "ask"
    assert check(tools["write_file"], away, allowed=allowed, mode="auto").action == "allow"


def test_writing_where_files_run_by_themselves_always_asks(tools, check, tmp_path: Path) -> None:
    startup = tmp_path / "AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Startup/run.bat"
    for target in (
        startup,
        tmp_path / "Documents/WindowsPowerShell/Microsoft.PowerShell_profile.ps1",
        tmp_path / ".bashrc",
        tmp_path / "repo/.git/hooks/pre-commit",
        tmp_path / ".config/autostart/x.desktop",
    ):
        for mode in ("manual", "auto"):
            d = check(
                tools["write_file"], {"path": str(target), "content": "x"},
                allowed=[tmp_path], mode=mode,
            )  # fmt: skip
            assert (d.action, d.scopes) == ("ask", ("once",)), (target, mode)
    move = {"source": str(tmp_path / "a.bat"), "destination": str(startup)}
    assert check(tools["move_file"], move, allowed=[tmp_path], mode="auto").action == "ask"


def test_auto_runs_unknown_mcp_tools_only_from_trusted_servers(check) -> None:
    assert check(_external(), {}, mode="auto").action == "ask"
    d = check(_external(), {}, mode="auto", trusted_sources=frozenset({"notes"}))
    assert d.action == "allow"
    assert check(_external("reversible"), {}, mode="auto").action == "allow"


def test_spa_data_folder_is_protected_from_every_writing_tool(
    tools, tmp_path: Path, monkeypatch
) -> None:
    data = tmp_path / "spa-data"
    monkeypatch.setenv("SPA_DATA_DIR", str(data))
    forbidden = off_limits_folders()
    assert data in forbidden
    inside = str(data / "config.json")
    writers = [t for t in tools.values() if t.writes({k: inside for k in _props(t)})]
    assert {"write_file", "delete_file", "move_file", "copy_file", "zip_files", "unzip"} <= {
        t.name for t in writers
    }
    for t in writers:
        args = {k: inside for k in _props(t)}
        for mode in ("manual", "auto"):
            d = decide(
                t, args, allowed_folders=[str(data)], overrides={}, grants=Grants(),
                forbidden=forbidden, mode=mode,
            )  # fmt: skip
            assert d.action == "deny", (t.name, mode)


def _props(t: Tool) -> list[str]:
    props = t.spec.input_schema.get("properties", {})
    return [k for k, v in props.items() if v.get("type") == "string"]


def test_spa_own_data_cannot_be_read_by_any_tool(tools, tmp_path: Path, check) -> None:
    """Settings (MCP keys), chats and memory never reach the model, in either mode."""
    own = tmp_path / "SPA"
    (own / "config.json").parent.mkdir()
    (own / "config.json").write_text("{}")
    for mode in ("manual", "auto"):
        d = check(tools["read_file"], {"path": str(own / "config.json")}, mode=mode, own_data=own)
        assert d.action == "deny" and "SPA's own" in d.reason


def test_always_allow_counts_only_where_it_may_be_offered(tools, check) -> None:
    from spa_core.policy import Grants
    from spa_core.tools.base import Tool
    from spa_model import ToolSpec

    spec = ToolSpec("computer__click", "Click.", {"type": "object", "properties": {}})
    click = Tool(spec=spec, risk="sensitive", run=lambda a: "", side_effects=("computer",))
    hand_edited = Grants(always={"computer__click", "web_search"})
    assert check(click, {}, grants=hand_edited).action == "ask"
    assert check(tools["web_search"], {"query": "x"}, grants=hand_edited).action == "allow"
    assert check(click, {}, grants=Grants(task={"computer__click"})).action == "allow"


def test_after_outside_text_sending_data_off_the_computer_asks(tools, check) -> None:
    """A page could hide an instruction to put what the model read into a web address."""
    from spa_core.policy import Grants

    fetch, search = tools["fetch_url"], tools["web_search"]
    assert check(fetch, {"url": "https://example.org"}, mode="auto").action == "allow"
    d = check(fetch, {"url": "https://example.org/?q=secret"}, mode="auto", tainted=True)
    assert d.action == "ask" and d.scopes == ("once",) and "off the computer" in d.reason
    # Manual mode too, even with "always" granted for the tool.
    always = Grants(always={"web_search"})
    assert check(search, {"query": "x"}, grants=always).action == "allow"
    assert check(search, {"query": "x"}, grants=always, tainted=True).action == "ask"
    # An MCP server's tools send their arguments to it: trusted or not, they ask then too.
    trusted = frozenset({"notes"})
    from dataclasses import replace

    ext = replace(_external(risk="reversible"), data_egress="arguments go to the server")
    assert check(ext, {}, mode="auto", trusted_sources=trusted).action == "allow"
    assert check(ext, {}, mode="auto", tainted=True, trusted_sources=trusted).action == "ask"
    # Things that stay on the computer are unaffected.
    assert check(tools["get_time"], {}, mode="auto", tainted=True).action == "allow"
