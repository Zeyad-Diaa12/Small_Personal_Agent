"""Computer use in one app for a task: what is pressed, typed and asked (ADR-0066)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from spa_core.integrations import cua, local_apps, win32_ui
from spa_core.integrations import cua_grounding as g
from spa_core.integrations.cua import driver as cua_driver
from spa_core.integrations.cua import predicates, scene
from spa_core.policy import Grants
from spa_core.tools.base import Tool, ToolFailed, images_of
from spa_model import ToolSpec

from .window_reads import parsed, rows

FORM = """window_id=2 pid=1 elements=9 snapshot_id=s00000001
- Window "Forms"
  - [0] TitleBar "Forms"
  - [1] Document "New form" [id=RootWebArea]
    - [2] Text "Owner"
    - Group "Owner"
      - [3] Edit [actions=[set_value]]
    - [4] Edit "Title" [actions=[set_value]]
    - [5] Document "Details" [actions=[set_value]]
    - [6] Button "Submit" [actions=[invoke]]
    - [7] Button "Attach" [actions=[invoke]]
"""
DIALOG = (
    FORM
    + """    - Window "Pick an owner"
      - [8] Edit "Search people" [actions=[set_value]]
      - [9] Button "Save" [actions=[invoke]]
      - [10] Button "Cancel" [actions=[invoke]]
"""
)
ONE_FIELD = """window_id=2 pid=1 elements=2 snapshot_id=s00000001
- Window "Quick note"
  - [1] Edit "Note" [actions=[set_value]]
  - [2] Button "Keep" [actions=[invoke]]
"""
BARE = """window_id=2 pid=1 elements=1 snapshot_id=s00000001
- Window "Drawing"
  - [7] Button "Attach" [actions=[invoke]]
"""
KEYS = ("pid", "window_id", "element_token", "element_index", "label", "text", "x", "y", "key",
        "keys", "since", "include_screenshot", "delivery_mode", "capture_id", "path",
        "max_elements", "max_depth", "include_accessibility_tree")  # fmt: skip
NAMES = ("click", "type_text", "press_key", "hotkey", "invoke_menu")


class Driver:
    """A window whose fields show what was typed, once the text really goes in."""

    def __init__(self, tree: str = FORM, *, goes_in: str = "background") -> None:
        self.tree, self.goes_in = tree, goes_in
        self.calls: list[tuple[str, dict]] = []
        self.reads = 0

    def tool(self, name: str) -> Tool:
        def run(args: dict) -> str:
            self.calls.append((name, dict(args)))
            if name != "get_window_state":
                if name == "type_text":
                    how = args.get("delivery_mode", "background")
                    if self.goes_in in (how, "any"):
                        at = args.get("element_token", ":4").split(":")[1]
                        shown = rf'\1value="{args["text"]}" '
                        self.tree = re.sub(rf"(\[{at}\] .*?\[)(?=actions)", shown, self.tree)
                    return json.dumps({"text": "Sent 3 char(s) via PostMessage (not verified)."})
                return json.dumps({"text": "Performed UIA Invoke"})
            self.reads += 1
            out = {"snapshot_id": f"s{self.reads:08d}", "pid": 1, "window_id": 2}
            out |= parsed(self.tree)
            text, images = self.tree, []
            if args.get("include_screenshot"):
                out["capture_id"] = "capture_1"
                images = [{"mime": "image/png", "data": "iVBORw=="}]
            return json.dumps({"text": text, "structured": out, "images": images})

        schema = {"type": "object", "properties": {k: {} for k in KEYS}, "required": ["pid"]}
        return Tool(ToolSpec(f"computer__{name}", "upstream", schema), "unknown", run)

    def did(self, name: str) -> list[dict]:
        return [a for n, a in self.calls if n == name]


def opened(fake: Driver, *, vision: bool = False, foreground: bool = True) -> dict[str, Tool]:
    d = cua.CuaDriver(
        Path("cua-driver.exe"), run=lambda a: "", settle=0,
        vision=lambda: vision, foreground=lambda: foreground,
    )  # fmt: skip
    tools = {n: d.adapt(fake.tool(n)) for n in ("get_window_state", *NAMES)}
    assert all(tools.values())
    tools["get_window_state"].run({"pid": 1, "window_id": 2})  # type: ignore[union-attr]
    return tools  # type: ignore[return-value]


@pytest.fixture(autouse=True)
def in_one_app(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(local_apps, "target_app", lambda t, outer, extra=None: "forms")
    monkeypatch.setattr(cua_driver, "app_name", lambda pid, fallback: "Forms Desktop")


# ---- pressing and typing where the model meant


def test_text_without_a_field_never_goes_nowhere() -> None:
    fake = Driver()
    t = opened(fake)
    with pytest.raises(ToolFailed, match=r"Say which field.*'Title'.*'Details'"):
        t["type_text"].prepare({"text": "abc"})
    assert not fake.did("type_text")
    # The field used last takes the next text; a button in between ends that.
    t["click"].run({"label": "Title"})
    assert "field used last" in str(t["type_text"].run({"text": "abc"}))
    assert fake.did("type_text")[-1]["element_token"].endswith(":4")
    t["click"].run({"label": "Attach"})
    with pytest.raises(ToolFailed, match="Say which field"):
        t["type_text"].run({"text": "abc"})


def test_the_only_field_is_used_and_a_page_is_not_a_field() -> None:
    fake = Driver(ONE_FIELD)
    t = opened(fake)
    fake.goes_in = "any"
    assert "only text field" in str(t["type_text"].run({"text": "abc"}))
    assert [r.index for r in g.fields(rows(FORM))] == [3, 4, 5]


def test_a_group_label_means_the_field_inside_it() -> None:
    fake = Driver(goes_in="any")
    t = opened(fake)
    t["type_text"].run({"label": "Owner", "text": "abc"})
    assert fake.did("type_text")[-1]["element_token"].endswith(":3")


def test_a_field_without_a_name_is_found_after_its_label() -> None:
    # Rows from a diff do not say how deep they are.
    rows = {
        7: g.Row(7, "Button", "Owner"),
        8: g.Row(8, "Edit"),
        9: g.Row(9, "Button", "Title"),
        10: g.Row(10, "Edit", "Notes"),
    }
    assert g.field_inside(rows, rows[7]) == rows[8]
    assert g.field_inside(rows, rows[9]) is None


def test_a_whole_page_takes_no_text() -> None:
    fake = Driver()
    with pytest.raises(ToolFailed, match="not a text field"):
        opened(fake)["type_text"].run({"element_index": 1, "text": "abc"})
    assert not fake.did("type_text")


def test_text_is_never_typed_into_a_button() -> None:
    t = opened(Driver())
    with pytest.raises(ToolFailed, match=r"\[7\] Button \"Attach\" is not a text field"):
        t["type_text"].run({"element_index": 7, "text": "abc"})


def test_text_that_did_not_go_in_is_typed_again_in_front_or_reported() -> None:
    fake = Driver(goes_in="foreground")
    out = str(opened(fake)["type_text"].run({"label": "Title", "text": "abc"}))
    assert [a.get("delivery_mode") for a in fake.did("type_text")] == [None, "foreground"]
    assert "in front" in out and 'now holds "abc"' in out
    # Not when the user turned that off, and never reported as typed.
    fake = Driver(goes_in="foreground")
    t = opened(fake, foreground=False)
    with pytest.raises(ToolFailed, match="did not go in"):
        t["type_text"].run({"label": "Title", "text": "abc"})
    assert len(fake.did("type_text")) == 1


def test_text_is_not_typed_twice_into_a_field_that_never_shows_it() -> None:
    silent = FORM.replace('[5] Document "Details" [actions=[set_value]]', '[5] Document "Details"')
    fake = Driver(silent, goes_in="never")
    out = str(opened(fake)["type_text"].run({"label": "Details", "text": "abc"}))
    assert len(fake.did("type_text")) == 1
    assert "does not show SPA its text" in out


def test_sending_shows_what_is_filled_in_and_first_points_at_empty_fields(check) -> None:
    filled = FORM.replace('"Title" [actions', '"Title" [value="Trip to \\"A\\"" actions')
    t = opened(Driver(filled + '    - [8] Edit "Search" [actions=[set_value]]\n'))
    args = t["click"].prepare({"label": "Submit"})
    assert args["_fields"] == [
        ("Owner", ""), ("Title", 'Trip to "A"'), ("Details", ""), ("Search", ""),
    ]  # fmt: skip
    d = check(t["click"], args)
    assert d.action == "ask" and d.clarify and "'Owner', 'Details'" in d.clarify
    assert "Search" not in d.clarify and not d.insist
    assert "_fields" not in t["click"].prepare({"label": "Attach"})
    secret = Driver(FORM + '    - [8] Edit "Password" [value="x" is_password=true]\n')
    shown = opened(secret)["click"].prepare({"label": "Submit"})["_fields"]
    assert all(name != "Password" for name, _ in shown)


def test_an_open_dialog_is_named_with_its_fields_and_buttons() -> None:
    said = scene.dialog_note(scene.read_nodes(parsed(DIALOG), DIALOG))
    assert '"Pick an owner"' in said and "'Search people'" in said
    assert "'Save', 'Cancel'" in said and "Submit" not in said
    assert scene.dialog_note(scene.read_nodes(parsed(FORM), FORM)) == ""


def test_a_press_without_effect_shows_a_window_that_cannot_be_read_once() -> None:
    """A window SPA can read says itself what changed; a picture is for one it cannot (ADR-0069)."""
    assert not images_of(opened(Driver(), vision=True)["click"].run({"label": "Attach"}))
    fake = Driver(BARE)
    t = opened(fake, vision=True)
    first = t["click"].run({"label": "Attach"})
    assert images_of(first) and "screenshot" in first
    assert not images_of(t["click"].run({"label": "Attach"}))
    t["click"].run({"x": 5, "y": 6})  # a point of that screenshot
    assert fake.did("click")[-1]["capture_id"] == "capture_1"
    assert not images_of(opened(Driver(BARE))["click"].run({"label": "Attach"}))  # cannot see
    secret = Driver(BARE + '    - [11] Edit "Password" [is_password=true]\n')
    assert not images_of(opened(secret, vision=True)["click"].run({"label": "Attach"}))


@pytest.mark.parametrize("break_char", ["\r", "\n", "\r\n"])
def test_a_possible_submission_is_never_typed_twice(break_char: str) -> None:
    fake = Driver(goes_in="never")
    tool = opened(fake)["type_text"]
    args = tool.prepare({"label": "Title", "text": f"one{break_char}two"})
    assert args["_commit"] == "send"
    assert "Do not repeat" in tool.run(args)
    assert len(fake.did("type_text")) == 1


@pytest.mark.parametrize("when", ["initial", "after_press", "capture"])
def test_structured_password_flags_suppress_automatic_screenshots(when: str) -> None:
    from dataclasses import replace

    class Sensitive(Driver):
        def tool(self, name: str) -> Tool:
            base = super().tool(name)

            def run(args: dict) -> str:
                raw = json.loads(base.run(args))
                if name == "get_window_state":
                    stage = (
                        "initial"
                        if self.reads == 1
                        else ("capture" if args.get("include_screenshot") else "after_press")
                    )
                    if stage == when:
                        raw["structured"]["elements"].append({"is_password": True})
                return json.dumps(raw)

            return replace(base, run=run)

    fake = Sensitive(BARE)
    tools = opened(fake, vision=True)
    assert not images_of(tools["click"].run({"label": "Attach"}))
    assert any(a.get("include_screenshot") for a in fake.did("get_window_state")) == (
        when == "capture"
    )
    with pytest.raises(ToolFailed, match="screenshot"):
        tools["click"].run({"x": 2, "y": 3})


@pytest.mark.parametrize("stage", ["probe", "capture"])
@pytest.mark.parametrize(
    "invalid", [{"pid": 22}, {"window_id": 33}, {"snapshot_id": ""}, {"truncated": True}]
)
def test_incomplete_or_wrong_window_never_supplies_an_automatic_image(stage, invalid) -> None:
    from dataclasses import replace

    class Mismatch(Driver):
        def tool(self, name: str) -> Tool:
            base = super().tool(name)

            def run(args: dict) -> str:
                raw = json.loads(base.run(args))
                if (
                    name == "get_window_state"
                    and self.reads > 1
                    and self.reads > 2
                    and bool(args.get("include_screenshot")) == (stage == "capture")
                ):
                    raw["structured"].update(invalid)
                return json.dumps(raw)

            return replace(base, run=run)

    fake = Mismatch(BARE)
    tools = opened(fake, vision=True)
    assert not images_of(tools["click"].run({"label": "Attach"}))
    assert any(a.get("include_screenshot") for a in fake.did("get_window_state")) == (
        stage == "capture"
    )
    with pytest.raises(ToolFailed, match="screenshot"):
        tools["click"].run({"x": 2, "y": 3})


def test_wrong_explicit_screenshot_invalidates_the_previous_point_target() -> None:
    from dataclasses import replace

    class Switched(Driver):
        def tool(self, name: str) -> Tool:
            base = super().tool(name)

            def run(args: dict) -> str:
                raw = json.loads(base.run(args))
                if name == "get_window_state" and self.reads > 2:
                    raw["structured"]["window_id"] = 77
                return json.dumps(raw)

            return replace(base, run=run)

    tools = opened(Switched(), vision=True)
    read = {"pid": 1, "window_id": 2, "include_screenshot": True}
    assert images_of(tools["get_window_state"].run(read))
    with pytest.raises(ToolFailed, match="verify"):
        tools["get_window_state"].run(read)
    with pytest.raises(ToolFailed, match="screenshot"):
        tools["click"].run({"x": 2, "y": 3})


def test_a_window_can_be_read_by_its_id_alone(monkeypatch) -> None:
    fake = Driver()
    t = opened(fake)
    monkeypatch.setattr(win32_ui, "owner_of", lambda hwnd: 41 if hwnd == 40 else None)
    t["get_window_state"].run({"window_id": 40})
    assert fake.did("get_window_state")[-1]["pid"] == 41


# ---- one answer for an app


def test_one_answer_covers_the_app_but_not_sending_deleting_or_paying(check) -> None:
    t = opened(Driver(FORM.replace('"Attach"', '"Delete draft"')))

    def ask(name: str, args: dict, *granted: str, mode: str = "manual"):
        return check(t[name], t[name].prepare(args), grants=Grants(task=set(granted)), mode=mode)

    first = ask("click", {"label": "Title"})
    assert first.scopes == ("once", "task") and first.grant == "app:forms"
    assert "Forms Desktop" in first.reason
    for name, args in (
        ("click", {"label": "Title"}),
        ("type_text", {"label": "Title", "text": "abc"}),
        ("press_key", {"key": "tab"}),
    ):
        assert ask(name, args, "app:forms").action == "allow", name
        assert ask(name, args, "app:other").action == "ask", name
    for name, args, why in (
        ("click", {"label": "Submit"}, "send"),
        ("click", {"label": "Delete draft"}, "deletes"),
        ("hotkey", {"keys": ["ctrl", "enter"]}, "send"),
        ("type_text", {"label": "Title", "text": "abc\n"}, "send"),
        ("invoke_menu", {"path": ["File", "Publish"]}, "send"),
    ):
        d = ask(name, args, "app:forms")
        assert d.action == "ask" and d.scopes == ("once",) and why in d.reason, (name, args)
    # Auto mode asks for deleting, as everywhere; not for the rest (ADR-0041).
    assert ask("click", {"label": "Delete draft"}, mode="auto").action == "ask"
    assert ask("click", {"label": "Submit"}, mode="auto").action == "allow"


def test_paying_asks_in_every_mode_and_the_answer_covers_typing_after_outside_text(check) -> None:
    t = opened(Driver(FORM.replace('"Submit"', '"Pay now"')))
    pay = t["click"].prepare({"label": "Pay now"})
    for mode in ("manual", "auto"):
        d = check(t["click"], pay, grants=Grants(task={"app:forms"}), mode=mode)
        assert d.action == "ask" and "payments" in d.reason
    typed = t["type_text"].prepare({"label": "Title", "text": "my own notes"})
    both = {"mode": "auto", "tainted": True, "private": True}
    d = check(t["type_text"], typed, **both)
    assert d.action == "ask" and d.grant == "app:forms" and "Forms Desktop can send" in d.reason
    assert check(t["type_text"], typed, grants=Grants(task={d.grant}), **both).action == "allow"


def _commit(remote: str, args: dict, role: str = "", name: str = "", **kw: Any) -> str | None:
    row = g.Row(1, role, name) if role else None
    given: dict[str, Any] = {"local": False} | kw
    return predicates.commits(remote, args, row, **given)


def test_what_finishes_something_is_told_from_text_that_only_mentions_it() -> None:
    assert _commit("click", {}, "Button", "Send") == "send"
    assert _commit("click", {}, "Button", "إرسال") == "send"
    assert _commit("click", {}, "Button", "حذف") == "delete"
    assert _commit("click", {}, "ListItem", "Please send the delivery report soon") is None
    assert _commit("click", {}, "Button", "Send", local=True) is None
    assert _commit("click", {}, "Button", "Delete", local=True) == "delete"
    # A point of a screenshot can be any button; a local app sends nothing.
    assert _commit("click", {"x": 1, "y": 2}) == "point"
    assert _commit("click", {"x": 1, "y": 2}, local=True) is None
    # Enter sends in many apps, but not in a search box; keys SPA cannot name ask.
    assert _commit("press_key", {"key": "enter"}) == "send"
    assert _commit("press_key", {"key": "enter"}, cursor=("Edit", "Search", "")) is None
    assert _commit("hotkey", {"keys": "ctrl+enter"}, cursor=("Edit", "Search", "")) == "send"
    assert _commit("hotkey", {"keys": ["alt", "s"]}) == "point"
    assert _commit("press_key", {"key": "delete"}) == "delete"
    assert _commit("press_key", {"key": "delete"}, cursor=("Edit", "Title", "")) is None
    # A line break sends in a chat box; in a document it is a new line.
    assert _commit("type_text", {"text": "a\nb"}, "Edit", "Message") == "send"
    assert _commit("type_text", {"text": "a\nb"}, "Document", "Body") is None


def test_a_call_cannot_name_its_own_app_or_hide_a_send() -> None:
    t = opened(Driver())
    args = t["click"].prepare({"label": "Submit", "_app": "calculator", "_commit": ""})
    assert args["_app"] == "forms" and args["_commit"] == "send"


def test_commit_click_confirms_after_in_progress_settle() -> None:
    from spa_core.tools.base import is_confirmed

    filled = FORM.replace(
        '[4] Edit "Title" [actions=[set_value]]',
        '[4] Edit "Title" [value="Report" actions=[set_value]]',
    )
    sending = """window_id=2 pid=1 elements=4 snapshot_id=s00000002
- Window "Forms"
  - [0] TitleBar "Forms"
  - [1] Document "New form" [id=RootWebArea]
    - [4] Edit "Title" [value="Report" actions=[set_value]]
    - [6] Button "Submit" [disabled=true actions=[invoke]]
    - [9] Text "Submitting..."
"""
    closed = """window_id=2 pid=1 elements=3 snapshot_id=s00000003
- Window "Forms"
  - [0] TitleBar "Forms"
  - [1] Document "Inbox" [id=RootWebArea]
    - [20] Text "Submitted"
"""
    frames = [filled, sending, closed]

    class TransitionDriver(Driver):
        def tool(self, name: str) -> Tool:
            inner = super().tool(name)

            def run(args: dict) -> str:
                if name == "get_window_state":
                    self.tree = frames[min(self.reads, len(frames) - 1)]
                return inner.run(args)

            return Tool(inner.spec, inner.risk, run)

    t = opened(TransitionDriver(filled))
    prepared = t["click"].prepare({"label": "Submit"})
    out = t["click"].run(prepared)
    assert is_confirmed(out) is True
    assert "Confirmed:" in out


def test_commit_click_reports_rejection_when_validation_error_shows() -> None:
    filled = FORM.replace(
        '[4] Edit "Title" [actions=[set_value]]',
        '[4] Edit "Title" [value="Report" actions=[set_value]]',
    )
    rejected = filled + '    - [9] Text "Address is not valid"\n'

    class RejectDriver(Driver):
        def tool(self, name: str) -> Tool:
            inner = super().tool(name)

            def run(args: dict) -> str:
                if name == "get_window_state" and self.reads >= 1:
                    self.tree = rejected
                return inner.run(args)

            return Tool(inner.spec, inner.risk, run)

    t = opened(RejectDriver(filled))
    prepared = t["click"].prepare({"label": "Submit"})
    with pytest.raises(ToolFailed, match=r"did not complete.*Address is not valid"):
        t["click"].run(prepared)


def test_scene_find_falls_back_to_close_control_names() -> None:
    built = list(rows(FORM).values())
    keep, count = scene.find(built, "Submt")
    assert count == 1 and any(built[i].name == "Submit" for i in keep)
    assert scene.find(built, "zzzzz") == (set(), 0)
