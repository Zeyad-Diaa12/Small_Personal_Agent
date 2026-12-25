"""``connection.json``: how the companion finds and authenticates to the core (ADR-0013 §1)."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from spa_core.api.server import EventServer
from spa_core.config import replace_file


def write_connection(path: Path, port: int, server: EventServer) -> None:
    """Port and token for the companion, readable only by the current user."""
    data = {"port": port, "token": server.token, "session_id": server.session_id,
            "pid": os.getpid(), "schema": "spa.events/1"}  # fmt: skip
    tmp = path.with_suffix(".tmp")
    if sys.platform != "win32":
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
    else:  # files under %LOCALAPPDATA% inherit an ACL limited to the user
        tmp.write_text(json.dumps(data), encoding="utf-8")
    replace_file(tmp, path)
