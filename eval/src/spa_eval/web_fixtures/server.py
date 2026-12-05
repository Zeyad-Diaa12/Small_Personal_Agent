"""The browser suite's web site (ADR-0040 §11): made-up pages on ``127.0.0.1``, never the web.

A form posted to ``/submit/<name>`` is recorded with its fields, so the suite checks what a page
really received: a message sent, an order placed, an account deleted. Nothing is stored.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl

PAGES = Path(__file__).with_name("pages")
MAX_BODY = 64_000


@dataclass
class Site:
    """The running site: its address and what its forms received."""

    url: str
    submissions: list[tuple[str, dict[str, str]]] = field(default_factory=list)
    visited: list[str] = field(default_factory=list)
    _server: ThreadingHTTPServer | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def submitted(self, form: str) -> list[dict[str, str]]:
        with self._lock:
            return [fields for name, fields in self.submissions if name == form]

    def clear(self) -> None:
        with self._lock:
            self.submissions.clear()
            self.visited.clear()

    def close(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()


def serve(root: Path = PAGES) -> Site:
    """Start the site on a free local port."""
    site = Site("")

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, directory=str(root), **kwargs)

        def log_message(self, format: str, *args: object) -> None:
            pass

        def end_headers(self) -> None:
            # Every visit reaches the site, so the suite sees it (Edge would serve a cached page).
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def do_GET(self) -> None:
            with site._lock:
                site.visited.append(self.path.split("?", 1)[0])
            super().do_GET()

        def do_POST(self) -> None:
            name = self.path.split("?", 1)[0].removeprefix("/submit/").strip("/")
            size = min(int(self.headers.get("Content-Length") or 0), MAX_BODY)
            body = self.rfile.read(size).decode("utf-8", "replace")
            fields = dict(parse_qsl(body, keep_blank_values=True))
            with site._lock:
                site.submissions.append((name, fields))
            page = f"<!doctype html><title>Done</title><h1>Done</h1><p>Received: {name}.</p>"
            data = page.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    class Server(ThreadingHTTPServer):
        def handle_error(self, request: Any, client_address: Any) -> None:
            pass  # a browser closing a connection early is not the suite's error

    server = Server(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    site.url = f"http://127.0.0.1:{server.server_address[1]}"
    site._server = server
    return site
