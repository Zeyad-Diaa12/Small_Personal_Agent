"""Screenshots reach the model for one step at a time and are never stored (ADR-0030)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from spa_core.agent.controller import NO_VISION, SCREENSHOT_GONE
from spa_core.tools.base import Tool, ToolText
from spa_model import Image, Message, ModelResponse, ToolSpec

PIXELS = b"\x89PNG-secret-pixels"


def camera() -> Tool:
    shots = iter(range(100))

    def run(args: dict) -> str:
        n = next(shots)
        return ToolText(f"screenshot {n} taken", (Image("image/png", PIXELS + bytes([n])),))

    schema = {"type": "object", "properties": {}, "required": []}
    return Tool(spec=ToolSpec("computer__zoom", "Zoom.", schema), risk="read_only", run=run)


def see(h, tmp_path: Path, vision: bool = True) -> None:
    projector = tmp_path / "mmproj.gguf"
    projector.write_bytes(b"x")
    m = h.settings.model
    m.vision, m.projectors = {m.alias: vision}, {m.alias: str(projector)}


def run_task(harness, tmp_path: Path, vision: bool) -> tuple[list, Any]:
    sent: list[list[Message]] = []

    def script(messages, specs) -> ModelResponse:
        sent.append(list(messages))
        if len(sent) <= 2:
            return ModelResponse.of_call("computer__zoom", {})
        return ModelResponse.of_text("It shows a calculator.")

    h = harness(script, extra=[camera()], keep_pictures=lambda images: ["an id"])
    see(h, tmp_path, vision)
    h.agent.submit("what is on screen?")
    h.wait_for("task.completed")
    return sent, h


def test_the_model_sees_only_the_newest_screenshot(harness, tmp_path: Path) -> None:
    sent, _ = run_task(harness, tmp_path, vision=True)
    second, third = sent[1], sent[2]
    assert [m.images[0].data[-1] for m in second if m.images] == [0]
    shown = [m for m in third if m.images]
    assert len(shown) == 1 and shown[0].images[0].data[-1] == 1 and shown[0].role == "user"
    assert any(m.content == SCREENSHOT_GONE for m in third)
    # The screenshot comes after the tool result it belongs to, never between call and result.
    i = third.index(shown[0])
    assert third[i - 1].role == "tool"


def test_every_picture_of_one_result_reaches_the_model_apart(harness, tmp_path: Path) -> None:
    """One picture for each display: only the last one was shown (ADR-0081)."""
    seen: list[list[Message]] = []
    kept: list[tuple[Image, ...]] = []

    def displays(args: dict) -> str:
        return ToolText("5 pictures", tuple(Image("image/png", bytes([n])) for n in range(5)))

    schema = {"type": "object", "properties": {}, "required": []}
    look = Tool(ToolSpec("computer__get_desktop_state", "Look.", schema), "read_only", displays)

    def script(messages, specs) -> ModelResponse:
        seen.append(list(messages))
        if len(seen) == 1:
            return ModelResponse.of_call("computer__get_desktop_state", {})
        return ModelResponse.of_text("Three displays.")

    def keep(images: tuple[Image, ...]) -> list[str]:
        kept.append(images)
        return [f"id{n}" for n, _ in enumerate(images)]

    h = harness(script, extra=[look], keep_pictures=keep)
    see(h, tmp_path)
    h.agent.submit("what is on my screens?")
    h.wait_for("task.completed")
    shown = [m for m in seen[1] if m.images]
    assert [m.images[0].data for m in shown] == [b"\2", b"\3", b"\4"]  # at most three, in order
    assert all(len(m.images) == 1 for m in shown)
    assert "picture 1 of 3" in shown[0].content and "picture 3 of 3" in shown[2].content
    assert not any(m.images for m in h.agent._history)
    # The user can open exactly what the model saw.
    assert kept == [tuple(m.images[0] for m in shown)]
    event = h.wait_for("tool.pictures")
    assert event["tool"] == "computer__get_desktop_state"
    assert event["pictures"] == ["id0", "id1", "id2"]


def test_a_picture_the_model_cannot_see_is_not_shown_as_seen(harness, tmp_path: Path) -> None:
    _, h = run_task(harness, tmp_path, vision=False)
    assert "tool.finished" in h.methods() and "tool.pictures" not in h.methods()


def test_screenshots_are_never_stored(harness, tmp_path: Path) -> None:
    _, h = run_task(harness, tmp_path, vision=True)
    history = h.agent._history
    assert history and not any(m.images for m in history)
    assert not any("Screenshot" in m.content or m.content == SCREENSHOT_GONE for m in history)
    audit = (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
    assert "secret-pixels" not in audit and "iVBOR" not in audit
    results = [e for e in h.audit.tail() if e["kind"] == "tool_result"]
    assert results and all(e["images"] == 1 for e in results)
    assert "secret-pixels" not in json.dumps(h.events)


def test_without_vision_the_model_is_told_to_read_text(harness, tmp_path: Path) -> None:
    sent, _ = run_task(harness, tmp_path, vision=False)
    assert not any(m.images for msgs in sent for m in msgs)
    tool_results = [m.content for m in sent[1] if m.role == "tool"]
    assert tool_results[-1].endswith(NO_VISION)


def test_vision_is_chosen_per_model_and_needs_the_projector_file(tmp_path: Path) -> None:
    from spa_core.config.settings import ModelSettings

    p = tmp_path / "p.gguf"
    p.write_bytes(b"x")
    on = {"qwen3.5-4b": True}
    assert not ModelSettings(vision=on).sees_images()
    missing = {"qwen3.5-4b": str(tmp_path / "missing.gguf")}
    assert not ModelSettings(vision=on, projectors=missing).sees_images()
    assert ModelSettings(vision=on, projectors={"qwen3.5-4b": str(p)}).sees_images()
    other = ModelSettings(alias="gemma-4-e4b", vision=on, projectors={"qwen3.5-4b": str(p)})
    assert not other.sees_images()  # each model keeps its own choice
    assert ModelSettings(vision=on, external_url="http://127.0.0.1:8080/v1").sees_images()
    # Bad values from a hand-edited config.json are dropped, not trusted.
    odd = ModelSettings(vision={"a": "yes", "b": True}, projectors={"a": 3, "b": "x.gguf"})  # type: ignore[arg-type]
    assert odd.vision == {"b": True} and odd.projectors == {"b": "x.gguf"}


def test_only_changes_llama_server_uses_restart_the_model(tmp_path: Path) -> None:
    from spa_core.config.settings import ModelSettings

    p = tmp_path / "p.gguf"
    p.write_bytes(b"x")
    base = ModelSettings(projectors={"qwen3.5-4b": str(p)})
    same = ModelSettings(projectors={"qwen3.5-4b": str(p)}, vision={"gemma-4-e4b": True})
    assert base.server_config() == same.server_config()
    assert ModelSettings(compact_at=4096).server_config() == ModelSettings().server_config()
    seeing = ModelSettings(projectors={"qwen3.5-4b": str(p)}, vision={"qwen3.5-4b": True})
    assert seeing.server_config()["mmproj"] == str(p) != base.server_config()["mmproj"]
