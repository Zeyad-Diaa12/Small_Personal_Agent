"""Computer use through cua-driver: what reaches the model, with which risk and arguments."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from spa_core.config import McpServerSettings, Settings
from spa_core.integrations import cua
from spa_core.integrations.cua_tools import HELD_BACK as OFFERS_HELD
from spa_core.integrations.cua_tools import OFFERS
from spa_core.integrations.mcp import ManagedServer, McpManager
from spa_core.tools.base import Tool, ToolFailed, images_of
from spa_model import ToolSpec

from .window_reads import parsed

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


PNG = "iVBORw=="  # base64 of the PNG signature start

# cua-driver 0.71 addresses a control as element_token "<snapshot_id>:<N>".
TOKEN_SCHEMA = {
    **SCHEMA,
    "properties": {
        **{k: v for k, v in SCHEMA["properties"].items() if k != "element_index"},
        "element_token": {"type": "string"},
    },
}


# What each fake driver tool was sent, by tool name, newest last.
SENT: dict[str, list[dict]] = {}


@pytest.fixture(autouse=True)
def _fresh_log() -> None:
    SENT.clear()


def remote(name: str, schema: dict | None = None, images: int = 0) -> Tool:
    """A cua-driver tool as the MCP manager wraps it for a structured managed server: the text
    echoes the arguments; window snapshots also return a snapshot id."""

    def run(args: dict) -> str:
        SENT.setdefault(name, []).append(json.loads(json.dumps(args)))
        structured = None
        if name == "get_window_state":
            five = {"element_index": 5, "role": "Button", "label": "Open", "actions": ["invoke"]}
            structured = {"snapshot_id": "s00000007", "elements": [five], **args}
        text = json.dumps(args, sort_keys=True)
        shots = [{"mime": "image/png", "data": PNG}] * images + [{"mime": "text/html", "data": PNG}]
        return json.dumps({"text": text, "structured": structured, "images": shots})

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
    return cua.CuaDriver(Path("cua-driver.exe"), run=lambda args: "", settle=0)


def test_cua_drivers_own_browser_tools_are_not_offered(driver: cua.CuaDriver) -> None:
    """SPA's own browser does web pages (ADR-0040 §5); the driver's browser tools are held."""
    for name in ("browser_navigate", "get_browser_state", "page", "browser_set_input_files"):
        assert driver.adapt(remote(name)) is None, name
        assert "SPA's browser" in driver.held_back[name]


def test_every_tool_is_offered_except_the_held_back_ones(driver: cua.CuaDriver) -> None:
    for held in OFFERS_HELD:
        assert driver.adapt(remote(held)) is None, held
    assert set(driver.held_back) == set(OFFERS_HELD)
    tools = {name: driver.adapt(remote(name)) for name in OFFERS}
    assert all(t is not None for t in tools.values())
    risks = {n: t.risk for n, t in tools.items() if t}
    assert risks["get_window_state"] == "read_only" and risks["type_text"] == "sensitive"
    assert risks["kill_app"] == "destructive" and risks["run_script"] == "destructive"
    assert "unknown" not in risks.values()
    core = {n for n, t in tools.items() if t and not t.deferred}
    assert {"get_window_state", "click", "list_windows"} <= core
    assert "run_steps" not in core  # loaded through find_tools (ADR-0035 note)
    assert len(core) <= 12 and tools["zoom"].deferred  # type: ignore[union-attr]
    assert all(len(t.spec.description) <= 220 for t in tools.values() if t)


def test_the_screen_is_one_step_away_and_honest_without_vision(
    driver: cua.CuaDriver, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Asked what was on the screen, a model listed window titles: the screenshot tool had to
    be found first (reported 2026-12-05). It is offered every step; without vision it says
    the model cannot see, instead of sending an image nobody looks at."""
    monkeypatch.setattr("spa_core.integrations.private_windows.private_on_screen", lambda: None)
    shot = driver.adapt(remote("get_desktop_state", images=1))
    assert shot is not None and not shot.deferred
    with pytest.raises(ToolFailed, match="cannot see images"):
        shot.run({})
    assert "get_desktop_state" not in SENT
    driver.vision = lambda: True
    assert images_of(shot.run({}))


def test_a_tool_spa_does_not_know_is_deferred_with_unknown_risk(driver: cua.CuaDriver) -> None:
    tool = driver.adapt(remote("brand_new_tool"))
    assert tool is not None and tool.deferred and tool.risk == "unknown"
    assert tool.spec.description == "A very long upstream description."


def test_schema_keeps_only_listed_arguments_with_short_docs(driver: cua.CuaDriver) -> None:
    tool = driver.adapt(remote("type_text"))
    assert tool is not None and tool.spec.description == OFFERS["type_text"].description
    schema = tool.spec.input_schema
    assert list(schema["properties"]) == ["pid", "window_id", "label", "element_index", "text"]
    # "target" is not offered, and SPA fills in the window read last (ADR-0035 §3).
    assert schema["required"] == []
    assert schema["properties"]["pid"]["description"] == cua.ARG_DOCS["pid"]
    assert schema["properties"]["text"]["description"] == "Text to type."
    assert "format" not in schema["properties"]["window_id"]
    assert tool.data_egress is None and tool.companion_state == "computer_use"


def test_arguments_are_filtered_and_snapshots_never_include_screenshots(
    driver: cua.CuaDriver,
) -> None:
    tool = driver.adapt(remote("get_window_state"))
    assert tool is not None
    tool.run({"pid": 1, "window_id": 2, "include_screenshot": True, "screenshot_out_file": "x",
              "max_elements": 99_999, "session": "s"})  # fmt: skip
    sent = SENT["get_window_state"][-1]
    assert sent["include_screenshot"] is False and sent["include_accessibility_tree"] is True
    assert sent["max_elements"] == cua.MAX_ELEMENTS and sent["max_depth"] == cua.MAX_DEPTH
    assert "screenshot_out_file" not in sent and "session" not in sent
    click = driver.adapt(remote("click"))
    assert click is not None
    click.run({"pid": 1, "target": {"kind": "desktop"}, "scope": "desktop"})
    assert SENT["click"][-1] == {"pid": 1, "window_id": 2}  # the window read last (ADR-0035)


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
    # No cursor overlay: it glided to where the driver thought a control was while the real
    # input went to the control itself, and on another PC it stopped short of what was
    # clicked (reported 2026-12-05). The companion shows what SPA does.
    assert server.env == cua.PRIVATE_ENV and server.settings.args == ["mcp", "--no-overlay"]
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


def test_a_hung_managed_server_starts_again_on_its_own() -> None:
    """ADR-0038: a dialog keeps cua-driver's call waiting, and every later call with it; SPA
    gives its calls a short limit and starts the driver again."""
    import sys

    echo = str(Path(__file__).with_name("echo_server.py"))
    events: list[tuple[str, dict]] = []
    manager = McpManager(lambda m, p: events.append((m, p)))
    managed = ManagedServer(
        McpServerSettings(name="computer", command=sys.executable, args=[echo]),
        lambda t: t, timeout=cua.CALL_SECONDS,
    )  # fmt: skip
    user = McpServerSettings(name="mine", command=sys.executable, args=[echo])
    try:
        manager.start([user], [managed])
        before = {t.name for t in manager.tools}
        assert any(n.startswith("computer__") for n in before)
        assert manager.restart("computer") is True
        assert {t.name for t in manager.tools} == before  # the same tools, a new process
        assert manager.restart("mine") is False  # only SPA's own servers restart this way
        assert sum(1 for m, p in events if m == "mcp.connected" and p["server"] == "computer") == 2
    finally:
        manager.stop()
    assert cua.CuaDriver(Path("x.exe")).server().timeout == cua.CALL_SECONDS < 60


def test_bringing_windows_forward_is_on_unless_turned_off() -> None:
    assert Settings().computer_foreground is True
    assert Settings.from_dict({"computer_foreground": False}).computer_foreground is False
    assert Settings.from_dict({"computer_foreground": "no"}).computer_foreground is True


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
    click.run({"pid": 10, "window_id": 100})
    assert SENT["click"][-1] == {"pid": 10, "window_id": 100}
    for args in ({"pid": 11}, {"pid": 12, "window_id": 102}, {"window_id": 100, "pid": 11}):
        with pytest.raises(ToolFailed, match="does not read or control"):
            click.run(args)


def test_actions_use_the_latest_snapshot_of_their_window(driver: cua.CuaDriver) -> None:

    click, state = driver.adapt(remote("click")), driver.adapt(remote("get_window_state"))
    assert click is not None and state is not None
    with pytest.raises(ToolFailed, match="get_window_state first"):
        click.run({"pid": 1, "window_id": 2, "element_index": 5})
    state.run({"pid": 1, "window_id": 2})
    click.run({"pid": 1, "window_id": 2, "element_index": 5})
    sent = SENT["click"][-1]
    assert sent["snapshot_id"] == "s00000007"
    with pytest.raises(ToolFailed):  # another window of the same app was never read
        click.run({"pid": 1, "window_id": 3, "element_index": 5})


def test_the_drivers_own_refusals_keep_their_kind(driver: cua.CuaDriver) -> None:
    click = driver.adapt(remote("click"))
    assert click is not None
    with pytest.raises(ToolFailed) as unread:
        click.run({"pid": 1, "window_id": 2, "element_index": 5})
    assert (unread.value.kind, unread.value.retry) == ("STALE_STATE", "no")


def test_actions_send_an_element_token_to_newer_drivers(driver: cua.CuaDriver) -> None:
    click = driver.adapt(remote("click", TOKEN_SCHEMA))
    state = driver.adapt(remote("get_window_state", TOKEN_SCHEMA))
    assert click is not None and state is not None
    assert "element_index" in click.spec.input_schema["properties"]
    assert "element_token" not in click.spec.input_schema["properties"]
    state.run({"pid": 1, "window_id": 2})
    click.run({"pid": 1, "window_id": 2, "element_index": 5})
    sent = SENT["click"][-1]
    assert sent["element_token"] == "s00000007:5" and "element_index" not in sent  # noqa: S105


def test_run_steps_turns_element_numbers_in_steps_into_tokens(driver: cua.CuaDriver) -> None:
    schema = {"type": "object", "properties": {"steps": {"type": "array"}}}
    steps = driver.adapt(remote("run_steps", schema))
    state = driver.adapt(remote("get_window_state", TOKEN_SCHEMA))
    assert steps is not None and state is not None
    with pytest.raises(ToolFailed, match="Read this window"):
        steps.run({"steps": [{"click": {"pid": 1, "window_id": 2, "element_index": 5}}]})
    state.run({"pid": 1, "window_id": 2})
    sent = json.loads(
        steps.run(
            {
                "steps": [
                    {"click": {"pid": 1, "window_id": 2, "element_index": 5}},
                    {"tool": "type_text", "args": {"pid": 1, "element_index": 5, "text": "x"}},
                ]
            }
        )
    )
    first, second = sent["steps"][0]["click"], sent["steps"][1]["args"]
    assert first["element_token"] == "s00000007:5" and "element_index" not in first  # noqa: S105
    assert second["element_token"] == "s00000007:5"  # noqa: S105
    with pytest.raises(ToolFailed, match="not in this window"):  # never passed on as it is
        steps.run({"steps": [{"click": {"pid": 1, "window_id": 2, "element_index": 6}}]})


def test_run_steps_refuses_private_targets_named_in_steps(
    driver: cua.CuaDriver, monkeypatch: pytest.MonkeyPatch
) -> None:
    from spa_core.integrations import private_windows as pw

    monkeypatch.setattr(pw, "private_reason", lambda pid, window: None)
    schema = {
        "type": "object",
        "properties": {"steps": {"type": "array"}, "app": {"type": "string"}},
    }
    steps = driver.adapt(remote("run_steps", schema))
    assert steps is not None
    ok = {"steps": [{"click": {"app": "Calculator", "role": "button", "name": "7"}}]}
    assert json.loads(steps.run(ok))["steps"]
    # A control's name is not a window: a "Sign in" button may be clicked.
    button = {"steps": [{"click": {"app": "Edge", "role": "button", "name": "Sign in"}}]}
    assert json.loads(steps.run(button))["steps"]
    for bad in (
        {"steps": [{"click": {"app": "Bitwarden", "role": "button", "name": "Unlock"}}]},
        {"steps": [{"tool": "type_text", "args": {"window": "InPrivate - Edge", "text": "x"}}]},
        {"app": "KeePassXC", "steps": [{"press_key": {"key": "return"}}]},
    ):
        with pytest.raises(ToolFailed, match="does not read or control"):
            steps.run(bad)


def test_launching_shells_or_programs_by_path_counts_as_running_code(
    driver: cua.CuaDriver,
) -> None:
    schema = {
        "type": "object",
        "properties": {"name": {"type": "string"}, "urls": {"type": "array"}},
    }
    launch = driver.adapt(remote("launch_app", schema))
    assert launch is not None
    assert not launch.executes({"name": "Notepad"})
    assert not launch.executes({"name": "Edge", "urls": ["https://example.com"]})
    for args in ({"name": "cmd"}, {"name": "PowerShell.exe"}, {"name": r"C:\x\run.exe"},
                 {"name": "Edge", "urls": ["file:///C:/x/run.bat"]}):  # fmt: skip
        assert launch.executes(args), args
    assert driver.adapt(remote("run_script")).executes({})  # type: ignore[union-attr]


def test_full_screen_capture_is_refused_while_a_private_window_shows(
    driver: cua.CuaDriver, monkeypatch: pytest.MonkeyPatch
) -> None:
    from spa_core.integrations import private_windows as pw

    side = {"type": "object", "properties": {"max_image_dimension": {"type": "integer"}}}
    driver.vision = lambda: True
    shot = driver.adapt(remote("get_desktop_state", side, images=1))
    assert shot is not None
    monkeypatch.setattr(pw, "private_on_screen", lambda: "a private window is on screen")
    with pytest.raises(ToolFailed, match="private window"):
        shot.run({})
    monkeypatch.setattr(pw, "private_on_screen", lambda: None)
    out = shot.run({"max_image_dimension": 4000})
    assert [im.mime for im in images_of(out)] == ["image/png"]  # other types are dropped
    assert images_of(out)[0].data == b"\x89PNG"
    assert "max_image_dimension" in out and "1280" in out  # capped


def test_window_reads_supersede_each_other_by_window(driver: cua.CuaDriver) -> None:
    state = driver.adapt(remote("get_window_state"))
    assert state is not None
    assert state.supersedes({"pid": 1, "window_id": 2}) == state.supersedes(
        {"pid": 1, "window_id": 2}
    )
    assert state.supersedes({"pid": 1, "window_id": 2}) != state.supersedes(
        {"pid": 1, "window_id": 3}
    )
    assert driver.adapt(remote("click")).supersedes({"pid": 1}) is None  # type: ignore[union-attr]


def test_an_app_filter_that_finds_nothing_falls_back_to_window_titles(
    driver: cua.CuaDriver, monkeypatch: pytest.MonkeyPatch
) -> None:
    from spa_core.integrations import private_windows as pw

    monkeypatch.setattr(pw, "private_reason", lambda pid, window: None)
    listing = "\n".join(
        [
            "Found 3 window(s) across 3 app(s).",
            '- ApplicationFrameHost.exe (pid 10) "Calculator" [window_id: 100]',
            '- notepad.exe (pid 11) "notes.txt - Notepad" [window_id: 101]',
            '- explorer.exe (pid 12) "Program Manager" [window_id: 102]',
        ]
    )

    def run(args: dict) -> str:
        text = "Found 0 window(s) across 0 app(s)." if args.get("app") else listing
        return json.dumps({"text": text, "structured": None, "images": 0})

    schema = {"type": "object", "properties": {"app": {"type": "string"}}}
    raw = Tool(spec=ToolSpec("computer__list_windows", "x", schema), risk="unknown", run=run)
    windows = driver.adapt(raw)
    assert windows is not None
    out = windows.run({"app": "Calculator"})
    assert "window_id: 100" in out and "notepad" not in out and "No app is named" in out
    assert "window_id: 101" in windows.run({"app": "notepad.exe"})
    assert windows.run({"app": "Paint"}).startswith("Found 0 window(s)")


def test_window_screenshots_only_when_asked_and_the_model_can_see() -> None:
    offer = OFFERS["get_window_state"]
    props = {"pid", "window_id", "include_screenshot", "max_image_dimension"}
    ask = {"pid": 1, "window_id": 2, "include_screenshot": True}
    assert cua.prepare("get_window_state", ask, offer, props)["include_screenshot"] is False
    seen = cua.prepare("get_window_state", ask, offer, props, look=True)
    assert seen["include_screenshot"] is True and seen["max_image_dimension"] == cua.MAX_IMAGE_SIDE
    quiet = cua.prepare("get_window_state", {"pid": 1, "window_id": 2}, offer, props, look=True)
    assert quiet["include_screenshot"] is False


def test_opening_a_web_address_in_an_app_sends_data_off() -> None:
    from spa_core.integrations.cua import _sends

    assert _sends("launch_app")({"name": "msedge", "urls": ["https://example.org/?q=x"]})
    assert not _sends("launch_app")({"name": "Calculator"})
    assert not _sends("click")({"pid": 1, "window_id": 2, "element_index": 3})


def test_the_installers_own_driver_is_used_first(monkeypatch, tmp_path: Path) -> None:
    # ADR-0039: the bundled, pinned copy wins over one the user installed.
    bundled = tmp_path / "runtime" / "cua-driver.exe"
    bundled.parent.mkdir()
    bundled.write_bytes(b"MZ")
    users = tmp_path / "users" / "cua-driver.exe"
    monkeypatch.setattr("spa_core.integrations.cua.shutil.which", lambda name: str(users))
    # The desktop app joins "runtime/cua-driver/cua-driver.exe" with forward slashes.
    monkeypatch.setenv("SPA_BUNDLED_CUA_DRIVER", f"{tmp_path}/runtime/cua-driver.exe")
    assert cua.find_driver() == bundled
    monkeypatch.setattr(cua.CuaDriver, "version", lambda self: "0.71.1")
    monkeypatch.setattr(cua.CuaDriver, "telemetry", lambda self: "disabled")
    assert cua.status()["bundled"] is True
    # A path to a missing file (a development run) falls back to the user's copy.
    monkeypatch.setenv("SPA_BUNDLED_CUA_DRIVER", str(tmp_path / "missing.exe"))
    assert cua.find_driver() == users


def test_clipboard_and_watching_tools_are_marked(driver: cua.CuaDriver) -> None:
    """The clipboard rule and the repeat allowance apply to computer use too (ADR-0053)."""
    tools = {name: driver.adapt(remote(name)) for name in OFFERS}
    clipboard = {n for n, t in tools.items() if t and "clipboard" in t.side_effects}
    assert clipboard == {"clipboard_read", "clipboard_write"}
    watching = {n for n, t in tools.items() if t and t.watches}
    assert watching == {"list_windows", "get_window_state", "get_desktop_state", "verify_state"}


def test_computer_use_hides_sign_in_secrets_in_reads_diffs_errors_and_audit(
    harness, tmp_path: Path
) -> None:
    """A sign-in callback code in an address bar never reaches the model, events or audit
    (ADR-0050 §3)."""
    from spa_model import ModelResponse

    tree_val = "TOK_TREE_9988"
    diff_val = "TOK_DIFF_7766"
    tree = (
        "window_id=2 pid=1 elements=4 snapshot_id=s00000001\n\n"
        f'- [1] Edit "Address bar" [value="app.example.org/cb#code={tree_val}" '
        "actions=[set_value]]\n"
        f'- [2] Button "Open link app.example.org/cb?state={tree_val}" '
        "[actions=[invoke]]\n"
        f'- [3] Button "Open link backup app.example.org/cb?state={tree_val}" '
        "[actions=[invoke]]\n"
        '- [4] Button "Continue" [actions=[invoke]]\n'
    )
    diff = (
        "window_id=2 pid=1 elements=1 snapshot_id=s00000002\n\n"
        f'- [1] Edit "Address bar" [value="app.example.org/mail/#code={diff_val}&x=1" '
        "actions=[set_value]]\n"
        '- [4] Button "Continue" [actions=[invoke]]\n'
    )
    schema = {
        "type": "object",
        "properties": {
            "pid": {"type": "integer"},
            "window_id": {"type": "integer"},
            "element_token": {"type": "string"},
            "since": {"type": "string"},
            "include_screenshot": {"type": "boolean"},
            "include_accessibility_tree": {"type": "boolean"},
            "max_elements": {"type": "integer"},
            "max_depth": {"type": "integer"},
        },
        "required": ["pid", "window_id"],
    }
    reads = 0

    def fake_read(args: dict) -> str:
        nonlocal reads
        reads += 1
        snap = f"s{reads:08d}"
        structured = {"snapshot_id": snap, "pid": 1, "window_id": 2}
        text = diff if clicked else tree
        return json.dumps({"text": text, "structured": structured | parsed(text)})

    clicked: list[bool] = []

    def fake_click(args: dict) -> str:
        clicked.append(True)
        return json.dumps({"text": "Sent: Performed UIA Invoke"})

    drv = cua.CuaDriver(Path("cua-driver.exe"), run=lambda a: "", settle=0)
    get_state = drv.adapt(Tool(ToolSpec("computer__get_window_state", "r", schema), "u", fake_read))
    click = drv.adapt(Tool(ToolSpec("computer__click", "c", schema), "u", fake_click))
    assert get_state is not None and click is not None

    # Direct checks: read, click diff, and ambiguous-label error all hide secrets.
    read_out = str(get_state.run({"pid": 1, "window_id": 2}))
    assert tree_val not in read_out and "#code=•••" in read_out
    with pytest.raises(ToolFailed) as exc_info:
        click.run({"pid": 1, "window_id": 2, "label": "Open link"})
    assert tree_val not in str(exc_info.value) and "state=•••" in str(exc_info.value)
    click_out = str(click.run({"pid": 1, "window_id": 2, "label": "Continue"}))
    assert diff_val not in click_out and "#code=•••&x=1" in click_out

    clicked.clear()
    # Through the agent controller: events and audit log also never hold either secret.
    drv2 = cua.CuaDriver(Path("cua-driver.exe"), run=lambda a: "", settle=0)
    g2 = drv2.adapt(Tool(ToolSpec("computer__get_window_state", "r", schema), "u", fake_read))
    c2 = drv2.adapt(Tool(ToolSpec("computer__click", "c", schema), "u", fake_click))
    assert g2 is not None and c2 is not None
    replies = iter(
        [
            ModelResponse.of_call("computer__get_window_state", {"pid": 1, "window_id": 2}),
            ModelResponse.of_call(
                "computer__click", {"pid": 1, "window_id": 2, "label": "Open link"}
            ),
            ModelResponse.of_call(
                "computer__click", {"pid": 1, "window_id": 2, "label": "Continue"}
            ),
            ModelResponse.of_text("Done."),
        ]
    )
    h = harness(lambda msgs, specs: next(replies), extra=[g2, c2])
    h.settings.approval_mode = "auto"
    h.agent.submit("check the window")
    h.wait_for("task.completed")
    event_blob = json.dumps(h.events)
    audit_blob = json.dumps(h.audit.tail(50))
    for marker in (tree_val, diff_val):
        assert marker not in event_blob
        assert marker not in audit_blob
