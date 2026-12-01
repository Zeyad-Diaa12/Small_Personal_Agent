"""Settings validation."""

from __future__ import annotations

import json

from spa_core.config import Settings


def test_companion_settings_round_trip_and_are_clamped() -> None:
    s = Settings.from_dict(
        {"companion": {"sleep_after_minutes": 999, "sleep_corner": "middle", "scale": 7}}
    )
    assert (s.companion.sleep_after_minutes, s.companion.sleep_corner, s.companion.scale) == (
        240, "bottom-right", 3,
    )  # fmt: skip
    back = Settings.from_dict(json.loads(json.dumps(s.to_dict())))
    assert back.companion == s.companion
    assert Settings.from_dict({}).companion.sleep_after_minutes == 5
