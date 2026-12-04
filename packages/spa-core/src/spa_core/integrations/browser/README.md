# integrations/browser/

SPA's own browser ([ADR-0040](../../../../../../docs/decisions/0040-browser-use.md)).

| File | What it does |
|---|---|
| `session.py` | `BrowserSession`: the installed Edge (else Chrome) with SPA's profile folder, on one Playwright thread; starts on first use and again after the user closes it; records sites the user visits while no task runs |

Tests drive a real Edge or Chrome, headless, against pages served on 127.0.0.1`; they never open
real websites.
