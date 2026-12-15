"""Offline, self-contained HTML callback page for local OAuth sign-in redirects (ADR-0068)."""

from __future__ import annotations

import html
from typing import Literal

Tone = Literal["ok", "warn", "error"]

# Tiny crisp SPA pixel-art emblem used as both inline SVG and favicon (zero external requests).
_EMBLEM_SVG = (
    "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16' shape-rendering='crispEdges'>"
    "<rect width='16' height='16' fill='#1f2a44'/>"
    "<rect x='1' y='1' width='14' height='14' fill='none' stroke='#f5c84c' stroke-width='1'/>"
    "<rect x='4' y='4' width='8' height='7' fill='#f9f6ee'/>"
    "<rect x='5' y='6' width='2' height='2' fill='#1f2a44'/>"
    "<rect x='9' y='6' width='2' height='2' fill='#1f2a44'/>"
    "<rect x='6' y='9' width='4' height='1' fill='#1f2a44'/>"
    "<rect x='3' y='12' width='10' height='2' fill='#f5c84c'/>"
    "</svg>"
)

_STATUS_ICONS: dict[Tone, tuple[str, str, str]] = {
    "ok": (
        "#1f6f4a",
        "#e6f6ee",
        "<path d='M5 10.5l3 3 7-7' fill='none' stroke='currentColor' stroke-width='2.4' "
        "stroke-linecap='square'/>",
    ),
    "warn": (
        "#9a6200",
        "#fff4d6",
        "<path d='M10 5v6m0 3.2v.4' fill='none' stroke='currentColor' stroke-width='2.4' "
        "stroke-linecap='square'/>",
    ),
    "error": (
        "#b42318",
        "#fdecec",
        "<path d='M6 6l8 8m0-8l-8 8' fill='none' stroke='currentColor' stroke-width='2.4' "
        "stroke-linecap='square'/>",
    ),
}

_FAVICON_DATA = (
    "data:image/svg+xml,"
    "%3Csvg%20xmlns%3D'http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg'%20viewBox%3D'0%200%2016%2016'%20"
    "shape-rendering%3D'crispEdges'%3E"
    "%3Crect%20width%3D'16'%20height%3D'16'%20fill%3D'%231f2a44'%2F%3E"
    "%3Crect%20x%3D'1'%20y%3D'1'%20width%3D'14'%20height%3D'14'%20fill%3D'none'%20"
    "stroke%3D'%23f5c84c'%20stroke-width%3D'1'%2F%3E"
    "%3Crect%20x%3D'4'%20y%3D'4'%20width%3D'8'%20height%3D'7'%20fill%3D'%23f9f6ee'%2F%3E"
    "%3Crect%20x%3D'5'%20y%3D'6'%20width%3D'2'%20height%3D'2'%20fill%3D'%231f2a44'%2F%3E"
    "%3Crect%20x%3D'9'%20y%3D'6'%20width%3D'2'%20height%3D'2'%20fill%3D'%231f2a44'%2F%3E"
    "%3Crect%20x%3D'6'%20y%3D'9'%20width%3D'4'%20height%3D'1'%20fill%3D'%231f2a44'%2F%3E"
    "%3Crect%20x%3D'3'%20y%3D'12'%20width%3D'10'%20height%3D'2'%20fill%3D'%23f5c84c'%2F%3E"
    "%3C%2Fsvg%3E"
)


def render_oauth_page(title: str, text: str, *, tone: Tone = "ok") -> bytes:
    """Render a self-contained SPA callback page with zero external requests."""
    safe_title = html.escape(title, quote=True)
    safe_text = html.escape(text, quote=True)
    accent, tint, glyph = _STATUS_ICONS.get(tone, _STATUS_ICONS["ok"])
    badge_label = {"ok": "Connected", "warn": "Cancelled", "error": "Needs retry"}.get(
        tone, "Connected"
    )
    doc = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>{safe_title} — SPA</title>
<link rel="icon" href="{_FAVICON_DATA}">
<style>
  *{{box-sizing:border-box}}
  html,body{{height:100%;margin:0}}
  body{{
    display:grid;place-items:center;padding:24px;
    background:#f4efe2;
    background-image:radial-gradient(#e5dcc6 1px,transparent 1px);
    background-size:18px 18px;
    color:#1f2a44;
    font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
  }}
  .card{{
    width:min(440px,100%);
    background:#fffdf7;
    border:2px solid #1f2a44;
    box-shadow:6px 6px 0 rgba(31,42,68,.24);
    overflow:hidden;
  }}
  .head{{
    display:flex;align-items:center;gap:12px;
    padding:14px 18px;
    background:#1f2a44;color:#fff;
    border-bottom:2px solid #f5c84c;
  }}
  .emblem{{
    width:36px;height:36px;flex:none;
    display:grid;place-items:center;
    border:2px solid #f5c84c;background:#1f2a44;
  }}
  .emblem svg{{width:32px;height:32px;display:block}}
  .brand b{{display:block;font-size:14px;letter-spacing:.03em;text-transform:uppercase}}
  .brand span{{display:block;font-size:12px;color:#c9d1e6}}
  .body{{padding:22px 20px 18px}}
  .status{{display:flex;align-items:center;gap:12px;margin-bottom:12px}}
  .mark{{
    width:36px;height:36px;flex:none;
    display:grid;place-items:center;
    background:{tint};color:{accent};
    border:2px solid {accent};
  }}
  .mark svg{{width:20px;height:20px;display:block}}
  .pill{{
    display:inline-block;margin-bottom:4px;padding:1px 7px;
    font-size:11px;font-weight:700;letter-spacing:.05em;text-transform:uppercase;
    background:{tint};color:{accent};border:1px solid {accent};
  }}
  h1{{margin:0;font-size:20px;line-height:1.25;color:#1f2a44}}
  p{{margin:0;color:#4a556f;font-size:14.5px}}
  .foot{{
    display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;
    padding:12px 20px 16px;
    border-top:2px solid #ebe3cf;background:#f9f6ee;
  }}
  .hint{{font-size:12px;color:#667085}}
  button{{
    appearance:none;cursor:pointer;
    padding:7px 14px;
    font:700 13px/1.2 inherit;
    color:#1f2a44;background:#f5c84c;
    border:2px solid #1f2a44;
    box-shadow:2px 2px 0 #1f2a44;
  }}
  button:hover{{background:#f9d66f}}
  button:active{{transform:translate(1px,1px);box-shadow:1px 1px 0 #1f2a44}}
</style>
</head>
<body>
  <main class="card" role="main">
    <header class="head">
      <div class="emblem" aria-hidden="true">{_EMBLEM_SVG}</div>
      <div class="brand">
        <b>SPA</b>
        <span>Small Personal Agent</span>
      </div>
    </header>
    <section class="body">
      <div class="status">
        <span class="mark" aria-hidden="true">
          <svg viewBox="0 0 20 20">{glyph}</svg>
        </span>
        <div>
          <span class="pill">{badge_label}</span>
          <h1>{safe_title}</h1>
        </div>
      </div>
      <p>{safe_text}</p>
    </section>
    <footer class="foot">
      <span class="hint" id="hint">Return to SPA to continue.</span>
      <button type="button" id="close-btn">Close tab</button>
    </footer>
  </main>
  <script>
    try {{
      if (window.location.search || window.location.hash) {{
        window.history.replaceState(null, "", window.location.pathname);
      }}
    }} catch (_) {{}}
    document.getElementById("close-btn").addEventListener("click", function () {{
      window.close();
      var hint = document.getElementById("hint");
      if (hint) hint.textContent = "Your browser kept this tab open — press Ctrl+W to close it.";
    }});
  </script>
</body>
</html>
"""
    return doc.encode("utf-8")
