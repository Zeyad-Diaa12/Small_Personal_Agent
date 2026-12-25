"""Window reads as cua-driver 0.71.1 returns them, for the computer-use tests (ADR-0069).

A read is data (``elements`` and ``observations``) plus a printed tree. ``parsed`` makes the data
from a printed tree a test writes out; ``printed`` prints the tree from data, with names and field
text as they are, which is how an app's text can imitate a control."""

from __future__ import annotations

import re
from typing import Any

from spa_core.integrations.cua import scene
from spa_core.integrations.cua_grounding import Row

_ROW = re.compile(
    r'^(?P<indent>\s*)-\s+(?:\[(?P<n>\d+)\]\s+)?(?P<role>\w+)(?:\s+"(?P<name>(?:[^"\\]|\\.)*)")?'
    r"(?:\s+\[(?P<attrs>.*)\])?\s*$"
)


def parsed(tree: str) -> dict[str, Any]:
    """The structured half of a read, from its printed tree (one line per control)."""
    elements, boxes = [], []
    for line in tree.splitlines():
        m = _ROW.match(line)
        if not m:
            continue
        attrs, name = m["attrs"] or "", (m["name"] or "").replace('\\"', '"')
        node: dict[str, Any] = {"role": m["role"], "depth": len(m["indent"]) // 2}
        if name:
            node["label"] = name
        if m["n"] is None:
            if name:
                boxes.append(node)
            continue
        actions = re.search(r"actions=\[([^\]]*)\]", attrs)
        value = re.search(r'(?:^|\s)value="((?:[^"\\]|\\.)*)"', attrs)
        node |= {
            "element_index": int(m["n"]),
            "actions": actions[1].split(",") if actions else [],
            "enabled": "enabled=false" not in attrs,
        }
        if value:
            node["value"] = value[1].replace('\\"', '"')
        if re.search(r"(?:^|\s)(?:is_)?password", attrs):
            node["is_password"] = True
        if "selected=true" in attrs:
            node["selected"] = True
        if "web=true" in attrs:  # inside the page, not the browser's own frame
            node["in_web_content"] = True
        elements.append(node)
    return {"elements": elements, "observations": boxes, "elements_complete": True}


def rows(tree: str) -> dict[int, Row]:
    """The controls SPA makes of a printed tree."""
    nodes, _ = scene.carry_refs([], scene.read_nodes(parsed(tree), tree), 0)
    return scene.numbered(nodes)


def printed(nodes: list[dict[str, Any]]) -> tuple[dict[str, Any], str]:
    """(structured, text) of a window given as data in order; a node without ``element_index``
    is a container."""
    lines = []
    for n in nodes:
        number = f"[{n['element_index']}] " if "element_index" in n else ""
        name = f' "{n["label"]}"' if n.get("label") else ""
        value = f'value="{n["value"]}" ' if "value" in n else ""
        tail = f" [{value}id={n.get('id', 'x')} actions=[]]" if number else ""
        lines.append(f"{'  ' * n['depth']}- {number}{n['role']}{name}{tail}")
    return {
        "elements": [n for n in nodes if "element_index" in n],
        "observations": [n for n in nodes if "element_index" not in n],
    }, "\n".join(lines)
