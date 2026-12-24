"""SPA's own browser as computer use sees it: a window like any other, which may show the details
SPA filled in for the user. The driver's answers are hidden before SPA makes anything of them,
and a picture that would show a detail is dropped (ADR-0077)."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any, Protocol

from spa_core.integrations.browser.pictures import WHY
from spa_core.integrations.browser.veil import Veil
from spa_core.integrations.win32_ui import owner_of
from spa_core.shared import page_signals
from spa_core.tools.base import with_text

# They drive any window, whatever process the call itself names.
_ANY_WINDOW = ("run_script", "run_steps")
_SAYS = {"delete": "delete", "payment": "pay"}


class Session(Protocol):
    """The browser, as far as it is asked here."""

    @property
    def running(self) -> bool: ...

    def pid(self) -> int | None: ...


class OwnBrowser:
    def __init__(self, veil: Veil, session: Session, *, shows: Callable[[], bool]) -> None:
        self._veil, self._session, self._shows = veil, session, shows
        self._dropped = False  # a picture, during the call that runs now

    def raw(self, remote: str, run: Callable[[dict[str, Any]], str]) -> Callable[..., str]:
        """A tool of the driver itself, whose answer is JSON: text, data and pictures."""

        def covered(args: dict[str, Any]) -> str:
            if not self._may_show(remote, args.get("pid"), args.get("window_id")):
                return run(args)
            shown = self._shows()  # before and after: the page may change around the picture
            try:
                data = json.loads(run(args))
            except Exception as exc:
                self._veil.error(exc)
                raise
            data["text"] = self._veil.hide(str(data.get("text") or ""))
            data["structured"] = self._in_all(data.get("structured"))
            if data.get("images") and (shown or self._shows()):
                data["images"] = []
                self._dropped = True
            return json.dumps(data)

        return covered

    def tool(
        self,
        remote: str,
        run: Callable[[dict[str, Any]], str],
        last: Callable[[], tuple[int, int] | None],
    ) -> Callable[[dict[str, Any]], str]:
        """The tool SPA made of it, which also reads windows in other ways. ``last`` is the
        window a call without one acted in."""

        def window(args: dict[str, Any]) -> tuple[Any, Any]:
            named = args.get("pid"), args.get("window_id")
            return named if any(named) else (last() or named)

        def covered(args: dict[str, Any]) -> str:
            self._veil.refuse_names(*_typed(args))
            self._dropped = False
            try:
                out = run(args)
            except Exception as exc:
                if self._may_show(remote, *window(args)):
                    self._veil.error(exc)
                raise
            if self._may_show(remote, *window(args)):
                out = self._veil.result(out)
            return with_text(out, f"{out}\n{WHY}") if self._dropped else out

        return covered

    def _may_show(self, remote: str, pid: Any, window: Any) -> bool:
        """Whether this may be about SPA's browser. Not knowing counts as yes."""
        if not self._veil.on or not self._session.running:
            return False
        own = self._session.pid()
        if own is None or pid is None or remote in _ANY_WINDOW:
            return True
        return own in (pid, owner_of(int(window)) if window else None)

    def _in_all(self, value: Any, key: str = "") -> Any:
        if isinstance(value, str):
            hidden = (self._veil.held if key == "value" else self._veil.whole)(value)
            # A button named like a detail is still judged by what pressing it does.
            kind = page_signals.kind(value)
            if kind and page_signals.kind(hidden) != kind:
                hidden += f" ({_SAYS[kind]})"
            elif page_signals.sends(value) and not page_signals.sends(hidden):
                hidden += " (send)"
            return hidden
        if isinstance(value, dict):
            return {k: self._in_all(v, k) for k, v in value.items()}
        if isinstance(value, list):
            return [self._in_all(v) for v in value]
        return value


def _typed(args: Any) -> list[str]:
    """The texts a call would type, also in the steps of ``run_steps``."""
    if isinstance(args, list):
        return [text for step in args for text in _typed(step)]
    if not isinstance(args, dict):
        return []
    fields = args.get("fields")
    entries = fields.values() if isinstance(fields, dict) else ()
    typed = [str(text) for text in (args.get("text"), args.get("value"), *entries) if text]
    return typed + _typed(args.get("steps")) + _typed(args.get("args"))
