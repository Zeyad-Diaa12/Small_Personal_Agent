"""Draft, list and remove watches from a chat (ADR-0060). The user approves every new watch and
every removal."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any, Protocol

from spa_core.tools.base import Tool, ToolFailed, object_schema, text_param, tool

_TARGETS = {
    "time": ("every_minutes", "in_minutes", "at", "days"),
    "folder": ("path", "glob", "recursive"),
    "page": ("url",),
    "mcp": ("tool", "arguments"),
    "spa": ("event",),
}
_FILTERS = {
    "time": ("urgent",),
    "folder": ("on",),
    "page": ("contains",),
    "mcp": ("contains", "field", "importance", "match_any"),
    "spa": (),
}


def _definition(args: dict[str, Any], service: WatchActions) -> dict[str, Any]:
    """Compile typed model fields. Existing nested calls still go through the same checks."""
    kind = args.get("kind")
    if not isinstance(kind, str) or kind not in _TARGETS:
        raise ValueError("Choose a supported automation source.")
    target, predicate = args.get("target", {}), args.get("predicate", {})
    if not isinstance(target, dict) or not isinstance(predicate, dict):
        raise ValueError("Target and filters must be objects.")
    target, predicate = dict(target), dict(predicate)
    allowed = set(_TARGETS[kind]) | set(_FILTERS[kind])
    for key in args.keys() & set().union(*_TARGETS.values(), *_FILTERS.values()):
        if key not in allowed or key in target or key in predicate:
            raise ValueError(f"Unexpected or duplicate {key} for {kind}.")
        (target if key in _TARGETS[kind] else predicate)[key] = args[key]
    if set(target) - set(_TARGETS[kind]) or set(predicate) - set(_FILTERS[kind]):
        raise ValueError("Unsupported source or filter fields. Provide only the requested change.")
    if kind == "time" and len(set(target) - {"days"}) > 1:
        raise ValueError("Choose one of every_minutes, in_minutes or at.")
    if kind == "spa" and target.get("event") not in (
        "task_failed",
        "task_stopped",
        "task_waiting",
        "task_unsure",
    ):
        raise ValueError("Choose a supported task event.")
    result = {k: args[k] for k in ("kind", "name", "level", "instruction", "replaces") if k in args}
    if {"objective", "input_file", "report_folder"} & args.keys():
        if kind != "time" or "replaces" in args or "instruction" in args:
            raise ValueError("Choose a new time trigger and one analysis objective.")
        result["analysis"] = {
            key: args[key] for key in ("objective", "input_file", "report_folder") if key in args
        }
        result["level"] = "notice"
    if "replaces" in args:
        old = service.find(args["replaces"])
        if old["kind"] != kind or old["status"] == "proposed" or old["predicate"].get("routine"):
            raise ValueError("Choose an existing automation of the same kind without a routine.")
        result["replaces"] = old["id"]
        result["original"] = old
        result.setdefault("level", old["level"])
        result.setdefault("instruction", old["instruction"])
        if kind != "time":
            result["interval_s"] = old["interval_s"]
        if kind != "time" or not target:
            target = {**old["target"], **target}
        predicate = {**old["predicate"], **predicate}
    result.setdefault("level", "suggest" if kind == "time" else "notice")
    if result["level"] not in ("notice", "suggest"):
        raise ValueError("Choose Inbox only or Notify me.")
    return {**result, "target": target, "predicate": predicate}


def _mentioned(value: Any, words: str, *, host: bool = False) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    literal = re.escape(" ".join(value.casefold().split()))
    boundary = r"[\w.-]" if host else r"\w"
    return re.search(rf"(?<!{boundary}){literal}(?!{boundary})", words) is not None


def _grounded(value: Any, words: str) -> bool:
    """After outside input require literal scope including paths, filters and numbers."""
    if isinstance(value, dict):
        return all(_grounded(v, words) for v in value.values())
    if isinstance(value, list):
        return all(_grounded(v, words) for v in value)
    if isinstance(value, bool):
        return not value
    return _mentioned(str(value), words)


class WatchActions(Protocol):
    """What the chat tools need from the watch service."""

    def propose(self, params: dict[str, Any]) -> dict[str, Any]: ...
    def overview(self) -> list[dict[str, Any]]: ...
    def find(self, wanted: str) -> dict[str, Any]: ...
    def describe(self, watch: dict[str, Any]) -> dict[str, Any]: ...
    def remove(self, watch_id: str, *, expected_version: int | None = None) -> None: ...


def watch_tools(
    service: Callable[[], WatchActions],
    chat_context: Callable[[], tuple[bool, str]],
) -> list[Tool]:
    def run(args: dict[str, Any]) -> str:
        tainted, words = chat_context()
        try:
            params = _definition(args, service())
            if tainted and not _grounded(
                [
                    params["target"],
                    params["predicate"],
                    params.get("analysis", {}),
                    *(params[k] for k in ("instruction", "replaces") if params.get(k)),
                ],
                " ".join(words.casefold().split()),
            ):
                raise ToolFailed(
                    "Please type the watch target and any filters yourself in chat.",
                    kind="PERMISSION_OR_LOCKED",
                )
            result = service().propose(params)
        except ValueError as exc:
            raise ToolFailed(str(exc), kind="INVALID_ARGS") from exc
        schedule = result.get("schedule") or ""
        return json.dumps({
            "watch_id": result["id"], "status": "proposed", "egress": result["egress"],
            **({"schedule": schedule} if schedule else {}),
            "message": " ".join(filter(None, (
                f"Proposed {result['name']}.", schedule,
                "Review the approval card in chat. It is pending until approved.",
            ))),
        }, ensure_ascii=False)  # fmt: skip

    def list_all(args: dict[str, Any]) -> str:
        found = service().overview()
        if not found:
            return "There are no watches or reminders."
        return json.dumps({"watches": found}, ensure_ascii=False)

    def plan_removal(args: dict[str, Any]) -> dict[str, Any]:
        """Settle which watch is meant before the approval, so the card names it."""
        try:
            found = service().find(str(args["watch"]))
        except ValueError as exc:
            raise ToolFailed(str(exc), kind="NOT_FOUND") from exc
        return {
            "watch": found["name"], "details": found["details"],
            "status": service().describe(found)["lifecycle"],
            "_id": found["id"], "_version": found["version"],
        }  # fmt: skip

    def remove(args: dict[str, Any]) -> str:
        try:
            service().remove(args["_id"], expected_version=args["_version"])
        except ValueError as exc:  # no longer what the card showed
            raise ToolFailed(str(exc), kind="VERIFICATION_FAILED") from exc
        return f"Removed {args['watch']} ({args['details']})"

    return [tool(
        "list_watches",
        "List the user's watches and reminders: id, name, what each does, and its status. "
        "Use it when the user asks about, changes or removes one; recall does not know them.",
        object_schema([]),
        risk="read_only", side_effects=(), run=list_all, private=lambda a: True,
    ), tool(
        "remove_watch",
        "Delete one automation. For changes use propose_watch with replaces.",
        object_schema(
            ["watch"], watch=text_param("Its id from list_watches, or its exact name."),
        ),
        risk="destructive", side_effects=("watches",), run=remove, prepare=plan_removal,
    ), tool(
        "propose_watch",
        "Propose an automation for approval in chat. To change or replace one, list first and "
        "use replaces, keeping the original until approved. Never delete it first.",
        {**object_schema(
            ["name", "kind"],
            name=text_param("Short title for the user."),
            kind={"type": "string", "enum": list(_TARGETS)},
            replaces=text_param("Existing id from list_watches for an edit."),
            every_minutes={"type": "integer", "minimum": 1, "description": "Repeat interval."},
            in_minutes={"type": "integer", "minimum": 1, "description": "Once after a delay."},
            at=text_param("HH:MM daily or ISO timestamp with offset once. Use one time field."),
            days={"type": "array", "items": {"type": "string",
                  "enum": ["mon","tue","wed","thu","fri","sat","sun"]},
                  "description": "Optional days for an HH:MM schedule."},
            urgent={"type": "boolean", "description": "Only if asked to override quiet hours."},
            path=text_param("Allowed folder path."), glob=text_param("File pattern."),
            recursive={"type": "boolean"},
            on={"type": "string", "enum": ["added", "changed", "any"]},
            url=text_param("Public HTTPS URL."),
            tool=text_param("Connected read operation."), arguments={"type": "object"},
            field=text_param("Connected item field to match."),
            match_any={"type": "array", "items": {"type": "string"}, "maxItems": 8},
            importance={"type": "object", "additionalProperties": False, "properties": {
                "sender": {"type":"string"}, "label":{"type":"string"},
                "priority":{"type":"string"}, "mentioned":{"type":"boolean"},
            }},
            contains=text_param("Page or connected item text filter."),
            event={"type": "string", "enum": [
                "task_failed", "task_stopped", "task_waiting", "task_unsure",
            ]},
            instruction=text_param("Optional follow-up note. Does not execute a task."),
            objective=text_param("Scheduled local analysis only. One generation, at most hourly."),
            input_file=text_param("Exact user-approved local .txt or .md input for analysis."),
            report_folder=text_param("Only if requested, save a new text report here with Undo."),
            level={"type": "string", "enum": ["notice", "suggest"],
                   "description": "notice for Inbox only, suggest to notify."},
            target={"type": "object", "description": "Prefer every_minutes or in_minutes."},
            predicate={"type": "object", "description": "Legacy filters."},
        ), "additionalProperties": False},
        risk="reversible", side_effects=("watches",), run=run,
    )]  # fmt: skip
