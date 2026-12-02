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
    assert list(settings.EYE_SHAPES) == meta["eye_shapes"]
    assert list(settings.BROWS) == meta["brows"]
    assert [list(g) for g in settings.EXCLUSIVE_ACCESSORIES] == meta["exclusive"]
    defaults = settings.Appearance()
    assert list(defaults.COLORS) == meta["colors"]
    assert {c: getattr(defaults, c) for c in defaults.COLORS} == {
        c: meta["defaults"][c] for c in meta["colors"]
    }
    # The beard follows the hair until the user picks its own colour.
    assert defaults.beard_color == "" and meta["defaults"]["beard"] == defaults.hair
    assert set(meta["defaults"]) == {*meta["colors"], "beard", *meta["accessories"]}


def test_face_options_and_accessory_colours_are_validated() -> None:
    from spa_core.config.settings import Appearance

    a = Appearance.from_dict({
        "eye_shape": "starry", "brows": "bold", "blush": "yes", "freckles": True, "beard": 1,
        "beard_color": "#AA5500", "accessories": ["crown", "bandana", "bow", "hat"],
        "accessory_colors": {"bow": "#FF0088", "crown": "gold", "wings": "#000000"},
    })  # fmt: skip
    assert (a.eye_shape, a.brows, a.blush, a.freckles, a.beard) == (
        "round", "bold", True, True, False,
    )  # fmt: skip
    assert a.beard_color == "#aa5500"
    # One of the hat, crown and bandana at a time: the first in the art's order stays.
    assert a.accessories == ["hat", "bow"]
    assert a.accessory_colors == {"bow": "#ff0088"}


def test_the_old_single_accessory_colour_moves_onto_each_accessory() -> None:
    from spa_core.config.settings import ACCESSORIES, Appearance

    a = Appearance.from_dict({"accessories": ["cape"], "accessory": "#A63D2D"})
    assert a.accessory_colors == dict.fromkeys(ACCESSORIES, "#a63d2d")
    assert "accessory" not in a.__dataclass_fields__
    # The old default colour is not a choice the user made: the new defaults apply.
    assert Appearance.from_dict({"accessory": "#4660a0"}).accessory_colors == {}
    # A file that already has per-item colours keeps them.
    kept = Appearance.from_dict({"accessory": "#a63d2d", "accessory_colors": {"hat": "#123456"}})
    assert kept.accessory_colors == {"hat": "#123456"}
