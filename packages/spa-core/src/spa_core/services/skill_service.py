"""Skill management service (ADR-0032): user-only create, edit, delete, import, enable, and
trust (ADR-0079).

Trust belongs to a skill's exact files. SPA keeps the digest the user trusted in settings; a
change made here carries it over, any other change ends it, and an import never brings any.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from spa_core.agent.skills import listed_skills
from spa_core.config import Settings
from spa_core.storage.audit import AuditLog
from spa_core.storage.skills import Skill, SkillError, SkillStore, imported, trusted
from spa_core.tools.builtin.skills import translate_tools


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
        known_tools: Callable[[], set[str]] = set,
    ) -> None:
        self._known_tools = known_tools
        self._store = store
        self._get_settings = get_settings
        self._apply_settings = apply_settings
        self._settings_lock = settings_lock
        self._audit = audit
        self._emit = emit

    def list(self) -> dict[str, Any]:
        return {"skills": self._described(self._store.list())}

    def get(self, name: str) -> dict[str, Any]:
        skills = self._store.list()
        for skill, row in zip(skills, self._described(skills), strict=True):
            if skill.name == name:
                return {**row, "text": skill.text}
        raise SkillError(f"there is no skill named '{name[:70]}'")

    def _described(self, skills: list[Skill]) -> list[dict[str, Any]]:
        """Each skill as the companion shows it: whether it is trusted, whether the model reads
        its description in the list, and if not, why."""
        settings = self._get_settings()
        on, marks = set(settings.enabled_skills), settings.skills_trusted
        shown = {name for name, _ in listed_skills(skills, on, marks)[0]}
        known = self._known_tools()
        out = []
        for skill in skills:
            is_trusted = trusted(skill, marks)
            why = (
                "off"
                if skill.name not in on
                else "too_many"
                if skill.name not in shown
                else ""
                if is_trusted
                else "not_trusted"
            )
            out.append(
                {
                    **skill.describe(),
                    "enabled": skill.name in on,
                    "unknown_tools": translate_tools(skill.allowed_tools, known)[1],
                    "trusted": is_trusted,
                    "listed": not why,
                    "not_listed": why,
                }
            )
        return out

    def save(self, text: str, old_name: str | None) -> dict[str, Any]:
        old_name = old_name or None
        with self._settings_lock:
            marks = dict(self._get_settings().skills_trusted)
            # Judged before anything is written: what was trusted then stays trusted.
            before = self._store.get(old_name) if old_name else None
            theirs = before is not None and imported(before, marks)
            was_trusted = before is not None and trusted(before, marks)
            skill = self._store.save(text, old_name)
            marks.pop(old_name or skill.name, None)
            marks.pop(skill.name, None)
            if theirs:
                marks[skill.name] = skill.digest if was_trusted else ""
            enabled = self._get_settings().enabled_skills
            on = [n for n in enabled if n != old_name]
            was_on = not old_name or old_name in enabled
            self._audit.write("skill_saved", skill=skill.name, renamed_from=old_name, by="user")
            self._apply(enabled=[*on, skill.name] if was_on else on, marks=marks)
        return self.get(skill.name)

    def delete(self, name: str) -> None:
        with self._settings_lock:
            self._store.delete(name)
            self._audit.write("skill_deleted", skill=name, by="user")
            s = self._get_settings()
            self._apply(
                enabled=[n for n in s.enabled_skills if n != name],
                marks={n: d for n, d in s.skills_trusted.items() if n != name},
            )

    def import_path(self, path: str) -> dict[str, Any]:
        with self._settings_lock:
            skill: Skill = self._store.import_path(Path(path.strip().strip('"')))
            self._audit.write("skill_imported", skill=skill.name, files=len(skill.files), by="user")
            # An import never brings trust, not even the trust an earlier skill of its name had.
            self._apply(marks={**self._get_settings().skills_trusted, skill.name: ""})
        return self.get(skill.name)  # imported skills start off

    def trust(self, name: str, digest: str, on: bool) -> dict[str, Any]:
        """The user trusts (or stops trusting) the files they were shown: ``digest`` says
        which. Their own skills need no trust."""
        with self._settings_lock:
            skill = self._store.get(name)
            if skill is None:
                raise SkillError(f"there is no skill named '{name[:70]}'")
            if not digest or digest != skill.digest:
                raise SkillError("The skill's files changed since you looked at them. Look again.")
            marks = self._get_settings().skills_trusted
            if imported(skill, marks):
                self._audit.write(
                    "skill_trusted" if on else "skill_distrusted", skill=name, by="user"
                )
                self._apply(marks={**marks, name: digest if on else ""})
        return self.get(name)

    def set_enabled(self, name: str, on: bool) -> dict[str, Any]:
        if self._store.get(name) is None:
            raise SkillError(f"there is no skill named '{name[:70]}'")
        with self._settings_lock:
            rest = [n for n in self._get_settings().enabled_skills if n != name]
            self._audit.write(
                "skill_turned_on" if on else "skill_turned_off", skill=name, by="user"
            )
            self._apply(enabled=[*rest, name] if on else rest)
        return {"enabled_skills": list(self._get_settings().enabled_skills)}

    def _apply(
        self, *, enabled: list[str] | None = None, marks: dict[str, str] | None = None
    ) -> None:
        with self._settings_lock:
            data = self._get_settings().to_dict()
            if enabled is not None:
                data["enabled_skills"] = enabled
            if marks is not None:
                data["skills_trusted"] = marks
            self._apply_settings(Settings.from_dict(data))
        self._emit("skills.changed", {})
