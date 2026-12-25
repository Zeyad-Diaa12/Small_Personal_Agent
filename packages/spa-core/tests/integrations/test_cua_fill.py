"""``fill``: text into fields by name, each one checked (ADR-0069). No window is touched."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from spa_core.integrations import cua, local_apps, win32_ui, win32_uia
from spa_core.integrations.cua import driver as cua_driver
from spa_core.integrations.cua import scene
from spa_core.integrations.cua.constants import SHELL_WAITS
from spa_core.tools.base import NeedsUser, Tool, ToolFailed
from spa_model import ModelResponse, ToolSpec

from .window_reads import printed

KEYS = ("pid", "window_id", "element_token", "text", "value", "key", "modifiers",
        "delivery_mode", "include_screenshot", "tree_format", "session")  # fmt: skip
NAMES = ("set_value", "click", "type_text", "press_key", "bring_to_front")
PEOPLE = ("Dana Reyes", "Daniel Osei", "Mei Tanaka")
ROOMS = ("None", "Maple", "Cedar")


class Desk:
    """A made-up web-based form that keeps its own state from typing, as framework apps do:
    a box for people that is only a group, a line, a large text and a button that needs people."""

    def __init__(self, *, web: bool = True, details: str = "", choices: bool = False) -> None:
        self.web = web
        self.loose, self.people = "", []
        self.shown = {"Topic": "", "Details": details}  # what the window shows
        self.state = dict(self.shown)  # what the app itself knows
        self.cursor: str | None = None
        self.all = False
        self.dialog = False
        self.deaf = False
        self.choices = choices  # also a drop-down, a tick box and a list with a search
        self.room, self.menu, self.urgent = "None", False, False
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.reads = 0

    def nodes(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = [{"role": "Window", "label": "Desk", "depth": 0}]
        n = 0

        def add(role: str, label: str, depth: int = 2, **more: Any) -> None:
            nonlocal n
            node = {"role": role, "label": label, "depth": depth, "enabled": True, "actions": [],
                    "in_web_content": self.web} | more  # fmt: skip
            out.append(node | {"element_index": n})
            n += 1

        add("Edit", "Address", 1, actions=["set_value"], in_web_content=False, value="desk")
        add("Document", "Desk", 1, in_web_content=False)
        add("Button", "People")
        out.append({"role": "Group", "label": "People", "depth": 2, "in_web_content": self.web})
        for p in self.people:
            add("Button", p, 3)
        if self.loose:
            add("Text", self.loose, 3)
            for p in PEOPLE:
                if self.loose.lower() in p.lower() and p not in self.people:
                    add("ListItem", p, 3)
        for name, text in self.shown.items():
            tall: dict[str, Any] = {
                "frame": {"x": 0, "y": 0, "w": 300, "h": 120 if name == "Details" else 24}
            }
            held: dict[str, Any] = {"value": text} if text else {}
            add("Edit", name, actions=["set_value"], **held, **tall)
        if self.choices:
            add("ComboBox", "Room", value=self.room, actions=["expand"])
            for r in ROOMS if self.menu else ():
                add("ListItem", r, 3)
            add("CheckBox", "Urgent", selected=self.urgent, actions=["toggle"])
            add("List", "Keys")
            for k in ("North", "South", "Attic"):
                if self.shown["Topic"].lower() in k.lower():
                    add("ListItem", k, 3)
        add("Edit", "Passcode", is_password=True)
        add("Button", "Submit", enabled=bool(self.people))
        if self.dialog:
            out.append({"role": "Window", "label": "Pick", "depth": 2, "in_web_content": self.web})
            add("Edit", "Find", 3, actions=["set_value"])
        return out

    def tool(self, name: str) -> Tool:
        schema = {"type": "object", "properties": {k: {} for k in KEYS}, "required": []}
        return Tool(ToolSpec(f"computer__{name}", "upstream", schema), "unknown",
                    lambda a: json.dumps(self.answer(name, dict(a))))  # fmt: skip

    def _at(self, args: dict[str, Any]) -> str | None:
        if "element_token" not in args:
            return self.cursor
        index = int(args["element_token"].split(":")[1])
        return next(n["label"] for n in self.nodes() if n.get("element_index") == index)

    def answer(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "get_window_state":
            self.reads += 1
            data, text = printed(self.nodes())
            ids = {"snapshot_id": f"s{self.reads}", "pid": 1, "window_id": 2}
            return {"text": text, "structured": data | ids}
        self.calls.append((name, args))
        at = self._at(args)
        if name == "set_value" and at:
            self.shown[at] = args["value"].replace("\r\n", "\n")  # shown, but a web app never knew
            if not self.web:
                self.state[at] = self.shown[at]
        elif at in PEOPLE and (name == "click" or (name == "press_key" and args["key"] == "space")):
            self.people.append(at)
            self.loose = ""
        elif name == "click" and at == "Urgent":
            self.urgent = not self.urgent
        elif name == "click" and at == "Room":
            self.menu = True
        elif name == "press_key" and args["key"] == "escape":
            self.menu = False
        elif name == "press_key" and args["key"] == "delete":
            assert self.cursor is not None
            left = "" if self.all else self.shown[self.cursor][1:]
            self._typed, self.all = {}, False
            self.shown[self.cursor] = self.state[self.cursor] = left
        elif name == "press_key":
            self.cursor = at
            self.all = args["key"] == "a"
            if args["key"] == "return":
                assert args["modifiers"] == ["shift"], "Enter alone can send"
                self._type("\n")
        elif name == "type_text":
            if args.get("delivery_mode") != "foreground":  # as the driver answers for a web page
                raise ToolFailed("Background delivery is not available for this window. Retry")
            self.cursor = at or self.cursor
            self._type(args["text"])
        return {"text": "Sent, effect not verified", "structured": {"landed_on_target": True}}

    def _type(self, text: str) -> None:
        if self.deaf or self.cursor is None:
            return
        if self.cursor == "Room":
            self.room = next((r for r in ROOMS if r.lower() == text.lower()), self.room)
            return
        if self.cursor == "People":
            self.loose += text
            return
        held = "" if self.all else self.shown[self.cursor]
        if self.all:
            self._typed = {}
        self.all = False
        # New text goes where the cursor is: after what was typed, before what was there.
        kept = getattr(self, "_typed", {}).get(self.cursor, "")
        rest = held[len(kept) :] if held.startswith(kept) else held
        self._typed = getattr(self, "_typed", {}) | {self.cursor: kept + text}
        self.shown[self.cursor] = self.state[self.cursor] = kept + text + rest

    def did(self, name: str) -> list[dict[str, Any]]:
        return [a for n, a in self.calls if n == name]


@pytest.fixture(autouse=True)
def windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(local_apps, "target_app", lambda t, outer, extra=None: "desk")
    monkeypatch.setattr(cua_driver, "app_name", lambda pid, fallback: "Desk")
    monkeypatch.setattr(win32_ui, "has_class", lambda hwnd, *names: False)


def opened(
    desk: Desk, monkeypatch: pytest.MonkeyPatch, *, foreground: bool = True, text: bool = True
) -> tuple[cua.CuaDriver, Tool]:
    box = win32_uia.Focusable("Group", "People", text=text, runtime=(1,))

    def focus(window: int, found: win32_uia.Focusable) -> bool:
        desk.cursor = found.name
        return True

    monkeypatch.setattr(win32_uia, "boxes", lambda w, name: [box] if name == "People" else [])
    monkeypatch.setattr(win32_uia, "focus", focus)
    monkeypatch.setattr(win32_uia, "reveal", lambda *a: False)
    d = cua.CuaDriver(
        Path("cua-driver.exe"), run=lambda a: "", settle=0, foreground=lambda: foreground
    )
    tools = {n: d.adapt(desk.tool(n)) for n in ("get_window_state", *NAMES)}
    fill = tools["set_value"]
    assert fill is not None and fill.spec.name == "computer__fill"
    return d, fill


def fill(tool: Tool, fields: dict[str, str], **more: Any) -> str:
    """As the controller does it: settled first, then run."""
    assert tool.prepare is not None
    args = {"pid": 1, "window_id": 2, "fields": fields} | more
    return str(tool.run(tool.prepare(args)))


def test_focus_denial_pauses_before_typing_or_submitting_and_requires_a_new_view(monkeypatch):
    desk = Desk()
    driver, tool = opened(desk, monkeypatch)

    def refused(args):
        raise ToolFailed("bring_to_front: foreground activation failed.")

    driver._front = refused
    with pytest.raises(NeedsUser, match="keyboard focus"):
        fill(tool, {"Topic": "draft"})
    with pytest.raises(ToolFailed, match="Read the window again"):
        driver.plan("click", {"pid": 1, "window_id": 2, "label": "Submit"})
    assert not desk.calls
    read = driver.adapt(desk.tool("get_window_state"))
    assert read
    read.run({"pid": 1, "window_id": 2})
    driver.adapt(desk.tool("bring_to_front"))
    fill(tool, {"Topic": "draft"})
    assert desk.state["Topic"] == "draft"


def test_foreground_unavailable_before_keys_leaves_no_pending_entry(monkeypatch):
    desk = Desk()
    driver, tool = opened(desk, monkeypatch)

    def refused(args):
        raise ToolFailed("foreground_unavailable: windows refused focus, no input was sent.")

    driver._type = refused
    with pytest.raises(NeedsUser, match="keyboard focus"):
        fill(tool, {"People": PEOPLE[0]})
    assert not driver.unsettled.get((1, 2))
    assert not desk.did("type_text")


def test_missing_web_document_does_not_turn_frame_edits_into_page_fields(monkeypatch):
    class Frame(Desk):
        visible = False

        def nodes(self):
            if self.visible:
                return super().nodes()
            return [
                {"role": "Window", "label": "Desk", "depth": 0},
                {"role": "Button", "label": "Maximize", "element_index": 0, "depth": 1},
                {
                    "role": "Edit",
                    "label": "Address",
                    "element_index": 1,
                    "depth": 1,
                    "actions": ["set_value"],
                },
                {"role": "Edit", "element_index": 2, "depth": 2, "actions": ["set_value"]},
            ]

    desk = Frame()
    monkeypatch.setattr(win32_ui, "web_frame", lambda hwnd: True)
    driver, tool = opened(desk, monkeypatch)
    with pytest.raises(ToolFailed, match="Only the window frame"):
        fill(tool, {"[2]": "draft"})
    assert desk.reads == 1 + len(SHELL_WAITS)
    assert not desk.calls
    for name in ("type_text", "scroll"):
        with pytest.raises(ToolFailed, match="Only the window frame"):
            driver.plan(name, {"pid": 1, "window_id": 2, "text": "draft"})
    read = driver.adapt(desk.tool("get_window_state"))
    assert read
    desk.visible = True
    read.run({"pid": 1, "window_id": 2})
    fill(tool, {"Topic": "draft"})
    assert desk.state["Topic"] == "draft"


def test_a_whole_form_is_one_call_and_the_app_really_has_the_text(monkeypatch) -> None:
    desk = Desk()
    _, tool = opened(desk, monkeypatch)
    out = fill(tool, {
        "People": "Dana Reyes; mei tanaka", "Topic": "Spare keys", "Details": "Hello,\ntwo keys.",
    })  # fmt: skip
    assert desk.people == ["Dana Reyes", "Mei Tanaka"] and not desk.loose
    assert desk.state == {"Topic": "Spare keys", "Details": "Hello,\ntwo keys."}
    assert "Filled in and checked 3 of 3 fields" in out
    # The approval card shows each field with its text.
    assert tool.typed({"fields": {"Topic": "Spare keys", "People": "Dana"}}) == (
        "Topic: Spare keys\nPeople: Dana"
    )
    assert '"Submit" can be used now' in out
    assert "Address" not in out  # the window's own address bar is not part of the form
    # A web-based app shows a value that was set without ever hearing of it: never used there.
    assert not desk.did("set_value")
    assert not any(n == "click" and desk._at(a) == "Submit" for n, a in desk.calls)


def test_a_computer_tools_own_notes_are_not_shown_and_not_sent(monkeypatch, harness) -> None:
    """SPA's computer tools run through a program too, but their ``_`` arguments are SPA's own:
    they make the card's preview and go nowhere (ADR-0073)."""
    desk = Desk(details="Two keys")
    desk.shown["Topic"] = desk.state["Topic"] = "Spare keys"
    desk.people = ["Dana Reyes"]
    driver, _ = opened(desk, monkeypatch)
    read, click = (driver.adapt(desk.tool(n)) for n in ("get_window_state", "click"))
    assert read is not None and click is not None and not click.server_identity
    window = {"pid": 1, "window_id": 2}
    calls = [
        ("computer__get_window_state", window),
        ("computer__click", window | {"label": "Submit"}),
    ]
    replies = iter([ModelResponse.of_call(*call) for call in calls])
    done = ModelResponse.of_text("Done.")  # also for the check on whether it worked
    h = harness(lambda messages, specs: next(replies, done), extra=[read, click])
    h.agent.submit("press Submit")
    card = h.wait_for("approval.requested")
    assert not [name for name in card["arguments"] if name.startswith("_")]
    assert card["preview"]["title"] == "In the window now"
    h.agent.respond(card["approval_id"], "approve")
    h.wait_for("task.completed")
    assert desk.calls, "the press went to the program"
    assert not [name for _, sent in desk.calls for name in sent if name.startswith("_")]


def test_without_leave_to_use_the_front_a_web_app_is_refused_not_faked(monkeypatch) -> None:
    desk = Desk()
    _, tool = opened(desk, monkeypatch, foreground=False)
    with pytest.raises(ToolFailed, match="Settings > Computer use"):
        fill(tool, {"Topic": "Spare keys"})
    assert not desk.calls and desk.shown["Topic"] == ""


def test_a_native_field_is_filled_in_the_background(monkeypatch) -> None:
    desk = Desk(web=False)
    _, tool = opened(desk, monkeypatch, foreground=False)
    assert "1 of 1" in fill(tool, {"Topic": "Spare keys"})
    assert [n for n, _ in desk.calls] == ["set_value"] and desk.state["Topic"] == "Spare keys"


def test_text_the_app_did_not_take_is_never_reported_as_filled(monkeypatch) -> None:
    desk = Desk()
    _, tool = opened(desk, monkeypatch)
    assert "1 of 1" in fill(tool, {"Topic": "Spare keys"})
    desk.deaf = True
    with pytest.raises(ToolFailed) as exc:
        fill(tool, {"Topic": "Other", "Details": "x"})
    assert "Stopped at 'Topic'" in str(exc.value) and "did not go in" in str(exc.value)
    assert "Not tried yet: 'Details'" in str(exc.value)


def test_a_wrong_name_types_nothing_and_is_not_a_prefix(monkeypatch) -> None:
    desk = Desk()
    _, tool = opened(desk, monkeypatch)
    for label in ("To", "Recipient", "Submit", "Address"):
        with pytest.raises(ToolFailed, match="no field has this name"):
            fill(tool, {label: "x"})
    with pytest.raises(ToolFailed, match="password field, which the user fills in"):
        fill(tool, {"Passcode": "x"})
    assert not desk.calls


def test_what_was_done_before_a_stop_is_said_so_it_is_not_done_twice(monkeypatch) -> None:
    desk = Desk()
    _, tool = opened(desk, monkeypatch)
    with pytest.raises(ToolFailed) as exc:
        fill(tool, {"Topic": "Spare keys", "People": "Dan", "Details": "x"})
    said = str(exc.value)
    assert "do not repeat these:\n- Topic: now holds" in said and "Not tried yet: 'Details'" in said
    # "Dan" fits two people: SPA names both and chooses neither.
    assert "not confirmed as chosen" in said and "Dana Reyes" in said and "Daniel Osei" in said
    assert not desk.people


def test_a_fill_that_stops_says_what_kind_and_which_field(monkeypatch) -> None:
    desk = Desk(details="Best,\nAlex")
    d, tool = opened(desk, monkeypatch)
    with pytest.raises(ToolFailed) as kept:
        fill(tool, {"Details": "Hello"})
    assert (kept.value.kind, kept.value.target) == ("VERIFICATION_FAILED", "Details")
    with pytest.raises(ToolFailed) as absent:
        fill(tool, {"Nickname": "Alex"})
    assert (absent.value.kind, absent.value.retry) == ("FORM_SCOPE", "no")
    click = d.adapt(desk.tool("click"))
    assert click is not None
    with pytest.raises(ToolFailed) as missing:
        click.run({"pid": 1, "window_id": 2, "label": "Publish"})
    assert (missing.value.kind, missing.value.target) == ("NOT_FOUND", "Publish")


def test_a_name_the_app_has_not_taken_counts_as_empty_before_sending(monkeypatch) -> None:
    desk = Desk()
    d, tool = opened(desk, monkeypatch)
    desk.people.append("Mei Tanaka")
    with pytest.raises(ToolFailed, match="not confirmed"):
        fill(tool, {"People": "Dan"})
    click = d.adapt(desk.tool("click"))
    assert click is not None and click.prepare is not None
    args = click.prepare({"pid": 1, "window_id": 2, "label": "Submit"})
    assert args["_commit"] == "send" and ("People", "") in args["_fields"]


def test_text_already_in_a_large_field_is_kept_until_the_model_decides(monkeypatch) -> None:
    desk = Desk(details="Best,\nAlex")
    _, tool = opened(desk, monkeypatch)
    with pytest.raises(ToolFailed, match='already holds "Best,'):
        fill(tool, {"Details": "Hello"})
    assert desk.state["Details"] == "Best,\nAlex" and not desk.calls
    fill(tool, {"Details": "Hello"}, existing="add")
    assert desk.state["Details"].startswith("Hello") and desk.state["Details"].endswith("Alex")


def test_an_open_dialog_hides_the_fields_behind_it(monkeypatch) -> None:
    desk = Desk()
    _, tool = opened(desk, monkeypatch)
    desk.dialog = True
    with pytest.raises(ToolFailed, match=r"fields here: 'Find'\. A dialog is open"):
        fill(tool, {"Topic": "x"})


@pytest.mark.parametrize("modal", [True, False, None])
def test_empty_embedded_panel_does_not_hide_a_numbered_group_unless_modal(monkeypatch, modal):
    class PanelDesk(Desk):
        def nodes(self):
            nodes = super().nodes()
            box = next(n for n in nodes if n["role"] == "Group")
            box.update(element_index=200, actions=["text"])
            pane = {"role": "Window", "label": "Hints", "depth": 2, "in_web_content": True}
            if modal is not None:
                pane["is_modal"] = modal
            return [*nodes, pane]

    desk = PanelDesk()
    d, tool = opened(desk, monkeypatch)
    if modal:
        with pytest.raises(ToolFailed, match="A dialog is open"):
            fill(tool, {"People": PEOPLE[0]})
        with pytest.raises(ToolFailed, match="outside the active dialog"):
            d.plan("click", {"pid": 1, "window_id": 2, "element_index": 2})
        assert not desk.calls
    else:
        fill(tool, {"[200]": PEOPLE[0], "Topic": "Keys"})
        assert desk.people == [PEOPLE[0]] and desk.state["Topic"] == "Keys"
        fill(tool, {"People": PEOPLE[0]})
        assert len(desk.did("type_text")) == 2


def test_suggestion_button_requires_its_own_call_and_pending_text_is_not_retyped(monkeypatch):
    class ChoiceDesk(Desk):
        def nodes(self):
            nodes = [n for n in super().nodes() if n["role"] != "ListItem"]
            if self.loose:
                nodes += [
                    {"role": "List", "depth": 2, "element_index": 100},
                    {
                        "role": "Button",
                        "depth": 3,
                        "element_index": 101,
                        "label": self.loose,
                        "actions": ["invoke"],
                        "in_web_content": True,
                    },
                ]
            return nodes

    desk = ChoiceDesk()
    d, tool = opened(desk, monkeypatch)
    with pytest.raises(ToolFailed, match="click the matching choice"):
        fill(tool, {"People": PEOPLE[0]})
    with pytest.raises(ToolFailed, match="still unconfirmed"):
        fill(tool, {"People": PEOPLE[0]})
    assert not desk.did("click") and not desk.did("press_key")
    assert len(desk.did("type_text")) == 1
    click = d.adapt(desk.tool("click"))
    assert click and click.prepare
    click.run(click.prepare({"pid": 1, "window_id": 2, "label": PEOPLE[0]}))
    assert not d.unsettled.get((1, 2))
    fill(tool, {"People": PEOPLE[0], "Topic": "Update"})
    assert desk.people == [PEOPLE[0]] and desk.state["Topic"] == "Update"
    assert len(desk.did("type_text")) == 2


class DelayedChoices(Desk):
    """A navigation item shares the requested address. The popup loads later than a menu."""

    address = "test@example.org"
    show_choices = True
    accepts = True

    def nodes(self):
        nodes = super().nodes()
        nodes.append(dict(role="TreeItem", label=self.address, depth=2, element_index=100))
        if self.loose:
            nodes.append(dict(role="MenuItem", label="Recent items", depth=2, element_index=101))
            if self.show_choices and self.reads >= 3:
                nodes.extend(
                    [
                        dict(role="List", label="Choices", depth=2, element_index=102),
                        dict(role="Group", label="", depth=3),
                        dict(
                            role="Button",
                            label="Choose: " + self.loose,
                            depth=4,
                            element_index=103,
                            actions=["invoke"],
                            in_web_content=True,
                        ),
                    ]
                )
        return nodes

    def answer(self, name, args):
        result = super().answer(name, args)
        if name == "click" or (name == "press_key" and args["key"] == "space"):
            assert args["element_token"].endswith(":103")
            if self.accepts:
                self.people.append(self.loose)
            self.loose = ""
        return result


def test_wait_for_actual_choices_then_verify_membership(monkeypatch):
    desk = DelayedChoices()
    d, tool = opened(desk, monkeypatch)
    with pytest.raises(ToolFailed, match=r"click the matching choice.*Choose:"):
        fill(tool, {"People": desk.address})
    assert not desk.did("click")
    assert "still unconfirmed" in act(d, desk, "get_window_state")
    with pytest.raises(ToolFailed, match="Nothing pressed"):
        act(d, desk, "click", element_index=100)
    with pytest.raises(ToolFailed, match="unconfirmed"):
        act(d, desk, "click", label="Submit")
    result = act(d, desk, "click", label=desk.address)
    assert "Verified entry" in result and "Nothing submitted" in result
    assert desk.people == [desk.address] and not d.unsettled[(1, 2)]
    assert len(desk.did("type_text")) == 1


def test_address_in_navigation_cannot_confirm_a_vanished_choice(monkeypatch):
    desk = DelayedChoices()
    desk.accepts = False
    d, tool = opened(desk, monkeypatch)
    with pytest.raises(ToolFailed, match="click the matching choice"):
        fill(tool, {"People": desk.address})
    with pytest.raises(NeedsUser, match="could not confirm"):
        act(d, desk, "click", label=desk.address)
    assert not desk.people and len(desk.did("click") + desk.did("press_key")) == 1
    with pytest.raises(ToolFailed, match="handoff"):
        act(d, desk, "click", label="Submit")


def test_observed_empty_box_can_recover_without_retyping_pending_text(monkeypatch):
    desk = DelayedChoices()
    desk.show_choices = False
    d, tool = opened(desk, monkeypatch)
    with pytest.raises(ToolFailed, match="offered nothing"):
        fill(tool, {"People": desk.address})
    with pytest.raises(ToolFailed, match="Nothing pressed"):
        act(d, desk, "click", label=desk.address)
    with pytest.raises(ToolFailed, match="unconfirmed"):
        fill(tool, {"People": desk.address})
    assert len(desk.did("type_text")) == 1 and not desk.did("click")
    desk.loose = ""
    desk.show_choices = True
    act(d, desk, "get_window_state")
    with pytest.raises(ToolFailed, match="click the matching choice"):
        fill(tool, {"People": desk.address})
    assert len(desk.did("type_text")) == 2 and desk.loose == desk.address


def test_keyboard_focus_matches_exact_control_and_foreground_window():
    from dataclasses import replace

    target = win32_uia.Focusable("Edit", "Notes", text=True, runtime=(2, 3))
    assert win32_uia._same_focus(12, 12, target, target)
    assert not win32_uia._same_focus(12, 13, target, target)
    for patch in ({"runtime": (2, 4)}, {"enabled": False}, {"password": True}, {"text": False}):
        assert not win32_uia._same_focus(12, 12, target, replace(target, **patch))


def test_empty_read_does_not_reassign_previous_control_numbers():
    from spa_core.integrations.cua_grounding import Row

    first, ref = scene.carry_refs([], [Row(0, "Button", "Open")], 0)
    missing, ref = scene.carry_refs(first, [], ref)
    current, _ = scene.carry_refs(missing, [Row(0, "Button", "Discard")], ref)
    assert current[0].ref != first[0].ref


def test_a_box_that_does_not_say_it_holds_text_asks_first(monkeypatch, check) -> None:
    """Keys in such a box could be shortcuts, so one answer for the app does not cover it."""
    from spa_core.policy import Grants

    for text, action in ((True, "allow"), (False, "ask")):
        _, tool = opened(Desk(), monkeypatch, text=text)
        assert tool.prepare is not None
        args = tool.prepare({"pid": 1, "window_id": 2, "fields": {"People": "Dana Reyes"}})
        assert check(tool, args, grants=Grants(task={"app:desk"})).action == action


def test_a_picker_that_adds_nothing_is_not_a_success(monkeypatch) -> None:
    """Closing a picker read as a success three times while the form stayed empty (2026-12-12)."""
    from spa_core.integrations.cua import diffing

    desk = Desk()
    d, _ = opened(desk, monkeypatch)
    args = {"pid": 1, "window_id": 2}

    def look() -> Any:
        raw = desk.answer("get_window_state", {})
        return d._keep(args, raw["structured"], raw["text"])

    look()
    desk.dialog = True
    during = look()
    assert during.behind is not None and scene.dialog_at(during.nodes) is not None
    desk.dialog = False
    after = look()
    said = diffing.what_changed(during.nodes, after, during.behind)
    assert said.startswith('The dialog "Pick" closed, and nothing else in the window changed')
    desk.people.append("Mei Tanaka")
    said = diffing.what_changed(during.nodes, look(), during.behind)
    assert "+ [" in said and "Mei Tanaka" in said and "can be used now" in said


def test_the_first_read_of_a_web_app_waits_until_it_shows_its_page(monkeypatch) -> None:
    desk = Desk()
    d, _ = opened(desk, monkeypatch)
    monkeypatch.setattr(win32_ui, "has_class", lambda hwnd, *names: True)
    full = desk.nodes
    desk.nodes = lambda: full()[:2] if desk.reads < 3 else full()  # type: ignore[method-assign]
    read = d.adapt(desk.tool("get_window_state"))
    assert read is not None
    assert "Topic" in str(read.run({"pid": 1, "window_id": 2})) and desk.reads == 3


def act(d: cua.CuaDriver, desk: Desk, name: str, **args: Any) -> str:
    tool = d.adapt(desk.tool(name))
    assert tool is not None and tool.prepare is not None
    return str(tool.run(tool.prepare({"pid": 1, "window_id": 2} | args)))


@pytest.mark.parametrize("web", [True, False])
@pytest.mark.parametrize("included", ["", "\n\nService desk", "\nService desk"])
def test_template_insert_preserves_suffix_and_cannot_duplicate(monkeypatch, web, included):
    desk = Desk(web=web, details="\n\nService desk")
    _, tool = opened(desk, monkeypatch)
    fill(tool, {"Details": "Bring chairs" + included})
    calls = len(desk.calls)
    fill(tool, {"Details": "Bring chairs"}, existing="add")
    assert desk.state["Details"] == "Bring chairs\n\nService desk"
    assert len(desk.calls) == calls


def test_nested_mode_fails_before_any_edit(monkeypatch):
    desk = Desk(details="Preserve me")
    _, tool = opened(desk, monkeypatch)
    with pytest.raises(ToolFailed, match="outside fields"):
        fill(tool, {"Topic": "New", "Details": "new content", "existing": "replace"})
    assert not desk.calls


def test_insertion_is_not_verified_if_previous_content_is_lost(monkeypatch):
    desk = Desk(details="\n\nKeep this")
    _, tool = opened(desk, monkeypatch)
    monkeypatch.setattr(desk, "_type", lambda text: desk.shown.update(Details=text))
    with pytest.raises(ToolFailed, match="different from the request"):
        fill(tool, {"Details": "New line"})
    assert len(desk.did("type_text")) == 1


@pytest.mark.parametrize("changes", [True, False])
def test_scoped_choice_cannot_fall_back_to_the_navigation_item(monkeypatch, changes):
    class Picker(Desk):
        def nodes(self):
            nodes = super().nodes()
            options = [("TreeItem", "Green"), ("Button", "Route " + self.room)]
            if self.menu:
                options.extend([("RadioButton", "Blue"), ("RadioButton", "Green")])
            for index, (role, label) in enumerate(options, 60):
                nodes.append(
                    dict(
                        role=role,
                        label=label,
                        actions=["click"],
                        depth=2,
                        element_index=index,
                        enabled=True,
                        in_web_content=True,
                        selected=role == "RadioButton" and label == self.room,
                    )
                )
            return nodes

        def answer(self, name, args):
            result = super().answer(name, args)
            if name == "click" or (name == "press_key" and args["key"] == "space"):
                index = args["element_token"].split(":")[-1]
                if index == "61":
                    self.menu = True
                elif index == "63":
                    self.menu = False
                    if changes:
                        self.room = "Green"
                else:
                    pytest.fail("clicked an unrelated control")
            return result

    desk = Picker()
    desk.room = "Blue"
    monkeypatch.setattr(cua.CuaDriver, "_spot", lambda *a: (10, 10))
    monkeypatch.setattr(cua.CuaDriver, "_cover", lambda *a: None)
    driver, _ = opened(desk, monkeypatch)
    act(driver, desk, "get_window_state")
    assert "Choices opened" in act(driver, desk, "click", label="Route Blue")
    act(driver, desk, "get_window_state")
    with pytest.raises(ToolFailed, match="instead of typing"):
        act(driver, desk, "type_text", text="Green")
    if changes:
        assert "Verified selection" in act(driver, desk, "click", label="Green")
    else:
        with pytest.raises(NeedsUser, match="Could not verify"):
            act(driver, desk, "click", element_index=63)
        with pytest.raises(ToolFailed, match="after the user handoff"):
            act(driver, desk, "click", label="Submit")
        act(driver, desk, "get_window_state")
    with pytest.raises(ToolFailed, match="not in this window"):
        act(driver, desk, "click", label="Green", element_index=63)
    assert len(desk.did("click") + desk.did("press_key")) == 2


def test_a_drop_down_and_a_tick_box_are_part_of_the_form(monkeypatch) -> None:
    desk = Desk(choices=True)
    _, tool = opened(desk, monkeypatch)
    out = fill(tool, {"Room": "maple", "Urgent": "yes"})
    assert desk.room == "Maple" and desk.urgent and "2 of 2" in out
    assert "Urgent: is ticked already" in fill(tool, {"Urgent": "true"}) and desk.urgent
    assert "is not ticked now" in fill(tool, {"Urgent": "no"}) and not desk.urgent
    for field, text, why in (("Room", "Birch", "does not offer"), ("Urgent", "soon", '"yes" or')):
        with pytest.raises(ToolFailed, match=why):
            fill(tool, {field: text})
    assert desk.room == "Maple" and not desk.urgent


def test_a_tick_that_would_finish_something_is_left_to_a_click(monkeypatch) -> None:
    desk = Desk(choices=True)
    _, tool = opened(desk, monkeypatch)
    plain = desk.nodes
    desk.nodes = lambda: [  # type: ignore[method-assign]
        n | {"label": "Delete all"} if n["label"] == "Urgent" else n for n in plain()
    ]
    with pytest.raises(ToolFailed, match="yourself"):
        fill(tool, {"Delete all": "yes"})
    assert not desk.calls


def test_a_choice_of_an_open_web_menu_is_never_clicked_through(monkeypatch) -> None:
    """The menu floats in a window of its own: the click hit what was underneath (2026-12-12)."""
    desk = Desk(choices=True)
    d, _ = opened(desk, monkeypatch)
    act(d, desk, "get_window_state")
    act(d, desk, "click", label="Room")
    assert desk.menu
    assert "now holds" in act(d, desk, "click", label="Cedar")
    assert desk.room == "Cedar" and not desk.menu
    assert len(desk.did("click")) == 1


def test_a_disabled_button_says_what_is_still_empty(monkeypatch) -> None:
    desk = Desk()
    d, tool = opened(desk, monkeypatch)
    shown = act(d, desk, "get_window_state")
    assert '"People" = (empty box' in shown
    out = fill(tool, {"Topic": "Spare keys"})
    assert "Still empty" in out and "the box 'People'" in out and "Still disabled" in out
    with pytest.raises(ToolFailed, match=r"disabled, so nothing was pressed.*the box 'People'"):
        act(d, desk, "click", label="Submit")
    assert not desk.did("click")


def test_a_search_says_what_the_list_holds_now(monkeypatch) -> None:
    desk = Desk(choices=True)
    d, _ = opened(desk, monkeypatch)
    act(d, desk, "get_window_state")
    out = act(d, desk, "type_text", text="att", label="Topic")
    assert 'List "Keys" now has only' in out and "Attic" in out
    out = act(d, desk, "type_text", text="x", label="Topic")
    assert 'List "Keys" is empty now' in out
    assert '"Keys" (nothing in it)' in act(d, desk, "get_window_state")


def test_a_field_is_emptied_by_fill_and_typing_nothing_is_refused(monkeypatch) -> None:
    desk = Desk()
    d, tool = opened(desk, monkeypatch)
    fill(tool, {"Topic": "Spare keys"})
    with pytest.raises(ToolFailed, match="no text to type"):
        act(d, desk, "type_text", text="", label="Topic")
    assert "1 of 1" in fill(tool, {"Topic": ""}) and desk.state["Topic"] == ""


def test_a_control_out_of_sight_is_scrolled_to_before_the_press(monkeypatch) -> None:
    """The driver pressed the place below the window's edge, where nothing is (2026-12-12)."""
    desk = Desk(choices=True)
    d, _ = opened(desk, monkeypatch)
    asked: list[tuple[Any, ...]] = []
    monkeypatch.setattr(win32_uia, "reveal", lambda *a: asked.append(a) is None)
    act(d, desk, "get_window_state")
    reads = desk.reads
    act(d, desk, "click", label="Urgent")
    assert asked == [(2, "CheckBox", "Urgent", 0, 1)] and desk.urgent
    # The press uses the place from the read made after the scroll.
    assert desk.did("click")[0]["element_token"].startswith(f"s{reads + 1}:")


def test_a_scroll_that_moved_the_same_controls_is_said_to_have_worked(monkeypatch) -> None:
    desk = Desk()
    d, _ = opened(desk, monkeypatch)
    plain, top = desk.nodes, [100]
    desk.nodes = lambda: [  # type: ignore[method-assign]
        n | {"frame": {"x": 0, "y": top[0], "w": 50, "h": 20}} for n in plain()
    ]
    act(d, desk, "get_window_state")
    assert "Nothing changed" in act(d, desk, "press_key", key="pagedown")
    reply = desk.answer

    def scrolls(name: str, args: dict[str, Any]) -> dict[str, Any]:
        top[0] -= 80 if name == "press_key" else 0
        return reply(name, args)

    desk.answer = scrolls  # type: ignore[method-assign]
    assert "The window scrolled" in act(d, desk, "press_key", key="pagedown")


def test_without_an_answer_from_windows_nothing_is_found_focused_or_scrolled() -> None:
    # The shared fixture makes Windows answer nothing, as on another system.
    assert win32_uia.boxes(1, "People") == [] and win32_uia.focused(1) is None
    assert not win32_uia.focus(1, win32_uia.Focusable("Group", "People"))
    assert not win32_uia.reveal(1, "Button", "Save", 0, 1)


def test_text_is_never_eaten_letter_by_letter(monkeypatch) -> None:
    """Asked to change one word, a model deleted the whole note from its start (2026-12-12)."""
    desk = Desk(details="One green chair")
    d, tool = opened(desk, monkeypatch)
    act(d, desk, "get_window_state")
    said = act(d, desk, "type_text", text="Two", label="Details")
    assert "added to what the field held" in said and 'existing: "replace"' in said
    fill(tool, {"Details": "One green chair"}, existing="replace")
    for _ in range(3):
        assert "whole new text" in act(d, desk, "press_key", key="delete")
    with pytest.raises(ToolFailed, match='Before that the field held "One green chair"'):
        act(d, desk, "press_key", key="delete")
    assert desk.state["Details"] == " green chair"
    fill(tool, {"Details": "One blue chair"}, existing="replace")
    assert desk.state["Details"] == "One blue chair"


@pytest.mark.parametrize("by", ["label", "element_index"])
def test_after_the_window_changed_a_press_still_hits_the_control_it_names(monkeypatch, by) -> None:
    """The driver numbers every read from 0. A Remove button was number 7 to the driver while 7
    was a tab to the model, and SPA pressed the tab (2026-12-12)."""
    desk = Desk(choices=True)
    d, _ = opened(desk, monkeypatch)
    act(d, desk, "get_window_state")
    desk.people += ["Dana Reyes", "Mei Tanaka"]  # everything after them moves down two numbers
    act(d, desk, "get_window_state")
    view = d.views[(1, 2)]
    moved = [r for r in view.rows.values() if r.ref != r.index]
    crossed = [r for r in moved if view.numbered(r.index) is not None]
    assert len(crossed) >= 3  # a number that means one control to SPA and another to the driver
    hit: list[str | None] = []
    real = desk.answer

    def records(name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "get_window_state":
            return real(name, args)
        hit.append(desk._at(args))
        return {"text": "Sent, effect not verified"}

    desk.answer = records  # type: ignore[method-assign]
    for row in moved:
        if row.role in ("CheckBox", "Button") and row.enabled:
            hit.clear()
            act(d, desk, "click", **{by: row.name if by == "label" else row.ref})
            assert hit and set(hit) == {row.name}


def test_a_drop_down_the_call_left_out_is_named(monkeypatch) -> None:
    """A model booked a room without choosing one: "3 of 3 fields" said nothing was missing, and
    a list without a choice does not look empty to SPA (real run, 2026-12-25)."""
    desk = Desk(choices=True)
    desk.room = "No room chosen"
    d, tool = opened(desk, monkeypatch)
    out = fill(tool, {"Topic": "Spare keys"})
    assert """Not changed: 'Room' still shows "No room chosen".""" in out
    assert "Not changed" not in fill(tool, {"Room": "maple"})
    assert "Not changed" not in fill(tool, {"Room": "Maple"})  # named, and right already
    assert "'Room' still shows" in fill(tool, {"Topic": "Keys"})

    rooms, plain = [f"Room {i}" for i in range(5)], desk.nodes
    desk.nodes = lambda: [  # type: ignore[method-assign]
        *plain(),
        *({"role": "ComboBox", "label": r, "depth": 2, "enabled": True, "actions": [],
           "in_web_content": True, "value": "None", "element_index": 90 + i}
          for i, r in enumerate(rooms)),
    ]  # fmt: skip
    assert '"Room 4"' in act(d, desk, "get_window_state")
    assert "Not changed" not in fill(tool, {"Topic": "Many"})  # a page of lists is not a slip
