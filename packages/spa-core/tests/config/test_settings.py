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


def test_appearance_is_validated_and_survives_a_round_trip() -> None:
    from spa_core.config.settings import Appearance

    s = Settings.from_dict(
        {"companion": {"appearance": {
            "hairstyle": "mohawk", "outfit_style": "jacket", "accessories": ["hat", "hat", "crown"],
            "hair": "#ABCDEF", "skin": "red", "eyes": "#12345", "unknown": 1,
        }}}
    )  # fmt: skip
    a = s.companion.appearance
    assert isinstance(a, Appearance)
    assert (a.hairstyle, a.outfit_style, a.accessories) == ("tousled", "jacket", ["hat"])
    assert (a.hair, a.skin, a.eyes) == ("#abcdef", Appearance().skin, Appearance().eyes)
    again = Settings.from_dict(s.to_dict()).companion.appearance
    assert again == a
    assert Settings.from_dict({"companion": {"appearance": "nonsense"}}).companion.appearance == (
        Appearance()
    )


def test_appearance_choices_match_the_art() -> None:
    """The core's lists and default colours must match the sheets the art generator wrote."""
    import json
    from pathlib import Path

    from spa_core.config import settings

    art = Path(__file__).parents[4] / "companion" / "assets" / "sprites" / "spa-appearance.json"
    meta = json.loads(art.read_text(encoding="utf-8"))
    assert list(settings.HAIRSTYLES) == meta["hairstyles"]
    assert list(settings.OUTFIT_STYLES) == meta["outfit_styles"]
    assert list(settings.ACCESSORIES) == meta["accessories"]
    defaults = settings.Appearance()
    assert {c: getattr(defaults, c) for c in defaults.COLORS} == meta["defaults"]
