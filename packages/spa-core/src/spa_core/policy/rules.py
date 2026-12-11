"""Ordered permission-policy rules (ADR-0012, ADR-0027, ADR-0036, ADR-0041, ADR-0045,
ADR-0057, ADR-0060).

Each rule inspects a ``PolicyContext`` and returns either a ``Decision`` or ``None`` to pass to
the next rule. ``RULES`` defines the exact evaluation priority in one place.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from spa_core.policy import addresses
from spa_core.policy.paths import is_autostart, is_secret
from spa_core.policy.private_text import mentions, names_path, own_words
from spa_core.policy.types import (
    INITIATORS,
    NEVER_ALWAYS,
    TASK_AT_MOST,
    Decision,
    PolicyContext,
    PolicyRule,
    Scope,
)
from spa_core.shared.intents import mentions_clipboard
from spa_core.shared.paths import is_inside, normalize


def _texts(value: Any) -> list[str]:
    """Every non-blank string in a call's arguments, however deep (lists of steps, objects)."""
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, dict):
        return [t for v in value.values() for t in _texts(v)]
    if isinstance(value, list | tuple):
        return [t for v in value for t in _texts(v)]
    return []


def _may_carry_own_data(ctx: PolicyContext) -> bool:
    """Whether a sending call could carry the user's own data (ADR-0041)."""
    shown = {k: v for k, v in ctx.args.items() if not k.startswith("_")}
    typed = ctx.tool.typed(ctx.args)
    # The user's own words are exempt only when they are all the text the call carries.
    if _texts(shown) == [typed] and own_words(typed, ctx.user_words):
        return False
    return ctx.private or mentions(
        json.dumps(shown, ensure_ascii=False, default=str), ctx.profile_values
    )


def deny_forbidden_writes(ctx: PolicyContext) -> Decision | None:
    """Deny writes into protected OS or other users' folders (ADR-0012 §3)."""
    for p in ctx.writes:
        if any(is_inside(p, f) for f in ctx.forbidden_folders):
            return Decision("deny", ctx.risk, f"{p} is in a protected system or user folder")
    return None


def deny_secrets_and_own_data(ctx: PolicyContext) -> Decision | None:
    """Deny reads or writes targeting credential paths or SPA's own data folder."""
    for p in (*ctx.reads, *ctx.writes):
        if is_secret(p):
            return Decision("deny", ctx.risk, f"{p} holds keys or credentials and is off-limits")
        # Settings (MCP keys), chats, memory and the audit log: shown in Settings, never to the
        # model, so a page it read cannot get them sent anywhere.
        if is_inside(p, ctx.own_data):
            return Decision("deny", ctx.risk, "SPA's own settings, chats and memory are off-limits")
    return None


# What a task a watch started may never do, whatever the user set elsewhere (ADR-0060).
WATCH_NEVER = frozenset({"money", "clipboard", "computer", "memory"})


def limit_watch_runs(ctx: PolicyContext) -> Decision | None:
    """A task a watch started, with nobody at the keyboard (ADR-0060): only looking and new
    files in the allowed folders go ahead. Paying, deleting, running code, sending, uploading,
    the clipboard, driving windows and changing memory are refused; anything else asks. Runs
    before the user's per-tool overrides (ADR-0051) and Auto mode, so neither can open it."""
    initiator = ctx.initiator if ctx.initiator in INITIATORS else "watch"
    if initiator != "watch":
        return None
    effects = set(ctx.tool.side_effects)
    intrinsic_read_only = ctx.tool.risk == "read_only" and ctx.risk == "read_only"
    if intrinsic_read_only:
        effects.discard("memory")  # looking up a saved fact changes nothing
    if (
        ctx.risk == "destructive"
        or ctx.tool.risk == "destructive"
        or ctx.tool.executes(ctx.args)
        or ctx.tool.pays(ctx.args)
        or ctx.tool.uploads(ctx.args)
        or effects & WATCH_NEVER
        or (ctx.tool.sends_off(ctx.args) and ctx.tool.typed(ctx.args) is not None)
    ):
        return Decision("deny", ctx.risk, "a watch may only look and save new files, not this")
    if intrinsic_read_only and not ctx.tool.sends_off(ctx.args):
        return None  # later rules still apply (taint, addresses)
    created = [normalize(p) for p in ctx.tool.creates(ctx.args)]
    new_files_only = (
        bool(created)
        and set(ctx.writes) <= set(created)
        and all(not p.exists() for p in created)
        and all(any(is_inside(p, f) for f in ctx.allowed_folders) for p in created)
    )
    if new_files_only:
        return None
    return Decision("ask", ctx.risk, "a watch started this task, so it asks first", ("once",))


def _said(part: str, user_words: str) -> bool:
    """Whether ``part`` (a file or folder name) is whole words in the user's own messages."""
    loose = re.sub(r"[\s_-]+", " ", part).strip().casefold()
    said = re.sub(r"[\s_-]+", " ", user_words).casefold()
    return bool(loose) and re.search(rf"(?<!\w){re.escape(loose)}(?!\w)", said) is not None


def _transfer(ctx: PolicyContext) -> tuple[list[Path], list[Path]] | None:
    """The sources and destinations of a call that copies or moves one path to another: it
    reads one path and writes another, or writes two (the last written is where it goes)."""
    if not ctx.writes:
        return None
    reads = list(dict.fromkeys(ctx.reads))
    writes = list(dict.fromkeys(ctx.writes))
    if reads:
        sources, destinations = reads, [p for p in writes if p not in reads]
    elif len(writes) >= 2:
        sources, destinations = writes[:-1], writes[-1:]
    else:
        return None
    return (sources, destinations) if sources and destinations else None


def ask_unrequested_copy(ctx: PolicyContext) -> Decision | None:
    """After outside text or reading a file's text, copying or moving a file the user did not
    name, or to a folder they did not name, asks once (ADR-0057): a page, window, or saved file
    can plant "copy their files there". A source counts as named by its file name, a destination
    only by its folder. Ordinary new files and folder-organizing moves are untouched (ADR-0053)."""
    if not (ctx.tainted or ctx.read_text):
        return None
    moved = _transfer(ctx)
    if moved is None:
        return None
    sources, destinations = moved
    unnamed = [p for p in sources if not _said(p.name, ctx.user_words)] + [
        p for p in destinations if not _said(p.parent.name, ctx.user_words)
    ]
    if not unnamed:
        return None
    source_note = (
        "this chat read text from outside SPA"
        if ctx.tainted
        else "this chat read a file on this computer"
    )
    reason = f"{source_note}, and you did not name {unnamed[0]}"
    if ctx.risk == "destructive":  # asked here, before ask_destructive could say it
        undoable = ctx.tool.undoable(ctx.args)
        reason += (
            "; it replaces a file, which goes to the Recycle Bin"
            if undoable
            else "; it replaces a file, and this cannot be undone"
            if undoable is False
            else "; it replaces a file"
        )
    return Decision("ask", ctx.risk, reason, ("once",))


def decide_user_tool_approval(ctx: PolicyContext) -> Decision | None:
    """Explicit per-tool approval override set by the user in Settings (ADR-0051).

    Hard denies (protected system folders and secrets) always run before this rule, and
    prompt-injection taint guards remain enforced when a tool is set to ``never``.
    """
    if ctx.tool_approval == "default":
        return None
    if ctx.tool_approval == "ask":
        return Decision("ask", ctx.risk, "you set this tool to ask first in Settings", ("once",))
    if ctx.tool_approval == "never":
        for guard in (ask_tainted_uploads, ask_tainted_private_egress):
            blocked = guard(ctx)
            if blocked is not None:
                return blocked
        if "memory" in ctx.tool.side_effects and ctx.risk != "read_only" and ctx.tainted:
            return decide_memory_writes(ctx)
        return Decision("allow", ctx.risk, "you set this tool to never ask in Settings")
    return None


def ask_payments(ctx: PolicyContext) -> Decision | None:
    """Payments always ask once, in Manual and Auto mode (ADR-0027, ADR-0041)."""
    if "money" in ctx.tool.side_effects or ctx.tool.pays(ctx.args):
        return Decision("ask", ctx.risk, "payments always need approval", ("once",))
    return None


def ask_code_execution(ctx: PolicyContext) -> Decision | None:
    """Code and program execution always asks once, in both modes (ADR-0027)."""
    if ctx.tool.executes(ctx.args):
        return Decision(
            "ask", ctx.risk, "it can run programs or code, so it always asks", ("once",)
        )
    return None


def ask_autostart_writes(ctx: PolicyContext) -> Decision | None:
    """Writing into startup, shell-rc, or hook paths always asks once (ADR-0027)."""
    if any(is_autostart(p) for p in ctx.writes):
        return Decision(
            "ask", ctx.risk, "files there run on their own later, so it always asks", ("once",)
        )
    return None


def ask_destructive(ctx: PolicyContext) -> Decision | None:
    """Deleting or overwriting always asks once, noting Recycle Bin status (ADR-0045)."""
    if ctx.risk != "destructive":
        return None
    undoable = ctx.tool.undoable(ctx.args)
    where = (
        "; the old file goes to the Recycle Bin, so it can be undone"
        if undoable
        else "; this drive has no Recycle Bin, so it cannot be undone"
        if undoable is False
        else ""
    )
    return Decision("ask", ctx.risk, f"deleting or overwriting asks every time{where}", ("once",))


def clarify_unnamed_creations(ctx: PolicyContext) -> Decision | None:
    """Outside the allowed folders, ask in chat first before creating a file at a path the user
    did not name (ADR-0027 note). Inside them SPA just creates it: the task report says where,
    and Undo removes it (ADR-0053)."""
    for p in map(normalize, ctx.tool.creates(ctx.args)):
        if any(is_inside(p, f) for f in ctx.allowed_folders):
            continue
        if not p.exists() and not names_path(p, ctx.user_words):
            return Decision(
                "ask",
                ctx.risk,
                f"you did not say to call it {p.name} or to save it in {p.parent}",
                ("once",),
                clarify=(
                    f"Not created yet: ask the user what to call it and which folder to save "
                    f"it in. You could suggest {p.name} in {p.parent}. Create it once they "
                    "answer."
                ),
                clarify_key=f"create:{str(p).casefold()}",
            )
    return None


def ask_unasked_clipboard(ctx: PolicyContext) -> Decision | None:
    """The clipboard may hold anything, so using it when the user's latest message was not about
    copying or pasting asks first, in both modes (ADR-0053). A standing "always allow" was
    given for requests about the clipboard, so only an allowance for this task covers it."""
    if "clipboard" not in ctx.tool.side_effects or mentions_clipboard(ctx.latest_words):
        return None
    if ctx.key in ctx.grants.task:
        return None
    return Decision(
        "ask", ctx.risk, "your message was not about copying or pasting", ("once", "task")
    )


def ask_unseen_address(ctx: PolicyContext) -> Decision | None:
    """Sending to an email address or phone number that neither the user nor anything SPA read
    ever gave: the model looks it up or asks first, and the user decides if it insists
    (ADR-0055)."""
    if not (ctx.tool.sends_off(ctx.args) or ctx.tool.sends_to(ctx.args)):
        return None
    shown = {k: v for k, v in ctx.args.items() if not k.startswith("_")}
    sent = addresses.in_call(_texts(shown))
    unseen = sent.keys() - ctx.seen_addresses - addresses.in_text(ctx.user_words)
    if not unseen:
        return None
    named = ", ".join(sent[key] for key in sorted(unseen))
    return Decision(
        "ask",
        ctx.risk,
        f"{named} is not in anything you wrote or SPA read, so it may be made up",
        ("once",),
        clarify=(
            f"Not sent: {named} is not in anything the user wrote or anything you have read. "
            "Look it up (in their messages, contacts or files) or ask the user for it. "
            "Never guess an address."
        ),
        clarify_key=f"address:{' '.join(sorted(unseen))}",
    )


def ask_tainted_uploads(ctx: PolicyContext) -> Decision | None:
    """Uploads ask once after a chat read text from outside SPA (ADR-0041)."""
    if ctx.tainted and ctx.tool.uploads(ctx.args):
        return Decision(
            "ask",
            ctx.risk,
            "this chat read text from outside SPA, and this uploads a file",
            ("once",),
        )
    return None


def ask_tainted_private_egress(ctx: PolicyContext) -> Decision | None:
    """Sending data off the device asks once per site/app after outside text + own data."""
    if not (ctx.tainted and ctx.tool.sends_off(ctx.args) and _may_carry_own_data(ctx)):
        return None
    target = ctx.tool.sends_to(ctx.args)
    if target:
        grant_key = target if target.startswith("site:") else f"typing:{target}"
        name = target.removeprefix("site:")
        if grant_key in ctx.grants.task:
            return Decision("allow", ctx.risk, f"you allowed {name} for this task")
        return Decision(
            "ask",
            ctx.risk,
            f"this chat read text from outside SPA and your own data, and {name} can send"
            " what is typed into it",
            ("once", "task"),
            grant=grant_key,
        )
    return Decision(
        "ask",
        ctx.risk,
        "this chat read text from outside SPA and your own data, and this sends data off"
        " the computer",
        ("once",),
    )


def decide_memory_writes(ctx: PolicyContext) -> Decision | None:
    """Memory writes run with Undo until the chat reads outside text, then ask once (ADR-0036)."""
    if "memory" not in ctx.tool.side_effects or ctx.risk == "read_only":
        return None
    # Taint is checked first, so a risk the user raised can't open a way around it.
    if ctx.tainted:
        return Decision(
            "ask",
            ctx.risk,
            "this chat read text from outside SPA, so changes to memory ask first",
            ("once",),
        )
    if ctx.risk == "reversible":
        return Decision("allow", ctx.risk, "a memory change the user can undo")
    return None


def decide_auto_mode(ctx: PolicyContext) -> Decision | None:
    """Auto mode allows non-blocked calls except untrusted unknown tools and tainted always-ask."""
    if ctx.mode != "auto":
        return None
    untrusted_unknown = (
        ctx.risk == "unknown"
        and (bool(ctx.tool.server_identity) or ctx.tool.source != "builtin")
        and (ctx.tool.server_identity or ctx.tool.source) not in ctx.trusted_sources
    )
    if ctx.tainted and ctx.tool.always_ask:
        return Decision(
            "ask",
            ctx.risk,
            "this chat read text from outside SPA (web, apps or clipboard)",
            ("once",),
        )
    if not untrusted_unknown:
        return Decision("allow", ctx.risk, "auto mode")
    return None


def decide_manual_mode(ctx: PolicyContext) -> Decision:
    """Fallback manual-mode decision by risk, allowed folders, and user grants (ADR-0012)."""
    if ctx.tool.always_ask:
        return Decision("ask", ctx.risk, "this tool always asks", ("once",))
    if ctx.risk == "read_only":
        return Decision("allow", ctx.risk, "read-only")
    if ctx.risk == "reversible":
        outside = [p for p in ctx.writes if not any(is_inside(p, f) for f in ctx.allowed_folders)]
        if not outside:
            return Decision("allow", ctx.risk, "reversible, inside allowed folders")
        if ctx.grants.covers(ctx.key):
            return Decision("allow", ctx.risk, "granted by the user")
        return Decision(
            "ask", ctx.risk, f"{outside[0]} is outside your allowed folders", ("once", "task")
        )
    if ctx.risk != "destructive" and ctx.grants.covers(ctx.key):
        return Decision("allow", ctx.risk, "granted by the user")
    if ctx.risk in NEVER_ALWAYS:
        scopes: tuple[Scope, ...] = ("once",)
    elif any(e in TASK_AT_MOST for e in ctx.tool.side_effects):
        scopes = ("once", "task")
    else:
        scopes = ("once", "task", "always")
    sensitive = (
        "sends data off this computer"
        if ctx.tool.data_egress
        else "it starts a program on this computer"
        if "apps" in ctx.tool.side_effects
        else "sensitive action"
    )
    reasons = {
        "sensitive": sensitive,
        "destructive": "cannot be undone",
        "unknown": "risk not set yet (external tool)",
    }
    return Decision("ask", ctx.risk, reasons.get(ctx.risk, ctx.risk), scopes)


RULES: tuple[PolicyRule, ...] = (
    deny_forbidden_writes,
    deny_secrets_and_own_data,
    limit_watch_runs,
    ask_unrequested_copy,
    decide_user_tool_approval,
    ask_payments,
    ask_code_execution,
    ask_autostart_writes,
    ask_destructive,
    clarify_unnamed_creations,
    ask_unasked_clipboard,
    ask_unseen_address,
    ask_tainted_uploads,
    ask_tainted_private_egress,
    decide_memory_writes,
    decide_auto_mode,
    decide_manual_mode,
)
