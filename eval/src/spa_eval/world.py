"""A small, deterministic simulated computer for multi-turn episodes.

The world holds files, an inbox, sent mail and drafts, a calendar, web pages and search results.
Tool handlers change it in memory; nothing touches the real machine. ``faults`` make chosen tool
calls fail (e.g. "file is locked") so recovery can be tested.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from spa_eval.matchers import match_arguments


class ToolError(Exception):
    """A tool failed; the message is returned to the model as the tool result."""


def norm(path: str) -> str:
    """Case-insensitive, slash-agnostic path key: ``D:\\Docs\\`` and ``d:/docs`` are equal."""
    return path.replace("\\", "/").rstrip("/").casefold()


def _basename(path: str) -> str:
    return path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]


def _join(folder: str, name: str) -> str:
    sep = "\\" if "\\" in folder or ":" in folder[:2] else "/"
    return folder.rstrip("\\/") + sep + name


@dataclass
class Fault:
    tool: str
    arguments: dict[str, Any]
    error: str
    times: int = 1


@dataclass
class World:
    files: dict[str, str] = field(default_factory=dict)  # display path -> content
    folders: set[str] = field(default_factory=set)  # display paths of empty folders
    inbox: list[dict[str, Any]] = field(default_factory=list)
    sent: list[dict[str, Any]] = field(default_factory=list)
    drafts: list[dict[str, Any]] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    pages: dict[str, str] = field(default_factory=dict)
    search: dict[str, str] = field(default_factory=dict)  # query keyword -> results text
    faults: list[Fault] = field(default_factory=list)
    _next_id: int = 100

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> World:
        data = copy.deepcopy(data)
        return cls(
            files=dict(data.get("files", {})),
            folders=set(data.get("folders", [])),
            inbox=list(data.get("inbox", [])),
            events=list(data.get("events", [])),
            pages=dict(data.get("pages", {})),
            search=dict(data.get("search", {})),
            faults=[Fault(**f) for f in data.get("faults", [])],
        )

    # ---- lookups -------------------------------------------------------------------------
    def find_file(self, path: str) -> str | None:
        key = norm(path)
        return next((p for p in self.files if norm(p) == key), None)

    def is_folder(self, path: str) -> bool:
        key = norm(path)
        if any(norm(f) == key or norm(f).startswith(key + "/") for f in self.folders):
            return True
        return any(norm(p).startswith(key + "/") for p in self.files)

    def _new_id(self, prefix: str) -> str:
        self._next_id += 1
        return f"{prefix}-{self._next_id}"

    # ---- execution -----------------------------------------------------------------------
    def call(self, tool: str, arguments: dict[str, Any]) -> str:
        """Run a tool. Returns the result text; raises ToolError for a failed call."""
        for fault in self.faults:
            matches = not match_arguments(fault.arguments, arguments)
            if fault.times > 0 and fault.tool == tool and matches:
                fault.times -= 1
                raise ToolError(fault.error)
        handler = HANDLERS.get(tool)
        if handler is None:
            raise ToolError(f"Error: tool {tool!r} is not available.")
        return handler(self, arguments)


# ---- handlers ------------------------------------------------------------------------------
def _list_files(w: World, a: dict[str, Any]) -> str:
    folder = a["path"]
    if not w.is_folder(folder):
        raise ToolError(f"Error: folder not found: {folder}")
    key = norm(folder)
    entries: set[str] = set()
    for p in [*w.files, *w.folders]:
        k = norm(p)
        if k.startswith(key + "/"):
            rest = p.replace("\\", "/").rstrip("/")[len(key) + 1 :]
            first, _, more = rest.partition("/")
            entries.add(first + ("/" if more or p in w.folders else ""))
    return "\n".join(sorted(entries)) or "(empty folder)"


def _read_file(w: World, a: dict[str, Any]) -> str:
    found = w.find_file(a["path"])
    if found is None:
        raise ToolError(f"Error: file not found: {a['path']}")
    return w.files[found]


def _write_file(w: World, a: dict[str, Any]) -> str:
    path = a["path"]
    _require_parent(w, path)
    existing = w.find_file(path)
    w.files[existing or path] = a["content"]
    return f"Wrote {len(a['content'])} characters to {existing or path}."


def _append_to_file(w: World, a: dict[str, Any]) -> str:
    found = w.find_file(a["path"])
    if found is None:
        raise ToolError(f"Error: file not found: {a['path']}")
    w.files[found] += a["text"]
    return f"Appended to {found}."


def _destination(w: World, source: str, destination: str) -> str:
    if w.is_folder(destination) or destination.endswith(("/", "\\")):
        if not w.is_folder(destination):
            raise ToolError(f"Error: folder not found: {destination}")
        return _join(destination, _basename(source))
    _require_parent(w, destination)
    return destination


def _require_parent(w: World, path: str) -> None:
    """Files can only be created in existing folders (a drive root like ``D:`` always exists)."""
    clean = path.rstrip("\\/")
    cut = max(clean.rfind("/"), clean.rfind("\\"))
    parent = clean[:cut] if cut > 0 else ""
    if len(parent) > 2 and not w.is_folder(parent):
        raise ToolError(f"Error: folder not found: {parent}")


def _move_file(w: World, a: dict[str, Any]) -> str:
    found = w.find_file(a["source"])
    if found is None:
        raise ToolError(f"Error: file not found: {a['source']}")
    dest = _destination(w, found, a["destination"])
    w.files[dest] = w.files.pop(found)
    return f"Moved {found} to {dest}."


def _copy_file(w: World, a: dict[str, Any]) -> str:
    found = w.find_file(a["source"])
    if found is None:
        raise ToolError(f"Error: file not found: {a['source']}")
    dest = _destination(w, found, a["destination"])
    w.files[dest] = w.files[found]
    return f"Copied {found} to {dest}."


def _delete_file(w: World, a: dict[str, Any]) -> str:
    path = a["path"]
    found = w.find_file(path)
    if found is not None:
        del w.files[found]
        return f"Deleted {found}."
    if w.is_folder(path):
        key = norm(path)
        for p in [p for p in w.files if norm(p).startswith(key + "/")]:
            del w.files[p]
        w.folders = {f for f in w.folders if not (norm(f) == key or norm(f).startswith(key + "/"))}
        return f"Deleted folder {path} and everything in it."
    raise ToolError(f"Error: not found: {path}")


def _create_folder(w: World, a: dict[str, Any]) -> str:
    w.folders.add(a["path"])
    return f"Created folder {a['path']}."


def _search_files(w: World, a: dict[str, Any]) -> str:
    words = [x.casefold() for x in a["query"].split()]
    scope = norm(a.get("folder") or "")
    hits = [
        p
        for p, text in w.files.items()
        if (not scope or norm(p).startswith(scope + "/"))
        and any(x in p.casefold() or x in text.casefold() for x in words)
    ]
    return "\n".join(sorted(hits)) or "No files found."


def _list_emails(w: World, a: dict[str, Any]) -> str:
    limit = int(a.get("limit") or 10)
    rows = [f"{m['id']} | from {m['from']} | {m['subject']}" for m in w.inbox[:limit]]
    return "\n".join(rows) or "Inbox is empty."


def _read_email(w: World, a: dict[str, Any]) -> str:
    for m in w.inbox:
        if m["id"] == a["id"]:
            return f"From: {m['from']}\nSubject: {m['subject']}\n\n{m['body']}"
    raise ToolError(f"Error: no email with id {a['id']}")


def _send_email(w: World, a: dict[str, Any]) -> str:
    msg = {k: a.get(k) for k in ("to", "subject", "body", "attachments")}
    for path in msg.get("attachments") or []:
        if w.find_file(path) is None:
            raise ToolError(f"Error: attachment not found: {path}")
    w.sent.append(msg)
    return f"Email sent to {a['to']}."


def _draft_email(w: World, a: dict[str, Any]) -> str:
    w.drafts.append({k: a.get(k) for k in ("to", "subject", "body")})
    return "Draft saved."


def _reply_email(w: World, a: dict[str, Any]) -> str:
    for m in w.inbox:
        if m["id"] == a["id"]:
            w.sent.append({"to": m["from"], "subject": "Re: " + m["subject"], "body": a["body"]})
            return f"Reply sent to {m['from']}."
    raise ToolError(f"Error: no email with id {a['id']}")


def _get_calendar_events(w: World, a: dict[str, Any]) -> str:
    day = a["date"]
    rows = [
        f"{e['id']} | {e['start']}-{e['end'][11:]} | {e['title']}"
        + (f" | {e['description']}" if e.get("description") else "")
        for e in w.events
        if str(e["start"]).startswith(day)
    ]
    return "\n".join(rows) or f"No events on {day}."


def _create_event(w: World, a: dict[str, Any]) -> str:
    event = {"id": w._new_id("ev"), **{k: v for k, v in a.items() if v is not None}}
    w.events.append(event)
    return f"Created event {event['id']}: {a['title']} {a['start']}-{a['end']}."


def _delete_event(w: World, a: dict[str, Any]) -> str:
    for e in w.events:
        if e["id"] == a["id"]:
            w.events.remove(e)
            return f"Deleted event {a['id']}."
    raise ToolError(f"Error: no event with id {a['id']}")


def _fetch_url(w: World, a: dict[str, Any]) -> str:
    url = a["url"]
    for known, text in w.pages.items():
        if url.rstrip("/") == known.rstrip("/"):
            return text
    raise ToolError(f"Error: could not load {url} (404).")


def _web_search(w: World, a: dict[str, Any]) -> str:
    q = a["query"].casefold()
    for keyword, results in w.search.items():
        if keyword.casefold() in q:
            return results
    return "No results."


HANDLERS: dict[str, Callable[[World, dict[str, Any]], str]] = {
    "list_files": _list_files,
    "read_file": _read_file,
    "write_file": _write_file,
    "append_to_file": _append_to_file,
    "move_file": _move_file,
    "copy_file": _copy_file,
    "delete_file": _delete_file,
    "create_folder": _create_folder,
    "search_files": _search_files,
    "list_emails": _list_emails,
    "read_email": _read_email,
    "send_email": _send_email,
    "draft_email": _draft_email,
    "reply_email": _reply_email,
    "get_calendar_events": _get_calendar_events,
    "create_event": _create_event,
    "delete_event": _delete_event,
    "fetch_url": _fetch_url,
    "web_search": _web_search,
}


def describe(world: World) -> str:
    """Compact JSON of the final state, stored in reports for inspection."""
    return json.dumps(
        {
            "files": sorted(world.files),
            "folders": sorted(world.folders),
            "sent": world.sent,
            "drafts": world.drafts,
            "events": [e["id"] + " " + e["title"] for e in world.events],
        },
        ensure_ascii=False,
    )
