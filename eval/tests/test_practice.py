"""Practice graders check backing state. These are adapter tests, not model scores."""

import json
import re
import shutil
import sys
from pathlib import Path

import pytest
from spa_core.integrations.browser.installed import AUTO, installed
from spa_core.tools.base import ToolFailed, images_of
from spa_eval.practice.catalog import catalog
from spa_eval.practice.page import page
from spa_eval.practice.windows import CLICK, READ, windows
from spa_model import ModelResponse
from spa_model.scripted import ScriptedBackend

needs_browser = pytest.mark.skipif(
    not (set(AUTO) & set(installed()))
    and not any(
        shutil.which(n) for n in ("microsoft-edge", "google-chrome", "google-chrome-stable")
    ),
    reason="No installed Edge or Chrome for Playwright",
)


def test_catalog_recovery_through_controller_and_real_local_transport(offline_agent):
    with catalog(4) as case:
        request = {"bin": "B5", "item": "sample-4"}
        backend = ScriptedBackend(
            [
                ModelResponse.of_call("practice__list_bins", {}),
                ModelResponse.of_call("practice__place", {**request, "revision": 1}),
                ModelResponse.of_call("practice__list_bins", {}),
                ModelResponse.of_call("practice__place", {**request, "revision": 2}),
                ModelResponse.of_call("practice__read_log", {}),
                ModelResponse.of_text("Checked the placement."),
            ]
        )
        agent = offline_agent(backend, list(case.tools))
        run = agent.submit(case.goal)
        assert [step.ok for step in run.steps] == [True, False, True, True, True]
        assert case.grade()


def test_mcp_stale_revision_duplicate_and_fresh_reset():
    with catalog(4) as case:
        tools = {t.name: t.run for t in case.tools}

        def assign():
            state = json.loads(tools["practice__list_bins"]({}))
            destination = next(k for k, v in state["bins"].items() if v == "Birch")
            tools["practice__place"](
                {"bin": destination, "item": "sample-4", "revision": state["revision"]}
            )

        with pytest.raises(ToolFailed, match="Stale"):
            assign()
        assert not case.grade()
        assign()
        assert case.grade()
        assign()
        assert not case.grade()
    with catalog(4) as reset:
        assert not reset.grade()


@pytest.mark.browser
@needs_browser
def test_web_same_label_visual_hint_and_delayed_commit():
    with page(804, vision=True) as case:
        tools = {t.name: t.run for t in case.tools}
        read = tools["browser_read"]({"query": "Assign"})
        assert len(images_of(read)) == 1
        assert not images_of(tools["browser_read"]({"query": "Destination"}))
        parcel, destination = case.goal.split(" to ")
        item = parcel.removeprefix("Assign ")
        target = next(
            int(n)
            for n, label in re.findall(r'\[(\d+)\] button "Assign" \(beside: ([^)]+)\)', read)
            if label == item
        )
        with pytest.raises(ToolFailed, match="disabled"):
            tools["browser_click"]({"n": target})
        tools["browser_fill"]({"fields": {"Destination": destination.split()[0]}})
        assert not case.grade()
        tools["browser_click"]({"n": target})
        assert case.grade()
        tools["browser_click"]({"n": target})
        assert not case.grade()


@pytest.mark.browser
@needs_browser
def test_web_ignored_click_cannot_confirm_typed_text_and_vision_off():
    with page(4, sticks=False) as case:
        tools = {t.name: t.run for t in case.tools}
        assert not images_of(tools["browser_read"]({"include_screenshot": True}))
        with pytest.raises(ToolFailed, match="choice not confirmed"):
            tools["browser_fill"]({"fields": {"Destination": "Birch"}})
        assert not case.grade()


def test_real_practice_window_only():
    # Opt in explicitly. CI and normal unit tests must not open a native window.
    import os

    if os.environ.get("SPA_TEST_PRACTICE_WINDOW") != "1" or sys.platform != "win32":
        pytest.skip("Opt-in Windows practice check")
    driver = shutil.which("cua-driver")
    assert driver
    with windows(4, Path(driver), vision=True) as case:
        tools = {t.name: t for t in case.tools}
        assert set(tools) == {READ, CLICK}
        read = tools[READ].run({"include_screenshot": True})
        assert images_of(read) and 'Button "Apply" (disabled)' in read
        with pytest.raises(ToolFailed):
            tools[CLICK].run({"label": "Close"})
        tools[CLICK].run({"label": "Birch"})
        assert not case.grade()
        tools[CLICK].run({"label": "Apply"})
        assert case.grade()
        tools[CLICK].run({"label": "Apply"})
        assert not case.grade()
