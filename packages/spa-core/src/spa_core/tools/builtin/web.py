"""Built-in web tools: fetch a page, search the web."""

from __future__ import annotations

import html
import re
import urllib.parse
import urllib.request
from typing import Any

from spa_core.tools.base import Tool, object_schema, text_param, tool
from spa_core.tools.builtin.files import MAX_READ_CHARS
from spa_core.tools.builtin.net_guard import public_get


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
        ),
    ]
