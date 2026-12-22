# policy/

The permission policy (ADR-0012):
- `types.py` — `Decision`, `PolicyContext`, `PolicyRule`.
- `rules.py` — ordered, single-responsibility rule functions (`RULES`) evaluated top to bottom.
  Under Auto, an explicitly trusted gateway can receive a fixed, independently reconstructed
  capability lookup for the user's current request or its immediate clarification. Any extra
  fields, free text, session values or mismatched operation remove this narrow exception.
  Searches containing private data and the action itself are assessed separately.
- `engine.py` — `decide`, `effective_risk`, `may_always_allow`, `always_asks`, wiring `RULES` and
  tool steering.
- `paths.py`, `grants.py`, `private_text.py`, `danger.py` — path guards (off-limits, key files,
  startup files; the refused list is re-exported from `shared/secret_paths.py`), user grants,
  private-text and given-path matching, and page-signal re-exports.
- `addresses.py` — finds email addresses and phone numbers, to spot one that came from nowhere
  (ADR-0055).
