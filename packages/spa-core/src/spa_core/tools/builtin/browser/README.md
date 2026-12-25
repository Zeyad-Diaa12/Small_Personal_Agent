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
- `profile.py` — `browser_fill_profile` (ADR-0077): which field takes which saved detail, the plan the
  user is asked about, and what is logged. Only names, never a value. `Offer` is the line above a page
  that says which saved details fit its empty fields, while the running task may use the tool.
- `profile_fill.py` — carries out that plan: reads and judges each field again right before typing,
  and stops when the address, the page, the profile or the task changed.
- `covering.py` — the one place every result, error and prepared call passes before it leaves the
  browser tools, with the user's details hidden (`integrations/browser/veil.py`). While there is
  something to hide, searching the page or waiting for a word is no way to test a guess: both run
  over the hidden text.
- `vision.py` — optional bounded viewport capture for a difficult read (ADR-0070).
  Checks the document and geometry again after capture. Private pages, sensitive
  inputs, payments and frames are excluded, and pages that show a saved detail (ADR-0077).
  Numbers refer to the reader's controls.
- `__init__.py` — `browser_tools()` composing the full browser tool list, and `browser_tools_now()`,
  which adds `browser_fill_profile` while the user has saved details.
