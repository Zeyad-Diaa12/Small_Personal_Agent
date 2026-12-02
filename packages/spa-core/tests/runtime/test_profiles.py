"""Hardware-based model setups."""

from __future__ import annotations


def test_hardware_profiles_prefer_the_gpu_and_scale_with_the_machine() -> None:
    from spa_core.runtime.hardware import Hardware
    from spa_core.runtime.profiles import profiles

    def pick(hw: Hardware) -> dict[str, tuple[str, int]]:
        return {p.id: (p.alias, p.gpu_layers) for p in profiles(hw, "qwen")}

    laptop = pick(Hardware(32, 24, "RTX 4060", 8, False))
    assert laptop == {
        "light": ("qwen3.5-2b", 99), "balanced": ("qwen3.5-4b", 99), "high": ("qwen3.5-9b", 99),
    }  # fmt: skip
    cpu_only = pick(Hardware(8, 8, None, 0, False))
    assert all(alias == "qwen3.5-2b" and layers == 0 for alias, layers in cpu_only.values())
    assert [p.recommended for p in profiles(Hardware(8, 8, None, 0, False))] == [False, True, False]


def test_vision_is_counted_in_what_a_setup_needs() -> None:
    from spa_core.runtime.hardware import Hardware
    from spa_core.runtime.profiles import profiles, vision_gb

    assert 0.85 < vision_gb("qwen3.5-4b") < 1.0  # measured: 0.93 GB (ADR-0030)
    on = {"qwen3.5-9b": True}

    def high(vram: float, vision: dict | None = None):
        return {
            p.id: p for p in profiles(Hardware(32, 16, "GPU", vram, False), "qwen", None, vision)
        }["high"]

    # 12 GB holds the 9B model with vision: same setup, about 0.9 GB more.
    plain, seeing = high(12), high(12, on)
    assert (plain.alias, plain.context) == (seeing.alias, seeing.context) == ("qwen3.5-9b", 32768)
    assert not plain.vision and seeing.vision
    assert abs(seeing.memory_gb - plain.memory_gb - vision_gb("qwen3.5-9b")) < 0.15
    # 8 GB holds the 9B model only without vision: with it, High falls back to the 4B model.
    assert high(8).alias == "qwen3.5-9b" and high(8, on).alias == "qwen3.5-4b"
