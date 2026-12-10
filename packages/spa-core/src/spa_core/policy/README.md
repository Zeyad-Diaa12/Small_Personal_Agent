# policy/

The permission policy (ADR-0012):
- `types.py` — `Decision`, `PolicyContext`, `PolicyRule`.
- `rules.py` — ordered, single-responsibility rule functions (`RULES`) evaluated top to bottom.
- `engine.py` — `decide`, `effective_risk`, `may_always_allow`, wiring `RULES` and tool steering.
- `paths.py`, `grants.py`, `private_text.py`, `danger.py` — path guards, user grants, private-text
  matching, and page-signal re-exports.
- `addresses.py` — finds email addresses and phone numbers, to spot one that came from nowhere
  (ADR-0055).
