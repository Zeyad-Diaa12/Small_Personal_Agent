"""Policy metadata predicates and privacy checks for cua-driver tools (ADR-0017, ADR-0027)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from spa_core.integrations import code_hosts, local_apps, private_windows
from spa_core.integrations.cua.schema import as_int, step_actions


def not_answering(text: str, structured: dict[str, Any]) -> bool:
    """Whether a window read timed out with no accessibility response."""
    timed_out = structured.get("truncation_reason") == "timeout"
    return "did not answer" in text or (timed_out and not structured.get("element_count"))


def private_target(remote: str, args: dict[str, Any]) -> str | None:
    """Return why a call would touch a private window or app, or ``None``."""
    if remote == "get_desktop_state":
        return private_windows.private_on_screen()
    targets: list[dict[str, Any]] = [args]
    for step in args.get("steps") or []:
        if isinstance(step, dict):
            targets.append(step)
    targets += [t for _, t in step_actions(args)]
    for t in targets:
        reason = private_windows.private_reason(as_int(t.get("pid")), as_int(t.get("window_id")))
        if reason:
            return reason
        named = remote != "launch_app" and "role" not in t
        for key in ("app", "window", "name") if named else ("app", "window"):
            value = t.get(key)
            if isinstance(value, str) and private_windows.is_private_target(value):
                return f"'{value}' is a password manager, a sign-in prompt or a private window"
    return None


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
