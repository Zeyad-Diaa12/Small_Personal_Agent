"""CuaDriver MCP adapter: grounding, label resolution, and Win32 delivery fallbacks."""

from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
import sys
import time
import weakref
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from spa_model import Image, ToolSpec

from spa_core.config import McpServerSettings
from spa_core.integrations import (
    browser_tabs,
    displays,
    local_apps,
    private_windows,
    win32_ui,
    win32_uia,
)
from spa_core.integrations import cua_grounding as grounding
from spa_core.integrations.cua import (
    diffing,
    filling,
    focus_text,
    popups,
    predicates,
    scene,
    window_keys,
)
from spa_core.integrations.cua.constants import (
    APP_TOOLS,
    ARG_DOCS,
    CALL_SECONDS,
    CLASSIC,
    COORDS,
    ERASERS,
    FILL,
    FILL_SCHEMA,
    FRONT,
    IN_FRONT,
    KEYS,
    LOOKED,
    MAX_DEPTH,
    MAX_ELEMENTS,
    MAX_ERASED,
    MAX_IMAGE_SIDE,
    MAX_RESULT_CHARS,
    MAX_WINDOW_READ_CHARS,
    NO_ROUTE,
    NONE_FOUND,
    NOT_VERIFIED,
    POINTED,
    POINTER_SESSION,
    POINTER_TOOLS,
    PRIVATE_ENV,
    READ_ON,
    REPORTED,
    SCROLLED,
    SERVER,
    SHELL_WAITS,
    SPACE,
    UNREAD,
    WEB_HOSTS,
    WHOLE_TEXT,
    WINDOW_TOOLS,
    CuaUnavailable,
)
from spa_core.integrations.cua.own_browser import OwnBrowser
from spa_core.integrations.cua.schema import (
    as_int,
    clip,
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
from spa_core.integrations.visual_marks import annotate
from spa_core.integrations.windows_apps import app_name
from spa_core.shared.urls import redact_text
from spa_core.tools.base import NeedsUser, Tool, ToolFailed, ToolText, decision_image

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


FRAME_ONLY = (
    "Only the window frame is readable. No page fields are available. Do not type or scroll. "
    "If the window shows a Maximize or Restore button, click it once to reveal the page, "
    "then read the window again. If it remains blank, ask the user to bring the page into view."
)


def _shown_by(view: grounding.View) -> list[tuple[Any, ...]]:
    """What a window shows, whatever numbers its controls have."""
    return [(n.role, n.name, n.enabled, n.value, n.selected) for n in view.nodes]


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
    # SPA's own pointer (ADR-0071): where SPA is about to act, then whether it worked.
    pointer: Callable[[dict[str, Any]], None] | None = None
    # SPA's own browser: what its window shows of the user's saved details (ADR-0077).
    browser: OwnBrowser | None = None
    _read: Callable[[dict[str, Any]], str] | None = field(default=None, repr=False)
    _press: Callable[[dict[str, Any]], str] | None = field(default=None, repr=False)
    _front: Callable[[dict[str, Any]], str] | None = field(default=None, repr=False)
    _click: Callable[[dict[str, Any]], str] | None = field(default=None, repr=False)
    _type: Callable[[dict[str, Any]], str] | None = field(default=None, repr=False)
    # Controls only a real click moved: the next press is one from the start.
    _real: set[tuple[int, int, str]] = field(default_factory=set, repr=False)
    _no_space: set[tuple[int, int, str]] = field(default_factory=set, repr=False)
    _read_props: set[str] = field(default_factory=set, repr=False)
    # The field each window's cursor is in (role, name, id); None when SPA cannot tell.
    _cursor: dict[tuple[int, int], tuple[str, str, str] | None] = field(
        default_factory=dict, repr=False
    )
    # A field being emptied key by key: its number, what it held first, and the keys so far.
    _erased: dict[tuple[int, int], tuple[int, str, int]] = field(default_factory=dict, repr=False)
    # What was typed into a box and not taken as an entry, by the box's name (ADR-0069).
    unsettled: dict[tuple[int, int], dict[str, filling.PendingEntry]] = field(
        default_factory=dict, repr=False
    )
    # Windows SPA already showed a screenshot of because nothing changed there.
    _looked: set[tuple[int, int]] = field(default_factory=set, repr=False)
    # Windows whose last read showed nothing, with what SPA said about it, and those of them
    # another window was open over (ADR-0076).
    blank: dict[int, str] = field(default_factory=dict, repr=False)
    covered: set[int] = field(default_factory=set, repr=False)
    # The control pressed last in each window, and what the window showed before that press.
    _flipped: dict[tuple[int, int], tuple[tuple[str, ...], list[tuple[Any, ...]]]] = field(
        default_factory=dict, repr=False
    )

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
        direct = tool.run
        if remote == "get_desktop_state":  # the driver sees the main display only (ADR-0081)
            direct = displays.look_at_all(direct, MAX_IMAGE_SIDE)
        if remote == "get_screen_size":
            direct = displays.sizes_of_all(direct)
        inner = self.browser.raw(remote, direct) if self.browser else direct
        if remote == "get_window_state":
            self._read = inner
            self._read_props = driver_props
        if remote == "press_key":
            self._press = inner
        if remote == "bring_to_front":
            self._front = inner
        if remote == "click":
            self._click = inner
        if remote == "type_text":
            self._type = inner

        def run(args: dict[str, Any]) -> str:
            return self._dispatch(remote, args, offer, driver_props, uses_token, inner)

        covered = self.browser.tool(remote, run, lambda: self.last) if self.browser else run
        keep = model_args(remote, offer, driver_props)
        spec_schema = slim_schema(schema, keep)
        name = tool.name
        if remote == "set_value":
            name = f"{tool.name.removesuffix(remote)}{FILL}"
            window = {k: spec_schema["properties"][k] for k in keep}
            spec_schema = {
                "type": "object",
                "properties": FILL_SCHEMA | window,
                "required": ["fields"],
            }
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
        if remote == "get_desktop_state":
            spec_schema["properties"]["display"] = {
                "type": "integer",
                "description": ARG_DOCS["display"],
            }
        if remote in WINDOW_TOOLS:
            spec_schema["required"] = [
                r for r in spec_schema["required"] if r not in ("pid", "window_id")
            ]
        return replace(
            tool,
            spec=ToolSpec(name, offer.description, spec_schema),
            risk=offer.risk,
            run=covered,
            prepare=lambda a: self.plan(remote, a),
            app=lambda a: a.get("_app"),
            commits=lambda a: a.get("_commit"),
            pays=lambda a: a.get("_commit") == "payment",
            steer=lambda a, words, latest: self._left_empty(a),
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
            typed=filling.shown if remote == "set_value" else tool.typed,
        )

    def plan(self, remote: str, args: dict[str, Any]) -> dict[str, Any]:
        """Settle the window, the control and the app before the policy sees the call, so a card
        names what is really pressed and one answer can cover the app (ADR-0066)."""
        args = {k: v for k, v in args.items() if not k.startswith("_")}
        if remote not in WINDOW_TOOLS | APP_TOOLS:
            return args
        named = args.get("window_id") is not None
        if remote in WINDOW_TOOLS:
            self._default_window(args)
        if remote in APP_TOOLS:
            self._check_content(remote, args)
        row = None
        if remote == "set_value":
            filling.wanted(args)
            self._read_first(args)
            self._check_content(remote, args)
        elif remote in ELEMENT_TOOLS and (
            "element_index" in args or "label" in args or not any(k in args for k in COORDS)
        ):
            row, note = self._pick(args, remote)
            if note == window_keys.NOTE and not named:
                raise window_keys.unnamed(args)
        if remote not in APP_TOOLS:
            return args
        app = local_apps.target_app(args, {}, self.local_apps())
        if app:
            args["_app"] = app
            args["_app_name"] = app_name(as_int(args.get("pid")), app)
        key = (as_int(args.get("pid")) or 0, as_int(args.get("window_id")) or 0)
        if (
            remote == "click"
            and row
            and row.role in ("TreeItem", "RadioButton", "TabItem", "ListItem", "MenuItem")
        ):
            scope = self._view(args)
            owner = scene.owner(scope.nodes, row) if scope else ""
            args["_selection"] = (
                *key,
                owner,
                row.role,
                row.name or row.ident or row.ref,
                row.selected,
            )
        commit = predicates.commits(
            remote,
            args,
            row,
            local=bool(app) and local_apps.is_local(app or "", self.local_apps()),
            cursor=self._cursor.get(key),
        )
        if remote == "set_value" and not local_apps.is_local(app or "", self.local_apps()):
            view = self._view(args)
            if view is not None and any(
                filling.unsure(view, key[1], label) for label in filling.wanted(args)
            ):
                commit = "point"  # keys in a box that does not say it holds text
        if commit:
            args["_commit"] = commit
        view = self._view(args)
        if commit == "send" and remote != "type_text" and view is not None:
            # What would be sent, for the card and to notice a field left empty.
            args["_fields"] = [f for f in grounding.filled_in(view.rows) if f[0]] + [
                (name, "")
                for name, entry in self.unsettled.get(key, {}).items()
                if filling.pending(view, name, entry.text)
            ]
        return args

    @staticmethod
    def _left_empty(args: dict[str, Any]) -> tuple[str, str] | None:
        """Before sending, once: the fields still empty. A model that typed an address into a
        dialog's search box reported the message as sent to it (2026-12-12)."""
        empty = [
            name
            for name, value in args.get("_fields") or []
            if not value.strip() and not predicates.is_lookup(name)
        ]
        if not empty:
            return None
        named = ", ".join(f"'{name}'" for name in empty[:6])
        return (
            f"Not pressed yet: these fields are empty: {named}. Fill in what is needed first. If "
            "they should stay empty, make the same call again.",
            f"empty:{args.get('window_id')}:{named}",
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
            if remote in APP_TOOLS and predicates.focus_denied(str(exc)):
                view = self._view(args)
                if view:
                    view.needs_read = True
                    view.capture_id = None
                raise NeedsUser(
                    "Windows kept keyboard focus in another window. Bring the app you want "
                    "to use to the front, then press Continue. SPA will need to check it again."
                ) from exc
            failed = ToolFailed(
                redact_text(str(exc)),
                kind=exc.kind,
                retry=exc.retry,
                target=redact_text(exc.target),
            )
            failed.window, failed.entered = exc.window, exc.entered
            raise failed from exc

    def _dispatch_inner(
        self,
        remote: str,
        args: dict[str, Any],
        offer: Any,
        driver_props: set[str],
        uses_token: bool,
        inner: Callable[[dict[str, Any]], str],
    ) -> str:
        commit = args.get("_commit")
        flipped = None
        if remote in APP_TOOLS:
            acts_in = (as_int(args.get("pid")) or 0, as_int(args.get("window_id")) or 0)
            flipped = self._flipped.pop(acts_in if all(acts_in) else self.last or acts_in, None)
            self._check_content(remote, args)
            if commit == "send" and (hint := self._pending_hint(args)):
                raise ToolFailed("Nothing submitted. " + hint, kind="NEEDS_SELECTION")
        if remote == "set_value":
            return self._fill(args, inner)
        if remote == "type_text" and not str(args.get("text") or ""):
            raise ToolFailed(
                "There is no text to type, so nothing was sent. To empty a field, call "
                'computer__fill with "" for it.',
                kind="INVALID_ARGS",
            )
        args = prepare(remote, args, offer, driver_props, look=self.vision())
        # A line break can submit a message before the field clears. An unchanged
        # view cannot establish that the first attempt failed.
        may_retry = not commit and not (
            remote == "type_text" and any(c in str(args.get("text", "")) for c in "\r\n")
        )
        named = args.get("window_id") is not None
        if remote in WINDOW_TOOLS:
            self._default_window(args)
        # The driver would return only the matching rows, and SPA would forget the rest of the
        # window: the next action by label then failed or hit something else (2026-12-12).
        query = str(args.pop("query", None) or "") if remote == "get_window_state" else ""
        how = self._to_waiting(remote, args)
        reason = predicates.private_target(remote, args)
        if reason:
            raise ToolFailed(
                f"SPA does not read or control this: {reason}.", kind="PERMISSION_OR_LOCKED"
            )
        if remote == "get_desktop_state" and not self.vision():
            if known := displays.in_words():
                return ToolText(clip(redact_text(known)))
            raise ToolFailed(
                "This model cannot see images, so it cannot see the screen. Tell the user, "
                "and offer to list the open windows (computer__list_windows) or read one "
                "window's text (computer__get_window_state). A model that can see images "
                "is set up in Settings > Model.",
                kind="ENVIRONMENT_MISSING",
            )
        self._point(args, driver_props)
        hit: tuple[grounding.Row | None, str] = (None, "")
        if remote in ELEMENT_TOOLS:
            hit = self._resolve(args, uses_token, remote)
        if hit[1] == window_keys.NOTE:
            if not named:
                raise window_keys.unnamed(args)
            return window_keys.send(self, args, inner, driver_props)
        if remote == "run_steps":
            for _, target in step_actions(args):
                if "element_index" in target:
                    self._address(target, True, args)
        picking = None
        if remote == "click" and hit[0] is not None:
            if not hit[0].enabled:
                raise ToolFailed(self._disabled(args, hit[0]), kind="STALE_STATE")
            view = self._view(args)
            if view:
                for name, item in self._pending_entries(args).items():
                    if hit[0] in filling.options(view, name, item):
                        picking = name, item
                        may_retry = False
                        break
            menu = self._menu_of(args, hit[0])
            if menu is not None:
                # A web page's menu floats in a window of its own: a click sent to the page went
                # through it to the control underneath (2026-12-12). Its keyboard way is safe.
                return self._fill(
                    {k: args[k] for k in ("pid", "window_id")}
                    | {"fields": {f"[{menu.ref}]": hit[0].name}},
                    filling.unavailable,
                )
        shown = self._view(args)
        if remote in REPORTED:
            self._stop_erasing(remote, args)
        if remote in POINTER_TOOLS and hit[0] is not None and "element_token" in args:
            now = self._into_view(args, hit[0])
            if now is not hit[0]:
                hit = (now, hit[1])
                args["element_token"] = f"{self._snapshot(args)}:{now.index}"
        if remote == "click":
            how = self._delivery(args, hit[0], driver_props)
        aimed = self._show_pointer(remote, args, hit[0])
        # What this call does to the window, for the executor (ADR-0070). Worked out before the
        # action: noting the cursor, or a hang, changes what SPA knows.
        window = as_int(args.get("window_id")) or 0
        cursor = self._cursor.get((as_int(args.get("pid")) or 0, window))
        sent = "pressed" if predicates.presses(remote, args, hit[0], cursor) else ""
        ticks = remote in ("click", "double_click") and hit[0] and hit[0].role in scene.TICKED
        entered = bool(
            remote == "type_text" or (remote in KEYS and predicates.pastes(args)) or ticks
        )

        def acted(text: str, images: tuple[Image, ...] = (), confirmed: bool = False) -> ToolText:
            return ToolText(
                text, images, confirmed=confirmed, sent=sent, window=window, entered=entered
            )

        there = remote in KEYS and win32_ui.exists(window)
        held: focus_text.Held | None = None
        if remote == "type_text" and not any(k in args for k in ("element_token", *COORDS)):
            held = focus_text.make_way(self, args, window, driver_props)
        try:
            pressed = self._space(args, hit[0]) if remote == "click" and not how else None
            raw = pressed or json.loads(
                self._in_front(inner, args, driver_props, remote, hit[0], may_retry)
            )
            seen = popups.Seen(raw)
            if remote == "get_window_state":
                seen = popups.read(self, args, self._awake(args, raw, inner), inner)
                raw = seen.raw
                window = as_int(args.get("window_id")) or 0
        except Exception as exc:
            if aimed:
                self._pointer_done(args, False)
            if "timed out" not in str(exc).lower():
                raise
            return acted(self._hung(remote, args, hit))
        if aimed:
            self._pointer_done(args, True)
        out = str(raw.get("text") or "(no result)")
        if pressed:
            how = SPACE
        elif not how and args.get("delivery_mode") == "foreground":
            how = IN_FRONT
        if seen.whole:
            return acted(clip(redact_text(seen.note)))
        if remote == "get_window_state":
            confirmed = False
            shot = bool(decode_images(raw.get("images")))
            structured = raw.get("structured") or {}
            if shot:
                previous = self._view(args)
                if previous:
                    previous.capture_id = None
                if not self._same_capture_target(args, structured, require_complete=False):
                    raise ToolFailed(
                        "Could not verify the screenshot's window. Read it again.",
                        kind="STALE_STATE",
                    )
            out = self._remember(args, structured, out, shot, query)
            if seen.note:
                out = f"{seen.note}\n\n{out}"
            view = self._view(args)
            if shot and (not view or view.has_password):
                raw.pop("images", None)
            if not shot and view and query and not view.has_password and self.vision():
                key = (as_int(args.get("pid")) or 0, as_int(args.get("window_id")) or 0)
                if key not in self._looked and scene.find(view.nodes, query)[1] != 1:
                    shown = self._look(args)
                    if shown:
                        self._looked.add(key)
                        return ToolText(clip(redact_text(out)) + LOOKED, shown)
        elif remote in REPORTED:
            confirmed = False
            unsure = remote == "type_text" and NOT_VERIFIED in out
            out = self._report(remote, args, hit, out, how)
            if there and (UNREAD in out or READ_ON in out):
                if held is not None:
                    focus_text.check(self, window, str(args.get("text") or ""), held)
                out += diffing.after_keys(window)
            if picking:
                name, item = picking
                current = self._view(args)
                if current is None or filling.pending(current, name, item.text):
                    self._changed(args, self.settle * 3)
                    current = self._view(args)
                if current is None or filling.pending(current, name, item.text):
                    if current:
                        current.needs_read = True
                        current.capture_id = None
                    raise NeedsUser(
                        f"SPA could not confirm the choice in {grounding.quote(name)}. "
                        "Check the entry in the app, then press Continue. Nothing submitted."
                    )
                return ToolText(
                    f"Verified entry in {grounding.quote(name)}. "
                    "Only the choice was made. Nothing submitted. Check the form.",
                    window=window,
                    entered=True,
                )
            if remote == "click" and commit and hit[0] is not None and shown is not None:
                out, confirmed = self._observe_commit(args, shown, hit[0], str(commit), out)
            choosing = remote == "click" and hit[0] and shown and hit[0].ref in shown.choice_refs
            entered = entered or bool(choosing)
            if not choosing and not may_retry and grounding.NO_CHANGE in out:
                self._note_cursor(remote, args, hit[0])
                return acted(
                    clip(redact_text(out))
                    + "\nThe action may have taken effect. Do not repeat it. Check the result."
                )
            if choosing and hit[0] and shown:
                choice = hit[0]
                current = self._view(args)
                if current is None or not diffing.confirmed_choice(shown, current, choice):
                    self._changed(args, self.settle * 3)
                    current = self._view(args)
                if current is None or not diffing.confirmed_choice(shown, current, choice):
                    if current:
                        current.needs_read = True
                        current.capture_id = None
                    raise NeedsUser(
                        f"Could not verify selection of {grounding.quote(choice.name)}. "
                        "Please check the selection in the app and correct it if needed. "
                        "Press Continue to let SPA read the window again."
                    )
                out = f"Verified selection of {choice.describe()}.\n{out}"
            elif remote == "click" and hit[0] is not None:
                out = self._after_click(args, hit[0], driver_props, out, inner, how)
            if remote == "click" and hit[0] is not None:
                out += self._flips(args, hit[0], shown, flipped)
            if unsure and grounding.NO_CHANGE in out:
                out = self._typed_again(remote, args, hit, driver_props, out, inner, how)
            if unsure and grounding.NO_CHANGE in out:
                out += "\nThe text may not have gone in: name the field it belongs in with label."
            out += self._edited(remote, args, hit[0], shown)
            self._note_cursor(remote, args, hit[0])
            key = (as_int(args.get("pid")) or 0, as_int(args.get("window_id")) or 0)
            if grounding.NO_CHANGE not in out:
                self._looked.discard(key)
            elif hit[0] is not None and hit[0].role in ("Text", "Image", "TitleBar"):
                out += f"\n{hit[0].describe()} is only text to read, not a button or a field."
            view = self._view(args)
            unreadable = view is not None and grounding.few_controls(view.rows)
            missed = (
                remote == "click"
                and hit[0] is not None
                and hit[0].role in ("Image", "Custom", "Pane", "Text", "Canvas")
            )
            if grounding.NO_CHANGE in out and (unreadable or missed) and key not in self._looked:
                shown = self._look(args)
                if shown:
                    self._looked.add(key)
                    return acted(clip(redact_text(out)) + LOOKED, shown)
        else:
            confirmed = False
        if remote == "list_windows" and isinstance(args.get("app"), str) and NONE_FOUND in out:
            out = windows_named(args["app"], json.loads(inner({})).get("text") or "") or out
        if remote in ("list_windows", "list_apps", "get_accessibility_tree"):
            out = private_windows.hide_private_lines(out)
        if remote == "list_windows":
            out = browser_tabs.with_tabs(out)
        out = redact_text(out)
        if remote != "get_window_state":
            out = clip(out)
        images = decode_images(raw.get("images"))
        if remote == "get_window_state" and images:
            images = self._marked(args, raw.get("structured") or {}, images)
        return acted(out, images, confirmed)

    def _marked(
        self, args: dict[str, Any], state: dict[str, Any], images: tuple[Image, ...]
    ) -> tuple[Image, ...]:
        view = self._view(args)
        if not view or view.has_password or not images or not self.vision():
            return ()
        bounds = state.get("window_bounds") or {}
        image = images[-1]
        if isinstance(bounds, dict) and {"x", "y"} <= bounds.keys():
            try:
                scale = float(
                    state.get("frame_scale")
                    or (state.get("screenshot_width", 0) / max(1, bounds.get("width", 1)))
                    or view.scale
                )
                marks = [
                    (
                        r.ref,
                        round((r.frame[0] - bounds["x"]) * scale),
                        round((r.frame[1] - bounds["y"]) * scale),
                    )
                    for r in scene.active(view.nodes)
                    if r.frame
                    and r.role != "TitleBar"
                    and r.enabled
                    and r.ref >= 0
                    and not r.password
                    and (r.actionable or r.field or r.role in grounding.PRESSED)
                ]
                image = annotate(
                    image,
                    marks,
                    logical_ratio=win32_ui.logical_ratio(as_int(args.get("window_id")) or 0),
                )
            except (TypeError, ValueError, OverflowError):
                pass
        view.delivered = weakref.ref(image)
        return (image,)

    def _disabled(self, args: dict[str, Any], row: grounding.Row) -> str:
        """Why a press was not sent, with what the form still lacks: a model pressed everything
        else in the window instead of filling in the one box it had skipped (2026-12-12)."""
        view = self._view(args)
        empty = filling.still_empty(view) if view else []
        said = f"{row.describe()} is disabled, so nothing was pressed."
        if hint := self._pending_hint(args):
            return said + " " + hint
        if not empty:
            return said + " The app wants something else first, or is still working."
        return said + f" Still empty: {', '.join(empty)}. Fill in what is needed with fill first."

    def _menu_of(self, args: dict[str, Any], row: grounding.Row) -> grounding.Row | None:
        """The web page menu (a ComboBox) an open choice belongs to."""
        view = self._view(args)
        if view is None or not row.web or row.role != "ListItem" or not row.name:
            return None
        up = scene.parents(view.nodes)
        at = next((i for i, n in enumerate(view.nodes) if n.index == row.index), None)
        while at is not None:
            if view.nodes[at].role == "ComboBox":
                return view.nodes[at]
            at = up[at]
        return None

    def _check_content(self, remote: str, args: dict[str, Any]) -> None:
        view = self._view(args)
        if view and view.needs_read:
            raise ToolFailed(
                "Read the window again with get_window_state after the user handoff.",
                kind="STALE_STATE",
            )
        if view and view.frame_only and remote in ("type_text", "scroll", "set_value"):
            raise ToolFailed(FRAME_ONLY, kind="STALE_STATE")

    def _read_first(self, args: dict[str, Any]) -> None:
        """A fill may be the first thing done in a window: read it then."""
        if self._view(args) is not None or self._read is None or args.get("window_id") is None:
            return
        if predicates.private_target("get_window_state", args):
            return  # refused when the call runs
        request = self._reading(args)
        raw = self._awake(request, json.loads(self._read(request)), self._read)
        self._keep(args, raw.get("structured") or {}, str(raw.get("text") or ""))

    def _fill(self, args: dict[str, Any], inner: Callable[[dict[str, Any]], str]) -> str:
        self._default_window(args)
        reason = predicates.private_target("set_value", args)
        if reason:
            raise ToolFailed(
                f"SPA does not read or control this: {reason}.", kind="PERMISSION_OR_LOCKED"
            )
        self._read_first(args)
        self._check_content("set_value", args)
        if self._view(args) is None:
            raise ToolFailed(
                "Find the window with computer__list_windows first, then give its window_id.",
                kind="STALE_STATE",
            )
        form = filling.Form(
            self, args, inner, self._type or filling.unavailable, self._press or filling.unavailable
        )
        window = as_int(args.get("window_id")) or 0
        try:
            out = filling.run(form)
        except ToolFailed as exc:
            if form.done:  # the fields before the one it stopped at are in the window
                exc.window, exc.entered = window, True
            raise
        return ToolText(clip(redact_text(out)), window=window, entered=True)

    def _set_last(self, key: tuple[int, int]) -> None:
        self.last = key

    def _waiting(self, args: dict[str, Any]) -> str:
        return diffing.describe_waiting_window(args, self._set_last)

    def _reading(self, args: dict[str, Any]) -> dict[str, Any]:
        """The request for a whole window without a screenshot."""
        read: dict[str, Any] = {
            "pid": args.get("pid"),
            "window_id": args.get("window_id"),
            "include_screenshot": False,
            "include_accessibility_tree": True,
            "max_elements": MAX_ELEMENTS,
            "max_depth": MAX_DEPTH,
        }
        if "tree_format" in self._read_props:
            read["tree_format"] = "both"
        return read

    def _awake(
        self, args: dict[str, Any], raw: dict[str, Any], read: Callable[[dict[str, Any]], str]
    ) -> dict[str, Any]:
        """A web-based app builds what it shows to readers only once something asks, so the first
        read of its window is an empty frame (ADR-0069). Ask again, for a few seconds at most."""
        window = as_int(args.get("window_id"))
        for wait in SHELL_WAITS:
            elements = (raw.get("structured") or {}).get("elements") or []
            if any(e.get("in_web_content") for e in elements if isinstance(e, dict)):
                break
            if window is None or not (
                win32_ui.web_frame(window) or win32_ui.has_class(window, *WEB_HOSTS)
            ):
                break
            time.sleep(wait if self.settle else 0)
            raw = json.loads(read(args))
        return raw

    def _keep(
        self, args: dict[str, Any], structured: dict[str, Any], text: str, shot: bool = False
    ) -> grounding.View | None:
        """Remember the whole window as it is now; the numbers the model knows stay with their
        controls."""
        snapshot = structured.get("snapshot_id")
        pid = structured.get("pid", args.get("pid"))
        window = structured.get("window_id", args.get("window_id"))
        if not (isinstance(snapshot, str) and pid is not None and window is not None):
            return None
        key = (int(pid), int(window))
        self.snapshots.pop(key, None)
        self.snapshots[key] = snapshot
        old = self.views.pop(key, None)
        nodes = scene.read_nodes(structured, text)
        nodes = scene.close_dialogs(
            nodes, lambda role, name: win32_uia.contents(key[1], role, name)
        )
        nodes, next_ref = scene.carry_refs(
            old.nodes if old else [], nodes, old.next_ref if old else 0
        )
        rows = scene.numbered(nodes)
        behind = None
        if old is not None and scene.dialog_at(nodes) is not None:
            behind = old.nodes if scene.dialog_at(old.nodes) is None else old.behind
        has_password = grounding.has_password(rows, structured)
        capture = structured.get("capture_id") if shot else None
        same = old is not None and not scene.changes(old.nodes, nodes)
        if old is not None and not shot and same and not scene.moved(old.nodes, nodes):
            # Nothing moved: a screenshot the model saw is still the window, and so is a sign-in.
            has_password = has_password or old.has_password
            capture = old.capture_id
        view = grounding.View(
            snapshot,
            rows,
            nodes,
            next_ref,
            behind,
            has_password=has_password,
            capture_id=capture if not has_password and isinstance(capture, str) else None,
            scale=float(structured.get("frame_scale") or (old.scale if old and not shot else 1.0)),
            partial=structured.get("elements_complete") is False,
            frame_only=(
                win32_ui.web_frame(key[1])
                and not any(
                    n.web
                    or n.role in ("Document", "Dialog")
                    or (n.role == "Window" and n.depth > 0)
                    for n in nodes
                )
            ),
        )
        if old and old.choice_refs:
            view.choice_refs = old.choice_refs.intersection(
                n.ref for n in scene.active(nodes) if n.role in diffing.CHOICE_ROLES
            )
            if view.choice_refs:
                view.choice_opener = old.choice_opener
        self.views[key] = view
        if (
            key in self.unsettled
            and nodes
            and not view.partial
            and not view.frame_only
            and scene.dialog_at(nodes) is None
        ):
            # A choice may have been confirmed by a separate click, or the form
            # closed. Neither should prevent a later entry in the same window.
            names = {n.name for n in nodes if scene.box_candidate(n)}
            for name, entry in list(self.unsettled[key].items()):
                if name not in names or not filling.pending(view, name, entry.text):
                    self.unsettled[key].pop(name)
        self.last = key
        return view

    def _remember(
        self,
        args: dict[str, Any],
        structured: dict[str, Any],
        text: str = "",
        shot: bool = False,
        query: str = "",
    ) -> str:
        """Keep the whole window as read, and return what the model sees of it: all of it, or
        only what ``query`` asks for."""
        view = self._keep(args, structured, text, shot)
        if view is None:
            return clip(redact_text(text))
        total = len(view.rows)
        if query.strip():
            only, hits = scene.find(view.nodes, query)
            if hits:
                said = f"{hits} matches in a window of {total} controls.\n"
                said += scene.render(view.nodes, only)
            else:
                named = grounding.listed(grounding.fields(view.rows))
                said = f"None of this window's {total} controls mentions '{query.strip()}'."
                said += f" Its fields: {named}." if named else ""
        elif not total:
            said = "SPA could read nothing in this window."
        else:
            window = self.last[1] if self.last else 0
            known = private_windows.known_browser(window) is not None
            said = scene.render(view.nodes, tabs=known)
            if total > 24 and (summary := scene.form_summary(view.nodes)):
                said = summary + "\n" + said
            first = said[:MAX_RESULT_CHARS]
            view.past_cut = frozenset(
                r.ref for r in view.rows.values() if f"[{r.ref}]" not in first
            )
            if len(said) > MAX_RESULT_CHARS:
                said = (
                    f"This window has {total} controls. Find one by name with get_window_state "
                    f'query: "<words>", or read on with read_more.\n{said}'
                )
                said = clip(said, MAX_RESULT_CHARS if shot else MAX_WINDOW_READ_CHARS)
        dialog = scene.dialog_note(view.nodes)
        if dialog:
            said = f"{dialog}\n\n{said}"
        if view.partial:
            said += "\n\nThis window has more than SPA could read; query finds only what it read."
        if view.has_password:
            said += "\n\nThis window is asking for a sign-in; the user does that."
        if view.frame_only and not view.has_password:
            return FRAME_ONLY + "\n" + said
        if total and not query and grounding.few_controls(view.rows) and not shot:
            said += "\n\n" + (
                "Few controls here can be read as text. To see the window, read it again with "
                "include_screenshot: true, then click a point x, y of that screenshot."
                if self.vision()
                else "Few controls here can be read as text. Working inside this window needs "
                "a model that can see screenshots (Settings > Model)."
            )
        hint = self._pending_hint(args)
        return (hint + "\n" if hint else "") + diffing.choice_hint(view) + said

    def _pending_entries(self, args: dict[str, Any]) -> dict[str, filling.PendingEntry]:
        key = (as_int(args.get("pid")) or 0, as_int(args.get("window_id")) or 0)
        return self.unsettled.get(key, {})

    def _pending_hint(self, args: dict[str, Any]) -> str:
        view = self._view(args)
        if view:
            for name, item in self._pending_entries(args).items():
                if filling.pending(view, name, item.text):
                    return filling.pending_hint(view, name, item)
        return ""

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
            # launch_app names only the window: Windows knows whose it is.
            pid = owners[-1] if owners else win32_ui.owner_of(window)
            if pid is not None:
                args["pid"] = pid

    def _view(self, args: dict[str, Any]) -> grounding.View | None:
        key = (as_int(args.get("pid")), as_int(args.get("window_id")))
        return self.views.get(key)  # type: ignore[arg-type]

    @staticmethod
    def _field(rows: dict[int, grounding.Row], label: str) -> tuple[grounding.Row, str]:
        clean = label.strip().strip("\"'")
        fields = {i: r for i, r in rows.items() if r.field}
        try:
            return grounding.resolve_label(fields, label, grounding.TYPED)
        except ToolFailed as e:
            if not str(e).startswith("No control"):
                raise
        boxes = [r for r in rows.values() if r.name.casefold() == clean.casefold()]
        for box in boxes:
            inside = grounding.field_inside(rows, box)
            if inside is not None:
                return inside, f" (the field inside '{clean}')"
        usable = grounding.fields(rows)
        named = grounding.listed(usable)
        raise ToolFailed(
            f"No text field is labelled '{clean}'. "
            + (f"The fields here: {named}." if usable else "This window has no text field."),
            kind="NOT_FOUND",
            target=clean,
        )

    def _resolve(
        self, args: dict[str, Any], uses_token: bool, remote: str = ""
    ) -> tuple[grounding.Row | None, str]:
        row, note = self._pick(args, remote)
        args.pop("label", None)
        if row is not None:
            self._aim(args, row, self._snapshot(args), uses_token)
        return row, note

    def _pick(self, args: dict[str, Any], remote: str) -> tuple[grounding.Row | None, str]:
        """The control a call means and a note about the choice, from what SPA last read. It is
        always a ``Row``, never a bare number: the number the model knows (``Row.ref``) and the
        driver's (``Row.index``) differ after the window changed, and one taken for the other
        presses another control (2026-12-12). Raises when the window has no such control, so
        nothing else is ever hit instead."""
        label = args.get("label")
        ref = as_int(args.get("element_index"))
        view = self._view(args)
        if remote == "type_text" and view and view.choice_refs:
            raise ToolFailed(
                "Choose an option instead of typing. " + diffing.choice_hint(view),
                kind="NEEDS_SELECTION",
            )
        if not (isinstance(label, str) and label.strip()) and ref is None:
            return self._where_to_type(args) if remote == "type_text" else (None, "")
        self._snapshot(args)
        view = self._view(args)
        rows = view.rows if view else {}
        if view and (scope := scene.active(view.nodes)) is not view.nodes:
            rows = scene.numbered(scope)
            if ref is not None and (target := view.numbered(ref)) and target.index not in rows:
                raise ToolFailed(
                    "Control outside the active dialog. " + scene.dialog_note(view.nodes),
                    kind="FORM_SCOPE",
                )
        past_cut = view.past_cut if view else frozenset()
        row, note = None, ""
        given = view.numbered(ref) if view and ref is not None else None
        if ref is not None and given is None:
            raise ToolFailed(
                f"Control [{ref}] is not in this window any more. Nothing pressed. Read the "
                "window again. Reopen the choices if needed. A matching label elsewhere "
                "may be a different control.",
                kind="STALE_STATE",
            )
        typed = remote == "type_text"
        if view and remote == "click" and scene.dialog_at(view.nodes) is None:
            for name, item in self._pending_entries(args).items():
                if not filling.pending(view, name, item.text):
                    continue
                identified = given.name if given else ""
                if str(label or identified).casefold() == name.casefold() and filling.options(
                    view, name, item
                ):
                    raise ToolFailed(
                        "Nothing pressed. " + filling.pending_hint(view, name, item),
                        kind="NEEDS_SELECTION",
                    )
                if not (
                    filling.matches_entry(str(label or ""), item.text)
                    or filling.matches_entry(identified, item.text)
                ):
                    continue
                options = [
                    n
                    for n in filling.options(view, name, item)
                    if filling.matches_entry(n.name, item.text)
                ]
                if len(options) == 1 and (given is None or given is options[0]):
                    return options[0], ""
                raise ToolFailed(
                    "Nothing pressed. " + filling.pending_hint(view, name, item),
                    kind="NEEDS_SELECTION",
                )
        if (
            view
            and view.choice_refs
            and remote == "click"
            and given
            and given.ref not in view.choice_refs
            and any(c.name and c.name.casefold() == given.name.casefold() for c in view.choices())
        ):
            raise ToolFailed(
                "That control is outside the open choices. " + diffing.choice_hint(view),
                kind="NEEDS_SELECTION",
            )
        if view and view.choice_refs and remote == "click" and label:
            matching = [
                r
                for r in view.choices()
                if r.name and r.name.casefold() == str(label).strip().casefold()
            ]
            if len(matching) == 1:
                choice = matching[0]
                if ref is not None and given is not choice:
                    raise ToolFailed(
                        f"Use the open choice {choice.describe()}. Click with element_index "
                        f"{choice.ref} only. Nothing changed.",
                        kind="NEEDS_SELECTION",
                    )
                return choice, ""
        if isinstance(label, str) and label.strip():
            if not rows:
                if view is not None:
                    why, over = popups.why_empty(
                        self, as_int(args.get("window_id")) or 0, as_int(args.get("pid"))
                    )
                    if why:
                        raise ToolFailed(why, kind="COVERED" if over else "STALE_STATE")
                    raise ToolFailed(
                        "This window exposes no readable controls right now. Try a connected "
                        "tool, SPA's browser, or a screenshot if enabled; do not keep re-reading "
                        "the same empty window.",
                        kind="ENVIRONMENT_MISSING",
                    )
                raise ToolFailed(
                    "Read this window again with computer__get_window_state: its controls "
                    "changed since the last read.",
                    kind="STALE_STATE",
                )
            try:
                if typed:
                    row, note = self._field(rows, label)
                else:
                    row, note = grounding.resolve_label(
                        rows, label, grounding.PRESSED, past_cut=past_cut, vision=self.vision()
                    )
            except ToolFailed as exc:
                if given is None or (given.name and not grounding.about(given, label)):
                    # A wrong number beside an unknown name hit some other control unnoticed.
                    wrong = f" The number you gave is {given.describe()}." if given else ""
                    matches = [
                        r
                        for r in rows.values()
                        if view and r.name and r.name.casefold() == label.strip().casefold()
                    ]
                    scopes = [
                        f"{r.describe()} in {where}"
                        for r in matches[:6]
                        if view and (where := scene.owner(view.nodes, r))
                    ]
                    hint = " " + "; ".join(scopes) if len(scopes) > 1 else ""
                    raise ToolFailed(
                        f"{exc}{wrong}{hint}", kind=exc.kind, target=exc.target
                    ) from exc
                if str(exc).startswith("No control") or str(exc).startswith("No text field"):
                    note = f" (nothing is labelled '{label.strip()}'; this is the number you gave)"
        if row is not None and given is not None and row is not given:
            clean = label.strip().strip("\"'") if isinstance(label, str) else ""
            mine, meant = given.describe().split()[0], row.describe().split()[0]
            note = f" (you gave {mine}, but the label '{clean}' is {meant}){note}"
        row = row or given
        page = row is not None and row.ident == grounding.WEB_ROOT
        if typed and row is not None and (page or row.role in grounding.NOT_TYPED):
            inside = None if page else grounding.field_inside(rows, row)
            if inside is None:
                usable = grounding.listed(grounding.fields(rows))
                raise ToolFailed(
                    f"{row.describe()} is not a text field. "
                    + (
                        f"The fields here: {usable}."
                        if usable
                        else "This window has no text field."
                    ),
                    kind="INVALID_ARGS",
                )
            row = inside
        return row, note

    def _where_to_type(self, args: dict[str, Any]) -> tuple[grounding.Row | None, str]:
        """The field for text given without one: the field used last, or the only one. With
        several to choose from the model must say; without any, only where Windows says the
        cursor is (ADR-0069), or into the window itself, under the rules of ``window_keys``."""
        view = self._view(args)
        window = as_int(args.get("window_id"))
        if view is None or window is None or win32_ui.waiting_over(window) is not None:
            return None, ""
        key = (as_int(args.get("pid")) or 0, window)
        usable = grounding.fields(scene.numbered(scene.active(view.nodes)))
        if key in self._cursor:
            last = self._cursor[key]
            if last is None:
                return None, ""  # a point or a place without a name, such as a cell or a canvas
            for row in usable:
                if (row.role, row.name, row.ident) == last:
                    return row, " (the field used last)"
        if len(usable) == 1:
            return usable[0], " (the window's only text field)"
        if usable:
            raise ToolFailed(
                "Say which field the text goes in, with label. The fields here: "
                f"{grounding.listed(usable)}.",
                kind="INVALID_ARGS",
            )
        if scene.blank(view.nodes) and any(
            c.focused and c.kind == "Field" and not c.password for c in win32_ui.controls(window)
        ):
            # A dialog UI Automation cannot read: the window manager says where the cursor is.
            return None, ""
        cursor = win32_uia.focused(window)
        if cursor is not None and cursor.role and not cursor.password:
            # Windows says the cursor is in something that takes text, or in a plain area, which
            # is the window itself for a program that draws its own.
            if cursor.text or cursor.role not in ("Pane", "Group"):
                return None, ""
            why = window_keys.refusal(window, key[0], view, str(args.get("text") or ""))
            return None, window_keys.NOTE if why is None else ""
        if why := window_keys.refusal(window, key[0], view, str(args.get("text") or "")):
            raise why
        return None, window_keys.NOTE

    @staticmethod
    def _erases(remote: str, args: dict[str, Any]) -> bool:
        key = str(args.get("key") or "").casefold()
        return remote == "press_key" and key in ERASERS and not args.get("modifiers")

    def _stop_erasing(self, remote: str, args: dict[str, Any]) -> None:
        key = (as_int(args.get("pid")) or 0, as_int(args.get("window_id")) or 0)
        if not self._erases(remote, args):
            self._erased.pop(key, None)
            return
        _, first, count = self._erased.get(key, (0, "", 0))
        if count >= MAX_ERASED:
            raise ToolFailed(
                "Nothing was pressed: text is not deleted letter by letter. Before that the field "
                f"held {grounding.quote(first, 400)}. {WHOLE_TEXT}",
                kind="PERMISSION_OR_LOCKED",
            )

    def _edited(
        self,
        remote: str,
        args: dict[str, Any],
        row: grounding.Row | None,
        before: grounding.View | None,
    ) -> str:
        """The better way, said when text a field already held was added to or is being deleted."""
        view = self._view(args)
        if view is None or before is None:
            return ""
        if remote == "type_text" and row is not None and row.value:
            now = self._now(args, row).value or ""
            added = len(now) > len(row.value) and row.value in now
            return f"\nIt was added to what the field held. {WHOLE_TEXT}" if added else ""
        if not self._erases(remote, args):
            return ""
        for old in before.rows.values():
            now = view.numbered(old.ref)
            if old.field and now is not None and old.value != now.value:
                key = (as_int(args.get("pid")) or 0, as_int(args.get("window_id")) or 0)
                _, first, count = self._erased.get(key, (0, old.value or "", 0))
                self._erased[key] = (old.ref, first, count + 1)
                return f"\n{WHOLE_TEXT}"
        return ""

    def _note_cursor(self, remote: str, args: dict[str, Any], row: grounding.Row | None) -> None:
        """Remember where the cursor is after an action that can move it."""
        pid, window = as_int(args.get("pid")), as_int(args.get("window_id"))
        if pid is None or window is None:
            return
        if row is not None and row.field:
            self._cursor[(pid, window)] = (row.role, row.name, row.ident)
        elif remote in ("press_key", "hotkey") or (
            remote in ("click", "double_click")
            and (row is None or row.role not in grounding.NOT_TYPED)
        ):
            self._cursor[(pid, window)] = None
        elif remote in ("click", "double_click", "invoke_menu"):
            self._cursor.pop((pid, window), None)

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
                "Name the control with label or element_index instead.",
                kind="ENVIRONMENT_MISSING",
            )
        view = self._view(args)
        try:
            received = decision_image.get()
        except LookupError:
            # Direct driver clients use the one-shot capture ID.
            pass
        else:
            if view and (not received or not view.delivered or view.delivered() is not received):
                view.capture_id = None
        if view is None or not view.capture_id:
            raise ToolFailed(
                "Look at the window first: computer__get_window_state with include_screenshot "
                "true, then use x and y from that screenshot. Look again after each point click.",
                kind="STALE_STATE",
            )
        if "capture_id" in driver_props:
            args["capture_id"] = view.capture_id
        view.capture_id = None

    def _delivery(self, args: dict[str, Any], row: grounding.Row | None, props: set[str]) -> str:
        window = as_int(args.get("window_id"))
        if row is None or window is None or "delivery_mode" not in props:
            return ""
        classes = CLASSIC.get(row.role)
        view = self._view(args)
        choice = row.web and view and row.ref in view.choice_refs and self._may_front()
        learned = self._button_key(args, row) in self._real and self._may_front()
        if not choice and not learned and not (classes and win32_ui.has_class(window, *classes)):
            return ""
        if not self._may_front():
            raise ToolFailed(
                "This control responds only to a real click, which brings the window forward "
                "for a moment, and that is off in Settings > Computer use. Tell the user.",
                kind="PERMISSION_OR_LOCKED",
            )
        spot = self._spot(args, row)
        if spot is None:
            if learned:
                return ""
            raise ToolFailed(
                "SPA could not verify the control's position. Read the window again.",
                kind="STALE_STATE",
            )
        cover = self._cover(args, spot)
        if cover and learned:
            return ""
        if cover:
            raise ToolFailed(
                f"This control responds only to a real click, and the window '{cover}' stays on "
                "top of it, so nothing was clicked. Ask the user to move that window.",
                kind="COVERED",
            )
        args["delivery_mode"] = "foreground"
        return FRONT

    def _may_front(self) -> bool:
        return self.foreground()

    def _spot(self, args: dict[str, Any], row: grounding.Row | None) -> tuple[int, int] | None:
        """Where on the screen a control or a point of the window's screenshot is, asked from
        the driver now; None when it is not certain. Never a guess."""
        view = self._view(args)
        if self._read is None or view is None:
            return None
        if not {"tree_format", "session"} <= self._read_props:
            return None
        read = self._reading(args) | {"tree_format": "elements", "session": POINTER_SESSION}
        row = self._now(args, row) if row is not None else None
        try:
            found = json.loads(self._read(read)).get("structured") or {}
            if found.get("pid") != read["pid"] or found.get("window_id") != read["window_id"]:
                return None
            bounds = found["window_bounds"]
            left, top = float(bounds["x"]), float(bounds["y"])
            if row is None:
                names = ("x", "y") if "x" in args else ("from_x", "from_y")
                x, y = (float(args[k]) / view.scale for k in names)
                x, y = left + x, top + y
            else:
                frame = grounding.frame_of(row, found.get("elements") or [])
                if frame is None:
                    return None
                x, y = frame["x"] + frame["w"] / 2, frame["y"] + frame["h"] / 2
            inside = 0 <= x - left < bounds["width"] and 0 <= y - top < bounds["height"]
        except Exception:
            return None
        return (int(x), int(y)) if inside else None

    @staticmethod
    def _cover(args: dict[str, Any], spot: tuple[int, int] | None) -> str | None:
        window = as_int(args.get("window_id"))
        return win32_ui.covered_by(window, *spot) if spot and window is not None else None

    def _in_front(
        self,
        inner: Callable[[dict[str, Any]], str],
        args: dict[str, Any],
        props: set[str],
        remote: str,
        row: grounding.Row | None,
        may_retry: bool,
    ) -> str:
        try:
            return inner(args)
        except Exception as exc:
            if (
                not any(said in str(exc).lower() for said in NO_ROUTE)
                or not may_retry
                or "delivery_mode" not in props
                or args.get("delivery_mode") == "foreground"
            ):
                raise
            if not self._may_front():
                raise ToolFailed(
                    "This app takes input only with its window in front for a moment, and that "
                    "is off in Settings > Computer use. Tell the user.",
                    kind="PERMISSION_OR_LOCKED",
                ) from exc
        if remote in POINTER_TOOLS:
            spot = self._spot(args, row)
            if not spot or self._cover(args, spot):
                raise ToolFailed(
                    "SPA could not verify a clear target for a real click.",
                    kind="VERIFICATION_FAILED",
                )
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
            or predicates.finishes(row.name or row.ident)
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

    def _observe_commit(
        self,
        args: dict[str, Any],
        before: grounding.View,
        button: grounding.Row,
        commit_kind: str,
        out: str,
    ) -> tuple[str, bool]:
        """Observe whether a commit click actually finished, was rejected, or is still settling
        (ADR-0070). Polls briefly while the app is actively processing (e.g. disabled Send +
        'Sending...'), never repeating the click."""
        now = self._view(args)
        verdict, detail = diffing.commit_outcome(before, now, button, commit_kind)
        should_poll = verdict == "in_progress" or (
            verdict == "unconfirmed" and self.settle > 0 and grounding.NO_CHANGE in out
        )
        if should_poll and self._read is not None:
            delay = min(0.85, self.settle * 3) if self.settle else 0.0
            polls = 4 if verdict == "in_progress" else 1
            prev_sig = self._view_sig(now)
            for _ in range(polls):
                self._changed(args, delay)
                now = self._view(args)
                verdict, detail = diffing.commit_outcome(before, now, button, commit_kind)
                if verdict in ("confirmed", "rejected"):
                    if now is not None:
                        head = diffing.format_action_head("click", args, (button, ""), "")
                        out = f"{head}\n{diffing.what_changed(before.nodes, now, before.behind)}"
                    break
                cur_sig = self._view_sig(now)
                if verdict != "in_progress" or (not self.settle and cur_sig == prev_sig):
                    break
                prev_sig = cur_sig
        if verdict == "rejected":
            raise ToolFailed(
                f"Clicked {button.describe()}, but the action did not complete: {detail}. "
                f"Fix the issue in the window before trying again, or tell the user.\n{out}",
                kind="VERIFICATION_FAILED",
            )
        if verdict == "confirmed":
            return f"{out}\nConfirmed: {detail}.", True
        if verdict == "in_progress":
            return (
                f"{out}\nStill in progress ({detail}). Read the window again in a moment to "
                "confirm it finished. Do not repeat the click.",
                False,
            )
        return out, False

    @staticmethod
    def _view_sig(view: grounding.View | None) -> tuple[tuple[str, str, bool, str | None], ...]:
        if view is None:
            return ()
        return tuple((n.role, n.name, n.enabled, n.value) for n in view.nodes)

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
        key = self._button_key(args, row)
        if how == SPACE:
            self._no_space.add(key)
        repeat = self._may_repeat(args, row, props)
        if not repeat:  # what it opens can take a moment: one more look
            if self.settle:
                time.sleep(self.settle * 3)
            opened = diffing.describe_opened_dialog(args, self._set_last)
            if opened:
                return out.split(grounding.NO_CHANGE, 1)[0] + opened
        if predicates.finishes(row.name):
            return out + "\nThe action may have taken effect. Do not repeat it. Check the result."
        again = "\nIf it should have done something, click it again." if how == SPACE else ""
        if not repeat:
            return out + again
        # Some effects show late: look once more before pressing a second time.
        late = self._report("click", args, (row, ""), "", how, settle=self.settle * 3)
        if grounding.NO_CHANGE not in late:
            return late
        opened = diffing.describe_opened_dialog(args, self._set_last)
        if opened:
            return late.split(grounding.NO_CHANGE, 1)[0] + opened
        spot = self._spot(args, row)
        if spot is None:
            return out + "\nSPA could not verify the target position, so it skipped the real click."
        cover = self._cover(args, spot)
        if cover:
            return (
                f"{out}\nThe window '{cover}' stays on top of it, so SPA did not use a real click."
            )
        snapshot = self.snapshots.get(key[:2])
        if snapshot is None:
            return out + again
        real = {k: v for k, v in args.items() if k != "element_token"}
        token = f"{snapshot}:{self._now(args, row).index}"
        real |= {"element_token": token, "delivery_mode": "foreground"}
        try:
            inner(real)
        except Exception:
            return out + again
        late = self._report("click", real, (row, ""), "", FRONT)
        if grounding.NO_CHANGE not in late:
            self._real.add(key)
            return late
        opened = diffing.describe_opened_dialog(args, self._set_last)
        if opened:
            return late.split(grounding.NO_CHANGE, 1)[0] + opened
        return late + "\nA press in the background changed nothing either."

    def _may_repeat(self, args: dict[str, Any], row: grounding.Row, props: set[str]) -> bool:
        """Whether a press without effect may be tried once as a real click (ADR-0067): never
        what could pay, delete, send or share twice, and never what a click does not press."""
        return (
            "delivery_mode" in props
            and args.get("delivery_mode") != "foreground"
            and self._may_front()
            and row.enabled
            and not row.field
            and row.role not in grounding.NOT_PRESSED
            and not predicates.finishes(row.name)
        )

    def readable(self, window: int | None) -> None:
        """A read of this window showed what it holds."""
        self.blank.pop(window or 0, None)
        self.covered.discard(window or 0)

    def _flips(
        self,
        args: dict[str, Any],
        row: grounding.Row,
        before: grounding.View | None,
        last: tuple[tuple[str, ...], list[tuple[Any, ...]]] | None,
    ) -> str:
        """Say when a press only took back the one before it. A model whose words fit part of a
        switch's name pressed it until its steps ran out (2026-12-22)."""
        key = (as_int(args.get("pid")) or 0, as_int(args.get("window_id")) or 0)
        now = self._view(args)
        if before is None or now is None:
            return ""
        pressed = (row.role, row.name, row.ident)
        was, shows = _shown_by(before), _shown_by(now)
        self._flipped[key] = (pressed, was)
        if last is None or last[0] != pressed or shows == was or shows != last[1]:
            return ""
        return (
            f"\nThis took back what the press before it did: {row.describe()} switches between two "
            "states, and the window is as it was before both presses. Pressing it again only "
            "switches it once more. If neither state is what you need, use another control."
        )

    def _hung(
        self, remote: str, args: dict[str, Any], hit: tuple[grounding.Row | None, str]
    ) -> str:
        back = bool(self.on_hang and self.on_hang())
        self.snapshots.clear()
        self.views.clear()
        self._cursor.clear()
        self.blank.clear()
        self.covered.clear()
        self.last = None
        waiting = diffing.describe_waiting_window(args, self._set_last)
        return diffing.format_hang_report(remote, hit, waiting, restarted=back)

    def _typed_again(
        self,
        remote: str,
        args: dict[str, Any],
        hit: tuple[grounding.Row | None, str],
        props: set[str],
        out: str,
        inner: Callable[[dict[str, Any]], str],
        how: str,
    ) -> str:
        """Text the driver could not confirm and the window does not show: check once more, type
        it with the window in front when the user allows that, and otherwise say it failed."""
        row = hit[0]
        view = self._view(args)
        if row is None or view is None:
            return out  # nothing SPA could read it back from
        if row.value is None:
            # Typing again could put it in twice: this field never shows its text.
            return out + "\nThis field does not show SPA its text, so check it before going on."
        late = self._report(remote, args, hit, "", how)
        if grounding.NO_CHANGE not in late:
            return late
        key = (as_int(args.get("pid")) or 0, as_int(args.get("window_id")) or 0)
        snapshot = self.snapshots.get(key)
        fronted = args.get("delivery_mode") == "foreground"
        if "delivery_mode" in props and snapshot and not fronted and self._may_front():
            again = args | {"delivery_mode": "foreground"}
            if "element_token" in again:
                again["element_token"] = f"{snapshot}:{self._now(args, row).index}"
            try:
                inner(again)
            except Exception as exc:
                raise ToolFailed(
                    f"The text did not go into {row.describe()}: {exc}", kind="VERIFICATION_FAILED"
                ) from exc
            late = self._report(remote, again, hit, "", IN_FRONT)
            if grounding.NO_CHANGE not in late:
                return late
        look = " with include_screenshot: true" if self.vision() else ""
        raise ToolFailed(
            f"Typed into {row.describe()}, but the window shows no change, so the text most "
            f"likely did not go in. Read the window again{look}, click the field first, or tell "
            "the user.",
            kind="STALE_STATE",
        )

    def _look(self, args: dict[str, Any]) -> tuple[Image, ...]:
        """A screenshot of a window where an action changed nothing, when the model can see: small
        models repeat the action instead of asking for a look (2026-12-12)."""
        view = self._view(args)
        if self._read is None or view is None or not self.vision():
            return ()
        if view.has_password or any(r.password for r in view.rows.values()):
            return ()
        read = self._reading(args)
        if "max_image_dimension" in self._read_props:
            read["max_image_dimension"] = MAX_IMAGE_SIDE
        try:
            # The previous tree might be filtered, stale, or missing a newly opened dialog.
            if predicates.private_target("get_window_state", read):
                return ()
            probe = json.loads(self._read(read))
            state = probe.get("structured") or {}
            if not self._same_capture_target(read, state):
                return ()
            self._remember(read, state, str(probe.get("text") or ""))
            current = self._view(read)
            if not current or current.has_password or not current.rows:
                return ()
            read["include_screenshot"] = True
            raw = json.loads(self._read(read))
        except Exception:
            return ()
        state = raw.get("structured") or {}
        if not self._same_capture_target(read, state):
            return ()
        self._remember(read, state, str(raw.get("text") or ""), True)
        current = self._view(read)
        if not current or current.has_password or not current.rows:
            if current:
                current.capture_id = None
            return ()
        return self._marked(read, state, decode_images(raw.get("images")))

    @staticmethod
    def _same_capture_target(
        read: dict[str, Any], state: dict[str, Any], *, require_complete: bool = True
    ) -> bool:
        # Automatic vision needs an unfiltered tree. An explicit screenshot can
        # still help the user navigate a large window whose tree was cut short.
        return bool(
            isinstance(state, dict)
            and isinstance(state.get("snapshot_id"), str)
            and state["snapshot_id"].strip()
            and state.get("pid") is not None
            and state.get("pid") == read.get("pid")
            and state.get("window_id") is not None
            and state.get("window_id") == read.get("window_id")
            and (
                not require_complete
                or (
                    not state.get("truncated")
                    and state.get("truncation_reason") in (None, "", "none")
                )
            )
            and not predicates.private_target("get_window_state", read)
        )

    def _report(
        self,
        remote: str,
        args: dict[str, Any],
        hit: tuple[grounding.Row | None, str],
        out: str,
        how: str = "",
        settle: float | None = None,
    ) -> str:
        head = diffing.format_action_head(remote, args, hit, out, how)
        view = self._view(args)
        said = self._changed(args, self.settle if settle is None else settle)
        now = self._view(args)
        if remote == "click" and view and now and hit[0] and hit[0].role == "Button":
            said = diffing.choices_opened(view, now, hit[0]) + said
        scrolls = remote in ("scroll", "press_key", "hotkey")
        if scrolls and view and now and said.startswith(grounding.NO_CHANGE):
            said = SCROLLED if scene.moved(view.nodes, now.nodes) else said
        return f"{head}\n{said}"

    def _changed(self, args: dict[str, Any], settle: float) -> str:
        """Read the window again and say what is different; the new read is the one kept."""
        view = self._view(args)
        if self._read is None or view is None:
            return READ_ON
        before, behind = view.nodes, view.behind
        if settle:
            time.sleep(settle)
        try:
            raw = json.loads(self._read(self._reading(args)))
            structured = raw.get("structured") or {}
            if view.rows and not structured.get("elements"):
                raise ValueError("an empty read")
            now = self._keep(args, structured, str(raw.get("text") or ""))
        except Exception:
            return UNREAD
        if now is None:
            return READ_ON
        if scene.blank(before) and scene.blank(now.nodes):
            return UNREAD  # it showed nothing before and after: that is not "nothing changed"
        return diffing.what_changed(before, now, behind)

    def _now(self, args: dict[str, Any], row: grounding.Row) -> grounding.Row:
        """The same control in the latest read, where the driver's number may be another one."""
        view = self._view(args)
        return (view.numbered(row.ref) if view and row.ref >= 0 else None) or row

    def _show_pointer(self, remote: str, args: dict[str, Any], row: grounding.Row | None) -> bool:
        """Tell the companion where SPA is about to act (ADR-0071): the window and the control's
        place on the screen, never its name or what it holds. True when it was told."""
        kind = POINTED.get(remote)
        if self.pointer is None or kind is None or row is None or row.frame is None:
            return False
        x, y, w, h = (round(v) for v in row.frame)  # whole physical pixels for the companion
        if w <= 0 or h <= 0:
            return False
        try:
            self.pointer({
                "phase": "aim", "action": kind,
                "pid": as_int(args.get("pid")), "window_id": as_int(args.get("window_id")),
                "x": x, "y": y, "width": w, "height": h,
            })  # fmt: skip
        except Exception:  # the pointer is only shown, never needed
            return False
        return True

    def _pointer_done(self, args: dict[str, Any], ok: bool) -> None:
        if self.pointer is None:
            return
        with contextlib.suppress(Exception):
            self.pointer({"phase": "done", "ok": ok, "window_id": as_int(args.get("window_id"))})

    def _into_view(self, args: dict[str, Any], row: grounding.Row) -> grounding.Row:
        """The driver presses a web page at the place a control had when it was read, also when
        that is outside the window, where nothing happens (2026-12-12). So it is scrolled into
        sight and read again first."""
        view, window = self._view(args), as_int(args.get("window_id"))
        if view is None or window is None or self._read is None or not row.web:
            return row
        alike = [r.ref for r in view.rows.values() if (r.role, r.name) == (row.role, row.name)]
        if row.ref not in alike or not win32_uia.reveal(
            window, row.role, row.name, alike.index(row.ref), len(alike)
        ):
            return row
        if self.settle:
            time.sleep(self.settle)
        raw = json.loads(self._read(self._reading(args)))
        self._keep(args, raw.get("structured") or {}, str(raw.get("text") or ""))
        view = self._view(args)
        now = view.numbered(row.ref) if view else None
        if now is None:
            raise ToolFailed(
                f"{row.describe()} went away while SPA scrolled to it. Read the window again.",
                kind="STALE_STATE",
            )
        return now

    def _address(
        self, target: dict[str, Any], uses_token: bool, outer: dict[str, Any] | None = None
    ) -> None:
        """A step of ``run_steps`` that names a control by the number the model knows."""
        where = {k: target.get(k, (outer or {}).get(k)) for k in ("pid", "window_id")}
        snapshot = self._snapshot(where)
        view = next((v for v in self.views.values() if v.snapshot == snapshot), None)
        ref = as_int(target["element_index"])
        row = view.numbered(ref) if view and ref is not None else None
        if row is None:
            raise ToolFailed(
                f"Control [{ref}] is not in this window. Read the window again.", kind="STALE_STATE"
            )
        self._aim(target, row, snapshot, uses_token)

    @staticmethod
    def _aim(target: dict[str, Any], row: grounding.Row, snapshot: str, uses_token: bool) -> None:
        """Name ``row`` to the driver: the only place a control becomes the driver's number."""
        target.pop("element_index", None)
        if uses_token:
            target["element_token"] = f"{snapshot}:{row.index}"
        else:
            target |= {"element_index": row.index, "snapshot_id": snapshot}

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
                "element_index it shows.",
                kind="STALE_STATE",
            )
        return found[-1]
