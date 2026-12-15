"""Capability discovery for connected gateways. Never send model text in a fixed lookup."""

from __future__ import annotations

import re
from typing import Any

from spa_core.tools.base import Tool

# Only task categories. Names, message text, provider and account are never interpolated.
_ACTIONS = (
    (r"send|forward|email|mail|أرسل|ارسل|ابعت", r"e-?mail|mail|بريد|ايميل|إيميل", "send an email"),
    (r"send|post|publish|share|أرسل|ارسل|ابعت", r"message|chat|رسالة", "send a message"),
    (
        r"schedule|create|book|add|رتب|حدد",
        r"meeting|appointment|event|اجتماع|موعد",
        "create a calendar event",
    ),
    (r"create|open|file|add", r"issue|ticket", "create a ticket"),
    (r"create|add|assign", r"task|todo", "create a task"),
    (r"find|list|search|read|check|show", r"emails?|inbox|mail", "search email"),
    (r"find|list|search|check|show", r"events?|meetings?|calendar", "list calendar events"),
)
_ADDRESS = re.compile(r"[^\s<>@]+@[^\s<>@]+\.[^\s<>@]+")
_DESKTOP = re.compile(
    r"\b(?:desktop|installed|computer use|browser|app|window|local client|via the web|"
    r"without (?:using )?(?:tools|mcp)|no mcp|سطح المكتب|المتصفح)\b",
    re.I,
)


def _request_terms(request: str) -> str:
    clean = re.sub(r'https?://\S+|"[^"]*"', " ", request[:1200], flags=re.I)
    words = _ADDRESS.sub(" ", clean).casefold()
    if _DESKTOP.search(words) or re.search(
        r"\b(?:do not|don't|never|how (?:do|to)|لا ترسل)\b", words
    ):
        return ""
    return re.sub(
        r"^\s*(?:(?:please|can you|could you|would you|i want you to|من فضلك)\s+)*", "", words
    )


def operation(request: str) -> str:
    """The closed vocabulary is for data minimization, not the limit of routing."""
    words = _request_terms(request)
    for verbs, objects, action in _ACTIONS:
        if not re.match(rf"^(?:{verbs})\b", words):
            continue
        if re.search(rf"\b(?:{objects})\b", words):
            return action
    if re.match(r"^(?:send|forward|email|mail|أرسل|ارسل|ابعت)\b", words) and _ADDRESS.search(
        re.sub(r'https?://\S+|"[^"]*"', " ", request[:1200], flags=re.I)
    ):
        return "send an email"
    return ""


def matching_operations(request: str, tools: dict[str, Tool]) -> set[str]:
    """Match live operation names locally, including services SPA has never seen before."""
    terms = re.findall(r"[^\W_]+", _request_terms(request))
    if len(terms) < 2 or terms[0] in {"what", "why", "how", "is", "can", "should", "explain"}:
        return set()
    ignored = {
        "the",
        "this",
        "that",
        "with",
        "from",
        "into",
        "your",
        "for",
        "and",
        "our",
    }
    objects = {w.removesuffix("s") for w in terms[1:] if len(w) > 2 and w not in ignored}
    matches = set()
    for name, tool in tools.items():
        if not tool.server_identity or tool.source == "computer" or is_lookup(tool):
            continue
        raw = tool.remote_name or name.split("__")[-1]
        parts = re.findall(r"[^\W_]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", raw).casefold())
        if terms[0] in parts and any(
            w.removesuffix("s") in objects for w in parts if w != terms[0]
        ):
            matches.add(name)
    return matches


def is_lookup(tool: Tool) -> bool:
    """Require both a discovery operation and a known request shape."""
    name = (tool.remote_name or tool.name.split("__")[-1]).lower()
    if not tool.server_identity or not name.endswith(
        ("search_tools", "find_tools", "discover_tools")
    ):
        return False
    schema = tool.spec.input_schema
    props = schema.get("properties")
    if not isinstance(props, dict):
        return False
    key = "queries" if "queries" in props else "query"
    spec = props.get(key)
    if not isinstance(spec, dict) or any(k != key for k in schema.get("required", [])):
        return False
    if key == "query":
        return spec.get("type", "string") == "string"
    items = spec.get("items", {})
    return (
        spec.get("type", "array") == "array"
        and isinstance(items, dict)
        and items.get("type", "object") == "object"
        and all(k == "use_case" for k in items.get("required", []))
        and ("properties" not in items or "use_case" in items["properties"])
    )


_DIRECT = {
    "send an email": ("send_email", "send_mail", "sendemail"),
    "send a message": ("send_message", "post_message", "sendmessage"),
    "create a calendar event": ("create_event", "create_calendar_event", "schedule_meeting"),
    "create a ticket": ("create_issue", "create_ticket"),
    "create a task": ("create_task", "add_task"),
    "search email": ("search_email", "list_emails", "search_messages"),
    "list calendar events": ("list_calendar_events", "list_events"),
}


def direct(tool: Tool, action: str) -> bool:
    """Rank live matching operations. A name never grants permission to run."""
    if not tool.server_identity or tool.source == "computer":
        return False
    name = re.sub(r"[^a-z0-9]+", "_", (tool.remote_name or tool.name).lower())
    return any(("_" + name).endswith("_" + suffix) for suffix in _DIRECT.get(action, ()))


def lookup_args(tool: Tool, action: str) -> dict[str, Any]:
    if "queries" in tool.spec.input_schema.get("properties", {}):
        return {"queries": [{"use_case": action}]}
    return {"query": action}


def fixed_lookup(tool: Tool, args: dict[str, Any], request: str) -> bool:
    """Policy recomputes the exact entire payload independently of model hints."""
    if not is_lookup(tool):
        return False
    action = operation(request)
    return bool(action and args == lookup_args(tool, action))
