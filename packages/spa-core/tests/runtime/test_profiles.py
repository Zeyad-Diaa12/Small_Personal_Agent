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
