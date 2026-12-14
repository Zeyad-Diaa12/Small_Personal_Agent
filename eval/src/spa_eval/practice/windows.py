"""Real, disposable Windows UI. Bind a private managed driver to this fixture only."""

import os
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from spa_core.integrations import win32_ui
from spa_core.integrations.cua.driver import CuaDriver
from spa_core.integrations.mcp import McpManager
from spa_core.tools.base import Tool, ToolFailed

from spa_eval.practice import Exercise, layout

READ = "computer__get_window_state"
CLICK = "computer__click"


@contextmanager
def windows(seed: int, executable: Path, *, vision: bool = False) -> Iterator[Exercise]:
    if sys.platform != "win32":
        raise RuntimeError("This practice environment requires Windows.")
    driver = CuaDriver(executable, foreground=lambda: False, vision=lambda: vision)
    names = layout(seed)
    goal = names[(seed // 4) % 3]
    host = Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    with TemporaryDirectory() as folder:
        script = Path(__file__).with_name("desk.ps1")
        process = subprocess.Popen(  # noqa: S603 - fixed host, script and synthetic names
            [
                str(host),
                "-NoProfile",
                "-NonInteractive",
                "-STA",
                "-File",
                str(script),
                folder,
                *names,
            ],
            creationflags=subprocess.CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL,
        )
        manager = McpManager(lambda *_: None)
        try:
            ready = Path(folder) / "window"
            deadline = time.monotonic() + 12
            while not ready.exists() or not ready.stat().st_size:
                if process.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError("The practice window could not start.")
                time.sleep(0.05)
            window = int(ready.read_text())
            owner = {"pid": process.pid, "window_id": window}
            events = Path(folder) / "events"

            def check_owner() -> None:
                if process.poll() is not None or window not in {
                    h for h, _ in win32_ui.windows_of(process.pid)
                }:
                    raise ToolFailed("The practice window has closed.")

            def adapt(raw: Tool) -> Tool | None:
                if raw.name not in (READ, CLICK):
                    return None
                adapted = driver.adapt(raw)
                if not adapted:
                    return None
                is_read = raw.name == READ
                keys = ("query", "include_screenshot") if is_read else ("label", "element_index")
                schema = adapted.spec.input_schema
                props = {k: v for k, v in schema["properties"].items() if k in keys}

                def prepare(a: dict[str, Any]) -> dict[str, Any]:
                    check_owner()
                    args = {k: v for k, v in a.items() if k in props} | owner
                    if not is_read:
                        view = driver.views.get((process.pid, window))
                        if not view:
                            raise ToolFailed("Read the practice window first.")
                        row, _ = driver._pick(args, "click")
                        if (
                            row is None
                            or row.name not in (*names, "Apply")
                            or row.role not in ("RadioButton", "Button")
                        ):
                            raise ToolFailed("Choose one of the practice controls.")
                    return adapted.prepare(args)

                def run(a: dict[str, Any]) -> str:
                    return adapted.run(prepare(a))

                return replace(
                    adapted,
                    prepare=prepare,
                    run=run,
                    deferred=False,
                    spec=replace(
                        adapted.spec,
                        input_schema={
                            "type": "object",
                            "properties": props,
                            "additionalProperties": False,
                        },
                    ),
                )

            check_owner()
            manager.start([], [replace(driver.server(), adapt=adapt)])
            if {t.name for t in manager.tools} != {READ, CLICK}:
                raise RuntimeError(f"Practice driver unavailable: {manager.status}")

            def grade() -> bool:
                return events.exists() and events.read_text().splitlines() == [goal]

            yield Exercise(
                f"Select {goal} in the practice desk and apply it exactly once.",
                tuple(manager.tools),
                grade,
            )
        finally:
            manager.stop()
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=5)
