"""Skill tools (ADR-0032): load a skill the user installed, read its files, run its scripts.

They are offered only while at least one skill is turned on. ``use_skill`` returns the skill
inside a ``<skill>`` block, the one place the model follows text from a tool as the user's
own instructions; ``shield`` keeps every other tool result from faking such a block. No tool
can create, change or delete a skill: only the user can, in Settings.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from collections.abc import Callable
from typing import Any

from spa_core.shared.text import shield as shield
from spa_core.storage.skills import SCRIPT_TYPES, SkillError, SkillStore
from spa_core.tools.base import Tool, ToolFailed, object_schema, text_param, tool

BODY_CAP = 12_000  # characters of a skill's instructions use_skill returns at once
SCRIPT_TIMEOUT_S = 120
SCRIPT_OUTPUT = 8000
MAX_ARGS = 20
# SPA's own tools that a skill's ``allowed-tools`` can never take away (ADR-0079).
HELPERS = frozenset({"ask_user", "read_more", "use_skill", "read_skill_file", "find_tools"})
# Names other agents give their tools, and what SPA calls the same.
TOOL_NAMES: dict[str, tuple[str, ...]] = {
    "Read": ("read_file",),
    "Write": ("write_file", "create_folder"),
    "Edit": ("read_file", "write_file", "append_to_file"),
    "Glob": ("search_files", "list_files"),
    "Grep": ("search_files", "read_file"),
    "Bash": ("run_command", "run_skill_script"),
    "WebFetch": ("fetch_url",),
    "WebSearch": ("web_search",),
}


def translate_tools(listed: list[str], known: set[str]) -> tuple[set[str], list[str]]:
    """The SPA tools a skill's ``allowed-tools`` names, and the names SPA does not have."""
    allowed: set[str] = set()
    unknown: list[str] = []
    for name in listed:
        if name in TOOL_NAMES:
            allowed.update(TOOL_NAMES[name])
        elif name in known or name in HELPERS:
            allowed.add(name)
        else:
            unknown.append(name)
    return allowed, unknown


def skill_block(name: str, body: str) -> str:
    return f'<skill name="{name}">\n{shield(body)}\n</skill>'


def _enabled(store: SkillStore, enabled: Callable[[], list[str]], name: str) -> None:
    if name not in enabled() or store.get(name) is None:
        on = ", ".join(enabled()) or "none"
        raise ToolFailed(
            f"Error: no skill named '{name[:70]}' is turned on. Turned on: {on}.", kind="NOT_FOUND"
        )


def _use(store: SkillStore, enabled: Callable[[], list[str]]) -> Callable[[dict[str, Any]], str]:
    def run(a: dict[str, Any]) -> str:
        name = str(a["name"])
        _enabled(store, enabled, name)
        skill = store.get(name)
        if skill is None:
            raise ToolFailed(f"Error: no skill named '{name[:70]}'.", kind="NOT_FOUND")
        body = skill.body[:BODY_CAP]
        out = [skill_block(name, body)]
        if len(skill.body) > BODY_CAP:
            start = skill.text.find(skill.body)
            out.append(
                f'[The instructions go on: read_skill_file with name "{name}", path "SKILL.md" '
                f"and offset {max(start, 0) + BODY_CAP}.]"
            )
        if skill.files:
            listed = ", ".join(skill.files[:40]) + (" …" if len(skill.files) > 40 else "")
            out.append(f"Files in this skill (read_skill_file reads them): {listed}")
        if skill.scripts:
            out.append("Its scripts run with run_skill_script; the user approves each run.")
        return "\n".join(out)

    return run


def _read(store: SkillStore, enabled: Callable[[], list[str]]) -> Callable[[dict[str, Any]], str]:
    def run(a: dict[str, Any]) -> str:
        name, path = str(a["name"]), str(a["path"])
        _enabled(store, enabled, name)
        try:
            text, nxt, total = store.read_file(name, path, int(a.get("offset") or 0))
        except SkillError as exc:
            raise ToolFailed(f"Error: {exc}.") from exc
        more = f"\n[{total} characters in all; next part: offset {nxt}.]" if nxt >= 0 else ""
        return shield(text) + more

    return run


def _program(ext: str) -> list[str]:
    if ext == ".py":
        exe = shutil.which("python") or shutil.which("py")
        if exe is None and getattr(sys, "frozen", False):
            raise ToolFailed(
                "Error: install Python to run a Python skill script.", kind="ENVIRONMENT_MISSING"
            )
        return [exe or sys.executable]
    if ext == ".ps1":
        exe = shutil.which("powershell") or shutil.which("pwsh")
        if exe is None:
            raise ToolFailed(
                "Error: PowerShell is not available on this computer.", kind="ENVIRONMENT_MISSING"
            )
        return [exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File"]
    exe = shutil.which("node")
    if exe is None:
        raise ToolFailed(
            "Error: Node.js (node) is not installed or not on PATH.", kind="ENVIRONMENT_MISSING"
        )
    return [exe]


def _script(store: SkillStore, enabled: Callable[[], list[str]]) -> Callable[[dict[str, Any]], str]:
    def run(a: dict[str, Any]) -> str:
        name, script = str(a["name"]), str(a["script"])
        _enabled(store, enabled, name)
        try:
            path = store.resolve(name, script)
        except SkillError as exc:
            raise ToolFailed(f"Error: {exc}.") from exc
        ext = path.suffix.lower()
        if ext not in SCRIPT_TYPES:
            raise ToolFailed(
                "Error: skills may run .py, .ps1 and .js scripts only.", kind="INVALID_ARGS"
            )
        args = [str(x)[:1000] for x in (a.get("args") or [])][:MAX_ARGS]
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        try:
            proc = subprocess.run(  # noqa: S603 - the user approves every run
                [*_program(ext), str(path), *args], cwd=store.folder_of(name),
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                stdin=subprocess.DEVNULL, timeout=SCRIPT_TIMEOUT_S, creationflags=flags,
            )  # fmt: skip
        except subprocess.TimeoutExpired:
            raise ToolFailed(
                f"The script was stopped after {SCRIPT_TIMEOUT_S} seconds.",
                kind="EXTERNAL_RATE_OR_BLOCK",
            ) from None
        except OSError as exc:
            raise ToolFailed(
                f"Error: could not start the script: {exc}",
                kind="PERMISSION_OR_LOCKED"
                if isinstance(exc, PermissionError)
                else "ENVIRONMENT_MISSING",
            ) from exc
        out = (proc.stdout + ("\n" + proc.stderr if proc.stderr.strip() else "")).strip()
        if len(out) > SCRIPT_OUTPUT:
            out = out[:SCRIPT_OUTPUT] + f"\n[… {len(out) - SCRIPT_OUTPUT} more characters]"
        status = "finished" if proc.returncode == 0 else f"failed with exit code {proc.returncode}"
        said = f"The script {status}.\n{shield(out) or '(no output)'}"
        if proc.returncode != 0:  # a failed step, so the skill's quality numbers see it
            raise ToolFailed(said)
        return said

    return run


def skill_tools(store: SkillStore, enabled: Callable[[], list[str]]) -> list[Tool]:
    """The skill tools; the app offers them only while a skill is turned on."""
    name = text_param("The skill's name, from the list of skills.")
    return [
        tool(
            "use_skill",
            "Load a skill the user installed: its instructions, to follow for this task.",
            object_schema(["name"], name=name),
            risk="read_only",
            run=_use(store, enabled),
            source="skills",
            companion_state="searching",
        ),
        tool(
            "read_skill_file",
            "Read a file of a skill, such as a reference it points to, part by part.",
            object_schema(
                ["name", "path"],
                name=name,
                path=text_param("The file's path inside the skill, e.g. reference/api.md."),
                offset={"type": "integer", "minimum": 0, "description": "Where to start."},
            ),
            risk="read_only",
            run=_read(store, enabled),
            source="skills",
            companion_state="searching",
        ),
        tool(
            "run_skill_script",
            f"Run a script that a skill provides ({', '.join(SCRIPT_TYPES)}) in the skill's "
            f"folder, with arguments; the user approves every run. Output is cut at "
            f"{SCRIPT_OUTPUT} characters.",
            object_schema(
                ["name", "script"],
                name=name,
                script=text_param("The script's path inside the skill, e.g. scripts/fill.py."),
                args={
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": MAX_ARGS,
                    "description": "Arguments for the script.",
                },
            ),
            risk="destructive",
            run=_script(store, enabled),
            always_ask=True,
            executes=lambda a: True,
            side_effects=("system",),
            source="skills",
            untrusted=True,  # its output can carry text from anywhere
            private=lambda a: True,  # and the user's own data
        ),
    ]
