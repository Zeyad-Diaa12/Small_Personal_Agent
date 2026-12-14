"""Where a web dialog ends, and numbers that stay when the boxes around a control are renamed
(2026-12-14). No window is touched: Windows' answer is given by the test."""

from __future__ import annotations

from typing import Any

import pytest
from spa_core.integrations import win32_uia
from spa_core.integrations.cua import filling, scene
from spa_core.integrations.cua_grounding import Row, View
from spa_core.tools.base import ToolFailed

from .test_cua_fill import Desk, fill, opened


def _page(title: str = "Compose: New Message") -> list[Row]:
    """A made-up mail page whose dialog comes first in the window's order, with the page's own
    controls after it, deeper, and the box that holds them left out of the read."""

    def ctl(index: int, role: str, name: str, depth: int, **more: Any) -> Row:
        return Row(index=index, role=role, name=name, depth=depth, web=True, ref=index, **more)

    return [
        Row(index=0, role="Document", name="Mail", depth=10, ref=0),
        Row(index=-1, role="Window", name=title, depth=11, web=True, ref=-1),
        ctl(1, "Edit", "Subject", 12, value="", actions=("set_value",)),
        ctl(2, "Edit", "Message Body", 12, value="", actions=("set_value",)),
        ctl(3, "Button", "Formatting options", 12),
        ctl(4, "Button", "Send", 12),
        ctl(5, "Edit", "Search mail", 13, value="", actions=("set_value",)),
        Row(index=-2, role="Group", name="Folders", depth=12, web=True, ref=-2),
        ctl(6, "Button", "Compose", 13),
        ctl(7, "Button", "Refresh", 13),
    ]


REAL = [("Edit", "Subject"), ("Group", ""), ("Edit", "Message Body"),
        ("Button", "Formatting options"), ("Button", "Send")]  # fmt: skip


def test_without_windows_a_dialog_swallows_what_follows_it() -> None:
    nodes = _page()
    note = scene.dialog_note(nodes)
    assert "'Search mail'" in note and "'Compose'" in note


def test_windows_says_where_a_dialog_ends() -> None:
    nodes = scene.close_dialogs(_page(), lambda role, name: [REAL])
    note = scene.dialog_note(nodes)
    assert "Its fields: 'Subject', 'Message Body'." in note
    assert "Search mail" not in note and "'Compose'" not in note and "Refresh" not in note
    # What finishes the dialog is named first.
    assert "Its buttons: 'Send', 'Formatting options'." in note
    shown = scene.render(nodes)
    before, behind = shown.split("Behind the dialog (unavailable until it closes):")
    assert "Send" in before and "Search mail" in behind and "Compose" in behind
    assert scene.END not in shown


def test_no_answer_from_windows_leaves_the_read_as_it_was() -> None:
    nodes = _page()
    assert scene.close_dialogs(nodes, lambda role, name: None) == nodes


def test_two_dialogs_of_one_name_are_told_apart_only_when_windows_lists_both() -> None:
    first = _page()
    twin = [*first[:6], Row(index=-3, role="Window", name="Compose: New Message", depth=11,
                            web=True, ref=-3), *first[6:]]  # fmt: skip
    asked: list[str] = []

    def contents(role: str, name: str) -> list[list[tuple[str, str]]]:
        asked.append(name)
        return [REAL]  # one list for two dialogs: Windows does not say which is which

    assert scene.close_dialogs(twin, contents) == twin
    assert asked == ["Compose: New Message"]  # asked once for both


def test_a_renamed_dialog_keeps_the_numbers_of_its_fields() -> None:
    old, next_ref = scene.carry_refs([], _page(), 0)
    old = scene.close_dialogs(old, lambda role, name: [REAL])
    renamed = scene.close_dialogs(_page("Compose: Lunch on Friday"), lambda r, n: [REAL])
    new, _ = scene.carry_refs(old, [*renamed[:2], *renamed[2:]], next_ref)
    refs = {n.name: n.ref for n in new if n.index >= 0}
    assert refs["Subject"] == 1 and refs["Message Body"] == 2 and refs["Send"] == 4


def test_a_name_shared_by_two_controls_still_gets_new_numbers() -> None:
    old, next_ref = scene.carry_refs([], _page(), 0)
    twice = [*_page("Compose: other"), Row(index=8, role="Button", name="Send", depth=13, web=True)]
    new, _ = scene.carry_refs(old, twice, next_ref)
    assert all(n.ref != 4 for n in new if n.name == "Send")


def test_fill_takes_a_copied_row_by_its_number() -> None:
    nodes = scene.close_dialogs(_page(), lambda role, name: [REAL])
    view = View("s1", scene.numbered(nodes), nodes)
    assert filling.resolve(view, '[1] Edit "Subject"').row.name == "Subject"
    assert filling.resolve(view, "[2] Edit Message Body").row.name == "Message Body"
    with pytest.raises(filling.Stop):
        filling.resolve(view, "[2] Edit Subject")  # the number and the words disagree


class EarlyDialog(Desk):
    """The Desk form with a dialog first in the window's order: the form behind it is deeper and
    the box around it is left out of the read."""

    def nodes(self):
        nodes = super().nodes()
        page = nodes[3:]
        for n in page:
            n["depth"] = n["depth"] + 1
        dialog = [
            {"role": "Window", "label": "Pick", "depth": 2, "in_web_content": True},
            {"role": "Edit", "label": "Find", "depth": 3, "enabled": True, "actions": ["set_value"],
             "in_web_content": True, "element_index": 100},
            {"role": "Button", "label": "Choose", "depth": 3, "enabled": True, "actions": [],
             "in_web_content": True, "element_index": 101},
        ]  # fmt: skip
        return [*nodes[:3], *dialog, *page]


def test_a_window_read_asks_windows_where_a_dialog_ends(monkeypatch) -> None:
    desk = EarlyDialog()
    monkeypatch.setattr(
        win32_uia, "contents", lambda window, role, name: [[("Edit", "Find"), ("Button", "Choose")]]
    )
    _, tool = opened(desk, monkeypatch)
    with pytest.raises(ToolFailed, match=r"fields here: 'Find'\. A dialog is open") as failed:
        fill(tool, {"Topic": "x"})
    assert "Its buttons: 'Choose'." in str(failed.value)
    assert "Submit" not in str(failed.value)
