"""``find_tools``: how the model reaches tools that are not in its list (ADR-0029).

Large tool sets (cua-driver has about 60 tools) would fill a small model's context if every
definition were sent on every step. Such tools are *deferred*: the model sees only a one-line
catalog when it asks, and loads the ones it needs by name for the rest of the task. Loading
changes nothing about permissions: each loaded tool still goes through the policy.
"""

from __future__ import annotations

from typing import Any

from spa_model import ToolSpec

from spa_core.tools.base import Tool

NAME = "find_tools"
MAX_CATALOG_CHARS = 3500
DESCRIPTION = (
    "List more tools you can load (computer use: browser, screen, clipboard, sessions and more). "
    "No arguments lists them; query searches them; load: [names] makes them usable from the next "
    "step, for the rest of this chat."
)
SCHEMA = {
    "type": "object",
    "properties": {
        "query": {"type": "string", "description": "Words to search names and descriptions."},
        "load": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Tool names to load for this task.",
        },
    },
    "required": [],
}


def _short(name: str) -> str:
    return name.split("__", 1)[-1]


def tool_finder(tools: dict[str, Tool], loaded: dict[str, None], limit: int = 16) -> Tool:
    """The ``find_tools`` tool over the deferred ones in ``tools``. Loading adds to ``loaded``
    (kept in load order); past ``limit`` the oldest loaded tool is dropped."""
    deferred = {name: t for name, t in tools.items() if t.deferred}

    def resolve(wanted: str) -> str | None:
        wanted = wanted.strip()
        if wanted in deferred:
            return wanted
        return next((n for n in deferred if _short(n) == _short(wanted)), None)

    def run(args: dict[str, Any]) -> str:
        load = [str(x) for x in args.get("load") or []]
        if load:
            found = [n for w in load if (n := resolve(w))]
            missing = [w for w in load if not resolve(w)]
            for n in found:
                loaded.setdefault(n, None)
            while len(loaded) > limit:
                del loaded[next(iter(loaded))]
            lines = [f"Loaded: {', '.join(found) or 'nothing'}."]
            lines += [f"- {n}: {deferred[n].spec.description}" for n in found]
            if missing:
                lines.append(f"Not found: {', '.join(missing)}. Call find_tools to see the names.")
            return "\n".join(lines)
        words = str(args.get("query") or "").lower().split()
        groups: dict[str, list[str]] = {}
        for n, t in deferred.items():
            text = f"{n} {t.group} {t.spec.description}".lower()
            if all(w in text for w in words):
                mark = " (loaded)" if n in loaded else ""
                groups.setdefault(t.group or "other", []).append(
                    f"  {n}{mark}: {t.spec.description}"
                )
        if not groups:
            return "No tools match. Call find_tools with no arguments to see them all."
        out = "\n".join(f"{g}:\n" + "\n".join(items) for g, items in groups.items())
        if len(out) > MAX_CATALOG_CHARS:
            out = out[:MAX_CATALOG_CHARS] + "\n... (use query to narrow the list)"
        return out + "\nLoad with find_tools(load=[names])."

    return Tool(
        spec=ToolSpec(NAME, DESCRIPTION, SCHEMA),
        risk="read_only",
        run=run,
        companion_state="thinking",
    )
