"""Built-in clipboard tools. Reading asks first: the clipboard often holds passwords or codes."""

from __future__ import annotations

import subprocess
import sys
from typing import Any

from spa_core.shared.intents import mentions_clipboard
from spa_core.tools.base import Tool, ToolFailed, object_schema, text_param, tool

MAX_CLIPBOARD_CHARS = 8_000
_PS = ["powershell", "-NoProfile", "-NonInteractive", "-Command"]
_UTF8 = "[Console]::InputEncoding = [Console]::OutputEncoding = [Text.Encoding]::UTF8; "


def _run(args: list[str], stdin: str | None = None, *, read: bool = False) -> str:
    try:
        done = subprocess.run(  # noqa: S603 - fixed commands, text passed on stdin
            args, input=stdin, capture_output=True, text=True, encoding="utf-8", timeout=15,
            creationflags=0x0800_0000 if sys.platform == "win32" else 0,
        )  # fmt: skip
    except subprocess.TimeoutExpired as exc:
        raise ToolFailed(
            f"Error: the clipboard is not available: {exc}",
            kind="EXTERNAL_RATE_OR_BLOCK",
            retry="read" if read else "no",
        ) from exc
    except OSError as exc:
        raise ToolFailed(
            f"Error: the clipboard is not available: {exc}", kind="ENVIRONMENT_MISSING"
        ) from exc
    if done.returncode != 0:
        raise ToolFailed(
            f"Error: the clipboard is not available: {done.stderr.strip()[:200]}",
            kind="PERMISSION_OR_LOCKED",
        )
    return done.stdout


def _read(a: dict[str, Any]) -> str:
    if sys.platform == "win32":
        text = _run([*_PS, _UTF8 + "Get-Clipboard -Raw"], read=True)
    elif sys.platform == "darwin":
        text = _run(["/usr/bin/pbpaste"], read=True)
    else:
        raise ToolFailed(
            "Error: the clipboard tools work on Windows and macOS for now.",
            kind="ENVIRONMENT_MISSING",
        )
    text = text.removesuffix("\r\n").removesuffix("\n")
    if not text:
        return "(the clipboard has no text)"
    if len(text) > MAX_CLIPBOARD_CHARS:
        return (
            text[:MAX_CLIPBOARD_CHARS]
            + f"\n... [first {MAX_CLIPBOARD_CHARS} of {len(text)} characters]"
        )
    return text


def _write(a: dict[str, Any]) -> str:
    text = str(a["text"])
    if sys.platform == "win32":
        _run([*_PS, _UTF8 + "Set-Clipboard -Value ([Console]::In.ReadToEnd())"], stdin=text)
    elif sys.platform == "darwin":
        _run(["/usr/bin/pbcopy"], stdin=text)
    else:
        raise ToolFailed(
            "Error: the clipboard tools work on Windows and macOS for now.",
            kind="ENVIRONMENT_MISSING",
        )
    return f"Copied {len(text)} characters to the clipboard."


def clipboard_tools() -> list[Tool]:
    return [
        tool(
            "clipboard_read",
            "Read the text on the clipboard.",
            object_schema([]),
            risk="sensitive",
            run=_read,
            side_effects=("clipboard",),
            companion_state="tool_use",
            untrusted=True,
            private=lambda a: True,
            # Sent when the user talks about the clipboard, found with find_tools otherwise.
            offered=mentions_clipboard,
            group="Clipboard",
        ),
        tool(
            "clipboard_write",
            "Put text on the clipboard, ready for the user to paste.",
            object_schema(["text"], text=text_param("The text to copy.")),
            risk="reversible",
            run=_write,
            side_effects=("clipboard",),
            companion_state="tool_use",
            offered=mentions_clipboard,
            group="Clipboard",
        ),
    ]
