"""Schema slimming, argument preparation, image decoding, and output clipping for cua-driver."""

from __future__ import annotations

import base64
import copy
import re
from typing import Any

from spa_model import Image

from spa_core.integrations.cua.constants import (
    ARG_DOCS,
    MAX_ARG_DOC,
    MAX_DEPTH,
    MAX_ELEMENTS,
    MAX_FALLBACK_DOC,
    MAX_IMAGE_SIDE,
    MAX_RESULT_CHARS,
    STEP_KEYS,
    STEP_TOOLS,
)
from spa_core.integrations.cua_tools import ELEMENT_TOOLS, HIDDEN_ARGS, Offer
from spa_core.tools.base import ToolFailed

_WINDOW_LINE = re.compile(r'^- (?P<exe>.+?) \(pid \d+\) "(?P<title>.*)" \[window_id: \d+\]')


def as_int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def unknown_offer(description: str) -> Offer:
    """A tool SPA has no entry for (a newer driver): deferred, risk unknown, its own words."""
    first = re.split(r"(?<=[.!?])\s", description.strip(), maxsplit=1)[0][:MAX_FALLBACK_DOC]
    return Offer("unknown", first or "A cua-driver tool.", "other")


def model_args(remote: str, offer: Offer, driver_props: set[str]) -> tuple[str, ...]:
    """The arguments the model sees, with those only SPA knows: ``element_index``, ``label``
    and ``display``."""
    wanted = offer.args if offer.args is not None else tuple(sorted(driver_props - HIDDEN_ARGS))
    present = driver_props | ({"element_index", "label"} if remote in ELEMENT_TOOLS else set())
    if remote == "get_desktop_state":
        present = present | {"display"}
    return tuple(a for a in wanted if a in present)


def step_actions(args: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """Extract ``(tool, step_args)`` pairs from ``run_steps`` across all three driver formats."""
    found: list[tuple[str, dict[str, Any]]] = []
    for step in args.get("steps") or []:
        if not isinstance(step, dict):
            found.append(("?", {}))
            continue
        if "tool" in step:
            inner = step.get("args")
            found.append((str(step["tool"]), inner if isinstance(inner, dict) else step))
            continue
        actions = [k for k in step if k not in STEP_KEYS]
        inner = step.get(actions[0]) if len(actions) == 1 else None
        found.append(("+".join(actions), inner if isinstance(inner, dict) else {}))
    return found


def decode_images(raw: Any) -> tuple[Image, ...]:
    """Decode base64 PNG/JPEG/WEBP images from an MCP result; drop everything else."""
    out = []
    for item in raw if isinstance(raw, list) else []:
        mime = str(item.get("mime") or "") if isinstance(item, dict) else ""
        if mime in ("image/png", "image/jpeg", "image/webp"):
            try:
                out.append(Image(mime, base64.b64decode(item.get("data") or "", validate=True)))
            except (ValueError, TypeError):
                continue
    return tuple(out)


def windows_named(name: str, listing: str) -> str | None:
    """Match windows by title/exe when an app-filtered ``list_windows`` found nothing."""
    wanted = name.strip().lower().removesuffix(".exe")
    hits = []
    for line in listing.splitlines():
        m = _WINDOW_LINE.match(line.strip())
        if not m or not wanted:
            continue
        exe, title = m["exe"].lower(), m["title"].lower()
        if wanted in exe or wanted in title or (len(title) > 2 and title in wanted):
            hits.append(line)
    if not hits:
        return None
    return (
        f"No app is named '{name}', but these windows match it by title (some apps show their "
        "window under another program):\n" + "\n".join(hits)
    )


def prepare(
    remote: str, args: dict[str, Any], offer: Offer, driver_props: set[str], look: bool = False
) -> dict[str, Any]:
    """Sanitize arguments sent to cua-driver: offered args only, bounded trees, guarded vision."""
    allowed = set(model_args(remote, offer, driver_props))
    args = {k: v for k, v in args.items() if k in allowed}
    if remote == "get_window_state":
        shot = look and args.get("include_screenshot") is True
        if shot and "max_image_dimension" in driver_props:
            args["max_image_dimension"] = MAX_IMAGE_SIDE
        args |= {
            "include_screenshot": shot,
            "include_accessibility_tree": True,
            "max_elements": MAX_ELEMENTS,
            "max_depth": MAX_DEPTH,
        }
        if "tree_format" in driver_props:
            args["tree_format"] = "both"
    if remote == "get_desktop_state" and "max_image_dimension" in driver_props:
        side = as_int(args.get("max_image_dimension")) or MAX_IMAGE_SIDE
        args["max_image_dimension"] = max(256, min(side, MAX_IMAGE_SIDE))
    if remote == "run_steps":
        args["steps"] = copy.deepcopy(args.get("steps") or [])
        for tool, target in step_actions(args):
            if tool and tool not in STEP_TOOLS:
                raise ToolFailed(
                    f"run_steps cannot run {tool!r}; steps may only use "
                    + ", ".join(sorted(STEP_TOOLS))
                    + ". Call other tools directly.",
                    kind="INVALID_ARGS",
                )
            for key in [k for k in target if k in HIDDEN_ARGS and k != "element_token"]:
                del target[key]
            if tool in ("get_window_state", "zoom"):
                target["include_screenshot"] = False
        observe = args.get("observe")
        if isinstance(observe, dict):
            args["observe"] = {k: v for k, v in observe.items() if k not in HIDDEN_ARGS}
            args["observe"]["include_screenshot"] = False
    return args


def _first_sentence(text: str) -> str:
    return re.split(r"(?<=[.!?])\s", text.strip(), maxsplit=1)[0][:MAX_ARG_DOC]


def _strip_docs(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _strip_docs(v) for k, v in value.items() if k not in ("description", "format")}
    if isinstance(value, list):
        return [_strip_docs(v) for v in value]
    return value


def slim_schema(schema: dict[str, Any], allowed: tuple[str, ...]) -> dict[str, Any]:
    """Input schema trimmed to ``allowed`` arguments with concise one-line descriptions."""
    props: dict[str, Any] = {}
    for name in allowed:
        prop = (schema.get("properties") or {}).get(name)
        if prop is None:
            continue
        doc = ARG_DOCS.get(name) or _first_sentence(str(prop.get("description", "")))
        props[name] = _strip_docs(prop) | ({"description": doc} if doc else {})
    required = [r for r in schema.get("required") or [] if r in props]
    return {"type": "object", "properties": props, "required": required}


def clip(text: str, limit: int = MAX_RESULT_CHARS) -> str:
    """Cut long cua-driver responses to fit the small-model context budget."""
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [{len(text) - limit} characters cut]"
