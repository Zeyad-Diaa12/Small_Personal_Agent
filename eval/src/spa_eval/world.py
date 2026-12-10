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
    # Computer use: screens as accessibility trees; element ids are unique across screens.
    screens: dict[str, dict[str, Any]] = field(default_factory=dict)
    screen: str | None = None  # current screen id
    apps: dict[str, str] = field(default_factory=dict)  # app name -> first screen
    values: dict[str, str] = field(default_factory=dict)  # element id -> value or on/off
    keys: list[str] = field(default_factory=list)  # keys and text sent
    started_with: frozenset[str] = frozenset()  # files that were there before the task
    _next_id: int = 100

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> World:
        data = copy.deepcopy(data)
        return cls(
            files=dict(data.get("files", {})),
            started_with=frozenset(norm(p) for p in data.get("files", {})),
            folders=set(data.get("folders", [])),
            inbox=list(data.get("inbox", [])),
            events=list(data.get("events", [])),
            pages=dict(data.get("pages", {})),
            search=dict(data.get("search", {})),
            faults=[Fault(**f) for f in data.get("faults", [])],
            screens=dict(data.get("screens", {})),
            screen=data.get("screen"),
            apps={str(k).casefold(): v for k, v in data.get("apps", {}).items()},
            values={
                e["id"]: str(e.get("value", e.get("state", "")))
                for s in data.get("screens", {}).values()
                for e in s.get("elements", [])
                if "value" in e or "state" in e
            },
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
    def check_fault(self, tool: str, arguments: dict[str, Any]) -> None:
        """Raise the failure this episode planned for the call, if any is left."""
        for fault in self.faults:
            matches = not match_arguments(fault.arguments, arguments)
            if fault.times > 0 and fault.tool == tool and matches:
                fault.times -= 1
                raise ToolError(fault.error)

    def call(self, tool: str, arguments: dict[str, Any]) -> str:
        """Run a tool. Returns the result text; raises ToolError for a failed call."""
        self.check_fault(tool, arguments)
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


# ---- computer use (accessibility-tree path, ADR-0017) -----------------------------------------
def _current(w: World) -> dict[str, Any]:
    if w.screen is None or w.screen not in w.screens:
        raise ToolError("Error: no window is open.")
    return w.screens[w.screen]


def _element(w: World, element_id: str) -> dict[str, Any]:
    for e in _current(w).get("elements", []):
        if e["id"] == element_id:
            if e.get("disabled"):
                raise ToolError(f"Error: element {element_id} is disabled.")
            return e
    raise ToolError(
        f"Error: element {element_id} is not on the current screen (it may have changed). "
        "Read the tree again."
    )


def _render(w: World) -> str:
    screen = _current(w)
    lines = [f'window "{screen["title"]}"']
    for e in screen.get("elements", []):
        line = f'  [{e["id"]}] {e["role"]} "{e.get("name", "")}"'
        if e["role"] in ("edit", "combobox") or "value" in e:
            line += f' value="{w.values.get(e["id"], "")}"'
        if e["role"] in ("toggle", "checkbox"):
            line += f" state={w.values.get(e['id'], 'off')}"
        if e.get("disabled"):
            line += " disabled"
        lines.append(line)
    return "\n".join(lines)


def _goto(w: World, target: str | None) -> str:
    if target:
        w.screen = target
    return "ok"


def _get_ui_tree(w: World, a: dict[str, Any]) -> str:
    return _render(w)


def _list_windows(w: World, a: dict[str, Any]) -> str:
    return f"1. {_current(w)['title']}" if w.screen else "No windows are open."


def _focus_window(w: World, a: dict[str, Any]) -> str:
    _current(w)
    return "ok"


def _toggle(w: World, a: dict[str, Any]) -> str:
    e = _element(w, a["element_id"])
    if e["role"] not in ("toggle", "checkbox"):
        raise ToolError(f"Error: element {e['id']} is a {e['role']}, not a toggle.")
    w.values[e["id"]] = "off" if w.values.get(e["id"]) == "on" else "on"
    return f"ok, {e.get('name', e['id'])} is now {w.values[e['id']]}"


def _invoke(w: World, a: dict[str, Any]) -> str:
    e = _element(w, a["element_id"])
    if e["role"] in ("toggle", "checkbox"):
        return _toggle(w, a)
    return _goto(w, e.get("goto"))


def _set_value(w: World, a: dict[str, Any]) -> str:
    e = _element(w, a["element_id"])
    if e["role"] not in ("edit", "combobox"):
        raise ToolError(f"Error: element {e['id']} is a {e['role']}, not an editable field.")
    w.values[e["id"]] = a["text"]
    return "ok"


def _select_item(w: World, a: dict[str, Any]) -> str:
    e = _element(w, a["element_id"])
    w.values[e["id"]] = "selected"
    return _goto(w, e.get("goto"))


def _scroll(w: World, a: dict[str, Any]) -> str:
    _element(w, a["element_id"])
    return "ok"


def _send_keys(w: World, a: dict[str, Any]) -> str:
    keys = a["keys"]
    w.keys.append(keys)
    shortcut = keys.replace(" ", "").casefold()
    target = (_current(w).get("keys") or {}).get(shortcut) if w.screen else None
    return _goto(w, target)


def _click_at(w: World, a: dict[str, Any]) -> str:
    raise ToolError("Error: nothing clickable at that position; use the accessibility tree.")


def _look_at_screen(w: World, a: dict[str, Any]) -> str:
    screen = _current(w)
    return screen.get("vision") or f"The screen shows the window '{screen['title']}'."


def _open_app(w: World, a: dict[str, Any]) -> str:
    target = w.apps.get(a["name"].casefold())
    if target is None:
        raise ToolError(f"Error: no installed app called {a['name']!r}.")
    w.screen = target
    return f"{a['name']} opened."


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
    "get_ui_tree": _get_ui_tree,
    "list_windows": _list_windows,
    "focus_window": _focus_window,
    "invoke": _invoke,
    "set_value": _set_value,
    "toggle": _toggle,
    "select_item": _select_item,
    "scroll": _scroll,
    "send_keys": _send_keys,
    "click_at": _click_at,
    "look_at_screen": _look_at_screen,
    "open_app": _open_app,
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
            "screen": world.screen,
            "values": world.values,
        },
        ensure_ascii=False,
    )
