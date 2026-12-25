"""JSON-RPC handlers for the self-improvement learning loop (ADR-0046, ADR-0047, ADR-0048)."""

from __future__ import annotations

from typing import Any, Protocol

from spa_core.api.routers.common import checked
from spa_core.api.server import EventServer


class LearningApi(Protocol):
    def learning_status(self) -> dict[str, Any]: ...
    def learning_episodes(self) -> dict[str, Any]: ...
    def learning_delete_episode(self, episode_id: int) -> dict[str, Any]: ...
    def learning_suggestions(self) -> dict[str, Any]: ...
    def learning_approve_suggestion(self, suggestion_id: str) -> dict[str, Any]: ...
    def learning_dismiss_suggestion(self, suggestion_id: str) -> dict[str, Any]: ...
    def learning_drafts(self) -> dict[str, Any]: ...
    def learning_approve_draft(self, draft_id: str, enable: bool = True) -> dict[str, Any]: ...
    def learning_dismiss_draft(self, draft_id: str) -> dict[str, Any]: ...
    def learning_skill_history(self, name: str | None = None) -> dict[str, Any]: ...
    def learning_revert_skill(self, name: str, version: str | None = None) -> dict[str, Any]: ...
    def learning_skill_stats(self) -> dict[str, Any]: ...
    def learning_save_task_as_skill(self, task_id: str | None = None) -> dict[str, Any]: ...


def register(server: EventServer, app: LearningApi) -> None:
    h = server.handle
    h("learning.status", lambda p: app.learning_status())
    h("learning.episodes", lambda p: app.learning_episodes())
    h("learning.delete_episode", lambda p: app.learning_delete_episode(int(p["id"])))
    h("learning.suggestions", lambda p: app.learning_suggestions())
    h(
        "learning.approve_suggestion",
        lambda p: checked(lambda: app.learning_approve_suggestion(str(p["id"]))),
    )
    h("learning.dismiss_suggestion", lambda p: app.learning_dismiss_suggestion(str(p["id"])))
    h("learning.drafts", lambda p: app.learning_drafts())
    h(
        "learning.approve_draft",
        lambda p: checked(
            lambda: app.learning_approve_draft(str(p["id"]), p.get("enable", True) is not False)
        ),
    )
    h("learning.dismiss_draft", lambda p: app.learning_dismiss_draft(str(p["id"])))
    h(
        "learning.skill_history",
        lambda p: app.learning_skill_history(None if p.get("name") is None else str(p["name"])),
    )
    h(
        "learning.revert_skill",
        lambda p: checked(
            lambda: app.learning_revert_skill(
                str(p["name"]), str(p["version"]) if p.get("version") else None
            )
        ),
    )
    h("learning.skill_stats", lambda p: app.learning_skill_stats())
    h(
        "learning.save_task_as_skill",
        lambda p: checked(
            lambda: app.learning_save_task_as_skill(str(p["task_id"]) if p.get("task_id") else None)
        ),
    )
