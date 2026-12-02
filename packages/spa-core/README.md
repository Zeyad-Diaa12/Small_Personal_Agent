# spa-core

The SPA agent core ([ADR-0024](../../docs/decisions/0024-first-preview-runtime.md)). The
companion starts it; you can also run it on its own with `uv run spa-core` (add `--dev` to
accept the Vite dev origin).

Entry point: `spa_core.cli:main` (`spa-core`, or `python -m spa_core`). `app.py` builds every
service once (`Application`). Packages, top layer first; each imports only from lower layers
([ADR-0025](../../docs/decisions/0025-code-structure-and-layering.md),
[architecture](../../docs/architecture.md)):

| Package | What it does |
|---------|--------------|
| `api/` | ADR-0013 WebSocket (127.0.0.1 only, token first, origin allowlist, limits), the RPC handlers and `connection.json` |
| `agent/` | Controller (ADR-0016): model step → schema check → policy → approval → run → log, with a step budget, pause, cancel and kill switch; approvals, context budget, system prompt |
| `tools/` | Tool format with the `spa` block (ADR-0011), the registry, and built-in tools in `builtin/`: files and documents, opening files/web pages/apps, zip, web fetch/search/download (with the public-address guard), clipboard, system info and processes, memory, time, and `run_command` (always asks) |
| `integrations/` | MCP servers: the user's own (their tools start as `risk: unknown`) and computer use through cua-driver, which SPA manages (ADR-0026) |
| `policy/` | Permission policy (ADR-0012): per-risk defaults, allowed folders, grants, off-limits and secret paths |
| `runtime/` | Starts and supervises `llama-server` (ADR-0024 §2); detects RAM, CPU and GPU and suggests Light / Balanced / High model setups per ADR-0003 tier |
| `storage/` | Audit log; notes in SQLite the user can see and delete, secrets refused; past chats (ADR-0018) |
| `config/` | Settings and the data folder |

Files live in `%LOCALAPPDATA%\SPA` (`SPA_DATA_DIR` overrides): `config.json`,
`connection.json`, `audit.jsonl`, `memory.db`, `llama-server.log`.

**Context budget:** before every model call the request is fitted to the model's context
(`model.context` minus the answer's `max_tokens`): old turns are dropped first, then the
largest tool results of the task are cut. Tool results are kept short in the history. If
llama-server still reports an overflow, the size estimate is corrected from its count and the
call is retried once. Long files are read in parts (`read_file` `start`).

**Tool risks:** see the ADR-0012 note on action tools (opening executables and running commands
always ask, every time).

**Computer use:** off by default; turn it on in Settings → Computer use after installing
cua-driver yourself. See ADR-0026.

**Preview limits:** PDFs cannot be read yet, no "Edit" choice on approval cards, memory search is
by keywords, and the web search tool scrapes DuckDuckGo's HTML page (it asks first, every time,
unless you grant it).

Tests: `uv run pytest packages/spa-core` (one folder per package, shared fixtures in
`tests/conftest.py`).
