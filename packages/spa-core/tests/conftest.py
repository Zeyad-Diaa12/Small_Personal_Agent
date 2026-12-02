"""Shared fixtures for the spa-core tests."""

from __future__ import annotations

import functools
import time
from pathlib import Path
from typing import Any

import pytest
from spa_core.agent import Agent
from spa_core.config import Settings
from spa_core.policy import Grants, decide
from spa_core.storage.audit import AuditLog
from spa_core.storage.memory import Memory
from spa_core.tools import builtin_tools
from spa_model import ScriptedBackend


@pytest.fixture
def memory(tmp_path: Path) -> Memory:
    return Memory(tmp_path / "memory.db")


@pytest.fixture
def tools(memory: Memory):
    return {t.name: t for t in builtin_tools(memory, lambda: [])}


def _decide(tool, args, allowed=(), grants=None, overrides=None, **mode):
    """``mode`` passes ``mode``, ``tainted`` and ``trusted_sources`` through (ADR-0027)."""
    return decide(
        tool, args, allowed_folders=list(allowed), overrides=overrides or {},
        grants=grants or Grants(), forbidden=[Path("/sys-protected")], **mode,
    )  # fmt: skip


class Harness:
    def __init__(self, tmp_path: Path, script: Any, extra: Any = (), skills: Any = None) -> None:
        """``script``: model replies in order, or a function of (messages, tools).
        ``extra``: more tools next to the built-in ones; ``skills``: a ``SkillBook``."""
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.settings = Settings(allowed_folders=[str(tmp_path / "ok")])
        self.memory = Memory(tmp_path / "m.db")
        self.audit = AuditLog(tmp_path / "audit.jsonl")
        self.agent = Agent(
            settings=lambda: self.settings,
            backend=lambda: ScriptedBackend(script),
            tools=lambda: [*builtin_tools(self.memory, lambda: []), *extra],
            audit=self.audit,
            memory=self.memory,
            emit=lambda m, p: self.events.append((m, p)),
            save_always=self.settings.always_allow.append,
            skills=skills,
        )

    def wait_for(self, method: str, timeout: float = 5.0) -> dict[str, Any]:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            for m, p in self.events:
                if m == method:
                    return p
            time.sleep(0.01)
        failed = [p.get("error") for m, p in self.events if m == "task.failed"]
        raise AssertionError(f"no {method}; got {[m for m, _ in self.events]} {failed}")

    def methods(self) -> list[str]:
        return [m for m, _ in self.events]


@pytest.fixture
def check():
    """The policy check with test defaults: ``check(tool, args, allowed=..., grants=...)``."""
    return _decide


@pytest.fixture
def harness(tmp_path: Path):
    """An agent with scripted model replies: ``harness([ModelResponse...])``."""
    return functools.partial(Harness, tmp_path)
