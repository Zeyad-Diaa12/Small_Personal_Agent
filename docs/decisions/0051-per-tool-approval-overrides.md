# ADR-0051: Per-tool user approval overrides

- **Status:** Accepted; amended by [ADR-0073](0073-approval-floors-sensitive-files-and-what-spa-keeps.md) (payments, running code and startup files always ask)
- **Date:** 2026-12-07
- **Deciders:** project owner
- **Related:** amends [ADR-0012](0012-permission-approval-policy.md) §2,
  [ADR-0026](0026-computer-use-cua-driver.md), [ADR-0027](0027-approval-modes.md), and
  [ADR-0041](0041-fewer-approvals.md)

## Context

Previously, `Settings → Tools` only allowed toggling **Ask first / Don't ask** on a subset of
tools. Tools marked `read_only` were locked to *Never asks*, computer-use (`cua-driver`) tools
were locked to *Asks, or once per task*, and `destructive`, `always_ask`, and `money` tools were
locked to *Asks every time*.

Users testing SPA locally want direct control over every individual tool — including CUA tools,
read-only tools, and higher-risk tools — so they can choose **Default**, **Ask first**, or
**Never ask** per tool. At the same time, SPA must make the risk unmistakable whenever a user sets
a higher-risk tool to **Never ask**, and must never weaken its non-overridable safety floor
(protected system/credential paths and prompt-injection taint guards).

## Decision

1. **Explicit per-tool approval setting (`tool_approvals`).**
   `Settings` adds `tool_approvals: dict[str, str]`, mapping a tool's `permission_key` to
   `"ask"` or `"never"` (omitted means `"default"`, which follows the tool's risk level and the
   global Manual/Auto mode).
   - Only the user can change `tool_approvals` in Settings (or `config.json`); nothing the model
     or an MCP server returns can modify it (ADR-0012 §7).
   - In-chat approval cards (`always_allow`) keep their existing scope limits (`may_always_allow`),
     so a quick click on a chat card cannot silently grant permanent bypass for destructive or CUA
     tools.
2. **Policy evaluation order (`decide_user_tool_approval`).**
   - **Hard denies always run first and cannot be overridden:** protected system folders
     (`deny_forbidden_writes`) and credential/SPA-data paths (`deny_secrets_and_own_data`).
   - **`tool_approval == "ask"`:** always returns `"ask"` (`scopes=("once",)`), even for
     `read_only` tools or while in Auto mode.
   - **`tool_approval == "never"`:** still runs SPA's prompt-injection taint guards
     (`ask_tainted_uploads`, `ask_tainted_private_egress`, and tainted memory writes). When not
     blocked by those guards, it returns `"allow"` regardless of tool risk, `always_ask`, or
     `computer` / `money` side effects, and logs the decision in `audit.jsonl` with
     `rule="decide_user_tool_approval"`.
3. **Clear warning in Settings, never a hard block.**
   - Every tool in `Settings → Tools` exposes **Default / Ask first / Never ask**.
   - Setting a high-risk tool (`destructive`, `computer`, `always_ask`, `money`, or `unknown`) to
     **Never ask** displays a clear warning explaining that the risk is on the user and reminding
     them that protected folders, taint checks, the audit log, and the kill switch remain active,
     without blocking the user from saving the choice.
   - The **Edit risk levels** control explains what changing a tool's risk level affects (default
     prompting, approval card colour, and Auto-mode behavior) alongside plain-language descriptions
     for each risk level.

## Consequences

- Power users can automate repetitive CUA or file workflows per tool without turning off
  approvals globally, or tighten a `read_only` tool to **Ask first**.
- Hard-denied paths, prompt-injection taint checks, audit logging, and the global kill switch
  (`Ctrl+Alt+Shift+K`) remain intact for every tool.

**Note (2026-12-11, ADR-0062):** `Ctrl+Alt+Shift+K` is now the default stop key, not a fixed
one. The user can change it in Settings → Shortcuts but never turn it off, and the tray's "Stop
the agent" item and the Stop buttons stay whatever the key is.
