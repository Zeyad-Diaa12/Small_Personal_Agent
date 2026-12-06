# tools/builtin/browser/

SPA's built-in browser tools (ADR-0040, ADR-0042):
- `runner.py` — `BrowserRunner` managing page reads, dialogs, downloads, element safety guards,
  and policy predicates (`page_private`, `site`, `pays_page`, `click_kind`, etc.).
- `navigation.py` — `browser_open`, `browser_read`, `browser_scroll`, `browser_back`,
  `browser_tabs`, `browser_wait`.
- `interaction.py` — `browser_click`, `browser_type`, `browser_select`, `browser_upload`.
- `__init__.py` — `browser_tools()` composing the full browser tool list.
