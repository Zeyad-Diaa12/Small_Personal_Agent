"""Single-step tool execution pipeline (ADR-0011, ADR-0012, ADR-0032, ADR-0045).

Every tool call goes through one unbypassable sequence:
1. Tool lookup, JSON schema validation, and ``tool.prepare``;
2. Duplicate-call loop guard;
3. Permission policy check, clarification, and user approval when needed;
4. Execution inside the file-change ``Journal`` (plus ``NeedsUser`` wait);
5. Tag shielding, timing/audit logging, companion events, and failure counting.
"""

from __future__ import annotations

import copy
import json
import time
from collections.abc import Callable
from pathlib import Path, PureWindowsPath
from typing import Any

import jsonschema
from spa_model import ToolCall

from spa_core.agent.approvals import action_digest
from spa_core.agent.ending import NOT_RUN
from spa_core.agent.guards import CircuitBreaker, LoopGuard
from spa_core.agent.recovery import (
    RecoveryAdvisor,
    classify_error,
    is_outage,
    may_read_again,
    tried_twice,
)
from spa_core.agent.service_task import discovery
from spa_core.agent.state import (
    Action,
    Cancelled,
    OutOfSteps,
    OutOfTime,
    SessionState,
    StepTrace,
    TaskRun,
)
from spa_core.agent.tool_finder import parameters, rank
from spa_core.agent.verifier import (
    chosen_item,
    commit_scope,
    requires_receipt,
    unchanged_click,
    verify_step,
)
from spa_core.config import Settings
from spa_core.policy import Decision, Grants, Refused, addresses, decide, prepare_checked
from spa_core.shared.paths import is_inside, normalize
from spa_core.shared.text import shield
from spa_core.shared.urls import url_host
from spa_core.storage.audit import AuditLog
from spa_core.storage.memory import Memory
from spa_core.storage.redact import scrub, scrub_value, size_and_hash
from spa_core.tools.base import (
    EffectUnknown,
    ErrorKind,
    NeedsUser,
    SignInEnded,
    Tool,
    ToolFailed,
    ToolText,
    entered_by,
    images_of,
    is_confirmed,
    is_outside,
    limit_of,
    sent_by,
    window_of,
)
from spa_core.tools.changes import recording

TARGET_CHARS = 60
READ_AGAIN_S = 1.0  # the short wait before a failed read is tried once more (ADR-0075)


def shielded(result: str) -> str:
    """A tool result with fake ``<skill>`` blocks made inert, keeping images and receipt."""
    text = shield(str(result))
    images, confirmed = images_of(result), is_confirmed(result)
    return ToolText(text, images, confirmed=confirmed) if (images or confirmed) else text


def _duplicate_batch_arg(args: dict[str, Any]) -> tuple[str, int, int] | None:
    """Detect repeated identical objects in a list argument (e.g. an SLM emitting multiple
    copies of the same send action in one batch tool call)."""
    for key, value in args.items():
        if key.startswith("_") or not isinstance(value, list) or len(value) < 2:
            continue
        if not all(isinstance(item, dict) for item in value):
            continue
        seen: set[str] = set()
        for item in value:
            seen.add(json.dumps(item, sort_keys=True, ensure_ascii=False, default=str))
        if len(seen) < len(value):
            return key, len(value), len(seen)
    return None


def _says(mark: Callable[[dict[str, Any]], Any], args: dict[str, Any]) -> bool:
    """What a tool says about a call; a mark that cannot be read counts as set (ADR-0073)."""
    try:
        return bool(mark(args))
    except Exception:
        return True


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
        keep_action: Callable[[str, Action], None] = lambda task, action: None,
    ) -> None:
        """``keep_action`` keeps a step with its chat before it runs and again once it has, so
        that not even a crash loses it (ADR-0075)."""
        self._settings = settings
        self._audit = audit
        self._memory = memory
        self._emit_task = emit_task
        self._set_state = set_state
        self._checkpoint = checkpoint
        self._ask_approval = ask_approval
        self._wait_for_user = wait_for_user
        self._user_words = user_words
        self._keep_action = keep_action
        self._advisor = RecoveryAdvisor(memory)
        self._breaker = CircuitBreaker()

    @staticmethod
    def _breaker_key(tool: Tool, args: dict[str, Any]) -> str | None:
        """What repeated outages pause: a connected server, or a built-in tool for the site the
        call names, so one bad site leaves the others open."""
        if tool.server_identity:
            return f"mcp:{tool.source or tool.server_identity}"
        if tool.data_egress and tool.source == "builtin":
            host = url_host(str(args.get("url") or ""))
            return f"{tool.name}:{host}" if host else tool.name
        return None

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
            choices = [n for n in rank(call.name, tools) if task is None or task.may_use(n)][:4]
            hint = " Available names: " + ", ".join(choices) + "." if choices else ""
            if "find_tools" in tools:
                hint += " Search find_tools before switching to a different approach."
            return self._refuse(call, guard, f"Error: there is no tool named {call.name!r}." + hint)
        # A skill's list, checked where a call runs and before any card (ADR-0079).
        if task is not None and not task.may_use(call.name):
            return self._refuse(call, guard, _left_out(call.name, tools, task))
        if call.arguments is None:
            msg = "Error: invalid arguments: not a JSON object."
            if task is not None:
                task.note_schema_mistake(call.name, msg)
            return self._refuse(call, guard, msg)
        try:
            jsonschema.validate(call.arguments, tool.spec.input_schema)
        except jsonschema.ValidationError as exc:
            path = exc.json_path[:160]
            # The model's message can repeat the value; the log names the rule only.
            logged = f"Error: invalid arguments at {path} ({exc.validator}). Nothing ran."
            shape = parameters(exc.schema) if isinstance(exc.schema, dict) else ""
            if not shape:
                shape = parameters(tool.spec.input_schema)
            hint = f" Parameters for {call.name}: {shape}." if shape else ""
            detail = exc.message[:250]
            if exc.validator in ("type", "enum"):
                detail = f"expected {exc.validator}: {str(exc.validator_value)[:200]}"
            message = f"Error: invalid arguments at {path}: {detail}.{hint} Nothing ran."
            if task is not None:
                task.note_schema_mistake(call.name, f"at {path}: {detail}")
            return self._refuse(call, guard, shield(message), logged=logged)

        if (
            tool.risk != "read_only"
            and not tool.declared_read
            and (dup := _duplicate_batch_arg(call.arguments)) is not None
        ):
            key, total, unique = dup
            message = (
                f"Error: '{key}' contains {total} entries with only {unique} distinct item(s) "
                "(identical duplicates). Pass each distinct action only once. Nothing ran."
            )
            if task is not None:
                task.note_schema_mistake(call.name, f"duplicate entries in '{key}'")
            return self._refuse(call, guard, message)

        try:
            args = prepare_checked(tool, call.arguments)
        except Refused as exc:
            d = exc.decision
            self._audit.write(
                "tool_check",
                task_id=task.id if task is not None else None,
                tool=tool.name,
                arguments=call.arguments,
                decision=d.action,
                risk=d.risk,
                reason=d.reason,
                rule=d.rule,
            )
            return self._blocked(tool, d.reason, guard)
        except (ToolFailed, OSError, ValueError) as exc:
            # A tool that brings in outside text may quote it in why it could not prepare.
            logged = f"Error: {type(exc).__name__} while preparing." if tool.untrusted else None
            return self._refuse(call, guard, f"Error: {exc}", logged=logged)
        except (Cancelled, OutOfTime):
            raise
        except Exception as exc:
            return self._unchecked(tool, exc, task.id if task is not None else None, guard)

        s = self._settings()
        if tool.server_identity and not any(
            m.enabled and m.identity() == tool.server_identity for m in s.mcp_servers
        ):
            return self._invalid(call, "Error: the MCP server configuration changed.")
        breaker_key = self._breaker_key(tool, args)
        if breaker_key is not None and (tripped := self._breaker.check(breaker_key)):
            self._audit.write(
                "circuit_open",
                task_id=task.id if task is not None else None,
                tool=call.name,
                breaker=breaker_key,
            )
            self._emit_task(
                "tool.failed",
                {
                    "tool": call.name,
                    "preview": scrub(tripped)[:300],
                    "companion_state": tool.companion_state,
                },
            )
            return guard.record_failure(call.name, tripped)

        try:
            return self._let_through(
                call, tool, args, s, breaker_key, session=session, task=task, guard=guard
            )
        finally:
            # A refusal, a no, Stop or an error says nothing about the site: without this a
            # half-open probe that ends so would hold the only slot for the rest of the run.
            if breaker_key is not None:
                self._breaker.release(breaker_key)

    def _let_through(
        self,
        call: ToolCall,
        tool: Tool,
        args: dict[str, Any],
        s: Settings,
        breaker_key: str | None,
        *,
        session: SessionState,
        task: TaskRun | None,
        guard: LoopGuard,
    ) -> str:
        """The loop guards, then the checked run of a call the breaker let through."""
        selection = (
            args.get("_selection") if call.name in ("computer__click", "browser_click") else None
        )
        identity = guard.about(commit_scope(tool, args) or guard.call_signature(call))
        try:
            duplicate = (
                guard.check_write(identity)
                or guard.check_selection(selection, call.name)
                or guard.check_duplicate_call(call, watching=tool.watches)
            )
        except OutOfSteps as stop:
            stop.logged = True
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
                    "preview": scrub(stop.error)[:300],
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
                    "preview": scrub(duplicate)[:300],
                    "companion_state": tool.companion_state,
                },
            )
            return duplicate

        traced = len(task.steps) if task else 0
        tries: list[bool] = []  # one entry once the tool ran a second time
        result = self._checked(
            call, tool, args, s, breaker_key, session=session, task=task, guard=guard, tries=tries
        )
        last_step = task.steps[-1] if task is not None and len(task.steps) > traced else None
        succeeded = last_step is not None and last_step.ok
        if last_step is not None and last_step.uncertain_effect:
            guard.uncertain(identity)
        if last_step is not None and not succeeded and last_step.error_category == "STALE_STATE":
            guard.invalidate_observations()
        observation = succeeded and tool.risk == "read_only"
        if succeeded and not observation:
            guard.after_change(selection)
            guard.chose(chosen_item(tool, args, result))
        guard.record_call_result(call, result, observation=observation)
        return tried_twice(result, succeeded) if tries else result

    def _run_tool(
        self,
        tool: Tool,
        args: dict[str, Any],
        s: Settings,
        task: TaskRun | None,
        tries: list[bool],
    ) -> str:
        """``tool.run``, and once more after a short wait when a read of SPA's own failed in a way
        that is safe to repeat (ADR-0075). The call keeps its approval and its arguments; the
        second try is a step of the task. Stop or the time limit ends it with the first failure."""
        again = copy.deepcopy(args)
        try:
            return tool.run(args)
        except ToolFailed as first:
            no_step_left = task is not None and task.info["steps"] >= s.max_steps
            if no_step_left or not may_read_again(tool, first):
                raise
            try:
                self._checkpoint()
                self._say_again(tool, task)
                time.sleep(READ_AGAIN_S)
                self._checkpoint()
            except (Cancelled, OutOfTime):
                raise first from None  # the step is settled; the next check ends the task
            tries.append(True)
            return tool.run(again)

    def _say_again(self, tool: Tool, task: TaskRun | None) -> None:
        """Count, log and show the second try."""
        if task is not None:
            task.info["steps"] += 1
        task_id = task.id if task is not None else None
        self._audit.write("repair", task_id=task_id, repair="read_again", tool=tool.name)
        said = f"Trying again: {tool.name} did not work the first time."
        self._emit_task("agent.message", {"text": said, "intermediate": True})

    def _checked(
        self,
        call: ToolCall,
        tool: Tool,
        args: dict[str, Any],
        s: Settings,
        breaker_key: str | None,
        *,
        session: SessionState,
        task: TaskRun | None,
        guard: LoopGuard,
        tries: list[bool],
    ) -> str:
        """The policy check, approval card if needed, and guarded execution."""
        task_id = task.id if task is not None else None
        task_grants = task.grants if task is not None else set()
        rejected = task.rejected if task is not None else set()

        grants = Grants(always=set(s.always_allow), task=task_grants)
        try:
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
                discovery_request=task.discovery_request if task else "",
                # Apps the user chose as defaults count as named (ADR-0044).
                chosen_apps="\n".join(d["app"] for d in self._memory.defaults() if d["app"]),
                profile_values=self._profile_values() if session.tainted else (),
                tool_approvals=s.tool_approvals,
                seen_addresses=self._seen_addresses(session),
                initiator=task.initiator if task else "user",
                attached=tuple(session.attached),
            )
        except (Cancelled, OutOfTime):
            raise
        except Exception as exc:
            return self._unchecked(tool, exc, task_id, guard)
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
        if (
            decision.insist
            and decision.action == "allow"
            and decision.rule != "decide_user_tool_approval"
            and s.approval_mode != "auto"
        ):
            # Told to ask the user, the model made the same call again: then SPA asks, also for
            # a tool the user always allows, unless they set it to never ask (ADR-0066).
            decision = Decision(
                "ask", decision.risk, decision.insist, ("once",), rule="steer_insisted"
            )
        if decision.action == "ask" and rejected & {tool.permission_key, decision.grant}:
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
            return self._blocked(tool, decision.reason, guard)
        approved_by = "auto" if decision.reason == "auto mode" else "policy"
        approved_digest = ""
        if decision.action == "ask":
            shown = tool.shown_args(args)
            approved_digest = action_digest(tool, args, decision.risk, s.approval_mode)
            try:
                answer = self._ask_approval(tool, args, decision)
            except ToolFailed as exc:  # what the card would show is no longer so
                return self._refuse(call, guard, str(exc))
            if answer != "approve":
                rejected.add(tool.permission_key)
                if decision.grant:  # a no to working in an app is a no to all of it
                    rejected.add(decision.grant)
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
        if approved_digest:
            live_digest = action_digest(tool, args, decision.risk, self._settings().approval_mode)
            if live_digest != approved_digest:
                self._audit.write(
                    "approval_drift",
                    task_id=task_id,
                    tool=tool.name,
                    expected=approved_digest,
                    actual=live_digest,
                )
                self._emit_task(
                    "tool.blocked",
                    {"tool": tool.name, "reason": "approved action changed before execution"},
                )
                return guard.record_failure(
                    tool.name,
                    "Error: the approved action changed before execution. Nothing ran.",
                )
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
        # The last look at Stop and the time limit. From here the step may have happened; what
        # ends the task before is never this tool's error.
        try:
            self._checkpoint()
        except (Cancelled, OutOfTime):
            self._emit_task(
                "tool.failed",
                {
                    "tool": tool.name,
                    "preview": NOT_RUN,
                    "companion_state": tool.companion_state,
                },
            )
            raise
        outside = tool.untrusted or _says(tool.outside, args)
        if outside or _says(lambda a: _reads_outside(tool, a, s.allowed_folders), args):
            session.tainted = True
        reads, private = _says(tool.reads, args), _says(tool.private, args)
        if private or reads:
            session.private = True
        if tool.reads_text:
            session.read_text = True

        started_at = time.monotonic()
        # Dispatch is not a receipt for an external commit. A server with no
        # trusted postcondition must not silently certify its own success.
        lookup = discovery(tool)
        external = requires_receipt(tool, args, decision.risk)
        verified = True
        sent = ""  # what a press may have sent, as far as the adapter saw
        window, entered = 0, 0  # the app window acted in; the same one when text went into it
        limit: frozenset[str] | None = None  # what a loaded skill leaves the task (ADR-0079)
        said = ""  # an error SPA wrote itself, which the log may keep (ADR-0073)
        kind: ErrorKind | None = None  # what SPA knows the failure to be (ADR-0075)
        ended: SignInEnded | None = None  # nothing the model can do about this one
        # Only looking has no effect. A server's own word that a tool only looks is no proof.
        looked = tool.risk == decision.risk == "read_only"
        action = Action(call.id or "", tool.name, _target(tool, args), acts=external or not looked)
        try:
            # Something the user's message did not ask for, with no card approved: the tool
            # may do something smaller instead (ADR-0036 note).
            instead = (
                tool.unasked(args, str(task.info.get("instruction", "")))
                if task is not None and approved_by != "user"
                else None
            )
            if instead is None and task is not None and action.acts:
                self._keep_action(task.key, action)
        except Exception as exc:  # what can't be kept does not run
            return self._unchecked(tool, exc, task_id, guard)
        if instead is None and task is not None:
            task.running = action
            if action.acts:
                task.actions.append(action)
        try:
            try:
                if instead is not None:
                    result = instead
                elif task is not None:
                    with recording(task.journal):  # file changes, for Undo task (ADR-0045)
                        result = self._run_tool(tool, args, s, task, tries)
                else:
                    result = self._run_tool(tool, args, s, None, tries)
            except NeedsUser as need:
                result = self._wait_for_user(need)
                verified = False  # Continue is not evidence that the intended action succeeded.
            finally:
                if task is not None:
                    task.untracked.note(tool, args, decision.risk)
                    # Only looking and undoable file changes can safely happen twice. A tool
                    # the user marked as read only still counts as what it says it is.
                    if not looked and not tool.records_changes:
                        task.repeatable = False
            # Read before the result can be replaced below.
            sent, window = sent_by(result), window_of(result)
            entered = window if entered_by(result) else 0
            limit = limit_of(result)
            # Asked again: a skill's files can change between the question and the reading.
            if is_outside(result):
                session.tainted = outside = True
            if (external and not is_confirmed(result)) or unchanged_click(tool.name, str(result)):
                verified = False
            if _says(tool.private, args):  # asked again: where the call ended up (a click)
                session.private = private = True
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
                said = f"Error: {check.detail}"
                result = check.error_text(str(result))
                kind = "VERIFICATION_FAILED"  # the tool's own words follow and must not decide
                self._audit.write(
                    "step_verification_failed",
                    task_id=task_id,
                    tool=tool.name,
                    detail=check.detail,
                )
        except (Cancelled, OutOfTime):
            raise
        except ToolFailed as exc:
            if external and isinstance(exc, EffectUnknown):
                verified = False
            sent, window = sent_by(exc), window_of(exc)
            entered = window if entered_by(exc) else 0
            result, ok, said = str(exc), False, str(exc)
            kind = exc.kind
            ended = exc if isinstance(exc, SignInEnded) else None
        except Exception as exc:
            if external:
                # A connection may fail after the remote side committed.
                verified = False
            result, ok = f"Error: {type(exc).__name__}: {exc}", False
            said = f"Error: {type(exc).__name__}"

        # A press in an app window can only send what this task put there before (ADR-0070).
        if sent == "pressed" and not (
            window and task is not None and any(s.entered == window for s in task.steps)
        ):
            sent = ""
        # A step that failed after something may have left could still have happened.
        doubtful = (not verified and (ok or external)) or (not ok and bool(sent))
        action.state = "uncertain" if doubtful else "ok" if ok else "failed"
        if action.seq and task is not None:
            self._settle(task, action)

        duration_ms = int((time.monotonic() - started_at) * 1000)
        error_category = ""
        error_signature = ""
        applied_fix_id: int | None = None
        raw_error = str(result) if not ok else ""
        if ok:
            if breaker_key:
                self._breaker.record_success(breaker_key)
            if task is not None:
                task.clear_schema_mistake(tool.name)
                _record_artifacts(task, args, str(result))
        else:
            prelim = classify_error(tool.name, raw_error, kind=kind)
            repeat_count = (
                task.note_category_failure(tool.name, prelim.category) if task is not None else 1
            )
            classified, result, applied_fix_id = self._advisor.advise(
                tool.name,
                raw_error,
                memory_paused=s.memory_paused,
                repeat_count=repeat_count,
                kind=prelim.category,
            )
            error_category = classified.category
            error_signature = classified.signature
            if task is not None and applied_fix_id is not None:
                task.applied_fixes.append(applied_fix_id)
            if (
                breaker_key
                and is_outage(classified.category, raw_error)
                and self._breaker.record_failure(breaker_key)
            ):
                self._audit.write(
                    "circuit_opened",
                    task_id=task_id,
                    tool=tool.name,
                    breaker=breaker_key,
                )

        if task is not None:
            task.steps.append(
                StepTrace(
                    tool=tool.name,
                    args_preview=_preview_args(call.arguments),
                    ok=ok,
                    duration_ms=duration_ms,
                    error_category=error_category,
                    error_signature=error_signature,
                    error_preview=scrub(raw_error)[:240],
                    verified=verified,
                    uncertain_effect=external and not verified,
                    # A press in a window or page commits only when it is a finishing control
                    # or the page was seen to post a form; any other tool that changes
                    # something may have sent it.
                    discovery=lookup,
                    commit=sent == "submitted"
                    or (
                        not lookup
                        and not tool.declared_read
                        and (
                            external
                            or (
                                not tool.name.startswith(("computer__", "browser_"))
                                and decision.risk != "read_only"
                            )
                        )
                    ),
                    may_have_sent=sent in ("pressed", "requested")
                    or (sent == "submitted" and not ok),
                    entered=entered,
                    applied_fix_id=applied_fix_id,
                )
            )
            if ok and tool.name == "use_skill":
                skill_name = str((call.arguments or {}).get("name") or "")
                if skill_name and skill_name not in task.skills_used:
                    task.skills_used.append(skill_name)
                if limit is not None:
                    task.limit_tools(skill_name, limit)

        marked = outside or tool.reads_text or tool.repeats or reads or private
        if marked:  # text from a file, a page or a person: its size stands in for it
            size = size_and_hash(str(result))
            kept = {"result_chars": size["chars"], "result_hash": size["hash"]}
            if not ok:
                if error_category:
                    kept["error_category"] = error_category
                if said and not outside:
                    kept["error"] = said
        else:
            kept = {"result": str(result)}
        self._audit.write(
            "tool_result",
            task_id=task_id,
            tool=tool.name,
            ok=ok,
            approved_by=approved_by,
            duration_ms=duration_ms,
            **kept,
            verified=verified and ok,
            images=len(images_of(result)),  # never the images themselves
            **({"sent": sent} if sent else {}),  # the word alone: no address or value
        )
        self._emit_task(
            "tool.finished" if ok else "tool.failed",
            {
                "tool": tool.name,
                "preview": scrub(str(result if ok else raw_error))[:600],
                "duration_ms": duration_ms,
                "companion_state": tool.companion_state,
            },
        )
        if ended is not None:
            raise ended  # the task ends here, with this step on record (ADR-0078 §6)
        if ok:
            return result
        # Identical failures are counted by the error alone; the model also gets the hint.
        return guard.record_failure(tool.name, raw_error, shown=result)

    def _settle(self, task: TaskRun, action: Action) -> None:
        """Keep how a step went. When that fails, its note stays open, which counts as uncertain
        after a crash; the step itself is over and its result stands."""
        try:
            self._keep_action(task.key, action)
        except Exception as exc:
            self._audit.write(
                "action_not_kept", task_id=task.id, tool=action.tool, error=type(exc).__name__
            )

    def _unchecked(self, tool: Tool, exc: Exception, task_id: str | None, guard: LoopGuard) -> str:
        """The policy check itself failed: an ordinary failed call, never an allow. Only the
        kind of error is named, because its text can carry what the call was given."""
        kind = type(exc).__name__
        self._audit.write("policy_error", task_id=task_id, tool=tool.name, error=kind)
        message = f"Error: SPA could not check this call ({kind}). Nothing ran."
        self._emit_task(
            "tool.failed",
            {"tool": tool.name, "preview": message, "companion_state": tool.companion_state},
        )
        return guard.record_failure(tool.name, message)

    def _blocked(self, tool: Tool, reason: str, guard: LoopGuard) -> str:
        """A call the policy denied: the companion shows it and the model is told not to retry."""
        self._emit_task("tool.blocked", {"tool": tool.name, "reason": reason})
        return guard.record_failure(
            tool.name, f"Error: blocked by SPA's safety policy: {reason}. Do not retry."
        )

    def _seen_addresses(self, session: SessionState) -> frozenset[str]:
        """Addresses from tool results, About you, saved facts and default apps."""
        known = (*self._profile_values(), *(d["app"] for d in self._memory.defaults() if d["app"]))
        return frozenset(session.addresses | addresses.in_text("\n".join(known)))

    def _profile_values(self) -> tuple[str, ...]:
        """The About you values and saved facts, to spot them in what a call sends."""
        values = [v for v in self._memory.profile().values() if v]
        return (*values, *(str(f["text"]) for f in self._memory.all()))

    def refuse_plan(self, call: ToolCall, guard: LoopGuard, reason: str) -> str:
        return self._refuse(call, guard, f"Error: {reason} Nothing ran.")

    def _refuse(
        self, call: ToolCall, guard: LoopGuard, message: str, *, logged: str | None = None
    ) -> str:
        """A call that cannot run. The exact same bad call over and over is a loop like any
        other; a corrected one is looked at again."""
        repeated = guard.check_duplicate_call(call)
        if repeated is not None:
            return repeated
        result = self._invalid(call, message, logged=logged)
        guard.record_call_result(call, result)
        return result

    def _invalid(self, call: ToolCall, message: str, *, logged: str | None = None) -> str:
        self._audit.write(
            "tool_invalid", tool=call.name, arguments=call.arguments, error=logged or message
        )
        self._emit_task("tool.failed", {"tool": call.name, "preview": message})
        return message


def _left_out(name: str, tools: dict[str, Tool], task: TaskRun) -> str:
    """Why a skill's list keeps ``name`` from running, and what may run instead."""
    may = ", ".join(sorted(n for n in tools if task.may_use(n))) or "none"
    return (
        f"Error: {name} is not on the list of the skill {', '.join(task.limited_by)}, so it "
        f"does not run in this task. Tools you may use: {may}. Nothing ran."
    )


def _preview_args(arguments: dict[str, Any] | None) -> str:
    """Compact one-line summary of call arguments for step traces (<= 160 chars)."""
    if not arguments:
        return ""
    parts: list[str] = []
    shown = {k: v for k, v in arguments.items() if not str(k).startswith("_")}
    for k, v in scrub_value(shown).items():
        text = str(v).replace("\n", " ")
        if len(text) > 50:
            text = text[:47] + "..."
        parts.append(f"{k}={text}")
    out = ", ".join(parts)
    return out[:160]


def _target(tool: Tool, args: dict[str, Any]) -> str:
    """What a step works on, short and masked, for the closing note (ADR-0075): a site, an app,
    a file's name or part of an address. Never a value: only a built-in tool's own path and app
    arguments are read, and of a server's only a web address or a whole email or phone number."""
    target = url_host(str(args.get("url") or ""))
    if tool.server_identity:
        for value in args.values() if not target else ():
            for one in value if isinstance(value, list) else [value]:
                if isinstance(one, str) and (written := addresses.whole(one)):
                    return addresses.masked(written)
    else:
        paths = (args.get(k) for k in ("destination", "path", "source"))
        path = next((v for v in paths if isinstance(v, str) and v.strip()), "")
        target = target or str(args.get("_site") or args.get("_app_name") or "")
        target = target or PureWindowsPath(path).name
    return shield(scrub(" ".join(target.split())))[:TARGET_CHARS]


def _record_artifacts(task: TaskRun, args: dict[str, Any], result: str) -> None:
    """Record exact target identifiers (paths, URLs, window ids) in the task working ledger."""
    for key in ("path", "destination", "source", "url"):
        val = args.get(key)
        if isinstance(val, str) and val.strip():
            task.note_artifact(f"{key}={val.strip()}")
    pid, wid = args.get("pid"), args.get("window_id")
    if isinstance(pid, int) and isinstance(wid, int):
        task.note_artifact(f"window pid={pid} window_id={wid}")
    elif "window_id" in result[:240] and "pid" in result[:240]:
        import re

        if m := re.search(r"pid\s*[:=]?\s*(\d+)[,\s]+window_id\s*[:=]?\s*(\d+)", result[:240]):
            task.note_artifact(f"window pid={m.group(1)} window_id={m.group(2)}")
