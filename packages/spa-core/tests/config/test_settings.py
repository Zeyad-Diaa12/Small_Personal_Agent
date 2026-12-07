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
    assert list(settings.BED_STYLES) == meta["bed_styles"]
    assert list(settings.QUILT_PATTERNS) == meta["quilt_patterns"]
    assert list(settings.BED_COLORS) == meta["bed_colors"]
    assert list(settings.BED_DECOR) == meta["bed_decor"]
    assert list(settings.BED_EFFECTS) == meta["bed_effects"]
    assert (defaults.bed_decor, defaults.bed_effect) == ([], meta["bed_effects"][0])
    assert (defaults.bed_style, defaults.quilt_pattern) == (
        meta["bed_styles"][0], meta["quilt_patterns"][0],
    )  # fmt: skip
    assert set(meta["defaults"]) == {
        *meta["colors"], "beard", *meta["accessories"], *meta["bed_colors"],
    }  # fmt: skip


def test_the_bed_is_validated() -> None:
    from spa_core.config.settings import Appearance

    a = Appearance.from_dict({
        "bed_style": "cozy", "quilt_pattern": "tartan",
        "bed_colors": {"quilt": "#AA0000", "pillow": "white", "curtains": "#000000"},
    })  # fmt: skip
    assert (a.bed_style, a.quilt_pattern) == ("cozy", "diamonds")
    assert a.bed_colors == {"quilt": "#aa0000"}
    assert Appearance.from_dict({"bed_style": 3}).bed_style == "planks"
    wild = Appearance.from_dict({
        "bed_style": "castle", "bed_decor": ["teddy", "lights", "disco", "teddy"],
        "bed_effect": "lava",
    })  # fmt: skip
    assert (wild.bed_style, wild.bed_decor, wild.bed_effect) == (
        "castle", ["lights", "teddy"], "none",
    )  # fmt: skip
    assert Appearance.from_dict({"bed_decor": "lights", "bed_effect": "snow"}).bed_decor == []


def test_opacity_and_chatter_are_clamped() -> None:
    def companion(**given: object):
        return Settings.from_dict({"companion": given}).companion

    assert (companion().opacity, companion().chatter) == (100, "sometimes")
    assert companion(opacity=5).opacity == 30  # never so faint it is lost
    assert companion(opacity=250).opacity == 100
    assert companion(opacity="half").opacity == 100
    assert companion(chatter="always").chatter == "sometimes"
    assert companion(chatter="off", opacity=60) == companion(chatter="off", opacity=60.0)


def test_face_options_and_accessory_colours_are_validated() -> None:
    from spa_core.config.settings import Appearance

    a = Appearance.from_dict({
        "eye_shape": "starry", "brows": "bold", "blush": "yes", "freckles": True, "beard": 1,
        "beard_color": "#AA5500", "accessories": ["crown", "bandana", "bow", "hat"],
        "accessory_colors": {"bow": "#FF0088", "crown": "gold", "jetpack": "#000000"},
    })  # fmt: skip
    assert (a.eye_shape, a.brows, a.blush, a.freckles, a.beard) == (
        "round", "bold", True, True, False,
    )  # fmt: skip
    assert a.beard_color == "#aa5500"
    # One of the hat, crown and bandana at a time: the first in the art's order stays.
    assert a.accessories == ["hat", "bow"]
    assert a.accessory_colors == {"bow": "#ff0088"}
    # Things worn at the neck are a group too.
    neck = Appearance.from_dict({"accessories": ["necklace", "bowtie", "wings", "cat_ears"]})
    assert neck.accessories == ["cat_ears", "bowtie", "wings"]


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


def test_cloud_settings_round_trip_and_stay_off_by_default() -> None:
    """ADR-0043: the local model is the default; a cloud choice survives saving."""
    from spa_core.config.settings import CloudSettings

    assert Settings().cloud.provider == "" and Settings().cloud.zdr is True
    s = Settings(cloud=CloudSettings(provider="openrouter", openrouter_model="a/b",
                                     openrouter_context=200000,
                                     images={"openrouter": True}))  # fmt: skip
    back = Settings.from_dict(s.to_dict())
    assert back.cloud == s.cloud
    # Unknown providers and junk fall back to the local model; images only for known ones.
    odd = Settings.from_dict(
        {"cloud": {"provider": "anthropic", "images": {"x": True, "chatgpt": 1}}}
    )
    assert odd.cloud.provider == "" and odd.cloud.images == {}


def test_the_agent_sees_the_cloud_model_and_its_budget() -> None:
    from spa_core.config.settings import CHATGPT_CONTEXT, CloudSettings

    local = Settings()
    assert local.for_agent() is local
    s = Settings(cloud=CloudSettings(provider="openrouter", openrouter_model="a/b",
                                     openrouter_context=200000))  # fmt: skip
    view = s.for_agent()
    assert view.model.alias == "a/b" and view.model.context == 200000
    assert not view.model.sees_images()  # images stay home until the user turns them on
    s.cloud.images = {"openrouter": True}
    assert s.for_agent().model.sees_images()
    assert s.model.alias == "qwen3.5-4b"  # the saved local settings are untouched
    plan = Settings(cloud=CloudSettings(provider="chatgpt", chatgpt_model="gpt-x"))
    assert plan.for_agent().model.context == CHATGPT_CONTEXT


def test_update_check_is_on_unless_turned_off() -> None:
    """ADR-0052: SPA checks for updates by default; only a real `false` turns it off."""
    assert Settings().update_check is True
    assert Settings.from_dict({"update_check": False}).update_check is False
    assert Settings.from_dict({"update_check": "no"}).update_check is True
    assert Settings.from_dict(Settings(update_check=False).to_dict()).update_check is False
