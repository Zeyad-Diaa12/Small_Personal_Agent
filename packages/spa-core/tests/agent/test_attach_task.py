"""A task started with attached images or files (ADR-0049)."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest
from spa_model import Message, ModelResponse

from .test_vision import camera

PIXELS = b"\x89PNG\r\n\x1a\n-user-secret-pixels"
IMAGE = {"kind": "image", "mime": "image/png", "name": "Screenshot",
         "data": base64.b64encode(PIXELS).decode()}  # fmt: skip


def _seeing(h, tmp_path: Path, on: bool = True) -> None:
    projector = tmp_path / "mmproj.gguf"
    projector.write_bytes(b"x")
    m = h.settings.model
    m.vision, m.projectors = {m.alias: on}, {m.alias: str(projector)}


def test_an_attached_image_reaches_the_model_and_is_never_stored(harness, tmp_path) -> None:
    sent: list[list[Message]] = []

    def script(messages, specs) -> ModelResponse:
        sent.append(list(messages))
        return ModelResponse.of_text("A cat.")

    h = harness(script)
    _seeing(h, tmp_path)
    h.agent.submit("what is this?", [IMAGE])
    h.wait_for("task.completed")
    first = next(m for m in sent[0] if m.role == "user")
    assert first.images and first.images[0].data == PIXELS
    assert first.content.startswith("what is this?") and "[Attached: 1 image]" in first.content
    # Never stored: history keeps the words and the note, events and audit only the name.
    user = [m for m in h.agent._history if m.role == "user"]
    assert not any(m.images for m in h.agent._history)
    assert user[-1].content == "what is this?\n\n[Attached: 1 image]"
    received = h.wait_for("instruction.received")
    assert received["attachments"] == [{"kind": "image", "name": "Screenshot"}]
    assert "secret-pixels" not in json.dumps(h.events)
    audit = (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
    assert "secret-pixels" not in audit and IMAGE["data"][:12] not in audit
    # An image may show text by others and the user's own data (ADR-0041).
    assert h.agent.tainted and h.agent.private


def test_a_later_screenshot_keeps_the_users_message_and_image(harness, tmp_path) -> None:
    sent: list[list[Message]] = []

    def script(messages, specs) -> ModelResponse:
        sent.append(list(messages))
        if len(sent) <= 2:
            return ModelResponse.of_call("computer__zoom", {})
        return ModelResponse.of_text("Done.")

    h = harness(script, extra=[camera()])
    _seeing(h, tmp_path)
    h.agent.submit("compare with this", [IMAGE])
    h.wait_for("task.completed")
    first = next(m for m in sent[2] if m.role == "user")
    assert first.content.startswith("compare with this") and first.images[0].data == PIXELS
    screenshots = [m for m in sent[2] if m.images and m is not first]
    assert len(screenshots) == 1  # older screenshots still give way to the newest


def test_files_go_as_paths_and_a_message_may_be_attachments_alone(harness, tmp_path) -> None:
    sent: list[list[Message]] = []

    def script(messages, specs) -> ModelResponse:
        sent.append(list(messages))
        return ModelResponse.of_text("Got it.")

    f = tmp_path / "notes.txt"
    f.write_text("x", encoding="utf-8")
    h = harness(script)
    h.agent.submit("  ", [{"kind": "file", "path": str(f)}])
    h.wait_for("task.completed")
    first = next(m for m in sent[0] if m.role == "user")
    assert f"- file: {f}" in first.content and not first.images
    assert h.wait_for("instruction.received")["attachments"][0]["path"] == str(f)
    assert not h.agent.tainted  # a path alone reads nothing yet


def test_nothing_starts_when_an_attachment_is_refused(harness, tmp_path) -> None:
    h = harness([ModelResponse.of_text("never")])
    _seeing(h, tmp_path, on=False)
    with pytest.raises(ValueError, match="cannot see images"):
        h.agent.submit("look", [IMAGE])
    with pytest.raises(ValueError, match="empty"):
        h.agent.submit("   ", [])
    assert not h.agent.busy and "instruction.received" not in h.methods()
