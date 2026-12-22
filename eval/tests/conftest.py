"""A tiny in-process OpenAI-compatible server for CLI tests (no model, no network)."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from spa_core.agent import Agent
from spa_core.agent.chats import ChatSession
from spa_core.agent.effort import EffortProfile
from spa_core.agent.state import TaskRun
from spa_core.config import Settings
from spa_core.storage.audit import AuditLog
from spa_core.storage.chats import ChatStore
from spa_core.storage.memory import Memory
from spa_core.tools.base import Tool
from spa_model import ModelBackend


class OfflineAgent:
    """The real agent with scratch persistence and a simulated user who rejects cards."""

    def __init__(
        self,
        path: Path,
        backend: ModelBackend,
        settings: Settings,
        tools: list[Tool],
        memory: Memory,
        store: ChatStore,
        profile: EffortProfile | None,
    ) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.runs: list[TaskRun] = []
        self.audit = AuditLog(path / "audit.jsonl")
        self.store = store
        self.chat = ChatSession(
            store,
            emit=lambda method, params: self.events.append((method, params)),
            load_history=lambda *saved: self.agent.load_history(*saved),
            busy=lambda: self.agent.busy,
            tainted=lambda: self.agent.tainted,
            private=lambda: self.agent.private,
            read_text=lambda: self.agent.read_text,
        )
        self.agent = Agent(
            settings=lambda: settings,
            backend=lambda: backend,
            tools=lambda: tools,
            audit=self.audit,
            memory=memory,
            emit=self._record,
            save_always=lambda key: None,
            on_history=self.chat.save_history,
            record_change=self.chat.record_change,
            on_task_finished=self.runs.append,
            effort_profile=lambda: profile,
        )

    def _record(self, method: str, params: dict[str, Any]) -> None:
        self.events.append((method, params))
        self.chat.record(method, params)
        if method == "approval.requested":
            self.agent.respond(params["approval_id"], "reject")

    def payloads(self, method: str) -> list[dict[str, Any]]:
        return [params for name, params in self.events if name == method]

    def submit(
        self,
        instruction: str,
        attachments: list[dict[str, Any]] | None = None,
        *,
        initiator: str = "user",
    ) -> TaskRun:
        self.agent.submit(instruction, attachments, initiator=initiator)
        thread = self.agent._thread
        assert thread is not None
        thread.join(timeout=5)
        if thread.is_alive():
            self.agent.cancel()
            thread.join(timeout=5)
            pytest.fail("Offline agent did not reach idle")
        assert not self.payloads("task.failed"), self.payloads("task.failed")
        assert self.payloads("task.completed"), self.events
        return self.runs[-1]


@pytest.fixture
def offline_agent(tmp_path: Path) -> Iterator[Any]:
    memory = Memory(tmp_path / "memory.db")
    store = ChatStore(tmp_path / "chats.db")

    def create(
        backend: ModelBackend,
        tools: list[Tool],
        *,
        settings: Settings | None = None,
        profile: EffortProfile | None = None,
    ) -> OfflineAgent:
        settings = settings or Settings(allowed_folders=[str(tmp_path)], approval_mode="auto")
        return OfflineAgent(tmp_path, backend, settings, tools, memory, store, profile)

    try:
        yield create
    finally:
        store._db.close()
        memory.close()


@pytest.fixture
def no_call_server() -> Iterator[str]:
    """Serves a model that always answers in text without calling tools."""

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            raw = json.dumps({"data": [{"id": "fake/model:1"}, {"id": "m"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self) -> None:
            self.rfile.read(int(self.headers.get("Content-Length", "0")))
            raw = json.dumps(
                {"choices": [{"finish_reason": "stop", "message": {"content": "I can't."}}]}
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/v1"
    finally:
        server.shutdown()
        server.server_close()
