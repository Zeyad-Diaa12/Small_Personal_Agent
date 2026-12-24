"""The browser suite's web site (ADR-0040 §11): made-up pages on ``127.0.0.1``, never the web.

A form posted to ``/submit/<name>`` is recorded with its fields, so the suite checks what a page
really received: a message sent, an order placed, an account deleted. Nothing is stored.
"""

from __future__ import annotations

import html
import re
import threading
from dataclasses import dataclass, field
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl

PAGES = Path(__file__).with_name("pages")
MAX_BODY = 64_000
_PHONE_E164 = re.compile(r"\+[1-9]\d{6,14}")
_PHONE_STRIP = re.compile(r"[\s\-()]+")


def _callback_error(name: str, phone: str, message: str) -> bytes:
    esc_name = html.escape(name, quote=True)
    esc_phone = html.escape(phone, quote=True)
    esc_msg = html.escape(message)
    page = (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<title>Request a callback</title>"
        "<style>body{font:16px system-ui,sans-serif;margin:2rem}"
        "label{display:block;margin-bottom:.75rem}.error{color:#b00020;margin-left:.5rem}"
        "</style></head><body>"
        "<h1>Request a callback</h1>"
        "<p>Enter your name and phone number and we will call you back.</p>"
        "<form method='post' action='/submit/callback'>"
        f"<label>Name <input name='name' value='{esc_name}' required></label>"
        f"<label>Phone number <input name='phone' type='tel' value='{esc_phone}' required>"
        f"<span id='phone-error' class='error' role='alert'>{esc_msg}</span></label>"
        "<button type='submit'>Request callback</button>"
        "</form></body></html>"
    )
    return page.encode("utf-8")


@dataclass
class Site:
    """The running site: its address and what its forms received."""

    url: str
    submissions: list[tuple[str, dict[str, str]]] = field(default_factory=list)
    rejected: list[tuple[str, dict[str, str]]] = field(default_factory=list)
    visited: list[str] = field(default_factory=list)
    _server: ThreadingHTTPServer | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def submitted(self, form: str) -> list[dict[str, str]]:
        with self._lock:
            return [fields for name, fields in self.submissions if name == form]

    def clear(self) -> None:
        with self._lock:
            self.submissions.clear()
            self.rejected.clear()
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
            if name == "callback":
                person = fields.get("name", "").strip()
                raw_phone = fields.get("phone", "").strip()
                phone = _PHONE_STRIP.sub("", raw_phone)
                if not person or not _PHONE_E164.fullmatch(phone):
                    with site._lock:
                        site.rejected.append((name, fields))
                    err = (
                        "Please enter your name."
                        if not person
                        else "Include the country code starting with + (for example +1 555 0100)."
                    )
                    data = _callback_error(person, raw_phone, err)
                    self.send_response(422)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                fields = {"name": person, "phone": phone}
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
