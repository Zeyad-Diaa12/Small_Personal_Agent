# api/routers/

Focused JSON-RPC route groups split by domain (ADR-0013, ADR-0025):
- `common.py` — shared `checked()` error boundary turning user-facing errors into `RpcError`.
- `agent_rpc.py` — `state.get`, `instruction.*` (with the slash/reflex fast path), `approval.*`,
  `task.*`, `agent.*` (the kill switch also pauses watches), `chats.*`, `tasks.undo` (alias
  `task.undo`, optional `chat_id`), `tasks.undoable`.
- `settings_rpc.py` — `settings.*` (including `settings.patch`), `approvals.set_mode`,
  `tools.list`, `audit.tail`, `audit.clear`.
- `memory_rpc.py` — `memory.*`, `profile.*`, `defaults.*`.
- `model_rpc.py` — `model.*` (including `model.warm`), `cloud.*`.
- `resource_rpc.py` — `runtime.resources`.
- `watch_rpc.py` — `watches.*`, `proactive.*`, `egress.summary`, `reflex.*` (ADR-0060, ADR-0061).
- `capabilities_rpc.py` — `computer.*`, `mcp.*`, `browser.*`, `skills.*`.

Each router declares only the minimal `Protocol` it needs (Interface Segregation Principle).
