"""Built-in tools that open things for the user: files and folders, web pages, apps.

Opening is not reading: these hand the item to the program the user would use, and the result
is only a confirmation. What may run without asking:
- Folders, and documents and media of well-known types, open like a double-click. Outside
  the allowed folders this asks first.
- Anything else asks first.
- Executables, scripts, shortcuts and macro-enabled documents can run code, so they count as
  destructive: asked every time, "Allow once" only (ADR-0012).
"""

from __future__ import annotations

import contextlib
import contextvars
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import webbrowser
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from spa_core.integrations import windows_apps
from spa_core.integrations.browser import installed
from spa_core.shared.intents import asks_own_browser, mentions_browser
from spa_core.shared.text import FUZZY_THRESHOLD, fuzzy_score
from spa_core.tools.base import (
    Tool,
    ToolFailed,
    absolute_path,
    arg_paths,
    object_schema,
    text_param,
    tool,
)

# Opened like a double-click, without asking inside the allowed folders. Any other type may
# run code (executables, scripts, shortcuts, macro documents, handlers SPA doesn't know).
SAFE_TYPES = frozenset(
    [
        ".txt",
        ".md",
        ".csv",
        ".log",
        ".json",
        ".xml",
        ".pdf",
        ".docx",
        ".pptx",
        ".xlsx",
        ".odt",
        ".ods",
        ".odp",
        ".rtf",
        ".epub",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".bmp",
        ".webp",
        ".tif",
        ".tiff",
        ".svg",
        ".ico",
        ".heic",
        ".mp3",
        ".wav",
        ".flac",
        ".ogg",
        ".m4a",
        ".mp4",
        ".mkv",
        ".mov",
        ".avi",
        ".webm",
        ".zip",
    ]
)
# Shells, terminals and interpreters are for run_command, which always asks and shows the
# command (code_hosts.INTERPRETERS).
SHELL_REFUSAL = (
    "Error: command shells and interpreters are not opened as apps; use run_command instead."
)
# Windows programs found on PATH, by friendly name.
BUILTIN_APPS = {
    "notepad": "notepad", "calculator": "calc", "calc": "calc", "paint": "mspaint",
    "file explorer": "explorer", "explorer": "explorer", "snipping tool": "snippingtool",
}  # fmt: skip


def open_with_default_app(target: str) -> None:
    """Hand ``target`` (a path or URL) to the program registered for it."""
    if sys.platform == "win32":
        os.startfile(target)  # noqa: S606 - the policy checked the target first
    elif sys.platform == "darwin":
        subprocess.Popen(["/usr/bin/open", target])  # noqa: S603
    else:
        subprocess.Popen(["xdg-open", target])  # noqa: S603, S607


def _rewritten_by_windows(name: str) -> bool:
    """Names Windows opens as another file: ``run.exe.`` and ``run.exe `` open ``run.exe``,
    and ``a.pdf:x.exe`` names a hidden stream. Their suffix would hide what really runs."""
    return name != name.rstrip(". ") or ":" in name


def path_risk(a: dict[str, Any]) -> str | None:
    """Destructive (asked every time, once only) unless it is a folder or a known-safe type."""
    if "path" not in a:
        return None
    p = Path(str(a["path"])).expanduser()
    if _rewritten_by_windows(p.name):
        return "destructive"
    if p.is_dir():
        return None
    return None if p.suffix.lower() in SAFE_TYPES else "destructive"


def _open_path(a: dict[str, Any]) -> str:
    path = absolute_path(str(a["path"]))
    if _rewritten_by_windows(path.name):
        raise ToolFailed(
            f"Error: {path.name!r} ends in a dot or space or names a stream.",
            kind="INVALID_ARGS",
            target=path.name,
        )
    if not path.exists():
        raise ToolFailed(f"Error: {path} does not exist.", kind="NOT_FOUND", target=path.name)
    open_with_default_app(str(path))
    kind = "folder" if path.is_dir() else "file"
    return f"Opened the {kind} {path} for the user."


# Browsers the user may name for open_url (ADR-0042 §5): SPA's choices, and Firefox.
NAMED_BROWSERS = [(k.id, k.name, k.program) for k in installed.KINDS.values()] + [
    ("firefox", "Mozilla Firefox", "firefox.exe")
]


# A web address in the user's words: a scheme, "www.", or a common top-level domain (not a
# file name like notes.txt).
WEB_ADDRESS = re.compile(
    r"https?://|\bwww\.|\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|org|net|io|ai|app|dev|co|edu|gov"
    r"|me|tv|info|xyz|uk|de|fr|eg|sa|ae|in|us|ca|au)\b"
)
# "sam@example.com" is a person, not a site: it sent a request for a mail app to a website.
EMAIL_ADDRESS = re.compile(r"[\w.+%-]+@[\w.-]+")
# Words that ask for a site rather than an app ("موقع" is Arabic for site).
WEBSITE_WORDS = frozenset({"website", "websites", "site", "webpage", "web", "موقع"})


def _named(app: str, words: set[str]) -> bool:
    """Whether the user's words name the app: any word of its name ("word" for "Microsoft
    Word"), leaving out the vendor and the file extension."""
    parts = set(re.findall(r"\w+", app.removesuffix(".exe"))) - {"microsoft", "exe", "app"}
    return bool(parts & words)


TO_SPAS_BROWSER = (
    "Not started: the user asked for a website, and websites open in SPA's own browser. Call "
    "browser_open with the site's address; to search on the site, type into its own search box. "
    "If they really meant the {app} program, call launch_app again."
)


def _asks_for_a_site(said: str) -> bool:
    """A web address, "website", or "browser" in the user's words."""
    said = EMAIL_ADDRESS.sub(" ", said)
    words = set(re.findall(r"\w+", said.lower()))
    return bool(WEB_ADDRESS.search(said.lower()) or words & WEBSITE_WORDS) or mentions_browser(said)


def _named_browser_id(said: str) -> str | None:
    words = set(re.findall(r"\w+", said.lower()))
    return next((bid for bid, _, _ in NAMED_BROWSERS if bid in words), None)


def _launch_steer(
    a: dict[str, Any], user_words: str, latest: str = "", spa_browser: str | None = None
) -> tuple[str, ...] | None:
    """The user asked for a website (named a browser, gave an address, or said "website") and
    the model starts some other app: Qwen 3.5 2B started a desktop app of the same name as the
    site (routing check, 2026-12-05). Any site, not one example.

    With browser use on (``spa_browser`` is its id), a site, or "in the browser", goes to SPA's
    own browser unless the user named another one: the 2B model started Edge as a program for
    it (v0.2.0 run, 2026-12-07). Only the ``latest`` message counts for this, so a site asked
    for earlier in the chat, or a default app's name, does not steer a later request."""
    said = EMAIL_ADDRESS.sub(" ", user_words.lower())
    words = set(re.findall(r"\w+", said))
    app = " ".join(str(a.get("name", "")).lower().split())
    named = _named_browser_id(said)
    if (
        spa_browser
        and _asks_for_a_site(latest)
        and _named_browser_id(latest) in (None, spa_browser)
    ):
        return TO_SPAS_BROWSER.format(app=a.get("name")), f"launch:{app}"
    if any(bid in app for bid, _, _ in NAMED_BROWSERS) or "browser" in app:
        return None  # starting a browser is fine: its result names open_url
    if named:
        short = named.capitalize()
        where = f" and browser '{short}'"
        why = f"the user asked for {short}"
    elif WEB_ADDRESS.search(said) or words & WEBSITE_WORDS:
        where, why = "", "the user asked for a website"
    elif _named(app, words):
        return None
    elif _one_running_window_for(str(a.get("name") or "")):
        # ADR-0063 amends ADR-0053: when one running app matches, focus it instead of asking.
        return None
    else:
        # An app the model picked for a request that named none (2026-12-06).
        return (
            f"Not started: the user did not name {a.get('name')}. Call ask_user to ask which app "
            f"they want, with a few installed ones as choices (find_app lists them). Only if they "
            "named it in other words, or told you to choose, call launch_app again.",
            f"launch:{app}",
            f"you did not say which app to use, and SPA picked {a.get('name')}",
        )
    return (
        f"Not started: {why}. To open the site, call open_url with its address{where}. If they "
        f"really meant the {a.get('name')} desktop app, call launch_app again.",
        f"launch:{app}",
    )


def _named_browser(name: str) -> tuple[str, Path]:
    """The installed browser the user named ("Brave", "chrome"), and its program."""
    wanted = " ".join(name.lower().split())
    for bid, full, program in NAMED_BROWSERS:
        if wanted in (bid, full.lower()) or bid in wanted.split():
            path = installed.find_program(program)
            if path is None:
                break
            return full, path
    here = [full for _, full, program in NAMED_BROWSERS if installed.find_program(program)]
    raise ToolFailed(
        f"Error: {name} is not installed here. Installed browsers: {', '.join(here) or 'none'}.",
        kind="ENVIRONMENT_MISSING",
    )


def _open_url(a: dict[str, Any]) -> str:
    url = str(a["url"]).strip()
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ToolFailed(
            "Error: only http and https web addresses can be opened.", kind="INVALID_ARGS"
        )
    browser = str(a.get("browser") or "").strip()
    if browser:
        full, program = _named_browser(browser)
        subprocess.Popen([str(program), url])  # noqa: S603 - an installed browser, no shell
        return (
            f"Opened {url} in {full}, the user's own browser with their sign-ins. SPA's browser "
            f"tools cannot read it: to work in it, find its window with computer__list_windows "
            f"(app '{full}') and use computer use."
        )
    if not webbrowser.open(url):
        raise ToolFailed("Error: no web browser could be started.", kind="ENVIRONMENT_MISSING")
    return f"Opened {url} in the user's web browser."


_TASK_CATALOG: contextvars.ContextVar[dict[str, windows_apps.AppEntry] | None] = (
    contextvars.ContextVar("spa_task_app_catalog", default=None)
)


@contextlib.contextmanager
def task_app_catalog() -> Iterator[None]:
    """Cache the Windows app catalog for the duration of one task (ADR-0063)."""
    token = _TASK_CATALOG.set({})
    try:
        yield
    finally:
        _TASK_CATALOG.reset(token)


def _start_menu_apps() -> dict[str, Path]:
    """Start-menu shortcuts by lower-case name (Windows)."""
    roots = [
        Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData"))
        / "Microsoft/Windows/Start Menu/Programs",
        Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
    ]
    found: dict[str, Path] = {}
    for root in roots:
        if root.is_dir():
            for lnk in root.rglob("*.lnk"):
                found.setdefault(lnk.stem.lower(), lnk)
    return found


def _catalog() -> dict[str, windows_apps.AppEntry]:
    """Unified catalog of Start-menu shortcuts and packaged Shell AppsFolder apps (ADR-0063)."""
    cached = _TASK_CATALOG.get()
    if cached:
        return cached
    entries: dict[str, windows_apps.AppEntry] = {}
    for key, lnk in _start_menu_apps().items():
        entries[key] = windows_apps.AppEntry(name=lnk.stem, kind="shortcut", target=str(lnk))
    try:
        packaged = windows_apps.packaged_apps()
    except Exception:
        packaged = []
    for entry in packaged:
        entries.setdefault(entry.name.lower(), entry)
    if cached is not None:
        cached.update(entries)
    return entries


def _safe_running_windows() -> list[windows_apps.RunningWindow]:
    try:
        return windows_apps.running_windows()
    except Exception:
        return []


def _one_running_window_for(app_name: str) -> bool:
    """Whether ``app_name`` matches a single running app window (ADR-0063)."""
    clean = app_name.strip()
    if not clean or windows_apps.is_blocked_app(clean):
        return False
    running = _safe_running_windows()
    if not running:
        return False
    key = clean.lower().removesuffix(".exe")
    target = BUILTIN_APPS.get(key, "")
    if not target and sys.platform == "win32":
        entry = _catalog().get(key)
        if entry is not None:
            clean, target = entry.name, entry.target
    matches = [
        w for w in running if windows_apps.match_running_window(clean, target, [w]) is not None
    ]
    # Distinct apps by (aumid or exe_stem or title).
    distinct = {(w.aumid or w.exe_stem or w.title).casefold() for w in matches}
    return len(distinct) == 1


def _window_of(hit: windows_apps.RunningWindow) -> str:
    """Where to act next: without the ids a small model guessed them, and guessed wrong. Not the
    title, which the app writes. A Store app's window belongs to a host program, so its pid is
    not the one computer use needs: list_windows gives that."""
    if hit.exe_stem == "applicationframehost":
        return (
            f" Its window_id is {hit.hwnd}. This is a hosted app. "
            "Use computer__list_windows to find the active window and pid before reading it."
        )
    return f" Its window: pid {hit.pid}, window_id {hit.hwnd}."


def _focus_if_running(entry_name: str, entry_target: str) -> str | None:
    """Bring an already-open window for ``entry_name`` forward; None if none is open."""
    hit = windows_apps.match_running_window(entry_name, entry_target, _safe_running_windows())
    if hit is None:
        return None
    if windows_apps.focus_window(hit.hwnd):
        return f"Brought {entry_name} to the front.{_window_of(hit)}"
    return (
        f"{entry_name} is already open, but Windows did not let SPA bring its window to the "
        f"front.{_window_of(hit)}"
    )


# How long a started app may take to show its window before SPA answers without it.
OPEN_SECONDS = 5.0


def _opened(entry_name: str, entry_target: str) -> str:
    """The window of an app just started, once it shows one ("" when it takes too long)."""
    until = time.monotonic() + OPEN_SECONDS
    while time.monotonic() < until:
        time.sleep(0.25)
        hit = windows_apps.match_running_window(entry_name, entry_target, _safe_running_windows())
        if hit is not None:
            return _window_of(hit)
    return ""


def _launch_app(a: dict[str, Any]) -> str:
    raw_name = str(a["name"]).strip()
    name = raw_name.lower().removesuffix(".exe")
    if not name or any(c in name for c in "\\/:"):
        raise ToolFailed(
            "Error: give the app's name as shown in the Start menu, not a path.",
            kind="INVALID_ARGS",
        )
    if windows_apps.is_blocked_app(name):
        raise ToolFailed(SHELL_REFUSAL, kind="PERMISSION_OR_LOCKED")
    if name in BUILTIN_APPS:
        focused = _focus_if_running(raw_name, BUILTIN_APPS[name])
        if focused is not None:
            return focused
        if exe := shutil.which(BUILTIN_APPS[name]):
            subprocess.Popen([exe])  # noqa: S603 - a fixed Windows program
            return f"Started {name}.{_opened(raw_name, BUILTIN_APPS[name])}"
    if sys.platform != "win32":
        raise ToolFailed(
            "Error: launching apps by name works on Windows only for now.",
            kind="ENVIRONMENT_MISSING",
        )
    catalog = _catalog()
    entry = catalog.get(name)
    if entry is None:
        partials = [e for k, e in sorted(catalog.items()) if name in k and "uninstall" not in k]
        if len(partials) > 1:
            non_shells = [e for e in partials if not windows_apps.is_blocked_app(e.name, e.target)]
            if not non_shells:
                raise ToolFailed(SHELL_REFUSAL, kind="PERMISSION_OR_LOCKED")
            listed = ", ".join(e.name for e in non_shells[:8])
            return (
                f"Several apps match '{raw_name}': {listed}. "
                "Call launch_app with the exact name, or ask the user which one."
            )
        entry = partials[0] if partials else None
    if entry is None:
        close = [
            e.name
            for k, e in sorted(catalog.items())
            if any(w in k for w in name.split())
            and not windows_apps.is_blocked_app(e.name, e.target)
        ][:8]
        if not close:
            scored = [
                (fuzzy_score(name, e.name), e.name)
                for e in catalog.values()
                if "uninstall" not in e.name.lower()
                and not windows_apps.is_blocked_app(e.name, e.target)
            ]
            scored = [(s, n) for s, n in scored if s >= FUZZY_THRESHOLD]
            scored.sort(key=lambda item: (-round(item[0], 3), item[1].casefold()))
            close = [n for _, n in scored[:8]]
        hint = f" Similar: {', '.join(close)}." if close else ""
        raise ToolFailed(
            f"Error: no app called {a['name']!r} is installed.{hint}", kind="ENVIRONMENT_MISSING"
        )
    if windows_apps.is_blocked_app(entry.name, entry.target):
        raise ToolFailed(
            SHELL_REFUSAL, kind="PERMISSION_OR_LOCKED"
        )  # e.g. "power" would match "Windows PowerShell"
    focused = _focus_if_running(entry.name, entry.target)
    if focused is not None:
        return focused
    if entry.kind == "packaged":
        if not windows_apps.valid_aumid(entry.target):
            raise ToolFailed(
                f"Error: cannot start {entry.name!r}: invalid app identifier.",
                kind="ENVIRONMENT_MISSING",
            )
        open_with_default_app(f"shell:AppsFolder\\{entry.target}")
    else:
        open_with_default_app(entry.target)
    started = f"Started {entry.name}.{_opened(entry.name, entry.target)}"
    browser = next((full for bid, full, _ in NAMED_BROWSERS if bid in entry.name.lower()), None)
    if browser is None:
        return started
    # Models started the browser for a site in it (routing check, 2026-12-05) and then had
    # no page: name the call that opens the site in it.
    return (
        f"{started} To open a website in it, call open_url with the site's address and "
        f"browser '{entry.name}' ({browser})."
    )


def listed_apps(result: str) -> list[str]:
    """Only catalog names actually listed in this task. Ignore queries and window captions."""
    lines = set(result.splitlines())
    return [
        entry.name
        for entry in (_TASK_CATALOG.get() or {}).values()
        if f"- {entry.name} (installed)" in lines or f"- {entry.name} (running)" in lines
    ]


def _find_app(a: dict[str, Any]) -> str:
    """Search running and installed apps; return the exact names ``launch_app`` accepts. When no
    app matches every word, fall back to any word and then closest spelling matches."""
    query = str(a.get("query") or "").strip()
    found = _apps_matching(query, every=True) or _apps_matching(query, every=False)
    fuzzy = [] if found or not query else _apps_fuzzy(query)
    if not found and not fuzzy:
        return f"No running or installed app matches '{query}'."
    if found:
        header = f"Apps matching '{query}':" if query else "Installed and running apps:"
        shown = found[:20]
    else:
        header = f"No exact match for '{query}'. Closest apps:"
        shown = fuzzy[:8]
    return (
        f"{header}\n"
        + "\n".join(shown)
        + "\nCall launch_app with the exact name to open or bring it to the front."
    )


def _apps_fuzzy(query: str) -> list[str]:
    """Closest running or installed apps when exact/substring search found nothing."""
    running = _safe_running_windows()
    catalog = _catalog() if sys.platform == "win32" else {}
    rows: list[tuple[float, int, str]] = []
    matched_hwnds: set[int] = set()
    for _, entry in sorted(catalog.items()):
        if "uninstall" in entry.name.lower() or windows_apps.is_blocked_app(
            entry.name, entry.target
        ):
            continue
        score = fuzzy_score(query, entry.name)
        if score < FUZZY_THRESHOLD:
            continue
        hit = windows_apps.match_running_window(entry.name, entry.target, running)
        if hit is not None:
            matched_hwnds.add(hit.hwnd)
            rows.append((score, 0, f"- {entry.name} (running)"))
        else:
            rows.append((score, 1, f"- {entry.name} (installed)"))

    for win in running:
        if win.hwnd in matched_hwnds or windows_apps.is_blocked_app(win.title, win.exe_stem):
            continue
        score = max(fuzzy_score(query, win.title), fuzzy_score(query, win.exe_stem))
        if score >= FUZZY_THRESHOLD:
            tag = f"{win.exe_stem}, running" if win.exe_stem else "running"
            rows.append((score, 0, f"- {win.title} ({tag})"))

    rows.sort(key=lambda item: (-round(item[0], 3), item[1], item[2].casefold()))
    return [line for _, _, line in rows]


def _apps_matching(query: str, *, every: bool) -> list[str]:
    q = query.casefold()
    q_words = [w for w in re.findall(r"\w+", q) if w]
    running = _safe_running_windows()
    catalog = _catalog() if sys.platform == "win32" else {}

    def matches(text: str) -> bool:
        if not q:
            return True
        low = text.casefold()
        if not every:
            return any(len(w) > 2 and w in low for w in q_words)
        return q in low or (bool(q_words) and all(w in low for w in q_words))

    rows: list[tuple[int, str]] = []  # (priority: 0=running, 1=installed, line)
    matched_hwnds: set[int] = set()
    for _, entry in sorted(catalog.items()):
        if "uninstall" in entry.name.lower() or windows_apps.is_blocked_app(
            entry.name, entry.target
        ):
            continue
        if not matches(entry.name):
            continue
        hit = windows_apps.match_running_window(entry.name, entry.target, running)
        if hit is not None:
            matched_hwnds.add(hit.hwnd)
            rows.append((0, f"- {entry.name} (running)"))
        else:
            rows.append((1, f"- {entry.name} (installed)"))

    for win in running:
        if win.hwnd in matched_hwnds or windows_apps.is_blocked_app(win.title, win.exe_stem):
            continue
        if matches(f"{win.title} {win.exe_stem}"):
            tag = f"{win.exe_stem}, running" if win.exe_stem else "running"
            rows.append((0, f"- {win.title} ({tag})"))

    rows.sort(key=lambda item: (item[0], item[1].casefold()))
    return [line for _, line in rows]


def _open_url_steer(latest: str, spa_browser: str | None) -> tuple[str, str] | None:
    """With browser use on, a site the user's latest message did not ask for in another
    browser goes to SPA's browser, where the model can read and use the page (2026-12-07)."""
    if not spa_browser or _named_browser_id(latest) not in (None, spa_browser):
        return None
    return (
        "Not opened: websites open in SPA's own browser, where you can read and use the page. "
        "Call browser_open with this address; to search on the site, type into its own search "
        "box. If the user wants it in their own browser, call open_url again.",
        "open_url:spa",
    )


def own_browser_steer(latest: str, spa_browser: str | None) -> tuple[str, str] | None:
    """The user's latest message asks for a site in their own browser, or in one they name
    that is not SPA's, and the model opens SPA's browser: both a small and a large model did
    that for "use mail from inside <browser>" (2026-12-14). The way there is open_url."""
    named = _named_browser_id(EMAIL_ADDRESS.sub(" ", latest))
    if named and named != spa_browser:
        short = next((name for bid, name, _ in NAMED_BROWSERS if bid == named), named)
        where, why = f" with browser '{named.capitalize()}'", f"the user asked for {short}"
    elif asks_own_browser(latest):
        where, why = "", "the user asked for their own browser"
    else:
        return None
    return (
        f"Not opened: {why}, not SPA's. Call open_url with this address{where}, then work in "
        "that window with computer use. If they really meant SPA's browser, call browser_open "
        "again.",
        "browser_open:own",
    )


def app_tools(spa_browser: Callable[[], str | None] = lambda: None) -> list[Tool]:
    """``spa_browser`` gives the id of SPA's browser while browser use is on, else None."""
    return [
        tool(
            "open_path",
            "Open a file or folder for the user in its usual program (like a double-click), "
            "e.g. a PowerPoint in PowerPoint. Use this when the user asks to open something; "
            "read_file only reads the text.",
            object_schema(["path"], path=text_param("Absolute path of the file or folder.")),
            risk="reversible",
            run=_open_path,
            side_effects=("apps",),
            companion_state="file_management",
            # Treated like a change for the policy: opening hands the file to a program.
            writes=arg_paths("path"),
            risk_for=path_risk,
            executes=lambda a: path_risk(a) == "destructive",
        ),
        tool(
            "open_url",
            "Open any website by its address in the user's own browser, or in the browser "
            "they name: 'in Brave' sets browser to 'Brave'.",
            object_schema(
                ["url"],
                url=text_param("http or https address."),
                browser=text_param(
                    "The browser the user named, e.g. 'Brave'; omit for their default."
                ),
            ),
            risk="sensitive",
            run=_open_url,
            steer=lambda a, words, latest: _open_url_steer(latest, spa_browser()),
            side_effects=("apps", "network"),
            companion_state="tool_use",
            data_egress="the browser sends the address to its website",
        ),
        tool(
            "find_app",
            "Search running and installed desktop apps by name (including Microsoft Store apps). "
            "Returns the exact names that launch_app accepts.",
            object_schema(["query"], query=text_param("Part of the app's name to search for.")),
            risk="read_only",
            run=_find_app,
            side_effects=("apps",),
            companion_state="tool_use",
        ),
        tool(
            "launch_app",
            "Start an installed desktop app by name, or bring it to the front if it is already "
            "open, e.g. 'Notepad' or 'Calculator'. Use find_app to search installed apps. Not for "
            "websites: a site, in any browser, goes to open_url.",
            object_schema(["name"], name=text_param("The app's name.")),
            risk="sensitive",
            run=_launch_app,
            steer=lambda a, words, latest: _launch_steer(a, words, latest, spa_browser()),
            side_effects=("apps",),
            companion_state="tool_use",
        ),
    ]
