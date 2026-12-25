"""What a tool is (ADR-0011): an MCP tool definition plus SPA's ``spa`` block.

Every call goes through the permission policy first (``spa_core.policy``). Results are data
for the model, never instructions (ADR-0011 §6).
"""

from __future__ import annotations

import os
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from spa_model import Image, ToolSpec

from spa_core.shared.text import clip_strings

RISKS = ("read_only", "reversible", "sensitive", "destructive", "unknown")
NAME_SHOWN = 60  # characters of a service's name in a sentence; the settings keep all of it

# Set around managed calls. Only the immediately preceding model decision can
# use a point, and only on the same image object sent in that request.
decision_image: ContextVar[Image | None] = ContextVar("decision_image")


# The categories ``agent.recovery`` sorts failures into (ADR-0046, ADR-0075).
ErrorKind = Literal[
    "NEEDS_SELECTION",
    "FORM_SCOPE",
    "STALE_STATE",
    "VERIFICATION_FAILED",
    "COVERED",
    "EXTERNAL_RATE_OR_BLOCK",
    "INVALID_ARGS",
    "PERMISSION_OR_LOCKED",
    "ENVIRONMENT_MISSING",
    "NOT_FOUND",
    "UNKNOWN",
]


class ToolFailed(Exception):
    """A tool ran but could not do what was asked; the message goes back to the model.

    ``kind`` says what sort of failure SPA knows it is, and beats what the words look like.
    ``retry="read"`` says the same read may safely run again. ``target`` is what it was about,
    safe to show: a file name or a label, never a value, a secret or page text (ADR-0075).
    What a connected server says never sets ``kind`` or ``retry``.
    """

    sent = ""  # what a press sent from a page before the tool failed (``sent_by``)
    window = 0  # the app window the call acted in (``window_of``)
    entered = False  # text or a choice went into it before the tool failed (``entered_by``)

    def __init__(
        self,
        message: str = "",
        *,
        kind: ErrorKind | None = None,
        retry: Literal["no", "read"] = "no",
        target: str = "",
    ) -> None:
        super().__init__(message)
        self.kind: ErrorKind | None = kind
        self.retry: Literal["no", "read"] = retry
        self.target = target[:80]


class EffectUnknown(ToolFailed):
    """The operation was dispatched, but the adapter lost confirmation."""

    def __init__(
        self,
        message: str = "",
        *,
        kind: ErrorKind | None = None,
        retry: Literal["no", "read"] = "no",
        target: str = "",
    ) -> None:
        # What may already have happened is never done again, whatever ``retry`` asks.
        super().__init__(message, kind=kind, target=target)


class SignInEnded(ToolFailed):
    """A connected service's sign-in ended and SPA could not renew it, so the service did not run
    the call (ADR-0078 §6). ``server_id`` and ``name`` are from the user's settings, never from
    what the server says; the name is cut to fit a sentence. ``key``: it takes a key, which
    nothing can renew."""

    def __init__(self, server_id: str, name: str, *, key: bool = False) -> None:
        self.server_id = server_id
        self.name = str(clip_strings(name, NAME_SHOWN))
        self.key = key
        why = (
            f"{self.name} did not accept its key."
            if key
            else f"The sign-in to {self.name} has ended."
        )
        super().__init__(why, kind="PERMISSION_OR_LOCKED", target=self.name)


class NeedsUser(Exception):
    """The user must do this step themselves (sign in, a card number, a CAPTCHA); the task waits
    for them (ADR-0040 §2). The message says what to do. ``on_continue`` runs once the user
    presses Continue (the browser records the site they signed in to). ``action`` names an
    extra button on the waiting card: "sign_in_window" opens ``url`` in a normal window for the
    user to sign in (ADR-0050)."""

    def __init__(
        self,
        reason: str,
        on_continue: Callable[[], None] = lambda: None,
        *,
        action: str = "",
        url: str = "",
    ) -> None:
        super().__init__(reason)
        self.on_continue = on_continue
        self.action = action
        self.url = url


class ToolText(str):
    """A tool result with optional images (ADR-0030), adapter-verified commit confirmation and
    what a press may have sent (ADR-0070). Everywhere else it is just its text, so logs and
    saved chats never see images."""

    images: tuple[Image, ...]
    confirmed: bool
    sent: str
    window: int
    entered: bool
    outside: bool  # the text is someone else's: it marks the chat (ADR-0079)
    limit: frozenset[str] | None  # the only tools the task may use from here on, or None

    def __new__(
        cls,
        text: str,
        images: tuple[Image, ...] = (),
        *,
        confirmed: bool = False,
        sent: str = "",
        window: int = 0,
        entered: bool = False,
        outside: bool = False,
        limit: frozenset[str] | None = None,
    ) -> ToolText:
        obj = super().__new__(cls, text)
        obj.images = tuple(images)
        obj.confirmed = bool(confirmed)
        obj.sent = sent
        obj.window = window
        obj.entered = entered
        obj.outside = bool(outside)
        obj.limit = limit
        return obj


def with_text(result: str, text: str) -> str:
    """``result`` saying ``text`` instead, with everything else it carries."""
    if not isinstance(result, ToolText):
        return text
    return ToolText(
        text,
        result.images,
        confirmed=result.confirmed,
        sent=result.sent,
        window=result.window,
        entered=result.entered,
        outside=result.outside,
        limit=result.limit,
    )


def images_of(result: str) -> tuple[Image, ...]:
    return result.images if isinstance(result, ToolText) else ()


def is_confirmed(result: str) -> bool:
    """Whether a trusted adapter structurally observed a commit action complete."""
    return bool(isinstance(result, ToolText) and result.confirmed)


def is_outside(result: str) -> bool:
    return bool(isinstance(result, ToolText) and result.outside)


def limit_of(result: str) -> frozenset[str] | None:
    return result.limit if isinstance(result, ToolText) else None


def sent_by(outcome: str | ToolFailed) -> str:
    """What a press did that could send, as far as the adapter saw. On a page: "submitted" (a
    form not sent by GET) or "requested" (such a form that got an error or no answer, or a
    script's request other than GET, HEAD or OPTIONS). In an app window: "pressed" (a button or
    link, or Enter in a field). Otherwise "". Only that word: no address, body or field value."""
    return outcome.sent if isinstance(outcome, (ToolText, ToolFailed)) else ""


def window_of(outcome: str | ToolFailed) -> int:
    """The app window a call acted in; 0 when its adapter has none."""
    return outcome.window if isinstance(outcome, (ToolText, ToolFailed)) else 0


def entered_by(outcome: str | ToolFailed) -> bool:
    """Whether the call put text or a choice into that window."""
    return bool(isinstance(outcome, (ToolText, ToolFailed)) and outcome.entered)


@dataclass(frozen=True)
class Given:
    """One detail of the agent profile a call would put into a page (ADR-0077): only names."""

    key: str  # what a yes to it covers for the rest of the task; "" asks every time
    n: int
    field: str
    detail: str


@dataclass
class Tool:
    """A tool with its ``spa`` block (ADR-0011 §1)."""

    spec: ToolSpec
    risk: str
    run: Callable[[dict[str, Any]], str]
    side_effects: tuple[str, ...] = ()
    companion_state: str = "tool_use"
    data_egress: str | None = None
    source: str = "builtin"  # Display name
    server_identity: str = ""
    remote_name: str = ""
    # Used only for task feedback. Server hints never lower risk or grant access.
    declared_read: bool = False

    @property
    def permission_key(self) -> str:
        if self.server_identity:
            return f"mcp/{self.server_identity}/{self.remote_name}"
        return self.spec.name

    # Asks every time, with "allow once" only (e.g. memory writes, which persist).
    always_ask: bool = False
    # Paths the call would change (for allowed areas, ADR-0012 §3).
    writes: Callable[[dict[str, Any]], list[str]] = field(default=lambda a: [])
    # New files or folders the call would make: one the user did not name asks (ADR-0027 note).
    creates: Callable[[dict[str, Any]], list[str]] = field(default=lambda a: [])
    # A one-time hint from the user's own words, as (message, key), when the call likely is
    # not what they meant; the same call again goes ahead (ADR-0042 note). It gets everything
    # the user typed in the chat (with their default apps), and their latest message alone.
    # A third item is the reason for a card when the model insists without asking (ADR-0066).
    steer: Callable[[dict[str, Any], str, str], tuple[str, ...] | None] = field(
        default=lambda a, words, latest: None
    )
    # Whether the tool is sent with every request, from what the user wrote in this chat. When
    # not, it waits behind find_tools like a deferred one (2026-12-07, ADR-0053).
    offered: Callable[[str], bool] = field(default=lambda words: True)
    # Whether the tool only looks at something that changes by itself (waiting, reading a page
    # or a window): calling it again with the same result is not a loop yet (ADR-0053).
    watches: bool = False
    # What to do instead when the user's current message did not ask for this and no card
    # was approved: a result for the model, or None to run the call (ADR-0036 note).
    unasked: Callable[[dict[str, Any], str], str | None] = field(default=lambda a, words: None)
    # Paths the call would read (checked against off-limits folders).
    reads: Callable[[dict[str, Any]], list[str]] = field(default=lambda a: [])
    # A higher risk for particular arguments, e.g. overwriting an existing file.
    risk_for: Callable[[dict[str, Any]], str | None] = field(default=lambda a: None)
    # Whether the call can run arbitrary code (a shell command, an executable or script).
    # Such calls ask every time, in Manual and in Auto mode (ADR-0027).
    executes: Callable[[dict[str, Any]], bool] = field(default=lambda a: False)
    # Whether this call sends data off the computer, for tools that do so only with some
    # arguments (a tool with ``data_egress`` always does). See ``sends_off``.
    sends: Callable[[dict[str, Any]], bool] = field(default=lambda a: False)
    # The one app a sending call types into, when the user may allow typing into it for the
    # rest of a task (ADR-0027 note); None = ask every time.
    # or, for a web page, "site:<domain>" (ADR-0041).
    sends_to: Callable[[dict[str, Any]], str | None] = field(default=lambda a: None)
    # The text a call would type or send, so text the user wrote themselves never asks.
    typed: Callable[[dict[str, Any]], str | None] = field(default=lambda a: None)
    # Whether the call pays for something (a page's "Place order"); asks every time, like a
    # tool with the "money" side effect (ADR-0041).
    pays: Callable[[dict[str, Any]], bool] = field(default=lambda a: False)
    # Whether the call uploads a file from this computer (asks after outside text).
    uploads: Callable[[dict[str, Any]], bool] = field(default=lambda a: False)
    # Whether the result can carry text written by someone else (web pages, the clipboard,
    # other apps' windows, MCP servers). In Auto mode such a task asks again before anything
    # that cannot be undone (ADR-0027).
    untrusted: bool = False
    # The same for a tool that only sometimes does: whether this call brings in text someone
    # else wrote, judged from its arguments, so the chat is marked before it runs (ADR-0079).
    outside: Callable[[dict[str, Any]], bool] = field(default=lambda a: False)
    # Whether the result returns text read from a file on this computer (even inside an allowed
    # folder, a saved attachment or shared document can plant copy/move instructions; ADR-0057).
    reads_text: bool = False
    # Whether the result repeats text from somewhere else (an earlier result, the chat, what a
    # server says about its tools), so the log keeps only its size (ADR-0073). No effect on
    # what may run.
    repeats: bool = False
    # Whether the result can carry the user's own data (the clipboard, recall, an MCP server
    # reaching the user's accounts, a page of the user's own sites). A call that reads files
    # counts without this (``reads``). Once a chat read both this and outside text, sending
    # data off the computer asks (ADR-0041).
    private: Callable[[dict[str, Any]], bool] = field(default=lambda a: False)
    # The one app (by its program) a call works in, when one answer may cover that app for the
    # rest of a task (ADR-0066); None = the answer covers only this tool.
    app: Callable[[dict[str, Any]], str | None] = field(default=lambda a: None)
    # What the call would finish that such an answer never covers: "send", "delete", "payment",
    # or "point" for a press SPA cannot name.
    commits: Callable[[dict[str, Any]], str | None] = field(default=lambda a: None)
    # What of the agent profile the call would put into a page, and the values themselves in the
    # same order (ADR-0077). Only the companion's card gets the values.
    gives: Callable[[dict[str, Any]], tuple[Given, ...]] = field(default=lambda a: ())
    given_values: Callable[[dict[str, Any]], tuple[str, ...]] = field(default=lambda a: ())
    # What the log keeps of the arguments on a card, when a page wrote some of them.
    logged: Callable[[dict[str, Any]], dict[str, Any]] | None = None
    # Internal arguments resolved once, before policy and approval.
    prepare: Callable[[dict[str, Any]], dict[str, Any]] = field(default=lambda a: a)
    # Kept out of the model's tool list until it loads the tool with find_tools (ADR-0029), so
    # large tool sets don't fill the context. ``group`` is its heading in that catalog.
    deferred: bool = False
    group: str = ""
    # For a call that deletes or replaces a file: whether the old file would go to the Recycle
    # Bin (True) or be gone for good (False); None when it replaces nothing (ADR-0045).
    undoable: Callable[[dict[str, Any]], bool | None] = field(default=lambda a: None)
    # Whether the tool notes its file changes (``spa_core.tools.changes``), so a task can be
    # undone; other tools with effects are named in the task report as not undoable.
    records_changes: bool = False
    # Results with the same key replace each other within a task: an older read of the same
    # window becomes a short note (ADR-0029). None = keep every result.
    supersedes: Callable[[dict[str, Any]], str | None] = field(default=lambda a: None)

    @property
    def name(self) -> str:
        return self.spec.name

    def sends_off(self, args: dict[str, Any]) -> bool:
        """Whether the call sends data off this computer (a web request, an MCP server)."""
        return bool(self.data_egress) or self.sends(args)

    def shown_args(self, args: dict[str, Any]) -> dict[str, Any]:
        """What a card shows and an approval is bound to (ADR-0073). A connected server is sent
        every argument, so all of them; in SPA's own tools ``_`` names are notes ``prepare``
        made for SPA, which are not sent."""
        if self.server_identity:
            return dict(args)
        return {k: v for k, v in args.items() if not k.startswith("_")}

    def describe(self) -> dict[str, Any]:
        return {
            **self.spec.to_mcp(),
            "spa": {
                "risk": self.risk,
                "side_effects": list(self.side_effects),
                "data_egress": self.data_egress,
                "companion_state": self.companion_state,
                "source": self.source,
                "permission_key": self.permission_key,
                "always_ask": self.always_ask,
            },
        }


def object_schema(required: list[str], **props: Any) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": required}


def text_param(description: str) -> dict[str, str]:
    return {"type": "string", "description": description}


def absolute_path(value: str) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise ToolFailed(f"Error: use an absolute path, got {value!r}.", kind="INVALID_ARGS")
    return path


def riskier_if_exists(risk: str, *keys: str) -> Callable[[dict[str, Any]], str | None]:
    def check(a: dict[str, Any]) -> str | None:
        for key in keys:
            if key in a:
                p = Path(str(a[key])).expanduser()
                if key == "destination" and p.is_dir() and "source" in a:
                    p = p / Path(str(a["source"])).name
                if p.is_file() or (key == "destination" and a.get("_overwrite") is True):
                    return risk
        return None

    return check


def tool(name: str, description: str, schema: dict[str, Any], **kw: Any) -> Tool:
    """A built-in tool: its MCP definition plus the ``spa`` fields in ``kw``."""
    return Tool(spec=ToolSpec(name, description, schema), **kw)


def arg_paths(*keys: str) -> Callable[[dict[str, Any]], list[str]]:
    """The paths a call names in these arguments (for ``Tool.reads`` / ``Tool.writes``)."""
    return lambda a: [str(a[k]) for k in keys if k in a]


def finish_staged_file(part: Path, destination: Path, *, replace: bool) -> None:
    """Publish the staged file without granting a previously unchecked overwrite."""
    if destination.resolve() != destination:
        raise ToolFailed(
            "Error: the destination changed during the operation.", kind="VERIFICATION_FAILED"
        )
    if replace:
        part.replace(destination)
    elif os.name == "nt":
        part.rename(destination)
    else:
        os.link(part, destination)
