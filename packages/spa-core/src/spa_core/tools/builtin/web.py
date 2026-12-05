"""Built-in web tools: fetch a page, search the web."""

from __future__ import annotations

import html
import re
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from spa_core.policy.danger import host_of
from spa_core.tools.base import (
    Tool,
    ToolFailed,
    absolute_path,
    arg_paths,
    finish_staged_file,
    object_schema,
    riskier_if_exists,
    text_param,
    tool,
)
from spa_core.tools.builtin.files import MAX_READ_CHARS
from spa_core.tools.builtin.net_guard import public_get, public_open

MAX_DOWNLOAD_BYTES = 500 * 1024**2


# ---- web ------------------------------------------------------------------------------------
def _html_to_text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style|noscript|svg).*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h\d|tr)>", "\n", raw)
    text = html.unescape(re.sub(r"<[^>]+>", " ", raw))
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def _fetch_url(a: dict[str, Any]) -> str:
    text = _html_to_text(public_get(a["url"]))
    return text[:MAX_READ_CHARS] or "(the page has no text)"


def _web_search(a: dict[str, Any]) -> str:
    url = "https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": a["query"]})
    page = public_get(url)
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


def _download_destination(a: dict[str, Any]) -> dict[str, Any]:
    url = str(a["url"])
    dest = absolute_path(str(a["destination"]))
    if dest.is_dir():
        name = Path(urllib.parse.urlparse(url).path).name or "download"
        dest = dest / name
    dest = dest.resolve()
    return {**a, "destination": str(dest), "_prepared": True, "_overwrite": dest.is_file()}


def _download_file(a: dict[str, Any]) -> str:
    if not a.get("_prepared"):
        a = _download_destination(a)
    url = str(a["url"])
    dest = Path(a["destination"])
    size = 0
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as stash:
        part = Path(stash.name)
    try:
        with public_open(url, timeout=60) as response, part.open("wb") as out:
            while chunk := response.read(1024 * 256):
                size += len(chunk)
                if size > MAX_DOWNLOAD_BYTES:
                    raise ToolFailed("Error: the download is larger than 500 MB; stopped.")
                out.write(chunk)
        finish_staged_file(part, dest, replace=a["_overwrite"])
    finally:
        part.unlink(missing_ok=True)
    return f"Saved {dest} ({size / 1024**2:.1f} MB). It was not opened or run."


def web_tools() -> list[Tool]:
    return [
        tool(
            "fetch_url",
            "Download a web page and return its text.",
            object_schema(["url"], url=text_param("http or https URL.")),
            risk="sensitive",
            run=_fetch_url,
            side_effects=("network",),
            companion_state="searching",
            data_egress="the URL is sent to its website",
            untrusted=True,
            # Named so "this task" can cover one site (ADR-0041): not a card for every page.
            sends_to=lambda a: f"site:{host_of(str(a.get('url', '')))}",
        ),
        tool(
            "web_search",
            "Search the web; returns titles, URLs and snippets.",
            object_schema(["query"], query=text_param("Search query.")),
            risk="sensitive",
            run=_web_search,
            side_effects=("network",),
            companion_state="searching",
            data_egress="the query is sent to DuckDuckGo",
            untrusted=True,
            sends_to=lambda a: "site:duckduckgo.com",
            typed=lambda a: a.get("query"),
        ),
        tool(
            "download_file",
            "Download a file from the web and save it (it is not opened or run).",
            object_schema(
                ["url", "destination"],
                url=text_param("http or https URL."),
                destination=text_param("Folder or file path to save to."),
            ),
            risk="sensitive",
            run=_download_file,
            prepare=_download_destination,
            side_effects=("network", "filesystem"),
            companion_state="searching",
            data_egress="the URL is sent to its website",
            writes=arg_paths("destination"),
            risk_for=riskier_if_exists("destructive", "destination"),
        ),
    ]
