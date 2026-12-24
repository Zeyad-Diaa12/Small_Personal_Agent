"""Post-task learning coordinator that reflects while SPA is idle, with taint firewall
(ADR-0047, ADR-0048)."""

from __future__ import annotations

import os
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from spa_model import ModelBackend

from spa_core.agent.learning.distiller import prepare_skill_draft
from spa_core.agent.learning.gate import should_reflect, substantive_tools
from spa_core.agent.learning.reflector import ReflectionResult, reflect
from spa_core.agent.learning.trace import TaskTrace, build_trace
from spa_core.agent.recovery import RecoveryAdvisor
from spa_core.agent.skills import described
from spa_core.agent.state import TaskRun
from spa_core.config import Settings
from spa_core.runtime.lifecycle import P0_INTERACTIVE, P2_LEARNING, InferenceArbiter
from spa_core.shared.urls import is_loopback_url, redact
from spa_core.storage.audit import AuditLog
from spa_core.storage.memory import Memory, MemoryRefused
from spa_core.storage.skill_drafts import SkillDraft, SkillDraftStore
from spa_core.storage.skills import SkillError, SkillStore

MAX_RECENT_TRACES = 10
# Reflection starts only after SPA has been idle this long, so a quick follow-up message does
# not wait behind it (llama-server serves one request at a time).
IDLE_BEFORE_REFLECT_S = 20.0
# Minimum gap between non-urgent routine background reflections so SPA stays quiet and never
# spams notices on back-to-back everyday actions. Urgent signals (errors, corrections, skill
# friction, explicit saves) bypass this cooldown.
ROUTINE_COOLDOWN_S = 180.0
MAX_PENDING = 3  # older gated tasks are dropped first
ROUTINE_ARGS = {"list_files": "path", "file_info": "path", "read_file": "path", "fetch_url": "url"}
# A task that ends one of these ways says nothing about its skills: the user or the model stopped
# it, not what the skill says to do.
UNCOUNTED_ENDS = frozenset({"stopped", "asked", "auth_expired", "model"})
FAILED_ENDS = frozenset({"steps", "time", "error"})


def _counted(run: TaskRun) -> bool | None:
    """Whether the task counts for its skills (True), against them (False) or neither."""
    if run.end == "done" and not run.doubted:
        return True
    if run.end in FAILED_ENDS or (run.doubted and run.end not in UNCOUNTED_ENDS):
        return False
    return None


def _routine_target(tool: str, args_preview: str) -> str | None:
    arg = ROUTINE_ARGS.get(tool)
    if arg is None or not args_preview.startswith(f"{arg}="):
        return None
    value = args_preview[len(arg) + 1 :]
    # Step traces clip their argument values. Never propose a target reconstructed from a clip.
    if not value or len(value) >= 50 or ", " in value or "[REDACTED]" in value:
        return None
    if arg == "path":
        path = Path(value).expanduser()
        return os.path.normcase(os.path.normpath(path)) if path.is_absolute() else None
    url = urlsplit(value)
    if (
        url.scheme != "https" or not url.hostname or url.username is not None
        or redact(value) != value or is_loopback_url(value)
    ):  # fmt: skip
        return None
    return urlunsplit((url.scheme, url.netloc.lower(), url.path or "/", url.query, ""))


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
        idle_s: float = IDLE_BEFORE_REFLECT_S,
        routine_cooldown_s: float = ROUTINE_COOLDOWN_S,
        arbiter: InferenceArbiter | None = None,
        on_routine_candidate: Callable[[str, str], None] | None = None,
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
        self._arbiter = arbiter
        self._on_routine_candidate = on_routine_candidate

        self._idle_s = idle_s
        self._routine_cooldown_s = routine_cooldown_s
        self._lock = threading.Lock()
        self._changed = threading.Condition(self._lock)
        self._busy = False  # a user task is running
        self._stopped = False
        self._last_finished = time.monotonic()
        self._last_routine_queued = -1e9
        self._pending: deque[tuple[TaskTrace, tuple[str, ...]]] = deque(maxlen=MAX_PENDING)
        self._worker: threading.Thread | None = None
        self._recent: OrderedDict[str, TaskTrace] = OrderedDict()

    def preempt(self) -> None:
        """A user task is starting: no reflection starts until SPA has been idle again.

        A reflection already in inference drains its bounded request first. An interactive
        lease can signal it to discard the result."""
        with self._changed:
            self._busy = True
            self._changed.notify_all()

    def stop(self) -> None:
        """Drop pending reflections and let the worker end (shutdown)."""
        with self._changed:
            self._stopped = True
            self._pending.clear()
            self._changed.notify_all()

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

    def installed_skills(self) -> list[tuple[str, str]]:
        """What the reflection model is told exists, so it drafts no duplicate."""
        marks = self._settings().skills_trusted
        return [(k.name, described(k, marks)) for k in self._skills.list()[:12]]

    def on_task_finished(self, run: TaskRun) -> None:
        """Handle deterministic post-task telemetry and schedule reflection when gated in."""
        if getattr(run, "initiator", "user") == "watch":
            return
        with self._changed:
            self._busy = False
            self._last_finished = time.monotonic()
            self._changed.notify_all()
        if run.asked:
            return  # a question to the user says nothing yet about what worked (ADR-0066)
        # 1. Deterministic 0-token updates: past-fix outcome decay & per-skill quality stats.
        # A task the user cancelled says nothing about whether a fix or a skill works.
        # One the outcome check doubted did not succeed (ADR-0054).
        worked = run.completed and not run.doubted
        if run.applied_fixes and not run.cancelled:
            self._advisor.record_outcome(run.applied_fixes, succeeded=worked)
        succeeded = _counted(run) if run.skills_used else None
        if succeeded is not None:
            failed = [s for s in run.steps if not s.ok]
            last_err = failed[-1].error_preview if failed and not succeeded else ""
            for name in dict.fromkeys(run.skills_used):
                self._memory.skill_stats.record(name, succeeded=succeeded, error=last_err)

        trace = build_trace(run, mask_fn=self._mask_secrets)
        if trace.completed and trace.steps:
            with self._lock:
                self._recent[trace.task_id] = trace
                while len(self._recent) > MAX_RECENT_TRACES:
                    self._recent.popitem(last=False)

        # 2. 0-token gatekeeper: trivial chats exit immediately with zero overhead.
        settings = self._settings()
        proactivity = getattr(settings, "proactivity_level", "off")
        if proactivity != "off" and not settings.memory_paused and worked and not run.cancelled:
            self._record_routine_candidates(trace)
        already_covered = (
            False
            if settings.memory_paused or settings.learning_mode == "off"
            else self._memory.episodes.has_covering_lesson(
                trace.instruction, substantive_tools(trace)
            )
        )
        decision = should_reflect(trace, settings, already_covered=already_covered)
        if not decision.run:
            return
        if self._backend() is None:
            return

        # 3. One background worker that reflects only once SPA has been idle for a while.
        with self._changed:
            if self._stopped:
                return
            if not decision.urgent:
                now = time.monotonic()
                if (now - self._last_routine_queued) < self._routine_cooldown_s:
                    return
                self._last_routine_queued = now
            self._pending.append((trace, decision.reasons))
            self._changed.notify_all()
            if self._worker is not None:
                return
            self._worker = threading.Thread(
                target=self._work, daemon=True, name="spa-learning-reflect"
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
        arbiter = self._arbiter
        if arbiter is None:
            slot = nullcontext()
        elif focus_skill_only:
            slot = arbiter.acquire(P0_INTERACTIVE)
        else:
            slot = arbiter.acquire(P2_LEARNING, timeout_s=0)
        try:
            with slot as lease:
                if arbiter is not None and lease is None:
                    return {"skipped": True, "reason": "inference_busy"}
                backend = self._backend()
                if backend is None:
                    return {"skipped": True, "reason": "no_backend"}
                existing = (
                    [] if focus_skill_only else self._memory.search(trace.instruction, limit=3)
                )
                existing_lessons = (
                    []
                    if focus_skill_only
                    else self._memory.episodes.recall_lessons(
                        trace.instruction, limit=3, record_use=False
                    )
                )
                existing_skills = self.installed_skills()
                if lease is not None and lease.preempt_event.is_set():
                    return {"skipped": True, "reason": "preempted"}
                result = reflect(
                    backend,
                    trace,
                    existing_facts=existing,
                    existing_lessons=existing_lessons,
                    existing_skills=existing_skills,
                    reasons=reasons,
                    focus_skill_only=focus_skill_only,
                )
                if lease is not None and lease.preempt_event.is_set():
                    return {"skipped": True, "reason": "preempted"}
        except Exception as exc:
            self._audit.write("reflection_skipped", task_id=trace.task_id, error=str(exc))
            return {"skipped": True, "reason": "error"}

        if not result.valid or result.empty:
            self._audit.write("reflection_skipped", task_id=trace.task_id, valid=result.valid)
            return {"skipped": True, "reason": "empty_or_invalid"}

        return self._apply_result(result, trace, settings)

    def _record_routine_candidates(self, trace: TaskTrace) -> None:
        callback = self._on_routine_candidate
        if callback is None:
            return
        seen: set[tuple[str, str]] = set()
        for step in trace.steps:
            if not step.ok or not step.verified:
                continue
            try:
                target = _routine_target(step.tool, step.args_preview)
                if target is not None and (step.tool, target) not in seen:
                    seen.add((step.tool, target))
                    callback(step.tool, target)
            except (OSError, RuntimeError, ValueError) as exc:
                self._audit.write(
                    "routine_candidate_skipped", task_id=trace.task_id, error=str(exc)
                )

    def save_task_as_skill(self, task_id: str | None = None) -> SkillDraft:
        """Manually distill a recent completed task into a quarantined skill draft (ADR-0048)."""
        with self._lock:
            busy = self._busy
        if busy:
            raise SkillError("SPA is busy with a task. Save it as a skill when the task ends.")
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
    def _stage(
        self,
        trace: TaskTrace,
        kind: str,
        text: str,
        payload: dict[str, Any],
        summary: dict[str, Any],
    ) -> None:
        """Keep a proposal for the user to approve or dismiss."""
        try:
            staged = self._memory.suggestions.add(
                kind=kind, summary=text, payload=payload, tainted=trace.tainted
            )
        except MemoryRefused as exc:
            self._refused(trace, kind, exc)
            return
        summary["staged_suggestions"] += 1
        self._audit.write(
            "learning_suggestion_staged",
            task_id=trace.task_id,
            suggestion_id=staged["id"],
            suggestion_kind=kind,
            tainted=trace.tainted,
        )
        self._emit("learning.suggestion", staged)

    def _refused(self, trace: TaskTrace, kind: str, exc: MemoryRefused) -> None:
        self._audit.write(
            "learning_refused", task_id=trace.task_id, suggestion_kind=kind, reason=str(exc)
        )

    def _work(self) -> None:
        """Reflect on pending tasks one by one, each once SPA has been idle for ``idle_s``."""
        while True:
            with self._changed:
                while True:
                    if self._stopped or not self._pending:
                        self._worker = None  # under the lock: the next task starts a new one
                        return
                    if self._busy:
                        self._changed.wait()
                        continue
                    wait = self._idle_s - (time.monotonic() - self._last_finished)
                    if wait > 0:
                        self._changed.wait(wait)
                        continue
                    trace, reasons = self._pending.popleft()
                    break
            try:
                self.process_trace(trace, reasons)
            except Exception as exc:  # a bad reflection must not end the worker
                self._audit.write("reflection_skipped", task_id=trace.task_id, error=str(exc))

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
            "auto_saved_lessons": 0,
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
                except MemoryRefused as exc:
                    self._refused(trace, "error_fix", exc)
            else:
                self._stage(
                    trace,
                    "error_fix",
                    f"Fix for {ef.tool}: {ef.fix}",
                    {
                        "tool": ef.tool,
                        "error_signature": ef.error_signature,
                        "symptom": ef.symptom,
                        "fix": ef.fix,
                    },
                    summary,
                )

        # 1b. Task lesson (what worked on a completed task, ADR-0047 amended 2026-12-14)
        if result.task_lesson is not None:
            tl = result.task_lesson
            already_known = self._memory.episodes.find_similar_lesson(tl.lesson, tool=tl.tool)
            already_pending = any(
                sg["kind"] == "task_lesson"
                and str(sg["summary"]).strip().casefold() == tl.lesson.strip().casefold()
                for sg in self._memory.suggestions.list()
            )
            if already_known is not None or already_pending:
                self._audit.write(
                    "learning_lesson_skipped_duplicate",
                    task_id=trace.task_id,
                    tool=tl.tool,
                )
            elif auto_save:
                try:
                    ep_id = self._memory.episodes.save_lesson(
                        task_summary=tl.task_summary,
                        lesson=tl.lesson,
                        tool=tl.tool,
                    )
                    summary["auto_saved_lessons"] += 1
                    self._audit.write(
                        "learning_lesson_saved",
                        task_id=trace.task_id,
                        episode_id=ep_id,
                        tool=tl.tool,
                    )
                except MemoryRefused as exc:
                    self._refused(trace, "task_lesson", exc)
            else:
                self._stage(
                    trace,
                    "task_lesson",
                    tl.lesson,
                    {
                        "tool": tl.tool,
                        "task_summary": tl.task_summary,
                        "lesson": tl.lesson,
                    },
                    summary,
                )

        # 2. Memory patches
        for patch in result.memory_patches:
            # Auto-saving may refine what SPA learned itself, never a fact the user saved: a
            # change to one of those waits for the user's approval.
            own_fact = (
                patch.op != "add"
                and patch.target_id is not None
                and self._memory.fact_source(patch.target_id) not in (None, "learned")
            )
            if auto_save and not own_fact:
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
                except MemoryRefused as exc:
                    self._refused(trace, "memory_patch", exc)
            else:
                self._stage(
                    trace,
                    "memory_patch",
                    patch.text,
                    {
                        "op": patch.op,
                        "target_id": patch.target_id,
                        "category": patch.category,
                        "text": patch.text,
                    },
                    summary,
                )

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

        if summary["auto_saved_fixes"] or summary["auto_saved_lessons"]:
            self._emit("learning.changed", {})
        return summary
