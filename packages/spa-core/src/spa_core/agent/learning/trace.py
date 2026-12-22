"""Compact, secret-masked ``TaskTrace`` builder for post-task reflection (ADR-0047)."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

from spa_core.agent.state import StepTrace, TaskRun
from spa_core.storage.redact import scrub

MAX_TRACE_CHARS = 2500

_SECRET_INLINE = re.compile(
    r"(?i)((?:password|passwort|passcode|api[_ -]?key|secret|token|private key)\s*[:=]\s*\S+|"
    r"sk-[A-Za-z0-9_-]{8,}|ghp_[A-Za-z0-9]{12,}|-----BEGIN [A-Z ]+-----|"
    r"\b(?:\d[ -]?){13,19}\b|\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b)"
)


def scrub_secrets(text: str, mask_fn: Callable[[str], str] | None = None) -> str:
    """Mask both known ``SecretStore`` values and inline secret-like patterns."""
    cleaned = mask_fn(text) if mask_fn is not None else text
    return _SECRET_INLINE.sub("[REDACTED]", scrub(cleaned))


@dataclass(frozen=True)
class TaskTrace:
    task_id: str
    instruction: str
    answer_preview: str
    steps: tuple[StepTrace, ...] = field(default_factory=tuple)
    skills_used: tuple[str, ...] = field(default_factory=tuple)
    tainted: bool = False
    after_undo_or_reject: bool = False
    completed: bool = True

    @property
    def failed_steps(self) -> list[StepTrace]:
        return [s for s in self.steps if not s.ok]

    @property
    def distinct_tools(self) -> set[str]:
        return {s.tool for s in self.steps}

    @property
    def recovered_errors(self) -> int:
        """Count of failed steps in a completed task followed by at least one successful step."""
        if not self.completed or not self.steps:
            return 0
        failed = 0
        for i, step in enumerate(self.steps):
            if not step.ok and any(later.ok for later in self.steps[i + 1 :]):
                failed += 1
        return failed

    def render(self, max_chars: int = MAX_TRACE_CHARS) -> str:
        """Render a compact, plain-text summary bounded to ``max_chars`` for small local models."""
        lines: list[str] = [
            f"User goal: {self.instruction[:320]}",
            f"Outcome: {'completed' if self.completed else 'incomplete'}",
        ]
        if self.skills_used:
            lines.append(f"Skills used: {', '.join(self.skills_used)}")
        if self.after_undo_or_reject:
            lines.append("Context: User followed up right after an undo or rejected action.")
        lines.append("Steps:")
        for idx, step in enumerate(self.steps, 1):
            status = "OK" if step.ok else f"FAIL({step.error_category or 'ERROR'})"
            args = f"({step.args_preview})" if step.args_preview else ""
            entry = f"{idx}. {step.tool}{args} -> {status}"
            if not step.ok and step.error_preview:
                sig = f" [{step.error_signature}]" if step.error_signature else ""
                entry += f"{sig}: {step.error_preview[:140]}"
            lines.append(entry)
        if self.answer_preview:
            lines.append(f"Final answer: {self.answer_preview[:240]}")
        rendered = "\n".join(lines)
        return rendered[:max_chars]


def build_trace(
    run: TaskRun,
    *,
    mask_fn: Callable[[str], str] | None = None,
) -> TaskTrace:
    """Build a sanitized ``TaskTrace`` from a completed ``TaskRun``."""
    instruction = scrub_secrets(str(run.info.get("instruction", "")), mask_fn)
    answer = scrub_secrets(run.answer, mask_fn)[:400]
    clean_steps = tuple(
        StepTrace(
            tool=s.tool,
            args_preview=scrub_secrets(s.args_preview, mask_fn),
            ok=s.ok,
            duration_ms=s.duration_ms,
            error_category=s.error_category,
            error_signature=scrub_secrets(s.error_signature, mask_fn),
            error_preview=scrub_secrets(s.error_preview, mask_fn),
            verified=s.verified,
            applied_fix_id=s.applied_fix_id,
        )
        for s in run.steps
    )
    return TaskTrace(
        task_id=run.id,
        instruction=instruction,
        answer_preview=answer,
        steps=clean_steps,
        skills_used=tuple(run.skills_used),
        tainted=run.tainted_at_end,
        after_undo_or_reject=run.after_undo_or_reject,
        completed=run.completed and not run.doubted,
    )
