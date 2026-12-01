"""SPA companion character: palette, body parts, outfits and the state animations.

Original art for SPA (ADR-0021, ADR-0023). Frames are 48x48 and built by layering parts:
legs, torso, head, face, arms, props, effects. Outfits recolor the same torso and sleeves.

| Module | What it holds |
|---|---|
| ``palette`` | ``SIZE``, ``PALETTE`` and ``OUTFITS`` |
| ``parts`` | body parts, faces, props held in hand, effects |
| ``pose`` | ``Pose`` and ``build_body`` (layers the parts), ``finish`` (outlines) |
| ``bed`` | the bed for the sleep scene and ``build_bed`` |
| ``states`` | every animation, listed in ``STATES`` |
"""

from __future__ import annotations

from pixelart import RGB, Canvas

from character.bed import build_bed
from character.palette import OUTFITS, PALETTE, SIZE
from character.pose import Pose, build_body
from character.states import STATES

__all__ = ["OUTFITS", "PALETTE", "SIZE", "STATES", "Pose", "build"]


def build(p: Pose) -> tuple[Canvas, dict[str, RGB]]:
    """Compose one 48x48 frame. Returns the canvas and the palette for its outfit."""
    return build_bed(p) if p.bed else build_body(p)
