"""Typing into programs that run what they are given counts as running code (ADR-0027)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from spa_core.integrations import code_hosts, cua, private_windows
from spa_core.tools.base import Tool, ToolFailed
from spa_model import ToolSpec

PROCESSES = {10: r"C:\Windows\System32\cmd.exe", 11: r"C:\Windows\System32\notepad.exe",
             12: r"C:\Windows\explorer.exe", 13: r"C:\Tools\Python\python.exe"}  # fmt: skip
WINDOWS = {100: (10, "Command Prompt"), 101: (11, "notes.txt - Notepad"), 102: (12, "Run"),
           103: (12, "Downloads"), 104: (11, "shell scripting notes - Notepad")}  # fmt: skip


@pytest.fixture(autouse=True)
def fake_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(private_windows, "process_exe", PROCESSES.get)
    monkeypatch.setattr(private_windows, "window_owner_and_title", lambda w: WINDOWS[w])
    monkeypatch.setattr(private_windows, "visible_windows", lambda minimized=False: [*WINDOWS])
    monkeypatch.setattr(private_windows, "private_reason", lambda pid, window: None)


def test_names() -> None:
    names = ("cmd", "PowerShell.exe", "Windows PowerShell", "Windows Terminal", "python", "mshta")
    names += (r"C:\x\wscript.exe", "Git Bash", "Git CMD", "Python 3.13 (64-bit)", "Node.js")
    for name in names:
        assert code_hosts.is_interpreter(name), name
    others = ("Notepad", "Calculator", "Microsoft Edge", r"C:\Shell Stuff\notepad.exe")
    for name in (*others, "Xbox Control Center", "R Studio", "Paint"):
        assert not code_hosts.is_interpreter(name), name
    assert code_hosts.is_code_host("explorer.exe") and not code_hosts.is_interpreter("explorer")


def test_launcher_chords() -> None:
    for keys in (["win", "r"], "win+r", "Win+X", ["windows"], ["super", "s"]):
        assert code_hosts.launcher_chord(keys), keys
    for keys in (["ctrl", "c"], "alt+f4", ["win", "left"], None, 5):
        assert not code_hosts.launcher_chord(keys), keys


def test_windows_that_run_code() -> None:
    assert code_hosts.window_runs_code(10, None)  # cmd.exe
    assert code_hosts.window_runs_code(None, 100)
    assert code_hosts.window_runs_code(None, 102)  # the Run dialog
    assert code_hosts.window_runs_code(None, 103)  # File Explorer
    assert not code_hosts.window_runs_code(11, 101)
    assert not code_hosts.window_runs_code(None, 104)  # a title is not a program


def adapted(name: str, props: dict | None = None) -> Tool:
    def run(args: dict) -> str:
        return json.dumps({"text": json.dumps(args), "structured": None, "images": []})

    schema = {"type": "object", "properties": props or {"pid": {}, "window_id": {}, "text": {}}}
    tool = cua.CuaDriver(Path("cua-driver.exe"), run=lambda args: "").adapt(
        Tool(spec=ToolSpec(f"computer__{name}", "x", schema), risk="unknown", run=run)
    )
    assert tool is not None
    return tool


def test_typing_into_a_code_host_counts_as_running_code() -> None:
    typing = adapted("type_text")
    assert typing.executes({"pid": 10, "window_id": 100, "text": "del /q *"})
    assert typing.executes({"pid": 12, "window_id": 102, "text": "cmd"})
    assert not typing.executes({"pid": 11, "window_id": 101, "text": "hello"})
    keys = adapted("hotkey", {"pid": {}, "window_id": {}, "keys": {}})
    assert keys.executes({"pid": 11, "window_id": 101, "keys": ["win", "r"]})
    assert not keys.executes({"pid": 11, "window_id": 101, "keys": ["ctrl", "s"]})
    assert adapted("double_click").executes({"pid": 12, "window_id": 103})
    assert not adapted("click").executes({"pid": 10, "window_id": 100})


def test_launching_interpreters_counts_as_running_code() -> None:
    launch = adapted("launch_app", {"name": {}, "urls": {}})
    for name in ("python", "mshta", "Windows PowerShell", "wscript.exe", r"C:\x\tool.exe"):
        assert launch.executes({"name": name}), name
    for name in ("Notepad", "Calculator", "explorer"):
        assert not launch.executes({"name": name}), name


def test_run_steps_checks_every_step() -> None:
    steps = adapted("run_steps", {"steps": {}, "pid": {}, "window_id": {}, "app": {}})
    # Typing into cmd, by the batch's default window, by a step's own window, or by name.
    assert steps.executes({"pid": 10, "window_id": 100, "steps": [{"type_text": {"text": "x"}}]})
    assert steps.executes({"steps": [{"tool": "type_text", "pid": 10, "text": "x"}]})
    assert steps.executes({"steps": [{"type_text": {"app": "Windows Terminal", "text": "x"}}]})
    assert steps.executes({"steps": [{"hotkey": {"keys": ["win", "r"]}}]})
    assert not steps.executes(
        {"pid": 11, "window_id": 101, "steps": [{"type_text": {"text": "x"}}, {"wait_for": {}}]}
    )


def test_run_steps_refuses_tools_outside_the_action_list() -> None:
    steps = adapted("run_steps", {"steps": {}, "pid": {}, "window_id": {}})
    for bad in (
        {"tool": "run_script", "args": {"code": "x"}},
        {"tool": "set_config", "key": "telemetry", "value": True},
        {"launch_app": {"name": "cmd"}},
        {"click": {}, "kill_app": {}},
        "click",
    ):
        with pytest.raises(ToolFailed, match="run_steps cannot run"):
            steps.run({"steps": [bad]})


def test_run_steps_strips_hidden_arguments_and_keeps_the_call_as_sent() -> None:
    steps = adapted("run_steps", {"steps": {}, "pid": {}, "window_id": {}})
    call = {
        "steps": [
            {"click": {"pid": 11, "role": "button", "name": "OK", "screenshot_out_file": "a.png"}},
            {"tool": "zoom", "pid": 11, "x1": 0, "include_screenshot": True},
        ]
    }
    sent = json.loads(steps.run(call))
    assert "screenshot_out_file" not in sent["steps"][0]["click"]
    assert sent["steps"][1]["include_screenshot"] is False
    assert "screenshot_out_file" in call["steps"][0]["click"]  # the model's call is untouched
