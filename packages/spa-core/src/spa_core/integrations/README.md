# integrations/

Connections to outside tool providers. Each turns what the provider offers into `Tool` objects
the policy can check.

| File | What it does |
|---|---|
| `mcp.py` | `McpManager`: the user's MCP servers, plus `ManagedServer`s that SPA runs itself |
| `cua.py` | Computer use through cua-driver (ADR-0026): privacy checks, allowlisted tools and arguments, risks, snapshots |
| `private_windows.py` | Windows SPA never reads or controls: password managers, sign-in prompts, private browsing (ADR-0017 §3) |
