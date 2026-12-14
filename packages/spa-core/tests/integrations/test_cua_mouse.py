"""One real click where a press did nothing (ADR-0067). "Use my mouse" was removed (ADR-0071).

Nothing here moves the real pointer: every position is faked."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from spa_core.config import Settings
from spa_core.integrations import cua, local_apps, win32_ui
from spa_core.integrations import cua_grounding as g
from spa_core.integrations.cua import constants, predicates
from spa_core.integrations.cua import driver as cua_driver
from spa_core.tools.base import Tool, ToolFailed
from spa_model import ToolSpec

from .window_reads import parsed, rows

TREE = """window_id=2 pid=1 elements=6 snapshot_id=s00000001
- Window "Forms"
  - [0] TitleBar "Forms"
  - [1] Button "Next page" [actions=[invoke]]
  - [2] Button "Send" [actions=[invoke]]
  - [3] Button [actions=[invoke]]
  - [4] Text "Second row"
  - [5] Edit "Title" [actions=[set_value]]
  - [6] Button "Old entry" [enabled=false actions=[invoke]]
"""
ROWS = [(r.index, r.role, r.name) for r in rows(TREE).values()]
KEYS = ("pid", "window_id", "element_token", "label", "element_index", "text", "x", "y", "key",
        "since", "include_screenshot", "delivery_mode", "capture_id", "max_elements", "max_depth",
        "include_accessibility_tree", "tree_format", "session", "from_x", "from_y", "to_x",
        "to_y")  # fmt: skip
NAMES = ("click", "double_click", "type_text", "press_key", "drag", "bring_to_front")


class Driver:
    """A window that answers only the kinds of press in ``answers``."""

    def __init__(self, *answers: str) -> None:
        self.answers = answers
        self.calls: list[tuple[str, dict]] = []
        self.reads, self.changed, self.late = 0, False, 0
        self.left, self.page = 100, 1

    def tool(self, name: str) -> Tool:
        return Tool(
            ToolSpec(
                f"computer__{name}",
                "upstream",
                {"type": "object", "properties": {k: {} for k in KEYS}, "required": ["pid"]},
            ),
            "unknown",
            lambda args: json.dumps(self.answer(name, dict(args))),
        )

    def answer(self, name: str, args: dict) -> dict:
        self.calls.append((name, args))
        if name == "bring_to_front":
            return {"text": "ok", "structured": {"landed_on_target": True}}
        if name != "get_window_state":
            kind = "space" if name == "press_key" else args.get("delivery_mode", "background")
            self.changed = self.changed or kind in self.answers
            return {"text": "Sent, effect not verified"}
        out: dict = {"pid": 1, "window_id": 2}
        out["window_bounds"] = {"x": self.left, "y": 50, "width": 400, "height": 300}
        if args.get("tree_format") == "elements":
            assert args["session"]  # never the model's own snapshot
            out["elements"] = [
                {
                    "element_index": i,
                    "role": role,
                    "label": name,
                    "frame": {"x": self.left + 10, "y": 60 + 20 * i, "w": 40, "h": 10},
                }
                for i, role, name in ROWS
            ]
            return {"text": "", "structured": out | {"snapshot_id": "other"}}
        self.reads += 1
        out["snapshot_id"] = f"s{self.reads:08d}"
        images = []
        if args.get("include_screenshot"):
            out |= {"capture_id": "capture_1", "frame_scale": 0.5}
            images = [{"mime": "image/png", "data": "iVBORw=="}]
        if self.changed and self.late <= 0:
            self.changed, self.page = False, self.page + 1
        self.late -= self.reads > 1
        tree = f'{TREE}  - Text "Page {self.page}"\n'
        return {"text": tree, "structured": out | parsed(tree), "images": images}

    def did(self, name: str) -> list[dict]:
        return [a for n, a in self.calls if n == name]

    def pressed(self) -> list[str]:
        return [
            "space" if n == "press_key" else a.get("delivery_mode", "background")
            for n, a in self.calls
            if n in ("click", "press_key", "double_click", "drag")
        ]


@pytest.fixture(autouse=True)
def windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(local_apps, "target_app", lambda t, outer, extra=None: "forms")
    monkeypatch.setattr(cua_driver, "app_name", lambda pid, fallback: "Forms")
    monkeypatch.setattr(win32_ui, "covered_by", lambda hwnd, x, y: None)


def opened(fake: Driver, *, foreground: bool = True) -> tuple[cua.CuaDriver, dict[str, Tool]]:
    d = cua.CuaDriver(
        Path("cua-driver.exe"), run=lambda a: "", settle=0, vision=lambda: True,
        foreground=lambda: foreground,
    )  # fmt: skip
    tools = {n: d.adapt(fake.tool(n)) for n in ("get_window_state", *NAMES)}
    tools["get_window_state"].run({"pid": 1, "window_id": 2})  # type: ignore[union-attr]
    return d, tools  # type: ignore[return-value]


def press(t: dict[str, Tool], **args: object) -> str:
    """As the controller does it: settled first, then run."""
    return str(t["click"].run(t["click"].prepare(args)))  # type: ignore[misc]


# ---- a press that changed nothing


def test_a_button_that_ignores_a_press_gets_one_real_click_and_is_remembered() -> None:
    fake = Driver("foreground")
    _, t = opened(fake)
    out = press(t, label="Next page")
    assert fake.pressed() == ["space", "foreground"]
    assert "with a real click" in out and "Page 2" in out and g.NO_CHANGE not in out
    press(t, label="Next page")  # known now: no press that does nothing first
    assert fake.pressed()[2:] == ["foreground"]


def test_a_real_click_that_changes_nothing_either_ends_there() -> None:
    fake = Driver()
    _, t = opened(fake)
    out = press(t, label="Next page")
    assert fake.pressed() == ["space", "foreground"]
    assert g.NO_CHANGE in out and "nothing either" in out and "click it again" not in out


def test_an_effect_that_shows_late_is_not_pressed_twice() -> None:
    fake = Driver("space")
    _, t = opened(fake)
    fake.late = 1
    assert "Page 2" in press(t, label="Next page")
    assert fake.pressed() == ["space"]


@pytest.mark.parametrize("target", [
    {"label": "Send"}, {"element_index": 3}, {"element_index": 0}, {"label": "Title"},
])  # fmt: skip
def test_what_could_happen_twice_or_is_not_pressed_gets_no_second_click(target: dict) -> None:
    fake = Driver()
    _, t = opened(fake)
    press(t, **target)
    assert "foreground" not in fake.pressed() and len(fake.pressed()) == 1


def test_a_disabled_button_is_not_pressed_and_says_what_is_still_empty() -> None:
    fake = Driver("foreground")
    _, t = opened(fake)
    with pytest.raises(ToolFailed, match=r"\[6\].*is disabled.*Still empty: 'Title'"):
        press(t, element_index=6)
    assert not fake.pressed()


def test_text_in_a_row_that_reacts_to_the_mouse_is_clicked_for_real() -> None:
    fake = Driver("foreground")
    _, t = opened(fake)
    assert "Page 2" in press(t, label="Second row")
    assert fake.pressed() == ["background", "foreground"]


def test_no_real_click_when_the_user_turned_it_off_or_a_window_covers_it(monkeypatch) -> None:
    fake = Driver("foreground")
    _, t = opened(fake, foreground=False)
    press(t, label="Next page")
    assert fake.pressed() == ["space"]
    monkeypatch.setattr(win32_ui, "covered_by", lambda hwnd, x, y: "On top")
    fake = Driver("foreground")
    _, t = opened(fake)
    assert "'On top' stays on top" in press(t, label="Next page")
    assert fake.pressed() == ["space"]


def test_a_missing_position_prevents_real_clicks(monkeypatch) -> None:
    fake = Driver("foreground")
    d, t = opened(fake)
    monkeypatch.setattr(d, "_spot", lambda *_: None)
    press(t, label="Next page")
    assert fake.pressed() == ["space"]
    monkeypatch.setattr(win32_ui, "has_class", lambda *_: True)
    monkeypatch.setitem(constants.CLASSIC, "Button", ("X",))
    with pytest.raises(ToolFailed, match="position"):
        press(t, label="Next page")
    assert fake.pressed() == ["space"]


def test_a_covered_classic_tab_says_what_is_in_the_way(monkeypatch) -> None:
    monkeypatch.setattr(win32_ui, "has_class", lambda hwnd, *names: True)
    monkeypatch.setattr(win32_ui, "covered_by", lambda hwnd, x, y: "On top")
    monkeypatch.setitem(constants.CLASSIC, "Button", ("X",))
    fake = Driver("foreground")
    _, t = opened(fake)
    with pytest.raises(ToolFailed, match="'On top' stays on top"):
        press(t, label="Next page")
    assert not fake.pressed()


@pytest.mark.parametrize("name", ["Pay now", "Delete", "Send", "Share", "Authorize", "", "إرسال"])
def test_what_finishes_something_is_never_repeated(name: str) -> None:
    assert predicates.finishes(name)
    assert not predicates.finishes("Next page")


def test_the_model_never_gets_the_driver_own_pointer_scope() -> None:
    d = cua.CuaDriver(Path("cua-driver.exe"), run=lambda a: "", settle=0)
    schema = {"type": "object", "properties": {"cursor_id": {}, "scope": {}}}
    sent: list[dict] = []
    tool = Tool(
        ToolSpec("computer__move_cursor", "upstream", schema),
        "unknown",
        lambda a: str(sent.append(a)) and json.dumps({"text": "ok"}),
    )
    adapted = d.adapt(tool)
    assert adapted is not None and "scope" not in adapted.spec.input_schema["properties"]
    adapted.run({"cursor_id": "a", "scope": "desktop"})
    assert sent == [{"cursor_id": "a"}]


def test_an_old_use_my_mouse_setting_is_dropped() -> None:
    assert "computer_mouse" not in Settings.from_dict({"computer_mouse": True}).to_dict()


def test_a_control_is_matched_only_when_certain() -> None:
    frame = {"x": 1, "y": 1, "w": 2, "h": 2}
    row = g.Row(4, "Button", "Open")

    def el(index: int, name: str = "Open", **kw: object) -> dict:
        return {"element_index": index, "role": "Button", "label": name, "frame": frame} | kw

    assert g.frame_of(row, [el(3), el(4)]) == frame
    assert g.frame_of(row, [el(9)]) == frame  # renumbered, but the only one
    assert g.frame_of(row, [el(3), el(5)]) is None
    assert g.frame_of(row, [el(4, "Close")]) is None
    assert g.frame_of(row, [el(4, frame={"x": 1, "y": 1, "w": 0, "h": 0})]) is None
