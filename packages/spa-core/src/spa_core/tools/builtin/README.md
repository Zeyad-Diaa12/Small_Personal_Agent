# tools/builtin/

Built-in tools, one module per family (files, documents, web, memory, clock). Each module
exports a `*_tools()` factory; `builtin_tools()` in `__init__.py` lists them all.

`skills.py` holds the skill tools (`use_skill`, `read_skill_file`, `run_skill_script`). They are
not in `builtin_tools()`: the app offers them only while a skill is turned on (ADR-0032).
An imported skill marks the chat as outside text until the user trusts its files, and a
skill's `allowed-tools` only takes tools away (ADR-0079).

`browser/` holds SPA's browser tools (`browser_open`, `browser_read`, `browser_click`,
`browser_type`, `browser_fill` and the deferred ones). They drive SPA's own browser profile (ADR-0042) through
`integrations/browser/` and are offered only while browser use is on (ADR-0040).
