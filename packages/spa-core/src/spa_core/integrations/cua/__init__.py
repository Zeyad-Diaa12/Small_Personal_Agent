"""Computer use through cua-driver (ADR-0026, ADR-0029, ADR-0039; implements ADR-0017)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from spa_core.integrations.cua.constants import (
    ARG_DOCS as ARG_DOCS,
)
from spa_core.integrations.cua.constants import (
    CALL_SECONDS as CALL_SECONDS,
)
from spa_core.integrations.cua.constants import (
    MAX_DEPTH as MAX_DEPTH,
)
from spa_core.integrations.cua.constants import (
    MAX_ELEMENTS as MAX_ELEMENTS,
)
from spa_core.integrations.cua.constants import (
    MAX_IMAGE_SIDE as MAX_IMAGE_SIDE,
)
from spa_core.integrations.cua.constants import (
    MAX_RESULT_CHARS as MAX_RESULT_CHARS,
)
from spa_core.integrations.cua.constants import (
    PRIVATE_ENV as PRIVATE_ENV,
)
from spa_core.integrations.cua.constants import (
    SERVER as SERVER,
)
from spa_core.integrations.cua.constants import (
    CuaUnavailable as CuaUnavailable,
)
from spa_core.integrations.cua.driver import CuaDriver as CuaDriver
from spa_core.integrations.cua.predicates import sends as _sends
from spa_core.integrations.cua.predicates import sends_to as _sends_to
from spa_core.integrations.cua.schema import clip as clip
from spa_core.integrations.cua.schema import prepare as prepare
from spa_core.integrations.cua.schema import slim_schema as slim_schema

__all__ = [
    "ARG_DOCS",
    "CALL_SECONDS",
    "MAX_DEPTH",
    "MAX_ELEMENTS",
    "MAX_IMAGE_SIDE",
    "MAX_RESULT_CHARS",
    "PRIVATE_ENV",
    "SERVER",
    "CuaDriver",
    "CuaUnavailable",
    "_sends",
    "_sends_to",
    "bundled_driver",
    "clip",
    "find_driver",
    "prepare",
    "slim_schema",
    "status",
]


def _default_paths() -> list[Path]:
    local = os.environ.get("LOCALAPPDATA")
    return [Path(local) / "Programs/Cua/cua-driver/bin/cua-driver.exe"] if local else []


def bundled_driver() -> Path | None:
    """The cua-driver the installer brought (ADR-0039), as the desktop app names it."""
    named = os.environ.get("SPA_BUNDLED_CUA_DRIVER", "")
    return Path(named) if named else None


def find_driver() -> Path | None:
    """The installer's own cua-driver (ADR-0039), else the one the user installed, or None."""
    bundled = bundled_driver()
    if bundled is not None and bundled.is_file():
        return bundled
    found = shutil.which("cua-driver")
    if found:
        return Path(found)
    return next((p for p in _default_paths() if p.is_file()), None)


def status() -> dict[str, Any]:
    """What the settings screen shows about computer use."""
    exe = find_driver()
    if exe is None:
        return {"installed": False}
    d = CuaDriver(exe)
    bundled = exe == bundled_driver()
    try:
        return {
            "installed": True,
            "bundled": bundled,
            "path": str(exe),
            "version": d.version(),
            "telemetry": d.telemetry(),
        }
    except (OSError, subprocess.SubprocessError) as exc:
        return {"installed": True, "bundled": bundled, "path": str(exe), "error": str(exc)[:200]}
