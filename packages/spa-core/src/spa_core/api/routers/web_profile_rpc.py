"""JSON-RPC handlers for the agent profile (ADR-0077). What the user typed goes into the encrypted
file and back to the companion's page: never into the log, an event or an error text."""

from __future__ import annotations

from typing import Any, Protocol

from spa_core.api.routers.common import checked
from spa_core.api.server import EventServer
from spa_core.storage import AuditLog
from spa_core.storage.web_profile import WebProfileStore


class WebProfileApi(Protocol):
    web_profile: WebProfileStore
    audit: AuditLog


def shown(app: WebProfileApi) -> dict[str, Any]:
    store = app.web_profile
    now = store.get()
    return {
        "available": store.available,
        "reason": store.reason,
        "unreadable": store.unreadable,  # the page offers to clear it
        "details": now.details,
        "answers": now.answers,
        "revision": now.revision,
    }


def save(app: WebProfileApi, p: dict[str, Any]) -> dict[str, Any]:
    # A call without a revision was not looking at any: it gets the same answer as an old one.
    revision = p.get("revision")
    saved = app.web_profile.save(
        p.get("details"),  # type: ignore[arg-type] (the store checks what it is given)
        p.get("answers"),  # type: ignore[arg-type]
        revision=revision if isinstance(revision, str) else "",
    )
    app.audit.write(
        "web_profile_saved", by="user", details=sorted(saved.details), answers=len(saved.answers)
    )
    return shown(app)


def clear(app: WebProfileApi) -> dict[str, Any]:
    app.web_profile.clear()
    app.audit.write("web_profile_cleared", by="user")
    return shown(app)


def register(server: EventServer, app: WebProfileApi) -> None:
    server.handle("web_profile.get", lambda p: shown(app))
    server.handle("web_profile.save", lambda p: checked(lambda: save(app, p)))
    server.handle("web_profile.clear", lambda p: checked(lambda: clear(app)))
