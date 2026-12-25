# ADR-0013: Agent-event contract over a local WebSocket

- **Status:** Accepted
- **Date:** 2026-11-30
- **Related:** Q-012; [ADR-0006](0006-languages-and-python-tooling.md) (companion is a separate process), [ADR-0011](0011-tool-description-format.md) (`companion_state`), [ADR-0012](0012-permission-approval-policy.md) (approvals), Q-013 (companion technology)

## Context

The companion runs as a separate process and must show the agent's real state, and let the user
give instructions and approve, pause or cancel actions. The UI technology (Q-013) is still open,
so the connection must work with any likely choice. The agent can act on the user's computer,
so the channel is a security boundary.

## Options considered

- **WebSocket on localhost:** works with every UI technology (Tauri, Electron, Qt, Godot,
  browsers) and is easy to debug. It is reachable by any local process **and by web pages in the
  user's browser** (browsers do not block cross-site WebSocket connections to `127.0.0.1`), so it
  requires explicit authentication and origin checks.
- **Named pipes (Windows) / Unix domain sockets (macOS, Linux):** OS-level access control, not
  reachable by web pages, no ports. Needs two platform code paths and has poor support in
  browsers and some game engines.
- **stdio:** simplest, but ties process lifetimes together and allows one client.
- **gRPC:** strongly typed, but heavy for this use.

Named pipes were seriously considered for their stronger default security. WebSocket was chosen
for UI-technology flexibility, **on the condition that the mandatory protections below are always
enforced**.

## Decision

### 1. Transport: WebSocket, locked down

All of the following are mandatory and covered by tests:

- Bind to **`127.0.0.1` only** (never `0.0.0.0` or external interfaces); random free port.
- **Per-session random token** (≥ 128 bits), written with the port to a connection file readable
  only by the current user. Clients must present it in the first message (not in the URL).
  Connections that fail authentication are closed, and the failure is logged.
- **Reject any connection with a browser `Origin` header** unless it exactly matches an
  allowlisted companion origin. This blocks web pages from reaching the agent.
- **Message size limits and rate limits**; malformed messages close the connection.
- Commands from clients go through the same permission policy as everything else (ADR-0012).
  An approval is valid only for the specific pending request ID it answers.

### 2. Message format

- **JSON-RPC 2.0** messages (the same style as MCP), with a **versioned schema**
  (`spa.events/1`). The protocol is defined independently of the transport, so a pipe or socket
  transport can be added later by ADR without changing messages.
- **Events (agent → clients)**, as notifications. Each carries `timestamp`, `session_id`,
  `task_id` (where relevant), and a monotonically increasing `seq`:
  - `session.*`: started, idle, sleeping
  - `instruction.received` (listening)
  - `agent.thinking`, `agent.planning` (with plan steps)
  - `tool.started`, `tool.progress`, `tool.finished`, `tool.failed` (with the tool's
    `companion_state` from ADR-0011)
  - `mcp.connected`, `mcp.call`
  - `approval.requested`, `approval.resolved`
  - `task.progress`, `task.completed`, `task.failed`, `task.recovering`
  - `notification`
- **Commands (clients → agent)**, as requests: `instruction.submit`, `approval.respond`,
  `task.pause`, `task.resume`, `task.cancel`, `agent.stop` (kill switch), `state.get`.
  (Added by ADR-0040: `task.waiting`, `task.continued` and the `task.continue` command, for a
  step only the user can do. Added by ADR-0045: `task.report` after a task that changed
  something, the `tasks.undo` command, and `task.undone` with what Undo task did. Added by
  ADR-0081: `tool.pictures` with the ids of what a step showed the model, and `chats.picture`.)

### 3. Semantics

- **The agent core is the single source of truth.** Clients only display state and send commands.
- **Events are emitted only from real execution** (honest companion principle). Clients must not
  invent activity they did not receive.
- On (re)connect, a client calls `state.get` to receive a snapshot, then follows events by
  `seq`, so it can recover mid-task.
- **Multiple clients** may connect (e.g. the companion and a debug viewer).

## Consequences

- Any UI technology can be used for the companion (Q-013 stays open).
- The security of the channel depends on the mandatory protections; they are part of the
  security test suite and must not be relaxed without a superseding ADR.
- The exact schema lives in code with the first agent-core package; additions that keep backward
  compatibility do not need a new ADR, breaking changes bump the version.
- Revisit triggers: a security review finds the WebSocket protections insufficient, or the chosen
  companion technology makes pipes/sockets easy (then reconsider them as the default).
