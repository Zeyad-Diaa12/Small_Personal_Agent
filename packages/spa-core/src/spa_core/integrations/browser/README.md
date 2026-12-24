# integrations/browser/

SPA's own browser ([ADR-0040](../../../../../../docs/decisions/0040-browser-use.md)).

| File | What it does |
|---|---|
| `session.py` | `BrowserSession`: the browser the user chose (Edge, Chrome or Brave, ADR-0042) with SPA's profile folder for it, on one Playwright thread; starts on first use and again after the user closes it; records sites the user visits while no task runs |
| `installed.py` | Which browser SPA drives (ADR-0042): Edge, Chrome or Brave found through Windows' App Paths, and SPA's own profile folder for each |
| `reader.js` | Runs in each frame: scans up to 2,000 visible controls (ADR-0076), ranks the 200 shown (query match, open dialog, active form, viewport, page order), runs an unlimited light safety pass for password/card/signin/captcha, exposes `personCanSee`, and numbers elements in `data-spa-n`. Adapted from browser-use 0.1.48 (MIT, notice in the file) |
| `reader.py` | `read`, `only` (word matching, all words first), `format_view` (counts, required/invalid marks, or what changed) and `locate` (missing or duplicate numbers raise `StaleRead`); `PERSON_CAN_SEE`; `on_top` says what covers an element; falls back to Playwright's accessibility snapshot |
| `cookies.py` | Which sites keep cookies in SPA's profile, and signing out of one (ADR-0050); reads only the site and the count, never a value |

Tests drive a real Edge or Chrome, headless, against pages served on 127.0.0.1`; they never open
real websites.
