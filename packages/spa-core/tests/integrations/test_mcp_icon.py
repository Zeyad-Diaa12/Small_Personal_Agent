"""Offline tests for connected MCP server icon discovery and the OAuth callback page."""

from __future__ import annotations

import base64
import http.server
import socketserver
import threading
from types import SimpleNamespace

import anyio
import pytest
from spa_core.integrations import mcp_icon
from spa_core.shared.oauth_page import render_oauth_page

# Minimal valid 1x1 PNG bytes.
_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)
_ICO = b"\x00\x00\x01\x00\x01\x00\x01\x01\x00\x00\x01\x00\x18\x00\x00\x00"
_SVG = b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>"


def test_detect_raster_mime_accepts_raster_and_rejects_svg_and_oversized() -> None:
    assert mcp_icon.detect_raster_mime(_PNG) == "image/png"
    assert mcp_icon.detect_raster_mime(_ICO) == "image/x-icon"
    assert mcp_icon.detect_raster_mime(b"\xff\xd8\xff\xe0\x00\x10") == "image/jpeg"
    assert mcp_icon.detect_raster_mime(b"RIFF\x00\x00\x00\x00WEBP") == "image/webp"
    assert mcp_icon.detect_raster_mime(b"GIF89a\x01\x00") == "image/gif"
    assert mcp_icon.detect_raster_mime(_SVG) is None
    assert mcp_icon.detect_raster_mime(b"<html></html>") is None
    assert mcp_icon.detect_raster_mime(_PNG + b"\x00" * mcp_icon.MAX_ICON_BYTES) is None


def test_parent_origin_resolves_subdomains_but_skips_shared_suffixes() -> None:
    assert mcp_icon._parent_origin("https://connect.example.dev/mcp") == "https://example.dev"
    assert mcp_icon._parent_origin("https://example.dev/mcp") is None
    assert mcp_icon._parent_origin("https://demo.github.io/mcp") is None
    assert mcp_icon._parent_origin("https://demo.vercel.app/mcp") is None
    assert mcp_icon._parent_origin("http://127.0.0.1:8080/mcp") is None


def test_server_info_data_uri_prefers_light_raster_and_ignores_svg() -> None:
    png_b64 = base64.b64encode(_PNG).decode("ascii")
    ico_b64 = base64.b64encode(_ICO).decode("ascii")
    svg_b64 = base64.b64encode(_SVG).decode("ascii")
    info = SimpleNamespace(
        icons=[
            SimpleNamespace(src=f"data:image/svg+xml;base64,{svg_b64}", mime_type="image/svg+xml"),
            SimpleNamespace(
                src=f"data:image/x-icon;base64,{ico_b64}", mime_type="image/x-icon", theme="dark"
            ),
            SimpleNamespace(
                src=f"data:image/png;base64,{png_b64}", mime_type="image/png", theme="light"
            ),
        ]
    )
    out = anyio.run(lambda: mcp_icon.fetch_server_icon("http://127.0.0.1:1/mcp", info))
    assert out == f"data:image/png;base64,{png_b64}"


def test_fetch_server_icon_blocks_loopback_by_default_and_reads_origin_and_html_link() -> None:
    routes: dict[str, tuple[int, str, bytes]] = {
        "/": (200, "text/html", b"<html><head><link rel='icon' href='/custom.png'></head></html>"),
        "/custom.png": (200, "image/png", _PNG),
        "/bad.svg": (200, "image/svg+xml", _SVG),
    }

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            status, ctype, payload = routes.get(self.path, (404, "text/plain", b"nope"))
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:
            return

    with socketserver.TCPServer(("127.0.0.1", 0), Handler) as srv:
        port = srv.server_address[1]
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{port}"
            # Default SSRF guard refuses loopback URLs without making requests.
            assert anyio.run(lambda: mcp_icon.fetch_server_icon(f"{base}/mcp")) is None

            # With loopback allowed in tests, HTML <link rel="icon"> discovers /custom.png.
            got = anyio.run(lambda: mcp_icon.fetch_server_icon(f"{base}/mcp", allow_loopback=True))
            assert got is not None and got.startswith("data:image/png;base64,")

            # SVG icons advertised in server_info are skipped in favor of raster fallback.
            svg_only = SimpleNamespace(
                icons=[SimpleNamespace(src=f"{base}/bad.svg", mime_type="image/svg+xml")]
            )
            got_svg = anyio.run(
                lambda: mcp_icon.fetch_server_icon(f"{base}/mcp", svg_only, allow_loopback=True)
            )
            assert got_svg is not None and got_svg.startswith("data:image/png;base64,")
        finally:
            srv.shutdown()


@pytest.mark.parametrize("tone", ["ok", "warn", "error"])
def test_oauth_callback_page_is_self_contained_escaped_and_scrubs_query(tone: str) -> None:
    raw = render_oauth_page("Signed <in>", "Close & return", tone=tone)  # type: ignore[arg-type]
    text = raw.decode("utf-8")
    assert "Signed &lt;in&gt;" in text
    assert "Close &amp; return" in text
    assert "history.replaceState" in text
    no_ns = text.replace("http://www.w3.org/2000/svg", "")
    assert "http://" not in no_ns and "https://" not in no_ns
