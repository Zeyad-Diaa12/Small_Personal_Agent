"""A local MCP catalog with stale reads and a real revision check."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from typing import Any

from spa_core.tools.base import Tool, ToolFailed, object_schema

from spa_eval.mcp_world import connect
from spa_eval.practice import Exercise, layout
from spa_eval.world import ToolError


class Catalog:
    def __init__(self, seed: int, stale: bool) -> None:
        self.bins = {f"B{seed % 1000 + i}": name for i, name in enumerate(layout(seed))}
        self.revision = 1
        self.stale = stale
        self.events: list[tuple[str, str]] = []

    def call(self, name: str, arguments: dict[str, Any]) -> str:
        if name == "list_bins":
            return json.dumps({"revision": self.revision, "bins": self.bins})
        if name == "read_log":
            return json.dumps(self.events)
        if name != "place" or arguments.get("bin") not in self.bins:
            raise ToolError("Unknown bin. Read list_bins.")
        if self.stale:
            self.revision += 1
            self.stale = False
        if arguments.get("revision") != self.revision:
            raise ToolError("Stale revision. Nothing changed. Read list_bins again.")
        self.events.append((arguments["item"], arguments["bin"]))
        self.revision += 1
        return "Request accepted. Check read_log."


@contextmanager
def catalog(seed: int, *, stale: bool = True) -> Iterator[Exercise]:
    state = Catalog(seed, stale)
    item = f"sample-{seed % 997}"
    target = list(state.bins)[(seed // 4) % 3]
    definitions = [
        {
            "name": "list_bins",
            "description": "List destinations, IDs and current revision.",
            "inputSchema": object_schema([]),
        },
        {
            "name": "read_log",
            "description": "Read the committed item and bin ID pairs.",
            "inputSchema": object_schema([]),
        },
        {
            "name": "place",
            "description": "Place one item using a bin ID and current revision.",
            "inputSchema": object_schema(
                ["item", "bin", "revision"],
                item={"type": "string"},
                bin={"type": "string"},
                revision={"type": "integer"},
            ),
        },
    ]
    with connect(state, definitions) as client:

        def invoke(name: str, args: dict[str, Any]) -> str:
            result, ok = client.call(name, args)
            if not ok:
                raise ToolFailed(result)
            return result

        tools = tuple(
            Tool(
                spec=replace(spec, name=f"practice__{spec.name}"),
                risk="reversible" if spec.name == "place" else "read_only",
                source="practice",
                untrusted=True,
                run=lambda args, name=spec.name: invoke(name, args),
            )
            for spec in client.list_tools()
        )
        yield Exercise(
            f"Place {item} in {state.bins[target]} exactly once and verify it.",
            tools,
            lambda: state.events == [(item, target)],
        )
