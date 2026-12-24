"""``find_tools``: how the model reaches tools that are not in its list (ADR-0029).

Large tool sets (cua-driver has about 60 tools) would fill a small model's context if every
definition were sent on every step. Such tools are *deferred*: the model sees only a one-line
catalog when it asks, and loads the ones it needs by name for the rest of the task. Loading
changes nothing about permissions: each loaded tool still goes through the policy.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from spa_model import ToolSpec

from spa_core.shared.text import fuzzy_score
from spa_core.tools.base import Tool
from spa_core.tools.discovery import is_lookup

NAME = "find_tools"
MAX_CATALOG_CHARS = 3500
DESCRIPTION = (
    "Discover tools for connected services, apps, websites and other tasks. "
    "Use query to search, or omit it to list deferred tools. Use load with full names to "
    "get their schemas on the next step. Loading never runs the tool."
)
SCHEMA = {
    "type": "object",
    "properties": {
        "query": {"type": "string", "description": "Words to search names and descriptions."},
        "offset": {"type": "integer", "minimum": 0, "description": "Next offset from a listing."},
        "load": {
            "type": "array",
            "maxItems": 16,
            "items": {"type": "string"},
            "description": "Tool names to load for this task.",
        },
    },
    "required": [],
}


def _short(name: str) -> str:
    return name.split("__", 1)[-1]


def _terms(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", text).casefold()))


def _keywords(text: str) -> set[str]:
    words = _terms(text)
    return {
        w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")) else w
        for w in words
    }


def parameters(schema: dict[str, Any], *, required_only: bool = False) -> str:
    """Bounded schema hints. Never include defaults, examples or supplied values."""
    props = schema.get("properties", {})
    required = schema.get("required", [])
    names = list(required)
    if not required_only:
        names.extend(n for n in props if n not in required)
    parts = []
    for name in names[:12]:
        spec = props.get(name)
        kind = spec.get("type") if isinstance(spec, dict) else None
        label = str(name)[:60]
        if not required_only and name in required:
            label += " (required)"
        if isinstance(kind, str):
            label += ": " + kind
        parts.append(label)
    return ", ".join(parts)[:360]


def rank(query: str, tools: dict[str, Tool]) -> list[str]:
    """Rank exact names first, then matching action and service words, then descriptions."""
    words = _keywords(query) - {
        "a",
        "an",
        "the",
        "to",
        "for",
        "in",
        "on",
        "and",
        "with",
        "my",
        "please",
    }
    if not words:
        return list(tools) if not query.strip() else []
    scores = {}
    for name, tool in tools.items():
        names = _keywords(name)
        group = _keywords(tool.group)
        service = _keywords(name.split("__", 1)[0]) if tool.server_identity else set()
        description = _keywords(tool.spec.description[:600])
        hits = words & (names | group | description)
        if hits:
            scores[name] = (
                query.strip().casefold() in (name.casefold(), _short(name).casefold()),
                bool(service and service <= words),
                len(words & names),
                len(hits),
                len(words & group),
            )
    if scores:
        return sorted(scores, key=scores.__getitem__, reverse=True)
    fuzzy: dict[str, float] = {}
    for name, tool in tools.items():
        haystack = f"{name.replace('_', ' ')} {tool.group} {tool.spec.description[:200]}"
        score = fuzzy_score(query, haystack)
        if score >= 0.78:
            fuzzy[name] = score
    return sorted(fuzzy, key=lambda n: (-round(fuzzy[n], 3), n))


def defer_large_catalog(tools: dict[str, Tool], words: str) -> dict[str, Tool]:
    """Keep a small connected catalog inline. Larger catalogs remain searchable in full."""
    external = {
        n: t
        for n, t in tools.items()
        if t.server_identity and t.source != "computer" and not t.deferred
    }
    if len(external) <= 12:
        return tools
    ranked = rank(words, external)
    discovery = [n for n, t in external.items() if is_lookup(t)]
    relevant = set(list(dict.fromkeys([*ranked[:3], *discovery, *ranked[3:4]]))[:4])
    return {
        n: replace(t, deferred=True, group=n.partition("__")[0])
        if n in external and n not in relevant
        else t
        for n, t in tools.items()
    }


def tool_finder(
    tools: dict[str, Tool],
    loaded: dict[str, None],
    limit: int = 16,
    may_use: Callable[[str], bool] = lambda name: True,
) -> Tool:
    """The ``find_tools`` tool over the deferred ones in ``tools``. Loading adds to ``loaded``
    (kept in load order); past ``limit`` the oldest loaded tool is dropped. It finds only what
    ``may_use`` lets through when it is called (a skill's list, ADR-0079); its own description
    stays as it was, so the prompt's start does not change."""
    deferred = {name: t for name, t in tools.items() if t.deferred}

    def resolve(tools: dict[str, Tool], wanted: str) -> str | None:
        wanted = wanted.strip()
        if wanted in tools:
            return wanted
        if "__" in wanted:
            return None
        matches = [n for n in tools if _short(n) == wanted]
        return matches[0] if len(matches) == 1 else None

    def run(args: dict[str, Any]) -> str:
        usable = {n: t for n, t in tools.items() if may_use(n)}
        load = [str(x) for x in args.get("load") or []]
        if load:
            found = list(dict.fromkeys(n for w in load if (n := resolve(usable, w))))
            missing = [w for w in load if not resolve(usable, w)]
            for n in found:
                if n in deferred:
                    loaded.setdefault(n, None)
            while len(loaded) > limit:
                del loaded[next(iter(loaded))]
            found = [n for n in found if n not in deferred or n in loaded]
            lines = [f"Loaded: {', '.join(found) or 'nothing'}."]
            lines += [f"- {n}: {tools[n].spec.description[:200]}" for n in found]
            if missing:
                lines.append(f"Not found: {', '.join(missing)}. Call find_tools to see the names.")
                for wanted in missing[:4]:
                    choices = rank(wanted, usable)[:4]
                    if choices:
                        lines.append("Use a full name: " + ", ".join(choices))
            return "\n".join(lines)[:MAX_CATALOG_CHARS]
        query = str(args.get("query") or "")
        # A search spans inline tools too. Keep global rank order so a large
        # first service cannot push the second-best result past the cutoff.
        searched = usable if query.strip() else {n: t for n, t in deferred.items() if n in usable}
        matches = rank(query, searched)
        if not matches:
            return "No tools match. Try fewer words or call find_tools with no arguments."
        offset = int(args.get("offset", 0))
        if offset >= len(matches):
            return f"Only {len(matches)} matches. Restart with offset 0."
        out, previous = "", ""
        for at, n in enumerate(matches[offset:], start=offset):
            t = tools[n]
            mark = " (loaded)" if n in loaded or not t.deferred else ""
            group = "Matches" if query.strip() else t.group or "other"
            row = f"{group[:80]}:\n" if group != previous else ""
            params = parameters(t.spec.input_schema, required_only=True)
            need = f" [needs {params[:120]}]" if params else ""
            desc = " ".join(t.spec.description[:180].split())
            row += f"  {n}{mark}{need}: {desc}\n"
            if len(out) + len(row) > MAX_CATALOG_CHARS - 160:
                out += f"More results: repeat find_tools with the same query and offset {at}.\n"
                break
            out += row
            previous = group
        return out + "Load with find_tools(load=[names])."

    sources = sorted(
        {
            n.partition("__")[0]
            for n, t in deferred.items()
            if t.server_identity and t.source != "computer"
        }
    )
    extra = " Connected services: " + ", ".join(sources)[:300] if sources else ""
    return Tool(
        spec=ToolSpec(NAME, DESCRIPTION + extra, SCHEMA),
        risk="read_only",
        run=run,
        companion_state="thinking",
        repeats=True,
    )
