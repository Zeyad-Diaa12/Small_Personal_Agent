"""Detect and strip raw tool-call protocol residue leaked into assistant text (ADR-0016)."""

from __future__ import annotations

import json
import re

# Markdown code fences (``` or ~~~) and inline code spans (`...`) are never touched.
_CODE_SPAN = re.compile(
    r"(?ms)^[ \t]*(`{3,}|~{3,})[^\n]*\n.*?^[ \t]*\1[ \t]*$"
    r"|(`+)(?!`)(?:(?!\2).)+?\2"
)

# XML-style tool-call protocol residue emitted by small models when tools are absent or confused.
_XML_MARKUP = re.compile(
    r"(?is)<tool_call\b[^>]*>.*?(?:</tool_call>|\Z)"
    r"|<function=[^>]+>.*?(?:</function>|\Z)"
)


def _split_code(text: str) -> list[tuple[bool, str]]:
    """Split ``text`` into ``(is_code, chunk)`` segments preserving Markdown code verbatim."""
    parts: list[tuple[bool, str]] = []
    pos = 0
    for match in _CODE_SPAN.finditer(text):
        start, end = match.span()
        if start > pos:
            parts.append((False, text[pos:start]))
        parts.append((True, text[start:end]))
        pos = end
    if pos < len(text):
        parts.append((False, text[pos:]))
    return parts


def _bare_json_spans(chunk: str) -> list[tuple[int, int]]:
    """Spans of standalone bare JSON objects with ``"name"`` and ``"arguments"`` keys."""
    spans: list[tuple[int, int]] = []
    decoder = json.JSONDecoder()
    i = 0
    n = len(chunk)
    while i < n:
        idx = chunk.find("{", i)
        if idx < 0:
            break
        # Must stand on its own (start of chunk or preceded only by whitespace on its line).
        line_start = chunk.rfind("\n", 0, idx) + 1
        if chunk[line_start:idx].strip():
            i = idx + 1
            continue
        try:
            obj, end = decoder.raw_decode(chunk, idx)
        except json.JSONDecodeError:
            i = idx + 1
            continue
        line_end = chunk.find("\n", end)
        tail = chunk[end:] if line_end < 0 else chunk[end:line_end]
        if (
            isinstance(obj, dict)
            and isinstance(obj.get("name"), str)
            and "arguments" in obj
            and not tail.strip()
        ):
            spans.append((line_start, end if line_end < 0 else line_end))
            i = end
        else:
            i = idx + 1
    return spans


def _strip_chunk(chunk: str) -> tuple[str, bool]:
    """Strip XML and bare-JSON tool-call residue from one non-code text chunk."""
    cleaned, xml_hits = _XML_MARKUP.subn("", chunk)
    spans = _bare_json_spans(cleaned)
    if not xml_hits and not spans:
        return chunk, False
    if spans:
        out: list[str] = []
        pos = 0
        for start, end in spans:
            if start > pos:
                out.append(cleaned[pos:start])
            pos = end
        if pos < len(cleaned):
            out.append(cleaned[pos:])
        cleaned = "".join(out)
    return cleaned, True


def has_tool_markup(text: str) -> bool:
    """Whether ``text`` contains tool-call protocol residue outside Markdown code spans."""
    if not text:
        return False
    for is_code, chunk in _split_code(text):
        if is_code:
            continue
        _, found = _strip_chunk(chunk)
        if found:
            return True
    return False


def strip_tool_markup(text: str) -> str:
    """Return ``text`` with tool-call protocol residue outside Markdown code spans removed."""
    if not text:
        return text
    out: list[str] = []
    changed = False
    for is_code, chunk in _split_code(text):
        if is_code:
            out.append(chunk)
            continue
        cleaned, found = _strip_chunk(chunk)
        out.append(cleaned)
        changed = changed or found
    if not changed:
        return text
    joined = "".join(out)
    # Collapse excess blank lines left behind where blocks were removed.
    joined = re.sub(r"\n{3,}", "\n\n", joined)
    return joined.strip()
