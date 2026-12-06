"""Skill management service (ADR-0032): user-only create, edit, delete, import, enable."""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from spa_core.config import Settings
from spa_core.storage.audit import AuditLog
from spa_core.storage.skills import Skill, SkillError, SkillStore


class SkillService:
    """Handles user skill operations and keeps ``enabled_skills`` in settings in sync."""

    def __init__(
        self,
        store: SkillStore,
        *,
        get_settings: Callable[[], Settings],
        apply_settings: Callable[[Settings], None],
        settings_lock: threading.RLock,
        audit: AuditLog,
        emit: Callable[[str, dict[str, Any]], None],
    ) -> None:
        self._store = store
        self._get_settings = get_settings
        self._apply_settings = apply_settings
        self._settings_lock = settings_lock
        self._audit = audit
        self._emit = emit

    def list(self) -> dict[str, Any]:
        on = set(self._get_settings().enabled_skills)
        return {"skills": [{**k.describe(), "enabled": k.name in on} for k in self._store.list()]}

    def get(self, name: str) -> dict[str, Any]:
        skill = self._store.get(name)
        if skill is None:
            raise SkillError(f"there is no skill named '{name[:70]}'")
        return {
            **skill.describe(),
            "text": skill.text,
            "enabled": name in self._get_settings().enabled_skills,
        }

    def save(self, text: str, old_name: str | None) -> dict[str, Any]:
        skill = self._store.save(text, old_name or None)
        enabled = self._get_settings().enabled_skills
        on = [n for n in enabled if n != old_name]
        was_on = not old_name or old_name in enabled
        self._audit.write("skill_saved", skill=skill.name, renamed_from=old_name, by="user")
        self._set_enabled_list([*on, skill.name] if was_on else on)
        return self.get(skill.name)

    def delete(self, name: str) -> None:
        self._store.delete(name)
        self._audit.write("skill_deleted", skill=name, by="user")
        self._set_enabled_list([n for n in self._get_settings().enabled_skills if n != name])

    def import_path(self, path: str) -> dict[str, Any]:
        skill: Skill = self._store.import_path(Path(path.strip().strip('"')))
        self._audit.write("skill_imported", skill=skill.name, files=len(skill.files), by="user")
        self._emit("skills.changed", {})
        return self.get(skill.name)  # imported skills start off

    def set_enabled(self, name: str, on: bool) -> dict[str, Any]:
        if self._store.get(name) is None:
            raise SkillError(f"there is no skill named '{name[:70]}'")
        rest = [n for n in self._get_settings().enabled_skills if n != name]
        self._audit.write("skill_turned_on" if on else "skill_turned_off", skill=name, by="user")
        self._set_enabled_list([*rest, name] if on else rest)
        return {"enabled_skills": list(self._get_settings().enabled_skills)}

    def _set_enabled_list(self, names: list[str]) -> None:
        with self._settings_lock:
            data = {**self._get_settings().to_dict(), "enabled_skills": names}
            self._apply_settings(Settings.from_dict(data))
        self._emit("skills.changed", {})
