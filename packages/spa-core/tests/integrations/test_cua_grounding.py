"""Grounded computer use (ADR-0035): labels, action reports, the default window and points.

The window text is cua-driver 0.71.1's real output for Windows Calculator (trimmed), so a
change in the driver's row format shows up here."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from spa_core.integrations import cua
from spa_core.integrations import cua_grounding as g
from spa_core.tools.base import Tool, ToolFailed
from spa_model import ToolSpec

TREE = """window_id=2 pid=1 elements=12 snapshot_id=s00000001 ui_tree_revision=1
element_token for row [N] = s00000001:N (row [1] is "s00000001:1")

- Window "Calculator"
  - [0] Window "Calculator" [value="Calculator" id=TitleBar actions=[set_value]]
    - [4] Button "Close Calculator" [id=Close actions=[invoke]]
  - Window "Calculator"
    - [5] Text "Calculator" [id=AppName actions=[text]]
      - [7] Text [id=PaneTitleTextBlock actions=[text]]
      - Text "Expression is " [id=CalculatorExpression]
      - [8] Text "Display is 0" [id=CalculatorResults actions=[invoke]]
      - [9] Button "Open history flyout" [id=HistoryButton actions=[invoke]]
      - Group "Memory controls" [id=MemoryPanel]
        - [12] Button "Clear all memory" [id=ClearMemoryButton enabled=false actions=[invoke]]
        - [14] Button "Memory add" [id=MemPlus actions=[invoke]]
        - [16] Button "Memory store" [id=memButton actions=[invoke]]
      - [26] Button "Clear" [id=clearButton actions=[invoke]]
      - [30] Button "'X' to the exponent" [id=powerButton actions=[invoke]]
      - [35] Button "Absolute value" [id=absButton actions=[invoke]]
      - [54] Button "Seven" [id=num7Button actions=[invoke]]
      - [55] Button "Eight" [id=num8Button actions=[invoke]]
"""
DIFF = """since s00000001: 1 added, 1 changed, 1 removed. Use element_tokens s00000002:N for + and ~ rows and unchanged rows; - ids are from s00000001.
+ [26] Button "Clear entry" [id=clearEntryButton actions=[invoke]]
~ [8] Text "Display is 7" [id=CalculatorResults actions=[invoke]]
- [26] Button "Clear" [id=clearButton actions=[invoke]]"""  # noqa: E501
SCHEMA = {
    "type": "object",
    "properties": {
        k: {"type": t}
        for k, t in {
            "pid": "integer", "window_id": "integer", "element_token": "string",
            "include_screenshot": "boolean", "since": "string", "query": "string",
            "max_elements": "integer", "text": "string", "x": "number", "y": "number",
            "capture_id": "string",
        }.items()
    },
    "required": ["pid", "window_id"],
}  # fmt: skip


class FakeDriver:
    """cua-driver's window read and actions: a full read, then diffs against it."""

    def __init__(self, tree: str = TREE, diff: str = DIFF, status: str = "diff") -> None:
        self.sent: dict[str, list[dict]] = {}
        self.tree, self.diff, self.status = tree, diff, status
        self.reads = 0

    def tool(self, name: str) -> Tool:
        def run(args: dict) -> str:
            self.sent.setdefault(name, []).append(dict(args))
            if name != "get_window_state":
                return json.dumps({"text": "Sent, effect not verified: Performed UIA Invoke"})
            self.reads += 1
            snap = f"s{self.reads:08d}"
            structured = {"snapshot_id": snap, "pid": args["pid"], "window_id": args["window_id"]}
            images = []
            if "since" in args:
                structured["since_status"] = self.status
                text = self.diff if self.status == "diff" else self.tree
            else:
                text = self.tree
                if args.get("include_screenshot"):
                    structured["capture_id"] = f"capture_{self.reads}"
                    images = [{"mime": "image/png", "data": "iVBORw=="}]
            return json.dumps({"text": text, "structured": structured, "images": images})

        return Tool(ToolSpec(f"computer__{name}", "upstream", SCHEMA), "unknown", run)


@pytest.fixture
def fake() -> FakeDriver:
    return FakeDriver()


def adapted(fake: FakeDriver, *names: str, vision: bool = False) -> tuple[cua.CuaDriver, dict]:
    d = cua.CuaDriver(Path("cua-driver.exe"), run=lambda a: "", settle=0, vision=lambda: vision)
    tools = {n: d.adapt(fake.tool(n)) for n in ("get_window_state", *names)}
    assert all(tools.values())
    return d, tools


def test_rows_are_parsed_from_the_drivers_markdown() -> None:
    rows = g.parse_tree(TREE)
    assert rows[54] == g.Row(54, "Button", "Seven", "num7Button", ("invoke",))
    assert rows[30].name == "'X' to the exponent"
    assert not rows[7].actionable and not rows[5].actionable  # text only
    assert not rows[12].actionable  # disabled
    assert rows[54].describe() == '[54] Button "Seven"'
    assert rows[7].describe() == "[7] Text (id PaneTitleTextBlock)"


@pytest.mark.parametrize(
    ("label", "index"),
    [("Seven", 54), ("  seven ", 54), ('"Seven"', 54), ("num7Button", 54), ("7", 54),
     ("Clear", 26), ("Absolute", 35), ("open history", 9)],
)  # fmt: skip
def test_a_label_finds_its_control(label: str, index: int) -> None:
    assert g.find_label(g.parse_tree(TREE), label).index == index


def test_an_ambiguous_or_unknown_label_lists_what_it_could_be() -> None:
    rows = g.parse_tree(TREE)
    with pytest.raises(ToolFailed, match=r'Several controls.*\[14\] Button "Memory add"'):
        g.find_label(rows, "Memory")
    with pytest.raises(ToolFailed, match="No control in this window is labelled 'Nine'"):
        g.find_label(rows, "Nine")
    with pytest.raises(ToolFailed, match="empty"):
        g.find_label(rows, "  ")


def test_clicking_by_label_reports_the_control_and_what_changed(fake: FakeDriver) -> None:
    _, t = adapted(fake, "click")
    t["get_window_state"].run({"pid": 1, "window_id": 2})
    out = str(t["click"].run({"label": "Seven"}))  # no window: the one read last
    assert fake.sent["click"][-1] == {"pid": 1, "window_id": 2, "element_token": "s00000001:54"}
    assert out.startswith('Clicked [54] Button "Seven".\nWindow now')
    assert '~ [8] Text "Display is 7"' in out
    after = fake.sent["get_window_state"][-1]
    assert after["since"] == "s00000001" and after["include_screenshot"] is False


def test_the_label_wins_when_the_number_disagrees(fake: FakeDriver) -> None:
    _, t = adapted(fake, "click")
    t["get_window_state"].run({"pid": 1, "window_id": 2})
    out = str(t["click"].run({"element_index": 35, "label": "Seven"}))
    assert fake.sent["click"][-1]["element_token"] == "s00000001:54"  # noqa: S105
    assert "you gave [35], but the label 'Seven' is [54]" in out
    # A label SPA can't find leaves the number as it was.
    t["click"].run({"element_index": 55, "label": "Nine"})
    assert fake.sent["click"][-1]["element_token"] == "s00000002:55"  # noqa: S105


def test_rows_follow_the_diff_after_an_action(fake: FakeDriver) -> None:
    d, t = adapted(fake, "click")
    t["get_window_state"].run({"pid": 1, "window_id": 2})
    t["click"].run({"label": "Seven"})
    rows = d.views[(1, 2)].rows
    assert rows[26].name == "Clear entry" and rows[8].name == "Display is 7"
    out = str(t["click"].run({"label": "Clear entry"}))
    assert fake.sent["click"][-1]["element_token"] == "s00000002:26"  # noqa: S105
    assert out.startswith('Clicked [26] Button "Clear entry".')


def test_an_action_before_any_read_asks_for_one(fake: FakeDriver) -> None:
    _, t = adapted(fake, "click")
    with pytest.raises(ToolFailed, match="get_window_state first"):
        t["click"].run({"pid": 1, "window_id": 2, "label": "Seven"})


def test_a_renumbered_or_rebuilt_window_asks_for_a_new_read() -> None:
    renumbered = FakeDriver(diff=DIFF + "\nreindexed: [9] -> [10]")
    d, t = adapted(renumbered, "click")
    t["get_window_state"].run({"pid": 1, "window_id": 2})
    assert "renumbered" in str(t["click"].run({"label": "Seven"}))
    full = renumbered.sent["get_window_state"][-1]
    assert "since" not in full  # SPA read the whole window again
    t["click"].run({"label": "Eight"})  # so labels still work
    assert renumbered.sent["click"][-1]["element_token"].endswith(":55")
    rebuilt = FakeDriver(status="full")
    d, t = adapted(rebuilt, "click")
    t["get_window_state"].run({"pid": 1, "window_id": 2})
    assert "changed a lot" in str(t["click"].run({"label": "Seven"}))
    assert d.views[(1, 2)].rows[54].name == "Seven"  # the full read's rows are kept


def test_a_failed_read_after_the_action_does_not_fail_the_action(fake: FakeDriver) -> None:
    d, t = adapted(fake, "click")
    t["get_window_state"].run({"pid": 1, "window_id": 2})

    def broken(args: dict) -> str:
        raise RuntimeError("driver went away")

    d._read = broken
    out = str(t["click"].run({"label": "Seven"}))
    assert out.startswith('Clicked [54] Button "Seven".') and "could not read" in out


def test_typing_uses_the_window_read_last(fake: FakeDriver) -> None:
    _, t = adapted(fake, "type_text")
    t["get_window_state"].run({"pid": 1, "window_id": 2})
    out = str(t["type_text"].run({"text": "hi"}))
    assert fake.sent["type_text"][-1] == {"pid": 1, "window_id": 2, "text": "hi"}
    assert out.startswith("Typed into the window.")


def test_points_need_a_screenshot_the_model_saw_and_use_it_once(fake: FakeDriver) -> None:
    _, blind = adapted(fake, "click")
    blind["get_window_state"].run({"pid": 1, "window_id": 2})
    with pytest.raises(ToolFailed, match="can see screenshots"):
        blind["click"].run({"x": 10, "y": 20})

    _, t = adapted(fake, "click", vision=True)
    t["get_window_state"].run({"pid": 1, "window_id": 2})  # text only: no screenshot seen
    with pytest.raises(ToolFailed, match="Look at the window first"):
        t["click"].run({"x": 10, "y": 20})
    t["get_window_state"].run({"pid": 1, "window_id": 2, "include_screenshot": True})
    capture = fake.sent["get_window_state"][-1]
    assert capture["include_screenshot"] is True
    out = str(t["click"].run({"x": 10, "y": 20}))
    assert fake.sent["click"][-1]["capture_id"] == f"capture_{fake.reads - 1}"
    assert out.startswith("Clicked a point of the window's screenshot.")
    with pytest.raises(ToolFailed, match="Look again after each point click"):
        t["click"].run({"x": 10, "y": 20})
    # A control named as well wins over the point.
    t["click"].run({"x": 10, "y": 20, "label": "Seven"})
    assert "x" not in fake.sent["click"][-1]


def test_a_window_with_few_controls_points_to_vision() -> None:
    sparse = FakeDriver(tree='- Window "Game"\n  - [0] Pane "Canvas" [actions=[invoke]]\n')
    _, blind = adapted(sparse)
    assert "Settings > Model" in str(blind["get_window_state"].run({"pid": 1, "window_id": 2}))
    _, seeing = adapted(sparse, vision=True)
    out = str(seeing["get_window_state"].run({"pid": 1, "window_id": 2}))
    assert "include_screenshot: true" in out
    # A full window, or one read with a query, gets no note.
    _, t = adapted(FakeDriver())
    assert "Few controls" not in str(t["get_window_state"].run({"pid": 1, "window_id": 2}))
    assert "Few controls" not in str(
        blind["get_window_state"].run({"pid": 1, "window_id": 2, "query": "Canvas"})
    )


def test_the_report_is_short() -> None:
    lines = [f'~ [{i}] Text "row {i}"' for i in range(40)]
    out = g.report(lines)
    assert len(out) <= g.MAX_REPORT_CHARS and "28 more changes" in out
    assert g.report([]).startswith("No numbered control changed.")
