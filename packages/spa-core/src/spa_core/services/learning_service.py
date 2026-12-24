"""User-controlled learning service: drafts, suggestions, episodes, rollback (ADR-0047, 0048)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from spa_core.agent.learning import LearningCoordinator
from spa_core.config import Settings
from spa_core.services.skill_service import SkillService
from spa_core.storage.audit import AuditLog
from spa_core.storage.memory import Memory
from spa_core.storage.skill_drafts import SkillDraftStore
from spa_core.storage.skills import SkillError, SkillStore


class LearningService:
    """Handles user approval/dismissal of skill drafts and memory suggestions, plus rollback."""

    def __init__(
        self,
        *,
        memory: Memory,
        skills: SkillStore,
        drafts: SkillDraftStore,
        skill_service: SkillService,
        coordinator: LearningCoordinator,
        get_settings: Callable[[], Settings],
        audit: AuditLog,
        emit: Callable[[str, dict[str, Any]], None],
    ) -> None:
        self._memory = memory
        self._skills = skills
        self._drafts = drafts
        self._skill_service = skill_service
        self._coordinator = coordinator
        self._get_settings = get_settings
        self._audit = audit
        self._emit = emit

    def status(self) -> dict[str, Any]:
        s = self._get_settings()
        return {
            "learning_mode": s.learning_mode,
            "memory_paused": s.memory_paused,
            "episodes": len(self._memory.episodes.list(active_only=True)),
            "pending_suggestions": len(self._memory.suggestions.list()),
            "pending_drafts": len(self._drafts.list_drafts()),
        }

    # ---- episodes ---------------------------------------------------------------------------
    def list_episodes(self) -> dict[str, Any]:
        return {"episodes": self._memory.episodes.list()}

    def delete_episode(self, episode_id: int) -> dict[str, Any]:
        deleted = self._memory.episodes.delete(episode_id)
        if deleted:
            self._audit.write("learning_episode_deleted", episode_id=episode_id, by="user")
            self._emit("learning.changed", {})
        return {"deleted": deleted}

    # ---- staged memory / error-fix suggestions ----------------------------------------------
    def list_suggestions(self) -> dict[str, Any]:
        return {"suggestions": self._memory.suggestions.list()}

    def approve_suggestion(self, suggestion_id: str) -> dict[str, Any]:
        item = self._memory.suggestions.get(suggestion_id)
        if item is None:
            raise ValueError("That suggestion is no longer pending.")
        payload = item["payload"]
        kind = item["kind"]
        if kind == "error_fix":
            saved_id = self._memory.episodes.save_error_fix(
                tool=str(payload.get("tool", "")),
                error_signature=str(payload.get("error_signature", "")),
                task_summary=str(payload.get("symptom", "")),
                lesson=str(payload.get("fix", "")),
                source="approved",
            )
        elif kind == "task_lesson":
            saved_id = self._memory.episodes.save_lesson(
                task_summary=str(payload.get("task_summary", "")),
                lesson=str(payload.get("lesson", "")),
                tool=str(payload.get("tool", "")),
                source="approved",
            )
        elif kind == "memory_patch":
            raw_tid = payload.get("target_id")
            tid = int(raw_tid) if isinstance(raw_tid, int) else None
            saved_id = self._memory.patch_fact(
                str(payload.get("op", "add")),
                str(payload.get("text", "")),
                target_id=tid,
                category=str(payload.get("category", "fact")),
                source="you",
            )
        else:
            raise ValueError(f"Unsupported suggestion kind: {kind}")
        self._memory.suggestions.delete(suggestion_id)
        self._audit.write(
            "learning_suggestion_approved",
            suggestion_id=suggestion_id,
            suggestion_kind=kind,
            saved_id=saved_id,
            by="user",
        )
        self._emit("learning.suggestion_resolved", {"id": suggestion_id, "decision": "approved"})
        self._emit("learning.changed", {})
        return {"approved": True, "kind": kind, "saved_id": saved_id}

    def dismiss_suggestion(self, suggestion_id: str) -> dict[str, Any]:
        deleted = self._memory.suggestions.delete(suggestion_id)
        if deleted:
            self._audit.write(
                "learning_suggestion_dismissed", suggestion_id=suggestion_id, by="user"
            )
            self._emit(
                "learning.suggestion_resolved", {"id": suggestion_id, "decision": "dismissed"}
            )
            self._emit("learning.changed", {})
        return {"dismissed": deleted}

    # ---- quarantined skill drafts & patch rollback (ADR-0048) -------------------------------
    def list_drafts(self) -> dict[str, Any]:
        return {"drafts": [d.to_dict() for d in self._drafts.list_drafts()]}

    def approve_draft(self, draft_id: str, *, enable: bool = True) -> dict[str, Any]:
        draft = self._drafts.get_draft(draft_id)
        if draft is None:
            raise SkillError("That skill draft is no longer pending.")
        old_name: str | None = None
        if draft.kind == "patch":
            existing = self._skills.get(draft.name)
            if existing is None:
                raise SkillError(f"Skill '{draft.name}' no longer exists.")
            self._drafts.snapshot(draft.name, existing.text)
            old_name = draft.name
        saved = self._skill_service.save(draft.text, old_name)
        if not enable and draft.kind == "new":
            self._skill_service.set_enabled(draft.name, False)
            saved = self._skill_service.get(draft.name)
        self._drafts.delete_draft(draft_id)
        self._audit.write(
            "skill_draft_approved",
            draft_id=draft_id,
            skill=draft.name,
            draft_kind=draft.kind,
            tainted=draft.tainted,
            by="user",
        )
        self._emit("learning.draft_resolved", {"id": draft_id, "decision": "approved"})
        self._emit("learning.changed", {})
        return {"approved": True, "skill": saved}

    def dismiss_draft(self, draft_id: str) -> dict[str, Any]:
        deleted = self._drafts.delete_draft(draft_id)
        if deleted:
            self._audit.write("skill_draft_dismissed", draft_id=draft_id, by="user")
            self._emit("learning.draft_resolved", {"id": draft_id, "decision": "dismissed"})
            self._emit("learning.changed", {})
        return {"dismissed": deleted}

    def skill_history(self, name: str | None = None) -> dict[str, Any]:
        """One skill's kept versions, or without a name how many each skill has."""
        if name is None:
            return {"histories": self._drafts.history_counts()}
        return {"history": self._drafts.list_history(name)}

    def revert_skill(self, name: str, version: str | None = None) -> dict[str, Any]:
        found = self._drafts.read_history(name, version)
        if found is None:
            raise SkillError(f"No saved previous version for skill '{name}'.")
        ver, previous_text = found
        current = self._skills.get(name)
        if current is None:
            raise SkillError(f"There is no skill named '{name}'.")
        saved = self._skill_service.save(previous_text, name)
        self._audit.write("skill_reverted", skill=name, version=ver, by="user")
        self._emit("learning.changed", {})
        return {"reverted": True, "version": ver, "skill": saved}

    def skill_stats(self) -> dict[str, Any]:
        return {"stats": self._memory.skill_stats.all()}

    def save_task_as_skill(self, task_id: str | None = None) -> dict[str, Any]:
        draft = self._coordinator.save_task_as_skill(task_id)
        return {"draft": draft.to_dict()}
