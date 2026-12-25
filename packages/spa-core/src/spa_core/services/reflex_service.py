"""The fast path: SPA's own commands and enabled reflexes, run without the model (ADR-0061)."""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from spa_core.agent import Agent
from spa_core.agent.chats import ChatSession
from spa_core.agent.ending import TaskEnd, closing_note, end_of
from spa_core.agent.reflex import ReflexCompiler, SlashCommands, Step, run_steps
from spa_core.agent.state import Action
from spa_core.config import Settings
from spa_core.policy import Decision, Grants, decide, prepare_checked
from spa_core.shared.paths import is_inside
from spa_core.storage.audit import AuditLog
from spa_core.tools.base import Tool, ToolFailed
from spa_core.tools.registry import ToolRegistry


class ReflexService:
    """Runs a typed request as fixed steps where it can, and leaves the rest to the agent."""

    def __init__(
        self,
        *,
        agent: Agent,
        reflexes: ReflexCompiler,
        slash: SlashCommands,
        tools: ToolRegistry,
        chats: ChatSession,
        get_settings: Callable[[], Settings],
        audit: AuditLog,
        emit: Callable[[str, dict[str, Any]], None],
        agent_event: Callable[[str, dict[str, Any]], None],
    ) -> None:
        self._agent = agent
        self._reflexes = reflexes
        self._slash = slash
        self._tools = tools
        self._chats = chats
        self._get_settings = get_settings
        self._audit = audit
        self._emit = emit
        self._agent_event = agent_event
        self._lock = threading.Lock()  # one reflex at a time

    @property
    def running(self) -> bool:
        """Whether a reflex is running now: background work waits for it, as for a task."""
        return self._lock.locked()

    def fast_path(
        self, text: str, attachments: list[dict[str, Any]] | None
    ) -> dict[str, Any] | None:
        """Handle ``text`` without the model when it is one of SPA's commands or matches an
        enabled reflex; None hands the original message and attachments to the agent."""
        if attachments:
            # Fixed steps only see the typed command. The agent owns attachment handling,
            # including the ephemeral selection and Summon initiator (ADR-0059).
            return None
        try:
            slash = self._slash.run(text)
        except (ValueError, RuntimeError) as exc:
            command = " ".join(text.split()).casefold()
            return {"task_id": None, "fast_path": "slash", "command": command, "error": str(exc)}
        if slash is not None:
            return {"task_id": None, "fast_path": "slash", **slash}
        if self._agent.stopped or self._agent.busy:
            return None
        found = self._reflexes.match(text)
        if found is None:
            return None
        reflex, steps = found
        with self._lock:
            return self._run_reflex(text, reflex, steps)

    def _reflex_check(
        self, text: str, trust: dict[str, bool] | None = None
    ) -> Callable[[Tool, dict[str, Any]], Decision]:
        s = self._get_settings()
        state = trust if trust is not None else self._chat_marks()

        def check(tool: Tool, args: dict[str, Any]) -> Decision:
            return decide(
                tool,
                args,
                allowed_folders=list(s.allowed_folders),
                overrides=dict(s.risk_overrides),
                grants=Grants(always=set(s.always_allow)),
                mode=s.approval_mode,
                tainted=state["tainted"],
                private=state["private"],
                read_text=state["read_text"],
                trusted_sources=frozenset(
                    m.identity() for m in s.mcp_servers if m.enabled and m.trusted_for_auto
                ),
                user_words=text,
                latest_words=text,
                tool_approvals=dict(s.tool_approvals),
                initiator="user",
            )

        return check

    def _chat_marks(self) -> dict[str, bool]:
        """What the policy needs to know about the chat a reflex runs in (ADR-0057)."""
        agent = self._agent
        return {"tainted": agent.tainted, "private": agent.private, "read_text": agent.read_text}

    def _run_reflex(
        self, text: str, reflex: dict[str, Any], steps: list[Step]
    ) -> dict[str, Any] | None:
        skill = str(reflex["skill"])
        tools = {t.name: t for t in self._tools.enabled()}
        trust = self._chat_marks()
        check = self._reflex_check(text, trust)

        def would_run(step: Step) -> bool:
            tool = tools.get(step.tool)
            if tool is None:
                return False
            try:
                args = prepare_checked(tool, dict(step.args))
            except (ToolFailed, OSError, ValueError):
                return False  # the model meets the refusal or the error and can say so
            return check(tool, args).action == "allow"

        if not all(map(would_run, steps)):  # what would ask goes to the model, which asks
            self._reflexes.fell_back(skill)
            return None
        allowed = [Path(f) for f in self._get_settings().allowed_folders]

        def on_step_done(tool: Tool, args: dict[str, Any]) -> None:
            reads = [Path(p) for p in tool.reads(args)]
            if tool.untrusted or any(not any(is_inside(r, f) for f in allowed) for r in reads):
                trust["tainted"] = True
            if tool.private(args) or reads:
                trust["private"] = True
            if tool.reads_text:
                trust["read_text"] = True

        key = uuid.uuid4().hex[:12]
        task_id = f"reflex-{key}"
        self._agent_event("instruction.received", {"task_id": task_id, "text": text})
        chat_id = self._chats.active
        outcome = run_steps(
            steps,
            tools,
            check=check,
            on_change=lambda change: self._chats.record_change(key, change, chat_id),
            on_step_done=on_step_done,
            prepare_step=prepare_checked,
        )
        self._audit.write(
            "reflex_ran", skill=skill, ok=outcome.ok, steps=len(outcome.ran), why=outcome.why
        )
        if outcome.sign_in is not None:
            # The model would meet the same refusal, so the task ends here. It says nothing
            # about the reflex.
            ended = end_of(outcome.sign_in)
            done = [
                Action("", s["tool"], state="ok") for s in outcome.ran if s["risk"] != "read_only"
            ]
            note = closing_note(ended, done, text)
            self._agent_event("agent.message", {"task_id": task_id, "text": note})
            self._agent_event(
                "task.failed", {"task_id": task_id, "error": ended.why, "end": ended.to_event()}
            )
            return {
                "task_id": task_id,
                "fast_path": "reflex",
                "skill": skill,
                "undo_key": key,
                "error": ended.why,
            }
        if not outcome.ok:
            self._reflexes.fell_back(skill)
            ended = TaskEnd("error", f"The {skill} reflex stopped.")
            mutated = any(s.get("risk") != "read_only" for s in outcome.ran)
            if mutated:
                note = (
                    f"The {skill} reflex stopped after changing files ({outcome.why}). "
                    "Use Undo if you want to revert those changes."
                )
                self._agent_event(
                    "task.failed", {"task_id": task_id, "error": note, "end": ended.to_event()}
                )
                return {
                    "task_id": task_id,
                    "fast_path": "reflex",
                    "skill": skill,
                    "undo_key": key,
                    "error": note,
                }
            note = f"The {skill} reflex stopped ({outcome.why}); SPA's model takes over."
            self._agent_event(
                "task.failed", {"task_id": task_id, "error": note, "end": ended.to_event()}
            )
            # The model wakes only because a check failed before any side effects ran.
            return self._agent.submit(text)
        done = f"Done with the {skill} reflex, without the model ({len(outcome.ran)} steps)."
        last = str(outcome.ran[-1]["result"]) if outcome.ran else ""
        if last:  # what the last step found or did, as the tool said it
            done = f"{done}\n\n{last}"
        self._agent_event("agent.message", {"task_id": task_id, "text": done})
        self._agent_event("task.completed", {"task_id": task_id, "end": TaskEnd("done").to_event()})
        self._emit("reflex.ran", {"skill": skill, "task_id": task_id, "undo_key": key})
        return {"task_id": task_id, "fast_path": "reflex", "skill": skill, "undo_key": key}
