# ADR-0023: Companion sprite size 48×48

- **Status:** Proposed
- **Date:** 2026-12-01
- **Deciders:** project maintainer
- **Related:** supersedes §2 of [ADR-0021](0021-character-design-direction.md) (all other parts
  of ADR-0021 stay in force); [ADR-0014](0014-companion-ui-tauri.md) (resource targets);
  experiment [2026-12-01-companion-sprite-size](../../experiments/2026-12-01-companion-sprite-size/README.md)

## Context

ADR-0021 §2 fixes companion sprites at 32×32 pixels, displayed at integer scale ×2–×3 with
nearest-neighbor rendering. Its revisit trigger is "32×32 is too small to read states".

The concept art for the character is much more detailed than 32×32 allows: messy hair with a
top tuft, a hoodie with a small robot logo, and per-state props (magnifying glass, laptop,
notebook and pen, wrench, tablet with a check mark). Most states are told apart by a pose plus
a prop, so props must stay readable.

The size experiment drew the base pose and a magnifying-glass pose at 32×32 and 48×48 with
similar effort, and compared them at the same on-screen footprint (32 ×3 = 48 ×2 = 96 px).

## Options considered

### Option A — keep 32×32 (ADR-0021 as is)
- Pros: least drawing work per frame (1,024 pixels); classic look; no ADR change.
- Cons: props shrink to 3–6 pixels. In the test the magnifying glass reads as a lollipop.
  Eyes are 2×2, which leaves little room for expressions. The robot logo is a smudge.
- Evidence: experiment, `search-zoom.png` and `search-onscreen.png`.

### Option B — 48×48 (recommended)
- Pros: props and faces read clearly (the magnifier has ring, glass and glint); eyes have
  room for blink, worry, sleep and joy. At ×2 it fills the same 96 px as 32×32 at ×3, so the
  companion is not bigger on screen, only more detailed. Still small enough to hand-draw
  (2,304 pixels per frame).
- Cons: about 2.25× the pixels per frame of 32×32, so more drawing work per animation.
- Evidence: experiment, all four images.

### Option C — 64×64
- Pros: closest to the concept detail (glasses, lanyard, logo text could fit).
- Cons: 4× the pixels of 32×32 per frame; ×2 gives 128 px, which is large for an
  unobtrusive desktop companion, and ×1 loses the pixel-art look at normal DPI. Diminishing
  returns for readability over 48×48.
- Evidence: not drawn; extrapolated from the 32/48 comparison.

## Decision

**Proposed:** draw companion sprites at **48×48 pixels**, displayed at integer scale
**×2 (default) or ×3**, user adjustable, with nearest-neighbor rendering. This replaces
ADR-0021 §2 only; style, character, states, pipeline, originality and behavior rules from
ADR-0021 are unchanged.

## Consequences

- Props and facial expressions stay readable, so states can be told apart without text.
- On-screen size at the default scale is unchanged (96 px), so ADR-0014's resource targets are
  unaffected: one extra sprite sheet of a few kilobytes, and the same amount of canvas drawing.
- More work per frame when drawing animations.
- When accepted: mark ADR-0021 "Partially superseded by ADR-0023 (§2)", update the ADR index
  and the decided-so-far list in `AGENTS.md` §2.
- **Revisit triggers:** user testing shows 48×48 still too small (or too big) to read states,
  or high-DPI displays need a non-integer scale.
