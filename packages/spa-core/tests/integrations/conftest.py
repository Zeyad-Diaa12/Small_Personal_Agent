"""The sign-in return address is fixed, so each test gets a free port of its own for it."""

from __future__ import annotations

import socket

import pytest
from spa_core.integrations import mcp_oauth


@pytest.fixture(autouse=True)
def callback_port(monkeypatch: pytest.MonkeyPatch) -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = int(sock.getsockname()[1])
    monkeypatch.setattr(mcp_oauth, "CALLBACK_PORT", port)
    return port
