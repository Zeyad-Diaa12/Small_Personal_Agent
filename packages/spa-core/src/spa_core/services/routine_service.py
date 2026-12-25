"""Approving proposed watches and saving routines (ADR-0060, ADR-0061). A watch reaches Act only
through a rehearsal that was reviewed."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from spa_core.agent.proactive import ProactiveRunner, routine_policy_hash, validate_routine
from spa_core.config import Settings
from spa_core.services.watch_service import WatchService
from spa_core.storage.audit import AuditLog
from spa_core.storage.skills import SkillStore
from spa_core.storage.watches import WatchStore, canonical_hash


class RoutineService:
    """The approvals and saves that need both the watches and the proactive runner."""

    def __init__(
        self,
        *,
        watches: WatchService,
        watch_store: WatchStore,
        proactive: ProactiveRunner,
        skills: SkillStore,
        get_settings: Callable[[], Settings],
        settings_lock: threading.RLock,
        audit: AuditLog,
    ) -> None:
        self._watches = watches
        self._watch_store = watch_store
        self._proactive = proactive
        self._skills = skills
        self._get_settings = get_settings
        self._settings_lock = settings_lock
        self._audit = audit

    def approve_proposal(self, params: dict[str, Any]) -> dict[str, Any]:
        """Approve a proposed watch, or raise a watch to Act after its rehearsal."""
        watch_id = params.get("watch_id")
        if not isinstance(watch_id, str) or not watch_id:
            raise ValueError("watch_id is required")
        if params.get("level") != "act":
            with self._settings_lock:
                watch = self._watches.get(watch_id)
                if watch["status"] != "proposed":
                    raise ValueError("That automation is no longer waiting for approval.")
                version = params.get("expected_version")
                if version is not None and (
                    type(version) is not int or version != watch["version"]
                ):
                    raise ValueError("This proposal changed. Review it again.")
                level = params.get("level", watch["level"])
                review = self._watch_store.review(watch_id)
                token = params.get("review_token", "")
                if (review or token) and token != canonical_hash(watch):
                    raise ValueError("This proposal changed. Review it again.")
                analysis = self._watch_store.analysis(watch_id)
                if analysis:
                    if params.get("allow_local_task") is not True or level != "notice":
                        raise ValueError("Review the local task and its wake permission.")
                    approved = self._watches.approve_analysis(
                        watch,
                        token,
                        lambda resolved: self._proactive.analysis_scope(resolved, analysis["spec"]),
                    )
                elif review and review["replaces"] and watch["kind"] != "mcp":
                    approved = self._watches.accept_edit(watch, level, token)
                elif watch["kind"] == "mcp":
                    approved = self._watches.approve_mcp_proposal(
                        watch, level, token, params.get("mcp_binding")
                    )
                else:
                    approved = self._watches.approve_proposal(
                        watch_id, level, expected_version=watch["version"]
                    )
                return {"approved": True, "watch": approved}
        with self._settings_lock:
            watch = self._watches.get(watch_id)
            if watch["status"] == "proposed":
                raise ValueError("Approve the watch at Notice or Suggest first.")
            confirm = params.get("confirm") is True
            rehearsal = self._routine_rehearsal(watch, stage=not confirm)
            if not confirm:
                return {"approved": False, "rehearsal": rehearsal}
            revision = params.get("revision")
            if type(revision) is not int or revision != watch["revision"]:
                raise ValueError("The watch changed since the rehearsal. Rehearse it again.")
            dry_run_hash = params.get("dry_run_hash")
            if dry_run_hash != rehearsal["dry_run_hash"]:
                raise ValueError("The dry run changed. Review the rehearsal again.")
            if not rehearsal["approvable"]:
                raise ValueError(". ".join(rehearsal["problems"]) or "The rehearsal failed.")
            approved = self._watches.approve_act(
                watch_id, revision=revision, dry_run_hash=dry_run_hash
            )
            return {"approved": True, "watch": approved, "rehearsal": rehearsal}

    def _routine_rehearsal(self, watch: dict[str, Any], *, stage: bool) -> dict[str, Any]:
        evidence, sample = self._watches.rehearsal_evidence(watch)
        rehearsal = self._proactive.rehearse_routine(
            watch,
            evidence,
            list(self._get_settings().allowed_folders),
            sample_source=sample,
        )
        if (
            stage
            and rehearsal["approvable"]
            and not self._watch_store.save_rehearsal(
                watch["id"],
                watch["revision"],
                rehearsal["dry_run_hash"],
                routine_policy_hash(self._get_settings()),
            )
        ):
            raise ValueError("The watch changed during its rehearsal. Rehearse it again.")
        return rehearsal

    def save_routine(
        self, watch_id: str, steps: Any, *, expected_version: int | None = None
    ) -> dict[str, Any]:
        with self._settings_lock:
            watch = self._watches.save_routine(watch_id, steps, expected_version=expected_version)
            return {"watch": watch, "rehearsal": self._routine_rehearsal(watch, stage=True)}

    def save_skill_as_routine(self, params: dict[str, Any]) -> dict[str, Any]:
        with self._settings_lock:
            skill_name = params.get("skill")
            if (
                not isinstance(skill_name, str)
                or skill_name not in self._get_settings().enabled_skills
                or self._skills.get(skill_name) is None
            ):
                raise ValueError("Choose an existing enabled skill.")
            target = params.get("target")
            if not isinstance(target, dict):
                raise ValueError("A routine needs a target object.")
            kind = params.get("kind", "folder" if "path" in target else "time")
            if kind not in ("folder", "time"):
                raise ValueError("A skill routine needs a folder or time trigger.")
            steps = validate_routine(params.get("steps"))
            watch = self._watches.create(
                {"name": params.get("name") or skill_name, "kind": kind, "target": target,
                 "level": "suggest", "predicate": {"routine": steps}}, status="proposed",
            )  # fmt: skip
            rehearsal = self._routine_rehearsal(watch, stage=True)
            self._audit.write("skill_saved_as_routine", skill=skill_name, watch_id=watch["id"])
            return {"watch": watch, "rehearsal": rehearsal}
