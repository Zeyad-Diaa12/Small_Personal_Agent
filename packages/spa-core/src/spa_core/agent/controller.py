"""The agent controller (ADR-0016): a code-driven loop with hard budgets.

Coordinates session and task lifecycles while delegating loop guards (``guards.py``), context
fitting/compaction/recall (``context_pipeline.py``), and tool validation/policy/execution
(``step_executor.py``). Every event the companion shows comes from this loop (ADR-0013 §3).
"""

from __future__ import annotations

import contextlib
import itertools
import json
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from spa_model import (
    BackendError,
    GenerationConfig,
    Image,
    Message,
    ModelBackend,
    ModelResponse,
    ToolCall,
    ToolSpec,
    has_tool_markup,
    strip_tool_markup,
)

from spa_core.agent import attachments as attachments_
from spa_core.agent import compaction, judge, pieces, recall
from spa_core.agent.approvals import ApprovalBroker, action_digest
from spa_core.agent.attachments import Attached
from spa_core.agent.bounded import BoundedBackend
from spa_core.agent.context_pipeline import (
    COMPACT_MESSAGES as COMPACT_MESSAGES,
)
from spa_core.agent.context_pipeline import (
    HISTORY_KEEP as HISTORY_KEEP,
)
from spa_core.agent.context_pipeline import (
    HISTORY_MESSAGES as HISTORY_MESSAGES,
)
from spa_core.agent.context_pipeline import (
    MAX_SHOTS,
    ON_SCREEN,
    ContextPipeline,
    image_ready,
    worked_on_screen,
)
from spa_core.agent.context_pipeline import (
    NO_VISION as NO_VISION,
)
from spa_core.agent.context_pipeline import (
    SCREENSHOT_GONE as SCREENSHOT_GONE,
)
from spa_core.agent.context_pipeline import (
    SUPERSEDED as SUPERSEDED,
)
from spa_core.agent.context_pipeline import (
    note_skills as note_skills,
)
from spa_core.agent.effort import EffortDecision, EffortLadder, EffortProfile
from spa_core.agent.ending import (
    ANSWERED,
    CANNOT_NUDGE,
    EMPTY_NUDGE,
    MARKUP_NUDGE,
    NOT_RUN,
    STOPPED,
    TaskEnd,
    close_task,
    end_of,
    error_text,
    settle_calls,
)
from spa_core.agent.events import Emit
from spa_core.agent.guards import FAILS_IN_A_ROW, LoopGuard
from spa_core.agent.prompt import (
    default_note,
    reply_language,
    system_prompt,
    with_lessons,
    with_notes,
)
from spa_core.agent.report import task_report
from spa_core.agent.service_task import ServiceTask, discovery
from spa_core.agent.skills import SkillBook
from spa_core.agent.state import (
    Action,
    OutOfSteps,
    OutOfTime,
    SessionState,
    TaskRun,
)
from spa_core.agent.state import (
    Cancelled as Cancelled,
)
from spa_core.agent.state import (
    may_hold_untrusted as may_hold_untrusted,
)
from spa_core.agent.step_executor import StepExecutor
from spa_core.agent.tool_finder import defer_large_catalog, tool_finder
from spa_core.agent.turn import Answered, Batch, ModelStep, NextStep, TurnState
from spa_core.config import Settings
from spa_core.policy import READ_GRANT, Decision
from spa_core.shared.intents import only_offers_more, says_cannot
from spa_core.storage.audit import AuditLog
from spa_core.storage.memory import Memory
from spa_core.tools.base import NeedsUser, Tool, decision_image, images_of
from spa_core.tools.builtin import ask
from spa_core.tools.builtin.apps import listed_apps, task_app_catalog
from spa_core.tools.changes import preview_change
from spa_core.tools.discovery import is_lookup

# Tools loaded with find_tools stay loaded for the chat, up to this many (oldest dropped).
MAX_LOADED = 16
CUT_OFF = "\n\n(The answer was too long, so it is cut off here.)"
# When the work stops early, one last call without tools answers from what was found, so a
# long search never ends with nothing (reported 2026-12-06).
LAST_ANSWER = (
    "(SPA: {why}. Do not call tools now. Answer the user from what you found so far, and say "
    "plainly what you could not finish.)"
)
LAST_ANSWER_SECONDS = 45.0  # what a limit still allows for that call (ADR-0075)
INITIATORS = ("user", "summon", "watch")  # who started a task (ADR-0057, ADR-0060)
SNAPSHOT_STEPS = 20  # the last steps a snapshot lists
PREVIEW_CHARS = 300  # of the text an approval card shows a call would type or send
# Results of a call that never ran because it was malformed (for the effort ladder).
INVALID_CALL = ("Error: invalid arguments", "Error: there is no tool named")


class Agent:
    def __init__(
        self,
        *,
        settings: Callable[[], Settings],
        backend: Callable[[], ModelBackend | None],
        tools: Callable[[], list[Tool]],
        audit: AuditLog,
        memory: Memory,
        emit: Emit,
        save_always: Callable[[str], None],
        on_history: Callable[[list[Message]], None] = lambda history: None,
        skills: SkillBook | None = None,
        recall_search: Callable[[str, int], list[dict[str, Any]]] = lambda query, limit: [],
        record_change: Callable[[str, dict[str, Any]], None] = lambda key, change: None,
        on_task_starting: Callable[[], None] = lambda: None,
        on_task_finished: Callable[[TaskRun], None] = lambda run: None,
        effort_profile: Callable[[], EffortProfile | None] = lambda: None,
        step_up: Callable[[str], ModelBackend | None] | None = None,
        keep_action: Callable[[str, Action], None] = lambda task, action: None,
        keep_pictures: Callable[[tuple[Image, ...]], list[str]] = lambda images: [],
    ) -> None:
        """``effort_profile`` gives the loaded model's measured effort profile (ADR-0056);
        without one the model never thinks harder on its own. ``step_up`` optionally loads a
        higher local model on Rung 2 (ADR-0072). ``keep_action`` keeps each step that can change
        something with the open chat, before it runs and once it has (ADR-0075).
        ``keep_pictures`` keeps what the model is shown for the user and returns an id for each
        picture (ADR-0081)."""
        self._settings = settings
        self._backend = backend
        self._tools = tools
        self._audit = audit
        self._memory = memory
        self._emit = emit
        self._save_always = save_always
        self._on_history = on_history
        self._skills = skills
        self._recall_search = recall_search
        self._record_change = record_change
        self._on_task_starting = on_task_starting
        self._on_task_finished = on_task_finished
        self._effort_profile = effort_profile
        self._step_up = step_up
        self._keep_action = keep_action
        self._keep_pictures = keep_pictures

        self._lock = threading.Lock()
        self._session = SessionState()
        self._task: dict[str, Any] | None = None
        self._active_run: TaskRun | None = None
        self._last_run: TaskRun | None = None
        self._thread: threading.Thread | None = None
        self._cancel = threading.Event()
        self._running = threading.Event()  # cleared = paused
        self._running.set()
        self.stopped = False  # kill switch (ADR-0012 §6)
        self._approvals = ApprovalBroker()
        # A step only the user can do (ADR-0040 §2): what it is, and set once they continue.
        self._waiting: str | None = None
        self._sign_in_url = ""  # while waiting on a sign-in the user may do in a normal window
        self._user_done = threading.Event()
        self._ids = itertools.count(1)
        self.state = "idle"

        self._context = ContextPipeline(
            settings=lambda: self._settings(),
            audit=self._audit,
            emit_raw=lambda m, p: self._emit(m, p),
            emit_task=self._event,
            set_state=self._set_state,
            recall_search=lambda q, limit: self._recall_search(q, limit),
        )
        self._executor = StepExecutor(
            settings=lambda: self._settings(),
            audit=self._audit,
            memory=self._memory,
            emit_task=self._event,
            set_state=self._set_state,
            checkpoint=self._checkpoint,
            ask_approval=self._ask,
            wait_for_user=self._wait_for_user,
            user_words=self._user_words,
            keep_action=lambda task, action: self._keep_action(task, action),
        )

    # ---- state properties (keep lifetime separation clear and tests compatible) -----------
    @property
    def _history(self) -> list[Message]:
        return self._session.history

    @_history.setter
    def _history(self, value: list[Message]) -> None:
        self._session.history = value

    @property
    def _skills_used(self) -> dict[str, None]:
        return self._session.skills_used

    @_skills_used.setter
    def _skills_used(self, value: dict[str, None]) -> None:
        self._session.skills_used = value

    @property
    def _budget(self) -> Any:
        return self._context.budget

    @property
    def _task_grants(self) -> set[str]:
        run = self._active_run or self._last_run
        return run.grants if run is not None else set()

    @property
    def usage(self) -> dict[str, Any] | None:
        return self._context.usage

    @property
    def busy(self) -> bool:
        return self._task is not None

    @property
    def tainted(self) -> bool:
        return self._session.tainted

    @property
    def user_words(self) -> str:
        return self._user_words()

    @property
    def private(self) -> bool:
        return self._session.private

    @property
    def read_text(self) -> bool:
        return self._session.read_text

    def may_ask_for(self, tool: str) -> bool:
        """Whether the running task may use a tool that always asks: the skills it loaded leave
        it, and somebody is there to answer."""
        run = self._active_run
        return run is None or (run.initiator != "watch" and run.may_use(tool))

    # ---- commands -------------------------------------------------------------------------
    def submit(
        self,
        text: str,
        attachments: list[dict[str, Any]] | None = None,
        *,
        chat_id: str | None = None,
        initiator: str = "user",
    ) -> dict[str, Any]:
        """Start a task. ``initiator`` says who started it (ADR-0060); a message with text
        selected in another app is the user's Summon (ADR-0059)."""
        text = text.strip()
        # Checked before anything starts: a refused attachment leaves no half-started task.
        attached = attachments_.parse(attachments, sees_images=self._settings().model.sees_images())
        if not text and not attached.meta:
            raise ValueError("empty instruction")
        if initiator not in INITIATORS:
            raise ValueError(f"unknown initiator: {initiator}")
        if attached.selection is not None and initiator == "user":
            initiator = "summon"
        with self._lock:
            if self.stopped:
                raise RuntimeError("SPA is stopped. Resume it first.")
            if self._task is not None:
                raise RuntimeError("SPA is busy with another task.")
            task_id = f"t{next(self._ids)}"
            # Task ids restart with the core; the undo key names this task in its chat for good.
            key = uuid.uuid4().hex[:12]
            run = TaskRun(
                task_id,
                text,
                key,
                deadline=time.monotonic() + 600,
                record_change=lambda k, c: self._record_change(k, c),
                chat_id=chat_id,
                initiator=initiator,
            )
            run.after_undo_or_reject = self._session.after_undo_or_reject
            self._session.after_undo_or_reject = False
            self._active_run = run
            self._last_run = run
            self._task = run.info
            if text:
                # Only what the user typed: a selection is never their own words (ADR-0059).
                self._session.said.append(text)
            self._session.attached += [Path(m["path"]) for m in attached.meta if "path" in m]
            if attached.images or attached.selection is not None:
                # An image or a selection may hold text written by others and the user's own
                # data (ADR-0049, ADR-0059).
                self._session.tainted = self._session.private = True
            self._cancel.clear()
            self._running.set()
        self._on_task_starting()
        self._thread = threading.Thread(target=self._run, args=(run, text, attached), daemon=True)
        self._thread.start()
        return {"task_id": task_id}

    def respond(self, approval_id: str, answer: str, scope: str = "once") -> None:
        self._approvals.respond(approval_id, answer, scope)

    def pause(self) -> None:
        """The task stops before its next step. Nothing to pause once Stop was pressed: a
        pause then would hold a stopped task forever."""
        with self._lock:
            task = self._task
            if task is None or self._cancel.is_set() or not self._running.is_set():
                return
            self._running.clear()
            self._set_state("paused")
        self._emit("task.paused", {"task_id": task["id"]})

    def resume(self) -> None:
        with self._lock:
            task = self._task
            was_paused = not self._running.is_set()
            self._running.set()
            if task is None or not was_paused or self._cancel.is_set():
                return
            self._set_state("thinking")
        self._emit("task.resumed", {"task_id": task["id"]})

    def continue_task(self) -> None:
        """The user finished the step a tool left to them; the task goes on (ADR-0040 §2)."""
        with self._lock:
            if self._waiting is not None:
                self._user_done.set()

    def sign_in_window_url(self) -> str:
        """The page to open in a normal window while the task waits on a sign-in (ADR-0050);
        ValueError at any other time, so the window opens only for that step."""
        with self._lock:
            if self._waiting is None or not self._sign_in_url:
                raise ValueError("SPA is not waiting on a sign-in.")
            return self._sign_in_url

    @property
    def cancel_requested(self) -> bool:
        """Whether Stop or the kill switch asked the running task to end."""
        return self._cancel.is_set()

    def cancel(self) -> None:
        with self._lock:
            if self._task is None:
                return
            self._cancel.set()
            self._running.set()
            self._user_done.set()
            self._approvals.reject_all()
        self._abort_model_call()

    def _abort_model_call(self) -> None:
        """Stop ends a model call in flight now: a small model can take minutes to answer, and
        Stop must not wait for it. A backend that cannot abort stops at the next step."""
        try:
            abort = getattr(self._backend(), "abort", None)
            if callable(abort):
                abort()
        except Exception as exc:  # Stop itself must never fail
            self._audit.write("abort_failed", error=str(exc)[:200])

    def stop(self) -> None:
        """Kill switch: cancel everything; nothing new starts until ``unstop``."""
        self.stopped = True
        self.cancel()
        self._audit.write("kill_switch", by="user")
        self._set_state("stopped")
        self._emit("agent.stopped", {})

    def unstop(self) -> None:
        self.stopped = False
        self._set_state("idle")
        self._emit("agent.resumed", {})

    def load_history(
        self,
        messages: list[Message],
        tainted: bool | None = None,
        private: bool | None = None,
        read_text: bool | None = None,
    ) -> None:
        """Replace the conversation the model remembers (a new or another chat)."""
        with self._lock:
            if self._task is not None:
                raise RuntimeError("SPA is busy with a task.")
            self._session.load_history(
                messages, tainted=tainted, private=private, read_text=read_text
            )
        self._context.report_usage(None, self._session.history)

    def add_note(self, text: str) -> None:
        """Append SPA's own note to its last answer in history (after Undo task, ADR-0045)."""
        with self._lock:
            if self._task is not None:
                raise RuntimeError("SPA is busy with a task.")
            updated = self._session.add_note(text)
            self._session.after_undo_or_reject = True
            if updated is None:
                return
        self._on_history(updated)

    def snapshot(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "stopped": self.stopped,
            "task": dict(self._task) if self._task else None,
            "pending_approvals": self._approvals.describe(),
            "waiting": self._waiting,
            "waiting_action": "sign_in_window" if self._sign_in_url else "",
            "context": self.usage,
            "steps": self._recent_steps(),
        }

    def _recent_steps(self) -> list[dict[str, Any]]:
        """The running (or last) task's latest steps, for the Control Center (ADR-0059)."""
        run = self._active_run or self._last_run
        steps = list(run.steps[-SNAPSHOT_STEPS:]) if run is not None else []
        return [
            {
                "tool": t.tool,
                "ok": t.ok,
                "verified": t.verified,
                "rung": t.rung,
                "duration_ms": t.duration_ms,
            }
            for t in steps
        ]

    def announce(self, method: str, params: dict[str, Any]) -> None:
        """An event about the running task from outside the loop (e.g. a memory change)."""
        self._event(method, params)

    # ---- internals ------------------------------------------------------------------------
    def _set_state(self, state: str) -> None:
        self.state = state

    def _event(self, method: str, params: dict[str, Any]) -> None:
        task = self._task
        self._emit(method, {"task_id": task["id"] if task else None, **params})

    def _user_words(self) -> str:
        return self._session.user_words()

    @staticmethod
    def _system(base: str, summary: str) -> Message:
        return ContextPipeline.system_message(base, summary)

    def _notes(self, instruction: str) -> list[dict[str, Any]]:
        if self._settings().memory_paused:
            return []
        return self._memory.for_task(instruction)

    def _lessons(self, instruction: str) -> list[dict[str, Any]]:
        if self._settings().memory_paused:
            return []
        return self._memory.episodes.recall_lessons(instruction)

    def _run(self, run: TaskRun, text: str, attached: Attached | None = None) -> None:
        turn: TurnState | None = None
        answer = error = ""
        try:
            # Before anything that can fail, so that every end has a message to save.
            turn = self._open_turn(run, text, attached or Attached())
            self._begin(turn)
            with task_app_catalog():
                end, answer = self._work(turn)
        except BaseException as exc:  # nothing above this thread could tell the user
            # Stop also ends a wait inside the step, such as the model waking (ADR-0058).
            end = STOPPED if self._cancel.is_set() else end_of(exc)
            error = error_text(exc)
        try:
            self._end(run, turn, end, answer, error or end.why)
        finally:
            try:
                self._report(run)
            finally:
                run.tainted_at_end = self._session.tainted
                with self._lock:
                    self._task = None
                    self._active_run = None
                    self._approvals.clear()
                if not self.stopped:
                    self._set_state("idle")
                    self._emit("session.idle", {})
                self._on_task_finished(run)

    def _begin(self, turn: TurnState) -> None:
        # Attachments are named, never stored: no image bytes in the audit log or events.
        extra = {"attachments": turn.attached.meta} if turn.attached.meta else {}
        try:
            self._audit.write("instruction", task_id=turn.run.id, text=turn.text, **extra)
        finally:  # this event makes the chat, also when the log can't be written
            self._set_state("listening")
            self._event("instruction.received", {"text": turn.text, **extra})
        # So that a crash is told in the chat even when nothing had been done yet (ADR-0075).
        with contextlib.suppress(Exception):  # a task that only looks can do without
            self._keep_action(turn.run.key, Action("", ""))

    def _end(
        self, run: TaskRun, turn: TurnState | None, end: TaskEnd, answer: str, error: str
    ) -> None:
        """Save the chat, then tell the companion and the log how the task ended."""
        run.end = end.kind
        said = answer
        if turn is not None:
            try:
                said = close_task(turn, end, answer)
            except Exception as exc:
                said = turn.closed or answer
                with contextlib.suppress(OSError):  # the user still hears how it ended
                    self._audit.write("chat_not_saved", task_id=run.id, error=type(exc).__name__)
        info = {"end": end.to_event()}
        if end.kind in ANSWERED:
            limit = {} if end.kind in ("done", "asked") else {"end": end.kind}
            payload = {
                "answer": said,
                "saveable": len(run.steps) >= 2 and not run.asked and not run.doubted,
                "outcome": "asked" if run.asked else "unsure" if run.doubted else "done",
                **({"choices": run.choices, "choices_grounded": True} if run.choices else {}),
                **info,
            }
            self._tell("task_completed", "task.completed", payload, answer=said, **limit)
            return
        if run.actions:  # the note says more than the end alone
            self._event("agent.message", {"text": said})
        if end.kind == "stopped":
            self._tell("task_cancelled", "task.cancelled", info)
        else:
            failed = {"error": error, **info}
            self._tell("task_failed", "task.failed", failed, error=error, end=end.kind)

    def _tell(self, row: str, event: str, payload: dict[str, Any], **logged: Any) -> None:
        """The last row and event of a task; the event also when the log can't be written."""
        run = self._active_run
        try:
            self._audit.write(row, task_id=run.id if run else None, **logged)
        finally:
            self._event(event, payload)

    def _report(self, run: TaskRun) -> None:
        """Emit ``task.report`` when files changed (ADR-0045)."""
        report = task_report(run.key, run.journal, run.untracked, run.steps)
        if report is not None:
            self._audit.write("task_report", task_id=run.id, **report)
            self._event("task.report", report)

    def _checkpoint(self) -> None:
        run = self._active_run
        if not self._running.is_set():
            paused_at = time.monotonic()
            self._running.wait()
            if run is not None:
                run.deadline += time.monotonic() - paused_at
        if self._cancel.is_set():
            raise Cancelled
        if run is not None and run.deadline and time.monotonic() >= run.deadline:
            raise OutOfTime

    def _work(self, turn: TurnState) -> tuple[TaskEnd, str]:
        """The task from the first look at the model to its answer. A limit still gets one last
        answer; every other way out is an exception."""
        try:
            self._set_up(turn)
            ended = self._run_steps(turn)
        except OutOfSteps as stop:
            end, why = end_of(stop), stop.why
        except OutOfTime as late:
            end, why = end_of(late), "the time for this task is up"
        else:
            return TaskEnd("asked" if ended.asked else "done"), ended.answer
        return end, self._last_answer(turn, end, why)

    def _open_turn(self, run: TaskRun, text: str, attached: Attached) -> TurnState:
        """The task's shared state, from the open chat and the user's message. No model is needed
        yet: the turn can already be closed."""
        pending_question = self._session.pending_question
        self._session.pending_question = None
        if (
            run.initiator != "user"
            or attached.meta
            or not pending_question
            or not pending_question.continues(text)
        ):
            pending_question = None
        selection = attached.selection or (pending_question.selection if pending_question else None)
        request = pending_question.request if pending_question else text
        if pending_question:
            run.discovery_request = request
        guide = (
            ServiceTask("", "", False, False)
            if run.initiator == "watch"
            else ServiceTask(request, text, selection is not None, False)
        )
        s = self._settings()
        summary, history = compaction.split_summary(list(self._session.history))
        return TurnState(
            run=run,
            session=self._session,
            audit=self._audit,
            save=lambda history: self._on_history(history),
            text=text,
            attached=attached,
            settings=s,
            config=GenerationConfig(max_tokens=s.model.max_tokens, temperature=0.2, seed=None),
            guard=LoopGuard(s.max_steps),
            guide=guide,
            request=request,
            selection=selection,
            shown=(text + attached.note()).strip(),
            summary=summary,
            history=history,
            messages=[Message("user", text)],
            asked_back=pending_question is not None,
        )

    def _set_up(self, turn: TurnState) -> None:
        """Look the model up and put together what its first request holds."""
        s = turn.settings
        try:
            found = self._backend()
        except (Cancelled, OutOfTime, BackendError):
            raise
        except Exception as exc:
            raise BackendError(f"The model could not be reached: {type(exc).__name__}") from exc
        turn.backend = self._bounded(turn.run, found) if found is not None else None
        backend = turn.model
        turn.profile = self._memory.profile()
        turn.defaults = self._memory.defaults()
        turn.notes = self._notes(turn.text)
        turn.can_see = image_ready(backend, s.model.sees_images())
        skills = self._skills.turned_on() if self._skills else []
        listed, left_out = self._skills.listing(skills) if self._skills else (None, 0)
        turn.base = system_prompt(
            s if turn.can_see else replace(s, model=replace(s.model, vision={})),
            listed,
            turn.profile,
            turn.defaults,
            skills_left_out=left_out,
        )
        if s.computer_use or s.browser_use:
            turn.base += (
                "\nImage input enabled. Use only an image attached to this step."
                if turn.can_see
                else "\nText-only session. Use numbered controls. Do not guess points."
            )
        # Text bigger than one piece is kept aside and read on with read_more (ADR-0037).
        fixed = len(turn.base) + self._tool_room(turn.summary, turn.history)
        turn.piece = pieces.piece_size(
            self._context.budget.chars(s.model.context, s.model.max_tokens) - fixed
        )
        # Code picks the skills: a small model often reads none of a long list (ADR-0079).
        if self._skills and any(t.name == "use_skill" for t in self._tools()):
            turn.skill_note = self._skills.note(turn.text, self._session.skills_used, skills)
        first = self._first_message(turn)
        turn.messages[0] = Message("user", first, images=turn.attached.images)
        started = self._skills.started(turn.text) if self._skills else None
        if started:
            turn.messages += self._start_skill(started, turn.run, turn.guard)
        turn.ladder = EffortLadder(
            s.effort_mode,
            self._effort_profile(),
            supports_thinking=getattr(backend, "supports_thinking", False) is True,
            allow_step_up=self._step_up is not None,
        )

    def _bounded(self, run: TaskRun, backend: ModelBackend) -> ModelBackend:
        return BoundedBackend(backend, run, self._cancel, self._running)

    def _first_message(self, turn: TurnState) -> str:
        """The user's message as the model gets it, with what helps for this task only. What the
        chat keeps of it is ``turn.shown``."""
        run, guide, text = turn.run, turn.guide, turn.text
        shown = self._session.pieces.shorten(text, turn.piece, with_end=True)
        # What was attached is named in the message, and so in the saved chat (ADR-0049).
        live = {t.name: t for t in self._tools() if t.server_identity}
        if run.initiator != "watch":
            guide.bind(live)
        if turn.selection is not None:
            self._session.tainted = True
            self._session.private = True
            if not guide.selected:
                turn.selection = None
                turn.attached = replace(turn.attached, selection=None)
        note = turn.attached.note()
        turn.shown = shown + note if shown else note.lstrip("\n")
        # The raw selection stays out of the saved user message (ADR-0059).
        said = turn.shown
        if turn.asked_back:
            said = f"Original request: {turn.request}\nClarification: {turn.shown}"
        said += turn.skill_note
        if turn.selection is not None:
            # Cut to one piece, never kept aside for read_more: what that reads comes back as a
            # tool result, which events, the audit log and the saved chat keep.
            selection = turn.selection
            if len(selection.text) > turn.piece:
                selection = replace(selection, text=selection.text[: turn.piece], cut=True)
            said = f"{said}\n\n{selection.block()}"
        # Which way the request probably goes, when the user turned that on (ADR-0054).
        prefer_services = guide.prefer(live)
        way = (
            "connected"
            if prefer_services
            else (
                judge.route(turn.model, turn.request, has_mcp=bool(live))
                if turn.settings.routing
                else None
            )
        )
        if way:
            self._audit.write("route", task_id=run.id, route=way)
        lessons = self._lessons(text)
        run.recalled_lessons = [int(ep["id"]) for ep in lessons if ep.get("id") is not None]
        return (
            with_lessons(with_notes(said, turn.notes), lessons)
            + reply_language(text)
            + ("" if prefer_services else default_note(text, turn.defaults))
            + (judge.hint(way) if way else "")
        )

    def _run_steps(self, turn: TurnState) -> Answered:
        """Steps until one of them ends the task; ``OutOfSteps`` when the work stops early."""
        most = turn.settings.max_steps
        # The count is the task's own, since a repair takes a step too (ADR-0075).
        while (number := turn.run.info["steps"] + 1) <= most:
            step = self.prepare_step(turn, number)
            reply = self.ask_model(turn, step)
            if isinstance(reply, NextStep):
                continue
            after = (
                self.run_calls(turn, step, reply)
                if reply.tool_calls
                else self.check_answer(turn, step, reply)
            )
            if isinstance(after, Answered):
                return after
        raise OutOfSteps(
            f"this is the step limit ({most} steps) for one task",
            plain=f"This task reached its limit of {most} step{'s' if most > 1 else ''}.",
        )

    # ---- one step -------------------------------------------------------------------------
    def prepare_step(self, turn: TurnState, number: int) -> ModelStep:
        """Everything the next request needs: tools, a conversation that fits, the effort."""
        self._checkpoint()
        turn.run.info["steps"] = number
        tools, specs = self._available_tools(turn.summary, turn.history, turn.piece)
        specs = turn.guide.focus(tools, specs)
        self._set_state("thinking")
        self._event("agent.thinking", {"step": number})
        turn.summary = self._context.compact(
            turn.model,
            turn.base,
            turn.summary,
            turn.history,
            turn.messages,
            specs,
            list(self._session.skills_used),
        )
        if turn.summary and not turn.recalled:
            turn.recalled = True
            hits = self._context.find_recall(turn.text, turn.history)
            found = recall.pick(hits, recall.AUTO_COUNT, recall.AUTO_CHARS)
            if found:
                self._context.emit_recalled(found, "auto", turn.text)
                turn.messages[0] = replace(
                    turn.messages[0], content=recall.with_recall(turn.messages[0].content, found)
                )
        system = self._context.system_message(turn.base, turn.summary)
        self._context.fold_turn(system, turn.history, turn.messages, specs)
        effort = turn.ladder.decide(turn.surface)
        if effort.step_up and self._step_up is not None and turn.stepped_up != effort.step_up:
            turn.stepped_up = effort.step_up
            upgraded = self._step_up(effort.step_up)
            if upgraded is not None:
                turn.backend = self._bounded(turn.run, upgraded)
                turn.can_see = image_ready(turn.backend, turn.settings.model.sees_images())
        config = self._context.think_room(
            effort.apply(turn.config), system, turn.history, turn.messages, specs
        )
        if effort.thinking and not config.thinking:
            # Too little room left: say so, never show thinking that did not happen.
            effort = EffortDecision(reason=effort.reason, dropped="no_room")
        self._tell_effort(turn.run, number, turn.surface, effort)
        if not turn.can_see or not self._settings().model.sees_images():
            self._context.expire_screenshot(turn.messages)
        return ModelStep(number, tools, specs, system, effort, config)

    def ask_model(self, turn: TurnState, step: ModelStep) -> ModelResponse | NextStep:
        """The model's reply, or ``NextStep`` when it asked something the task already answers."""
        run = turn.run
        progress = judge.progress(turn.done, run) + turn.guide.note(step.tools)
        response = self._reply(turn, step, progress)
        step.seen = self._context.expire_screenshot(turn.messages)
        step.think_tokens = response.usage.reasoning_tokens
        turn.ladder.spend(step.think_tokens)
        self._checkpoint()
        if (
            run.info["steps"] < turn.settings.max_steps
            and not run.rejected
            and not any(t.commit or t.may_have_sent for t in run.steps)
        ):
            correction = turn.guide.correction(
                response, step.tools, turn.settings.approval_mode == "auto"
            )
            if correction:
                self._audit.write("clarification_avoided", task_id=run.id)
                # Do not add invented choices or an uncalled tool to the transcript.
                turn.messages += [
                    Message("assistant", "(Reconsidering.)"),
                    Message("user", f"{judge.RETRY_START} {correction}"),
                ]
                return NextStep()
        return response

    def check_answer(
        self, turn: TurnState, step: ModelStep, response: ModelResponse
    ) -> NextStep | Answered:
        """A reply without tool calls: send the model back to work, or end with its answer."""
        run, text = turn.run, turn.text
        answer = response.text.strip()
        note = self._send_back(turn, step, answer)
        if note:
            turn.messages += [Message("assistant", answer or "(no reply)"), Message("user", note)]
            return NextStep()
        verdict = self._check(turn, step, answer)
        if verdict == "retry":
            turn.retried = True
            turn.ladder.note("outcome_retry")
            self._event("agent.message", {"text": judge.checking(text), "intermediate": True})
            note = judge.retry_note(text)
            turn.messages += [Message("assistant", answer), Message("user", note)]
            return NextStep()
        if verdict == "unsure":
            answer += judge.unsure(text)
        if pending := judge.unresolved(turn.done):
            run.doubted = True
            if pending.status == "unconfirmed" and not answer.endswith(judge.unsure(text)):
                answer += judge.unsure(text)
            self._audit.write(
                "outcome_unconfirmed", task_id=run.id, tool=pending.tool, status=pending.status
            )
        answer = judge.with_receipt_warning(run, text, answer)
        claimed = judge.unbacked_claim(run, turn.request, answer)
        answer = judge.with_claim_warning(run, turn.request, answer)
        asked = turn.may_be_continued and judge.asks_user(answer)
        if asked:
            self._session.pending_question = turn.guide.pending(answer, turn.selection)
        # An offer of more help waits for nothing, and a question never hides an unbacked claim.
        return Answered(answer, asked and not claimed and not only_offers_more(answer))

    def _send_back(self, turn: TurnState, step: ModelStep, answer: str) -> str:
        """The note that sends the model on when its answer can't be the end yet, else ""."""
        run = turn.run
        if step.specs and has_tool_markup(answer):
            turn.invalid_in_row += 1
            if turn.invalid_in_row >= 2:
                raise OutOfSteps(
                    "the model wrote tool calls as text instead of calling tools",
                    plain="The model wrote tool calls as text instead of calling them.",
                )
            return MARKUP_NUDGE
        if not answer:
            # Once per task: a small model sometimes stops mid-task with nothing.
            if turn.emptied:
                raise BackendError("The model returned no answer. Try again.")
            turn.emptied = True
            self._audit.write("empty_reply", task_id=run.id)
            return EMPTY_NUDGE
        # Not when it asks the user something back ("which file do you mean?").
        asks = answer.endswith(("?", "؟"))
        first = not turn.nudged and len(turn.messages) == 1
        if step.tools and first and not asks and says_cannot(answer):
            turn.nudged = True
            self._audit.write("cannot_nudge", task_id=run.id)
            return CANNOT_NUDGE
        if self._has_room(turn):
            hook = judge.finish_hook(
                run, turn.done, tuple(step.tools), turn.request, answer, turn.fired_hooks
            )
            if hook is not None:
                hook_name, hook_note = hook
                turn.fired_hooks.add(hook_name)
                self._audit.write(hook_name, task_id=run.id)
                return hook_note
            if self._stops_short(turn, step, answer):
                return judge.STOPPED_NOTE
        return ""

    def _stops_short(self, turn: TurnState, step: ModelStep, answer: str) -> bool:
        """Once per task: the answer offers or describes what the user asked for (ADR-0070)."""
        hook, run = "stopped_short", turn.run
        # Nobody reads the answer of a watch's own task, and some users said to ask first.
        alone = run.initiator == "watch" or turn.guide.wants_review
        if hook in turn.fired_hooks or alone or not turn.settings.outcome_check or not turn.text:
            return False
        can_look = any(name.startswith(ON_SCREEN) for name in step.tools)
        short = judge.stops_short(
            turn.model,
            run,
            self._session.said,
            turn.done,
            answer,
            follows_work=can_look and worked_on_screen(turn.history),
        )
        self._checkpoint()
        if short:
            turn.fired_hooks.add(hook)
            turn.retried = True  # one more try a task, whichever check asks for it
            self._audit.write(hook, task_id=run.id)
        return short

    @staticmethod
    def _has_room(turn: TurnState) -> bool:
        """Whether the task may still take a step and call a tool after this one."""
        return turn.run.info["steps"] < turn.settings.max_steps and turn.guard.calls_left > 0

    def run_calls(
        self, turn: TurnState, step: ModelStep, response: ModelResponse
    ) -> NextStep | Answered:
        """Run the calls of one reply in order, until one fails or needs a look first."""
        batch = self._open_batch(turn, step, self._checked_calls(turn, step, response))
        for call in batch.calls:
            self._checkpoint()
            if batch.pause:
                self._skip_call(turn, call, batch.pause)
                continue
            result, status = self._run_call(turn, step, batch, call)
            self._weigh_result(turn, step, batch, call, result, status)
            self._stop_if_stuck(turn, step, batch, call, result, status)
            if call.name == ask.NAME and status == "ok":
                return self._asked(turn, call, batch.calls, result)
            if call.name == "use_skill" and status == "ok":
                self._session.skills_used[str((call.arguments or {}).get("name"))] = None
            self._add_result(turn, step, batch, call, result)
        if batch.shots:
            self._context.show_screenshot(turn.messages, batch.shots)
        turn.surface = _surface(batch.calls, step.tools)
        if batch.triggers:
            turn.ladder.note(batch.triggers[0])
        elif (
            batch.traces
            and len(batch.traces) == len(batch.calls)
            and all(t.ok for t in batch.traces)
        ):
            turn.ladder.succeeded()
        return NextStep()

    def _checked_calls(
        self, turn: TurnState, step: ModelStep, response: ModelResponse
    ) -> ModelResponse:
        """The reply with calls that are ready to run: each with an id, and a question for the
        user with only the choices SPA can back."""
        calls = [turn.guide.prepare(c, step.tools.get(c.name)) for c in response.tool_calls]
        if any(c.name == ask.NAME for c in calls):
            # Only sources available before this question can justify an answer.
            # Do not echo the model's preamble or raw, unchecked arguments.
            words = [
                *self._session.said,
                turn.profile.get("about", ""),
                *(n["text"] for n in turn.notes),
            ]
            values = [*turn.profile.values(), *(d["app"] or d["url"] for d in turn.defaults)]
            for action in turn.done:
                if action.tool == "find_app" and action.status == "ok":
                    values.extend(listed_apps(action.result))
            calls = [
                ask.grounded(c, words=words, values=values) if c.name == ask.NAME else c
                for c in calls
            ]
            response = replace(response, text="")
        named = tuple(
            c
            if c.id
            else ToolCall(c.name, c.arguments, c.raw_arguments, f"call_{uuid.uuid4().hex[:8]}")
            for c in calls
        )
        return replace(response, tool_calls=named)

    def _open_batch(self, turn: TurnState, step: ModelStep, response: ModelResponse) -> Batch:
        """Add the reply to the conversation and look at what it says next to its calls."""
        calls, tools = response.tool_calls, step.tools
        to_ask = not turn.told_to_ask and ask.wants_to_ask(response.text)
        # Desktop preambles can claim success before the tool even runs. The actual
        # call and observation are the record of this step. Keep the final reply.
        desktop = all(c.name.startswith(("computer__", "browser_")) for c in calls)
        text = "" if desktop else response.text
        turn.messages.append(Message("assistant", text, tool_calls=calls))
        # The same words step after step: a nudge, or a stop before these calls run.
        # Not while only watching, where saying "still waiting" is the truth.
        watched = all(c.name in tools and tools[c.name].watches for c in calls)
        nudge = None if watched else turn.guard.note_text(response.text)
        if text.strip():
            self._event("agent.message", {"text": text.strip(), "intermediate": True})
        return Batch(calls, nudge, to_ask, triggers=["loop_nudge"] if nudge else [])

    def _skip_call(self, turn: TurnState, call: ToolCall, pause: str) -> None:
        """Answer a call that was planned without the failure or the approval result before it.
        The chat protocol needs a result for each tool id, but nothing is done."""
        reason = f"Not run. {pause}"
        self._audit.write("tool_skipped", task_id=turn.run.id, tool=call.name, reason=reason)
        turn.messages.append(Message("tool", reason, tool_call_id=call.id))
        turn.done.append(judge.Step(call.name, call.arguments, reason, "skipped"))

    def _run_call(
        self, turn: TurnState, step: ModelStep, batch: Batch, call: ToolCall
    ) -> tuple[str, judge.Status]:
        """Run one call, or refuse it, and read from its trace how it went."""
        run = turn.run
        run.running = None
        turn.guard.consume_call()
        traced, outside = len(run.steps), self._session.tainted
        token = decision_image.set(step.seen)
        try:
            if reason := turn.guide.block(call, step.tools):
                result = self._executor.refuse_plan(call, turn.guard, reason)
            else:
                result = self._executor.execute(
                    call, step.tools, session=self._session, task=run, guard=turn.guard
                )
        except OutOfSteps as stop:
            if stop.logged:  # refused, and the log already says so
                turn.messages.append(Message("tool", NOT_RUN, tool_call_id=call.id))
            raise
        finally:
            decision_image.reset(token)
            step.seen = None
        status: judge.Status = "not_run"
        if len(run.steps) > traced:
            trace = run.steps[-1]
            if trace.uncertain_effect:
                status = "unconfirmed"
            elif not trace.ok:
                status = "failed"
            else:
                status = "ok" if trace.verified else "unconfirmed"
            if step.effort.thinking:
                trace.rung, trace.effort_reason = step.effort.rung, step.effort.reason
            trace.think_tokens, step.think_tokens = step.think_tokens, 0
            batch.traces.append(trace)
            if not trace.verified:
                batch.triggers.append("verify_failed")
            elif not trace.ok:
                batch.triggers.append("recovery_error")
        turn.invalid_in_row = turn.invalid_in_row + 1 if result.startswith(INVALID_CALL) else 0
        if turn.invalid_in_row >= 2:
            batch.triggers.append("invalid_twice")
        if self._session.tainted and not outside:
            batch.triggers.append("read_others_text")
        return result, status

    def _weigh_result(
        self,
        turn: TurnState,
        step: ModelStep,
        batch: Batch,
        call: ToolCall,
        result: str,
        status: judge.Status,
    ) -> None:
        """What a result means for the calls after it and for the check at the end."""
        if status == "unconfirmed":
            batch.pause = "Verify the affected item before continuing. Do not repeat the action."
        elif status != "ok":
            batch.pause = f"Replan after the failed {call.name} call."
        called = step.tools.get(call.name)
        if called and status == "ok":
            turn.guide.observe(called, str(result))
            if turn.run.steps[-1].commit and called.server_identity:
                turn.guide.note_execution(call)
            if is_lookup(called):
                batch.pause = "Inspect the available tools and connections before acting."
        turn.done.append(
            judge.Step(
                call.name,
                call.arguments,
                str(result),
                status,
                mutation=called is not None
                and not discovery(called)
                and called.risk != "read_only"
                and not called.declared_read,
                repeat=status == "not_run" and turn.guide.finished(call),
            )
        )

    def _stop_if_stuck(
        self,
        turn: TurnState,
        step: ModelStep,
        batch: Batch,
        call: ToolCall,
        result: str,
        status: judge.Status,
    ) -> None:
        """Nudge a model that gets nowhere, and stop the work when that goes on. The last result
        still joins the conversation, for the answer that follows."""
        called = step.tools.get(call.name)
        try:
            if turn.guard.note_step_outcome(result, ok=status == "ok"):
                raise OutOfSteps(f"{FAILS_IN_A_ROW} steps in a row failed")
            watching = called is not None and called.watches
            read_only = called is not None and called.risk == "read_only"
            nudge = turn.guard.note_result(result, watching, read_only=read_only)
        except OutOfSteps:
            turn.messages.append(Message("tool", str(result), tool_call_id=call.id))
            raise
        batch.nudge = nudge or batch.nudge
        if batch.nudge:
            batch.triggers.append("loop_nudge")

    def _add_result(
        self, turn: TurnState, step: ModelStep, batch: Batch, call: ToolCall, result: str
    ) -> None:
        """Put a result into the conversation, cut to one piece and with SPA's notes on it."""
        images = images_of(result)
        body = str(result) if not images or turn.can_see else f"{result}\n{NO_VISION}"
        if not images and call.name not in ("use_skill", pieces.NAME):
            body = self._session.pieces.shorten(body, turn.piece)
        if batch.nudge:
            body, batch.nudge = f"{body}\n\n[{batch.nudge}]", None
        if batch.to_ask:
            body, batch.to_ask, turn.told_to_ask = f"{body}\n\n[{ask.TO_ASK}]", False, True
        turn.messages.append(Message("tool", body, tool_call_id=call.id))
        self._context.supersede(turn.messages, turn.latest, step.tools.get(call.name), call, body)
        if images and turn.can_see and self._settings().model.sees_images():
            batch.shots += [(call.name, im) for im in images]
            if ids := self._keep_pictures(images[-MAX_SHOTS:]):  # what the model sees
                self._event("tool.pictures", {"tool": call.name, "pictures": ids})
            batch.pause = "Inspect the new image before choosing the next action."

    def _reply(self, turn: TurnState, step: ModelStep, progress: str) -> ModelResponse:
        """One model reply. One cut off at the length limit is asked for again with twice the
        room. An answer still cut off is kept and says so; a cut-off tool call is never run.
        A reply that thought until the limit is first asked for again without thinking
        (ADR-0056)."""
        run, ladder, config = turn.run, turn.ladder, step.config

        def ask_once(config: GenerationConfig) -> ModelResponse:
            return self._context.generate(
                turn.model, step.system, turn.history, turn.messages, step.specs, config, progress
            )

        def ask_for(config: GenerationConfig) -> ModelResponse:
            try:
                return ask_once(config)
            except BackendError:
                if not self._revive(turn):
                    raise
                return ask_once(config)  # nothing of the failed one was used or shown

        response = ask_for(config)
        empty_thinking = (
            bool(config.thinking) and not response.tool_calls and not response.text.strip()
        )
        if response.finish_reason != "length" and not empty_thinking:
            return response
        self._checkpoint()
        if config.thinking:
            if response.usage.reasoning_tokens:
                ladder.spend(response.usage.reasoning_tokens)
            why = "cutoff" if response.finish_reason == "length" else "empty"
            payload = {"step": run.info["steps"], "reason": ladder.reason, "why": why}
            self._audit.write("effort_dropped", task_id=run.id, **payload)
            self._event("agent.effort_dropped", payload)
            ladder.cut_off()
            config = replace(config, thinking=False, reasoning_budget=None)
            response = ask_for(config)
            if response.finish_reason != "length":
                return response
            self._checkpoint()
        self._audit.write("reply_cut_off", task_id=run.id)
        response = ask_for(replace(config, max_tokens=config.max_tokens * 2))
        if response.finish_reason != "length":
            return response
        if response.tool_calls or not response.text.strip():
            raise BackendError("The model reached its output limit. Try a shorter request.")
        return replace(response, text=response.text.rstrip() + CUT_OFF)

    def _revive(self, turn: TurnState) -> bool:
        """Once a task, start SPA's model server again when it died on the last request, and say
        whether that request can be made again. It takes a step of the task (ADR-0075)."""
        # Only a model server that SPA runs has these.
        restart = getattr(turn.model, "restart_if_dead", None)
        wait = getattr(turn.model, "wait_ready", None)
        run = turn.run
        if restart is None or wait is None or turn.revived or self._cancel.is_set():
            return False
        if run.info["steps"] >= turn.settings.max_steps:
            return False
        self._checkpoint()
        if not restart():
            return False
        turn.revived = True
        run.info["steps"] += 1
        self._audit.write("repair", task_id=run.id, repair="model_restart")
        said = "Trying again: SPA's model program had stopped, so it started it again."
        self._event("agent.message", {"text": said, "intermediate": True})
        ready = wait(self._cancel.is_set)  # ends on Stop and with the task's time (ADR-0075)
        self._checkpoint()
        return ready

    def _tell_effort(self, run: TaskRun, step: int, surface: str, effort: EffortDecision) -> None:
        """Say when a reply is asked to think harder or steps up locally (ADR-0056, ADR-0072)."""
        if effort.thinking or effort.step_up:
            payload = {
                "step": step,
                "rung": effort.rung,
                "reason": effort.reason,
                "surface": surface,
                "budget": effort.reasoning_budget,
            }
            if effort.step_up:
                payload["step_up"] = effort.step_up
            self._audit.write("effort", task_id=run.id, **payload)
            self._event("agent.effort", payload)
        elif effort.dropped:
            payload = {"step": step, "reason": effort.reason, "why": effort.dropped}
            self._audit.write("effort_dropped", task_id=run.id, **payload)
            self._event("agent.effort_dropped", payload)

    def _check(self, turn: TurnState, step: ModelStep, answer: str) -> str | None:
        """Ask the model whether the task worked (ADR-0054): "retry" when it did not and doing
        it again is safe, "unsure" when it did not, None to answer as it is."""
        run, done, said = turn.run, turn.done, self._session.said
        threshold = judge.doubt_below(turn.model) if turn.settings.outcome_check else None
        # A message with no text has no request to judge the work against.
        if threshold is None or not done or not turn.text:
            return None
        if judge.needs_user(answer) and not judge.unresolved(done):
            return None
        changes = [c.summary() for c in run.journal.changes]
        chance = judge.chance_done(turn.model, said, done, changes, answer)
        self._checkpoint()
        if chance is None:
            return None
        error_ev: float | None = None
        if threshold <= chance < judge.GRAY_ZONE_CEIL:
            # Gray-zone outcome (ADR-0072): ask a narrow observational evidence question
            # and reduce in code instead of trusting a low-confidence verdict alone.
            error_ev = judge.unresolved_error_chance(turn.model, said, done, changes, answer)
            self._checkpoint()
        run.doubted = judge.evidence_doubted(chance, threshold, error_evidence=error_ev)
        room = not turn.retried and self._has_room(turn)
        retry = run.doubted and room and judge.may_retry(run, self._session.tainted)
        audit_extra = {"p_error_evidence": round(error_ev, 3)} if error_ev is not None else {}
        self._audit.write(
            "outcome_check",
            task_id=run.id,
            p_done=round(chance, 3),
            threshold=threshold,
            doubted=run.doubted,
            retried=retry,
            **audit_extra,
        )
        if retry:
            return "retry"
        return "unsure" if run.doubted else None

    def _tool_room(self, summary: str, history: list[Message]) -> int:
        """Characters the tool definitions may take in this task: those sent now, and the
        largest deferred ones ``find_tools`` could still load. The rest are never sent."""
        tools, sent = self._available_tools(summary, history, pieces.MIN_PIECE)
        loaded = self._session.loaded
        waiting = sorted(
            (
                len(json.dumps(t.spec.to_mcp()))
                for name, t in tools.items()
                if t.deferred and name not in loaded
            ),
            reverse=True,
        )
        now = len(json.dumps([spec.to_mcp() for spec in sent]))
        return now + sum(waiting[: max(MAX_LOADED - len(loaded), 0)])

    def _available_tools(
        self, summary: str, history: list[Message], piece: int
    ) -> tuple[dict[str, Tool], list[ToolSpec]]:
        words = self._user_words()
        tools = {
            t.name: t if t.offered(words) else replace(t, deferred=True) for t in self._tools()
        }
        run = self._active_run
        query_words = f"{run.info['instruction']} {words}".strip() if run else words
        tools = defer_large_catalog(tools, query_words)
        if summary:
            tools[recall.NAME] = self._context.recall_tool(history)
        if run is not None and run.initiator == "watch":
            tools.pop(ask.NAME, None)  # nobody is there to answer
        if self._session.pieces:
            tools[pieces.NAME] = self._session.pieces.tool(piece)
        if any(t.deferred for t in tools.values()):
            finder = tool_finder(
                tools.copy(),
                self._session.loaded,
                MAX_LOADED,
                may_use=lambda n: run is None or run.may_use(n),
            )
            tools[finder.name] = finder
        # Loaded tools go last, in load order, so the prompt prefix stays cache-stable.
        specs = [t.spec for t in tools.values() if not t.deferred]
        specs += [tools[n].spec for n in self._session.loaded if n in tools and tools[n].deferred]
        return tools, specs

    def _asked(
        self, turn: TurnState, call: ToolCall, calls: tuple[ToolCall, ...], result: str
    ) -> Answered:
        """End the task with the model's question for the user (ADR-0066). Calls it made after
        the question are not run: the answer may change them."""
        turn.messages.append(Message("tool", str(result), tool_call_id=call.id))
        question, choices = ask.asked(call.arguments or {})
        if turn.may_be_continued:
            self._session.pending_question = turn.guide.pending(question, turn.selection)
        for later in calls[calls.index(call) + 1 :]:
            reason = "Not run: SPA asked first."
            self._audit.write("tool_skipped", task_id=turn.run.id, tool=later.name, reason=reason)
            turn.messages.append(Message("tool", reason, tool_call_id=later.id))
        turn.run.choices = choices
        return Answered(question, asked=True)

    def _last_answer(self, turn: TurnState, end: TaskEnd, why: str) -> str:
        """One last call without tools answers from what was found when a limit ends the work.
        It has its own short time. "" when there is no answer: the closing note is one then.
        ``why`` is for the model alone; it may hold the words of a tool."""
        run, messages = turn.run, turn.messages
        run.deadline = time.monotonic() + LAST_ANSWER_SECONDS
        self._checkpoint()
        if turn.backend is None or not turn.base:
            return ""  # the time was up before there was anything to ask
        settle_calls(turn)
        self._audit.write("last_answer", task_id=run.id, reason=end.why)
        self._set_state("thinking")
        self._event("agent.thinking", {"step": "last"})
        note = Message("user", LAST_ANSWER.format(why=why))
        system = self._context.system_message(turn.base, turn.summary)
        try:
            self._context.fold_turn(system, turn.history, messages, [])
            response = self._context.generate(
                turn.model, system, turn.history, [*messages, note], [], turn.config
            )
        except Exception as exc:  # whatever went wrong, the work so far is told
            if self._cancel.is_set():
                raise Cancelled from exc
            self._audit.write("last_answer_failed", task_id=run.id, error=type(exc).__name__)
            return ""
        if self._cancel.is_set():
            raise Cancelled
        answer = "" if response.tool_calls else response.text.strip()
        if has_tool_markup(answer):
            self._audit.write("markup_in_answer", task_id=run.id)
            answer = strip_tool_markup(answer).strip()
            if answer:
                answer += "\n\nSPA stopped here and did not do the step above."
        if answer:
            answer = judge.with_claim_warning(run, run.discovery_request or turn.shown, answer)
        return answer

    def _start_skill(self, name: str, run: TaskRun, guard: LoopGuard) -> list[Message]:
        """Load a ``/name`` skill as if the model had called ``use_skill`` itself (ADR-0032)."""
        tool = next((t for t in self._tools() if t.name == "use_skill"), None)
        if tool is None:
            return []
        self._audit.write("skill_started", skill=name, by="user")
        args = {"name": name}
        call = ToolCall(tool.name, args, json.dumps(args), f"call_{uuid.uuid4().hex[:8]}")
        result = self._executor.execute(
            call, {tool.name: tool}, session=self._session, task=run, guard=guard
        )
        if not result.startswith("Error"):
            self._session.skills_used[name] = None
        return [
            Message("assistant", "", tool_calls=(call,)),
            Message("tool", result, tool_call_id=call.id),
        ]

    def _wait_for_user(self, need: NeedsUser) -> str:
        """Hold the task while the user completes a step SPA never does (ADR-0040 §2)."""
        reason = str(need)
        with self._lock:
            if self._cancel.is_set():
                raise Cancelled
            self._user_done.clear()
            self._waiting = reason
            self._sign_in_url = need.url if need.action == "sign_in_window" else ""
            self._set_state("waiting_for_user")
        self._audit.write("waiting_for_user", reason=reason, action=need.action)
        self._event("task.waiting", {"reason": reason, "action": need.action})
        waiting_at = time.monotonic()
        try:
            self._user_done.wait()
        finally:
            with self._lock:
                self._waiting, self._sign_in_url = None, ""
        if self._active_run is not None:
            self._active_run.deadline += time.monotonic() - waiting_at
        if self._cancel.is_set():
            raise Cancelled
        self._audit.write("user_continued", by="user")
        self._event("task.continued", {})
        self._set_state("tool_use")
        need.on_continue()
        return (
            f"The user did this step themselves and pressed Continue: {reason} "
            "Look at the result again before going on."
        )

    def _ask(self, tool: Tool, args: dict[str, Any], decision: Decision) -> str:
        s = self._settings()
        # ``_`` names are SPA's notes about an app and its window, except when a connected
        # server takes them as arguments of its own.
        notes = {} if tool.server_identity else args
        app_name = str(notes.get("_app_name") or "")
        fields = notes.get("_fields") or []
        values = _values_to_show(tool, args, decision)
        logged = tool.logged(args) if tool.logged else tool.shown_args(args)
        args = tool.shown_args(args)
        cloud = bool(s.cloud.provider)
        details: dict[str, Any] = {
            "data_egress": tool.data_egress,
            "description": tool.spec.description[:300],
            # Which model asks, and whether it runs off this computer (ADR-0043, ADR-0059).
            "model_label": s.cloud.label() if cloud else s.model.alias,
            "cloud": cloud,
        }
        typed = tool.typed(args)
        if typed:
            details["preview"] = typed[:PREVIEW_CHARS]
        elif fields:  # what pressing Send would send, empty fields too (ADR-0066)
            lines = [f"{n}: {' '.join(v.split())[:160] or '(empty)'}" for n, v in fields[:8]]
            details["preview"] = {"title": "In the window now", "lines": lines}
        else:
            diff = preview_change(tool.name, args, s.allowed_folders)
            if diff:
                details["preview"] = {
                    "summary": diff["summary"],
                    "files": [{"path": diff["path"], "kind": diff["kind"]}],
                    "lines": diff["diff_lines"],
                }
        if decision.grant and decision.grant.startswith("typing:"):
            details["for_app"] = decision.grant.removeprefix("typing:")
        elif decision.grant and decision.grant.startswith("app:"):
            # One answer for the whole app: the card says so and offers it first (ADR-0066).
            details["for_app"] = app_name or decision.grant.removeprefix("app:")
            details["app_session"] = True
        elif decision.grant and decision.grant.startswith("site:"):
            details["for_site"] = decision.grant.removeprefix("site:")
        elif decision.grant and decision.grant.startswith(READ_GRANT):
            details["for_folder"] = decision.grant.removeprefix(READ_GRANT)
        digest = action_digest(tool, args, decision.risk, s.approval_mode)
        with self._lock:
            if self._cancel.is_set():
                raise Cancelled
            pending = self._approvals.open(
                tool.name, args, decision, details, digest=digest, values=values
            )
            self._set_state("requesting_approval")
        self._event("approval.requested", pending.describe())
        waiting_at = time.monotonic()
        self._approvals.wait(pending)
        if self._active_run is not None:
            self._active_run.deadline += time.monotonic() - waiting_at
        self._audit.write(
            "approval",
            tool=tool.name,
            arguments=logged,
            answer=pending.answer,
            scope=pending.scope,
            action_digest=digest,
            by="user",
        )
        self._event(
            "approval.resolved",
            {"approval_id": pending.id, "answer": pending.answer, "scope": pending.scope},
        )
        if self._cancel.is_set():
            raise Cancelled
        if pending.answer == "approve":
            if decision.gives:  # what the card showed, and never the tool as a whole (ADR-0077)
                if self._active_run is not None:
                    self._active_run.grants |= {g.key for g in decision.gives if g.key}
            elif pending.scope == "task" and self._active_run is not None:
                self._active_run.grants.add(decision.grant or tool.permission_key)
            elif pending.scope == "always":
                self._save_always(tool.permission_key)
        return pending.answer


def _values_to_show(
    tool: Tool, args: dict[str, Any], decision: Decision
) -> tuple[dict[str, Any], ...]:
    """The saved details a card asks about, with their values (ADR-0077)."""
    if not decision.gives:
        return ()
    asked = {g.n for g in decision.gives}
    return tuple(
        {"n": g.n, "field": g.field, "detail": g.detail, "value": value}
        for g, value in zip(tool.gives(args), tool.given_values(args), strict=True)
        if g.n in asked
    )


def _surface(calls: tuple[ToolCall, ...], tools: dict[str, Tool]) -> str:
    """Where the last step acted: "screen" for an app window or a web page, else "tools"."""
    for call in calls:
        t = tools.get(call.name)
        if t is not None and ("computer" in t.side_effects or t.group == "browser"):
            return "screen"
    return "tools"
