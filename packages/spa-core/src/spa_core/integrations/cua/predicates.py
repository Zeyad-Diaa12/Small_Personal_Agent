"""Policy metadata predicates and privacy checks for cua-driver tools (ADR-0017, ADR-0027)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from spa_core.integrations import code_hosts, local_apps, private_windows
from spa_core.integrations.cua.constants import COORDS
from spa_core.integrations.cua.schema import as_int, step_actions
from spa_core.integrations.cua_grounding import Row
from spa_core.shared import page_signals


def not_answering(text: str, structured: dict[str, Any]) -> bool:
    """Whether a window read timed out with no accessibility response."""
    timed_out = structured.get("truncation_reason") == "timeout"
    return "did not answer" in text or (timed_out and not structured.get("element_count"))


# Tools whose names only find or start an app: SPA leaves private windows out of what they return.
_FINDERS = frozenset({"list_windows", "list_apps", "launch_app"})


def private_target(remote: str, args: dict[str, Any]) -> str | None:
    """Return why a call would touch a private window or app, or ``None``."""
    if remote == "get_desktop_state":
        return private_windows.private_on_screen()
    for t, named in _targets(remote, args):
        pid, window = as_int(t.get("pid")), as_int(t.get("window_id"))
        reason = private_windows.private_reason(pid, window)
        if reason is None and pid and window is None and remote != "kill_app":
            reason = private_windows.private_window_of(pid)
        if reason:
            return reason
        for key in ("app", "window"):
            value = t.get(key)
            if isinstance(value, str):
                reason = private_windows.private_named(value, acts=remote not in _FINDERS)
                if reason:
                    return reason
        value = t.get("name")
        if named and "role" not in t and isinstance(value, str):
            reason = private_windows.private_name(value)
            if reason:
                return reason
    return None


def _targets(remote: str, args: dict[str, Any]) -> list[tuple[dict[str, Any], bool]]:
    """Everything in a call that can name a window, and whether its ``name`` may be an app's
    rather than a control's. The checks of a step and the read after the last one name windows
    too, and the driver tells what it found there."""
    named = remote != "launch_app"
    found = [(args, named)]
    steps = [s for s in args.get("steps") or [] if isinstance(s, dict)]
    found += [(s, named) for s in steps]
    found += [(t, named) for _, t in step_actions(args)]
    looks = [args.get("observe")]
    for step in [*steps, *(t for _, t in step_actions(args))]:
        for check in (step.get("wait_for"), step.get("expect")):
            looks += check if isinstance(check, list) else [check]
    return found + [(look, False) for look in looks if isinstance(look, dict)]


def runs_code(tool: str, t: dict[str, Any], outer: dict[str, Any]) -> bool:
    """Whether keyboard input or a double-click targets a program that executes code."""
    if tool not in code_hosts.INPUT_TOOLS:
        return False
    if tool in ("hotkey", "press_key") and code_hosts.launcher_chord(t.get("keys", t.get("key"))):
        return True
    if code_hosts.names_code_host(
        t.get("app"), t.get("window"), outer.get("app"), outer.get("window")
    ):
        return True
    pid = as_int(t.get("pid", outer.get("pid")))
    window = as_int(t.get("window_id", outer.get("window_id")))
    return code_hosts.window_runs_code(pid, window)


# Controls that act when pressed; a longer name on anything else (a list row, a paragraph) that
# happens to hold "send" or "delete" is only text.
_ACTING = ("Button", "SplitButton", "MenuItem", "Hyperlink")
_SHORT_NAME = 3
# What can send with one press: not a tab, list or tree item, menu, tick box, choice or field.
_SENDING = ("Button", "SplitButton", "Hyperlink")
_CTRL = {"ctrl", "control"}
_CHORD = _CTRL | {"alt", "cmd", "win"}
# Fields where Enter looks something up instead of sending it.
_LOOKUP = ("search", "find", "filter", "address", "url", "go to", "بحث", "ابحث", "عنوان")


def focus_denied(message: str) -> bool:
    """Driver failures that explicitly confirm focus was refused before delivery."""
    message = message.casefold()
    return (
        message.startswith("bring_to_front:") and "foreground activation failed" in message
    ) or (message.startswith("foreground_unavailable:") and "no input was sent" in message)


def is_lookup(name: str) -> bool:
    """Whether a field is for looking something up, not part of what is sent."""
    return page_signals.mentions(name, _LOOKUP)


def presses(
    remote: str,
    args: dict[str, Any],
    row: Row | None,
    cursor: tuple[str, str, str] | None,
) -> bool:
    """Whether a call presses something that can send (ADR-0070): a button or link, or Enter with
    the cursor in a field (role, name, id). Shift+Enter only starts a new line. No field is
    excused by its name: a false yes only words the answer more carefully."""
    if remote in ("click", "double_click"):
        return row is not None and row.role in _SENDING and args.get("button") in (None, "left")
    if remote not in ("press_key", "hotkey"):
        return False
    keys = keys_of(args)
    if row is not None:
        if row.role in _SENDING:
            return bool(keys & {"enter", "return", "space"})
        cursor = (row.role, row.name, row.ident) if row.field else None
    return cursor is not None and bool(keys & {"enter", "return"}) and "shift" not in keys


def finishes(name: str) -> bool:
    """Whether a press of a control named ``name`` must never be repeated by SPA (ADR-0067):
    it may pay, delete, send or share, or it has no name to tell."""
    return (
        not name.strip()
        or page_signals.kind(name) is not None
        or page_signals.sends(name)
        or page_signals.grants(name)
    )


def _pressed_kind(name: str, *, local: bool) -> str | None:
    kind = page_signals.kind(name)
    if kind is not None:
        return kind
    return "send" if not local and page_signals.sends(name) else None


def keys_of(args: dict[str, Any]) -> set[str]:
    """Every key of a press_key or hotkey call, the held ones included, in lower case."""
    raw = args.get("keys", args.get("key"))
    keys = {str(k).strip().casefold() for k in (raw if isinstance(raw, list) else [raw]) if k}
    if len(keys) == 1:
        keys = {k for k in next(iter(keys)).split("+") if k}
    return keys | {str(k).casefold() for k in args.get("modifiers") or []}


def pastes(args: dict[str, Any]) -> bool:
    keys = keys_of(args)
    return ("v" in keys and bool(keys & _CTRL)) or {"shift", "insert"} <= keys


def commits(
    remote: str,
    args: dict[str, Any],
    row: Row | None,
    *,
    local: bool,
    cursor: tuple[str, str, str] | None = None,
) -> str | None:
    """What a call would finish that an app-wide answer does not cover (ADR-0066): "payment",
    "delete", "send", or "point" for a press SPA cannot name. ``cursor`` is the field the cursor
    is in (role, name, id), when SPA knows it. A false alarm only asks once more."""
    if remote in ("click", "double_click", "right_click"):
        if row is None:
            # A point of a screenshot: it may be the Send button of an app that sends.
            return "point" if not local and any(k in args for k in COORDS) else None
        acts = row.role in _ACTING or 0 < len(row.name.split()) <= _SHORT_NAME
        return _pressed_kind(row.name or row.ident, local=local) if acts else None
    if remote == "invoke_menu":
        path = args.get("path")
        last = str(path[-1]) if isinstance(path, list) and path else str(path or "")
        return _pressed_kind(last, local=local)
    if remote == "type_text":
        text = str(args.get("text") or "")
        # A line break sends a message in many chat boxes; a document only gets a new line.
        breaks = "\n" in text or "\r" in text
        return "send" if breaks and not local and (row is None or row.role != "Document") else None
    if remote not in ("press_key", "hotkey"):
        return None
    keys = keys_of(args)
    if keys & {"delete", "del"} and cursor is None:
        return "delete"
    if local:
        return None
    if keys & {"enter", "return"}:
        plain = not keys & _CHORD
        looked_up = cursor is not None and is_lookup(f"{cursor[1]} {cursor[2]}")
        return None if plain and looked_up else "send"
    if "alt" in keys and any(len(k) == 1 and k.isalpha() for k in keys):
        return "point"  # Alt and a letter presses whatever control has that letter
    return None


def typed_into(remote: str, args: dict[str, Any], extra: list[str]) -> list[str]:
    """Non-local apps this call types into (empty string = unidentified app)."""
    actions = step_actions(args) if remote == "run_steps" else [(remote, args)]
    outer = args if remote == "run_steps" else {}
    targets = local_apps.typing_targets(actions, outer, extra)
    return [a for a in targets if not local_apps.is_local(a, extra)]


def sends(
    remote: str, extra: Callable[[], list[str]] = lambda: []
) -> Callable[[dict[str, Any]], bool]:
    """Calls that send data off this computer: opening URLs or typing into non-local apps."""
    if remote == "launch_app":
        return lambda a: any(
            str(u).lower().startswith(("http://", "https://")) for u in a.get("urls") or []
        )
    if remote in local_apps.TYPING_TOOLS or remote == "run_steps":
        return lambda a: bool(typed_into(remote, a, extra()))
    return lambda a: False


def sends_to(
    remote: str, extra: Callable[[], list[str]] = lambda: []
) -> Callable[[dict[str, Any]], str | None]:
    """The single identified non-local app a call types into, for task-scoped grants."""
    if remote not in local_apps.TYPING_TOOLS and remote != "run_steps":
        return lambda a: None

    def one(a: dict[str, Any]) -> str | None:
        apps = set(typed_into(remote, a, extra()))
        return apps.pop() if len(apps) == 1 and "" not in apps else None

    return one


def executes(remote: str) -> Callable[[dict[str, Any]], bool]:
    """Calls that run code: scripts, shells/interpreters, or typing into code hosts."""
    if remote == "run_script":
        return lambda a: True
    if remote == "launch_app":

        def launches_code(a: dict[str, Any]) -> bool:
            name = str(a.get("name") or "")
            urls = [str(u) for u in a.get("urls") or []]
            by_path = any(c in name for c in "\\/:")
            return (
                by_path
                or code_hosts.is_interpreter(name)
                or any(not u.lower().startswith(("http://", "https://")) for u in urls)
            )

        return launches_code
    if remote in code_hosts.INPUT_TOOLS:
        return lambda a: runs_code(remote, a, {})
    if remote == "run_steps":
        return lambda a: any(runs_code(tool, t, a) for tool, t in step_actions(a))
    return lambda a: False


def reads(remote: str) -> Callable[[dict[str, Any]], list[str]]:
    if remote == "clipboard_write":
        return lambda a: [str(a[k]) for k in ("image_path", "file_path") if a.get(k)]
    return lambda a: []


def writes(remote: str) -> Callable[[dict[str, Any]], list[str]]:
    return lambda a: []


def supersedes(remote: str) -> Callable[[dict[str, Any]], str | None]:
    if remote == "get_window_state":
        return lambda a: f"window {a.get('pid')}:{a.get('window_id')}"
    return lambda a: None
