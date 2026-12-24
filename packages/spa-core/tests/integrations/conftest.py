"""A free port for each test's sign-in return address, which is fixed, and a window manager that
exists only in the test."""

from __future__ import annotations

import socket

import pytest
from spa_core.integrations import mcp_oauth

from .fake_desktop import Desktop


@pytest.fixture(autouse=True)
def callback_port(monkeypatch: pytest.MonkeyPatch) -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = int(sock.getsockname()[1])
    monkeypatch.setattr(mcp_oauth, "CALLBACK_PORT", port)
    return port


@pytest.fixture
def desktop(monkeypatch: pytest.MonkeyPatch) -> Desktop:
    return Desktop(monkeypatch)
