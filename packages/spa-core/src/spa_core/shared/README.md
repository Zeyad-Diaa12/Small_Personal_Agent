# `spa_core.shared`

Foundation-layer utilities shared across `spa_core` packages (ADR-0025 note, 2026-12-06).

What belongs here:
- Pure functions, constants and small value helpers with **no upward imports** into any other
  `spa_core` package (not even `config/`).
- Path normalization (`paths.py`), URL host/domain parsing and hiding sign-in secrets in addresses (`urls.py`), what the user's message asks for and when a model says it cannot (`intents.py`), prompt-block tag
  shielding and string clipping (`text.py`), UTC timestamps (`clock.py`), which paths hold keys or
  credentials (`secret_paths.py`), and web-page action signal classifiers (`page_signals.py`), the words of a label in one form
  (`labels.py`) and country codes by name (`countries.py`).

What does **not** belong here:
- Policy decisions, file/network I/O, settings, or state.
