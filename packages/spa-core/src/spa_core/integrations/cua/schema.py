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
    MAX_VALUE_CHARS,
    MAX_WINDOW_READ_CHARS,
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
    """The arguments the model sees, with ``element_index`` and ``label`` exposed."""
    wanted = offer.args if offer.args is not None else tuple(sorted(driver_props - HIDDEN_ARGS))
    present = driver_props | ({"element_index", "label"} if remote in ELEMENT_TOOLS else set())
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
            "max_elements": min(int(args.get("max_elements") or MAX_ELEMENTS), MAX_ELEMENTS),
            "max_depth": MAX_DEPTH,
        }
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
                    + ". Call other tools directly."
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


_ELEMENT_TOKEN_HEADER = re.compile(r"^\s*element_token for row \[N\]")
_NUMBERED_ROW = re.compile(
    r"^(?P<indent>\s*)-\s+\[(?P<n>\d+)\]\s+(?P<role>\S+)"
    r'(?:\s+"(?P<name>(?:[^"\\]|\\.)*)")?(?:\s+\[(?P<attrs>.*)\])?\s*$'
)
_DOC_ROW = re.compile(r"^(?P<indent>\s*)-\s+(?:\[\d+\]\s+)?Document(?:\s|$)")
_ATTR_ID = re.compile(r"(?:^|\s)id=[^\s\]]+")
_ATTR_ACTIONS = re.compile(r"(?:^|\s)actions=\[(?P<a>[^\]]*)\]")
_ATTR_VALUE = re.compile(r'value="(?P<v>(?:[^"\\]|\\.)*)"')
_ROW_INDEX = re.compile(r"^\s*-\s+\[(?P<n>\d+)\]")


def _join_multiline_rows(lines: list[str]) -> list[str]:
    """Rejoin control names that span multiple lines (e.g. a tooltip embedded in a title)."""
    out: list[str] = []
    for line in lines:
        if (
            out
            and not line.lstrip().startswith("-")
            and out[-1].lstrip().startswith("- [")
            and out[-1].count('"') % 2 == 1
        ):
            # Unclosed quote on the previous numbered row: join with a space.
            out[-1] = out[-1] + " " + line.strip()
            continue
        out.append(line)
    return out


def _compact_attrs(attrs: str, *, has_name: bool) -> str:
    """Drop ``id=`` on named rows and ``actions=[invoke]``; shorten other actions and ``value=``."""
    cleaned = _ATTR_VALUE.sub(
        lambda m: (
            f'value="{m.group("v")[:MAX_VALUE_CHARS]}…"'
            if len(m.group("v")) > MAX_VALUE_CHARS
            else m.group(0)
        ),
        attrs,
    )
    if has_name:
        cleaned = _ATTR_ID.sub("", cleaned)

    def shorten_actions(m: re.Match[str]) -> str:
        acts = [a.strip() for a in m.group("a").split(",") if a.strip() and a.strip() != "invoke"]
        return (" " + " ".join(acts)) if acts else ""

    cleaned = _ATTR_ACTIONS.sub(shorten_actions, cleaned)
    return " ".join(cleaned.split())


def _compact_row(line: str, *, names_only: bool = False) -> str:
    m = _NUMBERED_ROW.match(line)
    if not m:
        return "" if names_only else line
    indent, n, role, name, attrs = (
        m.group("indent"),
        m.group("n"),
        m.group("role"),
        m.group("name"),
        m.group("attrs") or "",
    )
    if names_only:
        if name:
            return f'- [{n}] {role} "{name}"'
        ident = _ATTR_ID.search(attrs)
        return f"- [{n}] {role} [{ident.group(0).strip()}]" if ident else f"- [{n}] {role}"
    compact = _compact_attrs(attrs, has_name=bool(name)) if attrs else ""
    head = f"{indent}- [{n}] {role}" + (f' "{name}"' if name is not None else "")
    return f"{head} [{compact}]" if compact else head


def _indices_in(lines: list[str]) -> set[int]:
    out: set[int] = set()
    for line in lines:
        m = _ROW_INDEX.match(line)
        if m:
            out.add(int(m.group("n")))
    return out


def _cut_at_row_boundary(lines: list[str], limit: int) -> list[str]:
    """Keep as many complete lines as fit within ``limit`` characters."""
    kept: list[str] = []
    size = 0
    for line in lines:
        extra = len(line) + (1 if kept else 0)
        if kept and size + extra > limit:
            break
        kept.append(line)
        size += extra
    return kept


def compact_window_read(
    text: str, total_rows: int, *, shot: bool = False
) -> tuple[str, frozenset[int]]:
    """Compact a ``get_window_state`` read for small models (ADR-0035 note, 2026-12-11).

    Drops ``element_token`` header and redundant row noise, puts a ``Document`` subtree before
    the window frame, and applies one cut policy:
    - text-only reads return up to ``MAX_WINDOW_READ_CHARS`` (32k) with a header when over 6k
      so the controller's ``read_more`` store keeps the rest;
    - reads carrying a screenshot are cut here at a row boundary at ``MAX_RESULT_CHARS`` (6k).

    Returns ``(formatted_text, indices_past_first_6k)``.
    """
    raw_lines = _join_multiline_rows(text.splitlines())
    meta: list[str] = []
    tree_start = len(raw_lines)
    for idx, line in enumerate(raw_lines):
        if line.lstrip().startswith("- "):
            tree_start = idx
            break
        if _ELEMENT_TOKEN_HEADER.match(line):
            continue
        meta.append(line)
    while meta and not meta[-1].strip():
        meta.pop()
    tree_lines = raw_lines[tree_start:]

    doc_idx = next((i for i, ln in enumerate(tree_lines) if _DOC_ROW.match(ln)), None)
    if doc_idx is not None:
        doc_match = _DOC_ROW.match(tree_lines[doc_idx])
        doc_indent = len(doc_match.group("indent")) if doc_match else 0
        end = doc_idx + 1
        while end < len(tree_lines):
            ln = tree_lines[end]
            if ln.strip() and (len(ln) - len(ln.lstrip(" "))) <= doc_indent:
                break
            end += 1
        doc_raw = tree_lines[doc_idx:end]
        frame_raw = tree_lines[:doc_idx] + tree_lines[end:]
        doc_dedented = [
            ln[doc_indent:] if ln.startswith(" " * doc_indent) else ln.lstrip(" ") for ln in doc_raw
        ]
        doc_out = [_compact_row(ln, names_only=False) for ln in doc_dedented]
        frame_out = [c for ln in frame_raw if (c := _compact_row(ln, names_only=True))]
        body = doc_out + (["", "Window frame:", *frame_out] if frame_out else [])
    else:
        body = [_compact_row(ln, names_only=False) for ln in tree_lines]

    assembled = [*meta, "", *body] if meta and body else (meta or body)
    all_indices = _indices_in(assembled)
    joined = "\n".join(assembled)

    if shot and len(joined) > MAX_RESULT_CHARS:
        kept = _cut_at_row_boundary(assembled, MAX_RESULT_CHARS)
        shown_indices = _indices_in(kept)
        note = (
            f"Showing {len(shown_indices)} of {total_rows} controls. "
            'Find one by name with get_window_state query: "<words>".'
        )
        return "\n".join(kept) + "\n" + note, frozenset(all_indices - shown_indices)

    if not shot and len(joined) > MAX_RESULT_CHARS:
        head_note = (
            f"This window has {total_rows} controls. Find one by name with "
            'get_window_state query: "<words>", or read on with read_more.'
        )
        with_head = [head_note, *assembled]
        first_chunk = _cut_at_row_boundary(with_head, MAX_RESULT_CHARS)
        past_cut = frozenset(all_indices - _indices_in(first_chunk))
        return clip("\n".join(with_head), MAX_WINDOW_READ_CHARS), past_cut

    return joined, frozenset()


def clip(text: str, limit: int = MAX_RESULT_CHARS) -> str:
    """Cut long cua-driver responses to fit the small-model context budget."""
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [{len(text) - limit} characters cut]"
