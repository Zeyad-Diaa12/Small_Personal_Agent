"""Tool descriptions (ADR-0011) and the built-in tools.

Built-in tools are plain Python functions (ADR-0011 §3) that act on the real machine; every
call goes through the permission policy first (``policy.py``). Results are data for the model,
never instructions (ADR-0011 §6).
"""

from __future__ import annotations

import html
import ipaddress
import re
import shutil
import socket
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from spa_model import ToolSpec

from spa_core.documents import NotText, read_text
from spa_core.memory import Memory, MemoryRefused

RISKS = ("read_only", "reversible", "sensitive", "destructive", "unknown")
MAX_READ_CHARS = 12_000  # about 3,000-4,000 tokens
MAX_FETCH_BYTES = 1_000_000
USER_AGENT = "SPA/0.1 (local personal agent)"


class ToolFailed(Exception):
    """A tool ran but could not do what was asked; the message goes back to the model."""


@dataclass
class Tool:
    """A tool with its ``spa`` block (ADR-0011 §1)."""

    spec: ToolSpec
    risk: str
    run: Callable[[dict[str, Any]], str]
    side_effects: tuple[str, ...] = ()
    companion_state: str = "tool_use"
    data_egress: str | None = None
    source: str = "builtin"  # "builtin" or the MCP server name
    # Asks every time, with "allow once" only (e.g. memory writes, which persist).
    always_ask: bool = False
    # Paths the call would change (for allowed areas, ADR-0012 §3).
    writes: Callable[[dict[str, Any]], list[str]] = field(default=lambda a: [])
    # Paths the call would read (checked against off-limits folders).
    reads: Callable[[dict[str, Any]], list[str]] = field(default=lambda a: [])
    # A higher risk for particular arguments, e.g. overwriting an existing file.
    risk_for: Callable[[dict[str, Any]], str | None] = field(default=lambda a: None)

    @property
    def name(self) -> str:
        return self.spec.name

    def describe(self) -> dict[str, Any]:
        return {
            **self.spec.to_mcp(),
            "spa": {
                "risk": self.risk,
                "side_effects": list(self.side_effects),
                "data_egress": self.data_egress,
                "companion_state": self.companion_state,
                "source": self.source,
            },
        }


def _obj(required: list[str], **props: Any) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": required}


def _s(description: str) -> dict[str, str]:
    return {"type": "string", "description": description}


def _path(value: str) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise ToolFailed(f"Error: use an absolute path, got {value!r}.")
    return path


def _exists_then(risk: str, *keys: str) -> Callable[[dict[str, Any]], str | None]:
    def check(a: dict[str, Any]) -> str | None:
        for key in keys:
            if key in a:
                p = Path(str(a[key])).expanduser()
                if key == "destination" and p.is_dir() and "source" in a:
                    p = p / Path(str(a["source"])).name
                if p.is_file():
                    return risk
        return None

    return check


# ---- files ----------------------------------------------------------------------------------
def _list_files(a: dict[str, Any]) -> str:
    folder = _path(a["path"])
    if not folder.is_dir():
        raise ToolFailed(f"Error: folder not found: {folder}")
    entries = sorted(folder.iterdir(), key=lambda p: (not p.is_dir(), p.name.casefold()))
    lines = [f"{p.name}{'/' if p.is_dir() else ''}" for p in entries[:500]]
    if len(entries) > 500:
        lines.append(f"... and {len(entries) - 500} more")
    return "\n".join(lines) or "(empty folder)"


def _read_file(a: dict[str, Any]) -> str:
    path = _path(a["path"])
    if not path.is_file():
        raise ToolFailed(f"Error: file not found: {path}")
    try:
        text = read_text(path)
    except NotText as exc:
        raise ToolFailed(f"Error: {exc}") from exc
    except OSError as exc:
        raise ToolFailed(f"Error: cannot read {path}: {exc.strerror}") from exc
    if not text.strip():
        return "(the file has no text)"
    start = max(0, int(a.get("start") or 0))
    end = start + MAX_READ_CHARS
    part = text[start:end]
    if start or end < len(text):
        more = f" To read on, call read_file again with start={end}." if end < len(text) else ""
        part += f"\n... [characters {start}-{min(end, len(text))} of {len(text)}.{more}]"
    return part


def _search_files(roots: Callable[[], list[str]]) -> Callable[[dict[str, Any]], str]:
    def run(a: dict[str, Any]) -> str:
        words = a["query"].casefold().split()
        bases = [_path(a["folder"])] if a.get("folder") else [Path(r) for r in roots()]
        hits: list[str] = []
        for base in bases:
            if not base.is_dir():
                continue
            for p in base.rglob("*"):
                if all(w in p.name.casefold() for w in words):
                    hits.append(str(p))
                    if len(hits) >= 100:
                        return "\n".join(hits) + "\n... (first 100 matches)"
        return "\n".join(hits) or "No matching files."

    return run


def _write_file(a: dict[str, Any]) -> str:
    path = _path(a["path"])
    if not path.parent.is_dir():
        raise ToolFailed(f"Error: folder not found: {path.parent}. Create it first.")
    path.write_text(a["content"], encoding="utf-8")
    return f"Wrote {len(a['content'])} characters to {path}."


def _append_to_file(a: dict[str, Any]) -> str:
    path = _path(a["path"])
    if not path.is_file():
        raise ToolFailed(f"Error: file not found: {path}")
    with path.open("a", encoding="utf-8") as f:
        f.write(a["text"])
    return f"Appended to {path}."


def _create_folder(a: dict[str, Any]) -> str:
    path = _path(a["path"])
    path.mkdir(parents=True, exist_ok=True)
    return f"Folder ready: {path}"


def _target(a: dict[str, Any]) -> tuple[Path, Path]:
    source, dest = _path(a["source"]), _path(a["destination"])
    if not source.exists():
        raise ToolFailed(f"Error: not found: {source}")
    if dest.is_dir():
        dest = dest / source.name
    if not dest.parent.is_dir():
        raise ToolFailed(f"Error: folder not found: {dest.parent}")
    return source, dest


def _copy_file(a: dict[str, Any]) -> str:
    source, dest = _target(a)
    if source.is_dir():
        raise ToolFailed("Error: copy_file copies files, not folders.")
    shutil.copy2(source, dest)
    return f"Copied to {dest}."


def _move_file(a: dict[str, Any]) -> str:
    source, dest = _target(a)
    shutil.move(source, dest)
    return f"Moved to {dest}."


def _delete_file(a: dict[str, Any]) -> str:
    path = _path(a["path"])
    if path.is_dir():
        raise ToolFailed("Error: delete_file deletes single files only, not folders.")
    if not path.is_file():
        raise ToolFailed(f"Error: file not found: {path}")
    path.unlink()
    return f"Deleted {path}."


# ---- web ------------------------------------------------------------------------------------
def _html_to_text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style|noscript|svg).*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h\d|tr)>", "\n", raw)
    text = html.unescape(re.sub(r"<[^>]+>", " ", raw))
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def check_public_url(url: str) -> None:
    """Only public http(s) hosts: never this computer or the local network (SSRF)."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ToolFailed("Error: only http and https URLs can be fetched.")
    try:
        infos = socket.getaddrinfo(parsed.hostname, parsed.port or 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ToolFailed(f"Error: cannot resolve {parsed.hostname}") from exc
    for info in infos:
        ip = ipaddress.ip_address(str(info[4][0]).split("%")[0])
        if not ip.is_global or ip.is_multicast:
            raise ToolFailed(
                f"Error: {parsed.hostname} points to a local or private address; SPA only "
                "fetches public websites."
            )


class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
    max_redirections = 5

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        check_public_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_CheckedRedirects)


def _get(url: str) -> str:
    check_public_url(url)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})  # noqa: S310
    try:
        with _OPENER.open(request, timeout=20) as response:
            body = response.read(MAX_FETCH_BYTES)
            charset = response.headers.get_content_charset() or "utf-8"
    except OSError as exc:
        raise ToolFailed(f"Error: could not fetch {url}: {exc}") from exc
    return body.decode(charset, errors="replace")


def _fetch_url(a: dict[str, Any]) -> str:
    text = _html_to_text(_get(a["url"]))
    return text[:MAX_READ_CHARS] or "(the page has no text)"


def _web_search(a: dict[str, Any]) -> str:
    url = "https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": a["query"]})
    page = _get(url)
    results = []
    for m in re.finditer(
        r'(?s)class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>.*?class="result__snippet"[^>]*>(.*?)</',
        page,
    ):
        href = html.unescape(m.group(1))
        target = urllib.parse.parse_qs(urllib.parse.urlparse(href).query).get("uddg", [href])[0]
        results.append(f"{_html_to_text(m.group(2))}\n{target}\n{_html_to_text(m.group(3))}")
        if len(results) >= 6:
            break
    return "\n\n".join(results) or "No results."


# ---- memory and time ------------------------------------------------------------------------
def _remember(memory: Memory) -> Callable[[dict[str, Any]], str]:
    def run(a: dict[str, Any]) -> str:
        try:
            note_id = memory.remember(a["text"])
        except MemoryRefused as exc:
            raise ToolFailed(f"Error: {exc}") from exc
        return f"Remembered (note {note_id})."

    return run


def _recall(memory: Memory) -> Callable[[dict[str, Any]], str]:
    def run(a: dict[str, Any]) -> str:
        notes = memory.search(a.get("query", ""))
        return "\n".join(f"- {n['text']}" for n in notes) or "Nothing remembered about that."

    return run


def _now(a: dict[str, Any]) -> str:
    return datetime.now().astimezone().strftime("%A %Y-%m-%d %H:%M %Z")


def builtin_tools(memory: Memory, search_roots: Callable[[], list[str]]) -> list[Tool]:
    def one(key: str) -> Callable[[dict[str, Any]], list[str]]:
        return lambda a: [str(a[key])] if key in a else []

    def both(a: dict[str, Any]) -> list[str]:
        return [str(a[k]) for k in ("source", "destination") if k in a]

    def t(name: str, description: str, schema: dict[str, Any], **kw: Any) -> Tool:
        return Tool(spec=ToolSpec(name, description, schema), **kw)

    path = _s("Absolute path.")
    return [
        t(
            "get_time",
            "Get the current local date and time.",
            _obj([]),
            risk="read_only",
            run=_now,
            companion_state="thinking",
        ),
        t(
            "list_files",
            "List the files and folders in one folder.",
            _obj(["path"], path=path),
            risk="read_only",
            run=_list_files,
            side_effects=("filesystem",),
            companion_state="file_management",
            reads=one("path"),
        ),
        t(
            "read_file",
            "Read the text of a file: plain text, code, Word (.docx), PowerPoint (.pptx), "
            "Excel (.xlsx) or OpenDocument. Long files come in parts; use start to read on.",
            _obj(
                ["path"],
                path=path,
                start={"type": "integer", "minimum": 0, "description": "Character to start at."},
            ),
            risk="read_only",
            run=_read_file,
            side_effects=("filesystem",),
            companion_state="file_management",
            reads=one("path"),
        ),
        t(
            "search_files",
            "Find files by name in the user's allowed folders, or in one folder.",
            _obj(
                ["query"],
                query=_s("Words in the file name."),
                folder=_s("Optional folder to search in."),
            ),
            risk="read_only",
            run=_search_files(search_roots),
            side_effects=("filesystem",),
            companion_state="searching",
            reads=one("folder"),
        ),
        t(
            "write_file",
            "Create or overwrite a text file. The folder must exist.",
            _obj(["path", "content"], path=path, content=_s("The full text.")),
            risk="reversible",
            run=_write_file,
            side_effects=("filesystem",),
            companion_state="file_management",
            writes=one("path"),
            risk_for=_exists_then("destructive", "path"),
        ),
        t(
            "append_to_file",
            "Add text to the end of an existing text file.",
            _obj(["path", "text"], path=path, text=_s("Text to add.")),
            risk="reversible",
            run=_append_to_file,
            side_effects=("filesystem",),
            companion_state="file_management",
            writes=one("path"),
        ),
        t(
            "create_folder",
            "Create a folder (and missing parent folders).",
            _obj(["path"], path=path),
            risk="reversible",
            run=_create_folder,
            side_effects=("filesystem",),
            companion_state="file_management",
            writes=one("path"),
        ),
        t(
            "copy_file",
            "Copy a file into a folder or to a new path; the original stays.",
            _obj(["source", "destination"], source=path, destination=_s("Folder or path.")),
            risk="reversible",
            run=_copy_file,
            side_effects=("filesystem",),
            companion_state="file_management",
            writes=one("destination"),
            reads=one("source"),
            risk_for=_exists_then("destructive", "destination"),
        ),
        t(
            "move_file",
            "Move or rename a file or folder.",
            _obj(["source", "destination"], source=path, destination=_s("Folder or path.")),
            risk="reversible",
            run=_move_file,
            side_effects=("filesystem",),
            companion_state="file_management",
            writes=both,
            risk_for=_exists_then("destructive", "destination"),
        ),
        t(
            "delete_file",
            "Delete one file permanently.",
            _obj(["path"], path=path),
            risk="destructive",
            run=_delete_file,
            side_effects=("filesystem",),
            companion_state="file_management",
            writes=one("path"),
        ),
        t(
            "fetch_url",
            "Download a web page and return its text.",
            _obj(["url"], url=_s("http or https URL.")),
            risk="sensitive",
            run=_fetch_url,
            side_effects=("network",),
            companion_state="searching",
            data_egress="the URL is sent to its website",
        ),
        t(
            "web_search",
            "Search the web; returns titles, URLs and snippets.",
            _obj(["query"], query=_s("Search query.")),
            risk="sensitive",
            run=_web_search,
            side_effects=("network",),
            companion_state="searching",
            data_egress="the query is sent to DuckDuckGo",
        ),
        t(
            "remember",
            "Save a short note about the user for later (never passwords or keys).",
            _obj(["text"], text=_s("What to remember.")),
            risk="reversible",
            run=_remember(memory),
            always_ask=True,
            side_effects=("memory",),
            companion_state="thinking",
        ),
        t(
            "recall",
            "Look up notes saved earlier.",
            _obj([], query=_s("What to look for.")),
            risk="read_only",
            run=_recall(memory),
            side_effects=("memory",),
            companion_state="thinking",
        ),
    ]
