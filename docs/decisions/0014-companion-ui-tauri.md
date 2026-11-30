# ADR-0014: Tauri for the desktop companion

- **Status:** Accepted
- **Date:** 2026-11-30
- **Related:** Q-013; [ADR-0003](0003-target-hardware-tiers.md) (budgets), [ADR-0005](0005-os-targets.md) (OS order), [ADR-0006](0006-languages-and-python-tooling.md) (separate process), [ADR-0013](0013-agent-event-contract.md) (event contract), Q-014 (character design)

## Context

The companion needs a transparent, frameless, always-on-top window that lets clicks pass
through empty areas, smooth sprite animation (pixel art is the initial inspiration), near-zero
idle CPU, a small memory footprint (tight T1 budget), a WebSocket client, Windows first and
macOS/Linux later.

## Options considered

- **Tauri** (Rust + system web view): ~40–80 MB, small installer, cross-platform, transparent
  windows, web canvas/CSS suits pixel art, large contributor pool. Adds Rust and JS/TS, and
  click-through differs per OS.
- **PySide6 / Qt:** same language as the core and mature overlay support, but heavier Python
  packaging and less convenient for sprite animation.
- **Godot:** best animation tools, but heavier idle cost and finicky transparent overlays.
- **Electron:** too heavy for T1.
- **Native (WPF / Rust + wgpu):** Windows-only or much more work.

## Decision

1. The desktop companion is a **Tauri** application, in `companion/` when its first code
   arrives (ADR-0008).
   - **Rust** for the window shell and OS integration: transparency, click-through,
     always-on-top, tray, global shortcut for the kill switch.
   - **TypeScript** with HTML canvas/CSS for the character, animation and compact UI.
2. It connects to the agent core **only** through the ADR-0013 WebSocket contract. The
   companion's web-view origin is the single allowlisted origin in the core's origin check;
   all other origins are rejected.
3. **Resource targets** (measured in Phase 3 on T1 hardware):
   - idle CPU ≈ 0% (animations pause or reduce frame rate when nothing changes)
   - memory ≤ ~80 MB
   - no GPU work when hidden or minimized

   These targets count toward the ADR-0003 budgets.
4. The web view must not load remote content: all assets are bundled, with a strict
   Content Security Policy. Tauri's capability/permission system is configured with least
   privilege.
5. Companion tooling (package manager, linting, formatting, tests for Rust and TS) is chosen in
   the PR that creates `companion/`, following the spirit of ADR-0010 (CI checks, pre-commit).
   Dependencies must be Apache-2.0-compatible (ADR-0002); Tauri itself is MIT/Apache-2.0.

## Consequences

- The project now uses three languages: Python (core, training, eval), Rust and TypeScript
  (companion). The process boundary keeps them separate.
- The character's art style (Q-014) can use any web-renderable format (sprite sheets, canvas,
  CSS, possibly vector/skeletal animation later).
- Revisit triggers: Phase 3 shows the targets cannot be met, or click-through and always-on-top
  are unreliable on a target OS. PySide6 is the documented fallback.
