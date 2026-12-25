# ADR-0017: Computer use via an API → accessibility tree → vision ladder

- **Status:** Accepted
- **Date:** 2026-11-30
- **Related:** Q-009; [ADR-0003](0003-target-hardware-tiers.md) (tiers), [ADR-0004](0004-base-model-selection-process.md) (vision variant), [ADR-0005](0005-os-targets.md) (Windows first), [ADR-0012](0012-permission-approval-policy.md) (permissions), [ADR-0015](0015-evaluation-framework.md) (evaluation)

## Context

SPA must perceive and act on the desktop: files, applications, browsers and OS functions. Small
models on T1 hardware cannot rely on a vision model, and pixel-based control is fragile. Screen
contents are often private.

## Options considered

- **Direct APIs / tools** (filesystem, shell, application APIs, browser automation, MCP): most
  reliable and cheapest, but only where an API exists.
- **Accessibility tree** (Windows UI Automation; macOS AX and Linux AT-SPI later): structured
  text, precise element actions, usable by a text-only model; quality varies by application.
- **Screenshots + vision model:** works anywhere, but memory-heavy, slower, fragile, and
  privacy-sensitive.

## Decision

1. **Perception and action follow a fallback ladder**, most reliable first:
   1. **Direct API or tool** whenever one exists (built-in tools, application APIs, browser
      automation, MCP servers).
   2. **Accessibility tree**, via Windows UI Automation first (ADR-0005). The tree is pruned
      and compressed into a compact text form for the model. Actions use element patterns
      (invoke, set value, select, scroll) in preference to coordinate clicks.
   3. **Vision** only when the first two fail: a small vision model, preferably from the same
      family as the main model (ADR-0004). Available on **T2/T3**; **off by default on T1**.
2. All OS-specific perception and input code lives in the **platform layer** (ADR-0005).
3. **Privacy:**
   - Screenshots are processed in memory and **never stored or transmitted** unless the user
     explicitly allows it.
   - Screen perception is limited to applications the user has allowed. Sensitive windows
     (password managers, banking, private browsing, etc.) are **excluded by default**.
4. **Input actions** (typing, clicking, key presses) are `sensitive` tools under ADR-0012. The
   user may grant them per application for the current task. A visible indicator (the companion
   in its "computer use" state) is shown whenever the agent controls mouse or keyboard, and the
   kill switch always works.
5. **Evaluation:** a Windows computer-use suite is added to `eval/` in Phase 4, covering the
   accessibility tree path first and vision on T2/T3.
   (Note, 2026-12-01: a provisional Phase 1 `computer_use` suite already tests the model's
   next-step decisions on the accessibility-tree path, with a made-up text form of the tree.
   It informs model choice only; it does not fix the tree format or the action tools.)

## Consequences

- Most tasks stay text-only, keeping T1 viable.
- Investment in accessibility-tree compression and application-specific tools pays off across
  many tasks.
- Applications with poor accessibility support need vision (T2/T3) or are unsupported on T1.
- Revisit triggers: small vision models become cheap enough for T1, or accessibility coverage
  proves too poor in common applications.

**Note (2026-12-02):** step 2 of the ladder (the accessibility tree) is implemented through
cua-driver, as decided in [ADR-0026](0026-computer-use-cua-driver.md). Screenshots stay off, and
password managers, sign-in prompts and private browsing windows are excluded. Window actions are
granted for one task at most. A per-application allowlist chosen by the user is still to do.

**Note (2026-12-02, ADR-0030):** the vision rung now exists. Screenshots are taken only while
vision is on for the model in use, reach the model for one step, and are never stored: not in
chat history, the audit log or events.

**Note (2026-12-25, ADR-0081):** SPA now sees every display, the windows not in sight and the names of open
browser tabs. The user can open the pictures SPA looked at from the chat. They stay in memory only, so point 3
holds. Private windows of Chrome and Brave, which have an ordinary title, are now recognised as well.
