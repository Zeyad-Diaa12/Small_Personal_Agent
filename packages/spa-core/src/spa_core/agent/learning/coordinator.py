"""Preemptable post-task learning coordinator with taint firewall (ADR-0047, ADR-0048)."""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Callable
from typing import Any

from spa_model import ModelBackend

from spa_core.agent.learning.distiller import prepare_skill_draft
from spa_core.agent.learning.gate import should_reflect
from spa_core.agent.learning.reflector import ReflectionResult, reflect
from spa_core.agent.learning.trace import TaskTrace, build_trace
from spa_core.agent.recovery import RecoveryAdvisor
from spa_core.agent.state import TaskRun
from spa_core.config import Settings
from spa_core.storage.audit import AuditLog
from spa_core.storage.memory import Memory, MemoryRefused
from spa_core.storage.skill_drafts import SkillDraft, SkillDraftStore
from spa_core.storage.skills import SkillError, SkillStore

MAX_RECENT_TRACES = 10


class LearningCoordinator:
    """Runs deterministic telemetry immediately and schedules preemptable async reflection."""

    def __init__(
        self,
        *,
        settings: Callable[[], Settings],
        backend: Callable[[], ModelBackend | None],
        memory: Memory,
        skills: SkillStore,
        drafts: SkillDraftStore,
        known_tools: Callable[[], set[str]],
        mask_secrets: Callable[[str], str],
        audit: AuditLog,
        emit: Callable[[str, dict[str, Any]], None],
    ) -> None:
        self._settings = settings
        self._backend = backend
        self._memory = memory
        self._skills = skills
        self._drafts = drafts
        self._known_tools = known_tools
        self._mask_secrets = mask_secrets
        self._audit = audit
        self._emit = emit
        self._advisor = RecoveryAdvisor(memory)

        self._lock = threading.Lock()
        self._preempt = threading.Event()
        self._worker: threading.Thread | None = None
        self._recent: OrderedDict[str, TaskTrace] = OrderedDict()

    def preempt(self) -> None:
        """Signal any running background reflection to yield to a new user task."""
        self._preempt.set()

    def wait_idle(self, timeout: float = 5.0) -> None:
        """Wait for the current background reflection worker to finish (for shutdown/tests)."""
        with self._lock:
            worker = self._worker
        if worker is not None and worker.is_alive():
            worker.join(timeout=timeout)

    def recent_trace(self, task_id: str | None = None) -> TaskTrace | None:
        """Return a recent completed trace by id, or the most recent one when omitted."""
        with self._lock:
            if not self._recent:
                return None
            if task_id and task_id in self._recent:
                return self._recent[task_id]
            return next(reversed(self._recent.values()))

    def on_task_finished(self, run: TaskRun) -> None:
        """Handle deterministic post-task telemetry and schedule reflection when gated in."""
        # 1. Deterministic 0-token updates: past-fix outcome decay & per-skill quality stats.
        if run.applied_fixes:
            self._advisor.record_outcome(run.applied_fixes, succeeded=run.completed)
        if run.skills_used:
            failed = [s for s in run.steps if not s.ok]
            last_err = failed[-1].error_preview if failed else ""
            skill_ok = run.completed and not failed
            for name in run.skills_used:
                self._memory.skill_stats.record(name, succeeded=skill_ok, error=last_err)

        trace = build_trace(run, mask_fn=self._mask_secrets)
        if trace.completed and trace.steps:
            with self._lock:
                self._recent[trace.task_id] = trace
                while len(self._recent) > MAX_RECENT_TRACES:
                    self._recent.popitem(last=False)

        # 2. 0-token gatekeeper: trivial chats exit immediately with zero overhead.
        settings = self._settings()
        decision = should_reflect(trace, settings)
        if not decision.run:
            return
        if self._backend() is None:
            return

        # 3. Single preemptable background slot (never delays task.completed).
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                return
            self._preempt.clear()
            self._worker = threading.Thread(
                target=self._run_background,
                args=(trace, decision.reasons),
                daemon=True,
                name="spa-learning-reflect",
            )
            self._worker.start()

    def process_trace(
        self,
        trace: TaskTrace,
        reasons: tuple[str, ...],
        *,
        focus_skill_only: bool = False,
    ) -> dict[str, Any]:
        """Run one reflection + taint-firewall pass synchronously (used by worker & tests)."""
        settings = self._settings()
        if not focus_skill_only and (settings.memory_paused or settings.learning_mode == "off"):
            return {"skipped": True, "reason": "disabled"}
        backend = self._backend()
        if backend is None:
            return {"skipped": True, "reason": "no_backend"}

        existing = self._memory.search(trace.instruction, limit=3) if not focus_skill_only else []
        try:
            result = reflect(
                backend,
                trace,
                existing_facts=existing,
                reasons=reasons,
                focus_skill_only=focus_skill_only,
            )
        except Exception as exc:
            self._audit.write("reflection_skipped", task_id=trace.task_id, error=str(exc))
            return {"skipped": True, "reason": "error"}

        if self._preempt.is_set() and not focus_skill_only:
            self._audit.write("reflection_preempted", task_id=trace.task_id)
            return {"skipped": True, "reason": "preempted"}

        if not result.valid or result.empty:
            self._audit.write("reflection_skipped", task_id=trace.task_id, valid=result.valid)
            return {"skipped": True, "reason": "empty_or_invalid"}

        return self._apply_result(result, trace, settings)

    def save_task_as_skill(self, task_id: str | None = None) -> SkillDraft:
        """Manually distill a recent completed task into a quarantined skill draft (ADR-0048)."""
        trace = self.recent_trace(task_id)
        if trace is None:
            raise SkillError("No recent completed multi-step task to save as a skill.")
        outcome = self.process_trace(trace, ("explicit_save",), focus_skill_only=True)
        draft = outcome.get("draft")
        if isinstance(draft, SkillDraft):
            return draft
        raise SkillError(
            "Could not draft a valid skill from that task. Try writing one in Settings > Skills."
        )

    # ---- internals --------------------------------------------------------------------------
    def _run_background(self, trace: TaskTrace, reasons: tuple[str, ...]) -> None:
        self.process_trace(trace, reasons)

    def _apply_result(
        self,
        result: ReflectionResult,
        trace: TaskTrace,
        settings: Settings,
    ) -> dict[str, Any]:
        """Enforce taint firewall (ADR-0047) and skill quarantine (ADR-0048)."""
        auto_save = (not trace.tainted) and settings.learning_mode == "auto"
        summary: dict[str, Any] = {
            "auto_saved_fixes": 0,
            "auto_saved_facts": 0,
            "staged_suggestions": 0,
            "draft": None,
        }

        # 1. Error fix
        if result.error_fix is not None:
            ef = result.error_fix
            if auto_save:
                try:
                    ep_id = self._memory.episodes.save_error_fix(
                        tool=ef.tool,
                        error_signature=ef.error_signature,
                        task_summary=ef.symptom,
                        lesson=ef.fix,
                    )
                    summary["auto_saved_fixes"] += 1
                    self._audit.write(
                        "learning_episode_saved",
                        task_id=trace.task_id,
                        episode_id=ep_id,
                        tool=ef.tool,
                    )
                except MemoryRefused:
                    pass
            else:
                staged = self._memory.suggestions.add(
                    kind="error_fix",
                    summary=f"Fix for {ef.tool}: {ef.fix}",
                    payload={
                        "tool": ef.tool,
                        "error_signature": ef.error_signature,
                        "symptom": ef.symptom,
                        "fix": ef.fix,
                    },
                    tainted=trace.tainted,
                )
                summary["staged_suggestions"] += 1
                self._audit.write(
                    "learning_suggestion_staged",
                    task_id=trace.task_id,
                    suggestion_id=staged["id"],
                    suggestion_kind="error_fix",
                    tainted=trace.tainted,
                )
                self._emit("learning.suggestion", staged)

        # 2. Memory patches
        for patch in result.memory_patches:
            if auto_save:
                try:
                    note_id = self._memory.patch_fact(
                        patch.op,
                        patch.text,
                        target_id=patch.target_id,
                        category=patch.category,
                        source="learned",
                    )
                    summary["auto_saved_facts"] += 1
                    self._audit.write(
                        "learning_memory_patched",
                        task_id=trace.task_id,
                        note_id=note_id,
                        op=patch.op,
                        category=patch.category,
                    )
                except MemoryRefused:
                    pass
            else:
                staged = self._memory.suggestions.add(
                    kind="memory_patch",
                    summary=patch.text,
                    payload={
                        "op": patch.op,
                        "target_id": patch.target_id,
                        "category": patch.category,
                        "text": patch.text,
                    },
                    tainted=trace.tainted,
                )
                summary["staged_suggestions"] += 1
                self._audit.write(
                    "learning_suggestion_staged",
                    task_id=trace.task_id,
                    suggestion_id=staged["id"],
                    suggestion_kind="memory_patch",
                    tainted=trace.tainted,
                )
                self._emit("learning.suggestion", staged)

        # 3. Skill draft or patch — ALWAYS quarantined in skills/_drafts/ (ADR-0048)
        if result.skill_action is not None:
            try:
                prepared = prepare_skill_draft(
                    result.skill_action,
                    store=self._skills,
                    known_tools=self._known_tools(),
                )
                draft = self._drafts.save_draft(
                    kind=prepared.kind,
                    name=prepared.name,
                    description=prepared.description,
                    reason=prepared.reason,
                    text=prepared.text,
                    diff=prepared.diff,
                    tainted=trace.tainted,
                    warnings=list(prepared.warnings),
                    source_task_id=trace.task_id,
                )
                summary["draft"] = draft
                self._audit.write(
                    "skill_draft_proposed",
                    task_id=trace.task_id,
                    draft_id=draft.id,
                    skill=draft.name,
                    draft_kind=draft.kind,
                    tainted=draft.tainted,
                )
                self._emit("learning.draft_proposed", draft.to_dict())
            except SkillError as exc:
                self._audit.write(
                    "skill_draft_rejected",
                    task_id=trace.task_id,
                    reason=str(exc),
                )

        return summary
