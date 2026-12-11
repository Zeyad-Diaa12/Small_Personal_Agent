"""Single-step tool execution pipeline (ADR-0011, ADR-0012, ADR-0032, ADR-0045).

Every tool call goes through one unbypassable sequence:
1. Tool lookup, JSON schema validation, and ``tool.prepare``;
2. Duplicate-call loop guard;
3. Permission policy check, clarification, and user approval when needed;
4. Execution inside the file-change ``Journal`` (plus ``NeedsUser`` wait);
5. Tag shielding, timing/audit logging, companion events, and failure counting.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import jsonschema
from spa_model import ToolCall

from spa_core.agent.guards import LoopGuard
from spa_core.agent.recovery import RecoveryAdvisor
from spa_core.agent.state import Cancelled, OutOfSteps, SessionState, StepTrace, TaskRun
from spa_core.agent.verifier import verify_step
from spa_core.config import Settings
from spa_core.policy import Decision, Grants, addresses, decide
from spa_core.shared.paths import is_inside, normalize
from spa_core.shared.text import shield
from spa_core.storage.audit import AuditLog
from spa_core.storage.memory import Memory
from spa_core.tools.base import NeedsUser, Tool, ToolFailed, ToolText, images_of
from spa_core.tools.changes import recording


def shielded(result: str) -> str:
    """A tool result with fake ``<skill>`` blocks made inert, keeping attached images."""
    text = shield(str(result))
    return ToolText(text, images_of(result)) if images_of(result) else text


def _reads_outside(tool: Tool, args: dict[str, Any], allowed: list[str]) -> bool:
    """Whether the call reads a file outside the allowed folders (it may come from anyone)."""
    folders = [Path(f) for f in allowed]
    return any(not any(is_inside(normalize(p), f) for f in folders) for p in tool.reads(args))


class StepExecutor:
    """Validates, policy-checks, approves, runs, journals, and audits one tool call."""

    def __init__(
        self,
        *,
        settings: Callable[[], Settings],
        audit: AuditLog,
        memory: Memory,
        emit_task: Callable[[str, dict[str, Any]], None],
        set_state: Callable[[str], None],
        checkpoint: Callable[[], None],
        ask_approval: Callable[[Tool, dict[str, Any], Decision], str],
        wait_for_user: Callable[[NeedsUser], str],
        user_words: Callable[[], str],
    ) -> None:
        self._settings = settings
        self._audit = audit
        self._memory = memory
        self._emit_task = emit_task
        self._set_state = set_state
        self._checkpoint = checkpoint
        self._ask_approval = ask_approval
        self._wait_for_user = wait_for_user
        self._user_words = user_words
        self._advisor = RecoveryAdvisor(memory)

    def execute(
        self,
        call: ToolCall,
        tools: dict[str, Tool],
        *,
        session: SessionState,
        task: TaskRun | None,
        guard: LoopGuard,
    ) -> str:
        """Run ``call`` through validation, policy, approval, execution, and loop guards."""
        tool = tools.get(call.name)
        if tool is None:
            return self._refuse(call, guard, f"Error: there is no tool named {call.name!r}.")
        if call.arguments is None:
            return self._refuse(call, guard, "Error: invalid arguments: not a JSON object.")
        try:
            jsonschema.validate(call.arguments, tool.spec.input_schema)
        except jsonschema.ValidationError as exc:
            return self._refuse(call, guard, f"Error: invalid arguments: {exc.message}")

        try:
            args = tool.prepare(call.arguments)
        except (ToolFailed, OSError, ValueError) as exc:
            return self._refuse(call, guard, f"Error: {exc}")

        s = self._settings()
        if tool.server_identity and not any(
            m.enabled and m.identity() == tool.server_identity for m in s.mcp_servers
        ):
            return self._invalid(call, "Error: the MCP server configuration changed.")

        try:
            duplicate = guard.check_duplicate_call(call, watching=tool.watches)
        except OutOfSteps as stop:
            self._audit.write(
                "tool_refused",
                task_id=task.id if task is not None else None,
                tool=call.name,
                arguments=call.arguments,
                reason="repeat",
            )
            self._emit_task(
                "tool.failed",
                {
                    "tool": call.name,
                    "preview": stop.error[:300],
                    "companion_state": tool.companion_state,
                },
            )
            raise
        if duplicate is not None:
            self._audit.write(
                "tool_refused",
                task_id=task.id if task is not None else None,
                tool=call.name,
                arguments=call.arguments,
                reason="repeat",
            )
            self._emit_task(
                "tool.failed",
                {
                    "tool": call.name,
                    "preview": duplicate[:300],
                    "companion_state": tool.companion_state,
                },
            )
            return duplicate

        result = self._checked(call, tool, args, s, session=session, task=task, guard=guard)
        guard.record_call_result(call, result)
        return result

    def _checked(
        self,
        call: ToolCall,
        tool: Tool,
        args: dict[str, Any],
        s: Settings,
        *,
        session: SessionState,
        task: TaskRun | None,
        guard: LoopGuard,
    ) -> str:
        """The policy check, approval card if needed, and guarded execution."""
        task_id = task.id if task is not None else None
        task_grants = task.grants if task is not None else set()
        rejected = task.rejected if task is not None else set()

        grants = Grants(always=set(s.always_allow), task=task_grants)
        decision = decide(
            tool,
            args,
            allowed_folders=s.allowed_folders,
            overrides=s.risk_overrides,
            grants=grants,
            mode=s.approval_mode,
            tainted=session.tainted,
            trusted_sources=frozenset(
                m.identity() for m in s.mcp_servers if m.enabled and m.trusted_for_auto
            ),
            private=session.private,
            read_text=session.read_text,
            user_words=self._user_words(),
            # This task's message; one with only an attachment says nothing.
            latest_words=str(task.info.get("instruction", "")) if task else None,
            # Apps the user chose as defaults count as named (ADR-0044).
            chosen_apps="\n".join(d["app"] for d in self._memory.defaults() if d["app"]),
            profile_values=self._profile_values() if session.tainted else (),
            tool_approvals=s.tool_approvals,
            seen_addresses=self._seen_addresses(session),
            initiator=task.initiator if task else "user",
        )
        key = decision.clarify_key
        if decision.action != "deny" and decision.clarify and key and key not in session.clarified:
            # A question for the user in chat before any card (ADR-0027 note), or a hint
            # from their own words (ADR-0042 note): once, then the call goes its way.
            session.clarified.add(key)
            self._audit.write(
                "tool_check",
                task_id=task_id,
                tool=tool.name,
                arguments=call.arguments,
                decision="clarify",
                risk=decision.risk,
                reason=decision.reason,
                rule=decision.rule,
            )
            return decision.clarify
        if decision.action == "ask" and tool.permission_key in rejected:
            # A small model retries a rejected action with new arguments; the user's no
            # stands for the rest of the task (ADR-0012 note, 2026-12-05).
            decision = Decision(
                "deny",
                decision.risk,
                "you rejected this action earlier in this task",
                rule="rejected_in_task",
            )
        self._audit.write(
            "tool_check",
            task_id=task_id,
            tool=tool.name,
            arguments=call.arguments,
            decision=decision.action,
            risk=decision.risk,
            reason=decision.reason,
            rule=decision.rule,
        )
        if decision.action == "deny":
            self._emit_task("tool.blocked", {"tool": tool.name, "reason": decision.reason})
            return guard.record_failure(
                tool.name,
                f"Error: blocked by SPA's safety policy: {decision.reason}. Do not retry.",
            )
        approved_by = "auto" if decision.reason == "auto mode" else "policy"
        if decision.action == "ask":
            shown = {k: v for k, v in args.items() if not k.startswith("_")}
            answer = self._ask_approval(tool, shown, decision)
            if answer != "approve":
                rejected.add(tool.permission_key)
                session.after_undo_or_reject = True
                return (
                    "The user rejected this action. Do not try to do it another way: tell the "
                    "user what you could not do."
                )
            approved_by = "user"
            # The user saw the call, so its addresses are no longer from nowhere.
            agreed = addresses.in_call(list(map(str, shown.values()))).keys()
            session.addresses |= agreed
            session.guessed -= agreed

        self._checkpoint()
        if tool.server_identity and not any(
            m.enabled and m.identity() == tool.server_identity for m in self._settings().mcp_servers
        ):
            return self._invalid(call, "Error: the MCP server configuration changed.")
        self._set_state("tool_use")
        self._emit_task(
            "tool.started",
            {
                "tool": tool.name,
                "arguments": call.arguments,
                "risk": decision.risk,
                "companion_state": tool.companion_state,
                "source": tool.source,
            },
        )
        if tool.untrusted or _reads_outside(tool, args, s.allowed_folders):
            session.tainted = True
        if tool.private(args) or tool.reads(args):
            session.private = True
        if tool.reads_text:
            session.read_text = True

        started_at = time.monotonic()
        verified = True
        try:
            self._checkpoint()
            # Something the user's message did not ask for, with no card approved: the tool
            # may do something smaller instead (ADR-0036 note).
            instead = (
                tool.unasked(args, str(task.info.get("instruction", "")))
                if task is not None and approved_by != "user"
                else None
            )
            try:
                if instead is not None:
                    result = instead
                elif task is not None:
                    with recording(task.journal):  # file changes, for Undo task (ADR-0045)
                        result = tool.run(args)
                else:
                    result = tool.run(args)
            except NeedsUser as need:
                result = self._wait_for_user(need)
            finally:
                if task is not None:
                    task.untracked.note(tool, args, decision.risk)
                    # Only looking and undoable file changes can safely happen twice. A tool
                    # the user marked as read only still counts as what it says it is.
                    looked = tool.risk == decision.risk == "read_only"
                    if not looked and not tool.records_changes:
                        task.repeatable = False
            if tool.private(args):  # asked again: where the call ended up (a redirect, a click)
                session.private = True
            # What came back counts as seen, but never what the model made up and put into
            # a call: a search or a saved file can repeat it back (ADR-0055).
            put_in = addresses.in_text(json.dumps(call.arguments, ensure_ascii=False))
            known = self._seen_addresses(session) | addresses.in_text(self._user_words())
            session.guessed |= put_in - known
            session.addresses |= addresses.in_text(str(result)) - session.guessed
            if tool.name != "use_skill":  # only use_skill's own block is a skill (ADR-0032)
                result = shielded(result)
            check = verify_step(tool, args, str(result))
            if check.ok:
                ok = True
            else:
                verified = False
                ok = False
                result = check.error_text(str(result))
                self._audit.write(
                    "step_verification_failed",
                    task_id=task_id,
                    tool=tool.name,
                    detail=check.detail,
                )
        except Cancelled:
            raise
        except ToolFailed as exc:
            result, ok = str(exc), False
        except Exception as exc:
            result, ok = f"Error: {type(exc).__name__}: {exc}", False

        duration_ms = int((time.monotonic() - started_at) * 1000)
        error_category = ""
        error_signature = ""
        applied_fix_id: int | None = None
        raw_error = str(result) if not ok else ""
        if not ok:
            classified, result, applied_fix_id = self._advisor.advise(
                tool.name, raw_error, memory_paused=s.memory_paused
            )
            error_category = classified.category
            error_signature = classified.signature
            if task is not None and applied_fix_id is not None:
                task.applied_fixes.append(applied_fix_id)

        if task is not None:
            task.steps.append(
                StepTrace(
                    tool=tool.name,
                    args_preview=_preview_args(call.arguments),
                    ok=ok,
                    duration_ms=duration_ms,
                    error_category=error_category,
                    error_signature=error_signature,
                    error_preview=raw_error[:240],
                    verified=verified,
                    applied_fix_id=applied_fix_id,
                )
            )
            if ok and tool.name == "use_skill":
                skill_name = str((call.arguments or {}).get("name") or "")
                if skill_name and skill_name not in task.skills_used:
                    task.skills_used.append(skill_name)

        self._audit.write(
            "tool_result",
            task_id=task_id,
            tool=tool.name,
            ok=ok,
            approved_by=approved_by,
            duration_ms=duration_ms,
            result=str(result),
            images=len(images_of(result)),  # never the images themselves
        )
        self._emit_task(
            "tool.finished" if ok else "tool.failed",
            {
                "tool": tool.name,
                "preview": (result if ok else raw_error)[:300],
                "companion_state": tool.companion_state,
            },
        )
        if ok:
            return result
        # Identical failures are counted by the error alone; the model also gets the hint.
        return guard.record_failure(tool.name, raw_error, shown=result)

    def _seen_addresses(self, session: SessionState) -> frozenset[str]:
        """Addresses from tool results, About you, saved facts and default apps."""
        known = (*self._profile_values(), *(d["app"] for d in self._memory.defaults() if d["app"]))
        return frozenset(session.addresses | addresses.in_text("\n".join(known)))

    def _profile_values(self) -> tuple[str, ...]:
        """The About you values and saved facts, to spot them in what a call sends."""
        values = [v for v in self._memory.profile().values() if v]
        return (*values, *(str(f["text"]) for f in self._memory.all()))

    def _refuse(self, call: ToolCall, guard: LoopGuard, message: str) -> str:
        """A call that cannot run. The exact same bad call over and over is a loop like any
        other; a corrected one is looked at again."""
        repeated = guard.check_duplicate_call(call)
        if repeated is not None:
            return repeated
        result = self._invalid(call, message)
        guard.record_call_result(call, result)
        return result

    def _invalid(self, call: ToolCall, message: str) -> str:
        self._audit.write("tool_invalid", tool=call.name, arguments=call.arguments, error=message)
        self._emit_task("tool.failed", {"tool": call.name, "preview": message})
        return message


def _preview_args(arguments: dict[str, Any] | None) -> str:
    """Compact one-line summary of call arguments for step traces (<= 160 chars)."""
    if not arguments:
        return ""
    parts: list[str] = []
    for k, v in arguments.items():
        if str(k).startswith("_"):
            continue
        text = str(v).replace("\n", " ")
        if len(text) > 50:
            text = text[:47] + "..."
        parts.append(f"{k}={text}")
    out = ", ".join(parts)
    return out[:160]
