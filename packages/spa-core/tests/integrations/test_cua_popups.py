"""A window that shows SPA nothing while another one is open over it (ADR-0076, point 8)."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
from spa_core.integrations import cua, win32_ui
from spa_core.integrations.win32_ui import Control, Look
from spa_core.tools.base import Tool, ToolFailed, window_of

from .fake_desktop import Desktop, Win
from .test_cua_grounding import FakeDriver

MAIN, DIALOG, OTHER = 2, 77, 90
FORM = '- Window "Notes"\n  - [0] Edit "Note" [value="Agenda" id=1 actions=[set_value]]\n'
ASKS = (
    '- Window "Save As"\n  - [0] Edit "File name" [value="Untitled" id=1 actions=[set_value]]\n'
    '  - [1] Button "Save" [id=2 actions=[invoke]]\n'
)
SILENT = "(The UIA provider for this window did not answer.)"
FIELD = Control("Field", "Untitled.txt", focused=True)
SAVE = Control("Button", "Save", default=True)


class Trees(FakeDriver):
    """Each window has a tree of its own; ``""`` is one that shows nothing."""

    def __init__(self, trees: dict[int, str | Exception]) -> None:
        super().__init__("")
        self.trees = trees
        self.asked: list[int] = []
        self.on_read: Callable[[int], None] = lambda nth: None

    def tool(self, name: str) -> Tool:
        inner = super().tool(name)

        def run(args: dict) -> str:
            if name == "get_window_state":
                self.asked.append(args["window_id"])
                self.on_read(len(self.asked))
                tree = self.trees.get(args["window_id"], "")
                if isinstance(tree, Exception):
                    raise tree
                self.tree = tree
            return inner.run(args)

        return replace(inner, run=run)


def ready(trees: Trees, *names: str, vision: bool = False) -> tuple[cua.CuaDriver, dict[str, Tool]]:
    d = cua.CuaDriver(Path("cua-driver.exe"), run=lambda a: "", settle=0, vision=lambda: vision)
    return d, {n: offered(d, trees.tool(n)) for n in ("get_window_state", *names)}


def offered(d: cua.CuaDriver, tool: Tool) -> Tool:
    made = d.adapt(tool)
    assert made is not None
    return made


def read(tools: dict[str, Tool], window: int = MAIN, **more: object) -> str:
    return tools["get_window_state"].run({"pid": 1, "window_id": window} | more)


def save_as(desktop: Desktop, **dialog: object) -> None:
    desktop.windows = {
        DIALOG: Win("Save As", owner=MAIN, controls=[FIELD, SAVE], **dialog),  # type: ignore[arg-type]
        MAIN: Win("Notes", enabled=False, controls=[Control("Field", "Agenda")]),
    }


def test_neither_window_is_blamed_on_the_other_while_a_dialog_is_open(desktop: Desktop) -> None:
    """Reading the dialog named the window behind it as the one that waits, and reading that
    one named the dialog: a model went back and forth until its steps ran out (2026-12-22)."""
    save_as(desktop)
    d, t = ready(Trees({MAIN: SILENT, DIALOG: SILENT}))
    behind, dialog = read(t), read(t, DIALOG)
    for said in (behind, dialog):
        assert "'Save As' (window_id 77) is open and waiting" in said
        assert 'Field "Untitled.txt" (has the focus)' in said and "'Notes'" not in said
    assert d.last == (1, DIALOG) and window_of(behind) == DIALOG


def test_an_empty_window_is_answered_with_its_own_dialog(desktop: Desktop) -> None:
    save_as(desktop)
    d, t = ready(Trees({MAIN: "", DIALOG: ASKS}), "click", "type_text")
    said = read(t)
    assert '"Save As" (window_id 77) is open over it' in said
    assert '[0] Edit "File name" = "Untitled"' in said and '[1] Button "Save"' in said
    assert d.last == (1, DIALOG) and window_of(said) == DIALOG
    out = str(t["click"].run({"label": "Save"}))  # without a window: the one just shown
    assert out.startswith('Clicked [1] Button "Save"')


def test_a_search_in_an_empty_window_searches_its_dialog(desktop: Desktop) -> None:
    save_as(desktop)
    _, t = ready(Trees({MAIN: "", DIALOG: ASKS}))
    said = read(t, query="file name")
    assert "(window_id 77)" in said and '[0] Edit "File name"' in said


def test_a_frame_without_content_is_an_empty_window(desktop: Desktop) -> None:
    save_as(desktop)
    frame = '- Window "Notes"\n  - TitleBar "Notes"\n    - [3] Button "Close" [actions=[invoke]]\n'
    _, t = ready(Trees({MAIN: frame, DIALOG: ASKS}))
    assert '[0] Edit "File name"' in read(t)


def test_a_window_that_can_be_read_stays_the_one_that_is_shown(desktop: Desktop) -> None:
    save_as(desktop)
    fake = Trees({MAIN: FORM, DIALOG: ASKS})
    _, t = ready(fake)
    assert '[0] Edit "Note" = "Agenda"' in read(t)
    assert fake.asked == [MAIN]


def test_a_dialog_of_another_program_is_named_and_never_read(desktop: Desktop) -> None:
    desktop.windows = {
        OTHER: Win("Pick a printer", pid=9, owner=MAIN, controls=[Control("Field", "secret-ish")]),
        MAIN: Win("Notes"),
    }
    fake = Trees({OTHER: ASKS})
    d, t = ready(fake)
    said = read(t)
    assert '"Pick a printer" (window_id 90) of another program' in said
    assert "secret-ish" not in said and "File name" not in said
    assert OTHER not in fake.asked and d.last == (1, MAIN)


def test_an_off_limits_dialog_is_neither_read_nor_named(desktop: Desktop) -> None:
    desktop.exes[9] = r"C:\apps\keepass.exe"
    desktop.windows = {OTHER: Win("My vault", pid=9, owner=MAIN), MAIN: Win("Notes")}
    fake = Trees({OTHER: ASKS})
    said = read(ready(fake)[1])
    assert "does not read or control" in said and "My vault" not in said
    assert OTHER not in fake.asked


def test_an_off_limits_dialog_of_the_same_program_is_not_read(desktop: Desktop) -> None:
    desktop.windows = {DIALOG: Win("Notes InPrivate", owner=MAIN), MAIN: Win("Notes")}
    fake = Trees({DIALOG: ASKS})
    said = read(ready(fake)[1])
    assert "does not read or control" in said and "InPrivate" not in said
    assert DIALOG not in fake.asked


def test_only_a_window_in_front_that_takes_input_can_be_what_waits(desktop: Desktop) -> None:
    """A dialog that names no owner is told by its place and by taking input."""
    desktop.windows = {
        3: Win("Busy", enabled=False),
        4: Win("Overwrite?"),
        MAIN: Win("Notes"),
        5: Win("Older notes"),
    }
    _, t = ready(Trees({MAIN: SILENT}))
    assert "'Overwrite?' (window_id 4) is open and waiting" in read(t)
    del desktop.windows[4]
    assert "does not answer right now" in read(t)  # not "Older notes", which is behind it


def test_of_two_dialogs_the_front_one_is_read_and_the_other_named(desktop: Desktop) -> None:
    save_as(desktop)
    desktop.windows |= {78: Win("Styles", owner=MAIN)}
    _, t = ready(Trees({DIALOG: ASKS}))
    said = read(t)
    assert '[0] Edit "File name"' in said
    assert 'Another window of it is open too: "Styles" (window_id 78)' in said
    desktop.windows[78].title = "Styles InPrivate"
    said = read(t)
    assert "File name" in said and "InPrivate" not in said and "78" not in said


def test_a_dialogs_own_dialog_is_the_one_that_waits(desktop: Desktop) -> None:
    save_as(desktop, enabled=False)
    desktop.windows = {80: Win("Replace it?", owner=DIALOG)} | desktop.windows
    fake = Trees({80: '- Window "Replace it?"\n  - [0] Button "Yes" [actions=[invoke]]\n'})
    said = read(ready(fake)[1])
    assert '"Replace it?" (window_id 80)' in said and '[0] Button "Yes"' in said
    assert DIALOG not in fake.asked


@pytest.mark.parametrize(
    "passing",
    [
        Win("Saves the note", owner=MAIN, cls="tooltips_class32"),
        Win("", owner=MAIN, cls="#32768", style=0),
        Win("", owner=MAIN, cls="ComboLBox", style=0),
        Win("Hint", owner=MAIN, ex_style=0x20),
        Win("Save As", owner=MAIN, enabled=False),
    ],
    ids=["tooltip", "menu", "list", "click-through", "disabled"],
)
def test_what_waits_for_nothing_is_not_read_instead(desktop: Desktop, passing: Win) -> None:
    desktop.windows = {DIALOG: passing, MAIN: Win("Notes")}
    fake = Trees({DIALOG: ASKS})
    assert "SPA can read nothing in this window" in read(ready(fake)[1])
    assert DIALOG not in fake.asked


def test_a_window_nobody_can_read_is_said_once_with_what_else_is_possible(desktop: Desktop) -> None:
    desktop.windows = {MAIN: Win("Notes")}
    fake = Trees({})
    d, t = ready(fake)
    said = read(t)
    assert "no window of its program is open over it" in said and "Settings > Model" in said
    assert fake.asked == [MAIN, MAIN]  # one more look, no loop
    with pytest.raises(ToolFailed, match="Do not read it again") as failed:
        read(t)
    assert failed.value.kind == "ENVIRONMENT_MISSING"
    fake.trees[MAIN] = FORM  # it shows something after all: everything is as usual again
    assert '[0] Edit "Note"' in read(t) and not d.blank
    _, seeing = ready(Trees({}), vision=True)
    assert "include_screenshot: true" in read(seeing)


def test_a_dialog_that_opens_late_is_found_by_one_more_look(desktop: Desktop, monkeypatch) -> None:
    desktop.windows = {MAIN: Win("Notes")}
    d, t = ready(Trees({DIALOG: ASKS}))
    d.settle = 0.01
    waits: list[float] = []

    def opens(seconds: float) -> None:
        waits.append(seconds)
        save_as(desktop)

    monkeypatch.setattr("spa_core.integrations.cua.popups.time.sleep", opens)
    assert '[0] Edit "File name"' in read(t) and waits == [0.03]


def test_a_window_that_fills_late_is_simply_shown(desktop: Desktop) -> None:
    desktop.windows = {MAIN: Win("Notes")}
    fake = Trees({})
    fake.on_read = lambda nth: fake.trees.update({MAIN: FORM}) if nth == 2 else None
    said = read(ready(fake)[1])
    assert '[0] Edit "Note" = "Agenda"' in said and "nothing" not in said


def test_a_second_look_that_fails_keeps_the_first_answer_and_no_repair_is_used(
    desktop: Desktop,
) -> None:
    desktop.windows = {MAIN: Win("Notes")}
    fake = Trees({})
    late = RuntimeError("Request 'tools/call' timed out")
    fake.on_read = lambda nth: fake.trees.update({MAIN: late}) if nth == 2 else None
    d, t = ready(fake)
    restarts: list[bool] = []
    d.on_hang = lambda: restarts.append(True) or True
    assert "no window of its program is open over it" in read(t)
    assert fake.asked == [MAIN, MAIN] and not restarts


def test_a_window_still_empty_after_its_dialog_closed_is_explained_first(desktop: Desktop) -> None:
    save_as(desktop)
    _, t = ready(Trees({DIALOG: ASKS}))
    assert '[0] Edit "File name"' in read(t)
    desktop.windows = {MAIN: Win("Notes")}
    assert "no window of its program is open over it" in read(t)
    with pytest.raises(ToolFailed, match="Do not read it again"):
        read(t)


def test_a_dialog_the_driver_fails_on_is_described_and_no_repair_is_used(desktop: Desktop) -> None:
    save_as(desktop)
    d, t = ready(Trees({DIALOG: RuntimeError("Request 'tools/call' timed out")}))
    restarts: list[bool] = []
    d.on_hang = lambda: restarts.append(True) or True
    said = read(t)
    assert "'Save As' (window_id 77) is open and waiting" in said and 'Button "Save"' in said
    assert not restarts
    assert "same as the last time" in read(t)  # said again, with what that means
    assert d.last == (1, DIALOG)


def test_what_a_dialog_showed_before_is_not_used_once_it_cannot_be_read(desktop: Desktop) -> None:
    save_as(desktop)
    fake = Trees({DIALOG: ASKS})
    d, t = ready(fake, "click")
    read(t)
    fake.trees[DIALOG] = RuntimeError("Request 'tools/call' timed out")
    assert "Its controls cannot be read" in read(t)
    assert (1, DIALOG) not in d.views
    with pytest.raises(ToolFailed):
        t["click"].run({"pid": 1, "window_id": DIALOG, "label": "Save"})
    assert "click" not in fake.sent


def test_text_goes_into_the_field_of_a_dialog_only_windows_can_describe(desktop: Desktop) -> None:
    save_as(desktop)
    fake = Trees({})
    _, t = ready(fake, "type_text")
    read(t)

    def types(args: dict) -> str:
        desktop.windows[DIALOG].controls = [replace(FIELD, text="plan.txt.txt"), SAVE]
        return json.dumps({"text": "Sent 8 char(s)"})

    d, t = ready(fake)
    t["type_text"] = offered(d, replace(fake.tool("type_text"), run=types))
    read(t, DIALOG)
    out = str(t["type_text"].run({"pid": 1, "window_id": DIALOG, "text": "plan.txt"}))
    assert 'Field "plan.txt.txt" (has the focus)' in out  # what the name really is now
    desktop.windows[DIALOG].controls = [Control("Field", "", focused=True, password=True)]
    read(t, DIALOG)
    with pytest.raises(ToolFailed):
        t["type_text"].run({"pid": 1, "window_id": DIALOG, "text": "plan.txt"})


def test_text_typed_over_a_selection_goes_in_once(desktop: Desktop) -> None:
    """The driver types the end of the text twice when the selected text ended the same way."""
    save_as(desktop)
    fake = Trees({MAIN: FORM})
    order: list[str] = []

    def types(args: dict) -> str:
        order.append(f"typed after {desktop.dropped}")
        desktop.windows[MAIN].controls = desktop.windows.get(DIALOG, Win("")).controls = [
            Control("Field", args["text"])
        ]
        return json.dumps({"text": "Sent 8 char(s)"})

    d, t = ready(fake)
    t["type_text"] = offered(d, replace(fake.tool("type_text"), run=types))
    read(t, DIALOG)
    t["type_text"].run({"pid": 1, "window_id": DIALOG, "text": "plan.txt"})
    assert order == [f"typed after {[DIALOG]}"]

    del desktop.windows[DIALOG]
    desktop.windows[MAIN].enabled = True
    read(t)  # a field SPA can name is written and checked by the driver itself
    t["type_text"].run({"pid": 1, "window_id": MAIN, "label": "Note", "text": "plan.txt"})
    assert len(order) == 2 and desktop.dropped == [DIALOG]


@pytest.mark.parametrize("front", [True, False])
def test_text_for_a_dialog_without_the_keyboard_comes_with_it_in_front(
    desktop: Desktop, front: bool
) -> None:
    """The text went to the window behind the dialog, and Enter saved the old name."""
    save_as(desktop)
    desktop.elsewhere = True
    fake = Trees({})
    sent: list[dict] = []

    def types(args: dict) -> str:
        sent.append(args)
        desktop.windows[DIALOG].controls = [Control("Field", args["text"])]
        return json.dumps({"text": "Sent 8 char(s)"})

    d, t = ready(fake)
    d.foreground = lambda: front
    t["type_text"] = offered(d, replace(fake.tool("type_text"), run=types))
    read(t, DIALOG)
    call = {"pid": 1, "window_id": DIALOG, "text": "plan.txt"}
    if front:
        assert 'Field "plan.txt"' in str(t["type_text"].run(call))
        assert sent[0]["delivery_mode"] == "foreground"
    else:
        with pytest.raises(ToolFailed, match="Nothing was typed") as why:
            t["type_text"].run(call)
        assert why.value.kind == "PERMISSION_OR_LOCKED" and not sent and not desktop.dropped


@pytest.mark.parametrize(
    ("before", "after", "fails"),
    [
        (["Untitled.txt"], ["Untitled.txt"], True),
        (["Untitled.txt"], ["plan.txt"], False),
        (["plan.txt"], ["plan.txt"], False),  # it said so already
        (["1", "2"], ["1", "25"], False),  # a field that takes only a part of it still changed
        (["x" * 120], ["x" * 120], False),  # only the start of a long text is known
    ],
)
def test_text_that_reached_no_field_is_an_error(
    desktop: Desktop, before: list[str], after: list[str], fails: bool
) -> None:
    def holding(texts: list[str]) -> list[Control]:
        return [*(Control("Field", t, focused=i == 0) for i, t in enumerate(texts)), SAVE]

    save_as(desktop)
    desktop.windows[DIALOG].controls = holding(before)
    fake = Trees({})

    def types(args: dict) -> str:
        desktop.windows[DIALOG].controls = holding(after)
        return json.dumps({"text": "Sent 8 char(s)"})

    d, t = ready(fake)
    t["type_text"] = offered(d, replace(fake.tool("type_text"), run=types))
    read(t, DIALOG)
    call = {"pid": 1, "window_id": DIALOG, "text": "plan.txt"}
    if fails:
        with pytest.raises(ToolFailed, match="did not go in") as why:
            t["type_text"].run(call)
        assert why.value.kind == "VERIFICATION_FAILED"
        assert "Do not press Enter" in str(why.value) and "Untitled.txt" in str(why.value)
    else:
        assert "did not go in" not in str(t["type_text"].run(call))


def test_a_password_field_never_counts_as_unchanged(desktop: Desktop) -> None:
    save_as(desktop)
    desktop.windows[DIALOG].controls = [FIELD, Control("Field", "", password=True)]
    _, t = ready(Trees({}), "type_text")
    read(t, DIALOG)
    out = t["type_text"].run({"pid": 1, "window_id": DIALOG, "text": "plan"})
    assert "did not go in" not in str(out)


def test_keys_that_close_a_dialog_say_so(desktop: Desktop) -> None:
    save_as(desktop)
    fake = Trees({})
    d, t = ready(fake)

    def press(args: dict) -> str:
        del desktop.windows[DIALOG]
        desktop.windows[MAIN].enabled = True
        fake.trees[MAIN] = FORM
        return json.dumps({"text": "Sent return"})

    t["press_key"] = offered(d, replace(fake.tool("press_key"), run=press))
    t["click"] = offered(d, fake.tool("click"))
    read(t)
    assert "The window closed." in str(
        t["press_key"].run({"pid": 1, "window_id": DIALOG, "key": "return"})
    )
    # The window behind it was empty when read: that was the dialog, and it can be read now.
    with pytest.raises(ToolFailed, match="Read this window again") as why:
        t["click"].run({"pid": 1, "window_id": MAIN, "label": "Note"})
    assert why.value.kind == "STALE_STATE"
    assert '[0] Edit "Note"' in read(t)


def test_a_click_behind_the_dialog_names_the_dialog(desktop: Desktop) -> None:
    save_as(desktop)
    fake = Trees({DIALOG: ASKS})
    _, t = ready(fake, "click")
    read(t)
    with pytest.raises(ToolFailed, match=r'"Save As" \(window_id 77\) is open over') as why:
        t["click"].run({"pid": 1, "window_id": MAIN, "label": "Clear"})
    assert why.value.kind == "COVERED" and "click" not in fake.sent
    desktop.windows[DIALOG].title = "Save As InPrivate"
    with pytest.raises(ToolFailed) as why:
        t["click"].run({"pid": 1, "window_id": MAIN, "label": "Clear"})
    assert "InPrivate" not in str(why.value) and "77" not in str(why.value)


def test_a_press_that_opens_something_late_gets_one_more_look(
    desktop: Desktop, monkeypatch
) -> None:
    desktop.windows = {MAIN: Win("Notes")}
    tree = '- Window "Notes"\n  - [4] Button "Save a copy" [id=4 actions=[invoke]]\n'
    d, t = ready(Trees({MAIN: tree}), "click")
    d.settle, d.foreground = 0.01, lambda: False
    read(t)
    waits: list[float] = []

    def wait(seconds: float) -> None:
        waits.append(seconds)
        if len(waits) == 2:
            save_as(desktop)

    monkeypatch.setattr("spa_core.integrations.cua.driver.time.sleep", wait)
    out = str(t["click"].run({"label": "Save a copy"}))
    assert "It opened the window 'Save As' (window_id 77)" in out and waits == [0.01, 0.03]


def test_a_switch_pressed_twice_is_told_apart_from_progress(desktop: Desktop) -> None:
    """Words that fit part of a switch's name turned it on and off until the steps ran out
    (2026-12-22): every press changed something, so nothing looked wrong."""
    desktop.windows = {MAIN: Win("Notes")}
    off = (
        '- Window "Notes"\n  - [1] Button "Bold text" [id=1 actions=[invoke]]\n'
        '  - [2] Button "Next" [id=2 actions=[invoke]]\n  - [3] Text "Plain" [actions=[text]]\n'
    )
    fake = Trees({MAIN: off})
    d, t = ready(fake)

    def click(args: dict) -> str:
        now = str(fake.trees[MAIN])
        if args["element_token"].endswith(":2"):
            fake.trees[MAIN] = now + '  - [9] Text "Page" [actions=[text]]\n'
        else:
            swap = ("Plain", "Heavy") if "Plain" in now else ("Heavy", "Plain")
            fake.trees[MAIN] = now.replace(*swap)
        return json.dumps({"text": "Performed"})

    t["click"] = offered(d, replace(fake.tool("click"), run=click))
    read(t)
    said = [str(t["click"].run({"label": "Bold"})) for _ in range(3)]
    assert ["took back" in s for s in said] == [False, True, True]
    t["click"].run({"label": "Next"})
    assert "took back" not in str(t["click"].run({"label": "Bold"}))


def test_only_going_back_counts_as_taking_back(desktop: Desktop) -> None:
    desktop.windows = {MAIN: Win("Notes")}
    tree = (
        '- Window "Notes"\n  - [1] Button "Next view" [id=1 actions=[invoke]]\n'
        '  - [2] Button "Previous view" [id=2 actions=[invoke]]\n'
        '  - [3] Text "View 1" [actions=[text]]\n'
    )
    fake, at = Trees({MAIN: tree}), [1]
    d, t = ready(fake)

    def click(args: dict) -> str:
        at[0] += 1 if args["element_token"].endswith(":1") else -1
        fake.trees[MAIN] = tree.replace("View 1", f"View {at[0]}")
        return json.dumps({"text": "Performed"})

    t["click"] = offered(d, replace(fake.tool("click"), run=click))
    read(t)
    pressed = ("Next view", "Next view", "Previous view")  # on, further on, and back on purpose
    assert not any("took back" in str(t["click"].run({"label": name})) for name in pressed)


# ---- the window manager's own words, on any system ---------------------------------------------


@pytest.mark.parametrize(
    ("look", "waits"),
    [
        (Look("#32770", "Save As", 0x00C00000, 0), True),
        (Look("Timeline", "", 0x00C00000, 0), True),
        (Look("IME", "Default IME", 0, 0), False),
        (Look("AppPopup", "", 0x8000_0000, 0), False),
        (Look("Palette", "Tools", 0, 0x0800_0000), False),
        (Look("#32770", "Save As", 0x00C00000, 0, enabled=False), False),
        (Look("#32770", "Save As", 0x00C00000, 0, empty=True), False),
    ],
)
def test_what_counts_as_a_window_that_waits(look: Look, waits: bool) -> None:
    assert win32_ui.is_dialog(look) is waits


def test_a_plain_window_counts_when_it_blocks_the_one_it_belongs_to() -> None:
    bare = Look("AppPopup", "", 0x8000_0000, 0)
    assert win32_ui.is_dialog(bare, blocks=True)
    assert not win32_ui.is_dialog(replace(bare, cls="tooltips_class32"), blocks=True)
