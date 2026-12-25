# config/

The user's settings as typed, validated dataclasses (`settings.py`) and where they and the
other data files are kept (`store.py`). `replace_file` there swaps in a newly written file and
tries again for a moment when another program, such as a virus scanner, has the old one open.

`companion.py` holds the companion's settings, among them `shortcuts` (ADR-0062): SPA's keys in
one stored form (`Ctrl+Alt+Space`, `Esc`). The core checks only their structure (the companion's
`shortcuts.rs` has the full rules and shares a table of test cases with
`tests/config/test_shortcuts.py`). A changed key that doesn't fit is refused by `settings.patch`
and `settings.set`; a bad key in `config.json` falls back to its default with one log line, and
an old `summon_shortcut` is moved into `shortcuts.summon`.
