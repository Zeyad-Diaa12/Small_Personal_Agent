# api/routers/

Focused JSON-RPC route groups split by domain (ADR-0013, ADR-0025):
- `common.py` — shared `checked()` error boundary turning user-facing errors into `RpcError`.
- `agent_rpc.py` — `state.get`, `instruction.*`, `approval.*`, `task.*`, `agent.*`, `chats.*`,
  `tasks.undo`.
- `settings_rpc.py` — `settings.*`, `approvals.set_mode`, `tools.list`, `audit.tail`.
- `memory_rpc.py` — `memory.*`, `profile.*`, `defaults.*`.
- `model_rpc.py` — `model.*`, `cloud.*`.
- `capabilities_rpc.py` — `computer.*`, `mcp.*`, `browser.*`, `skills.*`.

Each router declares only the minimal `Protocol` it needs (Interface Segregation Principle).
