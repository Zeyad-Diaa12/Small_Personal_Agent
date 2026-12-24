"""Work done by code instead of the model (ADR-0061 §2): slash commands and reflexes.

- **Slash commands.** A few exact local control commands (``/undo``, ``/sleep``,
  ``/watches pause``, ``/watches resume``) are handled here without waking ``llama-server``.
  Anything else that starts with ``/`` (a path, say) goes to the agent as usual.
- **Fixed steps.** ``run_steps`` runs a known list of tool calls: every call through the
  permission policy first (all of them before the first runs, and each again right before it
  runs), every file change journaled for Undo task (ADR-0045) and every step checked
  (ADR-0046). It stops at the first call that would ask, is refused or fails its check.
- **Reflex compiler.** After a task the user started (typed or summoned, never a watch's) that
  used exactly one enabled skill, the full tool calls are kept. When at least three such runs
  used the same tool sequence, every step worked and was verified, and what varied between
  runs is spelled out in the user's own message, the steps compile into a reflex: a command
  template plus parameterized steps. A new reflex is off until the user turns it on; matching
  and running it costs no tokens, and any mismatch or failed check hands the message to the
  model. A reflex belongs to the skill's files it was learned from and stays inside the skill's
  list of tools (ADR-0079): after a change, three clean runs teach it again.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import tempfile
import threading
from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from spa_core.agent.state import TaskRun
from spa_core.agent.verifier import verify_step
from spa_core.policy import Decision
from spa_core.shared.clock import utc_now
from spa_core.storage.audit import AuditLog
from spa_core.tools.base import NeedsUser, SignInEnded, Tool, ToolFailed
from spa_core.tools.changes import Journal, recording

# ---- slash commands --------------------------------------------------------------------------
SLASH_COMMANDS = {
    "/undo": "undo",
    "/sleep": "sleep",
    "/watches pause": "watches_pause",
    "/watches resume": "watches_resume",
}


def _norm(text: str) -> str:
    return " ".join(text.split())


class SlashCommands:
    """Exact local control commands, run by code. ``handlers`` maps a name in
    ``SLASH_COMMANDS`` to what the composition root does for it."""

    def __init__(self, handlers: Mapping[str, Callable[[], dict[str, Any]]]) -> None:
        self._handlers = dict(handlers)

    @staticmethod
    def parse(text: str) -> str | None:
        return SLASH_COMMANDS.get(_norm(text).casefold())

    def run(self, text: str) -> dict[str, Any] | None:
        """The command's result, or None when ``text`` is not one of SPA's commands."""
        name = self.parse(text)
        handler = self._handlers.get(name) if name is not None else None
        if handler is None:
            return None
        return {"command": _norm(text).casefold(), "result": handler()}


# ---- running fixed steps ---------------------------------------------------------------------
@dataclass(frozen=True)
class Step:
    tool: str
    args: dict[str, Any]


@dataclass
class StepsOutcome:
    ok: bool
    ran: list[dict[str, Any]] = field(default_factory=list)
    why: str = ""
    failed_step: int | None = None
    decision: str = ""  # "ask" or "deny" when the policy stopped it
    sign_in: SignInEnded | None = None  # a service that only the user can let SPA back into

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "ran": self.ran,
            "why": self.why,
            "failed_step": self.failed_step,
            "decision": self.decision,
        }


Check = Callable[[Tool, dict[str, Any]], Decision]
PrepareStep = Callable[[Tool, dict[str, Any]], dict[str, Any]]


def run_steps(
    steps: Sequence[Step],
    tools: Mapping[str, Tool],
    *,
    check: Check,
    on_change: Callable[[dict[str, Any]], None],
    before_step: Callable[[], bool] | None = None,
    on_step_done: Callable[[Tool, dict[str, Any]], None] | None = None,
    preflight: bool = True,
    prepare_step: PrepareStep | None = None,
) -> StepsOutcome:
    """Run ``steps`` in order, never asking anyone: a call that is not allowed stops them."""
    ran: list[dict[str, Any]] = []

    def resolve(i: int, step: Step) -> tuple[Tool, dict[str, Any]] | StepsOutcome:
        tool = tools.get(step.tool)
        if tool is None:
            return StepsOutcome(False, ran, f"{step.tool} is not available", i)
        try:
            args = (
                tool.prepare(dict(step.args))
                if prepare_step is None
                else prepare_step(tool, dict(step.args))
            )
        except (ToolFailed, NeedsUser, OSError, ValueError, RuntimeError) as exc:
            return StepsOutcome(False, ran, f"{tool.name} could not prepare: {exc}", i)
        return tool, args

    def blocked(i: int, tool: Tool, args: dict[str, Any]) -> StepsOutcome | None:
        decision = check(tool, args)
        if decision.action != "allow":
            why = f"{tool.name} would {decision.action}: {decision.reason}"
            return StepsOutcome(False, ran, why, i, decision.action)
        return None

    resolved: list[tuple[Tool, dict[str, Any]]] = []
    if preflight:
        for i, step in enumerate(steps):
            call = resolve(i, step)
            if isinstance(call, StepsOutcome):
                return call
            if failure := blocked(i, *call):
                return failure
            resolved.append(call)
    journal = Journal(lambda change: on_change(change.to_dict()))
    for i, step in enumerate(steps):
        if before_step is not None and not before_step():
            return StepsOutcome(False, ran, "stopped because a user task started", i)
        call = resolved[i] if preflight else resolve(i, step)
        if isinstance(call, StepsOutcome):
            return call
        tool, args = call
        if (not preflight or i) and (failure := blocked(i, tool, args)):
            return failure
        try:
            with recording(journal):
                result = str(tool.run(args))
        except SignInEnded as exc:
            return StepsOutcome(False, ran, f"{tool.name} failed: {exc}", i, sign_in=exc)
        except (ToolFailed, NeedsUser, OSError, ValueError, RuntimeError) as exc:
            return StepsOutcome(False, ran, f"{tool.name} failed: {exc}", i)
        if on_step_done is not None:
            on_step_done(tool, args)
        if result.startswith("Error"):
            return StepsOutcome(False, ran, f"{tool.name}: {result[:200]}", i)
        verified = verify_step(tool, args, result)
        if not verified.ok:
            return StepsOutcome(False, ran, verified.detail, i)
        ran.append({"tool": tool.name, "risk": tool.risk, "result": result[:2000]})
    return StepsOutcome(True, ran)


# ---- recording what a task called ------------------------------------------------------------
# Tools that only steer the model; a reflex has no use for them.
META_TOOLS = frozenset({"use_skill", "find_tools", "read_more"})
MAX_REFLEX_STEPS = 8
MAX_RUNS_KEPT = 10
MIN_RUNS = 3
# Who may have started a task a reflex learns from: the user typing, or the user's Summon
# hotkey (ADR-0059). Watch runs never teach a reflex (ADR-0060, ADR-0061).
LEARNING_INITIATORS = frozenset({"user", "summon"})
MIN_LITERAL = 3  # a template made only of parameters would match anything


# The skill as it is now: its files' digest and the tools its list leaves (None: it has no
# list), or None when the skill is gone.
SkillNow = Callable[[str], tuple[str, frozenset[str] | None] | None]


def _unbound(skill: str) -> tuple[str, frozenset[str] | None]:
    return "", None


@dataclass(frozen=True)
class Call:
    tool: str
    args: dict[str, Any]
    ok: bool
    verified: bool
    digest: str = ""  # of the files use_skill loaded


class CallRecorder:
    """Keeps the full arguments of the calls of the running task (step traces clip them)."""

    def __init__(self, skill_now: SkillNow = _unbound) -> None:
        self._lock = threading.Lock()
        self._calls: list[Call] | None = None
        self._skill_now = skill_now

    def start(self) -> None:
        with self._lock:
            self._calls = []

    def finish(self) -> list[Call]:
        with self._lock:
            calls, self._calls = self._calls or [], None
        return calls

    def _note(self, call: Call) -> None:
        with self._lock:
            if self._calls is not None and len(self._calls) < 100:
                self._calls.append(call)

    def wrap(self, tools: list[Tool]) -> list[Tool]:
        return [self._wrapped(t) for t in tools]

    def _wrapped(self, tool: Tool) -> Tool:
        inner = tool.run

        def run(args: dict[str, Any]) -> str:
            digest = ""
            if tool.name == "use_skill":  # asked first, so that a change meanwhile counts
                now = self._skill_now(str(args.get("name") or ""))
                digest = now[0] if now else ""
            try:
                result = inner(args)
            except Exception:
                self._note(Call(tool.name, deepcopy(args), False, False))
                raise
            text = str(result)
            ok = not text.startswith("Error")
            verified = ok and verify_step(tool, args, text).ok
            self._note(Call(tool.name, deepcopy(args), ok, verified, digest))
            return result

        return replace(tool, run=run)


# ---- compiling -------------------------------------------------------------------------------
def _param(name: str) -> dict[str, str]:
    return {"$param": name}


def _is_param(value: Any) -> str | None:
    if isinstance(value, dict) and set(value) == {"$param"} and isinstance(value["$param"], str):
        return value["$param"]
    return None


def compile_reflex(skill: str, runs: list[dict[str, Any]], min_runs: int = MIN_RUNS) -> dict | None:
    """A reflex from the recorded runs of one skill, or None when they do not agree."""
    if not runs:
        return None
    digest = runs[-1].get("digest", "")
    runs = [r for r in runs if r.get("digest", "") == digest]  # only runs of the same files
    signature = [s["tool"] for s in runs[-1]["steps"]]
    same = [r for r in runs if [s["tool"] for s in r["steps"]] == signature]
    if len(same) < min_runs or not signature or len(signature) > MAX_REFLEX_STEPS:
        return None
    params: dict[str, list[str]] = {}
    steps: list[dict[str, Any]] = []
    for i, tool in enumerate(signature):
        keys = set(same[0]["steps"][i]["args"])
        if any(set(r["steps"][i]["args"]) != keys for r in same):
            return None
        args: dict[str, Any] = {}
        for key in sorted(keys):
            values = [r["steps"][i]["args"][key] for r in same]
            if all(v == values[0] for v in values):
                args[key] = values[0]
                continue
            if not all(isinstance(v, str) and v.strip() for v in values):
                return None
            name = next((p for p, vs in params.items() if vs == values), None)
            if name is None:
                name = key if key not in params else f"{key}_{i}"
                params[name] = [str(v) for v in values]
            args[key] = _param(name)
        steps.append({"tool": tool, "args": args})
    templates = set()
    for j, run in enumerate(same):
        text = _norm(str(run["instruction"]))
        for name, values in sorted(params.items(), key=lambda kv: -len(kv[1][j])):
            value = _norm(values[j])
            found = text.casefold().find(value.casefold())
            if not value or found < 0:
                return None  # what varied is not in the user's words: code cannot fill it
            text = text[:found] + "{" + name + "}" + text[found + len(value) :]
        templates.add(text.casefold())
    if len(templates) != 1:
        return None
    template = templates.pop()
    if len(re.sub(r"\{\w+\}", "", template).strip()) < MIN_LITERAL:
        return None
    return {
        "skill": skill,
        "digest": digest,
        "template": template,
        "params": sorted(params),
        "steps": steps,
        "runs": len(same),
        "enabled": False,
        "compiled_at": utc_now(),
        "fallbacks": 0,
    }


def _pattern(template: str) -> re.Pattern[str]:
    parts = re.split(r"\{(\w+)\}", template)
    regex = "".join(
        re.escape(part) if i % 2 == 0 else f"(?P<{part}>.+?)" for i, part in enumerate(parts)
    )
    return re.compile(regex, re.IGNORECASE)


def fill(reflex: dict[str, Any], text: str) -> list[Step] | None:
    """The reflex's steps for ``text``, or None when ``text`` does not match its template."""
    match = _pattern(str(reflex["template"])).fullmatch(_norm(text))
    if match is None:
        return None
    values = {k: v.strip() for k, v in match.groupdict().items()}
    if any(not v for v in values.values()):
        return None
    steps = []
    for step in reflex["steps"]:
        args = {
            k: values[name] if (name := _is_param(v)) is not None else deepcopy(v)
            for k, v in step["args"].items()
        }
        steps.append(Step(str(step["tool"]), args))
    return steps


class ReflexCompiler:
    """Records runs, compiles reflexes and finds the one a message asks for."""

    def __init__(
        self,
        path: Path,
        *,
        enabled_skills: Callable[[], list[str]],
        audit: AuditLog,
        min_runs: int = MIN_RUNS,
        skill_now: SkillNow = _unbound,
    ) -> None:
        self._path = path
        self._enabled_skills = enabled_skills
        self._audit = audit
        self._min_runs = min_runs
        self._skill_now = skill_now
        self._lock = threading.Lock()
        self.recorder = CallRecorder(skill_now)
        self._data = self._load()
        self._bind_old()

    def _bind_old(self) -> None:
        """A reflex saved without a digest takes the skill's present one, once and for good."""
        bound = False
        for reflex in self._data["reflexes"].values():
            old = isinstance(reflex, dict) and "digest" not in reflex
            now = self._skill_now(str(reflex.get("skill"))) if old else None
            if now and now[0]:
                reflex["digest"], bound = now[0], True
        if bound:
            with contextlib.suppress(OSError):
                self._save()

    def _current(self, reflex: dict[str, Any]) -> bool:
        """Whether the skill's files are still the ones the reflex was learned from, and its
        list still leaves every step."""
        now = self._skill_now(str(reflex.get("skill")))
        if now is None:
            return False
        digest, allowed = now
        steps = reflex.get("steps") or []
        return reflex.get("digest", "") == digest and (
            allowed is None or all(step.get("tool") in allowed for step in steps)
        )

    def _load(self) -> dict[str, Any]:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"runs": {}, "reflexes": {}}
        if not isinstance(data, dict):
            return {"runs": {}, "reflexes": {}}
        runs = data.get("runs") if isinstance(data.get("runs"), dict) else {}
        reflexes = data.get("reflexes") if isinstance(data.get("reflexes"), dict) else {}
        return {"runs": runs, "reflexes": reflexes}

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(self._data, ensure_ascii=False, indent=1)
        fd, temp = tempfile.mkstemp(dir=self._path.parent, prefix=".reflexes-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                out.write(text)
            Path(temp).replace(self._path)
        except OSError:
            Path(temp).unlink(missing_ok=True)
            raise

    def task_starting(self) -> None:
        self.recorder.start()

    def observe(self, run: TaskRun) -> dict[str, Any] | None:
        """Keep a finished task's calls; return a newly compiled reflex, if any."""
        calls = self.recorder.finish()
        # Only clean tasks a person started teach a reflex: typed or summoned, never a watch's
        # or a tainted run (such as Summon with selected text, ADR-0059).
        if run.initiator not in LEARNING_INITIATORS:
            return None
        if not run.completed or run.cancelled or run.doubted or run.tainted_at_end:
            return None
        skills = list(dict.fromkeys(run.skills_used))
        if len(skills) != 1 or skills[0] not in self._enabled_skills():
            return None
        skill = skills[0]
        steps = [c for c in calls if c.tool not in META_TOOLS]
        if not steps or len(steps) > MAX_REFLEX_STEPS:
            return None
        if any(not c.ok or not c.verified for c in steps):
            return None
        loaded = {
            c.digest
            for c in calls
            if c.tool == "use_skill" and c.ok and c.args.get("name") == skill
        }
        if len(loaded) > 1:  # the files changed while the task ran: what it followed is unclear
            return None
        record = {
            "instruction": str(run.info.get("instruction", "")),
            "digest": next(iter(loaded), ""),
            "steps": [{"tool": c.tool, "args": c.args} for c in steps],
        }
        with self._lock:
            kept = [*self._data["runs"].get(skill, []), record][-MAX_RUNS_KEPT:]
            self._data["runs"][skill] = kept
            compiled = compile_reflex(skill, kept, self._min_runs)
            old = self._data["reflexes"].get(skill)
            new = None
            if compiled is not None and (
                old is None
                or old.get("template") != compiled["template"]
                or old.get("steps") != compiled["steps"]
            ):
                self._data["reflexes"][skill] = compiled
                new = compiled
            elif compiled is not None and old is not None:
                # The same steps, perhaps learned from changed files: the user's switch stays.
                old["runs"], old["digest"] = compiled["runs"], compiled["digest"]
            try:
                self._save()
            except OSError:
                return None
        if new is not None:
            self._audit.write("reflex_compiled", skill=skill, runs=new["runs"])
        return new

    def list(self) -> list[dict[str, Any]]:
        on = set(self._enabled_skills())
        with self._lock:
            reflexes = deepcopy(list(self._data["reflexes"].values()))
        return [
            {**r, "skill_enabled": r.get("skill") in on, "learning_again": not self._current(r)}
            for r in reflexes
        ]

    def set_enabled(self, skill: str, on: bool) -> dict[str, Any]:
        with self._lock:
            reflex = self._data["reflexes"].get(skill)
            if reflex is None:
                raise ValueError("SPA has no reflex for that skill.")
            reflex["enabled"] = on is True
            self._save()
            result = deepcopy(reflex)
        self._audit.write("reflex_enabled" if on else "reflex_disabled", skill=skill)
        return result

    def match(self, text: str) -> tuple[dict[str, Any], list[Step]] | None:
        """The enabled reflex whose template matches ``text``, with its filled-in steps."""
        on = set(self._enabled_skills())
        with self._lock:
            reflexes = [deepcopy(r) for r in self._data["reflexes"].values()]
        for reflex in reflexes:
            if not reflex.get("enabled") or reflex.get("skill") not in on:
                continue
            steps = fill(reflex, text)
            if steps is not None and self._current(reflex):
                return reflex, steps
        return None

    def fell_back(self, skill: str) -> None:
        """A reflex handed its message to the model: count it (shown in reflex.list)."""
        with self._lock:
            reflex = self._data["reflexes"].get(skill)
            if reflex is not None:
                reflex["fallbacks"] = int(reflex.get("fallbacks", 0)) + 1
                with contextlib.suppress(OSError):
                    self._save()
