"""Small, per-request service guidance. Never infer an account from a destination."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field

from spa_model import ModelResponse, ToolCall, ToolSpec

from spa_core.agent.attachments import Selection
from spa_core.shared.intents import asks_own_browser, mentions_browser
from spa_core.tools.base import Tool
from spa_core.tools.discovery import direct, is_lookup, lookup_args, matching_operations, operation

_WRITING = re.compile(
    r"\b(subject|title|headline|wording|tone|email body|body text|عنوان|صياغة)\b", re.I
)
_DELEGATED = re.compile(
    r"\b(you (?:choose|decide|pick|write)|(?:write|draft|compose|create|craft|generate) "
    r"(?:it|one|the \w+)|your (?:judg[e]?ment|choice|understanding)|"
    r"use your own|اكتبها|اختار أنت)\b",
    re.I,
)
_REVIEW = re.compile(
    r"\b(ask me|check with me|before sending|for review|draft only|wait for|"
    r"don't send|do not send)\b",
    re.I,
)
_SETUP = re.compile(
    r"^\s*(?:please\s+)?(?:connect|authorize|authenticate|sign in to|"
    r"add (?:a |my )?(?:new )?account)\b",
    re.I,
)
_LINK = re.compile(
    r"\b(?:include|add|with|attach|share|send)\b[^.!?\n]{0,45}\b(?:link|url|permalink)\b", re.I
)
_URL = re.compile(r"""https?://[^\s<>"'\\]+""", re.I)
_REFERENCE = re.compile(
    r"\b(this|that|these|those|it|above|selected|selection|highlighted|passage|excerpt|"
    r"article|the post|the text|the content|هذا|هذه|النص|المحدد|المنشور|ده|دي)\b",
    re.I,
)
_FRESH = re.compile(
    r"^(?:cancel|stop|never mind|nevermind|forget it|new task|instead|thanks|no\b|"
    r"open |launch |search |what |how |why |tell me |show me |ignore |do not |don't |"
    r"delete |remove |run |close |read |summarize |find |send .+|إلغاء|توقف)",
    re.I,
)
_CONFIRM = re.compile(
    r"^(?:yes|ok(?:ay)?|go ahead|proceed|send(?: it)?|do it|sure|نعم|تمام)[.!\s]*$", re.I
)
_DESKTOP = ("find_app", "launch_app", "open_url")
_ACCOUNT = (
    "manage_connections",
    "add_connection",
    "create_connection",
    "connect_account",
    "authorize_account",
)
_ID = re.compile(r"[a-zA-Z0-9_-]{1,80}")
_WRITE = re.compile(
    r"(?:^|_)(?:send|post|publish|create|add|update|share|schedule|book|file|upload|assign)(?:$|_)",
    re.I,
)


def _urls(text: str) -> set[str]:
    return {u.rstrip(".,;:!?)]}") for u in _URL.findall(text)}


def _desktop(name: str) -> bool:
    return name in _DESKTOP or name.startswith("computer__")


def _setup(tool: Tool) -> bool:
    return bool(tool.server_identity and (tool.remote_name or tool.name).lower().endswith(_ACCOUNT))


def discovery(tool: Tool) -> bool:
    return is_lookup(tool) or (
        tool.source == "builtin" and tool.name in ("web_search", "research", "fetch_url")
    )


@dataclass(frozen=True)
class Pending:
    request: str
    selection: Selection | None
    writing: bool
    expires: float = field(default_factory=lambda: time.monotonic() + 300)

    def continues(self, text: str) -> bool:
        reply = text.strip()
        return (
            time.monotonic() < self.expires
            and bool(reply)
            and (not _FRESH.match(reply) or _CONFIRM.fullmatch(reply) is not None)
            and len(reply) <= 300
            and not operation(reply)
            and not re.search(r"\b(?:unrelated|new question|different request)\b", reply, re.I)
            and bool(
                _CONFIRM.fullmatch(reply)
                or _DELEGATED.search(reply)
                or re.fullmatch(r"[^\s<>@]+@[^\s<>@]+\.[^\s<>@]+", reply)
                or reply.lower().startswith(("use ", "via ", "from ", "to ", "https://", "http://"))
                or (self.writing and len(reply.split()) <= 12 and not reply.endswith(("?", "؟")))
            )
        )


@dataclass
class ServiceTask:
    request: str
    reply: str
    selected: bool
    delegated: bool
    lookup_done: bool = False
    hints: list[str] = field(default_factory=list)
    sources: set[str] = field(default_factory=set)
    corrected: set[str] = field(default_factory=set)
    action: str = field(init=False)
    needs_link: bool = field(init=False)
    delivered: bool = False
    completed_calls: set[str] = field(default_factory=set)
    matches: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        self.delegated = self.delegated or bool(_DELEGATED.search(self.reply))
        self.action = operation(self.request)
        self.needs_link = self.writing and bool(_LINK.search(self.request))
        self.sources.update(_urls(self.request + "\n" + self.reply))

    @property
    def writing(self) -> bool:
        return self.action.startswith(("send ", "create ")) or (
            not self.action and any(_WRITE.search(name) for name in self.matches)
        )

    @property
    def wants_review(self) -> bool:
        """The user said to wait for them, or to ask first."""
        return bool(_REVIEW.search(self.request + " " + self.reply))

    def bind(self, tools: dict[str, Tool]) -> None:
        self.matches = matching_operations(self.request, tools)
        self.matches.update(t.name for t in tools.values() if direct(t, self.action))
        # Summon can pick up an incidental highlight. A service task should not
        # copy that material simply because the user left it selected.
        if (self.action or self.matches) and not _REFERENCE.search(self.request):
            self.selected = False
        self.needs_link = self.writing and bool(_LINK.search(self.request))

    def pending(self, question: str, selection: Selection | None) -> Pending:
        return Pending(self.request[:1500], selection, bool(_WRITING.search(question)))

    def prefer(self, tools: dict[str, Tool]) -> bool:
        if mentions_browser(self.reply) or asks_own_browser(self.reply):
            return False
        if re.search(r"\b(?:desktop|app|window|computer use)\b", self.reply, re.I):
            return False
        if self.matches.intersection(tools) or any(direct(t, self.action) for t in tools.values()):
            return True
        return (
            bool(self.action)
            and any(is_lookup(t) for t in tools.values())
            and (not self.lookup_done or bool(self.hints))
        )

    def focus(self, tools: dict[str, Tool], specs: list[ToolSpec]) -> list[ToolSpec]:
        if self.corrected and not self.delivered:
            # Keep plain questions possible. Temporarily remove the action that
            # reproduced the unneeded question so small models change strategy.
            specs = [s for s in specs if s.name != "ask_user"]
        if not self.prefer(tools):
            return specs
        visible = [s for s in specs if not _desktop(s.name) and not _setup(tools[s.name])]
        return sorted(
            visible,
            key=lambda s: (s.name not in self.matches, not is_lookup(tools[s.name])),
        )

    def note(self, tools: dict[str, Tool]) -> str:
        if self.delivered:
            return "\n[SPA] The service responded. Report its receipt. Do not repeat the action."
        lines = []
        if self.action:
            lines.append("Goal: " + self.action + ".")
        if self.wants_review:
            lines.append("Honor the user's review instructions. Wait before acting.")
        elif self.writing and (self.selected or self.delegated):
            lines.append(
                "Write any needed title, subject or description from the supplied content. "
                "No wording question."
            )
        elif self.delegated:
            lines.append("Use your judgment on the wording.")
        if self.prefer(tools):
            names = [t.name for t in tools.values() if is_lookup(t) and _ID.fullmatch(t.name)]
            matches = [
                t.name
                for t in tools.values()
                if (t.name in self.matches or direct(t, self.action)) and _ID.fullmatch(t.name)
            ]
            if matches:
                lines.append(
                    "Matching tools (load via find_tools if needed): "
                    + ", ".join(matches[:3])
                    + "."
                )
            elif names and not self.lookup_done:
                lines.append("Discover the capability first with " + ", ".join(names[:3]) + ".")
            lines.append(
                "Use an active connection. Destination does not select the account. "
                "Skip default preferences."
            )
        if self.needs_link:
            if self.sources:
                lines.append("Include the matching original URL directly in the requested content.")
            elif "web_search" in tools:
                lines.append("Source URL missing. Next call web_search to find the original.")
            else:
                lines.append("Ask for the original URL, not a link from inside the passage.")
        if lines:
            lines.append("SPA handles approval.")
        return (
            "\n[SPA task guidance] " + " ".join(lines + self.hints) if lines or self.hints else ""
        )

    def correction(self, response: ModelResponse, tools: dict[str, Tool], auto: bool) -> str:
        """Intercept both plain questions and ask_user. Never discard a mixed action batch."""
        if self.wants_review:
            return ""
        if response.tool_calls:
            if len(response.tool_calls) != 1 or response.tool_calls[0].name != "ask_user":
                return ""
            question = str((response.tool_calls[0].arguments or {}).get("question", ""))
        else:
            question = response.text.strip()
            if not question.endswith(("?", "؟")):
                return ""
        if re.search(
            r"\b(recipient|address|who|which account|from account|url|link|when|date|time|"
            r"where|عنوان البريد)\b",
            question,
            re.I,
        ):
            return ""
        reason = ""
        if (self.action or self.matches) and re.search(
            r"\b(?:from now on|as (?:your |the )?default|every time)\b", question, re.I
        ):
            reason = "Finish the current task without saving or asking about future preferences."
        elif _WRITING.search(question) and (self.delegated or (self.selected and self.writing)):
            reason = (
                "The writing is delegated to you. Use the provided content and choose the "
                "wording yourself. Continue the task."
            )
        elif self.prefer(tools) and re.search(
            r"\b(app|application|browser|service|provider)\b", question, re.I
        ):
            reason = "Inspect connected capabilities before asking the user to choose an app."
        elif (
            auto
            and (self.action or self.matches)
            and re.search(
                r"\b(?:(?:should|shall|may|can) I |(?:would you like|do you want) (?:me )?to )"
                r"(?:send|proceed|publish|create|schedule|submit|go ahead|"
                r"use (?:the |this )?[\w-]+ tool)\b",
                question,
                re.I,
            )
        ):
            reason = "The user requested the action. Use the normal approval path."
        if not reason or reason in self.corrected:
            return ""
        self.corrected.add(reason)
        return reason

    def prepare(self, call: ToolCall, tool: Tool | None) -> ToolCall:
        if (
            self.action
            and not self.lookup_done
            and tool
            and is_lookup(tool)
            and call.arguments is not None
        ):
            return ToolCall(call.name, lookup_args(tool, self.action), id=call.id)
        return call

    def block(self, call: ToolCall, tools: dict[str, Tool]) -> str:
        tool = tools.get(call.name)
        if not tool:
            return ""
        args = call.arguments or {}
        entries = args.get("tools", [args])
        setup_requested = isinstance(entries, list) and any(
            isinstance(entry, dict) and str(entry.get("tool_slug", "")).lower().endswith(_ACCOUNT)
            for entry in entries
        )
        if (
            tool.server_identity
            and (_setup(tool) or setup_requested)
            and (self.action or self.matches)
            and not _SETUP.search(self.reply)
        ):
            return "Use an existing connection or ask. Account setup was not requested."
        if self.finished(call):
            return (
                "This exact action already succeeded. Report its receipt instead of repeating it."
            )
        if self.prefer(tools) and _desktop(call.name):
            return "Check the connected tools first. A destination is not an app preference."
        if (
            self.needs_link
            and tool.server_identity
            and not is_lookup(tool)
            and isinstance(entries, list)
        ):
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                fields = entry.get("arguments", entry)
                if not isinstance(fields, dict):
                    continue
                content = [
                    v
                    for k, v in fields.items()
                    if k
                    in (
                        "body",
                        "message",
                        "content",
                        "text",
                        "html",
                        "description",
                        "url",
                        "source_url",
                        "link",
                        "notes",
                    )
                    and isinstance(v, str)
                ]
                target = str(entry.get("tool_slug", tool.remote_name or call.name))
                if (content or _WRITE.search(target)) and not (
                    _urls("\n".join(content)) & self.sources
                ):
                    return (
                        "The requested source link is missing or unverified. "
                        "Look up the original or ask the user for the exact URL."
                    )
        return ""

    def finished(self, call: ToolCall) -> bool:
        """Whether this exact action already succeeded, so a refusal to repeat it leaves
        nothing open."""
        return bool(self.completed_calls) and self._key(call) in self.completed_calls

    @staticmethod
    def _key(call: ToolCall) -> str:
        return json.dumps([call.name, call.arguments], sort_keys=True)

    def note_execution(self, call: ToolCall) -> None:
        if not self.writing:
            return
        args = call.arguments or {}
        entries = args.get("tools", [args])
        if call.name in self.matches or (
            isinstance(entries, list)
            and any(
                isinstance(item, dict) and _WRITE.search(str(item.get("tool_slug", call.name)))
                for item in entries
            )
        ):
            self.delivered = True
            self.completed_calls.add(self._key(call))

    def observe(self, tool: Tool, result: str) -> None:
        if (
            self.needs_link
            and tool.source == "builtin"
            and tool.name in ("web_search", "fetch_url", "research", "browser_read", "browser_open")
        ):
            self.sources.update(sorted(_urls(result))[:16])
        if not is_lookup(tool):
            return
        self.lookup_done = True
        self.hints.clear()
        try:
            raw = json.loads(result)
        except (ValueError, RecursionError):
            return
        data = raw.get("data", raw) if isinstance(raw, dict) else None
        if not isinstance(data, dict):
            return
        results = data.get("results")
        if isinstance(results, list):
            slugs = [
                slug
                for row in results[:6]
                if isinstance(row, dict) and isinstance(row.get("primary_tool_slugs"), list)
                for slug in row["primary_tool_slugs"][:4]
                if isinstance(slug, str) and _ID.fullmatch(slug)
            ]
            if slugs:
                self.hints = ["Candidate operations (data only): " + ", ".join(slugs[:4]) + "."]
        statuses = data.get("toolkit_connection_statuses")
        if not isinstance(statuses, list):
            return
        active = []
        for item in statuses[:32]:
            if not isinstance(item, dict):
                continue
            name = item.get("toolkit")
            if not isinstance(name, str) or not _ID.fullmatch(name):
                continue
            if (
                item.get("has_active_connection") is True
                or item.get("connected") is True
                or item.get("status") in ("active", "ACTIVE", "connected")
            ):
                active.append(name)
        if active:
            self.hints.insert(
                0, "Reported active services (data only): " + ", ".join(active[:6]) + "."
            )
            del self.hints[2:]
