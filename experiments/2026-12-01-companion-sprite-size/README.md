# Experiment: Companion sprite size, 32×32 vs 48×48

- **Date:** 2026-12-01
- **Status:** Done
- **Owner:** project maintainer
- **Related:** [ADR-0021](../../docs/decisions/0021-character-design-direction.md) §2 (32×32),
  [ADR-0023](../../docs/decisions/0023-companion-sprite-size.md) (proposed size change)

## Question / hypothesis

ADR-0021 fixes companion sprites at 32×32. The concept art for the character (messy hair with
a top tuft, hoodie with a robot logo, props such as a magnifying glass, laptop and tablet) is
much more detailed. Does the character, and more importantly the **state**, still read at
32×32? ADR-0021's revisit trigger is "32×32 is too small to read states".

A state is carried mostly by a pose plus a prop, so the test draws the base pose **and** one
prop pose (searching, with a magnifying glass) at both sizes, with about the same effort for
each size.

## Setup

- Software: Python ≥3.12, standard library only (`zlib`, `struct`).
- Data: hand-drawn pixel grids in [render.py](render.py), one character per pixel.
- How to reproduce:

```powershell
python experiments/2026-12-01-companion-sprite-size/render.py
```

The script writes four PNGs next to itself. The output is deterministic.

## Metrics

Visual reading only, at the real on-screen footprint: 32×32 at ×3 and 48×48 at ×2 both give
96 px on screen, so they are the fair pair to compare.

## Results

| File | What it shows |
|------|---------------|
| [base-zoom.png](base-zoom.png) | Base pose, 32×32 (left) and 48×48 (right), each at ×8 |
| [base-onscreen.png](base-onscreen.png) | Base pose at real sizes: 32 ×2, 32 ×3, 48 ×2, 48 ×3 |
| [search-zoom.png](search-zoom.png) | Magnifying-glass pose, both sizes at ×8 |
| [search-onscreen.png](search-onscreen.png) | Magnifying-glass pose at real sizes |

Observations:

- **Base pose:** both sizes read as the same character (tuft, brown hair, blush, cream
  hoodie, dark pants, white sneakers). At 32×32 the robot logo becomes a 4-pixel smudge, the
  drawstrings are single pixels, and the eyes are 2×2, which leaves little room for
  expressions (blink, worry, sleep, joy).
- **Prop pose:** at 32×32 the magnifying glass is a 3×3 lens and reads as a lollipop or a
  balloon; the hand is 2 pixels. At 48×48 the lens has a ring, glass and glint and reads as a
  magnifier. The same applies to the other props (laptop, tablet with a check mark,
  documents, connection symbol), which are even harder to draw in 6–8 pixels.
- At the same 96 px footprint, 48×48 ×2 carries about 2.25× the pixels of 32×32 ×3.

## Conclusion

32×32 keeps the character recognisable but makes several props and facial states ambiguous,
which is exactly ADR-0021's revisit trigger. 48×48 keeps props and expressions readable at the
same on-screen size. This supports the size change proposed in ADR-0023; the decision is the
user's.

## Follow-ups

- [ ] Re-check readability with real users in Phase 3 prototyping.
