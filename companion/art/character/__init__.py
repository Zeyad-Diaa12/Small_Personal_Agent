"""SPA companion character: palette, body parts, hairstyles, outfits and the state animations.

Original art for SPA (ADR-0021, ADR-0023). Frames are 48x48 and built by layering parts:
legs, torso, head, face, arms, props, effects. The user's look (hairstyle, outfit style, colours
and accessories) comes from variant sheets and colour slots, never from the agent's state.

| Module | What it holds |
|---|---|
| ``palette`` | ``SIZE``, ``PALETTE`` and the colour ``SLOTS`` |
| ``parts`` | the default head, torsos by outfit style, arms, faces, props, effects |
| ``hair`` | every hairstyle's head, and the hair behind long styles |
| ``face`` | face option layers: eye shapes, brows, blush, freckles, beard |
| ``pose`` | ``Pose`` and ``build_body`` (layers the parts), ``finish`` (outlines) |
| ``bed`` | the bed for the sleep scene, ``build_bed``, headboard and quilt pattern layers |
| ``accessories`` | the accessory layers of each frame, each with its own colour slot |
| ``states`` | every animation, listed in ``STATES`` |
"""

from __future__ import annotations

from pixelart import Canvas

from character.bed import build_bed
from character.hair import HEADS
from character.palette import BED_SLOTS, PALETTE, SIZE, SLOTS
from character.parts import TORSOS
from character.pose import Pose, build_body
from character.states import STATES

HAIRSTYLES = list(HEADS)
OUTFIT_STYLES = list(TORSOS)

__all__ = [
    "BED_SLOTS", "HAIRSTYLES", "OUTFIT_STYLES", "PALETTE", "SIZE", "SLOTS", "STATES", "Pose",
    "build",
]  # fmt: skip


def build(p: Pose) -> Canvas:
    """Compose one 48x48 frame."""
    return build_bed(p) if p.bed else build_body(p)
