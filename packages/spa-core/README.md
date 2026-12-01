# spa-core

The SPA agent core ([ADR-0024](../../docs/decisions/0024-first-preview-runtime.md)). The
companion starts it; you can also run it on its own with `uv run spa-core` (add `--dev` to
accept the Vite dev origin).

| Module | What it does |
|--------|--------------|
| `agent.py` | Controller (ADR-0016): model step → schema check → policy → approval → run → log, with a step budget, pause, cancel and kill switch |
| `policy.py` | Permission policy (ADR-0012): per-risk defaults, allowed folders, grants, off-limits folders |
| `tools.py` | Tool format with the `spa` block (ADR-0011) and built-in tools: files, web fetch/search, memory, time |
| `mcp_client.py` | User-configured MCP servers; their tools start as `risk: unknown` |
| `memory.py` | Notes in SQLite the user can see and delete; secrets refused (ADR-0018) |
| `model.py` | Starts and supervises `llama-server` (ADR-0024 §2) |
| `server.py` | ADR-0013 WebSocket: 127.0.0.1 only, token first, origin allowlist, limits |
| `documents.py` | Text for `read_file`: plain text, and Word, PowerPoint, Excel and OpenDocument files read with the standard library; binary files refused |
| `hardware.py` | Detects RAM, CPU and GPU (via `nvidia-smi` when present) and suggests Light / Balanced / High model setups per ADR-0003 tier |
| `audit.py`, `config.py`, `main.py` | Audit log, settings and data folder, entry point |

Files live in `%LOCALAPPDATA%\SPA` (`SPA_DATA_DIR` overrides): `config.json`,
`connection.json`, `audit.jsonl`, `memory.db`, `llama-server.log`.

**Context budget:** before every model call the request is fitted to the model's context
(`model.context` minus the answer's `max_tokens`): old turns are dropped first, then the
largest tool results of the task are cut. Tool results are kept short in the history. If
llama-server still reports an overflow, the size estimate is corrected from its count and the
call is retried once. Long files are read in parts (`read_file` `start`).

**Preview limits:** no computer use yet, PDFs cannot be read yet, no "Edit" choice on approval cards, memory search is
by keywords, and the web search tool scrapes DuckDuckGo's HTML page (it asks first, every time,
unless you grant it).

Tests: `uv run pytest packages/spa-core`.
