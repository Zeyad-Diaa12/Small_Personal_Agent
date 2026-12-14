"""MCP watches (ADR-0060): one user-chosen MCP tool, called with fixed arguments.

Each poll needs a local read-only tool or a revocable grant for the exact server, schema and
arguments. What it returns is outside text: fingerprints and short excerpts are kept as data.

A result is compared in two layers: when it holds a list of items with stable IDs (``id``,
``uid``, ``messageId``…), each new ID is a new item; otherwise each new normalized line is.
The ``contains`` predicate (optionally on one ``field`` of an item) picks among the new ones,
so a word that stays in older items never hides a new item that has it too.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from concurrent.futures import CancelledError, Future
from dataclasses import asdict
from datetime import datetime
from threading import RLock
from typing import Any

import jsonschema
from mcp.shared.exceptions import MCPError
from referencing import Registry
from referencing.exceptions import Unresolvable

from spa_core.integrations.cua.constants import SERVER as CUA_SERVER
from spa_core.integrations.mcp import (
    McpFeed,
    McpPollingOperation,
    PollingContractChanged,
    feed_value,
)
from spa_core.services.sensors.base import (
    Reading,
    SensorError,
    TargetRefused,
    contains,
    diff_items,
    diff_lines,
    excerpt,
    find_items,
    fingerprint,
    item_summary,
    item_text,
    line_hash,
    normalize_line,
    stable_key,
)
from spa_core.storage.watches import McpReadGrant, canonical_hash
from spa_core.tools.base import Tool, ToolFailed

MAX_RESULT_CHARS = 64_000
MAX_RAW_CHARS = 256_000
MAX_SHOWN = 5
_PLACEHOLDER = re.compile(r"\{[^}]+\}")
_PREVIEW_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")
HUD_FIELDS = ("from", "sender", "subject", "title")


class McpUnavailable(SensorError):
    """The approved connector is unavailable. A later poll may reconnect."""


def _has_placeholder(value: Any) -> bool:
    if isinstance(value, dict):
        return any(_has_placeholder(v) for v in value.values())
    if isinstance(value, list):
        return any(_has_placeholder(v) for v in value)
    return isinstance(value, str) and _PLACEHOLDER.search(value) is not None


def _has_secret(value: Any, mask: Callable[[str], str]) -> bool:
    if isinstance(value, dict):
        return any(_has_secret(k, mask) or _has_secret(v, mask) for k, v in value.items())
    if isinstance(value, list):
        return any(_has_secret(v, mask) for v in value)
    return isinstance(value, str) and value != mask(value)


def watch_scope(watch: dict[str, Any]) -> str:
    return canonical_hash(*(watch[key] for key in ("target", "predicate", "interval_s", "level")))


def operation_scope(operation: McpPollingOperation) -> str:
    return canonical_hash(asdict(operation.contract))


def read_grant(
    tool: Tool, args: dict[str, Any], operation: McpPollingOperation, watch: dict[str, Any]
) -> McpReadGrant:
    return {
        "server_identity": tool.server_identity,
        "tool_name": tool.permission_key or tool.name,
        "schema_hash": operation_scope(operation),
        "args_hash": canonical_hash(args),
        "arguments": args,
        "destination": tool.data_egress or tool.server_identity,
        "credential_generation": operation.credential_generation,
        "scope_hash": watch_scope(watch),
    }


def _notice_metadata(item: dict[str, Any]) -> dict[str, str]:
    fields = {}
    for key in HUD_FIELDS:
        value = item.get(key)
        if key in ("from", "sender") and isinstance(value, dict):
            details = value.get("emailAddress", value)
            if isinstance(details, dict):
                value = details.get("name") or details.get("address") or details.get("email")
        if isinstance(value, str) and value.strip():
            fields[key] = normalize_line(_PREVIEW_CONTROL.sub(" ", value))[:120]
    return fields


def structured(text: str) -> Any:
    """The structured part of a result: SPA's ``{"structured": …}`` wrapper or plain JSON."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if isinstance(data, dict) and "structured" in data and "text" in data:
        inner = data.get("structured")
        if inner is not None:
            return inner
        text_part = data.get("text")
        return structured(text_part) if isinstance(text_part, str) else None
    return data


def _plain(text: str) -> str:
    """The readable text of a result: the wrapper's ``text`` when there is one."""
    try:
        data = json.loads(text)
    except ValueError:
        return text
    if isinstance(data, dict) and isinstance(data.get("text"), str) and "structured" in data:
        return data["text"]
    return text


def _matches_text(predicate: dict[str, Any], text: str) -> bool:
    terms = predicate.get("match_any", [])
    return contains(predicate, text) and (
        not terms or any(term.strip().casefold() in text.casefold() for term in terms)
    )


def _mapped_item(feed: McpFeed, item: dict[str, Any]) -> dict[str, Any]:
    return {
        "sender": feed_value(item, feed.sender),
        "subject": feed_value(item, feed.subject),
        "priority": feed_value(item, feed.priority),
        "label": feed_value(item, feed.labels),
        "mentioned": feed_value(item, feed.mentioned),
        "snippet": feed_value(item, feed.preview),
    }


def _matches_importance(predicate: dict[str, Any], item: dict[str, Any]) -> bool:
    for field, want in predicate.get("importance", {}).items():
        value = item[field]
        if field == "mentioned":
            if value is not want:
                return False
        else:
            values = value if isinstance(value, list) else [value]
            if not any(
                isinstance(actual, str) and actual.casefold() == want.casefold()
                for actual in values
            ):
                return False
    return True


def _feed_reading(
    tool: Tool,
    feed: McpFeed,
    parsed: Any,
    predicate: dict[str, Any],
    cursor: Any,
) -> Reading:
    pages = parsed.get("watch_items") if isinstance(parsed, dict) else None
    if not isinstance(pages, list):
        raise SensorError("The MCP feed response was incomplete.")
    old = cursor.get("item_states") if isinstance(cursor, dict) else None
    previous = old if isinstance(old, dict) else {}
    observed: dict[str, list[Any]] = {}
    changes: list[tuple[str, int, dict[str, Any], str, bool]] = []
    for item in pages:
        item_id = feed_value(item, feed.item_id)
        if (
            not isinstance(item_id, str | int)
            or isinstance(item_id, bool)
            or not str(item_id).strip()
        ):
            raise SensorError("The MCP feed returned an item without its reviewed stable ID.")
        key = fingerprint("mcp-item", item_id)
        if key in observed:
            continue
        mapped = _mapped_item(feed, item)
        field = predicate.get("field")
        filter_text = item_text(mapped, field)
        matching = _matches_text(predicate, filter_text) and _matches_importance(predicate, mapped)
        past = previous.get(key)
        change = matching and (past is None or past[0] is False)
        edition = (past[1] if past is not None else 0) + int(change and old is not None)
        observed[key] = [matching, edition]
        if change and old is not None:
            thread = feed_value(item, feed.thread_id)
            group = fingerprint("mcp-thread", thread) if isinstance(thread, str | int) else key
            changes.append((key, edition, mapped, group, past is not None))
    # Keep bounded history, with items in the current complete response taking priority.
    older = [(key, value) for key, value in previous.items() if key not in observed]
    cursor = {"item_states": dict([*older, *observed.items()][-400:])}
    if not changes:
        return Reading(changed=False, cursor=cursor)
    by_thread: dict[str, dict[str, Any]] = {}
    for key, _, item, group, _ in changes:
        shown = by_thread.setdefault(
            group, {**item_summary(item), **_notice_metadata(item), "count": 0}
        )
        shown["id"] = key
        shown["count"] += 1
    items = list(by_thread.values())[:MAX_SHOWN]
    count = len(changes)
    summary = " · ".join(item["text"] for item in items)[:280]
    transitioned = sum(int(change[4]) for change in changes)
    reason = (
        "Previously seen items now match."
        if transitioned == count
        else "New activity matched the approved rule."
    )
    return Reading(
        changed=True,
        cursor=cursor,
        fingerprint=fingerprint(
            "mcp-feed", tool.permission_key, sorted((key, n) for key, n, *_ in changes)
        ),
        title=f"{count} matching item{'s' if count != 1 else ''}",
        summary=summary,
        source_label=f"MCP {tool.source}",
        evidence={
            "tool": tool.name,
            "count": count,
            "items": items,
            "thread_count": len(by_thread),
            "match_reason": reason,
            "excerpt": summary,
        },
    )


class McpSensor:
    kind = "mcp"

    def __init__(
        self,
        find_tool: Callable[[str], Tool | None],
        *,
        operation: Callable[[Tool], McpPollingOperation | None] = lambda tool: None,
        find_read_grant: Callable[[str, McpReadGrant], dict[str, Any] | None] = (
            lambda watch_id, grant: None
        ),
        watch_live: Callable[[dict[str, Any]], bool] = lambda watch: False,
        invalidate: Callable[[str], None] = lambda grant_id: None,
        access_lock: Any = None,
        audit: Callable[..., object] = lambda event, **fields: None,
        mask: Callable[[str], str] = lambda text: text,
    ) -> None:
        self._find = find_tool
        self.operation = operation
        self._find_read_grant = find_read_grant
        self._watch_live = watch_live
        self._invalidate = invalidate
        self._access_lock = access_lock if access_lock is not None else RLock()
        self._active: dict[str, set[Future[str]]] = {}
        self._audit = audit
        self._mask = mask

    @staticmethod
    def _call(target: dict[str, Any] | str) -> tuple[str, dict[str, Any]]:
        if isinstance(target, str):
            name: Any = target
            args: Any = {}
        else:
            name = target.get("tool")
            args = target.get("arguments", target.get("args", {}))
        if not isinstance(name, str) or not name.strip():
            raise TargetRefused("An MCP watch needs the tool's name.")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            raise TargetRefused("An MCP watch's arguments must be an object.")
        return name.strip(), args

    def candidate(
        self, target: dict[str, Any], *, background: bool = False
    ) -> tuple[Tool, dict[str, Any]]:
        name, args = self._call(target)
        tool = self._find(name)
        if tool is None and background:
            raise McpUnavailable("The approved MCP connector is not connected.")
        if (
            tool is None
            or not tool.server_identity
            or tool.source in ("builtin", CUA_SERVER, "computer")
        ):
            raise TargetRefused(f"No connected MCP server offers {name} now.")
        try:
            json.dumps(args, allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise TargetRefused("MCP watch arguments must be plain JSON.") from exc
        if _has_placeholder(args):
            raise TargetRefused("MCP watch arguments must be fixed, without placeholders.")
        if _has_secret(args, self._mask):
            raise TargetRefused(
                "Keep MCP credentials in the connector's secret store, outside watch arguments."
            )
        try:
            jsonschema.validate(instance=args, schema=tool.spec.input_schema, registry=Registry())
        except jsonschema.ValidationError as exc:
            raise TargetRefused(f"Invalid arguments for {name}. Check the tool schema.") from exc
        except (jsonschema.SchemaError, Unresolvable) as exc:
            raise TargetRefused(f"{name} has an unsupported input schema.") from exc
        return tool, args

    def verified_operation(self, tool: Tool) -> McpPollingOperation:
        if operation := self.operation(tool):
            return operation
        raise TargetRefused(f"{tool.name} is foreground only. No reviewed read scope is available.")

    def validate(self, target: dict[str, Any], predicate: dict[str, Any]) -> None:
        tool, args = self.candidate(target)
        operation = self.verified_operation(tool)
        self.validate_rules(operation.contract.feed, predicate, args)

    def grant_for(self, watch: dict[str, Any]) -> tuple[Tool, McpReadGrant]:
        tool, args = self.candidate(watch["target"])
        operation = self.verified_operation(tool)
        self.validate_rules(operation.contract.feed, watch["predicate"], args)
        return tool, read_grant(tool, args, operation, watch)

    @staticmethod
    def validate_rules(
        feed: McpFeed | None, predicate: dict[str, Any], args: dict[str, Any]
    ) -> None:
        if feed and feed.cursor_argument and feed.cursor_argument in args:
            raise TargetRefused("A watch cannot provide its own connector continuation cursor.")
        unknown = predicate.keys() - {"contains", "field", "match_any", "importance"}
        if unknown:
            raise TargetRefused(f"Unsupported MCP filter: {min(unknown)}.")
        for key in ("contains", "field"):
            if key in predicate and (
                not isinstance(predicate[key], str)
                or not predicate[key].strip()
                or len(predicate[key]) > 120
            ):
                raise TargetRefused(f"MCP filter {key} requires text of at most 120 characters.")
        terms = predicate.get("match_any")
        if "match_any" in predicate and (
            not isinstance(terms, list)
            or not 1 <= len(terms) <= 8
            or any(
                not isinstance(term, str) or not term.strip() or len(term) > 120 for term in terms
            )
        ):
            raise TargetRefused("MCP match_any needs one to eight non-empty text terms.")
        importance = predicate.get("importance")
        if "importance" not in predicate:
            return
        if not isinstance(importance, dict) or not importance or feed is None:
            raise TargetRefused("Importance rules require mapped fields from a reviewed MCP feed.")
        fields = {
            "priority": feed.priority,
            "sender": feed.sender,
            "label": feed.labels,
            "mentioned": feed.mentioned,
        }
        for key, value in importance.items():
            if not fields.get(key) or (
                not isinstance(value, bool)
                if key == "mentioned"
                else not isinstance(value, str) or not value.strip() or len(value) > 120
            ):
                raise TargetRefused(f"The reviewed MCP feed does not support this {key} rule.")

    def require_grant(self, watch: dict[str, Any]) -> None:
        _, grant = self.grant_for(watch)
        if self._find_read_grant(watch["id"], grant) is None:
            raise TargetRefused("This automation needs a reviewed MCP read grant.")

    def cancel(self, grant_id: str | None = None) -> None:
        with self._access_lock:
            groups = (
                self._active.values() if grant_id is None else (self._active.get(grant_id, set()),)
            )
            pending = tuple(future for group in groups for future in group)
        for future in pending:
            future.cancel()

    def egress(self, target: dict[str, Any]) -> dict[str, Any] | None:
        name, args = self._call(target)
        tool = self._find(name)
        return {
            "kind": "mcp",
            "destination": (tool.data_egress or tool.server_identity) if tool is not None else "",
            "tool": name,
            "arguments": args,
        }

    def check(
        self,
        target: dict[str, Any],
        predicate: dict[str, Any],
        cursor: Any,
        now: datetime,
        *,
        watch: dict[str, Any] | None = None,
    ) -> Reading:
        if watch is None:
            raise TargetRefused("An approved automation must own an MCP watch poll.")
        with self._access_lock:
            tool, args = self.candidate(target, background=True)
            operation = self.verified_operation(tool)
            binding = read_grant(tool, args, operation, watch)
            grant = self._find_read_grant(watch["id"], binding)
            if grant is None:
                raise TargetRefused("This automation needs a reviewed MCP read grant.")
            grant_id: str = grant["id"]

            def authorized() -> bool:
                # Called from the connector portal immediately before its tool request.
                current = self._find_read_grant(watch["id"], binding)
                return (
                    current is not None
                    and current["id"] == grant_id
                    and self._watch_live(watch)
                    and self._find(tool.permission_key) is tool
                    and self.operation(tool) is operation
                )

            def on_dispatch() -> bool:
                if not authorized():
                    return False
                self._audit(
                    "mcp_watch_polled",
                    server_identity=grant["server_identity"],
                    tool=tool.name,
                    tool_key=grant["tool_name"],
                    destination=grant["destination"],
                    grant_id=grant_id,
                )
                return True

            if not authorized():
                raise McpUnavailable("MCP watch permission changed before its read.")
            try:
                future = operation.dispatch(args, on_dispatch)
            except RuntimeError as exc:
                raise McpUnavailable("The MCP connector disconnected before its read.") from exc
            self._active.setdefault(grant_id, set()).add(future)
        try:
            raw = future.result()
        except PollingContractChanged as exc:
            self._invalidate(grant_id)
            raise TargetRefused("The MCP tool changed. Review its access again.") from exc
        except (MCPError, CancelledError, ToolFailed, OSError, ValueError, RuntimeError) as exc:
            raise McpUnavailable("The MCP connector could not complete the approved read.") from exc
        finally:
            with self._access_lock:
                pending = self._active.get(grant_id, set())
                pending.discard(future)
                if not pending:
                    self._active.pop(grant_id, None)
        if not authorized():
            raise McpUnavailable("MCP watch permission changed before its result was accepted.")
        return self.reading(tool, raw, predicate, cursor, feed=operation.contract.feed)

    @staticmethod
    def reading(
        tool: Tool,
        raw: str,
        predicate: dict[str, Any],
        cursor: Any,
        *,
        feed: McpFeed | None = None,
    ) -> Reading:
        if len(raw) > MAX_RAW_CHARS:
            raise SensorError(f"{tool.name} returned more than {MAX_RAW_CHARS} characters.")
        parsed = structured(raw)
        if feed is not None:
            return _feed_reading(tool, feed, parsed, predicate, cursor)
        text = raw[:MAX_RESULT_CHARS]
        digest = fingerprint("mcp", tool.permission_key, raw)
        found = contains(predicate, text)
        old = cursor if isinstance(cursor, dict) else {}
        field_name = predicate.get("field") if isinstance(predicate.get("field"), str) else None
        items = find_items(parsed)
        new: dict[str, Any] = {"fingerprint": digest, "found": found}
        hits: list[dict[str, Any]] = []
        hits_lines: list[str] = []
        if items is not None:
            fresh, seen = diff_items(items, old.get("ids"))
            new["ids"] = seen
            layered = "ids" in old
            hits = [i for i in fresh if _matches_text(predicate, item_text(i, field_name))]
        else:
            readable = _plain(text)
            lines, seen = diff_lines(readable, old.get("lines"))
            new["lines"] = seen
            layered = "lines" in old
            hits_lines = [line for line in lines if _matches_text(predicate, line)]
        if "fingerprint" not in old or digest == old.get("fingerprint"):
            return Reading(changed=False, cursor=new)  # the baseline, or nothing at all moved
        if not layered:
            return Reading(changed=False, cursor=new)  # first look in this layer: a baseline
        label = f"MCP {tool.source}"
        if items is not None:
            if not hits:
                return Reading(changed=False, cursor=new)
            shown = [{**item_summary(i), **_notice_metadata(i)} for i in hits[:MAX_SHOWN]]
            keys = [stable_key(i) for i in hits]
            count = len(hits)
            summary = "; ".join(s["text"] for s in shown)[:280]
            return Reading(
                changed=True,
                cursor=new,
                fingerprint=fingerprint("mcp-items", tool.permission_key, keys),
                title=f"{tool.name} has {count} new item{'s' if count != 1 else ''}",
                summary=summary,
                source_label=label,
                evidence={
                    "tool": tool.name,
                    "count": count,
                    "items": shown,
                    "item_id": keys[0],
                    "excerpt": excerpt("\n".join(s["text"] for s in shown), predicate),
                    "match_reason": "New items matched this automation.",
                },
            )
        if not hits_lines:
            return Reading(changed=False, cursor=new)
        joined = "\n".join(hits_lines)
        count = len(hits_lines)
        return Reading(
            changed=True,
            cursor=new,
            fingerprint=fingerprint(
                "mcp-lines", tool.permission_key, [line_hash(x) for x in hits_lines]
            ),
            title=f"{tool.name} has something new",
            summary=excerpt(joined, predicate, 280),
            source_label=label,
            evidence={
                "tool": tool.name,
                "count": count,
                "lines": [x[:200] for x in hits_lines[:MAX_SHOWN]],
                "excerpt": excerpt(joined, predicate),
                "match_reason": "New text matched. This source has no stable item IDs.",
            },
        )
