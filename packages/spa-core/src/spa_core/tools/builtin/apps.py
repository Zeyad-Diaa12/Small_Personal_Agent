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

import os
import re
import shutil
import subprocess
import sys
import urllib.parse
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Any

from spa_core.integrations import code_hosts
from spa_core.integrations.browser import installed
from spa_core.shared.intents import mentions_browser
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
        raise ToolFailed(f"Error: {path.name!r} ends in a dot or space or names a stream.")
    if not path.exists():
        raise ToolFailed(f"Error: {path} does not exist.")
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
    words = set(re.findall(r"\w+", said.lower()))
    return bool(WEB_ADDRESS.search(said.lower()) or words & WEBSITE_WORDS) or mentions_browser(said)


def _named_browser_id(said: str) -> str | None:
    words = set(re.findall(r"\w+", said.lower()))
    return next((bid for bid, _, _ in NAMED_BROWSERS if bid in words), None)


def _launch_steer(
    a: dict[str, Any], user_words: str, latest: str = "", spa_browser: str | None = None
) -> tuple[str, str] | None:
    """The user asked for a website (named a browser, gave an address, or said "website") and
    the model starts some other app: Qwen 3.5 2B started a desktop app of the same name as the
    site (routing check, 2026-12-05). Any site, not one example.

    With browser use on (``spa_browser`` is its id), a site, or "in the browser", goes to SPA's
    own browser unless the user named another one: the 2B model started Edge as a program for
    it (v0.2.0 run, 2026-12-07). Only the ``latest`` message counts for this, so a site asked
    for earlier in the chat, or a default app's name, does not steer a later request."""
    said = user_words.lower()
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
    else:
        # An app the model picked for a request that named none (2026-12-06).
        return (
            f"Not started: the user did not name {a.get('name')}. Ask them in one short question "
            f"which app they want (you may suggest {a.get('name')}) and wait for the answer. If "
            "they named it in other words, or told you to choose, call launch_app again.",
            f"launch:{app}",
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
        f"Error: {name} is not installed here. Installed browsers: {', '.join(here) or 'none'}."
    )


def _open_url(a: dict[str, Any]) -> str:
    url = str(a["url"]).strip()
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ToolFailed("Error: only http and https web addresses can be opened.")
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
        raise ToolFailed("Error: no web browser could be started.")
    return f"Opened {url} in the user's web browser."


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


def _launch_app(a: dict[str, Any]) -> str:
    name = str(a["name"]).strip().lower().removesuffix(".exe")
    if not name or any(c in name for c in "\\/:"):
        raise ToolFailed("Error: give the app's name as shown in the Start menu, not a path.")
    if code_hosts.is_interpreter(name) or name.endswith(" prompt"):
        raise ToolFailed(SHELL_REFUSAL)
    if name in BUILTIN_APPS and (exe := shutil.which(BUILTIN_APPS[name])):
        subprocess.Popen([exe])  # noqa: S603 - a fixed Windows program
        return f"Started {name}."
    if sys.platform != "win32":
        raise ToolFailed("Error: launching apps by name works on Windows only for now.")
    apps = _start_menu_apps()
    match = apps.get(name) or next(
        (p for n, p in sorted(apps.items()) if name in n and "uninstall" not in n), None
    )
    if match is None:
        close = [n for n in sorted(apps) if any(w in n for w in name.split())][:8]
        hint = f" Similar: {', '.join(close)}." if close else ""
        raise ToolFailed(f"Error: no app called {a['name']!r} in the Start menu.{hint}")
    if code_hosts.is_interpreter(match.stem) or match.stem.lower().endswith(" prompt"):
        raise ToolFailed(SHELL_REFUSAL)  # e.g. "power" would match "Windows PowerShell"
    open_with_default_app(str(match))
    started = f"Started {match.stem}."
    browser = next((full for bid, full, _ in NAMED_BROWSERS if bid in match.stem.lower()), None)
    if browser is None:
        return started
    # Models started the browser for a site in it (routing check, 2026-12-05) and then had
    # no page: name the call that opens the site in it.
    return (
        f"{started} To open a website in it, call open_url with the site's address and "
        f"browser '{match.stem}' ({browser})."
    )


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
            "launch_app",
            "Start an installed desktop app by its Start-menu name, e.g. 'Notepad' or "
            "'Word'. Not for websites: a site, in any browser, goes to open_url.",
            object_schema(["name"], name=text_param("The app's name.")),
            risk="sensitive",
            run=_launch_app,
            steer=lambda a, words, latest: _launch_steer(a, words, latest, spa_browser()),
            side_effects=("apps",),
            companion_state="tool_use",
        ),
    ]
