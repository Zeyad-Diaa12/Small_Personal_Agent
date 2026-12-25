"""Ordered permission-policy rules (ADR-0012, ADR-0027, ADR-0036, ADR-0041, ADR-0045,
ADR-0057, ADR-0060, ADR-0066, ADR-0073).

Each rule inspects a ``PolicyContext`` and returns either a ``Decision`` or ``None`` to pass to
the next rule. ``RULES`` defines the exact evaluation priority in one place.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import replace
from functools import cache
from pathlib import Path
from typing import Any

from spa_core.config.store import data_dir
from spa_core.policy import addresses
from spa_core.policy.paths import (
    is_autostart,
    is_broad_folder,
    is_secret,
    is_sensitive_file,
    off_limits_folders,
)
from spa_core.policy.private_text import (
    gave_file,
    gave_folder,
    mentions,
    names_path,
    own_words,
)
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
from spa_core.shared.paths import is_inside, normalize, plain_local_path
from spa_core.shared.secret_paths import is_folder
from spa_core.tools.base import Tool
from spa_core.tools.discovery import fixed_lookup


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
    if (
        ctx.mode == "auto"
        and ctx.initiator in ("user", "summon")
        and ctx.tool.server_identity in ctx.trusted_sources
        and ctx.risk in ("unknown", "read_only")
        and not ctx.tool.always_ask
        and fixed_lookup(ctx.tool, ctx.args, ctx.discovery_request or ctx.latest_words)
    ):
        # Only a fixed operation label can leave here. The usual trust, approval,
        # destructive action and execution rules still apply.
        return False
    shown = ctx.tool.shown_args(ctx.args)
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


# The rules that also judge the paths the model wrote, before a tool opens anything (ADR-0073).
REFUSALS: tuple[PolicyRule, ...] = (deny_forbidden_writes, deny_secrets_and_own_data)


def ask_sensitive_files(ctx: PolicyContext) -> Decision | None:
    """Reading or writing a file that often holds keys asks each time, in both modes and under
    every tool setting, also for one the user named (ADR-0073). A watch has nobody to ask."""
    found = next((p for p in (*ctx.reads, *ctx.writes) if is_sensitive_file(p)), None)
    if found is None:
        return None
    reason = f"{found} often holds keys"
    if ctx.initiator not in ("user", "summon"):
        return Decision("deny", ctx.risk, f"{reason}, and a watch has nobody to ask")
    return Decision("ask", ctx.risk, reason + _replaces(ctx), ("once",))


# What a task a watch started may never do, whatever the user set elsewhere (ADR-0060).
WATCH_NEVER = frozenset({
    "money", "computer", "clipboard", "ui", "screen", "send", "upload", "pay", "delete",
    "exec", "memory", "watches", "profile",
})  # fmt: skip


def watch_forbidden(
    tool: Tool, args: dict[str, Any], risk: str, *, memory_read: bool = False
) -> bool:
    effects = WATCH_NEVER.intersection(tool.side_effects)
    if memory_read and tool.risk == risk == "read_only":
        effects -= {"memory"}
    return (
        risk == "destructive" or tool.risk == "destructive" or bool(effects)
        or tool.executes(args) or tool.pays(args) or tool.uploads(args) or tool.sends(args)
        or (tool.sends_off(args) and tool.typed(args) is not None)
    )  # fmt: skip


def automation_path_problem(
    paths: tuple[Path, ...],
    allowed: tuple[Path, ...],
    forbidden: tuple[Path, ...] | None = None,
) -> str | None:
    if not paths:
        return None
    blocked = (*off_limits_folders(), data_dir()) if forbidden is None else forbidden
    for path in paths:
        if not plain_local_path(path):
            return f"{path} is not a direct local path or has been redirected"
        if is_secret(path) or is_autostart(path) or any(is_inside(path, root) for root in blocked):
            return f"{path} is protected and off-limits to automations"
        if not any(path.is_relative_to(root) and is_inside(path, root) for root in allowed):
            return f"{path} is outside your allowed folders"
    return None


def _move_problem(ctx: PolicyContext) -> str | None:
    transfer = _transfer(ctx)
    if transfer is None or any(len(paths) != 1 for paths in transfer):
        return "an automated move needs one source and one destination"
    [source], [dest] = transfer
    try:
        effective = dest / source.name if dest.is_dir() and not ctx.args.get("_prepared") else dest
        problem = automation_path_problem(
            (source, dest, effective), ctx.allowed_folders, (*ctx.forbidden_folders, ctx.own_data)
        )
        if problem:
            return problem
        if effective.exists() or ctx.args.get("_overwrite") is True:
            return f"the move destination {effective} already exists"
        if source.drive.casefold() != effective.drive.casefold():
            return "an automated move must stay on the same filesystem volume"
        if not effective.parent.is_dir():
            return f"the move destination folder {effective.parent} does not exist"
        if source.is_file():
            source_dev = source.stat().st_dev
        elif source == ctx.rehearsal_source and not source.exists() and source.parent.is_dir():
            source_dev = source.parent.stat().st_dev
        else:
            return f"the move source {source} must be an existing file"
        if source_dev != effective.parent.stat().st_dev:
            return "an automated move must stay on the same filesystem volume"
    except (OSError, RuntimeError, ValueError):
        return "the move paths could not be verified"
    return None


def limit_watch_runs(ctx: PolicyContext) -> Decision | None:
    """A task a watch started, with nobody at the keyboard (ADR-0060): only looking and new
    files in the allowed folders go ahead. Paying, deleting, running code, sending, uploading,
    the clipboard, driving windows and changing memory are refused; anything else asks. Runs
    before the user's per-tool overrides (ADR-0051) and Auto mode, so neither can open it."""
    initiator = ctx.initiator if ctx.initiator in INITIATORS else "watch"
    if initiator != "watch":
        return None
    intrinsic_read_only = ctx.tool.risk == "read_only" and ctx.risk == "read_only"
    if watch_forbidden(ctx.tool, ctx.args, ctx.risk, memory_read=True):
        return Decision("deny", ctx.risk, "a watch may only look and save new files, not this")
    if any(is_autostart(path) for path in (*ctx.reads, *ctx.writes)):
        return Decision("deny", ctx.risk, "startup paths are off-limits to automations")
    if ctx.tool.source == "builtin" and ctx.tool.name == "move_file":
        problem = _move_problem(ctx)
        if problem:
            return Decision("deny", ctx.risk, problem)
        if ctx.approved_routine and not ctx.tool.sends_off(ctx.args):
            return None  # settings and any remaining policy rules still apply
    if ctx.approved_routine:
        problem = automation_path_problem(
            (*ctx.reads, *ctx.writes), ctx.allowed_folders, (*ctx.forbidden_folders, ctx.own_data)
        )
        if problem:
            return Decision("deny", ctx.risk, problem)
    if intrinsic_read_only and not ctx.tool.sends_off(ctx.args):
        return None  # later rules still apply (taint, addresses)
    created = [normalize(p) for p in ctx.tool.creates(ctx.args)]
    if (
        ctx.args.get("_overwrite") is True
        or any(p.exists() for p in created)
        or (ctx.tool.source == "builtin" and ctx.tool.name == "append_to_file")
    ):
        return Decision("deny", ctx.risk, "an automation cannot overwrite an existing file")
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
    if (
        ctx.initiator == "watch"
        and ctx.approved_routine
        and ctx.tool.source == "builtin"
        and ctx.tool.name == "move_file"
        and not ctx.tool.sends_off(ctx.args)
    ):
        return None  # limit_watch_runs already checked the approved move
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


def ask_automation_removal(ctx: PolicyContext) -> Decision | None:
    """Removing one of the user's automations always asks once, before any per-tool "Never ask"
    (ADR-0065): nothing brings a removed automation back."""
    if "watches" in ctx.tool.side_effects and "destructive" in (ctx.risk, ctx.tool.risk):
        return Decision(
            "ask", ctx.risk, "removing an automation always needs your approval", ("once",)
        )
    return None


def ask_tainted_floor(ctx: PolicyContext) -> Decision | None:
    """After outside text, "Never ask" does not cover deleting or overwriting, an address
    nobody gave (ADR-0055), or what an app's Send or Delete finishes (ADR-0066, ADR-0073)."""
    if not ctx.tainted or ctx.tool_approval != "never":
        return None
    return ask_destructive(ctx) or ask_unseen_address(ctx) or ask_app_commit(ctx)


READ_GRANT = "read:"  # then the folder a "for this task" answer covers


def _user_gave(path: Path, ctx: PolicyContext, named: Callable[[Path], bool]) -> bool:
    """Whether the user typed or attached this file, or a folder that holds it (ADR-0073):
    ``named`` says whether their words name a folder. A file they gave covers that file only."""
    real = path.resolve(strict=False)
    attached = [a.resolve(strict=False) for a in ctx.attached]
    if real in attached or any(is_folder(a) and real.is_relative_to(a) for a in attached):
        return True
    gave = gave_folder if is_folder(real) else gave_file
    return gave(real, ctx.user_words) or any(map(named, real.parents))


def _outside_folders(paths: list[Path]) -> list[Path]:
    """The folder of each path (a listed or searched folder itself), without those that lie
    inside another of them."""
    real = [p.resolve(strict=False) for p in paths]
    found = dict.fromkeys(p if is_folder(p) else p.parent for p in real)
    return [f for f in found if not any(parent in found for parent in f.parents)]


def ask_outside_reads(ctx: PolicyContext) -> Decision | None:
    """Reading outside the allowed folders asks once per folder per task, also in Auto mode and
    under "Never ask" (ADR-0073). What the user typed or attached passes. A granted folder
    only passes this rule: whatever asks later still does."""
    if ctx.tool_approval == "ask":
        return None  # that setting asks about every call anyway
    granted = [Path(g.removeprefix(READ_GRANT)) for g in ctx.grants.task
               if g.startswith(READ_GRANT)]  # fmt: skip
    open_to = (*ctx.allowed_folders, *granted)
    # Asked once per folder: the files of one call share most of the folders above them.
    named = cache(lambda f: gave_folder(f, ctx.user_words) and not is_broad_folder(f))
    # SPA's own file tools refuse a relative path themselves, so it reads nothing.
    refuses_relative = ctx.tool.source == "builtin" and not ctx.tool.sends_off(ctx.args)
    outside = [
        p
        for p in ctx.reads
        if (p.is_absolute() or not refuses_relative)
        and not any(is_inside(p, f) for f in open_to)
        and not _user_gave(p, ctx, named)
    ]
    if not outside:
        return None
    folders = _outside_folders(outside)
    note = f"{folders[0]} is outside your allowed folders"
    if ctx.risk == "destructive":
        return Decision("ask", ctx.risk, note + _replaces(ctx), ("once",))
    # A card this call would get anyway says what matters more, so it is the one shown.
    for rule in (ask_unseen_address, ask_app_commit, ask_tainted_uploads,
                 ask_tainted_private_egress):  # fmt: skip
        stronger = rule(ctx)
        if stronger is not None and stronger.action == "ask":
            return replace(stronger, reason=f"{stronger.reason}; {note}")
    if more := len(folders) - 1:
        note += f", and so {'is' if more == 1 else 'are'} {more} more folder{'s'[: more > 1]}"
        return Decision("ask", ctx.risk, note, ("once",))
    if is_broad_folder(folders[0]):
        return Decision("ask", ctx.risk, note, ("once",))
    return Decision(
        "ask",
        ctx.risk,
        f"{note}; for this task covers it and its subfolders",
        ("once", "task"),
        grant=f"{READ_GRANT}{folders[0]}",
    )


def ask_profile_details(ctx: PolicyContext) -> Decision | None:
    """The user's saved details go into a website only after they saw which, where and what
    (ADR-0077): once per address, detail and version of the profile in a task, and each time for
    their own answers. It always decides, so no setting, mode or earlier grant for the tool or
    the site opens it. "Ask first" in Settings asks again also for what was allowed."""
    if "profile" not in ctx.tool.side_effects:
        return None
    given = ctx.tool.gives(ctx.args)
    covered = set() if ctx.tool_approval == "ask" else ctx.grants.task
    new = tuple(g for g in given if not g.key or g.key not in covered)
    if not given:
        return Decision("allow", ctx.risk, "none of your details would be filled in")
    if not new:
        return Decision("allow", ctx.risk, "you allowed these details here for this task")
    return Decision(
        "ask",
        ctx.risk,
        "it fills your saved details into this website",
        ("task",) if any(g.key for g in new) else ("once",),
        gives=new,
    )


def decide_user_tool_approval(ctx: PolicyContext) -> Decision | None:
    """Explicit per-tool approval override set by the user in Settings (ADR-0051).

    Hard denies, key files, watch limits, payments, running code, startup files and reads
    outside the allowed folders are decided before this rule, so no setting removes them
    (ADR-0073). The taint guards stay on for ``never``.
    """
    if ctx.tool_approval == "default":
        return None
    if ctx.tool_approval == "ask":
        return Decision("ask", ctx.risk, "you set this tool to ask first in Settings", ("once",))
    if ctx.tool_approval == "never":
        # Deleting or overwriting goes ahead only when Undo can bring the old file back.
        if ctx.risk == "destructive" and ctx.tool.undoable(ctx.args) is not True:
            return ask_destructive(ctx)
        for guard in (ask_tainted_uploads, ask_tainted_private_egress):
            blocked = guard(ctx)
            if blocked is not None:
                return blocked
        if "memory" in ctx.tool.side_effects and ctx.risk != "read_only" and ctx.tainted:
            return decide_memory_writes(ctx)
        return Decision("allow", ctx.risk, "you set this tool to never ask in Settings")
    return None


def ask_payments(ctx: PolicyContext) -> Decision | None:
    """Payments always ask once, in both modes and under every tool setting (ADR-0073)."""
    if "money" in ctx.tool.side_effects or ctx.tool.pays(ctx.args):
        return Decision("ask", ctx.risk, "payments always need approval", ("once",))
    return None


def ask_code_execution(ctx: PolicyContext) -> Decision | None:
    """Running code or programs always asks once, in both modes and under every tool setting
    (ADR-0027, ADR-0073)."""
    if ctx.tool.executes(ctx.args):
        return Decision(
            "ask", ctx.risk, "it can run programs or code, so it always asks", ("once",)
        )
    return None


def ask_autostart_writes(ctx: PolicyContext) -> Decision | None:
    """Writing into startup, shell-rc, or hook paths always asks once, under every tool setting
    (ADR-0027, ADR-0073)."""
    if any(is_autostart(p) for p in ctx.writes):
        return Decision(
            "ask", ctx.risk, "files there run on their own later, so it always asks", ("once",)
        )
    return None


def _old_file(ctx: PolicyContext) -> str:
    """What a card says becomes of a deleted or replaced file."""
    undoable = ctx.tool.undoable(ctx.args)
    return (
        "; the old file goes to the Recycle Bin, so it can be undone"
        if undoable
        else "; this drive has no Recycle Bin, so it cannot be undone"
        if undoable is False
        else ""
    )


def _replaces(ctx: PolicyContext) -> str:
    """The same for a card that asks in ``ask_destructive``'s place."""
    if ctx.risk != "destructive":
        return ""
    return f"; it deletes or replaces a file{_old_file(ctx)}"


def ask_destructive(ctx: PolicyContext) -> Decision | None:
    """Deleting or overwriting always asks once, noting Recycle Bin status (ADR-0045)."""
    if ctx.risk != "destructive":
        return None
    reason = f"deleting or overwriting asks every time{_old_file(ctx)}"
    return Decision("ask", ctx.risk, reason, ("once",))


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
    sent = addresses.in_call(_texts(ctx.tool.shown_args(ctx.args)))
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


COMMITS = {
    "send": "this can send what was written in {app}",
    "delete": "this deletes something in {app}",
    "point": "SPA cannot tell what this presses in {app}",
}


def _app_name(ctx: PolicyContext) -> str:
    return str(ctx.args.get("_app_name") or "the app")


def ask_app_commit(ctx: PolicyContext) -> Decision | None:
    """Sending, deleting, or a press SPA cannot name asks each time inside an app, also when the
    user let SPA work there for this task (ADR-0066). Auto mode asks for deleting only, as
    everywhere else (ADR-0041); paying is ``ask_payments``."""
    kind = ctx.tool.commits(ctx.args)
    if kind not in COMMITS or (ctx.mode == "auto" and kind != "delete"):
        return None
    return Decision("ask", ctx.risk, COMMITS[kind].format(app=_app_name(ctx)), ("once",))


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
        app = ctx.tool.app(ctx.args)
        grant_key = (
            target
            if target.startswith("site:")
            else f"app:{app}"
            if app == target
            else f"typing:{target}"
        )
        name = _app_name(ctx) if app == target else target.removeprefix("site:")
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
    app = ctx.tool.app(ctx.args)
    if app and ctx.risk not in NEVER_ALWAYS:
        if f"app:{app}" in ctx.grants.task:
            return Decision("allow", ctx.risk, f"you let SPA work in {_app_name(ctx)}")
        return Decision(
            "ask",
            ctx.risk,
            f"SPA wants to click and type in {_app_name(ctx)}",
            ("once", "task"),
            grant=f"app:{app}",
        )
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
    *REFUSALS,
    ask_sensitive_files,
    limit_watch_runs,
    ask_profile_details,
    ask_unrequested_copy,
    ask_automation_removal,
    ask_payments,
    ask_code_execution,
    ask_autostart_writes,
    ask_tainted_floor,
    ask_outside_reads,
    decide_user_tool_approval,
    ask_destructive,
    clarify_unnamed_creations,
    ask_unasked_clipboard,
    ask_unseen_address,
    ask_app_commit,
    ask_tainted_uploads,
    ask_tainted_private_egress,
    decide_memory_writes,
    decide_auto_mode,
    decide_manual_mode,
)
