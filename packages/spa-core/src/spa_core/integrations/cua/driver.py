"""CuaDriver MCP adapter: grounding, label resolution, and Win32 delivery fallbacks."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from spa_model import ToolSpec

from spa_core.config import McpServerSettings
from spa_core.integrations import cua_grounding as grounding
from spa_core.integrations import private_windows, win32_ui
from spa_core.integrations.cua import diffing, predicates
from spa_core.integrations.cua.constants import (
    ARG_DOCS,
    CALL_SECONDS,
    CLASSIC,
    COORDS,
    FRONT,
    IN_FRONT,
    KEYS,
    NO_ROUTE,
    NONE_FOUND,
    PRIVATE_ENV,
    REPORTED,
    SERVER,
    SPACE,
    WINDOW_TOOLS,
    CuaUnavailable,
)
from spa_core.integrations.cua.schema import (
    as_int,
    clip,
    compact_window_read,
    decode_images,
    model_args,
    prepare,
    slim_schema,
    step_actions,
    unknown_offer,
    windows_named,
)
from spa_core.integrations.cua_tools import ELEMENT_TOOLS, HELD_BACK, OFFERS
from spa_core.integrations.mcp import ManagedServer
from spa_core.shared.urls import redact_text
from spa_core.tools.base import Tool, ToolFailed, ToolText

Runner = Callable[[list[str]], str]


def run_cli(args: list[str]) -> str:
    done = subprocess.run(  # noqa: S603 - the user's installed cua-driver, fixed arguments
        args,
        capture_output=True,
        text=True,
        timeout=30,
        env=os.environ | PRIVATE_ENV,
        creationflags=0x0800_0000 if sys.platform == "win32" else 0,
    )
    return done.stdout + done.stderr


@dataclass
class CuaDriver:
    """The installed cua-driver: version, telemetry, and SPA's view of its tools."""

    exe: Path
    run: Runner = run_cli
    snapshots: dict[tuple[int, int], str] = field(default_factory=dict)
    held_back: dict[str, str] = field(default_factory=dict)
    vision: Callable[[], bool] = lambda: False
    local_apps: Callable[[], list[str]] = lambda: []
    views: dict[tuple[int, int], grounding.View] = field(default_factory=dict)
    last: tuple[int, int] | None = None
    settle: float = 0.25
    foreground: Callable[[], bool] = lambda: True
    on_hang: Callable[[], bool] | None = None
    _read: Callable[[dict[str, Any]], str] | None = field(default=None, repr=False)
    _press: Callable[[dict[str, Any]], str] | None = field(default=None, repr=False)
    _no_space: set[tuple[int, int, str]] = field(default_factory=set, repr=False)

    def version(self) -> str:
        out = self.run([str(self.exe), "--version"]).strip()
        return out.removeprefix("cua-driver").strip() or "unknown"

    def telemetry(self) -> str:
        m = re.search(
            r"Telemetry:\s*(enabled|disabled)", self.run([str(self.exe), "telemetry", "status"])
        )
        return m.group(1) if m else "unknown"

    def ensure_private(self) -> None:
        self.run([str(self.exe), "telemetry", "disable"])
        if self.telemetry() != "disabled":
            raise CuaUnavailable(
                "cua-driver's telemetry could not be confirmed off, so computer use stays off. "
                "Run 'cua-driver telemetry disable' and try again."
            )

    def server(self) -> ManagedServer:
        settings = McpServerSettings(
            name=SERVER, command=str(self.exe), args=["mcp", "--no-overlay"]
        )
        return ManagedServer(
            settings, self.adapt, env=PRIVATE_ENV, structured=True, timeout=CALL_SECONDS
        )

    def adapt(self, tool: Tool) -> Tool | None:
        remote = tool.name.split("__", 1)[-1]
        if remote in HELD_BACK:
            self.held_back[remote] = HELD_BACK[remote]
            return None
        offer = OFFERS.get(remote) or unknown_offer(tool.spec.description)
        schema = tool.spec.input_schema
        driver_props = set(schema.get("properties") or {})
        uses_token = "element_token" in driver_props
        inner = tool.run
        if remote == "get_window_state":
            self._read = inner
        if remote == "press_key":
            self._press = inner

        def run(args: dict[str, Any]) -> str:
            return self._dispatch(remote, args, offer, driver_props, uses_token, inner)

        keep = model_args(remote, offer, driver_props)
        spec_schema = slim_schema(schema, keep)
        if remote in ELEMENT_TOOLS and "element_index" in keep:
            spec_schema["properties"]["element_index"] = {
                "type": "integer",
                "description": ARG_DOCS["element_index"],
            }
        if remote in ELEMENT_TOOLS and "label" in keep:
            spec_schema["properties"]["label"] = {
                "type": "string",
                "description": ARG_DOCS["label"],
            }
            props = spec_schema["properties"]
            spec_schema["properties"] = {k: props[k] for k in keep if k in props}
        if remote in WINDOW_TOOLS:
            spec_schema["required"] = [
                r for r in spec_schema["required"] if r not in ("pid", "window_id")
            ]
        return replace(
            tool,
            spec=ToolSpec(tool.name, offer.description, spec_schema),
            risk=offer.risk,
            run=run,
            side_effects=("computer", "clipboard") if offer.group == "clipboard" else ("computer",),
            companion_state="computer_use",
            watches=offer.watches,
            data_egress=None,
            source=SERVER,
            deferred=not offer.core,
            group=offer.group,
            executes=predicates.executes(remote),
            sends=predicates.sends(remote, self.local_apps),
            sends_to=predicates.sends_to(remote, self.local_apps),
            reads=predicates.reads(remote),
            writes=predicates.writes(remote),
            supersedes=predicates.supersedes(remote),
        )

    def _dispatch(
        self,
        remote: str,
        args: dict[str, Any],
        offer: Any,
        driver_props: set[str],
        uses_token: bool,
        inner: Callable[[dict[str, Any]], str],
    ) -> str:
        try:
            return self._dispatch_inner(remote, args, offer, driver_props, uses_token, inner)
        except ToolFailed as exc:
            raise ToolFailed(redact_text(str(exc))) from exc

    def _dispatch_inner(
        self,
        remote: str,
        args: dict[str, Any],
        offer: Any,
        driver_props: set[str],
        uses_token: bool,
        inner: Callable[[dict[str, Any]], str],
    ) -> str:
        args = prepare(remote, args, offer, driver_props, look=self.vision())
        if remote in WINDOW_TOOLS:
            self._default_window(args)
        how = self._to_waiting(remote, args)
        reason = predicates.private_target(remote, args)
        if reason:
            raise ToolFailed(f"SPA does not read or control this: {reason}.")
        if remote == "get_desktop_state" and not self.vision():
            raise ToolFailed(
                "This model cannot see images, so it cannot see the screen. Tell the user, "
                "and offer to list the open windows (computer__list_windows) or read one "
                "window's text (computer__get_window_state). A model that can see images "
                "is set up in Settings > Model."
            )
        self._point(args, driver_props)
        hit: tuple[grounding.Row | None, str] = (None, "")
        if remote in ELEMENT_TOOLS:
            hit = self._resolve(args, uses_token, remote)
        named = ("element_token", "element_index", *COORDS)
        if remote == "set_value" and not any(args.get(k) is not None for k in named):
            raise ToolFailed(self._name_a_field(args))
        if remote == "run_steps":
            for _, target in step_actions(args):
                if "element_index" in target:
                    self._address(target, True, args)
        if remote == "click":
            how = self._delivery(args, hit[0], driver_props)
        try:
            pressed = self._space(args, hit[0]) if remote == "click" and not how else None
            raw = pressed or json.loads(self._in_front(inner, args, driver_props))
        except Exception as exc:
            if "timed out" not in str(exc).lower():
                raise
            return ToolText(self._hung(remote, args, hit))
        out = str(raw.get("text") or "(no result)")
        if pressed:
            how = SPACE
        elif not how and args.get("delivery_mode") == "foreground":
            how = IN_FRONT
        if remote == "get_window_state":
            shot = bool(decode_images(raw.get("images")))
            structured = raw.get("structured") or {}
            out = self._remember(args, structured, out, shot)
            if predicates.not_answering(out, structured):
                out += "\n\n" + diffing.describe_waiting_window(args, self._set_last)
        elif remote in REPORTED:
            out = self._report(remote, args, hit, out, how)
            if remote == "click" and hit[0] is not None:
                out = self._after_click(args, hit[0], driver_props, out, inner, how)
        if remote == "list_windows" and isinstance(args.get("app"), str) and NONE_FOUND in out:
            out = windows_named(args["app"], json.loads(inner({})).get("text") or "") or out
        if remote in ("list_windows", "list_apps", "get_accessibility_tree"):
            out = private_windows.hide_private_lines(out)
        out = redact_text(out)
        if remote != "get_window_state":
            out = clip(out)
        return ToolText(out, decode_images(raw.get("images")))

    def _set_last(self, key: tuple[int, int]) -> None:
        self.last = key

    def _waiting(self, args: dict[str, Any]) -> str:
        return diffing.describe_waiting_window(args, self._set_last)

    def _remember(
        self, args: dict[str, Any], structured: dict[str, Any], text: str = "", shot: bool = False
    ) -> str:
        text = redact_text(text)
        snapshot = structured.get("snapshot_id")
        pid = structured.get("pid", args.get("pid"))
        window = structured.get("window_id", args.get("window_id"))
        if not (isinstance(snapshot, str) and pid is not None and window is not None):
            return clip(text)
        key = (int(pid), int(window))
        self.snapshots.pop(key, None)
        self.snapshots[key] = snapshot
        capture = structured.get("capture_id")
        rows = grounding.parse_tree(text)
        has_password = any(r.password for r in rows.values()) or any(
            isinstance(el, dict) and el.get("is_password") is True
            for el in (structured.get("elements") or ())
        )
        compacted, past_cut = compact_window_read(text, len(rows), shot=shot)
        view = grounding.View(
            snapshot,
            rows,
            query=args.get("query") if isinstance(args.get("query"), str) else None,
            max_elements=as_int(args.get("max_elements")),
            capture_id=capture if shot and isinstance(capture, str) else None,
            texts=grounding.texts(text),
            past_cut=past_cut,
        )
        self.views.pop(key, None)
        self.views[key] = view
        self.last = key
        if has_password:
            compacted += "\n\nThis window is asking for a sign-in; the user does that."
        if view.query is None and grounding.few_controls(view.rows) and not shot:
            compacted += "\n\n" + (
                "Few controls here can be read as text. To see the window, read it again with "
                "include_screenshot: true, then click a point x, y of that screenshot."
                if self.vision()
                else "Few controls here can be read as text. Working inside this window needs "
                "a model that can see screenshots (Settings > Model)."
            )
        return compacted

    def _default_window(self, args: dict[str, Any]) -> None:
        pid, window = as_int(args.get("pid")), as_int(args.get("window_id"))
        if pid is None and window is None and self.last is not None:
            args["pid"], args["window_id"] = self.last
        elif pid is not None and window is None:
            mine = [w for (p, w) in self.views if p == pid]
            if mine:
                args["window_id"] = mine[-1]
        elif pid is None and window is not None:
            owners = [p for (p, w) in self.views if w == window]
            if owners:
                args["pid"] = owners[-1]

    def _view(self, args: dict[str, Any]) -> grounding.View | None:
        key = (as_int(args.get("pid")), as_int(args.get("window_id")))
        return self.views.get(key)  # type: ignore[arg-type]

    def _name_a_field(self, args: dict[str, Any]) -> str:
        view = self._view(args)
        fields = [r for r in (view.rows if view else {}).values() if r.role in grounding.TYPED]
        if not fields:
            return "set_value needs the field to set: read the window, then give its label."
        shown = ", ".join(f"label '{r.name}'" if r.name else r.describe() for r in fields[:8])
        return f"set_value needs the field to set; this window has: {shown}."

    @staticmethod
    def _field(rows: dict[int, grounding.Row], label: str) -> tuple[grounding.Row, str]:
        clean = label.strip().strip("\"'")
        fields = {i: r for i, r in rows.items() if r.role in grounding.TYPED}
        try:
            return grounding.resolve_label(fields, label, grounding.TYPED)
        except ToolFailed as e:
            if not str(e).startswith("No control"):
                raise
        usable = [r for r in fields.values() if r.enabled]
        if len(usable) == 1:
            return usable[0], f" (no field is labelled '{clean}'; this is the window's only one)"
        named = ", ".join(f"'{r.name}'" if r.name else r.describe() for r in usable[:8])
        raise ToolFailed(
            f"No text field is labelled '{clean}'. "
            + (f"The fields here: {named}." if usable else "This window has no text field.")
        )

    def _resolve(
        self, args: dict[str, Any], uses_token: bool, remote: str = ""
    ) -> tuple[grounding.Row | None, str]:
        label = args.pop("label", None)
        index = as_int(args.get("element_index"))
        if not (isinstance(label, str) and label.strip()) and index is None:
            return None, ""
        self._snapshot(args)
        view = self._view(args)
        rows = view.rows if view else {}
        past_cut = view.past_cut if view else frozenset()
        row, note = None, ""
        if isinstance(label, str) and label.strip():
            if not rows and index is None:
                raise ToolFailed(
                    "Read this window again with computer__get_window_state: its controls "
                    "changed since the last read."
                )
            typed = remote in ("type_text", "set_value")
            try:
                if typed:
                    row, note = self._field(rows, label)
                else:
                    row, note = grounding.resolve_label(
                        rows, label, grounding.PRESSED, past_cut=past_cut, vision=self.vision()
                    )
            except ToolFailed:
                if index is None:
                    raise
        if row is not None and index is not None and row.index != index:
            clean = label.strip().strip("\"'") if isinstance(label, str) else ""
            note = f" (you gave [{index}], but the label '{clean}' is [{row.index}]){note}"
        chosen = row.index if row is not None else index
        args["element_index"] = chosen
        self._address(args, uses_token)
        return (row or rows.get(chosen if chosen is not None else -1)), note

    def _point(self, args: dict[str, Any], driver_props: set[str]) -> None:
        given = [k for k in COORDS if k in args]
        if not given:
            return
        if "element_index" in args or "label" in args:
            for k in given:
                del args[k]
            return
        if not self.vision():
            raise ToolFailed(
                "Clicking a point needs a model that can see screenshots (Settings > Model). "
                "Name the control with label or element_index instead."
            )
        view = self._view(args)
        if view is None or not view.capture_id:
            raise ToolFailed(
                "Look at the window first: computer__get_window_state with include_screenshot "
                "true, then use x and y from that screenshot. Look again after each point click."
            )
        if "capture_id" in driver_props:
            args["capture_id"] = view.capture_id
        view.capture_id = None

    def _delivery(self, args: dict[str, Any], row: grounding.Row | None, props: set[str]) -> str:
        classes = CLASSIC.get(row.role) if row is not None else None
        if not classes or "delivery_mode" not in props:
            return ""
        window = as_int(args.get("window_id"))
        if window is None or not win32_ui.has_class(window, *classes):
            return ""
        if not self.foreground():
            raise ToolFailed(
                "This control responds only to a real click, which brings the window forward "
                "for a moment, and that is off in Settings > Computer use. Tell the user."
            )
        args["delivery_mode"] = "foreground"
        return FRONT

    def _in_front(
        self, inner: Callable[[dict[str, Any]], str], args: dict[str, Any], props: set[str]
    ) -> str:
        try:
            return inner(args)
        except Exception as exc:
            if (
                NO_ROUTE not in str(exc).lower()
                or "delivery_mode" not in props
                or args.get("delivery_mode") == "foreground"
            ):
                raise
            if not self.foreground():
                raise ToolFailed(
                    "This app takes input only with its window in front for a moment, and that "
                    "is off in Settings > Computer use. Tell the user."
                ) from exc
        args["delivery_mode"] = "foreground"
        return inner(args)

    def _to_waiting(self, remote: str, args: dict[str, Any]) -> str:
        if remote not in KEYS or any(k in args for k in ("element_token", "element_index")):
            return ""
        window = as_int(args.get("window_id"))
        waiting = win32_ui.waiting_over(window) if window is not None else None
        if waiting is None:
            return ""
        args["window_id"] = waiting[0]
        self.last = (as_int(args.get("pid")) or 0, waiting[0])
        return f" (sent to the window '{waiting[1]}', which waits for an answer)"

    def _space(self, args: dict[str, Any], row: grounding.Row | None) -> dict[str, Any] | None:
        if (
            self._press is None
            or row is None
            or row.role != "Button"
            or not isinstance(args.get("element_token"), str)
            or any(k in args for k in ("count", "button", "modifier", "delivery_mode", *COORDS))
            or self._button_key(args, row) in self._no_space
        ):
            return None
        try:
            raw = json.loads(self._press({"key": "space", "element_token": args["element_token"]}))
        except Exception:
            return None
        return raw if isinstance(raw, dict) else None

    @staticmethod
    def _button_key(args: dict[str, Any], row: grounding.Row) -> tuple[int, int, str]:
        pid, window = as_int(args.get("pid")) or 0, as_int(args.get("window_id")) or 0
        return pid, window, f"{row.role}|{row.name}|{row.ident}"

    def _after_click(
        self,
        args: dict[str, Any],
        row: grounding.Row,
        props: set[str],
        out: str,
        inner: Callable[[dict[str, Any]], str],
        how: str,
    ) -> str:
        if grounding.NO_CHANGE not in out:
            return out
        opened = diffing.describe_opened_dialog(args, self._set_last)
        if opened:
            return out.split(grounding.NO_CHANGE, 1)[0] + opened
        if how == SPACE:
            self._no_space.add(self._button_key(args, row))
            return out + "\nIf it should have done something, click it again."
        if row.role != "TabItem" or how or "delivery_mode" not in props or not self.foreground():
            return out
        snapshot = self.snapshots.get(
            (as_int(args.get("pid")) or 0, as_int(args.get("window_id")) or 0)
        )
        if snapshot is None:
            return out
        again = {k: v for k, v in args.items() if k != "element_token"}
        again |= {"element_token": f"{snapshot}:{row.index}", "delivery_mode": "foreground"}
        try:
            inner(again)
        except Exception:
            return out
        return self._report("click", again, (row, ""), "", FRONT)

    def _hung(
        self, remote: str, args: dict[str, Any], hit: tuple[grounding.Row | None, str]
    ) -> str:
        back = bool(self.on_hang and self.on_hang())
        self.snapshots.clear()
        self.views.clear()
        self.last = None
        waiting = diffing.describe_waiting_window(args, self._set_last)
        return diffing.format_hang_report(remote, hit, waiting, restarted=back)

    def _report(
        self,
        remote: str,
        args: dict[str, Any],
        hit: tuple[grounding.Row | None, str],
        out: str,
        how: str = "",
    ) -> str:
        head = diffing.format_action_head(remote, args, hit, out, how)
        changes = diffing.diff_window_changes(
            args,
            views=self.views,
            snapshots=self.snapshots,
            read_fn=self._read,
            settle=self.settle,
        )
        return head + "\n" + changes

    def _address(
        self, target: dict[str, Any], uses_token: bool, outer: dict[str, Any] | None = None
    ) -> None:
        where = {k: target.get(k, (outer or {}).get(k)) for k in ("pid", "window_id")}
        snapshot = self._snapshot(where)
        index = target.pop("element_index")
        if uses_token:
            target["element_token"] = f"{snapshot}:{index}"
        else:
            target |= {"element_index": index, "snapshot_id": snapshot}

    def _snapshot(self, args: dict[str, Any]) -> str:
        pid, window = args.get("pid"), args.get("window_id")
        found = [
            snap
            for (p, w), snap in self.snapshots.items()
            if p == pid and (window is None or w == window)
        ]
        if not found:
            raise ToolFailed(
                "Read this window with computer__get_window_state first, then use the "
                "element_index it shows."
            )
        return found[-1]
