# ADR-0012: Permission and approval policy

- **Status:** Accepted
- **Date:** 2026-11-30
- **Related:** Q-011; [ADR-0011](0011-tool-description-format.md) (risk levels), Q-012 (agent events), [vision §5](../vision.md)

## Context

SPA acts on the user's computer and accounts. The vision requires user control over sensitive
operations, validation before destructive actions, transparency and traceability, and
resistance to manipulation. ADR-0011 gives every tool a risk level; this ADR defines what SPA
does with it.

## Decision

### 1. Default policy per risk level

| Risk | Default behavior |
|------|------------------|
| `read_only` | Runs automatically; logged |
| `reversible` | Runs automatically inside **allowed areas**; asks outside them |
| `sensitive` | **Always asks**, showing what is sent and to where |
| `destructive` | **Always asks**, with a clear warning; cannot be set to "always allow" |
| `unknown` | Asks until the user assigns a risk level |
| Money / payments (any tool with `side_effects: money`) | **Always asks**; cannot be loosened |

**Hard limits (not configurable):** the agent never types passwords, payment card or bank
details, or government ID numbers on the user's behalf. Those are left to the user (or to a
password manager the user drives).

### 2. Grant scopes

- **Allow once**, **allow for this task**, or **always allow** a tool for a specific
  folder, site or application.
- "Always allow" is never available for `destructive` or money actions.
- All grants are listed in one place and can be revoked at any time.

### 3. Allowed areas

- By default the agent may only write inside folders the user has allowed.
- System folders and other users' data are always off-limits.
- Network destinations and applications follow the same allowlist idea.

### 4. Approval request

Each request shows: the action, the exact arguments, the risk level, what will change, and
whether (and where) data leaves the device. Choices: **Approve / Edit / Reject / Pause /
Cancel**. The request emits an agent event so the companion shows its "requesting approval"
state. Requests do not time out into approval; with no answer, the action does not run.

### 5. Audit log

Every tool call, approval, rejection, edit and result is written to a local, user-readable log,
including who or what approved each action (user choice vs. standing grant). The log never
leaves the device unless the user exports it.

### 6. Kill switch

A global shortcut and a companion action stop the agent immediately: running actions are
cancelled where possible, and nothing new starts until the user resumes.

### 7. Source of authority

Permission comes **only** from the user through SPA's own approval interface or settings.
Content from web pages, files, emails, tool outputs or MCP servers can never grant permission,
raise a grant's scope, or change a tool's risk level.

## Consequences

- The agent core must route every tool call through one policy check; there is no way to call
  tools around it.
- Approval UX quality matters: too many prompts cause users to approve blindly. Phase 2 tracks
  prompt frequency and tunes defaults by ADR.
- Policy tests (each risk level, scope, hard limit and injection case) are part of the evaluation
  suite and must pass on every supported OS (ADR-0005).
- Revisit triggers: users report approval fatigue, or new action types (e.g. payments through a
  dedicated provider) need finer rules.
