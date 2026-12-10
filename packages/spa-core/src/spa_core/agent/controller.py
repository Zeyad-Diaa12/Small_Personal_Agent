"""The agent controller (ADR-0016): a code-driven loop with hard budgets.

Coordinates session and task lifecycles while delegating loop guards (``guards.py``), context
fitting/compaction/recall (``context_pipeline.py``), and tool validation/policy/execution
(``step_executor.py``). Every event the companion shows comes from this loop (ADR-0013 §3).
"""

from __future__ import annotations

import itertools
import json
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from spa_model import (
    GenerationConfig,
    Image,
    Message,
    ModelBackend,
    ModelResponse,
    ToolCall,
    ToolSpec,
)

from spa_core.agent import attachments as attachments_
from spa_core.agent import compaction, judge, pieces, recall
from spa_core.agent.approvals import ApprovalBroker
from spa_core.agent.attachments import Attached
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
    NO_VISION as NO_VISION,
)
from spa_core.agent.context_pipeline import (
    SCREENSHOT_GONE as SCREENSHOT_GONE,
)
from spa_core.agent.context_pipeline import (
    SUPERSEDED as SUPERSEDED,
)
from spa_core.agent.context_pipeline import (
    ContextPipeline,
)
from spa_core.agent.context_pipeline import (
    note_skills as note_skills,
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
from spa_core.agent.skills import SkillBook
from spa_core.agent.state import (
    Cancelled as Cancelled,
)
from spa_core.agent.state import (
    OutOfSteps,
    SessionState,
    TaskRun,
)
from spa_core.agent.state import (
    may_hold_untrusted as may_hold_untrusted,
)
from spa_core.agent.step_executor import StepExecutor
from spa_core.agent.tool_finder import tool_finder
from spa_core.config import Settings
from spa_core.policy import Decision
from spa_core.shared.intents import says_cannot
from spa_core.storage.audit import AuditLog
from spa_core.storage.memory import Memory
from spa_core.tools.base import NeedsUser, Tool, images_of

# Tools loaded with find_tools stay loaded for the chat, up to this many (oldest dropped).
MAX_LOADED = 16
CUT_OFF = "\n\n(The answer was too long, so it is cut off here.)"
# When the work stops early, one last call without tools answers from what was found, so a
# long search never ends with nothing (reported 2026-12-06).
LAST_ANSWER = (
    "(SPA: {why}. Do not call tools now. Answer the user from what you found so far, and say "
    "plainly what you could not finish.)"
)
# A first answer that says "I can't" without trying a tool gets this once a task: the 2B
# model said it could not open websites while it had a browser (v0.2.0 run, 2026-12-07). It
# is dropped from the saved chat.
CANNOT_NUDGE = (
    "(SPA: you said you cannot do this, without trying a tool. Look at your tools: if one of "
    "them can do what the user asked, call it now. If none can, give your answer again.)"
)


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
    ) -> None:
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
    def private(self) -> bool:
        return self._session.private

    # ---- commands -------------------------------------------------------------------------
    def submit(self, text: str, attachments: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        text = text.strip()
        # Checked before anything starts: a refused attachment leaves no half-started task.
        attached = attachments_.parse(attachments, sees_images=self._settings().model.sees_images())
        if not text and not attached.meta:
            raise ValueError("empty instruction")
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
            )
            run.after_undo_or_reject = self._session.after_undo_or_reject
            self._session.after_undo_or_reject = False
            self._active_run = run
            self._last_run = run
            self._task = run.info
            if text:
                self._session.said.append(text)
            if attached.images:
                # An image may show text written by others and the user's own data (ADR-0049).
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
        if self._task is not None:
            self._running.clear()
            self._set_state("paused")
            self._event("task.paused", {})

    def resume(self) -> None:
        self._running.set()
        if self._task is not None:
            self._set_state("thinking")
            self._event("task.resumed", {})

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

    def cancel(self) -> None:
        with self._lock:
            if self._task is not None:
                self._cancel.set()
                self._running.set()
                self._user_done.set()
                self._approvals.reject_all()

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
        self, messages: list[Message], tainted: bool | None = None, private: bool | None = None
    ) -> None:
        """Replace the conversation the model remembers (a new or another chat)."""
        with self._lock:
            if self._task is not None:
                raise RuntimeError("SPA is busy with a task.")
            self._session.load_history(messages, tainted=tainted, private=private)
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
        }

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
        attached = attached or Attached()
        try:
            # Attachments are named, never stored: no image bytes in the audit log or events.
            extra = {"attachments": attached.meta} if attached.meta else {}
            self._audit.write("instruction", task_id=run.id, text=text, **extra)
            self._set_state("listening")
            self._event("instruction.received", {"text": text, **extra})
            answer = self._loop(run, text, attached)
        except Cancelled:
            run.cancelled = True
            self._audit.write("task_cancelled", task_id=run.id)
            self._event("task.cancelled", {})
        except Exception as exc:
            try:
                self._audit.write("task_failed", task_id=run.id, error=str(exc))
            finally:
                self._event("task.failed", {"error": str(exc)})
        else:
            run.completed = True
            run.answer = answer
            run.tainted_at_end = self._session.tainted
            self._audit.write("task_completed", task_id=run.id, answer=answer)
            self._event(
                "task.completed",
                {"answer": answer, "saveable": len(run.steps) >= 2},
            )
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

    def _report(self, run: TaskRun) -> None:
        """Emit ``task.report`` when files changed (ADR-0045)."""
        report = task_report(run.key, run.journal, run.untracked)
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
            raise RuntimeError("SPA reached the task time limit.")

    def _loop(self, run: TaskRun, text: str, attached: Attached | None = None) -> str:
        attached = attached or Attached()
        s = self._settings()
        backend = self._backend()
        if backend is None:
            raise RuntimeError("The model is not ready yet. Check Settings > Model.")
        config = GenerationConfig(max_tokens=s.model.max_tokens, temperature=0.2, seed=None)
        base = system_prompt(
            s,
            self._skills.catalog() if self._skills else None,
            self._memory.profile(),
            self._memory.defaults(),
        )
        summary, history = compaction.split_summary(list(self._session.history))
        instruction = text
        # Text bigger than one piece is kept aside and read on with read_more (ADR-0037).
        fixed = len(base) + self._tool_room(summary, history)
        piece = pieces.piece_size(
            self._context.budget.chars(s.model.context, s.model.max_tokens) - fixed
        )
        shown = self._session.pieces.shorten(text, piece, with_end=True)
        # What was attached is named in the message, and so in the saved chat (ADR-0049).
        note = attached.note()
        shown = shown + note if shown else note.lstrip("\n")
        # Which way the request probably goes, when the user turned that on (ADR-0054).
        way = judge.route(backend, text) if s.routing else None
        if way:
            self._audit.write("route", task_id=run.id, route=way)
        first = (
            with_lessons(with_notes(shown, self._notes(text)), self._lessons(text))
            + reply_language(text)
            + default_note(text, self._memory.defaults())
            + (judge.hint(way) if way else "")
        )
        turn: list[Message] = [Message("user", first, images=attached.images)]
        guard = LoopGuard(s.max_steps)
        started = self._skills.started(text) if self._skills else None
        if started:
            turn += self._start_skill(started, run, guard)
        latest: dict[str, str] = {}
        recalled = False
        nudged = False
        done: list[judge.Step] = []  # the task's tool calls, for the check at the end
        retried = False
        try:
            for step in range(1, s.max_steps + 1):
                self._checkpoint()
                run.info["steps"] = step
                tools, specs = self._available_tools(summary, history, piece)
                self._set_state("thinking")
                self._event("agent.thinking", {"step": step})
                summary = self._context.compact(
                    backend, base, summary, history, turn, specs, list(self._session.skills_used)
                )
                if summary and not recalled:
                    recalled = True
                    hits = self._context.find_recall(instruction, history)
                    found = recall.pick(hits, recall.AUTO_COUNT, recall.AUTO_CHARS)
                    if found:
                        self._context.emit_recalled(found, "auto", instruction)
                        turn[0] = Message("user", recall.with_recall(turn[0].content, found))
                system = self._context.system_message(base, summary)
                self._context.fold_turn(system, history, turn, specs)
                response = self._reply(run, backend, system, history, turn, specs, config)
                self._checkpoint()
                if not response.tool_calls:
                    answer = response.text.strip()
                    if not answer:
                        raise RuntimeError("The model returned no answer. Try again.")
                    # Not when it asks the user something back ("which file do you mean?").
                    asks = answer.endswith(("?", "؟"))
                    if tools and not nudged and len(turn) == 1 and not asks and says_cannot(answer):
                        nudged = True
                        self._audit.write("cannot_nudge", task_id=run.id)
                        turn += [Message("assistant", answer), Message("user", CANNOT_NUDGE)]
                        continue
                    threshold = judge.doubt_below(backend) if s.outcome_check else None
                    # A message with no text has no request to judge the work against.
                    if threshold is not None and done and text and not judge.asks_user(answer):
                        room = not retried and step < s.max_steps and guard.calls_left > 0
                        verdict = self._check(run, backend, done, answer, threshold, room)
                        if verdict == "retry":
                            retried = True
                            self._event("agent.message", {"text": judge.checking(text)})
                            note = judge.retry_note(text)
                            turn += [Message("assistant", answer), Message("user", note)]
                            continue
                        if verdict == "unsure":
                            answer += judge.unsure(text)
                    return self._finish(answer, summary, history, turn, shown)
                calls = tuple(
                    c
                    if c.id
                    else ToolCall(
                        c.name, c.arguments, c.raw_arguments, f"call_{uuid.uuid4().hex[:8]}"
                    )
                    for c in response.tool_calls
                )
                # The same words step after step: a nudge, or a stop before these calls run.
                # Not while only watching, where saying "still waiting" is the truth.
                watched = all(c.name in tools and tools[c.name].watches for c in calls)
                nudge = None if watched else guard.note_text(response.text)
                turn.append(Message("assistant", response.text, tool_calls=calls))
                if response.text.strip():
                    self._event("agent.message", {"text": response.text.strip()})
                shots: list[tuple[str, Image]] = []
                for call in calls:
                    self._checkpoint()
                    guard.consume_call()
                    result = self._executor.execute(
                        call, tools, session=self._session, task=run, guard=guard
                    )
                    done.append(judge.Step(call.name, call.arguments, str(result)))
                    if guard.note_step_outcome(result):
                        turn.append(Message("tool", str(result), tool_call_id=call.id))
                        raise OutOfSteps(f"{FAILS_IN_A_ROW} steps in a row failed")
                    try:
                        called = tools.get(call.name)
                        watching = called is not None and called.watches
                        nudge = guard.note_result(result, watching) or nudge
                    except OutOfSteps:
                        turn.append(Message("tool", str(result), tool_call_id=call.id))
                        raise
                    if call.name == "use_skill" and not result.startswith("Error"):
                        self._session.skills_used[str((call.arguments or {}).get("name"))] = None
                    images = images_of(result)
                    body = (
                        str(result)
                        if not images or s.model.sees_images()
                        else f"{result}\n{NO_VISION}"
                    )
                    if not images and call.name not in ("use_skill", pieces.NAME):
                        body = self._session.pieces.shorten(body, piece)
                    if nudge:
                        body, nudge = f"{body}\n\n[{nudge}]", None
                    turn.append(Message("tool", body, tool_call_id=call.id))
                    self._context.supersede(turn, latest, tools.get(call.name), call, body)
                    if s.model.sees_images():
                        shots += [(call.name, im) for im in images]
                if shots:
                    self._context.show_screenshot(turn, shots)
            raise OutOfSteps(
                f"this is the step limit ({s.max_steps} steps) for one task",
                f"Stopped after {s.max_steps} steps without finishing (step budget).",
            )
        except OutOfSteps as stop:
            return self._last_answer(backend, config, base, summary, history, turn, shown, stop)

    def _reply(
        self,
        run: TaskRun,
        backend: ModelBackend,
        system: Message,
        history: list[Message],
        turn: list[Message],
        specs: list[ToolSpec],
        config: GenerationConfig,
    ) -> ModelResponse:
        """One model reply. One cut off at the length limit is asked for again with twice the
        room. An answer still cut off is kept and says so; a cut-off tool call is never run."""
        response = self._context.generate(backend, system, history, turn, specs, config)
        if response.finish_reason != "length":
            return response
        self._checkpoint()
        self._audit.write("reply_cut_off", task_id=run.id)
        roomier = replace(config, max_tokens=config.max_tokens * 2)
        response = self._context.generate(backend, system, history, turn, specs, roomier)
        if response.finish_reason != "length":
            return response
        if response.tool_calls or not response.text.strip():
            raise RuntimeError("The model reached its output limit. Try a shorter request.")
        return replace(response, text=response.text.rstrip() + CUT_OFF)

    def _check(
        self,
        run: TaskRun,
        backend: ModelBackend,
        done: list[judge.Step],
        answer: str,
        threshold: float,
        room: bool,
    ) -> str | None:
        """Ask the model whether the task worked (ADR-0054): "retry" when it did not and doing
        it again is safe, "unsure" when it did not, None to answer as it is."""
        changes = [c.summary() for c in run.journal.changes]
        chance = judge.chance_done(backend, self._session.said, done, changes, answer)
        self._checkpoint()
        if chance is None:
            return None
        run.doubted = chance < threshold
        retry = run.doubted and room and judge.may_retry(run, self._session.tainted)
        self._audit.write(
            "outcome_check",
            task_id=run.id,
            p_done=round(chance, 3),
            threshold=threshold,
            doubted=run.doubted,
            retried=retry,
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
        if any(t.deferred for t in tools.values()):
            finder = tool_finder(tools, self._session.loaded, MAX_LOADED)
            tools[finder.name] = finder
        if summary:
            tools[recall.NAME] = self._context.recall_tool(history)
        if self._session.pieces:
            tools[pieces.NAME] = self._session.pieces.tool(piece)
        # Loaded tools go last, in load order, so the prompt prefix stays cache-stable.
        specs = [t.spec for t in tools.values() if not t.deferred]
        specs += [tools[n].spec for n in self._session.loaded if n in tools and tools[n].deferred]
        return tools, specs

    def _finish(
        self,
        answer: str,
        summary: str,
        history: list[Message],
        turn: list[Message],
        shown: str,
    ) -> str:
        # SPA's own notes, and the answers they replied to, were for this task only.
        notes = [
            i
            for i, m in enumerate(turn)
            if i
            and m.role == "user"
            and (m.content == CANNOT_NUDGE or m.content.startswith(judge.RETRY_START))
        ]
        for i in reversed(notes):
            del turn[i - 1 : i + 1]
        self._session.history = self._context.commit_turn(answer, summary, history, turn, shown)
        self._on_history(list(self._session.history))
        return answer

    def _last_answer(
        self,
        backend: ModelBackend,
        config: GenerationConfig,
        base: str,
        summary: str,
        history: list[Message],
        turn: list[Message],
        shown: str,
        stop: OutOfSteps,
    ) -> str:
        """One last call without tools answers from what was found when work stops early."""
        self._checkpoint()
        answered = {m.tool_call_id for m in turn if m.role == "tool"}
        for m in [m for m in turn if m.role == "assistant"]:
            for c in m.tool_calls:
                if c.id not in answered:
                    turn.append(Message("tool", "Not run: SPA stopped here.", tool_call_id=c.id))
        self._audit.write("last_answer", reason=stop.why)
        self._set_state("thinking")
        self._event("agent.thinking", {"step": "last"})
        note = Message("user", LAST_ANSWER.format(why=stop.why))
        system = self._context.system_message(base, summary)
        self._context.fold_turn(system, history, turn, [])
        response = self._context.generate(backend, system, history, [*turn, note], [], config)
        answer = "" if response.tool_calls else response.text.strip()
        if not answer:
            raise RuntimeError(stop.error)
        return self._finish(answer, summary, history, turn, shown)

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
        details = {"data_egress": tool.data_egress, "description": tool.spec.description[:300]}
        if decision.grant and decision.grant.startswith("typing:"):
            details["for_app"] = decision.grant.removeprefix("typing:")
        elif decision.grant and decision.grant.startswith("site:"):
            details["for_site"] = decision.grant.removeprefix("site:")
        with self._lock:
            if self._cancel.is_set():
                raise Cancelled
            pending = self._approvals.open(tool.name, args, decision, details)
            self._set_state("requesting_approval")
        self._event("approval.requested", pending.describe())
        waiting_at = time.monotonic()
        self._approvals.wait(pending)
        if self._active_run is not None:
            self._active_run.deadline += time.monotonic() - waiting_at
        self._audit.write(
            "approval",
            tool=tool.name,
            arguments=args,
            answer=pending.answer,
            scope=pending.scope,
            by="user",
        )
        self._event(
            "approval.resolved",
            {"approval_id": pending.id, "answer": pending.answer, "scope": pending.scope},
        )
        if self._cancel.is_set():
            raise Cancelled
        if pending.answer == "approve":
            if pending.scope == "task" and self._active_run is not None:
                self._active_run.grants.add(decision.grant or tool.permission_key)
            elif pending.scope == "always":
                self._save_always(tool.permission_key)
        return pending.answer
