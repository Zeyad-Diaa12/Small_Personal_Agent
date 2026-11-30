# ADR-0005: Operating system targets and order

- **Status:** Accepted
- **Date:** 2026-11-30
- **Related:** Q-005; informs Q-003 (inference), Q-009 (computer use), Q-013 (companion), Q-018 (packaging)

## Context

Computer use and the desktop companion depend heavily on the OS: screen perception,
accessibility APIs, input control, permissions, and transparent always-on-top windows all differ
per platform. Supporting all platforms at once would slow early progress. The primary developer
works on Windows.

## Options considered

- **Windows first:** largest share of the T1/T2 hardware SPA targets, mature accessibility
  (UI Automation) APIs, and the developer's own machine.
- **macOS first:** Apple Silicon is ideal T2/T3 hardware, but its screen-recording and
  accessibility permissions are strict, and it needs Apple hardware to test.
- **Linux first:** open-source friendly, but desktop overlays and computer use are split between
  X11 and Wayland, and Wayland restricts capture and input.

## Decision

1. **Desktop support order: Windows → macOS → Linux.** For Linux, X11 comes first and
   Wayland later.
2. **Windows (10 and 11, x64)** is the first desktop target for computer use and the companion.
   ARM64 Windows is welcome but not required at first.
3. **All OS-specific code sits behind a platform layer** (screen perception, input, window and
   overlay management, notifications, permissions). The agent core, tools, MCP, memory and
   model interface stay OS-independent.
4. **Code that doesn't touch the desktop must work on all three OSes from the start:** training,
   evaluation, experiments, and the runtime used without a display.
5. A later OS is **supported** only once it passes the same agent and safety evaluation suite
   as Windows.

## Consequences

- Early computer-use research focuses on Windows accessibility and capture APIs.
- Choices of language, UI and inference engine must not block macOS or Linux later.
- CI eventually needs runners for all three OSes, with Windows required first.
- Revisit triggers: contributors or users strongly concentrated on another OS, or a
  cross-platform overlay/computer-use approach that removes the cost of supporting all at once.
