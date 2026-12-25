"""The one place every text of the browser tools passes before it leaves them (ADR-0077): results,
errors, what an error is about and what a call notes about itself."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from spa_core.tools.base import Tool
from spa_core.tools.builtin.browser.profile import NAME as PROFILE
from spa_core.tools.builtin.browser.runner import BrowserRunner

# Which site, what kind of action and which row (a hash): the policy and the guard against doing a
# thing twice decide by these, so they stay as they are.
_FOR_THE_POLICY = ("_site", "_commit", "_item")


def covered_tool(b: BrowserRunner, inner: Tool) -> Tool:
    """``inner`` with the user's details hidden in all it says."""

    def run(a: dict[str, Any]) -> str:
        out, urls = _guarded(b, inner.run, a)
        return b.veil.result(out, *urls)

    if (plan := inner.prepare) is None:
        return replace(inner, run=run)

    def prepare(a: dict[str, Any]) -> dict[str, Any]:
        ready, urls = _guarded(b, plan, a)
        if inner.name == PROFILE:  # names only, from a page that is hidden already
            return ready
        return {
            k: v if k in _FOR_THE_POLICY or a.get(k) == v else _in_all(b, v, urls)
            for k, v in ready.items()
        }

    return replace(inner, run=run, prepare=prepare)


def _guarded(
    b: BrowserRunner, act: Callable[[dict[str, Any]], Any], a: dict[str, Any]
) -> tuple[Any, tuple[str, ...]]:
    """What ``act`` gives, and the pages its text may come from: the one it began on and the one
    it ended on."""
    before = b.addresses()
    try:
        return act(a), (*before, *b.addresses())
    except Exception as exc:
        b.veil.error(exc, *before, *b.addresses())
        raise


def _in_all(b: BrowserRunner, value: Any, urls: tuple[str, ...]) -> Any:
    if isinstance(value, str):
        return b.veil.hide(value, *urls)
    if isinstance(value, dict):
        return {k: _in_all(b, v, urls) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(_in_all(b, v, urls) for v in value)
    return value
