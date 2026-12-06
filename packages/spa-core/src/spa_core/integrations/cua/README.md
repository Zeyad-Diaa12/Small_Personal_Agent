# integrations/cua/

Computer use through `cua-driver` (ADR-0017, ADR-0026, ADR-0029, ADR-0035, ADR-0038, ADR-0039):
- `constants.py` — protocol constants, argument docs, timeout/size limits, `CuaUnavailable`.
- `schema.py` — argument sanitization (`prepare`), `slim_schema`, `clip`, image decoding, step
  normalization.
- `predicates.py` — SPA policy predicates (`sends`, `sends_to`, `executes`, `reads`, `writes`,
  `supersedes`, `private_target`).
- `diffing.py` — post-action window diffing, waiting-dialog inspection, and hang recovery.
- `driver.py` — `CuaDriver` MCP adapter, label/coordinate grounding, and delivery fallbacks.
- `__init__.py` — binary discovery (`bundled_driver`, `find_driver`), `status()`, and public
  facade re-exports.
