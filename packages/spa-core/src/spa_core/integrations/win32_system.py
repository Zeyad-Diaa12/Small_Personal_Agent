"""Read power and presentation state without requesting permissions or grabbing focus."""

from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass


@dataclass(frozen=True)
class PowerStatus:
    on_battery: bool = False
    battery_saver: bool = False
    percent: int | None = None


@dataclass(frozen=True)
class FocusState:
    busy: bool = False
    reason: str = ""


class _SystemPowerStatus(ctypes.Structure):
    _fields_ = [
        ("ac_line_status", ctypes.c_ubyte),
        ("battery_flag", ctypes.c_ubyte),
        ("battery_life_percent", ctypes.c_ubyte),
        ("system_status_flag", ctypes.c_ubyte),
        ("battery_life_time", ctypes.c_uint32),
        ("battery_full_life_time", ctypes.c_uint32),
    ]


def power_status() -> PowerStatus:
    if sys.platform == "win32":
        try:
            status = _SystemPowerStatus()
            if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
                percent = status.battery_life_percent
                return PowerStatus(
                    on_battery=status.ac_line_status == 0,
                    battery_saver=status.system_status_flag == 1,
                    percent=percent if percent <= 100 else None,
                )
        except (AttributeError, OSError):
            pass
    return PowerStatus()


def user_focus_busy() -> FocusState:
    if sys.platform == "win32":
        try:
            status = ctypes.c_int()
            if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(status)) == 0:
                reason = {2: "busy", 3: "fullscreen", 4: "presentation"}.get(status.value, "")
                return FocusState(bool(reason), reason)
        except (AttributeError, OSError):
            pass
    return FocusState()
