"""Keys into a window that takes them but has no text field (ADR-0076, point 8)."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import pytest
from spa_core.integrations import local_apps, win32_ui, win32_uia
from spa_core.integrations.win32_uia import Holder
from spa_core.tools.base import NeedsUser, Tool, ToolFailed, entered_by, sent_by, window_of

from .fake_desktop import Desktop, Win
from .test_cua_popups import Trees, offered, ready

SUMS, OTHER = 2, 90
TREE = """- Window "Sums"
  - [0] Text "Display is 0" [id=out actions=[text]]
  - Group "Number pad"
  - [1] Button "One" [id=b1 actions=[invoke]]
  - [2] Button "Clear all" [id=b2 actions=[invoke]]
"""
NOWHERE = "the text would go nowhere"


class Sums:
    """A window that shows its value as plain text, in front, with the keyboard in it."""

    def __init__(self, desktop: Desktop, *, vision: bool = False) -> None:
        self.desktop = desktop
        desktop.windows = {SUMS: Win("Sums"), OTHER: Win("Other", pid=9)}
        desktop.front = SUMS
        self.fake = Trees({SUMS: TREE})
        self.typed: list[dict[str, Any]] = []
        self.on_type: Callable[[dict[str, Any]], None] = self.takes
        self.driver, self.tools = ready(self.fake, "press_key", vision=vision)
        self.tools["type_text"] = offered(self.driver, self._tool())

    def _tool(self) -> Tool:
        def run(args: dict[str, Any]) -> str:
            self.typed.append(args)
            self.on_type(args)
            return json.dumps({"text": "Sent"})

        return replace(self.fake.tool("type_text"), run=run)

    def takes(self, args: dict[str, Any]) -> None:
        self.shows(str(args["text"]).strip())

    def shows(self, value: str) -> None:
        self.fake.trees[SUMS] = TREE.replace("Display is 0", f"Display is {value}")

    def read(self) -> None:
        self.tools["get_window_state"].run({"pid": 1, "window_id": SUMS})

    def type(self, text: str = "144", **args: Any) -> str:
        """As a task does it: planned, asked about, then run."""
        tool = self.tools["type_text"]
        return tool.run(tool.prepare({"text": text} | ({"window_id": SUMS} | args)))

    def refused(self, text: str = "144", **args: Any) -> ToolFailed:
        with pytest.raises(ToolFailed) as why:
            self.type(text, **args)
        assert not self.typed, "keys were sent"
        return why.value


@pytest.fixture
def sums(desktop: Desktop) -> Sums:
    app = Sums(desktop)
    app.read()
    return app


def test_keys_go_to_the_window_itself_and_the_answer_says_what_changed(sums: Sums) -> None:
    out = sums.type()
    assert len(sums.typed) == 1
    sent = sums.typed[0]
    assert (sent["pid"], sent["window_id"], sent["text"]) == (1, SUMS, "144")
    assert sent["delivery_mode"] == "foreground"  # real keys, into the window that is in front
    assert out.startswith('Typed into the window "Sums" itself, which has no text field.')
    assert 'Text "Display is 144"' in out
    assert (window_of(out), entered_by(out), sent_by(out)) == (SUMS, True, "")
    assert "bring_to_front" not in sums.fake.sent


def test_real_keys_are_not_used_when_the_user_turned_them_off(sums: Sums) -> None:
    sums.driver.foreground = lambda: False
    sums.type()
    assert "delivery_mode" not in sums.typed[0]

    def no_route(args: dict[str, Any]) -> None:
        raise ToolFailed("type_text: No background route for this target.")

    sums.on_type = no_route
    with pytest.raises(ToolFailed, match="Settings > Computer use") as why:
        sums.type()
    assert why.value.kind == "PERMISSION_OR_LOCKED" and len(sums.typed) == 2


def test_the_call_has_to_name_the_window(sums: Sums) -> None:
    why = sums.refused(window_id=None)
    assert f"window_id {SUMS}" in str(why)
    with pytest.raises(ToolFailed, match=f"window_id {SUMS}"):  # also without a plan
        sums.tools["type_text"].run({"text": "144"})
    assert not sums.typed


def test_a_store_apps_content_belongs_to_the_window_around_it(sums: Sums) -> None:
    """Windows frames a Store app with a process of its own, and the app is another: comparing
    the two refused every key (2026-12-22)."""
    sums.desktop.exes |= {1: r"C:\Windows\System32\ApplicationFrameHost.exe", 5: r"C:\a\sums.exe"}
    sums.desktop.windows[SUMS].content = {5}
    sums.desktop.holder = Holder(5, "Button", "One")
    sums.desktop.keyboard = (SUMS, 5)
    assert "Display is 144" in sums.type()
    sums.typed.clear()
    sums.desktop.holder = Holder(9, "Button", "One")
    assert "no other program" in str(sums.refused())


def test_a_store_app_may_be_named_by_its_own_process_too(sums: Sums) -> None:
    sums.desktop.exes |= {1: r"C:\Windows\System32\ApplicationFrameHost.exe", 5: r"C:\a\sums.exe"}
    sums.desktop.windows[SUMS].content = {5}
    sums.desktop.holder = Holder(5, "Button", "One")
    sums.desktop.keyboard = (SUMS, 5)
    sums.driver.views[(5, SUMS)] = sums.driver.views[(1, SUMS)]
    assert "Display is 144" in sums.type(pid=5)
    sums.typed.clear()
    sums.driver.views[(9, SUMS)] = sums.driver.views[(1, SUMS)]
    assert "no other program" in str(sums.refused(pid=9))


def test_only_windows_own_frame_may_hold_another_program(sums: Sums) -> None:
    sums.desktop.windows[SUMS].content = {5}  # says it is one, but its program is another
    sums.desktop.holder = Holder(5, "Pane")
    assert "no other program" in str(sums.refused())


@pytest.mark.parametrize("attrs", ["", "enabled=false ", "password "])
def test_a_window_with_a_field_keeps_todays_answer(sums: Sums, attrs: str) -> None:
    sums.fake.trees[SUMS] = TREE + f'  - [7] Edit "Memo" [id=m {attrs}actions=[set_value]]\n'
    sums.read()
    if attrs:
        assert NOWHERE in str(sums.refused())
    else:
        sums.type()
        assert "element_token" in sums.typed[0] or "delivery_mode" not in sums.typed[0]


def test_a_field_that_appeared_since_the_last_read_stops_the_keys(sums: Sums) -> None:
    sums.fake.trees[SUMS] = TREE + '  - [7] Edit "Memo" [id=m actions=[set_value]]\n'
    assert "Memo" in str(sums.refused())


def test_a_second_window_of_the_program_does_not_take_part(sums: Sums) -> None:
    sums.desktop.windows[3] = Win("Sums 2")
    sums.fake.trees[3] = '- Window "Sums 2"\n  - [0] Edit "Memo" [actions=[set_value]]\n'
    assert "Display is 144" in sums.type()
    sums.typed.clear()
    sums.desktop.front = 3  # and when that one is in front, this one gets nothing
    assert sums.refused().kind == "STALE_STATE"


def test_a_window_behind_another_gets_nothing_and_is_not_brought_forward(sums: Sums) -> None:
    sums.desktop.front = OTHER
    why = sums.refused()
    assert why.kind == "STALE_STATE" and "computer__bring_to_front" in str(why)
    assert "bring_to_front" not in sums.fake.sent


def _late(sums: Sums, change: Callable[[], None]) -> None:
    """``change`` happens after the call was planned: with the read right before the keys."""
    planned = sums.tools["type_text"].prepare({"window_id": SUMS, "text": "144"})
    sums.fake.on_read = lambda nth: change()
    with pytest.raises(ToolFailed) as why:
        sums.tools["type_text"].run(planned)
    assert not sums.typed and why.value.kind in ("STALE_STATE", "COVERED", "PERMISSION_OR_LOCKED")


def test_the_window_loses_the_front_right_before_the_keys(sums: Sums) -> None:
    _late(sums, lambda: setattr(sums.desktop, "front", OTHER))


def test_the_keyboard_moves_to_another_program_right_before_the_keys(sums: Sums) -> None:
    _late(sums, lambda: setattr(sums.desktop, "holder", Holder(9, "Edit", "Search")))


def test_a_password_box_takes_the_cursor_right_before_the_keys(sums: Sums) -> None:
    _late(sums, lambda: setattr(sums.desktop, "holder", Holder(1, "Edit", "PIN", password=True)))


def test_a_dialog_opens_right_before_the_keys(sums: Sums) -> None:
    _late(sums, lambda: sums.desktop.windows.update({77: Win("Reset?", owner=SUMS)}))


def test_the_front_is_asked_last(sums: Sums, monkeypatch: pytest.MonkeyPatch) -> None:
    """Asking UI Automation can take long, and the window may lose the front meanwhile."""

    def slow() -> Holder:
        sums.desktop.front = OTHER
        return Holder(1, "Window", "Sums")

    monkeypatch.setattr(win32_uia, "holder", slow)
    assert sums.refused().kind == "STALE_STATE"


def test_a_part_of_another_program_inside_the_window_gets_nothing(sums: Sums) -> None:
    sums.desktop.keyboard = (SUMS, 9)  # the window manager knows, whatever UI Automation says
    assert "no other program" in str(sums.refused())
    sums.desktop.keyboard, sums.desktop.holder = None, Holder(9, "Pane")
    assert "no other program" in str(sums.refused())
    sums.desktop.keyboard, sums.desktop.holder = (OTHER, 1), Holder(1, "Edit", "Find")
    assert "no other program" in str(sums.refused())  # another window of the same program
    sums.desktop.keyboard = None
    sums.desktop.holder = None  # not knowing is a no
    assert "cannot confirm" in str(sums.refused())


@pytest.mark.parametrize("pid", [1, 9])
def test_an_open_dialog_of_any_program_comes_first(sums: Sums, pid: int) -> None:
    sums.desktop.windows[77] = Win("Reset?", pid=pid, owner=SUMS)
    why = sums.refused()
    assert why.kind == "COVERED" and '"Reset?" (window_id 77)' in str(why)


def test_an_off_limits_dialog_over_the_window_is_not_named(sums: Sums) -> None:
    sums.desktop.windows[77] = Win("Bank InPrivate", owner=SUMS)
    why = sums.refused()
    assert why.kind == "COVERED" and "InPrivate" not in str(why) and "77" not in str(why)


def test_a_window_that_takes_no_input_gets_nothing(sums: Sums) -> None:
    sums.desktop.windows[SUMS].enabled = False
    assert "takes no input" in str(sums.refused())


def test_a_window_that_asks_for_a_sign_in_is_the_users(sums: Sums) -> None:
    sums.driver.views[(1, SUMS)].has_password = True
    why = sums.refused()
    assert why.kind == "PERMISSION_OR_LOCKED" and "sign-in" in str(why)


def test_a_window_that_turns_private_right_before_the_keys(sums: Sums) -> None:
    _late(sums, lambda: setattr(sums.desktop.windows[SUMS], "title", "Sums InPrivate"))


def test_a_tooltip_is_not_in_the_way(sums: Sums) -> None:
    sums.desktop.windows[77] = Win("Adds one", owner=SUMS, cls="tooltips_class32")
    assert "Display is 144" in sums.type()


def test_an_open_menu_would_take_the_keys(sums: Sums) -> None:
    sums.desktop.menu = True
    assert "menu is open" in str(sums.refused())
    sums.desktop.menu, sums.desktop.holder = False, Holder(1, "MenuItem", "Copy")
    assert "menu is open" in str(sums.refused())


@pytest.mark.parametrize("cls", ["Chrome_WidgetWin_1", "MozillaWindowClass"])
def test_a_web_page_never_gets_loose_keys(sums: Sums, cls: str) -> None:
    sums.desktop.windows[SUMS].cls = cls
    assert "web-based app" in str(sums.refused()) or "window frame" in str(sums.refused())


def test_a_web_part_inside_a_window_counts_as_a_web_page(
    sums: Sums, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(win32_ui, "has_class", lambda h, *names: True)
    assert "web-based app" in str(sums.refused())


def test_a_page_is_known_by_what_the_window_shows(sums: Sums) -> None:
    """Not every program that shows pages has a window class SPA knows."""
    view = sums.driver.views[(1, SUMS)]
    view.nodes = [replace(n, web=True) for n in view.nodes]  # as the driver marks a page
    assert "web-based app" in str(sums.refused())


@pytest.mark.parametrize(
    ("exe", "cls"),
    [
        (r"C:\apps\tool.exe", "ConsoleWindowClass"),
        (r"C:\apps\tool.exe", "CASCADIA_HOSTING_WINDOW_CLASS"),
        (r"C:\Windows\pwsh.exe", "AppWindow"),
    ],
)
def test_a_terminal_never_gets_loose_keys(sums: Sums, exe: str, cls: str) -> None:
    sums.desktop.exes[1], sums.desktop.windows[SUMS].cls = exe, cls
    why = sums.refused()
    assert why.kind == "PERMISSION_OR_LOCKED" and "runs what is typed" in str(why)


def test_spas_own_window_is_off_limits(sums: Sums) -> None:
    sums.desktop.exes[1] = r"C:\apps\spa-companion.exe"
    why = sums.refused()
    assert why.kind == "PERMISSION_OR_LOCKED" and "SPA's own window" in str(why)


def test_a_process_id_that_is_not_the_windows_gets_nothing(sums: Sums) -> None:
    sums.driver.views[(9, SUMS)] = sums.driver.views[(1, SUMS)]
    assert "no other program" in str(sums.refused(pid=9))


def test_a_window_spa_could_not_read_completely_may_hide_a_field(sums: Sums) -> None:
    sums.driver.views[(1, SUMS)].partial = True
    assert "could not read all of it" in str(sums.refused())


def test_a_space_or_enter_never_presses_the_button_that_has_the_keyboard(sums: Sums) -> None:
    sums.desktop.holder = Holder(1, "Button", "Clear all")
    for text in ("1 + 1", "144\n", "1\r2"):
        assert '"Clear all" has the keyboard' in str(sums.refused(text))
    assert "Display is 144" in sums.type("144")
    sums.typed.clear()
    assert "press_key" in str(sums.refused("1\t2"))


def test_a_line_break_asks_and_counts_like_pressing_enter(
    sums: Sums, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The button behind Enter may send something, also with the break in the middle."""
    monkeypatch.setattr(local_apps, "target_app", lambda t, outer, extra=None: "chatter")
    typing, pressing = sums.tools["type_text"], sums.tools["press_key"]
    for text in ("one\ntwo", "one\r\n"):
        planned = typing.prepare({"window_id": SUMS, "text": text})
        enter = pressing.prepare({"window_id": SUMS, "key": "return"})
        assert typing.commits(planned) == pressing.commits(enter) == "send"
        assert typing.app(planned) == pressing.app(enter) == "chatter"
        assert typing.sends(planned) and typing.sends_to(planned) == "chatter"
        out = typing.run(planned)
        assert sent_by(out) == "pressed"
    assert len(sums.typed) == 2  # once per call, never again by itself
    assert typing.commits(typing.prepare({"window_id": SUMS, "text": "one"})) is None


def _failed(sums: Sums, text: str = "144") -> ToolFailed:
    with pytest.raises(ToolFailed) as why:
        sums.type(text)
    assert len(sums.typed) == 1, "the keys are sent once"
    failed = why.value
    assert failed.kind == "VERIFICATION_FAILED" and "The keys were sent" in str(failed)
    assert "Do not send them again" in str(failed)
    assert (window_of(failed), entered_by(failed)) == (SUMS, True)
    return failed


@pytest.mark.parametrize("text", ["144", "144\n"])
def test_keys_that_change_nothing_are_a_failure_that_claims_nothing(sums: Sums, text: str) -> None:
    sums.on_type = lambda args: None
    before = len(sums.fake.asked)
    assert "SPA sees no change in it" in str(_failed(sums, text))
    assert len(sums.fake.asked) == before + 3  # right before, after, and one more look


def test_a_window_that_cannot_be_read_afterwards_is_not_a_success(sums: Sums) -> None:
    sums.on_type = lambda args: sums.fake.trees.update({SUMS: RuntimeError("busy")})
    assert "could not read the window afterwards" in str(_failed(sums))


def test_an_effect_that_shows_late_still_counts(sums: Sums) -> None:
    sums.on_type = lambda args: None
    first = len(sums.fake.asked)
    sums.fake.on_read = lambda nth: sums.shows("144") if nth == first + 3 else None
    assert "Display is 144" in sums.type()


def test_a_new_title_is_a_change(sums: Sums) -> None:
    sums.on_type = lambda args: setattr(sums.desktop.windows[SUMS], "title", "Sums *")
    assert 'Its title is now "Sums *".' in sums.type()


def test_a_dialog_that_opens_after_the_first_key_is_named(sums: Sums) -> None:
    sums.on_type = lambda args: sums.desktop.windows.update({77: Win("Leave?", owner=SUMS)})
    out = sums.type()
    assert '"Leave?" (window_id 77) opened over it' in out and "may have gone there" in out
    assert sums.driver.last == (1, 77)


def test_a_window_that_closed_is_said(sums: Sums) -> None:
    sums.on_type = lambda args: sums.desktop.windows.pop(SUMS) and None
    assert "The window closed." in sums.type()


def test_losing_the_front_while_typing_is_said(sums: Sums) -> None:
    def steals(args: dict[str, Any]) -> None:
        sums.takes(args)
        sums.desktop.front = OTHER

    sums.on_type = steals
    assert "some keys may have gone there" in sums.type()


def test_a_refused_front_waits_for_the_user(sums: Sums) -> None:
    def denied(args: dict[str, Any]) -> None:
        raise ToolFailed("foreground_unavailable: no input was sent")

    sums.on_type = denied
    with pytest.raises(NeedsUser):
        sums.type()


def test_a_driver_that_fails_while_typing_may_have_typed(sums: Sums) -> None:
    def breaks(args: dict[str, Any]) -> None:
        raise ToolFailed("type_text: stopped after 2 characters")

    sums.on_type = breaks
    with pytest.raises(ToolFailed) as why:
        sums.type()
    assert entered_by(why.value) and window_of(why.value) == SUMS and len(sums.typed) == 1


def test_a_plain_area_with_the_cursor_follows_the_same_rules(
    sums: Sums, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A program that draws its own window has one big area with the keyboard."""
    area = win32_uia.Focusable("Pane", "")
    monkeypatch.setattr(win32_uia, "focused", lambda window: area)
    assert "itself, which has no text field" in sums.type()
    sums.on_type, _ = (lambda args: None), sums.typed.clear()
    _failed(sums)


def test_the_name_of_a_saved_detail_is_not_typed_either(desktop: Desktop) -> None:
    """The keys go through the same wrapper as every other tool (ADR-0077)."""
    from spa_core.integrations.cua.own_browser import OwnBrowser

    refused: list[str] = []

    class Veil:
        on = True

        def refuse_names(self, *texts: str) -> None:
            refused.extend(texts)
            raise ToolFailed("a name, not a value")

    class Session:
        running = False

        def pid(self) -> int | None:
            return None

    app = Sums(desktop)
    app.driver.browser = OwnBrowser(Veil(), Session(), shows=lambda: False)  # type: ignore[arg-type]
    app.tools["type_text"] = offered(app.driver, app._tool())
    app.read()
    with pytest.raises(ToolFailed, match="a name"):
        app.type("(your email)")
    assert refused == ["(your email)"] and not app.typed
