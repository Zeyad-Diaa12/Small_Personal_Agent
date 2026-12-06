# integrations/browser/

SPA's own browser ([ADR-0040](../../../../../../docs/decisions/0040-browser-use.md)).

| File | What it does |
|---|---|
| `session.py` | `BrowserSession`: the browser the user chose (Edge, Chrome or Brave, ADR-0042) with SPA's profile folder for it, on one Playwright thread; starts on first use and again after the user closes it; records sites the user visits while no task runs |
| `installed.py` | Which browser SPA drives (ADR-0042): Edge, Chrome or Brave found through Windows' App Paths, and SPA's own profile folder for each |
| `reader.js` | Runs in each frame: the elements a person can act on, numbered in a `data-spa-n` attribute that never repeats, and the visible text. Adapted from browser-use 0.1.48 (MIT, notice in the file) |
| `reader.py` | `read`, `format_view` (everything, or what changed) and `locate` (refuses a number that is gone); falls back to Playwright's accessibility snapshot |

Tests drive a real Edge or Chrome, headless, against pages served on 127.0.0.1`; they never open
real websites.
