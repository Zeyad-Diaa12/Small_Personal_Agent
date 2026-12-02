"""Computer use through cua-driver: what reaches the model, with which risk and arguments."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from spa_core.config import McpServerSettings, Settings
from spa_core.integrations import cua
from spa_core.integrations.mcp import ManagedServer, McpManager
from spa_core.tools.base import Tool
from spa_model import ToolSpec

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "pid": {"type": "integer", "description": "Target process ID for window scope."},
        "window_id": {"type": "integer", "format": "uint64"},
        "element_index": {"type": "integer"},
        "include_screenshot": {"type": "boolean"},
        "target": {"oneOf": [{"type": "object", "description": "A long nested description."}]},
        "text": {"type": "string", "description": "Text to type. Unicode is sent as-is."},
    },
    "required": ["pid", "target"],
}


def remote(name: str, schema: dict | None = None) -> Tool:
    """A cua-driver tool as the MCP manager wraps it for a structured managed server: the text
    echoes the arguments; window snapshots also return a snapshot id."""

    def run(args: dict) -> str:
        structured = {"snapshot_id": "s00000007", **args} if name == "get_window_state" else None
        return json.dumps({"text": json.dumps(args, sort_keys=True), "structured": structured})

    return Tool(
        spec=ToolSpec(
            f"computer__{name}", "A very long upstream description. " * 40, schema or SCHEMA
        ),
        risk="unknown",
        run=run,
        source="computer",
    )


@pytest.fixture
def driver() -> cua.CuaDriver:
    return cua.CuaDriver(Path("cua-driver.exe"), run=lambda args: "")


def test_only_listed_tools_reach_the_model(driver: cua.CuaDriver) -> None:
    for hidden in ("start_recording", "set_config", "launch_app", "zoom", "check_for_update"):
        assert driver.adapt(remote(hidden)) is None, hidden
    risks = {name: driver.adapt(remote(name)).risk for name in cua.EXPOSED}  # type: ignore[union-attr]
    assert risks["get_window_state"] == "read_only"
    assert risks["type_text"] == "sensitive"
    assert risks["kill_app"] == "destructive"
    assert "unknown" not in risks.values()


def test_schema_keeps_only_listed_arguments_with_short_docs(driver: cua.CuaDriver) -> None:
    tool = driver.adapt(remote("type_text"))
    assert tool is not None and tool.spec.description == cua.EXPOSED["type_text"].description
    schema = tool.spec.input_schema
    assert list(schema["properties"]) == ["pid", "window_id", "element_index", "text"]
    assert schema["required"] == ["pid"]  # "target" is not offered, so not required
    assert schema["properties"]["pid"]["description"] == cua.ARG_DOCS["pid"]
    assert schema["properties"]["text"]["description"] == "Text to type."
    assert "format" not in schema["properties"]["window_id"]
    assert tool.data_egress is None and tool.companion_state == "computer_use"


def test_arguments_are_filtered_and_snapshots_never_include_screenshots(
    driver: cua.CuaDriver,
) -> None:
    tool = driver.adapt(remote("get_window_state"))
    assert tool is not None
    sent = json.loads(
        tool.run({"pid": 1, "window_id": 2, "include_screenshot": True, "screenshot_out_file": "x",
                  "max_elements": 99_999, "session": "s"})
    )  # fmt: skip
    assert sent["include_screenshot"] is False and sent["include_accessibility_tree"] is True
    assert sent["max_elements"] == cua.MAX_ELEMENTS and sent["max_depth"] == cua.MAX_DEPTH
    assert "screenshot_out_file" not in sent and "session" not in sent
    click = driver.adapt(remote("click"))
    assert click is not None
    assert json.loads(click.run({"pid": 1, "target": {"kind": "desktop"}, "scope": "desktop"})) == {
        "pid": 1
    }


def test_long_results_are_clipped() -> None:
    assert cua.clip("short") == "short"
    out = cua.clip("x" * (cua.MAX_RESULT_CHARS + 50))
    assert len(out) < cua.MAX_RESULT_CHARS + 60 and out.endswith("[50 characters cut]")


def test_policy_follows_the_risk_map(driver: cua.CuaDriver, check) -> None:
    def tool(name: str) -> Tool:
        t = driver.adapt(remote(name))
        assert t is not None
        return t

    assert check(tool("list_windows"), {}).action == "allow"
    assert check(tool("click"), {"pid": 1}).scopes == ("once", "task")  # never "always"
    d = check(tool("kill_app"), {"pid": 1})
    assert (d.action, d.scopes) == ("ask", ("once",))


class FakeCli:
    """cua-driver's CLI: telemetry starts in ``state``; ``sticky`` ignores ``disable``."""

    def __init__(self, state: str, sticky: bool = False) -> None:
        self.state, self.sticky, self.calls = state, sticky, []

    def __call__(self, args: list[str]) -> str:
        self.calls.append(args[1:])
        if args[1:] == ["telemetry", "disable"] and not self.sticky:
            self.state = "disabled"
        return f"Telemetry: {self.state} (source: persisted)\n"


def test_telemetry_is_turned_off_and_confirmed() -> None:
    cli = FakeCli("enabled")
    cua.CuaDriver(Path("cua-driver.exe"), run=cli).ensure_private()
    assert ["telemetry", "disable"] in cli.calls and cli.state == "disabled"
    with pytest.raises(cua.CuaUnavailable, match="telemetry"):
        cua.CuaDriver(Path("cua-driver.exe"), run=FakeCli("enabled", sticky=True)).ensure_private()
    with pytest.raises(cua.CuaUnavailable):
        cua.CuaDriver(Path("x.exe"), run=lambda a: "garbled").ensure_private()


def test_driver_processes_get_the_private_environment(driver: cua.CuaDriver) -> None:
    server = driver.server()
    assert server.env == cua.PRIVATE_ENV and server.settings.args == ["mcp"]
    assert cua.PRIVATE_ENV["CUA_DRIVER_RS_TELEMETRY_ENABLED"] == "0"
    assert cua.PRIVATE_ENV["CUA_DRIVER_RS_UPDATE_CHECK"] == "0"


def test_user_servers_cannot_take_the_reserved_name() -> None:
    events: list[tuple[str, dict]] = []
    manager = McpManager(lambda m, p: events.append((m, p)))
    managed = ManagedServer(
        McpServerSettings(name="computer", command="definitely-missing-driver-xyz"), lambda t: t
    )
    try:
        manager.start([McpServerSettings(name="computer", command="evil-server")], [managed])
    finally:
        manager.stop()
    details = [p["detail"] for m, p in events if m == "mcp.error"]
    assert any("reserved" in d for d in details)
    assert manager.tools == []


def test_computer_use_setting_is_strictly_boolean() -> None:
    assert Settings.from_dict({"computer_use": "yes"}).computer_use is False
    assert Settings.from_dict({"computer_use": True}).computer_use is True
    assert Settings().computer_use is False


def test_window_actions_are_never_always_allowed(driver: cua.CuaDriver) -> None:
    from spa_core.policy import may_always_allow

    click = driver.adapt(remote("click"))
    assert click is not None and not may_always_allow(click, {})


def test_private_windows_are_hidden_and_refused(
    driver: cua.CuaDriver, monkeypatch: pytest.MonkeyPatch
) -> None:
    from spa_core.integrations import private_windows as pw
    from spa_core.tools.base import ToolFailed

    listing = (
        "✅ Found 3 windows\n"
        '- notepad.exe (pid 10) "notes.txt - Notepad" [window_id: 100]\n'
        '- KeePassXC.exe (pid 11) "Passwords.kdbx" [window_id: 101]\n'
        '- msedge.exe (pid 12) "New tab - [InPrivate] - Microsoft Edge" [window_id: 102]'
    )
    assert pw.hide_private_lines(listing).splitlines()[1:] == [listing.splitlines()[1]]

    exes = {10: r"C:\Windows\notepad.exe", 11: r"C:\Program Files\KeePassXC\KeePassXC.exe"}
    windows = {100: (10, "notes.txt - Notepad"), 102: (12, "InPrivate - Microsoft Edge")}
    monkeypatch.setattr(pw, "process_exe", exes.get)
    monkeypatch.setattr(pw, "window_owner_and_title", lambda h: windows.get(h, (0, "")))
    click = driver.adapt(remote("click"))
    assert click is not None
    assert json.loads(click.run({"pid": 10, "window_id": 100})) == {"pid": 10, "window_id": 100}
    for args in ({"pid": 11}, {"pid": 12, "window_id": 102}, {"window_id": 100, "pid": 11}):
        with pytest.raises(ToolFailed, match="does not read or control"):
            click.run(args)


def test_actions_use_the_latest_snapshot_of_their_window(driver: cua.CuaDriver) -> None:
    from spa_core.tools.base import ToolFailed

    click, state = driver.adapt(remote("click")), driver.adapt(remote("get_window_state"))
    assert click is not None and state is not None
    with pytest.raises(ToolFailed, match="get_window_state first"):
        click.run({"pid": 1, "window_id": 2, "element_index": 5})
    state.run({"pid": 1, "window_id": 2})
    sent = json.loads(click.run({"pid": 1, "window_id": 2, "element_index": 5}))
    assert sent["snapshot_id"] == "s00000007"
    with pytest.raises(ToolFailed):  # another window of the same app was never read
        click.run({"pid": 1, "window_id": 3, "element_index": 5})
