"""The model supervisor keeps prompts on this computer (local-first)."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from spa_core.config import ModelSettings
from spa_core.runtime.llama import LlamaServer


def test_a_model_server_elsewhere_is_refused(tmp_path: Path) -> None:
    done = threading.Event()
    seen: list[dict[str, Any]] = []

    def on_status(status: dict[str, Any]) -> None:
        seen.append(status)
        if status["state"] != "starting":
            done.set()

    server = LlamaServer(tmp_path, on_status)
    server.start(ModelSettings(external_url="https://models.example.com/v1"))
    assert done.wait(5)
    assert seen[-1]["state"] == "error" and "this computer" in seen[-1]["detail"]
    assert server.backend is None
