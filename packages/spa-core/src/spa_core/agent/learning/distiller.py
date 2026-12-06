"""Markdown-only skill drafting, targeted patching, and static validation (ADR-0048)."""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass

from spa_core.agent.learning.reflector import SkillActionProposal
from spa_core.shared.text import shield
from spa_core.storage.memory import MemoryRefused, check_text
from spa_core.storage.skills import (
    NAME,
    SCRIPT_TYPES,
    Skill,
    SkillError,
    SkillStore,
    check,
    new_skill_text,
    parse,
)

MAX_DRAFT_CHARS = 6000
_SCRIPT_REF = re.compile(r"(?i)\b[\w./-]+\.(?:py|ps1|js|bat|cmd|sh)\b")
_BACKTICK_TOOL = re.compile(r"`([a-z][a-z0-9_]{2,40})`")
# Words commonly backticked in Markdown that are not tool names.
_NON_TOOL_TOKENS = frozenset(
    {
        "skill",
        "json",
        "yaml",
        "true",
        "false",
        "null",
        "none",
        "utf",
        "path",
        "folder",
        "file",
        "query",
        "name",
        "text",
        "url",
        "auto",
        "manual",
        "pnpm",
        "npm",
        "git",
        "python",
        "node",
        "powershell",
    }
)


@dataclass(frozen=True)
class PreparedDraft:
    kind: str  # "new" or "patch"
    name: str
    description: str
    reason: str
    text: str
    diff: str
    warnings: tuple[str, ...]


def _slugify(raw: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (raw or "").lower()).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)
    return slug[:64]


def _check_markdown_only(text: str) -> None:
    """Reject script references/creations in auto-drafted skills (ADR-0048 §2)."""
    lowered = text.lower()
    if "run_skill_script" in lowered:
        raise SkillError("Auto-drafted skills must be Markdown-only and cannot reference scripts.")
    for ext in SCRIPT_TYPES:
        if "scripts/" in lowered and ext in lowered:
            raise SkillError("Auto-drafted skills cannot create or invoke script files.")


def _find_tool_warnings(body: str, known_tools: set[str]) -> list[str]:
    """Flag backticked tool-like names (containing ``_``) that do not exist in the registry."""
    if not known_tools:
        return []
    unknown: list[str] = []
    for token in dict.fromkeys(_BACKTICK_TOOL.findall(body)):
        if token in _NON_TOOL_TOKENS or token in known_tools:
            continue
        if "_" in token and not _SCRIPT_REF.fullmatch(token):
            unknown.append(token)
    if not unknown:
        return []
    listed = ", ".join(unknown[:5])
    return [f"Mentions tool name(s) not currently registered: {listed}"]


def validate_draft_text(
    text: str,
    *,
    existing_store: SkillStore,
    kind: str,
    known_tools: set[str],
) -> tuple[str, str, str, list[str]]:
    """Validate and tag-shield a proposed ``SKILL.md``; raises ``SkillError`` if unsafe."""
    if len(text) > MAX_DRAFT_CHARS:
        raise SkillError(f"Draft skill exceeds {MAX_DRAFT_CHARS} characters.")
    # Reject secrets across the whole SKILL.md (multiline allowed).
    try:
        check_text(text, MAX_DRAFT_CHARS, one_line=False)
    except MemoryRefused as exc:
        raise SkillError(str(exc)) from exc
    _check_markdown_only(text)

    safe_text = shield(text)
    meta, body = parse(safe_text)
    name, description = check(meta)
    if not body.strip():
        raise SkillError("Draft skill body cannot be empty.")

    existing = existing_store.get(name)
    if kind == "new" and existing is not None:
        raise SkillError(f"A skill named '{name}' already exists.")
    if kind == "patch" and existing is None:
        raise SkillError(f"Cannot patch unknown skill '{name}'.")

    warnings = _find_tool_warnings(body, known_tools)
    return name, description, safe_text, warnings


def _apply_targeted_patch(existing: Skill, proposal: SkillActionProposal) -> str:
    """Apply a minimal section patch to ``existing.text`` instead of rewriting from scratch."""
    original = existing.text.replace("\r\n", "\n")
    target = proposal.replace_target.strip()
    replacement = (proposal.replacement or proposal.body).strip()
    if not replacement:
        raise SkillError("Skill patch has no replacement text.")

    if target and target in original:
        return original.replace(target, replacement, 1)

    # Fallback: append a concise bullet under "## Edge cases and fixes".
    bullet = replacement if replacement.startswith(("-", "*")) else f"- {replacement}"
    heading = "## Edge cases and fixes"
    if heading in original:
        return f"{original.rstrip()}\n{bullet}\n"
    return f"{original.rstrip()}\n\n{heading}\n\n{bullet}\n"


def prepare_skill_draft(
    proposal: SkillActionProposal,
    *,
    store: SkillStore,
    known_tools: set[str],
) -> PreparedDraft:
    """Build and statically validate a new skill draft or targeted skill patch."""
    if proposal.op == "draft_new":
        slug = _slugify(proposal.name)
        if not NAME.fullmatch(slug):
            raise SkillError(f"Invalid skill slug: {proposal.name!r}")
        raw = new_skill_text(slug, proposal.description, proposal.body)
        name, desc, safe_text, warnings = validate_draft_text(
            raw, existing_store=store, kind="new", known_tools=known_tools
        )
        return PreparedDraft(
            kind="new",
            name=name,
            description=desc,
            reason=proposal.reason,
            text=safe_text,
            diff="",
            warnings=tuple(warnings),
        )

    if proposal.op == "patch_existing":
        existing = store.get(proposal.name)
        if existing is None:
            raise SkillError(f"Cannot patch unknown skill '{proposal.name}'.")
        patched = _apply_targeted_patch(existing, proposal)
        name, desc, safe_text, warnings = validate_draft_text(
            patched, existing_store=store, kind="patch", known_tools=known_tools
        )
        if safe_text.strip() == existing.text.replace("\r\n", "\n").strip():
            raise SkillError("Skill patch produced no changes.")
        diff_lines = list(
            difflib.unified_diff(
                existing.text.replace("\r\n", "\n").splitlines(),
                safe_text.splitlines(),
                fromfile=f"{name}/SKILL.md (current)",
                tofile=f"{name}/SKILL.md (proposed)",
                lineterm="",
            )
        )
        return PreparedDraft(
            kind="patch",
            name=name,
            description=desc,
            reason=proposal.reason,
            text=safe_text,
            diff="\n".join(diff_lines),
            warnings=tuple(warnings),
        )

    raise SkillError(f"Unsupported skill action: {proposal.op}")
