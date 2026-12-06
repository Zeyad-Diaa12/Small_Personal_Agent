"""JSON-RPC handlers for saved facts, About you profile, and default apps (ADR-0036, ADR-0044)."""

from __future__ import annotations

from typing import Any, Protocol

from spa_core.api.routers.common import checked
from spa_core.api.server import EventServer
from spa_core.storage import Memory
from spa_core.storage.memory import BROWSERS, PROFILE, STARTER_TASKS


class MemoryApi(Protocol):
    memory: Memory


def profile_response(memory: Memory) -> dict[str, Any]:
    """The profile's fields with their labels and limits (ADR-0036 §1)."""
    values = memory.profile()
    return {
        "fields": [
            {
                "key": f.key,
                "label": f.label,
                "limit": f.limit,
                "agent": f.agent,
                "hint": f.hint,
                "choices": list(f.choices),
                "value": values[f.key],
            }
            for f in PROFILE
        ]
    }


def register(server: EventServer, app: MemoryApi) -> None:
    mem, h = app.memory, server.handle
    h("memory.list", lambda p: {"notes": mem.all()})
    h("memory.add", lambda p: checked(lambda: {"id": mem.remember(str(p["text"]), source="you")}))
    h(
        "memory.update",
        lambda p: checked(lambda: {"updated": mem.update(int(p["id"]), str(p["text"]))}),
    )
    h("memory.delete", lambda p: {"deleted": mem.delete(int(p["id"])) is not None})
    h("memory.undo", lambda p: {"undone": mem.undo(str(p["change_id"]))})
    h("memory.forget_everything", lambda p: mem.forget_everything() or {})
    h("profile.get", lambda p: profile_response(mem))
    h(
        "profile.set",
        lambda p: checked(
            lambda: {"value": mem.set_profile(str(p["key"]), str(p.get("value", "")))}
        ),
    )
    h(
        "defaults.list",
        lambda p: {
            "defaults": mem.defaults(),
            "starter": list(STARTER_TASKS),
            "browsers": BROWSERS,
        },
    )
    h(
        "defaults.set",
        lambda p: checked(
            lambda: mem.set_default(
                str(p["task"]),
                app=str(p.get("app") or ""),
                url=str(p.get("url") or ""),
                browser=str(p.get("browser") or ""),
            )
        ),
    )
    h("defaults.delete", lambda p: {"deleted": mem.delete_default(str(p["task"]))})
