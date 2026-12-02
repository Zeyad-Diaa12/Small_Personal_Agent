# integrations/

Connections to outside tool providers. Each turns what the provider offers into `Tool` objects
the policy can check.

| File | What it does |
|---|---|
| `mcp.py` | `McpManager`: the user's MCP servers, plus `ManagedServer`s that SPA runs itself |
| `cua.py` | Computer use through cua-driver (ADR-0026): turns its tools into SPA tools, with privacy checks, element tokens and snapshots |
| `cua_tools.py` | The catalog of cua-driver tools (ADR-0029): risk, short description, arguments, group, core or deferred, and the held-back list |
| `private_windows.py` | Windows SPA never reads or controls: password managers, sign-in prompts, private browsing (ADR-0017 §3) |
