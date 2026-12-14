"""SPA's keys in the settings (ADR-0062): the structure check, moving the old Summon key,
refusing a bad key on patch and falling back on load."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from threading import RLock
from typing import Any

import pytest
from spa_core.api.routers import settings_rpc
from spa_core.api.server import RpcError
from spa_core.config import Settings
from spa_core.config.companion import SHORTCUT_DEFAULTS, ShortcutSettings, clean_combo
from spa_core.config.store import load_settings, settings_path

# The shared case table. Keep it in step with the `CASES` table in
# `companion/src-tauri/src/shortcuts.rs`. The third column is the companion's answer (the stored
# form, or the rule that refuses it); the fourth is the core's. The core checks only the
# structure, so it must accept every combo the companion accepts, and may accept more.
CASES = [
    ("summon", "Ctrl+Alt+Space", "Ctrl+Alt+Space", "Ctrl+Alt+Space"),
    ("summon", "shift+ctrl+j", "Ctrl+Shift+J", "Ctrl+Shift+J"),
    ("stop_all", "Ctrl+Alt+Shift+K", "Ctrl+Alt+Shift+K", "Ctrl+Alt+Shift+K"),
    ("summon", "control+alt+escape", "Ctrl+Alt+Esc", "Ctrl+Alt+Esc"),
    ("summon", "Win+Alt+S", "R1", None),
    ("summon", "Alt+Space", "R2", None),
    ("stop_all", "Ctrl+Alt+Delete", "R2", "Ctrl+Alt+Delete"),
    ("search_settings", "K", "R3", None),
    ("search_settings", "Shift+K", "R4", "Shift+K"),
    ("summon", "Ctrl+J", "R5", None),
    ("summon", "Ctrl+Alt+F12", "R6", "Ctrl+Alt+F12"),
    ("search_settings", "Ctrl+C", "R7", "Ctrl+C"),
    ("summon", "Ctrl+Alt+CapsLock", "R9", None),
    ("stop_all", "", "R10", None),
    ("summon", "", "", ""),
    ("close_panel", "Esc", "Esc", "Esc"),
    ("complete_command", "Tab", "Tab", "Tab"),
    ("close_panel", "Tab", "R3", None),
    ("search_settings", "F2", "F2", "F2"),
    ("complete_command", "Ctrl+Alt+BracketLeft", "Ctrl+Alt+BracketLeft", "Ctrl+Alt+BracketLeft"),
]


def _core(action: str, combo: str) -> str | None:
    try:
        return clean_combo(action, combo)
    except ValueError:
        return None


@pytest.mark.parametrize(("action", "combo", "companion", "core"), CASES)
def test_the_shared_case_table(action: str, combo: str, companion: str, core: str | None) -> None:
    assert len(CASES) == 20
    assert _core(action, combo) == core
    if not companion.startswith("R"):
        assert core == companion, "the core accepts everything the companion accepts"


def test_every_key_name_the_companion_accepts() -> None:
    names = [
        "Space", "Enter", "Esc", "Tab", "Backspace", "Delete", "Insert", "Home", "End", "PageUp",
        "PageDown", "Up", "Down", "Left", "Right", "Backquote", "Minus", "Equal", "BracketLeft",
        "BracketRight", "Backslash", "Semicolon", "Quote", "Comma", "Period", "Slash",
        *"ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", *(f"F{n}" for n in range(1, 25)),
    ]  # fmt: skip
    for name in names:
        assert clean_combo("summon", f"Ctrl+Alt+{name}") == f"Ctrl+Alt+{name}"
    aliases = {"escape": "Esc", "ArrowUp": "Up", "KeyQ": "Q", "Digit7": "7", "f5": "F5"}
    for alias, name in aliases.items():
        assert clean_combo("summon", f"Ctrl+Alt+{alias}") == f"Ctrl+Alt+{name}"
    for bad in ("Ctrl+Alt+F25", "Ctrl+Alt+F05", "Ctrl+Ctrl+K", "Ctrl+Alt", "Ctrl+Alt+;"):
        assert _core("summon", bad) is None, bad


def test_defaults() -> None:
    s = Settings.from_dict({}).companion.shortcuts
    assert {a: getattr(s, a) for a in SHORTCUT_DEFAULTS} == SHORTCUT_DEFAULTS
    assert s.send_with == "enter"


def test_the_old_summon_key_moves_over() -> None:
    def moved(old: Any) -> str:
        return Settings.from_dict(
            {"companion": {"summon_shortcut": old}}
        ).companion.shortcuts.summon

    assert moved("ctrl+shift+space") == "Ctrl+Shift+Space"
    assert moved("") == ""  # it was turned off, and stays off
    assert moved(None) == ""
    for refused in ("Alt+Space", "Win+Space", "Super+Alt+S", "Ctrl+J", "nonsense"):
        assert moved(refused) == "Ctrl+Alt+Space", refused
    # A new block wins over the old field.
    both = {"companion": {"summon_shortcut": "Ctrl+Shift+J", "shortcuts": {"summon": ""}}}
    assert Settings.from_dict(both).companion.shortcuts.summon == ""
    assert "summon_shortcut" not in Settings.from_dict({}).to_dict()["companion"]


def test_round_trip() -> None:
    s = Settings.from_dict(
        {
            "companion": {
                "shortcuts": {"summon": "", "search_settings": "F3", "send_with": "ctrl_enter"}
            }
        }
    )
    again = Settings.from_dict(json.loads(json.dumps(s.to_dict())))
    assert again.companion.shortcuts == s.companion.shortcuts
    assert again.companion.shortcuts.send_with == "ctrl_enter"


def test_a_corrupt_load_falls_back_per_action(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="spa.config"):
        s = ShortcutSettings.from_dict(
            {
                "summon": "Alt+Space",
                "stop_all": "",
                "search_settings": 7,
                "close_panel": "Ctrl+Alt+Space",  # Summon's key: the second loses it
                "complete_command": "Ctrl+Shift+J",
                "send_with": "shout",
            }
        )
    assert s == ShortcutSettings(complete_command="Ctrl+Shift+J")
    assert len(caplog.records) == 5  # one line each: four bad values and the shared key


def test_two_actions_on_one_key_on_load() -> None:
    s = ShortcutSettings.from_dict({"summon": "Ctrl+Alt+Shift+K", "complete_command": "Ctrl+K"})
    assert s.stop_all == "Ctrl+Alt+Shift+K"  # Stop everything keeps its key
    assert s.summon == "Ctrl+Alt+Space"  # back to its default
    assert (s.search_settings, s.complete_command) == ("Ctrl+K", "Tab")
    # When the default is taken too, the action is left not set.
    s = ShortcutSettings.from_dict({"stop_all": "Ctrl+Alt+Space", "summon": "Ctrl+Alt+Space"})
    assert (s.stop_all, s.summon) == ("Ctrl+Alt+Space", "")


def test_load_settings_keeps_everything_else(tmp_path: Any, monkeypatch: Any) -> None:
    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path))
    settings_path().write_text(
        json.dumps({"max_steps": 33, "companion": {"shortcuts": {"stop_all": "Win+K"}}}),
        encoding="utf-8",
    )
    s = load_settings()
    assert s.max_steps == 33  # a bad key never resets the rest
    assert s.companion.shortcuts.stop_all == "Ctrl+Alt+Shift+K"


# --- settings.patch and settings.set ------------------------------------------------------------


class _Tools:
    def all(self) -> list[Any]:
        return []


@dataclass
class _App:
    settings: Settings = field(default_factory=Settings)
    settings_lock: RLock = field(default_factory=RLock)
    settings_revision: str = "r0"
    tools: Any = field(default_factory=_Tools)
    audit: Any = None
    saved: int = 0

    def apply_settings(self, new: Settings) -> None:
        self.settings = new
        self.saved += 1
        self.settings_revision = f"r{self.saved}"


def _patch(app: _App, shortcuts: dict[str, Any]) -> dict[str, Any]:
    patch = {"patch": {"companion": {"shortcuts": shortcuts}}}
    return settings_rpc.settings_patch(app, patch)  # type: ignore[arg-type]


def test_a_patch_changes_one_shortcut_only() -> None:
    app = _App()
    _patch(app, {"search_settings": "F3"})
    _patch(app, {"summon": "ctrl+shift+space"})
    s = app.settings.companion.shortcuts
    assert (s.search_settings, s.summon, s.stop_all) == (
        "F3",
        "Ctrl+Shift+Space",
        "Ctrl+Alt+Shift+K",
    )
    assert app.settings.companion.scale == 3


def test_a_move_between_actions_is_one_patch() -> None:
    app = _App()
    _patch(app, {"summon": "", "search_settings": "Ctrl+Alt+Space"})
    s = app.settings.companion.shortcuts
    assert (s.summon, s.search_settings) == ("", "Ctrl+Alt+Space")


@pytest.mark.parametrize(
    "bad",
    [
        {"stop_all": ""},
        {"summon": "Alt+Space"},
        {"summon": "Win+Alt+S"},
        {"close_panel": "K"},
        {"search_settings": "Ctrl+Alt+Shift+K"},  # Stop everything's key
        {"send_with": "shift_enter"},
        {"summon": 5},
    ],
)
def test_a_bad_patch_is_refused_and_nothing_changes(bad: dict[str, Any]) -> None:
    app = _App()
    before = app.settings.to_dict()
    with pytest.raises(RpcError) as refused:
        _patch(app, bad)
    assert refused.value.code == -32602
    assert "Invalid shortcut for " in str(refused.value)
    assert app.settings.to_dict() == before and app.saved == 0


def test_unknown_shortcut_names_are_refused() -> None:
    with pytest.raises(RpcError, match=r"companion\.shortcuts\.open_chat"):
        _patch(_App(), {"open_chat": "Ctrl+Alt+O"})
    with pytest.raises(RpcError, match="must be an object"):
        settings_rpc.settings_patch(
            _App(),  # type: ignore[arg-type]
            {"patch": {"companion": {"shortcuts": "Ctrl+K"}}},
        )


def test_settings_set_refuses_a_bad_key_too() -> None:
    app = _App()
    values = app.settings.to_dict()
    values["companion"]["shortcuts"]["stop_all"] = ""
    with pytest.raises(RpcError, match="Invalid shortcut for stop_all"):
        settings_rpc.settings_set(app, {"settings": values})  # type: ignore[arg-type]
    assert app.saved == 0
