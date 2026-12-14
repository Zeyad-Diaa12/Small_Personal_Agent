# tools/builtin/browser/

SPA's built-in browser tools (ADR-0040, ADR-0042):
- `runner.py` — `BrowserRunner` managing page reads, dialogs, downloads, element safety guards,
  and policy predicates (`page_private`, `site`, `pays_page`, `click_kind`, etc.).
- `navigation.py` — `browser_open`, `browser_read`, `browser_scroll`, `browser_back`,
  `browser_tabs`, `browser_wait`.
- `interaction.py` — `browser_click`, `browser_type`, `browser_select`, `browser_upload`,
  `browser_fill`.
  Known consequential submissions share replay protection across Enter and clicks.
  List selection resolves a unique label or value first and reads the chosen value back.
- `form.py` — how `browser_fill` finds, fills and checks several fields (ADR-0069).
  Comboboxes require evidence that the offered choice was committed in the owning field.
- `vision.py` — optional bounded viewport capture for a difficult read (ADR-0070).
  Checks the document and geometry again after capture. Private pages, sensitive
  inputs, payments and frames are excluded. Numbers refer to the reader's controls.
- `__init__.py` — `browser_tools()` composing the full browser tool list.
