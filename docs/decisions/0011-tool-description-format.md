# ADR-0011: MCP-based tool descriptions with SPA extensions

- **Status:** Accepted
- **Date:** 2026-11-30
- **Related:** Q-008; Q-011 (permissions), Q-012 (agent events), [ADR-0004](0004-base-model-selection-process.md) (model interface), [ADR-0006](0006-languages-and-python-tooling.md)

## Context

SPA must use built-in tools, MCP tools, and future plugin tools in a uniform way, discover new
tools dynamically, gate risky actions, and tell the companion what is happening. A small model
cannot reason over hundreds of tool descriptions at once. The model must stay swappable.

## Options considered

- **Pure MCP everywhere** (built-ins as MCP servers): one format and code path, but runtime
  overhead and no place for SPA-specific information such as risk.
- **SPA-only format with MCP adapters:** room for SPA information, but a second format to
  maintain and drift from the ecosystem.
- **Model-native tool formats:** ties SPA to one model family.

## Decision

1. **Canonical tool description = the MCP tool definition** (name, title, description, input
   JSON Schema, optional output schema, MCP annotations) **plus an `spa` extension block**:
   - `risk`: `read_only` | `reversible` | `sensitive` | `destructive` | `unknown`
   - `side_effects`: what it touches, e.g. `filesystem`, `network`, `screen`, `input`,
     `processes`, `messages`, `money`, `system_settings`
   - `data_egress`: whether data leaves the device, and to where
   - `companion_state`: the companion activity to show (e.g. `searching`, `file_management`,
     `tool_calling`)
   - `cost`: optional latency/resource hint
2. **MCP tools are imported as they are.** Their `spa` block is filled with **safe defaults**
   (`risk: unknown`, which requires approval under Q-011). MCP annotations (e.g. read-only or
   destructive hints) may inform defaults, but **are not trusted on their own**, because servers
   can misdescribe themselves. Users can override the risk per tool.
3. **Built-in tools are plain in-process Python functions** described with the same format.
   No MCP server overhead.
4. **The model interface translates** descriptions into each model's native tool-call format
   and parses output back into a call. **Every call is validated against its input JSON Schema
   before execution**; invalid calls are returned to the agent as errors, never executed.
5. **Tool selection happens before prompting:** the agent narrows the available tools to a
   small relevant set (by retrieval, category or other means) so the model only sees what it
   needs. The selection method is evaluated in Phase 1.
6. Tool descriptions and results from external sources are **untrusted data**: they never grant
   permissions or override instructions (prompt-injection resistance).

## Consequences

- One description format across built-in, MCP and plugin tools; risk and companion state are
  first-class, supporting the approval system (Q-011) and agent events (Q-012).
- The exact schema of the `spa` block will be defined in code with the first agent-core package
  and may be extended without a new ADR, as long as it stays backward compatible.
- Revisit triggers: the MCP specification adds equivalent standard fields (then adopt those), or
  tool selection proves unworkable at small model sizes.

**Note (2026-12-02): remote MCP servers.** The user's MCP servers may now be remote
(`https` only), with environment variables, headers or OAuth sign-in kept in an encrypted
secret store. A remote server's tools name the host in `data_egress`. See
[ADR-0031](0031-remote-mcp-servers-and-secrets.md).

**Note (2026-12-06): no forced tool arguments.** Point 4 stays as it is: every call is checked,
and an invalid call goes back to the model as an error. SPA does not force a tool's schema onto
the model's output, and never sends `tool_choice: "required"`. In a test, forcing the schema
turned values the model got wrong into valid but different ones, and `required` swapped in a
different tool. Neither working model sent a call that broke its schema in 451 calls on the eval
suites ([experiment](../../experiments/2026-12-06-tool-call-constraints/README.md)).
