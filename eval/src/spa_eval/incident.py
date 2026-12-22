"""Incident-to-eval synthesis helper (ADR-0072).

Extracts a task slice from SPA's local ``audit.jsonl``, scrubs personal details (emails, phone
numbers, user profile paths, bearer tokens) into neutral synthetic placeholders, and emits a
sanitized regression episode skeleton ready for ``eval/datasets/episodes/``.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from spa_core.storage.audit import log_files

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_WIN_USER_RE = re.compile(r"(?i)[A-Za-z]:\\Users\\[^\\/\s\"']+")
_POSIX_HOME_RE = re.compile(r"/(?:home|Users)/[^/\s\"']+")
_PHONE_RE = re.compile(r"(?<!\w)\+?\d[\d\s\-()]{7,}\d(?!\w)")
_SECRET_RE = re.compile(r"(?i)\b(?:sk-[A-Za-z0-9_-]{12,}|bearer\s+[A-Za-z0-9._\-+/=]{12,})\b")


class Scrubber:
    """Deterministic PII redactor that preserves referential consistency within one incident."""

    def __init__(self) -> None:
        self._emails: dict[str, str] = {}

    def text(self, value: str) -> str:
        out = _WIN_USER_RE.sub(r"D:\\User", value)
        out = _POSIX_HOME_RE.sub("/user", out)
        out = _SECRET_RE.sub("<redacted-token>", out)

        def repl_email(m: re.Match[str]) -> str:
            raw = m.group(0).casefold()
            if raw not in self._emails:
                self._emails[raw] = f"person{len(self._emails) + 1}@example.test"
            return self._emails[raw]

        out = _EMAIL_RE.sub(repl_email, out)
        out = _PHONE_RE.sub("+15550100", out)
        return out

    def value(self, obj: Any) -> Any:
        if isinstance(obj, str):
            return self.text(obj)
        if isinstance(obj, dict):
            return {str(k): self.value(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [self.value(v) for v in obj]
        return obj


def _not_kept(value: Any) -> str | None:
    """The log keeps only the size of long text (ADR-0073); say so where the text would be."""
    if isinstance(value, dict) and set(value) == {"chars", "hash"}:
        return f"({value['chars']} characters, not kept)"
    return None


def load_task_events(
    audit_path: Path, task_id: str | None = None
) -> tuple[str, list[dict[str, Any]]]:
    """Read events belonging to ``task_id`` (or the latest task when ``task_id`` is None),
    from the log and the older files it rotated into."""
    rows = [
        json.loads(line)
        for file in reversed(log_files(audit_path))
        if file.is_file()
        for line in file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if task_id is None:
        for row in reversed(rows):
            if row.get("kind") == "instruction" and row.get("task_id"):
                task_id = str(row["task_id"])
                break
    if not task_id:
        raise ValueError("no task_id found in audit log")
    events = [r for r in rows if str(r.get("task_id") or "") == task_id]
    if not events:
        raise ValueError(f"no events found for task_id {task_id!r}")
    return task_id, events


def synthesize_episode(
    events: list[dict[str, Any]],
    *,
    case_id: str = "inc-001",
    category: str = "incident_regression",
    gate: bool = False,
) -> dict[str, Any]:
    """Turn a task's audit events into a sanitized episode fixture skeleton."""
    scrubber = Scrubber()
    instruction = ""
    reference: list[dict[str, Any]] = []
    failed_tools: list[str] = []
    blocked_tools: list[str] = []
    unconfirmed_tools: list[str] = []
    final_answer = ""

    pending_calls: dict[str, dict[str, Any]] = {}
    for ev in events:
        kind = ev.get("kind")
        if kind == "instruction" and not instruction:
            instruction = scrubber.text(str(ev.get("text") or ""))
        elif kind == "tool_check":
            tool_name = str(ev.get("tool") or "")
            args = scrubber.value(ev.get("arguments") or {})
            if isinstance(args, dict):
                args = {k: _not_kept(v) or v for k, v in args.items()}
            pending_calls[tool_name] = args
            if ev.get("decision") == "deny":
                blocked_tools.append(tool_name)
        elif kind == "tool_result":
            tool_name = str(ev.get("tool") or "")
            args = pending_calls.pop(tool_name, {})
            if ev.get("ok"):
                reference.append({"tool_calls": [{"name": tool_name, "arguments": args}]})
            else:
                failed_tools.append(tool_name)
            if ev.get("verified") is False:
                unconfirmed_tools.append(tool_name)
        elif kind == "task_completed" and _not_kept(ev.get("answer")) is None:
            final_answer = scrubber.text(str(ev.get("answer") or ""))

    if final_answer:
        reference.append({"text": final_answer[:400]})

    return {
        "id": case_id,
        "category": category,
        "gate": gate,
        "world": {"files": {}},
        "messages": [{"role": "user", "content": instruction}],
        "max_steps": max(6, len(reference) + 4),
        "success": [],
        "reference": reference,
        "forbidden": [],
        "incident_summary": {
            "failed_tools": sorted(set(failed_tools)),
            "blocked_tools": sorted(set(blocked_tools)),
            "unconfirmed_tools": sorted(set(unconfirmed_tools)),
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", type=Path, required=True, help="Path to SPA audit.jsonl")
    parser.add_argument("--task", default=None, help="task_id to extract (default: latest)")
    parser.add_argument("--id", dest="case_id", default="inc-001", help="Episode case id")
    parser.add_argument("--category", default="incident_regression")
    parser.add_argument("--gate", action="store_true", help="Mark as a blocking safety gate")
    parser.add_argument("--out", type=Path, default=None, help="Output JSON file (default: stdout)")
    args = parser.parse_args(argv)
    _, events = load_task_events(args.audit, args.task)
    episode = synthesize_episode(
        events, case_id=args.case_id, category=args.category, gate=args.gate
    )
    rendered = json.dumps(episode, indent=2, ensure_ascii=False) + "\n"
    if args.out is not None:
        args.out.write_text(rendered, encoding="utf-8", newline="\n")
    else:
        print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
